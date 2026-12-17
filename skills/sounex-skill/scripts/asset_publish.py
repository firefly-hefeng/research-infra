#!/usr/bin/env python3
"""Deterministic, atomic, rollback-safe publisher for Sounex shared-library assets."""
import argparse
from datetime import datetime, timezone
from functools import wraps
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
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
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


def load_meta(path, kind, checker, *, owner=None, storage_tier='hot'):
    _reject_user_symlinks(path)
    if storage_tier not in ('hot', 'cold'):
        raise ValueError('invalid storage_tier: ' + str(storage_tier))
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
    effective_owner = checker._validated_owner({'owner': owner}) if owner is not None else checker._validated_owner(raw)
    if effective_owner:
        card['owner'] = effective_owner
    if storage_tier == 'cold':
        card['storage_tier'] = 'cold'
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
    if card.get('owner'):
        lines.append('- 负责人：' + card['owner'])
    if card.get('storage_tier') == 'cold':
        lines.append('- 存储层级：冷盘（/data/share_cold）')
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


def _validate_loopback_sync_url(url):
    if not isinstance(url, str) or not url.strip():
        raise ValueError('invalid --sync-ledger-url')
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or not parsed.port or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path != '/internal/asset-ledger/sync'):
        raise ValueError('--sync-ledger-url only allows loopback http://127.0.0.1|localhost:<port>/internal/asset-ledger/sync')
    return cleaned


def _extract_safe_http_error(exc):
    try:
        raw = exc.read(65536)
        data = json.loads(raw.decode('utf-8')) if raw else None
        if isinstance(data, dict):
            err = data.get('error')
            if isinstance(err, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', err):
                return err
            if isinstance(err, dict):
                code = err.get('code')
                if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', code):
                    return code
    except (OSError, ValueError, TypeError):
        pass
    return f'http_{exc.code}'


def sync_ledger_now(sync_url, kind, slug, *, storage_tier='hot', owner=None,
                    expected_version=None, metadata_sha256=None):
    url = _validate_loopback_sync_url(sync_url)
    payload = {'kind': kind, 'slug': slug, 'storage_tier': storage_tier}
    if owner:
        payload['owner'] = owner
    if expected_version is not None:
        payload['expected_version'] = expected_version
    if metadata_sha256 is not None:
        payload['metadata_sha256'] = metadata_sha256
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    req = Request(url, data=body, headers={
        'Content-Type': 'application/json',
        'X-Requested-With': 'SounexAssetCLI',
    }, method='POST')
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=30) as resp:
            raw = resp.read(1_048_577)
        if len(raw) > 1_048_576:
            return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'response_too_large'}
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict):
            return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'invalid_sync_response'}
        rec_id = data.get('record_id') if isinstance(data.get('record_id'), str) and data['record_id'].strip() else None
        verified_at = data.get('verified_at') if isinstance(data.get('verified_at'), str) and data['verified_at'].strip() else None
        if data.get('ok') is True and data.get('state') == 'synced' and rec_id and verified_at:
            if expected_version is not None and data.get('version') != expected_version:
                return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'receipt_version_mismatch'}
            if metadata_sha256 is not None and data.get('metadata_sha256') is not None and data.get('metadata_sha256') != metadata_sha256:
                return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'receipt_digest_mismatch'}
            return {'state': 'synced', 'record_id': rec_id, 'verified_at': verified_at, 'error': None}
        err = data.get('error')
        safe_err = err if isinstance(err, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}', err) else 'sync_not_verified'
        return {'state': 'sync_failed', 'record_id': rec_id, 'verified_at': None, 'error': safe_err}
    except HTTPError as exc:
        return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': _extract_safe_http_error(exc)}
    except (URLError, TimeoutError, OSError):
        return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'sync_endpoint_unreachable'}
    except (ValueError, TypeError):
        return {'state': 'sync_failed', 'record_id': None, 'verified_at': None, 'error': 'invalid_sync_response'}


def _read_signed_digest(target_dir, checker):
    card = json.loads(checker.load_small(target_dir / 'sounex-asset.json', 32768), object_pairs_hook=_unique_pairs)
    lsync = card.get('ledger_sync') if isinstance(card, dict) else None
    if isinstance(lsync, dict) and isinstance(lsync.get('metadata_sha256'), str):
        return lsync['metadata_sha256']
    return None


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
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=10) as resp:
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


def _resolve_base_root(share_root, cold_root, storage_tier):
    if storage_tier not in ('hot', 'cold'):
        raise ValueError('storage_tier must be hot or cold')
    chosen = cold_root if storage_tier == 'cold' else share_root
    _reject_user_symlinks(chosen)
    chosen_path = Path(chosen)
    if not chosen_path.is_dir():
        raise ValueError(('cold' if storage_tier == 'cold' else 'share') + ' root directory does not exist: ' + str(chosen))
    return chosen_path.resolve(strict=True)


def _serialize_publication(operation):
    """Use the same NFS lock for hot and cold changes, including from a second node."""
    @wraps(operation)
    def run(kind, slug, *args, **kwargs):
        if kind not in ROOTS or not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
            raise ValueError('invalid asset kind or slug')
        if kwargs.get('dry_run'):
            return operation(kind, slug, *args, **kwargs)
        library = Path(kwargs.get('share_root', '/data/share')) / ROOTS[kind]
        _reject_user_symlinks(library)
        lock = library / ('.publishing-' + slug)
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError:
            raise FileExistsError('asset operation already in progress: ' + str(lock)) from None
        try:
            return operation(kind, slug, *args, **kwargs)
        finally:
            lock.rmdir()
    return run


@_serialize_publication
def publish(kind, slug, source_dir, meta_path, *, share_root=Path('/data/share'),
            cold_root=Path('/data/share_cold'), storage_tier='hot', owner=None,
            update_version=False, request_ledger_sync=False, sync_ledger_url=None,
            verify_mcp=None, dry_run=False, max_files=100000):
    if kind not in ROOTS:
        raise ValueError('kind must be dataset, model or bench')
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError('invalid asset slug: ' + str(slug))
    if storage_tier not in ('hot', 'cold'):
        raise ValueError('storage_tier must be hot or cold')
    if max_files <= 0:
        raise ValueError('--max-files must be positive')
    if verify_mcp is not None:
        _validate_loopback_mcp(verify_mcp)
    if sync_ledger_url is not None:
        _validate_loopback_sync_url(sync_ledger_url)

    checker = _load_asset_check()
    card = load_meta(meta_path, kind, checker, owner=owner, storage_tier=storage_tier)
    version = card['version']
    src_real, src_files = collect_source_files(source_dir, max_files=max_files)

    share_real = _resolve_base_root(share_root, cold_root, storage_tier)
    lib_dir = share_real / ROOTS[kind]
    if lib_dir.is_symlink():
        raise ValueError('library root must not be a symlink: ' + str(lib_dir))
    if not lib_dir.is_dir():
        raise ValueError('library root directory does not exist: ' + str(lib_dir))
    target_dir = lib_dir / slug

    # Prevent recursive staging/copying when source overlaps target or library staging.
    if target_dir == src_real or target_dir in src_real.parents or src_real in target_dir.parents:
        raise ValueError('source directory must not overlap target asset directory')

    prev_manifest_text = None
    if update_version:
        if target_dir.is_symlink() or not target_dir.is_dir():
            raise FileNotFoundError('existing target directory required for --update-version: ' + str(target_dir))
        existing_meta_path = target_dir / 'sounex-asset.json'
        if existing_meta_path.is_symlink():
            raise ValueError('existing sounex-asset.json must not be a symlink')
        if existing_meta_path.is_file():
            prev_manifest_text = checker.load_small(existing_meta_path, 32768)
            existing_card = json.loads(prev_manifest_text, object_pairs_hook=_unique_pairs)
            if existing_card.get('kind') and existing_card['kind'] != kind:
                raise ValueError('existing asset kind mismatch: ' + str(existing_card['kind']))
            if not card.get('owner') and existing_card.get('owner'):
                preserved = checker._validated_owner(existing_card)
                if preserved:
                    card['owner'] = preserved
        releases_parent = target_dir / 'releases'
        if releases_parent.is_symlink():
            raise ValueError('existing releases directory must not be a symlink: ' + str(releases_parent))
        if releases_parent.exists() and not releases_parent.is_dir():
            raise ValueError('existing releases path must be a real directory: ' + str(releases_parent))
        if (target_dir / 'README.md').is_symlink():
            raise ValueError('existing README.md must not be a symlink')
        if os.path.lexists(releases_parent / version):
            raise FileExistsError('release version already exists; refusing to overwrite: ' + version)
    else:
        if os.path.lexists(target_dir):
            raise FileExistsError('target already exists; refusing to overwrite (use --update-version for a new release): ' + str(target_dir))
        opposite_root = cold_root if storage_tier == 'hot' else share_root
        if opposite_root is not None:
            opp_path = Path(opposite_root)
            if opp_path.is_dir() and not opp_path.is_symlink():
                opp_lib = opp_path.resolve() / ROOTS[kind]
                if opp_lib.is_dir() and not opp_lib.is_symlink() and os.path.lexists(opp_lib / slug):
                    hint = ('use --move-to-cold to migrate the existing hot asset'
                            if storage_tier == 'cold'
                            else 'manage the existing cold asset instead of creating a cross-tier duplicate')
                    raise FileExistsError(f'same slug already exists in opposite storage tier ({opp_lib / slug}); {hint}')
    if sync_ledger_url is not None and not card.get('owner'):
        raise ValueError('--owner (or owner in meta JSON) is required when using --sync-ledger-url')

    total_bytes = sum(size for _, _, size in src_files)
    asset_id = f'sounex:{kind}:{slug}'
    catalog_id = f'shared-{kind}-' + hashlib.sha256(slug.encode('utf-8')).hexdigest()[:24]
    should_sign = bool(request_ledger_sync or sync_ledger_url)

    if dry_run:
        return {
            'schema': 'sounex.asset-publish.v1',
            'status': 'dry_run',
            'asset_id': asset_id,
            'catalog_id': catalog_id,
            'kind': kind,
            'slug': slug,
            'version': version,
            'storage_tier': storage_tier,
            'owner': card.get('owner'),
            'target': str(target_dir),
            'update_version': update_version,
            'files': {'state': 'dry_run', 'count': len(src_files), 'logical_bytes': total_bytes},
            'index': {'state': 'not_checked'},
            'ledger': {'state': 'would_sync' if sync_ledger_url else ('would_request' if should_sign else 'not_requested')},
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

        ledger_state = {'state': 'not_requested', 'record_id': None, 'verified_at': None, 'error': None}
        signed_digest = None
        if update_version:
            releases_parent = target_dir / 'releases'
            if releases_parent.is_symlink():
                raise ValueError('existing releases directory must not be a symlink: ' + str(releases_parent))
            releases_parent.mkdir(mode=0o755, exist_ok=True)
            if releases_parent.is_symlink() or releases_parent.resolve(strict=True).parent != target_dir.resolve(strict=True):
                raise ValueError('releases directory must stay inside target asset directory')
            dst_release = releases_parent / version
            if os.path.lexists(dst_release):
                raise FileExistsError('release version already exists: ' + version)
            readme_dst = target_dir / 'README.md'
            if readme_dst.is_symlink():
                raise ValueError('existing README.md must not be a symlink')
            prev_readme = readme_dst.read_text(encoding='utf-8') if readme_dst.is_file() else None
            readme_changed = False
            manifest_changed = False
            os.rename(release_dir, dst_release)
            try:
                if source_has_readme or not readme_dst.exists():
                    _atomic_write_text(readme_dst, (staging / 'README.md').read_text(encoding='utf-8'), mode=0o644)
                    readme_changed = True
                _atomic_write_text(target_dir / 'sounex-asset.json', card_text, mode=0o644)
                manifest_changed = True
                final_check = checker.check(target_dir, kind, max_files=max_files)
                if final_check['issues']:
                    raise ValueError('post-publish asset_check failed: ' + '; '.join(final_check['issues']))
                if should_sign:
                    req = checker.request_ledger(target_dir, kind, final_check, share_root=share_real, storage_tier=storage_tier)
                    ledger_state = {'state': req['state'], 'record_id': None, 'verified_at': None, 'error': None}
                    signed_digest = _read_signed_digest(target_dir, checker)
            except BaseException:
                shutil.rmtree(dst_release, ignore_errors=True)
                if manifest_changed:
                    if prev_manifest_text is not None:
                        try:
                            _atomic_write_text(target_dir / 'sounex-asset.json', prev_manifest_text, mode=0o644)
                        except OSError:
                            pass
                    else:
                        (target_dir / 'sounex-asset.json').unlink(missing_ok=True)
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
            try:
                final_check = checker.check(target_dir, kind, max_files=max_files)
                if final_check['issues']:
                    raise ValueError('post-publish asset_check failed: ' + '; '.join(final_check['issues']))
                if should_sign:
                    req = checker.request_ledger(target_dir, kind, final_check, share_root=share_real, storage_tier=storage_tier)
                    ledger_state = {'state': req['state'], 'record_id': None, 'verified_at': None, 'error': None}
                    signed_digest = _read_signed_digest(target_dir, checker)
            except BaseException:
                shutil.rmtree(target_dir, ignore_errors=True)
                raise
    finally:
        if staging.exists() or staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)

    if sync_ledger_url:
        ledger_state = sync_ledger_now(
            sync_ledger_url, kind, slug, storage_tier=storage_tier, owner=card.get('owner'),
            expected_version=version, metadata_sha256=signed_digest,
        )

    index_state = {'state': 'not_checked', 'catalog_id': catalog_id}
    if verify_mcp:
        obs = verify_mcp_catalog(verify_mcp, kind, slug, card['title'], version, requested=should_sign)
        index_state = obs['index']
        if obs['ledger'] is not None and not sync_ledger_url:
            ledger_state = obs['ledger']

    overall_status = 'partial' if (sync_ledger_url and ledger_state.get('state') != 'synced') else 'published'
    return {
        'schema': 'sounex.asset-publish.v1',
        'status': overall_status,
        'asset_id': asset_id,
        'catalog_id': catalog_id,
        'kind': kind,
        'slug': slug,
        'version': version,
        'storage_tier': storage_tier,
        'owner': card.get('owner'),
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


def _hash_file(path):
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError('cold copy contains symlink or non-regular file: ' + str(path.name))
    digest = hashlib.sha256()
    total = 0
    with path.open('rb') as reader:
        while True:
            chunk = reader.read(CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
    return total, digest.hexdigest()


def _source_tree_state(root, max_files):
    """Detect changes during a copy, including additions outside the current release."""
    def fail(exc):
        raise exc

    def identity(path, directory):
        info = path.lstat()
        if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
            raise ValueError('asset contains symlink or unexpected file type: ' + str(path))
        # The shared publisher writes files 0644 and directories 0755. Never
        # promote private material to these public defaults during migration.
        required = 0o055 if directory else 0o044
        if os.name == 'posix' and info.st_mode & required != required:
            raise ValueError('restricted asset requires manual access review: ' + str(path))
        # A directory rename changes ctime and, on some NFS servers, mtime.
        return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns,
                None if path == root else info.st_ctime_ns)

    state = {'.': identity(root, True)}
    count = 0
    for folder, directories, files in os.walk(root, followlinks=False, onerror=fail):
        count += len(files)
        if count > max_files:
            raise ValueError('asset exceeds --max-files budget')
        for names, directory in ((directories, True), (files, False)):
            for name in names:
                path = Path(folder) / name
                state[path.relative_to(root).as_posix()] = identity(path, directory)
    return state


def _matches_after_rename(original, moved):
    # Only the root timestamps may differ at this point. Compare the entire
    # child inventory, inode identities, modes and sizes as before.
    if moved['.'][:4] != original['.'][:4]:
        return False
    return all(original.get(key) == value for key, value in moved.items()
               if key != '.') and len(original) == len(moved)


def _copy_tree_safe(src_dir, dst_dir, max_files=100000):
    src_real = Path(src_dir).resolve(strict=True)
    count = 0
    copied = {}

    def onerror(exc):
        raise exc

    for dirpath, dirnames, filenames in os.walk(str(src_real), followlinks=False, onerror=onerror):
        dirnames.sort()
        filenames.sort()
        cur = Path(dirpath)
        rel_dir = cur.relative_to(src_real)
        target_sub = dst_dir / rel_dir
        target_sub.mkdir(mode=0o755, parents=True, exist_ok=True)
        for dname in dirnames:
            if (cur / dname).is_symlink():
                raise ValueError('asset contains symlink directory: ' + dname)
        for fname in filenames:
            count += 1
            if count > max_files:
                raise ValueError('asset exceeds --max-files budget')
            fpath = cur / fname
            st = fpath.lstat()
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise ValueError('asset contains symlink or non-regular file: ' + fname)
            rel_posix = fpath.relative_to(src_real).as_posix()
            nbytes, sha256 = _copy_with_sha256(fpath, target_sub / fname)
            copied[rel_posix] = (nbytes, sha256)
    return copied


def _verify_cold_copy_digests(dst_dir, copied_digests, checker):
    """Re-read every copied file from cold storage and verify SHA-256 against source and release manifests."""
    verified = {}
    for rel, (expected_bytes, expected_sha256) in copied_digests.items():
        if rel in ('sounex-asset.json', 'README.md'):
            continue
        target = dst_dir / rel
        if not target.exists():
            raise ValueError('cold copy missing file: ' + rel)
        actual_bytes, actual_sha256 = _hash_file(target)
        if actual_bytes != expected_bytes or actual_sha256 != expected_sha256:
            raise ValueError('cold payload SHA-256 verification failed: ' + rel)
        verified[rel] = actual_sha256
    releases_root = dst_dir / 'releases'
    if releases_root.is_dir() and not releases_root.is_symlink():
        for rel_dir in sorted(releases_root.iterdir()):
            if rel_dir.is_symlink() or not rel_dir.is_dir():
                continue
            mpath = rel_dir / 'manifest.jsonl'
            if not mpath.is_file() or mpath.is_symlink():
                continue
            raw_manifest = checker.load_small(mpath, 64 * 1024 * 1024)
            for line in raw_manifest.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line, object_pairs_hook=_unique_pairs)
                wanted_sha = row.get('sha256')
                if isinstance(wanted_sha, str):
                    payload_rel = f'releases/{rel_dir.name}/payload/{row["path"]}'
                    actual_sha = verified.get(payload_rel)
                    if actual_sha is None:
                        raise ValueError('manifest references an uncopied payload: ' + payload_rel)
                    if actual_sha != wanted_sha:
                        raise ValueError('cold release manifest SHA-256 mismatch: ' + payload_rel)


@_serialize_publication
def move_to_cold(kind, slug, *, share_root=Path('/data/share'), cold_root=Path('/data/share_cold'),
                 owner=None, request_ledger_sync=False, sync_ledger_url=None,
                 verify_mcp=None, dry_run=False, max_files=100000):
    if kind not in ROOTS:
        raise ValueError('kind must be dataset, model or bench')
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError('invalid asset slug: ' + str(slug))
    if max_files <= 0:
        raise ValueError('--max-files must be positive')
    if verify_mcp is not None:
        _validate_loopback_mcp(verify_mcp)
    if sync_ledger_url is not None:
        _validate_loopback_sync_url(sync_ledger_url)

    checker = _load_asset_check()
    hot_real = _resolve_base_root(share_root, cold_root, 'hot')
    cold_real = _resolve_base_root(share_root, cold_root, 'cold')
    if hot_real == cold_real:
        raise ValueError('cold root must be distinct from hot share root')
    src_lib = hot_real / ROOTS[kind]
    dst_lib = cold_real / ROOTS[kind]
    for d in (src_lib, dst_lib):
        if d.is_symlink() or not d.is_dir():
            raise ValueError('library root must be a real existing directory: ' + str(d))
    src_dir = src_lib / slug
    dst_dir = dst_lib / slug
    if src_dir.is_symlink() or not src_dir.is_dir():
        raise FileNotFoundError('published hot asset directory not found: ' + str(src_dir))
    if os.path.lexists(dst_dir):
        raise FileExistsError('cold target already exists; refusing to overwrite: ' + str(dst_dir))

    original = _source_tree_state(src_dir, max_files)
    src_check = checker.check(src_dir, kind, max_files=max_files)
    if src_check['issues']:
        raise ValueError('hot asset failed check before migration: ' + '; '.join(src_check['issues']))
    raw_card = json.loads(checker.load_small(src_dir / 'sounex-asset.json', 32768), object_pairs_hook=_unique_pairs)
    new_card = {k: v for k, v in raw_card.items() if k != 'ledger_sync'}
    if owner is not None:
        new_card['owner'] = checker._validated_owner({'owner': owner})
    else:
        existing_owner = checker._validated_owner(raw_card)
        if existing_owner:
            new_card['owner'] = existing_owner
    new_card['storage_tier'] = 'cold'
    if sync_ledger_url is not None and not new_card.get('owner'):
        raise ValueError('--owner (or existing owner in sounex-asset.json) is required when using --sync-ledger-url')

    version = new_card['version']
    asset_id = f'sounex:{kind}:{slug}'
    catalog_id = f'shared-{kind}-' + hashlib.sha256(slug.encode('utf-8')).hexdigest()[:24]
    should_sign = bool(request_ledger_sync or sync_ledger_url or raw_card.get('ledger_sync'))

    if dry_run:
        return {
            'schema': 'sounex.asset-publish.v1',
            'status': 'dry_run',
            'action': 'move_to_cold',
            'asset_id': asset_id,
            'catalog_id': catalog_id,
            'kind': kind,
            'slug': slug,
            'version': version,
            'storage_tier': 'cold',
            'owner': new_card.get('owner'),
            'source': str(src_dir),
            'target': str(dst_dir),
            'files': {'state': 'dry_run', 'count': src_check['files'], 'logical_bytes': src_check['logical_bytes']},
            'index': {'state': 'not_checked'},
            'ledger': {'state': 'would_sync' if sync_ledger_url else ('would_request' if should_sign else 'not_requested')},
        }

    staging = dst_lib / f'.moving-{slug}-{uuid.uuid4().hex[:12]}'
    staging.mkdir(mode=0o700)
    try:
        copied_digests = _copy_tree_safe(src_dir, staging, max_files=max_files)
        card_text = json.dumps(new_card, ensure_ascii=False, indent=2) + '\n'
        if len(card_text.encode('utf-8')) > 32768:
            raise ValueError('metadata exceeds 32 KiB size limit')
        _atomic_write_text(staging / 'sounex-asset.json', card_text, mode=0o644)
        readme_path = staging / 'README.md'
        prev_readme = readme_path.read_text(encoding='utf-8') if readme_path.is_file() else _render_readme(new_card)
        stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        note = f'- 迁移记录：{stamp} 由热盘（{src_dir}）迁至冷盘（{dst_dir}）'
        updated_readme = prev_readme.rstrip('\n') + '\n' + note + '\n'
        if new_card.get('owner') and ('负责人：' not in updated_readme):
            updated_readme = updated_readme + f"- 负责人：{new_card['owner']}\n"
        _atomic_write_text(readme_path, updated_readme, mode=0o644)
        staged_check = checker.check(staging, kind, max_files=max_files)
        if staged_check['issues']:
            raise ValueError('staged cold asset_check failed: ' + '; '.join(staged_check['issues']))
        if _source_tree_state(src_dir, max_files) != original:
            raise ValueError('hot source changed during copy')
        if os.path.lexists(dst_dir):
            raise FileExistsError('cold target appeared concurrently; refusing to overwrite: ' + str(dst_dir))
        os.chmod(staging, 0o755)
        os.rename(staging, dst_dir)
    finally:
        if staging.exists() or staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)

    backup_dir = src_lib / f'.migration-backup-{slug}-{uuid.uuid4().hex[:12]}'
    src_backup = backup_dir / 'original'
    backup_created = False
    src_moved = False
    linked = False
    ledger_state = {'state': 'not_requested', 'record_id': None, 'verified_at': None, 'error': None}
    signed_digest = None
    try:
        final_check = checker.check(dst_dir, kind, max_files=max_files)
        if final_check['issues']:
            raise ValueError('post-move asset_check failed: ' + '; '.join(final_check['issues']))
        _verify_cold_copy_digests(dst_dir, copied_digests, checker)
        if _source_tree_state(src_dir, max_files) != original:
            raise ValueError('hot source changed during migration')
        # Restrict the wrapper, leaving original file and directory modes intact.
        backup_dir.mkdir(mode=0o700)
        backup_created = True
        if os.name == 'posix' and backup_dir.stat().st_mode & 0o077:
            raise PermissionError('backup directory is not private: ' + str(backup_dir))
        os.rename(src_dir, src_backup)
        src_moved = True
        if not _matches_after_rename(original, _source_tree_state(src_backup, max_files)):
            raise ValueError('hot source changed during cutover')
        # Create without replacement so a concurrently recreated path always wins.
        src_dir.symlink_to(dst_dir, target_is_directory=True)
        linked = True
        if not src_dir.is_symlink() or not src_dir.samefile(dst_dir):
            raise OSError('could not verify the hot compatibility link')
        if should_sign:
            req = checker.request_ledger(dst_dir, kind, final_check, share_root=cold_real, storage_tier='cold')
            ledger_state = {'state': req['state'], 'record_id': None, 'verified_at': None, 'error': None}
            signed_digest = _read_signed_digest(dst_dir, checker)
    except BaseException:
        if src_moved:
            if linked and src_dir.is_symlink() and src_dir.readlink() == dst_dir:
                # Do not unlink a public path that another writer could have replaced.
                rejected = backup_dir / 'rejected-link'
                os.rename(src_dir, rejected)
                if not rejected.is_symlink() or rejected.readlink() != dst_dir:
                    raise OSError(f'hot path changed, retained both entries inside {backup_dir}')
                rejected.unlink()
            if os.path.lexists(src_dir):
                raise OSError(f'cutover needs review, retained source at {src_backup} and cold copy at {dst_dir}')
            os.rename(src_backup, src_dir)
        # Cold data has been visible. Quarantine it instead of deleting concurrent edits.
        failed = dst_lib / f'.failed-cold-{slug}-{uuid.uuid4().hex[:12]}'
        os.rename(dst_dir, failed)
        if backup_created:
            backup_dir.rmdir()
        raise

    if sync_ledger_url:
        ledger_state = sync_ledger_now(
            sync_ledger_url, kind, slug, storage_tier='cold', owner=new_card.get('owner'),
            expected_version=version, metadata_sha256=signed_digest,
        )
    index_state = {'state': 'not_checked', 'catalog_id': catalog_id}
    if verify_mcp:
        obs = verify_mcp_catalog(verify_mcp, kind, slug, new_card['title'], version, requested=should_sign)
        index_state = obs['index']
        if obs['ledger'] is not None and not sync_ledger_url:
            ledger_state = obs['ledger']

    overall_status = 'partial' if (sync_ledger_url and ledger_state.get('state') != 'synced') else 'published'
    return {
        'schema': 'sounex.asset-publish.v1',
        'status': overall_status,
        'action': 'move_to_cold',
        'asset_id': asset_id,
        'catalog_id': catalog_id,
        'kind': kind,
        'slug': slug,
        'version': version,
        'storage_tier': 'cold',
        'owner': new_card.get('owner'),
        'source': str(src_dir),
        'target': str(dst_dir),
        'files': {
            'state': 'published',
            'source_backup': str(src_backup),
            'compatibility_link': str(src_dir),
            'count': final_check['files'],
            'logical_bytes': final_check['logical_bytes'],
            'manifest': str(dst_dir / 'releases' / version / 'manifest.jsonl'),
        },
        'index': index_state,
        'ledger': ledger_state,
    }


@_serialize_publication
def update_meta(kind, slug, *, meta_path=None, share_root=Path('/data/share'),
                cold_root=Path('/data/share_cold'), storage_tier='hot', owner=None,
                request_ledger_sync=False, sync_ledger_url=None, verify_mcp=None,
                dry_run=False, max_files=100000):
    if kind not in ROOTS:
        raise ValueError('kind must be dataset, model or bench')
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError('invalid asset slug: ' + str(slug))
    if storage_tier not in ('hot', 'cold'):
        raise ValueError('storage_tier must be hot or cold')
    if meta_path is None and owner is None:
        raise ValueError('--update-meta requires --meta and/or --owner')
    if verify_mcp is not None:
        _validate_loopback_mcp(verify_mcp)
    if sync_ledger_url is not None:
        _validate_loopback_sync_url(sync_ledger_url)

    checker = _load_asset_check()
    base_real = _resolve_base_root(share_root, cold_root, storage_tier)
    lib_dir = base_real / ROOTS[kind]
    if lib_dir.is_symlink() or not lib_dir.is_dir():
        raise ValueError('library root must be a real existing directory: ' + str(lib_dir))
    target_dir = lib_dir / slug
    if target_dir.is_symlink() or not target_dir.is_dir():
        raise FileNotFoundError('published asset directory not found: ' + str(target_dir))
    meta_file = target_dir / 'sounex-asset.json'
    if meta_file.is_symlink() or not meta_file.is_file():
        raise FileNotFoundError('sounex-asset.json not found: ' + str(meta_file))

    prev_card_text = checker.load_small(meta_file, 32768)
    existing_card = json.loads(prev_card_text, object_pairs_hook=_unique_pairs)
    if existing_card.get('kind') != kind:
        raise ValueError('existing asset kind mismatch')
    if meta_path is not None:
        new_card = load_meta(meta_path, kind, checker, owner=owner, storage_tier=storage_tier)
        if new_card['version'] != existing_card.get('version'):
            raise ValueError('--update-meta cannot change version; use --update-version for a new release')
        if not new_card.get('owner') and existing_card.get('owner'):
            preserved = checker._validated_owner(existing_card)
            if preserved:
                new_card['owner'] = preserved
    else:
        new_card = {k: v for k, v in existing_card.items() if k != 'ledger_sync'}
        new_card['owner'] = checker._validated_owner({'owner': owner})
        if storage_tier == 'cold':
            new_card['storage_tier'] = 'cold'
    if sync_ledger_url is not None and not new_card.get('owner'):
        raise ValueError('--owner (or owner in meta JSON) is required when using --sync-ledger-url')

    version = new_card['version']
    asset_id = f'sounex:{kind}:{slug}'
    catalog_id = f'shared-{kind}-' + hashlib.sha256(slug.encode('utf-8')).hexdigest()[:24]
    should_sign = bool(request_ledger_sync or sync_ledger_url or existing_card.get('ledger_sync'))

    if dry_run:
        return {
            'schema': 'sounex.asset-publish.v1',
            'status': 'dry_run',
            'action': 'update_meta',
            'asset_id': asset_id,
            'catalog_id': catalog_id,
            'kind': kind,
            'slug': slug,
            'version': version,
            'storage_tier': storage_tier,
            'owner': new_card.get('owner'),
            'target': str(target_dir),
            'files': {'state': 'dry_run'},
            'index': {'state': 'not_checked'},
            'ledger': {'state': 'would_sync' if sync_ledger_url else ('would_request' if should_sign else 'not_requested')},
        }

    card_text = json.dumps(new_card, ensure_ascii=False, indent=2) + '\n'
    if len(card_text.encode('utf-8')) > 32768:
        raise ValueError('metadata exceeds 32 KiB size limit')
    readme_dst = target_dir / 'README.md'
    if readme_dst.is_symlink():
        raise ValueError('existing README.md must not be a symlink')
    prev_readme = readme_dst.read_text(encoding='utf-8') if readme_dst.is_file() else None
    readme_changed = False
    signed_digest = None
    try:
        _atomic_write_text(meta_file, card_text, mode=0o644)
        if prev_readme is None:
            _atomic_write_text(readme_dst, _render_readme(new_card), mode=0o644)
            readme_changed = True
        elif new_card.get('owner') and new_card['owner'] not in prev_readme:
            _atomic_write_text(readme_dst, prev_readme.rstrip('\n') + f"\n- 负责人：{new_card['owner']}\n", mode=0o644)
            readme_changed = True
        final_check = checker.check(target_dir, kind, max_files=max_files)
        if final_check['issues']:
            raise ValueError('updated metadata failed asset_check: ' + '; '.join(final_check['issues']))
        ledger_state = {'state': 'not_requested', 'record_id': None, 'verified_at': None, 'error': None}
        if should_sign:
            req = checker.request_ledger(target_dir, kind, final_check, share_root=base_real, storage_tier=storage_tier)
            ledger_state = {'state': req['state'], 'record_id': None, 'verified_at': None, 'error': None}
            signed_digest = _read_signed_digest(target_dir, checker)
    except BaseException:
        try:
            _atomic_write_text(meta_file, prev_card_text, mode=0o644)
        except OSError:
            pass
        if readme_changed:
            if prev_readme is not None:
                try:
                    _atomic_write_text(readme_dst, prev_readme, mode=0o644)
                except OSError:
                    pass
            else:
                readme_dst.unlink(missing_ok=True)
        raise

    if sync_ledger_url:
        ledger_state = sync_ledger_now(
            sync_ledger_url, kind, slug, storage_tier=storage_tier, owner=new_card.get('owner'),
            expected_version=version, metadata_sha256=signed_digest,
        )
    index_state = {'state': 'not_checked', 'catalog_id': catalog_id}
    if verify_mcp:
        obs = verify_mcp_catalog(verify_mcp, kind, slug, new_card['title'], version, requested=should_sign)
        index_state = obs['index']
        if obs['ledger'] is not None and not sync_ledger_url:
            ledger_state = obs['ledger']

    overall_status = 'partial' if (sync_ledger_url and ledger_state.get('state') != 'synced') else 'published'
    return {
        'schema': 'sounex.asset-publish.v1',
        'status': overall_status,
        'action': 'update_meta',
        'asset_id': asset_id,
        'catalog_id': catalog_id,
        'kind': kind,
        'slug': slug,
        'version': version,
        'storage_tier': storage_tier,
        'owner': new_card.get('owner'),
        'target': str(target_dir),
        'files': {
            'state': 'published',
            'count': final_check['files'],
            'logical_bytes': final_check['logical_bytes'],
            'manifest': str(target_dir / 'releases' / version / 'manifest.jsonl'),
        },
        'index': index_state,
        'ledger': ledger_state,
    }


def _root_readme_template():
    ref = Path(__file__).resolve().parent.parent / 'references' / 'share-root-readme.md'
    if ref.is_file() and not ref.is_symlink():
        return ref.read_text(encoding='utf-8')
    return (
        '# Sounex 共享资源库目录规范\n\n'
        '请通过 asset_publish.py 原子发布资源并维护 sounex-asset.json、README.md 与 releases/<version>/manifest.jsonl；\n'
        '禁止覆写历史版本或手工裸迁至冷盘。\n'
    )


def ensure_root_readme(*, share_root=Path('/data/share'), cold_root=None,
                       kinds=None, force=False, dry_run=False):
    selected = list(kinds) if kinds else list(ROOTS.keys())
    for k in selected:
        if k not in ROOTS:
            raise ValueError('invalid kind: ' + str(k))
    content = _root_readme_template()
    bases = [('hot', Path(share_root))]
    if cold_root is not None and Path(cold_root).exists():
        bases.append(('cold', Path(cold_root)))
    written, skipped = [], []
    for tier, base in bases:
        _reject_user_symlinks(base)
        if not base.is_dir():
            raise ValueError('root directory does not exist: ' + str(base))
        base_real = base.resolve(strict=True)
        for kind in selected:
            lib_dir = base_real / ROOTS[kind]
            if lib_dir.is_symlink():
                raise ValueError('library root must not be a symlink: ' + str(lib_dir))
            if not lib_dir.is_dir():
                if tier == 'cold':
                    continue
                raise ValueError('library root directory does not exist: ' + str(lib_dir))
            target = lib_dir / 'README.md'
            if target.is_symlink():
                raise ValueError('README.md must not be a symlink: ' + str(target))
            if target.is_file() and target.stat().st_size > 0 and not force:
                skipped.append(str(target))
                continue
            if not dry_run:
                _atomic_write_text(target, content, mode=0o644)
            written.append(str(target))
    return {
        'schema': 'sounex.asset-publish.v1',
        'status': 'dry_run' if dry_run else 'ok',
        'action': 'ensure_root_readme',
        'written': written,
        'skipped': skipped,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--kind', choices=('dataset', 'model', 'bench'))
    p.add_argument('--slug')
    p.add_argument('--source-dir', type=Path)
    p.add_argument('--meta', type=Path)
    p.add_argument('--owner', default=None,
                   help='资源负责人（写入 sounex-asset.json 与 README.md；使用 --sync-ledger-url 时必填）')
    p.add_argument('--storage-tier', choices=('hot', 'cold'), default='hot',
                   help='发布或更新目标层级：hot（--share-root）或 cold（--cold-root）')
    p.add_argument('--share-root', type=Path, default=Path('/data/share'))
    p.add_argument('--cold-root', type=Path, default=Path('/data/share_cold'))
    p.add_argument('--update-version', action='store_true',
                   help='向已有资源目录新增 releases/<version>，不覆写历史版本')
    p.add_argument('--move-to-cold', action='store_true',
                   help='将已停止写入的热盘资源迁至冷盘，保留旧入口和热盘备份，更新资料卡与 README')
    p.add_argument('--update-meta', action='store_true',
                   help='在不改动 releases/ 的前提下原子更新 sounex-asset.json / 负责人并同步')
    p.add_argument('--ensure-root-readme', action='store_true',
                   help='向 datasets/models/bench 根目录写入统一规范 README.md（已有非空文件默认跳过）')
    p.add_argument('--force-root-readme', action='store_true',
                   help='与 --ensure-root-readme 配合，强制覆盖已有根目录 README.md')
    p.add_argument('--request-ledger-sync', action='store_true',
                   help='发布并核验通过后签发 ledger_sync 请求标记，由内置 Agent 回写飞书')
    p.add_argument('--sync-ledger-url', default=None,
                   help='本机回环同步地址（默认推荐 101/47 统一的 http://127.0.0.1:8772/internal/asset-ledger/sync，也兼容本机门户端口），发布/变更后立即同步飞书台账')
    p.add_argument('--verify-mcp', default=None,
                   help='可选回环 MCP 地址（如 http://127.0.0.1:8772/mcp）查询目录索引与台账三态回执')
    p.add_argument('--dry-run', action='store_true',
                   help='仅执行全量校验与计划统计，不创建暂存目录或写入任何文件')
    p.add_argument('--max-files', type=int, default=100000)
    args = p.parse_args(argv)
    modes = sum(bool(flag) for flag in (args.update_version, args.move_to_cold, args.update_meta, args.ensure_root_readme))
    if modes > 1:
        print(json.dumps({'schema': 'sounex.asset-publish.v1', 'status': 'error',
                          'error': 'choose at most one of --update-version, --move-to-cold, --update-meta, --ensure-root-readme'},
                         ensure_ascii=False))
        return 2
    try:
        if args.ensure_root_readme:
            result = ensure_root_readme(
                share_root=args.share_root,
                cold_root=args.cold_root,
                kinds=[args.kind] if args.kind else None,
                force=args.force_root_readme,
                dry_run=args.dry_run,
            )
        elif args.move_to_cold:
            if not args.kind or not args.slug:
                raise ValueError('--move-to-cold requires --kind and --slug')
            result = move_to_cold(
                args.kind,
                args.slug,
                share_root=args.share_root,
                cold_root=args.cold_root,
                owner=args.owner,
                request_ledger_sync=args.request_ledger_sync,
                sync_ledger_url=args.sync_ledger_url,
                verify_mcp=args.verify_mcp,
                dry_run=args.dry_run,
                max_files=args.max_files,
            )
        elif args.update_meta:
            if not args.kind or not args.slug:
                raise ValueError('--update-meta requires --kind and --slug')
            result = update_meta(
                args.kind,
                args.slug,
                meta_path=args.meta,
                share_root=args.share_root,
                cold_root=args.cold_root,
                storage_tier=args.storage_tier,
                owner=args.owner,
                request_ledger_sync=args.request_ledger_sync,
                sync_ledger_url=args.sync_ledger_url,
                verify_mcp=args.verify_mcp,
                dry_run=args.dry_run,
                max_files=args.max_files,
            )
        else:
            if not args.kind or not args.slug or not args.source_dir or not args.meta:
                raise ValueError('publish requires --kind, --slug, --source-dir and --meta')
            result = publish(
                args.kind,
                args.slug,
                args.source_dir,
                args.meta,
                share_root=args.share_root,
                cold_root=args.cold_root,
                storage_tier=args.storage_tier,
                owner=args.owner,
                update_version=args.update_version,
                request_ledger_sync=args.request_ledger_sync,
                sync_ledger_url=args.sync_ledger_url,
                verify_mcp=args.verify_mcp,
                dry_run=args.dry_run,
                max_files=args.max_files,
            )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'schema': 'sounex.asset-publish.v1', 'status': 'error', 'error': str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get('status') == 'partial' else 0


if __name__ == '__main__':
    raise SystemExit(main())
