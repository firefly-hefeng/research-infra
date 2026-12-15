"""Public metadata for team-owned notebook projects which have no formal project card yet."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

from .experiment_observations import _database
from .core import child, read_text
from .members import registered_members
from .notebook_projects import _catalog
from .period_reports import _team_root


def discoveries(cfg):
    path = child(cfg['roots']['state'], 'automatic-reports', 'project-index.json')
    if not path.is_file():
        return {}
    return json.loads(read_text(path, 12_000_000))['projects']


def report_members(cfg):
    """Read-side identities for team reports. Account archives never become registered logins."""
    people = registered_members(cfg)
    path = child(cfg['roots']['state'], 'automatic-reports', 'account-profiles.json')
    if not path.is_file():
        return people
    accounts = json.loads(read_text(path, 1_000_000))['profiles']
    registered = {m['id'] for m in people}
    return people + [p for uid, p in sorted(accounts.items()) if p['active'] and uid not in registered]


def notebook_memberships(cfg):
    from .notebook_projects import project_memberships
    from .project_mapping import public_view
    projects = {p['id']: dict(p, members=list(p['members'])) for p in project_memberships(cfg)}
    database = _database(cfg)
    if database.is_file():
        with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            has_scope = db.execute("SELECT 1 FROM sqlite_master WHERE name='visibility_receipts'").fetchone()
            withdrawn = db.execute('''SELECT DISTINCT r.project,r.member FROM roots r JOIN visibility_receipts v ON v.root=r.id
                WHERE v.hidden=1 AND NOT EXISTS (SELECT 1 FROM roots p WHERE p.project=r.project AND
                p.member=r.member AND p.active=1)''').fetchall() if has_scope else []
        if withdrawn:
            from .team_framework import read
            from .members import member_name_keys, split_member_names
            formal = {(p['id'], key) for level in read(cfg).get('levels', []) for p in level['projects']
                      for m in split_member_names(p.get('members', [])) for key in member_name_keys(m)}
            for pid, uid in withdrawn:
                if pid in projects:
                    projects[pid]['members'] = [m for m in projects[pid]['members'] if
                        m['id'] != uid or any((pid, k) in formal for k in member_name_keys(m['name']))]
                    if not projects[pid]['members'] and not any(fid == pid for fid, _ in formal):
                        del projects[pid]
    for pid, row in discoveries(cfg).items():
        project = projects.setdefault(pid, {'id': pid, 'name': row['name'], 'basis': 'discovered_project', 'members': []})
        existing = {m['id'] for m in project['members']}
        for member in row.get('contributors', []):
            if member['id'] not in existing:
                project['members'].append({'id': member['id'], 'name': member['name']})
                existing.add(member['id'])
    aliases = public_view(cfg)['aliases']
    return [project for pid, project in projects.items() if pid not in aliases]


def record_journals(cfg, projects):
    """Retain observed values and their revisions after the rolling report window closes."""
    path = child(cfg['roots']['state'], 'automatic-reports', 'project-journals.sqlite3')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS entries(
            project TEXT NOT NULL, source TEXT NOT NULL, day TEXT NOT NULL, revision INTEGER NOT NULL,
            observed TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(project,source,day,revision))''')
        for pid, project in projects.items():
            for event in project['activity']:
                key = pid, event['source_id'], event['date']
                body = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(',',':'))
                previous = db.execute('SELECT revision,record FROM entries WHERE project=? AND source=? AND day=? '
                                      'ORDER BY revision DESC LIMIT 1', key).fetchone()
                if not previous or previous[1] != body:
                    db.execute('INSERT INTO entries VALUES(?,?,?,?,?,?)',
                               (*key, previous[0]+1 if previous else 1, project['as_of'], body))


def journal_entries(cfg, entry):
    from .project_mapping import canonical_project, public_view
    path = child(cfg['roots']['state'], 'automatic-reports', 'project-journals.sqlite3')
    if not path.is_file():
        return [{**event, 'revision': 1, 'observed_at': entry['as_of']} for event in entry['activity']]
    pid = canonical_project(cfg, entry['id'])
    mapping = public_view(cfg)
    projects = [pid, *(old for old, target in mapping['aliases'].items() if target == pid)]
    visible_sources = {row['root_id'] for row in mapping['rows']
                       if row['project_id'] == pid and row['status'] not in ('unavailable', 'conflict')}
    # Current discovery activity is independently attributed even when the Feishu
    # service is unavailable; lack of a canonical match does not revoke its journal.
    visible_sources.update(event['source_id'] for event in entry['activity'])
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        rows = db.execute('SELECT record,revision,observed FROM entries WHERE project IN (' +
                          ','.join('?' for _ in projects) + ') ORDER BY day,source,observed,revision', projects)
        result, seen = [], set()
        for body, rev, observed in rows:
            record = json.loads(body)
            if body in seen or (mapping['rows'] and record['source_id'] not in visible_sources):
                continue
            seen.add(body)
            result.append({**record, 'revision': rev, 'observed_at': observed})
        return result


def directory_context(entry, offset, limit):
    events = sorted(entry['activity'], key=lambda x: (x['date'],x['source_id']), reverse=True)
    revision = sha256(json.dumps(entry, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {'schema_version': 1, 'mode': 'discovered_project', 'revision': revision,
            'project': {**{k: entry[k] for k in ('id','name','members','as_of','pending_merge')},
                        'contributors': entry.get('contributors', [])},
            'limitations': ['活动日期来自团队项目文件的修改时间。具体实验结论须有聚合指标或实验记录支持。'],
            'directory_activity': events[offset:offset+limit], 'experiments': [], 'metrics': [], 'result_evidence': [],
            'counts': {'directory_activity':len(events)}, 'offset':offset, 'limit':limit,
            'next_offset':offset+limit if offset+limit<len(events) else None,
            'notebook_url': '/progress/api/team/project-cards/' + entry['id'] + '/notebook.ipynb'}


def notebook_contexts(cfg, query_id=None, offset=0, limit=20):
    from .project_mapping import canonical_project, root_projects
    from .team_framework import read as framework_read
    database = _database(cfg)
    if not database.is_file():
        return []
    roster = {m['id']: m['name'] for m in registered_members(cfg)}
    names = {p['id']: p['name'] for p in _catalog(cfg)}
    names.update({p['id']: p['name'] for level in framework_read(cfg).get('levels', []) for p in level['projects']})
    if query_id:
        query_id = canonical_project(cfg, query_id)
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        effective = root_projects(cfg, db)
        query = 'SELECT id,project,member,path,observed,status FROM roots WHERE active=1'
        rows = db.execute(query + ' ORDER BY project,id')
        groups = {}
        for rid, project, uid, path, observed, status in rows:
            project = effective[rid][0]
            if query_id and project != query_id:
                continue
            if uid in roster and _team_root(path):
                groups.setdefault(project, []).append((rid, uid, observed, status))
        output = []
        for project, roots in groups.items():
            project_meta = {'id': project, 'name': names.get(project) or project,
                            'members': sorted({roster[r[1]] for r in roots}),
                            'as_of': max((r[2] or '' for r in roots), default=''),
                            'coverage': f'已归属团队项目目录 {len(roots)} 个，其中最近一次完整采集 {sum(r[3]=="ok" for r in roots)} 个。'}
            if query_id is None:
                output.append({**project_meta, 'basis': 'notebook_roots'})
                continue
            placeholders = ','.join('?' for _ in roots)
            identifiers = [r[0] for r in roots]
            filtered = f' FROM observations WHERE root IN ({placeholders})'
            total = db.execute('SELECT count(*)' + filtered, identifiers).fetchone()[0]
            rows = db.execute('SELECT id,version,present,updated,data' + filtered +
                              ' ORDER BY updated DESC,id LIMIT ? OFFSET ?', (*identifiers, limit, offset))
            observations = []
            for oid, version, present, modified, data in rows:
                record = json.loads(data)
                observations.append({'observation_id': oid, 'version': version, 'present': bool(present),
                                     'source_modified_at': modified, 'node': record.get('node'),
                                     'member_id': record['member_id'], 'state': record.get('state', 'unknown'),
                                     'metrics': {k: v for k,v in record.get('metrics', {}).items() if type(v) in (int,float)},
                                     'notebook_url': f"/progress/api/notebooks/{project}/{record['member_id']}?observation={oid}"})
            revision = sha256(json.dumps(roots, ensure_ascii=False).encode()).hexdigest()
            output.append({'schema_version': 1, 'mode': 'notebook_roots', 'revision': revision,
                           'project': {**project_meta, 'limitations': ['当前依据为可归属的项目目录观测，正式项目阶段与代表结论尚未发布。']},
                           'observations': observations, 'experiments': [], 'metrics': [], 'result_evidence': [],
                           'counts': {'observations': total}, 'offset': offset, 'limit': limit,
                           'next_offset': offset + limit if offset + limit < total else None,
                           'notebooks_url': '/progress/api/notebooks'})
    return output
