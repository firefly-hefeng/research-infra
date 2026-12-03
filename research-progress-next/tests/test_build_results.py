import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest

from research_weekly.build_results import assemble, build
from research_weekly.results_offline import render as render_offline


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1S0AAAAASUVORK5CYII=")
SIGNATURE = "b" * 64


def inputs():
    catalogue = {
        "as_of": "2026-12-01",
        "title": "测试成果",
        "review_status": "human_reviewed",
        "overview": "有来源的结论。",
        "overview_source_ids": ["s"],
        "directions": [{"id": "d", "name": "方向", "question": "问题", "route": "路线", "stage": "探索",
                        "conclusion": "结论", "reliability": "范围", "gaps": [], "project_ids": ["p"],
                        "representative_ids": ["p"], "source_ids": ["s"], "evidence_status": "controlled"}],
        "projects": [{"id": "p", "name": "项目", "owners": ["甲"], "direction_id": "d", "record_ids": ["r"],
                      "source_ids": ["s"], "conclusion": "项目结论", "best": "同协议最优。",
                      "best_status": "comparable_best", "evidence_status": "controlled",
                      "best_result_ids": ["p-R01"], "representative_result_ids": ["p-R01"],
                      "results": [{"id": "p-R01", "title": "核心结果", "metric": "1.0", "source_ids": ["s"]}]}],
        "records": [{"id": "r", "name": "历史目录", "owner": "甲", "role": "精确归并", "roots": "/data/project",
                     "project_id": "p", "source_ids": ["s"]}],
        "sources": [{"id": "s", "path": "/data/result.json", "quoted_text": "结论"}],
        "assets": [], "conflicts": [], "actions": [],
    }
    physical = {
        "scope": {"totals": {}},
        "projects": [{"id": "p", "roots": [], "sources": [],
                      "figures": [{"asset": f"figures/{SIGNATURE}.png", "sha256": SIGNATURE,
                                   "title": "原图", "caption": "图注", "featured": True,
                                   "path": "/data/figure.png", "host": "lab"}]}],
    }
    return catalogue, physical


class BuildResults(unittest.TestCase):
    def write_inputs(self, root, catalogue, physical):
        (root / "figures").mkdir(parents=True)
        # The fixture signature is replaced by the real digest before assembly.
        import hashlib
        digest = hashlib.sha256(PNG).hexdigest()
        physical["projects"][0]["figures"][0].update(asset=f"figures/{digest}.png", sha256=digest)
        (root / "figures" / f"{digest}.png").write_bytes(PNG)
        (root / "synthesis.json").write_text(json.dumps(catalogue), encoding="utf-8")
        (root / "physical.json").write_text(json.dumps(physical), encoding="utf-8")

    def test_build_report_and_offline_share_one_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalogue, physical = inputs()
            self.write_inputs(root, catalogue, physical)
            target = build(root / "synthesis.json", root / "physical.json", root / "edition")
            summary = json.loads((target / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["projects"][0]["best_result_ids"], ["p-R01"])
            report = (target / "report.md").read_text(encoding="utf-8")
            self.assertIn("同协议最优", report)
            self.assertLess(report.index("核心结果"), report.index("实验原件复核") if "实验原件复核" in report else len(report))
            output = render_offline(target, root / "offline.html")
            html = output.read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", html)
            self.assertNotIn("https://rmp.wuwangwo.top/progress/api/research-results/", html)

    def test_direction_method_roundtrips_into_report_and_catalogue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalogue, physical = inputs()
            catalogue["directions"][0].update(method_overview="融合声音表征，并以语言行为解释预测。", method_source_ids=["s"])
            self.write_inputs(root, catalogue, physical)
            target = build(root / "synthesis.json", root / "physical.json", root / "edition")
            summary = json.loads((target / "catalogue.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["directions"][0]["method_source_ids"], ["s"])
            report = (target / "report.md").read_text(encoding="utf-8")
            self.assertIn("融合声音表征，并以语言行为解释预测。", report)
            self.assertIn("验证路线", report)
            self.assertIn("[s](#source-s)", report)
            self.assertNotIn("方向代表图", report)
            self.assertIn("#### 原图", report)

    def test_direction_method_rejects_missing_or_unrelated_evidence(self):
        cases = [
            {"method_overview": ""},
            {"method_overview": "整体方法", "method_source_ids": []},
            {"method_overview": "整体方法", "method_source_ids": "s"},
            {"method_overview": "整体方法", "method_source_ids": ["s", "s"]},
            {"method_overview": "整体方法", "method_source_ids": ["missing"]},
            {"method_overview": "整体方法", "method_source_ids": ["outside"]},
            {"method_source_ids": ["s"]},
        ]
        for method in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                catalogue, physical = inputs()
                catalogue["sources"].append({"id": "outside", "title": "不是本方向项目的来源"})
                catalogue["directions"][0].update(method)
                with self.assertRaises(ValueError):
                    assemble(catalogue, physical, Path(tmp))

    def test_rejects_unknown_result_reference_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalogue, physical = inputs()
            self.write_inputs(root, catalogue, physical)
            catalogue["projects"][0]["best_result_ids"] = ["missing"]
            with self.assertRaisesRegex(ValueError, "unknown best_result_ids"):
                assemble(copy.deepcopy(catalogue), copy.deepcopy(physical), root / "figures")
            catalogue, physical = inputs()
            catalogue["projects"][0]["best_status"] = "best"
            with self.assertRaisesRegex(ValueError, "Invalid best status"):
                assemble(copy.deepcopy(catalogue), copy.deepcopy(physical), root / "figures")


if __name__ == "__main__":
    unittest.main()
