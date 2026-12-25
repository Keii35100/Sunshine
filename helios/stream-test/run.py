"""Streams the desktop of a test machine to stream-client and checks what arrives: picture, input and sound.

It pairs a pretend device, then starts, watches and stops the stream several times.
A run passes only if the received video decodes without a fault and shows what is on the screen right now.
For Windows test machines only: it moves the mouse and starts the engine with an empty login.
Usage: python run.py <folder with the engine> <settings file> <stream-client.exe> <folder for the results> [runs] [seconds]
"""
import ctypes
import json
import math
import struct
import subprocess
import sys
import threading
import time
import wave
import winsound
from pathlib import Path

from PIL import Image

import pattern
from engine import Engine, base

WIDTH, HEIGHT = 1280, 720
PICTURE = WIDTH * HEIGHT * 3 // 2
user32 = ctypes.windll.user32


class Gamepad(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("buttons", ctypes.c_uint16), ("left_trigger", ctypes.c_uint8), ("right_trigger", ctypes.c_uint8),
                ("left_x", ctypes.c_int16), ("left_y", ctypes.c_int16), ("right_x", ctypes.c_int16), ("right_y", ctypes.c_int16)]


class Watcher(threading.Thread):
    """Notes which input Windows really gets, the way a game would see it."""

    def __init__(self):
        super().__init__(daemon=True)
        self.xinput = ctypes.windll.LoadLibrary("xinput1_4.dll")
        self.cursor, self.key_down, self.key_up_again, self.pads = [], False, False, []
        self.seen_at = {}
        self.stop = threading.Event()

    def run(self):
        point, pad = (ctypes.c_long * 2)(), Gamepad()
        while not self.stop.wait(0.005):
            if user32.GetCursorPos(point) and (not self.cursor or self.cursor[-1] != tuple(point)):
                self.cursor.append(tuple(point))
                self.note(f"mouse {len(self.cursor)}")
            down = bool(user32.GetAsyncKeyState(0x87) & 0x8000)
            self.key_up_again |= self.key_down and not down
            self.key_down |= down
            if down:
                self.note("key pressed")
            for index in range(4):
                if self.xinput.XInputGetState(index, ctypes.byref(pad)) == 0:
                    state = (pad.buttons, pad.right_trigger, pad.left_x, pad.left_y)
                    if not self.pads or self.pads[-1] != state:
                        self.pads.append(state)
                        self.note("controller appears")
                        if state[0]:
                            self.note("controller button")

    def note(self, what):
        self.seen_at.setdefault(what, time.time())

    def delays(self, sent_at):
        """Milliseconds between sending an event and seeing it in Windows. The look every 5 ms or so limits how exact this is."""
        return {what: round((self.seen_at[what] - sent) * 1000, 1) for what, sent in sent_at.items() if sent and what in self.seen_at}

    def result(self, screen):
        self.stop.set()
        self.join()
        middle = (screen[0] // 2, screen[1] // 2)
        reached = next((i for i, p in enumerate(self.cursor) if all(abs(a - b) <= 3 for a, b in zip(p, middle))), None)
        pressed = next((i for i, (buttons, trigger, x, y) in enumerate(self.pads)
                        if buttons == 0x1000 and trigger == 255 and abs(x - 20000) < 300 and abs(y + 20000) < 300), None)
        return {
            "mouse goes to a place": reached is not None,
            "mouse moves by a distance": reached is not None and any(x > middle[0] + 20 and y > middle[1] + 10 for x, y in self.cursor[reached:]),
            "key is pressed and released": self.key_down and self.key_up_again,
            "controller appears": bool(self.pads),
            "controller buttons, trigger and stick arrive": pressed is not None,
            "controller is released": pressed is not None and (0, 0, 0, 0) in self.pads[pressed:],
        }


def colour_at(data, screen, x, y):
    """The colour in one raw picture at a place given as a part of the PC's screen. The engine keeps the shape and adds black edges."""
    scale = min(WIDTH / screen[0], HEIGHT / screen[1])
    column = int((WIDTH - screen[0] * scale) / 2 + x * screen[0] * scale)
    row = int((HEIGHT - screen[1] * scale) / 2 + y * screen[1] * scale)
    chroma = row // 2 * (WIDTH // 2) + column // 2
    light = 1.164 * (data[row * WIDTH + column] - 16)
    blue = data[WIDTH * HEIGHT + chroma] - 128
    red = data[WIDTH * HEIGHT * 5 // 4 + chroma] - 128
    return tuple(max(0, min(255, round(c))) for c in (light + 1.596 * red, light - 0.392 * blue - 0.813 * red, light + 2.017 * blue))


def look_at(raw, screen, png):
    """Compares one decoded picture per second with what the screen showed."""
    pictures = [raw[i:i + PICTURE] for i in range(0, len(raw) - PICTURE + 1, PICTURE)][1:]  # The engine always starts with an empty picture.
    right_colours, counts = 0, []
    half = pattern.CORNER / 2
    for data in pictures:
        right_colours += all(
            max(abs(a - b) for a, b in zip(colour, colour_at(data, screen, half if name.endswith("left") else 1 - half, half if name.startswith("top") else 1 - half))) < 40
            for name, colour in pattern.COLOURS.items())
        step = pattern.CELLS_WIDTH / pattern.CELLS
        cells = [colour_at(data, screen, pattern.CELLS_LEFT + (i + 0.5) * step, (pattern.CELLS_TOP + pattern.CELLS_BOTTOM) / 2) for i in range(pattern.CELLS)]
        counts.append(sum(1 << i for i, cell in enumerate(cells) if cell[1] > 128))
    if pictures:
        data = pictures[len(pictures) // 2]
        planes = [Image.frombytes("L", (WIDTH, HEIGHT), data[:WIDTH * HEIGHT])]
        for start in (WIDTH * HEIGHT, WIDTH * HEIGHT * 5 // 4):
            planes.append(Image.frombytes("L", (WIDTH // 2, HEIGHT // 2), data[start:start + WIDTH * HEIGHT // 4]).resize((WIDTH, HEIGHT)))
        Image.merge("YCbCr", planes).convert("RGB").save(png)
    steps = [(b - a) % (1 << pattern.CELLS) for a, b in zip(counts, counts[1:])]
    return {"checked": len(pictures), "right_colours": right_colours, "half_seconds_between_pictures": steps}


def make_tone(path):
    with wave.open(str(path), "wb") as file:
        file.setparams((2, 2, 48000, 0, "NONE", ""))
        file.writeframes(b"".join(struct.pack("<hh", *[int(8000 * math.sin(i * 2 * math.pi * 440 / 48000))] * 2) for i in range(48000)))


def stream_once(engine, device, app, client, seconds, screen, has_sound, name, out):
    user32.SetCursorPos(5, 5)
    before = len(engine.log_lines())
    info = device.ask("/serverinfo")
    answer = device.launch(app, corever=1)
    if not base.allowed(answer):
        return {"passed": False, "faults": [f"The launch was refused: {base.says(answer)}"]}
    raw = base.work / "pictures.yuv"
    raw.unlink(missing_ok=True)
    watcher = Watcher()
    watcher.start()
    command = [client, base.HOST, info.findtext("appversion"), info.findtext("GfeVersion"), info.findtext("ServerCodecModeSupport"),
               answer.findtext("sessionUrl0"), device.rikey, "1", str(seconds), str(raw)]
    with open(out / f"{name}-client.log", "w") as log:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=log, timeout=seconds + 90)
    given_input = watcher.result(screen)
    device.ask("/cancel")
    time.sleep(3)
    if done.returncode != 0:
        return {"passed": False, "faults": [f"The client stopped with code {done.returncode}"]}

    result = json.loads(done.stdout)
    result["pictures"] = look_at(raw.read_bytes(), screen, out / f"{name}.png")
    result["input"]["seen_by_windows"] = given_input
    result["input"]["delay_ms"] = watcher.delays(result["input"].pop("sent_at"))
    log = engine.log_lines()[before:]
    result["engine_log"] = {"failed_sends": sum("WSASendMsg" in line for line in log),
                            "errors": [line for line in log if "Error:" in line or "Fatal:" in line][:20],
                            "encoder": next((line for line in log if "Creating encoder" in line), None)}
    connection, video, audio, pictures = result["connection"], result["video"], result["audio"], result["pictures"]
    steps = pictures["half_seconds_between_pictures"]
    checks = {
        "The connection was made": connection["result"] == 0,
        "The engine kept the stream open": not connection["ended_by_engine"],
        f"Video ran for {seconds} seconds": video["seconds"] >= seconds - 1.5,  # The first picture needs a moment.
        "At least 20 frames per second": video["frames_per_second"] >= 20,
        "Frames are spread over several packets, as in a game": video["packets_received"] >= 2 * video["frames_received"],
        "Every received frame was decoded": 0 < video["frames_received"] == video["frames_decoded"],
        "No decode failures": video["decode_failures"] == 0 and video["frames_wrong_size"] == 0,
        "No frames were lost": video["frames_lost"] == 0,
        "The picture is the PC's screen": pictures["checked"] > 0 and pictures["right_colours"] == pictures["checked"],
        "The picture is current": bool(steps) and all(1 <= step <= 4 for step in steps) and abs(sum(steps) - 2 * len(steps)) <= 2,
        "The engine had no failed sends": result["engine_log"]["failed_sends"] == 0,
        "All input was accepted": result["input"]["events_sent"] == 7 and result["input"]["events_refused"] == 0,
        **{f"Input: {what}": ok for what, ok in given_input.items()},
    }
    if has_sound:
        checks["Sound arrives, decodes and is not silent"] = audio["blocks_decoded"] > 0 and audio["decode_failures"] == 0 and audio["loudest"] > 1000
    audio["status"] = "tested" if has_sound else "NOT TESTED: this machine has no sound device"
    result["checks"] = checks
    result["faults"] = [what for what, ok in checks.items() if not ok]
    result["passed"] = not result["faults"]
    return result


def main(folder, settings, client, out, runs="3", seconds="32"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    client, seconds = str(Path(client).resolve()), int(seconds)
    screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    has_sound = ctypes.windll.winmm.waveOutGetNumDevs() > 0
    show = subprocess.Popen([sys.executable, str(Path(__file__).with_name("pattern.py"))])
    if has_sound:
        make_tone(base.work / "tone.wav")
        winsound.PlaySound(str(base.work / "tone.wav"), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
    results = []
    try:
        with Engine(folder, settings) as engine:
            device = base.Device("Stream-Test")
            device.pair()
            app = engine.desktop(device)
            for number in range(1, int(runs) + 1):
                result = stream_once(engine, device, app, client, seconds, screen, has_sound, f"run-{number}", out)
                results.append(result)
                print(f"--- run {number} ---", json.dumps(result, indent=2), sep="\n", flush=True)
            report = {"engine": engine.version(), "screen": screen, "sound_device": has_sound, "engine_still_running": engine.running(),
                      "runs_passed": sum(r["passed"] for r in results), "runs": results}
            (out / "engine.log").write_text("\n".join(engine.log_lines()), encoding="utf-8")
    finally:
        show.kill()
    (out / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report["engine"], indent=2))
    for number, result in enumerate(results, 1):
        print(f"{'PASS' if result['passed'] else 'FAIL'}  run {number}  {'; '.join(result['faults'])}")
    if report["runs_passed"] != int(runs) or not report["engine_still_running"]:
        sys.exit("Not every run passed")


main(*sys.argv[1:])
