from copy import deepcopy
from datetime import date
import json
import sqlite3

import pytest

from research_weekly import core, period_reports, project_mapping as mapping, team_framework
from research_weekly.experiment_observations import _database, _schema
from test_system import env


@pytest.fixture
def framework(monkeypatch):
    doc = {'state': 'ready', 'revision': 'fw-v1', 'observed_at': '2026-12-12T04:00:00+08:00',
           'source_url': 'https://example.test/base/project', 'levels': [{'projects': [
               {'id': 'AD-S20', 'name': '认知筛查', 'record_id': 'rec-s20', 'members': ['甲同学']},
               {'id': 'OTHER', 'name': '其他研究', 'record_id': 'rec-other', 'members': ['乙同学']}]}]}
    monkeypatch.setattr(team_framework, 'read', lambda _cfg: deepcopy(doc))
    return doc


def resolver(cfg):
    return mapping.Resolver(cfg, *period_reports._allowed(cfg))


def resolve(r, **changes):
    source = dict(root_id='root', node='101', path='/data/users/alice/private-name/project',
                  member_id='alice', source_project_id='auto-source', source_name='认知筛查',
                  basis='public_project', observed_at='2026-12-12T04:00:00+08:00')
    source.update(changes)
    return r.resolve(**source)


def save(cfg, r):
    return mapping.reconcile(cfg, r, {'101': '2026-12-12T04:00:00+08:00'})


def test_name_only_suggests_and_explicit_member_mismatch_conflicts(env, framework):
    cfg, _, _ = env
    r = resolver(cfg)
    row = resolve(r)
    assert row['status'] == 'pending' and row['project_id'] == 'auto-source'
    assert row['suggestions'][0]['project_id'] == 'AD-S20'
    assert resolve(r, claimed_project_id='OTHER')['status'] == 'conflict'
    assert resolve(r, claimed_project_id='AD-S20')['status'] == 'confirmed'
    assert resolve(r, claimed_project_id='MISSING')['status'] == 'conflict'
    assert resolve(r, source_project_id='AD-S20', basis='registered_root')['status'] == 'confirmed'


def test_mapping_preview_does_not_register_unmatched_names_or_create_locks(env, framework):
    cfg, _, _ = env
    framework['levels'][0]['projects'][0]['members'].append('新加入的同学')
    state = cfg['roots']['state']
    before = set(state.rglob('*'))
    mapping._effective_state(cfg, mapping.read(cfg), framework)
    assert set(state.rglob('*')) == before
    assert not (state / 'notebook-member-ids.json').exists()


def test_member_alias_requires_unambiguous_roster_identity(env, framework):
    cfg, _, _ = env
    framework['levels'][0]['projects'][0]['members'] = ['张三']
    roster = {'one': {'name': '张三 (Alex)'}, 'two': {'name': '张三 (Bob)'}}
    r = mapping.Resolver(cfg, roster, {})
    assert not r.allowed('AD-S20', 'one')
    assert not r.allowed('AD-S20', 'two')
    r.projects['AD-S20']['members'] = ['张三 (Alex)']
    assert r.allowed('AD-S20', 'one')
    assert not r.allowed('AD-S20', 'two')


def test_registered_mlflow_sources_require_live_matching_root(env, framework):
    cfg, _, _ = env
    path = '/data/users/alice/project'
    r = resolver(cfg)
    resolve(r, path=path, source_project_id='H-1', basis='registered_root')
    doc = save(cfg, r)
    mapping.decide(cfg, 'root', 'AD-S20', expected_revision=doc['revision'], reviewer='admin')

    def sources():
        return mapping.member_source_projects(cfg, 'AD-S20', 'alice')

    assert sources() == ['AD-S20']
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
        db.execute('INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)',
                   ('root', '101', 'H-1', 'alice', path))
        db.commit()
        assert sources() == ['AD-S20', 'H-1']
        for column, value in [('node', '47'), ('project', 'H-2'), ('member', 'bob'),
                              ('path', path + '-new'), ('active', 0)]:
            db.execute('UPDATE roots SET node=?,project=?,member=?,path=?,active=1',
                       ('101', 'H-1', 'alice', path))
            db.execute(f'UPDATE roots SET {column}=?', (value,))
            db.commit()
            assert sources() == ['AD-S20'], column


def test_manual_decision_persists_revision_history_alias_and_private_paths(env, framework):
    cfg, _, _ = env
    r = resolver(cfg)
    resolve(r)
    initial = save(cfg, r)
    view = mapping.decide(cfg, 'root', 'AD-S20', expected_revision=initial['revision'], reviewer='admin')
    assert view['rows'][0]['status'] == 'confirmed'
    assert view['aliases'] == {'auto-source': 'AD-S20'}
    assert view['rows'][0]['feishu']['record_id'] == 'rec-s20'
    assert '/data/' not in json.dumps(view) and 'private-name' not in json.dumps(view)
    assert 'linux_uid' not in json.dumps(view) and 'source_fingerprint' not in json.dumps(view)
    current = resolver(cfg)
    assert resolve(current)['project_id'] == 'AD-S20'
    after = save(cfg, current)
    assert after['decisions']['root']['reviewer'] == 'admin'
    assert after['revision'] == view['revision']
    history = cfg['roots']['state'] / 'automatic-reports' / 'project-mapping-history'
    assert len(list(history.glob('*.json'))) == 2
    assert mapping._path(cfg).stat().st_mode & 0o077 == 0
    with pytest.raises(mapping.MappingConflict):
        mapping.decide(cfg, 'root', None, expected_revision=initial['revision'], reviewer='admin')
    with pytest.raises(ValueError, match='成员'):
        mapping.decide(cfg, 'root', 'OTHER', expected_revision=after['revision'], reviewer='admin')


def test_source_change_missing_feishu_and_retired_id_never_silently_rebind(env, framework):
    cfg, _, _ = env
    r = resolver(cfg)
    resolve(r)
    doc = save(cfg, r)
    mapping.decide(cfg, 'root', 'AD-S20', expected_revision=doc['revision'], reviewer='admin')
    assert resolve(resolver(cfg), path='/data/users/alice/new/project')['status'] == 'conflict'
    framework['levels'][0]['projects'][0]['record_id'] = 'rec-reused'
    assert resolve(resolver(cfg))['status'] == 'conflict'
    framework['levels'][0]['projects'] = []
    framework['revision'] = 'fw-v2'
    fresh = resolver(cfg)
    assert resolve(fresh)['status'] == 'unavailable'
    doc = save(cfg, fresh)
    assert doc['decisions']['root']['project_id'] == 'AD-S20' and not doc['aliases']
    framework.update(state='unavailable', revision=None)
    assert mapping.public_view(cfg)['stale']
    fresh = resolver(cfg)
    resolve(fresh)
    assert save(cfg, fresh)['decisions'] == doc['decisions']


def test_missing_root_preserves_history_and_concurrent_review_is_not_overwritten(env, framework):
    cfg, _, _ = env
    r = resolver(cfg)
    resolve(r)
    initial = save(cfg, r)
    running = resolver(cfg)
    resolve(running)
    decision = mapping.decide(cfg, 'root', 'AD-S20', expected_revision=initial['revision'], reviewer='admin')
    with pytest.raises(mapping.MappingConflict):
        save(cfg, running)
    assert mapping.read(cfg)['revision'] == decision['revision']
    missing = save(cfg, resolver(cfg))
    assert len(missing['rows']) == 1 and missing['rows'][0]['status'] == 'unavailable'
    assert missing['decisions']['root']['project_id'] == 'AD-S20' and not missing['aliases']


def test_existing_human_inventory_ids_resolve_without_name_guessing(env, framework):
    from openpyxl import Workbook
    from research_weekly.team_inventory import CANDIDATE_FIELDS, FILENAME
    cfg, _, _ = env
    folder = cfg['roots']['state'] / 'team-inventory'
    folder.mkdir()
    path = folder / FILENAME
    def write(owner='甲同学', directory='101 /data/users/alice/private-name/project', duplicate=False):
        book = Workbook()
        page = book.active
        page.title = '项目总表'
        for row in [['项目总表'], ['人工登记'], list(CANDIDATE_FIELDS.values())]:
            page.append(row)
        item = {'id': 'H-032', 'name': '任意名称不参与匹配', 'project_id': 'AD-S20', 'owner': owner,
                'directory': directory, 'host': '101'}
        page.append([item.get(k, '') for k in CANDIDATE_FIELDS])
        if duplicate:
            item['project_id'] = 'OTHER'
            page.append([item.get(k, '') for k in CANDIDATE_FIELDS])
        book.save(path)
        book.close()
    write()
    r = resolver(cfg)
    mapped = resolve(r, source_project_id='H-032', basis='registered_root')
    assert mapped['status'] == 'confirmed' and mapped['project_id'] == 'AD-S20'
    assert mapped['reviewed_inventory'] and not mapped['manual']
    assert save(cfg, r)['aliases'] == {'H-032': 'AD-S20'}
    write(directory='47 /data/users/alice/other')
    assert resolve(resolver(cfg), source_project_id='H-032', basis='registered_root')['status'] != 'confirmed'
    write(owner='乙同学')
    assert resolve(resolver(cfg), source_project_id='H-032', basis='registered_root')['status'] != 'confirmed'
    write(duplicate=True)
    assert resolve(resolver(cfg), source_project_id='H-032', basis='registered_root')['status'] == 'conflict'


def test_published_registry_reuses_exact_sources_but_keeps_mixed_projects_unmerged(env, framework, monkeypatch):
    cfg, _, _ = env
    root = '/data/users/alice/s20'
    monkeypatch.setattr(mapping, '_inventory_links', lambda cfg: [
        {'id': 'H-032', 'owner': '甲同学', 'directory': '101 ' + root, 'project_id': ''}])
    revision = 'a' * 64
    doc = {'schema_version': 1, 'revision': revision, 'review_status': 'automatic',
           'projects': [{'id': 'AD-S20', 'record_ids': ['H-032']}],
           'records': [{'id': 'H-032', 'owner': '甲同学', 'project_id': 'AD-S20',
                        'secondary_project_ids': [], 'source_ids': ['N142L1']}],
           'sources': [{'id': 'N142L1', 'host': '101', 'path': root + '/README.zh-CN.md',
                        'sha256': 'b' * 64, 'status': '与历史原件一致'}]}
    output = cfg['roots']['state'] / 'research-results'
    core.atomic_write(output / 'current', revision)
    core.write_json(output / revision / 'catalogue.json', doc)
    r = resolver(cfg)
    row = resolve(r, path=root, source_project_id='H-032', basis='registered_root')
    assert row['status'] == 'confirmed' and row['project_id'] == 'AD-S20'
    assert row['registered_sources'] == [{'registry': 'published_registry', 'revision': revision}]
    assert not row['manual'] and not row['reviewed_inventory']
    assert save(cfg, r)['aliases'] == {'H-032': 'AD-S20'}
    assert resolve(resolver(cfg), path=root + '-other', source_project_id='H-032', basis='registered_root')['status'] != 'confirmed'
    assert resolve(resolver(cfg), path=root, node='47', source_project_id='H-032', basis='registered_root')['status'] != 'confirmed'
    assert resolve(resolver(cfg), path=root, member_id='bob', source_project_id='H-032', basis='registered_root')['status'] != 'confirmed'
    doc['records'][0]['secondary_project_ids'] = ['OTHER']
    core.write_json(output / revision / 'catalogue.json', doc)
    assert resolve(resolver(cfg), path=root, source_project_id='H-032', basis='registered_root')['status'] == 'conflict'
    # Explicit reviewed file links match their exact containing root, not a broad parent directory.
    core.write_json(cfg['roots']['state'] / 'team-inventory' / 'material-links.json',
                    {'version': 1, 'links': [{'project_id': 'AD-S20', 'name': 'S20 共享推理',
                                              'host': '101', 'path': root + '/README.zh-CN.md'}]})
    assert resolve(resolver(cfg), path=root, source_project_id='auto-new')['status'] == 'confirmed'
    assert resolve(resolver(cfg), path='/data/users/alice', source_project_id='auto-new')['status'] != 'confirmed'


def test_multiple_roots_merge_before_activity_observation_and_bindings(env, framework, tmp_path, monkeypatch):
    from research_weekly import project_discovery
    cfg, app, _ = env
    cfg['notebooks'] = {'projects': [{'id': f'H-{n}', 'name': '候选研究', 'members': ['alice']} for n in (1, 2)]}
    monkeypatch.setattr(project_discovery, 'lab_accounts', lambda: {'alice': 1001})
    with sqlite3.connect(_database(cfg)) as db:
        _schema(db)
        for n in (1, 2):
            db.execute('INSERT INTO roots(id,node,project,member,path,active) VALUES(?,?,?,?,?,1)',
                       (f'root{n}', '101', f'H-{n}', 'alice', f'/data/users/alice/project{n}'))
            record = {'updated_at': '2026-12-12T04:00:00+00:00', 'member_id': 'alice',
                      'state': 'finished', 'metrics': {'auc': .8}}
            db.execute('INSERT INTO observations(id,root,updated,seen,present,version,data) VALUES(?,?,?,?,1,1,?)',
                       (f'obs{n}', f'root{n}', record['updated_at'], record['updated_at'], json.dumps(record)))
    path = tmp_path / 'scan.json'
    core.write_json(path, {'schema_version': 1, 'node': '101', 'observed_at': '2026-12-12T04:00:00+00:00',
                          'roots': [{'root_id': f'root{n}', 'status': 'ok', 'linux_account': 'alice', 'linux_uid': 1001,
                                     'days': {'2026-12-12': {'代码': n}}} for n in (1, 2)]})
    snapshots, today = {'101': path}, date(2026, 12, 12)
    period_reports.refresh(cfg, snapshots, today)
    from research_weekly import notebooks
    with notebooks.database(cfg) as db:
        notebooks.ensure_books(db, [('H-1', 'alice')], '2026-12-12')
        db.execute('INSERT INTO entries VALUES(?,?,?,?,?)',
                   ('H-1', 'alice', 'old-note', '2026-12-12', json.dumps({'question': '保留原始记录'})))
    for n in (1, 2):
        mapping.decide(cfg, f'root{n}', 'AD-S20', expected_revision=mapping.read(cfg)['revision'], reviewer='admin')
    result = period_reports.refresh(cfg, snapshots, today)
    _, projects, activity, evidence, _, _, _, bindings, _ = period_reports._collect(cfg, snapshots, today, today)
    assert activity['alice', today] == {'AD-S20': {'代码': 3}}
    assert {r['project'] for r in evidence['alice', today].values()} == {'AD-S20'}
    assert len(bindings) == 2 and {r['project_id'] for r in bindings} == {'AD-S20'}
    assert projects['AD-S20', 'alice'] == '认知筛查'
    assert result['mapping']['counts'] == {'confirmed': 2}
    from research_weekly import experiment_observations as observations, project_context
    assert observations.observation_counts(cfg) == {('AD-S20', 'alice'): 2}
    assert observations.observations_page(cfg, 'AD-S20', 'alice')['total'] == 2
    assert observations.observations_page(cfg, 'H-1', 'alice')['total'] == 2
    assert len(observations.observation_references(cfg, 'AD-S20', 'alice')['observations']) == 2
    assert observations.observation_detail(cfg, 'AD-S20', 'alice', 'obs1')['metrics'] == {'auc': .8}
    assert observations.observation_versions(cfg, 'AD-S20', 'alice', 'obs1')['current_revision'] == 1
    assert project_context.notebook_contexts(cfg, 'H-1')[0]['project']['id'] == 'AD-S20'
    assert project_context.notebook_contexts(cfg, 'AD-S20')[0]['counts'] == {'observations': 2}
    assert observations.observations_page(cfg, 'AD-S20', 'bob')['total'] == 0
    assert 'H-1' not in {p['id'] for p in project_context.notebook_memberships(cfg)}
    assert notebooks.book(cfg, 'H-1', 'alice')[0]['id'] == 'AD-S20'
    assert notebooks.book_entries(cfg, 'AD-S20', 'alice')[0]['question'] == '保留原始记录'
    with notebooks.database(cfg) as db:
        assert db.execute('SELECT project FROM entries WHERE id=?', ('old-note',)).fetchone()[0] == 'H-1'
    # Withdrawal takes effect without waiting for a new mapping refresh.
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("UPDATE roots SET active=0 WHERE id='root1'")
        db.execute("INSERT INTO withdrawn_observations(id,root,version) VALUES('obs1','root1',1)")
    assert observations.observation_detail(cfg, 'AD-S20', 'alice', 'obs1') is None
    assert observations.observations_page(cfg, 'AD-S20', 'alice')['total'] == 1
    assert not observations.cached_book_visible(cfg, 'AD-S20', 'alice')
    before = mapping.read(cfg)
    path.write_text('{}')
    with pytest.raises(ValueError):
        period_reports.refresh(cfg, snapshots, today)
    assert mapping.read(cfg) == before
