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


@pytest.mark.parametrize("reference_format", ["evidence", "fact_ids"])
def test_plain_reading_survives_publication_with_originals(tmp_path, monkeypatch, reference_format):
    row = dict(id="P", name="迁移模型", section="工程", stage="验证", version="", members=[],
        purpose="比较搬到新机器后输出是否一致。", result="已经测试一批输入。", limit="", next="")
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-02", "levels": [{"label": "工程", "projects": [row]}]})
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test"}}
    def editor(settings, messages, **kwargs):
        facts = json.loads(messages[-1]["content"])["facts"]
        reply = {"overview": [0], "results": [], "reading": {"overview": {
            "text": "看看换了机器以后，模型给出的结果是否相同。",
            "evidence": [{"fact_id": "overview:0", "quote": facts["overview:0"]}]}, "progress": {
            "text": "已经用一批输入做了测试。",
            "evidence": [{"fact_id": "progress:0", "quote": facts["progress:0"]}]}}}
        if reference_format == "fact_ids":
            for item in reply["reading"].values():
                item["fact_ids"] = [entry["fact_id"] for entry in item.pop("evidence")]
        return reply
    monkeypatch.setattr(publication, "complete_json", editor)
    publication.refresh_cards(cfg, mode="api")
    payload = publication.apply_edition(cfg, build_cards(tmp_path / "team-inventory" / FILENAME))
    project = payload["projects"][0]
    assert project["overview"] == row["purpose"]
    assert project["reading"]["overview"]["evidence"][0]["quote"] == row["purpose"]
    cache = json.loads(next((tmp_path / "project-card-reading-choices").glob("*.json")).read_text())
    assert cache["selection"]["reading"] == project["reading"]
    assert all(set(item) == {"text", "evidence"} for item in project["reading"].values())


def test_expanded_paragraph_keeps_full_evidence_without_a_minimum_length(tmp_path, monkeypatch):
    result = ("同一批构造输入在迁移前后得到相同结果，未发现输出差异。"
              "这些输入用于检查迁移前后的变化，尚未用独立新数据验证模型效果。")
    body = ("已经比较了同一批构造输入在两台机器上的输出，没有发现迁移前后的结果差异。"
            "这说明已核对的输入在这次搬迁中保留了原来的结果，核对范围仍限于这批构造输入。"
            "独立新数据的验证还没有完成，因此不能据此判断模型换一批数据后的效果。")
    assert 80 <= len(body) <= 180
    project = {'id': 'P', 'name': '迁移核对', 'stage': '验证', 'overview': '核对迁移前后的结果。',
               'progress': '已完成迁移。', 'results': [result], 'experiments': [],
               'limitations': ['尚未用独立新数据验证。'], 'next_steps': ['用独立新数据验证。']}
    originals = {'overview': project['overview'], 'progress': project['progress'], 'result': result,
                 'limitation': project['limitations'][0], 'next_step': project['next_steps'][0]}
    def complete(settings, messages, **kwargs):
        return {'overview': [0], 'results': [0], 'reading': {
            field: {'text': body if field == 'result' else fact,
                    'fact_ids': [('results' if field == 'result' else field) + ':0']}
            for field, fact in originals.items()}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    cfg = {'roots': {'state': tmp_path}, 'summary': {}}
    selected = publication._choose(cfg, [project])['P']
    assert set(selected) == {'overview', 'results', 'reading'}
    assert set(selected['reading']) == set(originals)
    assert selected['reading']['result']['text'] == body
    assert selected['reading']['progress']['text'] == '已完成迁移。'
    for field, item in selected['reading'].items():
        assert set(item) == {'text', 'evidence'}
        assert item['evidence'][0]['quote'] == originals[field]
    assert publication._choose(cfg, [project])['P'] == selected
    # The longer prose still has the original maximum and numeric/source restrictions.
    facts = publication._reading_facts(project, [project['overview']], [result])
    with pytest.raises(ValueError, match='简短句子'):
        publication._validate_reading({'result': {**selected['reading']['result'], 'text': body * 3}}, facts)
    with pytest.raises(ValueError, match='原文以外的数字'):
        publication._validate_reading({'result': {**selected['reading']['result'], 'text': body + '准确率为99%。'}}, facts)


def test_previous_short_prose_edition_is_rebuilt_without_changing_workbook(tmp_path, monkeypatch):
    row = dict(id='P', name='迁移核对', section='工程', stage='验证', version='', members=[],
               purpose='核对迁移前后同一批输入的结果。', result='', limit='', next='')
    monkeypatch.setattr(inventory.team_framework, 'read', lambda cfg: {
        'state': 'ready', 'observed_at': '2026-12-02', 'levels': [{'label': '工程', 'projects': [row]}]})
    cfg = {'roots': {'state': tmp_path}, 'summary': {'model': 'test'}}
    expanded = '核对模型搬到新机器后是否保留原来的判断。比较使用同一批输入，检查的是迁移前后的结果是否相同。'
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(True)
        return {'overview': [0], 'results': [], 'reading': {'overview': {
            'text': expanded, 'fact_ids': ['overview:0']}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    first = publication.refresh_cards(cfg, mode='api')
    workbook = tmp_path / 'team-inventory' / FILENAME
    original = workbook.read_bytes()
    edition = tmp_path / 'project-card-editions' / (first['revision'] + '.json')
    prior = json.loads(edition.read_text())
    prior['editor_version'] = 5
    prior['selections']['P']['reading']['overview']['text'] = '检查搬迁结果。'
    edition.write_text(json.dumps(prior))
    choice = next((tmp_path / 'project-card-reading-choices').glob('*.json'))
    old_choice = json.loads(choice.read_text())
    old_choice['input'] = 'previous-short-prose-prompt'
    choice.write_text(json.dumps(old_choice))
    assert publication.refresh_cards(cfg, mode='api')['status'] == 'published'
    assert len(calls) == 2 and workbook.read_bytes() == original
    payload = publication.apply_edition(cfg, build_cards(workbook))
    assert payload['projects'][0]['reading']['overview']['text'] == expanded
    assert payload['projects'][0]['overview'] == row['purpose']
    assert publication.refresh_cards(cfg, mode='api')['status'] == 'unchanged'
    assert len(calls) == 2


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


def test_reading_number_feedback_locates_field_without_rejected_prose():
    fact = "在 82 人新队列中，增益 0.0173，尚未通过验证。"
    item = {"text": "REJECTED_PROSE_CANARY：82 人增益 1.73%，尚未通过。",
            "evidence": [{"fact_id": "results:0", "quote": fact}]}
    with pytest.raises(ValueError) as caught:
        publication._validate_reading({"result": item}, {"results:0": fact})
    error = str(caught.value)
    assert "reading.result" in error
    assert "新增数字=['1.73%']" in error
    assert "引文允许数字=['0.0173', '82']" in error
    assert "REJECTED_PROSE_CANARY" not in error and fact not in error
    item["text"] = "82 人中增益 0.0173。"
    with pytest.raises(ValueError, match=r"reading.result.*遗漏原文的限制"):
        publication._validate_reading({"result": item}, {"results:0": fact})
    item["text"] = "新队列中的增益尚未通过验证。"
    assert publication._validate_reading({"result": item}, {"results:0": fact})["result"] == item


def test_card_number_retry_passes_field_and_exact_numeric_allowlist(tmp_path, monkeypatch):
    fact = "在同批输入上增益 0.0173，尚未验证新中心。"
    project = {'id': 'AD-OOD-EXP', 'name': '跨中心比较', 'stage': '验证',
               'overview': '', 'results': [fact], 'experiments': []}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]['content']))
        return {'overview': [], 'results': [0], 'reading': {'result': {
            'text': '增益 1.73%，尚未验证新中心。' if len(calls) == 1 else '增益 0.0173，尚未验证新中心。',
            'evidence': [{'fact_id': 'results:0', 'quote': fact}]}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    selected = publication._choose({'summary': {}, 'roots': {'state': tmp_path}}, [project])
    assert len(calls) == 2
    assert "reading.result" in calls[1]['校验错误']
    assert "新增数字=['1.73%']" in calls[1]['校验错误']
    assert "引文允许数字=['0.0173']" in calls[1]['校验错误']
    assert selected['AD-OOD-EXP']['reading']['result']['text'] == '增益 0.0173，尚未验证新中心。'


def test_successful_project_cache_survives_later_failure_without_partial_publication(tmp_path, monkeypatch):
    rows = [dict(id=pid, name=pid, section="工程", stage="验证", version="", members=[],
                 purpose="旧版项目说明。", result="", limit="", next="") for pid in ("P", "Q")]
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-02", "levels": [{"label": "工程", "projects": rows}]})
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test"}}
    publication.refresh_cards(cfg)
    workbook = tmp_path / "team-inventory" / FILENAME
    before = workbook.read_bytes()
    editions = {p.name: p.read_bytes() for p in (tmp_path / "project-card-editions").glob("*.json")}
    for row in rows:
        row["purpose"] = "核对新机器上的模型结果。"
    calls, fail_second = [], True
    def complete(settings, messages, **kwargs):
        text = json.loads(messages[1]["content"])
        pid = text["project_id"]
        calls.append(pid)
        return {"overview": [999] if pid == "Q" and fail_second else [0], "results": []}
    monkeypatch.setattr(publication, "complete_json", complete)
    with pytest.raises(ValueError, match="项目 Q.*共 3 次"):
        publication.refresh_cards(cfg, mode="api")
    assert calls == ["P", "Q", "Q", "Q"]
    # Success caches may remain; the published workbook and complete edition do not change.
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 1
    assert workbook.read_bytes() == before
    assert {p.name: p.read_bytes() for p in (tmp_path / "project-card-editions").glob("*.json")} == editions
    assert all(p["overview"] == "旧版项目说明。" for p in build_cards(workbook)["projects"])
    fail_second = False
    calls.clear()
    assert publication.refresh_cards(cfg, mode="api")["status"] == "published"
    assert calls == ["Q"]
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 2
    assert all(p["overview"] == "核对新机器上的模型结果。" for p in build_cards(workbook)["projects"])


def test_reading_cache_binds_input_model_options_and_force(tmp_path, monkeypatch):
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test", "max_tokens": 4096}}
    project = {"id": "P", "name": "项目", "stage": "验证", "overview": "核对模型结果。",
               "results": [], "experiments": [], "progress": "模型已迁移。"}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(True)
        return {"overview": [0], "results": []}
    monkeypatch.setattr(publication, "complete_json", complete)
    publication._choose(cfg, [project])
    publication._choose(cfg, [project])
    assert len(calls) == 1
    project["progress"] = "模型已迁移，还需核对结果。"
    publication._choose(cfg, [project])
    assert len(calls) == 2
    cfg["project_cards"] = {"thinking": {"type": "disabled"}, "max_tokens": 2048}
    publication._choose(cfg, [project])
    assert len(calls) == 3
    publication._choose(cfg, [project])
    assert len(calls) == 3
    cfg["project_cards"]["force_selection"] = True
    publication._choose(cfg, [project])
    assert len(calls) == 4
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 1


@pytest.mark.parametrize("corruption", ["indices", "evidence", "oversized"])
def test_reading_cache_is_bounded_and_revalidated(tmp_path, monkeypatch, corruption):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    project = {"id": "P", "name": "项目", "stage": "验证", "overview": "核对模型结果。",
               "results": [], "experiments": []}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(True)
        return {"overview": [0], "results": [], "reading": {"overview": {
            "text": "检查模型的结果。", "evidence": [{"fact_id": "overview:0", "quote": project["overview"]}]}}}
    monkeypatch.setattr(publication, "complete_json", complete)
    publication._choose(cfg, [project])
    path = next((tmp_path / "project-card-reading-choices").glob("*.json"))
    cache = json.loads(path.read_text())
    if corruption == "indices":
        cache["selection"]["overview"] = [999]
    elif corruption == "evidence":
        cache["selection"]["reading"]["overview"]["evidence"][0]["quote"] = "编造结果不能命中缓存。"
    else:
        cache["padding"] = "X" * (256 * 1024)
    path.write_text(json.dumps(cache))
    publication._choose(cfg, [project])
    assert len(calls) == 2
    assert path.stat().st_size < 256 * 1024
    publication._choose(cfg, [project])
    assert len(calls) == 2


@pytest.mark.parametrize('term', ['AUC', 'CI', 'LDA', '基线', '泛化', '消融', '配对差值',
    '推理链路', '推理代码', '一致性校验', '逐位', '临床拟合', '盲测', '黄金样本', '二分类阈值', '采集队列', '分类器'])
def test_reading_rejects_technical_body_but_preserves_original_quote(term):
    fact = f"{term}评估仅适用于同一批输入，尚未验证新数据。"
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match=r'reading.result.*日常语言'):
        publication._validate_reading({'result': item}, {'results:0': fact})
    item['text'] = '这次检查只用了同一批输入，还需用新数据验证。'
    clean = publication._validate_reading({'result': item}, {'results:0': fact})
    assert clean['result']['evidence'][0]['quote'] == fact


def test_card_retries_missing_overview_result_and_technical_body(tmp_path, monkeypatch):
    facts = {'overview': '比较旧方法与新方法的表现。', 'result': 'LDA在旧数据中通过检查，尚未验证新数据。',
             'progress': '已经完成旧数据上的比较。'}
    project = {'id': 'P', 'name': '比较', 'stage': '验证', 'overview': facts['overview'],
               'results': [facts['result']], 'progress': facts['progress'], 'experiments': []}
    calls = []
    def item(field, text=None):
        group = 'results' if field == 'result' else field
        return {'text': text or facts[field], 'evidence': [{'fact_id': group+':0', 'quote': facts[field]}]}
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]['content']))
        reading = {'progress': item('progress')}
        if len(calls) > 1:
            reading['overview'] = item('overview')
            reading['result'] = item('result', facts['result'] if len(calls) == 2 else '旧方法在旧数据中通过检查，还需验证新数据。')
        return {'overview': [0], 'results': [0], 'reading': reading}
    monkeypatch.setattr(publication, 'complete_json', complete)
    selection = publication._choose({'summary': {}, 'roots': {'state': tmp_path}}, [project])['P']
    assert len(calls) == 3
    assert "缺少 ['overview', 'result']" in calls[1]['校验错误']
    assert 'reading.result' in calls[2]['校验错误'] and '日常语言' in calls[2]['校验错误']
    assert set(selection['reading']) == {'overview', 'result', 'progress'}
    assert 'LDA' not in selection['reading']['result']['text']
    assert selection['reading']['result']['evidence'][0]['quote'] == facts['result']


def test_reading_fact_ids_restore_full_originals_and_revalidate_cache(tmp_path, monkeypatch):
    facts = ["同批 7 条输入得到相同结果。", "尚未检查新数据，不能据此判断实际效果。"]
    project = {"id": "P", "name": "模型检查", "stage": "验证", "overview": "",
               "results": facts, "experiments": []}
    calls = []

    def complete(settings, messages, **kwargs):
        calls.append(messages)
        return {"overview": [], "results": [0], "reading": {"result": {
            "text": "同批 7 条输入得到相同结果，还需检查新数据。",
            "fact_ids": ["results:0", "results:404"] if len(calls) == 1 else ["results:0", "results:1"]}}}

    monkeypatch.setattr(publication, "complete_json", complete)
    cfg = {"summary": {}, "roots": {"state": tmp_path}}
    selected = publication._choose(cfg, [project])
    assert len(calls) == 2
    assert "fact_ids" in json.loads(calls[1][-1]["content"])["校验错误"]
    assert selected["P"]["reading"]["result"]["evidence"] == [
        {"fact_id": f"results:{index}", "quote": fact} for index, fact in enumerate(facts)]
    assert publication._choose(cfg, [project]) == selected and len(calls) == 2


@pytest.mark.parametrize("references", [[], ["results:0"] * 2, ["results:404"],
    ["results:0", "results:404"], ["results:0"] * 3, "results:0", [0], [True], [{}], [None]])
def test_reading_fact_ids_reject_unknown_duplicate_or_malformed_references(references):
    text = {"overview": [], "results": ["已经完成同批输入的比较。"],
            "facts": {"results:0": "已经完成同批输入的比较。"}}
    reply = {"overview": [], "results": [], "reading": {"result": {
        "text": "已经完成比较。", "fact_ids": references}}}
    with pytest.raises(ValueError, match=r"reading.result.*fact_ids"):
        publication._validate_selection(reply, text)


@pytest.mark.parametrize("item", [
    {"text": "已经完成比较。", "fact_ids": ["results:0"], "quote": "额外的引文"},
    {"text": "已经完成比较。", "fact_ids": ["results:0"], "evidence": []},
    {"text": "已经完成比较。"},
])
def test_reading_fact_ids_reject_mixed_or_extra_fields(item):
    text = {"overview": [], "results": ["已经完成同批输入的比较。"],
            "facts": {"results:0": "已经完成同批输入的比较。"}}
    with pytest.raises(ValueError, match=r"reading.result.*text 和 fact_ids"):
        publication._validate_selection({"overview": [], "results": [], "reading": {"result": item}}, text)


@pytest.mark.parametrize("field,body,identity,error", [
    ("result", "同批 8 条输入得到相同结果，还需检查新数据。", "results:0", "数字"),
    ("result", "同批输入得到相同结果。", "results:0", "限制"),
    ("result", "接下来检查新数据。", "next_step:0", "类型"),
    ("next_step", "同批输入得到相同结果，还需检查新数据。", "results:0", "类型"),
])
def test_reading_fact_ids_keep_numbers_limits_and_group_checks(field, body, identity, error):
    text = {"overview": [], "results": ["同批 7 条输入得到相同结果，尚未检查新数据。"],
            "facts": {"results:0": "同批 7 条输入得到相同结果，尚未检查新数据。",
                      "next_step:0": "接下来检查新数据。"}}
    reply = {"overview": [], "results": [], "reading": {field: {"text": body, "fact_ids": [identity]}}}
    with pytest.raises(ValueError, match=error):
        publication._validate_selection(reply, text)


def test_reading_only_requires_fields_with_usable_facts():
    text = {'overview': ['项目说明'], 'results': [],
            'facts': {'overview:0': '项目说明', 'progress:0': '无'}}
    reply = {'overview': [0], 'results': [], 'reading': {'overview': {
        'text': '说明项目的用途。', 'evidence': [{'fact_id': 'overview:0', 'quote': '项目说明'}]}}}
    assert publication._validate_selection(reply, text) == reply
    # A legacy selector-only response remains readable, without claiming a plain-language rewrite.
    legacy = {'overview': [0], 'results': []}
    assert publication._validate_selection(legacy, text) == legacy


def test_technical_progress_requires_daily_language_while_quote_remains_verbatim(tmp_path, monkeypatch):
    original = '模型文件和推理代码迁入公司服务器并通过一致性校验；单条公开录音跑通推理链路。'
    plain = '模型已搬到公司的机器，检查后得到的结果相同。另用一条公开录音，试通了从输入到得到结果的流程。'
    project = {'id': 'P', 'name': '迁移', 'stage': '验证', 'overview': '检查模型搬到新机器后的表现。',
               'results': [], 'progress': original, 'experiments': []}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]['content']))
        return {'overview': [0], 'results': [], 'reading': {
            'overview': {'text': project['overview'], 'evidence': [{'fact_id': 'overview:0', 'quote': project['overview']}]},
            'progress': {'text': original if len(calls) == 1 else plain,
                         'evidence': [{'fact_id': 'progress:0', 'quote': original}]}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    selection = publication._choose({'summary': {}, 'roots': {'state': tmp_path}}, [project])['P']
    assert len(calls) == 2
    assert 'reading.progress' in calls[1]['校验错误'] and '日常语言' in calls[1]['校验错误']
    assert selection['reading']['progress']['text'] == plain
    assert selection['reading']['progress']['evidence'][0]['quote'] == original
