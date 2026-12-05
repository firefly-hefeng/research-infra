"""Numeric presentation may vary; scientific claims may not."""
import pytest

from research_weekly import project_card_edition as publication


def validate(text, source):
    publication._validate_claim_text(text, [source], "abstract", max_numbers=16)
    publication._validate_quantitative_claims(text, [source], "abstract")


@pytest.mark.parametrize("text,source", [
    ("训练loss为0.0。", "训练loss=0。"),
    ("AUC为0.793。", "AUC=0.79317。"),
    ("AUC为.793。", "AUC=.79317。"),
    ("准确率为69.1 %。", "准确率=69.14%。"),
    ("准确率为69.14％。", "准确率=69.140%。"),
    ("增益区间[-0.011,0.170]，尚未独立验证。", "增益区间[-0.0105,+0.1699]，尚未独立验证。"),
    ("Macro-F1为0.69。", "Macro-F1=0.691。"),
])
def test_supported_presentation_changes(text, source):
    validate(text, source)


@pytest.mark.parametrize("text,source", [
    ("AUC为0.794。", "AUC=0.79317。"),
    ("AUC为79.3%。", "AUC=0.79317。"),
    ("准确率为69.1。", "准确率=69.14%。"),
    ("增益为0.011。", "增益=-0.0105。"),
    ("增益为0.0。", "增益=-0.0105。"),
    ("准确率为100.0%。", "准确率=99.96%。"),
    ("训练loss为0.0。", "迁移最大误差=0；没有训练loss。"),
    ("准确率为91.7%。", "敏感度=46.62%；特异度=91.67%。"),
])
def test_changed_claims_still_rejected(text, source):
    with pytest.raises(ValueError):
        validate(text, source)


def test_administrative_gap_does_not_require_missing_information_prose():
    validate("用同一批声音检查两个环境的输出。", "用同一批声音检查两个环境的输出；尚未关联到实验记录。")


def test_brief_clinical_qualification_preserved_without_a_checklist():
    source = "AUC为0.79317，该子集参与校准，不能视为独立外部测试。"
    validate("AUC为0.793；结果仅适用于参与校准的这批录音。", source)
    with pytest.raises(ValueError, match="遗漏原文的限制"):
        validate("AUC为0.793。", source)


def test_f1_name_is_not_a_source_for_value_one():
    with pytest.raises(ValueError, match="原文以外的数字"):
        validate("训练loss为1。", "Macro-F1为0.691。")
