"""Reviewed, revisioned links from scanned roots to the human Feishu project register.

Root paths and decisions stay in private state. Public views are explicit projections;
name similarity can suggest a target but can never establish an attribution.
"""
from collections import Counter
from contextlib import closing
from copy import deepcopy
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3

from .core import child, locked, now, read_text, write_json
from .members import name_key, names_match, resolve_member_id, split_member_names
from .project_discovery import ID as _DISCOVERY_ID, RECORD_ID_RE as _RECORD_ID_RE, read_exp_binding
from . import team_framework

SCAN_MISSING_REASON = '本次扫描未覆盖此目录，保留历史对应'
_GENERIC_TOKENS = frozenset({
    'exp', 'exps', 'experiment', 'experiments', 'test', 'tests', 'dev', 'demo', 'tmp',
    'temp', 'proj', 'project', 'projects', 'repo', 'repos', 'work', 'workspace', 'src',
    'code', 'model', 'models', 'train', 'training', 'eval', 'infer', 'inference', 'run',
    'runs', 'auto', 'cand', 'candidate', 'root', 'data', 'v1', 'v2', 'v3', 'trial', 'probe',
})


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
        'table_id': view.get('table_id') or team_framework.TABLE_ID}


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


def _live_context(cfg):
    from .period_reports import _allowed
    # A read-only health check can encounter new Feishu names before import.
    people, memberships = _allowed(cfg, persist_aliases=False)
    profile_path = child(cfg['roots']['state'], 'automatic-reports', 'account-profiles.json')
    if profile_path.is_file():
        try:
            profiles = json.loads(read_text(profile_path, 1_000_000)).get('profiles', {})
            for uid, prof in profiles.items():
                if uid not in people and isinstance(prof, dict) and prof.get('name'):
                    people[uid] = prof
        except (OSError, ValueError):
            pass
    return people, memberships


def _is_member_allowed(pid, member_id, people, memberships, projects):
    if not isinstance(pid, str) or not isinstance(member_id, str):
        return False
    person = people.get(member_id)
    if not person or pid not in projects:
        return False
    if (pid, member_id) in memberships:
        return True
    # Match the notebook roster's uniqueness rules. Shared aliases alone do
    # not distinguish different people with the same Chinese name.
    roster = {uid: m['name'] for uid, m in people.items()}
    return any(resolve_member_id(raw, roster) == member_id
               for raw in split_member_names(projects[pid].get('members', [])))


def _safe_norm(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    try:
        return name_key(value)
    except ValueError:
        return ' '.join(value.split()).casefold()


def _compact_alnum(value):
    return re.sub(r'[^a-z0-9]+', '', value.lower()) if isinstance(value, str) else ''


def _alnum_chunks(value):
    return re.findall(r'[a-z0-9]+', value.lower()) if isinstance(value, str) else []


def _text_units(value):
    """Extract ASCII alphanumeric tokens and CJK bigrams for bilingual candidate scoring."""
    if not isinstance(value, str) or not value.strip():
        return set()
    lower = value.lower()
    units = {tok for tok in re.findall(r'[a-z0-9]{2,}', lower) if tok not in _GENERIC_TOKENS}
    for run in re.findall(r'[\u4e00-\u9fff]+', lower):
        if len(run) == 1:
            continue
        if len(run) == 2:
            units.add(run)
        else:
            for idx in range(len(run) - 1):
                units.add(run[idx:idx + 2])
    return units


def _bounded_compact_match(needle, haystack):
    """Match compact alphanumeric IDs without crossing numeric boundaries (e.g. S20 != S200)."""
    start = 0
    length = len(needle)
    while True:
        idx = haystack.find(needle, start)
        if idx == -1:
            return False
        before_ok = idx == 0 or not (needle[0].isdigit() and haystack[idx - 1].isdigit())
        after_ok = (idx + length == len(haystack)
                    or not (needle[-1].isdigit() and haystack[idx + length].isdigit()))
        if before_ok and after_ok:
            return True
        start = idx + 1


def _has_contiguous_chunks(needle_chunks, haystack_chunks):
    span = len(needle_chunks)
    if not span or span > len(haystack_chunks):
        return False
    for idx in range(len(haystack_chunks) - span + 1):
        if haystack_chunks[idx:idx + span] == needle_chunks:
            return True
    return False


def _id_match_score(pid, clues):
    pid_compact = _compact_alnum(pid)
    if len(pid_compact) < 2:
        return 0.0
    pid_chunks = _alnum_chunks(pid)
    pid_nums = re.findall(r'\d+', pid)
    best = 0.0
    for clue in clues:
        clue_compact = _compact_alnum(clue)
        if not clue_compact:
            continue
        if clue_compact == pid_compact:
            best = max(best, 0.98)
            continue
        clue_chunks = _alnum_chunks(clue)
        clue_chunk_set = set(clue_chunks)
        clue_nums = set(re.findall(r'\d+', clue))
        coverage = min(1.0, len(pid_compact) / max(len(clue_compact), 1))
        if pid_chunks and all(chunk in clue_chunk_set for chunk in pid_chunks):
            contiguous = _has_contiguous_chunks(pid_chunks, clue_chunks)
            if len(pid_chunks) >= 2:
                score = (0.94 + 0.03 * coverage) if contiguous else (0.90 + 0.04 * coverage)
            elif len(pid_compact) >= 4:
                score = 0.88 + 0.05 * coverage
            else:
                score = 0.78 + 0.08 * coverage
            best = max(best, score)
            continue
        if len(pid_compact) >= 4 and _bounded_compact_match(pid_compact, clue_compact):
            best = max(best, 0.89 + 0.05 * coverage)
            continue
        if pid_nums and clue_nums and not any(num in clue_nums for num in pid_nums):
            continue
        distinctive_pid = [c for c in pid_chunks if len(c) >= 3 and c not in _GENERIC_TOKENS]
        if distinctive_pid:
            matched = [c for c in distinctive_pid
                       if c in clue_chunk_set or (len(c) >= 4 and _bounded_compact_match(c, clue_compact))]
            if matched:
                chunk_cov = sum(len(c) for c in matched) / max(sum(len(c) for c in pid_chunks), 1)
                if chunk_cov >= 0.45:
                    best = max(best, min(0.85, 0.54 + 0.30 * chunk_cov))
        if len(pid_compact) >= 4 and len(clue_compact) >= 4:
            if pid_nums and not all(num in clue_nums for num in pid_nums):
                continue
            ratio = SequenceMatcher(None, pid_compact, clue_compact).ratio()
            if ratio >= 0.65:
                best = max(best, ratio * 0.85)
    return best


def _suggestion_score(project, *, source_name, source_project_id, path):
    """Score candidate Feishu directions using ID, name, path basename, and purpose clues.

    Similarity scores ONLY populate candidate suggestions for human review; they never confirm.
    """
    basename = PurePosixPath(str(path)).name if path else ''
    clues = [c for c in (basename, source_project_id, source_name) if isinstance(c, str) and c.strip()]
    if not clues:
        return 0.0
    id_score = _id_match_score(project['id'], clues)
    title = _safe_norm(project.get('name', ''))
    title_units = _text_units(project.get('name', ''))
    name_score = 0.0
    for clue in (source_name, basename):
        q = _safe_norm(clue)
        if not q or not title:
            continue
        seq = SequenceMatcher(None, q, title).ratio()
        if seq >= 0.45:
            name_score = max(name_score, seq)
        if len(q) >= 2 and (q in title or title in q):
            containment = min(len(q), len(title)) / max(len(q), len(title))
            name_score = max(name_score, max(seq, 0.72 + 0.24 * containment))
        q_units = _text_units(clue)
        if q_units and title_units:
            shared = q_units & title_units
            if len(shared) >= 2 or any(len(u) >= 3 for u in shared):
                overlap = len(shared) / min(len(q_units), len(title_units))
                if overlap >= 0.35:
                    name_score = max(name_score, min(0.88, 0.46 + 0.42 * overlap))
    purpose_score = 0.0
    purpose = _safe_norm(project.get('purpose', ''))
    if purpose:
        purpose_units = _text_units(project.get('purpose', ''))
        for clue in (source_name, basename):
            q = _safe_norm(clue)
            if len(q) >= 3 and q in purpose:
                purpose_score = max(purpose_score, 0.72)
            q_units = _text_units(clue)
            if q_units and purpose_units:
                overlap = len(q_units & purpose_units) / min(len(q_units), len(purpose_units))
                if overlap >= 0.40:
                    purpose_score = max(purpose_score, min(0.70, 0.42 + 0.30 * overlap))
    scores = [s for s in (id_score, name_score, purpose_score) if s >= 0.45]
    if not scores:
        return 0.0
    best = max(scores)
    if len(scores) >= 2:
        best = min(0.99, best + 0.02)
    return round(best, 3)


def _suggestions_for(projects, allowed_fn, *, member_id, source_name, source_project_id, path):
    suggestions = []
    for pid, project in projects.items():
        if not allowed_fn(pid, member_id):
            continue
        score = _suggestion_score(project, source_name=source_name,
                                  source_project_id=source_project_id, path=path)
        if score >= 0.45:
            suggestions.append({'project_id': pid, 'name': project['name'], 'score': score})
    return sorted(
        suggestions,
        key=lambda x: (-x['score'], -len(_compact_alnum(x['project_id'])),
                       -len(_alnum_chunks(x['project_id'])), x['project_id']),
    )[:3]


def _validated_exp_binding(raw):
    if not isinstance(raw, dict):
        return None
    pid = raw.get('project_id')
    mid = raw.get('member_id')
    rid = raw.get('feishu_record_id')
    if not isinstance(pid, str) or not _DISCOVERY_ID.fullmatch(pid):
        return None
    if not isinstance(mid, str) or not _DISCOVERY_ID.fullmatch(mid):
        return None
    if rid is not None and rid != '':
        if not isinstance(rid, str) or not _RECORD_ID_RE.fullmatch(rid):
            return None
    else:
        rid = None
    return {'project_id': pid, 'member_id': mid, 'feishu_record_id': rid}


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
        return _is_member_allowed(pid, member, self.people, self.memberships, self.projects)

    def resolve(self, *, root_id, node, path, member_id, source_project_id, source_name,
                basis, claimed_project_id=None, observed_at=None, exp_binding=None, binding_conflict=False):
        binding = _validated_exp_binding(exp_binding)
        # Explicit local Day-1 checks may pass a directory directly. Registered
        # roots and remote projects must use the owning node's scan evidence.
        if exp_binding is None and basis == 'exp_binding' and node == '101' and path:
            binding = _validated_exp_binding(read_exp_binding(path))
        binding_member_mismatch = False
        binding_claim_conflict = bool(binding_conflict)
        binding_record_id = None
        from_exp_binding = False
        if binding is not None:
            if binding['member_id'] != member_id:
                binding_member_mismatch = True
            else:
                from_exp_binding = True
                binding_record_id = binding.get('feishu_record_id')
                if claimed_project_id and claimed_project_id != binding['project_id']:
                    binding_claim_conflict = True
                else:
                    claimed_project_id = binding['project_id']
        source = dict(root_id=root_id, node=node, path=str(path), member_id=member_id,
                      source_project_id=source_project_id, source_name=source_name,
                      basis=basis, claimed_project_id=claimed_project_id)
        # A root ID reused for a different owner/path must be reviewed again.
        fp_data = {k: source[k] for k in ('root_id', 'node', 'path', 'member_id', 'source_project_id',
                                          'basis', 'claimed_project_id')}
        if binding_member_mismatch:
            fp_data['binding_member_mismatch'] = True
        if binding_claim_conflict:
            fp_data['binding_claim_conflict'] = True
        fingerprint = _hash(fp_data)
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
            owner_names = split_member_names(entry.get('owner', ''))
            if not person_name or not any(names_match(person_name, n) for n in owner_names):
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
            person_name = self.people.get(member_id, {}).get('name', '')
            for record in self.published.get('records', []):
                pid = record.get('project_id')
                if (record.get('id') != source_project_id or not pid
                        or not names_match(person_name, record.get('owner', ''))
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
        elif binding_member_mismatch:
            status, reason = 'conflict', '实验绑定文件的成员编号与目录归属人不一致'
        elif binding_claim_conflict:
            status, reason = 'conflict', '实验绑定文件与目录声明的项目编号不一致'
        elif len(registered_links) > 1 or published_conflict or (claimed_project_id and registered_links - {claimed_project_id}):
            status, reason = 'conflict', '已登记来源涉及多个项目，需要确认目录归属'
        elif asserted in self.projects:
            previous_record = previous.get('feishu', {}).get('record_id')
            previous_bound = (previous.get('feishu', {}).get('bound_project_id')
                              or previous.get('project_id'))
            if (previous_bound == asserted and previous_record
                    and previous_record != self.projects[asserted]['record_id']):
                status, reason = 'conflict', '同一项目编号对应的飞书条目已变化'
            elif binding_record_id and binding_record_id != self.projects[asserted]['record_id']:
                status, reason = 'conflict', '实验绑定文件的飞书记录编号已变化'
            elif self.allowed(asserted, member_id):
                target, status, reason = asserted, 'confirmed', ('已发布成果归属、来源与成员一致' if registered_sources
                    else '人工盘点表归并 ID、来源与成员一致' if registered_links
                    else '实验绑定文件与飞书项目及成员一致' if from_exp_binding
                    else '已登记项目与成员一致')
            else:
                status, reason = 'conflict', '声明的项目与成员清单不一致'
        elif claimed_project_id:
            status, reason = 'conflict', '声明的项目编号不在当前飞书清单中'
        elif (not (decision is not None and chosen is None)
              and not previous.get('manual')
              and previous.get('feishu', {}).get('record_id')):
            status, reason = 'unavailable', '原项目不在当前飞书清单中，保留历史对应'
        suggestions = []
        if status != 'confirmed':
            suggestions = _suggestions_for(
                self.projects, self.allowed,
                member_id=member_id, source_name=source_name,
                source_project_id=source_project_id, path=path,
            )
        explicit_unbind = decision is not None and chosen is None
        bound_record = (self.projects[target]['record_id'] if status == 'confirmed'
                        else None if explicit_unbind
                        else ((decision or {}).get('record_id') or previous.get('feishu', {}).get('record_id')))
        bound_project = (target if status == 'confirmed'
                         else None if explicit_unbind
                         else ((decision or {}).get('project_id')
                               or previous.get('feishu', {}).get('bound_project_id')
                               or (previous.get('project_id') if previous.get('status') == 'confirmed' else None)))
        row = {**source, 'source_fingerprint': fingerprint, 'project_id': target,
               'project_name': self.projects[target]['name'] if target in self.projects else source_name,
               'member_name': self.people.get(member_id, {}).get('name', member_id),
               'status': status, 'reason': reason, 'observed_at': observed_at,
               'manual': bool(chosen), 'reviewed_inventory': len(registered_links) == 1 and not registered_sources,
               'registered_sources': registered_sources,
               'decision_project_id': chosen,
               'suggestions': suggestions,
               **({'exp_binding': binding} if binding is not None else {}),
               **({'binding_conflict': True} if binding_claim_conflict else {}),
               'feishu': {**_framework(self.framework), 'record_id': bound_record,
                          **({'bound_project_id': bound_project} if bound_project else {})}}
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
                                                       or r.get('registered_sources')
                                                       or bool(r.get('exp_binding'))) for r in peers)):
            result[source] = next(iter(targets))
    return result


def _is_scan_missing(row):
    return bool(row.get('scan_missing') or (
        row.get('status') == 'unavailable' and row.get('reason') == SCAN_MISSING_REASON))


def _keep_feishu_binding(fw_header, old_feishu):
    old = old_feishu if isinstance(old_feishu, dict) else {}
    out = {**fw_header, 'record_id': old.get('record_id')}
    if old.get('bound_project_id'):
        out['bound_project_id'] = old['bound_project_id']
    return out


def _effective_state(cfg, doc, view, *, include_suggestions=False):
    """Validate each mapped row against the live Feishu framework without cascading unrelated edits."""
    if view.get('state') != 'ready':
        rows = [deepcopy(row) for row in doc.get('rows', [])]
        for row in rows:
            row.update(status='unavailable', reason='飞书对应关系待重新核对')
        return True, rows, {}
    if view.get('revision') == doc.get('framework', {}).get('revision'):
        return False, [deepcopy(row) for row in doc.get('rows', [])], dict(doc.get('aliases', {}))
    projects = {p['id']: p for level in view.get('levels', []) for p in level['projects']}
    people, memberships = _live_context(cfg)
    decisions = doc.get('decisions', {})
    fw_header = _framework(view)
    allowed_fn = lambda pid, mid: _is_member_allowed(pid, mid, people, memberships, projects)
    effective_rows = []
    for raw_row in doc.get('rows', []):
        row = deepcopy(raw_row)
        decision = decisions.get(row['root_id'])
        if row.get('status') == 'confirmed':
            pid = row['project_id']
            live = projects.get(pid)
            expected_record = (decision or {}).get('record_id') or (row.get('feishu') or {}).get('record_id')
            bound_feishu = {**fw_header, 'record_id': expected_record, 'bound_project_id': pid}
            if live is None:
                row.update(
                    project_id=row['source_project_id'],
                    project_name=row.get('source_name') or row['source_project_id'],
                    status='unavailable',
                    reason='已确认项目不在当前飞书清单中，保留历史对应' if row.get('manual')
                    else '原项目不在当前飞书清单中，保留历史对应',
                )
                row['feishu'] = bound_feishu
            elif expected_record and live.get('record_id') != expected_record:
                row.update(
                    project_id=row['source_project_id'],
                    project_name=row.get('source_name') or row['source_project_id'],
                    status='conflict',
                    reason='同一项目编号对应的飞书条目已变化',
                )
                row['feishu'] = bound_feishu
            elif not allowed_fn(pid, row['member_id']):
                row.update(
                    project_id=row['source_project_id'],
                    project_name=row.get('source_name') or row['source_project_id'],
                    status='conflict',
                    reason='当前成员与已确认项目的成员清单不一致' if row.get('manual')
                    else '声明的项目与成员清单不一致',
                )
                row['feishu'] = bound_feishu
            else:
                row['project_name'] = live['name']
                row['feishu'] = {**fw_header, 'record_id': live['record_id'], 'bound_project_id': pid}
            if include_suggestions and row['status'] != 'confirmed':
                row['suggestions'] = _suggestions_for(
                    projects, allowed_fn,
                    member_id=row['member_id'], source_name=row.get('source_name', ''),
                    source_project_id=row.get('source_project_id', ''), path=row.get('path', ''),
                )
        else:
            row['feishu'] = _keep_feishu_binding(fw_header, row.get('feishu'))
            if include_suggestions and not _is_scan_missing(row):
                row['suggestions'] = _suggestions_for(
                    projects, allowed_fn,
                    member_id=row['member_id'], source_name=row.get('source_name', ''),
                    source_project_id=row.get('source_project_id', ''), path=row.get('path', ''),
                )
        effective_rows.append(row)
    return False, effective_rows, _aliases(effective_rows, projects)


def align_with_framework(cfg):
    """Losslessly realign persisted project-mapping.json after a Feishu framework sync."""
    with locked(cfg, 'project-mapping'):
        doc = read(cfg)
        if not doc.get('rows') and doc.get('revision') is None:
            return None
        view = team_framework.read(cfg)
        if view.get('state') != 'ready':
            return None
        if doc.get('framework', {}).get('revision') == view.get('revision'):
            return doc
        people, memberships = _live_context(cfg)
        resolver = Resolver(cfg, people, memberships, state=doc)
        if resolver.framework.get('state') != 'ready':
            return None
        fw_header = _framework(resolver.framework)
        for row in doc['rows']:
            if _is_scan_missing(row):
                preserved = deepcopy(row)
                preserved['feishu'] = _keep_feishu_binding(fw_header, row.get('feishu'))
                resolver.rows[row['root_id']] = preserved
                continue
            resolver.resolve(**{key: row.get(key) for key in (
                'root_id', 'node', 'path', 'member_id', 'source_project_id', 'source_name',
                'basis', 'claimed_project_id', 'observed_at', 'exp_binding', 'binding_conflict')})
        aliases = _aliases(resolver.rows.values(), resolver.projects)
        return _save(cfg, {**doc, 'rows': sorted(resolver.rows.values(), key=lambda r: r['root_id']),
                           'decisions': resolver.state['decisions'], 'framework': fw_header, 'aliases': aliases})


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
                row.update(status='unavailable', reason=SCAN_MISSING_REASON, scan_missing=True)
        rows.update(resolver.rows)
        # Only explicit reviewed candidate merges create stable old-link aliases.
        aliases = _aliases(rows.values(), resolver.projects)
        return _save(cfg, {**prior, 'rows': sorted(rows.values(), key=lambda r: r['root_id']),
                           'framework': _framework(resolver.framework), 'captures': captures, 'aliases': aliases})


def public_view(cfg):
    doc = read(cfg)
    view = team_framework.read(cfg)
    stale, effective_rows, aliases = _effective_state(cfg, doc, view, include_suggestions=True)
    keys = ('root_id', 'node', 'member_id', 'member_name', 'source_project_id', 'project_id', 'project_name',
            'status', 'reason', 'basis', 'manual', 'observed_at', 'suggestions', 'feishu', 'registered_sources')
    rows = [{k: deepcopy(row.get(k)) for k in keys} for row in effective_rows]
    framework_meta = {**_framework(view),
                      'skipped_rows': deepcopy(view.get('skipped_rows', [])),
                      'warnings': list(view.get('warnings', []))}
    return {'schema_version': 1, 'revision': doc['revision'], 'updated_at': doc.get('updated_at'),
            'framework': framework_meta, 'stale': stale, 'rows': rows,
            'counts': dict(Counter(row['status'] for row in rows)), 'aliases': aliases,
            'projects': [{'id': p['id'], 'name': p['name'], 'record_id': p['record_id'], 'members': p['members'],
                          'level': level.get('label', ''), 'section': p.get('section', ''),
                          'stage': p.get('stage', '')}
                         for level in view.get('levels', []) for p in level['projects']]}


def decide(cfg, root_id, project_id, *, expected_revision, reviewer, note=''):
    """Record an authenticated administrator decision; caller supplies reviewer identity."""
    if not isinstance(root_id, str) or not root_id.strip():
        raise ValueError('扫描目录编号无效')
    if project_id is not None and (not isinstance(project_id, str) or not project_id.strip()):
        raise ValueError('目标项目编号无效')
    if expected_revision is not None and not isinstance(expected_revision, str):
        raise ValueError('对应关系版本格式无效')
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 200:
        raise ValueError('缺少对应关系复核人')
    if not isinstance(note, str) or len(note) > 1000:
        raise ValueError('对应关系说明过长')
    with locked(cfg, 'project-mapping'):
        doc = read(cfg)
        if not expected_revision or expected_revision != doc['revision']:
            raise MappingConflict('对应关系版本已变化，请刷新后重试')
        source = next((r for r in doc['rows'] if r['root_id'] == root_id), None)
        if source is None:
            raise ValueError('扫描目录不存在')
        people, memberships = _live_context(cfg)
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
        fw_header = _framework(resolver.framework)
        for row in doc['rows']:
            if _is_scan_missing(row):
                preserved = deepcopy(row)
                preserved['feishu'] = _keep_feishu_binding(fw_header, row.get('feishu'))
                if row['root_id'] == root_id:
                    preserved['manual'] = bool(project_id)
                    preserved['decision_project_id'] = project_id
                resolver.rows[row['root_id']] = preserved
                continue
            resolver.resolve(**{key: row.get(key) for key in (
                'root_id', 'node', 'path', 'member_id', 'source_project_id', 'source_name',
                'basis', 'claimed_project_id', 'observed_at', 'exp_binding', 'binding_conflict')})
        aliases = _aliases(resolver.rows.values(), resolver.projects)
        _save(cfg, {**doc, 'rows': sorted(resolver.rows.values(), key=lambda r: r['root_id']),
                    'decisions': resolver.state['decisions'], 'framework': fw_header, 'aliases': aliases})
    return public_view(cfg)


def canonical_project(cfg, project_id):
    """Old candidate URLs resolve while their per-row reviewed mapping remains valid."""
    doc = read(cfg)
    framework = team_framework.read(cfg)
    stale, _, aliases = _effective_state(cfg, doc, framework)
    return aliases.get(project_id, project_id) if not stale else project_id


def member_source_projects(cfg, project_id, member_id):
    """Return [canonical_id, *confirmed_source_ids] for one member, excluding withdrawn roots."""
    from .experiment_observations import _database
    doc = read(cfg)
    framework = team_framework.read(cfg)
    stale, rows, aliases = _effective_state(cfg, doc, framework)
    canonical = aliases.get(project_id, project_id) if not stale else project_id
    result = [canonical]
    if stale:
        return result
    candidates = [row for row in rows if (
        row.get('status') == 'confirmed' and row.get('project_id') == canonical
        and row.get('member_id') == member_id and row.get('source_project_id')
        and row['source_project_id'] != canonical)]
    if not candidates:
        return result
    # Discovered projects can exist without a SQLite root. Registered ones
    # need positive confirmation from the current registry on every read.
    roots = {}
    database = _database(cfg)
    if database.is_file():
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='roots'").fetchone():
                    roots = {rid: (node, pid, uid, path) if active else None
                             for rid, node, pid, uid, path, active in db.execute(
                                 'SELECT id,node,project,member,path,active FROM roots')}
        except (sqlite3.Error, OSError):
            return result
    extras = set()
    for row in candidates:
        rid = row['root_id']
        if row.get('basis') == 'registered_root' or rid in roots:
            if roots.get(rid) != (row['node'], row['source_project_id'], member_id, row['path']):
                continue
        extras.add(row['source_project_id'])
    return result + sorted(extras)


def root_projects(cfg, db, *, include_inactive=False):
    """Effective IDs for current DB roots, without mutating original capture records.

    Validate identity/path against the live root registry on every read. A cached map
    is never sufficient to revive a withdrawn root or transfer another member's data.
    """
    doc = read(cfg)
    framework = team_framework.read(cfg)
    stale, rows, _ = _effective_state(cfg, doc, framework)
    confirmed = {r['root_id']: r for r in rows if r['status'] == 'confirmed'} if not stale else {}
    result = {}
    for rid, node, project, member, path, active in db.execute('SELECT id,node,project,member,path,active FROM roots'):
        if not active and not include_inactive:
            continue
        row = confirmed.get(rid)
        if row and (row['node'], row['source_project_id'], row['member_id'], row['path']) == (node, project, member, path):
            project = row['project_id']
        result[rid] = (project, member)
    return result
