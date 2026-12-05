import copy
from hashlib import sha256
import json

import pytest

from research_weekly import direction_card_edition as edition


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    cfg = {'roots': {'state': tmp_path}, 'summary': {'model': 'test', 'api_base': 'http://127.0.0.1/v1'}}
    catalogue = {
        'revision': 'a' * 64,
        'directions': [
            {'id': 'd1', 'name': '健康声音', 'question': '能否从说话中发现健康风险？',
             'conclusion': '声音筛查和情绪评估已完成初步验证。', 'source_ids': ['s1']},
            {'id': 'd2', 'name': '声音记忆', 'question': '能否记住长对话？',
             'conclusion': '长期对话检索仍在开发集评估。', 'source_ids': ['s3']},
        ],
        'projects': [
            {'id': 'P1', 'name': '声音筛查', 'direction_id': 'd1', 'source_ids': ['s1'],
             'conclusion': '既有验证集AUC为0.8。', 'results': []},
            {'id': 'P2', 'name': '情绪估计', 'direction_id': 'd1', 'source_ids': ['s2'],
             'conclusion': '情绪估计独立测试集MAE为3.4。',
             'results': [{'claim': '情绪估计MAE为3.4。', 'dataset': '情绪测试集', 'source_ids': ['s2']}]},
            {'id': 'P3', 'name': '对话检索', 'direction_id': 'd2', 'source_ids': ['s3'],
             'conclusion': '对话检索开发集准确率为0.9，尚未独立验证。', 'results': []},
        ],
    }
    root = tmp_path / 'research-results'
    folder = root / catalogue['revision']
    folder.mkdir(parents=True)
    (root / 'current').write_text(catalogue['revision'])
    (folder / 'catalogue.json').write_text(json.dumps(catalogue))
    workbook = tmp_path / 'team-inventory' / edition.FILENAME
    workbook.parent.mkdir()
    workbook.write_bytes(b'workbook-v1')
    project_edition = tmp_path / 'project-card-editions' / (sha256(workbook.read_bytes()).hexdigest() + '.json')
    project_edition.parent.mkdir()
    project_edition.write_text('{}')
    cards = [{'id': 'P1', 'article': {'overview': {'text': '研究用说话录音识别认知风险。'},
                                   'key_data': {'text': '独立验证集AUC为0.83。'}},
              'training_evidence': [{'text': '独立验证集AUC为0.83，训练loss为0.42。',
                                     'source': {'path': '/data/private/run.json'}}]},
             {'id': 'P99', 'training_evidence': [{'text': '其他项目AUC为0.99。'}]}]
    reads = []
    monkeypatch.setattr(edition, 'build_cards', lambda path: {'revision': sha256(path.read_bytes()).hexdigest(), 'projects': []})
    def applied(config, payload):
        reads.append(payload['revision'])
        return {**payload, 'projects': copy.deepcopy(cards)}
    monkeypatch.setattr(edition, 'apply_edition', applied)
    return cfg, catalogue, cards, workbook, project_edition, reads


def source_response(settings, messages, *, purpose):
    assert purpose == 'project_cards'
    data = json.loads(messages[1]['content'])
    sources = data['sources']
    selected = next((row for row in sources if ':training_evidence:' in row['source_id']), None)
    selected = selected or next(row for row in sources if row['source_id'].startswith('catalogue:') and row['source_id'].endswith(':conclusion'))
    return {'summary': selected['text'], 'evidence': [{'source_id': selected['source_id'], 'quote': selected['text']}]}


def test_generation_maps_exact_projects_and_includes_catalogue_only_projects(workspace, monkeypatch):
    cfg, catalogue, _, _, _, reads = workspace
    requests = []
    def provider(settings, messages, **kwargs):
        requests.append(json.loads(messages[1]['content']))
        return source_response(settings, messages, **kwargs)
    monkeypatch.setattr(edition, 'complete_json', provider)
    result = edition.refresh_direction_cards(cfg)
    assert result['generated'] == 2
    assert result['degraded_directions'] == {}
    assert reads
    d1 = next(row for row in requests if row['direction']['id'] == 'd1')
    identities = {row['source_id'] for row in d1['sources']}
    assert 'project:P1:article:key_data' in identities
    assert 'project:P1:training_evidence:0' in identities
    assert 'catalogue:P2:conclusion' in identities
    assert 'catalogue:P2:result:0' in identities
    assert next(row for row in d1['sources'] if row['source_id'] == 'project:P1:training_evidence:0')['project_name'] == '声音筛查'
    assert not any('P3:' in key or 'P99:' in key for key in identities)
    assert '/data/private' not in json.dumps(requests)
    public = edition.load_overviews(cfg, catalogue)
    assert public['d1']['status'] == 'generated'
    assert '0.83' in public['d1']['summary']
    assert 'evidence' not in public['d1']
    before = edition._path(cfg).read_bytes()
    monkeypatch.setattr(edition, 'complete_json', lambda *a, **k: pytest.fail('same sources must use cache'))
    assert edition.refresh_direction_cards(cfg)['status'] == 'unchanged'
    assert json.loads(before)['directions'] == json.loads(edition._path(cfg).read_bytes())['directions']


def test_retry_feedback_corrects_unsupported_number(workspace, monkeypatch):
    cfg, _, _, _, _, _ = workspace
    counts = {}
    feedback = []
    def provider(settings, messages, **kwargs):
        did = json.loads(messages[1]['content'])['direction']['id']
        counts[did] = counts.get(did, 0) + 1
        response = source_response(settings, messages, **kwargs)
        if did == 'd1' and counts[did] == 1:
            response['summary'] = '独立验证集AUC为0.99。'
        elif did == 'd1':
            feedback.append(messages[-1]['content'])
        return response
    monkeypatch.setattr(edition, 'complete_json', provider)
    result = edition.refresh_direction_cards(cfg)
    assert result['degraded_directions'] == {}
    assert counts == {'d1': 2, 'd2': 1}
    assert '来源校验' in feedback[0]


def test_four_attempts_keep_only_same_source_previous(workspace, monkeypatch):
    cfg, catalogue, cards, _, project_edition, _ = workspace
    monkeypatch.setattr(edition, 'complete_json', source_response)
    edition.refresh_direction_cards(cfg)
    original = edition.load_overviews(cfg, catalogue)['d1']['summary']
    attempts = []
    def failure(*args, **kwargs):
        attempts.append(True)
        raise ValueError('模型暂不可用')
    monkeypatch.setattr(edition, 'complete_json', failure)
    failed = edition.refresh_direction_cards(cfg, force=True)
    assert failed['degraded_directions'] == {'d1': 'previous', 'd2': 'previous'}
    assert len(attempts) == 8
    assert edition.load_overviews(cfg, catalogue)['d1']['summary'] == original
    cards[0]['training_evidence'][0]['text'] = '新独立验证集AUC为0.74。'
    project_edition.write_text('{"changed":true}')
    changed = edition.refresh_direction_cards(cfg)
    assert changed['degraded_directions']['d1'] == 'source_only'
    fallback = edition.load_overviews(cfg, catalogue)['d1']
    assert '0.83' not in fallback['summary']
    assert fallback['generated_at'] is None
    assert fallback['degraded_reason']


@pytest.mark.parametrize('mutation', ['catalogue', 'workbook', 'project_edition'])
def test_get_rejects_stale_sources_without_model_calls(workspace, monkeypatch, mutation):
    cfg, catalogue, _, workbook, project_edition, _ = workspace
    monkeypatch.setattr(edition, 'complete_json', source_response)
    edition.refresh_direction_cards(cfg)
    if mutation == 'catalogue':
        catalogue = {**catalogue, 'revision': 'b' * 64}
    elif mutation == 'workbook':
        workbook.write_bytes(b'workbook-v2')
    else:
        project_edition.write_text('{"changed":true}')
    monkeypatch.setattr(edition, 'complete_json', lambda *a, **k: pytest.fail('GET must not call model'))
    assert edition.load_overviews(cfg, catalogue) == {}


def test_input_change_during_generation_cannot_publish(workspace, monkeypatch):
    cfg, _, _, workbook, _, _ = workspace
    def provider(settings, messages, **kwargs):
        workbook.write_bytes(b'workbook-updated')
        return source_response(settings, messages, **kwargs)
    monkeypatch.setattr(edition, 'complete_json', provider)
    with pytest.raises(ValueError, match='来源已变化'):
        edition.refresh_direction_cards(cfg)
    assert not edition._path(cfg).exists()


def test_unknown_project_citation_and_fabricated_metric_are_rejected():
    sources = {'project:P1:training_evidence:0': {'text': '测试集AUC为0.8。', 'project_id': 'P1'}}
    with pytest.raises(ValueError, match='未知来源'):
        edition._validate({'summary': '测试集AUC为0.8。', 'evidence': [
            {'source_id': 'project:P2:training_evidence:0', 'quote': '测试集AUC为0.8。'}]}, sources)
    with pytest.raises(ValueError, match='指标名称'):
        edition._validate({'summary': '测试集准确率为0.8。', 'evidence': [
            {'source_id': 'project:P1:training_evidence:0', 'quote': '测试集AUC为0.8。'}]}, sources)


def test_cross_project_numbers_must_not_become_a_comparison():
    sources = {'p1': {'text': '声音任务AUC为0.8。', 'project_id': 'P1'},
               'p2': {'text': '情绪任务AUC为0.7。', 'project_id': 'P2'}}
    evidence = [{'source_id': key, 'quote': value['text']} for key, value in sources.items()]
    with pytest.raises(ValueError, match='同一项目'):
        edition._validate({'summary': '模型AUC为0.8，高于基线AUC为0.7。', 'evidence': evidence}, sources)
    edition._validate({'summary': '声音任务AUC为0.8。情绪任务AUC为0.7。', 'evidence': evidence}, sources)


def test_overview_boundary_can_qualify_metrics_in_another_sentence():
    source = '开发集AUC为0.8，尚未独立验证。'
    edition._validate({'summary': '开发集AUC为0.8。尚未独立验证。',
                       'evidence': [{'source_id': 'p1', 'quote': source}]},
                      {'p1': {'text': source, 'project_id': 'P1'}})


def test_global_deadline_caps_request_and_stops_retry(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(edition, 'monotonic', lambda: clock[0])
    timeouts = []
    def provider(settings, messages, **kwargs):
        timeouts.append(settings['timeout_seconds'])
        clock[0] = 131.0
        raise ValueError('模型超时')
    monkeypatch.setattr(edition, 'complete_json', provider)
    direction = {'id': 'd', 'conclusion': '原有方向结论。', 'source_ids': ['s']}
    sources = edition._sources(direction, [], {})
    item, _ = edition._generate(direction, [], sources, 'fingerprint', {},
                                {'timeout_seconds': 1200}, False, 130.0)
    assert timeouts == [30.0]
    assert item['status'] == 'source_only'
    assert item['attempts'] == 1
    assert item['summary'] == '原有方向结论。'


def test_expired_deadline_does_not_start_queued_direction(monkeypatch):
    monkeypatch.setattr(edition, 'monotonic', lambda: 100.0)
    monkeypatch.setattr(edition, 'complete_json', lambda *a, **k: pytest.fail('deadline expired'))
    item, _ = edition._generate({'id': 'd'}, [], {}, 'fingerprint', {}, {}, False, 99.0)
    assert item['status'] == 'source_only'
    assert item['attempts'] == 0


def test_cited_full_fact_retains_scale_and_sample_context():
    sources = {'p1': {'text': 'PHQ-9情绪评估开发集30人，MAE为3.4。尚未独立验证。', 'project_id': 'P1'},
               'uncited': {'text': '另一个实验AUC为0.99。', 'project_id': 'P1'}}
    evidence = [{'source_id': 'p1', 'quote': 'MAE为3.4'}]
    edition._validate({'summary': 'PHQ-9评估开发集30人，MAE为3.4。尚未独立验证。', 'evidence': evidence}, sources)
    with pytest.raises(ValueError, match='原文以外'):
        edition._validate({'summary': 'PHQ-9评估AUC为0.99，尚未独立验证。', 'evidence': evidence}, sources)
    repaired = edition._validate({'summary': 'MAE为3.4，尚未独立验证。',
                                 'evidence': [{'source_id': 'p1', 'quote': '平均误差为3.4'}]}, sources)
    assert repaired['evidence'][0]['quote'] == sources['p1']['text']
    with pytest.raises(ValueError, match='原文以外'):
        edition._validate({'summary': 'MAE为9.99，尚未独立验证。',
                           'evidence': [{'source_id': 'p1', 'quote': 'MAE为9.99'}]}, sources)


def test_semicolon_separates_project_results_without_pooling_metrics():
    sources = {'p1': {'text': '声音任务AUC为0.8。', 'project_id': 'P1'},
               'p2': {'text': '情绪任务MAE为3.4。', 'project_id': 'P2'}}
    evidence = [{'source_id': key, 'quote': value['text']} for key, value in sources.items()]
    edition._validate({'summary': '声音任务AUC为0.8；情绪任务MAE为3.4。', 'evidence': evidence}, sources)
    with pytest.raises(ValueError, match='同一项目'):
        edition._validate({'summary': '声音任务AUC为0.8且MAE为3.4。', 'evidence': evidence}, sources)
