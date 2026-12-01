import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from research_weekly.results_scan import scan


class ResultsScan(unittest.TestCase):
    def test_bounded_team_scan_and_incremental_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "data" / "project"
            project.mkdir(parents=True)
            (project / "result.json").write_text('{"metric":"AUC 0.81","dataset":"dev"}', encoding="utf-8")
            (project / "notes.md").write_text("# 结果\nMacro F1 0.75\n", encoding="utf-8")
            (project / "patient-result.json").write_text('{"metric":"不得收录"}', encoding="utf-8")
            (project / "audio.wav").write_bytes(b"raw")
            (project / "raw").mkdir()
            (project / "raw" / "result.json").write_text('{"metric":"原始目录跳过"}', encoding="utf-8")
            registry = root / "registry.json"
            registry.write_text(json.dumps({"allowed_prefixes": [str(root)], "max_files": 100,
                "roots": [{"project_id": "p", "path": str(project), "audience": "team"}]}), encoding="utf-8")
            cache, output = root / "cache.sqlite3", root / "snapshot.json.gz"
            first = scan(registry, "test", cache, output)
            self.assertEqual(first["roots"][0]["status"], "scanned")
            self.assertEqual(len(first["roots"][0]["files"]), 2)
            self.assertEqual(len(first["roots"][0]["sources"]), 2)
            self.assertTrue(all("patient" not in source["path"] for source in first["roots"][0]["sources"]))
            packed = json.loads(gzip.decompress(output.read_bytes()))
            self.assertEqual(packed["coverage"]["source_count"], 2)
            self.assertIsInstance(packed["ended_at"], str)
            (project / "new-result.json").write_text('{"metric":"AUC 0.82"}', encoding="utf-8")
            second = scan(registry, "test", cache, output)
            self.assertEqual(second["coverage"]["source_count"], 3)
            self.assertEqual(len(second["roots"][0]["sources"]), 3)
            connection = sqlite3.connect(cache)
            try:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM files").fetchone()[0], 3)
            finally:
                connection.close()

    def test_interrupted_run_resumes_without_hiding_later_scheduled_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "result-0.json").write_text('{"metric":0}', encoding="utf-8")
            registry = Path(tmp) / "registry.json"
            registry.write_text(json.dumps({"allowed_prefixes": [tmp],
                "roots": [{"project_id": "p", "path": str(project), "audience": "team"}]}), encoding="utf-8")
            cache, output = Path(tmp) / "cache.sqlite3", Path(tmp) / "snapshot.json.gz"
            scan(registry, "test", cache, output)
            (project / "result-1.json").write_text('{"metric":1}', encoding="utf-8")
            with mock.patch("research_weekly.results_scan.atomic_gzip_stream", side_effect=OSError("interrupted")):
                with self.assertRaises(OSError):
                    scan(registry, "test", cache, output)
            (project / "result-2.json").write_text('{"metric":2}', encoding="utf-8")
            resumed = scan(registry, "test", cache, output)
            self.assertEqual(resumed["coverage"]["source_count"], 2)
            self.assertFalse((output.parent / "checkpoints" / ".scan-in-progress").exists())
            fresh = scan(registry, "test", cache, output)
            self.assertEqual(fresh["coverage"]["source_count"], 3)

    def test_rejects_outside_root_and_hashes_large_file_completely(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            allowed = root / "allowed"
            allowed.mkdir()
            outside = root / "outside"
            outside.mkdir()
            registry = root / "registry.json"
            registry.write_text(json.dumps({"allowed_prefixes": [str(allowed)],
                "roots": [{"project_id": "bad", "path": str(outside)}]}), encoding="utf-8")
            result = scan(registry, "test", root / "cache.sqlite3", root / "snapshot.json.gz")
            self.assertEqual(result["roots"][0]["status"], "rejected")

            (allowed / "result.log").write_bytes(b"0123456789abcdef")
            registry.write_text(json.dumps({"allowed_prefixes": [str(allowed)], "max_file_bytes": 4,
                "roots": [{"project_id": "p", "path": str(allowed), "audience": "team"}]}), encoding="utf-8")
            result = scan(registry, "test", root / "cache.sqlite3", root / "snapshot.json.gz")
            item = result["roots"][0]["files"][0]
            self.assertEqual(item["sha256"], hashlib.sha256(b"0123456789abcdef").hexdigest())
            self.assertNotIn("truncated", item["sha256"])
            self.assertEqual(result["roots"][0]["sources"], [])

    def test_metadata_and_source_limits_keep_full_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            for index in range(3):
                (project / f"result-{index}.json").write_text(json.dumps({"metric": index}), encoding="utf-8")
            registry = Path(tmp) / "registry.json"
            registry.write_text(json.dumps({"allowed_prefixes": [tmp], "max_metadata_per_root": 2,
                "max_sources_per_root": 1, "roots": [{"project_id": "p", "path": str(project), "audience": "team"}]}), encoding="utf-8")
            result = scan(registry, "test", Path(tmp) / "cache.sqlite3", Path(tmp) / "snapshot.json.gz")
            row = result["roots"][0]
            self.assertEqual(len(row["files"]), 2)
            self.assertEqual(row["metadata_skipped"], 1)
            self.assertEqual(len(row["sources"]), 1)
            self.assertEqual(row["sources_skipped"], 2)
            self.assertEqual(result["coverage"]["files_seen"], 3)


if __name__ == "__main__":
    unittest.main()
