#!/usr/bin/env python3
"""Deterministic, atomic, rollback-safe publisher for Sounex shared-library assets."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

ROOTS = {'dataset': 'datasets', 'model': 'models', 'bench': 'bench'}
SLUG_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')
PLACEHOLDERS = {'todo', 'unknown', '待填写', '未知', '待确认'}
REQUIRED_COMMON = ('title', 'version', 'summary', 'source', 'license', 'quantity', 'usage')
REQUIRED_BENCH = ('task', 'split', 'metric')
CHUNK_BYTES = 1024 * 1024


def _load_asset_check():
    path = Path(__file__).with_name('asset_check.py')
    spec = importlib.util.spec_from_file_location('_sounex_asset_check', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _reject_user_symlinks(path):
    abs_path = Path(path).absolute()
    for part in [abs_path, *abs_path.parents]:
        if part.is_symlink() and str(part) not in ('/var', '/tmp', '/etc'):
            raise ValueError('linked path is not allowed: ' + str(path))


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def _no_nonfinite(value):
    raise ValueError('non-finite JSON constant: ' + value)


def load_meta(path, kind, checker):
    _reject_user_symlinks(path)
    p = Path(path)
    if not p.is_file() or p.stat().st_size > 32768:
        raise ValueError('meta file missing or exceeds 32 KiB: ' + str(path))
    raw_bytes = p.read_bytes()
    if len(raw_bytes) > 32768:
        raise ValueError('meta file exceeds 32 KiB')
    raw = json.loads(raw_bytes.decode('utf-8'), object_pairs_hook=_unique_pairs, parse_constant=_no_nonfinite)
    if not isinstance(raw, dict):
        raise ValueError('meta JSON must be an object')
    if raw.get('schema') not in (None, 'sounex.asset.v1'):
        raise ValueError('invalid schema in meta')
    if raw.get('kind') not in (None, kind):
        raise ValueError('meta kind does not match --kind')
    if raw.get('visibility') not in (None, 'lab'):
        raise ValueError('meta visibility must be lab')
    required = list(REQUIRED_COMMON) + (list(REQUIRED_BENCH) if kind == 'bench' else [])
    card = {'schema': 'sounex.asset.v1', 'kind': kind, 'visibility': 'lab'}
    missing_or_bad = []
    for key in required:
        val = raw.get(key)
        maxlen = 160 if key in ('title', 'version') else 2048
        if (not isinstance(val, str) or not val.strip() or val.strip().lower() in PLACEHOLDERS
                or '<' in val or len(val) > maxlen or any(ord(c) < 32 and c != '\n' for c in val)):
            missing_or_bad.append(key)
        else:
            card[key] = val.strip()
    if missing_or_bad:
        raise ValueError('missing or invalid required fields: ' + ', '.join(missing_or_bad))
    if not SLUG_RE.fullmatch(card['version']):
        raise ValueError('invalid version string: ' + card['version'])
    aliases = checker._validated_aliases(raw)
    if aliases:
        card['aliases'] = aliases
    return card


def collect_source_files(source_dir, max_files=100000):
    _reject_user_symlinks(source_dir)
    src = Path(source_dir)
    if not src.exists():
        raise ValueError('source directory does not exist: ' + str(source_dir))
    info = src.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ValueError('source must be a real directory, not a symlink')
    src_real = src.resolve(strict=True)
    files = []

    def onerror(exc):
        raise exc

    for dirpath, dirnames, filenames in os.walk(str(src_real), followlinks=False, onerror=onerror):
        dirnames.sort()
        filenames.sort()
        cur = Path(dirpath)
        for dname in dirnames:
            dpath = cur / dname
            if dpath.is_symlink():
                raise ValueError('source contains symlink directory: ' + str(dpath.relative_to(src_real)))
        for fname in filenames:
            fpath = cur / fname
            st = fpath.lstat()
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise ValueError('source contains symlink or non-regular file: ' + str(fpath.relative_to(src_real)))
            try:
                fpath.resolve(strict=True).relative_to(src_real)
            except ValueError:
                raise ValueError('source file escapes source directory: ' + fname) from None
            rel = fpath.relative_to(src_real).as_posix()
            p = PurePosixPath(rel)
            if not rel or p.is_absolute() or '..' in p.parts or '\\' in rel or p.as_posix() != rel:
                raise ValueError('invalid relative payload path: ' + rel)
            files.append((rel, fpath, st.st_size))
            if len(files) > max_files:
                raise ValueError('source exceeds --max-files budget')
    if not files:
        raise ValueError('source directory has no payload files')
    return src_real, files


def _render_readme(card):
    lines = [
        '# ' + card['title'],
        '',
        card['summary'],
        '',
        '- 类型：' + card['kind'],
        '- 固定版本：' + card['version'],
        '- 规模：' + card['quantity'],
        '- 来源：' + card['source'],
        '- 许可与访问限制：' + card['license'],
        '- 使用说明：' + card['usage'],
    ]
    if card['kind'] == 'bench':
        lines.extend([
            '- 评测任务：' + card['task'],
            '- 数据划分：' + card['split'],
            '- 评测指标：' + card['metric'],
        ])
    return '\n'.join(lines) + '\n'


def _copy_with_sha256(src_file, dst_file):
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    with src_file.open('rb') as reader, dst_file.open('wb') as writer:
        while True:
            chunk = reader.read(CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            writer.write(chunk)
            total += len(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    os.chmod(dst_file, 0o644)
    return total, digest.hexdigest()


def _atomic_write_text(path, content, mode=0o644):
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'Redirect refused', headers, fp)


def _validate_loopback_mcp(url):
    if not isinstance(url, str) or not url.strip():
        raise ValueError('invalid --verify-mcp URL')
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or not parsed.port or parsed.username or parsed.password or parsed.fragment):
        raise ValueError('--verify-mcp only allows loopback http://127.0.0.1|localhost:<port>/mcp URLs')
    return cleaned


def verify_mcp_catalog(mcp_url, kind, slug, title, version, *, requested=False):
    url = _validate_loopback_mcp(mcp_url)
    catalog_id = f'shared-{kind}-' + hashlib.sha256(slug.encode('utf-8')).hexdigest()[:24]
    body = json.dumps({
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'tools/call',
        'params': {'name': 'asset_catalog', 'arguments': {'kind': kind, 'query': title}},
    }, ensure_ascii=False).encode('utf-8')
    req = Request(url, data=body, headers={
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/event-stream',
    }, method='POST')
    try:
        with build_opener(_NoRedirect()).open(req, timeout=10) as resp:
            raw = resp.read(2_000_001)
        if len(raw) > 2_000_000:
            return {'index': {'state': 'unreachable', 'error': 'response_too_large'}, 'ledger': None}
        envelope = json.loads(raw.decode('utf-8'))
        result = envelope.get('result') if isinstance(envelope, dict) else None
        payload = None
        if isinstance(result, dict):
            if isinstance(result.get('structuredContent'), dict):
                payload = result['structuredContent']
            else:
                for chunk in result.get('content') or []:
                    if isinstance(chunk, dict) and isinstance(chunk.get('text'), str):
                        payload = json.loads(chunk['text'])
                        break
        items = ((payload or {}).get('data') or {}).get('items') if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return {'index': {'state': 'unreachable', 'error': 'invalid_mcp_response'}, 'ledger': None}
    except (HTTPError, URLError, OSError, ValueError, TypeError) as exc:
        return {'index': {'state': 'unreachable', 'error': type(exc).__name__}, 'ledger': None}

    matched = next((r for r in items if isinstance(r, dict) and r.get('id') == catalog_id), None)
    if matched is None:
        matched = next((r for r in items if isinstance(r, dict) and r.get('title') == title), None)
    if matched is None:
        return {'index': {'state': 'not_yet_indexed', 'catalog_id': catalog_id}, 'ledger': None}
    idx = {
        'state': 'indexed',
        'catalog_id': matched.get('id'),
        'version': matched.get('version'),
    }
    lsync = matched.get('ledger_sync') if isinstance(matched.get('ledger_sync'), dict) else None
    ledger_obs = None
    if lsync:
        top_ver = matched.get('version')
        sync_ver = lsync.get('version')
        version_verified = (
            (sync_ver == version and (top_ver is None or top_ver == version))
            or (sync_ver is None and top_ver == version)
        )
        raw_state = lsync.get('state') or 'pending'
        has_proof = isinstance(lsync.get('record_id'), str) and bool(lsync['record_id'].strip()) and isinstance(lsync.get('verified_at'), str) and bool(lsync['verified_at'].strip())
        if raw_state == 'synced' and version_verified and has_proof:
            ledger_obs = {
                'state': 'synced',
                'record_id': lsync['record_id'],
                'verified_at': lsync['verified_at'],
                'error': None,
            }
        else:
            fallback_state = ('requested' if requested else 'pending') if raw_state == 'synced' else raw_state
            ledger_obs = {
                'state': fallback_state,
                'record_id': lsync.get('record_id') if version_verified else None,
                'verified_at': None,
                'error': lsync.get('error') or lsync.get('worker_error'),
            }
    return {'index': idx, 'ledger': ledger_obs}


def publish(kind, slug, source_dir, meta_path, *, share_root=Path('/data/share'),
            update_version=False, request_ledger_sync=False, verify_mcp=None,
            dry_run=False, max_files=100000):
    if kind not in ROOTS:
        raise ValueError('kind must be dataset, model or bench')
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError('invalid asset slug: ' + str(slug))
    if max_files <= 0:
        raise ValueError('--max-files must be positive')
    if verify_mcp is not None:
        _validate_loopback_mcp(verify_mcp)

    checker = _load_asset_check()
    card = load_meta(meta_path, kind, checker)
    version = card['version']
    src_real, src_files = collect_source_files(source_dir, max_files=max_files)

    _reject_user_symlinks(share_root)
    share_path = Path(share_root)
    if not share_path.is_dir():
        raise ValueError('share root directory does not exist: ' + str(share_root))
    share_real = share_path.resolve(strict=True)
    lib_dir = share_real / ROOTS[kind]
    if lib_dir.is_symlink():
        raise ValueError('library root must not be a symlink: ' + str(lib_dir))
    if not lib_dir.is_dir():
        raise ValueError('library root directory does not exist: ' + str(lib_dir))
    target_dir = lib_dir / slug

    # Prevent recursive staging/copying when source overlaps target or library staging.
    if target_dir == src_real or target_dir in src_real.parents or src_real in target_dir.parents:
        raise ValueError('source directory must not overlap target asset directory')

    if update_version:
        if target_dir.is_symlink() or not target_dir.is_dir():
            raise FileNotFoundError('existing target directory required for --update-version: ' + str(target_dir))
        existing_meta_path = target_dir / 'sounex-asset.json'
        if existing_meta_path.is_symlink():
            raise ValueError('existing sounex-asset.json must not be a symlink')
        if existing_meta_path.is_file():
            existing_card = json.loads(checker.load_small(existing_meta_path, 32768), object_pairs_hook=_unique_pairs)
            if existing_card.get('kind') and existing_card['kind'] != kind:
                raise ValueError('existing asset kind mismatch: ' + str(existing_card['kind']))
        if os.path.lexists(target_dir / 'releases' / version):
            raise FileExistsError('release version already exists; refusing to overwrite: ' + version)
    else:
        if os.path.lexists(target_dir):
            raise FileExistsError('target already exists; refusing to overwrite (use --update-version for a new release): ' + str(target_dir))

    total_bytes = sum(size for _, _, size in src_files)
    asset_id = f'sounex:{kind}:{slug}'
    catalog_id = f'shared-{kind}-' + hashlib.sha256(slug.encode('utf-8')).hexdigest()[:24]

    if dry_run:
        return {
            'schema': 'sounex.asset-publish.v1',
            'status': 'dry_run',
            'asset_id': asset_id,
            'catalog_id': catalog_id,
            'kind': kind,
            'slug': slug,
            'version': version,
            'target': str(target_dir),
            'update_version': update_version,
            'files': {'state': 'dry_run', 'count': len(src_files), 'logical_bytes': total_bytes},
            'index': {'state': 'not_checked'},
            'ledger': {'state': 'would_request' if request_ledger_sync else 'not_requested'},
        }

    staging = lib_dir / f'.staging-{slug}-{uuid.uuid4().hex[:12]}'
    staging.mkdir(mode=0o755)
    try:
        release_dir = staging / 'releases' / version
        payload_dir = release_dir / 'payload'
        payload_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(staging / 'releases', 0o755)
        os.chmod(release_dir, 0o755)
        os.chmod(payload_dir, 0o755)

        manifest_lines = []
        actual_bytes = 0
        for rel, src_file, _ in src_files:
            dst_file = payload_dir / rel
            nbytes, sha256 = _copy_with_sha256(src_file, dst_file)
            actual_bytes += nbytes
            manifest_lines.append(json.dumps(
                {'path': rel, 'bytes': nbytes, 'sha256': sha256},
                ensure_ascii=False, separators=(',', ':'),
            ))
        # Ensure all created payload subdirectories are team-readable (0755).
        for root_walk, dirs_walk, _ in os.walk(str(payload_dir)):
            for dname in dirs_walk:
                os.chmod(Path(root_walk) / dname, 0o755)

        _atomic_write_text(release_dir / 'manifest.jsonl', '\n'.join(manifest_lines) + '\n', mode=0o644)

        src_readme = src_real / 'README.md'
        source_has_readme = False
        if src_readme.is_file() and not src_readme.is_symlink() and src_readme.stat().st_size <= 512 * 1024:
            readme_text = src_readme.read_text(encoding='utf-8')
            if readme_text.strip():
                source_has_readme = True
                _atomic_write_text(staging / 'README.md', readme_text, mode=0o644)
        if not source_has_readme:
            if update_version and (target_dir / 'README.md').is_file() and not (target_dir / 'README.md').is_symlink():
                _atomic_write_text(staging / 'README.md', (target_dir / 'README.md').read_text(encoding='utf-8'), mode=0o644)
            else:
                _atomic_write_text(staging / 'README.md', _render_readme(card), mode=0o644)

        card_text = json.dumps(card, ensure_ascii=False, indent=2) + '\n'
        if len(card_text.encode('utf-8')) > 32768:
            raise ValueError('metadata exceeds 32 KiB size limit')
        _atomic_write_text(staging / 'sounex-asset.json', card_text, mode=0o644)

        staged_check = checker.check(staging, kind, max_files=max_files)
        if staged_check['issues']:
            raise ValueError('staged asset_check failed: ' + '; '.join(staged_check['issues']))

        if update_version:
            releases_parent = target_dir / 'releases'
            releases_parent.mkdir(mode=0o755, exist_ok=True)
            dst_release = releases_parent / version
            if os.path.lexists(dst_release):
                raise FileExistsError('release version already exists: ' + version)
            readme_dst = target_dir / 'README.md'
            prev_readme = readme_dst.read_text(encoding='utf-8') if readme_dst.is_file() and not readme_dst.is_symlink() else None
            readme_changed = False
            os.rename(release_dir, dst_release)
            try:
                if source_has_readme or not readme_dst.exists():
                    _atomic_write_text(readme_dst, (staging / 'README.md').read_text(encoding='utf-8'), mode=0o644)
                    readme_changed = True
                _atomic_write_text(target_dir / 'sounex-asset.json', card_text, mode=0o644)
            except BaseException:
                shutil.rmtree(dst_release, ignore_errors=True)
                if readme_changed:
                    if prev_readme is not None:
                        try:
                            _atomic_write_text(readme_dst, prev_readme, mode=0o644)
                        except OSError:
                            pass
                    else:
                        readme_dst.unlink(missing_ok=True)
                raise
        else:
            if os.path.lexists(target_dir):
                raise FileExistsError('target appeared concurrently; refusing to overwrite: ' + str(target_dir))
            os.rename(staging, target_dir)
    finally:
        if staging.exists() or staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)

    final_check = checker.check(target_dir, kind, max_files=max_files)
    if final_check['issues']:
        raise ValueError('post-publish asset_check failed: ' + '; '.join(final_check['issues']))

    ledger_state = {'state': 'not_requested', 'record_id': None, 'verified_at': None, 'error': None}
    if request_ledger_sync:
        req = checker.request_ledger(target_dir, kind, final_check, share_root=share_real)
        ledger_state = {
            'state': req['state'],
            'record_id': None,
            'verified_at': None,
            'error': None,
        }

    index_state = {'state': 'not_checked', 'catalog_id': catalog_id}
    if verify_mcp:
        obs = verify_mcp_catalog(verify_mcp, kind, slug, card['title'], version, requested=request_ledger_sync)
        index_state = obs['index']
        if obs['ledger'] is not None:
            ledger_state = obs['ledger']

    return {
        'schema': 'sounex.asset-publish.v1',
        'status': 'published',
        'asset_id': asset_id,
        'catalog_id': catalog_id,
        'kind': kind,
        'slug': slug,
        'version': version,
        'target': str(target_dir),
        'update_version': update_version,
        'files': {
            'state': 'published',
            'count': final_check['files'],
            'logical_bytes': final_check['logical_bytes'],
            'manifest': str(target_dir / 'releases' / version / 'manifest.jsonl'),
        },
        'index': index_state,
        'ledger': ledger_state,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kind', choices=('dataset', 'model', 'bench'), required=True)
    p.add_argument('--slug', required=True)
    p.add_argument('--source-dir', type=Path, required=True)
    p.add_argument('--meta', type=Path, required=True)
    p.add_argument('--share-root', type=Path, default=Path('/data/share'))
    p.add_argument('--update-version', action='store_true',
                   help='向已有资源目录新增 releases/<version>，不覆写历史版本')
    p.add_argument('--request-ledger-sync', action='store_true',
                   help='发布并核验通过后签发 ledger_sync 请求标记，由内置 Agent 回写飞书')
    p.add_argument('--verify-mcp', default=None,
                   help='可选回环 MCP 地址（如 http://127.0.0.1:8772/mcp）查询目录索引与台账三态回执')
    p.add_argument('--dry-run', action='store_true',
                   help='仅执行全量校验与计划统计，不创建暂存目录或写入任何文件')
    p.add_argument('--max-files', type=int, default=100000)
    args = p.parse_args(argv)
    try:
        result = publish(
            args.kind,
            args.slug,
            args.source_dir,
            args.meta,
            share_root=args.share_root,
            update_version=args.update_version,
            request_ledger_sync=args.request_ledger_sync,
            verify_mcp=args.verify_mcp,
            dry_run=args.dry_run,
            max_files=args.max_files,
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'schema': 'sounex.asset-publish.v1', 'status': 'error', 'error': str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
