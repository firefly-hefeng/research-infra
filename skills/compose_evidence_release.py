#!/usr/bin/env python3
"""Reproduce the 2026.12.09.5 joint release from the verified public member .4 archive and Git."""
import argparse
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

REPO=Path(__file__).resolve().parents[1]
BASE_SHA='e4d0906aa9c05025c7dccebb942495a9d55fcb7777c584b780182fe82dcc5bf3'
BASE_SOURCE='a9301cf2287e40412c074aed262216cb2f47b7e1'
ANCESTOR='ce6208e743426b3157561e2ccba305e32f974634'
VERSION='2026.12.09.5'
UPDATED=('SKILL.md','references/platform.md','references/connect.md')
ADDED=('scripts/member_source.py',)
PACK='sounex-skill/'
def digest(raw):return hashlib.sha256(raw).hexdigest()
def dump(x):return (json.dumps(x,ensure_ascii=False,indent=2)+'\n').encode()

def git(*args):
    return subprocess.check_output(['git','-C',str(REPO),*args],stderr=subprocess.PIPE)

def merge(old,own,active):
    if old==active:return own
    if old==own:return active
    with tempfile.TemporaryDirectory() as tmp:
        files=[Path(tmp)/name for name in ('maintained','ancestor','evidence')]
        for f,body in zip(files,(active,old,own)):f.write_bytes(body)
        p=subprocess.run(['git','merge-file','-p',*map(str,files)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if p.returncode:raise ValueError('Overlapping edits in the release inputs')
        return p.stdout

def build(base,output,revision):
    raw=base.read_bytes()
    if digest(raw)!=BASE_SHA:raise ValueError('Base release differs from the approved .4 archive')
    if not re.fullmatch(r'[a-f0-9]{40}',revision):raise ValueError('Supply the full immutable source commit')
    def source(rev,name):return git('show',rev+':skills/sounex-skill/'+name)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        contents={n[len(PACK):]:z.read(n) for n in z.namelist() if n.startswith(PACK)}
    before=contents.copy()
    receipt=json.loads(contents.pop('source-info.json'))
    if receipt['source_commit']!=BASE_SOURCE or receipt['working_tree_dirty'] is not False or receipt['files']!={k:digest(v) for k,v in contents.items()}:
        raise ValueError('Invalid base file receipt')
    manifest=json.loads(contents['manifest.json'])
    if manifest['version']!='2026.12.09.4' or len(manifest['stages'])!=12:raise ValueError('Unexpected base manifest')
    for n in UPDATED:contents[n]=merge(source(ANCESTOR,n),source(revision,n),contents[n])
    for n in ADDED:
        if n in contents:raise ValueError('New source already exists in the base release')
        contents[n]=source(revision,n)
    manifest['version']=VERSION
    contents['manifest.json']=dump(manifest)
    receipt.update(version=VERSION,source_commit=revision,working_tree_dirty=False,
                   release_inputs={'base_sha256':BASE_SHA,'base_source':BASE_SOURCE,'merge_ancestor':ANCESTOR,
                                   'overlay_source':revision,'changed':list(UPDATED+ADDED)+['manifest.json']},
                   files={k:digest(v) for k,v in sorted(contents.items())})
    contents['source-info.json']=dump(receipt)
    preserved=[k for k in before if before[k]==contents[k]]
    if set(contents)-set(preserved)!=set(UPDATED+ADDED+('manifest.json','source-info.json')):
        raise ValueError('Unexpected change outside the explicit overlay')
    day=date.fromisoformat(manifest['policy_revision'])
    with zipfile.ZipFile(output,'x') as z:
        for k,v in sorted(contents.items()):
            item=zipfile.ZipInfo(PACK+k,(day.year,day.month,day.day,0,0,0))
            item.create_system=3;item.external_attr=0o100644<<16
            z.writestr(item,v,compress_type=zipfile.ZIP_DEFLATED)
    return dict(version=VERSION,sha256=digest(output.read_bytes()),base=BASE_SHA,files=len(contents),
                base_files=len(before),base_files_untouched=len(preserved),stages=len(manifest['stages']),commit=revision)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-archive',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--revision',required=True,help='full immutable commit containing the overlay sources')
    a=parser.parse_args()
    print(json.dumps(build(a.base_archive,a.output,a.revision)))
