import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_weekly.results_agent import refresh
from test_build_results import PNG, inputs


class ResultsAgent(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.catalogue, self.physical = inputs()
        digest = hashlib.sha256(PNG).hexdigest()
        self.physical["projects"][0]["figures"][0].update(asset=f"figures/{digest}.png", sha256=digest)
        (self.root / "seed" / "figures").mkdir(parents=True)
        (self.root / "seed" / "figures" / f"{digest}.png").write_bytes(PNG)
        self.synthesis = self.root / "seed" / "synthesis.json"
        self.physical_path = self.root / "seed" / "physical.json"
        self.synthesis.write_text(json.dumps(self.catalogue), encoding="utf-8")
        self.physical_path.write_text(json.dumps(self.physical), encoding="utf-8")
        self.output = self.root / "state" / "research-results"
        self.cfg = {"roots": {"state": self.root / "state"},
                    "summary": {"api_base": "http://127.0.0.1:8000/v1", "model": "test-model", "timeout_seconds": 5},
                    "results_agent": {"enabled": True, "seed_synthesis": str(self.synthesis),
                                      "seed_physical": str(self.physical_path), "output": str(self.output),
                                      "snapshots": []}}

    def tearDown(self):
        self.temporary.cleanup()

    def test_permission_review_precedes_model_and_approved_inputs_publish(self):
        path = self.add_snapshot()
        self.cfg['results_agent']['required_visibility_filter_version'] = 3
        with patch('research_weekly.results_agent.complete_json') as model:
            with self.assertRaisesRegex(ValueError, '快照'):
                refresh(self.cfg)
            model.assert_not_called()
        self.assertFalse((self.output / 'current').exists())
        data = json.loads(gzip.decompress(path.read_bytes()))
        data['coverage'] = {'visibility_filter_version': 3}
        path.write_bytes(gzip.compress(json.dumps(data).encode()))
        with patch('research_weekly.results_agent.complete_json', return_value=self.response()):
            self.assertEqual(refresh(self.cfg)['status'], 'ready')

    def add_snapshot(self, project="p"):
        source = {"id": "scan-new", "host": "test", "path": "/data/new-result.json",
                  "sha256": "a" * 64, "date": "2026-12-01", "status": "verified", "text": "AUC 0.90"}
        snapshot = {"host": "test", "started_at": "2026-12-01T00:00:00+00:00",
                    "ended_at": "2026-12-01T00:01:00+00:00",
                    "roots": [{"project_id": project, "sources": [source]}]}
        path = self.root / "snapshot.json.gz"
        path.write_bytes(gzip.compress(json.dumps(snapshot).encode(), mtime=0))
        self.cfg["results_agent"]["snapshots"] = [str(path)]
        return path

    def response(self, quote="AUC 0.90", source="scan-new"):
        return {"overview": "有原文依据的新总览。", "overview_evidence": [{"source_id": source, "quote": quote}],
                "projects": [{"id": "p", "conclusion": "新项目结论。", "best": "新证据仍属单次结果。",
                              "best_status": "single_high", "evidence": [{"source_id": source, "quote": quote}]}]}

    def test_publish_unchanged_and_failure_keeps_current(self):
        self.add_snapshot()
        with patch("research_weekly.results_agent.complete_json", return_value=self.response()):
            result = refresh(self.cfg)
        revision = result["revision"]
        self.assertEqual(result["status"], "ready")
        self.assertEqual((self.output / "current").read_text().strip(), revision)
        summary = json.loads((self.output / revision / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["review_status"], "automatic")
        self.assertEqual(summary["projects"][0]["best_result_ids"], [])
        self.assertTrue(any(source["id"] == "scan-new" for source in summary["sources"]))
        with patch("research_weekly.results_agent.complete_json") as model:
            self.assertEqual(refresh(self.cfg)["status"], "unchanged")
            model.assert_not_called()
        with patch("research_weekly.results_agent.complete_json", return_value=self.response(quote="伪造")):
            with self.assertRaisesRegex(ValueError, "引文"):
                refresh(self.cfg, force=True)
        self.assertEqual((self.output / "current").read_text().strip(), revision)
        status = json.loads((self.output.parent / "research-results-agent-status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["status"], "failed")

    def test_input_change_during_model_call_is_not_published(self):
        self.add_snapshot()
        def mutate(*args, **kwargs):
            self.synthesis.write_text(json.dumps(self.catalogue) + "\n", encoding="utf-8")
            return self.response()
        with patch("research_weekly.results_agent.complete_json", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "发生变化"):
                refresh(self.cfg)
        self.assertFalse((self.output / "current").exists())

    def test_seed_sources_are_available_without_new_snapshot(self):
        response = self.response(quote="结论", source="s")
        with patch("research_weekly.results_agent.complete_json", return_value=response) as model:
            result = refresh(self.cfg)
        self.assertEqual(result["status"], "ready")
        prompt = model.call_args.args[1][1]["content"]
        self.assertIn('"id": "s"', prompt)
        self.assertIn("结论", prompt)

    def test_inventory_alias_is_mapped_to_formal_project(self):
        self.catalogue["records"][0]["id"] = "H-001"
        self.catalogue["projects"][0]["record_ids"] = ["H-001"]
        self.synthesis.write_text(json.dumps(self.catalogue), encoding="utf-8")
        self.add_snapshot(project="H-001")
        with patch("research_weekly.results_agent.complete_json", return_value=self.response()):
            result = refresh(self.cfg)
        self.assertEqual(result["status"], "ready")

    def test_cross_project_scan_citation_is_rejected(self):
        self.add_snapshot(project="another-project")
        with patch("research_weekly.results_agent.complete_json", return_value=self.response()):
            with self.assertRaisesRegex(ValueError, "其他项目"):
                refresh(self.cfg)
        self.assertFalse((self.output / "current").exists())


if __name__ == "__main__":
    unittest.main()
