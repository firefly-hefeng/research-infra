"""Local, source-attributed member reports for approved project roots on the two nodes."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
from zoneinfo import ZoneInfo

from .experiment_collector import allowed_dir, atomic, open_root, registry


ZONE = ZoneInfo('Asia/Shanghai')
TYPES = {'.py': '代码', '.sh': '代码', '.r': '代码', '.ipynb': '笔记本',
         '.md': '研究文档', '.rst': '研究文档', '.toml': '配置'}
EXCLUDES = {'backup', 'bak', 'archive', 'checkpoints', 'checkpoint', 'weights', 'vendor', 'envs', 'logs',
            'personal', 'restricted', 'sensitive', '个人', '私人', '受限', '保密'}


def _eligible_dir(name):
    lower = name.casefold()
    return allowed_dir(name) and lower not in EXCLUDES and not lower.startswith(('checkpoint-', 'backup-', 'backup_'))


def _root_activity(rule, other_roots, start, end):
    from .project_discovery import team_readable
    counts = defaultdict(Counter)
    complete = True
    visited = 0
    def error(_exc):
        nonlocal complete
        complete = False
    try:
        fd = open_root(rule['path'])
    except OSError:
        return {}, 'unreadable'
    try:
        if not team_readable(os.fstat(fd), fd, 5):
            return {}, 'unreadable'
        for rel, dirs, names, here in os.fwalk('.', dir_fd=fd, follow_symlinks=False, onerror=error):
            visited += 1
            if visited > rule.get('max_directories', 15000):
                complete = False
                break
            members = []
            for name in dirs:
                if not _eligible_dir(name) or str(Path(rule['path']) / rel / name) in other_roots:
                    continue
                try:
                    info = os.stat(name, dir_fd=here, follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) and team_readable(info, f'/proc/self/fd/{here}/{name}', 5):
                        members.append(name)
                except OSError:
                    complete = False
            dirs[:] = sorted(members)
            if len(Path(rel).parts) >= rule.get('max_depth', 10) and dirs:
                dirs.clear()
                complete = False
            for name in names:
                kind = TYPES.get(Path(name).suffix.lower())
                if not kind or not _eligible_dir(name):
                    continue
                try:
                    info = os.stat(name, dir_fd=here, follow_symlinks=False)
                except OSError:
                    complete = False
                    continue
                if (stat.S_ISREG(info.st_mode) and start <= info.st_mtime < end
                        and team_readable(info, f'/proc/self/fd/{here}/{name}', 4)):
                    day = datetime.fromtimestamp(info.st_mtime, ZONE).date().isoformat()
                    counts[day][kind] += 1
    finally:
        os.close(fd)
    return counts, 'ok' if complete else 'partial'


def scan(rules, node, output, today):
    """Read timestamps and file types only. Never publish code, filenames or file contents."""
    rows = [r for r in rules if r['node'] == node]
    if not rows:
        raise ValueError('本节点没有已归属项目')
    roots = {r['path'] for r in rows}
    first = today - timedelta(days=today.weekday() + 7)
    start = datetime.combine(first, datetime.min.time(), ZONE).timestamp()
    end = datetime.combine(today + timedelta(days=1), datetime.min.time(), ZONE).timestamp()
    out = []
    for r in rows:
        # A root explicitly inside a private, hidden or backup subtree is also excluded.
        if not _team_root(r['path']):
            continue
        days, status = _root_activity(r, roots - {r['path']}, start, end)
        out.append({'root_id': r['root_id'], 'days': days, 'status': status})
    from .project_discovery import find_projects
    discovered, discovery_coverage = find_projects(rules, node, _eligible_dir)
    for item in discovered:
        rule = {'path': item['path'], 'max_depth': 5, 'max_directories': 1000}
        item['days'], item['status'] = _root_activity(rule, roots, start, end)
    snapshot = {'schema_version': 1, 'node': node, 'observed_at': datetime.now(timezone.utc).isoformat(),
                'first': first.isoformat(), 'last': today.isoformat(), 'roots': out,
                'discovered': discovered, 'discovery_coverage': discovery_coverage}
    atomic(Path(output), json.dumps(snapshot, ensure_ascii=False).encode())
    return {'node': node, 'roots': len(out), 'discovered': len(discovered),
            'status': dict(Counter(r['status'] for r in out)), 'discovery_coverage': discovery_coverage}


def _team_root(path):
    # /data is the mount prefix. Check the project components after the anchored base.
    parts = Path(path).parts
    for base in (('/', 'data', 'users'), ('/', 'data', 'share', 'public'), ('/', 'data', 'share', 'incoming')):
        if parts[:len(base)] == base:
            return len(parts) > len(base) + 1 and all(_eligible_dir(part) for part in parts[len(base):])
    return False


def auto_path(cfg, uid, kind, period):
    from .core import child
    return child(cfg['roots']['state'], 'automatic-reports', uid, kind, period + '.md')


def _allowed(cfg):
    from .members import registered_members
    from .notebook_projects import project_memberships
    people = {m['id']: m for m in registered_members(cfg)}
    projects = {p['id']: p for p in project_memberships(cfg)}
    return people, {(p['id'], m['id']): p['name'] for p in projects.values() for m in p['members'] if m['id'] in people}


def _collect(cfg, snapshots, first, today):
    from .core import read_text
    from .experiment_observations import _database
    people, projects = _allowed(cfg)
    database = _database(cfg)
    if not database.is_file():
        raise ValueError('项目观测库尚未导入')
    activity = defaultdict(lambda: defaultdict(Counter))
    evidence = defaultdict(dict)
    coverage = defaultdict(Counter)
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        roots = {}
        known = []
        for rid, node, pid, uid, path in db.execute('SELECT id,node,project,member,path FROM roots WHERE active=1'):
            if (pid, uid) in projects and _team_root(path):
                roots[rid] = (node, pid, uid)
                known.append({'path': path, 'member_id': uid})
        begin = datetime.combine(first, datetime.min.time(), ZONE).astimezone(timezone.utc).isoformat(timespec='microseconds')
        end = datetime.combine(today + timedelta(days=1), datetime.min.time(), ZONE).astimezone(timezone.utc).isoformat(timespec='microseconds')
        rows = db.execute('''SELECT root,id,version,data FROM observations WHERE updated>=? AND updated<?
               UNION ALL SELECT o.root,r.id,r.version,r.data FROM revisions r JOIN observations o ON r.id=o.id
               WHERE r.seen>=?''', (begin, end, begin))
        for rid, ident, revision, blob in rows:
            if rid not in roots:
                continue
            node, pid, uid = roots[rid]
            record = json.loads(blob)
            day = datetime.fromisoformat(record['updated_at']).astimezone(ZONE).date()
            if not first <= day <= today:
                continue
            key = uid, day
            if revision >= evidence[key].get(ident, {}).get('revision', 0):
                evidence[key][ident] = {'project': pid, 'revision': revision, 'state': record.get('state', 'unknown'),
                                        'metrics': record.get('metrics', {}), 'node': node}
    from .project_discovery import accounts, candidate_id, LABEL, LOCAL, PUBLIC, CONTAINERS
    owners = accounts(known)
    node_times, candidates = {}, {}
    def file_counts(value):
        return {k: n for k, n in value.items() if k in TYPES.values() and type(n) is int and n >= 0}
    for node, path in snapshots.items():
        snap = json.loads(read_text(path, 8_000_000))
        if snap.get('schema_version') != 1 or snap.get('node') != node:
            raise ValueError('成员目录快照节点或版本错误')
        captured = datetime.fromisoformat(snap['observed_at'])
        if captured.tzinfo is None or captured.astimezone(ZONE).date() < today - timedelta(days=1):
            raise ValueError('成员目录快照过期，请先更新节点扫描')
        node_times[node] = captured.isoformat()
        for row in snap['roots']:
            rid = row['root_id']
            if rid not in roots or roots[rid][0] != node:
                continue
            _, pid, uid = roots[rid]
            coverage[uid][row['status']] += 1
            for period, counts in row['days'].items():
                day = date.fromisoformat(period)
                if first <= day <= today:
                    activity[uid, day][pid].update(file_counts(counts))
        for item in snap.get('discovered', []):
            path = Path(item['path'])
            base = PUBLIC if node == '101' and PUBLIC in path.parents else LOCAL
            if base not in path.parents or not _team_root(path):
                continue
            rel = path.relative_to(base).parts
            if not (len(rel) == 2 or len(rel) == 3 and rel[1] in CONTAINERS):
                continue
            uid, ident = owners.get(rel[0]), candidate_id(node, path)
            if (not uid or uid != item['member_id'] or uid not in people or ident != item['candidate_id']
                    or item['node'] != node or item['account'] != rel[0] or not LABEL.fullmatch(item['name'])
                    or item['basis'] not in ('public_project','team_manifest')
                    or base == LOCAL and item['basis'] != 'team_manifest'):
                continue
            claimed = item['claimed_project_id']
            pid = claimed if (claimed, uid) in projects else ident
            projects.setdefault((pid, uid), item['name'] + '（自动发现，待归并）')
            entry = candidates.setdefault(pid, {'id': pid, 'name': projects[pid, uid], 'members': [], 'activity': [],
                                                'as_of': '', 'pending_merge': pid == ident})
            if people[uid]['name'] not in entry['members']:
                entry['members'].append(people[uid]['name'])
            entry['as_of'] = max(entry['as_of'], node_times[node])
            coverage[uid][item['status']] += 1
            for period, counts in sorted(item['days'].items()):
                day = date.fromisoformat(period)
                if first <= day <= today:
                    clean = file_counts(counts)
                    activity[uid, day][pid].update(clean)
                    entry['activity'].append({'date': day.isoformat(), 'node': node, 'member_id': uid,
                                              'source_id': ident, 'basis': item['basis'], 'files': clean})
    return people, projects, activity, evidence, coverage, node_times, candidates


def _fields(uid, days, projects, activity, evidence, coverage):
    totals = defaultdict(Counter)
    records = {}
    for day in days:
        for pid, counts in activity.get((uid, day), {}).items():
            totals[pid].update(counts)
        records.update(evidence.get((uid, day), {}))
    if not totals and not records:
        return None
    done = ['平台自动生成。按北京时间统计归属项目目录中修改的文件和聚合实验记录。']
    for pid, counts in sorted(totals.items()):
        tally = '、'.join(f'{k} {n} 份' for k, n in sorted(counts.items()))
        done.append(f'{projects[pid, uid]}（{pid}）更新了{tally}。')
    if records:
        done.append(f'聚合实验记录有 {len(records)} 条更新。日期取来源文件更新时间。')
    results = []
    for ident, row in sorted(records.items())[:12]:
        state = {'running': '运行中', 'finished': '已完成', 'failed': '失败'}.get(row['state'], '状态待核实')
        values = '、'.join(f'{k}={v}' for k, v in sorted(row['metrics'].items())[:4]
                          if type(v) in (int, float))
        results.append(f"{projects[row['project'], uid]}（{row['project']}），节点 {row['node']}，{state}。"
                       f"{values + '。' if values else ''}[观测 {ident}，版本 {row['revision']}]"
                       f"(/progress/api/notebooks/{row['project']}/{uid}?observation={ident})。")
    if len(records) > 12:
        results.append(f'其余 {len(records) - 12} 条可在项目实验记录本查阅。')
    counts = coverage.get(uid, {})
    return {'done': '\n'.join(done), 'results': '\n'.join(results) or '本期只有项目文件更新，尚无可引用的聚合实验结果。',
            'blockers': f"目录采集覆盖完整 {counts.get('ok', 0)} 处，部分 {counts.get('partial', 0)} 处，"
                        f"不可读 {counts.get('unreadable', 0)} 处。成员实际遇到的阻塞未说明。",
            'next': '来源中没有可核实的后续计划。'}


def publish(cfg, snapshots, today):
    from . import daily_reports
    from .core import atomic_write, child, locked, read_text, report_markdown, week_id, write_json
    if not daily_reports.team_sharing_enabled(cfg):
        raise ValueError('此部署尚未启用团队项目共享')
    first = today - timedelta(days=today.weekday() + 7)
    with locked(cfg, 'automatic-member-reports'):
        people, projects, activity, evidence, coverage, node_times, candidates = _collect(cfg, snapshots, first, today)
        all_days = [first + timedelta(days=n) for n in range((today - first).days + 1)]
        periods = [('daily', day.isoformat(), [day]) for day in all_days]
        weeks = sorted({week_id(day) for day in all_days})
        periods.extend(('weekly', week, [d for d in all_days if week_id(d) == week]) for week in weeks)
        counts = Counter()
        for uid, person in people.items():
            for kind, period, days in periods:
                fields = _fields(uid, days, projects, activity, evidence, coverage)
                if not fields:
                    # Recompute the mutable reporting window. A revoked public marker or root
                    # must not leave its previous machine-authored text visible for this period.
                    auto_path(cfg, uid, kind, period).unlink(missing_ok=True)
                    continue
                render = daily_reports.markdown if kind == 'daily' else report_markdown
                body = render(person['name'], period, fields)
                target = auto_path(cfg, uid, kind, period)
                if not target.exists() or read_text(target, cfg['summary']['max_report_bytes']) != body:
                    atomic_write(target, body)
                    counts['written'] += 1
                counts[kind] += 1
        from .project_context import record_journals
        record_journals(cfg, candidates)
        write_json(child(cfg['roots']['state'], 'automatic-reports', 'project-index.json'),
                   {'schema_version': 1, 'projects': candidates, 'captures': node_times})
        result = {'first': first.isoformat(), 'last': today.isoformat(), 'members': len(people),
                  'discovered_projects': len(candidates), 'pending_merge': sum(v['pending_merge'] for v in candidates.values()),
                  'members_with_roots': len(coverage), 'captures': node_times, **counts}
        write_json(child(cfg['roots']['state'], 'automatic-reports', 'last-run.json'), result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    sc = commands.add_parser('scan')
    for name in ('registry', 'node', 'out'):
        sc.add_argument('--' + name, required=True)
    pb = commands.add_parser('publish')
    pb.add_argument('--config', required=True)
    pb.add_argument('--snapshots', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'scan':
        result = scan(registry(args.registry), args.node, args.out, datetime.now(ZONE).date())
    else:
        from .core import load_config, now
        cfg = load_config(args.config)
        result = publish(cfg, {n: args.snapshots / f'activity-{n}.json' for n in ('101', '47')}, now(cfg).date())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
