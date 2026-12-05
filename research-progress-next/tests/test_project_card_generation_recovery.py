from copy import deepcopy
from hashlib import sha256
import json

import pytest

from research_weekly import project_card_edition as publication
from research_weekly.model_api import ModelUnavailable


def config(tmp_path, **options):
    return {"roots": {"state": tmp_path}, "summary": {"model": "test"},
            "project_cards": {"workers": 1, **options}}


def project(pid="P"):
    return {"id": pid, "name": "声音筛查", "stage": "验证",
            "overview": "检查声音中是否存在认知风险。", "results": ["在当前样本中输出一致。"],
            "experiments": []}


def valid_reply(messages):
    facts = json.loads(messages[1]["content"])["facts"]
    return {"overview": [0], "results": [0],
            "abstract": {"text": facts["overview:0"], "fact_ids": ["overview:0"]},
            "article": {"overview": {"text": facts["overview:0"], "fact_ids": ["overview:0"]},
                        "progress": {"text": facts["results:0"], "fact_ids": ["results:0"]}}}


def diagnostic(tmp_path, pid="P"):
    return json.loads((tmp_path / "project-card-generation-diagnostics" /
                       (sha256(pid.encode()).hexdigest() + ".json")).read_text())


def test_model_revises_failed_response_and_succeeds_on_third_retry(tmp_path, monkeypatch):
    calls = []

    def provider(settings, messages, **kwargs):
        calls.append(deepcopy(messages))
        reply = valid_reply(messages)
        if len(calls) < 4:
            reply["overview"] = [999]
        return reply

    monkeypatch.setattr(publication, "complete_json", provider)
    outcomes = {}
    selections = publication._choose(config(tmp_path), [project()], outcomes=outcomes)
    assert len(calls) == 4
    assert selections["P"]["overview"] == [0]
    assert outcomes["P"]["status"] == "generated"
    assert outcomes["P"]["attempts"] == 4
    feedback = json.loads(calls[1][-1]["content"])
    assert "overview" in feedback["校验错误"]
    assert json.loads(feedback["上次失败内容"])["overview"] == [999]
    receipt = diagnostic(tmp_path)
    assert len(receipt["failures"]) == 3
    assert json.loads(receipt["failures"][0]["rejected"])["overview"] == [999]
    assert receipt["status"] == "generated"


def test_exhaustion_reuses_old_prose_only_when_current_facts_validate(tmp_path, monkeypatch):
    monkeypatch.setattr(publication, "complete_json", lambda settings, messages, **kwargs: valid_reply(messages))
    cfg = config(tmp_path)
    old = publication._choose(cfg, [project()])
    cache = next((tmp_path / "project-card-reading-choices").glob("*.json"))
    saved = cache.read_bytes()
    calls = []

    def fails(*args, **kwargs):
        calls.append(True)
        raise ValueError("model temporarily unavailable")

    monkeypatch.setattr(publication, "complete_json", fails)
    cfg["project_cards"]["force_selection"] = True
    outcomes = {}
    selection = publication._choose(cfg, [project()], previous=old, outcomes=outcomes)
    assert len(calls) == 4
    assert outcomes["P"]["status"] == "previous"
    assert selection["P"]["article"] == old["P"]["article"]
    assert cache.read_bytes() == saved
    changed = project()
    changed["overview"] = "检查新的语音任务。"
    outcomes = {}
    selection = publication._choose(cfg, [changed], previous=old, outcomes=outcomes)
    assert len(calls) == 8
    assert outcomes["P"]["status"] == "source_only"
    assert "article" not in selection["P"]
    assert cache.read_bytes() == saved


def test_failed_project_does_not_block_success_or_create_success_cache(tmp_path, monkeypatch):
    calls = []

    def provider(settings, messages, **kwargs):
        pid = json.loads(messages[1]["content"])["project_id"]
        calls.append(pid)
        return valid_reply(messages) if pid == "GOOD" else {"overview": [999], "results": []}

    monkeypatch.setattr(publication, "complete_json", provider)
    cfg = config(tmp_path)
    outcomes = {}
    selections = publication._choose(cfg, [project("GOOD"), project("BAD")], outcomes=outcomes)
    assert outcomes["GOOD"]["status"] == "generated"
    assert outcomes["BAD"]["status"] == "source_only"
    assert "article" in selections["GOOD"] and "article" not in selections["BAD"]
    assert calls == ["GOOD", "BAD", "BAD", "BAD", "BAD"]
    assert len(list((tmp_path / "project-card-reading-choices").glob("*.json"))) == 1
    calls.clear()
    publication._choose(cfg, [project("GOOD"), project("BAD")])
    assert calls == ["BAD"] * 4
    cfg["project_cards"]["force_selection"] = True
    calls.clear()
    publication._choose(cfg, [project("GOOD"), project("BAD")])
    assert calls == ["GOOD", "BAD", "BAD", "BAD", "BAD"]


def test_missing_zero_reference_is_attached_without_changing_claim():
    facts = {"progress:0": "72个模型文件，12.2GB，迁入公司服务器。",
             "results:0": "7条输入在迁移前后最大绝对误差为0，输出一致。"}
    raw = {"article": {"overview": {"text": "迁移前后最大绝对误差为0，输出一致。",
                                    "fact_ids": ["progress:0"]}}}
    repaired = publication._repair_fact_references(raw, facts)
    item = repaired["article"]["overview"]
    assert item["text"] == raw["article"]["overview"]["text"]
    assert item["fact_ids"] == ["progress:0", "results:0"]
    assert raw["article"]["overview"]["fact_ids"] == ["progress:0"]
    evidence = publication._reading_evidence(repaired["article"], facts, namespace="article", max_refs=12)
    publication._validate_claim_text(item["text"], [e["quote"] for e in evidence["overview"]["evidence"]],
                                     "article.overview", max_numbers=16)


def test_reference_repair_cannot_relabel_migration_error_as_loss():
    facts = {"progress:0": "72个模型文件，12.2GB，迁入公司服务器。",
             "results:0": "7条输入在迁移前后最大绝对误差为0，输出一致。"}
    raw = {"abstract": {"text": "迁移前后输出一致，训练loss为0。", "fact_ids": ["progress:0"]}}
    repaired = publication._repair_fact_references(raw, facts)
    item = publication._reading_evidence({"summary": repaired["abstract"]}, facts,
                                         namespace="abstract", max_refs=12)["summary"]
    with pytest.raises(ValueError, match="指标.*不匹配|原文以外的数字"):
        publication._validate_abstract(item, facts)


def test_configuration_error_never_becomes_a_source_only_success(tmp_path, monkeypatch):
    calls = []

    def unavailable(*args, **kwargs):
        calls.append(True)
        raise ModelUnavailable("missing credential")

    monkeypatch.setattr(publication, "complete_json", unavailable)
    with pytest.raises(ModelUnavailable):
        publication._choose(config(tmp_path), [project()])
    assert len(calls) == 1
    assert not (tmp_path / "project-card-reading-choices").exists()


def test_article_only_response_gets_empty_legacy_selectors():
    facts = {'overview:0': '比较声音中的风险线索。'}
    raw = {'abstract': {'text': facts['overview:0'], 'fact_ids': ['overview:0']},
           'article': {'overview': {'text': facts['overview:0'], 'fact_ids': ['overview:0']}}}
    fixed = publication._repair_fact_references(raw, facts)
    assert fixed['overview'] == [] and fixed['results'] == []
    assert fixed['abstract'] == raw['abstract']
