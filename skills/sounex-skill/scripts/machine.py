#!/usr/bin/env python3
"""Read-only machine and project matching. Does not bind, modify code or run training."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def trusted_file(path):
    p = Path(path)
    if not p.is_file():
        return False
    # Match the system installation, not a PATH command supplied by a checkout.
    for part in [p.resolve()] + list(p.resolve().parents):
        info = part.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            return False
    return True


def identify(profiles, hostname=None, system=None, trusted=trusted_file):
    hostname = hostname or socket.gethostname()
    system = system or platform.system()
    result = dict(state='remote_required', hostname=hostname, system=system,
                  node=None, lab_mlflow=None, project_status=None)
    if system != 'Linux':
        result['reason'] = '请通过成员已有 SSH 连接在实际训练节点运行。'
        return result
    matches = [p['node'] for p in profiles['nodes'] if hostname.casefold() in
               [name.casefold() for name in p['hostnames']]]
    if len(matches) != 1:
        result.update(state='unknown_machine',reason='当前主机没有唯一登记，不猜测训练节点。')
        return result
    spec = profiles['lab_mlflow']
    if not all(trusted(spec[k]) for k in ['config','skill','cli']):
        result.update(state='blocked',reason='本机 MLflow 配置、Skill 或命令缺失，或不是受维护的系统文件。')
        return result
    config = json.loads(Path(spec['config']).read_text(encoding='utf-8'))
    if config.get('node') != matches[0] or config.get('tracking_uri') != spec['tracking_uri']:
        result.update(state='blocked',reason='主机登记与本机 MLflow 配置冲突，未选择训练入口。')
        return result
    result.update(state='matched',node=matches[0],lab_mlflow={k:spec[k] for k in ['skill','cli','tracking_uri']})
    if spec.get('reference_python') and trusted(spec['reference_python']):
        result['lab_mlflow']['reference_python'] = spec['reference_python']
    return result


def project_status(machine, root, project=None, member=None, runner=subprocess.run):
    argv = [machine['lab_mlflow']['cli'],'status','--root',str(root)]
    if project: argv += ['--project',project]
    if member: argv += ['--member',member]
    try:
        p = runner(argv,cwd=str(root),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                   universal_newlines=True,timeout=35)
        if p.returncode:
            return dict(state='needs_information',exit_code=p.returncode,
                        detail=p.stderr.strip()[-3000:] or p.stdout.strip()[-3000:])
        value = json.loads(p.stdout)
        if not isinstance(value, dict):
            raise ValueError('无法核对 MLflow 状态。')
        if value.get('scope') == 'private':
            if (not isinstance(value.get('linux_account'), str) or not value['linux_account']
                    or type(value.get('linux_uid')) is not int or value['linux_uid'] < 0
                    or value.get('team_notebook') is not False):
                raise ValueError('账号私有运行库缺少可核对的账号或范围。')
            fields = ('linux_account', 'linux_uid', 'node', 'team_notebook', 'experiment_exists')
            return dict(state='verified', scope='private', **{k:value.get(k) for k in fields})
        # Earlier team wrappers returned project and member without an explicit scope.
        if value.get('scope', 'team') != 'team' or not all(
                isinstance(value.get(k), str) and value[k] for k in ('checkout','project','member')):
            raise ValueError('MLflow 状态未返回可核对的项目、成员或记录范围。')
        fields = ('checkout','project','member','bound','automatic','experiment_exists','notebook')
        return dict(state='verified', scope='team', **{k:value.get(k) for k in fields})
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
        return dict(state='unavailable',detail=str(exc))


def code_record(root, entry):
    path = (root/entry).resolve()
    path.relative_to(root)
    if not path.is_file() or path.stat().st_size > 2*1024*1024:
        raise ValueError('入口须是项目内不超过 2 MiB 的普通代码文件。')
    if path.suffix not in {'.py','.sh','.bash'}:
        raise ValueError('入口检查只接受 Python 或 shell 代码。')
    raw = path.read_bytes()
    result = dict(entry=str(path),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                  git_revision=None,git_dirty=None,validation='identity_only')
    env = dict(os.environ,GIT_OPTIONAL_LOCKS='0')
    try:
        p = subprocess.run(['git','-C',str(root),'rev-parse','HEAD'],stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,universal_newlines=True,timeout=10,env=env)
        if p.returncode == 0:
            result['git_revision'] = p.stdout.strip()
            p = subprocess.run(['git','-C',str(root),'status','--porcelain','--untracked-files=normal'],
                               stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,timeout=10,env=env)
            if p.returncode == 0: result['git_dirty'] = bool(p.stdout)
    except (OSError,subprocess.TimeoutExpired):
        pass
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root',type=Path)
    parser.add_argument('--project')
    parser.add_argument('--member')
    parser.add_argument('--entry',help='Optional small code entry relative to project root')
    args = parser.parse_args()
    try:
        profiles = json.loads((ROOT/'references/machines.json').read_text(encoding='utf-8'))
        result = identify(profiles)
        if args.project_root:
            root = args.project_root.resolve(strict=True)
            if not root.is_dir(): raise ValueError('项目路径不是目录。')
            result['project_root'] = str(root)
            if result['state'] == 'matched':
                result['project_status'] = project_status(result,root,args.project,args.member)
            if args.entry: result['code'] = code_record(root,args.entry)
        elif args.entry or args.project or args.member:
            parser.error('--entry、--project、--member 需要 --project-root')
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result['state'] in {'matched','remote_required'} else 2
    except (OSError,ValueError,KeyError) as exc:
        parser.exit(2,str(exc)+'\n')


if __name__=='__main__':
    raise SystemExit(main())
