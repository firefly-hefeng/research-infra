import gzip
import json

import pytest
from test_experiment_observations import public_files

from research_weekly import project_card_edition as publication
from research_weekly import project_card_inventory as inventory
from research_weekly import project_inventory_evidence as evidence
from research_weekly import experiment_collector as collector
from research_weekly import experiment_observations as index
from research_weekly.project_card_observations import collect_observations
from research_weekly.project_cards import build_cards
from research_weekly.team_inventory import FILENAME
from research_weekly.model_api import ModelOutputError, ModelUnavailable


def _with_article(reply, facts):
    """Supply valid provider prose in tests focused on other publishing behavior."""
    article = {}
    for field, groups in (("overview", ("research_context:", "overview:", "methods:")),
                          ("progress", ("training_evidence:", "progress:", "results:", "limitation:", "experiments:", "metrics:")),
                          ("key_data", ("training_evidence:",))):
        fact = next(((identity, text) for identity, text in facts.items()
                     if identity.startswith(groups) and len(text.strip()) >= 4), None)
        if fact:
            article[field] = {"text": fact[1], "fact_ids": [fact[0]]}
    first = next(((identity, text) for identity, text in facts.items() if len(text.strip()) >= 4), None)
    abstract = {"text": first[1], "fact_ids": [first[0]]} if first else {}
    return {**reply, "article": article, "abstract": abstract}


def _set_editor(monkeypatch, complete):
    def provider(settings, messages, **kwargs):
        return _with_article(complete(settings, messages, **kwargs),
                             json.loads(messages[1]["content"])["facts"])
    monkeypatch.setattr(publication, "complete_json", provider)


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
    _set_editor(monkeypatch, invalid)
    degraded = publication.refresh_cards(cfg, mode="api")
    assert degraded["degraded_projects"] == {"AD-TEST": "source_only"}
    assert len(failures) == 4
    assert path.read_bytes() != initial
    assert build_cards(path)["projects"][0]["overview"] == row["purpose"]
    assert all((tmp_path / "project-card-editions" / name).read_bytes() == value
               for name, value in original_editions.items())
    calls = []
    def valid(settings, messages, *, purpose):
        calls.append(purpose)
        return {"overview": [0], "results": []}
    _set_editor(monkeypatch, valid)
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


def test_registered_run_identity_and_interrupted_state(tmp_path, public_files):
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
            selection = {"items": [0]} if "候选原文" in payload else _with_article({"overview": [0], "results": [0]}, payload["facts"])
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
    _set_editor(monkeypatch, editor)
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
    _set_editor(monkeypatch, complete)
    cfg = {'roots': {'state': tmp_path}, 'summary': {}}
    selected = publication._choose(cfg, [project])['P']
    assert set(selected) == {'overview', 'results', 'reading', 'article', 'abstract'}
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
    _set_editor(monkeypatch, complete)
    first = publication.refresh_cards(cfg, mode='api')
    workbook = tmp_path / 'team-inventory' / FILENAME
    original = workbook.read_bytes()
    edition = tmp_path / 'project-card-editions' / (first['revision'] + '.json')
    prior = json.loads(edition.read_text())
    prior['editor_version'] = 9
    prior['selections']['P'].pop('article')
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
    _set_editor(monkeypatch, complete)
    assert publication.refresh_cards(cfg, mode="api")["status"] == "published"
    assert len(calls) == 3
    assert calls[1]["可选编号"] == {"overview": [0], "results": []}
    assert "results" in calls[1]["校验错误"]
    assert "引文" in calls[2]["校验错误"]
    assert calls[2]["可用事实编号"] == ["research_context:0", "overview:0"]
    payload = publication.apply_edition(cfg, build_cards(tmp_path / "team-inventory" / FILENAME))
    assert payload["projects"][0]["reading"]["overview"]["text"] == "看看换了机器，得到的结果是否一样。"


def test_source_selection_exhausted_uses_current_sources_without_false_success_cache(tmp_path, monkeypatch):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    monkeypatch.setattr(evidence, "complete_json", lambda *a, **k: {"items": [0]})
    evidence._selection(cfg, "P", ["旧的结果说明。"])
    cache = next((tmp_path / "project-card-source-choices").glob("*.json"))
    calls = []
    def invalid(*args, **kwargs):
        calls.append(True)
        return {"items": [999]}
    monkeypatch.setattr(evidence, "complete_json", invalid)
    assert evidence._selection(cfg, "P", ["新的结果说明。"]) == ["新的结果说明。"]
    assert len(calls) == 4
    assert json.loads(cache.read_text())["mode"] == "extractive"


@pytest.mark.parametrize('stage', ['source', 'card'])
@pytest.mark.parametrize('error', [ModelUnavailable('未配置凭据'), ValueError('模型调用或 JSON 解析失败（TimeoutError）')])
def test_card_stages_retry_transport_but_stop_on_configuration_errors(tmp_path, monkeypatch, stage, error):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    calls = []
    def unavailable(*args, **kwargs):
        calls.append(True)
        raise error
    target = evidence if stage == 'source' else publication
    monkeypatch.setattr(target, 'complete_json', unavailable)
    def choose():
        if stage == 'source':
            return evidence._selection(cfg, 'P', ['原始结果记录。'])
        return publication._choose(cfg, [{'id': 'P', 'name': '项目', 'stage': '核对',
                                         'overview': '原始项目介绍。', 'results': [], 'experiments': []}])
    if isinstance(error, ModelUnavailable):
        with pytest.raises(ModelUnavailable, match=str(error)):
            choose()
        assert len(calls) == 1
    else:
        assert choose() == (['原始结果记录。'] if stage == 'source'
                            else {'P': {'overview': [0], 'results': []}})
        assert len(calls) == 4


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
    _set_editor(monkeypatch, complete)
    selected = publication._choose({'summary': {}, 'roots': {'state': tmp_path}}, [project])
    assert len(calls) == 2
    assert "reading.result" in calls[1]['校验错误']
    assert "新增数字=['1.73%']" in calls[1]['校验错误']
    assert "引文允许数字=['0.0173']" in calls[1]['校验错误']
    assert selected['AD-OOD-EXP']['reading']['result']['text'] == '增益 0.0173，尚未验证新中心。'


def test_successful_project_publishes_despite_later_failure_and_failed_project_recovers(tmp_path, monkeypatch):
    rows = [dict(id=pid, name=pid, section="工程", stage="验证", version="", members=[],
                 purpose="旧版项目说明。", result="", limit="", next="") for pid in ("P", "Q")]
    monkeypatch.setattr(inventory.team_framework, "read", lambda cfg: {
        "state": "ready", "observed_at": "2026-12-02", "levels": [{"label": "工程", "projects": rows}]})
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test"}, "project_cards": {"workers": 1}}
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
    _set_editor(monkeypatch, complete)
    degraded = publication.refresh_cards(cfg, mode="api")
    assert degraded["degraded_projects"] == {"Q": "source_only"}
    assert calls == ["P", "Q", "Q", "Q", "Q"]
    # Successful prose publishes while the failed project shows current source text.
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 1
    assert workbook.read_bytes() != before
    assert all((tmp_path / "project-card-editions" / name).read_bytes() == value for name, value in editions.items())
    projects = publication.apply_edition(cfg, build_cards(workbook))["projects"]
    assert projects[0]["generation"]["status"] == "generated"
    assert projects[1]["generation"]["status"] == "source_only"
    assert all(p["overview"] == "核对新机器上的模型结果。" for p in projects)
    fail_second = False
    calls.clear()
    assert publication.refresh_cards(cfg, mode="api")["status"] == "published"
    assert calls == ["Q"]
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 2
    assert all(p["overview"] == "核对新机器上的模型结果。" for p in build_cards(workbook)["projects"])


def test_strict_model_failure_never_replays_prose_from_an_older_input_set(tmp_path,monkeypatch):
    cfg={'roots':{'state':tmp_path},'summary':{'model':'test'},'results_agent':{'required_visibility_filter_version':3}}
    project={'id':'P','name':'项目','stage':'验证','overview':'本轮核对记录。','results':[],
             'experiments':[],'progress':'本轮项目进展。'}
    captured=[]
    def unavailable(_settings,messages,**options):
        captured.append(str(messages))
        return {'overview':[999]}
    monkeypatch.setattr(publication,'complete_json',unavailable)
    old={'P':{'article':{'old':'无依据的旧稿标记'}}}
    outcomes={}
    result=publication._choose(cfg,[project],previous=old,outcomes=outcomes)
    assert outcomes['P']['status']=='source_only' and len(captured)==4
    assert '无依据的旧稿标记' not in str(result) and '无依据的旧稿标记' not in str(captured)


def test_reading_cache_binds_input_model_options_and_force(tmp_path, monkeypatch):
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test", "max_tokens": 4096}}
    project = {"id": "P", "name": "项目", "stage": "验证", "overview": "核对模型结果。",
               "results": [], "experiments": [], "progress": "模型已迁移。"}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(True)
        return {"overview": [0], "results": []}
    _set_editor(monkeypatch, complete)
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


@pytest.mark.parametrize("corruption", ["indices", "evidence", "oversized", "missing_article"])
def test_reading_cache_is_bounded_and_revalidated(tmp_path, monkeypatch, corruption):
    cfg = {"roots": {"state": tmp_path}, "summary": {}}
    project = {"id": "P", "name": "项目", "stage": "验证", "overview": "核对模型结果。",
               "results": [], "experiments": []}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(True)
        return {"overview": [0], "results": [], "reading": {"overview": {
            "text": "检查模型的结果。", "evidence": [{"fact_id": "overview:0", "quote": project["overview"]}]}}}
    _set_editor(monkeypatch, complete)
    publication._choose(cfg, [project])
    path = next((tmp_path / "project-card-reading-choices").glob("*.json"))
    cache = json.loads(path.read_text())
    if corruption == "indices":
        cache["selection"]["overview"] = [999]
    elif corruption == "evidence":
        cache["selection"]["reading"]["overview"]["evidence"][0]["quote"] = "编造结果不能命中缓存。"
    elif corruption == "missing_article":
        cache["selection"].pop("article")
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
    _set_editor(monkeypatch, complete)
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

    _set_editor(monkeypatch, complete)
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
    _set_editor(monkeypatch, complete)
    selection = publication._choose({'summary': {}, 'roots': {'state': tmp_path}}, [project])['P']
    assert len(calls) == 2
    assert 'reading.progress' in calls[1]['校验错误'] and '日常语言' in calls[1]['校验错误']
    assert selection['reading']['progress']['text'] == plain
    assert selection['reading']['progress']['evidence'][0]['quote'] == original


def test_article_combines_sourced_methods_and_conditions_without_extra_card_fields(tmp_path, monkeypatch):
    project = {'id': 'P', 'name': '录音检查', 'stage': '验证', 'overview': '检查两种声音模型能否帮助区分录音。',
               'methods': ['Whisper 与 Pengi 处理同一批录音，再按预先设定的规则比较。'],
               'progress': '已经比较了同一批录音。', 'results': ['这批录音中结果相同，尚未检验其他来源。'],
               'limitations': ['尚未检验其他来源。'], 'next_steps': ['用其他来源录音检验。'], 'experiments': [],
               'resources': {'datasets': [{'name': '登记数据'}]}, 'metrics': [{'value': 0}],
               'figures': [], 'coverage': '仅登记项目目录'}
    opening = ('这个项目检查两种声音模型能否帮助区分录音。\n\n'
               '使用 Whisper 和 Pengi 处理同一批录音，再按预先设定的规则进行比较。')
    def complete(settings, messages, **kwargs):
        facts = json.loads(messages[1]['content'])['facts']
        assert facts['methods:0'] == project['methods'][0]
        return {'overview': [0], 'results': [0], 'abstract': {
            'text': project['overview'], 'fact_ids': ['overview:0']}, 'reading': {
            'overview': {'text': project['overview'], 'fact_ids': ['overview:0']},
            'progress': {'text': project['progress'], 'fact_ids': ['progress:0']},
            'result': {'text': project['results'][0], 'fact_ids': ['results:0']},
            'limitation': {'text': project['limitations'][0], 'fact_ids': ['limitation:0']},
            'next_step': {'text': project['next_steps'][0], 'fact_ids': ['next_step:0']}},
            'article': {
                'overview': {'text': opening, 'fact_ids': ['overview:0', 'methods:0']},
                'progress': {'text': '已经比较同一批录音，结果相同。尚未检验其他来源。',
                             'fact_ids': ['progress:0', 'results:0', 'limitation:0']},
                'next_step': {'text': '用其他来源的录音继续检验。', 'fact_ids': ['next_step:0']}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    cfg = {'roots': {'state': tmp_path}, 'summary': {}}
    selection = publication._choose(cfg, [project])['P']
    assert selection['article']['overview']['text'] == opening
    assert selection['article']['overview']['evidence'] == [
        {'fact_id': 'overview:0', 'quote': project['overview']},
        {'fact_id': 'methods:0', 'quote': project['methods'][0]}]
    payload = {'revision': 'a' * 64, 'projects': [project]}
    edition = publication._edition_path(cfg, payload['revision'])
    edition.parent.mkdir(parents=True)
    edition.write_text(json.dumps({'revision': payload['revision'], 'mode': 'api', 'selections': {'P': selection}}))
    published = publication.apply_edition(cfg, payload)['projects'][0]
    assert {key: published[key] for key in project} == project
    assert published['article'] == selection['article'] and published['reading'] == selection['reading']
    assert 'article' not in project and 'reading' not in project
    # Older editions are still readable and do not pretend to contain a new article.
    selection.pop('article')
    edition.write_text(json.dumps({'revision': payload['revision'], 'mode': 'api', 'selections': {'P': selection}}))
    legacy = publication.apply_edition(cfg, payload)['projects'][0]
    assert 'article' not in legacy and legacy['reading'] == selection['reading']


def test_article_allows_sourced_measurements_and_bounded_context():
    facts = {f'results:{i}': f'第{i}次比较使用登记批次，结果仅限本次检查。' for i in range(11)}
    facts['limitation:0'] = '尚未检查其他来源，不能合并不同批次结果。'
    body = '\n\n'.join(facts.values())
    item = {'text': body, 'evidence': [{'fact_id': key, 'quote': value} for key, value in facts.items()]}
    assert publication._validate_article({'progress': item}, facts)['progress'] == item
    with pytest.raises(ValueError, match=r'article.progress.*数字过多'):
        publication._validate_article({'progress': {**item, 'text': body + '另有11 12 13 14 15 16次。'}}, facts)
    with pytest.raises(ValueError, match=r'article.progress.*原文以外的数字'):
        publication._validate_article({'progress': {**item, 'text': '99次比较尚未完成。'}}, facts)
    facts['results:12'] = '另有一项已登记的核对工作。'
    with pytest.raises(ValueError, match=r'article.progress.*一到十二条'):
        publication._validate_article({'progress': {**item, 'evidence': item['evidence'] + [
            {'fact_id': 'results:12', 'quote': facts['results:12']}]}}, facts)


@pytest.mark.parametrize('change,error', [
    ({'text': '结果已经全面验证。'}, '限制'),
    ({'text': '原始说明' * 301}, '1200'),
    ({'text': '尚未核对 https://example.com/path'}, '路径'),
    ({'evidence': [{'fact_id': 'results:1', 'quote': '尚未检查其他来源。'}]}, '引文'),
    ({'evidence': [{'fact_id': 'results:0', 'quote': '尚未检查其他来源。'}] * 2}, '重复'),
    ({'evidence': [{'fact_id': 'results:0', 'quote': '结果不能作为临床依据。'}]}, '引文'),
])
def test_article_rejects_changed_sources_limits_and_unbounded_text(change, error):
    fact = '尚未检查其他来源。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match=error):
        publication._validate_article({'progress': {**item, **change}}, {'results:0': fact})


def test_article_requires_existing_topics_but_never_invents_a_follow_up():
    facts = {'overview:0': '核对录音在不同环境中的结果。', 'methods:0': '使用相同输入做比较。',
             'results:0': '同一批输入结果相同。', 'next_step:0': '继续探索。'}
    text = {'overview': [facts['overview:0']], 'results': [facts['results:0']], 'facts': facts}
    article = {'overview': {'text': facts['overview:0'], 'fact_ids': ['overview:0']},
               'progress': {'text': facts['results:0'], 'fact_ids': ['results:0']}}
    reply = {'overview': [0], 'results': [0], 'article': article}
    assert set(publication._validate_selection(reply, text, require_article=True)['article']) == {'overview', 'progress'}
    with pytest.raises(ValueError, match=r'article.*缺少.*progress'):
        publication._validate_selection({**reply, 'article': {'overview': article['overview']}}, text, require_article=True)
    with pytest.raises(ValueError, match=r'article.next_step.*只能引用 next_step'):
        publication._validate_selection({**reply, 'article': {**article, 'next_step': article['progress']}}, text)
    with pytest.raises(ValueError, match='栏目无效'):
        publication._validate_selection({**reply, 'article': {**article, 'results': article['progress']}}, text)
    legacy = {'overview': [0], 'results': [0]}
    assert publication._validate_selection(legacy, text) == legacy
    with pytest.raises(ValueError, match=r'article.*不能只返回 reading'):
        publication._validate_selection(legacy, text, require_article=True)


def test_missing_article_retries_then_uses_current_sources_when_old_facts_changed(tmp_path, monkeypatch):
    row = dict(id='P', name='迁移核对', section='工程', stage='验证', version='', members=[],
               purpose='核对迁移前后的结果。', result='', limit='', next='')
    monkeypatch.setattr(inventory.team_framework, 'read', lambda cfg: {
        'state': 'ready', 'observed_at': '2026-12-02', 'levels': [{'label': '工程', 'projects': [row]}]})
    cfg = {'roots': {'state': tmp_path}, 'summary': {'model': 'test'}}
    calls, missing = [], False
    def complete(settings, messages, **kwargs):
        calls.append(json.loads(messages[-1]['content']))
        response = {'overview': [0], 'results': []}
        if len(calls) == 1 or missing:
            return response
        return _with_article(response, json.loads(messages[1]['content'])['facts'])
    monkeypatch.setattr(publication, 'complete_json', complete)
    first = publication.refresh_cards(cfg, mode='api')
    assert len(calls) == 2 and 'article' in calls[1]['校验错误']
    workbook = tmp_path / 'team-inventory' / FILENAME
    original = workbook.read_bytes()
    editions = {path.name: path.read_bytes() for path in (tmp_path / 'project-card-editions').glob('*.json')}
    edition = json.loads(next(iter(editions.values())))
    assert edition['editor_version'] == 15
    assert edition['selections']['P']['article']
    missing = True
    row['purpose'] = '核对新版本的输出。'
    degraded = publication.refresh_cards(cfg, mode='api')
    assert degraded['degraded_projects'] == {'P': 'source_only'}
    assert len(calls) == 6
    assert workbook.read_bytes() != original
    assert all((tmp_path / 'project-card-editions' / name).read_bytes() == value for name, value in editions.items())
    current = publication.apply_edition(cfg, build_cards(workbook))
    assert current['revision'] != first['revision']
    assert current['projects'][0]['overview'] == row['purpose']


def test_methods_alone_can_form_article_and_method_updates_invalidate_cache(tmp_path, monkeypatch):
    project = {'id': 'P', 'name': '录音比较', 'stage': '', 'overview': '', 'results': [], 'experiments': [],
               'methods': ['用同一批录音比较两种处理方法。']}
    calls = []
    def complete(settings, messages, **kwargs):
        data = json.loads(messages[1]['content'])
        calls.append(data)
        return {'overview': [], 'results': [], 'abstract': {
            'text': data['facts']['methods:0'], 'fact_ids': ['methods:0']}, 'article': {'overview': {
            'text': data['facts']['methods:0'], 'fact_ids': ['methods:0']}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    cfg = {'roots': {'state': tmp_path}, 'summary': {}}
    first = publication._choose(cfg, [project])
    assert publication._choose(cfg, [project]) == first and len(calls) == 1
    project['methods'] = ['固定输入和比较规则，再检查两种处理方法的输出。']
    second = publication._choose(cfg, [project])
    assert len(calls) == 2 and first != second
    assert second['P']['article']['overview']['evidence'][0]['quote'] == project['methods'][0]


def test_metrics_and_experiment_facts_keep_the_exact_evaluation_context():
    experiment = {'id': 'E', 'name': '同数据对照', 'question': '新方法是否降低误差？',
                  'method': '固定方案与新方案', 'dataset': '留出集47人',
                  'protocol': '同一划分、同一量表', 'result': 'MAE 3.694，对照MAE 3.812',
                  'limitation': '尚未独立外部验证。'}
    project = {'overview': '比较误差。', 'experiments': [experiment], 'metrics': [
        {'name': 'MAE', 'value': 3.694, 'unit': '', 'experiment_id': 'E', 'scope': '相同测试划分'},
        {'name': '训练loss', 'value': 0, 'experiment_id': 'E'},
        {'name': '验证loss', 'value': None, 'experiment_id': 'E'},
        {'name': '准确率', 'value': '', 'experiment_id': 'E'},
        {'name': '其他值', 'value': False}, {'value': 99},
        {'name': '未匹配指标', 'value': 2, 'experiment_id': 'missing'},
    ]}
    facts = publication._reading_facts(project, ['比较误差。'], [])
    metric = facts['metrics:0']
    assert 'MAE = 3.694' in metric and '测量范围：相同测试划分' in metric
    assert all(value in metric for value in experiment.values() if value != 'E')
    assert '问题：新方法是否降低误差？' in facts['experiments:0']
    assert '训练loss = 0' in facts['metrics:1']
    assert '尚未关联到实验' in facts['metrics:2']
    assert all('验证loss' not in value and '准确率' not in value for key, value in facts.items() if key.startswith('metrics:'))
    assert len([key for key in facts if key.startswith('metrics:')]) == 3


def test_abstract_and_article_allow_metrics_but_never_rename_engineering_values():
    fact = '工程迁移检查7条构造输入，最大绝对误差0；准确率和loss未记录，尚未独立临床测试。'
    def item(body):
        return {'text': body, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    good = '为核对迁移，在7条构造输入上做对照，最大绝对误差0；这是工程校验，准确率和loss未记录，尚未独立临床测试。'
    assert publication._validate_abstract(item(good), {'results:0': fact})['text'] == good
    for bad in ['准确率为0，尚未独立临床测试。', 'loss=0，尚未独立临床测试。']:
        with pytest.raises(ValueError, match='指标.*不匹配'):
            publication._validate_abstract(item(bad), {'results:0': fact})
        with pytest.raises(ValueError, match='指标.*不匹配'):
            publication._validate_article({'progress': item(bad)}, {'results:0': fact})
    for body, error in [('最大绝对误差0%，尚未独立临床测试。', '原文以外的数字'),
                        ('最大绝对误差0，模型效果已全面验证。', '限制'),
                        ('最大绝对误差0，显著优于基线，尚未独立临床测试。', '显著性')]:
        with pytest.raises(ValueError, match=error):
            publication._validate_abstract(item(body), {'results:0': fact})


def test_abstract_supports_sourced_numeric_comparison_and_missing_training_metrics():
    fact = '相同留出集47人，新方案MAE 3.694，对照MAE 3.812；尚未独立外部验证。'
    text = {'overview': [], 'results': [fact], 'facts': {'results:0': fact}}
    body = '在相同留出集47人上比较新方案与对照，MAE分别为3.694和3.812；尚未独立外部验证，当前资料未记录训练loss。'
    reply = {'overview': [], 'results': [0], 'abstract': {'text': body, 'fact_ids': ['results:0']},
             'article': {'progress': {'text': body, 'fact_ids': ['results:0']}}}
    result = publication._validate_selection(reply, text, require_article=True, require_abstract=True)
    assert result['abstract']['evidence'] == [{'fact_id': 'results:0', 'quote': fact}]
    for field in ('abstract', 'article'):
        missing = {key: value for key, value in reply.items() if key != field}
        with pytest.raises(ValueError, match=field):
            publication._validate_selection(missing, text, require_article=True, require_abstract=True)
    # Historical editions are still valid without claiming an abstract was generated.
    assert publication._validate_selection({'overview': [], 'results': [0]}, text) == {'overview': [], 'results': [0]}


@pytest.mark.parametrize('change,error', [
    ({'text': '字' * 701}, '700'),
    ({'text': '尚未验证，' + ' '.join(str(i) for i in range(13))}, '数字过多'),
    ({'evidence': []}, '一到十二条'),
    ({'evidence': [{'fact_id': 'results:0', 'quote': '尚未验证0值。'}] * 2}, '重复'),
    ({'evidence': [{'fact_id': 'results:404', 'quote': '尚未验证0值。'}]}, '引文'),
])
def test_abstract_keeps_bounded_provenance(change, error):
    fact = '尚未验证0值。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match=error):
        publication._validate_abstract({**item, **change}, {'results:0': fact})


def test_new_generation_rejects_legacy_cache_then_retries_missing_abstract(tmp_path, monkeypatch):
    project = {'id': 'P', 'name': '迁移', 'stage': '', 'overview': '核对同一批输入的结果。',
               'experiments': [], 'results': []}
    cfg = {'roots': {'state': tmp_path}, 'summary': {}}
    calls = []
    def complete(settings, messages, **kwargs):
        payload = json.loads(messages[1]['content']); calls.append(messages)
        response = _with_article({'overview': [0], 'results': []}, payload['facts'])
        if len(calls) == 2:
            response.pop('abstract')
        return response
    monkeypatch.setattr(publication, 'complete_json', complete)
    first = publication._choose(cfg, [project])
    cache = next((tmp_path / 'project-card-reading-choices').glob('*.json'))
    cached = json.loads(cache.read_text()); cached['selection'].pop('abstract')
    cache.write_text(json.dumps(cached))
    assert publication._choose(cfg, [project]) == first and len(calls) == 3
    assert 'abstract' in json.loads(calls[-1][-1]['content'])['校验错误']
    assert '准确率' in calls[-1][0]['content'] and '同数据划分' in calls[-1][0]['content']
    assert publication._choose(cfg, [project]) == first and len(calls) == 3


def test_quantitative_checks_preserve_zero_sign_and_recall_alias():
    fact = '同批工程回放的INT召回90.04%；训练loss=0；增益区间[-0.0105,+0.1699]，尚未独立验证。'
    text = '同批工程回放的召回率为90.04%，训练loss为0；增益区间[-0.0105,0.1699]，尚未独立验证。'
    item = {'text': text, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    assert publication._validate_abstract(item, {'results:0': fact})['text'] == text
    with pytest.raises(ValueError, match='数值符号'):
        publication._validate_abstract({**item, 'text': text.replace('-0.0105', '0.0105')}, {'results:0': fact})


@pytest.mark.parametrize('metric', ['F1', 'Macro-F1', 'micro_f1', 'weighted F1', '宏F1'])
def test_metric_name_digits_are_not_measurements_or_numeric_allowance(metric):
    fact = f'{metric}为0.691，尚未独立验证。'
    body = f'使用{metric}描述分类表现，{metric}为0.691，尚未独立验证。'
    # Repeated metric names do not consume the budget for one real measurement.
    publication._validate_claim_text(body, [fact], 'abstract', max_numbers=1)
    publication._validate_quantitative_claims(body, [fact], 'abstract')
    # A digit in the name cannot ground a newly invented score or count.
    with pytest.raises(ValueError, match='原文以外的数字'):
        publication._validate_claim_text('还需1次独立验证。', [fact], 'abstract', max_numbers=1)
    with pytest.raises(ValueError, match='原文以外的数字'):
        publication._validate_claim_text(body.replace('0.691', '0.692'), [fact], 'abstract', max_numbers=1)


def test_f1_actual_zero_or_one_remains_a_verified_numeric_measurement():
    fact = 'F1为1，训练loss为0，尚未独立验证。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    assert publication._validate_abstract(item, {'results:0': fact})['text'] == fact
    with pytest.raises(ValueError, match='数字过多'):
        publication._validate_claim_text(fact, [fact], 'abstract', max_numbers=1)
    with pytest.raises(ValueError, match='指标.*不匹配'):
        publication._validate_abstract({**item, 'text': 'F1为0，训练loss为1，尚未独立验证。'},
                                      {'results:0': fact})


def test_prompt_explains_real_world_problem_without_missing_information_section(tmp_path, monkeypatch):
    project = {'id': 'P', 'name': '声音研究', 'stage': '研究',
               'overview': '尝试从声音中发现可能的认知风险。', 'experiments': [], 'results': []}
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(messages)
        return _with_article({'overview': [0], 'results': []}, json.loads(messages[1]['content'])['facts'])
    monkeypatch.setattr(publication, 'complete_json', complete)
    selection = publication._choose({'roots': {'state': tmp_path}, 'summary': {}}, [project])['P']
    prompt = calls[0][0]['content']
    assert '项目背景先讲现实问题' in prompt and '具体服务对象、应用场景和当前困难必须有事实依据' in prompt
    assert '不要生成“尚需补充的信息”“缺失信息”等区块、清单' in prompt
    assert '必要限制紧邻结果用一句话说明' in prompt
    assert set(selection) == {'overview', 'results', 'abstract', 'article'}


def test_force_refresh_bypasses_edition_prose_and_source_selection_caches(tmp_path, monkeypatch):
    note = '在同一留出集验证，前后两版的预测结果一致。'
    snapshot = {'host': '47', 'ended_at': '2026-12-05T00:00:00Z', 'roots': [
        {'project_id': 'P', 'status': 'scanned', 'sources': [
            {'path': '/registered/README.md', 'status': 'verified', 'sha256': 'a' * 64, 'text': '1: ' + note}]}]}
    path = tmp_path / 'scan.json.gz'
    path.write_bytes(gzip.compress(json.dumps(snapshot).encode()))
    row = dict(id='P', name='声音研究', section='工程', stage='验证', version='', members=[],
               purpose='尝试从声音中发现可能的认知风险。', result='', limit='', next='')
    monkeypatch.setattr(inventory.team_framework, 'read', lambda cfg: {
        'state': 'ready', 'observed_at': '2026-12-05', 'levels': [{'label': '工程', 'projects': [row]}]})
    cfg = {'roots': {'state': tmp_path}, 'summary': {'model': 'test'},
           'results_agent': {'snapshots': [path]}}
    source_calls, prose_calls = [], []
    def select(settings, messages, **kwargs):
        source_calls.append(messages)
        return {'items': [0]}
    def compose(settings, messages, **kwargs):
        prose_calls.append(messages)
        return _with_article({'overview': [0], 'results': []}, json.loads(messages[1]['content'])['facts'])
    monkeypatch.setattr(evidence, 'complete_json', select)
    monkeypatch.setattr(publication, 'complete_json', compose)
    first = publication.refresh_cards(cfg, mode='api')
    assert len(source_calls) == len(prose_calls) == 1
    assert publication.refresh_cards(cfg, mode='api')['status'] == 'unchanged'
    assert len(source_calls) == len(prose_calls) == 1
    forced = publication.refresh_cards(cfg, mode='api', force=True)
    assert forced['status'] == 'published' and forced['revision'] == first['revision']
    assert len(source_calls) == len(prose_calls) == 2
