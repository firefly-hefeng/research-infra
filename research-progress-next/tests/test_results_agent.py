import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_weekly.results_agent import collect_sources, prompt, refresh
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

    def receipt(self):
        return json.loads((self.output.parent / "research-results-agent-status.json").read_text(encoding="utf-8"))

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
        with patch("research_weekly.results_agent.complete_json", return_value=self.response()) as model:
            with self.assertRaisesRegex(ValueError, "其他项目"):
                refresh(self.cfg)
        self.assertEqual(model.call_count, 1)
        self.assertNotIn("scan-new", model.call_args.args[1][-1]["content"])
        self.assertEqual(self.receipt()["error_code"], "cross_project")
        self.assertFalse((self.output / "current").exists())

    def test_fair_prompt_budget_filters_before_selection_and_preserves_excerpts(self):
        projects = [{"id": pid, "name": pid} for pid in ("p", "q", "empty")]
        sources = {}
        for i, (pid, node) in enumerate([("other", "101"), ("p", "101"), ("p", "101"),
                                        ("q", "101"), ("q", "47")]):
            sources[str(i)] = {"id": str(i), "path": "example", "project_id": pid,
                               "host": node, "text": str(i) * 100}
        counts = {}
        request = prompt("测试", projects, sources, 40, diagnostics=counts)
        rows = json.loads(request[1]["content"])["sources"]
        self.assertEqual([row["id"] for row in rows], ["1", "4"])
        self.assertEqual([row["excerpts"] for row in rows], [{"E1": "1" * 20}, {"E2": "4" * 20}])
        self.assertEqual(counts["excluded_unregistered"], 1)
        self.assertEqual(counts["registered_projects"], 3)
        self.assertEqual(counts["eligible_projects"], 2)
        self.assertEqual(counts["prompt_projects"], 2)
        self.assertEqual(counts["prompt_nodes"], 2)
        self.assertEqual(counts["trimmed_sources"], 2)

    def test_numbered_excerpts_preserve_whitespace_and_only_publish_sent_prefix(self):
        path = self.add_snapshot()
        snapshot = json.loads(gzip.decompress(path.read_bytes()))
        original = ("标题\r\n  AUC 0.90。中文  \t" * 44) + "未入选的尾部"
        snapshot["roots"][0]["sources"][0]["text"] = original
        path.write_bytes(gzip.compress(json.dumps(snapshot).encode()))
        self.cfg["results_agent"]["max_prompt_chars"] = 540 + len(self.catalogue["sources"][0]["quoted_text"])

        def model(settings, messages, **kwargs):
            rows = json.loads(messages[-1]["content"])["sources"]
            row = next(r for r in rows if r["id"] == "scan-new")
            chunks = row["excerpts"]
            self.assertGreater(len(chunks), 1)
            self.assertEqual("".join(chunks.values()), original[:540])
            self.assertEqual(sum(len(r["excerpts"]) for r in rows), len({k for r in rows for k in r["excerpts"]}))
            response = self.response()
            response["overview_evidence"] = [{"ref": next(iter(chunks))}]
            response["projects"][0]["evidence"] = [{"ref": next(reversed(chunks))}]
            return response

        with patch("research_weekly.results_agent.complete_json", side_effect=model):
            result = refresh(self.cfg)
        doc = json.loads((self.output / result["revision"] / "summary.json").read_bytes())
        self.assertEqual(next(r["quoted_text"] for r in doc["sources"] if r["id"] == "scan-new"), original[:540])
        self.assertIn("scan-new", doc["projects"][0]["source_ids"])

    def test_invalid_or_mixed_excerpt_reference_never_publishes(self):
        self.add_snapshot()
        for invalid in ({"ref": "E0"}, {"ref": ["E1"]}, {"ref": "E1", "quote": "改写"}):
            with self.subTest(invalid=invalid):
                response = self.response()
                response["projects"][0]["evidence"] = [invalid]
                with patch("research_weekly.results_agent.complete_json", return_value=response):
                    with self.assertRaises(ValueError):
                        refresh(self.cfg)
                self.assertFalse((self.output / "current").exists())

    def test_numbered_excerpt_still_enforces_project_ownership(self):
        self.catalogue["projects"].append({"id": "other", "name": "其他", "source_ids": ["other-seed"]})
        self.catalogue["sources"].append({"id": "other-seed", "quoted_text": "另一项目"})
        self.synthesis.write_text(json.dumps(self.catalogue), encoding="utf-8")
        response = self.response()
        response["overview_evidence"] = [{"ref": "E1"}]
        response["projects"][0]["evidence"] = [{"ref": "E2"}]
        with patch("research_weekly.results_agent.complete_json", return_value=response) as model:
            with self.assertRaisesRegex(ValueError, "其他项目"):
                refresh(self.cfg)
        self.assertEqual(model.call_count, 1)
        self.assertFalse((self.output / "current").exists())

    def test_ambiguous_source_cannot_change_project_by_input_order(self):
        source = {"id": "shared", "text": "AUC 0.7", "path": "/example"}
        rows = [{"project_id": pid, "sources": [source]} for pid in ("a", "b", "a")]
        counts = {}
        scanned, _ = collect_sources([("snap", {"roots": rows})], 100, {}, diagnostics=counts)
        self.assertEqual(scanned, {})
        self.assertEqual(counts["excluded_ambiguous"], 1)
        same, _ = collect_sources([("snap", {"roots": rows})], 100, {"b": "a"})
        self.assertEqual(list(same), ["shared"])

    def test_sensitive_sources_removed_before_clipping_including_paths(self):
        path = self.add_snapshot()
        snapshot = json.loads(gzip.decompress(path.read_bytes()))
        raw = ["sk-" + "x" * 24, "github_" + "pat_" + "x" * 40, "-----BEGIN " + "RSA PRIVATE KEY-----"]
        for index, token in enumerate(raw):
            snapshot["roots"][0]["sources"].append({
                "id": f"withheld-{index}", "path": "/example/" + (token if index == 1 else "report"),
                "text": "AUC 0.99 " + ("x" * 50) + (" " + token if index != 1 else "")})
        path.write_bytes(gzip.compress(json.dumps(snapshot).encode()))
        self.cfg["results_agent"]["max_source_chars"] = 10
        with patch("research_weekly.results_agent.complete_json", return_value=self.response()) as model:
            result = refresh(self.cfg)
        self.assertEqual(result["excluded_sensitive"], 3)
        self.assertNotIn("withheld-", str(model.call_args))
        for token in raw:
            self.assertNotIn(token, str(model.call_args) + str(self.receipt()))

    def test_sensitive_overview_blocks_model_and_has_no_raw_error(self):
        marker = "github_" + "pat_" + "x" * 32
        self.catalogue["overview"] = marker
        self.synthesis.write_text(json.dumps(self.catalogue), encoding="utf-8")
        with patch("research_weekly.results_agent.complete_json") as model:
            with self.assertRaises(ValueError) as exc:
                refresh(self.cfg)
            model.assert_not_called()
        self.assertEqual(self.receipt()["error_code"], "restricted_prompt")
        self.assertNotIn(marker, str(self.receipt()) + str(exc.exception))

    def test_quote_retry_uses_only_sent_text_and_never_echoes_bad_output(self):
        self.add_snapshot()
        self.cfg["results_agent"]["max_prompt_chars"] = 8
        invalid = self.response(quote="0.90")
        invalid["overview"] = "模型首次返回的不可信字段"
        with patch("research_weekly.results_agent.complete_json",
                   side_effect=[invalid, self.response(quote="AUC")]) as model:
            result = refresh(self.cfg)
        self.assertEqual((result["attempts"], result["retry_code"]), (2, "quote_mismatch"))
        self.assertEqual(model.call_count, 2)
        self.assertNotIn("0.90", str(model.call_args))
        self.assertNotIn(invalid["overview"], str(model.call_args) + str(self.receipt()))
        self.assertEqual(result["status"], "ready")

    def test_repeated_mismatch_fails_closed_and_receipt_is_redacted(self):
        self.add_snapshot()
        bad_quote = "模型返回的不存在的片段"
        with patch("research_weekly.results_agent.complete_json", return_value=self.response(bad_quote)) as model:
            with self.assertRaises(ValueError):
                refresh(self.cfg)
        self.assertEqual(model.call_count, 2)
        receipt = self.receipt()
        self.assertEqual((receipt["stage"], receipt["error_code"]), ("validate_response", "quote_mismatch"))
        self.assertNotIn(bad_quote, str(receipt) + str(model.call_args))
        self.assertFalse((self.output / "current").exists())

    def test_explicit_abstention_can_only_supply_a_non_claim(self):
        self.add_snapshot()
        response = self.response()
        response["projects"][0].update(best_status="undetermined", best=None)
        with patch("research_weekly.results_agent.complete_json", return_value=response) as model:
            result = refresh(self.cfg)
        self.assertEqual(model.call_count, 1)
        summary = json.loads((self.output / result["revision"] / "summary.json").read_text(encoding="utf-8"))
        project = summary["projects"][0]
        self.assertEqual((project["best"], project["best_status"]), ("目前无法可靠判定。", "undetermined"))
        self.assertEqual(project["best_result_ids"], [])

    def test_missing_claim_retries_once_and_rejects_blank_or_structured_text(self):
        self.add_snapshot()
        for key, value in (("best", None), ("best", {"auc": 0.99}), ("conclusion", " ")):
            with self.subTest(key=key, value=value):
                response = self.response()
                response["projects"][0][key] = value
                with patch("research_weekly.results_agent.complete_json", return_value=response) as model:
                    with self.assertRaises(ValueError):
                        refresh(self.cfg)
                self.assertEqual(model.call_count, 2)
                self.assertEqual(self.receipt()["error_code"], "empty_" + key)
                self.assertFalse((self.output / "current").exists())

    def test_model_exception_and_missing_input_have_distinct_receipts(self):
        marker = "测试中的私有模型异常正文"
        with patch("research_weekly.results_agent.complete_json", side_effect=ValueError(marker)) as model:
            with self.assertRaises(ValueError) as exc:
                refresh(self.cfg)
            self.assertEqual(model.call_count, 1)
        self.assertEqual(self.receipt()["stage"], "model")
        self.assertNotIn(marker, str(self.receipt()) + str(exc.exception))
        self.cfg["results_agent"]["snapshots"] = [str(self.root / "absent.json.gz")]
        with self.assertRaises(ValueError) as missing:
            refresh(self.cfg)
        self.assertEqual(self.receipt()["stage"], "read_inputs")
        self.assertNotIn("absent.json.gz", str(self.receipt()) + str(missing.exception))

    def test_registered_project_may_not_borrow_another_projects_seed(self):
        self.catalogue["projects"].append({"id": "other", "name": "其他项目", "source_ids": ["other-seed"]})
        self.catalogue["sources"].append({"id": "other-seed", "quoted_text": "原文"})
        self.synthesis.write_text(json.dumps(self.catalogue), encoding="utf-8")
        with patch("research_weekly.results_agent.complete_json",
                   return_value=self.response("原文", "other-seed")) as model:
            with self.assertRaisesRegex(ValueError, "其他项目"):
                refresh(self.cfg)
            self.assertEqual(model.call_count, 1)
        self.assertEqual(self.receipt()["error_code"], "cross_project")


if __name__ == "__main__":
    unittest.main()
