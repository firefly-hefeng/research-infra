"""Examine the scheduled card generator's actual model inputs without publishing or calling a model."""
import argparse
from collections import Counter
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
import io
import ipaddress
import json
from pathlib import Path
import re
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research_weekly import project_card_edition, project_card_inventory, project_cards
from research_weekly import project_inventory_evidence, project_research_sources, team_inventory
from research_weekly.core import load_config
from research_weekly.results_agent import read_snapshot


def digest(text):
    return sha256(text.encode()).hexdigest()


def fragments(text):
    normalized = ''.join(text.split()).casefold()
    return (digest(normalized[i:i+24]) for i in range(max(0,len(normalized)-23)))


def denied_evidence(review, history, nodes):
    ids, paths, quotes = set(), set(), set()
    for node in nodes:
        item = json.loads((review/(node+'.json')).read_bytes())
        ids.update(item['rejected_source_ids'])
        paths.update(k for k, value in item['source_paths'].items() if value != 'ok')
    catalogues = list(history.glob('*/catalogue.json'))
    if not catalogues:
        raise ValueError('历史版本目录缺少 catalogue.json')
    for path in catalogues:
        for row in json.loads(path.read_bytes()).get('sources', []):
            if row['id'] in ids or digest(str(row.get('path',''))) in paths:
                ids.add(row['id'])
                quotes.update(fragments(row.get('quoted_text') or ''))
    return ids,paths,quotes


def strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value,list):
        for item in value:
            yield from strings(item)
    elif isinstance(value,str):
        yield value


def loopback_only(event, args):
    # The current MLflow reader uses a local service. A future direct provider call must also fail closed.
    if event != 'socket.connect' or args[0].family == socket.AF_UNIX:
        return
    host = args[1][0]
    if host != 'localhost' and not ipaddress.ip_address(host).is_loopback:
        raise PermissionError('预检只访问本机跟踪服务')


class Captured(Exception):
    """A captured prose request has no provider response."""


def inspect_inputs(config, review, history, require_all):
    cfg=load_config(config)
    cfg['project_cards']['force_selection']=True
    scope=project_research_sources.required_scope(cfg)
    if not scope:
        raise ValueError('此预检要求生产配置启用快照权限版本')
    state=cfg['roots']['state']
    workbook=state/'team-inventory'/team_inventory.FILENAME
    original=sha256(workbook.read_bytes()).hexdigest()
    nodes={}
    for path in cfg['results_agent']['snapshots']:
        snapshot=read_snapshot(path)
        nodes[snapshot['host']]={
            'captured_at':snapshot.get('ended_at'),
            'policy_version':snapshot.get('coverage',{}).get('visibility_filter_version'),
            'eligible':project_research_sources.scoped_snapshot(cfg,snapshot),
            'root_states':dict(Counter(r['status'] for r in snapshot['roots']))}
    ids,paths,quotes=denied_evidence(review,history,nodes)
    checks={k:0 for k in ('selector_inputs','project_inputs','facts','denied_id_or_path','denied_excerpt_fragment',
                           'fixed_sources','binding_files','fixed_source_errors','retained_excerpts')}

    def examine(messages):
        doc=json.loads(messages[-1]['content'])
        for text in strings(doc):
            tokens=re.findall(r'[\w.-]+',text)
            physical=re.findall(r'/data/[^\s，。；;)\]}>"\']+',text)
            if any(t in ids for t in tokens) or any(digest(p.rstrip('.,:')) in paths for p in physical):
                checks['denied_id_or_path']+=1
            if any(key in quotes for key in fragments(text)):
                checks['denied_excerpt_fragment']+=1
        return doc

    def select(_settings,messages,*,purpose):
        examine(messages)
        checks['selector_inputs']+=1
        return {'items':[0]}

    def capture(_settings,messages,*,purpose):
        checks['facts']+=len(examine(messages).get('facts',{}))
        checks['project_inputs']+=1
        raise Captured()

    reviewed=project_research_sources._reviewed
    def check_fixed(index,registered,output,errors,cfg=None):
        initial=len(errors)
        result=reviewed(index,registered,output,errors,cfg)
        checks['fixed_sources']=len(index['sources'])
        checks['binding_files']=sum(len(r.get('bindings',[])) for r in index['sources'])
        checks['fixed_source_errors']=len(errors)-initial
        return result

    with TemporaryDirectory(prefix='sounex-card-preflight-') as tmp, ExitStack() as stack:
        for module in (project_card_edition,project_inventory_evidence,project_research_sources):
            stack.enter_context(patch.object(module,'write_json'))
        stack.enter_context(patch.object(project_inventory_evidence,'complete_json',select))
        stack.enter_context(patch.object(project_card_edition,'complete_json',capture))
        stack.enter_context(patch.object(project_research_sources,'_reviewed',check_fixed))
        with redirect_stdout(io.StringIO()):
            staged=Path(tmp)/'cards.xlsx'
            result=project_card_inventory.refresh_inventory(cfg,output=staged)
            projects=project_cards.build_cards(staged)['projects']
            excerpts=project_card_inventory._seed_tables(staged.read_bytes())[-1]
            checks['retained_excerpts']=sum(bool(e.get('retained')) for group in excerpts.values() for e in group)
            for project in projects:
                try:
                    project_card_edition._choose(cfg,[project],outcomes={})
                except Captured:
                    pass
    unchanged=sha256(workbook.read_bytes()).hexdigest()==original
    failed=(not unchanged or checks['project_inputs']!=len(projects)
            or any(checks[k] for k in ('denied_id_or_path','denied_excerpt_fragment','retained_excerpts','fixed_source_errors'))
            or require_all and not (nodes and all(v['eligible'] for v in nodes.values())))
    return {'passed':not failed,'policy_version':scope,'nodes':nodes,
            'staged':{k:result[k] for k in ('projects','experiments','metrics','figures')},
            **checks,'canonical_workbook_unchanged':unchanged,'provider_calls':0}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config',required=True)
    ap.add_argument('--review-dir',required=True,type=Path)
    ap.add_argument('--history-dir',required=True,type=Path)
    ap.add_argument('--require-all-nodes',action='store_true')
    args=ap.parse_args()
    sys.addaudithook(loopback_only)
    outcome=inspect_inputs(args.config,args.review_dir,args.history_dir,args.require_all_nodes)
    print(json.dumps(outcome,ensure_ascii=False))
    sys.exit(0 if outcome['passed'] else 1)
