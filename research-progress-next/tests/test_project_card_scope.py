"""Whole-project sources must reach prose without losing measurement context."""
from copy import deepcopy
import json

import pytest

from research_weekly import project_card_edition as publication


def project():
    return {
        "id": "P", "name": "声音评估", "stage": "探索",
        "overview": "迁移后比较原有模型输出。", "results": ["迁移核对已经完成。"],
        "experiments": [],
        "research_context": [{"text": "通过日常录音评估声音中的风险信号，比较不同声音特征的判断能力。",
                              "source": {"path": "/data/private/project/README.md", "sha256": "a" * 64}}],
        "training_evidence": [{"text": "历史候选模型在验证集上的平衡准确率为0.84387；不能作为独立测试结论。",
                               "source": {"path": "/data/private/run/metrics.json"}}],
    }


def payload(value):
    overview, results = publication._candidates(value)
    return {"overview": overview, "results": results,
            "facts": publication._reading_facts(value, overview, results)}


def reply(data):
    facts = data["facts"]
    return {
        "overview": [], "results": [],
        "abstract": {"text": facts["research_context:0"], "fact_ids": ["research_context:0"]},
        "article": {
            "overview": {"text": facts["research_context:0"], "fact_ids": ["research_context:0"]},
            "progress": {"text": "历史候选模型在验证集上的平衡准确率为0.844，尚不能作为独立测试结论。",
                         "fact_ids": ["training_evidence:0"]},
            "key_data": {"text": "历史验证集的平衡准确率为0.844，尚不能作为独立测试结论。",
                         "fact_ids": ["training_evidence:0"]},
        },
    }


def test_whole_project_sources_precede_activity_and_exclude_private_metadata():
    data = payload(project())
    assert list(data["facts"])[:2] == ["research_context:0", "training_evidence:0"]
    assert "历史候选模型" in data["facts"]["training_evidence:0"]
    assert "验证集" in data["facts"]["training_evidence:0"]
    assert "/data/private" not in json.dumps(data, ensure_ascii=False)
    assert "sha256" not in json.dumps(data)
    value = project()
    value["research_context"] = ["研究声音中的风险信号。"]
    assert payload(value)["facts"]["research_context:0"] == value["research_context"][0]


def test_registered_background_is_required_in_both_summary_and_introduction():
    data = payload(project())
    clean = reply(data)
    assert publication._validate_selection(clean, data)["article"]["key_data"]["evidence"][0]["fact_id"] == "training_evidence:0"
    for field in ("abstract", "overview"):
        bad = deepcopy(clean)
        target = bad if field == "abstract" else bad["article"]
        target[field] = {"text": data["facts"]["overview:0"], "fact_ids": ["overview:0"]}
        with pytest.raises(ValueError, match="整个项目.*research_context"):
            publication._validate_selection(bad, data)


def test_actual_training_record_requires_short_grounded_result_overview():
    data = payload(project())
    bad = reply(data)
    del bad["article"]["key_data"]
    with pytest.raises(ValueError, match="缺少.*key_data"):
        publication._validate_selection(bad, data)
    bad["article"]["key_data"] = {"text": "迁移核对已经完成。", "fact_ids": ["results:0"]}
    with pytest.raises(ValueError, match="须引用 training_evidence"):
        publication._validate_selection(bad, data)


def test_activity_only_response_is_retried_with_whole_project_feedback(tmp_path, monkeypatch):
    calls = []

    def provider(settings, messages, **kwargs):
        calls.append(deepcopy(messages))
        data = json.loads(messages[1]["content"])
        output = reply(data)
        if len(calls) == 1:
            output["article"]["overview"] = {"text": data["facts"]["overview:0"], "fact_ids": ["overview:0"]}
        return output

    monkeypatch.setattr(publication, "complete_json", provider)
    cfg = {"roots": {"state": tmp_path}, "summary": {"model": "test"}, "project_cards": {"workers": 1}}
    outcomes = {}
    result = publication._choose(cfg, [project()], outcomes=outcomes)
    assert len(calls) == 2
    assert "research_context" in json.loads(calls[1][-1]["content"])["校验错误"]
    assert outcomes["P"]["status"] == "generated" and outcomes["P"]["attempts"] == 2
    assert result["P"]["article"]["overview"]["text"] == project()["research_context"][0]["text"]
