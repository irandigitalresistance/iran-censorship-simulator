"""Verify the network namespace in each project container."""

import json
import socket
import uuid

from . import dnswire, topology as t
from .common import control_request, outbound_default_routes, run_command


def run(node):
    if node != "controller":
        state = control_request(f"/state?node={node}")
        if "roster" in state:
            t.activate(t.Roster(state["roster"]))
    if node not in ("controller", *t.NODE_NAMES):
        raise SystemExit("Unknown lab node")
    assert not outbound_default_routes(), f"{node} has an external default route"
    for family, example in (("-4", "192.0.2.7"), ("-6", "2001:db8::7")):
        route = run_command("ip", family, "route", "get", example, check=False)
        assert route.returncode, f"{node} reaches a non-lab test address"
    rules = run_command("iptables", "-S", "OUTPUT").stdout
    assert "-P OUTPUT DROP" in rules
    run_command("iptables", "-C", "OUTPUT", "-d", "127.0.0.11", "-j", "DROP")
    if node != "controller":
        addresses = json.loads(run_command("ip", "-j", "-4", "addr").stdout)
        for device in addresses:
            for address in device.get("addr_info", []):
                ip = address["local"]
                if ip.startswith(t.PREFIX + "."):
                    bridge = ip.rsplit(".", 1)[0] + ".1"
                    run_command("iptables", "-C", "OUTPUT", "-d", bridge, "-j", "DROP")
        # No dashboard route over the Unix management channel.
        assert run_command("ip", "-4", "route", "get", f"{t.PREFIX}.220.2",
                           check=False).returncode
    if node in t.CLIENTS:
        name = f"verify-{uuid.uuid4().hex[:10]}.invalid"
        identifier = 11079
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(1)
            client.connect((t.DNS, 53))
            client.send(dnswire.query(name, identifier))
            answer, result = dnswire.response_address(client.recv(4096), name, identifier)
            assert not answer and result == "NXDOMAIN", (node, result)
    print(f"{node}: routes, egress policy and applicable DNS checks passed")
