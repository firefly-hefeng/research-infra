from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from research_weekly.project_evaluations import FILENAME, attach_evaluations, validate_snapshot


def payload():
    return {'revision': 'workbook-v1', 'projects': [
        {'id': 'P', 'overview': '声音识别项目', 'results': [
            '开发集准确率 78.48%，基线准确率 70.00%；loss 0.40。',
            '相同划分与评分脚本；AUC 0.79317；MAE 3.694；基线 MAE 3.812。',
            '验证 loss 3.9416153174；早期 loss 4.0656549927。',
            '仅核对 72 个模型文件，最大绝对误差 0。'],
         'experiments': [], 'metrics': [], 'methods': []},
        {'id': 'OTHER', 'overview': '', 'results': ['另一项目准确率 91.00%。'], 'experiments': [], 'metrics': []}
    ]}


def group():
    return dict(id='accuracy', title='整体识别准确率', metric='准确率', unit='%', higher_is_better=True,
                scope='开发集录音', dataset='内部语音数据', split='开发集', protocol='相同划分与评分脚本',
                comparison='same_protocol', values=[
                    dict(name='当前方案', value=78.48, role='project', approximate=False, source_value='78.48%'),
                    dict(name='固定基线', value=70, role='baseline', approximate=False, source_value='70.00%')],
                evidence=[dict(fact_id='results:0', quote=payload()['projects'][0]['results'][0])])


def reference():
    return dict(id='public', title='公开论文', method='声音与文本建模', dataset='另一数据集', split='官方测试集',
                metric='Accuracy', value=87.32, unit='%', protocol='论文协议', url='https://example.org/paper',
                published='2026-03-02', verified_at='2026-12-04', note='不同样本，仅作背景参考。', comparability='context_only')


def snapshot():
    return dict(schema_version=1, workbook_revision='workbook-v1', projects={
        'P': dict(schema_version=1, status='evaluated', summary='开发集有对照结果，独立测试仍待补充。',
                  groups=[group()], references=[reference()])})


def save(tmp_path, content):
    (tmp_path / FILENAME).write_text(json.dumps(content, ensure_ascii=False))
    return {'roots': {'state': tmp_path}}


def test_validate_and_attach_keep_original_raw_data_immutable(tmp_path):
    source, snap = payload(), snapshot()
    original, original_snap = deepcopy(source), deepcopy(snap)
    clean = validate_snapshot(snap, source)
    assert 'key_data' not in clean['projects']['P']  # Older snapshots retain their schema.
    assert clean == {**snap, 'projects': {'P': {**snap['projects']['P'], 'references': [
        {**reference(), 'allow_internal_ranking': False}]}}}
    cfg = save(tmp_path, snap)
    attached = attach_evaluations(cfg, source)
    assert attached['projects'][0]['evaluation']['groups'][0]['values'][1]['value'] == 70
    assert attached['projects'][1]['evaluation']['status'] == 'not_reported'
    assert attached['projects'][1]['evaluation']['groups'] == []
    attached['projects'][0]['results'].append('外部变动')
    attached['projects'][0]['evaluation']['groups'][0]['values'][0]['value'] = 0
    assert source == original and snap == original_snap


@pytest.mark.parametrize('value', [None, True, False, '78.48', float('nan'), float('inf'), -float('inf')])
def test_absent_boolean_and_nonfinite_values_are_not_measurements(value):
    snap = snapshot()
    snap['projects']['P']['groups'][0]['values'][0]['value'] = value
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


@pytest.mark.parametrize('change', ['wrong_revision', 'unknown_project', 'boolean_version', 'bad_quote', 'missing_fact', 'wrong_project'])
def test_snapshot_identity_and_quotations_fail_closed(tmp_path, change):
    snap = snapshot()
    if change == 'wrong_revision':
        snap['workbook_revision'] = 'old'
    elif change == 'unknown_project':
        snap['projects']['GHOST'] = snap['projects'].pop('P')
    elif change == 'boolean_version':
        snap['schema_version'] = True
    elif change == 'bad_quote':
        snap['projects']['P']['groups'][0]['evidence'][0]['quote'] = '开发集准确率 99.99%'
    elif change == 'missing_fact':
        snap['projects']['P']['groups'][0]['evidence'][0]['fact_id'] = 'results:90'
    else:
        snap['projects']['OTHER'] = snap['projects'].pop('P')
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())
    attached = attach_evaluations(save(tmp_path, snap), payload())
    if change == 'wrong_revision':
        evaluation = attached['projects'][0]['evaluation']
        assert evaluation['source_revalidated'] is True
        assert evaluation['source_workbook_revision'] == 'old'
        assert evaluation['groups'] == snap['projects']['P']['groups']
        assert attached['projects'][1]['evaluation']['status'] == 'not_reported'
        return
    assert all(p['evaluation']['groups'] == [] and p['evaluation']['references'] == [] for p in attached['projects'])
    assert '未通过核对' in attached['projects'][0]['evaluation']['summary']


def test_counts_cannot_be_relabelled_as_loss_or_accuracy():
    for metric, unit, value, source_value in [('loss', '', 0, '0'), ('准确率', '%', 72, '72%'), ('loss', '', 72, '72')]:
        snap = snapshot()
        g = snap['projects']['P']['groups'][0]
        g.update(metric=metric, unit=unit, comparison='single_result',
                 values=[dict(name='当前方案', role='project', value=value, approximate=False, source_value=source_value)],
                 evidence=[dict(fact_id='results:3', quote=payload()['projects'][0]['results'][3])])
        with pytest.raises(ValueError, match='数值与指标名称'):
            validate_snapshot(snap, payload())


def test_other_metric_with_same_number_and_changed_sign_are_rejected():
    snap = snapshot()
    g = snap['projects']['P']['groups'][0]
    g.update(metric='AUC', unit='', comparison='single_result',
             values=[dict(name='当前方案', value=3.694, role='project', approximate=False)],
             evidence=[dict(fact_id='results:1', quote=payload()['projects'][0]['results'][1])])
    with pytest.raises(ValueError, match='数值与指标名称'):
        validate_snapshot(snap, payload())
    g['values'][0]['value'] = -0.79317
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


def test_loss_precision_and_exact_source_format_survive():
    snap = snapshot()
    g = snap['projects']['P']['groups'][0]
    g.update(metric='loss', unit='', higher_is_better=False,
             values=[dict(name='当前方案', value=3.9416153174, role='project', approximate=False),
                     dict(name='早期方案', value=4.0656549927, role='baseline', approximate=False)],
             evidence=[dict(fact_id='results:2', quote=payload()['projects'][0]['results'][2])])
    clean = validate_snapshot(snap, payload())
    assert clean['projects']['P']['groups'][0]['values'][0]['value'] == 3.9416153174
    g['values'][0]['value'] = 3.94
    g['values'][0]['approximate'] = True
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


@pytest.mark.parametrize('change', ['missing_baseline', 'no_protocol', 'single_with_baseline', 'public_as_baseline'])
def test_internal_comparisons_require_both_arms_and_protocol(change):
    snap = snapshot()
    g = snap['projects']['P']['groups'][0]
    if change == 'missing_baseline':
        g['values'] = g['values'][:1]
    elif change == 'no_protocol':
        g['protocol'] = ' '
    elif change == 'single_with_baseline':
        g['comparison'] = 'single_result'
    else:
        g['values'][1]['url'] = 'https://example.org/paper'
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


@pytest.mark.parametrize('change', ['rank', 'role', 'http', 'javascript', 'credentials', 'nan'])
def test_external_references_cannot_enter_ranking_or_use_unsafe_links(change):
    snap = snapshot()
    ref = snap['projects']['P']['references'][0]
    if change == 'rank':
        ref['comparability'] = 'same_protocol'
    elif change == 'role':
        ref['role'] = 'baseline'
    elif change == 'http':
        ref['url'] = 'http://example.org'
    elif change == 'javascript':
        ref['url'] = 'javascript:alert(1)'
    elif change == 'credentials':
        ref['url'] = 'https://secret@example.org'
    else:
        ref['value'] = float('nan')
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


def test_summary_does_not_invent_loss_or_accuracy():
    snap = snapshot()
    snap['projects']['P']['summary'] = '准确率为99%，loss为0。'
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


@pytest.mark.parametrize('engineering', [False, True])
def test_optional_key_data_preserves_original_prose_and_raw_fact_evidence(tmp_path, engineering):
    source, snap = payload(), snapshot()
    source['projects'][0]['article'] = {'overview': {'text': '保留原介绍全文。'},
                                      'progress': {'text': '保留当前进展全文。'},
                                      'next_step': {'text': '保留后续计划全文。'}}
    entry = snap['projects']['P']
    if engineering:
        entry.update(status='engineering_only', summary='当前只有迁移核对，效果尚待验证。', groups=[])
        text, index = '尚未登记模型准确率、AUC及训练loss，整体效果仍待验证。', 3
    else:
        text, index = '开发集准确率为 78.48%，基线准确率为 70.00%，loss 为 0.40；独立测试尚待补充。', 0
    key_data = dict(text=text, evidence=[dict(fact_id=f'results:{index}', quote=source['projects'][0]['results'][index])])
    entry['key_data'] = deepcopy(key_data)
    original, original_snapshot = deepcopy(source), deepcopy(snap)
    clean = validate_snapshot(snap, source)
    assert clean['projects']['P']['key_data'] == key_data
    attached = attach_evaluations(save(tmp_path, snap), source)
    assert attached['projects'][0]['evaluation']['key_data'] == key_data
    assert attached['projects'][0]['article'] == original['projects'][0]['article']
    attached['projects'][0]['evaluation']['key_data']['evidence'][0]['quote'] = '外部修改'
    assert source == original and snap == original_snapshot


@pytest.mark.parametrize('key_data', [
    None, {}, {'text': '已有记录。'}, {'text': '已有记录。', 'evidence': [], 'extra': '不接收未知字段'},
    {'text': '', 'evidence': []}, {'text': '   ', 'evidence': []}, {'text': 72, 'evidence': []},
    {'text': '甲' * 221, 'evidence': []},
    {'text': '已有记录。', 'evidence': []},
    {'text': '准确率为 91.00%。', 'evidence': [{'fact_id': 'results:0', 'quote': '另一项目准确率 91.00%。'}]},
    {'text': '已有记录。', 'evidence': [{'fact_id': 'results:99', 'quote': '不存在的原始依据。'}]},
])
def test_key_data_requires_short_text_and_this_projects_original_evidence(key_data):
    snap = snapshot()
    snap['projects']['P']['key_data'] = key_data
    with pytest.raises(ValueError, match='key_data'):
        validate_snapshot(snap, payload())


@pytest.mark.parametrize('text,index', [
    ('开发集准确率为 99.99%。', 0),  # Fabricated value.
    ('开发集准确率为 78.48%。loss 为 70.00%。', 0),  # Existing number, different metric.
    ('仅核对 72 个模型文件，准确率为 0。', 3),  # Migration zero is not accuracy.
    ('仅核对 72 个模型文件，loss 为 0。', 3),
    ('准确率为 78.48，基线准确率为 70.00%。', 0),  # Dropped percent unit.
])
def test_key_data_rejects_fabricated_numbers_and_relabelled_metrics(text, index):
    snap, source = snapshot(), payload()
    snap['projects']['P']['key_data'] = dict(text=text, evidence=[
        dict(fact_id=f'results:{index}', quote=source['projects'][0]['results'][index])])
    with pytest.raises(ValueError, match='key_data'):
        validate_snapshot(snap, source)


def test_key_data_accepts_a_small_number_budget_overrun_when_every_measurement_is_grounded():
    snap, source = snapshot(), payload()
    text = '开发集准确率为 78.48%，基线准确率为 70.00%，loss 为 0.40；78.48%、70.00%、0.40、78.48%。'
    snap['projects']['P']['key_data'] = dict(text=text, evidence=[
        dict(fact_id='results:0', quote=source['projects'][0]['results'][0])])
    assert validate_snapshot(snap, source)['projects']['P']['key_data']['text'] == text


def test_optional_key_data_does_not_relax_required_or_unknown_evaluation_fields():
    snap = snapshot()
    for change in ('missing', 'unknown'):
        candidate = deepcopy(snap)
        if change == 'missing':
            del candidate['projects']['P']['summary']
        else:
            candidate['projects']['P']['free_text'] = '不接收未经核对的额外正文'
        with pytest.raises(ValueError, match='评估结构'):
            validate_snapshot(candidate, payload())


@pytest.mark.parametrize('status,text', [
    ('engineering_only', '核对72个模型文件，最大绝对误差为0。'),
    ('engineering_only', '完成72项接口测试。'),
    ('not_reported', '设计目标为512维表征。'),
    ('evaluated', '开发集准确率78.48%，文件体积12.2GB。'),
])
def test_key_data_cannot_replace_training_and_evaluation_with_engineering_quantities(status, text):
    snap, source = snapshot(), payload()
    source['projects'][0]['results'].append(text)
    entry = snap['projects']['P']
    entry['status'] = status
    if status != 'evaluated':
        entry.update(groups=[], summary='整体效果尚待验证。')
    entry['key_data'] = dict(text=text, evidence=[dict(fact_id='results:4', quote=text)])
    with pytest.raises(ValueError, match='key_data'):
        validate_snapshot(snap, source)


def test_missing_invalid_and_duplicate_json_do_not_break_cards(tmp_path):
    cfg = {'roots': {'state': tmp_path}}
    assert attach_evaluations(cfg, payload())['projects'][0]['evaluation']['status'] == 'not_reported'
    for text in ('{', '{"schema_version":1,"schema_version":1}', 'null'):
        (tmp_path / FILENAME).write_text(text)
        assert attach_evaluations(cfg, payload())['projects'][0]['evaluation']['groups'] == []


def test_engineering_only_and_unreported_are_explicit():
    snap = snapshot()
    entry = snap['projects']['P']
    entry.update(status='engineering_only', summary='当前只有工程核验，未报告识别性能。', groups=[])
    assert validate_snapshot(snap, payload())['projects']['P']['status'] == 'engineering_only'
    entry.update(status='not_reported', groups=[group()])
    with pytest.raises(ValueError):
        validate_snapshot(snap, payload())


def test_cli_validates_before_atomic_publication(tmp_path):
    cards, incoming, target = [tmp_path / name for name in ('cards.json', 'input.json', 'output.json')]
    cards.write_text(json.dumps(payload()))
    incoming.write_text(json.dumps(snapshot()))
    command = [sys.executable, '-m', 'research_weekly.project_evaluations', '--cards', str(cards),
               '--input', str(incoming), '--output', str(target)]
    result = subprocess.run(command, cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    previous = target.read_bytes()
    bad = snapshot(); bad['workbook_revision'] = 'stale'
    incoming.write_text(json.dumps(bad))
    result = subprocess.run(command, cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert result.returncode != 0 and target.read_bytes() == previous


@pytest.mark.parametrize('metric,unit,value,quote', [
    ('CER', '%', 8, '一批精标转写CER≈8%；样本量未登记。'),
    ('打断召回率', '%', 90.04, 'INT 召回 90.04%；FPR 18.50%。'),
    ('四维等权均分', '分', 4.5417, '四维均分为 4.5417，原模型为 4.0208。'),
    ('不限时正确数', '题', 174, '不限时正确率从 174/308 降至 120/308。'),
    ('AUC', '', 0.79, '开发集AUC=0.79，样本量未登记。'),
])
def test_semantic_aliases_keep_raw_values(metric, unit, value, quote):
    source, snap = payload(), snapshot()
    source['projects'][0]['progress'] = quote
    g = snap['projects']['P']['groups'][0]
    g.update(metric=metric, unit=unit, comparison='single_result',
             values=[dict(name='当前方案', value=value, role='project', approximate=metric == 'CER')],
             evidence=[dict(fact_id='progress:0', quote=quote)])
    assert validate_snapshot(snap, source)['projects']['P']['groups'][0]['values'][0]['value'] == value


def test_count_denominator_and_percentage_conversion_are_rejected():
    source, snap = payload(), snapshot()
    source['projects'][0]['results'][0] = '不限时正确率从 174/308 降至 120/308。'
    g = snap['projects']['P']['groups'][0]
    g.update(metric='不限时正确数', unit='题', comparison='single_result',
             values=[dict(name='当前方案', value=308, role='project', approximate=False)],
             evidence=[dict(fact_id='results:0', quote=source['projects'][0]['results'][0])])
    with pytest.raises(ValueError):
        validate_snapshot(snap, source)
    source['projects'][0]['results'][0] = '准确率 0.7848。'
    g.update(metric='准确率', unit='%', values=[dict(name='当前方案', value=78.48, role='project', approximate=False,
              source_value='0.7848')], evidence=[dict(fact_id='results:0', quote=source['projects'][0]['results'][0])])
    with pytest.raises(ValueError):
        validate_snapshot(snap, source)


def test_endpoint_attaches_before_prose_changes_fact_order(tmp_path, monkeypatch):
    from flask import Flask
    from research_weekly import project_cards, project_card_edition, project_storage
    source = payload()
    monkeypatch.setattr(project_cards, 'current_edition', lambda: (source, {}))
    def rewrite(cfg, data):
        # This deliberately breaks the raw results:0 position. Validation must
        # already have happened, and attaching must not mutate the cached input.
        assert data['projects'][0]['evaluation']['groups'][0]['metric'] == '准确率'
        data['projects'][0]['results'] = ['经正文选择器重排后的另一条事实']
        return data
    monkeypatch.setattr(project_card_edition, 'apply_edition', rewrite)
    monkeypatch.setattr(project_storage, 'attach_storage', lambda state, data: data)
    app = Flask(__name__)
    app.config['RESEARCH'] = save(tmp_path, snapshot())
    app.register_blueprint(project_cards.blueprint)
    response = app.test_client().get('/api/team/project-cards')
    assert response.status_code == 200
    assert response.json['projects'][0]['evaluation']['groups'][0]['values'][0]['value'] == 78.48
    assert source == payload()


def overview_snapshot():
    """Several distinct metrics measured for one declared evaluation context."""
    source, snap = payload(), snapshot()
    for ident, metric, value, index in (
            ('auc', 'AUC', .79317, 1), ('loss', 'loss', .40, 0),
            ('mae', 'MAE', 3.694, 1), ('rmse', 'RMSE', 4.55, 4)):
        if index == 4:
            source['projects'][0]['results'].append('开发集 RMSE 4.55。')
        item = group()
        item.update(id=ident, metric=metric, unit='', comparison='single_result',
                    higher_is_better=metric == 'AUC',
                    values=[dict(name='当前方案', value=value, role='project', approximate=False)],
                    evidence=[dict(fact_id=f'results:{index}', quote=source['projects'][0]['results'][index])])
        snap['projects']['P']['groups'].append(item)
    return source, snap


def test_overview_default_uses_registration_order_and_one_evaluation_context(tmp_path):
    source, snap = overview_snapshot()
    original = deepcopy(snap)
    clean = validate_snapshot(snap, source)
    # Defaults and explanatory text belong to API display, not persisted input.
    assert 'overview_group_ids' not in clean['projects']['P']
    assert 'overview_selection_note' not in clean['projects']['P']
    result = attach_evaluations(save(tmp_path, clean), source)['projects'][0]['evaluation']
    assert result['overview_group_ids'] == ['accuracy', 'auc', 'loss', 'mae']
    assert result['overview_selection_note'] == '以下指标来自同一组评测，适用范围与测试条件见下方。'
    assert len(result['groups']) == 5  # Full results remain available.
    assert snap == original
    # Moving a metric forward changes order; the score and higher-is-better flag do not.
    snap['projects']['P']['groups'].reverse()
    result = attach_evaluations(save(tmp_path, snap), source)['projects'][0]['evaluation']
    assert result['overview_group_ids'] == ['rmse', 'mae', 'loss', 'auc']


@pytest.mark.parametrize('field,value', [
    ('dataset', '另一数据集'), ('split', '独立测试集'), ('protocol', '另一评分协议'),
    ('project_name', '另一个检查点'),
])
def test_overview_default_never_combines_different_conditions(tmp_path, field, value):
    source, snap = overview_snapshot()
    other = snap['projects']['P']['groups'][-1]
    if field == 'project_name':
        other['values'][0]['name'] = value
    else:
        other[field] = value
    result = attach_evaluations(save(tmp_path, snap), source)['projects'][0]['evaluation']
    # Even a matching majority is insufficient to silently choose a context.
    assert result['overview_group_ids'] == []
    assert result['overview_selection_note'] == '多组评测按任务分别报告，完整指标见结果与图表。'
    assert len(result['groups']) == 5


def test_explicit_overview_selects_one_context_and_preserves_reviewed_order(tmp_path):
    source, snap = overview_snapshot()
    entry = snap['projects']['P']
    entry['groups'][-1]['protocol'] = '另一轮评测'
    entry['overview_group_ids'] = ['mae', 'accuracy']
    clean = validate_snapshot(snap, source)
    assert clean['projects']['P']['overview_group_ids'] == ['mae', 'accuracy']
    # Published explicit choices survive read-validation without becoming defaults.
    assert validate_snapshot(clean, source) == clean
    result = attach_evaluations(save(tmp_path, clean), source)['projects'][0]['evaluation']
    assert result['overview_group_ids'] == ['mae', 'accuracy']
    assert result['overview_selection_note'] == '以下为本项目选定的一组代表性评测。'


@pytest.mark.parametrize('choices', [None, [], 'accuracy', ['missing'], ['accuracy', 'accuracy'],
                                    ['accuracy', 1], ['accuracy', 'auc', 'loss', 'mae', 'rmse']])
def test_explicit_overview_rejects_unknown_duplicate_and_invalid_ids(choices):
    source, snap = overview_snapshot()
    snap['projects']['P']['overview_group_ids'] = choices
    with pytest.raises(ValueError, match='overview_group_ids'):
        validate_snapshot(snap, source)


@pytest.mark.parametrize('field,value', [
    ('dataset', '另一数据集'), ('split', '独立测试集'), ('protocol', '另一评分协议'),
    ('project_name', '另一个检查点'),
])
def test_explicit_overview_cannot_join_different_evaluations(tmp_path, field, value):
    source, snap = overview_snapshot()
    entry = snap['projects']['P']
    entry['overview_group_ids'] = ['accuracy', 'auc']
    other = entry['groups'][1]
    if field == 'project_name':
        other['values'][0]['name'] = value
    else:
        other[field] = value
    with pytest.raises(ValueError, match='同一数据集、划分、协议和单一项目方案'):
        validate_snapshot(snap, source)
    result = attach_evaluations(save(tmp_path, snap), source)['projects'][0]['evaluation']
    assert result['overview_group_ids'] == [] and result['groups'] == []


def test_multiple_project_arms_do_not_become_one_overview_solution(tmp_path):
    snap = snapshot()
    item = snap['projects']['P']['groups'][0]
    item['values'].append({**item['values'][0], 'name': '另一项目方案'})
    result = attach_evaluations(save(tmp_path, snap), payload())['projects'][0]['evaluation']
    assert result['overview_group_ids'] == []
    snap['projects']['P']['overview_group_ids'] = ['accuracy']
    with pytest.raises(ValueError, match='单一项目方案'):
        validate_snapshot(snap, payload())


def test_duplicate_metric_aliases_do_not_fill_overview_or_choose_higher_score(tmp_path):
    source, snap = overview_snapshot()
    duplicate = deepcopy(snap['projects']['P']['groups'][0])
    duplicate.update(id='acc-again', metric='accuracy')
    snap['projects']['P']['groups'].insert(1, duplicate)
    result = attach_evaluations(save(tmp_path, snap), source)['projects'][0]['evaluation']
    assert result['overview_group_ids'] == ['accuracy', 'auc', 'loss', 'mae']
    snap['projects']['P']['overview_group_ids'] = ['accuracy', 'acc-again']
    with pytest.raises(ValueError, match='同一指标不能重复'):
        validate_snapshot(snap, source)


def test_single_recorded_metric_and_missing_evaluation_have_clear_notes(tmp_path):
    result = attach_evaluations(save(tmp_path, snapshot()), payload())
    selected, missing = [project['evaluation'] for project in result['projects']]
    assert selected['overview_group_ids'] == ['accuracy']
    assert '一个指标' in selected['overview_selection_note']
    assert missing['overview_group_ids'] == []
    assert '尚无' in missing['overview_selection_note']
    snap = snapshot()
    snap['projects']['P']['status'] = 'engineering_only'
    result = attach_evaluations(save(tmp_path, snap), payload())['projects'][0]['evaluation']
    assert result['overview_group_ids'] == []
    snap['projects']['P']['overview_group_ids'] = ['accuracy']
    with pytest.raises(ValueError, match='尚无效果评测'):
        validate_snapshot(snap, payload())


def test_overview_note_cannot_be_supplied_by_editor_or_model():
    snap = snapshot()
    snap['projects']['P']['overview_selection_note'] = '已超过全部最先进方案。'
    with pytest.raises(ValueError, match='评估结构'):
        validate_snapshot(snap, payload())
