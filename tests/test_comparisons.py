"""Regression cases for catalog migration, extension isolation and reporting."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from lab import access, extensions, scenarios
from lab import comparison as c
from lab.store import MIB, Store


def preview(**options):
    spec = {"client": "client-a-north", "condition": "all"} | options
    return c.schedule({"tunnel": spec}, lambda plan: sum(row["seconds"] for row in plan), 10000)


class ComparisonTests(unittest.TestCase):
    def test_scale_and_bounded_groups(self):
        plan = preview()
        self.assertEqual((plan["planned"], plan["batches"]), (250, 1))
        self.assertEqual(plan["capacity"]["containers"], 18)
        self.assertLessEqual(plan["capacity"]["memory_mib"], 1024)
        self.assertLessEqual(plan["capacity"]["cpu_cores"], 2)
        groups = list(c.partition(list(range(100)), list(range(20)), 5, 4, 3))
        keys = [
            (p, k, i)
            for g in groups
            for p in g["paths"]
            for k in g["conditions"]
            for i in range(g["first"], g["first"] + g["count"])
        ]
        self.assertEqual(len(keys), 10000)
        self.assertEqual(len(set(keys)), 10000)
        self.assertTrue(all(len(g["conditions"]) <= scenarios.MAX_STEPS for g in groups))
        grouped = preview(parallel=2, batch=3, condition="dns")
        self.assertEqual(grouped["batches"], 4)
        self.assertEqual(grouped["planned"], 90)
        for args in (
            dict(trials=0),
            dict(trials=True),
            dict(batch=21),
            dict(paths=[]),
            dict(paths=["vmess", "vmess"]),
            dict(paths=["other"]),
            dict(parallel=5),
            dict(url="example.invalid"),
            dict(condition="invalid"),
        ):
            with self.assertRaises(ValueError):
                preview(**args)

    def test_old_recording_and_mixed_retries(self):
        old = scenarios.make_plan({"tunnel": {"client": "client-a-north", "condition": "all"}})
        self.assertEqual(len(c.expected(old)), 50)
        plan = c.prepare(preview())
        rows = [
            dict(
                path="direct",
                step_id="step-1",
                repetition=i,
                revision=1,
                end_revision=1 if i < 5 else 2,
                outcome="ok" if i <= 3 else "timeout",
                elapsed_ms=i,
            )
            for i in range(1, 6)
        ]
        result = c.summarize(plan, rows + [rows[0]])
        cell = next(r for r in result["cells"] if r["step_id"] == "step-1" and r["path"] == "direct")
        self.assertEqual((cell["rate"], cell["outcome"], cell["excluded"]), (0.75, "mixed", 1))
        self.assertEqual((result["valid"], result["excluded"], result["missing"]), (4, 1, 245))
        self.assertIsNone(result["cells"][0]["rate"])
        skipped = [c.key(r) for r in rows if c.valid(r)] + [("baseline", "direct", 1)]
        replay = c.prepare(preview(), previous=skipped)
        self.assertIn(("baseline", "direct", 1), c.expected(replay))
        self.assertIn(("step-1", "direct", 5), c.expected(replay))
        self.assertEqual(len(c.expected(replay)), 246)

    def test_complete_summary_ignores_event_page_limit(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 32 * MIB)
            self.addCleanup(store.db.close)
            plan = c.prepare(preview(trials=10))
            run = "b" * 16
            store.create(plan | dict(run=run, requested_ms=1))
            store.record(
                run,
                [
                    dict(
                        kind="tunnel",
                        step_id=k,
                        path=p,
                        repetition=n,
                        revision=3,
                        end_revision=3,
                        outcome="ok",
                    )
                    for k, p, n in c.expected(plan)
                ],
            )
            self.assertEqual(len(store.events(run, {})), 110)
            self.assertEqual(len(store.events(run, {"limit": 600})), 400)
            self.assertEqual(c.summarize(plan, store.trial_events(run, "tunnel"))["valid"], 500)
            for i in range(105):
                store.create(dict(run=f"{i:016x}", requested_ms=i + 2, tunnel={}, trial=i == 104))
            self.assertEqual(len(store.list_runs()), 100)
            history = store.comparisons(start=100)
            self.assertEqual(len(history), 5)
            self.assertEqual(history[-1]["id"], run)
            self.assertFalse(any(r["config"].get("trial") for r in store.comparisons()))

    def test_overlapping_connections_are_not_attributed(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 32 * MIB)
            self.addCleanup(store.db.close)
            run = "c" * 16
            store.create({"run": run, "requested_ms": 1})
            fields = dict(
                kind="tunnel",
                source="10.0.1.1",
                relay="10.0.1.2",
                relay_port=80,
                step_id="step-1",
                started_ms=1,
                time_ms=3,
            )
            store.record(run, [dict(fields, request="a"), dict(fields, request="b")])
            rows = store.trace(run, {"request": "a"})
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["trace_quality"], "ambiguous")


class ResearchTests(unittest.TestCase):
    def test_selected_papers_keep_the_original_screen_and_counts(self):
        groups = access.studies()
        linked = access.source_index({"kind": "linked"})
        self.assertEqual(linked["total"], sum(len(s["records"]) for s in groups))
        self.assertEqual(linked["studies"], len(groups))
        papers = access.source_index({"kind": "linked", "q": "sweet"})
        self.assertEqual(papers["total"], 2)
        self.assertTrue(all(r["study"]["methods"] == ["64"] for r in papers["items"]))
        self.assertTrue(any(r["status"] == "outside title screen" for r in papers["items"]))
        method = next(r for r in access.research()["methods"] if r["id"] == "64")
        self.assertEqual(len(method["studies"]), 1)
        self.assertFalse(method["results"])

    def test_evidence_and_builds_stay_distinct(self):
        data = access.research()
        methods = {m["id"]: m for m in data["methods"]}
        self.assertFalse(methods["55"]["results"])
        self.assertIn("MHSanaei/3x-ui", methods["56"]["projects"])
        self.assertTrue(all(r["status"] == "Untested revision" for r in data["projects"]))
        for p in data["projects"]:
            self.assertIn(p["check"], ("build metadata", "documentation only", "unavailable"))
        root = access.ROOT.parent / "review"
        report = json.loads((root / "searches.json").read_text())
        items = json.loads((root / "leads.json").read_text())
        self.assertEqual(report["unique"], len(set(r["url"].lower() for r in items)))
        self.assertEqual(sum(report["counts"].values()), len(items))
        self.assertTrue(all(0 <= idx < len(report["queries"]) for i in items for idx in i["searches"]))

    def test_rename_and_add_without_renumbering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = access.catalog()
            for k, title in (("9", "Renamed"), ("900", "Another documented test")):
                d = root / "methods" / k
                d.mkdir(parents=True)
                m = copy.deepcopy(data["9"])
                m.update(name=title, id=k)
                (d / "method.json").write_text(json.dumps(m))
            loaded = access.catalog(root)
            self.assertEqual(list(loaded), ["9", "900"])
            self.assertIn("HTTPS", loaded["9"]["aliases"])
            m["references"] = [["Unsafe", "javascript:void(0)"]]
            (d / "method.json").write_text(json.dumps(m))
            with self.assertRaises(ValueError):
                access.catalog(root)

    def test_approval_and_tamper_detection(self):
        self.assertEqual(
            {m["kind"] for m, _ in extensions.installed()},
            {"adapter", "panel", "worker", "model", "simulator"},
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "test"
            package.mkdir()
            manifest = dict(
                id="test",
                kind="panel",
                api=1,
                version="1",
                permissions=["aggregate-results"],
                limits={},
                input="delivery-v1",
            )
            (package / "manifest.json").write_text(json.dumps(manifest))
            asset = package / "panel.html"
            asset.write_text("__AGGREGATE_JSON__")
            (root / "enabled.json").write_text(json.dumps({"test": extensions.package(package)[2]}))
            self.assertEqual(len(list(extensions.installed(root))), 1)
            asset.write_text("changed __AGGREGATE_JSON__")
            self.assertEqual(list(extensions.installed(root)), [])
            manifest["api"] = 2
            (package / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                extensions.package(package)


class ReproductionTests(unittest.TestCase):
    def test_published_checklists_and_runtime_coverage(self):
        view = extensions.views()
        methods = {m["id"] for m in access.research()["methods"]}
        self.assertTrue(set(map(str, range(1, 68))) <= view["models"].keys() <= methods)
        self.assertEqual(set(view["comparisons"]), {"20", "21", "56", "57"})
        self.assertEqual(set(view["examples"]), {"63", "64"})
        self.assertNotIn("55", view["comparisons"])
        self.assertIn("response", view["models"]["55"][-1])

    def test_interruption_and_missing_inputs_for_every_model(self):
        for method, labels in extensions.views()["models"].items():
            values = ["yes"] * len(labels)

            def classify():
                return extensions.simulate(dict(method=method, states=values))["outcome"]

            self.assertIn("Consistent", classify())
            for index in range(len(values)):
                values[index] = ""
                self.assertIn("Insufficient", classify())
                values[index] = "no"
                self.assertIn("absent", classify())
                values[index] = "yes"
            values[0], values[-1] = "", "no"
            self.assertIn("absent", classify())
            with self.assertRaises(ValueError):
                extensions.simulate(dict(method=method, states=[]))

    def test_source_discovery_links_go_modules_to_curated_seeds(self):
        page = access.source_index(dict(q="MHSanaei/3x-ui", kind="declared dependency"))
        self.assertEqual(page["total"], 1)
        self.assertEqual(
            page["items"][0]["module_check"]["dependencies"][0]["module"], "github.com/xtls/xray-core"
        )
        self.assertEqual(access.source_index(dict(kind="declared dependency"))["total"], page["dependencies"])

    def test_series_deduplicates_interrupted_attempts(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 32 * MIB)
            self.addCleanup(store.db.close)
            plan = c.prepare(preview(trials=2, paths=["vmess"], condition="dns"))
            for n in (1, 2):
                run = f"{n:016x}"
                store.create(plan | dict(run=run, requested_ms=n))
                store.record(
                    run,
                    [
                        dict(
                            kind="tunnel",
                            step_id="step-1",
                            path="vmess",
                            repetition=i,
                            revision=1,
                            end_revision=1,
                            outcome="ok" if i == 1 else "timeout",
                        )
                        for i in range(1, n + 1)
                    ],
                )
                store.finish(run, "complete" if n == 2 else "incomplete", "")
            handoff = c.series_summary(store, store.run(run))
            self.assertEqual((handoff["passed"], handoff["failed"], handoff["finished"]), (1, 1, 1))


class ArchiveTests(unittest.TestCase):
    def test_incomplete_zip_or_unsealed_segment(self):
        import zipfile

        from lab.compare_cli import validate_archive

        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root), 32 * MIB)
            self.addCleanup(store.db.close)
            run = "f" * 16
            store.create(dict(run=run, requested_ms=1))
            meta = dict(
                run=dict(status="complete"), captures=[dict(name="node-0001.pcap", bytes=12, sha256="0" * 64)]
            )
            with self.assertRaises(ValueError):
                store.export_captures(run, meta)
            path = Path(root) / "partial.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", json.dumps(meta))
                archive.writestr("events.jsonl", "")
                archive.writestr("comparison.json", "{}")
            with self.assertRaises(ValueError):
                validate_archive(path)


class SyntheticDeliveryTests(unittest.TestCase):
    def test_examples_are_pinned_to_the_reviewed_extension(self):
        examples = extensions.views()["examples"]
        for key in ("63", "64"):
            self.assertEqual(
                [r["outcome"] for r in examples[key]["results"]],
                ["delivered", "interrupted", "late", "unknown"],
            )
        m = next(m for m, _ in extensions.installed() if m["kind"] == "simulator")
        clean = extensions.series_input(m, examples["63"]["inputs"])
        self.assertEqual(4, len(clean["cases"]))
        for bad in [None, dict(method="63", cases=[{}]), dict(method="not-a-method", cases=clean["cases"])]:
            with self.assertRaises(ValueError):
                extensions.series_input(m, bad)
