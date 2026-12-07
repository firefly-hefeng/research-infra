import json
import os
import tempfile
import unittest
from pathlib import Path

from shared_assets import ROOTS, collect, validated
from resource_library import add_shared_assets, library_payload, query_library
from dataset_cards import card_readme


class SharedAssetTests(unittest.TestCase):
    def setUp(self):
        self.fields = {"schema": "sounex.asset.v1", "kind": "bench", "visibility": "lab", "title": "Benchmark",
                       "version": "1", "summary": "A speech benchmark", "source": "lab", "license": "lab only",
                       "usage": "evaluate manually", "quantity": "10 rows", "task": "count", "split": "frozen", "metric": "accuracy"}

    def test_queries_and_export(self):
        row = dict(id="shared-bench-demo", kind="bench", location="/data/share/bench/demo", declared=True,
                   fields=validated(self.fields, "bench"))
        payload = library_payload(Path(__file__).resolve().parents[1] / "data")
        add_shared_assets(payload, dict(schema_version=1, observed_at="2026-12-07T12:30:00+08:00", items=[row]))
        self.assertEqual(query_library(payload, "bench", "speeCh COUNT", "summary")["counts"]["bench"], 1)
        item, = query_library(payload, "bench", "SPEECH")["items"]
        self.assertIn("accuracy", card_readme(item))
        self.assertEqual(item["card"]["location"], row["location"])
        self.assertEqual(query_library(payload, "model", "shared-bench-demo")["items"], [])
        with self.assertRaises(ValueError):
            query_library(payload, "unknown")

    @unittest.skipUnless(os.name == "posix", "Production collector uses Linux directory descriptors")
    def test_only_lab_declarations_and_checked_legacy(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            for root in ROOTS.values():
                (base / root).mkdir()
            bench = base / "bench"
            for name in ("release", "private", "adbench", ".partial", "linked-manifest"):
                (bench / name).mkdir()
            for name, visibility in (("release", "lab"), ("private", "private"), (".partial", "lab")):
                (bench/name/"sounex-asset.json").write_text(json.dumps(dict(self.fields, visibility=visibility)))
            (bench/"link").symlink_to("release", target_is_directory=True)
            (bench/"linked-manifest"/"sounex-asset.json").symlink_to("../release/sounex-asset.json")
            (bench/"adbench"/"1.6.1").mkdir(mode=0o755)
            (bench/"adbench"/"1.6.3").mkdir(mode=0o755)
            (bench/"adbench"/"1.7.0").mkdir(mode=0o700)
            (bench/"adbench"/"private-run").mkdir(mode=0o755)
            (bench/"adbench"/"current").symlink_to("1.6.3")
            snap = collect(base)
            rows = {r["location"]:r for r in snap["items"]}
            self.assertEqual(set(rows), {"/data/share/bench/release", "/data/share/bench/adbench"})
            self.assertEqual(rows["/data/share/bench/adbench"]["fields"]["version"], "1.6.3")
            self.assertEqual(rows["/data/share/bench/adbench"]["fields"]["versions"], ["1.6.1", "1.6.3"])
            self.assertEqual(snap["rejected"]["bench"], 2)
