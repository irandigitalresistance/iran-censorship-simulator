"""Cross-check dashboard evidence against the published research tables."""
import unittest
from collections import Counter
from datetime import date

from lab.access import research


class AccessEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = research()
        cls.methods = {item["id"]: item for item in cls.data["methods"]}
        cls.samples = [r for method in cls.methods.values() for r in method["results"] if "total" in r]

    def test_complete_referenced_catalog(self):
        legacy = [self.methods[str(n)] for n in range(1, 55)]
        self.assertGreaterEqual(len(self.methods), 67)
        self.assertEqual(len({m["family"] for m in legacy}), 6)
        self.assertEqual(Counter(m["grade"] for m in legacy),
                         {"Measured": 10, "Reported": 16, "Unverified": 18, "Telemetry": 10})
        for method in self.methods.values():
            if not method["results"]:
                self.assertEqual(method["grade"], "Unverified")
            for row in method["results"]:
                self.assertTrue(set(row["providers"]) <= self.data["providers"].keys())
                self.assertTrue(set(row["conditions"]) <= self.data["conditions"].keys())
                self.assertIn(row["outcome"], ("worked", "failed", "mixed", "indirect", "unverified"))
                if row["start"]:
                    self.assertLessEqual(date.fromisoformat(row["start"]), date.fromisoformat(row["end"]))
                else:
                    self.assertEqual(row["outcome"], "unverified")
                if "total" not in row:
                    self.assertTrue(row["note"] and row["sources"])
                    for title, url in row["sources"]:
                        self.assertTrue(title and url.startswith("https://"))
                else:
                    self.assertTrue(method["criterion"] and method["test"])

    def test_same_sample_population_and_registration_scope(self):
        self.assertEqual(len(self.samples), 869)
        self.assertEqual(sum(r["total"] for r in self.samples), 81958 + 712)
        self.assertEqual(len({r["providers"][0] for r in self.samples}), 62)
        scope = self.data["providers"]
        domestic = [r for r in self.samples if scope[r["providers"][0]]["country"] == "IR"]
        self.assertEqual(sum(r["total"] for r in domestic), 81174 + 709)
        self.assertFalse(any(r["start"] == "2026-01-12" for r in domestic))
        self.assertTrue(any(r["start"] == "2026-01-12" for r in self.samples))
        variants = [r for r in self.methods["29"]["results"] if r["start"] == "2023-02-01"]
        self.assertEqual({(r["yes"], r["total"]) for r in variants}, {(34, 277), (0, 2591)})
        self.assertEqual(len({r["variant"] for r in variants}), 2)

    def test_windows_partition_daily_records(self):
        grouped = [r for r in self.samples if r["windows"]]
        self.assertEqual(len(grouped), 148)
        self.assertEqual(sum(len(r["windows"]) for r in grouped), 266)
        for row in grouped:
            for field in ("yes", "total"):
                self.assertEqual(row[field], sum(w[field] for w in row["windows"]))
            end = "00:00"
            for part in row["windows"]:
                start, stop = part["time"].split("–")
                self.assertTrue(end <= start < stop <= "24:00")
                end = stop
        rightel = next(r for r in self.methods["34"]["results"] if r["providers"] == ["AS57218"]
                       and r["start"] == "2025-06-18")
        self.assertEqual([w["conditions"] for w in rightel["windows"]], [["before"]])

    def test_scope_and_coarse_dates_of_reports(self):
        observations = self.methods["48"]["results"]
        self.assertEqual({r["providers"][0]: r["outcome"] for r in observations},
                         {"AS58224": "worked", "AS44244": "failed", "AS197207": "failed"})
        self.assertTrue(all(r["start"] == "2023-08-01" and r["end"] == "2023-08-31" for r in observations))
        bridge = [r for r in self.methods["41"]["results"] if r["evidence"] == "Telemetry"]
        self.assertEqual(len(bridge), 12)
        self.assertTrue(all(r["providers"] == ["national"] and r["outcome"] == "indirect" for r in bridge))
        self.assertEqual(self.methods["53"]["results"], [])


if __name__ == "__main__":
    unittest.main()
