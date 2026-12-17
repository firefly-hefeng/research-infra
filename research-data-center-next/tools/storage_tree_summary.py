"""Unprivileged publisher of a three-level, directories-only size index."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import time
import uuid

from storage_tree import stamp
import storage_tree_full as full
from tools.storage_tree_capacity import DEPTH, FLAGS, anchor, excluded, mount_id, require, signature


SOCKET = '/run/research-storage-capacity.sock'


def read_totals(root, notify):
    # Only an opaque registered ID crosses the socket. No caller-supplied paths.
    totals = {}
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(3600)
        conn.connect(SOCKET)
        conn.sendall(root['id'].encode('ascii') + b'\n')
        with conn.makefile('rb') as stream:
            while True:
                line = stream.readline(512)
                require(line.endswith(b'\n'))
                msg = json.loads(line)
                if msg[0] == 'end':
                    require(msg[1] in totals)
                    return totals, msg[1]
                if msg[0] == 'progress':
                    notify(dict(phase='scanning', directories_done=msg[1]))
                    continue
                require(msg[0] == 'dir' and len(msg) == 5 and msg[1] not in totals)
                require(all(type(n) is int and 0 <= n < 2**63 for n in msg[2:]))
                totals[msg[1]] = msg[2:]


def visible(fd, number, st, cold, rel='', depth=0):
    """Names come exclusively from the ordinary worker. Never open a data file."""
    yield rel, st, 'visible'
    if depth == DEPTH:
        return
    with os.scandir(fd) as listing:
        for entry in listing:
            try:
                if not entry.is_dir(follow_symlinks=False) or excluded(entry.name):
                    continue
                child_info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            path = (rel + '/' if rel else '') + entry.name
            if child_info.st_dev != st.st_dev:
                yield path, child_info, 'mount_boundary'
                continue
            try:
                child = os.open(entry.name, FLAGS | os.O_RDONLY, dir_fd=fd)
            except PermissionError:
                yield path, child_info, 'restricted'
                continue
            except OSError:
                yield path, child_info, 'unreadable'
                continue
            try:
                current = os.fstat(child)
                if mount_id(child) != number or not os.path.samestat(child_info, current):
                    yield path, child_info, 'mount_boundary'
                elif not os.access('.', os.R_OK | os.X_OK, dir_fd=child):
                    yield path, current, 'restricted'
                else:
                    yield from visible(child, number, current, cold, path, depth+1)
            finally:
                os.close(child)


def build(database, root, identity, totals, fingerprint, started, notify):
    cold = root.get('storage_tier') == 'cold'
    base = Path(root['path'])
    observed = stamp()
    last = time.monotonic()
    restricted = unmatched = count = 0
    with anchor(str(base)) as (fd, number), closing(full.connect(database)) as db:
        info = os.fstat(fd)
        require(signature('', info, cold) == fingerprint)
        full.schema(db, identity)
        for rel, st, access in visible(fd, number, info, cold):
            key = signature(rel, st, cold)
            size = totals.get(key)
            if access in ('mount_boundary', 'unreadable') or size is None:
                status = 'mount_boundary' if access == 'mount_boundary' else 'unreadable'
                disk, logical, issues = None, None, 1
                unmatched += 1
            else:
                disk, logical, issues = size
                status = 'partial' if issues else 'complete'
                if access == 'restricted':
                    status = 'unreadable' if issues else 'restricted_total'
                    restricted += int(not issues)
            if not rel:
                root_issues = issues
            row = dict(relative=rel, name=rel.rsplit('/', 1)[-1] if rel else base.name,
                       kind='directory', status=status, disk_bytes=None if cold else disk,
                       logical_bytes=logical, mtime_ns=st.st_mtime_ns, uid=st.st_uid)
            if status == 'restricted_total':
                row.update(uid=None, included_in_parent=True, total_observed_at=observed)
            full.insert(db, row, st, rel.rpartition('/')[0] if rel else None, issue=issues)
            count += 1
            if count % 500 == 0 and time.monotonic()-last > 10:
                notify(dict(phase='indexing', scanned_entries=count-1))
                last = time.monotonic()
        require(signature('', os.fstat(fd), cold) == fingerprint)
        with anchor(str(base)) as (again, new_number):
            require(number == new_number and signature('', os.fstat(again), cold) == fingerprint)
        db.execute("UPDATE entries SET listing_complete=1 WHERE depth<? AND status IN ('complete','partial')", (DEPTH,))
        if unmatched:
            db.execute("UPDATE entries SET status='partial' WHERE parent IS NULL")
        current = full.public_row(db.execute('SELECT * FROM entries WHERE parent IS NULL').fetchone())
        if cold:
            current['disk_bytes'] = None
        # The same failed directory can be observed by both passes.
        errors = max(root_issues, unmatched)
        counts = dict(entries=count-1, directories=count, restricted=restricted,
                      errors=errors, issue_reasons={'other': errors} if errors else {})
        result = dict(status='partial' if errors else 'complete', current=current, counts=counts,
                      index_mode='directories', directory_depth=DEPTH, started_at=started, observed_at=observed)
        db.execute("INSERT OR REPLACE INTO meta VALUES('result',?)", (json.dumps(result),))
        db.commit()
        return result


def scan_directories(database, root, identity, notify):
    if not full.mounted(Path(root['path'])):
        return dict(status='mount_unavailable')
    started = stamp()
    notify(dict(phase='scanning', directories_done=0))
    totals, fingerprint = read_totals(root, notify)
    database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = database.with_name('.summary-' + uuid.uuid4().hex)
    try:
        result = build(staging, root, identity, totals, fingerprint, started, notify)
        if not full.mounted(Path(root['path'])):
            return dict(status='mount_unavailable')
        os.replace(staging, database)
        return result
    finally:
        staging.unlink(missing_ok=True)
