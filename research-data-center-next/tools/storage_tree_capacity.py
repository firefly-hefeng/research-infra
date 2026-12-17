"""Isolated administrator reader. The only request is a locally pinned root ID.
No shared Python imports, paths from clients, data-file opens or index writes.
"""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import socket
import stat
import sys
import time


INVENTORY = '/etc/research-storage-capacity.json'
DEPTH = 3
FLAGS = os.O_NOFOLLOW | os.O_DIRECTORY
TYPES = {'/data': ('xfs', 'ext4'), '/data/share': ('nfs', 'nfs4'),
         '/data/share_cold': ('fuse.ossfs', 'fuse.ossfs2')}


def require(ok):
    if not ok:
        raise ValueError('Invalid storage scope or identity')


def allowed(node, path):
    if node not in ('101', '47'):
        return False
    member = r'(?!root$|rmp$)[a-z][a-z0-9_-]{0,63}'
    return bool(re.fullmatch('/data/users/' + member, path) or (node == '101' and (
        re.fullmatch(r'/data/share(?:_cold)?/public/' + member, path)
        or re.fullmatch(r'/data/share(?:_cold)?/(datasets|models)', path)
        or re.fullmatch(r'/data/share_cold/public/rmp/(library|storage-relief)-[0-9]{8}(-v[0-9]+)?', path))))


def root_for(root_id):
    require(re.fullmatch('[0-9a-f]{24}', root_id))
    fd = os.open(INVENTORY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as source:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
        config = json.load(source)
    node = config['node']
    path = config['roots'][root_id]
    require(allowed(node, path) and hashlib.sha256((node+':'+path).encode()).hexdigest()[:24] == root_id)
    return path


def mount_id(fd):
    with open('/proc/self/fdinfo/%d' % fd, encoding='ascii') as src:
        for line in src:
            if line.startswith('mnt_id:'):
                return int(line.split()[1])
    raise ValueError('Missing mount identity')


def check_mount(fd, mount):
    number = mount_id(fd)
    with open('/proc/self/mountinfo', 'rb') as src:
        for line in src:
            left, right = line.split(b' - ', 1)
            fields = left.split()
            if int(fields[0]) == number:
                require(fields[4] == mount.encode() and right.split()[0].decode() in TYPES[mount])
                return number
    raise ValueError('Unexpected volume')


@contextmanager
def anchor(path):
    parts = path.split('/')[1:]
    mount = '/data' if parts[1] == 'users' else '/data/' + parts[1]
    fd = os.open('/', os.O_PATH | FLAGS)
    try:
        for i, name in enumerate(parts):
            child = os.open(name, FLAGS | (os.O_RDONLY if i == len(parts)-1 else os.O_PATH), dir_fd=fd)
            os.close(fd)
            fd = child
            if i == mount.count('/') - 1:
                number = check_mount(fd, mount)
            elif i >= mount.count('/'):
                require(mount_id(fd) == number)
        yield fd, number
    finally:
        os.close(fd)


def signature(rel, st, cold):
    # ossfs inodes are volatile. The mount/device, mode, owner, path and mtime
    # still have to match the normal account's independent directory listing.
    data = (rel, st.st_dev, None if cold else st.st_ino, st.st_uid, st.st_mode, st.st_mtime_ns)
    return hashlib.sha256(json.dumps(data, ensure_ascii=True).encode()).hexdigest()


def excluded(name):
    return name == '.storage-tree' or 'tfbs' in re.sub('[^a-z0-9]', '', name.casefold())


def measure(fd, mount, cold, emit):
    """Count bytes once per regular inode within a root. Keep only a DFS stack."""
    seen = set()
    done = 0
    last = time.monotonic()

    def walk(directory, info, rel, depth):
        nonlocal last, done
        disk = 0 if cold else info.st_blocks * 512
        size = issues = 0
        with os.scandir(directory) as entries:
            for entry in entries:
                if excluded(entry.name):
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                    if st.st_dev != info.st_dev:
                        issues += 1
                    elif stat.S_ISREG(st.st_mode):
                        if st.st_nlink > 1:
                            if st.st_ino in seen:
                                continue
                            seen.add(st.st_ino)
                        if not cold:
                            disk += st.st_blocks * 512
                        size += st.st_size
                    elif stat.S_ISDIR(st.st_mode):
                        child = os.open(entry.name, FLAGS | os.O_RDONLY, dir_fd=directory)
                        try:
                            opened = os.fstat(child)
                            if mount_id(child) != mount or not os.path.samestat(st, opened):
                                issues += 1
                                continue
                            child_rel = (rel + '/' if rel else '') + entry.name if depth < DEPTH else ''
                            used, length, errors = walk(child, opened, child_rel, depth+1)
                            disk += used
                            size += length
                            issues += errors
                        finally:
                            os.close(child)
                except (OSError, RecursionError):
                    issues += 1
        done += 1
        if depth <= DEPTH:
            emit(['dir', signature(rel, info, cold), disk, size, issues])
        if time.monotonic() - last >= 15:
            emit(['progress', done])
            last = time.monotonic()
        return disk, size, issues

    return walk(fd, os.fstat(fd), '', 0)


def serve(channel):
    channel.settimeout(10)
    with channel.makefile('rb') as stream:
        raw = stream.readline(26)
        require(len(raw) == 25 and raw.endswith(b'\n'))
        path = root_for(raw[:-1].decode('ascii'))
    channel.settimeout(60)
    cold = path.startswith('/data/share_cold/')

    def emit(record):
        channel.sendall(json.dumps(record).encode('ascii') + b'\n')

    with anchor(path) as (fd, number):
        before = signature('', os.fstat(fd), cold)
        measure(fd, number, cold, emit)
        with anchor(path) as (again, final_number):
            require(number == final_number and signature('', os.fstat(again), cold) == before)
    emit(['end', before])


if __name__ == '__main__':
    try:
        require(os.geteuid() == 0)
        with socket.socket(fileno=0) as channel:
            serve(channel)
    except Exception:
        # Do not log paths, inaccessible names or exceptions from the mount.
        sys.exit(1)
