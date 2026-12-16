#!/usr/bin/env python3
"""Check a new asset's metadata and file inventory, without reading payload bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: '+key)
        result[key] = value
    return result


def load_small(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('missing, linked or oversized metadata: '+str(path))
    with path.open('rb') as f:
        raw = f.read(limit+1)
    if len(raw) > limit:
        raise ValueError('metadata grew during read')
    return raw.decode('utf-8')


def _validated_aliases(card):
    if 'aliases' not in card or card['aliases'] is None:
        return []
    aliases = card['aliases']
    if not isinstance(aliases, list) or len(aliases) > 20:
        raise ValueError('invalid aliases')
    seen, result = set(), []
    for item in aliases:
        if not isinstance(item, str) or len(item) > 160 or any(ord(c) < 32 for c in item):
            raise ValueError('invalid aliases')
        cleaned = ' '.join(item.split())
        if not cleaned:
            raise ValueError('invalid aliases')
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _validated_owner(card):
    if 'owner' not in card or card['owner'] is None:
        return None
    owner = card['owner']
    if (not isinstance(owner, str) or not owner.strip()
            or owner.strip().lower() in {'todo', 'unknown', '待填写', '未知', '待确认'}
            or '<' in owner or len(owner) > 120 or any(ord(c) < 32 for c in owner)):
        raise ValueError('invalid owner')
    return owner.strip()


def _validated_storage_tier(card, default='hot'):
    if 'storage_tier' not in card or card['storage_tier'] is None:
        return default
    tier = card['storage_tier']
    if not isinstance(tier, str) or tier not in ('hot', 'cold'):
        raise ValueError('invalid storage_tier')
    return tier


def check(root, kind, max_files=100000):
    root = Path(root).absolute()
    issues = []
    if any(p.is_symlink() for p in [root]+list(root.parents)):
        raise ValueError('new upload must use real directories, not linked roots')
    card_text = load_small(root/'sounex-asset.json', 32768)
    card = json.loads(card_text, object_pairs_hook=unique)
    if not isinstance(card, dict):
        raise ValueError('asset card must be an object')
    for key, expected in [('schema', 'sounex.asset.v1'), ('kind', kind), ('visibility', 'lab')]:
        if card.get(key) != expected:
            issues.append('invalid '+key)
    required = ['title', 'version', 'summary', 'source', 'license', 'quantity', 'usage']
    if kind == 'bench':
        required += ['task', 'split', 'metric']
    for key in required:
        value = card.get(key)
        if not isinstance(value, str) or not value.strip() or value.strip().lower() in {
                'todo', 'unknown', '待填写', '未知', '待确认'} or '<' in value or len(value) > (
                160 if key in ('title', 'version') else 2048) or any(ord(c) < 32 and c != '\n' for c in value):
            issues.append('missing or unfinished '+key)
    try:
        _validated_aliases(card)
    except ValueError:
        issues.append('invalid aliases')
    try:
        _validated_owner(card)
    except ValueError:
        issues.append('invalid owner')
    try:
        _validated_storage_tier(card)
    except ValueError:
        issues.append('invalid storage_tier')
    version = card.get('version', '')
    if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', version):
        raise ValueError('invalid version path')
    readme = load_small(root/'README.md', 512*1024)
    if not readme.strip():
        issues.append('README is empty')
    release = root/'releases'/version
    payload = release/'payload'
    for directory in [root/'releases', release, payload]:
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError('missing or linked release directory: '+str(directory))
    inventory = {}
    manifest_path = release/'manifest.jsonl'
    # Bound the manifest as well as traversal; larger assets need a reviewed split inventory.
    manifest = load_small(manifest_path, min(max_files*512, 64*1024*1024))
    for line in manifest.splitlines():
        row = json.loads(line, object_pairs_hook=unique)
        if not isinstance(row, dict):
            raise ValueError('manifest row must be an object')
        relative = row.get('path', '')
        p = PurePosixPath(relative) if isinstance(relative, str) else PurePosixPath('.')
        if (not isinstance(relative, str) or not relative or p.is_absolute() or '..' in p.parts
                or '\\' in relative or p.as_posix() != relative or relative in inventory
                or type(row.get('bytes')) is not int or row['bytes'] < 0):
            raise ValueError('invalid or duplicate manifest path/size')
        if row.get('sha256') is not None and not re.fullmatch(r'[0-9a-f]{64}', str(row['sha256'])):
            raise ValueError('invalid sha256; omit an unverified digest')
        inventory[relative] = row['bytes']
        if len(inventory) > max_files:
            raise ValueError('manifest exceeds file budget')
    actual, count = {}, 0
    def unreadable(exc):
        raise exc
    for directory, dirs, files in os.walk(str(payload), followlinks=False, onerror=unreadable):
        for name in list(dirs):
            if (Path(directory)/name).is_symlink():
                raise ValueError('payload contains a linked directory')
        for name in files:
            count += 1
            if count > max_files:
                raise ValueError('payload exceeds file budget')
            p = Path(directory)/name
            info = p.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('payload contains a nonregular file or symlink')
            actual[p.relative_to(payload).as_posix()] = info.st_size
    if not actual:
        issues.append('payload is empty')
    if actual != inventory:
        issues.append('payload file set or sizes differ from manifest')
    return dict(schema='sounex.asset-check.v1', kind=kind, root=str(root), version=version,
                metadata_sha256=hashlib.sha256(card_text.encode()).hexdigest(),
                status='needs_correction' if issues else 'metadata_and_inventory_consistent',
                issues=issues, files=len(actual), logical_bytes=sum(actual.values()),
                payload_bytes_read=0, published=False,
                not_verified=['license_semantics', 'payload_sha256', 'format_or_model_loading',
                              'stable_upload_completion', 'other_member_access', 'catalog_index'])


def request_ledger(root, kind, result, share_root=None, storage_tier='hot'):
    """Mark a completed publication; never write credentials or an arbitrary record ID."""
    if storage_tier not in ('hot', 'cold'):
        raise ValueError('invalid storage_tier: ' + str(storage_tier))
    root = Path(root).absolute()
    expected = {'dataset': 'datasets', 'model': 'models', 'bench': 'bench'}[kind]
    if share_root is None:
        base = Path('/data/share_cold' if storage_tier == 'cold' else '/data/share')
    else:
        if Path(share_root).is_symlink():
            raise ValueError('share root must not be a symlink')
        base = Path(share_root).absolute()
    if (root.parent != base/expected or not re.fullmatch(
            r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', root.name) or result['issues']):
        raise ValueError('ledger submission requires a checked, published '+str(base/expected)+'/<slug> directory')
    target = root/'sounex-asset.json'
    raw = load_small(target, 32768)
    card = json.loads(raw, object_pairs_hook=unique)
    if card.get('version') != result['version'] or hashlib.sha256(raw.encode()).hexdigest() != result['metadata_sha256']:
        raise ValueError('metadata changed during check; rerun after upload finishes')
    declared_tier = _validated_storage_tier(card, default='hot')
    if declared_tier != storage_tier:
        raise ValueError('manifest storage_tier does not match target storage tier')
    keys = ['title', 'version', 'summary', 'source', 'license', 'usage', 'quantity']
    if kind == 'bench':
        keys += ['task', 'split', 'metric']
    aliases = _validated_aliases(card)
    owner = _validated_owner(card)
    payload_obj = dict(kind=kind, fields={key: card[key].strip() for key in keys})
    if aliases:
        payload_obj['aliases'] = aliases
    if owner:
        payload_obj['owner'] = owner
    if storage_tier != 'hot':
        payload_obj['storage_tier'] = storage_tier
    declaration = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    card['ledger_sync'] = {'ready': True, 'version': result['version'],
                           'metadata_sha256': hashlib.sha256(declaration.encode()).hexdigest()}
    content = json.dumps(card, ensure_ascii=False, indent=2)+'\n'
    if len(content.encode()) > 32768:
        raise ValueError('metadata exceeds size limit')
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=root, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        if load_small(target, 32768) != raw:
            raise ValueError('metadata changed during submission; retry')
        os.chmod(tmp, target.stat().st_mode & 0o777)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return {'state': 'requested', 'version': result['version'],
            'note': '等待内置 Agent 回写并回读飞书；requested 不代表台账已更新。'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--kind', choices=['dataset', 'model', 'bench'], required=True)
    p.add_argument('--max-files', type=int, default=100000)
    p.add_argument('--request-ledger-sync', action='store_true',
                   help='发布、许可及传输核验完成后请求平台更新飞书台账；仅接受正式公库路径')
    p.add_argument('--share-root', type=Path, default=None,
                   help='可选共享库根目录（默认按 --storage-tier 选择 /data/share 或 /data/share_cold）')
    p.add_argument('--storage-tier', choices=['hot', 'cold'], default='hot',
                   help='共享盘存储层级：hot（/data/share）或 cold（/data/share_cold）')
    a = p.parse_args()
    if a.max_files <= 0:
        p.error('--max-files must be positive')
    try:
        result = check(a.root, a.kind, a.max_files)
        if a.request_ledger_sync:
            result['ledger_sync'] = request_ledger(
                a.root, a.kind, result, share_root=a.share_root, storage_tier=a.storage_tier,
            )
    except (OSError, ValueError, TypeError) as exc:
        p.exit(2, str(exc)+'\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result['issues'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
