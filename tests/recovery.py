"""Verify local routes, provider controls, archive hashes and failure recovery."""

import hashlib
import json
import os
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

from experiments import api

BASE = os.getenv("LAB_TEST_URL", "http://127.0.0.1:8090")
folder = Path(os.getenv("LAB_TEST_OUTPUT", "var/validation"))
folder.mkdir(parents=True, exist_ok=True)
report = {}


def log(key, value):
    print(key, value, flush=True)
    report[key] = value
    (folder / "checks.json").write_text(json.dumps(report, indent=2) + "\n")


def wait(test, limit=24):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            value = test()
            if value:
                return value
        except (OSError, ValueError):
            pass
        time.sleep(.22)
    raise AssertionError("Lab condition timed out")


def change(action):
    state = api(BASE, "/api/status")["state"]
    return api(BASE, "/api/action", {"action": action, "revision": state["revision"]})


wait(lambda: len(api(BASE, "/api/status")["nodes"]) == 17)
if api(BASE, "/api/status")["state"]["phase"] != "idle":
    raise SystemExit("End the active experiment before running the recovery checks.")
nodes = subprocess.check_output(["docker", "compose", "config", "--services"], text=True).splitlines()
for role in nodes:
    output = subprocess.check_output(["docker", "compose", "exec", "-T", role, "python", "-m", "lab", "verify", role], text=True)
    assert output.strip().endswith("passed"), (role, output)
log("isolated_namespaces", len(nodes))

run = api(BASE, "/api/runs", {"scenario": "regional", "scope": "provider:b",
                              "seconds": 30, "auto": False})["run"]
def state_is(phase):
    return api(BASE, "/api/status")["state"]["phase"] == phase

def probes(phase, site):
    return api(BASE, f"/api/runs/{run}/events?kind=probe&phase={phase}&site={site}&limit=160")

def seen(phase, site, outcome):
    return {row["client"] for row in probes(phase, site) if row["outcome"] == outcome}

clients = {client["name"] for client in api(BASE, "/api/topology")["clients"]}
provider = {name for name in clients if name.startswith("client-b-")}
wait(lambda: state_is("baseline") and seen("baseline", "allowed", "ok") == clients)
change("apply")
wait(lambda: seen("experiment", "allowed", "tcp-failed") == provider
     and seen("experiment", "allowed", "ok") == clients - provider
     and seen("experiment", "domestic", "ok") == clients)
change("restore")
wait(lambda: seen("recovery", "allowed", "ok") == clients)
change("stop")
wait(lambda: state_is("idle"))
manifest = api(BASE, f"/api/runs/{run}/manifest")
assert manifest["run"]["status"] == "complete", manifest["run"]
output = folder / "provider-b.zip"
with urllib.request.urlopen(f"{BASE}/api/runs/{run}/export", timeout=18) as response, output.open("wb") as stream:
    for block in iter(lambda: response.read(65536), b""):
        stream.write(block)
with zipfile.ZipFile(output) as archive:
    recorded = json.loads(archive.read("manifest.json"))
    assert recorded["run"]["id"] == run
    for capture in recorded["captures"]:
        assert hashlib.sha256(archive.read("captures/" + capture["name"])).hexdigest() == capture["sha256"]
    assert archive.getinfo("events.jsonl").file_size > 0
log("manual_provider_b", {"run": run, "affected": sorted(provider), "recovered": 9,
                          "capture_hashes_verified": len(recorded["captures"])})

subprocess.run(["docker", "compose", "stop", "gateway"], check=True, stdout=subprocess.DEVNULL)
try:
    code = '''
import socket
from lab.topology import CLIENTS, SITE_IPS
for address in (SITE_IPS["allowed"], SITE_IPS["restricted"]):
    try:
        socket.create_connection((address, 80), .8).close()
    except OSError:
        pass
    else:
        raise AssertionError("The outside route bypassed the gateway")
from lab.workload import resolve
ip, result = resolve(CLIENTS["client-a-north"], "fresh-gateway-check.domestic.test", {})
assert ip == SITE_IPS["domestic"] and result == "NOERROR"
with socket.create_connection((ip,80),.8) as link:
    link.sendall(b"GET /probe/gateway-check HTTP/1.1\\r\\nHost: domestic.test\\r\\nConnection: close\\r\\n\\r\\n")
    assert b"200 OK" in link.recv(512)
'''
    subprocess.run(["docker", "compose", "exec", "-T", "client-a-north", "python", "-c", code], check=True)
finally:
    subprocess.run(["docker", "compose", "start", "gateway"], check=True, stdout=subprocess.DEVNULL)
log("gateway_failure", "Outside sites unavailable and domestic DNS and HTTP passed")
wait(lambda: len(api(BASE, "/api/status")["nodes"]) == 17)

interrupted = api(BASE, "/api/runs", {"scenario": "http", "scope": "region:north",
                                       "seconds": 15, "auto": False})["run"]
wait(lambda: state_is("baseline"))
subprocess.run(["docker", "compose", "restart", "controller"], check=True, stdout=subprocess.DEVNULL)
wait(lambda: state_is("idle") and len(api(BASE, "/api/status")["nodes"]) == 17)
record = api(BASE, f"/api/runs/{interrupted}/manifest")["run"]
assert record["status"] == "incomplete" and "restarted" in record["note"]
log("controller_restart", {"run": interrupted, "outcome": record["status"]})

manual = api(BASE, "/api/runs", {"preset": "dns-tls-overlap", "seconds": 7, "auto": False})["run"]


def acknowledged(phase):
    status = api(BASE, "/api/status")
    state = status["state"]
    return state if state["phase"] == phase and len(status["acks"]) == 17 else None


wait(lambda: acknowledged("baseline"))
change("next")
initial = wait(lambda: acknowledged("experiment"))
revised = api(BASE, "/api/action", {
    "action": "revise", "revision": initial["revision"], "label": "Keep TLS only", "seconds": 7,
    "rules": [{"id": "https", "clients": ["region:north"]}],
})
assert revised["step_id"] != initial["step_id"] and revised["revision"] == initial["revision"] + 1
assert revised["step_label"] == "Keep TLS only"


def affected_after_revision():
    rows = api(BASE, f"/api/runs/{manual}/events?kind=probe&step_id={revised['step_id']}&site=restricted&limit=80")
    completed = {row["client"]: row["outcome"] for row in rows if row["protocol"] == "HTTPS"
                 and row["end_revision"] == row["revision"]}
    return len(completed) == 9 and all(outcome == ("tls-failed" if name.endswith("-north") else "ok")
                                      for name, outcome in completed.items())


wait(affected_after_revision)
change("restore")
wait(lambda: state_is("idle"))
saved = api(BASE, f"/api/runs/{manual}/manifest")
assert saved["run"]["status"] == "complete", saved["run"]["note"]
assert revised["step_id"] in {step["id"] for step in saved["run"]["config"]["steps"]}
log("manual_revision", {"run": manual, "step": revised["step_id"], "recording": saved["run"]["status"]})
