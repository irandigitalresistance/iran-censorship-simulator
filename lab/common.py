import http.client
import json
import os
import socket
import subprocess
import time
from pathlib import Path

CONTROL = Path(os.getenv("LAB_CONTROL", "/control"))
SOCKET = CONTROL / "control.sock"
ROOT = Path(os.getenv("LAB_ROOT", "/data"))
PROJECT = Path(__file__).resolve().parent


def unix_now():
    return round(time.time() * 1000)


def run_command(*args, check=True):
    try:
        result = subprocess.run(args, text=True, capture_output=True, timeout=6)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{args[0]} {args[1]} timed out") from exc
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]} failed: {result.stderr.strip()[:220]}")
    return result


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, timeout=3.5):
        super().__init__("local-control", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(SOCKET))


def control_request(path, payload=None):
    connection = UnixHTTP()
    try:
        if payload is None:
            connection.request("GET", path)
        else:
            connection.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Controller returned {response.status}")
        return json.load(response)
    finally:
        connection.close()


def atomic_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def prepare_certificates():
    build_certificate("lab", "domestic.test,allowed.test,restricted.test")
    build_certificate("alternate", "different.test")
    build_certificate("relay", "allowed.test", key_type="rsa:2048")


def build_certificate(label, names, key_type="ed25519"):
    certificate = CONTROL / f"{label}-cert.pem"
    key = CONTROL / f"{label}-key.pem"
    if certificate.exists() and key.exists():
        expires = run_command("openssl", "x509", "-checkend", "86400", "-noout",
                              "-in", str(certificate), check=False)
        if expires.returncode == 0:
            return
    tmp_cert = CONTROL / f"{label}-new-cert.pem"
    tmp_key = CONTROL / f"{label}-new-key.pem"
    run_command("openssl", "req", "-x509", "-newkey", key_type, "-nodes", "-days", "30",
                "-subj", "/CN=Filtering Lab",
                "-addext", "subjectAltName=" + ",".join(f"DNS:{name}" for name in names.split(",")),
                "-keyout", str(tmp_key), "-out", str(tmp_cert))
    tmp_key.replace(key)
    tmp_cert.replace(certificate)


def outbound_default_routes():
    return [family for family in ("-4", "-6") if
            run_command("ip", family, "route", "show", "default").stdout.strip()]


def remove_default_routes():
    for family in outbound_default_routes():
        run_command("ip", family, "route", "flush", "exact", "default")
    if outbound_default_routes():
        raise RuntimeError("Could not remove the container default route")
