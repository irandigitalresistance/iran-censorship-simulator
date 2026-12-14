"""Private volunteer imports and reproducible, isolated comparison runs."""

import hashlib
import hmac
import json
import os
import sqlite3
import statistics
import threading
import uuid
from collections import Counter
from datetime import date, timedelta

from volunteer.report import REPORT_ID, read_zip

from . import catalog, scenarios, topology as t
from .common import unix_now
from .store import BudgetError

RETENTION_MS = 30 * 24 * 60 * 60 * 1000
MAX_LIVE_REPORTS = 256
MAX_OPEN_JOBS = 9
TRIAL_CLIENTS = ["provider:a"]
METRICS = {
    "bandwidth": ("Delivered bandwidth", "kbit/s"),
    "latency": ("HTTPS response delay", "ms"),
    "recovery": ("Transfer interruption", "ms"),
}
MINIMUM_IMPROVEMENT = {"latency": 20, "bandwidth": 16, "recovery": 900}


def median(values):
    return round(statistics.median(values), 1) if values else None


def measured_range(values):
    if not values:
        return None
    center = median(values)
    return {"median": center, "variation": median([abs(value - center) for value in values]),
            "low": round(min(values), 1), "high": round(max(values), 1), "samples": len(values)}


def observations_disagree(metric, observation):
    return observation["high"] - observation["low"] > max(
        2 * MINIMUM_IMPROVEMENT[metric], .5 * observation["median"])


def improves(current, candidate, observed, tolerance):
    return current is not None and candidate is not None and observed is not None and (
        abs(current - observed) - abs(candidate - observed) >= tolerance)


def interval(attempt, first, second):
    start = None
    for event in attempt.get("events", ()):
        if event["event"] == first:
            start = event["offset_ms"]
        elif start is not None and event["event"] == second:
            return event["offset_ms"] - start
    return None


def report_metrics(report):
    values = {key: [] for key in METRICS}
    controls = any(a["check"] == "domestic" and a["kind"] == "request" and a["outcome"] == "ok"
                   for a in report["attempts"])
    if not controls or report["verification"] == "different":
        return values
    for attempt in report["attempts"]:
        if attempt["check"] != "international" or attempt["outcome"] != "ok":
            continue
        if attempt["kind"] == "request":
            result = interval(attempt, "tls-ok", "https-ok")
            if result:
                values["latency"].append(result)
        else:
            rate = attempt.get("throughput_kbps")
            if rate:
                values["bandwidth"].append(rate)
            gap = interval(attempt, "stalled", "reconnected")
            if gap:
                values["recovery"].append(gap)
    return values


def outcomes(report, check, kind=None):
    attempts = [a for a in report["attempts"] if a["check"] == check and (kind is None or a["kind"] == kind)]
    ran = [a for a in attempts if a["outcome"] not in ("not-run", "interrupted")]
    return {
        "report_id": report["report_id"], "check": check, "kind": kind, "attempts": len(ran),
        "successes": sum(a["outcome"] == "ok" for a in ran),
        "failures": sum(a["outcome"] != "ok" for a in ran),
        "not_run": sum(a["outcome"] == "not-run" for a in attempts),
        "interrupted": sum(a["outcome"] == "interrupted" for a in attempts),
        "stage_counts": {stage: sum(a["stage"] == stage for a in ran)
                         for stage in sorted({a["stage"] for a in ran})},
        "median_ms": median([a["elapsed_ms"] for a in ran if a["kind"] == "request" and a["outcome"] == "ok"]),
        "typical_kbps": median([a["throughput_kbps"] for a in ran
                                if a["outcome"] == "ok" and "throughput_kbps" in a]),
    }


def comparable(first, second):
    if (first["mode"], first["profile"], first["tests_version"], first["verification"],
            first.get("provider"), first.get("provider_source"), first.get("region")) != (
            second["mode"], second["profile"], second["tests_version"], second["verification"],
            second.get("provider"), second.get("provider_source"), second.get("region")):
        return False
    return abs((date.fromisoformat(first["observed_date"]) - date.fromisoformat(second["observed_date"])).days) <= 7


def trial_config(metric, value):
    title = METRICS[metric][0]
    seconds = 9
    rules = []
    if metric == "recovery":
        seconds = value or 3
        rules.append(catalog.one_rule("outage-drop", TRIAL_CLIENTS))
    elif value:
        rules.append(catalog.one_rule(metric, TRIAL_CLIENTS, value=value))
    return {"name": f"Volunteer comparison · {title}", "seconds": 7,
            "steps": [catalog.step(title, *rules, seconds=seconds)], "auto": True}


def candidate_value(metric, observed, rate):
    if metric == "bandwidth" and 32 <= observed <= min(rate * .85, 2000):
        return max(32, round(observed / 16) * 16)
    if metric == "latency" and 35 <= observed <= 725:
        return max(20, min(700, round((observed - 10) / 20) * 20))
    if metric == "recovery" and 5000 <= observed <= 20000:
        return round(observed / 1000)
    return None


def adjust_trial(metric, current_config, proposed, observed, measured):
    if metric == "bandwidth":
        return proposed
    current_step = current_config["steps"][0]
    difference = observed - measured
    if metric == "latency":
        current_value = next((rule["value"] for rule in current_step["rules"] if rule["id"] == "latency"), 0)
        # A response can span more than one delayed packet. Start conservatively and measure the result.
        value = max(0, min(700, round((current_value + difference / 2) / 20) * 20))
    else:
        # Keep the connection setup and sampling overhead observed in the current run.
        value = max(3, min(20, round(current_step["seconds"] + difference / 1000)))
    return trial_config(metric, value)


def trial_measure(store, run, metric):
    record = store.run(run)
    if not record or record["status"] != "complete" or record.get("note"):
        return None
    clients = set(scenarios.expand_clients(TRIAL_CLIENTS))
    controls = set(t.CLIENTS) - clients
    probes = store.summary(run)["probes"]
    healthy = {r["client"] for r in probes if r["step_id"] == "step-1" and r["site"] == "allowed"
               and r["protocol"] == "HTTPS" and r["outcome"] == "ok"}
    if not controls <= healthy:
        return None
    if metric == "latency":
        return measured_range([e["stages"]["first_response"] for e in store.trial_events(run, "probe")
                       if e.get("step_id") == "step-1" and e["client"] in clients and e["site"] == "allowed"
                       and e["protocol"] == "HTTPS" and e["outcome"] == "ok"
                       and e["revision"] == e.get("end_revision") and "first_response" in e.get("stages", {})])
    transfers = [e for e in store.trial_events(run, "transfer") if e.get("outcome") == "progress"]
    if metric == "bandwidth":
        return measured_range([e["bps"] / 1000 for e in transfers
                       if e["client"] in clients and e.get("step_id") == "step-1"])
    gaps = []
    for client in clients:
        before = [e["time_ms"] for e in transfers if e["client"] == client and e["phase"] == "baseline"]
        after = [e["time_ms"] for e in transfers if e["client"] == client and e["phase"] == "recovery"]
        if before and after:
            gaps.append(min(after) - max(before))
    return measured_range(gaps)


class Feedback:
    def __init__(self, directory, control, clock=unix_now):
        self.control, self.clock = control, clock
        self.lock = threading.RLock()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.chmod(0o700)
        secret = directory / "duplicate-key"
        try:
            with os.fdopen(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                file.write(os.urandom(32))
        except FileExistsError:
            pass
        self.secret = secret.read_bytes()
        db_path = directory / "feedback.sqlite"
        db_path.touch(mode=0o600, exist_ok=True)
        db_path.chmod(0o600)
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            PRAGMA secure_delete=ON;
            PRAGMA journal_mode=DELETE;
            CREATE TABLE IF NOT EXISTS seen (marker TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS reports (
                marker TEXT PRIMARY KEY REFERENCES seen, report_id TEXT NOT NULL, expires INTEGER NOT NULL,
                digest TEXT NOT NULL, body TEXT NOT NULL, rolled_up INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS aggregate (
                service TEXT PRIMARY KEY, submissions INTEGER NOT NULL, attempts INTEGER NOT NULL,
                successes INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, metric TEXT NOT NULL, created INTEGER NOT NULL, status TEXT NOT NULL,
                reason TEXT NOT NULL, observed REAL, current REAL, candidate REAL, base_version INTEGER NOT NULL,
                config TEXT NOT NULL, current_config TEXT NOT NULL, current_run TEXT, candidate_run TEXT, version INTEGER,
                measurements TEXT
            );
            CREATE TABLE IF NOT EXISTS basis (
                job TEXT NOT NULL REFERENCES jobs ON DELETE CASCADE, marker TEXT NOT NULL REFERENCES reports ON DELETE CASCADE,
                PRIMARY KEY(job, marker)
            );
            CREATE TABLE IF NOT EXISTS versions (
                metric TEXT NOT NULL, version INTEGER NOT NULL, created_at INTEGER NOT NULL, config TEXT NOT NULL,
                job TEXT REFERENCES jobs, PRIMARY KEY(metric, version)
            );
            CREATE TABLE IF NOT EXISTS active (
                metric TEXT PRIMARY KEY, version INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, at INTEGER NOT NULL, metric TEXT NOT NULL, action TEXT NOT NULL,
                version INTEGER NOT NULL, job TEXT
            );
        """)
        if "rolled_up" not in {row["name"] for row in self.db.execute("PRAGMA table_info(reports)")}:
            self.db.execute("ALTER TABLE reports ADD COLUMN rolled_up INTEGER NOT NULL DEFAULT 0")
        if "measurements" not in {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}:
            self.db.execute("ALTER TABLE jobs ADD COLUMN measurements TEXT")
        self.purge()

    def marker(self, name):
        return hmac.new(self.secret, name.encode("ascii"), hashlib.sha256).hexdigest()

    def purge(self):
        with self.lock, self.db:
            now = self.clock()
            present = self.db.execute("SELECT 1 FROM reports WHERE expires <= ? LIMIT 1", (now,)).fetchone()
            if not present:
                return
            self.db.execute("""
                UPDATE jobs SET observed=NULL,
                config=CASE WHEN candidate_run IS NULL THEN '{}' ELSE config END,
                status=CASE WHEN status IN ('queued','testing','ready','inconclusive') THEN 'expired' ELSE status END,
                reason='Underlying volunteer details expired.'
                WHERE id IN (SELECT job FROM basis JOIN reports USING(marker) WHERE reports.expires <= ?)
            """, (now,))
            self.db.execute("DELETE FROM reports WHERE expires <= ?", (now,))

    def records(self):
        return [dict(row) | {"body": json.loads(row["body"])} for row in self.db.execute(
            "SELECT * FROM reports ORDER BY expires DESC LIMIT ?", (MAX_LIVE_REPORTS,))]

    def version(self, metric):
        row = self.db.execute("SELECT version FROM active WHERE metric=?", (metric,)).fetchone()
        return row["version"] if row else 0

    def version_config(self, metric, version):
        if version == 0:
            return trial_config(metric, None)
        row = self.db.execute("SELECT config FROM versions WHERE metric=? AND version=?", (metric, version)).fetchone()
        if not row:
            raise ValueError("That scenario version does not exist.")
        return json.loads(row["config"])

    def ingest(self, content):
        report = read_zip(content)
        name = report["report_id"]
        marker = self.marker(name)
        raw = json.dumps(report, separators=(",", ":"), sort_keys=True)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        with self.lock:
            self.purge()
            with self.db:
                if self.db.execute("SELECT 1 FROM seen WHERE marker=?", (marker,)).fetchone():
                    old = self.db.execute("SELECT digest FROM reports WHERE marker=?", (marker,)).fetchone()
                    if old and old["digest"] != digest:
                        raise ValueError("A different report already has this identifier.")
                    return {"report_id": name, "duplicate": True, "expired": old is None, "queued": []}
                count, = self.db.execute("SELECT count(*) FROM reports").fetchone()
                if count >= MAX_LIVE_REPORTS:
                    raise ValueError("The local report store is full. Expired records are removed automatically.")
                self.db.execute("INSERT INTO seen VALUES (?)", (marker,))
                self.db.execute("INSERT INTO reports(marker,report_id,expires,digest,body) VALUES (?,?,?,?,?)",
                                (marker, name, self.clock() + RETENTION_MS, digest, raw))
                self.roll_up(report)
                queued = self.prepare_jobs(report)
                return {"report_id": name, "duplicate": False, "expired": False, "queued": queued}

    def roll_up(self, report):
        if report["mode"] != "online":
            return
        group = [r for r in self.records() if not r["rolled_up"] and comparable(report, r["body"])]
        if len(group) < 3:
            return
        for check in ("domestic", "international"):
            counts = [outcomes(r["body"], check) for r in group]
            measured = [item for item in counts if item["attempts"]]
            if len(measured) < 3:
                continue
            self.db.execute("""
                INSERT INTO aggregate VALUES (?,?,?,?)
                ON CONFLICT(service) DO UPDATE SET submissions=submissions+excluded.submissions,
                  attempts=attempts+excluded.attempts, successes=successes+excluded.successes
            """, (check, len(measured), sum(item["attempts"] for item in measured),
                  sum(item["successes"] for item in measured)))
        self.db.executemany("UPDATE reports SET rolled_up=1 WHERE marker=?", [(r["marker"],) for r in group])

    def prepare_jobs(self, report):
        open_count, = self.db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','testing','ready')").fetchone()
        included = [rec for rec in self.records() if comparable(report, rec["body"])]
        newest = max(date.fromisoformat(rec["body"]["observed_date"]) for rec in included)
        included = [rec for rec in included if date.fromisoformat(rec["body"]["observed_date"]) >= newest - timedelta(days=7)]
        observed_from_report = report_metrics(report)
        for rec in included:
            rec["metrics"] = report_metrics(rec["body"])
        queued = []
        for metric, values in observed_from_report.items():
            if not values:
                continue
            relevant = [rec for rec in included if rec["metrics"][metric]]
            # Weight submissions equally even if one tool session made more attempts.
            observation = measured_range([median(rec["metrics"][metric]) for rec in relevant])
            if not observation:
                continue
            observed = observation["median"]
            value = candidate_value(metric, observed, self.control.rate)
            config = trial_config(metric, value) if value is not None else None
            base = self.version(metric)
            current = self.version_config(metric, base)
            markers = {rec["marker"] for rec in relevant}
            active = self.matching_job(metric, base, markers)
            if active:
                self.merge_observations(active, markers, observation, config, current)
                continue
            if config is None or config == current or open_count + len(queued) >= MAX_OPEN_JOBS:
                continue
            job = uuid.uuid4().hex
            disagree = observations_disagree(metric, observation)
            status = "inconclusive" if disagree else "queued"
            reason = "Comparable submissions show widely different values." if disagree else "Waiting for the lab and recording space."
            self.db.execute("""
                INSERT INTO jobs (id,metric,created,status,reason,observed,base_version,config,current_config)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (job, metric, self.clock(), status, reason, observed,
                  base, json.dumps(config if not disagree else {}, sort_keys=True), json.dumps(current, sort_keys=True)))
            self.db.executemany("INSERT INTO basis VALUES (?,?)", [(job, marker) for marker in markers])
            if not disagree:
                queued.append(job)
        return queued

    def matching_job(self, metric, base, markers):
        rows = self.db.execute("""
            SELECT * FROM jobs WHERE metric=? AND base_version=? AND status IN ('queued','testing','ready')
            ORDER BY created DESC
        """, (metric, base)).fetchall()
        for row in rows:
            basis = {marker for (marker,) in self.db.execute("SELECT marker FROM basis WHERE job=?", (row["id"],))}
            if basis and basis <= markers:
                return row
        return None

    def merge_observations(self, row, markers, observation, proposed, current):
        self.db.executemany("INSERT OR IGNORE INTO basis VALUES (?,?)", [(row["id"], marker) for marker in markers])
        observed = observation["median"]
        self.db.execute("UPDATE jobs SET observed=? WHERE id=?", (observed, row["id"]))
        reason = None
        if observations_disagree(row["metric"], observation):
            reason = "Comparable submissions show widely different values."
        elif row["status"] == "queued":
            if proposed is None or proposed == current:
                reason = "The updated observations do not support a distinct local setting."
            else:
                self.db.execute("UPDATE jobs SET config=? WHERE id=?", (json.dumps(proposed, sort_keys=True), row["id"]))
        elif row["status"] == "ready":
            tolerance = json.loads(row["measurements"])["tolerance"]
            if not improves(row["current"], row["candidate"], observed, tolerance):
                reason = "The measured improvement fell within tolerance after additional reports."
        if reason:
            self.db.execute("UPDATE jobs SET status='inconclusive',reason=? WHERE id=?", (reason, row["id"]))

    def report(self, name):
        if not isinstance(name, str) or not REPORT_ID.fullmatch(name):
            raise ValueError("Select a volunteer report.")
        with self.lock:
            self.purge()
            row = self.db.execute("SELECT body,expires FROM reports WHERE marker=?", (self.marker(name),)).fetchone()
            if not row:
                raise ValueError("This report is missing or its 30-day retention ended.")
            return {"report": json.loads(row["body"]), "expires_at": row["expires"]}

    def status(self):
        with self.lock:
            self.purge()
            reports = self.records()
            aggregate = [dict(row) for row in self.db.execute("SELECT * FROM aggregate ORDER BY service")]
            audit = [dict(row) for row in self.db.execute(
                "SELECT at AS time_ms,metric,action,version,job FROM audit ORDER BY id DESC LIMIT 50")]
            by_marker = {record["marker"]: record["body"] for record in reports}
            jobs = [self.job_summary(row, by_marker) for row in self.db.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT 100")]
            presets = []
            for metric, (title, _) in METRICS.items():
                versions = [dict(row) for row in self.db.execute(
                    "SELECT version,created_at FROM versions WHERE metric=? ORDER BY version DESC", (metric,))]
                if versions:
                    presets.append({"id": "reviewed-" + metric, "title": title,
                                    "active_version": self.version(metric),
                                    "versions": [*versions, {"version": 0, "created_at": None}]})
            reports_overview, comparisons = [], []
            for record in reports:
                report = record["body"]
                reports_overview.append({k: v for k, v in report.items() if k != "attempts"} | {
                    "expires_at": record["expires"],
                    "attempt_count": sum(a["outcome"] != "not-run" for a in report["attempts"]),
                })
                comparisons.extend(outcomes(report, check, kind) for check in ("domestic", "international")
                                   for kind in ("request", "transfer"))
        recent = self.control.store.recent_probes() if reports else []
        lab_context = {}
        for check, site in (("domestic", "domestic"), ("international", "allowed")):
            matches = [sample for sample in recent if sample["site"] == site]
            phases = {"dns-failed": "dns", "tcp-failed": "tcp", "tls-failed": "tls", "error": "unknown"}
            lab_context[check] = {"attempts": len(matches), "successes": sum(m["outcome"] == "ok" for m in matches),
                                  "median_ms": median([m["elapsed_ms"] for m in matches if m["outcome"] == "ok"]),
                                  "stage_counts": dict(Counter(phases.get(m["outcome"], "https") for m in matches))}
        for result in comparisons:
            if result["kind"] == "request":
                result["lab"] = lab_context[result["check"]]
        return {"reports": reports_overview, "jobs": jobs, "presets": presets, "comparisons": comparisons,
                "aggregate": aggregate, "audit": audit}

    def job_summary(self, row, reports):
        metric, unit = METRICS[row["metric"]]
        sources = [reports[marker] for (marker,) in self.db.execute("SELECT marker FROM basis WHERE job=?", (row["id"],))
                   if marker in reports]
        values = [median(report_metrics(report)[row["metric"]]) for report in sources] if row["observed"] is not None else []
        keys = ("id", "status", "reason", "observed", "current", "candidate", "base_version", "version")
        return {k: row[k] for k in keys} | {
            "metric": metric, "unit": unit, "source_count": len(values), "observations": measured_range(values),
            "run_ids": [row[key] for key in ("current_run", "candidate_run") if row[key]],
            "preset_id": "reviewed-" + row["metric"],
            "current_steps": json.loads(row["current_config"]).get("steps", []),
            "proposed_steps": json.loads(row["config"]).get("steps", []),
            "measurements": json.loads(row["measurements"]) if row["measurements"] else None,
        }

    def active_presets(self):
        with self.lock:
            presets = []
            for metric in METRICS:
                version = self.version(metric)
                if not version:
                    continue
                config = self.version_config(metric, version)
                presets.append({"id": "reviewed-" + metric, "title": config["name"], "version": version,
                                "steps": config["steps"], "kind": "reviewed",
                                "description": "A locally tested calibration approved by the lab owner."})
            return presets

    def update(self, job, **values):
        fields = ",".join(f"{key}=?" for key in values)
        with self.db:
            self.db.execute(f"UPDATE jobs SET {fields} WHERE id=?", (*values.values(), job))

    def tick(self):
        with self.lock:
            self.purge()
            row = self.db.execute("""
                SELECT * FROM jobs WHERE status IN ('queued','testing')
                ORDER BY CASE WHEN status='testing' THEN 0 ELSE 1 END, created,id LIMIT 1
            """).fetchone()
            if row and not self.control.read()["run"]:
                self.advance(row)

    def advance(self, row):
        job = row["id"]
        configs = {role: json.loads(row[field]) for role, field in
                   (("current", "current_config"), ("candidate", "config"))}
        runs = {role: self.control.store.trial_run(f"{job}:{role}") for role in configs}
        if self.version(row["metric"]) != row["base_version"]:
            self.update(job, status="inconclusive", reason="The active comparison version changed. Recheck with new evidence.")
            return
        for role, record in runs.items():
            if record and record["status"] != "complete":
                changes = {role + "_run": record["id"]}
                self.update(job, **changes, status="inconclusive", reason="A comparison recording was incomplete.")
                return
        if all(runs.values()):
            self.finish_trial(row, runs)
            return
        if runs["current"] and not runs["candidate"]:
            details = trial_measure(self.control.store, runs["current"]["id"], row["metric"])
            if not details:
                self.update(job, current_run=runs["current"]["id"], status="inconclusive",
                            reason="The current settings did not produce a comparable result.")
                return
            candidate = adjust_trial(row["metric"], configs["current"], configs["candidate"],
                                     row["observed"], details["median"])
            if candidate == configs["current"]:
                self.update(job, current=details["median"], current_run=runs["current"]["id"], status="inconclusive",
                            reason="The measured difference is too small for a distinct trial setting.")
                return
            if candidate != configs["candidate"]:
                configs["candidate"] = candidate
                self.update(job, config=json.dumps(candidate, sort_keys=True))
        pending = [role for role in configs if not runs[role]]
        estimates = dict(configs)
        if row["metric"] == "recovery" and not runs["current"]:
            estimates["candidate"] = trial_config("recovery", 20)
        needed = sum(self.control.estimate(scenarios.make_plan(estimates[role])["plan"]) for role in pending)
        if self.control.store.remaining() < needed:
            reason = f"Waiting for {needed // (1024 ** 2)} MiB to record the comparison."
            if row["reason"] != reason:
                self.update(job, reason=reason)
            return
        role = pending[0]
        try:
            run = self.control.start(configs[role], trial=f"{job}:{role}")
        except (BudgetError, ValueError) as exc:
            self.update(job, reason=str(exc))
            return
        self.update(job, **{role + "_run": run["run"]}, status="testing",
                    reason=f"Recording the {role} settings in the isolated lab.")

    def finish_trial(self, row, runs):
        metric, observed = row["metric"], row["observed"]
        details = {role: trial_measure(self.control.store, r["id"], metric) for role, r in runs.items()}
        current, candidate = [details[role]["median"] if details[role] else None for role in ("current", "candidate")]
        minimum = MINIMUM_IMPROVEMENT[metric]
        tolerance = max([minimum, *(2 * part["variation"] for part in details.values() if part)])
        improve = improves(current, candidate, observed, tolerance)
        if current is None or candidate is None:
            reason = "No comparable result or the healthy controls did not pass."
        elif improve:
            reason = "The tested version was closer on the selected measure. Review how the simulation differs from the report."
        else:
            reason = "The difference did not exceed the comparison tolerance."
        self.update(row["id"], current=current, candidate=candidate, measurements=json.dumps(details | {"tolerance": tolerance}),
                    current_run=runs["current"]["id"],
                    candidate_run=runs["candidate"]["id"], status="ready" if improve else "inconclusive", reason=reason)

    def decide(self, job, action):
        if not isinstance(job, str) or not REPORT_ID.fullmatch(job) or action not in ("approve", "reject"):
            raise ValueError("Select a comparison and an approval or rejection.")
        with self.lock:
            self.purge()
            with self.db:
                row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
                if not row or row["status"] != "ready":
                    raise ValueError("This comparison is unavailable for approval.")
                metric = row["metric"]
                if action == "reject":
                    self.db.execute("UPDATE jobs SET status='rejected',reason='Rejected by the owner.' WHERE id=?", (job,))
                    self.audit(metric, "rejected", row["base_version"], job)
                    return {"job": job, "status": "rejected"}
                if row["base_version"] != self.version(metric):
                    raise ValueError("The active base changed. Test again before approval.")
                version, = self.db.execute("SELECT COALESCE(max(version),0)+1 FROM versions WHERE metric=?",
                                          (metric,)).fetchone()
                self.db.execute("INSERT INTO versions VALUES (?,?,?,?,?)",
                                (metric, version, self.clock(), row["config"], job))
                self.set_version(metric, version)
                self.db.execute("UPDATE jobs SET status='approved',reason='Approved by the owner.',version=? WHERE id=?",
                                (version, job))
                self.audit(metric, "approved", version, job)
                return {"job": job, "status": "approved", "version": version}

    def set_version(self, metric, version):
        self.db.execute("INSERT INTO active VALUES (?,?) ON CONFLICT(metric) DO UPDATE SET version=excluded.version",
                        (metric, version))

    def audit(self, metric, action, version, job=None):
        self.db.execute("INSERT INTO audit(at,metric,action,version,job) VALUES (?,?,?,?,?)",
                        (self.clock(), metric, action, version, job))

    def rollback(self, preset, version):
        if not isinstance(preset, str) or not preset.startswith("reviewed-") or type(version) is not int:
            raise ValueError("Select a valid scenario revision.")
        metric = preset.removeprefix("reviewed-")
        if metric not in METRICS or version < 0:
            raise ValueError("Select a valid scenario revision.")
        with self.lock, self.db:
            self.version_config(metric, version)
            self.set_version(metric, version)
            self.audit(metric, "rolled back", version)
        return {"id": preset, "active_version": version}
