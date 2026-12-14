"""Addresses and node identities for the isolated Compose lab."""

from dataclasses import asdict, dataclass
import os
import re

PROVIDERS = ("a", "b", "c")
REGIONS = ("north", "central", "south")
PREFIX = os.getenv("LAB_PREFIX", "10.203")
if not re.fullmatch(r"10\.(0|[1-9][0-9]{0,2})", PREFIX) or int(PREFIX.split(".")[1]) > 255:
    raise ValueError("LAB_PREFIX must be a private 10.x prefix.")
TRANSIT = f"{PREFIX}.200.0/28"
DOMESTIC = f"{PREFIX}.201.0/28"
OUTSIDE = {"allowed": f"{PREFIX}.210.0/29", "restricted": f"{PREFIX}.211.0/29"}
FRONTEND = f"{PREFIX}.220.0/29"
DNS = f"{PREFIX}.201.10"
DOT_PORT = 853
UDP_PORT = 443
ECHO_PORT = 8443
IPV6_MODEL_PORT = 9446
SITE_IPS = {
    "domestic": f"{PREFIX}.201.11",
    "allowed": f"{PREFIX}.210.3",
    "restricted": f"{PREFIX}.211.3",
}
SITE_NAMES = {site: f"{site}.test" for site in SITE_IPS}
GATEWAY = f"{PREFIX}.200.9"


@dataclass(frozen=True)
class Client:
    name: str
    provider: str
    region: str
    index: int
    ip: str
    gateway: str
    subnet: str
    interface: str


CLIENTS = {
    (name := f"client-{provider}-{region}"): Client(
        name, provider, region, index, f"{PREFIX}.{index}.3",
        f"{PREFIX}.{index}.2", f"{PREFIX}.{index}.0/29", f"access{index}",
    )
    for index, (provider, region) in enumerate(
        ((p, r) for p in PROVIDERS for r in REGIONS), start=11,
    )
}
BY_IP = {client.ip: client for client in CLIENTS.values()}
ROUTERS = {f"router-{p}": p for p in PROVIDERS}
SITES = {f"{site}-web": site for site in SITE_IPS}
NODE_NAMES = (*CLIENTS, *ROUTERS, "domestic-dns", *SITES, "gateway")
CAPTURE_NODES = (*CLIENTS, "domestic-dns", *SITES, "gateway")
SCENARIOS = {
    "dns": "DNS interference",
    "ip": "IP connectivity failure",
    "http": "HTTP filtering",
    "https": "HTTPS disruption",
    "regional": "Regional outage",
    "shutdown": "International shutdown",
    "bandwidth": "Bandwidth degradation",
    "loss": "Packet loss",
    "latency": "Increased latency",
}
SCOPES = {"all": "All clients"} | {
    f"region:{r}": f"{r.title()} region" for r in REGIONS
} | {f"provider:{p}": f"Provider {p.upper()}" for p in PROVIDERS}


def router_ip(provider, lane):
    return f"{PREFIX}.{lane}.{PROVIDERS.index(provider) + 2}"


def in_scope(client, scope):
    return client is not None and scope in (
        "all", f"provider:{client.provider}", f"region:{client.region}",
    )


def topology():
    from .scenarios import method_index

    return {
        "clients": [asdict(client) for client in CLIENTS.values()],
        "routers": list(ROUTERS), "sites": SITE_NAMES, "scenarios": SCENARIOS,
        "scopes": SCOPES, "nodes": list(NODE_NAMES), "capture_nodes": list(CAPTURE_NODES),
        "methods": method_index(),
    }
