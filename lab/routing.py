"""Local Linux routing and traffic conditions for the fixed Compose topology."""

import json

from . import topology as t
from .common import remove_default_routes, run_command

PERFORMANCE = {"bandwidth": ("rate", "kbit"), "loss": ("loss", "%"), "latency": ("delay", "ms")}
GATEWAY_FILTERS = {"ip", "tcp-drop", "port-block", "udp-drop", "quic-example", "protocol-policy", "ipv6-example"}
ROUTER_FILTERS = {"regional", "shutdown", "outage-drop", "access-off", "allowlist", *PERFORMANCE}
EXPERIMENT_CHAIN = "LAB_EXPERIMENT"
GATEWAY_MATCHES = {
    "tcp-drop": (("tcp", None),),
    "port-block": (("tcp", 443),),
    "udp-drop": (("udp", t.ECHO_PORT), ("udp", t.UDP_PORT), ("udp", t.IPV6_MODEL_PORT)),
    "quic-example": (("udp", t.UDP_PORT),),
    "protocol-policy": (("tcp", t.ECHO_PORT), ("udp", t.ECHO_PORT)),
    "ipv6-example": (("udp", t.IPV6_MODEL_PORT),),
}


def add_route(subnet, gateway, interface):
    run_command("ip", "-4", "route", "replace", subnet, "via", gateway, "dev", interface)


def own_clients(node):
    if node == "gateway":
        return list(t.CLIENTS.values())
    return [client for client in t.CLIENTS.values() if client.provider == t.ROUTERS[node]]


def initialize(node):
    isolate_namespace()
    remove_default_routes()
    if node in t.CLIENTS:
        client = t.CLIENTS[node]
        for network in (t.DOMESTIC, *t.OUTSIDE.values()):
            add_route(network, client.gateway, "data")
    elif node in t.ROUTERS:
        for subnet in t.OUTSIDE.values():
            add_route(subnet, t.GATEWAY, "transit")
    elif node == "gateway":
        for client in t.CLIENTS.values():
            add_route(client.subnet, t.router_ip(client.provider, 200), "transit")
    elif node in ("domestic-dns", "domestic-web"):
        for client in t.CLIENTS.values():
            add_route(client.subnet, t.router_ip(client.provider, 201), "data")
    else:
        site = t.SITES[node]
        for client in t.CLIENTS.values():
            add_route(client.subnet, t.SITE_IPS[site][:-1] + "2", "data")

    if node in t.ROUTERS or node == "gateway":
        run_command("iptables", "-w", "-N", EXPERIMENT_CHAIN, check=False)
        run_command("iptables", "-w", "-I", "FORWARD", "1", "-j", EXPERIMENT_CHAIN)
        for client in own_clients(node):
            priority = str(100 + client.index)
            run_command("ip", "rule", "del", "pref", priority, check=False)
            run_command("ip", "rule", "add", "pref", priority, "from", client.ip + "/32",
                        "lookup", str(client.index))
        clear_conditions(node)


def clear_conditions(node):
    if node not in t.ROUTERS and node != "gateway":
        return
    run_command("iptables", "-w", "-F", EXPERIMENT_CHAIN)
    for client in own_clients(node):
        result = run_command("ip", "route", "show", "table", str(client.index), check=False)
        if result.stdout.strip():
            run_command("ip", "route", "flush", "table", str(client.index))
        if node != "gateway":
            run_command("tc", "qdisc", "del", "dev", client.interface, "root", check=False)


def node_rules(node, state):
    keys = GATEWAY_FILTERS if node == "gateway" else ROUTER_FILTERS
    return [rule for rule in state.get("rules", ()) if rule["id"] in keys]


def unreachable(client, subnet):
    run_command("ip", "route", "replace", "unreachable", subnet, "table", str(client.index))


def drop_between(client, destination, protocol=None, port=None):
    prefix = ("iptables", "-w", "-A", EXPERIMENT_CHAIN)
    for src, dst, port_flag in ((client.ip, destination, "--dport"), (destination, client.ip, "--sport")):
        proto_args = ["-p", protocol] if protocol else []
        port_args = [port_flag, str(port)] if port else []
        run_command(*prefix, "-s", src, "-d", dst, *proto_args, *port_args, "-j", "DROP")


def shape(client, rules):
    interface = client.interface
    filters = []
    for site in ("allowed", "restricted"):
        settings = {rule["id"]: rule["value"] for rule in rules if rule["site"] == site}
        general = {key: value for key, value in settings.items() if key != "bandwidth"}
        if "bandwidth" in settings:
            filters.append((site, True, settings))
        if general:
            filters.append((site, False, general))
    if not filters:
        return
    run_command("tc", "qdisc", "replace", "dev", interface, "root", "handle", "1:",
                "prio", "bands", str(len(filters) + 1), "priomap", *(["0"] * 16))
    for i, (site, transfer, settings) in enumerate(filters, start=2):
        netem = [flag for key, (option, unit) in PERFORMANCE.items() if key in settings
                 for flag in (option, f"{settings[key]}{unit}")]
        run_command("tc", "qdisc", "replace", "dev", interface, "parent", f"1:{i}",
                    "handle", f"{i}0:", "netem", "limit", "256", *netem)
        port_match = ["match", "ip", "sport", "8081", "0xffff"] if transfer else []
        run_command("tc", "filter", "add", "dev", interface, "protocol", "ip", "parent", "1:",
                    "prio", str(i), "u32", "match", "ip", "src", t.SITE_IPS[site] + "/32",
                    *port_match, "flowid", f"1:{i}")


def condition(client, rule):
    key, site = rule["id"], rule["site"]
    if key == "ip":
        unreachable(client, t.OUTSIDE[site])
        return "address restriction", f"{site.title()} site rejected at gateway"
    if key in ("regional", "shutdown"):
        for subnet in t.OUTSIDE.values():
            unreachable(client, subnet)
        return "routing outage", "Both outside routes unavailable"
    if key == "allowlist":
        unreachable(client, t.OUTSIDE["restricted"])
        return "destination allowlist", "Allowed and domestic sites remain reachable"
    if key in ("access-off", "outage-drop"):
        networks = list(t.OUTSIDE.values())
        if key == "access-off":
            networks.append(t.DOMESTIC)
        for network in networks:
            drop_between(client, network)
        return ("access outage" if key == "access-off" else "forwarding outage"), "Traffic stopped at provider"
    for protocol, port in GATEWAY_MATCHES[key]:
        drop_between(client, t.SITE_IPS[site], protocol, port)
    return "gateway filter", f"Local transport rule for the {site} fixture"


def apply_conditions(node, state, previous):
    if node not in t.ROUTERS and node != "gateway":
        return []
    rules = node_rules(node, state)
    if rules == node_rules(node, previous):
        return []
    clear_conditions(node)
    descriptions = []
    try:
        for client in own_clients(node):
            selected = [rule for rule in rules if client.name in rule["clients"]]
            shaping = [rule for rule in selected if rule["id"] in PERFORMANCE]
            shape(client, shaping)
            for rule in selected:
                key = rule["id"]
                if key in PERFORMANCE:
                    option, unit = PERFORMANCE[key]
                    method, detail = f"traffic {key}", f"{option} {rule['value']}{unit} on {rule['site']} replies"
                else:
                    method, detail = condition(client, rule)
                descriptions.append((client.name, key, method, detail))
    except (RuntimeError, OSError):
        clear_conditions(node)
        raise
    return descriptions


def traffic_totals(node):
    if node not in t.ROUTERS:
        return []
    records = []
    for client in own_clients(node):
        counters = json.loads(run_command("tc", "-j", "-s", "qdisc", "show",
                                         "dev", client.interface).stdout)
        for item in counters:
            if item.get("kind") == "netem":
                records.append((client.name, {
                    "packets": item.get("packets", 0), "bytes": item.get("bytes", 0),
                    "drops": item.get("drops", 0), "backlog": item.get("backlog", 0),
                }))
    return records


def isolate_namespace(dashboard=False):
    """Restrict network egress inside each container before serving traffic."""
    run_command("iptables", "-w", "-P", "OUTPUT", "DROP")
    run_command("iptables", "-w", "-F", "OUTPUT")
    run_command("iptables", "-w", "-A", "OUTPUT", "-d", "127.0.0.11", "-j", "DROP")
    run_command("iptables", "-w", "-A", "OUTPUT", "-o", "lo", "-j", "ACCEPT")
    if dashboard:
        run_command("iptables", "-w", "-A", "OUTPUT", "-m", "conntrack",
                    "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT")
        return
    addresses = json.loads(run_command("ip", "-j", "-4", "addr").stdout)
    for link in addresses:
        for address in link.get("addr_info", []):
            ip = address["local"]
            if not ip.startswith(t.PREFIX + "."):
                continue
            host_bridge = ip.rsplit(".", 1)[0] + ".1"
            run_command("iptables", "-w", "-A", "OUTPUT", "-d", host_bridge, "-j", "DROP")
    run_command("iptables", "-w", "-A", "OUTPUT", "-d", t.PREFIX + ".0.0/16", "-j", "ACCEPT")
    run_command("iptables", "-w", "-P", "INPUT", "DROP")
    run_command("iptables", "-w", "-F", "INPUT")
    run_command("iptables", "-w", "-A", "INPUT", "-i", "lo", "-j", "ACCEPT")
    for link in addresses:
        for address in link.get("addr_info", []):
            ip = address["local"]
            if ip.startswith(t.PREFIX + "."):
                host_bridge = ip.rsplit(".", 1)[0] + ".1"
                run_command("iptables", "-w", "-A", "INPUT", "-s", host_bridge, "-j", "DROP")
    run_command("iptables", "-w", "-A", "INPUT", "-s", t.PREFIX + ".0.0/16", "-j", "ACCEPT")
    run_command("iptables", "-w", "-P", "FORWARD", "DROP")
    run_command("iptables", "-w", "-F", "FORWARD")
    run_command("iptables", "-w", "-A", "FORWARD", "-s", t.PREFIX + ".0.0/16",
                "-d", t.PREFIX + ".0.0/16", "-j", "ACCEPT")
