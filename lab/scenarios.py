"""Validated experiment definitions for the fictional lab."""

from __future__ import annotations

from dataclasses import dataclass

from . import topology as t

MAX_STEPS = 16
MAX_RULES = 32
MAX_SECONDS = 600
WEB = ("allowed", "restricted")
NETWORK = ("outside",)
SEQUENCE_OUTCOMES = {
    "success": ("Success", None),
    "reset": ("TCP reset during TLS setup", "tls-reset"),
    "tls-close": ("TLS setup closed", "https"),
    "dns-unexpected": ("Unexpected DNS answer", "dns-wrong"),
    "dns-timeout": ("DNS timeout", "dns-silence"),
    "http-denied": ("HTTP denial", "http"),
    "tcp-timeout": ("TCP connection timeout", "tcp-drop"),
}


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
    "tls-timeout": Method("TLS handshake timeout", "TLS", conflict="tls-response"),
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
    **{f"tunnel-{key}": Method(f"Drop {title} lab port {port}", "Transport", ("allowed",), "allowed")
       for key, (title, port) in t.TUNNELS.items()},
}


def method_index():
    result = []
    for key, method in METHODS.items():
        # Only the tunnel comparison starts listeners on these ports.
        if key.startswith("tunnel-"):
            continue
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


def expand_clients(selectors, roster=None):
    roster = roster or t.ACTIVE
    return sorted(client.name for client in roster.clients.values()
                  if any(t.in_scope(client, selector) for selector in selectors))


def resolve_rules(rules, roster=None, overrides=None):
    roster = roster or t.ACTIVE
    overrides = overrides or {}
    resolved = []
    terminal = {}
    for rule in rules:
        key, site, value = rule["id"], rule["site"], rule.get("value")
        method = METHODS[key]
        excluded = set(expand_clients(rule.get("except", []), roster))
        clients = []
        for client in expand_clients(rule.get("selectors", rule["clients"]), roster):
            ignored = overrides.get(client, ())
            if client in excluded or key in ignored or "all" in ignored:
                continue
            if method.conflict or method.parameter:
                slot = (method.conflict or key, site, client)
                occupied = terminal.get(slot)
                if occupied is not None and occupied != (key, value):
                    other = METHODS[occupied[0]].label
                    raise ValueError(f"{other} and {method.label} conflict for {client} on {site}. Use separate steps.")
                terminal[slot] = (key, value)
            clients.append(client)
        resolved.append(rule | {"clients": clients})
    return resolved


def normalize_rules(rules):
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError(f"Choose up to {MAX_RULES} methods in a stage.")
    groups = {}
    for rule in rules:
        if not isinstance(rule, dict) or not set(rule) <= {"id", "site", "clients", "value", "except"}:
            raise ValueError("Invalid method definition.")
        key = rule.get("id")
        if not isinstance(key, str) or key not in METHODS:
            raise ValueError("Select a supported lab method.")
        method = METHODS[key]
        site = rule.get("site") or method.default_site
        if site not in method.sites:
            raise ValueError(f"{method.label} does not support the selected destination.")
        selectors, exceptions = rule.get("clients"), rule.get("except", [])
        if (not isinstance(selectors, list) or not selectors or len(selectors) > 256
                or not isinstance(exceptions, list) or len(exceptions) > 256
                or not all(t.valid_scope(item) for item in selectors + exceptions)):
            raise ValueError("Select a client, provider or location from the simulation.")
        value = rule.get("value")
        if method.parameter:
            minimum, maximum, default, _ = method.parameter
            value = default if value is None else value
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"Choose a value from {minimum} to {maximum} for {method.label}.")
        elif value is not None:
            raise ValueError(f"{method.label} does not take a numeric value.")
        groups.setdefault((key, site, value, tuple(sorted(set(exceptions)))), set()).update(selectors)
    return resolve_rules([
        {"id": key, "site": site, "clients": [], "selectors": sorted(selectors),
         **({"except": list(exceptions)} if exceptions else {}),
         **({"value": value} if value is not None else {})}
        for (key, site, value, exceptions), selectors in groups.items()
    ])


def normalize_steps(steps, seconds):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"Provide between 1 and {MAX_STEPS} experiment steps.")
    normalized = []
    for i, step in enumerate(steps, start=1):
        annotations = {"observed_date", "observed_providers", "comparison_providers",
                       "observed_location", "coverage"}
        if not isinstance(step, dict) or not set(step) <= {"id", "label", "seconds", "rules", *annotations}:
            raise ValueError("Invalid experiment step.")
        normalized.append({
            "id": f"step-{i}", "label": label(step.get("label"), f"Step {i}"),
            "seconds": duration(step.get("seconds", seconds)),
            "rules": normalize_rules(step.get("rules", [])),
            **{key: step[key] for key in annotations if key in step},
        })
    return normalized


def tunnel_conditions(tunnel):
    if not isinstance(tunnel, dict) or set(tunnel) != {"client", "condition"}:
        raise ValueError("Choose one tunnel client and a lab condition.")
    client, condition = tunnel["client"], tunnel["condition"]
    if not isinstance(client, str) or client not in t.CLIENTS:
        raise ValueError("Choose a running lab client.")
    choices = {
        "dns": ("False DNS answer", "dns", "restricted"),
        "direct": ("Destination blocked", "ip", "restricted"),
        "relay": ("Relay blocked", "ip", "allowed"),
        **{key: (f"Drop TCP {port}", f"tunnel-{key}", "allowed") for key, (_, port) in t.TUNNELS.items()},
        "shutdown": ("Outside routes down", "shutdown", "outside"),
    }
    if not isinstance(condition, str) or condition not in {"all", *choices}:
        raise ValueError("Unknown tunnel condition.")
    return {key: value for key, value in choices.items() if condition in ("all",key)}


def tunnel_steps(tunnel, seconds, subset=None):
    choices = tunnel_conditions(tunnel)
    client = tunnel["client"]
    return normalize_steps([
        {"label": title, "rules": [{"id": method, "site": site, "clients": [client]}]}
        for key, (title, method, site) in choices.items() if subset is None or key in subset
    ], seconds)


def make_plan(config, *, subset=None):
    seconds = duration(config.get("seconds", 30))
    steady, auto = config.get("steady", False), config.get("auto", True)
    if not isinstance(steady, bool) or not isinstance(auto, bool):
        raise ValueError("Invalid experiment mode.")
    baseline = {"id": "baseline", "label": "Healthy baseline", "seconds": seconds, "rules": []}
    recovery = {"id": "recovery", "label": "Recovery", "seconds": seconds, "rules": []}
    sequence = config.get("sequence")
    tunnel = config.get("tunnel")
    if "tunnel" in config:
        if steady or not auto or set(config) - {"tunnel", "seconds", "auto", "steady"}:
            raise ValueError("Tunnel comparisons use their own automatic stages.")
        steps = tunnel_steps(tunnel, seconds, subset)
        name, scenario, scope = "Tunnel comparison", "tunnel", tunnel["client"]
    elif sequence is not None:
        sequence, steps = make_sequence(sequence, seconds)
        if steady:
            raise ValueError("A sequence needs an experimental phase.")
        name, scenario, scope = "Ordered session replay", "sequence", sequence["client"]
    elif "steps" in config:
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
        **({"sequence": sequence} if sequence else {}),
        **({"tunnel": tunnel} if tunnel else {}),
    }


def make_sequence(sequence, seconds):
    if not isinstance(sequence, dict) or set(sequence) - {"client", "site", "protocol", "outcomes", "snapshot"}:
        raise ValueError("Invalid session sequence.")
    client, site = sequence.get("client"), sequence.get("site", "restricted")
    protocol, outcomes = sequence.get("protocol", "HTTPS"), sequence.get("outcomes")
    if (client not in t.CLIENTS or site not in WEB or protocol not in ("HTTP", "HTTPS")
            or not isinstance(outcomes, list) or not 1 <= len(outcomes) <= MAX_STEPS
            or any(not isinstance(item, str) or item not in SEQUENCE_OUTCOMES for item in outcomes)):
        raise ValueError("Choose a running client, a local site and up to 16 session outcomes.")
    if (protocol == "HTTP" and any(item in ("reset", "tls-close") for item in outcomes)
            or protocol == "HTTPS" and "http-denied" in outcomes):
        raise ValueError("Choose outcomes that apply to the selected protocol.")
    snapshot = sequence.get("snapshot")
    if snapshot is not None and (type(snapshot) is not int or not 0 <= snapshot < len(outcomes)):
        raise ValueError("Choose an outcome from the sequence.")
    sessions = []
    for index in range(len(outcomes)) if snapshot is None else [snapshot]:
        title, method = SEQUENCE_OUTCOMES[outcomes[index]]
        rules = [{"id": method, "site": site, "clients": [client]}] if method else []
        sessions.append({"label": f"Session {index + 1} · {title}", "seconds": max(5, seconds),
                         "rules": rules})
    return ({"client": client, "site": site, "protocol": protocol, "outcomes": outcomes,
             "snapshot": snapshot, "order": "operator-specified"}, normalize_steps(sessions, seconds))


def matching(state, client, *methods, site=None):
    for rule in state.get("rules", ()):
        if rule["id"] in methods and client in rule["clients"] and (site is None or rule["site"] == site):
            return rule
    return None


def recording_model(client_count, rate):
    # Includes repeated packets at observation points, setup and file finalization.
    return {"bytes_per_second": client_count * rate * 1000 / 8 * 4.65,
            "seconds_per_stage": 2, "fixed_bytes": 12 * 1024 * 1024}
