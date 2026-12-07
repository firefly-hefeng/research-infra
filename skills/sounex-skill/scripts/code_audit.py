#!/usr/bin/env python3
"""Read-only code inventory. Never imports project code or reads model payloads."""
import argparse
import ast
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import time
import warnings

EXCLUDED = {'node_modules', 'vendor', 'third_party', 'third-party', 'site-packages',
            '__pycache__', 'venv', 'venvs', 'env', 'envs', 'conda', 'miniconda3',
            'miniforge3', 'anaconda3', 'cache', 'caches', 'huggingface',
            'data', 'dataset', 'datasets', 'weights', 'checkpoints', 'ckpts',
            'outputs', 'output', 'logs', 'wandb', 'mlruns', 'dist', 'build',
            'tmp', 'temp', 'private', 'raw', 'audio', 'videos', 'images',
            'conda_pkgs', 'pkgs', '_external', 'external', 'dist-packages',
            'runtime_deps', 'tts_deps'}
CODE = {'.py', '.sh', '.bash'}
ARTIFACTS = {'.ckpt', '.pt', '.pth', '.safetensors', '.gguf', '.zip', '.tar', '.gz', '.whl'}


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_code(path, before, limit):
    """No symlink final component; reject replacement or modification during read."""
    fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or identity(opened) != identity(before):
            raise ValueError('changed_before_read')
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if len(raw) > limit or identity(before) != identity(after) or identity(path.lstat()) != identity(after):
        raise ValueError('changed_during_read')
    return raw


def audit(roots, max_files=100000, max_seconds=120, max_code_bytes=2*1024*1024,
          max_total_code_bytes=128*1024*1024, max_findings=1000, exclude=()):
    started = time.monotonic()
    stats, reasons, counts = Counter(), Counter(), Counter()
    findings, skipped, errors, covered, stop = [], [], [], [], []
    seen_files, seen_dirs, seen_findings = set(), set(), set()
    hashes = defaultdict(list)
    exclusions = EXCLUDED | set(exclude)

    def issue(rule, path, **detail):
        key = (rule, str(path), detail.get('line'))
        if key in seen_findings:
            return
        seen_findings.add(key)
        counts[rule] += 1
        if len(findings) < max_findings:
            findings.append(dict(rule=rule, path=str(path), **detail))

    def skip(reason, path):
        reasons[reason] += 1
        if len(skipped) < 100:
            skipped.append(dict(reason=reason, path=str(path)))

    def error(path, exc):
        stats['errors'] += 1
        if len(errors) < 100:
            errors.append(dict(path=str(path), error=type(exc).__name__))

    def limited():
        reason = ('time_budget' if time.monotonic()-started >= max_seconds else
                  'file_budget' if stats['entries'] >= max_files else
                  'code_read_budget' if stats['code_bytes_read'] >= max_total_code_bytes else None)
        if reason and reason not in stop:
            stop.append(reason)
        return bool(reason)

    for raw_root in roots:
        root = Path(raw_root).absolute()
        if limited():
            break
        # Roots must be explicit real paths. Callers can separately authorize a link target.
        if any(p.is_symlink() for p in [root] + list(root.parents)):
            skip('symlink_root', root)
            if 'root_not_scanned' not in stop:
                stop.append('root_not_scanned')
            continue
        try:
            if not root.is_dir():
                raise FileNotFoundError(str(root))
        except OSError as exc:
            error(root, exc)
            continue
        covered.append(str(root))
        for directory, dirs, files in os.walk(str(root), followlinks=False,
                                               onerror=lambda e: error(e.filename, e)):
            if limited():
                break
            parent = Path(directory)
            try:
                info = parent.lstat()
                if not stat.S_ISDIR(info.st_mode) or parent.resolve() != parent:
                    dirs[:] = []
                    skip('symlink_or_changed_directory', parent)
                    continue
                key = (info.st_dev, info.st_ino)
                if key in seen_dirs:
                    dirs[:] = []
                    skip('same_directory_identity', parent)
                    continue
                seen_dirs.add(key)
                stats['directories'] += 1
            except OSError as exc:
                dirs[:] = []
                error(parent, exc)
                continue
            for name in sorted(dirs):
                p = parent/name
                if (name.startswith('.') or name.lower() in exclusions or 'private' in name.lower()
                        or p.is_symlink() or (p/'pyvenv.cfg').exists() or (p/'conda-meta').is_dir()):
                    dirs.remove(name)
                    skip('excluded_directory_or_link', p)
            dirs.sort()
            for name in sorted(files):
                if limited():
                    break
                stats['entries'] += 1
                p = parent/name
                try:
                    info = p.lstat()
                    if not stat.S_ISREG(info.st_mode):
                        skip('nonregular_or_link', p)
                        continue
                    suffix = p.suffix.lower()
                    if suffix in ARTIFACTS and info.st_size >= 100*1024*1024:
                        issue('large_artifact_in_code_scope', p, bytes=info.st_size,
                              note='metadata_only; role and references require review')
                    if suffix not in CODE or name.startswith('.'):
                        continue
                    stats['code_files_seen'] += 1
                    if info.st_size > max_code_bytes:
                        skip('code_file_too_large', p)
                        continue
                    if stats['code_bytes_read'] + info.st_size > max_total_code_bytes:
                        stop.append('code_read_budget')
                        break
                    key = (info.st_dev, info.st_ino)
                    if key in seen_files:
                        skip('same_file_identity', p)
                        continue
                    seen_files.add(key)
                    raw = read_code(p, info, max_code_bytes)
                    stats['code_files_read'] += 1
                    stats['code_bytes_read'] += len(raw)
                    if len(raw) >= 256:
                        hashes[hashlib.sha256(raw).hexdigest()].append(str(p))
                    lines = raw.count(b'\n') + (1 if raw and not raw.endswith(b'\n') else 0)
                    if lines > 800:
                        issue('long_file', p, lines=lines, threshold=800)
                    if re.search(r'(?:[._-](?:bak|backup|copy|old)(?:[._-]?\d+)?$|副本)', p.stem, re.I):
                        issue('backup_named_code', p)
                    if suffix != '.py':
                        continue
                    try:
                        # Parser warnings can echo source lines containing private values.
                        with warnings.catch_warnings():
                            warnings.simplefilter('ignore')
                            tree = ast.parse(raw, filename=str(p))
                    except (SyntaxError, ValueError, UnicodeError, RecursionError):
                        issue('parse_failed', p, note='check with the actual project Python version')
                        continue
                    for node in ast.walk(tree):
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            end = getattr(node, 'end_lineno', None)
                            if end and end-node.lineno+1 > 120:
                                issue('long_function', p, line=node.lineno, lines=end-node.lineno+1)
                        if isinstance(node, ast.ExceptHandler) and (node.type is None or
                                all(isinstance(x, ast.Pass) for x in node.body)):
                            issue('exception_review', p, line=node.lineno)
                        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                            for child in ast.walk(node):
                                if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
                                    if child.func.attr in {'from_pretrained', 'snapshot_download', 'copytree'}:
                                        issue('load_or_copy_in_loop', p, line=child.lineno,
                                              operation=child.func.attr,
                                              note='candidate only; outer sweep or retry may be intentional')
                except (OSError, ValueError) as exc:
                    error(p, exc)
            if stop:
                break
        if stop:
            break
    duplicates = []
    for digest, paths in hashes.items():
        if len(paths) > 1:
            counts['identical_code_group'] += 1
            if len(duplicates) < max_findings:
                duplicates.append(dict(sha256=digest, paths=paths))
    return dict(schema='sounex.code-audit.v1', host=socket.gethostname(),
                observed_at=datetime.now(timezone.utc).isoformat(), roots_requested=list(map(str, roots)),
                roots_started=covered, status='incomplete' if stop or errors else 'completed_with_exclusions',
                stop_reasons=stop, elapsed_seconds=round(time.monotonic()-started, 3),
                policy=dict(excluded_directories=sorted(exclusions), symlinks='not_followed',
                            python_version=sys.version.split()[0],
                            function_end_locations_supported='end_lineno' in ast.FunctionDef._attributes,
                            max_files=max_files, max_seconds=max_seconds, max_code_bytes=max_code_bytes,
                            max_total_code_bytes=max_total_code_bytes, code_extensions=sorted(CODE),
                            payload_contents_read=False, project_code_executed=False),
                stats=dict(stats), finding_counts=dict(counts), findings=findings, duplicate_code=duplicates,
                finding_details_truncated=sum(v for k,v in counts.items() if k!='identical_code_group') > len(findings)
                    or counts['identical_code_group'] > len(duplicates),
                skip_counts=dict(reasons), skip_examples=skipped, errors=errors,
                interpretation='Review candidates, not proof of waste, correctness or permission to delete.')


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, action='append', required=True)
    p.add_argument('--max-files', type=positive, default=100000)
    p.add_argument('--max-seconds', type=positive, default=120)
    p.add_argument('--max-code-bytes', type=positive, default=2*1024*1024)
    p.add_argument('--max-total-code-bytes', type=positive, default=128*1024*1024)
    p.add_argument('--max-findings', type=positive, default=1000)
    p.add_argument('--exclude', action='append', default=[])
    args = vars(p.parse_args())
    args['roots'] = args.pop('root')
    report = audit(**args)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report['status']=='incomplete' else 0


if __name__ == '__main__':
    raise SystemExit(main())
