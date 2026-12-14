"""Validated experiment definitions for the fictional lab."""

from __future__ import annotations

from dataclasses import dataclass

from . import topology as t

MAX_STEPS = 16
MAX_RULES = 32
MAX_SECONDS = 600
WEB = ("allowed", "restricted")
NETWORK = ("outside",)


@dataclass(frozen=True)
class Method:
    label: str
    stage: str
    sites: tuple = WEB
    default_site: str = "restricted"
    conflict: str = ""
    parameter: tuple | None = None
    probe: str | None = None


METHODS = {
    "dns": Method("False name not found", "DNS", conflict="dns-answer"),
    "dns-wrong": Method("Unexpected DNS address", "DNS", conflict="dns-answer"),
    "dns-silence": Method("DNS reply withheld", "DNS", conflict="dns-answer"),
    "dns-refused": Method("DNS refusal", "DNS", conflict="dns-answer"),
    "dns-redirect": Method("DNS redirect to a notice", "DNS", conflict="dns-answer"),
    "dns-tcp": Method("DNS over TCP reply withheld", "DNS", probe="DNS TCP"),
    "dns-dot": Method("DNS over TLS interruption", "TLS", probe="DoT"),
    "dns-doh": Method("DNS over HTTPS denial", "HTTP", probe="DoH"),
    "ip": Method("Destination address rejection", "IP"),
    "tcp-drop": Method("Silent TCP drop", "Transport"),
    "port-block": Method("TCP port 443 drop", "Transport"),
    "http": Method("HTTP block page", "HTTP", conflict="http-response"),
    "http-redirect": Method("HTTP redirect to a notice", "HTTP", conflict="http-response"),
    "http-path": Method("HTTP restriction on one path", "HTTP", conflict="http-response", probe="HTTP path"),
    "origin-denial": Method("Origin service denial", "HTTP"),
    "https": Method("TLS handshake close", "TLS", conflict="tls-response"),
    "tls-name": Method("TLS server name restriction", "TLS", conflict="tls-response", probe="TLS name"),
    "tls-reset": Method("TLS connection reset", "TLS", conflict="tls-response"),
    "tls-alert": Method("TLS fatal alert", "TLS", conflict="tls-response"),
    "tls-trust": Method("Certificate name mismatch", "TLS", conflict="tls-response"),
    "udp-drop": Method("UDP drop", "Transport", probe="UDP"),
    "protocol-policy": Method("Protocol allowlist", "Transport", probe="Protocol"),
    "quic-example": Method("QUIC pattern illustration", "Transport", probe="QUIC model"),
    "ipv6-example": Method("IPv6 reachability illustration", "IP", probe="IPv6 model"),
    "regional": Method("Regional outside outage", "Access", NETWORK, "outside"),
    "shutdown": Method("International shutdown", "Access", NETWORK, "outside"),
    "outage-drop": Method("Outside traffic drop with routes still present", "Access", NETWORK, "outside"),
    "access-off": Method("Access link interruption", "Access", NETWORK, "outside"),
    "allowlist": Method("Allow selected destinations", "Access", NETWORK, "outside"),
    "bandwidth": Method("Transfer rate limit", "Performance", WEB, "allowed",
                        parameter=(32, 2000, 160, "kbit/s")),
    "loss": Method("Packet loss", "Performance", WEB, "allowed",
                   parameter=(1, 80, 18, "%")),
    "latency": Method("Added latency", "Performance", WEB, "allowed",
                      parameter=(5, 700, 140, "ms")),
}


def method_index():
    result = []
    for key, method in METHODS.items():
        item = {"id": key, "label": method.label, "stage": method.stage,
                "sites": method.sites, "default_site": method.default_site}
        if method.parameter:
            item["parameter"] = dict(zip(("min", "max", "default", "unit"), method.parameter))
        result.append(item)
    return result


def duration(seconds):
    if type(seconds) is not int or not 3 <= seconds <= MAX_SECONDS:
        raise ValueError("Each stage must be 3 to 600 seconds.")
    return seconds


def label(value, default):
    if value is None:
        return default
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 90 or not value.isprintable():
        raise ValueError("Use a printable label of up to 90 characters.")
    return value.strip()


def expand_clients(selectors):
    if not isinstance(selectors, list) or not 1 <= len(selectors) <= len(t.CLIENTS) + len(t.SCOPES):
        raise ValueError("Select at least one lab client for each method.")
    result = set()
    for selector in selectors:
        if not isinstance(selector, str):
            raise ValueError("Invalid client selection.")
        if selector in t.CLIENTS:
            result.add(selector)
        elif selector in t.SCOPES:
            result.update(c.name for c in t.CLIENTS.values() if t.in_scope(c, selector))
        else:
            raise ValueError("Select a client, provider or region from the simulation.")
    return sorted(result)


def normalize_rules(rules):
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError(f"Choose up to {MAX_RULES} methods in a stage.")
    groups = {}
    terminal = {}
    for rule in rules:
        if not isinstance(rule, dict) or not set(rule) <= {"id", "site", "clients", "value"}:
            raise ValueError("Invalid method definition.")
        key = rule.get("id")
        if not isinstance(key, str) or key not in METHODS:
            raise ValueError("Select a supported lab method.")
        method = METHODS[key]
        site = rule.get("site") or method.default_site
        if site not in method.sites:
            raise ValueError(f"{method.label} does not support the selected destination.")
        clients = expand_clients(rule.get("clients"))
        value = rule.get("value")
        if method.parameter:
            minimum, maximum, default, _ = method.parameter
            value = default if value is None else value
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"Choose a value from {minimum} to {maximum} for {method.label}.")
        elif value is not None:
            raise ValueError(f"{method.label} does not take a numeric value.")
        for client in clients:
            if method.conflict or method.parameter:
                slot = (method.conflict or key, site, client)
                occupied = terminal.get(slot)
                if occupied is not None and occupied != (key, value):
                    other = METHODS[occupied[0]].label
                    raise ValueError(f"{other} and {method.label} conflict for {client} on {site}. Use separate steps.")
                terminal[slot] = (key, value)
        groups.setdefault((key, site, value), set()).update(clients)
    return [{"id": key, "site": site, "clients": sorted(clients),
             **({"value": value} if value is not None else {})}
            for (key, site, value), clients in groups.items()]


def normalize_steps(steps, seconds):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"Provide between 1 and {MAX_STEPS} experiment steps.")
    normalized = []
    for i, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or not set(step) <= {"id", "label", "seconds", "rules"}:
            raise ValueError("Invalid experiment step.")
        normalized.append({
            "id": f"step-{i}", "label": label(step.get("label"), f"Step {i}"),
            "seconds": duration(step.get("seconds", seconds)),
            "rules": normalize_rules(step.get("rules", [])),
        })
    return normalized


def make_plan(config):
    seconds = duration(config.get("seconds", 30))
    steady, auto = config.get("steady", False), config.get("auto", True)
    if not isinstance(steady, bool) or not isinstance(auto, bool):
        raise ValueError("Invalid experiment mode.")
    baseline = {"id": "baseline", "label": "Healthy baseline", "seconds": seconds, "rules": []}
    recovery = {"id": "recovery", "label": "Recovery", "seconds": seconds, "rules": []}
    if "steps" in config:
        if steady:
            raise ValueError("Steady recording uses an unmodified baseline.")
        steps = normalize_steps(config["steps"], seconds)
        scenario, scope = "custom", "custom"
        name = label(config.get("name"), "Combined experiment")
    else:
        scenario, scope = config.get("scenario", "http"), config.get("scope", "region:north")
        if not isinstance(scenario, str) or not isinstance(scope, str) or scenario not in t.SCENARIOS or scope not in t.SCOPES:
            raise ValueError("Select a lab scenario and a valid scope.")
        if scenario == "shutdown":
            scope = "all"
        elif scenario == "regional" and scope == "all":
            raise ValueError("Select a provider or region for this outage.")
        name = t.SCENARIOS[scenario]
        steps = normalize_steps([{"label": name, "rules": [{"id": scenario, "clients": [scope]}]}], seconds)
    plan = [baseline] if steady else [baseline, *steps, recovery]
    protocols = sorted({METHODS[rule["id"]].probe for step in plan for rule in step["rules"]
                        if METHODS[rule["id"]].probe})
    transfer_site = config.get("transfer_site", "restricted" if scenario == "dns" else "allowed")
    if transfer_site not in WEB:
        raise ValueError("Pick one of the two simulated outside download sites.")
    return {
        "name": name, "scenario": scenario, "scope": scope, "seconds": seconds, "steady": steady,
        "auto": auto, "steps": [] if steady else steps, "plan": plan, "total_steps": len(plan),
        "extra_probes": protocols, "transfer_site": transfer_site,
    }


def matching(state, client, *methods, site=None):
    for rule in state.get("rules", ()):
        if rule["id"] in methods and client in rule["clients"] and (site is None or rule["site"] == site):
            return rule
    return None


def recording_model(client_count, rate):
    # Includes repeated packets at observation points, setup and file finalization.
    return {"bytes_per_second": client_count * rate * 1000 / 8 * 4.65,
            "seconds_per_stage": 2, "fixed_bytes": 12 * 1024 * 1024}
