import json
from pathlib import Path
import tempfile
import unittest

from flask import Flask

from research_weekly.research_results import blueprint


class ResultsEdition(unittest.TestCase):
    def test_shared_snapshot_details_and_content_addressed_figure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base = root / "research-results"
            rev = "a" * 64
            current = base / rev
            fig = "b" * 64 + ".png"
            (current / "figures").mkdir(parents=True)
            (current / "projects").mkdir()
            (current / "discovery").mkdir()
            (base / "current").write_text(rev)
            (current / "catalogue.json").write_text(json.dumps({"revision": rev, "review_status": "automatic", "projects": [{
                "id": "P-01", "route": "配对比较", "representative_result_ids": ["controlled"],
                "results": [{"id": "baseline", "model": "对照模型"},
                            {"id": "controlled", "model": "已测模型", "source_ids": ["S1"]}],
            }]}))
            (current / "report.md").write_bytes("审阅报告".encode())
            (current / "evidence.zip").write_bytes(b"fixture")
            (current / "discovery" / "1.json").write_text('{"rows":[]}')
            (current / "projects" / "P-01.json").write_text('{"physical":[]}')
            (current / "figures" / fig).write_bytes(b"image")
            app = Flask(__name__)
            cfg = {"security": {"team_reports_shared": True}, "roots": {"state": root}}
            app.config["RESEARCH"] = cfg
            app.register_blueprint(blueprint)
            client = app.test_client()
            url = "/api/research-results"
            brief = client.get(url + "/project-briefs").get_json()
            self.assertEqual(brief["projects"]["P-01"]["models"], ["已测模型"])
            self.assertEqual(brief["projects"]["P-01"]["method"], "配对比较")
            self.assertEqual(brief["review_status"], "automatic")
            for path, expected in ((url, 200), (url + "/report.md", 200), (url + "/evidence.zip", 200),
                                   (url + f"/{rev}/discovery/1.json", 200),
                                   (url + f"/{rev}/projects/P-01.json", 200),
                                   (url + f"/{rev}/figures/{fig}", 200),
                                   (url + f"/{rev}/figures/other.png", 404),
                                   (url + "/invalid/projects/P-01.json", 404)):
                with client.get(path) as response:
                    self.assertEqual(response.status_code, expected, path)
            cfg["security"]["team_reports_shared"] = False
            for path in (url, url + "/project-briefs", url + "/report.md", url + "/evidence.zip", url + f"/{rev}/discovery/1.json",
                         url + f"/{rev}/projects/P-01.json", url + f"/{rev}/figures/{fig}"):
                self.assertEqual(client.get(path).status_code, 403, path)

