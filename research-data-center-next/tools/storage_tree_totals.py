"""One-shot Linux metadata totals for a reviewed list of inaccessible subtrees.

Read the complete JSON list from stdin. Emit only one path-free NDJSON result
per entry. Hard links are deduplicated *within* each independent measurement.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import stat
import sys


MOUNTS = {'/data/share': {'nfs', 'nfs4'}, '/data/share_cold': {'fuse.ossfs', 'fuse.ossfs2'}}
DIR = os.O_DIRECTORY | os.O_NOFOLLOW
FIELDS = {'root', 'relative', 'device', 'inode', 'uid', 'mode'}


def require(ok):
    if not ok:
        raise ValueError()


def permitted(name):
    name = name.casefold()
    return name not in ('rmp', 'root', '.storage-tree') and 'tfbs' not in re.sub('[^a-z0-9]', '', name)


def validate(entries):
    require(isinstance(entries, list) and len(entries) <= 1000)
    paths, identities = set(), set()
    for item in entries:
        require(isinstance(item, dict) and set(item) == FIELDS)
        root, rel = item['root'], item['relative']
        require(root in ('/data/share/datasets', '/data/share/models') or
                re.fullmatch(r'/data/share(?:_cold)?/public/[a-z][a-z0-9_-]{0,63}', root))
        path = PurePosixPath(root) / rel
        require(rel and len(rel) <= 4096 and str(path) == root + '/' + rel)
        require('..' not in path.parts and '\\' not in rel and not any(ord(c) < 32 for c in rel))
        require(all(permitted(part) for part in path.parts))
        require(all(type(item[k]) is int and item[k] >= 0 for k in FIELDS - {'root', 'relative'}))
        identity = (item['device'], item['inode'])
        require(path not in paths and identity not in identities)
        paths.add(path)
        identities.add(identity)
    require(all(not paths.intersection(path.parents) for path in paths))


def mount_id(fd):
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as stream:
        for line in stream:
            if line.startswith('mnt_id:'):
                return int(line.split()[1])
    raise ValueError()


def verify_mount(fd, mount):
    number = mount_id(fd)
    with open('/proc/self/mountinfo', 'rb') as stream:
        for line in stream:
            left, right = line.split(b' - ', 1)
            fields = left.split()
            if int(fields[0]) == number:
                require(fields[4] == mount.encode() and right.split()[0].decode() in MOUNTS[mount])
                return number
    raise ValueError()


def same_dir(before, after):
    require(stat.S_ISDIR(after.st_mode) and os.path.samestat(before, after))
    require((before.st_uid, before.st_mode, before.st_mtime_ns, before.st_ctime_ns) ==
            (after.st_uid, after.st_mode, after.st_mtime_ns, after.st_ctime_ns))


@contextmanager
def anchored(item):
    parts = (item['root'] + '/' + item['relative']).split('/')[1:]
    mount = '/data/' + parts[1]
    fd = os.open('/', DIR | os.O_PATH)
    try:
        for i, name in enumerate(parts):
            child = os.open(name, DIR | (os.O_RDONLY if i == len(parts)-1 else os.O_PATH), dir_fd=fd)
            os.close(fd)
            fd = child
            if i == 1:
                number = verify_mount(fd, mount)
                require(os.fstat(fd).st_dev == item['device'])
            elif i > 1:
                require(mount_id(fd) == number)
        st = os.fstat(fd)
        require((st.st_dev, st.st_ino, st.st_uid) == (item['device'], item['inode'], item['uid']))
        require(item['mode'] in (st.st_mode, stat.S_IMODE(st.st_mode)))
        yield fd, st, number
    finally:
        os.close(fd)


def walk(fd, initial, number, seen):
    disk, logical = initial.st_blocks * 512, 0
    with os.scandir(fd) as entries:
        for entry in entries:
            st = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                continue
            require(st.st_dev == initial.st_dev and permitted(entry.name))
            if stat.S_ISDIR(st.st_mode):
                child = os.open(entry.name, DIR | os.O_RDONLY, dir_fd=fd)
                try:
                    same_dir(st, os.fstat(child))
                    require(mount_id(child) == number)
                    used, size = walk(child, st, number, seen)
                    same_dir(st, os.stat(entry.name, dir_fd=fd, follow_symlinks=False))
                    disk += used
                    logical += size
                finally:
                    os.close(child)
            elif stat.S_ISREG(st.st_mode):
                if st.st_nlink > 1:
                    key = (st.st_dev, st.st_ino)
                    if key in seen:
                        continue
                    seen.add(key)
                disk += st.st_blocks * 512
                logical += st.st_size
    same_dir(initial, os.fstat(fd))
    return disk, logical


def measure(item):
    identifier = hashlib.sha256((item['root'] + '/' + item['relative']).encode()).hexdigest()
    try:
        with anchored(item) as (fd, initial, number):
            disk, logical = walk(fd, initial, number, set())
            with anchored(item) as (_, final, final_number):
                require(number == final_number)
                same_dir(initial, final)
        if item['root'].startswith('/data/share_cold/'):
            disk = None
        status = 'complete'
    except (OSError, ValueError, RecursionError, OverflowError):
        status, disk, logical = 'unavailable', None, None
    return dict(id=identifier, status=status, disk_bytes=disk, logical_bytes=logical,
                observed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))


class SilentParser(argparse.ArgumentParser):
    def error(self, message):
        raise SystemExit(2)


def main():
    parser = SilentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    try:
        entries = json.load(sys.stdin)
        validate(entries)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for task in as_completed([pool.submit(measure, entry) for entry in entries]):
                print(json.dumps(task.result()), flush=True)
    except Exception:
        # Never emit a traceback, an exception string or a fragment of the input.
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
