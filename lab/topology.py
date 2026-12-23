"""Addresses and identities for the isolated Compose lab."""

from dataclasses import asdict, dataclass
import os
import re

from volunteer import networks

PREFIX = os.getenv("LAB_PREFIX", "10.203")
if not re.fullmatch(r"10\.(0|[1-9][0-9]{0,2})", PREFIX) or int(PREFIX.split(".")[1]) > 255:
    raise ValueError("LAB_PREFIX must be a private 10.x prefix.")
TRANSIT = f"{PREFIX}.200.0/26"
DOMESTIC = f"{PREFIX}.201.0/26"
OUTSIDE = {"allowed": f"{PREFIX}.210.0/29", "restricted": f"{PREFIX}.211.0/29"}
FRONTEND = f"{PREFIX}.220.0/29"
DNS = f"{PREFIX}.201.10"
DOT_PORT = 853
UDP_PORT = 443
ECHO_PORT = 8443
IPV6_MODEL_PORT = 9446
# Each protocol has its own synthetic TCP port, never published on the host.
TUNNELS = {
    "vless": ("VLESS + TLS", 18081),
    "vmess": ("VMess", 18082),
    "trojan": ("Trojan + TLS", 18083),
    "shadowsocks": ("Shadowsocks", 18084),
}
SITE_IPS = {
    "domestic": f"{PREFIX}.201.11",
    "allowed": f"{PREFIX}.210.3",
    "restricted": f"{PREFIX}.211.3",
}
SITE_NAMES = {site: f"{site}.test" for site in SITE_IPS}
GATEWAY = f"{PREFIX}.200.9"
SITES = {f"{site}-web": site for site in SITE_IPS}
SHARED = ("domestic-dns", *SITES, "gateway")
REGIONS = tuple(networks.catalog()["regions"])
DEFAULT_REGIONS = ("north", "central", "south")
# Leave room for an Xray peer, capture and a simultaneous interactive shell.
CLIENT_LIMIT = (56, 6)
ROUTER_LIMIT = (38, 8)
SHARED_LIMITS = {
    "domestic-dns": (40, 6), **{node: (60 if node == "allowed-web" else 44, 8) for node in SITES},
    "gateway": (48, 20), "controller": (168, 72),
}
ROUTER_ADDRESSES = dict(zip(
    ("a", "b", "c", *(f"p{i}" for i in range(4, 59))),
    (n for n in range(2, 63) if n not in (9, 10, 11)),
))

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
    location: str
    provider_id: str


class Roster:
    def __init__(self, data):
        if not isinstance(data, dict) or set(data) != {"version", "slots"}:
            raise ValueError("Invalid lab roster.")
        if type(data["version"]) is not int or data["version"] < 0:
            raise ValueError("Invalid topology revision.")
        slots = data["slots"]
        if not isinstance(slots, dict) or not slots or set(slots) - ROUTER_ADDRESSES.keys():
            raise ValueError("Invalid provider slots.")
        self.version = data["version"]
        self.slots, self.clients, self.routers = {}, {}, {}
        providers, indices = set(), set()
        for slot in ROUTER_ADDRESSES:
            if slot not in slots:
                continue
            entry = slots[slot]
            if not isinstance(entry, dict) or set(entry) != {"provider", "locations"}:
                raise ValueError("Invalid provider assignment.")
            provider_id = entry["provider"]
            if not networks.provider(provider_id) or provider_id in providers:
                raise ValueError("Choose distinct catalog providers.")
            locations = entry["locations"]
            if not isinstance(locations, dict) or not locations:
                raise ValueError("Each provider needs at least one location.")
            providers.add(provider_id)
            self.slots[slot] = {"provider": provider_id, "locations": dict(locations)}
            self.routers[f"router-{slot}"] = slot
            for place, index in locations.items():
                record = networks.location(place)
                if (not record or type(index) is not int or not 11 <= index < 200 or index in indices):
                    raise ValueError("Invalid or conflicting client address or location.")
                indices.add(index)
                name = f"client-{slot}-{place}"
                self.clients[name] = Client(
                    name, slot, record.get("region", place), index, f"{PREFIX}.{index}.3",
                    f"{PREFIX}.{index}.2", f"{PREFIX}.{index}.0/29", f"access{index}", place, provider_id,
                )
        self.by_ip = {client.ip: client for client in self.clients.values()}
        self.nodes = (*self.clients, *self.routers, *SHARED)
        self.capture_nodes = (*self.clients, *SHARED)

    def data(self):
        return {"version": self.version, "slots": self.slots}

    def change(self, provider_id, locations, replace=None):
        provider_id = networks.choose_provider(provider_id) if isinstance(provider_id, str) else ""
        if not provider_id:
            raise ValueError("Choose a provider from the catalog.")
        slots = {key: {"provider": entry["provider"], "locations": dict(entry["locations"])}
                 for key, entry in self.slots.items()}
        existing = next((key for key, entry in slots.items()
                         if networks.choose_provider(entry["provider"]) == provider_id), None)
        if replace is not None:
            if replace not in slots or existing is not None or locations:
                raise ValueError("Replace an active slot with a provider that is not running.")
            slots[replace]["provider"] = provider_id
        else:
            if (not isinstance(locations, list) or not locations or len(locations) > 36
                    or any(not networks.location(place) for place in locations)):
                raise ValueError("Choose one or more regions or provinces.")
            slot = existing or next((key for key in ROUTER_ADDRESSES if key not in slots), None)
            if slot is None:
                raise ValueError("There are no free provider router addresses.")
            entry = slots.setdefault(slot, {"provider": provider_id, "locations": {}})
            places = list(dict.fromkeys(place for place in locations if place not in entry["locations"]))
            if not places:
                raise ValueError("These locations already run for this provider.")
            used = {client.index for client in self.clients.values()}
            free = [index for index in range(11, 200) if index not in used]
            if len(free) < len(places):
                raise ValueError("There are not enough free client addresses.")
            entry["locations"].update(zip(places, free))
        return Roster({"version": self.version + 1, "slots": slots})

    def scopes(self):
        return {"all": "All clients"} | {
            f"region:{key}": val["en"] for key, val in networks.catalog()["regions"].items()
        } | {
            f"province:{key}": val["en"] for key, val in networks.catalog()["provinces"].items()
        } | {
            f"provider:{slot}": networks.provider(entry["provider"])["en"]
            for slot, entry in self.slots.items()
        }

    def view(self, *, legacy=False):
        from .scenarios import method_index

        assigned = {}
        for slot, entry in self.slots.items():
            provider_id = entry["provider"]
            if legacy:
                assigned[slot] = {"name": f"Provider {slot.upper()}"}
            else:
                record = networks.provider(provider_id)
                assigned[slot] = {"id": provider_id, "name": record["en"], "asns": record["asns"],
                                  "access": record["access"]}
        clients = []
        for client in self.clients.values():
            item = asdict(client)
            if legacy:
                item.pop("provider_id")
            clients.append(item)
        return {
            "version": self.version, "catalog_version": None if legacy else networks.catalog()["version"],
            "clients": clients, "providers": assigned, "routers": list(self.routers),
            "sites": SITE_NAMES, "scenarios": SCENARIOS,
            "scopes": ({"all": "All clients"} |
                       {f"region:{r}": r.title() for r in DEFAULT_REGIONS} |
                       {f"provider:{p}": data["name"] for p, data in assigned.items()}) if legacy else self.scopes(),
            "locations": networks.catalog()["regions"] | networks.catalog()["provinces"],
            "nodes": list(self.nodes), "capture_nodes": list(self.capture_nodes), "methods": method_index(),
            "tunnels": [{"id": key, "label": label, "port": port} for key, (label, port) in TUNNELS.items()],
        }


DEFAULT = Roster({"version": 0, "slots": {
    slot: {"provider": provider_id, "locations": dict(zip(DEFAULT_REGIONS, range(first, first + 3)))}
    for slot, provider_id, first in zip(("a", "b", "c"), ("mci", "irancell", "shatel"), (11, 14, 17))
}})


def activate(roster):
    global ACTIVE, PROVIDERS, CLIENTS, ROUTERS, BY_IP, NODE_NAMES, CAPTURE_NODES, SCOPES
    ACTIVE = roster
    PROVIDERS, CLIENTS, ROUTERS, BY_IP = tuple(roster.slots), roster.clients, roster.routers, roster.by_ip
    NODE_NAMES, CAPTURE_NODES, SCOPES = roster.nodes, roster.capture_nodes, roster.scopes()


activate(DEFAULT)


def router_ip(slot, lane):
    return f"{PREFIX}.{lane}.{ROUTER_ADDRESSES[slot]}"


def valid_scope(scope, roster=None):
    if not isinstance(scope, str):
        return False
    roster = roster or ACTIVE
    if scope in roster.scopes() or scope in roster.clients:
        return True
    parts = scope.split(":")
    if len(parts) == 2 and parts[0] == "isp":
        return networks.provider(parts[1]) is not None
    if len(parts) == 3 and parts[0] == "pair":
        return bool(networks.provider(parts[1]) and networks.location(parts[2]))
    return False


def in_scope(client, scope):
    if client is None:
        return False
    return scope in ("all", client.name, f"provider:{client.provider}", f"isp:{client.provider_id}",
                     f"region:{client.region}", f"province:{client.location}",
                     f"pair:{client.provider_id}:{client.location}")


def topology():
    return ACTIVE.view()


def legacy_topology():
    return DEFAULT.view(legacy=True)


def container_limits(roster, name):
    if name in roster.clients:
        return CLIENT_LIMIT
    if name in roster.routers:
        return ROUTER_LIMIT
    return SHARED_LIMITS[name]


def capacity(roster):
    clients, routers = len(roster.clients), len(roster.routers)
    limits = [container_limits(roster, name) for name in (*roster.nodes, "controller")]
    memory_mib, cpu_percent = map(sum, zip(*limits))
    return {
        "containers": len(limits), "clients": clients, "routers": routers,
        "recorders": len(roster.capture_nodes),
        "memory_mib": memory_mib, "cpu_cores": cpu_percent / 100,
    }
