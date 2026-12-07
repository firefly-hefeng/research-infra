import hashlib
import json
from pathlib import Path

import pytest

from research_weekly.eln_backfill import apply_mlflow_mapping, backfill


REAL_EDITION = (Path(__file__).parents[1] / "var" / "reviews" / "20261201-council" / "edition" /
                "87f18373f62c1ae74649c310fe6b0ac809c85f7deda30523f4d10ad861d843a8")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def snapshot(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def fixture_edition(tmp_path):
    review = tmp_path / "review"
    edition = review / "edition" / "rev1"
    original_bytes = b"# historical evidence\n"
    figure_bytes = b"not-a-real-png-but-hashable-fixture"
    original_sha = hashlib.sha256(original_bytes).hexdigest()
    figure_sha = hashlib.sha256(figure_bytes).hexdigest()
    (review / "originals").mkdir(parents=True)
    (review / "figures").mkdir()
    (review / "originals" / (original_sha + ".md")).write_bytes(original_bytes)
    (review / "figures" / (figure_sha + ".png")).write_bytes(figure_bytes)
    physical = {
        "id": "H-1", "roots": [{"host": "remote", "path": "/data/project", "status": "scanned"}],
        "sources": [{"source_id": "S-1", "title": "README.md", "path": "/data/project/README.md",
                     "date": "2026-01-02", "date_kind": "文件修改时间（UTC）", "sha256": original_sha}],
        "figures": [{"source_id": "FIG-1", "title": "figure", "path": "/data/project/figure.png",
                     "date": "2026-01-03", "date_kind": "文件修改时间（UTC）", "sha256": figure_sha}],
    }
    result = {
        "title": "历史代表结果", "dataset": "数据集甲", "split": "受试者独立测试",
        "metric": "AUC 0.81（保留原文）", "protocol": "历史协议", "baseline": "基线",
        "model": "模型甲", "delta": "原文差值", "claim": "历史结论",
        "date": "实验执行日期未从来源确认", "source_ids": ["S-1"],
    }
    project = {
        "id": "P-1", "name": "项目一", "direction_id": "D-1", "owners": ["成员甲"],
        "description": "研究目的", "question": "研究问题", "stage": "历史阶段",
        "source_ids": ["S-2"], "results": [result], "physical": [physical], "limits": ["历史限制"],
    }
    summary = {
        "schema_version": 1, "revision": "rev1", "as_of": "2026-01-04", "title": "fixture",
        "directions": [{"id": "D-1", "name": "方向"}],
        "projects": [project],
        "records": [{"id": "H-1", "project_id": "P-1", "name": "目录记录", "source_ids": ["S-1"]}],
        "sources": [
            {"id": "S-1", "title": "README.md", "path": "/data/project/README.md",
             "date": "2026-01-02", "date_type": "原件修改时间", "sha256": original_sha},
            {"id": "S-2", "title": "remote-only", "path": "/data/project/missing.json",
             "date": "2026-01-02", "date_type": "原件修改时间", "sha256": "0" * 64},
        ],
        "assets": [{"name": "README", "source_ids": ["S-1"], "project_ids": ["P-1"],
                    "path": "/data/project/README.md", "sha256": original_sha}],
        "conflicts": [{"title": "冲突", "project_ids": ["P-1"], "source_ids": ["S-2"]}],
    }
    write_json(edition / "summary.json", summary)
    write_json(edition / "projects" / "P-1.json", {"physical": [physical]})
    return edition, original_sha, figure_sha


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_backfill_deterministic_id_idempotency_and_original_mapping(tmp_path):
    edition, original_sha, figure_sha = fixture_edition(tmp_path)
    output = tmp_path / "exported"
    before = snapshot(edition)
    index = backfill(edition, output)
    assert index["counts"]["projects"] == 1
    assert index["counts"]["history_records"] == 1
    assert index["counts"]["experiments"] == 1
    assert index["counts"]["edition_sources"] == 2
    assert index["counts"]["figures"] == 1

    project = read_json(output / "projects" / "P-1.json")
    assert project["history_records"][0]["training_run"] is False
    experiment_path = output / "experiments" / "hist-P-1-001.json"
    experiment = read_json(experiment_path)
    assert experiment["results"]["metrics"] == []
    assert experiment["results"]["metric_text"] == "AUC 0.81（保留原文）"
    assert experiment["basic"]["times"]["started_at"] is None
    assert experiment["basic"]["times"]["evidence_at"] == "2026-01-02"
    assert "非执行时间" in experiment["basic"]["times"]["date_kind"] or "修改时间" in experiment["basic"]["times"]["date_kind"]

    sources = {path.stem: read_json(path) for path in (output / "sources").glob("*.json")}
    local = sources["S-1"]
    assert local["sha256"] == original_sha
    assert local["availability"] == "local_original"
    assert not Path(local["local_path"]).is_absolute()
    assert (output / local["local_path"]).resolve().is_file()
    assert sources["S-2"]["availability"] == "remote_only_unavailable"
    assert sources["S-2"]["local_path"] is None
    migration = read_json(output / "migration-map.json")
    assert migration["figures"][0]["local_path"].endswith(figure_sha + ".png")
    assert snapshot(edition) == before

    first_output = snapshot(output)
    backfill(edition, output)
    assert snapshot(output) == first_output

    apply_mlflow_mapping([experiment], {experiment["id"]: {"run_id": "run-1", "run_url": "http://mlflow/run-1"}})
    assert experiment["execution"]["mlflow"]["run_id"] == "run-1"
    assert all(row["field"] != "execution.mlflow.run_id" for row in experiment["missing_fields"])


def test_backfill_refuses_output_inside_edition(tmp_path):
    edition, _, _ = fixture_edition(tmp_path)
    with pytest.raises(ValueError, match="read-only edition"):
        backfill(edition, edition / "exported")


@pytest.mark.skipif(not REAL_EDITION.is_dir(), reason="frozen council edition is not available")
def test_real_edition_read_only_smoke(tmp_path):
    before = snapshot(REAL_EDITION)
    output = tmp_path / "real-export"
    index = backfill(REAL_EDITION, output)
    assert index["counts"]["directions"] == 6
    assert index["counts"]["projects"] == 21
    assert index["counts"]["history_records"] == 102
    assert index["counts"]["experiments"] == 40
    assert index["counts"]["assets"] == 40
    assert index["counts"]["conflicts"] == 12
    assert index["counts"]["edition_sources"] == 1099
    assert index["counts"]["figures"] == 20
    assert len(list((output / "experiments").glob("*.json"))) == 40
    assert sum(len(read_json(path)["history_records"]) for path in (output / "projects").glob("*.json")) == 102
    assert any(source["availability"] == "local_original" for source in index["sources"])
    assert snapshot(REAL_EDITION) == before


def test_sync_publishes_current_and_preserves_manual_run_links(tmp_path):
    from research_weekly.eln_api import load_registry
    from research_weekly.eln_sync import sync_registry

    state = tmp_path.resolve()
    cfg = {"roots": {"state": state}}
    editions = state / "research-results"
    editions.mkdir()
    edition, _, figure = fixture_edition(state)
    first = editions / ("a" * 64)
    edition.rename(first)
    (first / "figures").mkdir()
    (state / "review/figures" / (figure + ".png")).rename(first / "figures" / (figure + ".png"))
    source = read_json(first / "summary.json")
    source["revision"] = first.name
    source["projects"][0]["results"][0]["id"] = "stable-result"
    write_json(first / "summary.json", source)
    (editions / "current").write_text(first.name)
    active = state / "eln/registry"
    assert sync_registry(cfg)["status"] == "published"
    assert sync_registry(cfg)["status"] == "unchanged"
    registry = load_registry(active)
    assert next(row for row in registry["sources"] if row.get("sha256") == figure)["availability"] == "local_original"
    old = registry["root"]
    mapped = registry["experiments"][0]
    old_files = snapshot(old)
    backfill(first, active, update_mlflow={mapped["id"]: {"run_id": "known-run"}})
    assert active.resolve() != old
    assert snapshot(old) == old_files
    assert load_registry(active)["experiments"][0]["execution"]["mlflow"]["run_id"] == "known-run"
    backfill(first, active, update_mlflow={mapped["id"]: {"run_url": "https://mlflow.example/run/1"}})
    old = active.resolve()
    assert load_registry(active)["experiments"][0]["execution"]["mlflow"]["run_id"] == "known-run"
    with pytest.raises(ValueError, match="unknown experiments"):
        backfill(first, active, update_mlflow={"unknown": {"run_id": "wrong"}})
    assert active.resolve() == old
    second = editions / ("b" * 64)
    source["revision"] = second.name
    source["projects"][0]["results"].insert(0, {"id": "new", "title": "独立运行"})
    write_json(second / "summary.json", source)
    (editions / "current").write_text(second.name)
    original = snapshot(old)
    sync_registry(cfg)
    runs = load_registry(active)["experiments"]
    assert [(r["legacy"]["id"], r["execution"]["mlflow"]["run_id"]) for r in runs] == [
        ("new", None), ("stable-result", "known-run")]
    assert snapshot(old) == original

    third = editions / ("c" * 64)
    source["revision"] = third.name
    source["projects"][0]["results"].pop()
    write_json(third / "summary.json", source)
    (editions / "current").write_text(third.name)
    previous = active.resolve()
    with pytest.raises(ValueError, match="核对历史运行映射"):
        sync_registry(cfg)
    assert active.resolve() == previous


def test_sync_skips_manually_maintained_registry(tmp_path):
    from research_weekly.eln_sync import sync_registry

    state = tmp_path.resolve()
    root = state / "eln/registry"
    root.mkdir(parents=True)
    assert sync_registry({"roots": {"state": state}})["status"] == "custom_registry"
    assert sync_registry({"notebooks": {"eln_registry": str(root)}})["status"] == "custom_registry"
    assert not root.is_symlink() and not list(root.iterdir())


def test_live_eln_uses_reviewed_edition_and_rejects_revocation_after_cache(tmp_path):
    from flask import Flask
    from research_weekly.eln_api import blueprint, load_registry, resolve_local_source
    from research_weekly.eln_backfill import UnpublishedEdition
    from research_weekly.eln_sync import sync_registry
    state = tmp_path.resolve()
    cfg = {"roots":{"state":state},"security":{"team_reports_shared":True}}
    source,original,figure = fixture_edition(state)
    output = state/"research-results"
    output.mkdir()
    revision = "b"*64
    revoked = "a"*64
    edition = output/revision
    source.rename(edition)
    summary = read_json(edition/"summary.json")
    summary["revision"] = revision
    write_json(edition/"summary.json",summary)
    (output/"current").write_text(revision)
    policy = state/"eln/revoked-editions.json"
    write_json(policy,{"schema_version":1,"revisions":[revoked]})
    # Same matching source hash in a sibling archive must never grant public download.
    (state/"review/originals").rename(state/"originals")
    (state/"review/figures").rename(edition/"figures")
    assert sync_registry(cfg)["revision"] == revision
    root = state/"eln/registry"
    registry = load_registry(root)
    item = next(row for row in registry["sources"] if row["sha256"] == original)
    assert item["availability"] != "local_original"
    assert resolve_local_source(registry,{**item,"availability":"local_original","local_path":str(state/"originals"/(original+".md"))}) is None
    app = Flask(__name__)
    app.config["RESEARCH"] = cfg
    app.register_blueprint(blueprint)
    client = app.test_client()
    assert client.get("/api/eln/evidence/S-1").status_code == 404
    response = client.get("/api/eln/evidence/FIG-1")
    assert response.status_code == 200 and hashlib.sha256(response.data).hexdigest() == figure
    assert client.get("/api/eln/export.csv").status_code == 200
    (output/"current").write_text(revoked)
    for url in ("","/overview","/sources/S-1","/evidence/FIG-1","/export.csv","/export.json"):
        assert client.get("/api/eln"+url).status_code == 503
    with pytest.raises(UnpublishedEdition):
        sync_registry(cfg)
    (output/"current").write_text(revision)
    write_json(policy,{"schema_version":1,"revisions":[revoked,revision]})
    with pytest.raises(UnpublishedEdition):
        load_registry(root)
    assert client.get("/api/eln/evidence/FIG-1").status_code == 503
    assert (root/".managed").read_text().strip()==revision
