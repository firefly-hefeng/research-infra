from copy import deepcopy
import json

import pytest

from research_weekly.project_card_edition import _candidates, _reading_facts
from research_weekly.project_evaluations import (
    FILENAME, attach_evaluations, attach_generated_key_data, validate_snapshot,
)


def training(dataset='北京录音', value=0.8438719981071809):
    text = f'{dataset}，历史回顾评测，录音级二分类，平衡准确率 {value}；不能视为独立盲测。'
    return {'text': text, 'source': {'sha256': 'a' * 64, 'locator': 'summary.json'},
            'measurements': [{'metric': '平衡准确率', 'value': value, 'unit': '0–1',
                              'dataset': dataset, 'split': '历史回顾评测',
                              'protocol': '录音级二分类', 'model': '同一冻结模型',
                              'scope': '录音级；不能视为独立盲测', 'higher_is_better': True}]}


def payload():
    return {'revision': 'new', 'projects': [
        {'id': 'P', 'overview': '用录音检查认知风险。', 'results': ['迁移前后最大绝对误差 0。'],
         'experiments': [], 'metrics': [], 'training_evidence': [training(), training('南京录音', 0.7532679738562091)]},
        {'id': 'OTHER', 'overview': '另一个项目。', 'results': [], 'experiments': [], 'metrics': []}]}


def old_snapshot():
    return {'schema_version': 1, 'workbook_revision': 'new', 'projects': {
        'P': {'schema_version': 1, 'status': 'engineering_only',
              'summary': '尚未登记模型效果指标。', 'groups': [], 'references': [],
              'key_data': {'text': '尚未登记准确率、AUC和训练loss。',
                           'evidence': [{'fact_id': 'results:0', 'quote': '迁移前后最大绝对误差 0。'}]}}}}


def attach(tmp_path, source=None):
    snap = old_snapshot()
    path = tmp_path / FILENAME
    path.write_text(json.dumps(snap, ensure_ascii=False))
    original = path.read_bytes()
    result = attach_evaluations({'roots': {'state': tmp_path}}, source or payload())
    assert path.read_bytes() == original
    return result


def test_verified_training_results_replace_engineering_only_without_changing_ui_contract(tmp_path):
    source = payload()
    before = deepcopy(source)
    result = attach(tmp_path, source)
    evaluation = result['projects'][0]['evaluation']
    assert evaluation['status'] == 'evaluated'
    assert evaluation['source_measurements'] is True
    assert 'key_data' not in evaluation
    assert '尚未登记' not in evaluation['summary']
    assert len(evaluation['groups']) == 2
    assert evaluation['groups'][0]['values'][0]['value'] == 0.8438719981071809
    assert evaluation['groups'][0]['unit'] == '0–1'
    assert all(group['comparison'] == 'single_result' for group in evaluation['groups'])
    assert evaluation['overview_group_ids'] == []  # Two datasets are not a common evaluation.
    assert result['projects'][1]['evaluation']['status'] == 'not_reported'
    assert source == before
    # The ordinary persisted schema and number/source validator accept these groups.
    validated = validate_snapshot({'schema_version': 1, 'workbook_revision': 'new', 'projects': {
        'P': {key: evaluation[key] for key in ('schema_version', 'status', 'summary', 'groups', 'references')}
    }}, source)
    assert validated['projects']['P']['groups'] == evaluation['groups']


@pytest.mark.parametrize('change', ['wrong_value', 'wrong_metric', 'unit_conversion', 'no_dataset', 'no_protocol',
                                  'no_model', 'boolean_value', 'nan_value', 'engineering_scalar'])
def test_unsubstantiated_or_unscoped_measurements_cannot_create_evaluations(tmp_path, change):
    source = payload()
    source['projects'][0]['training_evidence'] = [training()]
    measured = source['projects'][0]['training_evidence'][0]['measurements'][0]
    if change == 'wrong_value': measured['value'] = 0.99
    elif change == 'wrong_metric': measured['metric'] = 'AUC'
    elif change == 'unit_conversion': measured.update(value=84.38719981071809, unit='%')
    elif change == 'no_dataset': measured['dataset'] = ''
    elif change == 'no_protocol': measured['protocol'] = ''
    elif change == 'no_model': measured['model'] = ''
    elif change == 'boolean_value': measured['value'] = True
    elif change == 'nan_value': measured['value'] = float('nan')
    else:
        source['projects'][0]['training_evidence'][0]['text'] = '迁移前后最大绝对误差 0。'
        measured.update(metric='最大绝对误差', value=0)
    evaluation = attach(tmp_path, source)['projects'][0]['evaluation']
    assert evaluation['status'] == 'engineering_only' and evaluation['groups'] == []
    assert '尚未登记' in evaluation['key_data']['text']


def test_same_measurement_copies_deduplicate_and_contexts_remain_separate(tmp_path):
    source = payload()
    source['projects'][0]['training_evidence'].append(deepcopy(source['projects'][0]['training_evidence'][0]))
    groups = attach(tmp_path, source)['projects'][0]['evaluation']['groups']
    assert len(groups) == 2 and len({group['id'] for group in groups}) == 2


def test_agent_summary_is_applied_only_after_prose_using_raw_project_facts(tmp_path):
    project = attach(tmp_path)['projects'][0]
    overview, results = _candidates(project)
    facts = _reading_facts(project, overview, results)
    item = {'text': '历史回顾评测中，北京录音平衡准确率为0.844，南京录音平衡准确率为0.753，均不能视为独立盲测。',
            'evidence': [{'fact_id': f'training_evidence:{index}', 'quote': facts[f'training_evidence:{index}']}
                         for index in range(2)]}
    project['article'] = {'overview': {'text': 'Agent撰写的整体摘要。'}, 'key_data': item}
    original = deepcopy(project)
    final = attach_generated_key_data(project, facts)
    assert final['evaluation']['key_data'] == item
    assert final['evaluation']['summary'] == item['text']
    assert project == original


@pytest.mark.parametrize('change', ['foreign_fact', 'fabricated_value', 'wrong_metric'])
def test_bad_agent_summary_cannot_override_verified_groups(tmp_path, change):
    project = attach(tmp_path)['projects'][0]
    overview, results = _candidates(project)
    facts = _reading_facts(project, overview, results)
    item = {'text': '北京录音平衡准确率为0.844，不能视为独立盲测。',
            'evidence': [{'fact_id': 'training_evidence:0', 'quote': facts['training_evidence:0']}]}
    if change == 'foreign_fact': item['evidence'][0]['fact_id'] = 'OTHER:0'
    elif change == 'fabricated_value': item['text'] = '北京录音平衡准确率为0.999。'
    else: item['text'] = '北京录音AUC为0.844，不能视为独立盲测。'
    project['article'] = {'key_data': item}
    final = attach_generated_key_data(project, facts)
    assert len(final['evaluation']['groups']) == 2
    assert 'key_data' not in final['evaluation']


def test_current_reviewed_charts_remain_alongside_new_measurements(tmp_path):
    source = payload()
    source['projects'][0]['results'].append('开发集准确率 70%。')
    snap = old_snapshot()
    snap['projects']['P'].update(status='evaluated', summary='开发集已有指标。', groups=[
        {'id': 'existing', 'title': '开发集准确率', 'metric': '准确率', 'unit': '%', 'higher_is_better': True,
         'scope': '录音级', 'dataset': '既有数据', 'split': '开发集', 'protocol': '已核对协议',
         'comparison': 'single_result', 'values': [{'name': '既有模型', 'value': 70, 'role': 'project',
                                                   'approximate': False, 'source_value': '70%'}],
         'evidence': [{'fact_id': 'results:1', 'quote': '开发集准确率 70%。'}]}])
    del snap['projects']['P']['key_data']
    (tmp_path / FILENAME).write_text(json.dumps(snap, ensure_ascii=False))
    evaluation = attach_evaluations({'roots': {'state': tmp_path}}, source)['projects'][0]['evaluation']
    assert len(evaluation['groups']) == 3
    assert evaluation['groups'][0]['id'] == 'existing'
    assert evaluation['summary'] == '开发集已有指标。'
