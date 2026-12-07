"""Find runnable projects in members' public spaces and explicitly shared local projects."""
from collections import defaultdict
import errno
from functools import lru_cache
import grp
from hashlib import sha256
import json
from itertools import islice
import os
from pathlib import Path
import pwd
import re
import stat
import struct

from .experiment_collector import open_root


PUBLIC = Path('/data/share/public')
LOCAL = Path('/data/users')
CONTAINERS = {'projects', 'repos', 'workspaces', 'experiments'}
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
LABEL = re.compile(r'[\w. +()（）-]{1,100}\Z')


@lru_cache(maxsize=1)
def _readers_gid():
    try:
        return grp.getgrnam('ml-readers').gr_gid
    except KeyError:
        return None


def team_readable(info, path_or_fd, needed):
    """Linux mode group bits are the ACL mask, not a grant to every lab reader."""
    gid = _readers_gid()
    try:
        if isinstance(path_or_fd, int):
            acl = os.getxattr(path_or_fd, 'system.posix_acl_access')
        else:
            acl = os.getxattr(path_or_fd, 'system.posix_acl_access', follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP):
            return False
        bits = (info.st_mode >> 3) if info.st_gid == gid else info.st_mode
        return bits & needed == needed
    if len(acl) < 4 or int.from_bytes(acl[:4],'little') != 2 or (len(acl)-4) % 8:
        return False
    entries = list(struct.iter_unpack('<HHI', acl[4:]))
    mask = next((p for tag,p,_ in entries if tag == 16), 7)
    grants = [p for tag,p,ident in entries if (tag==8 and ident==gid) or (tag==4 and info.st_gid==gid)]
    bits = 0
    for grant in grants:
        bits |= grant & mask
    if not grants:
        bits = next((p for tag,p,_ in entries if tag==32),0)
    return bits & needed == needed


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
                    if info.st_uid != uid or not team_readable(info, fd, 5):
                        continue
                    marker = _marker(fd, uid)
                    if marker is not None and marker.get('visibility') != 'team':
                        continue
                    if not shared and marker is None:
                        continue
                    if shared and marker is None:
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
                    claim = (marker or {}).get('project_id')
                    label = (marker or {}).get('name')
                    found.append({'node': node, 'account': account, 'member_id': member, 'path': str(path),
                                  'candidate_id': candidate_id(node, path),
                                  'name': label if isinstance(label, str) and LABEL.fullmatch(label) else name,
                                  'claimed_project_id': claim if isinstance(claim, str) and ID.fullmatch(claim) else '',
                                  'basis': 'team_manifest' if marker is not None else 'public_project'})
                finally:
                    os.close(fd)
                if len(found) >= 500:
                    stats['limit_reached'] = 1
                    break
        finally:
            os.close(parent_fd)
    for account, member in sorted(accounts(rules).items()):
        try:
            uid = pwd.getpwnam(account).pw_uid
        except KeyError:
            continue
        if node == '101' and len(found) < 500:
            visit(public / account, account, member, uid, True)
        if len(found) < 500:
            visit(local / account, account, member, uid, False)
    return found, dict(stats)
