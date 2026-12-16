"""Combined experiments and historical playback against a disposable lab."""

import argparse
import collections
import hashlib
import json
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from experiments import api, fetch


def wait_for_lab(url, run, deadline):
    until = time.monotonic() + deadline
    while time.monotonic() < until:
        if api(url, "/api/status")["state"]["run"] != run:
            manifest = api(url, f"/api/runs/{run}/manifest")
            assert manifest["run"]["status"] == "complete", manifest["run"].get("note")
            assert len({file["node"] for file in manifest["captures"] if file["frames"]}) == 14
            return manifest
        time.sleep(.4)
    raise AssertionError("The run did not finish in time.")


def one_client(method, client, **kwargs):
    return {"id": method, "clients": ["client-" + client], **kwargs}


def step(name, *rules, seconds=11):
    return {"label": name, "seconds": seconds, "rules": list(rules)}


def outcomes(events, step_id, site, protocol):
    result = collections.defaultdict(list)
    for row in events:
        if (row.get("step_id") == step_id and row["site"] == site and row["protocol"] == protocol
                and row["revision"] == row["end_revision"]):
            result[row["client"]].append(row["outcome"])
    return result


def verify(url, output):
    steps = [
        step("Names and secure setup", {"id": "dns", "clients": ["provider:a"]},
             {"id": "https", "clients": ["region:north"]}),
        step("Names restored", {"id": "https", "clients": ["region:north"]}),
        step("Resolver comparison", one_client("dns-wrong", "a-north"), one_client("dns-silence", "a-central"),
             one_client("dns-refused", "a-south"), one_client("dns-redirect", "b-north"),
             one_client("dns-tcp", "b-central"), one_client("dns-dot", "b-south"),
             one_client("dns-doh", "c-north")),
        step("Web and encrypted setup", one_client("tls-name", "a-north"), one_client("tls-reset", "a-central"),
             one_client("tls-alert", "a-south"), one_client("tls-trust", "b-north"),
             one_client("http-path", "b-central"), one_client("http-redirect", "b-south"),
             one_client("origin-denial", "c-north"), one_client("http", "c-central")),
        step("Transport and reachability", one_client("port-block", "a-north"), one_client("tcp-drop", "a-central"),
             one_client("udp-drop", "a-south"), one_client("protocol-policy", "b-north"),
             one_client("quic-example", "b-central"), one_client("ipv6-example", "b-south"),
             one_client("ip", "c-north"), one_client("allowlist", "c-central"), one_client("outage-drop", "c-south")),
        step("Access link and traffic conditions", one_client("access-off", "a-north"), one_client("loss", "b-north"),
             one_client("latency", "b-north"), one_client("bandwidth", "b-north")),
    ]
    run = api(url, "/api/runs", {"name": "Expansion acceptance", "steps": steps, "seconds": 9})["run"]
    print("Combined experiment", run, flush=True)
    manifest = wait_for_lab(url, run, 125)
    rows = fetch(url, run, kind="probe")
    decisions = fetch(url, run, kind="decision")
    overlap = outcomes(rows, "step-1", "restricted", "HTTPS")
    by_outcome = collections.Counter()
    for attempts in overlap.values():
        assert len(set(attempts)) == 1, attempts
        by_outcome[attempts[0]] += 1
    assert by_outcome == {"dns-failed": 3, "tls-failed": 2, "ok": 4}, by_outcome
    assert not [row for row in decisions if row["step_id"] == "step-1" and row.get("rule_id") == "https"
                and row["client"] == "client-a-north"]
    after = outcomes(rows, "step-2", "restricted", "HTTPS")
    assert sum("tls-failed" in attempts for attempts in after.values()) == 3
    before_after = {
        "baseline": outcomes(rows, "baseline", "restricted", "HTTPS"),
        "recovery": outcomes(rows, "recovery", "restricted", "HTTPS"),
    }
    assert all(len(data) == 9 and all("ok" in outcomes for outcomes in data.values())
               for data in before_after.values())
    expectations = [
        (3, "a-north", "HTTP", "dns-failed"), (3, "a-central", "HTTP", "dns-failed"),
        (3, "a-south", "HTTP", "dns-failed"), (3, "b-north", "HTTP", "dns-redirected"),
        (3, "b-central", "DNS TCP", "dns-failed"), (3, "b-central", "HTTP", "ok"),
        (3, "b-south", "DoT", "tls-failed"), (3, "c-north", "DoH", "http-rejected"),
        (3, "c-south", "DoT", "ok"), (3, "c-south", "DoH", "ok"),
        (4, "a-north", "HTTPS", "tls-failed"), (4, "a-north", "TLS name", "ok"),
        (4, "a-central", "HTTPS", "tls-failed"), (4, "a-south", "HTTPS", "tls-failed"),
        (4, "b-north", "HTTPS", "tls-failed"), (4, "b-central", "HTTP path", "http-rejected"),
        (4, "b-central", "HTTP", "ok"), (4, "b-south", "HTTP", "http-redirected"),
        (4, "c-north", "HTTPS", "http-rejected"), (4, "c-central", "HTTP", "http-rejected"),
        (5, "a-north", "HTTPS", "tcp-failed"), (5, "a-north", "HTTP", "ok"),
        (5, "a-central", "HTTP", "tcp-failed"),
        (5, "a-south", "UDP", "udp-failed"), (5, "b-north", "Protocol", "tcp-failed"),
        (5, "b-central", "QUIC model", "udp-failed"), (5, "b-central", "HTTPS", "ok"),
        (5, "b-south", "IPv6 model", "udp-failed"), (5, "b-south", "HTTPS", "ok"),
        (5, "c-north", "HTTP", "tcp-failed"), (5, "c-central", "HTTP", "tcp-failed"),
        (5, "c-south", "HTTPS", "tcp-failed"),
    ]
    misses = []
    for number, client, protocol, expected in expectations:
        seen = outcomes(rows, f"step-{number}", "restricted", protocol)["client-" + client]
        if expected not in seen:
            misses.append((number, client, protocol, expected, seen))
    assert not misses, misses
    assert "dns-failed" in outcomes(rows, "step-6", "domestic", "HTTP")["client-a-north"]
    assert "ok" in outcomes(rows, "step-6", "domestic", "HTTP")["client-a-south"]
    assert not [row for row in decisions if row.get("rule_id") == "origin-denial"]
    assert [row for row in fetch(url, run, kind="server") if row.get("rule_id") == "origin-denial"]
    qdisc = fetch(url, run, kind="traffic")
    assert any(row.get("drops", 0) > 0 for row in qdisc), qdisc
    checksums = 0
    with tempfile.TemporaryFile() as stream:
        with urllib.request.urlopen(f"{url}/api/runs/{run}/export", timeout=45) as response:
            for block in iter(lambda: response.read(128 * 1024), b""):
                stream.write(block)
        with zipfile.ZipFile(stream) as archive:
            export = json.loads(archive.read("manifest.json"))
            assert export["format"] == "filtering-lab/run-v3"
            assert export["run"]["config"]["plan"] == manifest["run"]["config"]["plan"]
            for record in export["captures"]:
                digest = hashlib.sha256()
                with archive.open("captures/" + record["name"]) as capture:
                    for block in iter(lambda: capture.read(128 * 1024), b""):
                        digest.update(block)
                assert digest.hexdigest() == record["sha256"]
                checksums += 1
    print("Verified", len(expectations), "protocol outcomes and", checksums, "capture checksums", flush=True)
    history = historical(url)
    output.write_text(json.dumps({"run": run, "overlap": dict(by_outcome), "verified": len(expectations),
                                  "captures": checksums, "history": history}, indent=2) + "\n")


def historical(url):
    config = {"preset": "mobile-2022", "seconds": 7, "auto": True}
    sequence = api(url, "/api/runs", config)["run"]
    result = wait_for_lab(url, sequence, 90)
    plan = result["run"]["config"]["plan"]
    historical_steps = [p for p in plan if p["rules"]]
    assert len(historical_steps) >= 2
    assert len({p["id"] for p in plan}) == len(plan)
    assert historical_steps[0]["observed_providers"] == ["mci", "irancell", "rightel"]
    assert historical_steps[0]["comparison_providers"] == ["tci"]
    transfers = fetch(url, sequence, kind="transfer", client="client-c-central")
    progress = collections.defaultdict(set)
    for change in transfers:
        if change.get("outcome") == "progress":
            progress[change["flow"]].add(change["step_id"])
    assert any({"baseline", "step-1", "step-2"} <= stages for stages in progress.values())
    single = api(url, "/api/runs", config | {"snapshot": 1})["run"]
    snapshot = wait_for_lab(url, single, 65)
    selected = snapshot["run"]["config"]
    assert selected["reference"] == "mobile-2022" and selected["snapshot"] == 1 and len(selected["steps"]) == 1
    return {"sequence": sequence, "snapshot": single, "separate_recordings": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8091")
    parser.add_argument("--report", type=Path, default=Path("var/validation/expansion.json"))
    options = parser.parse_args()
    verify(options.url, options.report)
