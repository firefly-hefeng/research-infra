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
    path = child(cfg['roots']['state'], 'automatic-reports', 'project-journals.sqlite3')
    if not path.is_file():
        return [{**event, 'revision': 1, 'observed_at': entry['as_of']} for event in entry['activity']]
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        rows = db.execute('SELECT record,revision,observed FROM entries WHERE project=? ORDER BY day,source,revision',
                          (entry['id'],))
        return [{**json.loads(body),'revision': rev,'observed_at': observed} for body,rev,observed in rows]


def directory_context(entry, offset, limit):
    events = sorted(entry['activity'], key=lambda x: (x['date'],x['source_id']), reverse=True)
    revision = sha256(json.dumps(entry, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {'schema_version': 1, 'mode': 'discovered_project', 'revision': revision,
            'project': {k: entry[k] for k in ('id','name','members','as_of','pending_merge')},
            'limitations': ['活动日期来自团队项目文件的修改时间。具体实验结论须有聚合指标或实验记录支持。'],
            'directory_activity': events[offset:offset+limit], 'experiments': [], 'metrics': [], 'result_evidence': [],
            'counts': {'directory_activity':len(events)}, 'offset':offset, 'limit':limit,
            'next_offset':offset+limit if offset+limit<len(events) else None,
            'notebook_url': '/progress/api/team/project-cards/' + entry['id'] + '/notebook.ipynb'}


def notebook_contexts(cfg, query_id=None, offset=0, limit=20):
    database = _database(cfg)
    if not database.is_file():
        return []
    roster = {m['id']: m['name'] for m in registered_members(cfg)}
    names = {p['id']: p['name'] for p in _catalog(cfg)}
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        query = 'SELECT id,project,member,path,observed,status FROM roots WHERE active=1'
        rows = db.execute(query + (' AND project=?' if query_id else '') + ' ORDER BY project,id',
                          (query_id,) if query_id else ())
        groups = {}
        for rid, project, uid, path, observed, status in rows:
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
