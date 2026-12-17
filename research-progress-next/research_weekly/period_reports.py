"""Local, source-attributed member reports for approved project roots on the two nodes."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from zoneinfo import ZoneInfo

from .experiment_collector import allowed_dir, atomic, registry


ZONE = ZoneInfo('Asia/Shanghai')
TYPES = {'.py': '代码', '.sh': '代码', '.r': '代码', '.ipynb': '笔记本',
         '.md': '研究文档', '.rst': '研究文档', '.toml': '配置'}
EXCLUDES = {'backup', 'bak', 'archive', 'checkpoints', 'checkpoint', 'weights', 'vendor', 'envs', 'logs',
            'personal', 'restricted', 'sensitive', '个人', '私人', '受限', '保密'}


class EvidenceUnavailable(RuntimeError):
    pass


def _eligible_dir(name):
    lower = name.casefold()
    return allowed_dir(name) and lower not in EXCLUDES and not lower.startswith(('checkpoint-', 'backup-', 'backup_'))


def _root_activity(rule, other_roots, start, end, *, identity=None, accounts=None):
    from .project_discovery import LOCAL, PUBLIC, candidate_id, read_exp_binding_fd, team_readable
    from .team_access import open_team_root, shared_directory
    counts = defaultdict(Counter)
    complete = True
    visited = 0
    def error(_exc):
        nonlocal complete
        complete = False
    try:
        fd = open_team_root(rule['path'])
    except OSError:
        return {}, 'unreadable'
    try:
        info = os.fstat(fd)
        if not team_readable(info, fd, 5):
            return {}, 'unreadable'
        if identity is not None and accounts:
            path = Path(rule['path'])
            base = next((root for root in (LOCAL, PUBLIC) if root in path.parents), None)
            if base:
                account = path.relative_to(base).parts[0]
                if accounts.get(account) == info.st_uid:
                    identity.update(linux_account=account, linux_uid=info.st_uid)
                    binding = read_exp_binding_fd(fd, expected_uid=info.st_uid)
                    if binding:
                        identity.update(exp_binding=binding, binding_origin=candidate_id(rule['node'], path))
        for rel, dirs, names, here in os.fwalk('.', dir_fd=fd, follow_symlinks=False, onerror=error):
            if not shared_directory(here):
                dirs.clear()
                continue
            visited += 1
            if visited > rule.get('max_directories', 15000):
                complete = False
                break
            members = []
            for name in dirs:
                if not _eligible_dir(name) or str(Path(rule['path']) / rel / name) in other_roots:
                    continue
                try:
                    child = os.open(name, os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY, dir_fd=here)
                    try:
                        if shared_directory(child):
                            members.append(name)
                    finally:
                        os.close(child)
                except OSError:
                    complete = False
            dirs[:] = sorted(members)
            if len(Path(rel).parts) >= rule.get('max_depth', 10) and dirs:
                dirs.clear()
                complete = False
            for name in names:
                if name.casefold() in ('agents.md', 'agents.override.md'):
                    continue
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
    """Read timestamps, file types and bounded project bindings at the owning node."""
    from .project_discovery import find_projects, lab_accounts
    linux_users = lab_accounts()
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
        row = {'root_id': r['root_id']}
        days, status = _root_activity(r, roots - {r['path']}, start, end, identity=row, accounts=linux_users)
        row.update(days=days, status=status)
        out.append(row)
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
            return (len(parts) > len(base) + 1 and parts[len(base)] != 'rmp'
                    and all(_eligible_dir(part) for part in parts[len(base):]))
    return False


def auto_path(cfg, uid, kind, period):
    from .core import child
    return child(cfg['roots']['state'], 'automatic-reports', uid, kind, period + '.md')


def visible_auto_path(cfg, uid, kind, period):
    """A previous machine report may cite an observation withdrawn since publication."""
    from .core import read_text
    from .experiment_observations import _database
    path = auto_path(cfg, uid, kind, period)
    if not path.is_file():
        return None
    from .core import child
    scope = child(cfg['roots']['state'], 'automatic-reports', 'report-scope.json')
    if scope.is_file():
        members = json.loads(read_text(scope, 2_000_000))
        allowed = set(members.get(uid, []))
        body = read_text(path, cfg['summary']['max_report_bytes'])
        cited = re.findall(r'（([A-Za-z0-9_-]+)）(?:更新了|记录到|，节点)', body)
        if uid not in members or any(p not in allowed for p in cited):
            return None
    dbpath = _database(cfg)
    if not dbpath.is_file():
        return path
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if (not db.execute("SELECT 1 FROM sqlite_master WHERE name='withdrawn_observations'").fetchone()
                or not db.execute('SELECT 1 FROM withdrawn_observations LIMIT 1').fetchone()):
            return path
        fields = read_text(path, cfg['summary']['max_report_bytes'])
        refs = re.findall(r'\[观测 ([a-f0-9]{32})，版本 (\d+)\]',fields)
        if any(db.execute('SELECT 1 FROM withdrawn_observations WHERE id=? AND version=?', (oid,int(ver))).fetchone()
               for oid,ver in refs):
            return None
    return path


def _allowed(cfg, *, persist_aliases=True):
    from .members import registered_members
    from .notebook_projects import project_memberships
    people = {m['id']: m for m in registered_members(cfg)}
    projects = {p['id']: p for p in project_memberships(cfg, persist_aliases=persist_aliases)}
    return people, {(p['id'], m['id']): p['name'] for p in projects.values() for m in p['members'] if m['id'] in people}


def _collect(cfg, snapshots, first, today, *, freshness_date=None, mapping_sink=None):
    from .core import read_text
    from .experiment_observations import _database
    from .project_mapping import Resolver
    from .project_discovery import (accounts, account_id, candidate_id, lab_accounts,
                                    ID as DISCOVERY_ID, LABEL, LOCAL, PUBLIC, CONTAINERS, RECORD_ID_RE)
    people, projects = _allowed(cfg)
    mappings = Resolver(cfg, people, projects)
    database = _database(cfg)
    if not database.is_file():
        raise EvidenceUnavailable('项目观测库尚未导入')
    activity = defaultdict(lambda: defaultdict(Counter))
    evidence = defaultdict(dict)
    coverage = defaultdict(Counter)
    # A local path can name different projects on 101 and 47. Resolve only the
    # binding captured by the matching node, before attributing its observations.
    linux_users = lab_accounts()
    snapshots_by_node, node_times, registered_bindings = {}, {}, {}
    for node, path in snapshots.items():
        snap = json.loads(read_text(path, 8_000_000))
        if snap.get('schema_version') != 1 or snap.get('node') != node:
            raise ValueError('成员目录快照节点或版本错误')
        captured = datetime.fromisoformat(snap['observed_at'])
        if captured.tzinfo is None or captured.astimezone(ZONE).date() < (freshness_date or today) - timedelta(days=1):
            raise EvidenceUnavailable('成员目录快照过期，请先更新节点采集')
        node_times[node] = captured.isoformat()
        snapshots_by_node[node] = snap
        for row in snap['roots']:
            if row.get('exp_binding') and row['status'] in ('ok', 'partial'):
                registered_bindings[node, row['root_id']] = row
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        roots = {}
        known = []
        prior_names = {r.get('root_id'): r.get('source_name') for r in mappings.state.get('rows', [])}
        for rid, node, pid, uid, path in db.execute('SELECT id,node,project,member,path FROM roots WHERE active=1'):
            if uid not in people or not _team_root(path):
                continue
            known.append({'path': path, 'member_id': uid, 'root_id': rid})
            in_projects = (pid, uid) in projects
            source_name = (projects[pid, uid] if in_projects
                           else (mappings.projects.get(pid, {}).get('name') or prior_names.get(rid) or pid))
            captured_root = registered_bindings.get((node, rid))
            binding = None
            if captured_root:
                root = Path(path)
                base = next((b for b in (LOCAL, PUBLIC) if b in root.parents), None)
                account = root.relative_to(base).parts[0] if base else None
                if (account in linux_users and captured_root.get('binding_origin') == candidate_id(node, root)
                        and captured_root.get('linux_account') == account
                        and captured_root.get('linux_uid') == linux_users[account]):
                    binding = captured_root['exp_binding']
            mapped = mappings.resolve(root_id=rid, node=node, path=path, member_id=uid,
                source_project_id=pid, source_name=source_name, basis='registered_root', exp_binding=binding)
            if in_projects or mapped['status'] == 'confirmed':
                target_pid = mapped['project_id']
                projects.setdefault((target_pid, uid), mapped['project_name'])
                roots[rid] = (node, target_pid, uid)
        begin = datetime.combine(first, datetime.min.time(), ZONE).astimezone(timezone.utc).isoformat(timespec='microseconds')
        end = datetime.combine(today + timedelta(days=1), datetime.min.time(), ZONE).astimezone(timezone.utc).isoformat(timespec='microseconds')
        revoked = set(db.execute('SELECT id,version FROM withdrawn_observations')) if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='withdrawn_observations'").fetchone() else set()
        rows = db.execute('''SELECT root,id,version,data FROM observations WHERE coalesce(present,1)=1 AND updated>=? AND updated<?
               UNION ALL SELECT o.root,r.id,r.version,r.data FROM revisions r JOIN observations o ON r.id=o.id
               WHERE coalesce(o.present,1)=1 AND r.seen>=?''', (begin, end, begin))
        for rid, ident, revision, blob in rows:
            if rid not in roots or (ident, revision) in revoked:
                continue
            node, pid, uid = roots[rid]
            record = json.loads(blob)
            day = datetime.fromisoformat(record['updated_at']).astimezone(ZONE).date()
            if not first <= day <= today:
                continue
            key = uid, day
            if revision >= evidence[key].get(ident, {}).get('revision', 0):
                evidence[key][ident] = {'project': pid, 'revision': revision, 'state': record.get('state', 'unknown'),
                                        'metrics': record.get('metrics', {}), 'node': node,
                                        'mapping_status': mappings.rows[rid]['status'], 'root_id': rid}
    owners = accounts(known)
    paths = {row['root_id']: Path(row['path']) for row in known}
    candidates, bindings = {}, []
    def bind(rid, node, path, account, member, project, basis):
        if account not in linux_users:
            return
        numeric_uid = linux_users[account]
        bindings.append({'root_id': rid, 'node': node, 'path': str(path), 'linux_account': account,
                         'linux_uid': numeric_uid, 'source_account_id': account_id(account, numeric_uid),
                         'member_id': member, 'project_id': project, 'observed_at': node_times[node],
                         'shared': PUBLIC in path.parents, 'basis': basis,
                         'mapping_status': mappings.rows[rid]['status'],
                         'mapping_revision': mappings.state['revision'], 'feishu': mappings.rows[rid]['feishu']})
    def file_counts(value):
        return {k: n for k, n in value.items() if k in TYPES.values() and type(n) is int and n >= 0}
    for node, snap in snapshots_by_node.items():
        for row in snap['roots']:
            rid = row['root_id']
            if rid not in roots or roots[rid][0] != node:
                if rid in mappings.rows and mappings.rows[rid].get('node') == node:
                    mappings.rows[rid]['observed_at'] = node_times[node]
                continue
            _, pid, uid = roots[rid]
            mappings.rows[rid]['observed_at'] = node_times[node]
            root = paths[rid]
            base = next((b for b in (LOCAL, PUBLIC) if b in root.parents), None)
            if base and row['status'] in ('ok', 'partial'):
                account = root.relative_to(base).parts[0]
                if (owners.get(account) == uid and row.get('linux_account') == account
                        and account in linux_users and row.get('linux_uid') == linux_users[account]):
                    bind(rid, node, root, account, uid, pid, 'registered_root')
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
            account = rel[0]
            numeric_uid = linux_users.get(account)
            source_id = account_id(account, numeric_uid) if numeric_uid is not None else None
            owner = owners.get(account)
            uid, ident = owner or source_id, candidate_id(node, path)
            if (not uid or account == 'rmp' or (owner and owner not in people)
                    or item.get('linux_uid', numeric_uid) != numeric_uid
                    or (not owner and ('linux_uid' not in item or item.get('source_account_id') != source_id))
                    or item['member_id'] not in {uid, source_id} or ident != item['candidate_id']
                    or item['node'] != node or item['account'] != rel[0] or not LABEL.fullmatch(item['name'])
                    or item['basis'] not in ('public_project', 'team_manifest', 'exp_binding')
                    or base == LOCAL and item['basis'] not in ('team_manifest', 'exp_binding')
                    or item['status'] not in ('ok', 'partial')):
                continue
            if not owner:
                people.setdefault(uid, {'id': uid, 'name': f'Linux 账号 {account}（尚未匹配姓名）',
                                        'basis': 'linux_account', 'linux_account': account, 'linux_uid': numeric_uid})
            raw_binding = item.get('exp_binding')
            exp_binding = None
            if isinstance(raw_binding, dict):
                b_pid, b_mid, b_rid = (raw_binding.get('project_id'), raw_binding.get('member_id'),
                                       raw_binding.get('feishu_record_id'))
                if (isinstance(b_pid, str) and DISCOVERY_ID.fullmatch(b_pid)
                        and isinstance(b_mid, str) and DISCOVERY_ID.fullmatch(b_mid)
                        and (b_rid is None or b_rid == ''
                             or (isinstance(b_rid, str) and RECORD_ID_RE.fullmatch(b_rid)))):
                    exp_binding = {'project_id': b_pid, 'member_id': b_mid, 'feishu_record_id': b_rid or None}
            if item['basis'] == 'exp_binding' and not exp_binding:
                continue
            raw_claimed = item.get('claimed_project_id')
            claimed = raw_claimed if isinstance(raw_claimed, str) else ''
            if exp_binding and not claimed and not item.get('binding_conflict') and exp_binding['member_id'] == uid:
                claimed = exp_binding['project_id']
            pid = claimed if (claimed, uid) in projects else ident
            mapped = mappings.resolve(root_id=ident, node=node, path=path, member_id=uid,
                source_project_id=pid, source_name=item['name'], basis=item['basis'],
                claimed_project_id=claimed, observed_at=node_times[node],
                exp_binding=exp_binding, binding_conflict=bool(item.get('binding_conflict')))
            pid = mapped['project_id']
            projects.setdefault((pid, uid), item['name'] + '（自动发现，待归并）')
            if mapped['status'] == 'confirmed':
                projects[pid, uid] = mapped['project_name']
            entry = candidates.setdefault(pid, {'id': pid, 'name': projects[pid, uid], 'members': [], 'contributors': [], 'activity': [],
                                                'as_of': '', 'pending_merge': pid == ident,
                                                'mapping_status': mapped['status']})
            if people[uid]['name'] not in entry['members']:
                entry['members'].append(people[uid]['name'])
            contributor = {'id': uid, 'name': people[uid]['name']}
            if source_id:
                contributor.update(linux_account=account, source_account_id=source_id)
            if contributor not in entry['contributors']:
                entry['contributors'].append(contributor)
            bind(ident, node, path, account, uid, pid, item['basis'])
            entry['as_of'] = max(entry['as_of'], node_times[node])
            coverage[uid][item['status']] += 1
            for period, counts in sorted(item['days'].items()):
                day = date.fromisoformat(period)
                if first <= day <= today:
                    clean = file_counts(counts)
                    activity[uid, day][pid].update(clean)
                    entry['activity'].append({'date': day.isoformat(), 'node': node, 'member_id': uid,
                                              **({'source_account_id': source_id} if source_id else {}),
                                              'source_id': ident, 'basis': item['basis'], 'files': clean})
    if mapping_sink is not None:
        mapping_sink.append(mappings)
    return people, projects, activity, evidence, coverage, node_times, candidates, bindings, owners


def _fields(uid, days, projects, activity, evidence, coverage):
    totals = defaultdict(Counter)
    records = {}
    for day in days:
        for pid, counts in activity.get((uid, day), {}).items():
            totals[pid].update(counts)
        for ident, item in evidence.get((uid, day), {}).items():
            if item['revision'] >= records.get(ident, {}).get('revision', 0):
                records[ident] = item
    if not totals and not records:
        return None
    done = []
    for pid, counts in sorted(totals.items()):
        tally = '、'.join(f'{k} {n} 份' for k, n in sorted(counts.items()))
        done.append(f'{projects[pid, uid]}（{pid}）记录到{tally}的文件变动（按修改时间）。')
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
    return {'done': '\n'.join(done), 'results': '\n'.join(results) or '本期尚无可引用的聚合实验结果。',
            'blockers': f"目录采集覆盖完整 {counts.get('ok', 0)} 处，部分 {counts.get('partial', 0)} 处，"
                        f"不可读 {counts.get('unreadable', 0)} 处。成员实际遇到的阻塞未说明。",
            'next': '来源中没有可核实的后续计划。'}


def draft(cfg, snapshots, member, kind, period, today):
    """Compose the selected period in memory. This function has no publication side effects."""
    from . import daily_reports
    from .core import FIELDS, date_range
    from .draft_evidence import collect
    if not daily_reports.team_sharing_enabled(cfg):
        raise PermissionError()
    if kind == 'daily':
        first = last = date.fromisoformat(daily_reports.validate_date(period))
    elif kind == 'weekly':
        first, last = map(date.fromisoformat, date_range(period))
    else:
        raise ValueError('报告类型应为 daily 或 weekly')
    if first > today:
        raise ValueError('所选时段尚未开始')
    last = min(last, today)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    uid = member['id']
    _, projects, activity, evidence, coverage, captures, _, bindings, _ = _collect(
        cfg, snapshots, first, last, freshness_date=today)
    activity_projects = set().union(*(activity.get((uid, day), {}) for day in days))
    richer, basis = collect(cfg, uid, kind, first, last, ZONE, projects, bindings, activity_projects)
    activity_fields = _fields(uid, days, projects, activity, evidence, coverage)
    source_lines = {key: [*richer[key]] for key in FIELDS}
    if activity_fields:
        source_lines['done'].extend(activity_fields['done'].splitlines())
        if any(evidence.get((uid, day)) for day in days):
            source_lines['results'].extend(activity_fields['results'].splitlines())
    basis['activity_projects'] = len(activity_projects)
    basis['observations'] = len(set().union(*(evidence.get((uid, day), {}) for day in days)))
    basis['submitted_daily'] = 0
    if kind == 'weekly':
        # Use only submitted, team-visible daily text. Former generated reports are not evidence.
        for_reports = ('done', 'results', 'blockers')
        for day in days:
            day_key = day.isoformat()
            original, bundle = daily_reports.daily_paths(cfg, member, day_key)
            if not (original.is_file() or bundle.is_dir()):
                continue
            entry = daily_reports.read_for_team(cfg, member, day_key)
            if entry and entry.get('fields') and entry.get('origin') != 'automatic':
                basis['submitted_daily'] += 1
                for key in for_reports:
                    value = entry['fields'][key].strip()
                    if value:
                        link = f'/progress/api/report-source/daily/{uid}/{day_key}'
                        source_lines[key].append(f'{day_key} 已提交日报：{value[:700]} [日报原文]({link})')

    def fit(lines):
        text = ''
        for line in dict.fromkeys(filter(None, lines)):
            if len(text) + len(line) > 3430:
                return text + '\n其余条目可从项目实验本、项目文书或已提交日报查阅。'
            text = '\n'.join(filter(None, (text, line)))
        return text

    fields = {key: fit(lines) for key, lines in source_lines.items()} if any(source_lines.values()) else None
    return {'fields': fields, 'member_id': uid, 'kind': kind, 'period': period,
            'captures': captures, 'basis': basis}


def refresh(cfg, snapshots, today):
    """Refresh project evidence and account attribution without drafting member reports."""
    from . import daily_reports
    from .core import child, locked, read_text, write_json
    if not daily_reports.team_sharing_enabled(cfg):
        raise ValueError('此部署尚未启用团队项目共享')
    first = today - timedelta(days=today.weekday() + 7)
    if cfg.get('framework_sync', {}).get('enabled'):
        from .framework_sync import sync
        sync(cfg)
    with locked(cfg, 'automatic-member-reports'):
        mapping_sink = []
        people, projects, activity, evidence, coverage, node_times, candidates, bindings, owners = _collect(
            cfg, snapshots, first, today, mapping_sink=mapping_sink)
        from .project_mapping import reconcile
        mapping = reconcile(cfg, mapping_sink[0], node_times)
        for row in bindings:
            row['mapping_revision'] = mapping['revision']
        state = child(cfg['roots']['state'], 'automatic-reports')
        profile_path = child(state, 'account-profiles.json')
        prior = json.loads(read_text(profile_path, 1_000_000))['profiles'] if profile_path.is_file() else {}
        for profile in prior.values():
            profile['active'] = False
        for uid, person in people.items():
            if person.get('basis') == 'linux_account':
                prior[uid] = {**person, 'active': True, 'linked_member_id': None}
        for row in bindings:
            profile = prior.get(row['source_account_id'])
            if profile and owners.get(row['linux_account']) == row['member_id']:
                profile.update(active=True, linked_member_id=row['member_id'])
        from .project_context import record_journals
        record_journals(cfg, candidates)
        scopes = {uid: [] for uid in coverage}
        for pid, uid in projects:
            if uid in scopes:
                scopes[uid].append(pid)
        write_json(child(state, 'report-scope.json'), scopes)
        write_json(profile_path, {'schema_version': 1, 'profiles': prior})
        write_json(child(state, 'bindings.json'), {'schema_version': 1, 'captures': node_times, 'bindings': bindings})
        write_json(child(state, 'project-index.json'),
                   {'schema_version': 1, 'projects': candidates, 'captures': node_times})
        unmatched = sum(p.get('basis') == 'linux_account' for p in people.values())
        result = {'first': first.isoformat(), 'last': today.isoformat(), 'members': len(people)-unmatched,
                  'unmatched_accounts': unmatched, 'named_members_with_roots': len(coverage)-unmatched,
                  'bindings': len(bindings),
                  'discovered_projects': len(candidates), 'pending_merge': sum(v['pending_merge'] for v in candidates.values()),
                  'members_with_roots': len(coverage), 'captures': node_times}
        result['mapping'] = {'revision': mapping['revision'],
                             'counts': dict(Counter(row['status'] for row in mapping['rows']))}
        write_json(child(cfg['roots']['state'], 'automatic-reports', 'last-run.json'), result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    sc = commands.add_parser('scan')
    for name in ('registry', 'node', 'out'):
        sc.add_argument('--' + name, required=True)
    pb = commands.add_parser('refresh', aliases=['publish'], help='刷新项目索引和实验本')
    pb.add_argument('--config', required=True)
    pb.add_argument('--snapshots', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'scan':
        result = scan(registry(args.registry), args.node, args.out, datetime.now(ZONE).date())
    else:
        from .core import load_config, now
        cfg = load_config(args.config)
        result = refresh(cfg, {n: args.snapshots / f'activity-{n}.json' for n in ('101', '47')}, now(cfg).date())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
