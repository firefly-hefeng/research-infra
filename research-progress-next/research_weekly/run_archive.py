"""Compact, member-visible projections of terminal runs in the team notebook publication ledger."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

from .core import child
from .project_context import notebook_memberships


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS archived_runs (
        pid TEXT NOT NULL, uid TEXT NOT NULL, ident TEXT NOT NULL, source TEXT NOT NULL,
        status TEXT NOT NULL, start_time INTEGER, end_time INTEGER, metrics TEXT NOT NULL,
        PRIMARY KEY(pid,uid,ident))""")


def summary(project_id, member_id, run, metric_selector):
    """The publisher obtained this record from the exact research/<project>/<member> experiment."""
    if (not isinstance(run.get('id'), str) or not re.fullmatch('[0-9a-f]{32}', run['id'])
            or member_id.startswith('linux-')
            or run.get('status') not in ('FINISHED', 'FAILED', 'KILLED')
            or run.get('tracking_scope') not in (None, '', 'team')
            or run.get('project_id') not in (None, '', project_id)
            or run.get('member_id') not in (None, '', member_id)):
        return None
    metrics = run.get('metrics', {})
    selected = {name: metrics[name] for name in metric_selector(metrics)}
    return (run['status'], run.get('start_time'), run.get('end_time'),
            json.dumps(selected, ensure_ascii=False, allow_nan=False, separators=(',', ':')))


def previous_rows(db, pid, uid, only_run=None):
    sql = 'SELECT ident,source,status,start_time,end_time,metrics FROM archived_runs WHERE pid=? AND uid=?'
    args = (pid, uid)
    if only_run is not None:
        sql += ' AND ident=?'
        args += (only_run,)
    return {row[0]: row[1:] for row in db.execute(sql, args)}


def reconcile(db, pid, uid, previous, current):
    """Compare against the pre-scan snapshot so a concurrent single-run publication survives."""
    db.executemany('DELETE FROM archived_runs WHERE pid=? AND uid=? AND ident=? AND source=?',
                   [(pid, uid, rid, previous[rid][0]) for rid in previous.keys() - current.keys()])
    db.executemany("""INSERT OR REPLACE INTO archived_runs
                      SELECT ?,?,?,?,?,?,?,? WHERE EXISTS (
                      SELECT 1 FROM files WHERE pid=? AND uid=? AND kind='run' AND ident=? AND source=?)""",
                   [(pid, uid, rid, *row, pid, uid, rid, row[0])
                    for rid, row in current.items() if previous.get(rid) != row])


def file_ids(cfg, pid, uid):
    base = Path(cfg.get('notebooks', {}).get('capture_state') or cfg['roots']['state'])
    try:
        directory = child(base, 'generated-notebooks', pid, uid, 'run')
        with os.scandir(directory) as entries:
            return {f.name[:-6] for f in entries if f.name.endswith('.ipynb')
                    and f.is_file(follow_symlinks=False)}
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return set()


def _authorized_pairs(cfg, pid, uids):
    """Include old publication IDs only through a current, active reviewed root."""
    from .experiment_observations import _database
    from .project_mapping import member_source_projects, root_projects
    from .period_reports import _team_root
    pairs = {(pid, uid) for uid in uids}
    for uid in uids:
        for source_pid in member_source_projects(cfg, pid, uid):
            pairs.add((source_pid, uid))
    database = _database(cfg)
    if not database.is_file():
        return pairs
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
        db.execute('BEGIN')
        effective = root_projects(cfg, db)
        for rid, source, uid, path in db.execute('SELECT id,project,member,path FROM roots WHERE active=1'):
            if uid in uids and effective.get(rid) == (pid, uid) and _team_root(path):
                pairs.add((source, uid))
    return pairs


def page(cfg, pid, offset, limit, *, member=None, since=None, before=None):
    """Read only the central publication ledger and current team memberships; never open user stores."""
    from .project_mapping import canonical_project
    pid = canonical_project(cfg, pid)
    result = {'mlflow_runs': [], 'total': 0, 'mlflow_archive_status': 'ok', 'mlflow_revision': ''}
    base = Path(cfg.get('notebooks', {}).get('capture_state') or cfg['roots']['state'])
    path = child(base, 'generated-notebooks', 'publication.sqlite3')
    if not path.is_file():
        return result
    uids = [m['id'] for p in notebook_memberships(cfg) if p['id'] == pid for m in p['members']
            if not m['id'].startswith('linux-') and (member is None or m['id'] == member)]
    if not uids:
        return result
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            db.execute('BEGIN')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archived_runs'").fetchone():
                result['mlflow_archive_status'] = 'not_indexed'
                return result
            authorized = _authorized_pairs(cfg, pid, uids)
            pairs = sorted(authorized)
            scope = ' OR '.join('(a.pid=? AND a.uid=?)' for _ in pairs)
            # Source equality prevents serving an older summary during a concurrent notebook replacement.
            source = f""" FROM archived_runs a JOIN files f ON f.pid=a.pid AND f.uid=a.uid
                         AND f.kind='run' AND f.ident=a.ident AND f.source=a.source
                         WHERE ({scope})"""
            args = tuple(value for pair in pairs for value in pair)
            if since is not None:
                source += ' AND COALESCE(a.end_time,a.start_time) >= ?'
                args += (since,)
            if before is not None:
                source += ' AND COALESCE(a.end_time,a.start_time) < ?'
                args += (before,)
            rows = db.execute('SELECT a.pid,a.ident,a.uid,a.source,a.status,a.start_time,a.end_time,a.metrics' +
                              source + ' ORDER BY COALESCE(a.end_time,a.start_time,0) DESC,'
                              'CASE WHEN a.pid=? THEN 0 ELSE 1 END,a.ident ASC,a.uid ASC', (*args, pid))
            present = {}
            seen_runs = set()
            digest = sha256()
            public = cfg.get('notebooks', {}).get('public_base_url', 'https://rmp.wuwangwo.top/progress').rstrip('/')
            for source_pid, rid, uid, stamp, status, start, end, metrics in rows:
                # Alias copies can also be published under the canonical book.
                # Recheck their original experiment before counting or paging.
                _, has_alias, origin = stamp.partition(':')
                if has_alias and (origin, uid) not in authorized:
                    continue
                book = source_pid, uid
                if book not in present:
                    present[book] = file_ids(cfg, source_pid, uid)
                if rid not in present[book] or (uid, rid) in seen_runs:
                    continue
                seen_runs.add((uid, rid))
                digest.update(f'{uid}/{rid}/{stamp}\n'.encode())
                position = result['total']
                result['total'] += 1
                if offset <= position < offset + limit:
                    link = f'{public}/api/notebooks/{quote(source_pid,safe="")}/{quote(uid,safe="")}/notebook.ipynb?run={rid}'
                    result['mlflow_runs'].append({'run_id': rid, 'member_id': uid, 'status': status,
                                                  'start_time': start, 'end_time': end, 'metrics': json.loads(metrics),
                                                  'notebook_url': link})
            result['mlflow_revision'] = digest.hexdigest()
    except (sqlite3.Error, OSError):
        return {'mlflow_runs': [], 'total': 0, 'mlflow_archive_status': 'unavailable', 'mlflow_revision': ''}
    return result
