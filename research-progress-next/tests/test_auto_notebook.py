import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_weekly import auto_notebook as auto
from research_weekly import notebooks
from test_system import env


def test_notebook_keeps_step_and_epoch_on_separate_axes():
    history = {'loss':[{'step':1,'value':1.2,'axis':'epoch'}, {'step':200,'value':0.8,'axis':'step'}]}
    charts = [cell for cell in auto.record_cells('run','run',{},history) if cell['cell_type'] == 'code']
    assert len(charts) == 2
    specs = [c['outputs'][0]['data']['application/vnd.vega.v5+json'] for c in charts]
    assert {spec['axes'][0]['title'] for spec in specs} == {'epoch','step'}
    assert all(len(spec['data'][0]['values']) == 1 for spec in specs)


P = {'id':'H-001','name':'项目'}
M = {'id':'alice','name':'成员'}


@pytest.fixture
def captures(env, tmp_path, monkeypatch):
    cfg,app,_ = env
    cfg['notebooks'] = {'capture_state':str(tmp_path/'capture')}
    rows = {}
    for i in range(105):
        ident = f'{i:032x}'
        rows[ident] = {'id':ident,'title':f'试验 {i}', 'revision':1, 'present':True,
                       'updated_at':'2026-11-30T11:00:00Z', 'observed_at':'2026-11-30T11:01:00Z',
                       'metrics':{'loss':0.5}, 'environment':{'python':'3.11'}, 'conditions':{'seed':2},
                       'dataset':{'source':'train.csv'}, 'history':{'loss':[{'step':1, 'value':1}, {'step':2,'value':.5}]}}
    source = {'node':'101','status':'ok','path':'/data/owned','observed_at':'initial',
              'counts':{'parsed_files':3,'cached_files':2,'read_errors':0}}
    calls=[]
    def refs(cfg, pid, uid):
        return {'observations':[{k:v for k,v in row.items() if k in ('id','title','revision','present','updated_at')}
                                for row in rows.values()] if uid=='alice' else [], 'collectors':[source]}
    def detail(cfg,pid,uid,ident):
        calls.append(ident)
        return rows.get(ident) if pid==P['id'] and uid=='alice' else None
    roster = lambda _: [{**P,'members':[M,{'id':'bob','name':'乙'}]}]
    evidence = {(P['id'],M['id']):{'revision':21,'period':{},'items':[{'quote':'确切报告原文','url':'#team'}]}}
    monkeypatch.setattr(auto,'project_memberships',roster)
    monkeypatch.setattr(notebooks,'project_memberships',roster)
    monkeypatch.setattr(auto,'observation_references',refs)
    monkeypatch.setattr(auto,'observation_detail',detail)
    monkeypatch.setattr(auto,'project_evidence',lambda _:evidence)
    monkeypatch.setattr(auto,'tracking_uri',lambda _:'')
    return cfg,app,rows,source,calls


def document(path):
    doc=json.loads(path.read_text(encoding='utf8'))
    assert (doc['nbformat'],doc['nbformat_minor'])==(4,5)
    assert len({c['id'] for c in doc['cells']})==len(doc['cells'])
    return doc


def test_index_pages_links_materialization_and_idempotence(captures):
    cfg,_,rows,source,calls = captures
    index,changed = auto.generate(cfg,P,M)
    assert changed and index.is_file() and index.is_relative_to(Path(cfg['notebooks']['capture_state']))
    doc=document(index)
    assert len(calls)==3 and '确切报告原文' in str(doc)
    assert '?page=2' in str(doc) and 'alice/catalog/2.ipynb' in str(doc)
    charts = [c for c in doc['cells'] if c['cell_type']=='code']
    assert len(charts)==3
    for cell in charts:
        compile(cell['source'],'chart','exec')
        assert cell['outputs'][0]['data']['application/vnd.vega.v5+json']['data'][0]['values'][-1]=={'x':2,'y':.5}
    calls.clear()
    page,_=auto.generate(cfg,P,M,catalog_page=2)
    assert not calls and str(document(page)).count('?observation=')==5
    assert '../observation/' in str(document(page))
    with pytest.raises(KeyError):
        auto.generate(cfg,P,M,catalog_page=3)
    assert not calls
    ident=next(iter(rows))
    item,changed=auto.generate(cfg,P,M,observation=ident)
    assert changed and item.is_file() and 'train.csv' in str(document(item))
    old_index,old_record=index.stat().st_mtime_ns,item.stat().st_mtime_ns
    source.update(observed_at='next scan');source['counts'].update(parsed_files=0,cached_files=5)
    rows[ident]['observed_at']='2026-11-30T13:31:00Z'
    assert auto.generate(cfg,P,M)[1] is False and auto.generate(cfg,P,M,observation=ident)[1] is False
    assert index.stat().st_mtime_ns==old_index and item.stat().st_mtime_ns==old_record
    old_note=item.read_bytes()
    rows[ident].update(revision=2,metrics={'loss':.32})
    assert auto.generate(cfg,P,M,observation=ident)[1] is True and old_note!=item.read_bytes()


def test_empty_scope_and_read_before_cache(captures):
    cfg,app,rows,_,_ = captures
    ident=next(iter(rows))
    auto.generate(cfg,P,M,observation=ident)
    with pytest.raises(KeyError):
        auto.generate(cfg,P,{'id':'bob','name':'乙'},observation=ident)
    with pytest.raises((ValueError,KeyError)):
        auto.generate(cfg,P,M,observation='../alice')
    r=app.test_client().get(f'/api/notebooks/H-001/bob/notebook.ipynb?observation={ident}')
    assert r.status_code==404
    empty,_=auto.generate(cfg,P,{'id':'bob','name':'乙'})
    assert not [c for c in document(empty)['cells'] if c['cell_type']=='code']
    assert '确切报告原文' not in str(document(empty))
    cfg['demo']=False;cfg['security']['team_reports_shared']=False
    assert app.test_client().get(f'/api/notebooks/H-001/alice/notebook.ipynb?observation={ident}').status_code==403


def test_background_batch_and_drain(captures):
    cfg,_,rows,_,calls=captures
    batch=auto.publish(cfg,batch_size=2)
    assert batch['materialized']==2 and batch['pending']==len(rows)-2 and not batch['failed']
    batch=auto.publish(cfg,drain=True)
    assert batch['materialized']==len(rows)-2 and not batch['pending']
    calls.clear()
    assert auto.publish(cfg,drain=True)['materialized']==0 and len(calls)<=3
    second=auto.notebook_path(cfg,'H-001','alice',catalog_page=2)
    assert second.exists() and len(list(second.parents[1].glob('observation/*.ipynb')))==len(rows)


def test_tracking_pages_active_update_and_preserve_previous_file(captures,monkeypatch):
    cfg,_,rows,_,_=captures
    rows.clear()
    first,second='a'*32,'b'*32
    runs={r:{'id':r,'name':r,'start_time':123000,'status':'RUNNING' if r==first else 'FINISHED',
             'params':{'seed':'3'},'environment':{'python':'3.13'},'datasets':[],'metrics':{'loss':0.5}} for r in (first,second)}
    points=[{'step':0,'value':.5}]
    tokens=[]
    class Tracker:
        def __init__(self,cfg,pid,uid):
            self.owned = (pid,uid)==('H-001','alice')
        def runs(self,token):
            tokens.append(token)
            return {'runs':[runs[second if token else first]] if self.owned else [],'tracking_status':'ok',
                    'next_page_token':'page2' if self.owned and not token else ''}
        def check_run(self,ident):
            if not self.owned: raise auto.RunNotFound()
            return runs[ident]
        def history(self,ident,metric):
            if points is None: raise auto.TrackingUnavailable()
            return {'points':points,'truncated':True}
    monkeypatch.setattr(auto,'tracking_uri',lambda cfg:'on')
    monkeypatch.setattr(auto,'Reader',Tracker)
    assert auto.publish(cfg,drain=True)['materialized']==2 and 'page2' in tokens
    direct,_=auto.generate(cfg,P,M,run_id=first)
    assert 'history_truncated' in str(document(direct))
    assert not auto.generate(cfg,P,M,run_id=first)[1]
    points.append({'step':1,'value':.5})
    assert auto.generate(cfg,P,M,run_id=first)[1]
    valid=direct.read_bytes()
    points=None
    with pytest.raises(auto.TrackingUnavailable):
        auto.generate(cfg,P,M,run_id=first)
    assert direct.read_bytes()==valid
    with pytest.raises(auto.RunNotFound):
        auto.generate(cfg,P,{'id':'bob','name':'乙'},run_id=first)
