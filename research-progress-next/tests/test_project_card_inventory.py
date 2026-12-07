import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from research_weekly import project_card_inventory as inventory
from research_weekly import team_inventory
from research_weekly import project_card_workbook as card_workbook


@pytest.fixture
def project(tmp_path, monkeypatch):
    state = tmp_path.resolve()
    cfg = {"roots": {"state": str(state)}}
    info = dict(id="P", name="项目甲", stage="1-探索与提交", version="v4", members=["成员甲"],
                section="实验", purpose="验证模型迁移", result="=1+1", limit="样本范围有限", next="复核")
    framework = {"state": "ready", "observed_at": "2026-11-30", "levels": [{"label": "产品", "projects": [info]}]}
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: framework)
    path = state / "team-inventory" / team_inventory.FILENAME
    path.parent.mkdir()
    return cfg, path, framework


def rows(path, name):
    workbook = load_workbook(path, read_only=True)
    try:
        sheet = iter(workbook[name].values)
        next(sheet)
        next(sheet)
        header = next(sheet)
        return [dict(zip(header, values)) for values in sheet]
    finally:
        workbook.close()


def add_experiment(cfg, identifier="e001"):
    root = Path(cfg["roots"]["state"]) / "eln" / "registry"
    root.mkdir(parents=True)
    record = dict(id=identifier, project_id="P",
        basic=dict(name="迁移一致性验证", experiment={}, status="historical_result", times={"evidence_at": "2026-10-10"}),
        design=dict(comparison=dict(protocol="同一批输入核对"), model="原网络"),
        results=dict(metrics=[], metric_text="最大绝对误差 0"), interpretation=dict(conclusion="同批结果一致"),
        datasets=[dict(name="测试批次", split="测试集")], evidence=[dict(source_id="r4")])
    (root / "exp.json").write_text(json.dumps(record))
    (root / "index.json").write_text(json.dumps({"experiments": [{"id": identifier, "path": "exp.json"}]}))
    return root


def test_owned_sheets_preserve_original_parts_manual_formula_and_staging(project, monkeypatch):
    cfg, target, _ = project
    book = load_workbook(BytesIO(inventory._empty_seed()))
    sheet = book.create_sheet("团队补充")
    sheet["C4"] = "=SUM(3,9)"
    cols = list(team_inventory.CANDIDATE_FIELDS)
    candidate = {"id": "H-03", "project_id": "P", "result": "登记结果", "progress": "旧进展"}
    book["项目总表"].append([candidate.get(c) for c in cols])
    book["关键成果和文件"].append(["模型", "仅供推理", "47", "/shared/model.bin", "已核验", "2026-11-20"])
    book.save(target)
    book.close()
    (target.parent / "material-links.json").write_text(json.dumps({"version": 1, "links": [
        {"name": "模型", "host": "47", "path": "/shared/model.bin", "project_id": "P"}]}))
    with ZipFile(target, "a") as zipped:
        zipped.writestr("xl/customOpaque.bin", b"Preserve me")
    original = target.read_bytes()
    def evidence(_cfg, ids, aliases, previous):
        assert ids == {"P"}
        assert aliases == {"H-03": "P"}
        return {"P": {"items": [{"text": "本批基准结果为 0。", "host": "47", "date": "2026-12-01"}]}}
    monkeypatch.setattr(inventory, "project_evidence", evidence)
    staged = target.with_name("review.xlsx")
    result = inventory.refresh_inventory(cfg, output=staged)
    assert result["projects"] == 1
    assert target.read_bytes() == original
    with ZipFile(BytesIO(original)) as old, ZipFile(staged) as new:
        for path in set(old.namelist()) - {"[Content_Types].xml", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"}:
            assert new.read(path) == old.read(path)
    card = rows(staged, "项目卡片")[0]
    assert card["progress"] == "=1+1"
    assert json.loads(card["results"]) == ["登记结果", "扫描摘录（节点 47，2026-12-01） · 本批基准结果为 0。"]
    book = load_workbook(staged)
    assert book["团队补充"]["C4"].data_type == "f"
    assert book["项目卡片"]["K4"].data_type == "s"
    assert book["卡片图像"].sheet_state == "hidden"
    book.close()
    assert inventory.refresh_inventory(cfg)["workbook_revision"] == result["workbook_revision"]
    assert inventory.refresh_inventory(cfg)["changed"] is False
    assert target.read_bytes() == staged.read_bytes()


def test_bootstrap_missing_input_or_reserved_name_keeps_team_workbook(project):
    cfg, path, framework = project
    staged = path.parent / "staged.xlsx"
    inventory.refresh_inventory(cfg, output=staged)
    assert staged.is_file() and not path.exists()
    assert inventory._empty_seed() == inventory._empty_seed()
    framework["state"] = "unavailable"
    before = staged.read_bytes()
    with pytest.raises(ValueError, match="飞书"):
        inventory.refresh_inventory(cfg, output=staged)
    assert staged.read_bytes() == before
    framework["state"] = "ready"
    book = load_workbook(BytesIO(inventory._empty_seed()))
    book.create_sheet("卡片实验")["A1"] = "手工笔记"
    book.save(path)
    book.close()
    before = path.read_bytes()
    with pytest.raises(ValueError, match="同名"):
        inventory.refresh_inventory(cfg)
    assert path.read_bytes() == before


def test_eln_metrics_repeated_runs_and_unavailable_sources(project, monkeypatch):
    cfg, path, _ = project
    registry = add_experiment(cfg)
    exp = dict(project_id="P", experiment_id="e001", name="run-2", type="unknown", status="完成",
               source="obs-run-2", run_refs=["run-2"], method="观测模型")
    monkeypatch.setattr(inventory, "collect_observations",
                        lambda *a: ([exp], [], [], {"P": "节点 47，1 个登记目录（已盘点）"}))
    # The raw collector is mocked here; mark its virtual input present for the refresh source check.
    monkeypatch.setattr(inventory, "_database", lambda c: registry / "exp.json")
    summary = inventory.refresh_inventory(cfg)
    assert summary["experiments"] == summary["metrics"] == 1
    run = rows(path, "卡片实验")[0]
    assert run["source_kind"] == "eln+observation" and run["type"] == "exploration"
    assert run.get("date") is None and json.loads(run["run_refs"]) == ["run-2"]
    assert run["result"] == "最大绝对误差 0 · 同批结果一致"
    metric = rows(path, "卡片指标")[0]
    assert metric["value"] == 0 and "测试批次" in metric["scope"]
    before = path.read_bytes()
    monkeypatch.setattr(inventory, "collect_observations", lambda *a: ([], [], [], {"P": "部分可读"}))
    with pytest.raises(ValueError, match="采集不完整"):
        inventory.refresh_inventory(cfg)
    (registry / "index.json").unlink()
    with pytest.raises(ValueError, match="记录本"):
        inventory.refresh_inventory(cfg)
    assert before == path.read_bytes()


def test_explicit_unavailable_catalogue_or_node_source_keeps_publication(project):
    cfg, path, _ = project
    inventory.refresh_inventory(cfg)
    before = sha256(path.read_bytes()).hexdigest()
    cfg["results_agent"] = {"output": str(path.parents[1] / "missing-catalogue")}
    with pytest.raises(ValueError, match="成果"):
        inventory.refresh_inventory(cfg)
    del cfg["results_agent"]
    cfg["notebooks"] = {"capture_state": str(path.parents[1] / "missing-node")}
    with pytest.raises(ValueError, match="节点"):
        inventory.refresh_inventory(cfg)
    assert sha256(path.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("text", ["AUC 0.767 [0.627, 0.886]", "MAE 7.806/100", "AUC 0.72 / 0.66",
                                  "阈值 0.65：Macro-F1 0.796432；覆盖 84.92%"])
def test_keep_ambiguous_historical_metrics_as_labeled_original_text(text):
    assert inventory._literal_metrics(text) == []


def test_conflicting_candidates_cannot_claim_formal_projects():
    projects = {key: {} for key in ("P", "Q")}
    records = [dict(id="H", project_id="P"), dict(id="H", project_id="Q"), dict(id="Q", project_id="P"),
               dict(id="X", project_id="P"), dict(id="Y", project_id="retired")]
    assert inventory._aliases(records, {"records": [{"id": "X", "project_id": "P"}]}, projects) == {"X": "P"}


def test_scan_coverage_never_reimports_old_excerpts_from_a_rejected_root(project):
    cfg, workbook, _ = project
    file = workbook.parent / "node.gz"
    cfg["results_agent"] = {"snapshots": [str(file)]}
    old = "在相同的开发集上，迁移前后的两组验证结果一致。"
    new = "在第二批留出数据上，新版本的验证误差低于基线。"
    def scan(date, a, b):
        def root(name, state, text):
            return {"root": "/registered/" + name, "project_id": "P", "status": state, "sources": [
                {"path": "/registered/" + name + "/README.md", "status": "verified",
                 "sha256": "f"*64, "text": "1: " + text + "\n2: 请使用 python train.py --result 来验证结果。"
                          "\n3: 数据集结果请见目录【/data/users/foo】的最新验证。"}]}
        raw = {"host": "47", "ended_at": date + "T12:00:00Z", "roots": [root("a", a, old), root("b", b, new)]}
        file.write_bytes(gzip.compress(json.dumps(raw).encode()))
    scan("2026-12-01", "scanned", "rejected")
    inventory.refresh_inventory(cfg)
    def output():
        row = rows(workbook, "项目卡片")[0]
        return row["coverage"], json.loads(row["results"])
    coverage, results = output()
    assert "未读 1 个" in coverage and "节点 47" in coverage
    assert results == ["扫描摘录（节点 47，2026-12-01） · " + old]
    scan("2026-12-02", "rejected", "scanned")
    inventory.refresh_inventory(cfg)
    assert output()[1] == ["扫描摘录（节点 47，2026-12-02） · " + new]
    assert not inventory.refresh_inventory(cfg)["changed"]
    scan("2026-12-03", "rejected", "rejected")
    inventory.refresh_inventory(cfg)
    coverage, results = output()
    assert "未读 2 个" in coverage and results == []
    before = workbook.read_bytes()
    file.write_bytes(b"invalid snapshot")
    with pytest.raises(gzip.BadGzipFile):
        inventory.refresh_inventory(cfg)
    file.unlink()
    with pytest.raises(FileNotFoundError):
        inventory.refresh_inventory(cfg)
    assert workbook.read_bytes() == before


def test_strict_project_cards_preserve_manual_workbook_but_do_not_promote_untraced_legacy_text(project):
    cfg, target, framework = project
    cfg['results_agent']={'required_visibility_filter_version':3}
    framework['levels'][0]['projects'][0]['result']=''
    book=load_workbook(BytesIO(inventory._empty_seed()))
    columns=list(team_inventory.CANDIDATE_FIELDS)
    old={'id':'H-03','project_id':'P','result':'未复核的旧结论','progress':'未复核的旧进展'}
    book['项目总表'].append([old.get(k) for k in columns]);book.save(target);book.close()
    original=target.read_bytes()
    output=target.parent/'generated.xlsx'
    inventory.refresh_inventory(cfg,output=output)
    card=rows(output,'项目卡片')[0]
    assert target.read_bytes()==original
    assert '未复核' not in str((card['progress'],card['results']))


def test_all_catalogue_results_keep_evidence_and_missing_sources(project):
    from research_weekly.project_cards import build_cards
    cfg, target, _ = project
    state = Path(cfg["roots"]["state"])
    revision = "a" * 64
    root = state / "research-results"
    (root / revision).mkdir(parents=True)
    (root / "current").write_text(revision)
    catalogue = {"revision": revision, "as_of": "2026-12-02", "sources": [
        {"id": "S1", "title": "测试记录", "locator": "第2行", "quoted_text": "同批输入最大误差为0。"}],
        "projects": [{"id": "P", "results": [
            {"id": "R1", "claim": "同批输入结果一致。", "metric": "最大误差 0", "dataset": "批次A", "source_ids": ["S1"]},
            {"id": "R2", "claim": "另一批数据的说法待核实。", "source_ids": ["absent"]}]}]}
    (root / revision / "catalogue.json").write_text(json.dumps(catalogue))
    inventory.refresh_inventory(cfg)
    card = build_cards(target)["projects"][0]
    linked, missing = card["result_evidence"]
    assert linked["id"] == "R1" and linked["trace_status"] == "linked"
    assert linked["evidence"][0]["locator"] == "第2行"
    assert missing["trace_status"] == "needs_review" and not missing["evidence"]
    assert any("同批输入结果一致" in v for v in card["results"])
    assert all("另一批" not in v for v in card["results"])


def test_old_owned_workbook_migrates_new_result_sheet_without_overwriting_manual_parts(monkeypatch):
    book = load_workbook(BytesIO(inventory._empty_seed()))
    book.create_sheet("团队手工补充")["C4"] = "=SUM(3,9)"
    initial = BytesIO()
    book.save(initial)
    book.close()
    records = {name: [] for name in card_workbook.SHEETS}
    records["项目卡片"] = [{"project_id": "P", "name": "旧项目", "overview": "已有介绍"}]
    records["卡片图表"] = [{"project_id": "P", "figure_id": "F", "kind": "table", "title": "已有图表"}]
    legacy_sheets = {name: columns for name, columns in card_workbook.SHEETS.items() if name != "卡片结果"}
    # Recreate the actual previous release: chart/image sheets own rmpCard4/5.
    with monkeypatch.context() as legacy:
        legacy.setattr(card_workbook, "SHEETS", legacy_sheets)
        original = card_workbook.update_parts(initial.getvalue(), records)
    records["卡片结果"] = [{"project_id": "P", "result_id": "R", "text": "原始结果", "source_ids": ["S"]}]
    migrated = card_workbook.update_parts(original, records)
    with ZipFile(BytesIO(original)) as old, ZipFile(BytesIO(migrated)) as new:
        manifests = {"[Content_Types].xml", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"}
        for part in set(old.namelist()) - manifests:
            assert new.read(part) == old.read(part)
        assert new.read("xl/worksheets/rmpCard4.xml") == old.read("xl/worksheets/rmpCard4.xml")
        assert new.read("xl/worksheets/rmpCard5.xml") == old.read("xl/worksheets/rmpCard5.xml")
        assert "xl/worksheets/rmpCard6.xml" in new.namelist()
        assert len(new.namelist()) == len(set(new.namelist()))
    book = load_workbook(BytesIO(migrated))
    assert book["团队手工补充"]["C4"].value == "=SUM(3,9)"
    assert book["团队手工补充"]["C4"].data_type == "f"
    assert book["卡片结果"]["C4"].value == "原始结果"
    assert book["卡片图表"]["E4"].value == "已有图表"
    assert book["卡片图像"].sheet_state == "hidden"
    assert book.sheetnames.count("卡片结果") == 1
    book.close()
    assert card_workbook.update_parts(migrated, records) == migrated
    records["卡片结果"][0]["text"] = "更新结果"
    revised = card_workbook.update_parts(migrated, records)
    assert card_workbook.update_parts(revised, records) == revised
    with ZipFile(BytesIO(migrated)) as old, ZipFile(BytesIO(revised)) as new:
        assert old.namelist() == new.namelist()
        assert new.read("xl/workbook.xml") == old.read("xl/workbook.xml")
        assert new.read("xl/_rels/workbook.xml.rels") == old.read("xl/_rels/workbook.xml.rels")


def test_new_owned_parts_skip_reserved_part_ids_and_current_batch():
    # Reserve a package part, an independent relationship ID, and a dangling part reference.
    seed = inventory._empty_seed()
    prepared = BytesIO()
    relname = "xl/_rels/workbook.xml.rels"
    with ZipFile(BytesIO(seed)) as old, ZipFile(prepared, "w") as new:
        for item in old.infolist():
            data = old.read(item)
            if item.filename == relname:
                additions = (f'<Relationship xmlns="{card_workbook.PACKAGE}" Id="rIdRmpCard2" '
                    'Type="urn:opaque" Target="custom.bin"/>'
                    f'<Relationship xmlns="{card_workbook.PACKAGE}" Id="rIdOther" '
                    'Type="urn:opaque" Target="/xl/worksheets/rmpCard3.xml"/>')
                data = card_workbook._append(data, b"Relationships", additions.encode())
            new.writestr(item, data)
        new.writestr("xl/worksheets/rmpCard1.xml", b"opaque original content")
        new.writestr("xl/custom.bin", b"manual attachment")
    records = {name: [] for name in card_workbook.SHEETS}
    updated = card_workbook.update_parts(prepared.getvalue(), records)
    with ZipFile(BytesIO(updated)) as new:
        assert new.read("xl/worksheets/rmpCard1.xml") == b"opaque original content"
        assert new.read("xl/custom.bin") == b"manual attachment"
        rels = ET.fromstring(new.read(relname))
        ids = [row.attrib['Id'] for row in rels]
        assert len(ids) == len(set(ids))
        for number in range(4, 10):
            assert f"rIdRmpCard{number}" in ids
            assert f"xl/worksheets/rmpCard{number}.xml" in new.namelist()
        assert "xl/worksheets/rmpCard3.xml" not in new.namelist()
    assert card_workbook.update_parts(updated, records) == updated
