import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from lab import routing, scenarios, ssh_cli, topology as t, tunnels
from lab.store import MIB, Store


class TunnelTests(unittest.TestCase):
    def setUp(self):
        self.client = t.DEFAULT.clients["client-a-north"]
        self.selection = {"client": self.client.name, "condition": "all"}

    def test_scoped_plan_and_port_matches(self):
        self.assertEqual(scenarios.method_index()[0]["id"], "dns")
        self.assertFalse(any(row["id"].startswith("tunnel-") for row in scenarios.method_index()))
        plan = scenarios.make_plan({"seconds": 3, "tunnel": self.selection})
        self.assertEqual(len(plan["plan"]), 10)
        self.assertEqual(plan["plan"][0]["id"], "baseline")
        self.assertEqual(plan["plan"][-1]["id"], "recovery")
        for stage in plan["steps"]:
            self.assertEqual(stage["rules"][0]["clients"], [self.client.name])
        for key, (_, port) in t.TUNNELS.items():
            single = scenarios.make_plan({"tunnel": self.selection | {"condition": key}})
            self.assertEqual(len(single["plan"]), 3)
            rule, = single["steps"][0]["rules"]
            self.assertEqual(rule["site"], "allowed")
            self.assertEqual(routing.GATEWAY_MATCHES[rule["id"]], (("tcp", port),))

    def test_never_accept_external_targets_or_custom_peers(self):
        for invalid in [None, {}, self.selection | {"client": "gateway"},
                        self.selection | {"condition": ["direct"]},
                        self.selection | {"address": "192.0.2.1"}]:
            with self.assertRaises(ValueError):
                scenarios.make_plan({"tunnel": invalid})
        for extra in ({"steps": []}, {"sequence": {}}, {"auto": False}, {"target": "example.invalid"}):
            with self.assertRaises(ValueError):
                scenarios.make_plan({"tunnel": self.selection, **extra})

    def test_only_fixed_origin_and_verified_tls(self):
        server = tunnels.configuration(True, self.client.ip, "test-secret")
        client = tunnels.configuration(False, self.client.ip, "test-secret")
        self.assertEqual({row["protocol"] for row in server["inbounds"]}, set(t.TUNNELS))
        for row in client["inbounds"]:
            self.assertEqual(row["listen"], "127.0.0.1")
            self.assertEqual(row["settings"], {"address": t.SITE_IPS["restricted"], "port": 80, "network": "tcp"})
        for row in server["inbounds"]:
            self.assertEqual(row["listen"], t.SITE_IPS["allowed"])
        self.assertEqual(server["outbounds"][0]["protocol"], "blackhole")
        self.assertEqual(server["routing"]["rules"][0]["source"], [self.client.ip])
        self.assertEqual(server["outbounds"][1]["settings"]["redirect"], t.SITE_IPS["restricted"] + ":80")
        self.assertEqual(server["outbounds"][1]["settings"]["finalRules"][-1], {"action": "block"})
        for row in client["outbounds"]:
            if row["protocol"] in ("vless", "trojan"):
                tls = row["streamSettings"]["tlsSettings"]
                self.assertTrue(tls["disableSystemRoot"])
                self.assertEqual(tls["certificates"][0]["usage"], "verify")
                self.assertEqual(tls["serverName"], "allowed.test")
                self.assertFalse(tls.get("allowInsecure"))
        self.assertNotIn("test-secret", json.dumps(scenarios.make_plan({"tunnel": self.selection})))

    def test_secret_rotates_and_route_closes(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(tunnels, "SECRET", Path(root) / "secret"):
                tunnels.new_secret()
                first = tunnels.SECRET.read_text()
                tunnels.new_secret()
                self.assertNotEqual(first, tunnels.SECRET.read_text())
                self.assertEqual(tunnels.SECRET.stat().st_mode & 0o077, 0)
        with mock.patch.object(routing, "relay_route") as route:
            peer = tunnels.Peer("restricted-web")
            peer.apply({"tunnel": self.selection, "phase": "arming", "run": "test"})
            peer.apply({"tunnel": self.selection, "phase": "draining", "run": "test"})
            peer.close()
            self.assertEqual(route.call_args_list, [mock.call("restricted-web", True), mock.call("restricted-web", False)])

    def test_trace_scopes_attempts_to_relay_port_and_time(self):
        run = "b" * 16
        origin = t.SITE_IPS["restricted"]
        relay = t.SITE_IPS["allowed"]
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 40 * MIB)
            self.addCleanup(store.db.close)
            store.create({"run": run, "requested_ms": 1000, "topology": t.topology()})
            store.record(run, [
                {"kind": "tunnel", "request": "check", "started_ms": 1010, "time_ms": 1040,
                 "source": self.client.ip, "relay": relay, "relay_port": 18081},
                {"kind": "server", "request": "check", "time_ms": 1030, "flow": f"{relay}:22>{origin}:80"},
                {"kind": "packet", "time_ms": 1025, "flow": f"{relay}:22>{origin}:80"},
                *[{"kind": "packet", "time_ms": stamp, "flow": f"{self.client.ip}:{stamp}>{relay}:{port}"}
                  for stamp, port in [(1014, 18081), (1017, 18082), (2020, 18081)]],
            ])
            trace = store.trace(run, {"request": "check"})
            self.assertEqual([row["time_ms"] for row in trace], [1014, 1025, 1030, 1040])

    def test_ssh_rejects_malformed_service_labels(self):
        with mock.patch.object(ssh_cli, "ensure_local_docker"), \
                mock.patch.object(ssh_cli, "find_controller", return_value={"name": "local"}), \
                mock.patch.object(ssh_cli, "docker") as docker:
            docker.return_value.stdout = "gateway illegal-id\n"
            with self.assertRaises(ValueError):
                ssh_cli.services(8090)
