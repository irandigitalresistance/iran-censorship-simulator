"""Regression cases for provider scope, provenance, migration and private review."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from lab import catalog, evidence, scenarios, topology as t
from lab.attribution import identify
from lab.controller import Coordinator
from lab.feedback import Feedback, RETENTION_MS
from lab.store import MIB, Store
from volunteer import networks
from volunteer.engine import optional_fields
from volunteer.packets import counts
from volunteer.report import SCHEMA, make_zip, read_zip

from test_expansion import sample


class ProviderTopologyTests(unittest.TestCase):
    def tearDown(self):
        t.activate(t.DEFAULT)

    def test_address_reservations_scopes_and_capacity(self):
        self.assertEqual(len(networks.catalog()["provinces"]), 31)
        self.assertEqual(t.capacity(t.DEFAULT)["memory_mib"], 1022)
        self.assertEqual(t.capacity(t.DEFAULT)["cpu_cores"], 2)
        roster = t.DEFAULT.change("rightel", ["ir-23", "north", "south"])
        self.assertEqual(t.capacity(roster)["recorders"], 17)
        case = [{"id": "dns", "clients": ["region:central"], "except": ["client-a-central"]},
                {"id": "https", "clients": ["pair:shatel:ir-12"]}]
        normalized = scenarios.normalize_rules(case)
        extra = roster.change("shatel", ["ir-12"])
        restrictions = scenarios.resolve_rules(normalized, extra, {"client-p4-ir-23": ["dns"]})
        self.assertNotIn("client-a-central", restrictions[0]["clients"])
        self.assertNotIn("client-p4-ir-23", restrictions[0]["clients"])
        self.assertEqual(restrictions[1]["clients"], ["client-c-ir-12"])
        automatic = scenarios.resolve_rules(normalized, extra)
        self.assertIn("client-p4-ir-23", automatic[0]["clients"])
        occupied = {t.router_ip(slot, 200) for slot in t.ROUTER_ADDRESSES}
        self.assertNotIn(t.GATEWAY, occupied)
        self.assertEqual(len(occupied), len(t.ROUTER_ADDRESSES))

    def test_published_asn_maps_to_its_named_provider(self):
        self.assertEqual(networks.choose_provider("AS44244"), "irancell")
        roster = t.DEFAULT.change("AS44244", ["ir-23"])
        self.assertEqual(len(roster.routers), 3)
        self.assertEqual(roster.clients["client-b-ir-23"].provider_id, "irancell")
        self.assertEqual(identify({"reported_isp": "as44244", "observed_asn": "AS44244"})["state"], "matched")

    def test_named_history_and_frozen_legacy_labels(self):
        t.activate(t.DEFAULT.change("pars-online", ["north"]).change("rightel", [], replace="c"))
        config = catalog.configure({"preset": "messaging-2018"}, catalog.built_in_presets())
        plan = scenarios.make_plan(config)
        self.assertIn("client-p4-north", plan["steps"][-1]["rules"][0]["clients"])
        self.assertNotIn("client-c-north", plan["steps"][-1]["rules"][0]["clients"])
        self.assertEqual(plan["steps"][1]["comparison_providers"], ["irancell"])

        with tempfile.TemporaryDirectory() as work:
            store = Store(Path(work), 64 * MIB)
            run = "0123456789abcdef"
            store.create({"run": run, "requested_ms": 19})
            self.assertEqual(store.manifest(run)["topology"]["providers"]["c"]["name"], "Provider C")
            self.assertNotIn("provider_id", store.manifest(run)["topology"]["clients"][-1])
            v2 = "a" * 16
            legacy = t.legacy_topology()
            store.create({"run": v2, "format": 2, "topology": legacy, "requested_ms": 20})
            store.finish(v2, "complete", "")
            self.assertEqual(store.manifest(v2)["topology"], json.loads(json.dumps(legacy)))
            capture = b"synthetic immutable capture"
            digest = hashlib.sha256(capture).hexdigest()
            store.capture_file(run, {"name": "a.pcap", "sha256": digest})
            store.finish(run, "incomplete", "Controller restarted")
            self.assertEqual(store.manifest(run)["captures"][0]["sha256"], digest)

    def test_tail_events_keep_the_recorded_provider_after_slot_reassignment(self):
        with tempfile.TemporaryDirectory() as work:
            store = Store(Path(work), 64 * MIB)
            run = "1" * 16
            old = t.DEFAULT.view()
            store.create({"run": run, "format": 3, "topology": old, "requested_ms": 19})
            t.activate(t.DEFAULT.change("rightel", [], replace="a"))
            store.record(run, [{"kind": "packet", "source": old["clients"][0]["ip"]}])
            client = store.events(run, {})[0]
            self.assertEqual(client["provider_id"], "mci")
            self.assertEqual(client["location"], "north")

    def test_sequence_snapshot_preserves_position(self):
        plan = scenarios.make_plan({"seconds": 5, "sequence": {
            "client": "client-b-central", "outcomes": ["reset", "success", "reset"], "snapshot": 1,
        }})
        self.assertEqual(len(plan["steps"]), 1)
        self.assertEqual(plan["steps"][0]["rules"], [])
        self.assertEqual(plan["sequence"]["snapshot"], 1)
        self.assertEqual(plan["sequence"]["outcomes"], ["reset", "success", "reset"])

    def test_preview_checks_conflicts_in_later_stages_for_new_clients(self):
        rules = scenarios.normalize_rules([
            {"id": "dns", "clients": ["isp:rightel"]},
            {"id": "dns-wrong", "clients": ["region:central"]},
        ])
        with tempfile.TemporaryDirectory() as work:
            control = Coordinator(Store(Path(work), 64 * MIB), 500)
            control.state = {"run": "1" * 16, "phase": "baseline", "step_index": 0, "step_seconds": 10,
                             "rules": [], "plan": [{"rules": [], "seconds": 10}, {"rules": rules, "seconds": 10}]}
            selection = {"provider": "rightel", "locations": ["ir-23"], "timing": "now"}
            with self.assertRaisesRegex(ValueError, "conflict for client-p4-ir-23"):
                control.expansion.preview(selection)
            candidate, _ = control.expansion.preview(selection | {"skip": ["dns"]})
            self.assertIn("client-p4-ir-23", candidate.clients)
            _, queued = control.expansion.preview(selection | {"timing": "next"})
            self.assertEqual(queued["recording_bytes"], 0)


class ProviderReportTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.clock = 1_798_000_000_000
        self.control = Coordinator(Store(self.root, 64 * MIB), 500)
        self.review = Feedback(self.root / "private-feedback", self.control, lambda: self.clock)

    @staticmethod
    def report(index, *, province="ir-23", observed_asn="AS31549", reported_isp="shatel"):
        return optional_fields(sample(index) | {"schema": SCHEMA}, reported_isp=reported_isp,
                               province=province, observed_asn=observed_asn)

    def test_conflict_does_not_count_or_schedule_until_private_resolution(self):
        first = self.report(101, observed_asn="AS44244")
        imported = self.review.ingest(make_zip(first))
        self.assertEqual(imported["attribution"]["state"], "conflict")
        self.assertEqual(imported["queued"], [])
        self.assertEqual(self.review.status()["provider_reports"], {})
        resolved = self.review.resolve(first["report_id"], "shatel")
        self.assertEqual(resolved["attribution"]["state"], "reviewed")
        self.assertTrue(resolved["queued"])
        self.assertEqual(self.review.report(first["report_id"])["report"]["observed_asn"], "AS44244")
        self.assertEqual(self.review.status()["provider_reports"], {"shatel": 1})
        self.assertFalse(self.review.sufficient(resolved["queued"][0]))
        self.review.ingest(make_zip(self.report(102)))
        self.assertFalse(self.review.sufficient(resolved["queued"][0]))
        self.review.ingest(make_zip(self.report(103)))
        self.assertTrue(self.review.sufficient(resolved["queued"][0]))
        [possible_overlap] = self.review.status()["possible_overlaps"]
        self.assertEqual(len(possible_overlap), 3)
        self.review.link(self.report(103)["report_id"], self.report(102)["report_id"])
        self.assertEqual(self.review.status()["provider_reports"], {"shatel": 2})
        self.assertTrue(all(item["submissions"] == 2 for item in self.review.status()["aggregate"]))
        self.assertFalse(self.review.sufficient(resolved["queued"][0]))

    def test_private_capture_counts_once_and_expires(self):
        report = self.report(201)
        first = self.review.ingest(make_zip(report))
        manifest = {"schema": evidence.SCHEMA, "id": "fictional-review", "title": "Synthetic observation",
                    "origin": "authorized-host", "scope": "Test", "vantage": "Test node",
                    "observed_at": "2026-12-14", "limitations": "One session", "usage": "Test",
                    "capture_sha256": "a" * 64, "rea_evidence_id": "ev_" + "b" * 64,
                    "observations": ["private-sample-marker"]}
        self.assertFalse(self.review.add_capture(manifest, report["report_id"])["duplicate"])
        self.assertTrue(self.review.add_capture(manifest, report["report_id"])["duplicate"])
        self.assertEqual(len(self.review.captures()), 1)
        self.assertFalse(self.review.sufficient(first["queued"][0]))
        self.assertFalse(list((self.root / "references").iterdir()))
        run = "a" * 16
        self.control.store.create({"requested_ms": self.clock, "trial": True, "run": run})
        self.control.store.finish(run, "complete", "")
        self.review.update(first["queued"][0], current_run=run)
        self.clock += RETENTION_MS
        reopened = Feedback(self.root / "private-feedback", self.control, lambda: self.clock)
        self.assertEqual(reopened.captures(), [])
        self.assertFalse(reopened.status()["reports"])
        self.assertIsNone(self.control.store.run(run))
        self.assertNotIn(b"private-sample-marker", (self.root / "private-feedback" / "feedback.sqlite").read_bytes())

    def test_independent_public_result_requires_a_matching_scope(self):
        report = self.report(301, province="", reported_isp="irancell", observed_asn="AS44244")
        report["observed_date"] = "2024-07-12"
        report["attempts"][1] = {
            "check": "international", "kind": "request", "stage": "tls", "outcome": "failed", "elapsed_ms": 180,
        }
        queued = self.review.ingest(make_zip(report))["queued"]
        job = next(item for item in self.review.status()["jobs"] if item["metric"] == "Failure at TLS")
        self.assertIn(job["id"], queued)
        self.assertFalse(self.review.sufficient(job["id"]))
        self.review.corroborate(report["report_id"], "polygon-2024")
        self.assertTrue(self.review.sufficient(job["id"]))

    def test_packet_preview_uses_only_the_matching_flow_and_clears_location(self):
        flow = {"peer": "203.0.113.5", "port": 45000, "local": "192.0.2.2",
                "started": 168.0, "finished": 169.0}
        rows = [
            "168.0\t192.0.2.2\t203.0.113.5\t\t\t45000\t443\t0\t\t\t1\t",
            "168.2\t203.0.113.5\t192.0.2.2\t\t\t443\t45000\t1\t\t\t\t",
            "168.4\t203.0.113.6\t192.0.2.8\t\t\t443\t45001\t1\t\t\t\t",
        ]
        observation = counts(rows, [flow])
        self.assertEqual(observation["tcp_resets"], 1)
        self.assertEqual(observation["matched_packets"], 2)
        self.assertTrue(counts(rows * 1501, [flow])["partial"])
        report = read_zip(make_zip(optional_fields(self.report(401), region="west", packet_summary=observation)))
        self.assertEqual(report["region"], "west")
        self.assertNotIn("province", report)
        self.assertNotIn("observed_asn", report)
        self.assertNotIn("203.0.113.5", json.dumps(report))
