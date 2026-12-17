"""Reconcile saved metadata only. No walks, payload hashes, Feishu writes or deletions."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import tempfile
import unicodedata

from card_provenance import timestamp, value_digest

KINDS = {'dataset': 'datasets', 'model': 'models', 'bench': 'bench'}
ARCHIVE_SUFFIXES = ('.zip', '.tar', '.tar.gz', '.tgz', '.tar.bz2', '.tbz2', '.tar.xz', '.txz', '.rar', '.7z')
METADATA_FILENAMES = frozenset({'readme.md', 'sounex-asset.json', 'manifest.jsonl', 'license', 'license.txt', 'license.md'})
INVISIBLE_CHARS = re.compile(r'[\u200b-\u200d\u2060\ufeff]')
CONTAINER_ROOT_PATHS = frozenset({
    '/', '/data', '/data/share',
    '/data/share/datasets', '/data/share/models', '/data/share/bench',
    '/data/share_cold',
    '/data/share_cold/datasets', '/data/share_cold/models', '/data/share_cold/bench',
    '/data/users', '/data/datasets', '/data/models',
})
LABELS = {'unregistered': '服务器资源尚未关联台账', 'unmapped_ledger': '台账条目尚未关联服务器位置',
          'storage_unconfirmed': '台账位置在本次完整快照中未找到', 'path_mismatch': '同一资源的位置不一致',
          'version_mismatch': '同一资源的固定版本不一致', 'ambiguous': '资源对应多条台账，需核对关系',
          'kind_mismatch': '服务器目录与台账的资源类型不一致',
          'missing_readme': '共享资源目录缺少 README.md 说明文件',
          'archive_only': '目录仅含未解压压缩包，需解压整理',
          'duplicate_ledger': '台账存在重复路径或同名记录，需核对去重'}


def is_archive_path(path):
    if not isinstance(path, str):
        return False
    low = path.strip().casefold()
    return any(low.endswith(ext) for ext in ARCHIVE_SUFFIXES)


def _normalize_title(value):
    if not isinstance(value, str):
        return ''
    return ' '.join(INVISIBLE_CHARS.sub('', unicodedata.normalize('NFC', value)).split())


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default


def atomic(path, value):
    fd, tmp = tempfile.mkstemp(prefix='.reconcile-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def lock(state):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    if state.stat().st_mode & 0o077:
        raise ValueError('对账运行目录含个人路径和管理员意见，需使用权限 0700 的私有目录')
    fd = os.open(state / 'reconcile.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def fresh(value, as_of, hours):
    try:
        return 0 <= (timestamp(as_of) - timestamp(value)).total_seconds() <= hours * 3600
    except (ValueError, TypeError):
        return False


def _is_shared_path(path):
    return path in ('/data/share', '/data/share_cold') or path.startswith(('/data/share/', '/data/share_cold/'))


def location(path, node='share'):
    if not isinstance(path, str) or not path.startswith('/') or '..' in PurePosixPath(path).parts or '\\' in path or any(ord(c) < 32 for c in path):
        raise ValueError('位置必须是规范化绝对路径')
    path = str(PurePosixPath(path))
    shared = _is_shared_path(path)
    if not shared and node not in {'101', '47'}:
        raise ValueError('非共享路径必须明确所在节点 101 或 47')
    return ('share' if shared else node) + ':' + path


def parse_location(path, node=None):
    """Parse standard paths and explicit '101:/abs' / '47:/abs' / 'share:/abs' shorthand."""
    if not isinstance(path, str):
        raise ValueError('位置必须是规范化绝对路径')
    raw = path.strip()
    if not raw:
        raise ValueError('位置必须是规范化绝对路径')
    parsed_node = node.strip() if isinstance(node, str) and node.strip() else None
    match = re.fullmatch(r'(share|101|47)\s*:\s*(/.*)', raw)
    if match:
        prefix_node, body = match.group(1), match.group(2).strip()
        if parsed_node and parsed_node != prefix_node and not _is_shared_path(body):
            raise ValueError('台账路径前缀节点与节点字段冲突')
        parsed_node = prefix_node
        raw = body
    return location(raw, parsed_node or 'share')


def try_location(path, node=None):
    try:
        return parse_location(path, node)
    except ValueError:
        return None


def within(child, parent):
    return child == parent or child.startswith(parent + '/')


def storage_inventory(storage_state=None, shared=None, *, as_of, max_age_hours):
    """Read immutable SQLite indexes; only top-level public dirs / explicit manifests are candidates."""
    assets, coverage, gaps, members = {}, [], [], []
    def add(kind, path, node, when, version=None, asset_id=None, has_readme=None, archive_only=None):
        key = location(path, node)
        prev = assets.get(key, {})
        observed = when
        newer = True
        if prev.get('observed_at') and when:
            try:
                if timestamp(prev['observed_at']) > timestamp(when):
                    observed = prev['observed_at']
                    newer = False
            except (ValueError, TypeError):
                pass
        elif prev.get('observed_at') and not when:
            observed = prev['observed_at']
            newer = False
        readme_val = prev.get('has_readme')
        if has_readme is not None and (readme_val is None or newer):
            readme_val = bool(has_readme)
        archive_val = prev.get('archive_only')
        if archive_only is not None and (archive_val is None or newer):
            archive_val = bool(archive_only)
        entry = dict(prev, key=key, kind=kind, path=path, node=node,
                     observed_at=observed, version=version or prev.get('version'),
                     asset_id=asset_id or prev.get('asset_id'))
        if readme_val is not None:
            entry['has_readme'] = readme_val
        if archive_val is not None:
            entry['archive_only'] = archive_val
        assets[key] = entry
    if storage_state:
        state = Path(storage_state)
        settings = read(state / 'settings.json', {})
        for root in settings.get('roots', []):
            head = read(state / 'heads' / (root['id'] + '.json'), {}).get('', {})
            valid = head.get('status') == 'complete' and fresh(head.get('observed_at'), as_of, max_age_hours)
            name = head.get('database', '')
            database = state / 'snapshots' / name
            if not name or Path(name).name != name or not name.endswith('.sqlite3') or not database.is_file():
                gaps.append(dict(scope=root['path'], reason='没有可读取的完整索引'))
                continue
            key = location(root['path'], root['node'])
            # A completed directory summary still omits files and deeper paths.
            # Only its positive top-level directory observations are evidence.
            directory_summary = head.get('index_mode') == 'directories'
            full_index = valid and not directory_summary
            if not valid:
                gaps.append(dict(scope=root['path'], reason='扫描未完成、有读取缺口或快照过期'))
            elif directory_summary:
                gaps.append(dict(scope=root['path'], reason='仅有目录统计，未核对文件和深层路径'))
            try:
                with sqlite3.connect(database.resolve().as_uri() + '?mode=ro&immutable=1', uri=True) as db:
                    if full_index:
                        coverage.append(dict(key=key, observed_at=head['observed_at'], database=str(database), source='full_scan'))
                    kind = next((k for k, folder in KINDS.items()
                                 if root['path'] in ('/data/share/' + folder, '/data/share_cold/' + folder)), None)
                    if kind:
                        for entry_kind, raw in db.execute('SELECT kind, data FROM entries WHERE parent=? AND kind IN (?,?)',
                                                          (json.dumps(''), 'directory', 'link')):
                            row = json.loads(raw)
                            rel = row.get('relative')
                            if rel and not rel.startswith('.'):
                                readme_flag = None
                                archive_flag = None
                                if full_index and entry_kind == 'directory':
                                    rel_json = json.dumps(rel, ensure_ascii=True)
                                    has_any_child = db.execute(
                                        'SELECT 1 FROM entries WHERE parent=? LIMIT 1',
                                        (rel_json,),
                                    ).fetchone() is not None
                                    if has_any_child:
                                        readme_flag = db.execute(
                                            "SELECT 1 FROM entries WHERE parent=? AND kind='file' AND name='readme.md' LIMIT 1",
                                            (rel_json,),
                                        ).fetchone() is not None
                                        prefix_lo = json.dumps(rel + '/', ensure_ascii=True)[:-1]
                                        prefix_hi = rel_json[:-1] + '0'
                                        has_payload = False
                                        all_archives = True
                                        for (fname,) in db.execute(
                                            "SELECT name FROM entries WHERE kind='file' AND key>=? AND key<?",
                                            (prefix_lo, prefix_hi),
                                        ):
                                            if not fname or fname.startswith('.') or fname in METADATA_FILENAMES:
                                                continue
                                            has_payload = True
                                            if not is_archive_path(fname):
                                                all_archives = False
                                                break
                                        if has_payload:
                                            archive_flag = all_archives
                                    elif row.get('status') == 'complete':
                                        readme_flag = False
                                add(kind, str(PurePosixPath(root['path']) / rel), root['node'],
                                    head.get('observed_at'), has_readme=readme_flag, archive_only=archive_flag)
                    elif not directory_summary and root.get('category') in {'member', 'member_shared'}:
                        # File names alone cannot reliably identify a dataset/model. Keep candidates private.
                        for (raw,) in db.execute("SELECT data FROM entries WHERE kind='file' AND name='sounex-asset.json'"):
                            row = json.loads(raw)
                            members.append(dict(node=root['node'], path=str(PurePosixPath(root['path']) / str(PurePosixPath(row['relative']).parent)),
                                                observed_at=head.get('observed_at'), note='个人目录存在资产清单，需管理员核对类型和是否应纳入总表；未读取其内容'))
            except (sqlite3.Error, ValueError, OSError):
                coverage = [c for c in coverage if c['key'] != key]
                gaps.append(dict(scope=root['path'], reason='已保存索引无法读取'))
        if not settings.get('roots'):
            gaps.append(dict(scope='storage', reason='未配置扫描索引来源'))
    if shared:
        when = shared.get('observed_at')
        shared_fresh = fresh(when, as_of, max_age_hours)
        for row in shared.get('items', []):
            kind, path = row['kind'], row['location']
            if kind not in KINDS or not (within(path, '/data/share/' + KINDS[kind]) or within(path, '/data/share_cold/' + KINDS[kind])):
                raise ValueError('共享目录快照类型或位置无效')
            fields = row.get('fields', {})
            slug = PurePosixPath(path).name
            # A fresh directory timestamp must not refresh a stale file observation.
            readme_flag = row.get('has_readme') if shared_fresh and isinstance(row.get('has_readme'), bool) else None
            add(kind, path, 'share', when, fields.get('version'), 'sounex:' + kind + ':' + slug, has_readme=readme_flag)
        # The shallow collector filters undeclared dirs. It can prove presence, never total absence.
        if not shared_fresh or any(shared.get('rejected', {}).values()):
            gaps.append(dict(scope='shared', reason='浅层快照过期或存在无法读取的声明'))
    if not storage_state and not shared:
        gaps.append(dict(scope='storage', reason='没有服务器元数据快照'))
    elif not storage_state:
        gaps.append(dict(scope='storage', reason='未提供夜间扫描索引；本轮只核对浅层已发布条目'))
    return dict(assets=list(assets.values()), coverage=coverage, gaps=gaps, member_candidates=members)


def covered(key, coverage):
    for scope in sorted(coverage, key=lambda c: -len(c['key'])):
        if within(key, scope['key']):
            return scope
    return None


def indexed_presence(key, scope):
    """An exact metadata lookup, not a new filesystem scan."""
    rel = key[len(scope['key']):].lstrip('/')
    try:
        with sqlite3.connect(Path(scope['database']).resolve().as_uri() + '?mode=ro&immutable=1', uri=True) as db:
            return db.execute('SELECT 1 FROM entries WHERE key=?', (json.dumps(rel, ensure_ascii=True),)).fetchone() is not None
    except (OSError, sqlite3.Error):
        return None


def reconcile(inventory, ledger, library=None, previous=None, *, as_of=None, max_age_hours=36):
    as_of = as_of or now()
    timestamp(as_of)
    if not isinstance(max_age_hours, (int, float)) or not 0 < max_age_hours <= 168:
        raise ValueError('新鲜度阈值必须在 0–168 小时内')
    if ledger is None:
        ledger = {'schema': 'sounex.ledger-snapshot.v1', 'tables': []}
    if ledger.get('schema') != 'sounex.ledger-snapshot.v1':
        raise ValueError('需要显式标明三张表覆盖情况的台账快照，不能把卡片列表当总台账')
    tables = ledger.get('tables', [])
    if len({t['kind'] for t in tables}) != len(tables) or any(t['kind'] not in KINDS for t in tables):
        raise ValueError('台账类型重复或无效')
    status, rows, findings, record_keys = {}, {}, [], {}
    for kind in KINDS:
        table = next((t for t in tables if t['kind'] == kind), {})
        ready = table.get('status') == 'complete' and fresh(table.get('observed_at'), as_of, max_age_hours)
        if ready and not isinstance(table.get('table_id'), str):
            raise ValueError('完整台账快照必须保留实际来源表 ID')
        status[kind] = dict(ready=ready, table_id=table.get('table_id'), observed_at=table.get('observed_at'),
                            reason=None if ready else '飞书未授权、未读全或台账快照过期；本类对账跳过')
        records = table.get('records', []) if ready else []
        if not isinstance(records, list) or any(not isinstance(r, dict) or not isinstance(r.get('record_id'), str) or not r['record_id'].strip() for r in records):
            raise ValueError('完整台账快照必须包含有效记录 ID')
        keys_for_kind = {}
        for record in records:
            for field in ('asset_id', 'path', 'node', 'version', 'title'):
                if record.get(field) is not None and not isinstance(record[field], str):
                    raise ValueError('需要先将台账字段整理为标准文本: ' + field)
            human_fields = record.get('human_fields')
            if human_fields is not None and (not isinstance(human_fields, dict) or any(
                    not isinstance(k, str) or not isinstance(v, str) for k, v in human_fields.items())):
                raise ValueError('需要先将台账字段整理为标准文本: human_fields')
            raw_path = record.get('path')
            if raw_path and raw_path.strip():
                try:
                    parsed_key = parse_location(raw_path, record.get('node'))
                    parsed_path = parsed_key.split(':', 1)[1]
                    if parsed_path in CONTAINER_ROOT_PATHS:
                        keys_for_kind[record['record_id']] = (None, '台账位置不能只填公共根目录，须精确到具体资源目录')
                    else:
                        keys_for_kind[record['record_id']] = (parsed_key, None)
                except ValueError as exc:
                    keys_for_kind[record['record_id']] = (None, str(exc))
            else:
                keys_for_kind[record['record_id']] = (None, None)
        if len({r['record_id'] for r in records}) != len(records):
            raise ValueError('台账记录 ID 重复')
        record_keys[kind] = keys_for_kind
        rows[kind] = [{k: v for k, v in r.items() if k in {'record_id', 'asset_id', 'path', 'node', 'version', 'title', 'human_fields'}} for r in records]
    def finding(code, kind, asset=None, record=None, related=(), required_ledgers=None, detail=None):
        identity = [code, kind, asset['key'] if asset else None, record['record_id'] if record else None, sorted(related)]
        item = dict(id='difference-' + value_digest(identity)[:24], code=code, kind=kind, title=LABELS[code],
                    asset=asset, record=record, related_records=sorted(related), required_ledgers=required_ledgers or [kind])
        if detail:
            item['detail'] = detail
        # Observation times alone must not invalidate an administrator's decision.
        evidence = dict(identity=identity, asset={k: v for k, v in (asset or {}).items() if k != 'observed_at'}, record=record)
        if detail:
            evidence['detail'] = detail
        item['evidence_sha256'] = value_digest(evidence)
        findings.append(item)
    cards = (library or {}).get('items', [])
    checked_assets, readme_checked_assets, archive_checked_assets = set(), set(), set()
    matched_records, evaluated_records = set(), set()
    unverified = []
    for kind, records in rows.items():
        matched = set()
        archive_flagged_records = set()
        for asset in inventory['assets']:
            if asset['kind'] != kind or not status[kind]['ready'] or not fresh(asset.get('observed_at'), as_of, max_age_hours):
                continue
            checked_assets.add((kind, asset['key']))
            if asset.get('has_readme') is not None:
                readme_checked_assets.add((kind, asset['key']))
            if asset.get('archive_only') is not None:
                archive_checked_assets.add((kind, asset['key']))
            for other_kind, other_records in rows.items():
                if other_kind != kind:
                    for other in other_records:
                        other_key, _ = record_keys[other_kind][other['record_id']]
                        if (other_key and other_key == asset['key']) or (
                                asset.get('asset_id') and other.get('asset_id') == asset['asset_id']):
                            finding('kind_mismatch', kind, asset, other, required_ledgers=[kind, other_kind])
            refs = set()
            for card in cards:
                if card.get('kind') != kind:
                    continue
                card_path = card.get('card', {}).get('location') or card.get('shared_location')
                card_key = try_location(card_path, asset['node']) if card_path else None
                if card_key and within(card_key, asset['key']):
                    refs.update(card.get('ledger_refs', card.get('card', {}).get('ledger_refs', [])))
            linked = [r for r in records if r['record_id'] in refs or
                      (asset.get('asset_id') and r.get('asset_id') == asset['asset_id']) or
                      (record_keys[kind][r['record_id']][0] is not None and within(asset['key'], record_keys[kind][r['record_id']][0]))]
            exact_ids = [r for r in linked if asset.get('asset_id') and r.get('asset_id') == asset['asset_id']]
            if len(exact_ids) > 1:
                finding('ambiguous', kind, asset, related=[r['record_id'] for r in exact_ids])
            if not linked:
                finding('unregistered', kind, asset)
            if asset.get('has_readme') is False:
                finding('missing_readme', kind, asset,
                        record=linked[0] if len(linked) == 1 else None,
                        related=[r['record_id'] for r in linked] if len(linked) > 1 else ())
            if asset.get('archive_only') is True:
                finding('archive_only', kind, asset,
                        record=linked[0] if len(linked) == 1 else None,
                        related=[r['record_id'] for r in linked] if len(linked) > 1 else (),
                        detail='目录载荷仅包含未解压压缩包')
                archive_flagged_records.update(r['record_id'] for r in linked)
            for record in linked:
                matched.add(record['record_id'])
                matched_records.add((kind, record['record_id']))
                r_key, r_err = record_keys[kind][record['record_id']]
                if r_err is not None:
                    finding('path_mismatch', kind, asset, record, detail=r_err)
                elif r_key is not None and not within(asset['key'], r_key):
                    finding('path_mismatch', kind, asset, record)
                # Subset/version cards can legitimately differ from their parent ledger row.
                if record in exact_ids and record.get('version') and asset.get('version') and record['version'] != asset['version']:
                    finding('version_mismatch', kind, asset, record)
        # Flag ledger rows whose valid server path directly points to an unextracted archive file.
        for record in records:
            rid = record['record_id']
            if rid in archive_flagged_records:
                continue
            r_key, _ = record_keys[kind][rid]
            if r_key is not None and (kind, r_key) not in checked_assets and is_archive_path(r_key.split(':', 1)[1]):
                finding('archive_only', kind, record=record, detail='台账路径直接指向压缩包文件')
                evaluated_records.add((kind, rid))
        # Detect duplicate canonical storage paths or duplicate normalized primary titles within the same table.
        if status[kind]['ready']:
            def _distinct_versions(group):
                versions = [r['version'].strip() for r in group if isinstance(r.get('version'), str) and r['version'].strip()]
                return len(versions) == len(group) and len(set(versions)) == len(group)

            dup_clusters = {}
            by_path = {}
            by_title = {}
            for record in records:
                r_key, r_err = record_keys[kind][record['record_id']]
                if r_key is not None and r_err is None:
                    by_path.setdefault(r_key, []).append(record)
                norm_title = _normalize_title(record.get('title'))
                if norm_title:
                    by_title.setdefault(norm_title, []).append(record)
            for r_key, group in by_path.items():
                if len(group) <= 1 or _distinct_versions(group):
                    continue
                rids = tuple(sorted(r['record_id'] for r in group))
                dup_clusters.setdefault(rids, []).append('重复路径：' + r_key.split(':', 1)[1])
            for norm_title, group in by_title.items():
                if len(group) <= 1 or _distinct_versions(group):
                    continue
                rids = tuple(sorted(r['record_id'] for r in group))
                dup_clusters.setdefault(rids, []).append('重复名称：' + norm_title)
            for rids, reasons in sorted(dup_clusters.items()):
                finding('duplicate_ledger', kind, related=rids, detail='；'.join(reasons))
        for record in records:
            if record['record_id'] in matched:
                continue
            r_key, r_err = record_keys[kind][record['record_id']]
            if r_err is not None:
                finding('unmapped_ledger', kind, record=record, detail=r_err)
                evaluated_records.add((kind, record['record_id']))
                continue
            if r_key is None:
                finding('unmapped_ledger', kind, record=record)
                evaluated_records.add((kind, record['record_id']))
                continue
            scope = covered(r_key, inventory['coverage'])
            exists = indexed_presence(r_key, scope) if scope else None
            if exists is False:
                finding('storage_unconfirmed', kind, record=record)
                evaluated_records.add((kind, record['record_id']))
            elif exists is True:
                matched_records.add((kind, record['record_id']))
            else:
                unverified.append(dict(scope=record['record_id'], reason='台账位置不在本次完整、有效的扫描范围内'))
    old = {f['id']: f for f in (previous or {}).get('findings', [])}
    for item in findings:
        before = old.pop(item['id'], {})
        unchanged = before.get('evidence_sha256') == item['evidence_sha256']
        item.update(first_seen=before.get('first_seen', as_of), last_seen=as_of, observation='present',
                    status=before.get('status', 'open') if unchanged else 'open', decisions=before.get('decisions', []))
        if item['status'] == 'resolved':
            item['status'] = 'open'
    # Absence from a partial / unrefreshed scan cannot close an old issue. Keep history.
    present_records = {(kind, r['record_id']) for kind, records in rows.items() for r in records}
    for item in old.values():
        if item.get('asset'):
            akey = item['asset'].get('key')
            if item['code'] == 'missing_readme':
                is_checked = (item['kind'], akey) in readme_checked_assets
            elif item['code'] == 'archive_only':
                is_checked = (item['kind'], akey) in archive_checked_assets
            else:
                is_checked = (item['kind'], akey) in checked_assets
            if not is_checked and akey:
                scope = covered(akey, inventory['coverage'])
                if scope and indexed_presence(akey, scope) is False:
                    is_checked = True
        else:
            rec_id = (item.get('record') or {}).get('record_id')
            if item['code'] in ('unmapped_ledger', 'duplicate_ledger', 'archive_only'):
                is_checked = status[item['kind']]['ready']
            else:
                is_checked = (
                    (item['kind'], rec_id) in matched_records
                    or (item['kind'], rec_id) in evaluated_records
                    or (status[item['kind']]['ready'] and bool(rec_id) and (item['kind'], rec_id) not in present_records)
                )
        is_checked = is_checked and all(status[k]['ready'] for k in item.get('required_ledgers', [item['kind']]))
        item = dict(item, observation='no_longer_observed' if is_checked else 'not_rechecked',
                    status='resolved' if is_checked else item['status'])
        findings.append(item)
    gaps = inventory['gaps'] + unverified
    complete = all(s['ready'] for s in status.values()) and not gaps
    return dict(schema='sounex.resource-reconciliation.v1', generated_at=as_of,
                status='complete' if complete else 'partial' if any(s['ready'] for s in status.values()) else 'skipped',
                ledger=status, coverage=inventory['coverage'], gaps=gaps,
                member_candidates=inventory['member_candidates'], findings=sorted(findings, key=lambda f: (f['kind'], f['id'])),
                note='复用现有元数据快照；不移动或删除文件，不修改台账。未找到不等于可以删除。个人目录候选只供管理员核对。')


def markdown(report):
    clean = lambda v: str(v or '—').replace('|', '\\|').replace('\n', ' ')
    states = dict(open='待处理', in_progress='处理中', accepted_difference='确认保留差异', resolved='已解决')
    observations = dict(present='本轮仍存在', not_rechecked='本轮无法复核', no_longer_observed='本轮已核对，差异消失')
    lines = ['# 资源与台账核对报告', '', '生成时间：' + report['generated_at'], '', report['note'], '',
             '## 来源是否可用于本轮核对', '', '| 类型 | 台账状态 | 来源时间 |', '| --- | --- | --- |']
    for kind, source in report['ledger'].items():
        lines.append('| ' + ' | '.join(map(clean, (kind, '可核对' if source['ready'] else source['reason'], source['observed_at']))) + ' |')
    lines += ['', '## 需要管理员处理', '', '| 问题 ID | 问题 | 服务器位置 / 台账记录 | 处理状态 | 本轮状态 |', '| --- | --- | --- | --- | --- |']
    for item in report['findings']:
        reference = (
            (item.get('asset') or {}).get('path')
            or (item.get('record') or {}).get('record_id')
            or ', '.join(item.get('related_records') or [])
        )
        label = item['title'] + ('（' + item['detail'] + '）' if item.get('detail') else '')
        lines += ['| ' + ' | '.join(map(clean, (item['id'], label, reference, states[item['status']], observations[item['observation']]))) + ' |']
    if not report['findings']:
        lines += ['', '本轮未产出差异项；来源不齐或跳过时，这不表示三库与台账一致。']
    lines += ['', '## 扫描与识别缺口', '']
    lines += ['- ' + clean(g['scope']) + '：' + clean(g['reason']) for g in report['gaps']]
    lines += ['', '个人目录仅识别已有 sounex-asset.json 的目录，以及台账登记的精确路径；不能从任意文件名判断所有数据、模型或 Bench。', '', '## 个人目录待分类线索（管理员可见）', '']
    lines += ['- ' + clean(row['node']) + ' ' + clean(row['path']) + '：' + clean(row['note']) for row in report['member_candidates']]
    return '\n'.join(lines) + '\n'


def decide(state, finding_id, status, reviewer, note):
    if status not in {'open', 'in_progress', 'accepted_difference', 'resolved'} or not reviewer.strip() or not note.strip():
        raise ValueError('需要有效处理状态、实际处理人和处理意见')
    with lock(state):
        report = read(state / 'latest.json', {})
        item = next((r for r in report.get('findings', []) if r['id'] == finding_id), None)
        if item is None:
            raise ValueError('问题 ID 不存在')
        event = dict(finding_id=finding_id, status=status, reviewer=reviewer, note=note,
                     recorded_at=now(), evidence_sha256=item['evidence_sha256'])
        # The append-only journal is authoritative; replay protects decisions on a crash.
        fd = os.open(state / 'decisions.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        item['status'] = status
        item['decisions'].append(event)
        atomic(state / 'latest.json', report)
        atomic(state / 'report.md', markdown(report))
    return event


def run(config):
    if config.get('enabled') is not True:
        return dict(status='disabled', reason='未启用；飞书授权和三表完整快照核验通过后再开调度')
    state = Path(config['state_dir'])
    as_of = now()
    hours = config.get('max_age_hours', 36)
    with lock(state):
        previous = read(state / 'latest.json', {})
        journal = state / 'decisions.jsonl'
        if journal.is_file():
            by_id = {f['id']: f for f in previous.get('findings', [])}
            for line in journal.read_text(encoding='utf-8').splitlines():
                event = json.loads(line)
                item = by_id.get(event['finding_id'])
                if item and item['evidence_sha256'] == event['evidence_sha256']:
                    item['status'] = event['status']
                    if event not in item['decisions']:
                        item['decisions'].append(event)
        inventory = storage_inventory(config.get('storage_state'), read(config['shared_snapshot']) if config.get('shared_snapshot') else None,
                                      as_of=as_of, max_age_hours=hours)
        result = reconcile(inventory, read(config['ledger_snapshot']),
                           read(config['library_snapshot']) if config.get('library_snapshot') else None,
                           previous, as_of=as_of, max_age_hours=hours)
        atomic(state / 'latest.json', result)
        atomic(state / 'report.md', markdown(result))
    return dict(status=result['status'], findings=len(result['findings']), report=str(state / 'report.md'))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    scan = commands.add_parser('run')
    scan.add_argument('--config', type=Path, required=True)
    action = commands.add_parser('decide')
    action.add_argument('--state', type=Path, required=True)
    action.add_argument('--finding', required=True)
    action.add_argument('--status', required=True)
    action.add_argument('--reviewer', required=True)
    action.add_argument('--note', required=True)
    args = parser.parse_args(argv)
    try:
        result = run(read(args.config, {})) if args.command == 'run' else decide(args.state, args.finding, args.status, args.reviewer, args.note)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
