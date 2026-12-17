"""Preview expired storage-tree indices. --apply removes only unreferenced snapshots."""
import argparse
from contextlib import closing, ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage_tree import digest, scope_key


WEEK_NS = 7 * 24 * 3600 * 1_000_000_000
TOKEN = r'[a-f0-9]{24}'
SNAPSHOT = re.compile(rf'({TOKEN}-{TOKEN})-({TOKEN})\.sqlite3')
NODES = ('101', '47')
DIR = os.O_DIRECTORY | os.O_NOFOLLOW


def require(condition):
    if not condition:
        raise ValueError('unexpected storage-tree state')


def opened(stack, parent, name, flags):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


def state_fd(stack, path):
    path = Path(path)
    require(path.parts and '..' not in path.parts)
    fd = None
    for part in path.parts:
        fd = opened(stack, fd, part, os.O_PATH | DIR)
    return fd


def identity(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def check(parent, name, expected):
    require(identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def read_json(parent, name):
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                          dir_fd=parent), encoding='utf-8') as stream:
        before = identity(os.fstat(stream.fileno()))
        result = json.load(stream, object_pairs_hook=unique)
        require(isinstance(result, dict))
        check(parent, name, before)
        return result


def protected(state, heads, jobs):
    config = read_json(state, 'settings.json')
    require(config.get('scan_mode') == 'full' and config.get('roots'))
    for root in config['roots']:
        require(root['node'] in NODES and root['id'] == digest(root['node'] + ':' + root['path']))

    # Retired roots and manual subtree overlays remain valid readers.
    refs, active = set(), set()
    for name in os.listdir(heads):
        if not name.endswith('.json'):
            continue
        require(re.fullmatch(TOKEN + r'\.json', name))
        entries = read_json(heads, name)
        require(entries)
        for rel, head in entries.items():
            require(isinstance(head, dict))
            if 'database' not in head:
                require('current' in head and 'observed_at' in head and 'source' not in head)
                continue  # Older bounded scans use JSON snapshots.
            match = SNAPSHOT.fullmatch(head['database'])
            require(match and match[1] == scope_key({'id': name[:-5]}, rel))
            refs.add(head['database'])
    require(refs)
    for name in os.listdir(jobs):
        if not name.endswith('.json'):
            continue
        job = read_json(jobs, name)
        require(job['status'] in ('queued', 'running', 'failed', 'complete', 'interrupted', 'cancelled'))
        if job['status'] in ('queued', 'running'):
            key = scope_key({'id': job['root_id']}, job['relative'])
            require(job['node'] in NODES and job['id'] == key and name == key + '.json')
            active.add(key)  # Pin *all* generations of the active scope.
    return refs, active


def verify_snapshot(directory, name, expected, match):
    # Only inspect the tiny scanner manifest, never walk the indexed data.
    with ExitStack() as stack:
        fd = opened(stack, directory, name, os.O_RDONLY)
        require(identity(os.fstat(fd)) == expected)
        with closing(sqlite3.connect(f'file:/proc/self/fd/{fd}?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            meta = dict(db.execute("SELECT key,value FROM meta WHERE key IN ('identity','result')"))
            result = json.loads(meta['result'], object_pairs_hook=unique)
            require(digest(meta['identity']) == match[2] and result['status'] in ('complete', 'partial'))
            require(match[1].endswith('-' + digest(result['current']['relative'])))
        check(directory, name, expected)


def retention(state, *, apply=False):
    with ExitStack() as stack:
        base = state_fd(stack, state)
        # Existing lock files only. Preview must not even initialize a queue.
        locks = ['queue.lock'] + ['worker-' + digest(node) + '.lock' for node in NODES]
        for name in locks:
            fd = opened(stack, base, name, os.O_RDWR)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check(base, name, identity(os.fstat(fd)))
        heads, jobs, snapshots = [opened(stack, base, part, DIR)
                                  for part in ('heads', 'jobs', 'snapshots')]
        refs, active = protected(base, heads, jobs)
        cutoff = time.time_ns() - WEEK_NS
        candidates = {}
        files = set()
        disk_bytes = 0
        for name in sorted(os.listdir(snapshots)):
            match = SNAPSHOT.fullmatch(name)
            if not match:
                continue
            files.add(name)
            info = os.stat(name, dir_fd=snapshots, follow_symlinks=False)
            ident = identity(info)
            if name in refs or match[1] in active or info.st_mtime_ns >= cutoff:
                continue
            verify_snapshot(snapshots, name, ident, match)
            candidates[name] = ident
            disk_bytes += info.st_blocks * 512
        require(refs <= files)
        manifest = hashlib.sha256(json.dumps(candidates, sort_keys=True).encode()).hexdigest()
        if apply and candidates:
            # Re-check the namespace and every protected reference before deleting.
            require(os.path.samestat(os.fstat(base), os.fstat(state_fd(stack, state))))
            for part, fd in (('heads', heads), ('jobs', jobs), ('snapshots', snapshots)):
                require(os.path.samestat(os.fstat(fd), os.stat(part, dir_fd=base, follow_symlinks=False)))
            require(protected(base, heads, jobs) == (refs, active))
            for name, ident in candidates.items():
                check(snapshots, name, ident)
                os.unlink(name, dir_fd=snapshots)
        removed = len(candidates) if apply else 0
        return dict(apply=apply, keep_days=7, total=len(files), referenced=len(refs),
                    active_scopes=len(active), eligible=len(candidates), eligible_disk_bytes=disk_bytes,
                    eligible_bytes=sum(v[-1] for v in candidates.values()), removed=removed,
                    retained=len(files)-removed, manifest_sha256=manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(retention(args.state, apply=args.apply)))
    except BlockingIOError:
        print(json.dumps(dict(skipped='busy')))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        print(json.dumps(dict(error='retention_failed', kind=type(exc).__name__)))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
