"""Verify full saved comparisons on the loopback lab without starting a run."""

import argparse
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.compare_cli import request


def verify(port, record):
    assert re.fullmatch(r"[a-f0-9]{16}", record)
    base = "runs/" + record
    response = request(port, base + "/comparison")
    assert response["record"]["status"] == "complete"
    cfg = response["record"]["config"]
    trials = cfg["tunnel"].get("trials", 1)
    summary = response["summary"]
    assert summary["planned"] == summary["valid"] == 50 * trials
    assert summary["passed"] == 35 * trials
    assert not (summary["excluded"] or summary["missing"] or summary["warnings"])
    cursor = 0
    events = []
    while True:
        page = request(port, base + f"/events?kind=tunnel&after={cursor}")
        if not page:
            break
        assert page[0]["id"] > cursor
        cursor = page[-1]["id"]
        events.extend(page)
    assert len({r["repetition_id"] for r in events}) == len(events) == 50 * trials
    assert len({r["request"] for r in events}) == len(events)
    trace_count = 0
    for row in events:
        if row["step_id"] != "step-4" or row["path"] != "vless":
            continue
        trace = request(port, base + "/trace?request=" + row["request"])
        assert [r["request"] for r in trace if r["kind"] == "tunnel"] == [row["request"]]
        assert any(r["kind"] == "packet" for r in trace)
        assert not any(r.get("node") == "restricted-web" for r in trace)
        trace_count += 1
    assert trace_count == trials
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "recording.zip"
        request(port, base + "/export", output=dest)
        with zipfile.ZipFile(dest) as bundle:
            assert bundle.testzip() is None
            saved = json.loads(bundle.read("comparison.json"))
            manifest = json.loads(bundle.read("manifest.json"))
            assert "trial_key" not in manifest["run"]["config"]
            assert all("/control/" not in f and ".." not in f for f in bundle.namelist())
            assert saved == {k: v for k, v in summary.items() if k != "runs"}
            assert sum(1 for n in bundle.namelist() if n.startswith("captures/")) > 0
            with bundle.open("events.jsonl") as stream:
                exported = [r["request"] for r in map(json.loads, stream) if r["kind"] == "tunnel"]
                assert sorted(exported) == sorted(r["request"] for r in events)
    return dict(
        trials=trials,
        planned=summary["planned"],
        valid=summary["valid"],
        passed=summary["passed"],
        failed=summary["valid"] - summary["passed"],
        excluded=summary["excluded"],
        missing=summary["missing"],
        sample_traces=trace_count,
        export_matches=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("runs", nargs="+")
    args = p.parse_args()
    print(json.dumps([verify(args.port, run) for run in args.runs], indent=2))
