import json
from unittest.mock import patch

from flask import Flask
import pytest

from research_weekly.research_results import blueprint
from research_weekly.results_management import member_identity


@pytest.fixture
def workspace(tmp_path):
    root=tmp_path/'research-results'
    revision='a'*64
    directory=root/revision
    directory.mkdir(parents=True)
    data={'revision':revision,'directions':[{'id':'d1','name':'语音方向','question':'能否区分两种声音？','conclusion':'已完成一组比较'}],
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


def post(client,payload,**headers):
    return client.post('/api/research-results/management',json=payload,
                       headers={'X-Requested-With':'ResearchWeekly','Origin':'https://rmp.wuwangwo.top',**headers})


def test_revision_conflict_and_automatic_refresh_retains_manual(workspace):
    client,root,data,_=workspace
    payload=body(client)
    assert payload['content']['algorithm']=='模型 A'
    payload['content']['progress']='已完成第一轮测试，下一步换一组声音再试。'
    assert post(client,payload).status_code==200
    assert post(client,payload).status_code==409
    data['revision']='b'*64
    data['projects'][0]['results'][0]['metric']='0.9'
    directory=root/data['revision'];directory.mkdir()
    (directory/'catalogue.json').write_text(json.dumps(data))
    (root/'current').write_text(data['revision'])
    current=client.get('/api/research-results/management').json['items'][0]
    assert current['manual']['needs_review']
    assert current['manual']['progress']==payload['content']['progress']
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
