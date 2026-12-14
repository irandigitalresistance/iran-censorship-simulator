"""Exercise import, queued trials and explicit decisions in a disposable lab."""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments import api
from test_expansion import sample
from volunteer.report import make_zip


def import_report(url, payload):
    request = urllib.request.Request(url + "/api/feedback/import", payload, {"Content-Type": "application/zip"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def accept(url, dest):
    original = api(url, "/api/runs", {"scenario": "http", "seconds": 8, "steady": True})["run"]
    import_results = [import_report(url, make_zip(sample(i))) for i in (901, 902, 903)]
    identifiers = set(import_results[0]["queued"])
    assert identifiers and not import_results[0]["duplicate"], import_results
    repeated = import_report(url, make_zip(sample(901)))
    assert repeated["duplicate"] and not repeated["queued"]
    state = api(url, "/api/status")["state"]
    assert state["run"] == original, state
    analysis = api(url, "/api/feedback")
    assert len(analysis["comparisons"]) >= 12 and len(analysis["aggregate"]) == 2
    assert all(("lab" in row) == (row["kind"] == "request") for row in analysis["comparisons"])
    assert any(j["id"] in identifiers and j["status"] == "queued" for j in analysis["jobs"])
    assert all(j["observations"]["samples"] == 3 for j in analysis["jobs"] if j["id"] in identifiers)
    print("Accepted three reports during a recording. Comparisons queued.", flush=True)
    ready = None
    seen = {}
    deadline = time.monotonic() + 245
    while time.monotonic() < deadline:
        overview = api(url, "/api/feedback")
        jobs = [j for j in overview["jobs"] if j["id"] in identifiers]
        for job in jobs:
            if seen.get(job["id"]) != job["status"]:
                print(job["metric"], job["status"], job["reason"], flush=True)
                seen[job["id"]] = job["status"]
        ready = [j for j in jobs if j["status"] == "ready"]
        if all(j["status"] in ("ready", "inconclusive") for j in jobs):
            break
        time.sleep(1.3)
    assert jobs and all(j["status"] in ("ready", "inconclusive") for j in jobs), jobs
    assert ready, jobs
    assert not any(p["kind"] == "reviewed" for p in api(url, "/api/presets")["presets"])
    chosen = ready[0]
    approved = api(url, "/api/feedback/decision", {"job": chosen["id"], "action": "approve"})
    assert approved["status"] == "approved"
    active = next(p for p in api(url, "/api/presets")["presets"] if p["id"] == chosen["preset_id"])
    assert active["version"] == approved["version"] and active["steps"] == chosen["proposed_steps"]
    rollback = api(url, "/api/feedback/rollback", {"preset": active["id"], "version": 0})
    assert rollback["active_version"] == 0
    assert not any(p["id"] == active["id"] for p in api(url, "/api/presets")["presets"])
    if len(ready) > 1:
        rejected = api(url, "/api/feedback/decision", {"job": ready[1]["id"], "action": "reject"})
        assert rejected["status"] == "rejected"
    record = api(url, f"/api/runs/{original}/manifest")
    assert record["run"]["status"] == "complete"
    assert "AS65001" not in json.dumps(record)
    status = api(url, "/api/feedback")
    actions = [a["action"] for a in status.get("audit", ())]
    assert "approved" in actions and "rolled back" in actions
    result = {"original": original, "jobs": jobs, "approved": approved, "rollback": rollback, "audit": actions}
    dest.write_text(json.dumps(result, indent=2) + "\n")
    print("Approval, rollback and archive privacy passed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8091")
    parser.add_argument("--report", type=Path, default=Path("var/validation/expansion-feedback.json"))
    args = parser.parse_args()
    accept(args.url, args.report)
