"""Runtime for the roles in the Compose topology."""

import collections
import json
import os
import re
import selectors
import signal
import socket
import subprocess
import threading
import time
import uuid

from . import fixtures, routing, topology as t, tunnels, workload
from .common import CONTROL, control_request, unix_now

IDLE = {"phase": "idle", "run": None, "revision": 0}


class Agent:
    def __init__(self, node):
        self.node = node
        self.peer = tunnels.Peer(node)
        self.expired_batch = None
        self.state = IDLE
        self.events = collections.deque()
        self.events_lock = threading.Lock()
        self.lost_events = 0
        self.last_ack = None
        self.apply_error = ""
        self.instance = uuid.uuid4().hex[:12]
        self.sequence = 0
        self.capture = None
        self.capture_run = None
        self.capture_staging = ""
        self.alive = True
        self.cleanup_pending = False
        self.layout = ""

    def emit(self, kind, state=None, **values):
        if state is None:
            state = self.state
        if not state.get("run"):
            return
        event = {
            "time_ms": unix_now(), "run": state["run"], "revision": state["revision"],
            "phase": state["phase"], "scenario": state["scenario"], "step_id": state.get("step_id"),
            "kind": kind, **values,
        }
        with self.events_lock:
            if len(self.events) < 1200:
                self.sequence += 1
                self.events.append(event | {"uid": f"{self.instance}:{self.sequence}"})
            else:
                self.lost_events += 1

    def publish_events(self):
        with self.events_lock:
            events = list(self.events)[:150]
        if events:
            control_request("/events", {"node": self.node, "events": events})
            with self.events_lock:
                for _ in events:
                    self.events.popleft()
        if self.lost_events:
            self.emit("fault", detail=f"Node telemetry queue overflowed by {self.lost_events} events")
            self.lost_events = 0

    def start_capture(self, state):
        if self.node not in t.CAPTURE_NODES:
            return
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        interface = "any" if self.node == "gateway" else "data"
        link_type = ["-y", "LINUX_SLL2"] if interface == "any" else []
        with stream:
            stream.connect(str(CONTROL / "capture.sock"))
            metadata = {
                "node": self.node, "run": state["run"],
                "staging": state["staging"] if state.get("hold") else "",
                "interfaces": {str(i): name for i, name in socket.if_nameindex() if name != "lo"},
            }
            stream.sendall((json.dumps(metadata) + "\n").encode())
            self.capture = subprocess.Popen(
                ["tcpdump", "-p", "-n", "-U", "-B", "4096" if interface == "any" else "2048", "-Z", "root", "-i", interface,
                 *link_type, "-s", "0", "-w", "-", "ip or arp"],
                stdout=stream, stderr=subprocess.PIPE,
            )
        self.capture_run = state["run"]
        self.capture_staging = metadata["staging"]
        with selectors.DefaultSelector() as selector:
            selector.register(self.capture.stderr, selectors.EVENT_READ)
            ready = b""
            until = time.monotonic() + 3
            while "listening on" not in ready.decode(errors="replace") and time.monotonic() < until:
                if selector.select(.15):
                    chunk = os.read(self.capture.stderr.fileno(), 4096)
                    if not chunk:
                        break
                    ready += chunk
        if b"listening on" not in ready:
            self.stop_capture(state)
            raise RuntimeError(f"Recorder failed to arm: {ready.decode(errors='replace')[:200]}")

    def stop_capture(self, state):
        if self.capture is None:
            return
        process, self.capture = self.capture, None
        self.capture_run = None
        staging, self.capture_staging = self.capture_staging, ""
        was_running = process.poll() is None
        if was_running:
            process.send_signal(signal.SIGINT)
        try:
            _, stderr = process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            _, stderr = process.communicate()
        lines = stderr.decode(errors="replace")
        dropped = re.search(r"^(\d+) packets? dropped by kernel", lines, re.M)
        self.emit("capture", state=state, outcome="closed" if was_running and process.returncode == 0 else "error",
                  kernel_drops=int(dropped[1]) if dropped else None, capture_staging=staging)

    def acknowledge(self, state, error=""):
        control_request("/ack", {"run": state.get("run"), "node": self.node,
                                 "revision": state["revision"], "phase": state["phase"],
                                 "time_ms": unix_now(), "error": error,
                                 "staging": state.get("staging", "")})

    def read(self):
        return control_request(f"/state?node={self.node}&layout={self.layout}")

    def sync_layout(self, state, initial=False):
        roster = t.Roster(state.pop("roster")) if "roster" in state else t.ACTIVE
        if initial:
            t.activate(roster)
            routing.initialize(self.node)
        elif state["layout"] != self.layout:
            routing.sync_layout(self.node, t.ACTIVE, roster)
            t.activate(roster)
        self.layout = state["layout"]

    def apply(self, new):
        old = self.state
        revision = (new.get("run"), new["revision"], new["layout"])
        if (old.get("run"), old["revision"], old.get("layout")) == revision:
            if "sequence_ready" in new or "tunnel_ready" in new:
                self.state = old | {k: new[k] for k in ("sequence_ready", "tunnel_ready") if k in new}
            if self.last_ack != revision:
                self.acknowledge(new, self.apply_error)
                self.last_ack = revision
            return
        error = ""
        try:
            self.sync_layout(new)
            starting = new["phase"] == "arming" or new.get("hold") and new["phase"] in workload.PHASES
            if starting and self.capture_run != new["run"]:
                self.stop_capture(old)
                self.start_capture(new)
            self.peer.apply(new)
            conditions = routing.apply_conditions(self.node, new, old)
            self.state = new
            for client, rule, method, detail in conditions:
                event_kind = "route" if method in ("routing outage", "destination allowlist") else "condition"
                self.emit(event_kind, client=client, rule_id=rule, method=method, detail=detail, outcome="applied")
            if new["phase"] in ("finalizing", "idle"):
                self.stop_capture(new if new.get("run") else old)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            error = str(exc)[:260]
            self.state = new
            if not new.get("staging"):
                self.emit("fault", detail=error)
        self.apply_error = error
        self.acknowledge(new, error)
        self.last_ack = revision

    def start(self):
        # A new service starts in quarantine while the host attaches its links.
        routing.isolate_namespace()
        routing.remove_default_routes()
        while self.alive:
            try:
                first = self.read()
                self.sync_layout(first, initial=True)
                self.apply(first)
            except (RuntimeError, OSError, ValueError):
                self.layout = ""
                time.sleep(.25)
                continue
            break
        if not self.alive:
            return
        if self.node in t.SITES or self.node in t.CLIENTS:
            while not all((CONTROL / name).exists() for name in ("lab-cert.pem", "alternate-cert.pem")):
                if not self.alive:
                    return
                time.sleep(.15)
        if self.node in t.SITES:
            fixtures.start_web(self, t.SITES[self.node])
        if self.node == "domestic-dns":
            fixtures.start_dns(self)
        if self.node in t.CLIENTS:
            workload.start_workload(self, t.CLIENTS[self.node])

        last_contact = last_stats = time.monotonic()
        last_failure = ""
        try:
            while self.alive:
                try:
                    new = self.read()
                    last_contact = time.monotonic()
                    if self.cleanup_pending:
                        routing.clear_conditions(self.node)
                        self.cleanup_pending = False
                    self.apply(new)
                    if self.peer.process is not None and self.peer.process.poll() is not None:
                        self.peer.close()
                        self.emit("fault", detail="Xray exited during the tunnel comparison")
                    # A dropped SYN may otherwise retry after the next policy takes effect.
                    if self.expired_batch == (new.get("run"), new["revision"]):
                        self.expired_batch = None
                        self.peer.close()
                    if self.capture is not None and self.capture.poll() is not None:
                        self.stop_capture(self.state)
                        self.emit("fault", detail="Recorder exited during the run")
                    if any(rule["id"] in routing.PERFORMANCE for rule in self.state.get("rules", ())):
                        if time.monotonic() - last_stats >= 1:
                            for client, counters in routing.traffic_totals(self.node):
                                self.emit("traffic", client=client, outcome="measured", **counters)
                            last_stats = time.monotonic()
                    self.publish_events()
                    last_failure = ""
                except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                    if str(exc) != last_failure:
                        print(f"{self.node}: {exc}", flush=True)
                        last_failure = str(exc)
                    if time.monotonic() - last_contact > 8 and self.state.get("run"):
                        previous = self.state
                        self.state = IDLE
                        self.cleanup_pending = True
                        self.peer.close()
                        self.stop_capture(previous)
                        self.emit("fault", state=previous, detail="Control connection interrupted")
                        try:
                            routing.clear_conditions(self.node)
                            self.cleanup_pending = False
                        except RuntimeError as cleanup:
                            print(f"{self.node}: {cleanup}", flush=True)
                time.sleep(.2)
        finally:
            try:
                self.peer.close()
                routing.clear_conditions(self.node)
            finally:
                self.stop_capture(self.state)
