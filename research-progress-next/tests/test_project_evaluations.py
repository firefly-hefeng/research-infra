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
