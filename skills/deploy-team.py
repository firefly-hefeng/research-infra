#!/usr/bin/env python3
"""Root-only Linux deployment matching lab-mlflow's member discovery policy."""
import argparse
import fcntl
import inspect
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import tempfile

import install

CLIENTS = ['codex','agents','claude']


def members():
    return [u for u in pwd.getpwall() if 1000<=u.pw_uid<65534
            and not u.pw_shell.endswith(('false','nologin'))
            and (Path('/data/users',u.pw_name).is_dir() or u.pw_name=='rmp')]


def member_links(user, root, names, check):
    # Root may select the account, but cannot follow or write its home paths.
    code = 'import os,json,fcntl,sys\nfrom pathlib import Path\n'
    code += inspect.getsource(install.owned_link)+'\n'+inspect.getsource(install.shared_links)
    code += '\na=json.loads(sys.argv[1]);print(json.dumps(shared_links(**a)))'
    args = dict(home=user.pw_dir,root=str(root),names=names,clients=CLIENTS,check=check)
    result = subprocess.run(['runuser','-u',user.pw_name,'--','/usr/bin/python3','-c',code,json.dumps(args)],
                            check=True,universal_newlines=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    return json.loads(result.stdout)


def safe_admin_path(path):
    """Reject symlinks and non-root-writable-only ancestors for privileged writes."""
    for parent in [path]+list(path.parents):
        if parent.is_symlink():
            raise ValueError('管理路径不能为软链接: '+str(parent))
        if parent.exists():
            info=parent.stat()
            if info.st_uid!=0 or info.st_mode & 0o022:
                raise ValueError('管理路径属主或权限不安全: '+str(parent))


def check_pointer(base):
    root=base/'research-workflow'
    if os.path.lexists(root):
        if not root.is_symlink():
            raise ValueError('已有非托管中央目录: '+str(root))
        resolved=root.resolve()
        try:
            relative=resolved.relative_to(base/'research-workflow-releases')
        except ValueError as exc:
            raise ValueError('已有非托管中央链接') from exc
        if len(relative.parts)!=2 or relative.parts[-1]!='research-workflow':
            raise ValueError('中央链接路径无效')
        marker=resolved.parent/'.workflow-install.json'
        safe_admin_path(marker)
        if not marker.is_file():
            raise ValueError('中央版本缺少托管凭证')
    return root


def materialize(base, contents, manifest, expected):
    release=base/'research-workflow-releases'/expected[:20]
    safe_admin_path(release)
    root=release/'research-workflow'
    if release.exists():
        install.verify_tree(root,contents)
        for p in [release]+list(release.rglob('*')):
            safe_admin_path(p)
        marker=json.loads((release/'.workflow-install.json').read_text())
        if marker.get('sha256')!=expected:
            raise ValueError('已安装中央版本摘要不符')
    else:
        release.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
        temp=Path(tempfile.mkdtemp(prefix='.install-',dir=release.parent))
        try:
            for name,raw in contents.items():
                path=temp/'research-workflow'/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(raw)
            (temp/'.workflow-install.json').write_text(json.dumps(dict(sha256=expected,version=manifest['version']))+'\n')
            for p in [temp]+list(temp.rglob('*')):
                p.chmod(0o755 if p.is_dir() else 0o644)
            os.rename(temp,release)
        finally:
            if temp.exists():
                shutil.rmtree(temp)  # Only our unpublished, root-owned staging directory.
    return root


def activate(base, target):
    root=check_pointer(base)
    temp=base/('.research-workflow-'+str(os.getpid()))
    temp.symlink_to(target,target_is_directory=True)
    try:
        os.replace(temp,root)
    finally:
        if temp.is_symlink():temp.unlink()


def deploy(archive, expected, apply=False):
    if os.geteuid()!=0:
        raise ValueError('团队部署须由维护者以 root 执行；成员使用 install.py')
    contents,manifest,names=install.package(archive,expected)
    base=Path('/opt');skel=Path('/etc/skel')
    safe_admin_path(base);safe_admin_path(skel)
    # Do not follow template symlinks while root creates future-account entries.
    for client in CLIENTS:
        safe_admin_path(skel/('.'+client)/'skills')
    safe_admin_path(skel/'.local/share/research-workflow/install.lock')
    root=check_pointer(base)
    users=members()
    for user in users:
        member_links(user,root,names,True)
    install.shared_links(skel,root,names,CLIENTS,True)
    result=dict(version=manifest['version'],sha256=expected,root=str(root),
                accounts=[u.pw_name for u in users],clients=CLIENTS,skills=names,
                links_per_account=33,skel=True,applied=apply)
    if not apply:return result
    lock=base/'.research-workflow-deploy.lock'
    safe_admin_path(lock)
    with lock.open('a') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        target=materialize(base,contents,manifest,expected)
        # Recheck account conflicts immediately before activating the stable pointer.
        for user in users:member_links(user,root,names,True)
        activate(base,target)
        completed=[]
        try:
            for user in users:
                member_links(user,root,names,False)
                completed.append(user.pw_name)
            install.shared_links(skel,root,names,CLIENTS)
        except Exception as exc:
            raise RuntimeError('已链接账号 '+str(completed)+'；其余未完成，修复冲突后可重复部署') from exc
        receipt=base/'research-workflow-deployment.json'
        safe_admin_path(receipt)
        receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        receipt.chmod(0o644)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--apply',action='store_true',help='Default checks conflicts without installation')
    args=parser.parse_args()
    try:
        print(json.dumps(deploy(args.archive,args.sha256,args.apply),ensure_ascii=False,indent=2))
    except subprocess.CalledProcessError as exc:
        parser.exit(1,'成员目录检查/链接失败: '+exc.stderr+'\n')
    except (OSError,ValueError,KeyError,RuntimeError) as exc:
        parser.exit(1,str(exc)+'\n')
