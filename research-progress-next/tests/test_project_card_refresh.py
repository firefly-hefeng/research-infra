import gzip
import json

import pytest

from research_weekly import project_card_edition as publication
from research_weekly import project_card_inventory as inventory
from research_weekly import project_inventory_evidence as evidence
from research_weekly import experiment_collector as collector
from research_weekly import experiment_observations as index
from research_weekly.project_card_observations import collect_observations
from research_weekly.project_cards import build_cards
from research_weekly.team_inventory import FILENAME
from research_weekly.model_api import ModelOutputError, ModelUnavailable


def test_two_stages_commit_one_revision_and_recover(tmp_path, monkeypatch):
    row = dict(id="AD-TEST", name="模型迁移", section="工程", stage="核验", version="v1", members=[], purpose="验证迁移前后的模型输出是否一致。",
               result="完成一次对照实验。", limit="只比较公开录音。", next="复核另一版本。")
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test-model"}}
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-01", "levels": [{"label": "工程", "projects": [row]}]})
    path = tmp_path / "team-inventory" / FILENAME
    published = publication.refresh_cards(cfg)
    initial = path.read_bytes()
    assert build_cards(path)["projects"][0]["stage"] == row["stage"]
    assert publication.refresh_cards(cfg)["status"] == "unchanged"
    row["purpose"] = "核对第二批录音。"
    failures = []
    original_editions = {p.name: p.read_bytes() for p in (tmp_path / "project-card-editions").glob("*.json")}
    def invalid(*args, **kwargs):
        failures.append(True)
        return {"overview": [3], "results": []}
    monkeypatch.setattr(publication, "complete_json", invalid)
    with pytest.raises(ValueError, match="项目 AD-TEST.*共 3 次.*编号"):
        publication.refresh_cards(cfg, mode="api")
    assert len(failures) == 3
    assert path.read_bytes() == initial
    assert {p.name: p.read_bytes() for p in (tmp_path / "project-card-editions").glob("*.json")} == original_editions
    calls = []
    def valid(settings, messages, *, purpose):
        calls.append(purpose)
        return {"overview": [0], "results": []}
    monkeypatch.setattr(publication, "complete_json", valid)
    second = publication.refresh_cards(cfg, mode="api")
    assert published["revision"] != second["revision"]
    assert publication.apply_edition(cfg, build_cards(path))["editor"] == "api"
    assert publication.refresh_cards(cfg, mode="api")["status"] == "unchanged" and calls == ["project_cards"]
    assert publication.refresh_cards(cfg, mode="api", force=True)["status"] == "published" and len(calls) == 2


def test_snapshot_selection_grounded_in_registered_team_text(tmp_path, monkeypatch):
    note = "在同一留出集验证，前后两版的预测结果一致。"
    source = {"path": "/registered/README.md", "status": "verified", "sha256": "a"*64,
              "text": "1: " + note + "\n2: 结果存放在 /data/users/private/bench ，请核对。\n3: 使用 token.json 验证结果。"}
    raw = {"host": "47", "ended_at": "2026-12-01T08:00:00Z", "roots": [{"project_id": "H-10", "status": "scanned", "sources": [source, source]},
                     {"project_id": "unknown", "status": "scanned", "sources": [source]}]}
    file = tmp_path / "node.gz"
    file.write_bytes(gzip.compress(json.dumps(raw).encode()))
    cfg = {"roots": {"state": tmp_path}, "summary": {}, "results_agent": {"snapshots": [file]}}
    arguments = cfg, {"TEST"}, {"H-10": "TEST"}
    initial = evidence.project_evidence(*arguments)
    assert [item["text"] for item in initial["TEST"]["items"]] == [note] and set(initial) == {"TEST"}
    cfg["project_cards"] = {"mode": "api"}
    requests = []
    def select(settings, messages, *, purpose):
        requests.append(json.loads(messages[-1]["content"]))
        return {"items": [0]}
    monkeypatch.setattr(evidence, "complete_json", select)
    assert evidence.project_evidence(*arguments) == evidence.project_evidence(*arguments) == initial
    assert requests == [{"project_id": "TEST", "候选原文": [note], "可选编号": {"items": [0]}}]


def test_registered_run_identity_and_interrupted_state(tmp_path):
    root = tmp_path / "project"
    run = root / "run"
    run.mkdir(parents=True)
    (run / "run-manifest.json").write_text(json.dumps({"experiment_id": "E-12", "experiment_name": "模型微调",
        "experiment_type": "training", "run_id": "R-0", "protocol": "dev", "dataset_version": "v2"}))
    (run / "history.json").write_text(json.dumps([{"step": 0, "loss": 2}, {"step": 4, "loss": 0}]))
    (run / "status.json").write_text(json.dumps({"status": "cancelled"}))
    legacy = root / "orphan"
    legacy.mkdir()
    (legacy / "metrics.json").write_text('{"loss": 0.8}')
    manifest = tmp_path / "roots.json"
    manifest.write_text(json.dumps({"schema_version": 1, "roots": [
        {"node": "101", "path": str(root), "member_id": "m1", "project_id": "H-1"}]}))
    rules = collector.registry(manifest)
    file = tmp_path / "sync" / "101.json"
    collector.scan(rules, "101", tmp_path / "cache.db", file)
    cfg = {"roots": {"state": tmp_path / "state"}}
    index.import_snapshot(cfg, rules, file)
    assert collect_observations(cfg, {"TEST"}, {}, {}) == ([], [], [], {})
    exps, metrics, figs, coverage = collect_observations(cfg, {"TEST"}, {"H-1": "TEST"}, {})
    assert len(exps) == 1 and exps[0]["status"] == "中止" and exps[0]["run_refs"] == ["R-0"]
    assert metrics[0]["value"] == 0 and figs[0]["data"]["rows"] == [[0, 2], [4, 0]]
    assert "1 个输出目录缺少明确实验编号" in coverage["TEST"]
    for path in run.iterdir():
        path.unlink()
    collector.scan(rules, "101", tmp_path / "cache.db", file)
    index.import_snapshot(cfg, rules, file)
    archived, _, _, _ = collect_observations(cfg, {"TEST"}, {"H-1": "TEST"}, {})
    assert len(archived) == 1 and "上次观测" in archived[0]["limitations"]


def test_api_reads_only_its_stage_on_a_loopback_provider(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    calls = []
    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            payload = json.loads(request["messages"][-1]["content"])
            calls.append(payload)
            selection = {"items": [0]} if "候选原文" in payload else {"overview": [0], "results": [0]}
            response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(selection)}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        def log_message(self, *args):
            pass

    row = dict(id="TEST", name="迁移验证", section="工程", stage="验证", version="", members=[],
               purpose="比较迁移前后的预测。", result="", limit="", next="")
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-01", "levels": [{"label": "验证", "projects": [row]}]})
    file = tmp_path / "snapshot.gz"
    statement = "相同基准集上的两次验证，结果逐项一致。"
    file.write_bytes(gzip.compress(json.dumps({"host": "47", "ended_at": "2026-12-01", "roots": [{"project_id": "TEST", "status": "scanned",
        "sources": [{"path": "/registered/summary.md", "status": "verified", "sha256": "f"*64,
                     "text": "3: " + statement}]}]}).encode()))
    with HTTPServer(("127.0.0.1", 0), Provider) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            cfg = {"roots": {"state": tmp_path}, "summary": {"model": "local-test", "timeout_seconds": 2,
                   "api_base": f"http://127.0.0.1:{server.server_port}/v1"},
                   "results_agent": {"snapshots": [str(file)]}, "project_cards": {"mode": "api"}}
            first = publication.refresh_cards(cfg)
            assert first["status"] == "published"
            assert publication.refresh_cards(cfg)["status"] == "unchanged"
        finally:
            server.shutdown()
            thread.join()
    assert len(calls) == 2
    assert calls[0] == {"project_id": "TEST", "候选原文": [statement], "可选编号": {"items": [0]}}
    assert calls[1]["results"] == ["扫描摘录（节点 47，2026-12-01） · " + statement]
    assert "/registered" not in json.dumps(calls)


def test_plain_reading_checks_quotes_numbers_and_preserves_limits():
    facts = {"results:0": "在同批 7 条输入上结果一致，尚未验证新中心。", "next_step:0": "接下来验证新中心。"}
    item = {"text": "试过的 7 条输入结果都一样，新中心还需验证。",
            "evidence": [{"fact_id": "results:0", "quote": facts["results:0"]}]}
    assert publication._validate_reading({"result": item}, facts)["result"] == item
    for text in ("试过的 8 条输入结果一样，新中心还需验证。", "试过的 7 条输入结果一样。"):
        with pytest.raises(ValueError):
            publication._validate_reading({"result": {**item, "text": text}}, facts)
    with pytest.raises(ValueError, match="引文"):
        publication._validate_reading({"result": {**item, "evidence": [{"fact_id": "results:0", "quote": "效果全面提升。"}]}}, facts)
    with pytest.raises(ValueError, match="类型"):
        publication._validate_reading({"next_step": item}, facts)


def test_plain_reading_survives_publication_with_originals(tmp_path, monkeypatch):
    row = dict(id="P", name="迁移模型", section="工程", stage="验证", version="", members=[],
        purpose="比较搬到新机器后输出是否一致。", result="已经测试一批输入。", limit="", next="")
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-02", "levels": [{"label": "工程", "projects": [row]}]})
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test"}}
    def editor(settings, messages, **kwargs):
        facts = json.loads(messages[-1]["content"])["facts"]
        return {"overview": [0], "results": [], "reading": {"overview": {
            "text": "看看换了机器以后，模型给出的结果是否相同。",
            "evidence": [{"fact_id": "overview:0", "quote": facts["overview:0"]}]}}}
    monkeypatch.setattr(publication, "complete_json", editor)
    publication.refresh_cards(cfg, mode="api")
    payload = publication.apply_edition(cfg, build_cards(tmp_path / "team-inventory" / FILENAME))
    project = payload["projects"][0]
    assert project["overview"] == row["purpose"]
    assert project["reading"]["overview"]["evidence"][0]["quote"] == row["purpose"]


def test_source_selection_retries_format_and_index_then_caches(tmp_path, monkeypatch):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    calls = []
    note = "在同批七条输入中，搬迁前后的结果一致。"
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]["content"]))
        if len(calls) == 1:
            raise ModelOutputError("模型未返回完整 JSON，本轮未发布，请稍后重试")
        if len(calls) == 2:
            return {"items": [4], "private-canary": "must-not-be-repeated"}
        return {"items": [0]}
    monkeypatch.setattr(evidence, "complete_json", complete)
    assert evidence._selection(cfg, "P", [note]) == [note]
    assert evidence._selection(cfg, "P", [note]) == [note]
    assert len(calls) == 3
    assert calls[1]["可选编号"] == {"items": [0]}
    assert "完整 JSON" in calls[1]["校验错误"]
    assert "items" in calls[2]["校验错误"]
    assert "private-canary" not in json.dumps(calls)
    assert "must-not-be-repeated" not in json.dumps(calls)


def test_card_retries_bad_indices_and_ungrounded_reading_then_publishes(tmp_path, monkeypatch):
    row = dict(id="P", name="迁移模型", section="工程", stage="验证", version="", members=[],
               purpose="核对搬到新机器后的输出是否相同。", result="", limit="", next="")
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-02", "levels": [{"label": "工程", "projects": [row]}]})
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]["content"]))
        if len(calls) == 1:
            # Empty result candidates must never accept index zero.
            return {"overview": [0], "results": [0]}
        if len(calls) == 2:
            return {"overview": [0], "results": [], "reading": {"overview": {
                "text": "换机器后的结果完全一样。", "evidence": [{"fact_id": "overview:0", "quote": "伪造事实不能被接受"}]}}}
        return {"overview": [0], "results": [], "reading": {"overview": {
            "text": "看看换了机器，得到的结果是否一样。",
            "evidence": [{"fact_id": "overview:0", "quote": row["purpose"]}]}}}
    monkeypatch.setattr(publication, "complete_json", complete)
    assert publication.refresh_cards(cfg, mode="api")["status"] == "published"
    assert len(calls) == 3
    assert calls[1]["可选编号"] == {"overview": [0], "results": []}
    assert "results" in calls[1]["校验错误"]
    assert "引文" in calls[2]["校验错误"]
    assert calls[2]["可用事实编号"] == ["overview:0"]
    payload = publication.apply_edition(cfg, build_cards(tmp_path / "team-inventory" / FILENAME))
    assert payload["projects"][0]["reading"]["overview"]["text"] == "看看换了机器，得到的结果是否一样。"


def test_source_selection_exhausted_keeps_previous_cache(tmp_path, monkeypatch):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    monkeypatch.setattr(evidence, "complete_json", lambda *a, **k: {"items": [0]})
    evidence._selection(cfg, "P", ["旧的结果说明。"])
    cache = next((tmp_path / "project-card-source-choices").glob("*.json"))
    initial = cache.read_bytes()
    calls = []
    def invalid(*args, **kwargs):
        calls.append(True)
        return {"items": [999]}
    monkeypatch.setattr(evidence, "complete_json", invalid)
    with pytest.raises(ValueError, match="项目 P.*共 3 次.*编号"):
        evidence._selection(cfg, "P", ["新的结果说明。"])
    assert len(calls) == 3 and cache.read_bytes() == initial


@pytest.mark.parametrize('stage', ['source', 'card'])
@pytest.mark.parametrize('error', [ModelUnavailable('未配置凭据'), ValueError('模型调用或 JSON 解析失败（TimeoutError）')])
def test_card_stages_never_retry_credentials_or_transport(tmp_path, monkeypatch, stage, error):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    calls = []
    def unavailable(*args, **kwargs):
        calls.append(True)
        raise error
    target = evidence if stage == 'source' else publication
    monkeypatch.setattr(target, 'complete_json', unavailable)
    with pytest.raises(type(error), match=str(error)):
        if stage == 'source':
            evidence._selection(cfg, 'P', ['原始结果记录。'])
        else:
            publication._choose(cfg, [{'id': 'P', 'name': '项目', 'stage': '核对',
                                      'overview': '原始项目介绍。', 'results': [], 'experiments': []}])
    assert len(calls) == 1
