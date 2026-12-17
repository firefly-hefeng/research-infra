"""Find runnable projects in members' public spaces and explicitly shared local projects."""
from collections import defaultdict
from hashlib import sha256
import json
from itertools import islice
import os
from pathlib import Path
import re
import stat

from .experiment_collector import open_root
from .team_access import lab_accounts, shared_directory, team_readable


PUBLIC = Path('/data/share/public')
LOCAL = Path('/data/users')
CONTAINERS = {'projects', 'repos', 'workspaces', 'experiments'}
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
LABEL = re.compile(r'[\w. +()（）-]{1,100}\Z')
EXP_BINDING_FILE = '.sounex-project.json'
EXP_BINDING_SCHEMA = 'sounex.exp-binding.v1'
MAX_EXP_BINDING_BYTES = 16384
RECORD_ID_RE = re.compile(r'rec[A-Za-z0-9]{1,64}\Z')


def account_id(login, uid):
    # Account renames and UID reuse each create a distinct immutable source identity.
    readable = login.replace('.', '-')
    key = f'linux-{readable}-{uid}'
    if len(key) <= 32 and readable == login:
        return key
    return 'linux-' + sha256(f'{login}\0{uid}'.encode()).hexdigest()[:24]


def accounts(rows):
    owners = defaultdict(set)
    for row in rows:
        p = Path(row['path'])
        for base in (PUBLIC, LOCAL):
            if base in p.parents and len(p.relative_to(base).parts) >= 2:
                owners[p.relative_to(base).parts[0]].add(row['member_id'])
    return {a: next(iter(ids)) for a, ids in owners.items() if len(ids) == 1}


def candidate_id(node, path):
    source = 'shared' if PUBLIC in path.parents else node
    return 'auto-' + sha256(f'{source}\0{path}'.encode()).hexdigest()[:22]


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def _parse_exp_binding_bytes(raw):
    if len(raw) > MAX_EXP_BINDING_BYTES:
        return None
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get('schema') != EXP_BINDING_SCHEMA:
        return None
    pid = data.get('project_id')
    mid = data.get('member_id')
    rid = data.get('feishu_record_id')
    created = data.get('created_at')
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        return None
    if not isinstance(mid, str) or not ID.fullmatch(mid):
        return None
    if rid is not None and rid != '':
        if not isinstance(rid, str) or not RECORD_ID_RE.fullmatch(rid):
            return None
    else:
        rid = None
    if created is not None:
        if not isinstance(created, str) or len(created) > 64 or any(ord(c) < 32 for c in created):
            return None
    return {'schema': EXP_BINDING_SCHEMA, 'project_id': pid, 'member_id': mid, 'feishu_record_id': rid}


def read_exp_binding_fd(dir_fd, *, expected_uid=None):
    """Safely read .sounex-project.json from an already-opened directory FD.

    Rejects symlinks, non-regular files, wrong owners (when expected_uid is set),
    oversized files (>16 KiB), and malformed JSON/schema by returning None.
    """
    try:
        handle = os.open(EXP_BINDING_FILE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=dir_fd)
    except OSError:
        return None
    with os.fdopen(handle, 'rb') as src:
        try:
            info = os.fstat(handle)
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_EXP_BINDING_BYTES:
            return None
        if expected_uid is not None and info.st_uid != expected_uid:
            return None
        try:
            raw = src.read(MAX_EXP_BINDING_BYTES + 1)
        except OSError:
            return None
    return _parse_exp_binding_bytes(raw)


def read_exp_binding(directory, *, expected_member_id=None, expected_uid=None):
    """Read a local binding owned by the expected UID or the opened directory's owner."""
    if not directory:
        return None
    try:
        path = Path(directory)
        if path.is_symlink():
            return None
        dir_fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if expected_uid is None:
            expected_uid = os.fstat(dir_fd).st_uid
        binding = read_exp_binding_fd(dir_fd, expected_uid=expected_uid)
    finally:
        os.close(dir_fd)
    if binding is None:
        return None
    if expected_member_id is not None:
        binding = {**binding, 'member_match': binding['member_id'] == expected_member_id}
    return binding


def _marker(fd, uid):
    """Only read this bounded visibility manifest. A broken marker fails closed."""
    try:
        handle = os.open('sounex-project.json', os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        return None
    except OSError:
        return {}
    with os.fdopen(handle, 'rb') as src:
        info = os.fstat(handle)
        if info.st_uid != uid or not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            return {}
        try:
            marker = json.loads(src.read(4097))
        except (UnicodeError, ValueError):
            return {}
    return marker if isinstance(marker, dict) else {}


def find_projects(rules, node, eligible, *, public=PUBLIC, local=LOCAL):
    approved = {Path(r['path']) for r in rules if r['node'] == node or PUBLIC in Path(r['path']).parents}
    found, stats = [], defaultdict(int)
    def visit(parent, account, member, uid, shared, nested=False):
        try:
            parent_fd = open_root(parent)
        except OSError:
            stats['unavailable_accounts_or_containers'] += 1
            return
        try:
            if shared and not shared_directory(parent_fd):
                stats['unavailable_accounts_or_containers'] += 1
                return
            for name in sorted(os.listdir(parent_fd)):
                if len(found) >= 500:
                    stats['limit_reached'] = 1
                    break
                if not eligible(name) or not LABEL.fullmatch(name):
                    continue
                path = parent / name
                if any(path == root or root in path.parents or path in root.parents for root in approved):
                    # A container can hold both reviewed and new project roots.
                    if name not in CONTAINERS:
                        continue
                if not nested and name in CONTAINERS:
                    visit(path, account, member, uid, shared, True)
                    continue
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
                except OSError:
                    continue
                try:
                    info = os.fstat(fd)
                    if info.st_uid != uid or not shared_directory(fd):
                        continue
                    marker = _marker(fd, uid)
                    if marker is not None and marker.get('visibility') != 'team':
                        continue
                    binding = read_exp_binding_fd(fd, expected_uid=uid)
                    if not shared and marker is None and binding is None:
                        continue
                    if shared and marker is None and binding is None:
                        # File presence only. Do not read README, code, Git history or agent sessions.
                        markers = ('.git', 'pyproject.toml', 'Cargo.toml', 'go.mod', 'run-manifest.json')
                        def exists(item):
                            try:
                                mode = os.stat(item, dir_fd=fd, follow_symlinks=False).st_mode
                                return stat.S_ISREG(mode) or item == '.git' and stat.S_ISDIR(mode)
                            except OSError:
                                return False
                        independent = any(exists(item) for item in markers)
                        if not independent and exists('README.md'):
                            with os.scandir(fd) as stream:
                                independent = any(e.name.endswith('.py') and e.is_file(follow_symlinks=False)
                                                  for e in islice(stream, 256))
                        if not independent:
                            continue
                    raw_marker_claim = (marker or {}).get('project_id')
                    marker_claim = raw_marker_claim if isinstance(raw_marker_claim, str) and ID.fullmatch(raw_marker_claim) else ''
                    binding_claim = binding['project_id'] if binding is not None else ''
                    binding_conflict = bool(marker_claim and binding_claim and marker_claim != binding_claim)
                    if binding is not None:
                        claim = binding_claim if (not binding_conflict and binding['member_id'] == member) else ''
                    else:
                        claim = marker_claim
                    label = (marker or {}).get('name')
                    basis = 'team_manifest' if marker is not None else ('exp_binding' if binding is not None else 'public_project')
                    item = {'node': node, 'account': account, 'linux_uid': uid,
                            'source_account_id': account_id(account, uid), 'member_id': member, 'path': str(path),
                            'candidate_id': candidate_id(node, path),
                            'name': label if isinstance(label, str) and LABEL.fullmatch(label) else name,
                            'claimed_project_id': claim,
                            'basis': basis}
                    if binding is not None:
                        item['exp_binding'] = {'project_id': binding['project_id'],
                                               'member_id': binding['member_id'],
                                               'feishu_record_id': binding['feishu_record_id']}
                    if binding_conflict:
                        item['binding_conflict'] = True
                    found.append(item)
                finally:
                    os.close(fd)
                if len(found) >= 500:
                    stats['limit_reached'] = 1
                    break
        finally:
            os.close(parent_fd)
    owners = accounts(rules)
    for account, uid in sorted(lab_accounts().items()):
        member = owners.get(account) or account_id(account, uid)
        if node == '101' and len(found) < 500:
            visit(public / account, account, member, uid, True)
        if len(found) < 500:
            visit(local / account, account, member, uid, False)
    return found, dict(stats)
