import json
import os
from pathlib import Path
import tempfile
import unittest

from research_weekly.results_scan import safe_text, scan, table_text


class ProjectSources(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o022))

    def test_balanced_accuracy_and_project_motivation_survive_extraction(self):
        text = ("# 项目\n"
                "这个项目希望通过说话的声音发现认知风险。\n"
                "历史南京43人的BA为75.33%；这些成绩参与过挑模型。\n"
                '"Beijing_BA": 0.8438719981071809,\n'
                "无关维护备注。\n")
        extracted = safe_text(text.encode(), 20000)
        self.assertIn("2: 这个项目希望", extracted)
        self.assertIn("3: 历史南京43人的BA为75.33%", extracted)
        self.assertIn('4: "Beijing_BA": 0.8438719981071809', extracted)
        self.assertNotIn("无关维护备注", extracted)
        self.assertIn("BA,cohort\n0.7533,Nanjing", table_text(b"BA,cohort\n0.7533,Nanjing", ".csv", 1000))

    def test_existing_sensitive_text_and_table_guards_remain(self):
        text = ("研究目标：password=secret\n"
                "patient_name = Alice; accuracy = 1\n"
                "身份证 123456；模型准确率1\n"
                "验证集 accuracy=0.75\n")
        extracted = safe_text(text.encode(), 20000)
        self.assertEqual(extracted, "4: 验证集 accuracy=0.75")
        self.assertEqual(table_text(b"patient_id,BA\n123,1.0", ".csv", 20000), "")

    def run_scan(self, tmp, project, **options):
        registry = Path(tmp) / "registry.json"
        registry.write_text(json.dumps({"allowed_prefixes": [tmp], **options,
            "roots": [{"project_id": "p", "path": str(project), "audience": "team"}]}))
        return scan(registry, "node", Path(tmp) / "cache.sqlite3", Path(tmp) / "output.json.gz")

    def test_late_aggregate_replaces_incidental_sources_at_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "README.md").write_text("这个项目希望从声音中发现认知风险。")
            for index in range(8):
                (project / f"acceptance-{index}.json").write_text('{"model":"runtime check"}')
            bundle = project / "source_snapshot" / "release" / "candidate"
            bundle.mkdir(parents=True)
            (bundle / "manifest.aggregate.json").write_text('{"Nanjing_BA":0.7532679738562091}')
            result = self.run_scan(tmp, project, max_sources_per_root=2)
            row = result["roots"][0]
            self.assertEqual([Path(s["path"]).name for s in row["sources"]],
                             ["README.md", "manifest.aggregate.json"])
            self.assertEqual(row["sources_skipped"], 8)
            self.assertEqual(result["coverage"]["source_count"], 2)

    def test_environment_and_private_outputs_do_not_consume_source_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            for name in ["ENVs", "vendor", "vendor_tools", "conda-meta", "conda_pkgs",
                         "python_packages", "overlay", "_external", "private"]:
                (project / name).mkdir()
                (project / name / "metrics.json").write_text('{"accuracy":1}')
            (project / "summary.private.json").write_text('{"accuracy":1}')
            (project / "result.json").write_text('{"accuracy":0.75}')
            row = self.run_scan(tmp, project)["roots"][0]
            self.assertEqual([f["path"] for f in row["files"]], ["result.json"])
            self.assertEqual(len(row["sources"]), 1)

    def test_explicit_registered_root_is_not_excluded_by_its_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "envs"
            project.mkdir()
            (project / "README.md").write_text("研究目的：用于比较声音模型。")
            row = self.run_scan(tmp, project)["roots"][0]
            self.assertEqual(row["status"], "scanned")
            self.assertEqual(len(row["sources"]), 1)

    def test_source_limit_zero_keeps_counts_without_selecting(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            (project / "README.md").write_text("研究目标：用于比较声音模型。")
            row = self.run_scan(tmp, project, max_sources_per_root=0)["roots"][0]
            self.assertEqual(row["sources"], [])
            self.assertEqual(row["sources_skipped"], 1)


if __name__ == "__main__":
    unittest.main()
