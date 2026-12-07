"""Shared Linux group and ACL checks for team-visible research collectors."""
import errno
from functools import lru_cache
import grp
import json
import os
from pathlib import Path
import pwd
import re
import stat
import struct


@lru_cache(maxsize=1)
def _readers_gid():
    try:
        return grp.getgrnam('ml-readers').gr_gid
    except KeyError:
        return None


@lru_cache(maxsize=8)
def _member_groups(gid):
    if gid is None:
        return {}
    try:
        group = grp.getgrgid(gid)
        names = set(group.gr_mem) | {p.pw_name for p in pwd.getpwall() if p.pw_gid == gid}
        members = [pwd.getpwnam(name) for name in names]
        return {p.pw_uid: frozenset(os.getgrouplist(p.pw_name, p.pw_gid)) for p in members}
    except (KeyError, OSError):
        return None


def team_readable(info, path_or_fd, needed):
    """Check the shared grant and effective POSIX access for every lab account."""
    gid = _readers_gid()
    if isinstance(path_or_fd, int):
        args, kwargs = (path_or_fd, 'system.posix_acl_access'), {}
    else:
        args, kwargs = (path_or_fd, 'system.posix_acl_access'), {'follow_symlinks': False}
    try:
        acl = os.getxattr(*args, **kwargs)
    except OSError as exc:
        if exc.errno not in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP):
            return False
        acl = None
    owner = (info.st_mode >> 6) & 7
    owning_group = (info.st_mode >> 3) & 7
    other = info.st_mode & 7
    named_user, named_group = {}, {}
    mask = 7
    if acl is not None:
        if len(acl) < 4 or int.from_bytes(acl[:4], 'little') != 2 or (len(acl)-4) % 8:
            return False
        entries = list(struct.iter_unpack('<HHI', acl[4:]))
        base = {tag: perm for tag,perm,_ in entries if tag in (1,4,16,32)}
        if not {1,4,32} <= set(base):
            return False
        owner, owning_group, other, mask = base[1], base[4], base[32], base.get(16,7)
        named_user = {ident: perm for tag,perm,ident in entries if tag == 2}
        named_group = {ident: perm for tag,perm,ident in entries if tag == 8}
        if (named_user or named_group) and 16 not in base:
            return False
    if acl is None and (owner & owning_group & other & needed) == needed:
        return True
    groups = [(info.st_gid, owning_group), *named_group.items()]
    common = [perm & mask for group, perm in groups if group == gid] or [other]
    if not any((perm & needed) == needed for perm in common):
        return False
    # A restrictive named user overrides all groups, and a matching supplementary
    # group overrides "other". A broad ACL mask by itself grants no access.
    members = _member_groups(gid)
    if members is None:
        return False
    if gid is None and any((perm & mask & needed) != needed for perm in named_user.values()):
        return False
    for uid, memberships in members.items():
        if uid == getattr(info, 'st_uid', None):
            access = owner
        elif uid in named_user:
            access = named_user[uid] & mask
        else:
            matches = [perm & mask for group, perm in groups if group in memberships]
            if matches:
                if not any((perm & needed) == needed for perm in matches):
                    return False
                continue
            access = other
        if access & needed != needed:
            return False
    return True


_PERSONAL = re.compile(r'(?:^|[-_. ])(?:private|personal|restricted|sensitive|backups?|bak|credentials?|secrets?|'
                       r'(?:agent|codex|claude|cursor|kimi)[-_ ]?(?:cache|state|history|sessions?)|'
                       r'chat[-_ ]?(?:history|logs?|sessions?)|conversations?|rollouts?)'
                       r'(?:$|[-_. ])|备份|私有|私人|个人缓存|个人对话|受限|保密|凭据', re.I)
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def team_name(name):
    return (not name.startswith('.') and name.casefold() not in {'agents','codex','claude','cursor','kimi','profiles'}
            and not _PERSONAL.search(name))


def lab_accounts():
    try:
        group = grp.getgrnam('ml-readers')
    except KeyError:
        return {}
    return {p.pw_name: p.pw_uid for p in pwd.getpwall()
            if (p.pw_gid == group.gr_gid or p.pw_name in group.gr_mem)
            and p.pw_uid >= 1000 and p.pw_name != 'rmp' and re.fullmatch(r'[a-z_][a-z0-9_.-]{0,31}',p.pw_name)
            and Path(p.pw_shell).name not in ('false','nologin')}


def shared_directory(fd):
    directory = os.fstat(fd)
    if not team_readable(directory, fd, 5):
        return False
    try:
        entry = os.stat('sounex-project.json', dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not stat.S_ISREG(entry.st_mode) or entry.st_uid != directory.st_uid or entry.st_size > 4096:
        return False
    path = f'/proc/self/fd/{fd}/sounex-project.json'
    if not team_readable(entry, path, 4):
        return False
    try:
        with os.fdopen(os.open('sounex-project.json', os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK, dir_fd=fd),'rb') as src:
            check = os.fstat(src.fileno())
            if (check.st_ino,check.st_dev,check.st_ctime_ns) != (entry.st_ino,entry.st_dev,entry.st_ctime_ns):
                return False
            value = json.loads(src.read(4097))
            return isinstance(value, dict) and value.get('visibility') == 'team'
    except (OSError, UnicodeError, ValueError):
        return False


def open_team_root(path):
    """Reject links at every component and private boundaries from the account's first project directory."""
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise PermissionError('无效项目路径')
    first = len(path.parts)-1
    check_ancestors = False
    for base in (Path('/data/users'), Path('/data/share/public')):
        if path == base or base in path.parents:
            relative = path.relative_to(base).parts
            if len(relative) < 2 or relative[0] not in lab_accounts():
                raise PermissionError('不在实验室成员的项目范围')
            first = len(base.parts) + 1
            check_ancestors = True
            break
    else:
        if path.parts[1:2] in (('data',),('home',),('root',)):
            raise PermissionError('不在已授权团队项目范围')
    fd = os.open('/', _DIR_FLAGS)
    try:
        if check_ancestors and not team_readable(os.fstat(fd), fd, 1):
            raise PermissionError('团队无法穿越该目录')
        for index, name in enumerate(path.parts[1:],1):
            if index >= first and not team_name(name):
                raise PermissionError('受限项目目录')
            nxt = os.open(name, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nxt
            if check_ancestors and index < first and not team_readable(os.fstat(fd),fd,1):
                raise PermissionError('团队无法穿越该目录')
            if index >= first and not shared_directory(fd):
                raise PermissionError('目录未对团队开放')
        return fd
    except BaseException:
        os.close(fd)
        raise


def open_team_file(parent_fd, name):
    if not team_name(name) or '/' in name:
        raise PermissionError('受限文件')
    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    path = f'/proc/self/fd/{parent_fd}/{name}'
    if not stat.S_ISREG(info.st_mode) or not team_readable(info, path, 4):
        raise PermissionError('文件未对团队开放')
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    checked = os.fstat(fd)
    if ((checked.st_dev,checked.st_ino,checked.st_ctime_ns) != (info.st_dev,info.st_ino,info.st_ctime_ns)
            or not team_readable(checked,fd,4)):
        os.close(fd)
        raise PermissionError('文件权限发生变化')
    return fd
