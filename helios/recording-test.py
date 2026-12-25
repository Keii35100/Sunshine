"""Checks the recording of a streaming session with a pretend device, and that nothing private is in it.

The core runs with its most detailed log on purpose: keys and requests are in that log, and must not reach the recording.
For test machines only, like one-device-test.py.
Usage: python recording-test.py <folder with HeliosCore.exe> <helios.conf>
"""
import csv
import http.client
import importlib.util
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

spec = importlib.util.spec_from_file_location("one_device_test", Path(__file__).with_name("one-device-test.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
check, api = base.check, base.api


def hand_in(device, name, content):
    connection = http.client.HTTPSConnection(base.HOST, 47984, timeout=30, context=device.context)
    connection.request("POST", f"/heliosRecording?name={urllib.parse.quote(name)}", content)
    return connection.getresponse().status


def watch(seconds):
    """Asks for video the way old Moonlight versions do, and counts the packets that arrive."""
    packets = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as video, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as audio:
        video.settimeout(0.2)
        end = time.monotonic() + seconds
        asked = 0
        while time.monotonic() < end:
            if time.monotonic() - asked > 0.5:
                asked = time.monotonic()
                video.sendto(b"PING", (base.HOST, 47998))
                audio.sendto(b"PING", (base.HOST, 48000))
            try:
                video.recv(4096)
                packets += 1
            except OSError:
                pass
    return packets


def main(folder, settings):
    folder = Path(folder)
    recordings = folder / "config" / "recordings"
    shutil.rmtree(recordings, ignore_errors=True)
    config = base.work / "test.conf"
    shutil.copy(settings, config)
    log = base.work / "core.log"
    core = subprocess.Popen([str(folder / "HeliosCore.exe"), str(config), f"log_path={log}", "min_log_level=verbose",
                             f"file_state={base.work / 'state.json'}", f"credentials_file={base.work / 'login.json'}"],
                            cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                api("POST", "/api/password", {"newUsername": base.LOGIN[0], "newPassword": base.LOGIN[1], "confirmNewPassword": base.LOGIN[1]}, login=False)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(2)
        device = base.Device("Private-Name")
        device.pair()
        app = next(a.findtext("ID") for a in device.ask("/applist").iter("App") if a.findtext("AppTitle") == "Desktop")

        check("Recording is off at first", api("GET", "/api/recording")["enabled"] is False)
        answer = device.launch(app)
        check("Off: the device is not asked to record", base.allowed(answer) and answer.findtext("heliosRecording") is None, base.says(answer))
        device.ask("/cancel")

        check("It can be turned on", api("POST", "/api/recording", {"enabled": True})["status"] is True)
        check("It says that it is on", api("GET", "/api/recording")["enabled"] is True)
        answer = device.launch(app)
        name = answer.findtext("heliosRecording") or ""
        check("On: the device gets the recording's name", base.allowed(answer) and len(name) == 24, f"{base.says(answer)}, {name}")
        reply = device.start_stream()
        check("The stream opens", " 200 " in reply, reply)
        packets = watch(9)
        check("Video arrives", packets > 0, f"{packets} packets")
        time.sleep(8)  # Without a control connection the core ends the stream after 10 seconds.

        text = (recordings / f"{name}_helios.csv").read_text()
        print(text)
        rows = list(csv.DictReader(line for line in text.splitlines() if not line.startswith("#")))
        check("Every line has all columns", all(None not in row and None not in row.values() for row in rows))
        check("It counts frames", any(float(row["fps"] or 0) > 0 and int(row["frame"] or 0) > 0 for row in rows))
        check("It measures the PC", any(row["pc_cpu_percent"] for row in rows))
        check("It names the encoder", any(row["event"].startswith("Creating encoder") for row in rows))
        check("It has an end", rows[-1]["event"] == "Session ended")

        selene = "# Selene recording 1, side: Switch\nseconds,frame\n1.000,60\n"
        check("The device can hand in its side", hand_in(device, name, selene) == 200)
        check("Both files are there", (recordings / f"{name}_selene.csv").read_text() == selene)
        check("An unknown name is refused", hand_in(device, "2020-01-01_00-00-00_ab12", selene) == 400)
        check("A path is refused", hand_in(device, "../../../HeliosCore.exe", selene) == 400)
        check("Other content is refused", hand_in(device, name, "MZ") == 400)
        stranger = base.Device("Stranger")
        try:
            status = hand_in(stranger, name, selene)
        except (OSError, http.client.HTTPException) as error:
            status = type(error).__name__
        check("An unpaired device can't hand in anything", (recordings / f"{name}_selene.csv").read_text() == selene and status != 200, str(status))

        full_log = log.read_text(errors="replace")
        check("The detailed log does hold the stream key", device.rikey in full_log)
        for what, secret in {"stream key": device.rikey, "device name": device.name, "device id": device.id, "login": base.LOGIN[1],
                             "certificate": "BEGIN CERT", "address": base.HOST, "PC name": socket.gethostname()}.items():
            check(f"The recording holds no {what}", secret.lower() not in text.lower())

        check("It can be turned off", api("POST", "/api/recording", {"enabled": False})["status"] is True
              and api("GET", "/api/recording")["enabled"] is False)
        check("Helios Core is still running", core.poll() is None)
    finally:
        core.kill()
        core.wait()
        shutil.rmtree(recordings, ignore_errors=True)
        if base.failures and log.exists():
            print("--- log, last lines ---", *log.read_text(errors="replace").splitlines()[-80:], sep="\n")
    if base.failures:
        sys.exit(f"{len(base.failures)} check(s) failed: {'; '.join(base.failures)}")


main(*sys.argv[1:])
