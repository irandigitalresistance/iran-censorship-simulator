"""Plan, stage and commit changes to the running lab's provider roster."""

import hmac
import json
import os
import re
import secrets
import time

from . import scenarios, topology as t
from .common import atomic_json, unix_now

REQUEST_ID = re.compile(r"[a-f0-9]{24}", re.ASCII)
ACTIVE_PHASES = ("baseline", "experiment", "recovery")
PENDING = ("queued", "provisioning", "staging")
FAILURES = {
    "docker": "Docker could not start or connect the requested lab services.",
    "readiness": "The new routes, rules or recorders did not become ready in time.",
    "budget": "There is insufficient recording space for the larger experiment.",
    "stale": "The provider selection changed. Prepare a new request.",
    "phase": "The requested change conflicts with the current experiment.",
}


def load_layout(root):
    path = root / "layout.json"
    if not path.exists():
        return t.DEFAULT, []
    data = json.loads(path.read_text())
    return t.Roster(data["roster"]), data["requests"]


def launcher_key(root):
    path = root / ".launcher-key"
    if not path.exists():
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "w") as stream:
                stream.write(secrets.token_hex(32) + "\n")
    return path.read_text().strip()


class Expansion:
    def __init__(self, control):
        self.control = control
        self.roster, self.requests = load_layout(control.store.root)
        t.activate(self.roster)
        self.staged = None
        self.staged_at = 0
        self.stage_acks = {}
        self.stage_recorders = set()
        self.stage_seen = {}
        self.host_seen = 0
        self.key = launcher_key(control.store.root)
        self.recheck = False
        for request in self.requests:
            if request["status"] == "staging":
                request["status"] = "provisioning"
                self.recheck = True
        if self.recheck:
            self.save()

    def save(self):
        atomic_json(self.control.store.root / "layout.json",
                    {"roster": self.roster.data(), "requests": self.requests[-20:]})

    def authorized(self, value):
        try:
            return isinstance(value, str) and hmac.compare_digest(self.key, value.removeprefix("Bearer "))
        except TypeError:
            return False

    def pending(self):
        return next((row for row in reversed(self.requests) if row["status"] in PENDING), None)

    def needs_cleanup(self):
        return next((row for row in self.requests if row.get("cleanup_needed")), None)

    def staged_id(self):
        row = self.pending()
        return row["id"] if self.staged and row else ""

    def view(self):
        status = list(reversed(self.requests[-6:]))
        return {"launcher": time.monotonic() - self.host_seen < 5,
                "roster_version": self.roster.version, "requests": status}

    def candidate_overrides(self, candidate, selection):
        skips = selection.get("skip", [])
        added = candidate.clients.keys() - self.roster.clients.keys()
        return self.control.join_overrides | {client: skips for client in added if skips}

    def validate_remaining(self, candidate, overrides):
        state = self.control.state
        for step in state["plan"][max(0, state["step_index"]):]:
            scenarios.resolve_rules(step["rules"], candidate, overrides)

    def preview(self, selection):
        if not isinstance(selection, dict) or set(selection) - {
            "provider", "locations", "replace", "timing", "skip", "version",
        }:
            raise ValueError("Invalid provider selection.")
        replace = selection.get("replace")
        timing = selection.get("timing", "now")
        if timing not in ("now", "next") or (replace is not None and not isinstance(replace, str)):
            raise ValueError("Choose when the provider should join.")
        if replace and timing == "now" and self.control.state["run"]:
            raise ValueError("Schedule a provider replacement for the next experiment.")
        skips = selection.get("skip", [])
        if (not isinstance(skips, list) or not all(isinstance(item, str) and
                (item == "all" or item in scenarios.METHODS) for item in skips)):
            raise ValueError("Choose valid methods to exclude for the new clients.")
        if skips and (timing != "now" or not self.control.state["run"]):
            raise ValueError("Use join overrides during a running experiment.")
        if selection.get("version", self.roster.version) != self.roster.version:
            raise ValueError("The provider list changed. Refresh the resource preview.")
        candidate = self.roster.change(selection.get("provider"), selection.get("locations", []), replace)
        added = candidate.clients.keys() - self.roster.clients.keys()
        state = self.control.state
        if state["run"] and timing == "now" and state.get("diagnostic"):
            raise ValueError("Schedule this change after the feedback ZIP is recorded.")
        if timing == "now" and state.get("trial"):
            raise ValueError("Schedule this change after the local evidence comparison.")
        inherited, bytes_needed = [], 0
        if state["run"] and timing == "now":
            overrides = self.candidate_overrides(candidate, selection)
            self.validate_remaining(candidate, overrides)
            rules = scenarios.resolve_rules(state["rules"], candidate, overrides)
            inherited = [rule["id"] for rule in rules if added.intersection(rule["clients"])]
            bytes_needed = self.control.estimate_remaining(candidate)
        after, before = t.capacity(candidate), t.capacity(self.roster)
        default_model = scenarios.recording_model(len(candidate.clients), self.control.rate)
        example = int(default_model["bytes_per_second"] * 3 * (30 + default_model["seconds_per_stage"]))
        return candidate, {
            "before": before, "after": after,
            "added": {field: round(after[field] - before[field], 2) for field in after},
            "recording_bytes": bytes_needed, "recording_free": self.control.store.remaining(),
            "example_bytes": example + default_model["fixed_bytes"],
            "inherits": list(dict.fromkeys(inherited)), "version": self.roster.version,
        }

    def request(self, selection):
        if self.pending() or self.needs_cleanup():
            raise ValueError("Finish or cancel the pending provider addition first.")
        _, preview = self.preview(selection)
        if preview["recording_bytes"] > preview["recording_free"]:
            raise ValueError(FAILURES["budget"])
        row = {"id": secrets.token_hex(12), "status": "queued", "selection": selection,
               "base": self.roster.version, "created_ms": unix_now()}
        self.requests = [*self.requests[-19:], row]
        self.save()
        return row

    def find(self, key):
        if not isinstance(key, str) or not REQUEST_ID.fullmatch(key):
            raise ValueError("Choose a provider request.")
        for row in self.requests:
            if row["id"] == key:
                return row
        raise ValueError("That provider request is no longer available.")

    def cancel(self, key):
        row = self.find(key)
        if row["status"] != "queued":
            raise ValueError("Only a queued request can be cancelled.")
        row["status"] = "cancelled"
        self.save()
        return row

    def poll(self, key=None):
        if key is None:
            self.host_seen = time.monotonic()
        row = self.find(key) if key else self.needs_cleanup() or self.pending()
        if row is None or row["status"] not in PENDING:
            return {"request": row, "roster": self.roster.data()}
        state = self.control.state
        status = row["status"]
        if status == "queued":
            if state["run"] and (row["selection"].get("timing") == "next" or
                                 state["phase"] not in ACTIVE_PHASES or state.get("trial")):
                return {"request": row, "roster": self.roster.data()}
            try:
                candidate, estimate = self.preview(row["selection"] | {"version": row["base"]})
            except ValueError:
                return self.fail(row["id"], "phase")
            if estimate["recording_bytes"] > estimate["recording_free"]:
                return self.fail(row["id"], "budget")
            row.update(status="provisioning", candidate=candidate.data(),
                       run=state["run"], started_ms=unix_now())
            self.save()
        return {"request": row, "roster": self.roster.data()}

    def heartbeat(self):
        self.host_seen = time.monotonic()
        return {"ok": True}

    def provisioned(self, key):
        row = self.find(key)
        if row["status"] == "provisioning":
            candidate = t.Roster(row["candidate"])
            if self.control.state["run"]:
                try:
                    self.validate_remaining(candidate, self.candidate_overrides(candidate, row["selection"]))
                except ValueError:
                    return self.fail(key, "phase")["request"]
            self.staged = candidate
            self.staged_at = time.monotonic()
            self.stage_acks.clear()
            self.stage_recorders.clear()
            self.stage_seen.clear()
            row["status"] = "staging"
            self.save()
        return row

    def fail(self, key, reason):
        row = self.find(key)
        if row["status"] in PENDING:
            self.control.failed_join(row, self.stage_recorders)
            self.stage_acks.clear()
            self.stage_recorders.clear()
            self.stage_seen.clear()
            self.staged = None
            row.update(status="failed", detail=FAILURES.get(reason, FAILURES["docker"]),
                       cleanup_needed="candidate" in row)
            self.save()
        return {"request": row, "roster": self.roster.data()}

    def cleaned(self, key):
        row = self.find(key)
        if row.get("cleanup_needed"):
            row["cleanup_needed"] = False
            self.save()
        return row

    def overrides(self):
        return self.candidate_overrides(self.staged, self.pending()["selection"])

    def check_live_revision(self, rules):
        if self.staged is not None:
            try:
                scenarios.resolve_rules(rules, self.staged, self.overrides())
            except ValueError:
                self.fail(self.staged_id(), "phase")

    def tick(self):
        if self.staged is None:
            return
        row = self.pending()
        state = self.control.state
        if state["run"] and state["phase"] not in ACTIVE_PHASES:
            return
        if time.monotonic() - self.staged_at > 22:
            self.fail(row["id"], "readiness")
            return
        current = (state["run"], state["revision"])
        if any(ack.get("error") for ack in self.stage_acks.values()):
            self.fail(row["id"], "readiness")
            return
        if not all(name in self.stage_acks and (
                self.stage_acks[name]["run"], self.stage_acks[name]["revision"]) == current
                for name in self.staged.nodes):
            return
        new_recorders = set(self.staged.capture_nodes) - set(self.roster.capture_nodes)
        if state["run"] and (not new_recorders <= self.stage_recorders or self.control.store.packet_error):
            return
        if state["run"] and self.control.estimate_remaining(self.staged) > self.control.store.remaining():
            self.fail(row["id"], "budget")
            return
        previous = self.roster
        overrides = self.overrides() if state["run"] else {}
        self.roster = self.staged
        row.update(status="complete", joined_ms=unix_now())
        self.save()
        self.control.commit_join(previous, self.roster, row, overrides, self.stage_acks, self.stage_seen,
                                 self.stage_recorders)
        self.staged = None
        self.stage_acks.clear()
        self.stage_recorders.clear()
        self.stage_seen.clear()
