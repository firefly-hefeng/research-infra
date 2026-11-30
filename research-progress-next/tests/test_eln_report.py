import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import sys

import pytest

from research_weekly import cli
from research_weekly.eln_report import build_report, main
from test_eln_api import make_registry
from test_system import env  # noqa: F401


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("href", "src") and value:
                self.values.append(value)


def snapshot(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


def test_static_report_counts_sha_drilldown_and_no_dead_links(tmp_path):
    registry, original_sha, figure_sha = make_registry(tmp_path)
    before = snapshot(registry)
    output = tmp_path / "report"
    result = build_report(registry, output)
    assert result["projects"] == 2 and result["experiments"] == 4
    assert result["html_pages"] == 9
    assert result["metric_rows"] == 3
    assert result["evidence_files"] == 2 and result["figure_files"] == 1
    for relative in ("index.html", "projects/P-1.html", "experiments/E-1.html",
                     "overview.json", "metrics.csv", "completeness.html", "assets/eln.css"):
        assert (output / relative).is_file()
    copied_figure = output / "assets" / "figures" / (figure_sha + ".png")
    assert hashlib.sha256(copied_figure.read_bytes()).hexdigest() == figure_sha
    copied_original = output / "assets" / "evidence" / (original_sha + ".md")
    assert copied_original.read_bytes() == b"original evidence\n"
    overview = json.loads((output / "overview.json").read_text(encoding="utf-8"))
    assert overview["figure_assets"]["FIG-1"]["sha256"] == figure_sha
    assert overview["evidence_assets"]["S-local"]["source_path"] == "../original.md"

    text_experiment = (output / "experiments" / "E-2.html").read_text(encoding="utf-8")
    assert "约 0.7（原文）" in text_experiment
    assert "/remote/private.md" in text_experiment  # 远程路径只作为文本保留
    assert 'href="file:' not in text_experiment
    related = (output / "experiments" / "E-1.html").read_text(encoding="utf-8")
    assert "experiments/experiments/" not in related
    assert 'href="https://mlflow.example/run/1"' in related

    # Every local HTML hyperlink/src must resolve inside the portable output.
    for page in output.rglob("*.html"):
        parser = Links()
        parser.feed(page.read_text(encoding="utf-8"))
        for value in parser.values:
            if value.startswith(("http://", "https://", "#")):
                continue
            assert not value.startswith(("file:", "/"))
            target = (page.parent / value.split("#", 1)[0]).resolve()
            assert target.is_file(), (page, value)
    assert snapshot(registry) == before


def test_static_report_rejects_figure_sha_mismatch_and_registry_output(tmp_path):
    registry, _, figure_sha = make_registry(tmp_path)
    (tmp_path / "figure.png").write_bytes(b"tampered")
    output = tmp_path / "report"
    result = build_report(registry, output)
    assert result["figure_files"] == 0
    assert result["asset_warnings"] >= 1
    assert not (output / "assets" / "figures" / (figure_sha + ".png")).exists()
    project = (output / "projects" / "P-1.html").read_text(encoding="utf-8")
    assert "SHA-256 未通过校验" in project
    with pytest.raises(ValueError, match="只读 registry"):
        build_report(registry, registry / "report")


def test_module_cli_prints_actual_counts(tmp_path, capsys):
    registry, _, _ = make_registry(tmp_path)
    result = main(["--registry", str(registry), "--output", str(tmp_path / "module-report")])
    printed = json.loads(capsys.readouterr().out)
    assert printed["html_pages"] == result["html_pages"] == 9
    assert printed["experiments"] == 4


def test_main_cli_derives_registry_and_output_from_config(env, tmp_path, monkeypatch, capsys):
    _, _, config_path = env
    registry, _, _ = make_registry(tmp_path)
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    raw["notebooks"] = {"eln_registry": str(registry)}
    config_path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["weekly", "--config", str(config_path), "build-eln-report"])
    assert cli.main() == 0
    printed = json.loads(capsys.readouterr().out)
    output = Path(raw["paths"]["state"]) / "eln" / "report"
    assert Path(printed["output"]) == output
    assert (output / "index.html").is_file()
