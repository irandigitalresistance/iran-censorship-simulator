"""Research catalog and the scenarios it can open in the local lab."""

import json
from functools import lru_cache

from . import provider_profiles, topology as t
from .common import PROJECT


@lru_cache(maxsize=1)
def research():
    source = PROJECT / "catalog.json"
    if not source.exists():
        return {key: [] for key in ("families", "methods", "behaviors", "sources", "incidents")}
    data = json.loads(source.read_text(encoding="utf-8"))
    data["incidents"] = list(provider_profiles.history(data["incidents"]))
    return data


def one_rule(key, clients, **parameters):
    return {"id": key, "clients": clients, **parameters}


def step(label, *rules, seconds=8):
    return {"label": label, "seconds": seconds, "rules": list(rules)}


def built_in_presets():
    dns = one_rule("dns", ["provider:a"])
    tls = one_rule("https", ["region:north"])
    overlap = {
        "id": "dns-tls-overlap", "title": "DNS and TLS overlap", "kind": "educational",
        "description": "Compare a failed lookup with a separate interruption during secure connection setup.",
        "steps": [step("DNS and TLS enabled", dns, tls), step("DNS restored", tls)],
        "transfer_site": "restricted",
    }
    shaping = {
        "id": "mixed-quality", "title": "Delay, loss and bandwidth", "kind": "educational",
        "description": "Compare the timing of fresh requests with the rate of a continuous download.",
        "steps": [step("Delay and loss",
                       one_rule("latency", ["provider:b"]), one_rule("loss", ["provider:b"])),
                  step("Download rate also limited", one_rule("latency", ["provider:b"]),
                       one_rule("loss", ["provider:b"]), one_rule("bandwidth", ["provider:b"]))],
    }
    presets = [
        {"id": key, "title": title, "kind": "original", "description": "Original lab experiment",
         "steps": [step(title, one_rule(key, ["all" if key == "shutdown" else "region:north"]))],
         "transfer_site": "restricted" if key == "dns" else "allowed"}
        for key, title in t.SCENARIOS.items()
    ]
    history = [{**incident, "kind": "historical", "reference": incident["id"]}
               for incident in research()["incidents"]]
    variants = [
        {"id": incident["id"] + "-variant", "title": incident["title"] + " · Hypothetical",
         "kind": "hypothetical", "reference": incident["id"], "steps": incident["variant_steps"],
         "version": incident["version"],
         "description": "Use local example assignments where no matching evidence was available."}
        for incident in history if incident["variant_steps"]
    ]
    return [*presets, overlap, shaping, *history, *variants, *provider_profiles.presets()]


def configure(config, presets):
    if "preset" not in config:
        return config
    selected = next((item for item in presets if item["id"] == config["preset"]), None)
    if not selected:
        raise ValueError("The selected preset is unavailable.")
    steps = selected["steps"]
    snapshot = config.get("snapshot")
    if snapshot is not None:
        if type(snapshot) is not int or not 0 <= snapshot < len(steps):
            raise ValueError("Select a valid snapshot.")
        steps = [steps[snapshot]]
    return {**config, "steps": steps, "name": selected["title"],
            "reference": selected.get("reference"), "preset_version": selected.get("version"),
            "profile_evidence": selected.get("evidence"), "preset_kind": selected["kind"],
            "historical_variant": False,
            "transfer_site": selected.get("transfer_site", "allowed")}
