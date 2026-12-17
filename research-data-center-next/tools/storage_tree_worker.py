"""Node-local stat-only worker. No SSH credentials, data writes or content hashing."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import sqlite3
import threading
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage_tree import (digest, directory, fresh, import_roots, lock, read, relative,
                          root_for, scope_key, settings, snapshot_path, stamp, write,
                          member_roots, project_labels, directory_depth)


@contextmanager
def worker_heartbeat(state, node, *, interval=45):
    """Keep only the worker lease fresh across blocking directory reads."""
    stop = threading.Event()
    target = state / 'workers' / (digest(node) + '.json')

    def pulse():
        while not stop.wait(interval):
            try:
                write(target, dict(node=node, observed_at=stamp()))
            except OSError:
                # A failed write does not extend the lease. Retry next interval.
                continue

    thread = threading.Thread(target=pulse, name='storage-heartbeat', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _summary(database, root, generation, notify):
    """Reject malformed helper responses before the immutable publication step."""
    try:
        from tools.storage_tree_summary import scan_directories
        result = scan_directories(database, root, generation, notify)
        if result['status'] in ('complete', 'partial') and (
                result.get('index_mode') != 'directories' or result['current']['relative'] != ''):
            raise ValueError('拒绝发布非根目录汇总')
        return result
    except (ImportError, RuntimeError, IndexError, TypeError) as exc:
        raise ValueError('目录统计服务不可用或响应不完整') from exc


def run_once(state, node, measure=None, *, limit=20000, seconds=40, work_dir=None, full_helpers=None, slice_seconds=None):
    state = Path(state)
    config = settings(state)
    if not config or node not in {r['node'] for r in config['roots']}:
        raise ValueError('节点没有登记目录')
    write(state / 'workers' / (digest(node) + '.json'), dict(node=node, observed_at=stamp()))
    if not config.get('enabled'):
        return None
    with lock(state / ('worker-' + digest(node) + '.lock'), nonblocking=True), worker_heartbeat(state, node):
        # Scope changes acquire this same lock. Do not use the configuration
        # read before it was acquired to select a more detailed collector.
        config = settings(state)
        if not config.get('enabled'):
            return None
        directories = directory_depth(config) == 3
        # Holding the node lock proves that no previous worker is still active.
        # Keep its checkpoint, but show it as waiting while other roots get a turn.
        for path in (state / 'jobs').glob('*.json'):
            previous = read(path)
            if previous.get('node') == node and previous.get('mode') == 'full' and previous.get('status') == 'running':
                previous.update(status='queued', updated_at=stamp(), message='采集器恢复，检查点已保留，等待自动续扫')
                write(path, previous)
        for path in sorted((state / 'jobs').glob('*.json'), key=lambda p:p.stat().st_mtime_ns):
            job = read(path)
            if job.get('node') != node or job['status'] not in ('queued', 'running'):
                continue
            full = job.get('mode') == 'full'
            if not directories and not full and (job['status'] == 'running' or not fresh(job.get('updated_at'), 300)):
                job.update(status='interrupted', updated_at=stamp(), message='上次任务中断或等待超时，请重新提交')
                write(path, job)
                continue
            try:
                root = root_for(config, job['root_id'])
                rel = relative(job['relative'])
                if not root or root['node'] != node or root['path'] != job.get('registered_path') or job['id'] != scope_key(root, rel) or path.name != job['id'] + '.json':
                    raise ValueError('目录登记已变更')
                if directories:
                    generation = job.get('generation')
                    if (not full or rel or not isinstance(generation, str)
                            or not re.fullmatch(r'[0-9a-f]{32}', generation)):
                        raise ValueError('三层扫描仅接受已登记的完整根任务')
                if rel and directory(state, config, root['id'], rel)['current']['status'] == 'mount_boundary':
                    raise ValueError('跨挂载目录需单独登记')
                job.update(status='running', updated_at=stamp())
                write(path, job)
                if full:
                    if work_dir is None or (not directories and full_helpers is None):
                        raise ValueError('完整扫描需配置本机检查点目录')
                    from storage_tree_full import scan, publish
                    database = Path(work_dir) / (job['id']+'-'+digest(job['generation'])+'.sqlite3')
                    def notify(value):
                        job.update(progress=value,updated_at=stamp())
                        write(path,job)
                    if directories:
                        result = _summary(database, root, generation, notify)
                    else:
                        result = scan(database,root,rel,job['generation'],full_helpers,notify,yield_seconds=slice_seconds)
                    if result['status']=='running':
                        job.update(status='queued',message='检查点已保存，将自动继续完整扫描')
                    elif result['status'] in ('complete','partial'):
                        publish(state,root,rel,database,job['generation'],result,notify)
                        job.update(status='complete',scan_status=result['status'],message='完整遍历已结束',counts=result['counts'])
                    else:
                        job.update(status='failed',scan_status=result['status'],message='目录不可扫描；已记录原因并保留旧结果')
                else:
                    if measure is None:
                        raise ValueError('未配置旧版概要采集器')
                    result = measure(dict(root, path=str(Path(root['path']) / rel)), [], limit, tree=True, seconds=seconds)
                if full:
                    pass
                elif 'tree' not in result or result['status'] in ('missing', 'link', 'not_directory', 'unreadable'):
                    job.update(status='failed', scan_status=result['status'], message='目录不可扫描；保留之前的结果')
                else:
                    rows = result.pop('tree')
                    for row in rows:
                        row['relative'] = str(Path(rel) / row['relative']) if rel else row['relative']
                    record = dict(scope=rel, source='storage_scan', observed_at=result['observed_at'],
                                  status=result['status'], tree=rows,
                                  counts={k:result[k] for k in ('files','links','errors','hardlinks_skipped','mount_boundaries')})
                    # Full snapshot first, then small headers used by root listings.
                    write(snapshot_path(state, root, rel), record)
                    heads_path = state / 'heads' / (root['id'] + '.json')
                    heads = read(heads_path, {})
                    # A new ancestor scan invalidates older child overlays.
                    heads = {k:v for k,v in heads.items() if not (k == rel or (not rel or k.startswith(rel + '/')))}
                    heads[rel] = dict(observed_at=record['observed_at'], current=next(r for r in rows if r['relative'] == rel))
                    write(heads_path, heads)
                    job.update(status='complete', scan_status=result['status'], message='已更新；部分扫描时容量为已扫描部分的下限')
            except (OSError, ValueError, KeyError, sqlite3.Error):
                job.update(status='failed', message='扫描未完成，请检查目录登记、访问权限和采集器日志；旧结果保留')
            job['updated_at'] = stamp()
            write(path, job)
            # Separate node journals avoid cross-client append races on NFS.
            (state / 'events').mkdir(mode=0o700, exist_ok=True)
            fd = os.open(state / 'events' / (digest(node) + '.jsonl'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as stream:
                stream.write(json.dumps(job, ensure_ascii=True) + '\n')
            write(state / 'workers' / (digest(node) + '.json'), dict(node=node, observed_at=stamp()))
            return job
    return None


def queue_all(state, *, if_idle=False):
    """Queue one full round; nightly scheduling leaves any active round intact."""
    state = Path(state)
    config = settings(state)
    if not config.get('enabled') or config.get('scan_mode') != 'full':
        raise ValueError('Enable scan_mode=full before queuing a complete scan')
    with lock(state / 'queue.lock'):
        config = settings(state)
        if not config.get('enabled') or config.get('scan_mode') != 'full':
            raise ValueError('Enable scan_mode=full before queuing a complete scan')
        if if_idle:
            pending = sum(read(path).get('status') in ('queued', 'running')
                          for path in (state / 'jobs').glob('*.json'))
            if pending:
                return dict(queued=0, skipped='queue_busy', pending=pending)
        total = 0
        for root in config['roots']:
            name = scope_key(root, '')
            target = state / 'jobs' / (name + '.json')
            previous = read(target, {})
            if previous.get('mode') == 'full' and previous.get('status') in ('queued', 'running'):
                continue
            write(target, dict(id=name, root_id=root['id'], relative='', node=root['node'],
                               registered_path=root['path'], mode='full', generation=uuid.uuid4().hex,
                               status='queued', created_at=stamp(), updated_at=stamp()))
            total += 1
    return dict(queued=total)


def configure_scope(state, inventory, apply=False, *, cold_paths=None):
    """Caller stops node workers for apply; old observations remain on disk."""
    state = Path(state)
    with lock(state / 'queue.lock'):
        current = settings(state)
        if cold_paths is None:
            cold_paths = [r['path'] for r in current.get('roots', []) if r.get('storage_tier') == 'cold']
        if not isinstance(cold_paths, list):
            raise ValueError('冷存储清册必须是路径数组')
        roots = member_roots(inventory, cold_paths)
        project_labels(roots, current.get('roots', []))
        ids = {r['id'] for r in roots}
        removed = [r for r in current.get('roots', []) if r['id'] not in ids]
        result = dict(roots=roots, removed=[{'node':r['node'],'path':r['path']} for r in removed], applied=apply)
        if apply:
            # Refuse to race a collector holding a node lock. Acquire in fixed order.
            from contextlib import ExitStack
            with ExitStack() as stack:
                for node in ('101','47'):
                    stack.enter_context(lock(state / ('worker-'+digest(node)+'.lock'), nonblocking=True))
                write(state / 'settings.json', dict(current,roots=roots,scope_policy='members-and-key-directories-v1'))
                for path in (state / 'jobs').glob('*.json'):
                    job = read(path)
                    if job.get('root_id') not in ids and job.get('status') in ('queued','running'):
                        job.update(status='cancelled',updated_at=stamp(),message='目录已退出扫描范围，历史快照和检查点保留')
                        write(path,job)
        return result


def import_totals(state, inventory, results, *, apply=False):
    """Join path-free measurements to a reviewed inventory, as the unprivileged worker."""
    from tools.storage_tree_totals import validate
    validate(inventory)
    with lock(state/'queue.lock'):
        roots = {r['path']:r for r in settings(state)['roots'] if r.get('shared') and r['node']=='101'}
        rows = {v['id']:v for v in results}
        if len(rows) != len(results) or len(rows) != len(inventory) or not rows:
            raise ValueError('统计回执不全或重复')
        groups = {}
        added = 0
        for item in inventory:
            root = roots[item['root']]
            rel = relative(item['relative'])
            row = rows[hashlib.sha256((root['path']+'/'+rel).encode()).hexdigest()]
            if row['status'] == 'unavailable':
                continue
            if row['status'] != 'complete' or not fresh(row.get('observed_at'), 7*86400):
                raise ValueError('统计回执失效')
            logical, disk = row['logical_bytes'], row['disk_bytes']
            if (type(logical) is not int or not 0 <= logical < 2**63 or
                    (disk is not None if root.get('storage_tier')=='cold'
                     else type(disk) is not int or not 0 <= disk < 2**63)):
                raise ValueError('无效的容量记录')
            groups.setdefault(root['id'],{})[rel] = dict(device=item['device'], inode=item['inode'],
                uid=item['uid'], logical_bytes=logical, disk_bytes=disk, observed_at=row['observed_at'])
            added += 1
        if not added:
            raise ValueError('没有可用的统计回执')
        if apply:
            write(state/'restricted-totals.json', groups)
        return dict(applied=apply, measured=added, unavailable=len(rows)-added, roots=len(groups))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    totals = commands.add_parser('import-totals', help='Validate an isolated measurement batch; no elevated permissions')
    totals.add_argument('--inventory', type=Path, required=True)
    totals.add_argument('--totals', type=Path, required=True)
    totals.add_argument('--apply', action='store_true')
    seed = commands.add_parser('import-projects')
    seed.add_argument('--input', type=Path, required=True, help='Saved team-visible /api/team/project-cards response')
    scope = commands.add_parser('configure-scope',help='Plan member/key-directory scope from a reviewed member inventory')
    scope.add_argument('--inventory',type=Path,required=True,help='JSON: {"101":["member"],"47":["member"]}')
    scope.add_argument('--cold-inventory', type=Path, help='JSON array of approved cold roots; omit to retain existing ones')
    scope.add_argument('--apply',action='store_true',help='Apply after stopping both node collectors; retain old snapshots')
    batch = commands.add_parser('queue-all',help='Queue a complete metadata scan of every registered root')
    batch.add_argument('--if-idle', action='store_true', help='Skip the entire new round if any scan is queued or running')
    worker = commands.add_parser('once')
    worker.add_argument('--node', required=True)
    worker.add_argument('--progress-code', type=Path, help='Trusted directory containing research_weekly/ for legacy scans')
    worker.add_argument('--entry-limit', type=int, default=20000)
    worker.add_argument('--seconds', type=int, default=40)
    worker.add_argument('--work-dir',type=Path,help='Node-local private checkpoint directory; never use NFS for active SQLite')
    worker.add_argument('--drain',action='store_true',help='Process queued roots sequentially until this node has no pending jobs')
    worker.add_argument('--slice-seconds',type=int,default=45,help='Yield between directories for fair scheduling; unfinished scans are automatically resumed')
    args = parser.parse_args()
    if args.command == 'import-totals':
        try:
            inventory = read(args.inventory)
            rows = [json.loads(line) for line in args.totals.read_text(encoding='utf-8').splitlines()]
            print(json.dumps(import_totals(args.state, inventory, rows, apply=args.apply)))
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            parser.error('统计清册或回执无效，未写入')
        return
    if args.command == 'configure-scope':
        cold_paths = json.loads(args.cold_inventory.read_text(encoding='utf-8')) if args.cold_inventory else None
        print(json.dumps(configure_scope(args.state,read(args.inventory),args.apply,cold_paths=cold_paths),ensure_ascii=False))
        return
    if args.command == 'import-projects':
        args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        current = settings(args.state)
        roots = import_roots(read(args.input))
        with lock(args.state / 'queue.lock'):
            current = settings(args.state)
            if current.get('scope_policy') == 'members-and-key-directories-v1':
                roots = project_labels(current['roots'], roots)
            write(args.state / 'settings.json', dict(current, roots=roots, enabled=current.get('enabled', True)))
        print(json.dumps(dict(registered=len(roots), state=str(args.state))))
        return
    if args.command == 'queue-all':
        try:
            result = queue_all(args.state, if_idle=args.if_idle)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result))
        return
    if not 1 <= args.entry_limit <= 50000 or not 1 <= args.seconds <= 60 or not 1 <= args.slice_seconds <= 3600:
        parser.error('entry-limit must be 1..50000; seconds must be 1..60')
    measure = full_helpers = None
    if directory_depth(settings(args.state)) is None:
        if args.progress_code is None:
            parser.error('--progress-code is required for legacy scans')
        sys.path.insert(0, str(args.progress_code.resolve()))
        from research_weekly.project_storage import measure, entries_at, tree_entry
        full_helpers = (entries_at, tree_entry)
    while True:
        try:
            result = run_once(args.state, args.node, measure, limit=args.entry_limit, seconds=args.seconds,
                              work_dir=args.work_dir,full_helpers=full_helpers,slice_seconds=args.slice_seconds)
        except BlockingIOError:
            result = dict(status='busy')
        print(json.dumps(result or dict(status='idle'), ensure_ascii=True),flush=True)
        if not args.drain or not result or result.get('status')=='busy':
            break


if __name__ == '__main__':
    main()
