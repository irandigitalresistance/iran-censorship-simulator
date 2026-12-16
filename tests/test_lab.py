import json
import tempfile
import unittest
from pathlib import Path

from lab import dnswire, evidence, topology
from lab.store import BudgetError, MIB, Store


class EvidenceTests(unittest.TestCase):
    def test_reimport_preserves_source_and_rejects_a_conflicting_id(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            capture = folder / "recording.pcap"
            capture.write_bytes(b"fixture for manifest ownership")
            record = {
                "schema": evidence.SCHEMA, "id": "authorized-capture", "title": "Authorized fixture",
                "origin": "public", "vantage": "Reference fixture",
                "citation": "https://example.org/evidence",
                "observed_at": "2026-12-14", "scope": "Test fixture only",
                "limitations": "No network observations", "usage": "Local unit test",
                "capture_sha256": evidence.digest(capture), "rea_evidence_id": "ev_" + "0" * 64,
                "observations": ["Fixture identity retained"],
            }
            manifest = folder / "manifest.json"
            manifest.write_text(json.dumps(record))
            saved = evidence.import_manifest(manifest, root, capture=capture)
            self.assertEqual(saved, evidence.import_manifest(manifest, root, capture=capture))
            record["title"] = "Conflicting revision"
            manifest.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "already assigned"):
                evidence.import_manifest(manifest, root, capture=capture)
            self.assertEqual(json.loads(saved.read_text())["title"], "Authorized fixture")
            capture.write_bytes(b"different capture")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                evidence.import_manifest(manifest, root, capture=capture)


class ProtocolTests(unittest.TestCase):
    def test_authoritative_answer_and_missing_address(self):
        query = dnswire.query("unique.domestic.test", 29)
        response = dnswire.answer(query, topology.SITE_IPS["domestic"])
        self.assertEqual(dnswire.response_address(response, "unique.domestic.test", 29),
                         (topology.SITE_IPS["domestic"], "NOERROR"))
        missing = dnswire.answer(query, None)
        self.assertEqual(dnswire.response_address(missing, "unique.domestic.test", 29), ("", "NXDOMAIN"))
        with self.assertRaises(ValueError):
            dnswire.response_address(response, "unused.domestic.test", 29)


class StorageTests(unittest.TestCase):
    def test_quota_preserves_saved_recording(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 64 * MIB)
            run = "abcdef0123456789"
            store.create({"run": run, "requested_ms": 42})
            original = store.directory(run) / "captures"
            original.mkdir()
            capture = original / "client-a-north-0001.pcap"
            capture.write_bytes(b"original")
            store.reserve_capture(len(b"original"))
            room = store.remaining()
            store.reserve_capture(room)
            with self.assertRaises(BudgetError):
                store.reserve_capture(1)
            store.release_capture(room)
            self.assertEqual(capture.read_bytes(), b"original")
            store.finish(run, "complete", "")
            manifest = json.loads((original.parent / "manifest.json").read_text())
            self.assertEqual(manifest["run"]["status"], "complete")

    def test_restart_marks_an_unfinished_run_incomplete(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 64 * MIB)
            run = "1234567890abcdef"
            store.create({"run": run, "requested_ms": 42})
            reopened = Store(Path(root), 64 * MIB)
            self.assertEqual(reopened.run(run)["status"], "incomplete")

    def test_archive_accounts_for_growing_index_and_can_still_finalize(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 64 * MIB)
            original_room = store.remaining()
            with store.lock, store.db:
                store.db.execute("CREATE TABLE index_growth (sample BLOB)")
                store.db.execute("INSERT INTO index_growth VALUES (zeroblob(?))", (16 * MIB,))
            store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            store.refresh_space()
            room = store.remaining(check_disk=False)
            self.assertGreater(room, 32 * MIB)
            self.assertLess(room, original_room - 8 * MIB)
            run = "1234567890abcdef"
            store.create({"run": run, "requested_ms": 42})
            store.reserve_capture(room)
            with self.assertRaises(BudgetError):
                store.reserve_capture(1)
            store.finish(run, "complete", "")
            self.assertEqual(store.run(run)["status"], "complete")


if __name__ == "__main__":
    unittest.main()
