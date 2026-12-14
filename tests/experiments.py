"""End-to-end scenario acceptance against a running instance of this lab."""

import argparse
import collections
import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def api(base, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise AssertionError(exc.read().decode()) from exc


def fetch(base, run, **filters):
    cursor = 0
    result = []
    while True:
        args = urllib.parse.urlencode({"after": str(cursor), "limit": 400, **filters})
        batch = api(base, f"/api/runs/{run}/events?{args}")
        if not batch:
            return result
        result += batch
        cursor = batch[-1]["id"]


def check_summary(summary, topology, scenario, scope):
    rows = summary["probes"]
    clients = topology["clients"]
    before = {(row["client"], row["site"], row["protocol"]) for row in rows
              if row["phase"] == "baseline" and row["outcome"] == "ok"}
    recovery = {(row["client"], row["site"], row["protocol"]) for row in rows
                if row["phase"] == "recovery" and row["outcome"] == "ok"}
    expected = {(c["name"], site, protocol) for c in clients for site in topology["sites"]
                for protocol in ("HTTP", "HTTPS")}
    assert expected <= before, ("missing healthy baseline", sorted(expected - before))
    assert expected <= recovery, ("missing recovery", sorted(expected - recovery))
    affected = {c["name"] for c in clients
                if scope in ("all", f'region:{c["region"]}', f'provider:{c["provider"]}')}
    active = {(row["client"], row["site"], row["protocol"], row["outcome"]) for row in rows
              if row["phase"] == "experiment"}
    expected_failures = set()
    for client in affected:
        if scenario in ("dns", "ip"):
            expected_failures.update((client, "restricted", v, "dns-failed" if scenario == "dns" else "tcp-failed")
                                     for v in ("HTTP", "HTTPS"))
        if scenario in ("http", "https"):
            expected_failures.add((client, "restricted", scenario.upper(),
                                   "http-rejected" if scenario == "http" else "tls-failed"))
        if scenario in ("regional", "shutdown"):
            expected_failures.update((client, site, v, "tcp-failed")
                                     for site in ("allowed", "restricted") for v in ("HTTP", "HTTPS"))
    assert expected_failures <= active, ("targeted effects absent", sorted(expected_failures - active))
    excluded = {row[:3] for row in expected_failures}
    ok = {(client, site, proto) for client, site, proto, result in active if result == "ok"}
    assert expected - excluded <= ok, ("unaffected traffic missing", sorted((expected - excluded) - ok))
    return sorted(affected)


def verify_performance(base, run, scenario, affected):
    if scenario == "bandwidth":
        events = fetch(base, run, kind="transfer", outcome="progress", site="allowed")
        def throughput(phase):
            return statistics.median(e["bps"] for e in events if e["client"] in affected and e["phase"] == phase)
        baseline, experiment, recovery = map(throughput, ("baseline", "experiment", "recovery"))
        assert experiment < baseline * .72 and recovery > experiment * 1.4, (baseline, experiment, recovery)
        return {"median_client_bps": [baseline, experiment, recovery]}
    if scenario == "latency":
        events = fetch(base, run, kind="probe", protocol="HTTP", outcome="ok", site="allowed")
        def delay(phase):
            return statistics.median(e["elapsed_ms"] for e in events if e["client"] in affected
                                     and e["phase"] == phase and e["revision"] == e.get("end_revision"))
        baseline, experiment, recovery = map(delay, ("baseline", "experiment", "recovery"))
        assert experiment > baseline + 100 and recovery < experiment - 100, (baseline, experiment, recovery)
        return {"median_http_ms": [baseline, experiment, recovery]}
    if scenario == "loss":
        values = [e["drops"] for e in fetch(base, run, kind="traffic") if e["client"] in affected]
        assert values and max(values) > 0, values
        return {"largest_observed_queue_drop_count": max(values)}
    if scenario == "dns":
        events = fetch(base, run, kind="transfer", outcome="progress", site="restricted")
        progress = {phase: {e["flow"] for e in events if e["phase"] == phase and e["client"] in affected}
                    for phase in ("baseline", "experiment")}
        assert progress["baseline"] & progress["experiment"], "Existing transfers should survive DNS interference"
        return {"persistent_connections_survived": len(progress["baseline"] & progress["experiment"])}
    return {}


def run_scenario(base, topology, scenario, seconds, scope):
    started = api(base, "/api/runs", {"scenario": scenario, "scope": scope, "seconds": seconds})
    run = started["run"]
    attempt = time.monotonic() + seconds * 3 + 30
    while time.monotonic() < attempt:
        time.sleep(.7)
        status = api(base, "/api/status")
        if status["state"]["run"] != run:
            break
    manifest = api(base, f"/api/runs/{run}/manifest")
    assert manifest["run"]["status"] == "complete", manifest["run"]
    assert {f["node"] for f in manifest["captures"] if f["frames"] > 0} == set(topology["capture_nodes"]), manifest["captures"]
    summary = api(base, f"/api/runs/{run}/summary")
    affected = check_summary(summary, topology, scenario, started["scope"])
    extra = verify_performance(base, run, scenario, affected)
    methods = {d["method"]: d["count"] for d in summary["decisions"]}
    if scenario in ("http", "https", "ip", "dns"):
        assert methods, "No filter decisions were recorded"
    elif scenario in ("regional", "shutdown"):
        assert not methods, "Routing outages must not count as filtering decisions"
    return {
        "scenario": scenario, "run": run, "scope": started["scope"], "affected": affected,
        "files": len(manifest["captures"]), "frames": sum(f["frames"] for f in manifest["captures"]),
        "bytes": sum(f["bytes"] for f in manifest["captures"]), "decisions": methods,
        "ingest_p95_ms": summary["ingest_p95_ms"], **extra,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenarios", nargs="*")
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument("--scope", default="region:north")
    parser.add_argument("--url", default="http://127.0.0.1:8090")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    topology = api(args.url, "/api/topology")
    scenarios = args.scenarios or list(topology["scenarios"])
    results = []
    for scenario in scenarios:
        start = time.monotonic()
        try:
            result = run_scenario(args.url, topology, scenario, args.seconds, args.scope)
            result["status"] = "passed"
        except (AssertionError, ValueError, OSError) as exc:
            result = {"scenario": scenario, "status": "failed", "error": str(exc), "recent_run": api(args.url, "/api/status")["last_run"]}
        results.append(result | {"test_seconds": round(time.monotonic() - start, 1)})
        print(json.dumps(results[-1]), flush=True)
        if args.report:
            args.report.write_text(json.dumps(results, indent=2) + "\n")
    if not all(result["status"] == "passed" for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
