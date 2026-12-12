from datetime import date, datetime, timezone
import json
import os
import pwd
import sqlite3

import pytest

from research_weekly import core, period_reports
from research_weekly.experiment_observations import _database, _schema
from research_weekly.results_agent import collect_sources
from test_system import env, FIELDS, HEADERS, seed


def test_scanner_metadata_only_excludes_private_backup_and_symlink(tmp_path):
    tmp_path.chmod(0o755)
    (tmp_path / 'code.py').write_text('PRIVATE BODY')
    (tmp_path / 'code.py').chmod(0o644)
    (tmp_path / 'private').mkdir()
    (tmp_path / 'private' / 'case.py').write_text('EXCLUDED')
    (tmp_path / 'backup').mkdir()
    (tmp_path / 'backup' / 'copy.py').write_text('EXCLUDED')
    (tmp_path / 'link.py').symlink_to(tmp_path / 'code.py')
    (tmp_path / 'locked').mkdir(mode=0o700)
    (tmp_path / 'locked' / 'hidden_code.py').write_text('EXCLUDED')
    rule = {'path': str(tmp_path)}
    counts, status = period_reports._root_activity(rule, set(), 0, datetime.now().timestamp() + 3)
    assert status == 'ok' and sum(day['代码'] for day in counts.values()) == 1
    assert 'PRIVATE' not in str(counts) and '.py' not in str(counts)
    assert period_reports._team_root('/data/users/alice/team-project')
    assert not period_reports._team_root('/data/users/alice/private/cases')
    assert not period_reports._team_root('/data/share/models/team')


def test_agent_instruction_updates_do_not_count_as_project_research_documents(tmp_path):
    tmp_path.chmod(0o755)
    notes = tmp_path / 'notes'
    notes.mkdir()
    notes.chmod(0o755)
    rule = {'path': str(tmp_path)}
    end = datetime.now().timestamp() + 60
    for path in (tmp_path / 'AGENTS.md', notes / 'AGENTS.override.md', notes / 'agents.MD'):
        path.touch()
        path.chmod(0o644)
    counts, status = period_reports._root_activity(rule, set(), 0, end)
    assert status == 'ok' and not counts

    for path in (tmp_path / 'README.md', notes / 'evaluation-agents.md', notes / 'results.rst'):
        path.touch()
        path.chmod(0o644)
    counts, status = period_reports._root_activity(rule, set(), 0, end)
    assert status == 'ok' and sum(day['研究文档'] for day in counts.values()) == 3


def test_access_mask_alone_does_not_grant_lab_access(monkeypatch):
    import struct
    from types import SimpleNamespace
    from research_weekly import team_access as discovery
    monkeypatch.setattr(discovery, '_readers_gid', lambda:992)
    monkeypatch.setattr(discovery, '_member_groups', lambda gid: {1005: {992, 1001}, 1006: {992}})
    st = SimpleNamespace(st_gid=1001, st_mode=0o750)
    base = [(1,7,0),(2,5,1005),(4,0,0),(16,5,0),(32,0,0)]
    def acl(entries):
        return b'\x02\x00\x00\x00' + b''.join(struct.pack('<HHI',*item) for item in entries)
    monkeypatch.setattr(os, 'getxattr', lambda *a,**kw: acl(base))
    assert not discovery.team_readable(st, 3, 5)
    monkeypatch.setattr(os, 'getxattr', lambda *a,**kw: acl([*base,(8,5,992)]))
    assert discovery.team_readable(st, 3, 5)
    denied = [(1,7,0),(2,0,1005),(4,0,0),(8,5,992),(16,5,0),(32,5,0)]
    monkeypatch.setattr(os, 'getxattr', lambda *a,**kw: acl(denied))
    assert not discovery.team_readable(st, 3, 5)
    denied[1] = (2,0,1234567)
    assert discovery.team_readable(st, 3, 5)
    monkeypatch.setattr(os, 'getxattr', lambda *a,**kw: acl([(1,7,0),(4,0,0),(32,5,0)]))
    assert not discovery.team_readable(st, 3, 5)



def test_reports_publish_reader_download_manual_override_and_period_boundaries(env, tmp_path):
    cfg, app, _ = env
    cfg['notebooks'] = {'projects': [{'id': 'project', 'name': '团队项目', 'members': ['alice']}]}
    cfg['demo'] = True
    database = _database(cfg)
    with sqlite3.connect(database) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,node,project,member,path,active) VALUES ('root','101','project','alice','/data/users/alice/demo',1)")
        obs = {'updated_at': '2026-12-06T16:05:00+00:00', 'metrics': {'f1': .8}, 'state': 'finished'}
        db.execute('INSERT INTO observations(id,root,updated,version,data) VALUES (?,?,?,?,?)',
                   ('abc123', 'root', obs['updated_at'], 1, json.dumps(obs)))
    today = date(2026, 12, 7)
    captures = {}
    for node in ('47', '101'):
        path = tmp_path / (node + '.json')
        core.write_json(path, {'schema_version': 1, 'node': node, 'observed_at': '2026-12-07T09:00:00+00:00',
                               'roots': [{'root_id': 'root', 'status':'ok', 'days':{'2026-12-06':{'代码':2}}}] if node == '101' else []})
        captures[node] = path
    result = period_reports.refresh(cfg, captures, today)
    assert result['members_with_roots'] == 1
    assert 'daily' not in result and 'weekly' not in result
    client = app.test_client()
    week = '2026-W50'
    feed = client.get('/api/team/activity', query_string={'week': week, 'member': 'alice'}).get_json()
    assert not feed['daily_records'] and not feed['weekly_reports']
    for kind, period in [('daily','2026-12-07'),('weekly',week)]:
        reply = period_reports.draft(cfg, captures, {'id':'alice','name':'甲同学'}, kind, period, today)
        assert 'f1=0.8' in reply['fields']['results']
        assert '2 份' not in reply['fields']['done']
        assert not period_reports.auto_path(cfg,'alice',kind,period).exists()
    assert client.get('/api/report-source/daily/alice/2026-12-07').status_code == 404
    assert client.get('/api/daily/uploads').status_code != 200
    assert client.post('/api/daily/uploads', headers=HEADERS, json={'member_id':'alice','date':'2026-12-07','fields': FIELDS}).status_code == 201
    seed(cfg, 'alice', week, '人工报告')
    feed = client.get('/api/team/activity', query_string={'week': week, 'member': 'alice'}).get_json()
    assert feed['daily_records'][0]['fields'] == FIELDS
    assert feed['weekly_reports'][0]['fields']['done'] == '人工报告'
    assert 'origin' not in feed['weekly_reports'][0]


def test_snapshot_source_must_belong_to_its_node():
    with pytest.raises(ValueError, match='节点'):
        collect_sources([('snap', {'host': '47', 'roots': [{'project_id': 'p', 'sources': [
            {'id':'x','host':'101','text':'example'}]}]})], 10, {})


def test_inventory_membership_disappears_when_its_only_evidence_is_withdrawn(env):
    from research_weekly.project_context import notebook_memberships
    cfg,_,_=env
    cfg['notebooks']={'projects':[{'id':'legacy','name':'目录候选','members':['alice']}]}
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,project,member,active) VALUES('r','legacy','alice',0)")
        db.execute("INSERT INTO visibility_receipts VALUES('r','hash',1)")
    assert not any(p['id']=='legacy' for p in notebook_memberships(cfg))
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("INSERT INTO roots(id,project,member,active) VALUES('s','legacy','alice',1)")
    assert any(p['id']=='legacy' for p in notebook_memberships(cfg))


def test_linux_account_archives_do_not_register_people_and_link_preserves_source(env, tmp_path, monkeypatch):
    from pathlib import Path
    from research_weekly import project_discovery as discover
    from research_weekly.project_context import discoveries, notebook_memberships, report_members, journal_entries
    from research_weekly.members import registered_members
    cfg, app, _ = env
    cfg['demo'] = True
    from test_project_cards import workbook
    from research_weekly.team_inventory import FILENAME
    inventory = cfg['roots']['state'] / 'team-inventory'
    inventory.mkdir()
    workbook(inventory / FILENAME)
    cfg['notebooks'] = {'projects': [{'id':'official','name':'正式项目','members':['alice']}]}
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
    monkeypatch.setattr(discover, 'lab_accounts', lambda: {'anon':1028})
    uid = discover.account_id('anon',1028)
    root = Path('/data/share/public/anon/research')
    pid = discover.candidate_id('101',root)
    row = {'path':str(root), 'candidate_id':pid, 'node':'101','account':'anon','linux_uid':1028,
           'source_account_id':uid,'member_id':uid,'basis':'public_project','claimed_project_id':'',
           'name':'课题组项目','status':'ok','days':{}}
    remote = tmp_path/'scan.json'
    snap = {'schema_version':1,'node':'101','observed_at':'2026-12-07T09:00:00+00:00','roots':[],
            'discovered':[row, dict(row, linux_uid=1031, name='错误UID'), dict(row, account='rmp', name='服务账号')]}
    core.write_json(remote,snap)
    result = period_reports.refresh(cfg, {'101':remote}, date(2026,12,7))
    assert result['unmatched_accounts']==1 and result['bindings']==1
    assert uid not in {r['id'] for r in registered_members(cfg)} and not (cfg['roots']['members']/uid).exists()
    assert {r['id'] for p in notebook_memberships(cfg) if p['id']==pid for r in p['members']} == {uid}
    client = app.test_client()
    reply = client.get('/api/team/activity?week=2026-W50&member='+uid).get_json()
    index = client.get('/api/team/project-cards/context-index?q='+uid).get_json()
    assert index['count']==1 and index['projects'][0]['contributors'][0]['id']==uid
    assert not reply['daily_records'] and not reply['weekly_reports']
    row['days']={'2026-12-07':{'代码':2}}
    core.write_json(remote,snap)
    period_reports.refresh(cfg, {'101':remote}, date(2026,12,7))
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("INSERT INTO roots(id,node,project,member,path,active) VALUES ('known','101','official','alice','/data/users/anon/known',1)")
    result = period_reports.refresh(cfg, {'101':remote}, date(2026,12,7))
    assert result['unmatched_accounts']==0
    profile = next(m for m in report_members(cfg) if m['id']==uid)
    assert profile['linked_member_id']=='alice'
    logs = journal_entries(cfg, discoveries(cfg)[pid])
    assert [e['member_id'] for e in logs]==[uid,'alice']
    assert all(e['source_account_id']==uid for e in logs)
    bindings = json.loads((cfg['roots']['state']/'automatic-reports'/'bindings.json').read_text())['bindings']
    assert [(b['source_account_id'],b['member_id']) for b in bindings]==[(uid,'alice')]
    assert (cfg['roots']['state']/'automatic-reports'/'bindings.json').stat().st_mode & 0o077 == 0
    snap['discovered']=[]
    core.write_json(remote,snap)
    period_reports.refresh(cfg, {'101':remote}, date(2026,12,7))
    assert client.get('/api/report-source/daily/'+uid+'/2026-12-07').status_code == 404


def test_context_directory_and_notebook_fallback_exclude_private_roots(env):
    from test_project_cards import workbook
    from research_weekly.team_inventory import FILENAME
    cfg, app, _ = env
    folder = cfg['roots']['state'] / 'team-inventory'
    folder.mkdir()
    workbook(folder / FILENAME)
    cfg['notebooks'] = {'projects': [{'id':'candidate','name':'公开项目','members':['alice']}]}
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
        for rid, pid, path in [('yes', 'candidate', '/data/users/alice/demo'), ('no','private-one','/data/users/alice/private/demo')]:
            db.execute('INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)', (rid,'101',pid,'alice',path))
            record = {'member_id':'alice','node':'101','metrics':{'f1':.7},'directory':path}
            db.execute('INSERT INTO observations(id,root,updated,version,data) VALUES (?,?,?,?,?)',
                       ('obs-'+rid,rid,'2026-12-07',1,json.dumps(record)))
    client = app.test_client()
    index = client.get('/api/team/project-cards/context-index?q=公开').get_json()
    by_id = client.get('/api/team/project-cards/context-index?q=alice').get_json()
    assert 'candidate' in {p['id'] for p in by_id['projects']}
    assert 'private-one' not in {p['id'] for p in by_id['projects']}
    assert [p['id'] for p in index['projects']] == ['candidate']
    result = client.get('/api/team/project-cards/candidate/context').get_json()
    assert result['mode']=='notebook_roots' and result['counts']['observations']==1
    assert result['observations'][0]['metrics']=={'f1':.7} and '/data/' not in str(result)
    assert client.get('/api/team/project-cards/private-one/context').status_code == 404


def test_discovery_reads_only_public_projects_or_explicit_local_marker(tmp_path, monkeypatch):
    from research_weekly import project_discovery as discovery
    local, public = tmp_path/'local', tmp_path/'public'
    monkeypatch.setattr(discovery, 'LOCAL', local)
    monkeypatch.setattr(discovery, 'PUBLIC', public)
    account = pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setattr(discovery, 'lab_accounts', lambda: {account: os.getuid()})
    rules = [{'node':'101', 'path':str(local/account/'reviewed'), 'member_id':'alice'}]
    for parent, name in [(public,'team-code'), (public,'symlink-project'), (public,'private'),
                          (local,'only-personal'), (local,'team-marked')]:
        path = parent/account/name
        path.mkdir(parents=True)
        (parent/account).chmod(0o755)
        path.chmod(0o755)
        if name == 'symlink-project':
            (path/'pyproject.toml').symlink_to(tmp_path)
        else:
            (path/'train.py').write_text('DO NOT READ')
            (path/'README.md').write_text('RAW TEAM OR PRIVATE CONTENT')
    marker = local/account/'team-marked'/'sounex-project.json'
    marker.write_text(json.dumps({'visibility':'team','project_id':'P1','name':'共享项目'}))
    marker.chmod(0o644)
    found, stats = discovery.find_projects(rules,'101',period_reports._eligible_dir,public=public,local=local)
    assert {row['name'] for row in found} == {'team-code','共享项目'}
    assert 'RAW' not in str(found) and 'DO NOT READ' not in str(found)
    assert len({r['candidate_id'] for r in found})==2
    marker.write_text('{"visibility":"private"}')
    found, _ = discovery.find_projects(rules,'101',period_reports._eligible_dir,public=public,local=local)
    assert [row['name'] for row in found]==['team-code']


def test_new_public_project_contributes_to_day_week_agent_context_and_electronic_notebook(env, tmp_path):
    from research_weekly.project_discovery import candidate_id
    from research_weekly.team_inventory import FILENAME
    from test_project_cards import workbook
    from pathlib import Path
    cfg, app, _ = env
    folder = cfg['roots']['state'] / 'team-inventory'
    folder.mkdir()
    workbook(folder / FILENAME)
    cfg['notebooks'] = {'projects': [{'id':'known','name':'已知项目','members':['alice']}]}
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,node,project,member,path,active) VALUES ('root','101','known','alice','/data/users/linuxalice/known',1)")
    base = Path('/data/share/public/linuxalice/new-project')
    pid = candidate_id('101',base)
    snap = tmp_path/'public.json'
    item = {'path':str(base),'candidate_id':pid,'node':'101','account':'linuxalice','member_id':'alice',
            'basis':'public_project','claimed_project_id':'unknown','name':'新项目','status':'ok','days':{'2026-12-07':{'代码':3}}}
    document = {'schema_version':1,'node':'101','observed_at':'2026-12-07T09:00:00+00:00','roots':[], 'discovered':[item]}
    core.write_json(snap, document)
    period_reports.refresh(cfg,{'101':snap},date(2026,12,7))
    client = app.test_client()
    result = client.get(f'/api/team/project-cards/{pid}/context').get_json()
    assert result['project']['pending_merge'] and result['directory_activity'][0]['files']=={'代码':3}
    assert str(base) not in str(result)
    journal = client.get(result['notebook_url'].removeprefix('/progress')).get_json()
    assert journal['nbformat']==4 and '代码 3 份' in journal['cells'][0]['source']
    assert client.get('/api/team/project-cards/context-index?q=新项目').get_json()['count']==1
    feed = client.get('/api/team/activity?week=2026-W50&member=alice').get_json()
    assert not feed['daily_records'] and not feed['weekly_reports']
    assert '代码 3 份' in period_reports.draft(cfg, {'101':snap}, {'id':'alice','name':'甲同学'}, 'daily', '2026-12-07', date(2026,12,7))['fields']['done']
    # A later snapshot revises the mtime-based file count. Preserve both observations in the journal.
    item['days']['2026-12-07']['代码'] = 4
    core.write_json(snap,document)
    period_reports.refresh(cfg,{'101':snap},date(2026,12,7))
    period_reports.refresh(cfg,{'101':snap},date(2026,12,7))
    history = client.get(result['notebook_url'].removeprefix('/progress')).get_json()['cells'][0]['source']
    assert history.count('修订 1')==1 and history.count('修订 2')==1
    assert '代码 4 份' in history and '代码 3 份' in history
    document['discovered']=[]
    core.write_json(snap,document)
    period_reports.refresh(cfg,{'101':snap},date(2026,12,7))
    assert client.get(f'/api/team/project-cards/{pid}/context').status_code==404
    assert not client.get('/api/team/activity?week=2026-W50&member=alice').get_json()['daily_records']

def test_draft_endpoint_ownership_empty_and_submit(env, tmp_path, monkeypatch):
    from research_weekly import app as web, results_management
    cfg, app, _ = env
    cfg['report_snapshot_dir'] = tmp_path
    today = date(2026,12,7)
    monkeypatch.setattr(web, 'now', lambda cfg: datetime(2026,12,7,10,tzinfo=period_reports.ZONE))
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
    for node in ('47','101'):
        core.write_json(tmp_path/f'activity-{node}.json', {'schema_version':1, 'node':node,
            'observed_at':'2026-12-07T09:00:00+00:00','roots':[]})
    client = app.test_client()
    request = {'member_id':'alice','kind':'weekly','period':'2026-W50'}
    def post(**changed):
        return client.post('/api/report-draft', headers=HEADERS, json={**request, **changed})
    monkeypatch.setattr(results_management,'member_identity',lambda: None)
    assert post().status_code == 401
    monkeypatch.setattr(results_management,'member_identity',lambda: {'subject': 'b' * 64, 'name':'乙同学'})
    assert post().status_code == 403
    monkeypatch.setattr(results_management,'member_identity',lambda: {'subject': 'a' * 64, 'name':'甲同学'})
    assert client.get('/api/report-draft').status_code == 405
    assert post(period='2026-W53').status_code == 400
    assert post(kind='daily',period='2026-02-30').status_code == 400
    assert post().get_json()['fields'] is None
    assert client.post('/api/daily/uploads',headers=HEADERS,json={'member_id':'alice','date':today.isoformat(),'fields':FIELDS}).status_code == 201
    draft = post().get_json()
    fields = draft['fields']
    assert FIELDS['done'] in fields['done']
    assert any(source['date'] == today.isoformat() and source['type'] == 'submitted_daily' for source in draft['sources'])
    assert FIELDS['next'] not in fields['next']
    assert not (cfg['roots']['members']/'alice'/'reports'/'2026-W50.md').exists()
    fields['next'] = '经成员确认的下周计划'
    response = client.post('/api/uploads',headers=HEADERS, json={'member_id':'alice','week':'2026-W50','fields':fields})
    assert response.status_code == 201
    assert fields['next'] in (cfg['roots']['members']/'alice'/'reports'/'2026-W50.md').read_text()
