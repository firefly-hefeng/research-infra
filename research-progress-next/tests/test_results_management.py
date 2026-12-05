import json
from unittest.mock import patch

from flask import Flask
import pytest

from research_weekly.research_results import blueprint
from research_weekly.results_management import default_summary, member_identity


@pytest.fixture
def workspace(tmp_path):
    root=tmp_path/'research-results'
    revision='a'*64
    directory=root/revision
    directory.mkdir(parents=True)
    data={'revision':revision,'directions':[{'id':'d1','name':'语音方向','question':'能否区分两种声音？','conclusion':'已完成一组比较','route':'语音表征与跨来源独立评测'}],
          'projects':[{'id':'p1','name':'声音比较','direction_id':'d1','question':'哪种方法更准确？','source_ids':['s1'],
                       'representative_result_ids':['r1'],'results':[{'id':'r1','model':'模型 A','claim':'测试集得分为 0.8','metric':'0.8','dataset':'测试集','source_ids':['s1']}]}],
          'sources':[{'id':'s1','title':'评测表'}]}
    (directory/'catalogue.json').write_text(json.dumps(data))
    (root/'current').write_text(revision)
    app=Flask(__name__)
    app.config['RESEARCH']={'roots':{'state':tmp_path},'security':{'team_reports_shared':True,'allowed_origins':['https://rmp.wuwangwo.top']},
                            'results_management':{'manager_names':['曹政']}}
    app.register_blueprint(blueprint)
    with patch('research_weekly.results_management.member_identity',return_value={'subject':'c'*64,'name':'曹政'}) as identity:
        yield app.test_client(),root,data,identity


def body(client):
    result=client.get('/api/research-results/management').json
    item=result['items'][0]
    return {'target_type':item['target_type'],'target_id':item['target_id'],
            'expected_version':item['manual']['version'] if item['manual'] else 0,
            'catalogue_revision':result['catalogue_revision'],'content':item['automatic']}


def test_direction_overview_is_separate_from_editable_detail(workspace):
    client, _, _, _ = workspace
    overview = {'summary': '声音比较在测试集得分为 0.8。', 'source_ids': ['s1']}
    with patch('research_weekly.direction_card_edition.load_overviews', return_value={'d1': overview}):
        items = client.get('/api/research-results/management').json['items']
        assert items[0]['overview'] == overview
        assert 'overview' not in items[0]['automatic']
        assert items[1]['overview'] is None
        # Existing manual revision payloads remain valid and distinct.
        assert post(client, body(client)).status_code == 200


def post(client,payload,**headers):
    return client.post('/api/research-results/management',json=payload,
                       headers={'X-Requested-With':'ResearchWeekly','Origin':'https://rmp.wuwangwo.top',**headers})


def test_revision_conflict_and_automatic_refresh_retains_manual(workspace):
    client,root,data,_=workspace
    payload=body(client)
    assert payload['content']['algorithm']=='语音表征与跨来源独立评测'
    payload['content']['progress']='已完成第一轮测试，下一步换一组声音再试。'
    assert post(client,payload).status_code==200
    assert post(client,payload).status_code==409
    data['revision']='b'*64
    data['directions'][0]['route']='统一表征、跨中心验证和解释性评估'
    data['projects'][0]['results'][0]['metric']='0.9'
    data['projects'][0]['conclusion']='更新后的测试集得分为 0.9。'
    directory=root/data['revision'];directory.mkdir()
    (directory/'catalogue.json').write_text(json.dumps(data))
    (root/'current').write_text(data['revision'])
    current=client.get('/api/research-results/management').json['items'][0]
    assert current['manual']['needs_review']
    assert current['manual']['progress']==payload['content']['progress']
    assert current['manual']['algorithm']==payload['content']['algorithm']
    assert current['automatic']['algorithm']==data['directions'][0]['route']
    assert '0.9' in current['automatic']['result']
    assert post(client,payload).status_code==409
    payload=body(client)
    assert post(client,payload).status_code==200
    assert not client.get('/api/research-results/management').json['items'][0]['manual']['needs_review']


def test_target_and_reference_bounds(workspace):
    client,_,_,_=workspace
    payload=body(client)
    payload['content']['source_ids']=['not-this-project']
    assert post(client,payload).status_code==400
    payload=body(client);payload['content']['result_refs'][0]['project_id']='other'
    assert post(client,payload).status_code==400
    payload=body(client);payload['target_id']='missing'
    assert post(client,payload).status_code==404
    assert post(client,[]).status_code==400
    payload=body(client);payload['content']['summary']='x'*4001
    assert post(client,payload).status_code==400


def test_only_authenticated_managers_can_save(workspace):
    client,_,_,identity=workspace
    payload=body(client)
    identity.return_value={'subject':'d'*64,'name':'其他成员'}
    assert not client.get('/api/research-results/management').json['can_manage']
    assert post(client,payload).status_code==403
    identity.return_value=None
    assert post(client,payload,**{'X-RMP-Name':'曹政'}).status_code==401
    identity.return_value={'subject':'c'*64,'name':'曹政'}
    assert post(client,payload,Origin='https://unrelated.invalid').status_code==403
    assert client.post('/api/research-results/management',json=payload).status_code==403


def test_identity_uses_gateway_cookie_not_caller_headers(monkeypatch):
    monkeypatch.setenv('RESULTS_MEMBER_AUTH_PORT','9999')
    monkeypatch.setenv('RESULTS_PUBLIC_ORIGIN','https://rmp.wuwangwo.top')
    app=Flask(__name__)
    with patch('research_weekly.results_management.HTTPConnection') as connection:
        response=connection.return_value.getresponse.return_value
        response.status=204
        response.getheader.side_effect=lambda key,default='': {'X-RMP-Subject':'a'*64,'X-RMP-Member-Name':'%E6%9B%B9%E6%94%BF'}.get(key,default)
        with app.test_request_context(headers={'Cookie':'session=opaque','X-RMP-Name':'Spoof'}):
            assert member_identity()=={'subject':'a'*64,'name':'曹政'}
        connection.return_value.request.assert_called_once_with('GET','/internal/mcp/member',headers={'Cookie':'session=opaque','Host':'rmp.wuwangwo.top'})


def test_verified_subject_allowlist_without_display_name(workspace, monkeypatch):
    client, _, _, identity = workspace
    identity.return_value = {'subject': 'e'*64, 'name': ''}
    monkeypatch.setenv('RESULTS_MANAGER_SUBJECTS', 'e'*64)
    assert client.get('/api/research-results/management').json['can_manage']
    assert post(client, body(client)).status_code == 200
    identity.return_value = {'subject': 'f'*64, 'name': ''}
    assert not client.get('/api/research-results/management').json['can_manage']


def test_direction_summary_keeps_all_projects_and_their_validation_boundaries():
    projects = [
        {'id': 'p' + str(i), 'name': '项目 ' + str(i), 'conclusion': conclusion,
         'source_ids': ['project-source-' + str(i)],
         'results': [{'id': 'r' + str(i), 'model': '细粒度模型 ' + str(i),
                      'claim': conclusion, 'source_ids': ['result-source-' + str(i)]}]}
        for i, conclusion in enumerate([
            '工程迁移通过，尚未验证临床效果。', '接口完成验收。',
            '开发集 AUC 0.8，数据参与过校准。',
            '独立队列未复制增益，区间跨零。',
        ])
    ]
    direction = {'question': '跨来源后是否仍然有效？', 'route': '以语音表征和融合预测为基础，分别验证泛化与解释。',
                 'source_ids': ['direction-source']}
    summary = default_summary(direction, projects, direction=True)
    assert summary['algorithm'] == direction['route']
    assert '细粒度模型' not in summary['algorithm']
    assert all(p['name'] in summary['result'] and p['conclusion'] in summary['result'] for p in projects)
    assert len(summary['result_refs']) == 4
    assert {'direction-source', 'project-source-3', 'result-source-3'} <= set(summary['source_ids'])
    assert default_summary({}, projects, direction=True)['algorithm'] == ''
    assert default_summary(projects[0], projects[:1])['algorithm'] == '细粒度模型 0'


def test_direction_method_has_its_own_provenance_and_legacy_route_fallback():
    project = {'id': 'p', 'name': '项目', 'conclusion': '仍在验证', 'source_ids': ['s'], 'results': []}
    direction = {'method_overview': '融合语音表征进行筛查，并从语言行为解释预测。',
                 'method_source_ids': ['s'], 'route': '以独立队列和冻结阈值核对泛化。'}
    summary = default_summary(direction, [project], direction=True)
    assert summary['algorithm'] == direction['method_overview']
    assert 's' in summary['source_ids']
    assert default_summary({'route': direction['route']}, [project], direction=True)['algorithm'] == direction['route']
