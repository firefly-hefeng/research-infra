import json
import os
import tempfile
import unittest
from pathlib import Path

from shared_assets import (
    ROOTS, collect, publication_digest, validated,
    validated_aliases, validated_owner, validated_storage_tier,
)
from resource_library import add_shared_assets, apply_ledger_snapshot, apply_storage_review, library_payload, query_library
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

    def test_member_storage_review_preserves_discovery_and_scopes_node_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [
                {"id": "member", "summary": "Model card", "kind": "model", "title": "Model", "status": "已验收",
                 "card": {"location": "/data/share/models/stale"}},
                {"id": "source", "summary": "Recording card", "kind": "dataset", "title": "Recording", "status": "待申请",
                 "card": {"location": "/data/share/datasets/stale"}},
                {"id": "renamed", "kind": "model", "title": "Different resource", "card": {}},
            ]
            place = {"scope": "47", "path": "/data/models/Model", "checked_from": ["47"]}
            records = {"member": {"kind": "model", "title": "Model", "state": "payload_readable",
                                  "note": "普通成员从 47 读取权重。", "locations": [place]},
                       "source": {"kind": "dataset", "title": "Recording", "state": "source_only",
                                  "note": "本次未取得发布包。", "locations": []}}
            records["renamed"] = records["member"]
            path = root / "asset-storage-review.json"
            def save():
                path.write_text(json.dumps({"checked_at": "2026-12-07", "records": records}), encoding="utf-8")
            save()
            apply_storage_review({"items": rows}, root)
            self.assertEqual(rows[0]["card"]["storage_review"]["locations"], [place])
            self.assertIsNone(rows[0]["card"]["location"])
            self.assertNotIn("shared_location", rows[0])
            self.assertIsNone(rows[1]["card"]["location"])
            self.assertEqual(rows[1]["status"], "待申请")
            self.assertEqual(query_library({"items": rows[:2]}, query="来源")["items"], [rows[1]])
            self.assertNotIn("storage_review", rows[2]["card"])
            place.update(scope="share_cold", path="/data/share_cold/release/audio")
            save()
            apply_storage_review({"items": rows}, root)
            self.assertEqual(rows[0]["shared_location"], place["path"])
            rows[0]["shared_location"] = rows[0]["card"]["location"] = "/data/share/models/new-release"
            apply_storage_review({"items": rows}, root)
            self.assertEqual(rows[0]["card"]["location"], "/data/share/models/new-release")
            place["path"] = "/data/share_cold/../private"
            save()
            with self.assertRaises(ValueError):
                apply_storage_review({"items": rows}, root)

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

    @unittest.skipUnless(os.name == "posix", "Production collector uses Linux directory descriptors")
    def test_optional_aliases_preserved_without_altering_publication_digest(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            for root in ROOTS.values():
                (base / root).mkdir()
            ds = base / "datasets" / "e-daic"
            ds.mkdir()
            raw = {
                "schema": "sounex.asset.v1", "kind": "dataset", "visibility": "lab",
                "title": "Extended DAIC-WOZ", "version": "1.0.0", "summary": "Depression corpus",
                "source": "USC", "license": "EULA", "usage": "Research", "quantity": "275 sessions",
                "aliases": ["  E-DAIC  ", "E-DAIC", "DAIC-WOZ"],
            }
            checked = validated(raw, "dataset")
            aliases = validated_aliases(raw)
            digest = publication_digest("dataset", checked, aliases)
            self.assertNotEqual(digest, publication_digest("dataset", checked))
            raw["ledger_sync"] = {"ready": True, "version": "1.0.0", "metadata_sha256": digest}
            (ds / "sounex-asset.json").write_text(json.dumps(raw))
            snap = collect(base)
            item, = snap["items"]
            self.assertEqual(item["aliases"], ["E-DAIC", "DAIC-WOZ"])
            self.assertTrue(item["ledger_requested"])
            # Tampering with aliases without re-signing metadata_sha256 must revoke ledger_requested.
            raw["aliases"] = ["Tampered-Alias"]
            (ds / "sounex-asset.json").write_text(json.dumps(raw))
            self.assertFalse(collect(base)["items"][0].get("ledger_requested"))
            with self.assertRaises(ValueError):
                validated_aliases({"aliases": "not-a-list"})
            with self.assertRaises(ValueError):
                validated_aliases({"aliases": ["bad\nnewline"]})

    @unittest.skipUnless(os.name == "posix", "Production collector uses Linux directory descriptors")
    def test_owner_cold_tier_readme_detection_and_portal_projection(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t) / "share"
            cold = Path(t) / "share_cold"
            for root in ROOTS.values():
                (base / root).mkdir(parents=True)
            (cold / "datasets").mkdir(parents=True)

            # 1) Signed hot dataset with owner & README.md
            hot_ds = base / "datasets" / "hot-ds"
            hot_ds.mkdir()
            (hot_ds / "README.md").write_text("# Hot Dataset\n", encoding="utf-8")
            hot_raw = {
                "schema": "sounex.asset.v1", "kind": "dataset", "visibility": "lab",
                "title": "Hot Corpus", "version": "1.0.0", "summary": "Hot tier",
                "source": "Lab", "license": "CC0", "usage": "Research", "quantity": "5 clips",
                "owner": "研发甲",
            }
            hot_fields = validated(hot_raw, "dataset")
            hot_digest = publication_digest("dataset", hot_fields, owner="研发甲", storage_tier="hot")
            self.assertEqual(hot_digest, publication_digest("dataset", hot_fields, owner="研发甲"))
            self.assertNotEqual(hot_digest, publication_digest("dataset", hot_fields))
            hot_raw["ledger_sync"] = {"ready": True, "version": "1.0.0", "metadata_sha256": hot_digest}
            (hot_ds / "sounex-asset.json").write_text(json.dumps(hot_raw), encoding="utf-8")

            # 2) Signed cold dataset with owner & README.md
            cold_ds = cold / "datasets" / "cold-ds"
            cold_ds.mkdir()
            (cold_ds / "README.md").write_text("# Cold Dataset\n", encoding="utf-8")
            cold_raw = {**hot_raw, "title": "Cold Corpus", "storage_tier": "cold"}
            cold_fields = validated(cold_raw, "dataset")
            cold_digest = publication_digest("dataset", cold_fields, owner="研发甲", storage_tier="cold")
            self.assertNotEqual(cold_digest, publication_digest("dataset", cold_fields, owner="研发甲", storage_tier="hot"))
            cold_raw["ledger_sync"] = {"ready": True, "version": "1.0.0", "metadata_sha256": cold_digest}
            (cold_ds / "sounex-asset.json").write_text(json.dumps(cold_raw), encoding="utf-8")

            # 3) Unannounced hot-declared manifest dropped into cold without README.md
            raw_moved = cold / "datasets" / "unannounced-mv"
            raw_moved.mkdir()
            (raw_moved / "sounex-asset.json").write_text(json.dumps(hot_raw), encoding="utf-8")

            snap = collect(base, cold_share=cold)
            by_loc = {r["location"]: r for r in snap["items"]}
            self.assertEqual(set(by_loc), {
                "/data/share/datasets/hot-ds",
                "/data/share_cold/datasets/cold-ds",
                "/data/share_cold/datasets/unannounced-mv",
            })
            self.assertTrue(by_loc["/data/share/datasets/hot-ds"]["ledger_requested"])
            self.assertTrue(by_loc["/data/share/datasets/hot-ds"]["has_readme"])
            self.assertEqual(by_loc["/data/share/datasets/hot-ds"]["owner"], "研发甲")
            self.assertEqual(by_loc["/data/share/datasets/hot-ds"]["storage_tier"], "hot")

            self.assertTrue(by_loc["/data/share_cold/datasets/cold-ds"]["ledger_requested"])
            self.assertTrue(by_loc["/data/share_cold/datasets/cold-ds"]["has_readme"])
            self.assertEqual(by_loc["/data/share_cold/datasets/cold-ds"]["storage_tier"], "cold")

            # Unannounced move MUST NOT be ledger_requested and MUST report has_readme=False
            self.assertFalse(by_loc["/data/share_cold/datasets/unannounced-mv"].get("ledger_requested"))
            self.assertFalse(by_loc["/data/share_cold/datasets/unannounced-mv"]["has_readme"])

            # Portal cards & ledger snapshot projection accept cold-tier assets and owner
            payload = {"items": [], "sources": []}
            add_shared_assets(payload, snap)
            ledger_snap = {
                "schema": "sounex.ledger-snapshot.v1",
                "tables": [{
                    "kind": "dataset", "table_id": "tblds", "status": "complete",
                    "observed_at": snap["observed_at"],
                    "records": [{
                        "record_id": "reccold1", "asset_id": "sounex:dataset:cold-ds",
                        "path": "/data/share_cold/datasets/cold-ds", "node": "share",
                        "human_fields": {"负责人": "研发甲", "当前进度": "已归档冷盘"},
                    }],
                }],
            }
            apply_ledger_snapshot(payload, ledger_snap)
            cold_card = next(i for i in payload["items"] if i["shared_location"] == "/data/share_cold/datasets/cold-ds")
            self.assertEqual(cold_card["storage_tier"], "cold")
            self.assertEqual(cold_card["card"]["metadata"]["maintainer"], "研发甲")
            self.assertEqual(cold_card["ledger_entry"]["record_id"], "reccold1")

            with self.assertRaises(ValueError):
                validated_owner({"owner": "   "})
            with self.assertRaises(ValueError):
                validated_storage_tier({"storage_tier": "archive"})

            # D3-01: symlinked hot share root MUST be rejected just like cold share root
            hot_link = Path(t) / "hot-link"
            hot_link.symlink_to(base)
            linked_snap = collect(hot_link)
            self.assertEqual(linked_snap["items"], [])
            self.assertEqual(linked_snap["rejected"], {k: 1 for k in ROOTS})
