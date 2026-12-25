"""On-demand Xray peers for a single, fixed synthetic HTTP destination."""
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

from . import routing, topology as t
from .common import CONTROL
from .extensions import reviewed_adapter

SECRET = CONTROL / "tunnel-secret"
LOCAL = {key: port + 1000 for key, (_, port) in t.TUNNELS.items()}


def configuration(server, client_ip, secret):
    reviewed_adapter()
    from extensions.xray.adapter import configuration as build
    return build(server, client_ip, secret)



def new_secret():
    SECRET.unlink(missing_ok=True)
    with os.fdopen(os.open(SECRET, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as handle:
        handle.write(str(uuid.uuid4()))


def listening():
    with Path("/proc/net/tcp").open() as table:
        entries = [line.split() for line in table]
    return {int(row[1].split(":")[1], 16) for row in entries if row[3] == "0A"}


class Peer:
    def __init__(self, node):
        self.node = node
        self.run = self.process = None

    def apply(self, state):
        tunnel = state.get("tunnel")
        if (not tunnel or state["phase"] not in ("arming", "baseline", "experiment", "recovery")
                or self.node not in (tunnel["client"], "allowed-web", "restricted-web")):
            self.close()
            return
        if self.run == state["run"]:
            return
        self.close()
        self.run = state["run"]
        try:
            routing.relay_route(self.node, True)
            if self.node == "restricted-web":
                return
            server = self.node == "allowed-web"
            config = configuration(server, t.CLIENTS[tunnel["client"]].ip, SECRET.read_text())
            ports = {row["port"] for row in config["inbounds"]}
            if ports & listening():
                raise RuntimeError("A tunnel port is already in use")
            self.process = subprocess.Popen(
                ["xray", "run", "-format", "json", "-c", "stdin:"],
                env=dict(os.environ, GOMAXPROCS="1", GOMEMLIMIT="12MiB"),
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with self.process.stdin as pipe:
                pipe.write(json.dumps(config).encode())
            until = time.monotonic() + 5
            while self.process.poll() is None and time.monotonic() < until:
                if ports <= listening():
                    return
                time.sleep(.05)
            code = self.process.poll()
            raise RuntimeError("Xray listener startup timed out" if code is None else
                               f"Xray stopped before opening its lab listeners (exit {code})")
        except Exception:
            self.close()
            raise

    def close(self):
        if self.run is None:
            return
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        routing.relay_route(self.node, False)
        self.run = None
