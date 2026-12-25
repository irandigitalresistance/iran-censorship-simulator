"""SQLite evidence index and bounded packet archive."""

from collections import OrderedDict
import json
import queue
import re
import shutil
import sqlite3
import threading
import time
import zlib

from . import topology as t
from .common import atomic_json, unix_now

MIB = 1024 * 1024
RUN_KEY = re.compile(r"^[0-9a-f]{16}$")


class BudgetError(ValueError):
    pass


class Store:
    def __init__(self, root, quota):
        self.root, self.quota = root, quota
        self.db_reserve = min(192 * MIB, quota // 5)
        self.database = root / "index.sqlite"
        self.recordings = root / "experiments"
        self.recordings.mkdir(parents=True, exist_ok=True)
        (root / "references").mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.client_labels = OrderedDict()
        self.quota_lock = threading.Lock()
        self.packet_queue = queue.Queue(maxsize=1024)
        self.packet_error = None
        self.packet_bytes = sum(path.stat().st_size for path in self.recordings.glob("*/captures/*.pcap"))
        self.capture_limit = 0
        self.space_sampled = 0.0
        self.db = sqlite3.connect(self.database, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, start_ms INTEGER, end_ms INTEGER,
                status TEXT NOT NULL, config TEXT NOT NULL, note TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE, run TEXT NOT NULL,
                time_ms INTEGER NOT NULL, received_ms INTEGER NOT NULL,
                phase TEXT, kind TEXT NOT NULL, client TEXT, protocol TEXT, site TEXT,
                method TEXT, outcome TEXT, request TEXT, flow TEXT, dns_flow TEXT, body TEXT NOT NULL,
                step_id TEXT, rule_id TEXT, reason TEXT, session_index INTEGER
            );
            CREATE INDEX IF NOT EXISTS run_events ON events(run, id);
            CREATE INDEX IF NOT EXISTS event_flow ON events(run, flow);
            CREATE INDEX IF NOT EXISTS event_kind ON events(run, kind, phase);
            CREATE INDEX IF NOT EXISTS event_request ON events(run, request);
            CREATE TABLE IF NOT EXISTS files (
                run TEXT, name TEXT, content TEXT NOT NULL, PRIMARY KEY (run, name)
            );
            CREATE TABLE IF NOT EXISTS counts (
                run TEXT, node TEXT, protocol TEXT, packets INTEGER, bytes INTEGER,
                PRIMARY KEY (run, node, protocol)
            );
        """)
        with self.db:
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(events)")}
            for column, kind in (("step_id", "TEXT"), ("rule_id", "TEXT"),
                                 ("reason", "TEXT"), ("session_index", "INTEGER")):
                if column not in columns:
                    self.db.execute(f"ALTER TABLE events ADD COLUMN {column} {kind}")
            self.db.execute("UPDATE runs SET end_ms=?, status='incomplete', note='Controller restarted during the recording' "
                            "WHERE status='active'", (unix_now(),))
        self.refresh_space()
        threading.Thread(target=self._packet_worker, daemon=True).start()

    def refresh_space(self):
        """Keep disk checks off the per-recorder reservation path."""
        now = time.monotonic()
        with self.quota_lock:
            recorded = self.packet_bytes
        index_size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                index_size += self.database.with_name(self.database.name + suffix).stat().st_size
            except FileNotFoundError:
                continue
        index_allowance = max(self.db_reserve, index_size + 8 * MIB)
        disk_limit = recorded + max(0, shutil.disk_usage(self.root).free - self.db_reserve)
        with self.quota_lock:
            if now >= self.space_sampled:
                self.capture_limit = min(self.quota - index_allowance, disk_limit)
                self.space_sampled = now

    def remaining(self, *, check_disk=True):
        if check_disk and time.monotonic() - self.space_sampled >= .8:
            self.refresh_space()
        with self.quota_lock:
            return max(0, self.capture_limit - self.packet_bytes)

    def reserve_capture(self, amount):
        with self.quota_lock:
            if amount > self.capture_limit - self.packet_bytes:
                raise BudgetError("Recording budget reached")
            self.packet_bytes += amount

    def release_capture(self, amount):
        with self.quota_lock:
            self.packet_bytes -= amount

    def directory(self, key):
        if not RUN_KEY.fullmatch(key):
            raise ValueError("Invalid run identifier")
        return self.recordings / key

    def create(self, run):
        folder = self.directory(run["run"])
        folder.mkdir()
        with self.lock, self.db:
            self.db.execute("INSERT INTO runs(id,start_ms,status,config) VALUES (?,?,'active',?)",
                            (run["run"], run["requested_ms"], json.dumps(run)))
            self.cache_clients(run["run"], run.get("topology"))

    def update_config(self, key, changes):
        with self.lock, self.db:
            config = self.run(key)["config"] | changes
            self.db.execute("UPDATE runs SET config=? WHERE id=?", (json.dumps(config), key))
            if "topology" in changes:
                self.cache_clients(key, config["topology"])

    def cache_clients(self, key, topology):
        clients = topology.get("clients", ()) if topology else ()
        self.client_labels[key] = ({row["name"]: row for row in clients}, {row["ip"]: row for row in clients})
        self.client_labels.move_to_end(key)
        if len(self.client_labels) > 4:
            self.client_labels.popitem(last=False)

    @staticmethod
    def hydrate(row):
        return dict(row) | {"config": json.loads(row["config"])}

    def list_runs(self, *, include_trials=True):
        with self.lock:
            return [self.hydrate(row) for row in self.db.execute(
                "SELECT * FROM runs WHERE ? OR NOT COALESCE(json_extract(config, '$.trial'),0) "
                "ORDER BY start_ms DESC LIMIT 100", (include_trials,))]

    def comparisons(self, *, start=0, limit=30):
        with self.lock:
            rows = self.db.execute("""SELECT * FROM runs WHERE json_type(config, '$.tunnel')='object'
                AND NOT COALESCE(json_extract(config,'$.trial'),0)
                ORDER BY start_ms DESC,id DESC LIMIT ? OFFSET ?""", (limit, start))
            return [self.hydrate(row) for row in rows]

    def comparison_history(self, series):
        # Pull only the index fields. Saved topologies can be much larger than the trial summary.
        with self.lock:
            rows = self.db.execute("""SELECT id,status,json_extract(config,'$.comparison.index') AS batch
                FROM runs WHERE json_extract(config,'$.comparison.id')=?
                AND NOT COALESCE(json_extract(config,'$.trial'),0) ORDER BY start_ms DESC,id DESC""", (series,))
            return [dict(id=r["id"], status=r["status"], index=r["batch"]) for r in rows]

    def run(self, key):
        with self.lock:
            row = self.db.execute("SELECT * FROM runs WHERE id=?", (key,)).fetchone()
            return self.hydrate(row) if row else None

    def trial_run(self, key):
        with self.lock:
            row = self.db.execute("SELECT * FROM runs WHERE json_extract(config, '$.trial_key')=? LIMIT 1",
                                  (key,)).fetchone()
            return self.hydrate(row) if row else None

    def recent_probes(self, limit=450):
        with self.lock:
            rows = self.db.execute("""
                SELECT e.* FROM events e
                WHERE e.run=(SELECT id FROM runs WHERE status='complete' ORDER BY start_ms DESC LIMIT 1)
                  AND e.kind='probe' AND e.protocol='HTTPS'
                ORDER BY e.id DESC LIMIT ?
            """, (limit,)).fetchall()
        return [self.row_event(row) for row in rows]

    def trial_events(self, run, kind):
        with self.lock:
            rows = self.db.execute("""SELECT * FROM events WHERE run=? AND kind=? ORDER BY time_ms,id""",
                                   (run, kind)).fetchall()
        return [self.row_event(row) for row in rows]

    def finish(self, key, status, note):
        with self.lock, self.db:
            self.db.execute("UPDATE runs SET status=?, end_ms=?, note=? WHERE id=?",
                            (status, unix_now(), note, key))
        atomic_json(self.directory(key) / "manifest.json", self.manifest(key))

    def get_files(self, key):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute(
                "SELECT content FROM files WHERE run=? ORDER BY name", (key,))]

    def manifest(self, key):
        run = self.run(key)
        path = self.directory(key) / "manifest.json"
        if run["status"] != "active" and path.is_file():
            try:
                saved = json.loads(path.read_text())
                if saved.get("run", {}).get("id") == key and saved["run"]["status"] == run["status"]:
                    return saved
            except (OSError, ValueError, AttributeError, KeyError):
                pass
        config = run["config"]
        version = config.get("format", 1)
        topology = config.get("topology") or t.legacy_topology()
        return {
            "format": f"filtering-lab/run-v{version}", "run": run,
            "topology": topology, "captures": self.get_files(key),
            **({"initial_topology": config.get("initial_topology", topology),
                "topology_changes": config.get("topology_changes", [])} if version == 3 else {}),
            "packet_counts": self.packet_counts(key),
            "recorders": self.trial_events(key, "capture"),
        }

    def capture_file(self, run, metadata):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO files(run,name,content) VALUES(?,?,?)",
                            (run, metadata["name"], json.dumps(metadata)))

    def packet_batch(self, run, node, counts, octets, samples):
        try:
            self.packet_queue.put_nowait((run, node, dict(counts), dict(octets), list(samples)))
        except queue.Full:
            self.packet_error = "The live packet index could not keep up. The original capture is separate."

    def _packet_worker(self):
        while True:
            batches = [self.packet_queue.get()]
            until = time.monotonic() + .12
            while len(batches) < 80 and time.monotonic() < until:
                try:
                    batches.append(self.packet_queue.get(timeout=max(0, until - time.monotonic())))
                except queue.Empty:
                    break
            try:
                with self.lock, self.db:
                    for run, node, counts, octets, samples in batches:
                        self.db.executemany(
                            "INSERT INTO counts(run,node,protocol,packets,bytes) VALUES(?,?,?,?,?) "
                            "ON CONFLICT(run,node,protocol) DO UPDATE SET packets=packets+excluded.packets,"
                            "bytes=bytes+excluded.bytes",
                            [(run, node, proto, n, octets[proto]) for proto, n in counts.items()],
                        )
                        self._insert(run, [
                            {"kind": "packet", "uid": f"{run}:{event['file']}:{event['frame']}"} | event
                            for event in samples
                        ])
            except sqlite3.Error as exc:
                self.packet_error = f"Could not update the packet index: {exc}"
            finally:
                for _ in batches:
                    self.packet_queue.task_done()

    def packet_pending(self):
        return self.packet_queue.unfinished_tasks > 0

    def record(self, run, events):
        with self.lock, self.db:
            self._insert(run, events)

    def _insert(self, run, events):
        stamp = unix_now()
        rows = []
        if run not in self.client_labels:
            record = self.run(run)
            self.cache_clients(run, record["config"].get("topology") if record else None)
        by_name, by_ip = self.client_labels[run]
        for original in events:
            event = dict(original)
            client = by_ip.get(event.get("source")) or by_name.get(event.get("client"))
            if client:
                event["client"] = client["name"]
                event.update({field: client[field] for field in ("provider", "region", "provider_id", "location")
                              if field in client})
            when = event.get("time_ms", stamp)
            rows.append((event.get("uid"), run, when, stamp, event.get("phase"), event["kind"],
                         event.get("client"), event.get("protocol"), event.get("site"),
                         event.get("method"), event.get("outcome"), event.get("request"),
                         event.get("flow"), event.get("dns_flow"),
                         zlib.compress(json.dumps(event, separators=(",", ":")).encode(), 1),
                         event.get("step_id"), event.get("rule_id"), event.get("reason"),
                         event.get("session_index")))
        self.db.executemany(
            "INSERT OR IGNORE INTO events(uid,run,time_ms,received_ms,phase,kind,client,protocol,site,method,"
            "outcome,request,flow,dns_flow,body,step_id,rule_id,reason,session_index) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows,
        )

    @staticmethod
    def row_event(row):
        blob = row["body"]
        data = zlib.decompress(blob) if isinstance(blob, bytes) else blob
        return json.loads(data) | {"id": row["id"], "received_ms": row["received_ms"]}

    def events(self, run, filters):
        where = ["run=?"]
        values = [run]
        for field in ("client", "phase", "kind", "protocol", "site", "method", "outcome"):
            if filters.get(field):
                where.append(f"{field}=?")
                values.append(filters[field])
        if filters.get("step_id"):
            where.append("COALESCE(step_id,phase)=?")
            values.append(filters["step_id"])
        if filters.get("visible") == "1":
            where.append("kind != 'packet'")
        if filters.get("after"):
            order = "ASC"
            where.append("id > ?")
            values.append(int(filters["after"]))
        else:
            order = "DESC"
        values.append(min(400, max(1, int(filters.get("limit", 110)))))
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY id {order} LIMIT ?", values,
            ).fetchall()
        return [self.row_event(row) for row in rows]

    def trace(self, run, values):
        keys = [values.get(key) for key in ("flow", "dns_flow", "request") if values.get(key)]
        if not keys:
            return []
        if values.get("request"):
            # Match one repetition. Never attach a neighboring attempt by port alone.
            with self.lock:
                row = self.db.execute(
                    "SELECT * FROM events WHERE run=? AND kind='tunnel' AND request=? LIMIT 1",
                    (run, values["request"])).fetchone()
                if row:
                    check = self.row_event(row)
                    for field in ("flow", "dns_flow"):
                        if check.get(field) and check[field] not in keys:
                            keys.append(check[field])
                    if check.get("relay_port"):
                        others = self.db.execute(
                            "SELECT * FROM events WHERE run=? AND kind='tunnel' AND request!=? AND step_id=?",
                            (run, check["request"], check.get("step_id")))
                        for other in others:
                            row = self.row_event(other)
                            if (row.get("relay_port") == check["relay_port"] and
                                    row.get("source") == check["source"] and
                                    row.get("started_ms",0) <= check["time_ms"]+1 and
                                    row["time_ms"] >= check["started_ms"]-1):
                                return [check | {"trace_quality":"ambiguous", "detail":"Overlapping requests"}]
                        timeline_bounds = (check["started_ms"]-1,check["time_ms"]+1)
                        values = dict(values, since_ms=timeline_bounds[0], until_ms=timeline_bounds[1])
                        outer = f"{check['source']}:%>{check['relay']}:{check['relay_port']}"
                        keys.extend(item[0] for item in self.db.execute(
                            "SELECT DISTINCT flow FROM events WHERE run=? AND kind='packet' "
                            "AND time_ms BETWEEN ? AND ? AND flow LIKE ? LIMIT 24",
                            (run, check["started_ms"] - 1, check["time_ms"] + 1, outer)))
                        keys.extend(item[0] for item in self.db.execute(
                            "SELECT DISTINCT flow FROM events WHERE run=? AND kind='server' AND request=? "
                            "AND flow IS NOT NULL LIMIT 1", (run, check["request"])))
        args = ",".join("?" for _ in keys)
        timeline = ""
        parameters = (run, *keys, *keys, *keys)
        if values.get("since_ms") and values.get("until_ms"):
            timeline = " AND time_ms BETWEEN ? AND ?"
            parameters += (int(values["since_ms"]), int(values["until_ms"]))
        with self.lock:
            result = self.db.execute(
                f"SELECT * FROM events WHERE run=? AND (flow IN ({args}) OR dns_flow IN ({args}) "
                f"OR request IN ({args})){timeline} ORDER BY time_ms,id LIMIT 275",
                parameters,
            ).fetchall()
        return [self.row_event(record) for record in result]

    def packet_counts(self, run):
        with self.lock:
            rows = self.db.execute(
                "SELECT node,protocol,packets,bytes FROM counts WHERE run=? ORDER BY node,protocol", (run,),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_probes(self, run, args):
        extra, values = [], [run]
        for field in ("site", "protocol", "phase", "step_id"):
            if args.get(field):
                extra.append(f"AND {field}=?")
                values.append(args[field])
        with self.lock:
            rows = self.db.execute("""
                SELECT * FROM (SELECT events.*, ROW_NUMBER() OVER (
                    PARTITION BY client,site,protocol ORDER BY time_ms DESC,id DESC
                ) AS recent FROM events WHERE run=? AND kind IN ('probe','tunnel') """ + " ".join(extra) +
                ") WHERE recent=1", values).fetchall()
        return [self.row_event(row) for row in rows]

    def summary(self, run, filters=None):
        filters = filters or {}
        since = max(0, int(filters.get("since_ms", 0)))
        until = min(9_000_000_000_000_000, int(filters.get("until_ms", 9_000_000_000_000_000)))
        with self.lock:
            grouped = [dict(row) for row in self.db.execute("""
                SELECT phase,COALESCE(step_id,phase) AS step_id,client,site,protocol,outcome,
                       reason,COUNT(*) AS count
                FROM events WHERE run=? AND kind IN ('probe','tunnel') AND time_ms>=? AND time_ms<?
                GROUP BY phase,step_id,client,site,protocol,outcome,reason
            """, (run, since, until))]
            decisions = [dict(row) for row in self.db.execute("""
                SELECT method,protocol,rule_id,client,site,phase,COALESCE(step_id,phase) AS step_id,COUNT(*) AS count
                FROM events WHERE run=? AND kind='decision' AND time_ms>=? AND time_ms<?
                GROUP BY method,protocol,rule_id,client,site,step_id,phase ORDER BY count DESC
            """, (run, since, until))]
            sessions = [self.row_event(row) for row in self.db.execute("""
                SELECT * FROM events WHERE run=? AND kind='probe' AND session_index IS NOT NULL ORDER BY session_index,id
            """, (run,))]
            timeline = [dict(row) for row in self.db.execute("""
                SELECT time_ms,phase,step_id FROM events WHERE run=? AND kind='change' ORDER BY time_ms,id
            """, (run,))]
            delay = [row[0] for row in self.db.execute("""
                SELECT MAX(0,received_ms-time_ms) FROM events
                WHERE run=? AND kind IN ('probe','decision','change','transfer','tunnel')
                ORDER BY id DESC LIMIT 3000
            """, (run,))]
        delay.sort()
        return {"probes": grouped, "decisions": decisions, "sessions": sessions, "timeline": timeline,
                "ingest_p95_ms": delay[int((len(delay) - 1) * .95)] if delay else None,
                "packets": self.packet_counts(run)}

    def export_captures(self, run, manifest):
        """Check finished segments before sending response headers, including rotated files."""
        directory = self.directory(run) / "captures"
        items = {}
        for record in manifest.get("captures", []):
            name = record["name"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]+[.]pcap", name) or name in items:
                raise ValueError("Invalid capture filename in recording manifest")
            file = directory / name
            if file.is_symlink() or not file.is_file() or file.stat().st_size != record["bytes"]:
                raise ValueError(f"Missing or incomplete capture {name}. Export stopped.")
            items[name] = (file, record.get("sha256"))
        # Interrupted runs may also contain unfinished segments that were never indexed.
        if not items or manifest["run"]["status"] != "complete":
            if directory.is_dir():
                for path in directory.iterdir():
                    if path.suffix == ".pcap" and not path.is_symlink() and path.is_file():
                        items.setdefault(path.name, (path, None))
        return list(items.values())

    def export_events(self, run, stream):
        cursor = 0
        while batch := self.events(run, {"after": str(cursor), "limit": 400}):
            for event in batch:
                stream.write((json.dumps(event, separators=(",", ":")) + "\n").encode())
            cursor = batch[-1]["id"]

    def remove(self, run):
        folder = self.directory(run)
        with self.lock:
            size = sum(path.stat().st_size for path in folder.glob("captures/*.pcap"))
            if folder.exists():
                shutil.rmtree(folder)
            self.release_capture(size)
            self.client_labels.pop(run, None)
            with self.db:
                for table in ("events", "counts", "files"):
                    self.db.execute(f"DELETE FROM {table} WHERE run=?", (run,))
                self.db.execute("DELETE FROM runs WHERE id=?", (run,))
