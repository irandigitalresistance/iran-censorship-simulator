"""Regressions for the catalog, composed rules, and private report lifecycle."""

import json
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from lab import catalog, scenarios
from lab.controller import Coordinator
from lab.feedback import Feedback, RETENTION_MS
from lab.store import MIB, Store
from volunteer.report import make_zip


def sample(identifier):
    def request(check, elapsed, start):
        return {"check": check, "kind": "request", "stage": "https", "outcome": "ok", "elapsed_ms": elapsed,
                "events": [{"event": "tls-ok", "offset_ms": start}, {"event": "https-ok", "offset_ms": elapsed}]}

    return {
        "schema": "filtering-volunteer/v1", "report_id": f"{identifier:032x}", "observed_date": "2026-12-14",
        "tests_version": 1, "profile": "fictional-lab", "mode": "online", "verification": "consistent",
        "provider": "AS65001", "provider_source": "lookup",
        "attempts": [
            request("domestic", 50, 30), request("international", 310, 60),
            {"check": "international", "kind": "transfer", "stage": "transfer", "outcome": "ok",
             "elapsed_ms": 13_000, "throughput_kbps": 160,
             "events": [{"event": "stalled", "offset_ms": 2200}, {"event": "reconnected", "offset_ms": 10100}]},
        ],
    }


class CatalogTests(unittest.TestCase):
    def test_claims_and_historical_links_resolve(self):
        data = catalog.research()
        families = {r["id"] for r in data["families"]}
        sources = {r["id"] for r in data["sources"]}
        behaviors = {r["id"] for r in data["behaviors"]}
        self.assertGreaterEqual(len(data["methods"]), 25)
        for entry in data["methods"]:
            self.assertIn(entry["family"], families)
            self.assertLessEqual(set(entry["behaviors"]), behaviors)
            self.assertTrue(entry["sources"])
            self.assertLessEqual(set(entry["sources"]), sources)
            scenarios.normalize_rules([{**entry["demo"], "clients": ["client-a-north"]}])
        presets = catalog.built_in_presets()
        for entry in data["incidents"]:
            self.assertLessEqual(set(entry["sources"]), sources)
            full = scenarios.make_plan(catalog.configure({"preset": entry["id"]}, presets))
            self.assertEqual(len(full["steps"]), len(entry["steps"]))
            for index in range(len(entry["steps"])):
                single = scenarios.make_plan(catalog.configure({"preset": entry["id"], "snapshot": index}, presets))
                self.assertEqual(len(single["steps"]), 1)

    def test_overlap_and_incompatible_rules(self):
        rules = [
            {"id": "dns", "clients": ["provider:a", "client-a-north"]},
            {"id": "https", "clients": ["region:north"]},
        ]
        normalized = scenarios.normalize_rules(rules)
        self.assertEqual(len(set(normalized[0]["clients"] + normalized[1]["clients"])), 5)
        self.assertEqual(len(normalized[0]["clients"]), 3)
        with self.assertRaisesRegex(ValueError, "conflict"):
            scenarios.normalize_rules([*rules, {"id": "dns-silence", "clients": ["client-a-north"]}])
        with self.assertRaises(ValueError):
            scenarios.normalize_rules([{"id": "ip", "clients": ["all"], "site": "example.com"}])


class VolunteerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.time = 1_800_000_000_000
        self.coordinator = Coordinator(Store(self.root, 64 * MIB), 500)
        self.feedback = self.open_feedback()

    def open_feedback(self):
        return Feedback(self.root / "private-feedback", self.coordinator, lambda: self.time)

    def test_import_duplicate_and_expiry_after_restart(self):
        first = self.feedback.ingest(make_zip(sample(1)))
        self.assertEqual(len(first["queued"]), 3)
        related = self.feedback.ingest(make_zip(sample(2)))
        self.assertEqual(related["queued"], [])
        self.feedback.ingest(make_zip(sample(3)))
        overview = self.feedback.status()
        self.assertEqual(overview["aggregate"][1]["submissions"], 3)
        self.assertTrue(all(job["observations"]["samples"] == 3 for job in overview["jobs"]))
        self.assertEqual(overview["reports"][0]["expires_at"], self.time + RETENTION_MS)
        self.assertTrue(self.feedback.ingest(make_zip(sample(1)))["duplicate"])
        changed = sample(1) | {"region": "south"}
        with self.assertRaisesRegex(ValueError, "different report"):
            self.feedback.ingest(make_zip(changed))
        self.time += RETENTION_MS - 1
        self.assertEqual(len(self.feedback.status()["reports"]), 3)
        self.time += 1
        reopened = self.open_feedback()
        result = reopened.status()
        self.assertFalse(result["reports"])
        self.assertTrue(all(j["status"] == "expired" and j["observed"] is None for j in result["jobs"]))
        self.assertEqual(result["aggregate"][1]["submissions"], 3)
        self.assertTrue(reopened.ingest(make_zip(sample(1)))["expired"])
        self.assertNotIn(b"AS65001", (self.root / "private-feedback" / "feedback.sqlite").read_bytes())

    def test_conflicting_comparable_reports_prevent_a_trial(self):
        first = self.feedback.ingest(make_zip(sample(21)))
        second = sample(22)
        request = second["attempts"][1]
        request["elapsed_ms"] = 130
        request["events"][-1]["offset_ms"] = 130
        self.assertEqual(self.feedback.ingest(make_zip(second))["queued"], [])
        latency = next(j for j in self.feedback.status()["jobs"] if j["metric"] == "HTTPS response delay")
        self.assertIn(latency["id"], first["queued"])
        self.assertEqual(latency["status"], "inconclusive")
        self.assertEqual(latency["source_count"], 2)
        self.assertEqual((latency["observations"]["low"], latency["observations"]["high"]), (70, 250))
        with self.assertRaises(ValueError):
            self.feedback.decide(latency["id"], "approve")

    def test_insufficient_storage_keeps_candidate_queued(self):
        rows = self.feedback.ingest(make_zip(sample(8)))
        with self.assertRaises(ValueError):
            self.feedback.decide(rows["queued"][0], "approve")
        self.feedback.tick()
        status = self.feedback.status()
        self.assertTrue(any("MiB" in j["reason"] for j in status["jobs"]))
        self.assertFalse(self.coordinator.state["run"])
        self.assertFalse(self.feedback.active_presets())

    def test_invalid_zip_never_creates_report(self):
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("report.json", json.dumps(sample(42)))
            archive.writestr("notes.txt", "synthetic")
        with self.assertRaises(ValueError):
            self.feedback.ingest(stream.getvalue())
        self.assertEqual(self.feedback.status()["reports"], [])
