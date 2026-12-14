"""Measure concurrent use by the 18 Compose services under continuous recording."""

import argparse
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

from experiments import api

UNITS = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3,
         "kB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3}


def memory(value):
    amount, unit = re.fullmatch(r"([0-9.]+)\s*([A-Za-z]+)", value.split("/")[0].strip()).groups()
    return float(amount) * UNITS[unit]


def sample(container_ids):
    records = subprocess.check_output(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *container_ids],
        text=True, timeout=10,
    ).splitlines()
    rows = [json.loads(row) for row in records]
    assert len(rows) == len(container_ids), "Some project containers were absent during sampling."
    return {
        "time_ms": int(time.time() * 1000),
        "memory_bytes": round(sum(memory(row["MemUsage"]) for row in rows)),
        "cpu_cores": round(sum(float(row["CPUPerc"].rstrip("%")) for row in rows) / 100, 4),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8090")
    p.add_argument("--seconds", type=int, default=600)
    p.add_argument("--report", type=Path, default=Path("var/capacity.json"))
    p.add_argument("--combined", action="store_true", help="Include a mixed experiment and its control phases")
    p.add_argument("--volunteer-zip", type=Path, help="Import a fictional report during the measurement")
    args = p.parse_args()
    ids = subprocess.check_output(["docker", "compose", "ps", "-q"], text=True).splitlines()
    details = json.loads(subprocess.check_output(["docker", "inspect", *ids], text=True))
    count = len(api(args.url, "/api/topology")["nodes"]) + 1
    assert len(ids) == count, f"Expected {count} live project containers."
    memory_limit = sum(item["HostConfig"]["Memory"] for item in details)
    cpu_limit = sum(item["HostConfig"]["NanoCpus"] for item in details) / 1e9
    assert memory_limit <= 1024 ** 3 and cpu_limit <= 2, (memory_limit, cpu_limit)

    config = {"scenario": "http", "scope": "region:north", "seconds": args.seconds, "steady": True}
    if args.combined:
        length = max(3, args.seconds // 3)
        config = {"name": "Capacity with overlapping methods", "seconds": length, "steps": [{
            "label": "Latency, loss and address restriction", "seconds": length,
            "rules": [{"id": "latency", "clients": ["provider:b"]}, {"id": "loss", "clients": ["provider:b"]},
                      {"id": "ip", "clients": ["region:north"]}],
        }]}
    run = api(args.url, "/api/runs", config)["run"]
    report = {"run": run, "seconds": args.seconds, "containers": count, "samples": [], "combined": args.combined,
              "configured_memory_bytes": memory_limit, "configured_cpu_cores": cpu_limit}
    print(f"Recording {run} for {args.seconds} seconds", flush=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    elapsed = time.monotonic()
    while time.monotonic() - elapsed < args.seconds + 30:
        status = api(args.url, "/api/status")
        if status["state"]["run"] != run:
            break
        if status["state"]["phase"] in ("baseline", "experiment", "recovery"):
            report["samples"].append(sample(ids))
            if args.volunteer_zip and "imported_during_recording" not in report:
                request = urllib.request.Request(args.url + "/api/feedback/import", args.volunteer_zip.read_bytes(),
                                                 {"Content-Type": "application/zip"})
                with urllib.request.urlopen(request, timeout=8) as response:
                    result = json.load(response)
                    report["imported_during_recording"] = not result["duplicate"]
        args.report.write_text(json.dumps(report, indent=2) + "\n")
        time.sleep(6)

    manifest = api(args.url, f"/api/runs/{run}/manifest")
    report["archive_status"] = manifest["run"]["status"]
    report["archive_notes"] = manifest["run"]["note"]
    report["captures"] = len(manifest["captures"])
    report["observed_nodes"] = sorted({file["node"] for file in manifest["captures"] if file["frames"] > 0})
    report["frames"] = sum(file["frames"] for file in manifest["captures"])
    report["archive_bytes"] = sum(file["bytes"] for file in manifest["captures"])
    report["peak_memory_bytes"] = max((s["memory_bytes"] for s in report["samples"]), default=0)
    report["peak_cpu_cores"] = max((s["cpu_cores"] for s in report["samples"]), default=0)
    report["ingest_p95_ms"] = api(args.url, f"/api/runs/{run}/summary")["ingest_p95_ms"]
    report["recorder_kernel_drops"] = {
        node["node"]: node.get("kernel_drops") for node in manifest["recorders"]
    }
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "samples"}), flush=True)
    assert report["archive_status"] == "complete", report["archive_notes"]
    assert len(report["observed_nodes"]) == 14, report["observed_nodes"]
    assert len(report["recorder_kernel_drops"]) == 14 and not any(report["recorder_kernel_drops"].values())
    assert report["samples"] and all(
        s["memory_bytes"] <= 1024 ** 3 and s["cpu_cores"] <= 2 for s in report["samples"]
    ), "The lab exceeded its aggregate budget."


if __name__ == "__main__":
    main()
