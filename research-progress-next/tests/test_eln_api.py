import csv
import hashlib
import io
import json
from pathlib import Path

import pytest

from research_weekly import notebooks
from research_weekly.eln_api import registry_root
from research_weekly.eln_model import normalize_experiment
from test_system import HEADERS, env  # noqa: F401


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def make_registry(tmp_path):
    registry = tmp_path / "registry"
    original = tmp_path / "original.md"
    original.write_bytes(b"original evidence\n")
    figure = tmp_path / "figure.png"
    figure.write_bytes(b"figure fixture bytes\n")
    original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
    figure_sha = hashlib.sha256(figure.read_bytes()).hexdigest()
    projects = [
        {
            "schema_version": "1.0", "id": "P-1", "name": "项目一", "direction_id": "D-1",
            "secondary_direction_ids": [], "owners": ["甲同学"], "directory_owners": [],
            "description": "项目说明", "question": "项目问题", "stage": "验证中", "status": "active",
            "source_ids": ["S-local"], "history_records": [{"id": "H-1", "title": "既有里程碑"}],
            "experiment_ids": ["E-1", "E-2", "E-4"], "assets": [],
            "physical": [{"figures": [{"source_id": "FIG-1", "title": "真实原图", "sha256": figure_sha,
                                      "path": "/remote/figure.png"}], "sources": []}],
            "gaps": [{"reason": "已有项目缺口"}], "missing_fields": [],
            "legacy": {"conclusion": "项目已有结论", "reliable": "既有可靠口径", "limits": ["已有风险"],
                       "next": "既有下一步"},
        },
        {
            "schema_version": "1.0", "id": "P-2", "name": "项目二", "direction_id": "D-2",
            "secondary_direction_ids": [], "owners": ["乙同学"], "directory_owners": [],
            "description": None, "question": "另一问题", "stage": "阶段二", "status": "active",
            "source_ids": [], "history_records": [], "experiment_ids": ["E-3"], "assets": [],
            "physical": [], "gaps": [], "missing_fields": [], "legacy": {},
        },
    ]

    def experiment(ident, project_id, name, status, evidence_at, metric=None, metric_text=None,
                   run_url=None, source_id="S-local"):
        raw = {
            "id": ident, "project_id": project_id,
            "basic": {
                "project": {"id": project_id}, "experiment": {"id": ident, "kind": "run"},
                "name": name, "owner": projects[0]["owners"][0] if project_id == "P-1" else "乙同学",
                "times": {"evidence_at": evidence_at, "date_kind": "来源证据日期（非执行时间）"},
                "status": status,
            },
            "datasets": [{"name": "数据集", "version": "v1", "split": "独立测试"}],
            "design": {"params": {"seed": 7}, "comparison": {"protocol": "协议-" + project_id}},
            "execution": {"mlflow": {"run_url": run_url}},
            "results": {"metrics": [metric] if metric else [], "metric_text": metric_text,
                        "tables": [{"name": "结果表", "rows": [[1]]}] if ident == "E-1" else []},
            "interpretation": {"conclusion": name + "的已有结论", "limitations": ["已有局限"],
                               "next": "后续核对"},
            "evidence": [{"source_id": source_id, "role": "result_evidence"}],
        }
        return normalize_experiment(raw, historical=evidence_at is None)

    experiments = [
        experiment("E-1", "P-1", "数值实验", "completed", "2026-01-03",
                   {"name": "AUC", "value": 0.8, "unit": "ratio", "aggregation": "mean"},
                   run_url="https://mlflow.example/run/1"),
        experiment("E-2", "P-1", "文本实验", "needs_review", "2026-01-02",
                   metric_text="约 0.7（原文）", run_url="file:///not-a-web-link", source_id="S-remote"),
        experiment("E-3", "P-2", "失败实验", "failed", "2026-01-01",
                   {"name": "loss", "value": 1.2, "unit": "none", "aggregation": "last"},
                   source_id="S-remote"),
        experiment("E-4", "P-1", "历史无日期", "historical_result", None, source_id="S-remote"),
    ]
    sources = [
        {"schema_version": "1.0", "id": "S-local", "kind": "document", "title": "本地原件",
         "path": "/remote/original.md", "sha256": original_sha, "project_ids": ["P-1"],
         "local_path": "../original.md", "availability": "local_original", "missing_fields": []},
        {"schema_version": "1.0", "id": "S-remote", "kind": "document", "title": "远程来源",
         "path": "/remote/private.md", "sha256": "0" * 64, "project_ids": ["P-1", "P-2"],
         "local_path": "../original.md", "availability": "remote_only_unavailable", "missing_fields": []},
        {"schema_version": "1.0", "id": "FIG-1", "kind": "figure", "title": "原图",
         "path": "/remote/figure.png", "sha256": figure_sha, "project_ids": ["P-1"],
         "local_path": "../figure.png", "availability": "local_original", "missing_fields": []},
    ]
    for project in projects:
        write_json(registry / "projects" / (project["id"] + ".json"), project)
    for item in experiments:
        write_json(registry / "experiments" / (item["id"] + ".json"), item)
    for source in sources:
        write_json(registry / "sources" / (source["id"] + ".json"), source)
    write_json(registry / "migration-map.json", {
        "projects": {row["id"]: "projects/" + row["id"] + ".json" for row in projects},
        "experiments": {row["id"]: "experiments/" + row["id"] + ".json" for row in experiments},
        "sources": {row["id"]: "sources/" + row["id"] + ".json" for row in sources},
    })
    write_json(registry / "gaps.json", {
        "projects": [{"project_id": "P-1", "editorial_gaps": ["已有缺口"]}],
        "experiments": [{"experiment_id": row["id"], "project_id": row["project_id"],
                         "missing_fields": row["missing_fields"]} for row in experiments],
    })
    write_json(registry / "conflicts.json", {"conflicts": [{"title": "既有冲突", "project_ids": ["P-1"]}]})
    write_json(registry / "incomparable.json", {"ranking_allowed": False, "pairs": [
        {"project_id": "P-1", "experiment_ids": ["E-1", "E-2"], "rankable": False,
         "reasons": ["protocol_mismatch"]},
    ]})
    write_json(registry / "completeness.json", {
        "experiments": [{"experiment_id": row["id"], "project_id": row["project_id"],
                         "recorded_fields": 10, "missing_fields": len(row["missing_fields"]),
                         "total_fields": 10 + len(row["missing_fields"]), "completeness": 0.5}
                        for row in experiments],
        "sources": {"total": 3, "local_originals": 2, "remote_only_unavailable": 1},
    })
    write_json(registry / "index.json", {
        "schema_version": "1.0", "title": "测试 ELN", "directions": [{"id": "D-1", "name": "方向一"},
                                                                       {"id": "D-2", "name": "方向二"}],
        "projects": [{"id": row["id"], "name": row["name"], "path": "projects/" + row["id"] + ".json",
                      "experiment_ids": row["experiment_ids"]} for row in projects],
        "sources": [{"id": row["id"], "path": "sources/" + row["id"] + ".json",
                     "availability": row["availability"]} for row in sources],
        "files": {"migration_map": "migration-map.json", "gaps": "gaps.json",
                  "conflicts": "conflicts.json", "incomparable": "incomparable.json",
                  "completeness": "completeness.json"},
    })
    return registry, original_sha, figure_sha


@pytest.fixture
def eln_env(env, tmp_path):
    cfg, app, config_path = env
    registry, original_sha, figure_sha = make_registry(tmp_path)
    cfg["notebooks"] = {"eln_registry": str(registry)}
    return cfg, app, registry, original_sha, figure_sha


def snapshot(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


def test_overview_filters_recent_review_failed_and_read_only(eln_env):
    cfg, app, registry, _, _ = eln_env
    before = snapshot(registry)
    client = app.test_client()
    payload = client.get("/api/eln").json
    assert payload["counts"]["experiments"] == 4
    assert payload["recent"][0]["id"] == "E-1"
    assert payload["recent"][-1]["id"] == "E-4"
    assert [row["id"] for row in payload["review"]] == ["E-2"]
    assert [row["id"] for row in payload["failed"]] == ["E-3"]
    assert payload["projects"][0]["conclusion"] == "项目已有结论"
    assert payload["filters"]["time_field"] == "basic.times.evidence_at"
    assert "不是实验执行时间" in payload["filters"]["time_semantics"]

    assert client.get("/api/eln/overview?direction=D-2").json["counts"]["experiments"] == 1
    assert client.get("/api/eln/overview?project=P-1").json["counts"]["experiments"] == 3
    assert client.get("/api/eln/overview?owner=乙同学").json["counts"]["experiments"] == 1
    assert client.get("/api/eln/overview?status=needs_review").json["experiments"][0]["id"] == "E-2"
    ranged = client.get("/api/eln/overview?from=2026-01-02&to=2026-01-03").json
    assert {row["id"] for row in ranged["experiments"]} == {"E-1", "E-2"}
    assert client.get("/api/eln/overview?from=bad").status_code == 400
    assert client.get("/api/eln/overview?unknown=x").status_code == 400
    assert snapshot(registry) == before


def test_details_deep_links_mlflow_and_evidence_security(eln_env):
    _, app, _, _, _ = eln_env
    client = app.test_client()
    project = client.get("/api/eln/projects/P-1").json
    assert len(project["experiments"]) == 3
    assert project["project"]["latest_result"]["id"] == "E-1"
    assert project["project"]["figures"][0]["source_id"] == "FIG-1"
    assert project["project"]["tables"][0]["experiment_id"] == "E-1"
    assert project["project"]["next"] == "既有下一步"
    experiment = client.get("/api/eln/experiments/E-1").json["experiment"]
    assert experiment["eln_path"] == "#notebooks?experiment=E-1"
    assert experiment["mlflow_url"] == "https://mlflow.example/run/1"
    assert {row["id"] for row in experiment["related_experiments"]} == {"E-2", "E-4"}
    assert client.get("/api/eln/experiments/E-2").json["experiment"]["mlflow_url"] is None
    assert client.get("/api/eln/projects/missing").status_code == 404

    source = client.get("/api/eln/sources/S-local").json
    assert source["source"]["title"] == "本地原件"
    response = client.get(source["evidence_url"] + "?path=../../secret")
    assert response.status_code == 200 and response.data == b"original evidence\n"
    remote = client.get("/api/eln/sources/S-remote").json
    assert remote["evidence_url"] is None
    assert client.get("/api/eln/evidence/S-remote").status_code == 404
    assert client.get("/api/eln/evidence/missing").status_code == 404


def test_compact_overview_keeps_display_data_and_complete_download(eln_env):
    _, app, registry, _, _ = eln_env
    # A single large physical evidence record used to exhaust the gateway's 2 MB cap.
    project = registry / "projects" / "P-1.json"
    stored = json.loads(project.read_text())
    stored["physical"].append({"notes": "x" * 2_000_001})
    write_json(project, stored)
    client = app.test_client()
    full = client.get("/api/eln/overview?project=P-1")
    response = client.get("/api/eln?project=P-1&view=compact")
    view = response.json
    assert len(response.data) < 2_000_000 < len(full.data)
    assert full.json == client.get("/api/eln/export.json?project=P-1").json
    assert view["experiments"] == full.json["experiments"]
    assert view["counts"] == full.json["counts"] and view["filters"] == full.json["filters"]
    assert view["review"] == [row["id"] for row in full.json["review"]]
    assert view["projects"][0]["id"] == "P-1" and "physical" not in view["projects"][0]
    assert client.get("/api/eln?view=typo").status_code == 400
    assert client.get("/api/eln?view=compact&unknown=1").status_code == 400
    assert client.get("/api/eln/export.json?view=compact").status_code == 400


def test_json_csv_exports_keep_text_metrics_and_filters(eln_env):
    _, app, _, _, _ = eln_env
    client = app.test_client()
    exported = client.get("/api/eln/export.json?project=P-2").json
    assert [row["id"] for row in exported["experiments"]] == ["E-3"]
    response = client.get("/api/eln/export.csv?from=2026-01-01&to=2026-01-03")
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.data.decode("utf-8"))))
    assert len(rows) == 3
    numeric = next(row for row in rows if row["experiment_id"] == "E-1")
    assert numeric["metric"] == "AUC" and numeric["value"] == "0.8"
    assert numeric["protocol"] == "协议-P-1" and numeric["version"] == "v1"
    assert numeric["project"] == "P-1" and numeric["experiment"] == "E-1"
    text = next(row for row in rows if row["experiment_id"] == "E-2")
    assert text["metric"] == "metric_text" and text["value"] == ""
    assert text["metric_text"] == "约 0.7（原文）"
    assert "source_ids" in rows[0] and "eln" in rows[0]


def test_notebook_legacy_structured_record_and_association_boundaries(eln_env, monkeypatch):
    cfg, app, registry, _, _ = eln_env
    projects = [{"id": "P-1", "name": "项目一", "members": [{"id": "alice", "name": "甲同学"}]},
                {"id": "P-2", "name": "项目二", "members": [{"id": "alice", "name": "甲同学"}]}]
    monkeypatch.setattr(notebooks, "project_memberships", lambda _: projects)
    monkeypatch.setattr(notebooks, "observation_detail",
                        lambda _cfg, project, member, ident: {"id": ident} if (project, member, ident) == ("P-1", "alice", "OBS-1") else None)
    client = app.test_client()
    base = "/api/notebooks/P-1/alice/entries"
    legacy = {"request_id": "a" * 32, "title": "旧四栏", "method": "旧格式"}
    assert client.post(base, json=legacy, headers=HEADERS).status_code == 201

    raw_record = {"id": "E-1", "project_id": "P-1", "basic": {"name": "数值实验"},
                  "datasets": [], "design": {}, "execution": {}, "results": {}, "interpretation": {}}
    linked = {"request_id": "b" * 32, "title": "关联记录", "result": "保留原观察",
              "experiment_id": "E-1", "observation_id": "OBS-1", "record": raw_record}
    first = client.post(base, json=linked, headers=HEADERS)
    assert first.status_code == 201
    assert first.json["entry"]["record"]["schema_version"] == "1.0"
    assert client.post(base, json=linked, headers=HEADERS).status_code == 200
    assert client.post(base, json={**linked, "request_id": "c" * 32, "experiment_id": "E-3"}, headers=HEADERS).status_code == 404
    assert client.post(base, json={**linked, "request_id": "d" * 32, "observation_id": "OBS-X"}, headers=HEADERS).status_code == 404
    assert client.post(base, json={**linked, "request_id": "e" * 32,
                                   "record": {**raw_record, "unexpected": True}}, headers=HEADERS).status_code == 400
    assert client.post(base, json={**linked, "request_id": "f" * 32,
                                   "record": {**raw_record, "project_id": "P-2"}}, headers=HEADERS).status_code == 400
    entries = client.get("/api/notebooks/P-1/alice").json["entries"]
    assert len(entries) == 2
    assert entries[-1]["title"] == "旧四栏" and "experiment_id" not in entries[-1]
    assert registry_root(cfg) == registry


def test_compare_uses_numeric_values_and_requires_matching_protocol(eln_env):
    _, app, registry, _, _ = eln_env
    client = app.test_client()
    query = {"left": "E-1", "right": "E-2", "metric": "AUC"}
    def compare():
        return client.get("/api/eln/compare", query_string=query).json

    assert compare()["delta"] is None
    file = registry / "experiments/E-2.json"
    candidate = json.loads(file.read_text())
    candidate["results"]["metrics"] = [{"name": "AUC", "value": 0.7, "unit": "ratio", "aggregation": "mean"}]
    write_json(file, candidate)
    assert compare()["delta"] == pytest.approx(-0.1)
    candidate["datasets"][0]["split"] = "按受试者划分"
    write_json(file, candidate)
    assert compare()["reasons"] == ["dataset_split_mismatch"] and compare()["delta"] is None
    assert client.get("/api/eln/compare?left=E-1&right=E-1").status_code == 400
    assert client.get("/api/eln/compare?left=E-1&right=E-missing").status_code == 404


def test_published_snapshot_shared_fill_and_independent_responses(eln_env, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from research_weekly import eln_api

    cfg, app, registry, _, _ = eln_env
    root = registry.parent / "eln"
    revision = "a" * 64
    edition = root / "editions" / (revision[:12] + "-first")
    edition.parent.mkdir(parents=True)
    registry.rename(edition)
    (registry.parent / "original.md").rename(edition.parent / "original.md")
    (edition / ".managed").write_text(revision)
    active = root / "registry"
    active.symlink_to(edition)
    cfg["notebooks"]["eln_registry"] = str(active)
    reads = []
    original = eln_api._read_registry

    def counted(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(eln_api, "_read_registry", counted)
    start = Barrier(6)

    def parallel_read(_):
        start.wait(timeout=5)
        return eln_api.load_registry(active)

    with ThreadPoolExecutor(max_workers=6) as pool:
        views = list(pool.map(parallel_read, range(6)))
    assert reads == [edition]
    views[0]["experiments"][0]["basic"]["name"] = "调用方修改的名称"
    assert views[1]["experiments"][0]["basic"]["name"] != "调用方修改的名称"
    client = app.test_client()
    full = client.get("/api/eln/export.json").data
    assert client.get("/api/eln?view=compact&project=P-1").json["counts"]["projects"] == 1
    assert client.get("/api/eln/experiments/E-1").status_code == 200
    assert client.get("/api/eln/sources/S-local").json["source"]["availability"] == "local_original"
    assert client.get("/api/eln/evidence/S-local").data == b"original evidence\n"
    assert client.get("/api/eln/sources/S-remote").json["evidence_url"] is None
    assert client.get("/api/eln/export.json").data == full
    assert reads == [edition]


def test_hand_maintained_registry_sees_edits_without_touching_index(eln_env):
    from research_weekly.eln_api import load_registry

    _, _, registry, _, _ = eln_env
    (registry / ".managed").write_text("a" * 64)  # A marker outside the publisher's layout is insufficient.
    path = registry / "experiments/E-1.json"
    data = json.loads(path.read_text())
    load_registry(registry)
    data["basic"]["name"] = "刚刚更正的名称"
    write_json(path, data)
    assert load_registry(registry)["experiments"][0]["basic"]["name"] == "刚刚更正的名称"
