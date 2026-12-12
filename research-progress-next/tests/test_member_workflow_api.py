from copy import deepcopy
import json

from research_weekly import core, framework_sync, member_identity, results_management, team_framework
from test_system import env, FIELDS, HEADERS
from test_team_framework import snapshot


def test_feishu_pagination_and_failed_sync_preserve_last_good(env, snapshot, monkeypatch):
    cfg, _, _ = env
    cfg['framework_sync'] = {'enabled': True}
    old = team_framework.install(cfg['roots']['state'], snapshot)
    monkeypatch.setenv('RMP_FEISHU_APP_ID', 'test')
    monkeypatch.setenv('RMP_FEISHU_APP_SECRET', 'test')
    calls = []
    def request(path, token=None, payload=None):
        calls.append(path)
        if 'tenant_access_token' in path:
            return {'tenant_access_token': 'token'}
        if '/fields?' in path:
            return {'data': {'items': [
                {'field_name': name, 'property': {'options': [{'id': o['id'], 'name': o['label']} for o in snapshot[key]]}}
                for name, key in ((team_framework.GROUP_FIELD, 'levels'), (team_framework.SECTION_FIELD, 'sections'))]}}
        rows = snapshot['records']
        second = 'page_token=page2' in path
        return {'data': {'items': [{'record_id': r['id'], 'fields': r['fields']} for r in (rows[2:] if second else rows[:2])],
                         'has_more': not second, 'page_token': 'page2'}}
    monkeypatch.setattr(framework_sync, '_request', request)
    assert framework_sync.sync(cfg)['status'] == 'ready'
    assert team_framework.read(cfg)['revision'] == old['revision']
    assert any('page_token=page2' in call for call in calls)
    def failure(*args, **kwargs):
        raise framework_sync.SyncError('权限不可用')
    monkeypatch.setattr(framework_sync, '_request', failure)
    assert framework_sync.sync(cfg)['status'] == 'cached'
    assert team_framework.read(cfg)['revision'] == old['revision']


def test_subject_pin_survives_rename_and_prevents_duplicate_claim(env):
    cfg, _, _ = env
    identity = {'subject': 'a' * 64, 'name': '甲同学'}
    assert member_identity.resolve(cfg, identity)['id'] == 'alice'
    assert member_identity.resolve(cfg, {**identity, 'name': '新名字'})['id'] == 'alice'
    assert member_identity.resolve(cfg, {'subject': 'b' * 64, 'name': '甲同学'}) is None
    assert member_identity.resolve(cfg, {'subject': 'invalid', 'name': '甲同学'}) is None
    assert (cfg['roots']['state'] / 'member-subjects.json').stat().st_mode & 0o077 == 0


def test_upload_identity_enforcement_and_member_cards_contract(env, monkeypatch):
    from research_weekly import member_drafts
    cfg, app, _ = env
    cfg['member_reports'] = {'require_identity': True}
    client = app.test_client()
    monkeypatch.setattr(results_management, 'member_identity', lambda: {'subject': 'a' * 64, 'name': '甲同学'})
    assert client.get('/api/member-identity').json['member']['id'] == 'alice'
    for uid, status in (('bob', 403), ('alice', 201)):
        assert client.post('/api/uploads', json={'member_id': uid, 'week': '2026-W50', 'fields': FIELDS}, headers=HEADERS).status_code == status
        assert client.post('/api/daily/uploads', json={'member_id': uid, 'date': '2026-12-12', 'fields': FIELDS}, headers=HEADERS).status_code == status
    monkeypatch.setattr(member_drafts, 'member_cards', lambda cfg, paths, week, today, member_id=None: {
        'schema_version': 1, 'week': week, 'members': [{'id': member_id}]})
    assert client.get('/api/team/member-progress?week=2026-W50&member=alice').json['members'] == [{'id': 'alice'}]
    assert client.get('/api/team/member-progress?week=invalid').status_code == 400
    assert client.get('/assets/member-progress.js').status_code == 200
    monkeypatch.setattr(results_management, 'member_identity', lambda: None)
    assert client.post('/api/uploads', json={'member_id': 'alice', 'week': '2026-W50', 'fields': FIELDS}, headers=HEADERS).status_code == 401
