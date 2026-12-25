"""Simulate the documented dependency order, using only synthetic observation flags."""

import json
import sys

STAGES = {
    "63": ["Publication", "Retrieval", "Content verification"],
    "64": ["Request accepted", "Response received", "Content verification"],
}


def replay(method, case):
    if len(case["available"]) != len(STAGES[method]):
        raise ValueError("This model expects three stages")
    events = []
    elapsed = 0
    outcome = "delivered"
    for label, value, delay in zip(STAGES[method], case["available"], case["delay_ms"]):
        elapsed += delay
        if value is None:
            outcome = "unknown"
        elif not value:
            outcome = "interrupted"
        elif elapsed > case["deadline_ms"]:
            outcome = "late"
        events.append(
            {"stage": label, "time_ms": elapsed, "state": "observed" if outcome == "delivered" else outcome}
        )
        if outcome != "delivered":
            break
    return dict(outcome=outcome, events=events)


data = json.load(sys.stdin)
print(json.dumps([replay(data["method"], case) for case in data["cases"]]))
