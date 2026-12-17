"""Saved storage metadata and bounded job requests. HTTP reads never scan disks."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path, PurePosixPath
import tempfile
import time
import uuid


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix='.storage-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=True, separators=(',', ':'))
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def lock(path, nonblocking=False):
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
        yield
    finally:
        os.close(fd)


def relative(value):
    if not isinstance(value, str) or len(value) > 4096 or '\\' in value or any(ord(c) < 32 for c in value):
        raise ValueError('目录参数无效')
    if value and (str(PurePosixPath(value)) != value or value.startswith('/') or '..' in PurePosixPath(value).parts or value == '.'):
        raise ValueError('只允许已登记目录内的相对路径')
    return value


def settings(state):
    config = read(Path(state) / 'settings.json', {}) if state else {}
    roots = config.get('roots', [])
    if len(roots) > 1000 or len({r['id'] for r in roots}) != len(roots):
        raise ValueError('目录登记重复或超限')
    for root in roots:
        if root['id'] != digest(root['node'] + ':' + root['path']) or not root['path'].startswith('/') or str(PurePosixPath(root['path'])) != root['path'] or '..' in PurePosixPath(root['path']).parts:
            raise ValueError('目录登记无效')
    return config


def root_for(config, root_id):
    return next((r for r in config.get('roots', []) if r['id'] == root_id), None)


def member_roots(inventory, cold_paths=()):
    """Explicit member inventory, never discover or recurse through system roots."""
    if set(inventory) != {'101', '47'}:
        raise ValueError('成员清册必须分别列出 101 和 47')
    result = {}
    for node, members in inventory.items():
        if not isinstance(members, list) or not members or len(members) != len(set(members)):
            raise ValueError('成员清册为空或重复')
        for member in members:
            if not isinstance(member, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', member) or member in {'root', 'rmp'}:
                raise ValueError('成员清册包含非成员或不安全名称')
            for path, owner_node, category in [('/data/users/' + member, node, 'member'),
                    ('/data/share/public/' + member, '101', 'member_shared')]:
                key = digest(owner_node + ':' + path)
                result[key] = dict(id=key, node=owner_node, path=path, shared=category=='member_shared',
                    aliases=['101','47'] if category=='member_shared' else [node], projects=[],
                    member=member, category=category)
    for name in ('datasets', 'models'):
        path = '/data/share/' + name
        key = digest('101:' + path)
        result[key] = dict(id=key,node='101',path=path,shared=True,aliases=['101','47'],projects=[],category=name)
    # The cold mount can contain operational backups too. Never enumerate it to
    # discover new roots, even when it is accessible to the collector.
    members = set(inventory['101']) | set(inventory['47'])
    cold_base = '/data/share_cold/'
    allowed = {cold_base + 'public/' + m: 'member_cold' for m in members}
    allowed.update({cold_base + name: name for name in ('datasets','models')})
    for path in cold_paths:
        if not isinstance(path, str):
            raise ValueError('冷存储清册格式无效')
        category = allowed.get(path)
        if re.fullmatch(r'/data/share_cold/public/rmp/(?:library|storage-relief)-[0-9]{8}(?:-v[0-9]+)?', path):
            category = 'archive'
        key = digest('101:' + path)
        if not category or key in result:
            raise ValueError('冷存储入口未获准或重复')
        result[key] = dict(id=key, node='101', path=path, shared=True, storage_tier='cold',
                           aliases=['101','47'], projects=[], category=category)
    return sorted(result.values(), key=lambda r:(r['category'] not in ('datasets','models'),r['node'],r['path']))


def project_labels(roots, projects):
    """Reuse project identities without reintroducing nested scan roots or stale totals."""
    for root in roots:
        root['projects'] = sorted({pid for p in projects if p['node']==root['node']
            and (p['path']==root['path'] or p['path'].startswith(root['path']+'/'))
            for pid in p.get('projects', [])})
    return roots


def scope_key(root, rel):
    return root['id'] + '-' + digest(relative(rel))


def snapshot_path(state, root, rel):
    return Path(state) / 'snapshots' / (scope_key(root, rel) + '.json')


def fresh(when, seconds=86400):
    try:
        return 0 <= time.time() - datetime.fromisoformat(when.replace('Z', '+00:00')).timestamp() < seconds
    except (ValueError, TypeError, AttributeError):
        return False


def worker_status(state, node):
    heartbeat = read(Path(state) / 'workers' / (digest(node) + '.json'), {}) if state else {}
    return dict(observed_at=heartbeat.get('observed_at'), available=fresh(heartbeat.get('observed_at'), 180))


def job_status(state, root, rel):
    job = read(Path(state) / 'jobs' / (scope_key(root, rel) + '.json'))
    if job and job.get('mode') != 'full' and job['status'] in ('queued', 'running') and not fresh(job.get('updated_at'), 300):
        job['status'] = 'interrupted'
    return job


def seed_rows(root):
    seed = root.get('seed', {})
    known = seed.get('status') in ('complete', 'partial', 'limited')
    base = dict(relative='', name=PurePosixPath(root['path']).name, kind='directory',
                status='summary_only' if known else seed.get('status', 'unscanned'),
                listing_complete=False, disk_bytes=seed.get('disk_bytes') if known else None,
                logical_bytes=seed.get('logical_bytes') if known else None, mtime_ns=None, uid=None)
    children = [dict(relative=c['name'], name=c['name'], kind='directory', status='summary_only',
                     listing_complete=False, disk_bytes=c.get('disk_bytes'), logical_bytes=c.get('logical_bytes'),
                     mtime_ns=None, uid=None) for c in seed.get('children', []) if isinstance(c.get('name'), str) and '/' not in c['name'] and c['name'] not in ('.', '..', '')]
    return [base, *children]


def saved(state, root, rel, heads=None):
    """Closest explicit subtree snapshot wins; ancestors keep their original totals."""
    if heads is None:
        heads = read(Path(state) / 'heads' / (root['id'] + '.json'), {})
    # A directory-only generation is an atomic root view. Never re-open
    # an older detailed subtree when its parent has switched formats.
    if heads.get('', {}).get('index_mode') == 'directories':
        rel = ''
    candidates = [rel]
    while candidates[-1]:
        parent = str(PurePosixPath(candidates[-1]).parent)
        candidates.append('' if parent == '.' else parent)
    for scope in candidates:
        if scope not in heads:
            continue
        if heads[scope].get('database'):
            return heads[scope]
        record = read(snapshot_path(state, root, scope))
        if record:
            return record
    return dict(scope='', observed_at=root.get('seed', {}).get('observed_at'), source='team_progress',
                status=root.get('seed', {}).get('status', 'unscanned'), tree=seed_rows(root))


SORT_FIELDS = {'size': 'disk_bytes', 'file_size': 'logical_bytes', 'modified': 'mtime_ns', 'name': 'name'}


def sort_spec(sort):
    if sort not in ('size', 'size_asc', 'file_size', 'file_size_asc', 'modified', 'modified_asc', 'name', 'name_desc'):
        raise ValueError('排序参数无效')
    field = sort.removesuffix('_asc').removesuffix('_desc')
    return SORT_FIELDS[field], sort == 'name_desc' or (field != 'name' and not sort.endswith('_asc'))


def directory_depth(config):
    return 3 if config.get('directory_depth') == 3 else None


def restricted_count(record, totals):
    if record.get('index_mode') == 'directories':
        return record.get('counts', {}).get('restricted', 0)
    return len(totals)


def directory(state, config, root_id, rel='', page=1, sort='size', q=''):
    root = root_for(config, root_id)
    if root is None:
        raise ValueError('目录未登记')
    rel = relative(rel)
    depth = directory_depth(config)
    if depth and len(PurePosixPath(rel).parts) >= depth:
        raise ValueError('第三层仅展示目录容量')
    if not 1 <= page <= 100000 or len(q) > 200:
        raise ValueError('分页或筛选参数无效')
    cold = root.get('storage_tier') == 'cold'
    if cold and sort in ('size', 'size_asc'):
        sort = 'file_' + sort
    field, descending = sort_spec(sort)
    from storage_tree_full import page as full_page, totals_for
    heads = read(Path(state)/'heads'/(root['id']+'.json'),{})
    head = heads.get('', {})
    registry = (read(Path(state)/'restricted-totals.json',{})
                if root.get('shared') and head.get('index_mode') != 'directories' else {})
    totals = totals_for(state, root, head, registry)
    if any(rel == k or rel.startswith(k+'/') for k in totals):
        raise ValueError('受限目录仅提供总量')
    root = dict(root, restricted_count=restricted_count(head, totals), index_mode=head.get('index_mode'))
    record = saved(state, root, rel, heads)
    mode = record.get('index_mode')
    if mode == 'directories':
        heads = {}
    job = job_status(state, root, '' if depth else rel)
    if record.get('database'):
        overrides = {k:dict(h['current'], observed_at=h['observed_at']) for k,h in heads.items()
                     if k and k.rpartition('/')[0] == rel and h['observed_at'] >= record['observed_at']}
        if record.get('scope'):
            totals = totals_for(state, root, record, registry)
            if any(rel == k or rel.startswith(k+'/') for k in totals):
                raise ValueError('受限目录仅提供总量')
        overrides.update((k,v) for k,v in totals.items() if k.rpartition('/')[0] == rel)
        try:
            current, children, total = full_page(state, record, rel, page, sort, q, overrides,
                                                  directories_only=bool(depth))
        except (sqlite3.Error, OSError):
            if rel:
                raise
            # A missing SQLite file must not make the registered root impossible to repair.
            current = dict(record['current'], status='index_error', listing_complete=False)
            children, total = [], 0
            record = dict(record, status='index_error')
        if cold:
            for row in [current, *children]:
                row['disk_bytes'] = None
        return dict(root={k:v for k,v in root.items() if k!='seed'},relative=rel,current=current,
                    observed_at=record['observed_at'],stale=not fresh(record['observed_at']),source=record['source'],
                    scan_status=record['status'],total=total,page=page,page_size=100,items=children,
                    directory_depth=depth,index_mode=mode,job=job,worker=worker_status(state,root['node']),
                    scan_enabled=config.get('enabled',False),counts=record['counts'])
    rows = record['tree']
    if depth or mode == 'directories':
        rows = [row for row in rows if row['kind'] == 'directory']
        for row in rows:
            if row['status'] == 'restricted_total':
                if rel == row['relative'] or rel.startswith(row['relative'] + '/'):
                    raise ValueError('受限目录仅提供总量')
                if mode == 'directories':
                    row.update(included_in_parent=True, listing_complete=False, uid=None)
    # An unvisited directory's own inode blocks are not its content size.
    # Normalize existing snapshots as well, without rewriting their totals.
    for row in rows:
        if row['kind'] == 'directory' and row['status'] == 'unscanned':
            row['disk_bytes'] = row['logical_bytes'] = None
    current = next((r for r in rows if r['relative'] == rel), None)
    if current is None or current['kind'] != 'directory':
        raise ValueError('只能打开清单中已有的目录')
    children = [dict(r) for r in rows if r['relative'] != rel and (str(PurePosixPath(r['relative']).parent) if '/' in r['relative'] else '') == rel]
    for row in children:
        if row['kind'] == 'directory':
            override = heads.get(row['relative'])
            if override and override['observed_at'] >= (record.get('observed_at') or ''):
                row.update(override['current'])
                row['observed_at'] = override['observed_at']
    if q:
        children = [r for r in children if q.casefold() in r['name'].casefold()]
    if cold and (depth or mode == 'directories'):
        for item in [current, *children]:
            item['disk_bytes'] = None
    if field == 'name':
        children.sort(key=lambda row: (row['name'].casefold(), row['name']), reverse=descending)
    else:
        def order(row):
            value = row.get('file_bytes', row.get(field)) if field == 'logical_bytes' else row.get(field)
            return (value is None, (-1 if descending else 1) * (value or 0), row['name'].casefold(), row['name'])
        children.sort(key=order)
    return dict(root={k: v for k, v in root.items() if k != 'seed'}, relative=rel,
                current=current, observed_at=record.get('observed_at'), stale=not fresh(record.get('observed_at')),
                source=record['source'], scan_status=record['status'], total=len(children), page=page, page_size=100,
                items=children[(page-1)*100:page*100], job=job, directory_depth=depth, index_mode=mode,
                worker=worker_status(state, root['node']), scan_enabled=config.get('enabled', False))


def index(state):
    from storage_tree_full import totals_for
    config = settings(state)
    items = []
    registry = None
    summary = dict(total=len(config.get('roots',[])),queued=0,running=0,complete=0,issues=0,not_started=0)
    for root in config.get('roots', []):
        record = read(Path(state) / 'heads' / (root['id'] + '.json'), {}).get('', {})
        current = record.get('current') or seed_rows(root)[0]
        if registry is None and root.get('shared') and record.get('index_mode') != 'directories':
            registry = read(Path(state)/'restricted-totals.json', {})
        totals = totals_for(state, root, record, registry or {})
        when = record.get('observed_at') or root.get('seed', {}).get('observed_at')
        job = job_status(state,root,'') if state else None
        if job and job.get('mode')=='full':
            state_key = job['status'] if job['status'] in ('queued','running') else 'complete' if job.get('scan_status')=='complete' else 'issues'
            summary[state_key] += 1
        else:
            summary['not_started'] += 1
        items.append(dict({k:v for k,v in root.items() if k != 'seed'}, status=current.get('status', 'unscanned'),
                          restricted_count=restricted_count(record, totals), index_mode=record.get('index_mode'),
                          disk_bytes=None if root.get('storage_tier') == 'cold' else current.get('disk_bytes'),
                          logical_bytes=current.get('logical_bytes'), observed_at=when, stale=not fresh(when),job=job))
    return dict(configured=bool(config), enabled=config.get('enabled', False), roots=items,
                directory_depth=directory_depth(config),
                workers={r['node']:worker_status(state, r['node']) for r in items}, demo=config.get('demo', False),scan_summary=summary,
                coverage=('仅扫描已登记的成员目录、共享数据与模型及冷存储公开目录。'
                          if config.get('scope_policy') == 'members-and-key-directories-v1' else '仅覆盖已登记目录；') +
                         '软链接目标和跨挂载目录未扫描。共享盘只扫一次；容量不能跨重叠范围相加。')


def enqueue(state, root_id, rel):
    config = settings(state)
    if not state or not config.get('enabled'):
        raise ValueError('补扫未启用，请先配置节点采集器')
    root = root_for(config, root_id)
    if not root:
        raise ValueError('目录未登记')
    rel = relative(rel)
    if rel:
        try:
            status = directory(state, config, root_id, rel)['current']['status']
        except sqlite3.Error as exc:
            raise ValueError('无法验证该目录，请从登记根重新扫描') from exc
        if status == 'mount_boundary':
            raise ValueError('跨挂载目录需要负责人单独登记')
        if directory_depth(config):
            if status in ('restricted_total', 'unreadable'):
                raise ValueError('受限目录无法补扫')
            # Validate the requested child first. All callers then share one
            # root job, so a subtree refresh cannot reset the depth boundary.
            rel = ''
    if not worker_status(state,root['node'])['available']:
        raise ValueError('对应服务器的采集器离线，已有结果仍可查看')
    with lock(Path(state) / 'queue.lock'):
        # The administrator may narrow scope while an HTTP request is waiting.
        latest = settings(state)
        if (not latest.get('enabled') or not root_for(latest, root_id)
                or directory_depth(latest) != directory_depth(config)):
            raise ValueError('扫描范围已变更，请刷新目录')
        existing = job_status(state, root, rel)
        if existing and (existing['status'] in ('queued', 'running') or fresh(existing.get('updated_at'), 60)):
            return existing
        pending = [read(p) for p in (Path(state) / 'jobs').glob('*.json')]
        if sum(j['status'] in ('queued', 'running') and fresh(j.get('updated_at'), 300) for j in pending) >= 16:
            raise ValueError('扫描队列已满，请稍后重试')
        job = dict(id=scope_key(root, rel), root_id=root_id, relative=relative(rel), node=root['node'],
                   registered_path=root['path'], status='queued', created_at=stamp(), updated_at=stamp(),
                   mode=config.get('scan_mode','bounded'),generation=uuid.uuid4().hex)
        write(Path(state) / 'jobs' / (job['id'] + '.json'), job)
        return job


def import_roots(payload):
    """Reuse team-visible project capacity snapshots, deduplicating shared mounts."""
    roots = {}
    for project in payload.get('projects', []):
        for row in project.get('storage', {}).get('roots', []):
            path = row['path']
            parts = PurePosixPath(path).parts
            if (str(row['node']) not in ('101', '47') or str(PurePosixPath(path)) != path or '..' in parts
                    or not ((parts[:3] == ('/', 'data', 'users') and len(parts) >= 5)
                            or (parts[:4] == ('/', 'data', 'share', 'public') and len(parts) >= 6))):
                raise ValueError('团队进度目录不符合已登记项目范围')
            node = '101' if path.startswith('/data/share/') else str(row['node'])
            key = digest(node + ':' + path)
            entry = roots.setdefault(key, dict(id=key, node=node, path=path, shared=path.startswith('/data/share/'),
                                               aliases=[], projects=[], seed=row))
            if row['node'] not in entry['aliases']:
                entry['aliases'].append(row['node'])
            if project['id'] not in entry['projects']:
                entry['projects'].append(project['id'])
            if (row.get('observed_at') or '') > (entry['seed'].get('observed_at') or ''):
                entry['seed'] = row
    for name in ('datasets', 'models'):
        path = '/data/share/' + name
        key = digest('101:' + path)
        roots.setdefault(key, dict(id=key, node='101', path=path, shared=True, aliases=['101', '47'], projects=[]))
    return sorted(roots.values(), key=lambda r:(not r['shared'], r['node'], r['path']))
