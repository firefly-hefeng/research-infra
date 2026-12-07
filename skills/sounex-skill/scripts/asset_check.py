#!/usr/bin/env python3
"""Check a new asset's metadata and file inventory, without reading payload bytes."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat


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


def check(root, kind, max_files=100000):
    root = Path(root).absolute()
    issues = []
    if any(p.is_symlink() for p in [root]+list(root.parents)):
        raise ValueError('new upload must use real directories, not linked roots')
    card = json.loads(load_small(root/'sounex-asset.json', 32768), object_pairs_hook=unique)
    if not isinstance(card, dict):
        raise ValueError('asset card must be an object')
    for key, expected in [('schema', 'sounex.asset.v1'), ('kind', kind), ('visibility', 'lab')]:
        if card.get(key) != expected:
            issues.append('invalid '+key)
    for key in ['title', 'version', 'summary', 'source', 'license', 'quantity', 'usage']:
        value = card.get(key)
        if not isinstance(value, str) or not value.strip() or value.strip().lower() in {
                'todo', 'unknown', '待填写', '未知', '待确认'} or '<' in value:
            issues.append('missing or unfinished '+key)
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
                status='needs_correction' if issues else 'metadata_and_inventory_consistent',
                issues=issues, files=len(actual), logical_bytes=sum(actual.values()),
                payload_bytes_read=0, published=False,
                not_verified=['license_semantics', 'payload_sha256', 'format_or_model_loading',
                              'stable_upload_completion', 'other_member_access', 'catalog_index'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--kind', choices=['dataset', 'model'], required=True)
    p.add_argument('--max-files', type=int, default=100000)
    a = p.parse_args()
    if a.max_files <= 0:
        p.error('--max-files must be positive')
    try:
        result = check(a.root, a.kind, a.max_files)
    except (OSError, ValueError, TypeError) as exc:
        p.exit(2, str(exc)+'\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result['issues'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
