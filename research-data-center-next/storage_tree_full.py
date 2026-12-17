"""Complete, resumable metadata traversal. Mutable SQLite stays on node-local disk."""
from contextlib import closing
import errno
from functools import lru_cache
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
import time

from storage_tree import digest, fresh, read, scope_key, sort_spec, stamp, write


def key(path):
    # JSON keys preserve arbitrary filesystem names, including surrogate escapes.
    return json.dumps(path, ensure_ascii=True)


def connect(path, *, immutable=False):
    db = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True) if immutable else sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA cache_size=-8192')
    db.execute('PRAGMA temp_store=FILE')
    return db


def schema(db, identity):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS entries (
          seq INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, parent TEXT, depth INTEGER NOT NULL,
          kind TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL,
          device TEXT, inode TEXT, identity TEXT, pending INTEGER NOT NULL,
          own_disk INTEGER NOT NULL, own_logical INTEGER NOT NULL,
          disk_bytes INTEGER NOT NULL, logical_bytes INTEGER NOT NULL,
          own_issue INTEGER NOT NULL DEFAULT 0, issue_count INTEGER NOT NULL DEFAULT 0,
          listing_complete INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS pending ON entries(pending,seq);
        CREATE INDEX IF NOT EXISTS parents ON entries(parent);
        CREATE INDEX IF NOT EXISTS identities ON entries(identity,key) WHERE identity IS NOT NULL;
        CREATE INDEX IF NOT EXISTS kinds ON entries(kind,pending);
    ''')
    old = db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
    if old and old[0] != identity:
        raise ValueError('扫描检查点与当前任务不匹配')
    db.execute("INSERT OR IGNORE INTO meta VALUES('identity',?)", (identity,))
    db.execute("INSERT OR IGNORE INTO meta VALUES('started_at',?)", (stamp(),))
    db.commit()


def insert(db, row, st, parent, *, pending=0, issue=0):
    rel = row['relative']
    identity = f'{st.st_dev}:{st.st_ino}' if st and row['kind'] == 'file' and st.st_nlink > 1 else None
    safe_name = row['name'].casefold().encode('utf-8', 'backslashreplace').decode('utf-8')
    db.execute('''INSERT INTO entries
        (key,parent,depth,kind,name,data,device,inode,identity,pending,own_disk,own_logical,disk_bytes,logical_bytes,own_issue,issue_count,status)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (key(rel), key(parent) if parent is not None else None, len(PurePosixPath(rel).parts), row['kind'], safe_name,
         json.dumps(row, ensure_ascii=True), str(st.st_dev) if st else None, str(st.st_ino) if st else None,
         identity, pending, row.get('disk_bytes') or 0, row.get('logical_bytes') or 0,
         row.get('disk_bytes') or 0, row.get('logical_bytes') or 0, issue, issue, row['status']))


def public_row(row):
    value = json.loads(row['data'])
    value.update(status=row['status'], disk_bytes=row['disk_bytes'], logical_bytes=row['logical_bytes'],
                 listing_complete=bool(row['listing_complete']), issue_count=row['issue_count'])
    if value['status'] == 'hardlink':
        value['file_bytes'] = row['own_logical']
    if value['status'] in ('unreadable', 'mount_boundary'):
        value['disk_bytes'] = value['logical_bytes'] = None
    return value


def progress(db, phase):
    return dict(phase=phase, scanned_entries=db.execute('SELECT COUNT(*)-1 FROM entries').fetchone()[0],
                directories_done=db.execute("SELECT COUNT(*) FROM entries WHERE kind='directory' AND pending=0").fetchone()[0],
                pending_directories=db.execute('SELECT COUNT(*) FROM entries WHERE pending>0').fetchone()[0])


def mounted(base, mountinfo=Path('/proc/self/mountinfo')):
    """Refuse to scan a fallback directory when an expected volume disappears."""
    expected = {'/data/share': {'nfs', 'nfs4'}, '/data/share_cold': {'fuse.ossfs', 'fuse.ossfs2'}}
    if not base.is_relative_to('/data'):
        return True
    mount = next((p for p in expected if base.is_relative_to(p)), '/data')
    try:
        matches = [line.split(' - ',1)[1].split()[0] for line in mountinfo.read_text(
            encoding='utf-8', errors='replace').splitlines() if line.split()[4] == mount]
        return bool(matches) and (mount == '/data' or matches[-1] in expected[mount])
    except (OSError, IndexError):
        return False


OSS_MOUNT = Path('/data/share_cold')


def _oss_matches(row, st):
    data = json.loads(row['data'])
    return (stat.S_ISDIR(st.st_mode) and str(st.st_dev) == row['device']
            and st.st_uid == data.get('uid') and st.st_mtime_ns == data.get('mtime_ns'))


def _root_matches(row, st, path, oss, entries_at):
    if (row['device'], row['inode']) == (str(st.st_dev), str(st.st_ino)):
        return True
    if not oss or not _oss_matches(row, st):
        return False
    # Reopen every component without following links, including on resume.
    try:
        with entries_at(path, (st.st_dev, st.st_ino)) as (_, fd):
            return _oss_matches(row, os.fstat(fd))
    except OSError:
        return False


def scan(database, root, scope, identity, helpers, notify=lambda value: None, *, stop_after_directories=None, yield_seconds=None):
    """Finish the entire scope, recovering from the last committed checkpoint.

    Listings commit every 1,000 entries, completed directories or five seconds.
    Children are processed only after their parent listing is finished in the
    same transaction. A committed child therefore always has a committed parent;
    an interrupted listing can safely discard its temporary direct children.
    """
    entries_at, tree_entry = helpers
    slice_started = time.monotonic()
    base = Path(root['path'])
    start = base / scope
    if not mounted(base):
        return dict(status='mount_unavailable')
    try:
        info = start.lstat()
        if stat.S_ISLNK(info.st_mode) or start.resolve(strict=True) != start:
            return dict(status='link')
        if scope and info.st_dev != base.lstat().st_dev:
            return dict(status='mount_boundary')
        if not stat.S_ISDIR(info.st_mode):
            return dict(status='not_directory')
        oss = root.get('storage_tier') == 'cold' and base.is_relative_to(OSS_MOUNT)
        if oss and info.st_dev != OSS_MOUNT.lstat().st_dev:
            return dict(status='mount_boundary')
    except OSError as exc:
        return dict(status='missing' if isinstance(exc, FileNotFoundError) else 'unreadable')
    database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(connect(database)) as db:
        schema(db, identity)
        rootkey = key(scope)
        stored = db.execute('SELECT device,inode,data FROM entries WHERE key=?', (rootkey,)).fetchone()
        if stored and not _root_matches(stored, info, start, oss, entries_at):
            return dict(status='changed')
        if not stored:
            insert(db, tree_entry(start, base, info), info, None, pending=1)
            db.commit()
        last = time.monotonic() - 6
        done = 0
        while True:
            current = db.execute('SELECT * FROM entries WHERE pending=2 ORDER BY seq LIMIT 1').fetchone()
            if current is None:
                current = db.execute('SELECT * FROM entries WHERE pending=1 ORDER BY seq LIMIT 1').fetchone()
            if current is None:
                break
            rel = json.loads(current['key'])
            current_path = base / rel
            # Only staging metadata is discarded, never the scanned files.
            db.execute('DELETE FROM entries WHERE parent=?', (current['key'],))
            db.execute('UPDATE entries SET pending=2 WHERE key=?', (current['key'],))
            count = 0
            own_issue = 0
            listing_ok = True
            status = 'complete'
            try:
                # ossfs may recycle inode numbers while a listing waits in the queue.
                checks = {'recheck_inode': lambda st: _oss_matches(current, st)} if oss else {}
                with entries_at(current_path, (int(current['device']),int(current['inode'])), **checks) as (entries, directory_fd):
                    for entry in entries:
                        path = current_path / entry.name
                        issue = 0
                        pending = 0
                        try:
                            st = entry.stat(follow_symlinks=False)
                            row = tree_entry(path, base, st)
                            if row['kind'] == 'link':
                                try:
                                    row['target'] = os.path.normpath(os.path.join(str(current_path),os.readlink(entry.name, dir_fd=directory_fd)))
                                except OSError as exc:
                                    row['status'] = 'unreadable'
                                    row['error_code'] = exc.errno
                                    issue = 1
                            elif st.st_dev != info.st_dev:
                                row.update(status='mount_boundary',disk_bytes=0,logical_bytes=0)
                                issue = 1
                            elif row['kind'] == 'directory':
                                pending = 1
                        except OSError as exc:
                            st = None
                            row = dict(relative=path.relative_to(base).as_posix(),name=entry.name,kind='unknown',
                                       status='unreadable',disk_bytes=None,logical_bytes=None,uid=None,mtime_ns=None,
                                       error_code=exc.errno)
                            issue = 1
                            listing_ok = False
                        insert(db,row,st,rel,pending=pending,issue=issue)
                        count += 1
                        if count % 1000 == 0:
                            db.commit()
                        if time.monotonic() - last > 5:
                            db.commit()
                            notify(progress(db,'scanning'))
                            last = time.monotonic()
            except OSError as exc:
                status = 'unreadable'
                own_issue = 1
                db.execute("UPDATE entries SET data=json_set(data,'$.error_code',?) WHERE key=?",
                           (exc.errno, current['key']))
            db.execute('UPDATE entries SET pending=0,status=?,listing_complete=?,own_issue=? WHERE key=?',
                       (status, int(status=='complete' and listing_ok), own_issue, current['key']))
            done += 1
            if done % 1000 == 0 or time.monotonic() - last > 5:
                db.commit()
                notify(progress(db,'scanning'))
                last = time.monotonic()
            if ((stop_after_directories is not None and done >= stop_after_directories)
                    or (yield_seconds is not None and time.monotonic()-slice_started >= yield_seconds)):
                db.commit()
                notify(progress(db,'scanning'))
                return dict(status='running')
        db.commit()
        aggregation = progress(db,'aggregating')
        notify(aggregation)
        # Deterministic inode deduplication is performed after complete traversal,
        # so a resumed directory cannot accidentally reserve an absent hardlink.
        db.execute("UPDATE entries SET disk_bytes=own_disk,logical_bytes=own_logical,issue_count=own_issue")
        db.execute('''UPDATE entries SET disk_bytes=0,logical_bytes=0,status='hardlink'
          WHERE identity IS NOT NULL AND key != (SELECT MIN(other.key) FROM entries other WHERE other.identity=entries.identity)''')
        db.commit()
        # All children are deeper; recomputing from own bytes makes aggregation resumable.
        cursor = db.execute("SELECT key,own_disk,own_logical,own_issue,status FROM entries WHERE kind='directory' ORDER BY depth DESC")
        for index, folder in enumerate(cursor):
            totals = db.execute('SELECT COALESCE(SUM(disk_bytes),0),COALESCE(SUM(logical_bytes),0),COALESCE(SUM(issue_count),0) FROM entries WHERE parent=?', (folder['key'],)).fetchone()
            issues = folder['own_issue'] + totals[2]
            status = 'partial' if issues and folder['status'] in ('complete','partial') else folder['status']
            db.execute('UPDATE entries SET disk_bytes=?,logical_bytes=?,issue_count=?,status=? WHERE key=?',
                       (folder['own_disk']+totals[0],folder['own_logical']+totals[1],issues,status,folder['key']))
            if index % 1000 == 0:
                db.commit()
                if time.monotonic() - last > 5:
                    notify(aggregation)
                    last = time.monotonic()
        db.commit()
        notify(progress(db,'indexing'))
        db.execute("CREATE INDEX IF NOT EXISTS browse_name ON entries(parent,kind,name)")
        db.execute("CREATE INDEX IF NOT EXISTS browse_visible_size ON entries(parent,(status IN ('unreadable','mount_boundary')),disk_bytes DESC,name,key)")
        db.commit()
        row = db.execute('SELECT * FROM entries WHERE key=?',(rootkey,)).fetchone()
        issues = {reason: n for reason,n in db.execute('''
          SELECT CASE WHEN status='mount_boundary' THEN 'mount_boundary'
                 WHEN json_extract(data,'$.error_code') IN (?,?) THEN 'permission_denied'
                 WHEN json_extract(data,'$.error_code') IN (?,?,?) THEN 'disappeared'
                 ELSE 'other' END, COUNT(*) FROM entries WHERE own_issue>0 GROUP BY 1''',
            (errno.EACCES, errno.EPERM, errno.ENOENT, errno.ENOTDIR, errno.ESTALE))}
        counts = dict(entries=db.execute('SELECT COUNT(*)-1 FROM entries').fetchone()[0],
                      files=db.execute("SELECT COUNT(*) FROM entries WHERE kind='file'").fetchone()[0],
                      directories=db.execute("SELECT COUNT(*) FROM entries WHERE kind='directory'").fetchone()[0],
                      links=db.execute("SELECT COUNT(*) FROM entries WHERE kind='link'").fetchone()[0],
                      errors=sum(issues.values()), issue_reasons=issues)
        result = dict(status='partial' if counts['errors'] else 'complete', current=public_row(row), counts=counts,
                      started_at=db.execute("SELECT value FROM meta WHERE key='started_at'").fetchone()[0], observed_at=stamp())
        if not mounted(base):
            return dict(status='mount_unavailable')
        try:
            final = start.lstat()
            if (start.resolve(strict=True) != start
                    or not _root_matches(row, final, start, oss, entries_at)):
                return dict(status='changed')
        except OSError:
            return dict(status='changed')
        if row['status'] == 'unreadable':
            result['status'] = 'unreadable'
        db.execute("INSERT OR REPLACE INTO meta VALUES('result',?)",(json.dumps(result),))
        db.commit()
        return result


def publish(state, root, scope, database, generation, result, notify=lambda value: None):
    """Publish an immutable, versioned SQLite copy; readers never open the live DB."""
    name = scope_key(root,scope)+'-'+digest(generation)+'.sqlite3'
    dest = Path(state)/'snapshots'/name
    dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    temp = dest.with_suffix('.copying')
    notify(dict(phase='publishing',scanned_entries=result['counts']['entries']))
    with database.open('rb') as source, temp.open('wb') as target:
        shutil.copyfileobj(source,target,1024*1024)
        target.flush()
        os.fsync(target.fileno())
    os.chmod(temp,0o600)
    os.replace(temp,dest)
    head = dict(result,database=name,source='full_storage_scan',scope=scope)
    heads_path = Path(state)/'heads'/(root['id']+'.json')
    heads = read(heads_path,{})
    heads = {k:v for k,v in heads.items() if not (k==scope or not scope or k.startswith(scope+'/'))}
    heads[scope] = head
    write(heads_path,heads)
    # This is our completed temporary index, not a source file or retained snapshot.
    database.unlink()
    return head


@lru_cache(maxsize=96)
def _matching_totals(path, signatures):
    """Only bind an approved aggregate to the same, still unreadable inode."""
    result = []
    with closing(connect(path, immutable=True)) as db:
        for relative, device, inode, uid in signatures:
            row = db.execute("""SELECT * FROM entries WHERE key=? AND kind='directory'
                AND status='unreadable' AND device=? AND inode=?
                AND NOT EXISTS (SELECT 1 FROM entries WHERE parent=?)""",
                (key(relative), device, inode, key(relative))).fetchone()
            if row and json.loads(row['data']).get('uid') == uid:
                result.append(relative)
    return result


def totals_for(state, root, record, registry):
    # Directory snapshots already account for restricted totals, including in
    # their ancestor sizes. Only legacy snapshots use the separate registry.
    if record.get('index_mode') == 'directories':
        return {}
    name = record.get('database')
    approved = registry.get(root['id'], {})
    if (not approved or not root.get('shared') or record.get('status') != 'partial'
            or not name or Path(name).name != name or not name.endswith('.sqlite3')):
        return {}
    signatures = tuple((rel, str(v['device']), str(v['inode']), v['uid']) for rel,v in approved.items()
                       if fresh(v['observed_at'], 7*86400))
    if not signatures:
        return {}
    try:
        matches = _matching_totals(Path(state)/'snapshots'/name, signatures)
    except (sqlite3.Error, OSError):
        return {}
    return {rel:dict(status='restricted_total', disk_bytes=approved[rel]['disk_bytes'],
                     logical_bytes=approved[rel]['logical_bytes'], total_observed_at=approved[rel]['observed_at'],
                     listing_complete=False, uid=None) for rel in matches}


def page(state, record, rel, number, sort, q, overrides=None, *, directories_only=False):
    name = record['database']
    if Path(name).name != name or not name.endswith('.sqlite3'):
        raise ValueError('无效快照索引')
    path = Path(state)/'snapshots'/name
    with closing(connect(path,immutable=True)) as db:
        current = db.execute('SELECT * FROM entries WHERE key=?',(key(rel),)).fetchone()
        if current is None or current['kind']!='directory':
            raise ValueError('只能打开清单中已有的目录')
        integrated = record.get('index_mode') == 'directories'
        if current['status'] == 'restricted_total':
            raise ValueError('受限目录仅提供总量')
        if integrated:
            overrides = None
            for parent in PurePosixPath(rel).parents:
                if parent.parts and db.execute("SELECT 1 FROM entries WHERE key=? AND status='restricted_total'",
                                               (key(str(parent)),)).fetchone():
                    raise ValueError('受限目录仅提供总量')
        where = 'parent=?'
        args = [key(rel)]
        if directories_only or integrated:
            where += " AND kind='directory'"
        if q:
            where += ' AND instr(name,?)>0'
            args.append(q.casefold())
        total = db.execute('SELECT COUNT(*) FROM entries WHERE '+where,args).fetchone()[0]
        # Unknown content sizes must sort after measured entries, including in
        # old snapshots that retained the unreadable directory's inode blocks.
        field, descending = sort_spec(sort)
        direction = ' DESC' if descending else ' ASC'
        join = ''
        if field == 'name':
            order = 'name' + direction + ',e.key' + direction
        else:
            expr = {'disk_bytes': 'disk_bytes',
                    'logical_bytes': "CASE WHEN kind='file' THEN own_logical ELSE logical_bytes END",
                    'mtime_ns': "json_extract(data,'$.mtime_ns')"}[field]
            unknown = "status IN ('unreadable','mount_boundary')" if field != 'mtime_ns' else f'{expr} IS NULL'
            if overrides and (field != 'mtime_ns' or any('mtime_ns' in x for x in overrides.values())):
                # A child rescan can move an item across a page boundary. Keep the
                # immutable base index intact and merge only direct children here.
                db.execute('CREATE TEMP TABLE latest (child TEXT PRIMARY KEY, metric INTEGER) WITHOUT ROWID')
                db.executemany('INSERT INTO latest VALUES (?,?)', [(key(k), v[field]) for k,v in overrides.items() if field in v])
                join = ' LEFT JOIN latest ON latest.child=e.key'
                if field != 'mtime_ns':
                    expr = f"CASE WHEN status IN ('unreadable','mount_boundary') THEN NULL ELSE {expr} END"
                expr = f'CASE WHEN latest.child IS NULL THEN {expr} ELSE latest.metric END'
                unknown = f'({expr}) IS NULL'
            order = f'{unknown},{expr}{direction},name,e.key'
        rows = db.execute('SELECT e.* FROM entries e'+join+' WHERE '+where+' ORDER BY '+order+' LIMIT 100 OFFSET ?',
                          [*args,(number-1)*100]).fetchall()
        items = [public_row(row) for row in rows]
        if integrated:
            for item in items:
                if item['status'] == 'restricted_total':
                    item.update(included_in_parent=True, listing_complete=False, uid=None)
                    item.setdefault('total_observed_at', record['observed_at'])
        if overrides:
            for item in items:
                item.update(overrides.get(item['relative'], {}))
        return public_row(current),items,total
