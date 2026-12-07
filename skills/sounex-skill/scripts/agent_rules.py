#!/usr/bin/env python3
"""Maintain scoped Sounex instructions on a member's computer or a registered lab node."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import stat
import sys
import tempfile
import time

if os.name == 'posix':
    import fcntl
    import grp
    import pwd

ROOT = Path(__file__).resolve().parents[1]
MEMBER_WORKSPACES = Path('/data/users')
CANONICAL = 'AGENTS.md'
DIRECTORY = (os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW) if os.name == 'posix' else None
MARK = b'<!-- sounex-skill:'
SCOPES = ('global', 'project')


class Conflict(ValueError):
    """Stop without replacing a member's instructions."""


def merge(existing, template, scope):
    """Change only a complete managed block. Keep the member's bytes verbatim."""
    if scope not in SCOPES:
        raise ValueError('未知规则范围')
    start = MARK + scope.encode() + b':begin -->'
    end = MARK + scope.encode() + b':end -->'
    body = template.decode('utf-8').replace('\r\n', '\n').strip('\n')
    if not body.strip() or b'sounex-skill:' in body.lower().encode() or '\x00' in body:
        raise ValueError('受管模板为空或含不明确标记')
    # Do not write UTF-8 policy into a binary or UTF-16 file.
    try:
        existing.decode('utf-8-sig')
    except UnicodeError:
        raise Conflict('existing_encoding') from None
    if b'\x00' in existing:
        raise Conflict('existing_encoding')
    rows = existing.splitlines(keepends=True)
    marks = [(i, line.rstrip(b'\r\n')) for i,line in enumerate(rows) if
             re.search(rb'<!--\s*sounex[-_]skill\b', line, re.I)]
    if marks and (len(marks)!=2 or marks[0][1]!=start or marks[1][1]!=end):
        raise Conflict('ambiguous_managed_markers')
    first_break = re.search(b'\r\n|\n|\r', existing)
    newline = first_break.group() if first_break else b'\n'
    block = newline.join([start,body.encode('utf-8').replace(b'\n',newline),end])
    if not marks:
        gap = b'' if not existing else (newline if existing.endswith((b'\n',b'\r')) else newline*2)
        return existing + gap + block + newline
    first,last = marks[0][0],marks[1][0]
    ending = rows[last][len(end):]
    return b''.join(rows[:first]) + block + ending + b''.join(rows[last+1:])


def open_directory(path):
    if not path.is_absolute() or '..' in path.parts or path == Path('/'):
        raise Conflict('explicit_absolute_directory_required')
    directory = os.open('/',DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part,DIRECTORY,dir_fd=directory)
            os.close(directory)
            directory = child
            info = os.fstat(directory)
            if os.geteuid()==0 and (info.st_uid!=0 or info.st_mode & 0o022):
                raise Conflict('privileged_ancestor_not_trusted')
        return directory
    except BaseException:
        os.close(directory)
        raise


def check_names(directory):
    for name in os.listdir(directory):
        if name.casefold()=='agents.override.md':
            raise Conflict('override_present')
        if name.casefold()=='agents.md' and name!=CANONICAL:
            raise Conflict('ambiguous_filename_case')


def same_entry(directory, original):
    try:
        current = os.stat(CANONICAL,dir_fd=directory,follow_symlinks=False)
    except FileNotFoundError:
        return False
    return (current.st_dev,current.st_ino,current.st_ctime_ns,current.st_nlink)==(
        original.st_dev,original.st_ino,original.st_ctime_ns,1)


def attrs(fd):
    try:
        return {k:os.getxattr(fd,k) for k in os.listxattr(fd)}
    except OSError as exc:
        if exc.errno in (errno.ENOTSUP,errno.EOPNOTSUPP):
            return {}
        raise


def copy_permissions(original_fd, original, temp_fd):
    # Preserve the exact mode and ACL/security labels, including named-user restrictions.
    if sys.platform == 'darwin':
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        # Darwin fcopyfile(COPYFILE_METADATA) includes extended ACLs and xattrs.
        if libc.fcopyfile(original_fd, temp_fd, None, 7) != 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        info = os.fstat(temp_fd)
        if (info.st_uid, info.st_gid, info.st_mode) != (original.st_uid, original.st_gid, original.st_mode):
            raise Conflict('could_not_preserve_permissions')
        os.utime(temp_fd, None)
        return
    info = os.fstat(temp_fd)
    if (original.st_uid,original.st_gid)!=(info.st_uid,info.st_gid):
        os.fchown(temp_fd,original.st_uid,original.st_gid)
    expected = attrs(original_fd)
    os.fchmod(temp_fd,stat.S_IMODE(original.st_mode))
    actual = attrs(temp_fd)
    for name in actual.keys()-expected.keys():
        os.removexattr(temp_fd,name)
    for name,value in expected.items():
        if actual.get(name)!=value:
            os.setxattr(temp_fd,name,value)
    info = os.fstat(temp_fd)
    if ((info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode)) !=
            (original.st_uid,original.st_gid,stat.S_IMODE(original.st_mode)) or attrs(temp_fd)!=expected):
        raise Conflict('could_not_preserve_permissions')


def change(directory, path, template, scope, apply):
    check_names(directory)
    try:
        info = os.stat(CANONICAL,dir_fd=directory,follow_symlinks=False)
    except FileNotFoundError:
        info = None
    owner = os.geteuid()
    if info and info.st_nlink==2 and stat.S_ISREG(info.st_mode):
        # Another publisher may be between link(no-replace) and unlink(staging).
        for name in os.listdir(directory):
            if re.fullmatch(r'\.sounex-agents-[0-9a-f]{24}\.tmp',name):
                try:
                    other=os.stat(name,dir_fd=directory,follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if (info.st_dev,info.st_ino)==(other.st_dev,other.st_ino):
                    return None
        if not same_entry(directory,info):
            try:
                if os.stat(CANONICAL,dir_fd=directory,follow_symlinks=False).st_nlink==1:
                    return None
            except FileNotFoundError:
                return None
    if info and (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1):
        raise Conflict('linked_or_nonregular_file')
    if info and info.st_uid!=owner:
        raise Conflict('different_file_owner')
    if not info and os.fstat(directory).st_uid!=owner:
        raise Conflict('different_directory_owner')
    orig = None
    temp_fd = None
    temp_name = None
    try:
        if info:
            flags = (os.O_RDWR if apply else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK
            orig = os.open(CANONICAL,flags,dir_fd=directory)
            # Linux NFS needs a writable descriptor for an exclusive file lock.
            fcntl.flock(orig,fcntl.LOCK_EX if apply else fcntl.LOCK_SH)
            info = os.fstat(orig)
            if not same_entry(directory,info):
                return None
            if info.st_uid!=owner or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o7000:
                raise Conflict('file_owner_or_mode')
            with os.fdopen(os.dup(orig),'rb') as f:
                existing = f.read()
        else:
            existing = b''
        desired = merge(existing,template,scope)
        result = dict(directory=str(path),scope=scope,status='unchanged' if info and desired==existing
                      else ('updated' if info else 'created'),applied=apply)
        if not apply or result['status']=='unchanged':
            return result
        temp_name = '.sounex-agents-'+secrets.token_hex(12)+'.tmp'
        temp_fd = os.open(temp_name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        with os.fdopen(os.dup(temp_fd),'wb') as f:
            f.write(desired)
        if info:
            copy_permissions(orig,info,temp_fd)
        else:
            if os.fstat(temp_fd).st_uid!=owner:
                raise Conflict('new_file_owner_mismatch')
            # Restore inherited default named ACLs through the file-creation mode/mask;
            # global instructions stay private, while project guidance is team-readable.
            mode = 0o600 if scope=='global' else 0o644
            os.fchmod(temp_fd,mode)
        os.fsync(temp_fd)
        check_names(directory)
        if info:
            if not same_entry(directory,info):
                return None
            os.replace(temp_name,CANONICAL,src_dir_fd=directory,dst_dir_fd=directory)
            temp_name=None
        else:
            # Never replace a concurrently-created instruction file.
            try:
                os.link(temp_name,CANONICAL,src_dir_fd=directory,dst_dir_fd=directory,follow_symlinks=False)
            except FileExistsError:
                return None
            os.unlink(temp_name,dir_fd=directory)
            temp_name=None
        try:
            os.fsync(directory)
        except OSError as exc:
            # Publication has already succeeded. Report the actual write even if
            # this mount cannot confirm directory durability.
            result['directory_sync_warning']=errno.errorcode.get(exc.errno,'filesystem_error')
        return result
    finally:
        if orig is not None:os.close(orig)
        if temp_fd is not None:os.close(temp_fd)
        if temp_name is not None:
            os.unlink(temp_name,dir_fd=directory)


def maintain(path, scope, template, apply):
    path=Path(path)
    if os.name == 'nt':
        windows = runpy.run_path(str(Path(__file__).with_name('agent_rules_windows.py')))
        return windows['maintain'](path, scope, template, apply, merge, check_names)
    directory=open_directory(path)
    try:
        for _ in range(5):
            outcome=change(directory,path,template,scope,apply)
            if outcome is not None:return outcome
            time.sleep(0.02)
        raise Conflict('concurrent_change')
    finally:
        os.close(directory)


def server_context():
    if not sys.platform.startswith('linux'):
        return None
    profiles=json.loads((ROOT/'references/machines.json').read_text(encoding='utf8'))
    machine=runpy.run_path(str(ROOT/'scripts/machine.py'))
    detected=machine['identify'](profiles)
    if detected['state']!='matched':
        if any(detected['hostname'].casefold() in {h.casefold() for h in node['hostnames']}
               for node in profiles['nodes']):
            raise Conflict('server_registry_unavailable')
        return None
    spec=json.loads(Path(profiles['lab_mlflow']['config']).read_text(encoding='utf8'))
    directory=json.loads(Path(spec['directory']).read_text(encoding='utf8'))
    if directory.get('version')!=1:
        raise Conflict('invalid_project_directory')
    return spec,directory


def workspace_member(user):
    """Match the lab's Linux group and this login's real, owned workspace."""
    try:
        group=grp.getgrnam('ml-readers')
        if user.pw_gid!=group.gr_gid and user.pw_name not in group.gr_mem:
            return False
        target=MEMBER_WORKSPACES/user.pw_name
        work=open_directory(target)
        try:
            return os.fstat(work).st_uid==user.pw_uid
        finally:
            os.close(work)
    except (KeyError,OSError,Conflict):
        return False


def confirmed_member(user, spec, directory):
    if (not 1000<=user.pw_uid<65534 or user.pw_name in spec.get('shared_accounts',[])
            or not user.pw_shell or Path(user.pw_shell).name in ('false','nologin')):
        return False
    if workspace_member(user):
        return True
    if directory.get('accounts',{}).get(user.pw_name):
        return True
    return any(r.get('account')==user.pw_name and r.get('uid')==user.pw_uid and r.get('scope') in ('shared',spec['node'])
               for r in directory.get('auto_bindings',[]))


def project_root(cwd,user,spec,directory):
    ml=runpy.run_path(str(ROOT/'dependencies/lab-mlflow/scripts/lab_mlflow.py'))
    root,_,_=ml['nearest'](cwd,spec,directory)
    if root is None:return None
    # Reuse live ACL and project/account validation. Auto candidates require their team marker.
    ml['check_location'](cwd,spec,directory)
    ml['resolve'](cwd,spec,directory,user.pw_name,Path(user.pw_dir)/'.config/lab-mlflow/member.json',linux_uid=user.pw_uid)
    return root


def member_global(user,path):
    actual=Path(os.environ.get('CODEX_HOME') or Path(user.pw_dir)/'.codex')
    return path==actual and (path==Path(user.pw_dir)/'.codex' or Path(user.pw_dir) in path.parents)


def safe_result(path,scope,apply):
    try:
        template=(ROOT/'assets'/('agents-'+scope+'.md')).read_bytes()
        return maintain(path,scope,template,apply)
    except (ValueError,OSError) as exc:
        return dict(directory=str(path),scope=scope,status='conflict',reason=(
            str(exc) if isinstance(exc,ValueError) else errno.errorcode.get(exc.errno,'filesystem_error')),applied=False)


def automatic_project_rules(cwd, user, spec, directory):
    skipped = {'scope': 'project', 'status': 'skipped', 'applied': False}
    try:
        root = project_root(cwd, user, spec, directory)
        if root is None:
            return {**skipped, 'reason': 'no_registered_project'}
        if root.stat().st_uid != user.pw_uid:
            return {**skipped, 'reason': 'project_owner_mismatch'}
    except (KeyError, OSError, ValueError):
        return {**skipped, 'reason': 'project_access_unverified'}

    # Central training registrations also cover immutable upstream packages.
    # Only the separately reviewed project-rule inventory authorizes automatic edits.
    try:
        inventory = json.loads((ROOT / 'references/project-rule-scope.json').read_text(encoding='utf-8'))
        if (not isinstance(inventory, dict) or inventory.get('schema_version') != 1
                or not isinstance(inventory.get('targets'), list)):
            raise ValueError('invalid project rule inventory')
    except (OSError, ValueError):
        return {**skipped, 'reason': 'project_rule_scope_unavailable'}
    digest = hashlib.sha256(root.as_posix().encode('utf-8')).hexdigest()
    for scope in (spec['node'], 'shared'):
        if {'scope': scope, 'path_sha256': digest, 'uid': user.pw_uid} in inventory['targets']:
            return safe_result(root, 'project', True)
    return {**skipped, 'reason': 'project_outside_rule_scope'}


def skipped(reason):
    return {'scope': 'project', 'status': 'skipped', 'reason': reason, 'applied': False}


def release_directory(path, excluded_roots):
    # A standalone bootstrap saved in the home or system temp directory does not
    # turn every unrelated project below it into a release artifact.
    containers = {Path.home(), Path(tempfile.gettempdir()), Path(path.anchor)}
    for base in [ROOT, *map(Path, excluded_roots)]:
        if path == base or (base not in containers and base in path.parents):
            return True
    # A downloaded or unpacked release can be present away from the installer.
    for folder in (path, *path.parents):
        if ((folder / 'release.json').is_file() and (folder / 'configure.py').is_file() or
                (folder / 'SKILL.md').is_file() and (folder / 'scripts/agent_rules.py').is_file()):
            return True
    return False


def selected_directory(path, codex_home, excluded_roots):
    if (not path.is_absolute() or '..' in path.parts or path == path.parent or
            path == Path.home() or (path.parent == Path.home() and
                                    path.name.casefold() in ('downloads', 'desktop', 'documents'))):
        return False
    if release_directory(path, excluded_roots):
        return False
    if codex_home is not None and (codex_home == path or codex_home in path.parents):
        return False
    reserved = {'.git', '.codex', '.agents', '.venv', '.cache', 'node_modules',
                'site-packages', '__pycache__'}
    if any(part.casefold() in reserved for part in path.parts):
        return False
    return path.is_dir()


def trusted_workspace(home, cwd):
    if home is None or not cwd.is_absolute():
        return None
    try:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        filename = Path(home) / 'config.toml'
        if filename.resolve(strict=True) != filename or not stat.S_ISREG(filename.lstat().st_mode):
            return None
        with filename.open('rb') as config:
            projects = tomllib.load(config).get('projects', {})
        for folder in (cwd, *cwd.parents):
            # Match Codex's explicit decision, including an untrusted nested workspace.
            for raw_path, settings in projects.items():
                if os.name == 'nt':
                    raw_path = raw_path.replace('\\\\?\\UNC\\', '\\\\', 1) if raw_path.startswith('\\\\?\\UNC\\') else raw_path
                    if raw_path.startswith('\\\\?\\'):
                        raw_path = raw_path[4:]
                if Path(raw_path) == folder:
                    return folder if settings.get('trust_level') == 'trusted' else None
            if (folder / '.git').exists():
                return None
    except (ImportError, OSError, ValueError, AttributeError, TypeError):
        pass
    return None


def selected_server_project(path, user, spec, directory):
    try:
        known = project_root(path, user, spec, directory)
        if known is not None:
            if known != path:
                return skipped('project_outside_rule_scope')
            return automatic_project_rules(path, user, spec, directory)
        # A new, explicitly selected project must be an immediate child of the
        # member's own projects container. Withheld ancestors already failed nearest().
        container = MEMBER_WORKSPACES / user.pw_name / 'projects'
        if (path.parent != container or path.name.startswith('.') or
                re.search(r'(?:^|[-_. ])(?:privat[e]?|restricted|sensitive|delivery|deliverables?|releases?|vendor)(?:$|[-_. ])'
                          r'|私人|受限|交付|保密', path.name, re.I)):
            return skipped('project_outside_rule_scope')
        for target in (container.parent, container, path):
            fd = open_directory(target)
            try:
                if os.fstat(fd).st_uid != user.pw_uid:
                    return skipped('project_owner_mismatch')
            finally:
                os.close(fd)
        # A new repository may already have been initialized. Once members add code
        # their existing complete project block remains maintainable in the same scope.
        prior = path / CANONICAL
        if any(item.name not in {CANONICAL, '.git'} for item in path.iterdir()):
            fd = open_directory(path)
            try:
                if not prior.exists():
                    return skipped('unregistered_existing_directory')
                existing_fd = os.open(CANONICAL, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(existing_fd, 'rb') as f:
                    info = os.fstat(f.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != user.pw_uid or info.st_nlink != 1:
                        return skipped('project_access_unverified')
                    if MARK + b'project:begin -->' not in f.read().splitlines():
                        return skipped('unregistered_existing_directory')
            finally:
                os.close(fd)
        return safe_result(path, 'project', True)
    except (KeyError, OSError, ValueError):
        return skipped('project_access_unverified')


def server_rules(codex_home, cwd, ctx, selected=None, excluded=False):
    user=pwd.getpwuid(os.geteuid()); spec,directory=ctx
    if not confirmed_member(user,spec,directory):
        return {'state':'unconfirmed_member'}
    results=[]
    if codex_home is not None:
        path=Path(codex_home)
        if member_global(user,path):results.append(safe_result(path,'global',True))
    if excluded:
        results.append(skipped('excluded_project_directory'))
    elif selected is not None:
        results.append(selected_server_project(selected, user, spec, directory))
    else:
        results.append(automatic_project_rules(cwd, user, spec, directory))
    return {'state':'checked','targets':results}


def after_configuration(codex_home, cwd, *, project_root=None, excluded_roots=(), local=False):
    """Install agent guidance for the selected client and, when known, its workspace."""
    cwd = Path(cwd)
    home = Path(codex_home) if codex_home is not None else None
    selected = (cwd / Path(project_root).expanduser()) if project_root is not None else None
    try:
        ctx = server_context()
    except (KeyError, OSError, ValueError):
        return {'state': 'server_registry_unavailable'}
    if ctx is None and local:
        return {'state': 'not_a_lab_server'}
    candidate = selected if selected is not None else (cwd if ctx is not None else trusted_workspace(home, cwd))
    excluded = candidate is not None and not selected_directory(candidate, home, excluded_roots)
    if ctx is not None:
        return server_rules(home, cwd, ctx, selected, excluded)
    targets = []
    if home is not None:
        if release_directory(home, excluded_roots):
            targets.append(dict(directory=str(home), scope='global', status='conflict',
                                reason='excluded_global_directory', applied=False))
        else:
            targets.append(safe_result(home, 'global', True))
    if candidate is None:
        project = skipped('no_selected_or_trusted_project')
    elif excluded:
        project = skipped('excluded_project_directory')
    elif os.name == 'posix' and (candidate == Path('/data') or any(
            base == candidate or base in candidate.parents for base in map(Path, ('/data/share','/data/share_cold','/data/users')))):
        project = skipped('server_project_requires_local_verification')
    else:
        project = safe_result(candidate, 'project', True)
    return {'state':'checked', 'targets':targets + [project]}


def after_local_configuration(codex_home,cwd):
    return after_configuration(codex_home, cwd, local=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True,action='append',help='明确授权的目录；不递归。可重复指定')
    parser.add_argument('--scope',choices=SCOPES,required=True)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--check',action='store_true');mode.add_argument('--apply',action='store_true')
    args=parser.parse_args(argv)
    ctx=server_context()
    if ctx is None:parser.error('需要登记的实验室 Linux 节点')
    spec,directory=ctx
    user=pwd.getpwuid(os.geteuid())
    results=[]
    for path in args.directory:
        if args.scope=='global' and (not confirmed_member(user,spec,directory) or not member_global(user,path)):
            result=dict(directory=str(path),scope=args.scope,status='conflict',reason='explicit_member_codex_home_required',applied=False)
        else:
            result=safe_result(path,args.scope,args.apply)
        results.append(result)
    print(json.dumps(results,ensure_ascii=False))
    return int(any(r['status']=='conflict' for r in results))


if __name__=='__main__':
    sys.exit(main())
