#!/usr/bin/env python3
"""Inspect published source or protocol files as the actual member, on the selected node."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
SHARE = Path('/data/share')
KINDS = ('datasets', 'models', 'bench')
MAX_BYTES = 1024 * 1024
MAX_HASH = 16 * 1024 * 1024
# Probe known names individually. Never enumerate a directory containing participant names.
DIRS = ('src','code','scripts','tools','docs','evaluation','eval','benchmark','protocol','configs','releases','baseline','baselines','examples','research','experiments')
NAMES = ('README.md','README.rst','README.txt','LICENSE','PROTOCOL.md','protocol.md','MODEL_CARD.md','DATASET_CARD.md',
         'BENCHMARK.md','METRICS.md','USAGE.md','CITATION.cff','sounex-asset.json','pyproject.toml','requirements.txt',
         'train.py','evaluate.py','eval.py','score.py','scoring.py','metrics.py','inference.py','main.py',
         'run_eval.sh','evaluate.sh','train.sh','config.yaml','config.yml')
SOURCE = {'.py','.sh','.r','.jl','.c','.cpp','.h','.hpp','.js','.ts','.rs','.java','.md','.rst'}
RESTRICTED = re.compile(r'(?:^|[-_. ])(?:raw|payload|subjects?|participants?|patients?|labels?|audio|recordings?|'
                        r'interviews?|transcripts?|tokens?|auth|passwords?|passwd|keys?|cookies?|secrets?|'
                        r'credentials?|private|personal|backups?|logs?|checkpoints?)(?:$|[-_. ])|受试|患者|原始|个人|凭据',re.I)
KEY_MATERIAL = re.compile(r'-----BEGIN [^-]*(?:PRIVATE KEY|CERTIFICATE)-----|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|'
                          r'\b(?:sk|ghp|gho|hf)[-_][A-Za-z0-9_-]{18,}|(?:api[_-]?key|access[_-]?token|password|secret[_-]?key)'
                          r'\s*[:=]\s*["\'][^"\'\n]{6,}["\']',re.I)
DIR_FLAGS = os.O_RDONLY | getattr(os,'O_DIRECTORY',0) | getattr(os,'O_NOFOLLOW',0)


class Boundary(Exception):
    """Machine-readable reason without echoing an unapproved path."""


def relparts(rel):
    if rel == '.':
        return ()
    parts = rel.split('/')
    if len(rel)>512 or len(parts)>16 or any(not p or p.startswith('.') or '\\' in p or ':' in p or
            any(ord(c)<32 or ord(c)==127 for c in p) or RESTRICTED.search(p) for p in parts):
        raise Boundary('restricted_path')
    return tuple(parts)


def source_name(name):
    return name in NAMES or Path(name).suffix.lower() in SOURCE


def asset_roots(item, node):
    locations = item.get('sections',{}).get('locations',{})
    out = []
    for row in locations.get('items',[]):
        if row.get('role')!='asset_root' or row.get('node') not in ('shared',node):
            continue
        raw=row.get('path')
        if not isinstance(raw,str) or not raw.startswith('/data/share/') or '//' in raw or '\\' in raw or '..' in raw.split('/'):
            continue
        p=Path(raw)
        if any(SHARE/k in p.parents for k in KINDS) and len(p.parts)>=5:
            out.append(p)
    return list(dict.fromkeys(out))


def project_roots(ident, node, explicit, cwd, ml, spec, directory):
    roots = [Path(v['path']) for v in directory.get('roots',[]) if v.get('node')==node and v.get('project_id')==ident]
    if explicit:
        roots=[Path(explicit)]
    else:
        found,ids,_=ml['nearest'](cwd,spec,directory)
        if found and ids=={ident}:
            roots=[found]
    out=[]
    for p in roots:
        if not p.is_absolute() or '..' in p.parts or not any(b in p.parents for b in (Path('/data/users'),SHARE/'public')):
            continue
        match,ids,_=ml['nearest'](p,spec,directory)
        if match==p and ids=={ident}:
            out.append(p)
    return list(dict.fromkeys(out))


def open_asset_root(path, access):
    flags=DIR_FLAGS
    fd=os.open('/',flags)
    try:
        for i,part in enumerate(path.parts[1:],1):
            if i>=4 and (not access['team_name'](part) or RESTRICTED.search(part)):
                raise Boundary('restricted_path')
            child=os.open(part,flags,dir_fd=fd)
            os.close(fd);fd=child
            if i>=4 and not access['shared_directory'](fd):
                raise Boundary('permission_denied')
            if i<4 and not access['team_readable'](os.fstat(fd),fd,1):
                raise Boundary('permission_denied')
        return fd
    except BaseException:
        os.close(fd);raise


def inspect_at(root_fd, relative, mode, start, count, access, version=None, published_slug=None):
    parts=relparts(relative)
    if mode not in ('guide','stat','hash','lines') or not 1<=start<=100000 or not 1<=count<=80:
        raise Boundary('invalid_selection')
    if mode!='guide' and (not parts or not source_name(parts[-1])):
        raise Boundary('unsupported_file')
    fd=os.dup(root_fd)
    try:
        for part in parts if mode=='guide' else parts[:-1]:
            if not access['team_name'](part):raise Boundary('restricted_path')
            child=os.open(part,DIR_FLAGS,dir_fd=fd)
            os.close(fd);fd=child
            if not access['shared_directory'](fd):raise Boundary('permission_denied')
        if mode=='guide':
            known=list(DIRS)
            if isinstance(version,str) and re.fullmatch(r'v?\d{1,4}(?:\.\d{1,4}){1,3}',version):
                known.append(version)
            if isinstance(published_slug,str) and re.fullmatch(r'[a-z][a-z0-9_]{1,39}',published_slug) and not RESTRICTED.search(published_slug):
                known.append(published_slug)
            hits=[]
            for name in dict.fromkeys([*known,*NAMES]):
                try:
                    info=os.stat(name,dir_fd=fd,follow_symlinks=False)
                    if name in known and stat.S_ISDIR(info.st_mode):
                        child=os.open(name,DIR_FLAGS,dir_fd=fd)
                        try:
                            if access['shared_directory'](child):hits.append({'name':name,'type':'directory'})
                        finally:os.close(child)
                    elif name in NAMES and stat.S_ISREG(info.st_mode) and info.st_nlink==1:
                        child=access['open_team_file'](fd,name)
                        os.close(child);hits.append({'name':name,'type':'file'})
                except (FileNotFoundError,NotADirectoryError,PermissionError):continue
            return {'status':'ok','scope':'common_names_only','used_directory_enumeration':False,'entries':hits}
        if not access['team_name'](parts[-1]):raise Boundary('restricted_path')
        file_fd=access['open_team_file'](fd,parts[-1])
        with os.fdopen(file_fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:raise Boundary('restricted_file')
            result={'status':'ok','bytes':info.st_size,'mtime_ns':info.st_mtime_ns}
            if mode=='stat':return result
            cap=MAX_BYTES if mode=='lines' else MAX_HASH
            if info.st_size>cap:raise Boundary('size_limit')
            raw=stream.read(cap+1)
            after=os.fstat(stream.fileno())
            if len(raw)>cap or (info.st_size,info.st_mtime_ns,info.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                raise Boundary('source_changed')
            result.update(sha256=hashlib.sha256(raw).hexdigest())
            if mode=='lines':
                try:text=raw.decode('utf-8-sig')
                except UnicodeError:raise Boundary('not_utf8')
                if any(ord(c)<32 and c not in '\n\r\t' or ord(c)==127 or '\u202a'<=c<='\u202e' or '\u2066'<=c<='\u2069' for c in text):
                    raise Boundary('non_text')
                if KEY_MATERIAL.search(text):raise Boundary('sensitive_content')
                lines=text.splitlines()
                picked=lines[start-1:start-1+count]
                if not picked:raise Boundary('range_empty')
                if sum(len(v.encode('utf8'))+1 for v in picked)>8192:raise Boundary('excerpt_limit')
                result.update(start_line=start,end_line=start+len(picked)-1,total_lines=len(lines),lines=picked)
            return result
    finally:os.close(fd)


def member_main(args):
    if not sys.platform.startswith('linux') or os.getuid()==0 or os.getuid()!=os.geteuid() or os.getgid()!=os.getegid():
        raise Boundary('member_session_required')
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,180}',args.ident):raise Boundary('invalid_id')
    import grp, pwd
    member=pwd.getpwuid(os.getuid());gid=grp.getgrnam('ml-readers').gr_gid
    if gid not in {*os.getgroups(),os.getgid()}:raise Boundary('member_session_required')
    share=SHARE/'tools/sounex-skill'
    sys.path.insert(0,str(share))
    import configure
    node=configure.require_server()
    cli=configure.find_codex()
    if cli:
        client=configure.codex_record(cli)
        if client:
            try:configure.check_existing(client)
            except ValueError:raise Boundary('client_restricted')
            if not configure.tool_allowed(client,'evidence_bundle'):raise Boundary('client_restricted')
    send=configure.http_messages(configure.LOOPBACK)
    configure.rpc(send,1,'initialize',{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'sounex-member-source','version':'1'}})
    send({'jsonrpc':'2.0','method':'notifications/initialized','params':{}})
    reply=configure.rpc(send,2,'tools/call',{'name':'evidence_bundle','arguments':{'kind':args.kind,'ids':[args.ident],'sections':['locations']}})
    if reply.get('isError'):raise Boundary('source_unavailable')
    value=reply.get('structuredContent') or json.loads(reply['content'][0]['text'])
    item=next((v for v in value.get('data',{}).get('items',[]) if v.get('id')==args.ident),None)
    if not item or item.get('status') not in ('ok','partial','found'):
        status=(item or {}).get('status')
        raise Boundary('not_found' if status in ('not_found','unknown_id') else 'source_unavailable')
    dep=ROOT/'dependencies/lab-mlflow/scripts'
    access=runpy.run_path(str(dep/'team_access.py'))
    if args.kind=='asset':
        roots=asset_roots(item,node)
        locs=item.get('sections',{}).get('locations',{})
        if not roots and any(x.get('role')=='observed_location' for x in locs.get('items',[])):
            raise Boundary('historical_location_only')
        if not roots and locs.get('status')=='withheld':raise Boundary('location_withheld')
        if args.root:
            roots=[v for v in roots if str(v)==args.root]
    else:
        spec=json.loads(Path('/etc/lab-mlflow.json').read_bytes())
        directory=json.loads(Path(spec['directory']).read_bytes())
        ml=runpy.run_path(str(dep/'lab_mlflow.py'))
        roots=project_roots(args.ident,node,args.root,Path.cwd(),ml,spec,directory)
    if len(roots)!=1:
        raise Boundary('root_not_published_here' if not roots else 'choose_registered_root')
    root=roots[0]
    if args.kind=='project':
        parts=relparts(args.relative)
        directory_to_read=root.joinpath(*(parts if args.mode=='guide' else parts[:-1]))
        current,ids,_=ml['nearest'](directory_to_read,spec,directory)
        if current!=root or ids!={args.ident}:raise Boundary('project_scope_changed')
    fd=(open_asset_root(root,access) if args.kind=='asset' else access['open_team_root'](root))
    try:
        locs=item.get('sections',{}).get('locations',{}).get('items',[])
        version=next((x.get('version') for x in locs if x.get('path')==str(root)),None)
        rec=inspect_at(fd,args.relative,args.mode,args.start,args.count,access,version,root.name if args.kind=='asset' else None)
        return dict(rec,node=node,linux_uid=member.pw_uid,id=args.ident,root=str(root),relative=args.relative)
    finally:os.close(fd)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('kind',choices=('asset','project'));p.add_argument('ident',metavar='ID')
    p.add_argument('relative',nargs='?',default='.',help='relative to the verified root')
    p.add_argument('--root',help='disambiguate a published root or identify a registered local project')
    p.add_argument('--mode',choices=('guide','stat','hash','lines'),default='guide')
    p.add_argument('--start',type=int,default=1);p.add_argument('--count',type=int,default=20)
    args=p.parse_args()
    try:result=member_main(args)
    except Boundary as e:result={'status':str(e)}
    except PermissionError:result={'status':'permission_denied'}
    except FileNotFoundError:result={'status':'not_found'}
    except NotADirectoryError:result={'status':'not_directory_or_link'}
    except OSError as e:result={'status':'linked_path' if e.errno==errno.ELOOP else 'io_unavailable'}
    except (ValueError,KeyError,TypeError):result={'status':'source_unavailable'}
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result['status']=='ok' else 1


if __name__=='__main__':sys.exit(main())
