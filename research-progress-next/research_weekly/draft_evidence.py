"""Collect dated work notes and published runs for member-initiated report drafts."""
from collections import Counter, deque
from hashlib import sha256
import json
from contextlib import closing
from datetime import date, datetime, time, timedelta
from itertools import islice
import math
import os
from pathlib import Path
import re
from time import monotonic
from urllib.parse import quote

from . import run_archive
from .project_discovery import PUBLIC
from .project_research_sources import SECRET
from .results_scan import protected_name
from .team_access import open_team_file, open_team_root

MAX_ROOTS = 8
MAX_FILES = 16
MAX_LISTED = 192
MAX_BYTES = 32 * 1024
MAX_SECONDS = 2.0
NOTE_DIRS = {'docs', 'notes', 'reports', 'experiments', 'lab-notebook', 'notebook',
             'notebooks', '实验记录本', '笔记', '实验记录', '周报', '日报'}
NOTE = re.compile(r'^(?:readme|progress|worklog|changelog|research[-_ ]?log|experiment|evaluation|report|daily|weekly|'
                  r'进展|工作记录|实验|评估|日报|周报)(?:$|[-_. 0-9])', re.I)
DAY = re.compile(r'(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)')
HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*$')
SECTIONS = {
    'done': {'完成', '已完成', '本周完成', '今日完成', '本日完成', '进展', '研究进展', '工作进展',
             'completed', 'accomplishments', 'progress'},
    'results': {'结果', '结果与证据', '实验结果', '验证结果', '实测结果', '关键结果', 'results', 'observations'},
    'blockers': {'问题', '阻塞', '问题与阻塞', '遗留问题', '限制', 'blockers', 'limitations'},
    'next': {'下周计划', '明日计划', '次日计划', '下一步', '下一步计划', 'next week', 'next day', 'next steps'},
}
NEXT_WEEK = {'下周计划', 'next week'}
PROPOSED = re.compile(r'^(?:计划|预计|拟于|拟采用|拟开展|准备|待完成|尚未|目标是|proposed|planned|will\b)', re.I)
UNSAFE = re.compile(r'[\x00-\x1f\x7f<>]|\ufffd|https?://|/(?:data|home|mnt|tmp)/|'
                    r'ignore .{0,30}instructions|忽略.{0,20}(?:指令|规则)|'
                    r'(?:姓名|电话|身份证|住址|病历号|participant_id|patient_id)\s*[:：=]|'
                    r'(?<!\d)1[3-9]\d{9}(?!\d)', re.I)
FILENAME = re.compile(r'[\w. ()+（） -]{1,110}\Z')
METRIC = re.compile(r'[\w./% ()+-]{1,90}\Z')
TELEMETRY = {'system', 'cpu', 'gpu', 'disk', 'memory', 'mem', 'ram', 'vram', 'rss',
             'network', 'swap', 'temperature', 'power', 'utilization'}


def research_metric(name):
    """Resource telemetry remains in monitoring, outside research report results."""
    return (isinstance(name, str) and bool(METRIC.fullmatch(name))
            and not TELEMETRY.intersection(re.split(r'[^a-z0-9]+', name.casefold())))


def _date(text):
    match = DAY.search(text)
    try:
        return date.fromisoformat(match[1]) if match else None
    except ValueError:
        return None


def _note_rows(text, name, first, last, kind):
    """Only use dated headings/file names and explicitly labelled report prose."""
    dated_file = _date(Path(name).stem)
    context = []
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        clean = line.strip()
        if clean.startswith((chr(96) * 3, '~~~')):
            marker = clean[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            continue
        if fence:
            continue
        heading = HEADING.fullmatch(clean)
        if heading:
            depth, title = len(heading[1]), heading[2]
            context = [item for item in context if item[0] < depth]
            day = _date(title)
            label = DAY.sub('', title).strip(' -｜|·:：').casefold()
            field = next((key for key, labels in SECTIONS.items() if label in labels), None)
            if field == 'next' and (label in NEXT_WEEK) != (kind == 'weekly'):
                field = None
            context.append((depth, day, field, label in SECTIONS['next']))
            continue
        day = next((item[1] for item in reversed(context) if item[1]), dated_file)
        if day is None or not first <= day <= last:
            continue
        # An unrecognized child heading inherits its parent's section. A disallowed
        # plan heading still stops inheritance from the enclosing section.
        field = next((item[2] for item in reversed(context) if item[2] or item[3]), None)
        clean = re.sub(r'^(?:[-*+]|\d+[.)、])\s+', '', clean)
        clean = clean.replace('**', '').replace(chr(96), '').strip()
        if (field and 12 <= len(clean) <= 360 and not clean.startswith(('|', '>', '!', '['))
                and not (field in {'done', 'results'} and PROPOSED.search(clean))
                and not SECRET.search(clean) and not UNSAFE.search(clean)
                and not re.search(r'\[[^\]]+\]\(', clean)):
            yield day, field, number, clean


def _documents(root, first, last, deadline):
    """List only the project and its bounded documentation subtrees."""
    queue = deque([(Path(root), 0)])
    while queue and monotonic() < deadline:
        path, depth = queue.popleft()
        try:
            fd = open_team_root(path)
        except OSError:
            continue
        try:
            with os.scandir(fd) as stream:
                entries = sorted(islice(stream, MAX_LISTED), key=lambda item: item.name.casefold())
            entries.sort(key=lambda entry: not bool(_date(entry.name)))
            for entry in entries:
                if monotonic() >= deadline:
                    break
                name = entry.name
                if (not FILENAME.fullmatch(name) or protected_name(name)
                        or name.casefold() in {'agents.md', 'agents.override.md'}):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if depth < 2 and name.casefold() in NOTE_DIRS:
                        queue.append((path / name, depth + 1))
                    continue
                day = _date(name)
                if day is not None and not first <= day <= last:
                    continue
                if (Path(name).suffix.casefold() not in {'.md', '.txt', '.rst'} or
                        not (day or NOTE.match(name))):
                    continue
                try:
                    with os.fdopen(open_team_file(fd, name), 'rb') as source:
                        before = os.fstat(source.fileno())
                        if before.st_size > MAX_BYTES:
                            continue
                        raw = source.read(MAX_BYTES + 1)
                        after = os.fstat(source.fileno())
                    if len(raw) > MAX_BYTES or before.st_ctime_ns != after.st_ctime_ns:
                        continue
                    yield (path / name).relative_to(root).as_posix(), raw.decode('utf-8-sig')
                except (OSError, UnicodeError):
                    continue
        except OSError:
            continue
        finally:
            os.close(fd)


def collect(cfg, uid, kind, first, last, zone, projects, bindings, activity_projects, *, structured=False):
    """Return evidence-backed lines grouped by report field and an input coverage summary."""
    from .core import FIELDS

    lines = {key: [] for key in FIELDS}
    records = []
    deadline = monotonic() + MAX_SECONDS
    node = str(cfg.get('project_cards', {}).get('reader_node', '101'))
    roots = sorted({(b['project_id'], b['node'], b['path']) for b in bindings if b['member_id'] == uid
                    and (b['project_id'], uid) in projects},
                   key=lambda row: (row[0] not in activity_projects, row))
    notes, files, scanned, remote = {}, 0, 0, 0
    for pid, host, root in roots:
        if host != node and PUBLIC not in Path(root).parents:
            remote += 1
            continue
        if scanned == MAX_ROOTS or monotonic() >= deadline:
            break
        scanned += 1
        with closing(_documents(root, first, last, deadline)) as documents:
            for path, body in islice(documents, MAX_FILES):
                files += 1
                for day, field, number, text in _note_rows(body, path, first, last, kind):
                    notes.setdefault((pid, day, field, text), (host, path, number))
    per_field = Counter()
    for (pid, day, field, text), (host, path, number) in sorted(notes.items(), key=lambda item: item[0][1],
                                                              reverse=True):
        if per_field[field] >= 12:
            continue
        link = f'/progress/#project?id={quote(pid, safe="")}&tab=sources'
        lines[field].append(f'{day} · {projects[pid, uid]}：{text} [节点 {host} · {path}:L{number}]({link})')
        if len(records) < 12:
            identity = sha256(json.dumps([pid, uid, host, path, number, str(day), text], ensure_ascii=False).encode()).hexdigest()[:24]
            records.append({'id': 'dated-note:' + identity, 'project_id': pid, 'member_id': uid,
                            'date': day.isoformat(), 'type': 'dated_note', 'allowed_fields': [field],
                            'text': f'{day} · {projects[pid, uid]}：{text}',
                            'href': '/#progress/project?id=' + quote(pid, safe='') + '&tab=sources',
                            'label': f'{day} · 研究文书',
                            'provenance': {'node': host, 'document': path, 'line': number}})
        per_field[field] += 1

    start_ms = int(datetime.combine(first, time.min, zone).timestamp() * 1000)
    end_ms = int(datetime.combine(last + timedelta(days=1), time.min, zone).timestamp() * 1000)
    runs = []
    run_count, unavailable = 0, 0
    for pid in sorted(p for p, member_id in projects if member_id == uid):
        page = run_archive.page(cfg, pid, 0, 12, member=uid, since=start_ms, before=end_ms)
        unavailable += page['mlflow_archive_status'] != 'ok'
        run_count += page['total']
        runs.extend((pid, row) for row in page['mlflow_runs'])
    runs.sort(key=lambda item: item[1]['end_time'] or item[1]['start_time'], reverse=True)
    for pid, row in runs[:12]:
        stamp = row['end_time'] or row['start_time']
        day = datetime.fromtimestamp(stamp / 1000, zone).date()
        state = {'FINISHED': '完成', 'FAILED': '失败', 'KILLED': '终止'}[row['status']]
        metrics = [(metric, value) for metric, value in row['metrics'].items()
                   if research_metric(metric) and type(value) in (int, float) and math.isfinite(value)][:5]
        scope = ' · 折外评估' if metrics and all('oof' in name.casefold() for name, _ in metrics) else ''
        values = '；' + '、'.join(f'{name}={value}' for name, value in metrics) if metrics else ''
        conditions = {key: row[key] for key in ('dataset', 'split', 'conditions') if row.get(key)}
        condition_text = '; '.join(f'{key}={json.dumps(value, ensure_ascii=False, sort_keys=True)}' for key, value in conditions.items())[:500]
        if scope and not condition_text:
            condition_text = '折外评估'
        plain = f'{day} · {projects[pid, uid]} · MLflow {state}{scope}{values}。'
        if condition_text:
            plain += '评价条件：' + condition_text + '。'
        records.append({'id': f'archived-run:{pid}:{uid}:{row["run_id"]}', 'project_id': pid, 'member_id': uid,
                        'date': day.isoformat(), 'type': 'archived_run', 'allowed_fields': ['done', 'results'],
                        'text': plain, 'metrics': dict(metrics), 'conditions': condition_text,
                        'href': row['notebook_url'], 'label': f'{day} · MLflow 运行',
                        'run_id': row['run_id']})
        lines['results'].append(f"{day} · {projects[pid, uid]} · MLflow {state}{scope}{values}。"
                                f"[Run {row['run_id']} · 实验本]({row['notebook_url']})")
    if run_count:
        lines['done'].append(f'本期对应 {run_count} 条已归档的团队 MLflow 运行，详见结果与证据。')
    return (records if structured else lines), {'notes': sum(per_field.values()), 'documents_checked': files, 'local_roots_checked': scanned,
                   'remote_roots': remote, 'published_runs': run_count, 'archive_unavailable': unavailable,
                   'scan_limited': scanned + remote < len(roots) or monotonic() >= deadline}


def sources(cfg, uid, kind, first, last, zone, projects, bindings, activity_projects):
    """Structured evidence for Agent input; no synthesized Markdown citation strings."""
    return collect(cfg, uid, kind, first, last, zone, projects, bindings, activity_projects, structured=True)
