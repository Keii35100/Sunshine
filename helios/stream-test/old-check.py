"""Repeats the first video check, unchanged, against any engine, to find out what its failure meant.

That check (helios/recording-test.py on branch claude/project-thread-5y8qsi, commit a0296bf8) asked for video
without ever opening Moonlight's control connection. It got none. `watch` below is an exact copy.
This script judges nothing. It prints what happened, so that two engines can be compared.
Usage: python old-check.py <folder with the engine> <settings file> <file for the results>
"""
import json
import socket
import sys
import time
from pathlib import Path

from engine import Engine, base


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


with Engine(sys.argv[1], sys.argv[2], "min_log_level=verbose") as engine:
    device = base.Device("Old-Check")
    device.pair()
    answer = device.launch(engine.desktop(device))
    reply = device.start_stream()
    packets = watch(9)
    time.sleep(8)  # Without a control connection the engine ends the stream after 10 seconds.
    lines = engine.log_lines()
    sends = [line for line in lines if "WSASendMsg" in line]
    result = {
        "engine": engine.version(),
        "launch": base.says(answer),
        "stream opens": reply,
        "video packets received": packets,
        "failed sends in the engine's log": len(sends),
        "first failed send": sends[0] if sends else None,
        "encoder lines": [line for line in lines if "Creating encoder" in line or "Found H.264" in line][:4],
        "still running": engine.running(),
    }
Path(sys.argv[3]).write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
