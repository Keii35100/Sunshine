"""Checks what each choice of controller driver does on a PC that has ViGEmBus but not LizardByte's Virtual HID Driver.

"vigembus" must give a controller at once. "all" must ask for the other driver's license first, and then fall back to
ViGEmBus. "virtualhid" must ask too, and must not quietly use ViGEmBus. The question shows as a delay of 5 seconds.
Usage: python driver-choice.py <folder with the engine> <settings file> <stream-client.exe> <folder for the results> [slow-controller]
"""
import json
import re
import sys
from pathlib import Path

from engine import Engine, base
from run import stream, user32


def main(folder, settings, client, out, slow_controller=""):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    text = Path(settings).read_text()
    assert "gamepad_driver = vigembus" in text
    results, faults = {}, []
    for choice, has_controller, asks in ("vigembus", True, bool(slow_controller)), ("all", True, True), ("virtualhid", False, True):
        chosen = base.work / f"{choice}.conf"
        chosen.write_text(re.sub("gamepad_driver = .*", f"gamepad_driver = {choice}", text))
        with Engine(folder, chosen) as engine:
            device = base.Device("Driver-Choice")
            device.pair()
            result, reason = stream(engine, device, engine.desktop(device), str(Path(client).resolve()), 28, screen, f"driver-{choice}", out)
            if not result:
                sys.exit(reason)
            delay = result["input"]["delay_ms"]
            key = delay.get("key while a controller connects")
            results[choice] = {
                "controller appears after ms": delay.get("controller appears"),
                "its button, trigger and stick arrive": result["input"]["seen_by_windows"]["PlayStation controller's button, trigger and stick arrive"],
                "a key pressed right after the controller waits ms": key,
                "engine's log": sorted({line.split("]: ", 1)[-1] for line in engine.log_lines()
                                        if re.search("gamepad|ViGEm|Virtual HID|virtualhid", line, re.I) and "config:" not in line})[:12],
            }
            as_expected = (
                results[choice]["its button, trigger and stick arrive"] == has_controller
                and (delay.get("controller appears") is not None) == has_controller
                and key is not None and (key > 4000) == asks
            )
            results[choice]["as expected"] = as_expected
            if not as_expected:
                faults.append(choice)
    (out / "driver-choice.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))
    if faults:
        sys.exit(f"Not as expected: {', '.join(faults)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
