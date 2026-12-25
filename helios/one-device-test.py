"""Checks that Helios Core serves one device at a time, with two pretend Moonlight devices.

It pairs both, starts a stream with the first and lets the second try to join, start and stop it.
For test machines only: it starts the core with an empty login and pairs without asking anyone.
Usage: python one-device-test.py <folder with HeliosCore.exe> <helios.conf>
"""
import base64
import datetime
import hashlib
import http.client
import json
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.x509.oid import NameOID

HOST = "127.0.0.1"
LOGIN = "helios-test", secrets.token_hex(16)
MESSAGE = "Another device is using this PC. Only one can connect at a time."
work = Path(tempfile.mkdtemp(prefix="helios-one-device-"))
failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}{f' ({detail})' if detail else ''}", flush=True)
    if not ok:
        failures.append(name)


def insecure_context():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def api(method, path, body=None, login=True):
    connection = http.client.HTTPSConnection(HOST, 47990, timeout=60, context=insecure_context())
    headers = {"Content-Type": "application/json"}
    if login:
        headers["Authorization"] = "Basic " + base64.b64encode(":".join(LOGIN).encode()).decode()
    connection.request(method, path, json.dumps(body) if body is not None else None, headers)
    response = connection.getresponse()
    text = response.read().decode()
    if response.status != 200:
        raise RuntimeError(f"{method} {path}: {response.status} {text}")
    return json.loads(text)


class Device:
    """One pretend Moonlight device with its own certificate."""

    def __init__(self, name):
        self.name = name
        self.id = secrets.token_hex(8)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NVIDIA GameStream Client")])
        now = datetime.datetime.now(datetime.timezone.utc)
        self.cert = (
            x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(self.key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
            .sign(self.key, hashes.SHA256())
        )
        self.pem = self.cert.public_bytes(serialization.Encoding.PEM)
        cert_file, key_file = work / f"{name}.crt", work / f"{name}.key"
        cert_file.write_bytes(self.pem)
        key_file.write_bytes(self.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        self.context = insecure_context()
        self.context.load_cert_chain(cert_file, key_file)

    def _get(self, connection, path, args):
        connection.request("GET", f"{path}?{urllib.parse.urlencode({'uniqueid': self.id, **args})}")
        root = ET.fromstring(connection.getresponse().read())
        return root

    def pair_step(self, **args):
        root = self._get(http.client.HTTPConnection(HOST, 47989, timeout=60), "/pair", {"devicename": self.name, **args})
        if root.findtext("paired") != "1":
            raise RuntimeError(f"{self.name} was not paired: {root.attrib}")
        return root

    def pair(self):
        pin, salt = f"{secrets.randbelow(10000):04}", secrets.token_bytes(16)
        errors = []

        def first_step():
            try:
                self.pair_step(phrase="getservercert", salt=salt.hex(), clientcert=self.pem.hex())
                self._finish_pairing(hashlib.sha256(salt + pin.encode()).digest()[:16])
            except Exception as error:  # Shown by the main thread.
                errors.append(error)

        thread = threading.Thread(target=first_step)
        thread.start()
        for _ in range(40):
            waiting = [p for p in api("GET", "/api/pin")["pairings"] if p["name"] == self.name]
            if waiting:
                break
            time.sleep(0.25)
        answer = api("POST", "/api/pin", {"pairing_id": waiting[0]["id"], "pin": pin, "name": self.name})
        thread.join()
        check(f"{self.name} is paired", not errors and answer["status"] is True, str(errors) if errors else "")

    def _finish_pairing(self, key):
        def crypt(data, encrypt):
            cipher = Cipher(algorithms.AES(key), modes.ECB())
            step = cipher.encryptor() if encrypt else cipher.decryptor()
            return (step.update(data) + step.finalize()).hex()

        answer = self.pair_step(clientchallenge=crypt(secrets.token_bytes(16), True))
        challenge = bytes.fromhex(crypt(bytes.fromhex(answer.findtext("challengeresponse")), False))[32:48]
        secret = secrets.token_bytes(16)
        self.pair_step(serverchallengeresp=crypt(hashlib.sha256(challenge + self.cert.signature + secret).digest(), True))
        signed = self.key.sign(secret, padding.PKCS1v15(), hashes.SHA256())
        self.pair_step(clientpairingsecret=(secret + signed).hex())

    def ask(self, path, **args):
        return self._get(http.client.HTTPSConnection(HOST, 47984, timeout=90, context=self.context), path, args)

    def launch(self, app, **more):
        self.rikey = secrets.token_hex(16)
        return self.ask("/launch", appid=app, mode="1280x720x60", sops=0, rikey=self.rikey, rikeyid=1,
                        localAudioPlayMode=0, surroundAudioInfo=196610, **more)

    def resume(self):
        return self.ask("/resume", rikey=secrets.token_hex(16), rikeyid=1)

    def start_stream(self):
        """Sends the one RTSP request that makes the core open the stream."""
        lines = ["v=0", "o=android 0 14 IN IPv4 127.0.0.1", "s=NVIDIA Streaming Client"] + [f"a={name}:{value} " for name, value in {
            "x-nv-video[0].clientViewportWd": 1280, "x-nv-video[0].clientViewportHt": 720, "x-nv-video[0].maxFPS": 60,
            "x-nv-video[0].packetSize": 1392, "x-nv-video[0].videoEncoderSlicesPerFrame": 1,
            "x-nv-video[0].maxNumReferenceFrames": 1, "x-nv-vqos[0].bw.maximumBitrateKbps": 5000,
            "x-nv-audio.surround.numChannels": 2, "x-nv-audio.surround.channelMask": 3,
            "x-nv-audio.surround.AudioQuality": 0, "x-nv-general.featureFlags": 0,
        }.items()]
        body = "\r\n".join(lines) + "\r\n"
        request = (f"ANNOUNCE streamid=control/13/0 RTSP/1.0\r\nCSeq: 1\r\nX-GS-ClientVersion: 14\r\nHost: {HOST}\r\n"
                   f"Content-type: application/sdp\r\nContent-length: {len(body)}\r\n\r\n{body}")
        with socket.create_connection((HOST, 48010), timeout=30) as connection:
            connection.sendall(request.encode())
            return connection.recv(2048).decode(errors="replace").split("\r\n")[0]


def allowed(root):
    return root.get("status_code") == "200"


def refused(root):
    return root.get("status_code") == "503" and root.get("status_message") == MESSAGE


def says(root):
    return f"{root.get('status_code')} {root.get('status_message') or ''}".strip()


def second_device_is_kept_out(second, app, moment):
    for name, answer in (("join", second.resume()), ("start something", second.launch(app)), ("stop it", second.ask("/cancel"))):
        check(f"{moment}: the second device can't {name}", refused(answer), says(answer))


def main(folder, settings):
    config = work / "test.conf"
    shutil.copy(settings, config)
    log = work / "core.log"
    core = subprocess.Popen([str(Path(folder) / "HeliosCore.exe"), str(config), f"log_path={log}", f"file_state={work / 'state.json'}",
                             f"credentials_file={work / 'login.json'}"], cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                api("POST", "/api/password", {"newUsername": LOGIN[0], "newPassword": LOGIN[1], "confirmNewPassword": LOGIN[1]}, login=False)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(2)
        first, second = Device("First"), Device("Second")
        first.pair()
        second.pair()
        app = next(a.findtext("ID") for a in second.ask("/applist").iter("App") if a.findtext("AppTitle") == "Desktop")

        answer = first.launch(app)
        check("The first device can start", allowed(answer), says(answer))
        second_device_is_kept_out(second, app, "While the first is connecting")

        time.sleep(4)
        reply = first.start_stream()
        streaming_since = time.monotonic()
        check("The first device's stream opens", " 200 " in reply, reply)
        time.sleep(7.5)  # The connecting state ends 10 seconds after the launch. Now only the open stream counts.
        second_device_is_kept_out(second, app, "While the first is streaming")
        check("That was still during the stream", time.monotonic() - streaming_since < 9.5)
        answer = first.resume()
        check("The first device can reconnect right away", allowed(answer), says(answer))

        time.sleep(14)  # The pretend device sends no video requests, so the core ends its stream after 10 seconds.
        answer = second.resume()
        check("After the first has left, the second can take over", allowed(answer), says(answer))
        answer = first.resume()
        check("Now the first is kept out", refused(answer), says(answer))
        answer = second.ask("/cancel")
        check("The connected device can stop it", allowed(answer), says(answer))
        check("Helios Core is still running", core.poll() is None)
    finally:
        core.kill()
        core.wait()
        if log.exists():
            print("--- log, last lines ---", *log.read_text(errors="replace").splitlines()[-60:], sep="\n")
    if failures:
        sys.exit(f"{len(failures)} check(s) failed: {'; '.join(failures)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
