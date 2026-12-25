"""Experiment coordinator, loopback dashboard and Unix socket ingestion."""

import hashlib
import http.server
import json
import os
import signal
import socketserver
import sqlite3
import threading
import time
import urllib.parse
import uuid
import zipfile

from . import comparison, catalog, scenarios, topology as t, tunnels
from .common import CONTROL, PROJECT, ROOT, SOCKET, prepare_certificates, remove_default_routes, unix_now
from .expansion import ACTIVE_PHASES, Expansion
from .feedback import Feedback
from .pcap import Recording
from .routing import GATEWAY_MATCHES, isolate_namespace
from .store import BudgetError, MIB, RUN_KEY, Store

EMPTY = {"run": None, "phase": "idle", "revision": 0}


class Coordinator:
    def __init__(self, store, rate):
        self.store, self.rate = store, rate
        self.state = EMPTY
        self.lock = threading.RLock()
        self.seen = {}
        self.acks = {}
        self.phase_ms = 0
        self.open_recorders = set()
        self.joining_recorders = set()
        self.committed_recorders = {}
        self.closed_recorders = set()
        self.reported_recorders = {}
        self.broken = []
        self.exports = set()
        self.last_run = ""
        self.pending_comparison = None
        self.comparison_notice = ""
        self.running = True
        self.policy_history = []
        self.packet_steps = ()
        self.packet_run = None
        self.feedback = None
        self.private_feedback = None
        self.review_trials = False
        self.join_overrides = {}
        self.run_joins = []
        self.expansion = Expansion(self)
        self.recording_model = scenarios.recording_model(len(t.CLIENTS), rate)

    def read(self, node=None, layout=None):
        with self.lock:
            if node is None:
                return dict(self.state)
            staged = self.expansion.staged
            active = self.expansion.roster
            roster = staged or active
            if node not in roster.nodes:
                raise ValueError("Unrecognized node")
            hold = node not in active.nodes
            if hold:
                self.expansion.stage_seen[node] = unix_now()
            else:
                self.seen[node] = unix_now()
            state = {key: self.state[key] for key in (
                "run", "phase", "scenario", "scope", "revision", "step_id", "rules",
                "rate_kbit", "extra_probes", "transfer_site", "diagnostic", "sequence", "tunnel",
            ) if key in self.state}
            stage = self.expansion.staged_id()
            layout_key = stage or str(roster.version)
            state.update(layout=layout_key, staging=stage, hold=hold)
            if "tunnel" in state:
                state["tunnel_ready"] = len(self.acks) == len(t.NODE_NAMES) and not self.broken
            if "sequence" in state:
                state["sequence_ready"] = self.state["phase"] == "experiment" and len(self.acks) == len(t.NODE_NAMES)
                state["sequence_step"] = self.state["step_index"] - 1
            if layout_key != layout:
                state["roster"] = roster.data()
            if staged and self.state["run"]:
                state["rules"] = scenarios.resolve_rules(state["rules"], roster, self.expansion.overrides())
            return state

    def available_nodes(self, timeout=4100):
        now = unix_now()
        return [node for node in t.NODE_NAMES if now - self.seen.get(node, 0) < timeout]

    def acknowledge(self, message):
        node = message.get("node")
        with self.lock:
            state = self.state
            if message.get("run") != state["run"] or message.get("revision") != state["revision"]:
                return
            if self.expansion.staged and message.get("staging") == self.expansion.staged_id():
                if node in self.expansion.staged.nodes:
                    self.expansion.stage_acks[node] = message
                if message.get("error"):
                    return
            if not state["run"] or node not in t.NODE_NAMES or node in self.acks:
                return
            self.acks[node] = message
            if node == "gateway" and self.policy_history and not message.get("error"):
                self.policy_history[-1]["applied_ms"] = message["time_ms"]
            if message.get("error"):
                self.problem(f"{node}: {message['error']}")
            if state["run"]:
                self.store.record(state["run"], [{
                    "kind": "ack", "time_ms": message["time_ms"], "node": node,
                    "revision": state["revision"], "phase": state["phase"],
                    "step_id": state["step_id"],
                    "outcome": "error" if message.get("error") else "applied",
                    "detail": message.get("error", ""),
                }])

    def problem(self, detail):
        with self.lock:
            if detail not in self.broken:
                self.broken.append(detail)

    def presets(self):
        review = self.private_feedback or self.feedback
        active = review.active_presets() if review else []
        return [*catalog.built_in_presets(), *active]

    def private_review(self, enable=False):
        with self.lock:
            path = self.store.root / "private-feedback"
            if self.private_feedback is None:
                self.private_feedback = Feedback(path, self)
            if enable and not self.review_trials:
                (path / "local-review").touch(mode=0o600)
                self.review_trials = True
            return self.private_feedback

    def estimate(self, plan):
        model = self.recording_model
        seconds = sum(step["seconds"] + model["seconds_per_stage"] for step in plan)
        return int(model["bytes_per_second"] * seconds) + model["fixed_bytes"]

    def estimate_remaining(self, roster):
        state = self.state
        if not state["run"]:
            return 0
        model = scenarios.recording_model(len(roster.clients), self.rate)
        index = max(0, state["step_index"])
        seconds = sum(step["seconds"] + model["seconds_per_stage"] for step in state["plan"][index:])
        if state["phase"] in ACTIVE_PHASES:
            seconds -= min(state["step_seconds"], (unix_now() - self.phase_ms) / 1000)
        return int(seconds * model["bytes_per_second"]) + model["fixed_bytes"]

    def commit_join(self, previous, roster, request, overrides, acks, seen, recorders):
        t.activate(roster)
        self.recording_model = scenarios.recording_model(len(roster.clients), self.rate)
        self.join_overrides = overrides
        self.seen.update(seen)
        state = self.state
        if not state["run"]:
            return
        joined = sorted(roster.clients.keys() - previous.clients.keys())
        self.acks.update(acks)
        self.open_recorders.update(recorders)
        self.committed_recorders.update({node: request["id"] for node in recorders})
        rules = scenarios.resolve_rules(state["rules"], roster, overrides)
        self.state = state | {"rules": rules}
        stamp = request["joined_ms"]
        if self.policy_history:
            self.policy_history[-1]["until"] = stamp
        self.policy_history.append({"state": self.state, "applied_ms": stamp, "until": None})
        stored = self.store.run(state["run"])["config"]
        change = {"time_ms": stamp, "added": joined, "topology_version": roster.version,
                  "step_id": state["step_id"], "revision": state["revision"], "rules": rules,
                  "overrides": {client: overrides[client] for client in joined if client in overrides}}
        self.store.update_config(state["run"], {"topology": roster.view(), "topology_changes":
            [*stored.get("topology_changes", []), change]})
        self.run_joins.append(change)
        self.store.record(state["run"], [change | {"kind": "join", "node": "controller",
            "phase": state["phase"], "outcome": "joined"}])

    def failed_join(self, request, recorders):
        state = self.state
        if not state["run"] or request.get("status") != "staging":
            return
        self.store.record(state["run"], [{"time_ms": unix_now(), "kind": "join", "node": "controller",
            "step_id": state["step_id"], "phase": state["phase"], "outcome": "failed",
            "candidate_recorders": sorted(recorders)}])

    def start(self, config, *, trial=None, diagnostic=False):
        presets = self.presets() if "preset" in config else []
        with self.lock:
            return self.start_locked(config, presets, trial=trial, diagnostic=diagnostic)

    def preview(self, config):
        with self.lock:
            return comparison.schedule(config, self.estimate, self.store.remaining())

    def resume(self, key):
        with self.lock:
            run = self.store.run(key) if isinstance(key, str) and RUN_KEY.fullmatch(key) else None
            if not run or not run["config"].get("comparison") or run["config"].get("trial"):
                raise ValueError("Select a saved comparison.")
            saved = run["config"]["comparison"]
            cid = saved["id"]
            if saved["signature"] != comparison.identity():
                raise ValueError("The engine, roster or catalog changed. Start a new comparison.")
            records = self.store.comparison_history(cid)
            finished = {r["index"] for r in records if r["status"] == "complete"}
            index = next((i for i in range(saved["count"]) if i not in finished), None)
            if index is None:
                raise ValueError("Every batch is complete.")
            previous = set()
            for item in records:
                if item["index"] == index:
                    previous.update(comparison.key(row) for row in self.store.trial_events(item["id"], "tunnel")
                                    if comparison.valid(row))
            config = saved["definition"]
            info = self.preview(config)
            plan = comparison.prepare(info, index, previous, cid)
            return self.start_locked(config, [], prepared=plan)

    def start_locked(self, config, presets, *, trial=None, diagnostic=False, prepared=None):
        config = {key: value for key, value in config.items()
                  if key not in ("profile_evidence", "preset_kind", "historical_variant", "preset_version")}
        config = catalog.configure(config, presets)
        if "tunnel" in config:
            plan = prepared or comparison.prepare(self.preview(config))
        else:
            plan = scenarios.make_plan(config)
        if diagnostic:
            plan["name"] = "Feedback diagnostics"
        reference = config.get("reference")
        incident = next((item for item in catalog.research()["incidents"] if item["id"] == reference), None)
        if reference and incident is None:
            raise ValueError("Choose a historical reference from the guide.")
        snapshot = config.get("snapshot")
        if snapshot is not None and incident and (type(snapshot) is not int or not 0 <= snapshot < len(incident["steps"])):
            raise ValueError("Choose a historical condition from the source.")
        needed = self.estimate(plan["plan"])
        if "comparison" in plan:
            duration = max(plan["seconds"], 3 * plan["tunnel"]["trials"] + 1)
            needed = self.estimate([{"seconds": duration} for _ in plan["plan"]])
        free = self.store.remaining()
        with self.lock:
            if self.state["run"]:
                raise ValueError("An experiment is already active.")
            if self.expansion.pending():
                raise ValueError("Finish or cancel the pending provider addition before starting.")
            missing = set(t.NODE_NAMES) - set(self.available_nodes())
            if missing:
                raise ValueError("Waiting for " + ", ".join(sorted(missing)) + ".")
            if min(free, self.store.remaining(check_disk=False)) < needed:
                raise BudgetError(f"Allow about {needed // MIB} MiB for every stage. Shorten the run or free recording space.")
            self.pending_comparison = None
            self.comparison_notice = ""
            self.open_recorders.clear()
            self.joining_recorders.clear()
            self.committed_recorders.clear()
            self.closed_recorders.clear()
            self.reported_recorders.clear()
            self.broken.clear()
            self.store.packet_error = None
            self.policy_history = []
            self.packet_steps = ()
            self.join_overrides = {}
            self.run_joins = []
            state = {
                **plan, "format": 3, "run": uuid.uuid4().hex[:16], "revision": 0, "phase": "arming",
                "rate_kbit": self.rate, "requested_ms": unix_now(), "step_index": -1,
                "rules": [], "reference": reference, "preset": config.get("preset"),
                "preset_version": config.get("preset_version"), "snapshot": config.get("snapshot"),
                "trial": bool(trial), "diagnostic": diagnostic, "estimated_bytes": needed, "step_id": "arming",
            }
            if incident:
                state["historical_variant"] = config.get("preset_kind") != "historical"
                state["evidence_mode"] = incident["evidence_mode"]
            if config.get("profile_evidence"):
                state["profile_evidence"] = config["profile_evidence"]
            if trial:
                state["trial_clients"] = scenarios.expand_clients(config.get("trial_selectors", ["provider:a"]))
            topology = t.topology()
            if "tunnel" in state:
                tunnels.new_secret()
            self.store.create(state | {"topology": topology, "initial_topology": topology,
                                       "topology_changes": []} | ({"trial_key": trial} if trial else {}))
            self.state = state
            self.packet_run = state["run"]
            if not trial:
                self.last_run = state["run"]
            self.advance("arming")
            return dict(self.state)

    def advance(self, phase, step=None, index=None):
        self.phase_ms = unix_now()
        self.acks = {}
        if step is None:
            step = {"id": phase, "label": phase.title(), "seconds": 0, "rules": []}
        rules = scenarios.resolve_rules(step["rules"], overrides=self.join_overrides)
        if self.policy_history:
            self.policy_history[-1]["until"] = self.phase_ms
        self.state = self.state | {
            "phase": phase, "revision": self.state["revision"] + 1, "requested_ms": self.phase_ms,
            "step_id": step["id"], "step_label": step["label"], "step_seconds": step["seconds"],
            "step_index": index if index is not None else self.state["step_index"], "rules": rules,
        }
        self.policy_history.append({"state": self.state, "applied_ms": None, "until": None})
        self.packet_steps = (*self.packet_steps, (self.phase_ms, phase, step["id"], self.state["revision"]))
        self.store.record(self.state["run"], [{
            "kind": "change", "time_ms": self.phase_ms, "node": "controller", "phase": phase,
            "scenario": self.state["scenario"], "scope": self.state["scope"], "outcome": phase,
            "revision": self.state["revision"], "step_id": step["id"], "step_label": step["label"],
            "rules": rules,
        }])

    def next_step(self, index=None):
        if index is None:
            index = self.state["step_index"] + 1
        steps = self.state["plan"]
        if index >= len(steps):
            self.advance("draining")
            return
        step = steps[index]
        phase = step["id"] if step["id"] in ("baseline", "recovery") else "experiment"
        self.advance(phase, step, index)

    def revise(self, payload):
        state = self.state
        if state["phase"] != "experiment" or state["auto"] or state.get("trial") or state.get("sequence"):
            raise ValueError("Live edits are available in a manual experiment.")
        if len(state["steps"]) >= scenarios.MAX_STEPS:
            raise ValueError("This experiment has reached the limit on steps.")
        if "rules" not in payload:
            raise ValueError("Supply the selections for the next step.")
        index = state["step_index"] + 1
        step = {"id": f"step-{len(state['steps']) + 1}",
                "label": scenarios.label(payload.get("label"), "Manual change"),
                "seconds": scenarios.duration(payload.get("seconds", state["seconds"])),
                "rules": scenarios.normalize_rules(payload["rules"])}
        plan = [*state["plan"][:index], step, *state["plan"][index:]]
        if self.estimate(plan[index:]) > self.store.remaining(check_disk=False):
            raise BudgetError("This step and the remaining recording need more space.")
        self.expansion.check_live_revision(step["rules"])
        extra = {scenarios.METHODS[rule["id"]].probe for rule in step["rules"]} - {None}
        changes = {"plan": plan, "steps": plan[1:-1], "total_steps": len(plan),
                   "extra_probes": sorted(set(state["extra_probes"]) | extra)}
        self.store.update_config(state["run"], changes)
        self.state = state | changes
        self.next_step(index)

    def action(self, action, expected_revision, payload=None):
        with self.lock:
            phase = self.state["phase"]
            if payload and payload.get("run") and payload["run"] != self.state.get("run"):
                raise ValueError("The active recording has changed")
            if type(expected_revision) is not int or self.state["revision"] != expected_revision:
                raise ValueError("The experiment has already advanced. Refresh its status.")
            if action == "stop" and phase in ("arming", "baseline", "experiment", "recovery"):
                if self.state.get("trial"):
                    self.problem("Comparison cancelled by the operator")
                if self.state.get("diagnostic"):
                    self.problem("Feedback recording ended before all scheduled probes")
                if self.state.get("tunnel"):
                    self.problem("Tunnel comparison stopped by the operator")
                self.advance("draining")
            elif self.state.get("tunnel"):
                raise ValueError("Tunnel stages advance automatically after the checks finish.")
            elif action in ("next", "apply") and phase in ("baseline", "experiment") and not self.state["steady"]:
                self.require_ack()
                self.next_step()
            elif action == "restore" and phase == "experiment":
                self.require_ack()
                self.next_step(len(self.state["plan"]) - 1)
            elif action == "revise":
                self.require_ack()
                self.revise(payload or {})
            else:
                raise ValueError("This action is unavailable in the current phase.")
            return dict(self.state)

    def require_ack(self):
        if len(self.acks) != len(t.NODE_NAMES) or self.broken:
            raise ValueError("Wait for all nodes to apply the current revision.")

    def accept_events(self, node, events):
        if not isinstance(events, list) or len(events) > 150:
            raise ValueError("Invalid node events.")
        with self.lock:
            if node not in t.NODE_NAMES:
                # Pending nodes send readiness via /ack. Their probe and health
                # events belong to the run only after the join commits.
                return
            run = self.state["run"]
            buffer = []
            for event in events:
                if not isinstance(event, dict) or not run or event.get("run") != run:
                    continue
                if event.get("kind") == "capture":
                    if event.get("capture_staging", "") != self.committed_recorders.get(node, ""):
                        continue
                    event = {key: value for key, value in event.items() if key != "capture_staging"}
                    self.reported_recorders[node] = event
                    if event.get("outcome") != "closed" or event.get("kernel_drops") != 0:
                        self.problem(f"{node}: recording health {event.get('outcome')}, kernel drops {event.get('kernel_drops')}")
                if event.get("kind") == "fault":
                    self.problem(f"{node}: {event.get('detail', 'node error')}")
                buffer.append(event | {"node": node})
        if buffer:
            self.store.record(run, buffer)

    def recorder_open(self, run, node, staging=""):
        with self.lock:
            if run != self.state["run"]:
                raise ValueError("Recorder belongs to another run")
            stage = self.expansion
            if (staging and staging == stage.staged_id() and self.state["phase"] in ACTIVE_PHASES
                    and node in stage.staged.capture_nodes and node not in t.CAPTURE_NODES
                    and node not in stage.stage_recorders):
                stage.stage_recorders.add(node)
                self.joining_recorders.add((node, staging))
                return
            if (self.state["phase"] != "arming" or staging or node not in t.CAPTURE_NODES
                    or node in self.open_recorders):
                raise ValueError("Recorder is not expected")
            self.open_recorders.add(node)

    def recorder_end(self, run, node, error, staging=""):
        with self.lock:
            if self.state["run"] == run:
                self.joining_recorders.discard((node, staging))
                if staging and self.committed_recorders.get(node) != staging:
                    if staging == self.expansion.staged_id():
                        self.expansion.stage_recorders.discard(node)
                    return
                if node not in t.CAPTURE_NODES:
                    self.expansion.stage_recorders.discard(node)
                    return
                self.closed_recorders.add(node)
                if error:
                    self.problem(f"{node}: {error}")
                elif self.state["phase"] not in ("finalizing", "draining"):
                    self.problem(f"{node}: capture closed before finalization")

    def verdict(self, run, packet):
        if (packet.get("node") != "gateway" or packet.get("interface") != "transit"
                or packet.get("direction") != "ingress" or not packet.get("from_client")):
            return None
        with self.lock:
            stamp = packet["time_ms"]
            policy = next((p for p in reversed(self.policy_history) if p["applied_ms"] is not None
                           and p["applied_ms"] <= stamp and (p["until"] is None or stamp < p["until"])), None)
            if not policy or policy["state"]["run"] != run:
                return None
            state = policy["state"]
            allowed = {"ip", *GATEWAY_MATCHES}
            rules = [rule for rule in state["rules"] if rule["id"] in allowed and rule["site"] == packet.get("site")
                     and packet["client"] in rule["clients"]]
            # Destination routing runs before the forwarding chain.
            chosen = next((r for r in rules if r["id"] == "ip"), None)
            transport = "udp" if packet["stage"] == "UDP request" else "tcp"
            if not chosen:
                chosen = next((r for r in rules if any(
                    p == transport and (port is None or packet["destination_port"] == port)
                    for p, port in GATEWAY_MATCHES.get(r["id"], ())
                )), None)
            if not chosen:
                return None
            key = chosen["id"]
            return packet | {
                "uid": f"{run}:gateway:{state['revision']}:{packet['flow']}:denied",
                "kind": "decision", "protocol": "IP" if key == "ip" else transport.upper(),
                "phase": state["phase"], "step_id": state["step_id"], "revision": state["revision"],
                "rule_id": key, "method": "address restriction" if key == "ip" else scenarios.METHODS[key].label,
                "outcome": "blocked", "detail": "Ingress packet matched an acknowledged local gateway policy",
            }

    def label_packet(self, run, packet):
        if run != self.packet_run:
            return {}
        for start, phase, step, revision in reversed(self.packet_steps):
            if packet["time_ms"] >= start:
                return {"phase": phase, "step_id": step, "revision": revision}
        return {}

    def tick(self):
        with self.lock:
            self.expansion.tick()
            state = self.state
            phase = state["phase"]
            if phase == "idle":
                if self.pending_comparison:
                    previous, self.pending_comparison = self.pending_comparison, None
                    try:
                        self.resume(previous)
                    except (ValueError, OSError, sqlite3.Error) as exc:
                        self.comparison_notice = "Paused before next batch. " + str(exc)
                return
            elapsed = (unix_now() - self.phase_ms) / 1000
            complete_ack = len(self.acks) == len(t.NODE_NAMES)
            phase_wait = state["step_seconds"]
            if phase == "arming":
                if self.broken or elapsed > 9:
                    self.problem("Arming did not complete for every recorder and node")
                    self.advance("draining")
                elif complete_ack and set(t.CAPTURE_NODES) == self.open_recorders:
                    self.next_step()
                return
            if phase == "draining":
                if elapsed >= 1.8:
                    self.advance("finalizing")
                return
            if phase == "finalizing":
                if self.store.packet_error:
                    self.problem(self.store.packet_error)
                finished = (not self.joining_recorders and
                            set(t.CAPTURE_NODES) == set(self.reported_recorders) == self.closed_recorders)
                if (finished and complete_ack and not self.store.packet_pending()) or elapsed >= 9:
                    if not finished or not complete_ack:
                        self.problem("Missing capture finalization or node acknowledgement")
                    if self.store.packet_pending():
                        self.problem("Packet index did not finish")
                    if self.closed_recorders != set(t.CAPTURE_NODES):
                        self.problem("Capture files may need offline recovery")
                    if "tunnel" in state and not self.broken:
                        rows = self.store.trial_events(state["run"], "tunnel")
                        counts = comparison.summarize(state, rows)
                        if counts["valid"] != counts["planned"]:
                            self.problem("Missing repetitions or network state changed during measurement")
                        if state["comparison"]["signature"] != comparison.identity():
                            self.problem("Network roster changed during comparison")
                    self.store.finish(state["run"], "incomplete" if self.broken else "complete",
                                      " · ".join(self.broken))
                    if "tunnel" in state:
                        tunnels.SECRET.unlink(missing_ok=True)
                        record = state["comparison"]
                        if not self.broken and record["index"]+1 < record["count"]:
                            self.pending_comparison = state["run"]
                    self.state = EMPTY
                    self.acks = {}
                return
            if self.store.packet_error:
                self.problem(self.store.packet_error)
            if self.broken or (elapsed >= 8 and not complete_ack) or len(self.available_nodes(6500)) != len(t.NODE_NAMES):
                if not self.broken:
                    self.problem("A node did not report its state")
                self.advance("draining")
            elif self.store.remaining(check_disk=False) < 12 * MIB:
                self.problem("Recording stopped before reaching the storage limit")
                self.advance("draining")
            elif complete_ack and (state["auto"] or state["steady"] or phase == "recovery"):
                applied = max(message["time_ms"] for message in self.acks.values())
                waited = (unix_now() - max(self.phase_ms, applied)) / 1000
                if waited >= phase_wait:
                    if state.get("comparison"):
                        required = comparison.expected(state, state["step_id"])
                        done = {comparison.key(r) for r in self.store.trial_events(state["run"], "tunnel")
                                if r["step_id"] == state["step_id"] and comparison.valid(r)}
                        if required - done and waited < max(phase_wait, 3 * state["tunnel"]["trials"] + 1):
                            return
                    self.next_step()
            elif elapsed > 600:
                self.advance("draining")

    def remove_expired_trial(self, key):
        with self.lock:
            run = self.store.run(key)
            if not run or not run["config"].get("trial"):
                return True
            if self.state["run"] == key or key in self.exports:
                return False
            self.store.remove(key)
            return True

    def status(self):
        free = self.store.remaining()
        with self.lock:
            private_trial = bool(self.state.get("trial")) and self.feedback is None
            return {
                "state": dict(EMPTY if private_trial else self.state), "nodes": self.available_nodes(),
                "review_busy": private_trial,
                "acks": [] if private_trial else list(self.acks.values()),
                "recorders": [] if private_trial else sorted(self.open_recorders),
                "quota_bytes": self.store.quota, "free_bytes": free,
                "recording_model": self.recording_model,
                "topology_version": self.expansion.roster.version,
                "joins": list(self.run_joins) if self.state["run"] else [],
                "comparison_notice": self.comparison_notice,
                "pending_comparison": self.pending_comparison,
                "notes": [] if private_trial else list(self.broken), "last_run": self.last_run,
            }


class BoundedThreads(socketserver.ThreadingMixIn):
    daemon_threads = True
    workers = 24

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(self.workers)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        self.slots.acquire()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class UnixServer(BoundedThreads, socketserver.UnixStreamServer):
    request_queue_size = 64


class CaptureServer(UnixServer):
    workers = 200
    request_queue_size = 220


class DashboardServer(BoundedThreads, http.server.HTTPServer):
    workers = 16
    request_queue_size = 32


class CaptureHandler(socketserver.StreamRequestHandler):
    def handle(self):
        coordinator = self.server.coordinator
        run = node = staging = ""
        registered = False
        error = ""
        try:
            data = json.loads(self.rfile.readline(4096))
            run, node = data["run"], data["node"]
            staging = data.get("staging", "")
            coordinator.recorder_open(run, node, staging)
            registered = True
            recorder = Recording(coordinator.store, run, node, data.get("interfaces", {}), staging)
            recorder.packet_label = lambda packet: coordinator.label_packet(run, packet)
            recorder.on_packet = lambda packet: coordinator.verdict(run, packet)
            recorder.record(self.rfile)
        except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
            error = str(exc)[:240]
        finally:
            if registered:
                coordinator.recorder_end(run, node, error, staging)


def split_url(url):
    parsed = urllib.parse.urlsplit(url)
    return parsed.path, dict(urllib.parse.parse_qsl(parsed.query, max_num_fields=24))


def bounded_json(handler, size=128 * 1024):
    length = int(handler.headers.get("Content-Length", 0))
    if not 0 < length <= size or handler.headers.get_content_type() != "application/json":
        raise ValueError("Provide a JSON object within the request limit.")
    obj = json.loads(handler.rfile.read(length))
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object.")
    return obj


class QuietHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def reply(self, data, status=200):
        body = json.dumps(data, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def serve(self, method):
        try:
            method()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (ValueError, KeyError) as exc:
            self.reply({"error": str(exc).strip("'")}, 409)
        except (OSError, sqlite3.Error) as exc:
            print(f"Controller: {exc}", flush=True)
            self.reply({"error": "The local evidence store could not finish the request."}, 503)


class InternalHTTP(QuietHandler):
    def address_string(self):
        return "local"

    def do_GET(self):
        self.serve(self.get)

    def do_POST(self):
        self.serve(self.post)

    def get(self):
        path, args = split_url(self.path)
        if path != "/state" or not args.get("node"):
            self.reply({"error": "Unrecognized node"}, 404)
            return
        self.reply(self.server.coordinator.read(args["node"], args.get("layout")))

    def post(self):
        coordinator = self.server.coordinator
        message = bounded_json(self)
        if self.path == "/ack":
            coordinator.acknowledge(message)
        elif self.path == "/events":
            coordinator.accept_events(message["node"], message["events"])
        else:
            self.reply({"error": "Unknown node operation"}, 404)
            return
        self.reply({"ok": True})


class DashboardHTTP(QuietHandler):
    def allowed_origin(self):
        raw = self.headers.get("Host", "")
        host = raw.split(":", 1)[0].lower()
        origin = self.headers.get("Origin")
        return host in ("127.0.0.1", "localhost") and origin in (None, f"http://{raw}")

    def do_GET(self):
        if not self.allowed_origin():
            self.reply({"error": "Open the loopback dashboard address"}, 403)
            return
        self.serve(self.get)

    def do_POST(self):
        if not self.allowed_origin():
            self.reply({"error": "Open the loopback dashboard address"}, 403)
            return
        self.serve(self.post)

    def get(self):
        path, args = split_url(self.path)
        control = self.server.coordinator
        store = control.store
        if path == "/api/topology":
            with control.lock:
                self.reply(t.topology() | {"feedback_review": control.feedback is not None})
        elif path == "/api/providers":
            from volunteer import networks
            with control.lock:
                self.reply(networks.catalog() | control.expansion.view())
        elif path == "/api/providers/status":
            with control.lock:
                self.reply(control.expansion.view())
        elif path == "/api/status":
            self.reply(control.status())
        elif path == "/api/catalog":
            self.reply(catalog.research())
        elif path == "/api/extensions":
            from .extensions import views
            view = views()
            self.reply(dict(models=view["models"], examples=view["examples"], comparisons=view["comparisons"],
                            panels=[{"id":p["id"],"title":p["title"]} for p in view["panels"]]))
        elif path == "/api/review-index":
            from .access import source_index
            self.reply(source_index(args))
        elif path == "/api/access-methods":
            from .access import research
            self.reply(research())
        elif path == "/api/provider-evidence":
            from .provider_profiles import evidence
            self.reply(evidence())
        elif path == "/api/presets":
            self.reply({"presets": control.presets()})
        elif path == "/api/comparisons":
            start = max(0, int(args.get("offset", 0)))
            rows = store.comparisons(start=start,limit=31)
            self.reply(dict(items=[public_run(r) for r in rows[:30]], more=len(rows)>30))
        elif path == "/api/runs":
            self.reply([public_run(run) for run in store.list_runs(include_trials=bool(control.feedback))])
        elif path == "/api/feedback" and control.feedback:
            self.reply(control.feedback.status())
        elif path == "/api/feedback/report" and control.feedback:
            self.reply(control.feedback.report(args.get("id")))
        elif path == "/api/references":
            items = {}
            directories = (PROJECT.parent / "bundled-evidence", store.root / "references")
            for directory in directories:
                for file in sorted(directory.glob("*.json")):
                    try:
                        if file.stat().st_size > 128 * 1024:
                            continue
                        item = json.loads(file.read_text())
                        if item.get("schema") == "filtering-evidence/v1" and item.get("origin") == "public":
                            items[item["id"]] = item
                    except (OSError, ValueError, AttributeError, KeyError):
                        continue
            references = list(items.values())
            if "limit" in args or "offset" in args:
                offset = max(0, int(args.get("offset", 0)))
                limit = min(250, max(1, int(args.get("limit", 80))))
                self.reply({"items": references[offset:offset + limit], "total": len(references)})
            else:
                self.reply(references[:250])
        elif path.startswith("/api/runs/"):
            _, _, _, key, *parts = path.split("/")
            run = RUN_KEY.fullmatch(key) and store.run(key)
            if not run or (run["config"].get("trial") and control.feedback is None):
                self.reply({"error": "No such run"}, 404)
            elif len(parts)==2 and parts[0]=="panels" and run["config"].get("tunnel") and not run["config"].get("trial"):
                self.panel(run, parts[1])
            elif parts == ["series"] and run["config"].get("comparison") and not run["config"].get("trial"):
                self.reply(comparison.series_summary(store,run))
            elif parts == ["comparison"] and run["config"].get("tunnel") and not run["config"].get("trial"):
                rows = store.trial_events(key,"tunnel")
                summary = comparison.summarize(run["config"],rows)
                group = run["config"].get("comparison")
                summary["runs"] = store.comparison_history(group["id"]) if group else [
                    dict(id=run["id"],status=run["status"],index=0)]
                self.reply(dict(record=public_run(run), summary=summary))
            elif parts == ["events"]:
                self.reply(store.events(key, args))
            elif parts == ["trace"]:
                self.reply(store.trace(key, args))
            elif parts == ["summary"]:
                self.reply(store.summary(key, args))
            elif parts == ["latest"]:
                self.reply(store.latest_probes(key, args))
            elif parts == ["manifest"]:
                self.reply(public_manifest(store.manifest(key)))
            elif parts == ["export"]:
                self.export(run)
            else:
                self.reply({"error": "Unknown run operation"}, 404)
        else:
            self.asset(path)

    def post(self):
        path, _ = split_url(self.path)
        control = self.server.coordinator
        if path.startswith("/api/review/"):
            self.review_action(control, path.rsplit("/", 1)[-1])
            return
        if path.startswith("/api/feedback/") and not control.feedback:
            self.reply({"error": "Report review is disabled"}, 404)
            return
        if path.startswith("/api/providers/"):
            self.provider_action(control, path)
            return
        if path == "/api/feedback/import":
            from volunteer.report import MAX_ZIP_BYTES
            length = int(self.headers.get("Content-Length", 0))
            if (self.headers.get_content_type() != "application/zip" or not 0 < length <= MAX_ZIP_BYTES
                    or self.headers.get("Transfer-Encoding")):
                raise ValueError("Choose a volunteer ZIP no larger than 64 KiB.")
            self.reply(control.feedback.ingest(self.rfile.read(length)), 201)
            return
        config = bounded_json(self, 64 * 1024 if path in ("/api/runs", "/api/action") else 4096)
        if path == "/api/models":
            from .extensions import simulate
            self.reply(simulate(config))
        elif path == "/api/comparisons/preview":
            self.reply(control.preview(config))
        elif path == "/api/comparisons/resume":
            self.reply(control.resume(config.get("run")),201)
        elif path == "/api/runs":
            self.reply(control.start(config), 201)
        elif path == "/api/diagnostics":
            if config:
                raise ValueError("Feedback diagnostics use the three built-in lab destinations.")
            self.reply(control.start({"scenario": "http", "scope": "all", "steady": True, "seconds": 10},
                                     diagnostic=True), 201)
        elif path == "/api/action":
            self.reply(control.action(config.get("action"), config.get("revision"), config))
        elif path == "/api/feedback/decision":
            self.reply(control.feedback.decide(config.get("job"), config.get("action")))
        elif path == "/api/feedback/rollback":
            self.reply(control.feedback.rollback(config.get("preset"), config.get("version")))
        elif path == "/api/remove":
            key = config.get("run", "")
            with control.lock:
                run = control.store.run(key) if isinstance(key, str) and RUN_KEY.fullmatch(key) else None
                if (not run or run["status"] == "active" or key in control.exports
                        or run["config"].get("trial") and control.feedback is None):
                    raise ValueError("Only a saved run that is not being exported can be removed.")
                control.store.remove(key)
            self.reply({"ok": True})
        else:
            self.reply({"error": "Unknown command"}, 404)

    def review_action(self, control, action):
        if not control.expansion.authorized(self.headers.get("Authorization")):
            self.reply({"error": "Use the authenticated local review command."}, 403)
            return
        if action == "import":
            from volunteer.report import MAX_ZIP_BYTES
            size = int(self.headers.get("Content-Length", 0))
            if (self.headers.get_content_type() != "application/zip" or not 0 < size <= MAX_ZIP_BYTES
                    or self.headers.get("Transfer-Encoding")):
                raise ValueError("Choose a volunteer ZIP up to 64 KiB.")
            manager = control.private_review()
            result = manager.ingest(self.rfile.read(size))
            control.private_review(enable=True)
            self.reply(result, 201)
            return
        if action not in ("status", "report", "captures", "capture", "resolve", "link", "corroborate", "decide", "rollback"):
            self.reply({"error": "Unknown review operation"}, 404)
            return
        data = bounded_json(self)
        manager = control.private_review()
        operations = {
            "status": lambda: manager.status(),
            "report": lambda: manager.report(data.get("id")),
            "captures": lambda: manager.captures(),
            "capture": lambda: manager.add_capture(data.get("manifest"), data.get("report")),
            "resolve": lambda: manager.resolve(data.get("report"), data.get("provider")),
            "link": lambda: manager.link(data.get("report"), data.get("primary")),
            "corroborate": lambda: manager.corroborate(data.get("report"), data.get("case")),
            "decide": lambda: manager.decide(data.get("job"), data.get("decision")),
            "rollback": lambda: manager.rollback(data.get("preset"), data.get("version")),
        }
        self.reply(operations[action]())

    def provider_action(self, control, path):
        manager = control.expansion
        payload = bounded_json(self, 8192)
        operation = path.rsplit("/", 1)[-1]
        with control.lock:
            if operation == "preview":
                self.reply(manager.preview(payload)[1])
            elif operation == "request":
                self.reply(manager.request(payload), 201)
            elif operation == "cancel":
                self.reply(manager.cancel(payload.get("id")))
            elif operation in ("poll", "provisioned", "failed", "cleaned", "heartbeat"):
                if not manager.authorized(self.headers.get("Authorization")):
                    self.reply({"error": "Connect the local host launcher."}, 403)
                    return
                if operation == "poll":
                    self.reply(manager.poll(payload.get("id")))
                elif operation == "provisioned":
                    self.reply(manager.provisioned(payload.get("id")))
                elif operation == "cleaned":
                    self.reply(manager.cleaned(payload.get("id")))
                elif operation == "heartbeat":
                    self.reply(manager.heartbeat())
                else:
                    self.reply(manager.fail(payload.get("id"), payload.get("reason")))
            else:
                self.reply({"error": "Unknown provider operation"}, 404)

    def panel(self,run,name):
        from .extensions import views
        panel = next((p for p in views()["panels"] if p["id"]==name),None)
        if not panel:
            raise ValueError("Panel unavailable")
        events=self.server.coordinator.store.trial_events(run["id"],"tunnel")
        summary=comparison.summarize(run["config"],events)
        data = json.dumps(summary,ensure_ascii=True).replace("<",r"\u003c")
        body=panel["html"].replace("__AGGREGATE_JSON__",data).encode()
        self.send_response(200)
        self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "sandbox allow-scripts; default-src 'none'; "
                         "frame-ancestors 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "base-uri 'none'; form-action 'none'; connect-src 'none'")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def asset(self, path):
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
            "/guide.js": ("guide.js", "text/javascript; charset=utf-8"),
            "/access.js": ("access.js", "text/javascript; charset=utf-8"),
            "/access.css": ("access.css", "text/css; charset=utf-8"),
            "/tunnels.js": ("tunnels.js", "text/javascript; charset=utf-8"),
            "/tunnels.css": ("tunnels.css", "text/css; charset=utf-8"),
            "/experiments.js": ("experiments.js", "text/javascript; charset=utf-8"),
            "/providers.js": ("providers.js", "text/javascript; charset=utf-8"),
            "/feedback.js": ("feedback.js", "text/javascript; charset=utf-8"),
            "/research.css": ("research.css", "text/css; charset=utf-8"),
        }
        folder = PROJECT / "dashboard"
        if path in ("/research/iran-provider-results.csv", "/research/iran-event-windows.csv",
                    "/research/iran-samples.md", "/research/iran-results.md"):
            folder = PROJECT.parent / "evidence" / "access-methods"
            kind = "text/csv" if path.endswith(".csv") else "text/plain"
            assets[path] = (path.rsplit("/", 1)[1], kind + "; charset=utf-8")
        if path not in assets or not (folder / assets[path][0]).is_file():
            self.reply({"error": "Not found"}, 404)
            return
        name, kind = assets[path]
        body = (folder / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def export(self, run):
        control = self.server.coordinator
        store, key = control.store, run["id"]
        with control.lock:
            if run["status"] == "active" or key in control.exports or not store.run(key):
                raise ValueError("This experiment is still active or is being exported.")
            control.exports.add(key)
        try:
            diagnostic = run["config"].get("diagnostic", False)
            filename = "filtering-feedback" if diagnostic else "filtering-lab"
            compression = zipfile.ZIP_DEFLATED if diagnostic else zipfile.ZIP_STORED
            manifest = public_manifest(store.manifest(key))
            files = store.export_captures(key, manifest)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}-{key}.zip"')
            self.end_headers()
            archive = zipfile.ZipFile(self.wfile, "w", compression=compression, allowZip64=True)
            try:
                archive.writestr("manifest.json", json.dumps(manifest, indent=2))
                if run["config"].get("tunnel"):
                    counts = comparison.summarize(run["config"], store.trial_events(key, "tunnel"))
                    archive.writestr("comparison.json", json.dumps(counts, indent=2))
                if diagnostic:
                    archive.writestr("summary.json", json.dumps(store.summary(key), indent=2))
                with archive.open("events.jsonl", "w") as stream:
                    store.export_events(key, stream)
                for path, digest in files:
                    checksum = hashlib.sha256()
                    with path.open("rb") as source, archive.open(f"captures/{path.name}", "w") as dest:
                        while block := source.read(65536):
                            checksum.update(block)
                            dest.write(block)
                    if digest and digest != checksum.hexdigest():
                        raise ValueError("Capture checksum changed during export")
                archive.close()
            except Exception:
                # The HTTP stream is already open. Do not seal a partial ZIP or append a JSON response.
                archive.fp = None
                self.close_connection = True
                print("Recording export interrupted before ZIP finalization.", flush=True)
                return
        finally:
            with control.lock:
                control.exports.discard(key)


def public_run(record):
    return record | {"config": {key: value for key, value in record["config"].items() if key != "trial_key"}}


def public_manifest(manifest):
    return manifest | {"run": public_run(manifest["run"])}


def run():
    isolate_namespace(dashboard=True)
    remove_default_routes()
    quota_mib = int(os.environ.get("LAB_RECORDING_MIB", 2048))
    rate = int(os.environ.get("LAB_RATE_KBIT", 500))
    if not 64 <= quota_mib <= 65536 or not 240 <= rate <= 2000:
        raise SystemExit("Use 64–65536 LAB_RECORDING_MIB and 240–2000 LAB_RATE_KBIT.")
    CONTROL.mkdir(exist_ok=True)
    CONTROL.chmod(0o700)
    tunnels.SECRET.unlink(missing_ok=True)
    prepare_certificates()
    control = Coordinator(Store(ROOT, quota_mib * MIB), rate)
    review_enabled = os.environ.get("LAB_FEEDBACK_REVIEW") == "1"
    feedback_dir = ROOT / "private-feedback"
    if review_enabled or (feedback_dir / "feedback.sqlite").is_file():
        control.private_feedback = Feedback(feedback_dir, control)
    if review_enabled:
        control.feedback = control.private_feedback
    control.review_trials = review_enabled or (feedback_dir / "local-review").is_file()
    SOCKET.unlink(missing_ok=True)
    capture_socket = CONTROL / "capture.sock"
    capture_socket.unlink(missing_ok=True)

    def stop(*_):
        control.running = False

    def run_feedback():
        while control.running:
            try:
                if control.private_feedback is not None:
                    if control.review_trials:
                        control.private_feedback.tick()
                    else:
                        control.private_feedback.purge()
            except (OSError, sqlite3.Error) as exc:
                print(f"Local feedback store unavailable ({type(exc).__name__})", flush=True)
            time.sleep(.9 if control.review_trials else 3)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    with UnixServer(str(SOCKET), InternalHTTP) as nodes, \
            CaptureServer(str(capture_socket), CaptureHandler) as captures, \
            DashboardServer(("0.0.0.0", 8080), DashboardHTTP) as dashboard:
        for server in (nodes, captures, dashboard):
            server.coordinator = control
            threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=run_feedback, daemon=True).start()
        print("Filtering lab controller ready", flush=True)
        while control.running:
            try:
                control.store.remaining()
                control.tick()
            except (OSError, sqlite3.Error) as exc:
                print(f"Controller could not save progress: {exc}", flush=True)
                control.problem("Evidence store unavailable")
            time.sleep(.16)
        for server in (nodes, captures, dashboard):
            server.shutdown()
