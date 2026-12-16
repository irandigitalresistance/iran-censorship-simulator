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

from volunteer import networks
from volunteer.report import LEGACY_SCHEMA, REPORT_ID, read_zip

from . import attribution, catalog, provider_profiles, scenarios, topology as t
from .common import unix_now
from .store import BudgetError

RETENTION_MS = 30 * 24 * 60 * 60 * 1000
MAX_LIVE_REPORTS = 256
MAX_OPEN_JOBS = 9
GENERIC_CLIENTS = ["provider:a"]
METRICS = {
    "bandwidth": ("Delivered bandwidth", "kbit/s"),
    "latency": ("HTTPS response delay", "ms"),
    "recovery": ("Transfer interruption", "ms"),
    "dns-failure": ("Failure at DNS", "%"),
    "tcp-failure": ("Failure at TCP", "%"),
    "tls-failure": ("Failure at TLS", "%"),
}
FAILURE_METHODS = {"dns-failure": "dns", "tcp-failure": "tcp-drop", "tls-failure": "https"}
MINIMUM_IMPROVEMENT = {"latency": 20, "bandwidth": 16, "recovery": 900} | {
    metric: 20 for metric in FAILURE_METHODS
}


def measure_name(key):
    return key.split("@", 1)[0]


def report_place(report):
    return report.get("province") or report.get("region", "")


def selectors(provider, place):
    if not provider:
        return GENERIC_CLIENTS
    return [f"pair:{provider}:{place}" if place else f"isp:{provider}"]


def metric_key(metric, report, provider):
    if not provider:
        return metric
    scope = (provider, report_place(report), report["profile"], report["tests_version"])
    return metric + "@" + hashlib.sha256(json.dumps(scope).encode()).hexdigest()[:20]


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
        if attempt["check"] != "international":
            continue
        if attempt["kind"] == "request" and attempt["outcome"] in ("ok", "timeout", "failed"):
            stages = ("dns", "tcp", "tls", "https")
            if attempt["stage"] in stages:
                last = stages.index(attempt["stage"])
                for idx, stage in enumerate(stages[:3]):
                    if idx <= last:
                        values[stage + "-failure"].append(100 if idx == last and attempt["outcome"] != "ok" else 0)
        if attempt["outcome"] != "ok":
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


def comparable(first, second, first_provider=None, second_provider=None):
    if (first["mode"], first["profile"], first["tests_version"], report_place(first), first_provider) != (
            second["mode"], second["profile"], second["tests_version"], report_place(second), second_provider):
        return False
    return abs((date.fromisoformat(first["observed_date"]) - date.fromisoformat(second["observed_date"])).days) <= 7


def trial_config(metric, value, target=None, provider=None):
    target = target or GENERIC_CLIENTS
    title = METRICS[metric][0]
    seconds = 9
    rules = []
    if metric == "recovery":
        seconds = value or 3
        rules.append(catalog.one_rule("outage-drop", target))
    elif metric in FAILURE_METHODS and value:
        rules.append(catalog.one_rule(FAILURE_METHODS[metric], target, site="allowed"))
    elif value:
        rules.append(catalog.one_rule(metric, target, value=value))
    label = networks.provider(provider)["en"] if provider else "Unattributed"
    return {"name": f"{label} · {title}", "seconds": 7, "trial_selectors": target,
            "steps": [catalog.step(title, *rules, seconds=seconds)], "auto": True}


def candidate_value(metric, observed, rate):
    if metric == "bandwidth" and 32 <= observed <= min(rate * .85, 2000):
        return max(32, round(observed / 16) * 16)
    if metric == "latency" and 35 <= observed <= 725:
        return max(20, min(700, round((observed - 10) / 20) * 20))
    if metric == "recovery" and 5000 <= observed <= 20000:
        return round(observed / 1000)
    if metric in FAILURE_METHODS and observed == 100:
        return 1
    return None


def adjust_trial(metric, current_config, proposed, observed, measured):
    if metric == "bandwidth" or metric in FAILURE_METHODS:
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
    adjusted = trial_config(metric, value, proposed.get("trial_selectors"))
    return adjusted | {"name": proposed["name"]}


def trial_measure(store, run, metric):
    record = store.run(run)
    if not record or record["status"] != "complete" or record.get("note"):
        return None
    config = record["config"]
    clients = set(config.get("trial_clients") or scenarios.expand_clients(GENERIC_CLIENTS))
    active = {client["name"] for client in config.get("topology", {}).get("clients", ())}
    controls = active - clients
    probes = store.summary(run)["probes"]
    healthy = {r["client"] for r in probes if r["step_id"] == "step-1" and r["site"] == "allowed"
               and r["protocol"] == "HTTPS" and r["outcome"] == "ok"}
    baseline = {r["client"] for r in probes if r["phase"] == "baseline" and r["site"] == "allowed"
                and r["protocol"] == "HTTPS" and r["outcome"] == "ok"}
    if not clients or not controls <= healthy or not clients <= baseline:
        return None
    if metric in FAILURE_METHODS:
        failure = metric.replace("-failure", "-failed")
        comparable_rows = [r for r in probes if r["step_id"] == "step-1" and r["site"] == "allowed"
                           and r["protocol"] == "HTTPS" and r["client"] in clients
                           and r["outcome"] in ("ok", failure)]
        return measured_range([100 if row["outcome"] == failure else 0
                               for row in comparable_rows for _ in range(row["count"])])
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
            CREATE TABLE IF NOT EXISTS report_resolution (
                marker TEXT PRIMARY KEY REFERENCES reports ON DELETE CASCADE,
                decision TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS related_reports (
                marker TEXT PRIMARY KEY REFERENCES reports ON DELETE CASCADE,
                primary_marker TEXT REFERENCES reports ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS private_captures (
                digest TEXT PRIMARY KEY, expires INTEGER NOT NULL,
                marker TEXT REFERENCES reports ON DELETE CASCADE, body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS corroboration (
                marker TEXT NOT NULL REFERENCES reports ON DELETE CASCADE,
                metric TEXT NOT NULL, study TEXT NOT NULL,
                PRIMARY KEY(marker, metric, study)
            );
            CREATE TABLE IF NOT EXISTS aggregate (
                service TEXT PRIMARY KEY, submissions INTEGER NOT NULL, attempts INTEGER NOT NULL,
                successes INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rollup_entries (
                marker TEXT NOT NULL REFERENCES reports ON DELETE CASCADE,
                service TEXT NOT NULL REFERENCES aggregate, attempts INTEGER NOT NULL, successes INTEGER NOT NULL,
                PRIMARY KEY(marker, service)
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
            CREATE TABLE IF NOT EXISTS purge_trials (id TEXT PRIMARY KEY);
        """)
        if "rolled_up" not in {row["name"] for row in self.db.execute("PRAGMA table_info(reports)")}:
            self.db.execute("ALTER TABLE reports ADD COLUMN rolled_up INTEGER NOT NULL DEFAULT 0")
        if "measurements" not in {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}:
            self.db.execute("ALTER TABLE jobs ADD COLUMN measurements TEXT")
        self.purge()

    def marker(self, name):
        return hmac.new(self.secret, name.encode("ascii"), hashlib.sha256).hexdigest()

    def identity(self, report):
        marker = self.marker(report["report_id"])
        row = self.db.execute("SELECT decision FROM report_resolution WHERE marker=?", (marker,)).fetchone()
        info = attribution.identify(report, row["decision"] if row else None)
        if report["schema"] == LEGACY_SCHEMA and info["state"] == "unknown-network":
            info["state"] = "legacy-unattributed"
        if self.db.execute("SELECT 1 FROM related_reports WHERE marker=?", (marker,)).fetchone():
            return info | {"state": "duplicate"}
        return info

    def cohort(self, report):
        identity = self.identity(report)
        if attribution.separate(identity) or report["mode"] != "online":
            return []
        def grouping(info):
            if info["state"] == "legacy-unattributed":
                return ("legacy", info["observed_asn"], info["reported_asn"])
            return info["provider"]

        matched = []
        for item in self.records():
            other = self.identity(item["body"])
            if not attribution.separate(other) and comparable(
                    report, item["body"], grouping(identity), grouping(other)):
                matched.append(item)
        return matched

    def metrics(self, report):
        if self.identity(report)["state"] == "reviewed" and report["verification"] == "different":
            report = report | {"verification": "skipped"}
        return report_metrics(report)

    def sufficient(self, job):
        row = self.db.execute("SELECT metric FROM jobs WHERE id=?", (job,)).fetchone()
        if not row:
            return False
        metric = measure_name(row["metric"])
        reports = list(self.db.execute("""
            SELECT basis.marker, reports.body FROM basis JOIN reports USING(marker) WHERE job=?
        """, (job,)))
        eligible = {entry["marker"] for entry in reports if not attribution.separate(
            self.identity(json.loads(entry["body"])))}
        if len(eligible) >= 3:
            return True
        return any(marker in eligible for (marker,) in self.db.execute(
            "SELECT marker FROM corroboration WHERE metric=?", (metric,)))

    def invalidate(self, marker):
        self.db.execute("""
            UPDATE jobs SET status='inconclusive',reason='The report attribution changed. Review the new comparison.'
            WHERE status IN ('queued','testing','ready') AND id IN (SELECT job FROM basis WHERE marker=?)
        """, (marker,))

    def resolve(self, name, decision):
        if decision not in ("exclude", "unresolved"):
            decision = networks.choose_provider(decision) if isinstance(decision, str) else ""
            if not decision:
                raise ValueError("Choose a catalog provider, unresolved or exclude.")
        with self.lock:
            report = self.report(name)["report"]
            old_identity = self.identity(report)
            marker = self.marker(name)
            with self.db:
                self.db.execute("""
                    INSERT INTO report_resolution VALUES (?,?)
                    ON CONFLICT(marker) DO UPDATE SET decision=excluded.decision
                """, (marker, decision))
                identity = self.identity(report)
                if old_identity["provider"] != identity["provider"] or attribution.separate(identity):
                    self.remove_rollup(marker)
                self.db.execute("DELETE FROM corroboration WHERE marker=?", (marker,))
                self.invalidate(marker)
                self.roll_up(report)
                queued = self.prepare_jobs(report)
            return {"report_id": name, "attribution": identity, "queued": queued}

    def link(self, name, primary):
        if name == primary:
            raise ValueError("Choose two reports from the same diagnostic session.")
        with self.lock:
            report = self.report(name)["report"]
            main = self.report(primary)["report"]
            if not comparable(report, main, self.identity(report)["provider"], self.identity(main)["provider"]):
                raise ValueError("The two records do not describe comparable sessions.")
            if self.identity(main)["state"] == "duplicate":
                raise ValueError("Choose the primary report for this session.")
            marker = self.marker(name)
            with self.db:
                self.remove_rollup(marker)
                self.db.execute("INSERT OR REPLACE INTO related_reports VALUES (?,?)", (marker, self.marker(primary)))
                self.invalidate(marker)
                self.db.execute("DELETE FROM corroboration WHERE marker=?", (marker,))
                queued = self.prepare_jobs(main)
            return {"report_id": name, "primary_report": primary, "queued": queued}

    def corroborate(self, name, case_id):
        with self.lock:
            report = self.report(name)["report"]
            identity = self.identity(report)
            case = next((item for item in provider_profiles.evidence()["cases"] if item["id"] == case_id), None)
            stamp = report["observed_date"]
            ending = case["to"] if case else ""
            if len(ending) == 7:
                ending += "-31"
            if (not case or case["protocol"] != "HTTPS" or report_place(report) or attribution.separate(identity)
                    or not case["from"] <= stamp <= ending):
                raise ValueError("The public case does not cover this protocol, location and period.")
            comparisons = self.metrics(report)
            supported = {row["stage"].lower() + "-failure" for row in case["observations"]
                         if row["provider"] == identity["provider"] and
                         row.get("observed_from", case["from"]) <= stamp <= row.get("observed_to", ending)}
            matched = {metric for metric in supported if comparisons.get(metric) == [100]}
            if not matched:
                raise ValueError("The public case does not corroborate a failure on this provider.")
            with self.db:
                marker = self.marker(name)
                for metric in matched:
                    inserted = self.db.execute("INSERT OR IGNORE INTO corroboration VALUES (?,?,?)",
                                               (marker, metric, case_id)).rowcount
                    if inserted:
                        self.db.execute("""
                            UPDATE jobs SET status='inconclusive',reason='Independent evidence changed. Run a fresh comparison.'
                            WHERE status IN ('testing','ready') AND metric=?
                              AND id IN (SELECT job FROM basis WHERE marker=?)
                        """, (metric_key(metric, report, identity["provider"]), marker))
                queued = self.prepare_jobs(report)
            return {"report_id": name, "study": case_id, "metrics": sorted(matched), "queued": queued}

    def add_capture(self, manifest, name=None):
        from .evidence import validate_manifest

        record = validate_manifest(manifest)
        if record["origin"] != "authorized-host":
            raise ValueError("Choose an authorized private capture.")
        with self.lock:
            link = self.report(name) if name else None
            self.purge()
            marker = self.marker(name) if link else None
            digest = self.marker(record["capture_sha256"])
            expires = min(self.clock() + RETENTION_MS, link["expires_at"]) if link else self.clock() + RETENTION_MS
            with self.db:
                existing = self.db.execute("SELECT marker,expires,body FROM private_captures WHERE digest=?",
                                           (digest,)).fetchone()
                if existing:
                    prior = json.loads(existing["body"])
                    if marker and existing["marker"] is None:
                        self.db.execute("UPDATE private_captures SET marker=?,expires=? WHERE digest=?",
                                        (marker, min(expires, existing["expires"]), digest))
                    elif marker and existing["marker"] != marker:
                        raise ValueError("This capture is already linked to a different report. Resolve the duplicate first.")
                    return {"id": prior["id"], "duplicate": True, "expires_at": min(expires, existing["expires"])}
                self.db.execute("INSERT INTO private_captures VALUES (?,?,?,?)",
                                (digest, expires, marker, json.dumps(record, sort_keys=True)))
            return {"id": record["id"], "duplicate": False, "expires_at": expires}

    def captures(self):
        with self.lock:
            self.purge()
            return [json.loads(row["body"]) | {"expires_at": row["expires"], "report_id": row["report_id"]}
                    for row in self.db.execute("""
                        SELECT private_captures.body,private_captures.expires,reports.report_id
                        FROM private_captures LEFT JOIN reports USING(marker) ORDER BY private_captures.expires
                    """)]

    def purge(self):
        with self.lock, self.db:
            now = self.clock()
            self.db.execute("DELETE FROM private_captures WHERE expires <= ?", (now,))
            present = self.db.execute("SELECT 1 FROM reports WHERE expires <= ? LIMIT 1", (now,)).fetchone()
            if present:
                for field in ("current_run", "candidate_run"):
                    self.db.execute(f"""
                        INSERT OR IGNORE INTO purge_trials
                        SELECT {field} FROM jobs JOIN basis ON jobs.id=basis.job JOIN reports USING(marker)
                        WHERE reports.expires <= ? AND {field} IS NOT NULL
                    """, (now,))
                self.db.execute("""
                    UPDATE jobs SET observed=NULL, current=NULL, candidate=NULL, measurements=NULL,
                    config='{}', current_config='{}', current_run=NULL, candidate_run=NULL,
                    status=CASE WHEN status IN ('queued','testing','ready','inconclusive') THEN 'expired' ELSE status END,
                    reason='Underlying volunteer details expired.'
                    WHERE id IN (SELECT job FROM basis JOIN reports USING(marker) WHERE reports.expires <= ?)
                """, (now,))
                self.db.execute("DELETE FROM reports WHERE expires <= ?", (now,))
            for (key,) in self.db.execute("SELECT id FROM purge_trials").fetchall():
                if self.control.remove_expired_trial(key):
                    self.db.execute("DELETE FROM purge_trials WHERE id=?", (key,))

    def records(self):
        return [dict(row) | {"body": json.loads(row["body"])} for row in self.db.execute(
            "SELECT * FROM reports ORDER BY expires DESC LIMIT ?", (MAX_LIVE_REPORTS,))]

    def version(self, metric):
        row = self.db.execute("SELECT version FROM active WHERE metric=?", (metric,)).fetchone()
        return row["version"] if row else 0

    def version_config(self, metric, version, target=None, provider=None):
        if version == 0:
            return trial_config(measure_name(metric), None, target, provider)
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
                return {"report_id": name, "duplicate": False, "expired": False, "queued": queued,
                        "attribution": self.identity(report)}

    def roll_up(self, report):
        if report["mode"] != "online":
            return
        group = [r for r in self.cohort(report) if not r["rolled_up"]]
        if len(group) < 3:
            return
        for check in ("domestic", "international"):
            values = [(r["marker"], outcomes(r["body"], check)) for r in group]
            measured = [(key, item) for key, item in values if item["attempts"]]
            if len(measured) < 3:
                continue
            self.db.execute("""
                INSERT INTO aggregate VALUES (?,?,?,?)
                ON CONFLICT(service) DO UPDATE SET submissions=submissions+excluded.submissions,
                  attempts=attempts+excluded.attempts, successes=successes+excluded.successes
            """, (check, len(measured), sum(item["attempts"] for _, item in measured),
                  sum(item["successes"] for _, item in measured)))
            self.db.executemany("INSERT INTO rollup_entries VALUES (?,?,?,?)",
                                [(key, check, item["attempts"], item["successes"]) for key, item in measured])
        self.db.executemany("UPDATE reports SET rolled_up=1 WHERE marker=?", [(r["marker"],) for r in group])

    def remove_rollup(self, marker):
        entries = self.db.execute("SELECT service,attempts,successes FROM rollup_entries WHERE marker=?",
                                  (marker,)).fetchall()
        for service, attempts, successes in entries:
            self.db.execute("""
                UPDATE aggregate SET submissions=submissions-1, attempts=attempts-?, successes=successes-?
                WHERE service=?
            """, (attempts, successes, service))
        self.db.execute("DELETE FROM rollup_entries WHERE marker=?", (marker,))
        self.db.execute("UPDATE reports SET rolled_up=0 WHERE marker=?", (marker,))

    def prepare_jobs(self, report):
        open_count, = self.db.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','testing','ready')").fetchone()
        included = self.cohort(report)
        if not included:
            return []
        provider = self.identity(report)["provider"]
        target = selectors(provider, report_place(report))
        newest = max(date.fromisoformat(rec["body"]["observed_date"]) for rec in included)
        included = [rec for rec in included if date.fromisoformat(rec["body"]["observed_date"]) >= newest - timedelta(days=7)]
        observed_from_report = self.metrics(report)
        for rec in included:
            rec["metrics"] = self.metrics(rec["body"])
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
            key = metric_key(metric, report, provider)
            config = trial_config(metric, value, target, provider) if value is not None else None
            base = self.version(key)
            current = self.version_config(key, base, target, provider)
            markers = {rec["marker"] for rec in relevant}
            active = self.matching_job(key, base, markers)
            if active:
                row, basis = active
                if row["status"] == "queued" or basis == markers:
                    self.merge_observations(row, markers, observation, config, current)
                    continue
                self.db.execute("UPDATE jobs SET status='inconclusive',reason=? WHERE id=?",
                                ("Comparable evidence changed. A fresh comparison is required.", row["id"]))
                open_count -= 1
            if config is None or config == current or open_count + len(queued) >= MAX_OPEN_JOBS:
                continue
            job = uuid.uuid4().hex
            disagree = observations_disagree(metric, observation)
            status = "inconclusive" if disagree else "queued"
            reason = "Comparable submissions show widely different values." if disagree else "Waiting for the lab and recording space."
            self.db.execute("""
                INSERT INTO jobs (id,metric,created,status,reason,observed,base_version,config,current_config)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (job, key, self.clock(), status, reason, observed,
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
                return row, basis
        return None

    def merge_observations(self, row, markers, observation, proposed, current):
        self.db.executemany("INSERT OR IGNORE INTO basis VALUES (?,?)", [(row["id"], marker) for marker in markers])
        observed = observation["median"]
        self.db.execute("UPDATE jobs SET observed=? WHERE id=?", (observed, row["id"]))
        reason = None
        if observations_disagree(measure_name(row["metric"]), observation):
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
            report = json.loads(row["body"])
            return {"report": report, "expires_at": row["expires"], "attribution": self.identity(report)}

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
            for (metric,) in self.db.execute("SELECT DISTINCT metric FROM versions ORDER BY metric"):
                title = METRICS[measure_name(metric)][0]
                versions = [dict(row) for row in self.db.execute(
                    "SELECT version,created_at FROM versions WHERE metric=? ORDER BY version DESC", (metric,))]
                if versions:
                    presets.append({"id": "reviewed-" + metric, "title":
                                    self.version_config(metric, versions[0]["version"]).get("name", title),
                                    "active_version": self.version(metric),
                                    "versions": [*versions, {"version": 0, "created_at": None}]})
            reports_overview, comparisons = [], []
            provider_counts = Counter()
            matching_attempts = {}
            for record in reports:
                report = record["body"]
                attribution_info = self.identity(report)
                if attribution_info["provider"] and not attribution.separate(attribution_info) and report["mode"] == "online":
                    provider_counts[attribution_info["provider"]] += 1
                if report["mode"] == "online" and attribution_info["state"] != "duplicate":
                    # Check identical timings and outcomes in memory. Different IDs alone cannot prove separate sessions.
                    key = (report["observed_date"], report["profile"], report["tests_version"],
                           json.dumps(report["attempts"], sort_keys=True))
                    matching_attempts.setdefault(key, []).append(report["report_id"])
                reports_overview.append({k: v for k, v in report.items() if k != "attempts"} | {
                    "expires_at": record["expires"], "attribution": attribution_info,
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
            if result["kind"] == "request" and all(
                    item["attribution"]["state"] in ("unspecified", "legacy-unattributed") for item in reports_overview):
                result["lab"] = lab_context[result["check"]]
        return {"reports": reports_overview, "jobs": jobs, "presets": presets, "comparisons": comparisons,
                "aggregate": aggregate, "provider_reports": dict(provider_counts), "audit": audit,
                "possible_overlaps": [group for group in matching_attempts.values() if len(group) > 1]}

    def job_summary(self, row, reports):
        kind = measure_name(row["metric"])
        metric, unit = METRICS[kind]
        sources = [reports[marker] for (marker,) in self.db.execute("SELECT marker FROM basis WHERE job=?", (row["id"],))
                   if marker in reports]
        readings = [self.metrics(report)[kind] for report in sources] if row["observed"] is not None else []
        values = [median(reading) for reading in readings if reading]
        keys = ("id", "status", "reason", "observed", "current", "candidate", "base_version", "version")
        return {k: row[k] for k in keys} | {
            "metric": metric, "unit": unit, "source_count": len(values), "observations": measured_range(values),
            "eligible_for_approval": row["status"] == "ready" and self.sufficient(row["id"]),
            "run_ids": [row[key] for key in ("current_run", "candidate_run") if row[key]],
            "preset_id": "reviewed-" + row["metric"],
            "current_steps": json.loads(row["current_config"]).get("steps", []),
            "proposed_steps": json.loads(row["config"]).get("steps", []),
            "measurements": json.loads(row["measurements"]) if row["measurements"] else None,
        }

    def active_presets(self):
        with self.lock:
            presets = []
            for metric, version in self.db.execute("SELECT metric,version FROM active ORDER BY metric"):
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
            if self.control.read()["run"]:
                return
            rows = self.db.execute("""
                SELECT * FROM jobs WHERE status IN ('queued','testing')
                ORDER BY CASE WHEN status='testing' THEN 0 ELSE 1 END, created,id
            """).fetchall()
            for row in rows:
                current = json.loads(row["current_config"])
                if not scenarios.expand_clients(current.get("trial_selectors", GENERIC_CLIENTS)):
                    self.update(row["id"], reason="Waiting for a client matching the provider and location.")
                    continue
                self.advance(row)
                break

    def advance(self, row):
        job = row["id"]
        metric = measure_name(row["metric"])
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
        if any(record and record["config"].get("topology", {}).get("version", 0) != t.ACTIVE.version
               for record in runs.values()):
            self.update(job, status="inconclusive", reason="The active roster changed during the comparison.")
            return
        if all(runs.values()):
            self.finish_trial(row, runs)
            return
        if runs["current"] and not runs["candidate"]:
            details = trial_measure(self.control.store, runs["current"]["id"], metric)
            if not details:
                self.update(job, current_run=runs["current"]["id"], status="inconclusive",
                            reason="The current settings did not produce a comparable result.")
                return
            candidate = adjust_trial(metric, configs["current"], configs["candidate"],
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
        if metric == "recovery" and not runs["current"]:
            estimates["candidate"] = trial_config("recovery", 20, configs["current"].get("trial_selectors"))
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
        metric, observed = measure_name(row["metric"]), row["observed"]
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
                if not self.sufficient(job):
                    raise ValueError("Approval requires three comparable sessions or independent corroboration.")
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
        if measure_name(metric) not in METRICS or version < 0 or self.db.execute(
                "SELECT 1 FROM versions WHERE metric=?", (metric,)).fetchone() is None:
            raise ValueError("Select a valid scenario revision.")
        with self.lock, self.db:
            self.version_config(metric, version)
            self.set_version(metric, version)
            self.audit(metric, "rolled back", version)
        return {"id": preset, "active_version": version}
