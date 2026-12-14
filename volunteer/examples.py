"""Generate fictional ZIP inputs for testing the local feedback loop."""

import argparse
from pathlib import Path

from .report import SCHEMA, TESTS_VERSION, save_report


def sample(index):
    delay = 640 + index * 5
    rate = 185 + index * 10
    reconnect = 8100 + index * 300
    duration = reconnect + 1750
    return {
        "schema": SCHEMA, "report_id": f"{index:032x}", "profile": "fictional-example",
        "observed_date": "2026-12-12", "tests_version": TESTS_VERSION,
        "mode": "online", "verification": "unavailable",
        "attempts": [
            {"check": "domestic", "kind": "request", "stage": "https", "outcome": "ok",
             "elapsed_ms": 65 + index * 4, "status_code": 200},
            {"check": "international", "kind": "request", "stage": "https", "outcome": "ok",
             "elapsed_ms": delay, "status_code": 200, "events": [
                 {"offset_ms": 0, "event": "started"},
                 {"offset_ms": 15, "event": "dns-ok"},
                 {"offset_ms": 38, "event": "tcp-ok"},
                 {"offset_ms": 92, "event": "tls-ok"},
                 {"offset_ms": delay - 1, "event": "https-ok"},
                 {"offset_ms": delay, "event": "completed"},
             ]},
            {"check": "international", "kind": "transfer", "stage": "transfer", "outcome": "ok",
             "elapsed_ms": duration, "status_code": 200, "throughput_kbps": rate,
             "events": [
                 {"offset_ms": 0, "event": "started"},
                 {"offset_ms": 800, "event": "transfer-started"},
                 {"offset_ms": 1100, "event": "stalled"},
                 {"offset_ms": reconnect, "event": "reconnected"},
                 {"offset_ms": duration, "event": "completed"},
             ]},
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="New folder for three fictional reports")
    args = parser.parse_args(argv)
    args.folder.mkdir(parents=True, exist_ok=False)
    for index in range(1, 4):
        save_report(sample(index), args.folder / f"fictional-report-{index}.zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
