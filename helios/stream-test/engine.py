"""Starts a Sunshine or Helios Core for a test, with an empty login, and stops it again. For test machines only."""
import hashlib
import http.client
import importlib.util
import shutil
import subprocess
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("one_device_test", Path(__file__).parents[1] / "one-device-test.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


class Engine:
    def __init__(self, folder, settings, *options):
        folder = Path(folder).resolve()
        self.program = next(p for p in (folder / "HeliosCore.exe", folder / "sunshine.exe") if p.exists())
        self.log = base.work / "engine.log"
        config = base.work / "test.conf"
        shutil.copy(settings, config)
        self.command = [str(self.program), str(config), f"log_path={self.log}", f"file_state={base.work / 'state.json'}",
                        f"credentials_file={base.work / 'login.json'}", *options]

    def __enter__(self):
        for left_over in (self.log, base.work / "state.json", base.work / "login.json"):
            left_over.unlink(missing_ok=True)
        self.process = subprocess.Popen(self.command, cwd=self.program.parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        user, password = base.LOGIN
        for _ in range(60):
            try:
                base.api("POST", "/api/password", {"newUsername": user, "newPassword": password, "confirmNewPassword": password}, login=False)
                return self
            except (OSError, http.client.HTTPException):
                time.sleep(2)
        self.__exit__()
        raise RuntimeError("The engine did not start")

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()

    def running(self):
        return self.process.poll() is None

    def desktop(self, device):
        return next(a.findtext("ID") for a in device.ask("/applist").iter("App") if a.findtext("AppTitle") == "Desktop")

    def log_lines(self):
        return self.log.read_text(errors="replace").splitlines() if self.log.exists() else []

    def version(self):
        """What exactly was tested. Helios Core also has a file with its commit."""
        note = self.program.with_name("version.txt")
        return {
            "program": self.program.name,
            "sha256": hashlib.sha256(self.program.read_bytes()).hexdigest(),
            "version file": note.read_text().strip() if note.exists() else None,
            "says": next((line for line in self.log_lines() if " version: " in line), None),
        }
