"""Reviewed, revisioned links from scanned roots to the human Feishu project register.

Root paths and decisions stay in private state. Public views are explicit projections;
name similarity can suggest a target but can never establish an attribution.
"""
from collections import Counter
from copy import deepcopy
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from .core import child, locked, now, read_text, write_json
from .members import name_key
from . import team_framework


class MappingConflict(ValueError):
    pass


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def _path(cfg):
    return child(cfg['roots']['state'], 'automatic-reports', 'project-mapping.json')


def read(cfg):
    path = _path(cfg)
    if not path.exists():
        return {'schema_version': 1, 'revision': None, 'rows': [], 'decisions': {}, 'aliases': {},
                'captures': {}, 'framework': {'state': 'unavailable', 'revision': None}}
    doc = json.loads(read_text(path, 8_000_000))
    if doc.get('schema_version') != 1 or not isinstance(doc.get('decisions'), dict):
        raise ValueError('项目对应关系状态无效，已保留原文件')
    return doc


def _framework(view):
    return {key: view.get(key) for key in ('state', 'revision', 'observed_at', 'source_url')} | {
        'table_id': team_framework.TABLE_ID}


def _inventory_links(cfg):
    """Read only explicit human-filled merge IDs; do not infer from generated summaries."""
    from .team_inventory import FILENAME, read_workbook, BadZipFile, InvalidFileException
    path = child(cfg['roots']['state'], 'team-inventory', FILENAME)
    if not path.is_file():
        return []
    try:
        stat = path.stat()
        return read_workbook(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size))[2]
    except (OSError, ValueError, KeyError, BadZipFile, InvalidFileException):
        # A broken optional workbook cannot undo a previously reviewed decision.
        return []


def _source_registry(cfg):
    """Reuse explicit existing source registrations, never generate name-based links."""
    state = cfg['roots']['state']
    def document(*parts, default):
        path = child(state, *parts)
        try:
            return json.loads(read_text(path, 100_000_000)) if path.is_file() else default
        except (OSError, ValueError):
            return default
    directories = []
    confirmed = document('project-storage-confirmed.json', default=[])
    for row in confirmed if isinstance(confirmed, list) else []:
        if row.get('node') in ('47', '101') and str(row.get('path', '')).startswith('/'):
            directories.append({**row, 'registry': 'confirmed_storage'})
    materials = document('team-inventory', 'material-links.json', default={})
    if materials.get('version') == 1:
        for row in materials.get('links', []):
            if row.get('host') in ('47', '101') and str(row.get('path', '')).startswith('/'):
                directories.append({'node': row['host'], 'path': str(PurePosixPath(row['path']).parent),
                                    'project_id': row['project_id'], 'registry': 'reviewed_material'})
    storage = document('project-storage.json', default={})
    if storage.get('schema_version') == 1:
        for pid, rows in storage.get('projects', {}).items():
            for row in rows:
                if row.get('node') in ('47', '101') and str(row.get('path', '')).startswith('/'):
                    directories.append({'node': row['node'], 'path': row['path'], 'project_id': pid,
                                        'registry': 'published_storage', 'revision': storage.get('revision')})
    output = Path(cfg.get('results_agent', {}).get('output') or child(state, 'research-results'))
    catalogue = {}
    try:
        pointer = child(output, 'current')
        revision = read_text(pointer, 80).strip() if pointer.is_file() else ''
        if re.fullmatch(r'[a-f0-9]{64}', revision):
            value = json.loads(read_text(child(output, revision, 'catalogue.json'), 100_000_000))
            if value.get('schema_version') == 1 and value.get('revision') == revision:
                catalogue = value
    except (OSError, ValueError):
        pass
    return directories, catalogue


class Resolver:
    def __init__(self, cfg, people, memberships, *, state=None):
        self.cfg, self.people, self.memberships = cfg, people, memberships
        self.state = read(cfg) if state is None else state
        self.decision_revision = _hash(self.state['decisions'])
        self.framework = team_framework.read(cfg)
        self.projects = {p['id']: p for level in self.framework.get('levels', []) for p in level['projects']}
        self.inventory = _inventory_links(cfg)
        self.source_registry, self.published = _source_registry(cfg)
        self.rows = {}

    def allowed(self, pid, member):
        person = self.people.get(member)
        return bool(person and pid in self.projects and (
            (pid, member) in self.memberships or name_key(person['name']) in {
                name_key(name) for name in self.projects[pid].get('members', [])}))

    def resolve(self, *, root_id, node, path, member_id, source_project_id, source_name,
                basis, claimed_project_id=None, observed_at=None):
        source = dict(root_id=root_id, node=node, path=str(path), member_id=member_id,
                      source_project_id=source_project_id, source_name=source_name,
                      basis=basis, claimed_project_id=claimed_project_id)
        # A root ID reused for a different owner/path must be reviewed again.
        fingerprint = _hash({k: source[k] for k in ('root_id', 'node', 'path', 'member_id', 'source_project_id',
                                                  'basis', 'claimed_project_id')})
        decision = self.state['decisions'].get(root_id)
        previous = next((r for r in self.state.get('rows', []) if r['root_id'] == root_id), {})
        target, status, reason = source_project_id, 'pending', '尚未确认对应的飞书项目'
        chosen = decision.get('project_id') if decision else None
        asserted = claimed_project_id or (source_project_id if basis == 'registered_root' else None)
        registered_links = set()
        inventory_identity = False
        for entry in self.inventory:
            if entry.get('id') != source_project_id:
                continue
            person_name = self.people.get(member_id, {}).get('name')
            try:
                names = {name_key(n) for n in re.split(r'[、，,;；/\n]', entry.get('owner', '')) if n.strip()}
            except ValueError:
                continue
            if not person_name or name_key(person_name) not in names:
                continue
            locations = [line.split(maxsplit=1) for line in entry.get('directory', '').splitlines()]
            if entry.get('directory') and not any(len(loc) == 2 and loc[0].rstrip(':：') == node
                                                  and loc[1].strip() == str(path) for loc in locations):
                continue
            inventory_identity = bool(entry.get('directory'))
            if entry.get('project_id'):
                registered_links.add(entry['project_id'].strip())
        registered_sources = []
        for entry in self.source_registry:
            if entry['node'] == node and entry['path'] == str(path) and entry.get('project_id'):
                registered_links.add(entry['project_id'])
                registered_sources.append({key: entry[key] for key in ('registry', 'revision') if key in entry})
        published_conflict = False
        if inventory_identity:
            published_projects = {p['id']: p for p in self.published.get('projects', [])}
            sources = {s['id']: s for s in self.published.get('sources', [])}
            for record in self.published.get('records', []):
                pid = record.get('project_id')
                if (record.get('id') != source_project_id or not pid
                        or record.get('owner') != self.people.get(member_id, {}).get('name')
                        or source_project_id not in published_projects.get(pid, {}).get('record_ids', [])):
                    continue
                if record.get('secondary_project_ids'):
                    published_conflict = True
                    continue
                locations = [sources.get(sid, {}) for sid in record.get('source_ids', [])]
                if any(loc.get('host') == node and loc.get('sha256') and
                       (PurePosixPath(str(path)) in PurePosixPath(loc.get('path', '')).parents
                        or loc.get('path') == str(path)) for loc in locations):
                    registered_links.add(pid)
                    registered_sources.append({'registry': 'published_registry',
                                               'revision': self.published.get('revision')})
        if not claimed_project_id and len(registered_links) == 1:
            asserted = next(iter(registered_links))
        if self.framework.get('state') != 'ready':
            status, reason = 'unavailable', '飞书项目清单暂不可用，保留已有对应记录'
        elif chosen:
            if decision.get('source_fingerprint') != fingerprint:
                status, reason = 'conflict', '目录或成员归属发生变化，需要重新确认'
            elif chosen not in self.projects:
                status, reason = 'unavailable', '已确认项目不在当前飞书清单中，保留历史对应'
            elif not self.allowed(chosen, member_id):
                status, reason = 'conflict', '当前成员与已确认项目的成员清单不一致'
            elif (decision.get('record_id') and decision['record_id'] != self.projects[chosen]['record_id']):
                status, reason = 'conflict', '同一项目编号对应的飞书条目已变化'
            else:
                target, status, reason = chosen, 'confirmed', '管理员已确认'
        elif len(registered_links) > 1 or published_conflict or (claimed_project_id and registered_links - {claimed_project_id}):
            status, reason = 'conflict', '已登记来源涉及多个项目，需要确认目录归属'
        elif asserted in self.projects:
            previous_record = previous.get('feishu', {}).get('record_id')
            if (previous.get('project_id') == asserted and previous_record
                    and previous_record != self.projects[asserted]['record_id']):
                status, reason = 'conflict', '同一项目编号对应的飞书条目已变化'
            elif self.allowed(asserted, member_id):
                target, status, reason = asserted, 'confirmed', ('已发布成果归属、来源与成员一致' if registered_sources
                    else '人工盘点表归并 ID、来源与成员一致' if registered_links else '已登记项目与成员一致')
            else:
                status, reason = 'conflict', '声明的项目与成员清单不一致'
        elif claimed_project_id:
            status, reason = 'conflict', '声明的项目编号不在当前飞书清单中'
        elif previous.get('feishu', {}).get('record_id'):
            status, reason = 'unavailable', '原项目不在当前飞书清单中，保留历史对应'
        suggestions = []
        if status != 'confirmed':
            query = name_key(source_name)
            for pid, project in self.projects.items():
                title = name_key(project['name'])
                score = SequenceMatcher(None, query, title).ratio()
                if self.allowed(pid, member_id) and query and (score >= .45 or query in title or title in query):
                    suggestions.append({'project_id': pid, 'name': project['name'], 'score': round(score, 3)})
        row = {**source, 'source_fingerprint': fingerprint, 'project_id': target,
               'project_name': self.projects[target]['name'] if target in self.projects else source_name,
               'member_name': self.people.get(member_id, {}).get('name', member_id),
               'status': status, 'reason': reason, 'observed_at': observed_at,
               'manual': bool(chosen), 'reviewed_inventory': len(registered_links) == 1 and not registered_sources,
               'registered_sources': registered_sources,
               'decision_project_id': chosen,
               'suggestions': sorted(suggestions, key=lambda x: (-x['score'], x['project_id']))[:3],
               'feishu': {**_framework(self.framework), 'record_id': self.projects[target]['record_id']
                          if status == 'confirmed' else ((decision or {}).get('record_id')
                                                        or previous.get('feishu', {}).get('record_id'))}}
        self.rows[root_id] = row
        return row


def _save(cfg, doc):
    semantic = {key: doc.get(key) for key in ('rows', 'decisions', 'framework', 'aliases')}
    semantic = deepcopy(semantic)
    for row in semantic['rows']:
        row.pop('observed_at', None)
        row.get('feishu', {}).pop('observed_at', None)
    semantic['framework'].pop('observed_at', None)
    doc['revision'] = _hash(semantic)
    doc['updated_at'] = now(cfg).isoformat()
    history = child(cfg['roots']['state'], 'automatic-reports', 'project-mapping-history', doc['revision'] + '.json')
    if not history.exists():
        write_json(history, doc)
    write_json(_path(cfg), doc)
    return doc


def _aliases(rows, projects):
    grouped = {}
    for row in rows:
        grouped.setdefault(row['source_project_id'], []).append(row)
    result = {}
    for source, peers in grouped.items():
        targets = {r['project_id'] for r in peers}
        if (source not in projects and len(targets) == 1 and source not in targets
                and all(r['status'] == 'confirmed' and (r['manual'] or r.get('reviewed_inventory')
                                                       or r.get('registered_sources')) for r in peers)):
            result[source] = next(iter(targets))
    return result


def reconcile(cfg, resolver, captures):
    """Save only after all scan inputs were validated; never discard absent roots/decisions."""
    with locked(cfg, 'project-mapping'):
        prior = read(cfg)
        if _hash(prior['decisions']) != resolver.decision_revision:
            raise MappingConflict('对应关系刚被修改，请重新刷新扫描结果')
        if team_framework.read(cfg).get('revision') != resolver.framework.get('revision'):
            raise MappingConflict('飞书项目清单刚被更新，请重新刷新扫描结果')
        rows = {r['root_id']: deepcopy(r) for r in prior.get('rows', [])}
        for row in rows.values():
            if row['root_id'] not in resolver.rows:
                row.update(status='unavailable', reason='本次扫描未覆盖此目录，保留历史对应')
        rows.update(resolver.rows)
        # Only explicit reviewed candidate merges create stable old-link aliases.
        aliases = _aliases(rows.values(), resolver.projects)
        return _save(cfg, {**prior, 'rows': sorted(rows.values(), key=lambda r: r['root_id']),
                           'framework': _framework(resolver.framework), 'captures': captures, 'aliases': aliases})


def public_view(cfg):
    doc = read(cfg)
    view = team_framework.read(cfg)
    stale = view.get('state') != 'ready' or view.get('revision') != doc.get('framework', {}).get('revision')
    keys = ('root_id', 'node', 'member_id', 'member_name', 'source_project_id', 'project_id', 'project_name',
            'status', 'reason', 'basis', 'manual', 'observed_at', 'suggestions', 'feishu', 'registered_sources')
    rows = [{k: deepcopy(row.get(k)) for k in keys} for row in doc['rows']]
    if stale:
        for row in rows:
            row.update(status='unavailable', reason='飞书对应关系待重新核对')
    return {'schema_version': 1, 'revision': doc['revision'], 'updated_at': doc.get('updated_at'),
            'framework': _framework(view), 'stale': stale, 'rows': rows,
            'counts': dict(Counter(row['status'] for row in rows)), 'aliases': {} if stale else doc.get('aliases', {}),
            'projects': [{'id': p['id'], 'name': p['name'], 'record_id': p['record_id'], 'members': p['members']}
                         for level in view.get('levels', []) for p in level['projects']]}


def decide(cfg, root_id, project_id, *, expected_revision, reviewer, note=''):
    """Record an authenticated administrator decision; caller supplies reviewer identity."""
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 200:
        raise ValueError('缺少对应关系复核人')
    if not isinstance(note, str) or len(note) > 1000:
        raise ValueError('对应关系说明过长')
    from .period_reports import _allowed
    with locked(cfg, 'project-mapping'):
        doc = read(cfg)
        if not expected_revision or expected_revision != doc['revision']:
            raise MappingConflict('对应关系版本已变化，请刷新后重试')
        source = next((r for r in doc['rows'] if r['root_id'] == root_id), None)
        if source is None:
            raise ValueError('扫描目录不存在')
        people, memberships = _allowed(cfg)
        resolver = Resolver(cfg, people, memberships, state=doc)
        if resolver.framework.get('state') != 'ready':
            raise MappingConflict('飞书项目清单不可用，暂不能修改对应关系')
        if project_id is not None and not resolver.allowed(project_id, source['member_id']):
            raise ValueError('目标项目不存在，或当前成员不在该项目成员清单中')
        decision = {'project_id': project_id, 'source_fingerprint': source['source_fingerprint'],
                    'reviewer': reviewer, 'note': note, 'decided_at': now(cfg).isoformat(),
                    'record_id': resolver.projects[project_id]['record_id'] if project_id else None,
                    'framework_revision': resolver.framework['revision']}
        resolver.state = deepcopy(doc)
        resolver.state['decisions'][root_id] = decision
        for row in doc['rows']:
            resolver.resolve(**{key: row.get(key) for key in (
                'root_id', 'node', 'path', 'member_id', 'source_project_id', 'source_name',
                'basis', 'claimed_project_id', 'observed_at')})
        aliases = _aliases(resolver.rows.values(), resolver.projects)
        _save(cfg, {**doc, 'rows': sorted(resolver.rows.values(), key=lambda r: r['root_id']),
                    'decisions': resolver.state['decisions'], 'framework': _framework(resolver.framework), 'aliases': aliases})
    return public_view(cfg)


def canonical_project(cfg, project_id):
    """Old candidate URLs resolve only while their reviewed mapping remains current."""
    doc = read(cfg)
    framework = team_framework.read(cfg)
    if framework.get('state') == 'ready' and framework.get('revision') == doc.get('framework', {}).get('revision'):
        return doc.get('aliases', {}).get(project_id, project_id)
    return project_id


def root_projects(cfg, db, *, include_inactive=False):
    """Effective IDs for current DB roots, without mutating original capture records.

    Validate identity/path against the live root registry on every read. A cached map
    is never sufficient to revive a withdrawn root or transfer another member's data.
    """
    doc = read(cfg)
    framework = team_framework.read(cfg)
    current = framework.get('state') == 'ready' and framework.get('revision') == doc.get('framework', {}).get('revision')
    confirmed = {r['root_id']: r for r in doc.get('rows', []) if r['status'] == 'confirmed'} if current else {}
    result = {}
    for rid, node, project, member, path, active in db.execute('SELECT id,node,project,member,path,active FROM roots'):
        if not active and not include_inactive:
            continue
        row = confirmed.get(rid)
        if row and (row['node'], row['source_project_id'], row['member_id'], row['path']) == (node, project, member, path):
            project = row['project_id']
        result[rid] = (project, member)
    return result
