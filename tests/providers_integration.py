"""Verify live provider expansion, recording integrity and ordered session replay."""

import argparse
import collections
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen
import uuid
import zipfile

from experiments import api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from volunteer.report import SCHEMA, TESTS_VERSION, save_report


def wait(check, timeout=50):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.28)
    raise AssertionError("The expected lab state did not arrive")


def run_status(base, run, phase=None):
    info = api(base, "/api/status")
    state = info["state"]
    if state["run"] != run:
        return None
    if phase and state["phase"] != phase:
        return None
    if len(info["acks"]) != len(info["nodes"]) or info["notes"]:
        return None
    return state


def status_of(base, key):
    return next(row for row in api(base, "/api/providers/status")["requests"] if row["id"] == key)


def add(base, provider, locations, *, skip=(), timing="now"):
    input_value = {"provider": provider, "locations": locations, "skip": list(skip), "timing": timing}
    preview = api(base, "/api/providers/preview", input_value)
    request = api(base, "/api/providers/request", input_value | {"version": preview["version"]})
    return request["id"], preview


def added(base, key):
    def done():
        row = status_of(base, key)
        if row["status"] == "failed":
            raise AssertionError(row.get("detail"))
        return row if row["status"] == "complete" else None
    return wait(done, 100)


def outcome(base, run, client, expected, phase="experiment"):
    address = f"/api/runs/{run}/latest?" + urlencode({
        "protocol": "HTTPS", "site": "restricted", "phase": phase})
    return any(row["client"] == client and row["outcome"] == expected for row in api(base, address))


def complete(base, run, expected_recorders):
    wait(lambda: api(base, "/api/status")["state"]["run"] != run, 110)
    manifest = api(base, f"/api/runs/{run}/manifest")
    assert manifest["format"] == "filtering-lab/run-v3"
    assert manifest["run"]["status"] == "complete", manifest["run"]["note"]
    assert len(manifest["recorders"]) == expected_recorders
    assert all(r["kernel_drops"] == 0 for r in manifest["recorders"])
    return manifest


def checksum(base, run, manifest):
    with tempfile.TemporaryFile() as output:
        with urlopen(f"{base}/api/runs/{run}/export", timeout=30) as reply:
            while segment := reply.read(128 * 1024):
                output.write(segment)
        with zipfile.ZipFile(output) as archive:
            saved = json.loads(archive.read("manifest.json"))
            for entry in saved["captures"]:
                with archive.open("captures/" + entry["name"]) as capture:
                    digest = hashlib.sha256()
                    while data := capture.read(128 * 1024):
                        digest.update(data)
                assert digest.hexdigest() == entry["sha256"]
            assert saved["topology_changes"] == manifest["topology_changes"]
            return len(saved["captures"])


def live(base):
    topology = api(base, "/api/topology")
    assert len(topology["nodes"]) == 17, "Start with a new default test project"
    run = api(base, "/api/runs", {"scenario": "dns", "scope": "region:central",
                                  "seconds": 20, "auto": False})["run"]
    wait(lambda: run_status(base, run, "baseline"))
    wait(lambda: outcome(base, run, "client-a-central", "ok", "baseline"))
    for _ in range(3):
        time.sleep(.7)
    state = wait(lambda: run_status(base, run, "baseline"))
    api(base, "/api/action", {"action": "apply", "revision": state["revision"]})
    wait(lambda: outcome(base, run, "client-a-central", "dns-failed"))
    rightel, preview = add(base, "rightel", ["ir-23"])
    assert preview["after"]["containers"] == 20 and preview["after"]["recorders"] == 15
    assert preview["inherits"] == ["dns"]
    first = added(base, rightel)
    print("Fourth provider joined the active recording", flush=True)
    wait(lambda: outcome(base, run, "client-p4-ir-23", "dns-failed"))
    wider, preview = add(base, "rightel", ["north", "south"])
    assert preview["after"]["containers"] == 22 and preview["after"]["recorders"] == 17
    added(base, wider)
    wait(lambda: outcome(base, run, "client-p4-north", "ok"))
    new_location, preview = add(base, "shatel", ["ir-10"], skip=["dns"])
    assert preview["after"]["routers"] == 4 and preview["after"]["containers"] == 23
    added(base, new_location)
    wait(lambda: outcome(base, run, "client-c-ir-10", "ok"))
    print("New province joined an existing router with a manual exception", flush=True)
    state = wait(lambda: run_status(base, run, "experiment"))
    api(base, "/api/action", {"action": "restore", "revision": state["revision"]})
    manifest = complete(base, run, 18)
    transfers = api(base, f"/api/runs/{run}/events?kind=transfer&client=client-a-central&limit=400")
    flows = collections.defaultdict(list)
    for row in transfers:
        if row["outcome"] == "progress":
            flows[row["flow"]].append(row["time_ms"])
    stamp = first["joined_ms"]
    assert any(min(stamps) < stamp < max(stamps) for stamps in flows.values())
    assert len(manifest["initial_topology"]["clients"]) == 9
    assert len(manifest["topology"]["clients"]) == 13
    assert [len(row["added"]) for row in manifest["topology_changes"]] == [1, 2, 1]
    result = {"run": run, "recorders": len(manifest["recorders"]), "verified_files": checksum(base, run, manifest),
              "existing_connection_survived": True, "recording_kept_original_roster": True}
    print(json.dumps(result), flush=True)
    return result


def sequence(base):
    recorders = len(api(base, "/api/topology")["capture_nodes"])
    config = {"seconds": 5, "sequence": {"client": "client-b-central", "outcomes": [
        "reset", "success", "reset", "success", "reset", "reset", "success", "reset", "success", "reset",
    ]}}
    for_replay = []
    for _ in range(2):
        run = api(base, "/api/runs", config)["run"]
        complete(base, run, recorders)
        states = api(base, f"/api/runs/{run}/summary")["sessions"]
        result = [(row["session_index"], row["planned"], row["outcome"], row.get("reason")) for row in states]
        assert len(result) == 10, result
        assert sum(value[2:] == ("tls-failed", "reset") for value in result) == 6, result
        assert sum(value[2] == "ok" for value in result) == 4, result
        for_replay.append(result)
        print("Completed ten-session replay", run, flush=True)
    assert for_replay[0] == for_replay[1]
    snapshots = []
    for index, expected in ((0, "tls-failed"), (1, "ok")):
        options = config | {"sequence": config["sequence"] | {"snapshot": index}}
        replay = api(base, "/api/runs", options)["run"]
        complete(base, replay, recorders)
        states = api(base, f"/api/runs/{replay}/summary")["sessions"]
        assert len(states) == 1 and states[0]["session_index"] == index and states[0]["outcome"] == expected
        snapshots.append(replay)
        print("Completed independent snapshot", replay, flush=True)
    return {"repeatable": True, "snapshots": snapshots, "sessions": for_replay[0]}


def review(base):
    def private(*args):
        return json.loads(subprocess.check_output([sys.executable, "-m", "lab", "review", "--port",
                                                   str(urlsplit(base).port), *args], text=True))

    assert api(base, "/api/topology")["feedback_review"] is False
    roster = api(base, "/api/topology")
    recorders = len(roster["capture_nodes"])
    target, = [c["name"] for c in roster["clients"] if c["provider_id"] == "mci" and c["location"] == "central"]
    background = api(base, "/api/runs", {"scenario": "http", "seconds": 12, "steady": True})["run"]
    profile = "fictional-provider-validation"
    reports = []
    found = []
    with tempfile.TemporaryDirectory() as work:
        for index in range(3):
            name = uuid.uuid4().hex
            data = {"schema": SCHEMA, "report_id": name, "observed_date": "2026-12-15", "profile": profile,
                    "tests_version": TESTS_VERSION, "mode": "online", "verification": "consistent", "region": "central",
                    "reported_isp": "mci", "observed_asn": "AS44244" if index == 0 else "AS197207",
                    "attempts": [{"check": "domestic", "kind": "request", "stage": "https", "outcome": "ok",
                                  "elapsed_ms": 80 + index, "status_code": 200},
                                 {"check": "international", "kind": "request", "stage": "tls", "outcome": "failed",
                                  "elapsed_ms": 200 + index}]}
            path = str(save_report(data, Path(work) / f"report-{index}.zip"))
            imported = private("import", path)
            reports.append(name)
            assert imported["attribution"]["state"] == ("conflict" if index == 0 else "matched")
            if index == 0:
                assert not imported["queued"]
                assert private("import", path)["duplicate"]
                corrected = private("resolve", name, "mci")
                assert corrected["attribution"]["observed_asn"] == "AS44244"
                found.extend(corrected["queued"])
    assert len(found) == 1, found
    complete(base, background, recorders)

    def tested():
        job = next(item for item in private("status")["jobs"] if item["id"] == found[0])
        assert job["status"] != "inconclusive", job
        return job if job["status"] == "ready" else None

    job = wait(tested, 100)
    assert job["source_count"] == 3 and job["eligible_for_approval"]
    assert job["current"] == 0 and job["candidate"] == 100
    for run in job["run_ids"]:
        try:
            api(base, f"/api/runs/{run}/manifest")
        except AssertionError as error:
            assert "No such run" in str(error)
        else:
            raise AssertionError("A private trial is visible in the ordinary run API")
    assert private("decide", job["id"], "approve")["status"] == "approved"
    reviewed = api(base, "/api/runs", {"preset": job["preset_id"], "seconds": 5})["run"]
    manifest = complete(base, reviewed, recorders)
    assert manifest["run"]["config"]["preset_version"] == 1
    assert manifest["run"]["config"]["plan"][1]["rules"][0]["clients"] == [target]
    assert private("rollback", job["preset_id"], "0")["active_version"] == 0
    assert manifest == api(base, f"/api/runs/{reviewed}/manifest")
    serialized = json.dumps(manifest)
    assert all(value not in serialized for value in [profile, *reports])
    assert all(preset["id"] != job["preset_id"] for preset in api(base, "/api/presets")["presets"])
    return {"tested_provider": "mci", "supporting_sessions": job["source_count"], "approval": True,
            "rollback": True, "verified_files": checksum(base, reviewed, manifest)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--only", choices=("live", "sequence", "review"))
    args = parser.parse_args()
    for test in (live, sequence, review):
        if not args.only or test.__name__ == args.only:
            result = test(args.url)
            with args.report.open("a", encoding="utf-8") as file:
                file.write(json.dumps({test.__name__: result}) + "\n")


if __name__ == "__main__":
    main()
