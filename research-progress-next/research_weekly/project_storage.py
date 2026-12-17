"""Measure only registered project directories; no web request performs a filesystem scan."""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import time


def allowed(path):
    parts = PurePosixPath(path).parts
    return (str(PurePosixPath(path)) == path and '..' not in parts
            and ((parts[:3] == ('/', 'data', 'users') and len(parts) >= 5)
                 or (parts[:4] == ('/', 'data', 'share', 'public') and len(parts) >= 6)))


def plan(directory, catalogue, confirmed=(), cards=()):
    ids = {p['id'] for p in [*catalogue['projects'], *cards]}
    aliases = defaultdict(set)
    for rec in catalogue['records']:
        aliases[rec['id']].add(rec['project_id'])
    assignments = defaultdict(set)

    def add(pid, node, path):
        if pid in ids and node in ('101', '47') and allowed(path):
            assignments[node, path].add(pid)

    for r in directory['roots']:
        pid = r['project_id']
        if pid not in ids and len(aliases[pid]) == 1:
            pid = next(iter(aliases[pid]))
        add(pid, r['node'], r['path'])
    for rec in catalogue['records']:
        for value in rec['roots']:
            entry = value.split(None, 1)
            if len(entry) == 2:
                add(rec['project_id'], *entry)
    for p in catalogue['projects']:
        for inspection in p.get('physical', []):
            for r in inspection['roots']:
                add(p['id'], r['host'], r['path'])
    for r in confirmed:
        if not r.get('evidence') or r['project_id'] not in ids or not allowed(r['path']) or r['node'] not in ('101', '47'):
            raise ValueError('补登记目录缺少项目、节点、路径或核验依据')
        add(r['project_id'], r['node'], r['path'])
    roots = [dict(node=n, path=p, projects=sorted(v)) for (n, p), v in sorted(assignments.items())]
    identity = hashlib.sha256(json.dumps(roots, sort_keys=True).encode()).hexdigest()
    return dict(revision=identity, projects=sorted(ids), roots=roots)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def entries_at(path, identity, *, recheck_inode=None):
    # Anchor every component: O_NOFOLLOW on only the final directory would still
    # allow a renamed ancestor to redirect a queued scan outside its scope.
    parts = Path(path).parts
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        st = os.fstat(fd)
        # Only the OSS tree worker may revalidate a volatile inode, using
        # metadata on this open descriptor. A device change is never accepted.
        if st.st_dev != identity[0] or (st.st_ino != identity[1] and
                                       (recheck_inode is None or not recheck_inode(st))):
            raise OSError('目录在扫描期间被替换')
        with os.scandir(fd) as entries:
            yield entries, fd
    finally:
        os.close(fd)


def tree_entry(path, base, st):
    rel = path.relative_to(base).as_posix()
    rel = '' if rel == '.' else rel
    kind = 'directory' if stat.S_ISDIR(st.st_mode) else 'link' if stat.S_ISLNK(st.st_mode) else 'file' if stat.S_ISREG(st.st_mode) else 'special'
    return dict(relative=rel, name=path.name, kind=kind, uid=st.st_uid,
                mtime_ns=st.st_mtime_ns, status='unscanned' if kind == 'directory' else kind,
                disk_bytes=st.st_blocks * 512 if kind in ('directory', 'file') else 0,
                logical_bytes=st.st_size if kind == 'file' else 0,
                listing_complete=False if kind == 'directory' else None)


class TreeRecord:
    """Optional bounded metadata detail; aggregate-only project scans stay small."""

    def __init__(self, path):
        self.path = path
        self.rows = {}

    def add(self, path, st):
        row = tree_entry(path, self.path, st)
        self.rows[row['relative']] = row
        return row

    def directory(self, path, status):
        row = self.rows['' if path == self.path else path.relative_to(self.path).as_posix()]
        row['status'] = status
        row['listing_complete'] = status == 'complete'

    def finish(self):
        for rel in sorted(self.rows, key=lambda s: (s.count('/'), len(s)), reverse=True):
            row = self.rows[rel]
            if rel:
                parent = self.rows[str(PurePosixPath(rel).parent) if '/' in rel else '']
                parent['disk_bytes'] += row['disk_bytes']
                parent['logical_bytes'] += row['logical_bytes']
                if row['status'] in ('unscanned', 'partial', 'unreadable', 'limited', 'mount_boundary') and parent['status'] == 'complete':
                    parent['status'] = 'partial'
        return list(self.rows.values())


def measure(root, evidence, limit, *, tree=False, seconds=None):
    result = dict(root, status='complete', observed_at=stamp(), disk_bytes=0, logical_bytes=0,
                  files=0, errors=0, links=0, hardlinks_skipped=0, mount_boundaries=0,
                  children=[], counters={}, resources=[])
    path = Path(root['path'])
    detail = TreeRecord(path) if tree else None
    started = time.monotonic()
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            result['status'] = 'link'
            return result
        if not stat.S_ISDIR(info.st_mode):
            result['status'] = 'not_directory'
            return result
        if path.resolve(strict=True) != path:
            result['status'] = 'link'
            return result
    except OSError as error:
        result['status'] = 'missing' if isinstance(error, FileNotFoundError) else 'unreadable'
        return result
    pending = [(path, None, (info.st_dev, info.st_ino))]
    if detail:
        detail.add(path, info)
    hardlinks = set()
    children = {}
    counters = Counter()
    visited = 0
    result['disk_bytes'] = info.st_blocks * 512
    while pending:
        current, group, identity = pending.pop()
        listing_complete = True
        try:
            with entries_at(current, identity) as (entries, directory_fd):
                for entry in entries:
                    visited += 1
                    if visited > limit or (seconds is not None and time.monotonic() - started >= seconds):
                        result['status'] = 'limited'
                        listing_complete = False
                        pending.clear()
                        break
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        result['errors'] += 1
                        listing_complete = False
                        continue
                    item = detail.add(current / entry.name, st) if detail else None
                    dependency = bool({'envs', '.venv', 'venv', 'site-packages', 'node_modules', '.git'} & set(current.parts))
                    if stat.S_ISLNK(st.st_mode):
                        result['links'] += 1
                        # Read only the link metadata. Never traverse its target.
                        target = ''
                        if item is not None:
                            item['status'] = 'link'
                        try:
                            target = os.path.normpath(os.path.join(str(current), os.readlink(entry.name, dir_fd=directory_fd)))
                        except OSError:
                            result['errors'] += 1
                        if item is not None:
                            item['target'] = target or None
                        if not dependency and len(result['resources']) < 80 and target.startswith(('/data/share/datasets/', '/data/share/models/')):
                            result['resources'].append(dict(kind='dataset' if '/datasets/' in target else 'model',
                                name=entry.name, path=str(current / entry.name), target=target,
                                basis='symlink', logical_bytes=None, parameter_count=None))
                        continue
                    if st.st_dev != info.st_dev:
                        result['mount_boundaries'] += 1
                        if item is not None:
                            item.update(status='mount_boundary', disk_bytes=0, logical_bytes=0)
                        continue
                    isdir = stat.S_ISDIR(st.st_mode)
                    if not isdir and not stat.S_ISREG(st.st_mode):
                        continue
                    bucket = group
                    if current == path and isdir:
                        bucket = children[entry.name] = dict(name=entry.name, disk_bytes=0, logical_bytes=0)
                    if not isdir and st.st_nlink > 1:
                        key = (st.st_dev, st.st_ino)
                        if key in hardlinks:
                            result['hardlinks_skipped'] += 1
                            if item is not None:
                                item.update(status='hardlink', file_bytes=st.st_size, disk_bytes=0, logical_bytes=0)
                            continue
                        hardlinks.add(key)
                    disk = st.st_blocks * 512
                    logical = 0 if isdir else st.st_size
                    result['disk_bytes'] += disk
                    result['logical_bytes'] += logical
                    if bucket is not None:
                        bucket['disk_bytes'] += disk
                        bucket['logical_bytes'] += logical
                    if isdir:
                        pending.append((current / entry.name, bucket, (st.st_dev, st.st_ino)))
                        continue
                    result['files'] += 1
                    if logical < 65536:
                        counters['small_files'] += 1
                    ext = entry.name.lower()
                    if not dependency and ext.endswith(('.ckpt', '.pt', '.pth', '.safetensors', '.bin')):
                        counters['weight_files'] += 1
                        counters['weight_bytes'] += logical
                        result['resources'].append(dict(kind='weight', name=entry.name,
                            path=str(current / entry.name), logical_bytes=logical, parameter_count=None,
                            basis='file_extension', device=st.st_dev, inode=st.st_ino))
                        result['resources'].sort(key=lambda r: (r['basis'] != 'symlink', -(r.get('logical_bytes') or 0)))
                        del result['resources'][80:]
                    if ext.endswith(('.zip', '.tar', '.tar.gz', '.tgz', '.7z')):
                        counters['archives'] += 1
                        counters['archive_bytes'] += logical
                    if logical >= 64 * 1024**2:
                        evidence.append([str(current / entry.name), st.st_dev, st.st_ino, logical, disk, st.st_mtime_ns])
        except OSError:
            result['errors'] += 1
            listing_complete = False
            if current == path and not visited:
                result['status'] = 'unreadable'
        if detail:
            detail.directory(current, 'complete' if listing_complete else ('limited' if result['status'] == 'limited' else 'partial'))
    if result['status'] == 'complete' and (result['errors'] or result['mount_boundaries']):
        result['status'] = 'partial'
    result['counters'] = dict(counters)
    result['children'] = sorted(children.values(), key=lambda c: (-c['disk_bytes'], c['name']))[:5]
    if detail:
        result['tree'] = detail.finish()
    return result


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, obj):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode())
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def scan(mapping, node, limit, evidence):
    rows = [measure(r, evidence, limit) for r in mapping['roots'] if r['node'] == node and allowed(r['path'])]
    return dict(revision=mapping['revision'], node=node, completed_at=stamp(), roots=rows)


def combine(mapping, scans):
    nodes = {n['node'] for n in scans}
    if len(nodes) != len(scans) or nodes != {r['node'] for r in mapping['roots']}:
        raise ValueError('缺少节点快照或节点重复')
    projects = {pid: [] for pid in mapping['projects']}
    for batch in scans:
        expected = {r['path']: r for r in mapping['roots'] if r['node'] == batch['node']}
        if (batch['revision'] != mapping['revision'] or len(expected) != len(batch['roots'])
                or {r['path'] for r in batch['roots']} != set(expected)):
            raise ValueError('快照与登记目录版本不一致')
        for row in batch['roots']:
            if not allowed(row['path']) or row['node'] != batch['node']:
                raise ValueError('快照目录或节点不匹配')
            public = {k: row[k] for k in ('path', 'node', 'observed_at', 'status', 'disk_bytes',
                      'logical_bytes', 'children', 'files', 'errors', 'links', 'mount_boundaries')}
            public['counters'] = row.get('counters', {})
            public['resources'] = row.get('resources', [])
            for pid in expected[row['path']]['projects']:
                projects[pid].append(public)
    for rows in projects.values():
        rows.sort(key=lambda r: (r['status'] not in ('complete', 'partial', 'limited'), -r['disk_bytes'], r['path'], r['node']))
    return dict(schema_version=1, revision=mapping['revision'], observed_at=max(s['completed_at'] for s in scans), projects=projects)


def attach_storage(state, payload):
    """Join volatile disk observations by project ID without changing the workbook edition."""
    try:
        data = read(Path(state) / 'project-storage.json')
        if data['schema_version'] != 1 or not isinstance(data['projects'], dict):
            raise ValueError('未知快照格式')
        projects = [{**p, 'storage': {'observed_at': data['observed_at'], 'roots': data['projects'][p['id']]}}
                    if p['id'] in data['projects'] else p
                    for p in payload['projects']]
    except (OSError, ValueError, KeyError, TypeError):
        projects = payload['projects']
    from .project_resources import annotate
    return {**payload, 'projects': annotate(projects)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('plan')
    p.add_argument('directory')
    p.add_argument('catalogue')
    p.add_argument('--confirmed', help='Additional team-verified directory mappings with evidence')
    p.add_argument('--cards', help='Current team project-cards JSON, including newly registered projects')
    p = commands.add_parser('scan')
    p.add_argument('mapping')
    p.add_argument('node', choices=('101', '47'))
    p.add_argument('--evidence', help='Optional private metadata for large regular files')
    p.add_argument('--entry-limit', type=int, default=2000000)
    p = commands.add_parser('combine')
    p.add_argument('mapping')
    p.add_argument('snapshots', nargs='+')
    for cmd in commands.choices.values():
        cmd.add_argument('--output', required=True)
    args = parser.parse_args()
    if args.command == 'plan':
        out = plan(read(args.directory), read(args.catalogue), read(args.confirmed) if args.confirmed else (),
                   read(args.cards)['projects'] if args.cards else ())
    elif args.command == 'scan':
        evidence = []
        out = scan(read(args.mapping), args.node, args.entry_limit, evidence)
        if args.evidence:
            write(args.evidence, evidence)
    else:
        out = combine(read(args.mapping), [read(p) for p in args.snapshots])
    write(args.output, out)


if __name__ == '__main__':
    main()
