#!/usr/bin/env python3
"""Install a verified workflow release for the current account on nodes 101 and 47."""
import argparse
from contextlib import contextmanager
try:
    import fcntl
except ImportError:
    fcntl = None  # Offline verification also works outside the lab servers.
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import sys
import stat
import tempfile
import zipfile

BASE = Path(__file__).resolve().parent
SHARED = Path('/data/share/tools/sounex-skill/current')


# Bootstrap scripts must also work before the first shared release is activated.
SERVER_HOSTS = {'izuf6jc6bqdgxmhcci4k3wz': '101', 'izuf6hoqxac6cp0ymyoqkbz': '47'}
SERVER_CONFIG = Path('/etc/lab-mlflow.json')
REMOTE_HINT = '仅支持在已核验的 101 或 47 上配置。请通过本人已有 SSH 连接在目标服务器运行共享盘配置器。'


def require_server():
    if not sys.platform.startswith('linux'):
        raise ValueError(REMOTE_HINT)
    node = SERVER_HOSTS.get(socket.gethostname().casefold())
    if not node:
        raise ValueError(REMOTE_HINT)
    try:
        fd = os.open(SERVER_CONFIG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError(REMOTE_HINT)
            record = json.load(source)
    except (OSError, ValueError) as exc:
        raise ValueError(REMOTE_HINT) from exc
    if (not isinstance(record, dict) or record.get('node') != node or
            record.get('tracking_uri') != 'http://127.0.0.1:5050'):
        raise ValueError(REMOTE_HINT)
    return node


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def package(archive, expected):
    raw = archive.read_bytes()
    if len(expected) != 64 or sha(raw) != expected:
        raise ValueError('安装包 SHA-256 不匹配，未安装')
    contents = {}
    product = None
    with zipfile.ZipFile(archive) as z:
        if sum(i.file_size for i in z.infolist()) > 16 * 1024 * 1024:
            raise ValueError('安装包异常过大')
        for item in z.infolist():
            p = PurePosixPath(item.filename)
            if (any(c in item.filename for c in ('\\', ':', '\x00')) or p.is_absolute() or '..' in p.parts or len(p.parts)<2
                    or p.parts[0] not in ('research-workflow','sounex-skill','sonics-gunskill','sonics-skill','soincs-skill')
                    or str(p)!=item.filename or item.is_dir() or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError('安装包路径或文件类型无效')
            product = product or p.parts[0]
            if product != p.parts[0]:
                raise ValueError('安装包包含多个产品目录')
            name = str(PurePosixPath(*p.parts[1:]))
            if name in contents:
                raise ValueError('安装包包含重复文件')
            contents[name] = z.read(item)
    receipt = json.loads(contents['source-info.json'])
    hashes = receipt['files']
    if set(contents) - {'source-info.json'} != set(hashes) or any(sha(contents[p])!=h for p,h in hashes.items()):
        raise ValueError('安装包文件清单或摘要无效')
    manifest = json.loads(contents['manifest.json'])
    if manifest['name']!=product or manifest['schema_version']!=1:
        raise ValueError('不支持的 Skill 包')
    names = [product] + [s['skill'] for s in manifest['stages']]
    import re
    if len(names) not in {11, 13} or len(set(names))!=len(names) or any(not re.fullmatch('[a-z][a-z0-9-]+',n) for n in names):
        raise ValueError('阶段名称或数量无效')
    for name in names:
        key = 'SKILL.md' if name==product else 'stages/'+name+'/SKILL.md'
        if key not in contents:
            raise ValueError('缺少阶段 Skill: '+name)
    return contents, manifest, names


def owned_link(path, store):
    if not path.is_symlink():
        return False
    try:
        target = path.resolve()
        relative = target.relative_to(store / 'releases')
        return bool(relative.parts) and (store / 'releases' / relative.parts[0] / '.workflow-install.json').is_file()
    except (ValueError, OSError):
        return False


def shared_links(home, root, names, clients, check=False,
                 legacy_bases=('/opt/research-workflow-releases','/opt/sounex-skill-releases',
                               '/data/share/tools/sonics-gunskill/releases', '/data/share/tools/sonics-skill/releases', '/data/share/tools/soincs-skill/releases',
                               '/data/share/tools/sounex-skill/releases')):
    """Run as the member, never as root against another user's home."""
    home, root = Path(home).resolve(), Path(root)
    product = names[0]
    store = home / '.local/share' / product
    destinations = [(home/('.'+client)/'skills'/name,
                     root if name==product else root/'stages'/name)
                    for client in clients for name in names]
    def prior(path):
        if not path.is_symlink(): return False
        for old in ['research-workflow','sounex-skill','sonics-gunskill','sonics-skill','soincs-skill',product]:
            if owned_link(path,home/'.local/share'/old): return True
        resolved = path.resolve()
        for base in legacy_bases:
            try: rel = resolved.relative_to(base)
            except ValueError: continue
            # Only the exact managed stage slot, or the old product's own entry.
            parts = rel.parts
            if len(parts)<2: continue
            old = parts[1]
            if old not in ['research-workflow','sounex-skill','sonics-gunskill','sonics-skill','soincs-skill']: continue
            suffix = () if path.name==old else ('stages',path.name)
            marker = Path(base)/parts[0]/'.workflow-install.json'
            if tuple(parts[2:])==suffix and marker.is_file() and marker.stat().st_uid==0:
                return True
        return False
    def preflight():
        for path, target in destinations:
            same = path.is_symlink() and os.readlink(path)==str(target)
            if os.path.lexists(path) and not same and not prior(path):
                raise ValueError('已有同名 Skill，保留原文件并停止: '+str(path))
            parent = path.parent
            while not os.path.lexists(parent):
                parent = parent.parent
            if not parent.is_dir() or not os.access(parent,os.W_OK | os.X_OK):
                raise ValueError('发现目录不可写: '+str(parent))
    preflight()
    if not check:
        store.mkdir(parents=True,exist_ok=True)
        with (store/'install.lock').open('a') as guard:
            fcntl.flock(guard,fcntl.LOCK_EX)
            preflight()
            for path, target in destinations:
                path.parent.mkdir(parents=True,exist_ok=True)
                if path.is_symlink() and os.readlink(path)==str(target):
                    continue
                temp = path.with_name('.'+path.name+'.install-'+str(os.getpid()))
                temp.symlink_to(target,target_is_directory=True)
                try:
                    os.replace(temp,path)
                finally:
                    if temp.is_symlink():
                        temp.unlink()
            if product == 'sounex-skill':
                for client in clients:
                    for old in ['research-workflow','sounex-skill','sonics-gunskill','sonics-skill','soincs-skill']:
                        if old==product: continue
                        path=home/('.'+client)/'skills'/old
                        if prior(path): path.unlink()  # Only the replaced managed discovery alias.
    return dict(root=str(root),skills=names,clients=clients,links=len(destinations),
                mode='shared',checked_only=check,existing_lab_mlflow='untouched')


def verify_tree(root, contents):
    existing = {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*')
                if p.is_file() and '__pycache__' not in p.parts}
    if existing != contents or any(p.is_symlink() for p in root.rglob('*')):
        raise ValueError('已安装版本被修改，保留原文件并停止')


def install(archive, expected, home, clients):
    contents, manifest, names = package(Path(archive), expected)
    home = Path(home).resolve()
    product = manifest['name']
    store = home / '.local/share' / product
    release = store / 'releases' / expected[:20]
    root = release / product
    destinations = []
    for client in clients:
        directory = home / ('.'+client) / 'skills'
        for name in names:
            target = root if name==product else root/'stages'/name
            destinations.append((directory/name, target))
    # Check every conflict before writing any package or client entry.
    for path, target in destinations:
        if os.path.lexists(path) and not owned_link(path,store):
            raise ValueError('已有同名 Skill，保留原文件并停止: '+str(path))
    store.mkdir(parents=True, exist_ok=True)
    with (store/'install.lock').open('a') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        for path, target in destinations:
            if os.path.lexists(path) and not owned_link(path,store):
                raise ValueError('安装期间出现同名 Skill: '+str(path))
        if release.exists():
            verify_tree(root,contents)
        else:
            release.parent.mkdir(parents=True,exist_ok=True)
            temp = Path(tempfile.mkdtemp(prefix='.install-',dir=release.parent))
            try:
                for name, raw in contents.items():
                    path = temp/product/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_bytes(raw)
                (temp/'.workflow-install.json').write_text(json.dumps(dict(sha256=expected,version=manifest['version']))+'\n')
                os.rename(temp,release)
            finally:
                if temp.exists():
                    shutil.rmtree(temp)  # Only this invocation's unpublished temporary package.
        for path, target in destinations:
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.is_symlink() and path.resolve()==target:
                continue
            temp = path.with_name('.'+path.name+'.install-'+str(os.getpid()))
            try:
                temp.symlink_to(target,target_is_directory=True)
                os.replace(temp,path)
            finally:
                if temp.is_symlink():
                    temp.unlink()
        result = dict(version=manifest['version'],sha256=expected,root=str(root),clients=clients,
                      skills=names,existing_lab_mlflow='untouched')
        (store/'installed.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',choices=['all','codex','agents','claude'],default='all')
    parser.add_argument('--archive',type=Path,help='Explicit offline ZIP; also provide --sha256')
    parser.add_argument('--sha256',help='Expected SHA-256 for --archive')
    args = parser.parse_args()
    if bool(args.archive) != bool(args.sha256):
        parser.error('--archive 与 --sha256 须一起提供')
    try:
        require_server()
        if args.archive:
            archive,expected = args.archive,args.sha256
        else:
            release = json.loads((BASE/'release.json').read_text())
            relative = PurePosixPath(release['archive'])
            if relative.is_absolute() or '..' in relative.parts:
                raise ValueError('发行路径无效')
            archive,expected = BASE/str(relative),release['sha256']
        clients = ['codex','agents','claude'] if args.client=='all' else [args.client]
        contents,manifest,names = package(archive,expected)
        shared = SHARED
        if not args.archive and shared.is_symlink():
            marker = json.loads((shared.resolve().parent/'.workflow-install.json').read_text())
            if marker.get('sha256')!=expected:
                raise ValueError('服务器统一版本与共享发行不一致，请维护者先完成部署')
            verify_tree(shared,contents)
            result = shared_links(Path.home(),shared,names,clients)
            result.update(version=manifest['version'],sha256=expected)
        else:
            result = install(archive,expected,Path.home(),clients)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        print('安装完成。下一轮对话加载 Skill；若当前 Agent 未刷新列表，请重新打开会话。')
    except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
        parser.exit(1,str(exc)+'\n')


if __name__=='__main__':
    main()
