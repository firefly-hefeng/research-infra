"""Numeric presentation may vary; scientific claims may not."""
import re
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


@pytest.mark.parametrize('phrase', ['下降6.30个百分点', '降低了6.30个百分点',
                                   '减少约6.30 pp', '下降了大约6.3个百分点'])
def test_decrease_magnitude_preserves_negative_percentage_point_change(phrase):
    validate(f'置零空间输入后，全对率{phrase}。',
             '合成域置零使S2/GS2下降（-7.07pp/-6.30pp，GS2区间[-7.60,-5.03]）。')


def test_decrease_magnitude_in_source_can_support_signed_change():
    validate('全对率差值为-6.30个百分点。', '全对率下降6.30个百分点。')


@pytest.mark.parametrize('claim', ['全对率提高6.30个百分点。', '全对率差值为6.30个百分点。',
                                   '全对率下降至6.30个百分点。'])
def test_negative_change_is_not_positive_gain_or_final_level(claim):
    with pytest.raises(ValueError, match='数值符号.*6.30'):
        validate(claim, '全对率差值为-6.30个百分点。')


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


def test_chinese_counts_ground_s20_and_bundle_summaries():
    validate("7条构造输入的最大误差为0。", "七条构造输入的最大误差为0。")
    validate("6包与5模块通过检查。", "六包与五模块通过检查。")
    validate("完成12项检查。", "完成十二项检查。")
    assert publication._measured_numbers("同一批录音和一条验证思路，双编码器Whisper。") == []
    with pytest.raises(ValueError, match="原文以外的数字"):
        validate("8条构造输入。", "七条构造输入。")


def test_confusion_matrix_counts_need_no_whitespace():
    source = "TP69/FN79/TN33/FP3；该子集参与校准，不能视为独立外部测试。"
    validate("漏掉79条阳性录音，该子集参与校准。", source)
    assert publication._measured_numbers("TP69/FN79/TN33/FP3", signed=True) == ["69", "79", "33", "3"]


@pytest.mark.parametrize("separator", ["-", "–", "—", " - "])
def test_interval_dash_is_not_a_negative_endpoint(separator):
    validate(f"区间0.11498{separator}0.12551。", "区间[0.11498,0.12551]。")
    validate("区间[0.11498,0.12551]。", f"区间0.11498{separator}0.12551。")


@pytest.mark.parametrize("source", ["增益=-0.0105。", "区间[-0.0105,-0.0205]。", "delta-0.0105。"])
def test_negative_sign_still_cannot_disappear(source):
    with pytest.raises(ValueError, match="数值符号"):
        validate("增益为0.0105。", source)


def test_questionnaire_id_is_not_a_negative_count():
    assert publication._measured_numbers("PHQ-9；增益=-0.2", signed=True) == ["9", "-0.2"]


@pytest.mark.parametrize("text,source", [
    ("共2065条录音。", "共2,065条录音。"),
    ("共2,065条录音。", "共2065条录音。"),
    ("总值为12345.67。", "总值为12,345.67。"),
    ("总值为1234567。", "总值为1,234,567。"),
    ("差值为-2065。", "差值为-2,065。"),
])
def test_thousands_separator_preserves_numeric_value(text, source):
    validate(text, source)


@pytest.mark.parametrize("source,expected", [
    ("列表1,2,3。", ["1", "2", "3"]),
    ("区间[0,1]。", ["0", "1"]),
    ("值[1,234,5]。", ["1", "234", "5"]),
    ("值12,34。", ["12", "34"]),
    ("值1234,567。", ["1234", "567"]),
])
def test_lists_and_invalid_groups_are_not_thousands(source, expected):
    assert publication._measured_numbers(source) == expected


def test_repeated_sourced_numbers_count_once_for_readability_budget():
    from research_weekly.project_card_edition import _validate_claim_text
    _validate_claim_text('结果0.5，复核仍为0.5。', ['结果0.5，复核仍为0.5。'], 'abstract', max_numbers=1)


def test_whisper_name_does_not_prove_transcription_was_used():
    from research_weekly.project_card_edition import _validate_claim_text
    with pytest.raises(ValueError, match='不能由 Whisper'):
        _validate_claim_text('加入自动转写文字改善分类效果。', ['Whisper + 声学特征改善分类效果。'], 'abstract', max_numbers=12)
    _validate_claim_text('加入语音转写文本改善分类效果。', ['加入语音转写文本改善分类效果。'], 'abstract', max_numbers=12)


def test_adjacent_baseline_inherits_explicit_metric_without_relabelling():
    from research_weekly.project_card_edition import _validate_quantitative_claims
    _validate_quantitative_claims('可变融合MAE为3.694，固定融合MAE为3.812。',
                                 ['可变融合的MAE为3.694，固定融合为3.812。'], 'abstract')
    with pytest.raises(ValueError, match='指标名称'):
        _validate_quantitative_claims('基线准确率为0.3。', ['准确率为0.8，基线loss为0.3。'], 'abstract')


@pytest.mark.parametrize('phrase', ['从0.540升至0.607', '由0.540提高到0.607',
                                   '从0.607降至0.540', '由0.607降低至0.540'])
def test_metric_transition_keeps_both_sourced_endpoints(phrase):
    source = f'新独立队列宏AUC{phrase}（Δ+0.067，CI [-0.0105,0.1699]），增益区间跨零。'
    publication._validate_quantitative_claims('新独立队列宏AUC为0.607，基线AUC为0.540。',
                                              [source], 'article.overview')
    publication._validate_quantitative_claims(f'新独立队列宏AUC{phrase}。',
                                              [source], 'article.overview')


@pytest.mark.parametrize('value', ['0.067', '-0.0105', '0.1699'])
def test_metric_transition_does_not_absorb_delta_or_interval(value):
    source = '新队列宏AUC从0.540升至0.607（Δ+0.067，CI [-0.0105,0.1699]）。'
    with pytest.raises(ValueError, match=rf'指标=AUC，未匹配数值=.*{re.escape(value)}'):
        publication._validate_quantitative_claims(f'新队列宏AUC为{value}。', [source], 'article.overview')


def test_metric_transition_does_not_cross_other_metric_and_validates_generated_endpoints():
    with pytest.raises(ValueError, match='指标=AUC，未匹配数值=.*0.607'):
        publication._validate_quantitative_claims('AUC为0.607。',
                                                  ['AUC从0.540变化，loss降至0.607。'], 'article.overview')
    with pytest.raises(ValueError, match='指标=AUC，未匹配数值=.*0.9'):
        publication._validate_quantitative_claims('AUC从0.540升至0.9。',
                                                  ['AUC从0.540升至0.607，loss为0.9。'], 'article.overview')


def test_ordinary_chinese_prose_does_not_join_model_version_numbers():
    from research_weekly.project_card_edition import _measured_numbers
    assert '72' not in _measured_numbers('Pengi A7两个编码器组合输出。')


def test_denied_significance_is_a_valid_limitation():
    from research_weekly.project_card_edition import _validate_quantitative_claims
    source = ['两个方法的数值不同，但缺少差值的配对区间。']
    _validate_quantitative_claims('不能宣称统计显著。', source, 'article.progress')
    with pytest.raises(ValueError, match='显著'):
        _validate_quantitative_claims('不能宣称统计显著，但显著优于基线。', source, 'article.progress')


def test_project_ids_are_not_measurements_but_confusion_counts_are():
    from research_weekly.project_card_edition import _measured_numbers, _validate_quantitative_claims
    assert _measured_numbers('AD-A7与S20比较，TP69/FN79/TN33/FP3。', signed=True) == ['69', '79', '33', '3']
    _validate_quantitative_claims('AUC为0.79317，没有与S20的成对比较。', ['AUC为0.79317。'], 'evaluation.summary')


def test_model_suffix_does_not_erase_following_negative_change():
    source = 'Qwen2-Audio +1.35 pp [0.15,2.50]；Phi-4 −1.90 pp [−3.10,−0.75]。'
    validate('Phi-4下降1.90个百分点。', source)
    assert '-1.90' in publication._measured_numbers(source, signed=True)
    with pytest.raises(ValueError, match='数值符号'):
        validate('Phi-4提高1.90个百分点。', source)


def test_single_metric_slash_values_keep_all_adjacent_values():
    source = '来源外宏 AUC 0.7660 / 0.7677 / 0.7523；差值-0.0137，区间[-0.0341,0.0050]。'
    validate('来源外宏AUC为0.7523。', source)
    for value in ('-0.0137', '-0.0341', '0.0050'):
        with pytest.raises(ValueError, match='指标=AUC'):
            publication._validate_quantitative_claims(f'AUC为{value}。', [source], 'article.progress')


@pytest.mark.parametrize('claim', ['MAE为7.806，RMSE为10.459。', 'MAE/RMSE为7.806/10.459。'])
def test_parallel_metric_and_value_lists_align_by_position(claim):
    validate(claim, 'MAE/RMSE分别为7.805623/10.459。')


@pytest.mark.parametrize('claim', ['MAE为10.459。', 'RMSE为7.806。', 'MAE/RMSE为10.459/7.806。'])
def test_parallel_metric_lists_cannot_swap_labels(claim):
    with pytest.raises(ValueError, match='指标名称'):
        validate(claim, 'MAE/RMSE分别为7.805623/10.459。')


def test_parallel_claim_requires_one_value_per_metric():
    with pytest.raises(ValueError, match='数量不一致'):
        validate('MAE/RMSE为7.806/10.459/0.619。', 'MAE为7.805623，RMSE为10.459，秩相关0.619。')


def test_explicit_metric_subgroup_list_supports_rounded_values():
    source = '整体 MAE 7.805623；保留 7.438903；暂缓 10.896552。'
    validate('保留样本MAE为7.439；暂缓样本MAE为10.897。', source)


@pytest.mark.parametrize('source', [
    '整体 MAE 7.805623；RMSE为10.459；暂缓 10.896552。',
    '全体 MAE 7.806、RMSE 10.459；保留样本与暂缓样本的误差分别为7.439和10.897。',
])
def test_generic_or_other_metric_errors_cannot_be_borrowed_as_mae(source):
    with pytest.raises(ValueError, match='指标=MAE'):
        publication._validate_quantitative_claims('暂缓样本MAE为10.897。', [source], 'article.key_data')


def test_adjacent_named_baseline_shares_explicit_metric():
    source = '中文EATD完整LLM AUC 0.863，高于原Whisper基线0.659，配对AUC差值95%区间为[0.024,0.403]。'
    validate('完整模型AUC 0.863，基线0.659。', source)


def test_named_baseline_cannot_cross_metrics_sentences_or_take_interval_values():
    for source in ('AUC 0.863，高于原Whisper基线loss 0.659。',
                   'AUC 0.863。高于原Whisper基线0.659。',
                   'AUC 0.863，高于原Whisper基线0.7，区间[0.659,0.8]。',
                   'AUC 0.863，低于loss基线0.659。'):
        with pytest.raises(ValueError, match='指标=AUC'):
            publication._validate_quantitative_claims('基线AUC为0.659。', [source], 'article.key_data')
