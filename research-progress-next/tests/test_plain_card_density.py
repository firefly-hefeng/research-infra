import pytest
import json

from research_weekly.project_card_edition import _validate_reading
from research_weekly import project_card_edition as publication


def test_reader_does_not_need_to_compare_a_list_of_metrics():
    fact = '开发集平均误差7.806，另有8.023、9.1、0.4；尚未独立验证。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match='数字过多'):
        _validate_reading({'result': item}, {'results:0': fact})
    item['text'] = '开发数据上的平均误差为7.806，需要用独立数据再验证。'
    assert _validate_reading({'result': item}, {'results:0': fact})['result'] == item


@pytest.mark.parametrize('term', ['均方根误差', '秩相关系数', '概率模型', 'RMSE', 'MAE', 'LoRA'])
def test_more_technical_metrics_stay_in_the_original_evidence(term):
    fact = f'{term}仅在开发数据中做过测试。'
    item = {'text': fact, 'evidence': [{'fact_id': 'results:0', 'quote': fact}]}
    with pytest.raises(ValueError, match='日常语言'):
        _validate_reading({'result': item}, {'results:0': fact})
    item['text'] = '目前只用开发过程中的数据做过测试。'
    assert _validate_reading({'result': item}, {'results:0': fact})['result']['evidence'][0]['quote'] == fact


def test_review_feedback_changes_only_its_project_cache_and_is_not_evidence(tmp_path, monkeypatch):
    projects = [{'id': identity, 'name': identity, 'stage': '', 'overview': '检查同一批输入的结果。',
                 'results': [], 'experiments': []} for identity in ('A', 'B')]
    calls = []
    def complete(settings, messages, **kwargs):
        value = json.loads(messages[1]['content']); calls.append(value)
        return {'overview': [0], 'results': [], 'abstract': {
            'text': '检查同一批输入的结果。', 'fact_ids': ['overview:0']}, 'reading': {'overview': {
            'text': '检查同一批输入的结果。', 'fact_ids': ['overview:0']}},
                'article': {'overview': {'text': '检查同一批输入的结果。', 'fact_ids': ['overview:0']}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    cfg = {'summary': {}, 'roots': {'state': tmp_path}}
    publication._choose(cfg, projects)
    cfg['project_cards'] = {'review_notes': {'A': '注意保留同一批输入的范围。'}}
    publication._choose(cfg, projects)
    # Independent projects are generated concurrently. Only the changed project reruns.
    assert sorted(call['project_id'] for call in calls[:2]) == ['A', 'B']
    assert [call['project_id'] for call in calls[2:]] == ['A']
    assert '审阅意见' in calls[-1] and set(calls[-1]['facts']) == {'overview:0'}
    publication._choose(cfg, projects)
    assert len(calls) == 3


@pytest.mark.parametrize('notes', [[], {'A': ''}, {'A': '字' * 2001}])
def test_review_feedback_is_bounded_and_validated_before_call(tmp_path, monkeypatch, notes):
    monkeypatch.setattr(publication, 'complete_json', lambda *a, **kw: pytest.fail('must not call model'))
    cfg = {'summary': {}, 'roots': {'state': tmp_path}, 'project_cards': {'review_notes': notes}}
    project = {'id': 'A', 'name': 'A', 'stage': '', 'overview': '检查同一批输入的结果。',
               'results': [], 'experiments': []}
    with pytest.raises(ValueError, match='审阅意见'):
        publication._choose(cfg, [project])


def test_review_feedback_invalidates_published_edition(tmp_path, monkeypatch):
    from research_weekly import project_card_inventory as inventory
    row = {'id': 'A', 'name': 'A', 'section': '', 'stage': '', 'version': '', 'members': [],
           'purpose': '检查同一批输入的结果。', 'result': '', 'limit': '', 'next': ''}
    monkeypatch.setattr(inventory.team_framework, 'read', lambda cfg: {
        'state': 'ready', 'observed_at': '2026-12-02', 'levels': [{'label': '方向', 'projects': [row]}]})
    calls = []
    def complete(settings, messages, **kwargs):
        calls.append(messages)
        return {'overview': [0], 'results': [], 'abstract': {
            'text': '检查同一批输入的结果。', 'fact_ids': ['research_context:0']}, 'article': {'overview': {
            'text': '检查同一批输入的结果。', 'fact_ids': ['research_context:0']}}}
    monkeypatch.setattr(publication, 'complete_json', complete)
    cfg = {'roots': {'state': tmp_path}, 'summary': {'model': 'test'}}
    publication.refresh_cards(cfg, mode='api')
    assert publication.refresh_cards(cfg, mode='api')['status'] == 'unchanged'
    cfg['project_cards'] = {'review_notes': {'A': '保留测试范围。'}}
    assert publication.refresh_cards(cfg, mode='api')['status'] == 'published'
    assert len(calls) == 2
