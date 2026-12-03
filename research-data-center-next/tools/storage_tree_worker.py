"""Node-local stat-only worker. No SSH credentials, data writes or content hashing."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage_tree import (digest, directory, fresh, import_roots, lock, read, relative,
                          root_for, scope_key, settings, snapshot_path, stamp, write)


def run_once(state, node, measure, *, limit=20000, seconds=40):
    state = Path(state)
    config = settings(state)
    if not config or node not in {r['node'] for r in config['roots']}:
        raise ValueError('节点没有登记目录')
    write(state / 'workers' / (digest(node) + '.json'), dict(node=node, observed_at=stamp()))
    if not config.get('enabled'):
        return None
    with lock(state / ('worker-' + digest(node) + '.lock'), nonblocking=True):
        for path in sorted((state / 'jobs').glob('*.json'), key=lambda p:p.stat().st_mtime_ns):
            job = read(path)
            if job.get('node') != node or job['status'] not in ('queued', 'running'):
                continue
            if job['status'] == 'running' or not fresh(job.get('updated_at'), 300):
                job.update(status='interrupted', updated_at=stamp(), message='上次任务中断或等待超时，请重新提交')
                write(path, job)
                continue
            root = root_for(config, job['root_id'])
            try:
                rel = relative(job['relative'])
                if not root or root['node'] != node or root['path'] != job.get('registered_path') or job['id'] != scope_key(root, rel) or path.name != job['id'] + '.json':
                    raise ValueError('目录登记已变更')
                view = directory(state, config, root['id'], rel)
                if view['current']['status'] == 'mount_boundary':
                    raise ValueError('跨挂载目录需单独登记')
                job.update(status='running', updated_at=stamp())
                write(path, job)
                result = measure(dict(root, path=str(Path(root['path']) / rel)), [], limit, tree=True, seconds=seconds)
                if 'tree' not in result or result['status'] in ('missing', 'link', 'not_directory', 'unreadable'):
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
            except (OSError, ValueError, KeyError):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    seed = commands.add_parser('import-projects')
    seed.add_argument('--input', type=Path, required=True, help='Saved team-visible /api/team/project-cards response')
    worker = commands.add_parser('once')
    worker.add_argument('--node', required=True)
    worker.add_argument('--progress-code', type=Path, required=True, help='Trusted directory containing research_weekly/')
    worker.add_argument('--entry-limit', type=int, default=20000)
    worker.add_argument('--seconds', type=int, default=40)
    args = parser.parse_args()
    if args.command == 'import-projects':
        args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        current = settings(args.state)
        roots = import_roots(read(args.input))
        write(args.state / 'settings.json', dict(current, roots=roots, enabled=current.get('enabled', True)))
        print(json.dumps(dict(registered=len(roots), state=str(args.state))))
        return
    if not 1 <= args.entry_limit <= 50000 or not 1 <= args.seconds <= 60:
        parser.error('entry-limit must be 1..50000; seconds must be 1..60')
    sys.path.insert(0, str(args.progress_code.resolve()))
    from research_weekly.project_storage import measure
    try:
        result = run_once(args.state, args.node, measure, limit=args.entry_limit, seconds=args.seconds)
    except BlockingIOError:
        result = dict(status='busy')
    print(json.dumps(result or dict(status='idle'), ensure_ascii=True))


if __name__ == '__main__':
    main()
