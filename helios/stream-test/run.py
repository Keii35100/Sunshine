"""Streams the desktop of a test machine to stream-client and checks what arrives: picture, input and sound.

It pairs a pretend device, then starts, watches and stops the stream several times.
A run passes only if the received video decodes without a fault and shows what is on the screen right now.
Mouse and keys must also keep working while a controller connects. With the word "slow-controller" at the end, a delay
there is only written down, not judged: that is for engines from before the fix.
For Windows test machines only: it moves the mouse and starts the engine with an empty login.
Usage: python run.py <folder with the engine> <settings file> <stream-client.exe> <folder for the results> [slow-controller]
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

import hid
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
        self.cursor, self.cursor_times = [], []
        self.keys_down, self.keys_up_again = set(), set()
        self.xbox, self.playstation = [], []  # Every state the two controllers were in.
        self.seen_at = {}
        self.stop = threading.Event()
        self.hid_reader = threading.Thread(target=self.read_playstation, daemon=True)

    def run(self):
        self.hid_reader.start()
        point, pad = (ctypes.c_long * 2)(), Gamepad()
        while not self.stop.wait(0.002):
            if user32.GetCursorPos(point) and (not self.cursor or self.cursor[-1] != tuple(point)):
                self.cursor.append(tuple(point))
                self.cursor_times.append(time.time())
            for key, name in {0x87: "key", 0x86: "key while a controller connects"}.items():
                if user32.GetAsyncKeyState(key) & 0x8000:
                    self.keys_down.add(key)
                    self.note(name)
                elif key in self.keys_down:
                    self.keys_up_again.add(key)
            for index in range(4):
                if self.xinput.XInputGetState(index, ctypes.byref(pad)) == 0:
                    self.xbox.append((bool(pad.buttons & 0x1000), pad.right_trigger, pad.left_x, pad.left_y))

    def read_playstation(self):
        while not self.stop.wait(0.1):
            found = [d for d in hid.enumerate(0x054C) if d["product_id"] in (0x05C4, 0x09CC)]
            if found:
                self.note("controller appears")
                break
        else:
            return
        device = hid.device()
        device.open_path(found[0]["path"])
        while not self.stop.is_set():
            data = device.read(64, 100)
            if data:
                self.playstation.append((bool(data[5] & 0x20), data[9], (data[1] - 128) * 256, (127 - data[2]) * 256))
                if data[5] & 0x20:
                    self.note("controller button")
        device.close()

    def note(self, what):
        self.seen_at.setdefault(what, time.time())

    def delays(self, sent_at):
        """Milliseconds between sending an event and seeing it in Windows. The look every few ms limits how exact this is."""
        return {what: round((self.seen_at[what] - sent) * 1000, 1) for what, sent in sent_at.items() if sent and what in self.seen_at}

    def mouse_delays(self, sweep, screen):
        """The same for each step of the mouse while a controller connects. None for a step that was never reached."""
        scale = min(WIDTH / screen[0], HEIGHT / screen[1])
        delays = []
        for x, sent in sweep:
            wanted = (x - (WIDTH - screen[0] * scale) / 2) / scale
            seen = next((t for t, (column, _) in zip(self.cursor_times, self.cursor) if t >= sweep[0][1] - 0.02 and wanted - 3 <= column < screen[0] * 0.45), None)
            delays.append(None if seen is None else max(0, round((seen - sent) * 1000, 1)))
        return delays

    def result(self, screen):
        self.stop.set()
        self.join()
        self.hid_reader.join()
        middle = (screen[0] // 2, screen[1] // 2)
        reached = next((i for i, p in enumerate(self.cursor) if all(abs(a - b) <= 3 for a, b in zip(p, middle))), None)

        def used(states):
            """The pressed state of client.c, followed by everything released."""
            pressed = next((i for i, (button, trigger, x, y) in enumerate(states)
                            if button and trigger == 255 and abs(x - 20000) < 600 and abs(y + 20000) < 600), None)
            return pressed is not None and any(not button and not trigger and abs(x) < 600 and abs(y) < 600 for button, trigger, x, y in states[pressed:])

        return {
            "mouse goes to a place": reached is not None,
            "mouse moves by a distance": reached is not None and any(x > middle[0] + 20 and y > middle[1] + 10 for x, y in self.cursor[reached:]),
            "both keys are pressed and released": {0x86, 0x87} <= self.keys_up_again,
            "PlayStation controller's button, trigger and stick arrive": used(self.playstation),
        }, used(self.xbox)


def xbox_device():
    """What Windows says about the virtual Xbox controller: its status and problem code. None if there is no such device."""
    command = ("Get-PnpDevice -PresentOnly | Where-Object InstanceId -like 'USB\\VID_045E&PID_028E*' | "
               "Select-Object FriendlyName, @{n='Status';e={\"$($_.Status)\"}}, @{n='Problem';e={\"$($_.Problem)\"}} | ConvertTo-Json -Compress")
    text = subprocess.run(["pwsh", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.strip()
    return json.loads(text) if text else None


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


def stream(engine, device, app, client, seconds, screen, name, out):
    """One stream, with everything that was measured. Judges nothing. Returns None and a reason if there was no stream."""
    user32.SetCursorPos(5, 5)
    before = len(engine.log_lines())
    info = device.ask("/serverinfo")
    answer = device.launch(app, corever=1)
    if not base.allowed(answer):
        return None, f"The launch was refused: {base.says(answer)}"
    raw = base.work / "pictures.yuv"
    raw.unlink(missing_ok=True)
    watcher = Watcher()
    watcher.start()
    command = [client, base.HOST, info.findtext("appversion"), info.findtext("GfeVersion"), info.findtext("ServerCodecModeSupport"),
               answer.findtext("sessionUrl0"), device.rikey, "1", str(seconds), str(raw)]
    with open(out / f"{name}-client.log", "w") as log:
        running = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log, text=True)
        time.sleep(22)  # By now the engine has created both controllers.
        xbox = xbox_device()
        printed, _ = running.communicate(timeout=seconds + 90)
    given_input, xbox_used = watcher.result(screen)
    device.ask("/cancel")
    time.sleep(3)
    if running.returncode != 0:
        return None, f"The client stopped with code {running.returncode}"

    result = json.loads(printed)
    result["pictures"] = look_at(raw.read_bytes(), screen, out / f"{name}.png")
    mouse = watcher.mouse_delays(result["input"].pop("mouse_while_connecting"), screen)
    result["input"]["seen_by_windows"] = given_input
    xbox_driver = bool(xbox) and xbox["Status"] == "OK"
    result["input"]["xbox_controller"] = {
        "device": xbox, "buttons": ("arrived" if xbox_used else "did not arrive") if xbox_driver else "NOT TESTED: this Windows has no Xbox controller driver"}
    result["input"]["delay_ms"] = watcher.delays(result["input"].pop("sent_at"))
    result["input"]["delay_ms"]["mouse while a controller connects"] = mouse
    log = engine.log_lines()[before:]
    result["engine_log"] = {"failed_sends": sum("WSASendMsg" in line for line in log),
                            "errors": [line for line in log if "Error:" in line or "Fatal:" in line][:20],
                            "encoder": next((line for line in log if "Creating encoder" in line), None)}
    return result, ""


def judge(result, seconds, has_sound, slow_controller):
    given_input, xbox = result["input"]["seen_by_windows"], result["input"]["xbox_controller"]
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
        "All input was accepted": result["input"]["events_sent"] == 32 and result["input"]["events_refused"] == 0,
        **{f"Input: {what}": ok for what, ok in given_input.items()},
        "Input: Windows gets an Xbox controller": bool(xbox["device"]),
    }
    if not xbox["buttons"].startswith("NOT TESTED"):
        checks["Input: Xbox controller's button, trigger and stick arrive"] = xbox["buttons"] == "arrived"
    if not slow_controller:
        delay = result["input"]["delay_ms"]
        checks["Input: a controller appears within a second"] = delay.get("controller appears", 9999) < 1000
        checks["Input: keys work while a controller connects"] = delay.get("key while a controller connects", 9999) < 100
        checks["Input: the mouse works while a controller connects"] = all(ms is not None and ms < 100 for ms in delay["mouse while a controller connects"])
    if has_sound:
        checks["Sound arrives, decodes and is not silent"] = audio["blocks_decoded"] > 0 and audio["decode_failures"] == 0 and audio["loudest"] > 1000
    audio["status"] = "tested" if has_sound else "NOT TESTED: this machine has no sound device"
    result["checks"] = checks
    result["faults"] = [what for what, ok in checks.items() if not ok]
    result["passed"] = not result["faults"]


def main(folder, settings, client, out, slow_controller=""):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    client, runs, seconds = str(Path(client).resolve()), 3, 32
    screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    refresh_rate = ctypes.windll.gdi32.GetDeviceCaps(user32.GetDC(None), 116)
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
            for number in range(1, runs + 1):
                result, reason = stream(engine, device, app, client, seconds, screen, f"run-{number}", out)
                if result:
                    judge(result, seconds, has_sound, bool(slow_controller))
                else:
                    result = {"passed": False, "faults": [reason]}
                results.append(result)
                print(f"--- run {number} ---", json.dumps(result, indent=2), sep="\n", flush=True)
            report = {"engine": engine.version(), "screen": screen, "screen_refresh_rate": refresh_rate, "sound_device": has_sound, "engine_still_running": engine.running(),
                      "runs_passed": sum(r["passed"] for r in results), "runs": results}
            (out / "engine.log").write_text("\n".join(engine.log_lines()), encoding="utf-8")
    finally:
        show.kill()
    (out / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({name: value for name, value in report.items() if name != "runs"}, indent=2))
    for number, result in enumerate(results, 1):
        print(f"{'PASS' if result['passed'] else 'FAIL'}  run {number}  {'; '.join(result['faults'])}")
    if report["runs_passed"] != runs or not report["engine_still_running"]:
        sys.exit("Not every run passed")


if __name__ == "__main__":
    main(*sys.argv[1:])
