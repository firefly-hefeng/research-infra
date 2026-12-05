from copy import deepcopy
import json

import pytest

from research_weekly.project_evaluations import FILENAME, attach_evaluations, validate_snapshot


QUOTE = '南京录音子集 AUC 0.79317，含校准样本，不能视为独立测试。'


def payload():
    return {'revision': 'new', 'projects': [
        {'id': 'P', 'overview': '通过声音检查认知风险。', 'results': ['本次新增的其他工作。', QUOTE],
         'experiments': [], 'metrics': []},
        {'id': 'Q', 'overview': '另一个项目。', 'results': ['另一数据集 AUC 0.81。'],
         'experiments': [], 'metrics': []}]}


def evaluation(quote=QUOTE, value=0.79317):
    return {'schema_version': 1, 'status': 'evaluated', 'summary': '当前结果仅适用于所用数据。',
            'groups': [{'id': 'auc', 'title': '模型区分能力', 'metric': 'AUC', 'unit': '',
                        'higher_is_better': True, 'scope': '录音级', 'dataset': '南京中文录音子集',
                        'split': '含校准样本', 'protocol': '回顾测试', 'comparison': 'single_result',
                        'values': [{'name': '模型', 'value': value, 'role': 'project', 'approximate': False}],
                        'evidence': [{'fact_id': 'results:0', 'quote': quote}]}],
            'references': [], 'key_data': {'text': f'AUC {value}，仅适用于所用数据，不能视为独立测试。',
                                          'evidence': [{'fact_id': 'results:0', 'quote': quote}]}}


def snapshot():
    return {'schema_version': 1, 'workbook_revision': 'old', 'projects': {'P': evaluation()}}


def attach(tmp_path, snap, data=None):
    path = tmp_path / FILENAME
    path.write_text(json.dumps(snap, ensure_ascii=False))
    before = path.read_bytes()
    result = attach_evaluations({'roots': {'state': tmp_path}}, data or payload())
    assert path.read_bytes() == before
    return {p['id']: p['evaluation'] for p in result['projects']}


def test_revision_change_rebinds_exact_sources_without_altering_reviewed_measurements(tmp_path):
    snap, data = snapshot(), payload()
    old_snap, old_data = deepcopy(snap), deepcopy(data)
    with pytest.raises(ValueError, match='版本不一致'):
        validate_snapshot(snap, data)
    result = attach(tmp_path, snap, data)['P']
    assert result['status'] == 'evaluated' and result['source_revalidated'] is True
    assert result['source_workbook_revision'] == 'old'
    assert result['groups'][0]['evidence'][0] == {'fact_id': 'results:1', 'quote': QUOTE}
    assert result['key_data']['evidence'][0]['fact_id'] == 'results:1'
    expected = deepcopy(snap['projects']['P']['groups'][0])
    expected['evidence'][0]['fact_id'] = 'results:1'
    assert result['groups'][0] == expected
    assert snap == old_snap and data == old_data


def test_one_stale_project_does_not_erase_other_projects_metrics(tmp_path):
    snap = snapshot()
    snap['projects']['Q'] = evaluation('已删除的旧数据 AUC 0.99。', 0.99)
    result = attach(tmp_path, snap)
    assert result['P']['groups'] and result['P']['source_revalidated']
    assert result['Q']['status'] == 'not_reported' and result['Q']['groups'] == []
    assert result['Q']['source_revalidated'] is False


def test_rebinding_never_borrows_other_projects_sources(tmp_path):
    data = payload()
    data['projects'][0]['results'] = ['该项目旧结果已删除。']
    data['projects'][1]['results'].append(QUOTE)
    result = attach(tmp_path, snapshot(), data)
    assert result['P']['status'] == 'not_reported'
    assert result['P']['source_revalidated'] is False


def test_ambiguous_quote_requires_valid_original_identity(tmp_path):
    data = payload()
    data['projects'][0]['results'].append('补充记录：' + QUOTE)
    assert attach(tmp_path, snapshot(), data)['P']['status'] == 'not_reported'
    snap = snapshot()
    snap['projects']['P']['groups'][0]['evidence'][0]['fact_id'] = 'results:1'
    snap['projects']['P']['key_data']['evidence'][0]['fact_id'] = 'results:1'
    assert attach(tmp_path, snap, data)['P']['source_revalidated'] is True


@pytest.mark.parametrize('change', ['value', 'unit', 'unknown_field', 'bad_quote'])
def test_revision_revalidation_still_enforces_complete_snapshot_validation(tmp_path, change):
    snap = snapshot()
    group = snap['projects']['P']['groups'][0]
    if change == 'value':
        group['values'][0]['value'] = 0.99
    elif change == 'unit':
        group['unit'] = '%'
    elif change == 'unknown_field':
        snap['projects']['P']['unchecked'] = True
    else:
        group['evidence'][0]['quote'] = '南京录音子集 AUC 0.99。'
    result = attach(tmp_path, snap)['P']
    assert result['status'] == 'not_reported' and result['groups'] == []
    assert result['source_revalidated'] is False


@pytest.mark.parametrize('change', ['schema_version', 'unknown_field', 'unknown_project'])
def test_malformed_original_envelope_is_not_bypassed(tmp_path, change):
    snap = snapshot()
    if change == 'schema_version':
        snap['schema_version'] = True
    elif change == 'unknown_field':
        snap['unsafe_override'] = True
    else:
        snap['projects']['UNKNOWN'] = evaluation()
    result = attach(tmp_path, snap)
    assert all(item['status'] == 'not_reported' and item['groups'] == [] for item in result.values())
    assert all('source_revalidated' not in item for item in result.values())
