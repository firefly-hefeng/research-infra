"""Project memberships derived from the lab's folder-owner inventory."""
from contextlib import nullcontext
import csv
import hashlib
import json
from pathlib import Path
import re

from .core import child, locked, read_text, write_json
from .members import name_key, registered_members, resolve_member_id, split_member_names


PROJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z")


def _catalog(cfg):
    path = child(cfg['roots']['state'], 'project-catalog.json')
    if path.exists():
        doc = json.loads(read_text(path, 8_000_000))
        if not isinstance(doc, dict) or doc.get('version') != 1:
            raise ValueError('项目清册版本无效')
        return doc.get('projects')
    return cfg.get('notebooks', {}).get('projects', [])


def _resolve(rows, roster):
    result = []
    seen = set()
    if not isinstance(rows, list):
        raise ValueError('项目清册须为数组')
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('项目记录无效')
        pid, name, members = (row.get(key) for key in ('id', 'name', 'members'))
        if (not isinstance(pid, str) or not PROJECT_ID.fullmatch(pid) or pid in seen
                or not isinstance(name, str) or not name.strip() or len(name) > 256):
            raise ValueError('项目编号或名称无效，或编号重复')
        if (not isinstance(members, list) or not members
                or not all(isinstance(uid, str) and uid in roster for uid in members)
                or len(members) != len(set(members))):
            raise ValueError(f'项目 {pid} 的成员未登记或重复')
        seen.add(pid)
        result.append({'id': pid, 'name': name, 'members': [
            {'id': uid, 'name': roster[uid]} for uid in members]})
    return result


def project_memberships(cfg, *, persist_aliases=True):
    from .team_framework import read
    roster = {m['id']: m['name'] for m in registered_members(cfg)}
    levels = read(cfg).get('levels', [])
    # Some collaborators are named in Feishu before they register to submit reports.
    # Retain their notebook identity across subsequent portal registration.
    by_name = {name_key(name): uid for uid, name in roster.items()}
    aliases_path = child(cfg['roots']['state'], 'notebook-member-ids.json')
    existing_aliases = json.loads(read_text(aliases_path, 1_000_000)) if aliases_path.exists() else {}
    raw_names = [name for level in levels for p in level['projects']
                 for name in split_member_names(p.get('members', []))]
    unmatched_keys = set()
    resolved_cache = {}
    for raw in raw_names:
        try:
            exact_key = name_key(raw)
        except ValueError:
            exact_key = None
        if exact_key is not None and exact_key in existing_aliases:
            continue
        uid = resolve_member_id(raw, roster)
        if uid is not None:
            resolved_cache[raw] = (uid, roster[uid])
        elif exact_key is not None:
            unmatched_keys.add(exact_key)
    if unmatched_keys or aliases_path.exists():
        with locked(cfg, 'notebook-member-ids') if persist_aliases else nullcontext():
            aliases = json.loads(read_text(aliases_path, 1_000_000)) if aliases_path.exists() else {}
            missing = unmatched_keys - by_name.keys() - aliases.keys()
            if missing:
                for key in sorted(missing):
                    aliases[key] = 'fw-' + hashlib.sha256(key.encode()).hexdigest()[:24]
                if persist_aliases:
                    write_json(aliases_path, aliases)
        by_name.update(aliases)
    inventory = {}
    for row in _resolve(_catalog(cfg), roster):
        row['members'] = [{'id': by_name[name_key(m['name'])], 'name': m['name']} for m in row['members']]
        inventory[row['id']] = row
    projects = []
    for level in levels:
        for item in level['projects']:
            # A human-approved merge ID links the folder owner and the Feishu project.
            # Preserve both the inventoried owner and other named project participants.
            pid = item['id']
            existing = inventory.pop(pid, {'members': []})
            people = {m['id']: m['name'] for m in existing['members']}
            for name in split_member_names(item.get('members', [])):
                if name in resolved_cache:
                    uid, canonical_name = resolved_cache[name]
                    people[uid] = canonical_name
                    continue
                try:
                    key = name_key(name)
                except ValueError:
                    continue
                if key in by_name:
                    people[by_name[key]] = name
            projects.append({'id': pid, 'name': item['name'], 'members': [
                {'id': uid, 'name': name} for uid, name in people.items()]})
    return projects + list(inventory.values())


def _inventory_rows(path):
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.reader(stream))
    if path.suffix.lower() != '.xlsx':
        raise ValueError('请选择项目总表 XLSX 或该页导出的 CSV')
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError('读取 XLSX 需安装 openpyxl，也可以直接导入 UTF-8 CSV') from exc
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if '项目总表' not in book.sheetnames:
            raise ValueError('工作簿缺少项目总表')
        return list(book['项目总表'].values)
    finally:
        book.close()


def import_inventory(cfg, file):
    rows = iter(_inventory_rows(Path(file)))
    required = {'候选编号', '候选项目名称', '项目负责人', '来源账号'}
    headers = next((r for r in rows if required.issubset(r)), None)
    if headers is None:
        raise ValueError('缺少含来源账号和负责人的项目表头')
    roster = registered_members(cfg)
    ids = {name_key(m['name']): m['id'] for m in roster}
    projects = {}
    for values in rows:
        if not any(values):
            continue
        row = dict(zip(headers, values))
        pid = str(row.get('归并后项目 ID（填写）') or row.get('候选编号') or '').strip()
        name = str(row.get('候选项目名称') or '').strip()
        owner = str(row.get('项目负责人') or '').strip()
        if not row.get('来源账号') or not owner or name_key(owner) not in ids:
            raise ValueError(f'{pid} 来源账号或已登记负责人缺失')
        project = projects.setdefault(pid, {'id': pid, 'name': name, 'members': []})
        uid = ids[name_key(owner)]
        if uid not in project['members']:
            project['members'].append(uid)
    if not projects:
        raise ValueError('导入表中没有项目')
    with locked(cfg, 'notebook-projects'):
        existing = _catalog(cfg)
        names = {m['id']: m['name'] for m in registered_members(cfg)}
        _resolve(existing, names)
        indexed = {r['id']: r for r in existing}
        indexed.update(projects)
        merged = list(indexed.values())
        _resolve(merged, names)
        write_json(child(cfg['roots']['state'], 'project-catalog.json'),
                   {'version': 1, 'projects': merged})
    return len(projects)
