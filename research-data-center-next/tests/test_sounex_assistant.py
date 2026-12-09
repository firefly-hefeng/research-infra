"""Member assistant regression tests with a loopback portal and synthetic sources."""
from contextlib import closing
from http.client import HTTPConnection
from io import BytesIO
import json
import sys
from pathlib import Path
from threading import Thread
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import sounex_assistant as assistant


@pytest.fixture(scope='module')
def portal(tmp_path_factory):
    root = tmp_path_factory.mktemp('assistant-http')
    instance = server.create_server(root / 'unused.sqlite', root=root, port=0,
                                    token='local-portal-test-token-0123456789')
    thread = Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        yield instance
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=5)


def post(portal, value, *, auth=True, origin=None, content_type='application/json'):
    headers = {'Content-Type': content_type}
    if auth:
        headers['Authorization'] = 'Bearer ' + portal.auth_token
    if origin:
        headers['Origin'] = origin
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    with closing(HTTPConnection('127.0.0.1', portal.server_port, timeout=3)) as client:
        client.request('POST', '/api/sounex-assistant', body=raw, headers=headers)
        response = client.getresponse()
        return response.status, json.loads(response.read())


@pytest.mark.parametrize(('options', 'expected'), [
    ({'auth': False}, 401),
    ({'origin': 'https://unrelated.invalid'}, 403),
    ({'content_type': 'text/plain'}, 415),
])
def test_http_gates_before_model(portal, monkeypatch, options, expected):
    respond = Mock()
    monkeypatch.setattr(assistant, 'respond', respond)
    assert post(portal, {'question': '三库的入口在哪里？'}, **options)[0] == expected
    respond.assert_not_called()


@pytest.mark.parametrize(('body', 'expected'), [
    (b'{', 400),
    ({'question': ' '}, 400),
    ({'question': 'a' * 1001}, 400),
    ({'question': 'x', 'history': [{'role': 'system', 'content': 'x'}]}, 400),
    ({'question': 'x', 'history': [{'role': 'user', 'content': 'x'}] * 7}, 400),
    (b' ' * 40001, 413),
])
def test_http_rejects_invalid_input(portal, body, expected):
    assert post(portal, body)[0] == expected


def test_homepage_origin_reaches_answer_and_service_errors_are_json(portal, monkeypatch):
    response = {'answer': '见规范 [1]。', 'sources': [{'title': '入库规范', 'url': '/#documents'}]}
    respond = Mock(return_value=response)
    monkeypatch.setattr(assistant, 'respond', respond)
    question = {'question': '如何入库？'}
    assert post(portal, question, origin='https://rmp.wuwangwo.top') == (200, response)
    respond.assert_called_once_with(question)
    respond.side_effect = assistant.AssistantError(503, '服务暂时不可用')
    assert post(portal, question) == (503, {'error': '服务暂时不可用'})


def planned(*lookups):
    return Mock(side_effect=[json.dumps({'lookups': [{'kind': k, 'query': q} for k, q in lookups]}),
                             '根据本轮证据 [1]。'])


def evidence_prompt(model):
    turns = model.call_args_list[-1].args[0]
    return json.loads(turns[-1]['content'])


def test_archived_project_run_uses_current_member_projection_and_history():
    tools = Mock()
    tools.project_context.return_value = {'data': {
        'found': True, 'project': {'id': 'auto-test', 'name': '测试项目'},
        'counts': {'mlflow_runs': 1}, 'mlflow_archive_status': 'ok',
        'mlflow_runs': [{'run_id': 'a' * 32, 'status': 'FINISHED', 'metrics': {'val_loss': 0.2},
                         'notebook_url': '/progress/notebook/unit', 'internal_note': 'omit-me'}],
    }}
    model = planned(('project', 'auto-test'))
    history = [{'role': 'user', 'content': '查测试项目'}, {'role': 'assistant', 'content': '选择 auto-test'}]
    result = assistant.respond({'question': '它的实验呢？', 'history': history}, tools, model)
    tools.project_context.assert_called_once_with(project_id='auto-test', limit=3)
    for call in model.call_args_list:
        assert call.args[0][1:3] == history
    evidence = evidence_prompt(model)
    assert evidence['成员问题'] == '它的实验呢？'
    assert all(value in evidence['本轮资料'][0] for value in [
        'a' * 32, 'FINISHED', 'val_loss', '/progress/notebook/unit',
    ])
    assert 'omit-me' not in evidence['本轮资料'][0]
    assert result['sources'] == [{'title': '测试项目',
                                  'url': '/progress/api/team/project-cards/auto-test/context'}]


@pytest.mark.parametrize(('kind', 'list_link'), [
    ('dataset', '/#data-platform'), ('model', '/#library-models'), ('bench', '/#library-bench'),
])
def test_asset_lookup_links_and_paths(kind, list_link):
    tools = Mock()
    tools.asset_catalog.side_effect = [
        {'data': {'total': 2, 'items': [{'id': 'one', 'title': '一'}, {'id': 'two', 'title': '二'}]}},
        {'data': {'title': '一', 'card': {'location': '/data/share/public-unit/one',
                                          'quality': {'review': 'synthetic-reviewed'},
                                          'metadata': {'version': '1.6.4', 'license': 'test-license',
                                                       'internal_field': 'private-metadata-fixture'}}}},
        {'data': {'title': '二', 'card': {'location': '/private/synthetic-unit'}}},
    ]
    model = planned((kind, 'unit'))
    result = assistant.respond({'question': '资料在哪里？'}, tools, model)
    assert [s['url'] for s in result['sources']] == [list_link, '/#datasets/one', '/#datasets/two']
    evidence = str(evidence_prompt(model))
    assert all(value in evidence for value in [
        '/data/share/public-unit/one', '1.6.4', 'test-license', 'synthetic-reviewed',
    ])
    assert '/private/synthetic-unit' not in evidence
    assert 'private-metadata-fixture' not in evidence


def test_document_search_keeps_feishu_holdings_at_metadata_level():
    tools = Mock()
    tools.workspace_documents.side_effect = [
        {'data': {'items': [{'id': 'feishu-unit', 'title': '质检说明', 'summary': '已有馆藏题录'}]}},
    ]
    model = planned(('document', '质检'))
    result = assistant.respond({'question': '有哪些质检说明？'}, tools, model)
    tools.workspace_documents.assert_called_once_with()
    assert result['sources'] == [{'title': '质检说明', 'url': '/#documents/feishu-unit'}]
    assert '已有馆藏题录' in str(evidence_prompt(model))


def test_no_document_matches_and_partial_upstream_failures_are_explicit():
    tools = Mock()
    tools.workspace_documents.return_value = {'data': {'items': []}}
    tools.compute_resources.side_effect = assistant.Unavailable('unavailable')
    model = planned(('compute', ''), ('document', '不存在的规范'))
    result = assistant.respond({'question': '查看规定及算力'}, tools, model)
    actual = evidence_prompt(model)
    assert actual['暂缺来源'] == ['compute']
    assert '匹配条数' in actual['本轮资料'][0] and '0' in actual['本轮资料'][0]
    assert result['sources'] == [{'title': '平台文书目录', 'url': '/#documents'}]


@pytest.mark.parametrize(('plan', 'status'), [
    ('invalid json', 502),
    ('{"lookups":{}}', 502),
    ('{"lookups":[{"kind":"unknown","query":"x"}]}', 503),
    ('{"lookups":[{"kind":"compute","query":""}]}', 503),
])
def test_no_usable_evidence_skips_answer_generation(plan, status):
    tools = Mock()
    tools.compute_resources.side_effect = assistant.Unavailable('upstream unavailable')
    model = Mock(return_value=plan)
    with pytest.raises(assistant.AssistantError) as error:
        assistant.respond({'question': '有数据吗？'}, tools, model)
    assert error.value.code == status
    assert model.call_count == 1


@pytest.mark.parametrize('error', [
    HTTPError('https://example.invalid', 429, 'unit-provider-note', {}, None),
    URLError('unit-provider-note'), ValueError('unit-provider-note'),
])
def test_model_upstream_errors_are_bounded_and_sanitized(monkeypatch, error):
    monkeypatch.setenv('SOUNEX_ASSISTANT_API_KEY', 'unit-key')
    opener = Mock()
    opener.open.side_effect = error
    monkeypatch.setattr(assistant, 'build_opener', Mock(return_value=opener))
    with pytest.raises(assistant.AssistantError) as failure:
        assistant.complete([{'role': 'user', 'content': 'unit'}])
    assert failure.value.code == 503
    assert 'unit-provider-note' not in str(failure.value) and 'unit-key' not in str(failure.value)


def test_model_request_uses_official_origin_and_configured_model(monkeypatch):
    monkeypatch.setenv('SOUNEX_ASSISTANT_API_KEY', 'unit-key')
    monkeypatch.setenv('SOUNEX_ASSISTANT_MODEL', 'unit-model')
    opener = Mock()
    opener.open.return_value = BytesIO(b'{"choices":[{"message":{"content":" ok "}}]}')
    monkeypatch.setattr(assistant, 'build_opener', Mock(return_value=opener))
    assert assistant.complete([{'role': 'user', 'content': 'unit'}], planning=True) == 'ok'
    req = opener.open.call_args.args[0]
    data = json.loads(req.data)
    assert req.full_url == 'https://api.deepseek.com/chat/completions'
    assert data['model'] == 'unit-model' and data['response_format']['type'] == 'json_object'
    assert data['stream'] is False
