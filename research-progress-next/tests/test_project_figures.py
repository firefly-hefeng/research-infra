import json
from pathlib import Path
import tempfile
import unittest

from flask import Flask

from research_weekly.project_figures import RMS, blueprint, install


class ProjectFigures(unittest.TestCase):
    def test_only_current_shared_figures_are_accessible(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            state = base / "state"
            root = state / "project-figures"
            root.mkdir(parents=True)
            # Simulate attachments left behind after a narrower re-import.
            (root / "architecture.png").write_bytes(b"old")
            (root / "LICENSE.txt").write_text("old")
            (root / "index.json").write_text("{}")
            app = Flask(__name__)
            cfg = {"roots": {"state": state}, "security": {"team_reports_shared": True}}
            app.config["RESEARCH"] = cfg
            app.register_blueprint(blueprint)
            client = app.test_client()
            endpoint = "/api/team/project-figures"
            self.assertEqual(client.get(endpoint).json, {})
            self.assertEqual(client.get(endpoint + "/PIPE-MOSS-DIAR/architecture.png").status_code, 404)
            cfg["security"]["team_reports_shared"] = False
            self.assertEqual(client.get(endpoint).status_code, 403)
            self.assertEqual(client.get(endpoint + "/PIPE-MOSS-DIAR/architecture.png").status_code, 403)

    def test_chart_import_preserves_validation_denominators(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            source = base / "public" / RMS
            source.mkdir(parents=True)
            metric = {"SL": {"n": 128, "gs2": 64, "A_gs2": 0.5},
                      "SR": {"n": 128, "gs2": 32, "A_gs2": 0.25}}
            for step in (1000, 500):
                (source / f"metrics-step-{step}.json").write_text(json.dumps(metric))
            figures = install(base / "public", base / "state")
            self.assertEqual(figures["RES-SPATIAL-AQA"]["rows"], [[500, 64, 32], [1000, 64, 32]])
            metric["SR"]["n"] = 64
            (source / "metrics-step-500.json").write_text(json.dumps(metric))
            with self.assertRaises(ValueError):
                install(base / "public", base / "state")
            saved = json.loads((base / "state" / "project-figures" / "index.json").read_text())
            self.assertEqual(saved, figures)
