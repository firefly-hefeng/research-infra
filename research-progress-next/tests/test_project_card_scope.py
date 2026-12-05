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


@pytest.mark.parametrize("field", ["abstract", "overview"])
def test_effect_summary_rejects_engineering_when_it_still_dominates(field):
    data = payload(project())
    selected = publication._validate_selection(reply(data), data)
    target = selected if field == "abstract" else selected["article"]
    target[field]["text"] = "迁移后的环境保留了原有模型输出，构造输入的结果逐位一致。模型部署后已经完成了接口联调与工程验收，文件全部核验通过。"
    with pytest.raises(ValueError, match="全文仍以工程验收为主"):
        publication._validate_project_focus(selected, data["facts"])


def test_brief_engineering_note_or_technical_opening_does_not_block_valid_model_result():
    data = payload(project())
    selected = publication._validate_selection(reply(data), data)
    selected["abstract"]["text"] = "项目接收录音，输出风险二分类判断。历史验证集平衡准确率为0.844，结果尚不能作为独立测试结论。模型已部署。"
    selected["article"]["overview"]["text"] = "项目接收录音，输出风险二分类判断。历史验证集平衡准确率为0.844，结果尚不能作为独立测试结论。"
    selected["article"]["progress"]["text"] = "模型已部署。历史验证集平衡准确率为0.844，结果尚不能作为独立测试结论。"
    publication._validate_project_focus(selected, data["facts"])


def test_key_data_does_not_mix_engineering_counts_with_model_metrics():
    data = payload(project())
    selected = publication._validate_selection(reply(data), data)
    selected["article"]["key_data"]["text"] += "迁移一致性验证的最大误差为0。"
    with pytest.raises(ValueError, match="主要结果不要混入"):
        publication._validate_project_focus(selected, data["facts"])


def test_unknown_prior_validation_is_not_implied_by_revalidation_wording():
    data = payload(project())
    selected = publication._validate_selection(reply(data), data)
    selected["article"]["progress"]["text"] += "临床效果尚未重新验证。"
    with pytest.raises(ValueError, match="暗示此前已有临床验证"):
        publication._validate_project_focus(selected, data["facts"])


def test_ba_explanation_is_editorial_guidance_not_a_reason_to_discard_valid_values():
    data = payload(project())
    selected = publication._validate_selection(reply(data), data)
    data["facts"]["training_evidence:0"] += "BA是健康组和风险组各自判断正确比例的平均值。"
    publication._validate_project_focus(selected, data["facts"])


def test_explicit_not_independent_validation_is_recognized_as_a_qualification():
    quote = "历史候选模型结果；不能视为未暴露数据上的独立验证。"
    for text in ("这些是历史候选结果，不是独立新中心验证。", "这些结果并非独立验证。", "这是非独立验证的结果。"):
        publication._validate_claim_text(text, [quote], "article.key_data", max_numbers=8)


def test_engineering_only_projects_keep_their_actual_scope():
    value = project()
    del value["training_evidence"]
    data = payload(value)
    selected = {"abstract": {"text": "本项目验证模型迁移前后的判断是否一致。"}, "article": {}}
    publication._validate_project_focus(selected, data["facts"])


def test_numeric_fact_reference_feedback_identifies_type_and_real_examples():
    facts = {"research_context:0": "项目的实际问题。", "training_evidence:0": "真实训练记录。"}
    with pytest.raises(ValueError) as caught:
        publication._reading_evidence({"overview": {"text": "正文不应出现在错误消息中。", "fact_ids": [1, 2, 11]}},
                                      facts, namespace="article", max_refs=12)
    message = str(caught.value)
    assert "第1项=1(int)" in message and "数字下标仅用于外层overview/results" in message
    assert '"research_context:0"' in message and '"training_evidence:0"' in message
    assert "正文不应出现在错误消息中" not in message
    assert "项目的实际问题" not in message
    assert len(message) < 2000


def test_unknown_duplicate_and_oversized_reference_feedback_is_bounded():
    facts = {"research_context:0": "项目的实际问题。"}
    ids = ["research_context:0", "research_context:0", "wrong:3", "x" * 5000]
    with pytest.raises(ValueError) as caught:
        publication._reading_evidence({"overview": {"text": "正文", "fact_ids": ids}}, facts, max_refs=2)
    message = str(caught.value)
    assert "收到4项" in message and '重复=["research_context:0"]' in message
    assert '不存在=["wrong:3"' in message
    assert len(message) < 2000
    with pytest.raises(ValueError, match="收到str，必须是列表"):
        publication._reading_evidence({"overview": {"text": "正文", "fact_ids": "research_context:0"}}, facts)
