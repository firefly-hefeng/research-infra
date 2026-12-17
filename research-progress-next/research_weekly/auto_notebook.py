"""Generate portable, dated Jupyter records from observed experiments and signed-in notes."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
from html import escape
import json
import math
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote, urlencode

from .core import atomic_write_bytes, child, load_config, locked, now, read_text
from .daily_reports import team_sharing_enabled
from .experiment_observations import observation_detail, observation_references
from .mlflow_reader import Reader, RunNotFound, TrackingUnavailable, tracking_uri
from .tracking import experiment_name
from .project_context import notebook_memberships as project_memberships
from . import team_framework
from . import mlflow_record, run_archive


def project_evidence(cfg):
    """Select verbatim excerpts already joined to this manual project and the report's author."""
    path = child(cfg['roots']['team'], 'progress-digest.json')
    framework = team_framework.read(cfg)
    if not path.exists() or framework.get('state') != 'ready' or not framework.get('revision'):
        return {}
    doc = json.loads(read_text(path, 2_000_000))
    live_ids = {p['id'] for level in framework.get('levels', []) for p in level['projects']}
    if not live_ids:
        return {}
    sources = {s['id']:s for s in doc.get('sources', []) if s.get('kind') in ('daily', 'weekly')}
    grouped = {}
    seen = set()
    for project in doc.get('directions', []):
        if project.get('id') not in live_ids:
            continue
        for field in ('done','results','blockers','next'):
            for claim in project.get(field, []):
                for ref in claim['evidence']:
                    source = sources.get(ref['source_id'])
                    if not source or not ref.get('quote') or not source.get('member_id'):
                        continue
                    key = (project['id'],source['member_id'])
                    observation = (key,field,source['id'],ref['quote'])
                    if observation in seen:
                        continue
                    seen.add(observation)
                    result = grouped.setdefault(key, {'revision':doc['revision'], 'period':doc['period'], 'items':[]})
                    result['items'].append({'field':field,'quote':ref['quote'],'source_id':source['id'],
                                            'title':source['title'],'url':source['url'],
                                            'date':source.get('date') or source.get('week')})
    return grouped


def cell_id(label):
    return hashlib.sha256(label.encode()).hexdigest()[:16]


def heading(key, text):
    # Titles originate in training files or user content. Keep them plain even in notebook Markdown.
    safe = escape(' '.join(str(text).splitlines()))
    for token in ('\\', '`', '*', '_', '[', ']', '#', '|'):
        safe = safe.replace(token, '\\' + token)
    return {'cell_type': 'markdown', 'id': cell_id(key), 'metadata': {}, 'source': '## ' + safe}


def raw(key, value):
    return {'cell_type': 'raw', 'id': cell_id(key), 'metadata': {'raw_mimetype': 'text/plain'},
            'source': value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)}


def selected_metrics(keys):
    """Prefer validation/evaluation measures and loss, in a stable order."""
    def rank(name):
        n = name.lower()
        return (0 if any(x in n for x in ('loss', 'auroc', 'accuracy', 'f1', 'wer', 'recall', 'precision')) else 1,
                0 if any(x in n for x in ('val', 'eval', 'test')) else 1, n)
    return sorted(keys, key=rank)[:4]


def plot_cell(key, metric, points):
    pairs = [(p['step'], p['value']) for p in points
             if all(type(p.get(k)) in (float, int) and math.isfinite(p[k]) for k in ('step','value'))]
    if not pairs:
        return None
    pairs.sort(key=lambda p: p[0])
    axis = str(points[0].get('axis') or 'step')
    spec = {
        '$schema': 'https://vega.github.io/schema/vega/v5.json', 'width': 500, 'height': 150,
        'padding': 8, 'autosize': 'pad', 'title': metric,
        'data': [{'name': 'series', 'values': [{'x': x, 'y': y} for x, y in pairs]}],
        'scales': [{'name': name, 'type': 'linear', 'range': extent, 'nice': True, 'zero': False,
                    'domain': {'data': 'series', 'field': name}} for name, extent in [('x','width'), ('y','height')]],
        'axes': [{'orient': 'bottom', 'scale': 'x', 'title': axis, 'tickCount': 6},
                 {'orient': 'left', 'scale': 'y', 'title': metric, 'grid': True, 'tickCount': 4}],
        'marks': [{'type': 'line' if len(pairs) > 1 else 'symbol', 'from': {'data': 'series'},
                   'encode': {'update': {'x': {'scale': 'x','field': 'x'}, 'y': {'scale': 'y','field': 'y'},
                                         'stroke': {'value': '#0369a1'}, 'strokeWidth': {'value': 2}}}}]}
    # All variable values in executable cells are serialized as Python literals.
    code = ('import matplotlib.pyplot as plt\n'
            f'points = {pairs!r}\n'
            'x, y = zip(*points)\n'
            'fig, ax = plt.subplots(figsize=(7.2, 2.6))\n'
            'ax.plot(x, y, marker="." if len(points) == 1 else None)\n'
            f'ax.set(xlabel={axis!r}, ylabel={metric!r})\nfig.tight_layout()\nplt.show()')
    return {'cell_type': 'code', 'id': cell_id(key), 'execution_count': None, 'metadata': {},
            'source': code, 'outputs': [{'output_type': 'display_data', 'metadata': {},
             'data': {'application/vnd.vega.v5+json': spec, 'text/plain': f'{metric} · {len(pairs)} 个观测点'}}]}


def record_cells(key, title, data, history):
    cells = [heading(key, title), raw(key+'/metadata', data)]
    for metric in selected_metrics(history):
        series = {}
        for point in history[metric]:
            series.setdefault(point.get('axis') or 'step', []).append(point)
        for axis, points in series.items():
            cell = plot_cell(key+'/chart/'+metric+'/'+axis, metric, points)
            if cell:
                cells.append(cell)
    return cells


FORMAT = 5
PAGE_SIZE = 100
PREVIEWS = 3
BASE = 'https://rmp.wuwangwo.top/progress'


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def notebook_path(cfg, pid, uid, *, observation=None, run_id=None, catalog_page=None):
    experiment_name(pid, uid)
    base = cfg.get('notebooks', {}).get('capture_state') or cfg['roots']['state']
    root = child(Path(base), 'generated-notebooks', pid)
    if sum(x is not None for x in (observation, run_id, catalog_page)) > 1:
        raise ValueError('请选择一项实验或目录页')
    if catalog_page is not None:
        if type(catalog_page) is not int or catalog_page < 1:
            raise ValueError('目录页无效')
        return child(root, uid, 'catalog', str(catalog_page)+'.ipynb')
    for kind, ident in [('observation', observation), ('run', run_id)]:
        if ident is not None:
            if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{32}', ident):
                raise KeyError(ident)
            return child(root, uid, kind, ident+'.ipynb')
    return child(root, uid+'.ipynb')


@contextmanager
def ledger(cfg):
    base = Path(cfg.get('notebooks', {}).get('capture_state') or cfg['roots']['state'])
    path = child(base, 'generated-notebooks', 'publication.sqlite3')
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=20)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('''CREATE TABLE IF NOT EXISTS files (
            pid TEXT, uid TEXT, kind TEXT, ident TEXT, source TEXT, content TEXT,
            PRIMARY KEY(pid,uid,kind,ident))''')
        db.execute('CREATE TABLE IF NOT EXISTS progress (name TEXT PRIMARY KEY, value INTEGER)')
        run_archive.initialize(db)
        yield db


def load_book_versions(db, pid, uid):
    return {(k, i): (s, c) for k,i,s,c in db.execute(
        'SELECT kind, ident, source, content FROM files WHERE pid=? AND uid=?', (pid,uid))}


def save(cfg, db, path, key, source, content, document):
    # Serialize only the replace+ledger commit for this item. A large initial export never locks a whole book.
    # Hash stripes bound the number of persistent lock files across tens of thousands of observations.
    with locked(cfg, 'notebook-file-' + cell_id('/'.join(key))[:2]):
        old = db.execute('SELECT source,content FROM files WHERE pid=? AND uid=? AND kind=? AND ident=?', key).fetchone()
        if path.is_file() and old == (source, content):
            return path, False
        blob = (json.dumps(document(), ensure_ascii=False, separators=(',', ':'), allow_nan=False)+'\n').encode()
        atomic_write_bytes(path, blob)
        with db:
            db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?)', (*key, source, content))
        return path, True


def notebook(project, member, kind, timestamp, cells):
    return {'nbformat':4, 'nbformat_minor':5, 'metadata':{
        'kernelspec':{'display_name':'Python 3', 'language':'python', 'name':'python3'},
        'language_info':{'name':'python'},
        'research':{'project_id':project['id'], 'member_id':member['id'], 'kind':kind, 'generated_at':timestamp}},
        'cells':cells}


def markdown(key, text):
    return {'cell_type':'markdown', 'id':cell_id(key), 'metadata':{}, 'source':text}


def safe_label(text):
    return heading('label', text)['source'][3:]


def links(cfg, pid, uid, key, value, local, label):
    base = cfg.get('notebooks', {}).get('public_base_url', BASE).rstrip('/')
    url = base+'/api/notebooks/'+quote(pid,safe='')+'/'+quote(uid,safe='')+'/notebook.ipynb?'+urlencode({key:value})
    return f'[{safe_label(label)}]({url}) · [本地副本]({local})'


def record_link(cfg, pid, uid, ref, *, in_catalog=False):
    kind, ident = ref['kind'], ref['id']
    prefix = '..' if in_catalog else quote(uid, safe='')
    return links(cfg, pid, uid, kind, ident, f'{prefix}/{kind}/{ident}.ipynb', ref['title'])


def run_reference(run, *, origin_project=None):
    stamp = run.get('end_time') or run.get('start_time')
    date = datetime.fromtimestamp(stamp/1000, timezone.utc).isoformat() if isinstance(stamp,(int,float)) else ''
    return {'id':run['id'], 'kind':'run', 'title':run.get('name') or run['id'], 'updated_at':date,
            **({'origin_project': origin_project} if origin_project else {}),
            'status':run.get('status'), 'revision':fingerprint(run)}


def _source_projects_for_runs(cfg, pid, uid):
    from .project_mapping import member_source_projects
    return member_source_projects(cfg, pid, uid)


def _resolve_run_reader(cfg, pid, uid, ident):
    last_error = None
    for spid in _source_projects_for_runs(cfg, pid, uid):
        reader = Reader(cfg, spid, uid)
        try:
            return reader, reader.check_run(ident), spid
        except RunNotFound as exc:
            last_error = exc
    raise last_error or RunNotFound()


def references(cfg, pid, uid, *, allow_unavailable=False, archive_candidates=None):
    page = observation_references(cfg,pid,uid)
    refs = [{**r, 'kind':'observation'} for r in page['observations']]
    collectors = []
    for source in page['collectors']:
        collectors.append({**{k:v for k,v in source.items() if k not in ('observed_at','counts')},
                           'counts':{k:v for k,v in source.get('counts',{}).items()
                                     if k not in ('cached_files','parsed_files')}})
    status = 'not_configured'
    if tracking_uri(cfg):
        try:
            run_refs = []
            seen_runs = set()
            source_pids = _source_projects_for_runs(cfg, pid, uid)
            status = 'no_experiment'
            for spid in source_pids:
                reader, token, seen = Reader(cfg, spid, uid), '', set()
                while True:
                    if token in seen:
                        raise TrackingUnavailable()
                    seen.add(token)
                    page = reader.runs(token)
                    if page['tracking_status'] == 'ok':
                        status = 'ok'
                    elif status == 'no_experiment':
                        status = page['tracking_status']
                    for run in page['runs']:
                        if run['id'] in seen_runs:
                            continue
                        seen_runs.add(run['id'])
                        ref = run_reference(run, origin_project=spid if spid != pid else None)
                        run_refs.append(ref)
                        if archive_candidates is not None:
                            fields = run_archive.summary(spid, uid, run, selected_metrics)
                            if fields is not None:
                                archive_candidates[run['id']] = (ref, fields)
                    token = page.get('next_page_token') or ''
                    if not token:
                        break
            refs.extend(run_refs)
        except TrackingUnavailable:
            if not allow_unavailable:
                raise
            status = 'unavailable'
    def order(row):
        value = row['updated_at']
        try:
            return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0
    refs.sort(key=lambda r:(-order(r), r['kind'], r['id']))
    return refs, collectors, status


def linked_entries(entries, ident):
    return [item for item in entries if item.get('run_id') == ident]


def record_source(project, member, ref, entries):
    notes = linked_entries(entries,ref['id']) if ref['kind'] == 'run' else []
    stamp = fingerprint([FORMAT,project,member,ref,notes])
    # Project IDs cannot contain ':'. Preserve existing single-project receipts
    # and bind alias copies to their actual MLflow experiment, even without tags.
    return stamp + ':' + ref['origin_project'] if ref.get('origin_project') else stamp


def fetch_record(cfg, pid, uid, ref, *, run=None, reader=None):
    ident = ref['id']
    if ref['kind'] == 'observation':
        item = observation_detail(cfg,pid,uid,ident)
        if item is None:
            raise KeyError(ident)
        return item
    if reader is None or run is None:
        resolved_reader, resolved_run, _ = _resolve_run_reader(cfg, pid, uid, ident)
        reader = reader or resolved_reader
        run = run or resolved_run
    item = {**run, 'history':{}, 'history_truncated':[], 'history_scope':'至多四项关键指标，每项最多 1000 个观测点'}
    for metric in selected_metrics(run['metrics']):
        series = reader.history(ident, metric)
        item['history'][metric] = series['points']
        if series['truncated']:
            item['history_truncated'].append(metric)
    return item


def obs_reference(item):
    return {k:item[k] for k in ('id','title','updated_at','revision','present')} | {'kind':'observation'}


def preview(item):
    keys = selected_metrics(item.get('metrics', {}))
    sample = {'id':item['id'], 'name':item.get('title') or item.get('name'), 'status':item.get('status'),
              'metrics':{k:item['metrics'][k] for k in keys}}
    history = item.get('history') or {}
    graphs = {}
    for metric in selected_metrics(history)[:2]:
        points = history[metric]
        stride = max(1, math.ceil(len(points)/24))
        series = points[::stride]
        if series and series[-1] != points[-1]:
            series.append(points[-1])
        graphs[metric] = series
    return sample,graphs


def index_archived_book(cfg, db, project, member, candidates, entries, previous, *, only_run=None):
    """Index an official terminal run only when the matching notebook has already been published."""
    pid, uid = project['id'], member['id']
    where = ' WHERE pid=? AND uid=?'
    args = [pid, uid]
    if only_run is not None:
        where += ' AND ident=?'
        args.append(only_run)
    if not previous and not candidates:
        return
    receipts = dict(db.execute("SELECT ident,source FROM files" + where + " AND kind='run'", args))
    present = run_archive.file_ids(cfg, pid, uid)
    current = {}
    for rid, (ref, fields) in candidates.items():
        source = record_source(project, member, ref, entries)
        if rid in present and receipts.get(rid) == source:
            current[rid] = (source, *fields)
    if previous != current:
        with db:
            run_archive.reconcile(db, pid, uid, previous, current)


def materialize(cfg, db, project, member, ref, entries):
    label = '/'.join((project['id'],member['id'],ref['kind'],ref['id']))
    with locked(cfg,'notebook-source-'+cell_id(label)[:2]):
        return materialize_current(cfg, db, project, member, ref, entries)


def materialize_current(cfg, db, project, member, ref, entries):
    pid,uid = project['id'],member['id']
    kind,ident = ref['kind'],ref['id']
    key = (pid,uid,kind,ident)
    path = notebook_path(cfg,pid,uid, **{'observation' if kind=='observation' else 'run_id':ident})
    source = record_source(project,member,ref,entries)
    existing = db.execute('SELECT source FROM files WHERE pid=? AND uid=? AND kind=? AND ident=?',key).fetchone()
    if existing == (source,) and ref.get('status') != 'RUNNING' and path.is_file():
        return path, False
    reader = None
    if kind == 'run':
        reader, run_obj, origin = _resolve_run_reader(cfg, pid, uid, ident)
        item = fetch_record(cfg, pid, uid, ref, run=run_obj, reader=reader)
    else:
        item = fetch_record(cfg, pid, uid, ref)
    if kind == 'observation':
        # An import can update a row between listing the book and loading its record.
        source = record_source(project, member, obs_reference(item), entries)
    else:
        projection = {k:v for k,v in item.items() if k not in ('history','history_truncated','history_scope')}
        current = run_reference(projection, origin_project=origin if origin != pid else None)
        source = record_source(project,member,current,entries)
    appendix = None
    if kind == 'run' and item.get('integration') == 'lab-mlflow/v1' and item.get('status') in ('FINISHED','FAILED','KILLED'):
        appendix = mlflow_record.appendix(reader,ident,item['metrics'])
    content = fingerprint([source,item.get('history'),item.get('history_truncated'),appendix]) if kind=='run' else source

    def document():
        timestamp = now(cfg).isoformat()
        cells = record_cells(kind+'/'+ident, ref['title'], item, item.get('history') or {})
        if kind == 'run':
            for entry in linked_entries(entries, ident):
                cells.extend([heading('note/'+entry['id'],entry['title']), raw('note/data/'+entry['id'],entry)])
        if appendix is not None:
            cells.append(heading('mlflow/title','完整运行记录、逐步指标与产物目录'))
            cells.append(raw('mlflow/record',appendix))
        doc = notebook(project,member,kind,timestamp,cells)
        if kind == 'run':
            doc['metadata']['research']['run_id'] = ident
        if appendix is not None:
            mlflow_record.publish_copy(reader,appendix,doc)
        return doc
    return save(cfg,db,path,key,source,content,document)


def index_document(cfg, project, member, refs, collectors, status, entries, evidence, previews, page):
    pid,uid = project['id'],member['id']
    timestamp = now(cfg).isoformat()
    pages = (len(refs)+PAGE_SIZE-1)//PAGE_SIZE
    title = project['name']+' / '+member['name']
    kind = 'catalog' if page is not None else 'index'
    cells = [heading('title',title + (f' · 实验目录 {page}/{pages}' if page is not None else ''))]
    if page is not None:
        selected = refs[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
        lines = ['- '+record_link(cfg,pid,uid,r,in_catalog=True) for r in selected]
        cells.append(markdown('downloads','\n'.join(lines)))
        return notebook(project,member,kind,timestamp,cells)
    counts = Counter(r['kind'] for r in refs)
    cells.append(raw('provenance',{'生成时间':timestamp, '项目编号':pid,'成员编号':uid,
        '目录实验':counts['observation'],'MLflow 运行':counts['run'],'成员条目':len(entries),
        'MLflow 状态':status,'目录采集覆盖':collectors,
        '读法':'索引预览最近三项，每项最多展示两条抽样曲线。点实验名称打开该次完整记录，包含读到的参数、环境、来源和已采集序列。空指标表示缺少观测。'}))
    for ref,item in previews:
        k = ref['kind']+'/'+ref['id']
        cells.append(markdown('link/'+k,record_link(cfg,pid,uid,ref)))
        summary,graphs = item
        cells.extend(record_cells(k, ref['title'], summary, graphs))
    if pages > 1:
        lines = []
        for n in range(1,pages+1):
            label = f'第 {(n-1)*PAGE_SIZE+1}–{min(n*PAGE_SIZE,len(refs))} 项'
            lines.append('- '+links(cfg,pid,uid,'page',n,f'{uid}/catalog/{n}.ipynb',label))
    else:
        lines = ['- '+record_link(cfg,pid,uid,r) for r in refs]
    if lines:
        cells.extend([heading('directory','完整实验目录'), markdown('downloads','\n'.join(lines))])
    for e in entries:
        cells.extend([heading('entry/'+e['id'],e['title']), raw('entry/data/'+e['id'],e)])
    if evidence.get('items'):
        cells.extend([heading('reports','项目进展原文'), raw('reports/data',evidence)])
    doc = notebook(project,member,kind,timestamp,cells)
    aliases = sorted({ref['origin_project'] for ref in refs if ref.get('origin_project')})
    if aliases:
        doc['metadata']['research']['mlflow_sources'] = aliases
    return doc


def save_index(cfg,db,project,member,refs,collectors,status,entries,evidence,previews,page=None):
    pid,uid = project['id'],member['id']
    selected = refs if page is None else refs[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
    if page is not None and not selected:
        raise KeyError(page)
    path = notebook_path(cfg,pid,uid,catalog_page=page)
    basis = [FORMAT,project,member,cfg.get('notebooks',{}).get('public_base_url',BASE),len(refs),page,selected]
    if page is None:
        basis.extend([collectors,status,entries,evidence,previews])
    source = fingerprint(basis)
    return save(cfg,db,path,(pid,uid,'catalog' if page else 'index',str(page or 0)),source,source,
                lambda:index_document(cfg,project,member,refs,collectors,status,entries,evidence,previews,page))


def summary(cfg,project,member,refs):
    return [(r,preview(fetch_record(cfg,project['id'],member['id'],r))) for r in refs[:PREVIEWS]]


def generate(cfg, project, member, *, observation=None, run_id=None, evidence_index=None, catalog_page=None):
    from .notebooks import book_entries
    if not team_sharing_enabled(cfg):
        raise ValueError('此工作区尚未启用团队共享')
    pid,uid = project['id'],member['id']
    notebook_path(cfg,pid,uid,observation=observation,run_id=run_id,catalog_page=catalog_page)
    with ledger(cfg) as db:
        if observation:
            item = observation_detail(cfg,pid,uid,observation)
            if item is None:
                raise KeyError(observation)
            return materialize(cfg,db,project,member,obs_reference(item),[])
        if run_id:
            if not tracking_uri(cfg):
                raise KeyError(run_id)
            previous = run_archive.previous_rows(db,pid,uid,run_id)
            _, run, source_pid = _resolve_run_reader(cfg, pid, uid, run_id)
            ref = run_reference(run, origin_project=source_pid if source_pid != pid else None)
            entries = book_entries(cfg,pid,uid)
            result = materialize(cfg,db,project,member,ref,entries)
            fields = run_archive.summary(source_pid,uid,run,selected_metrics)
            candidates = {run_id:(ref,fields)} if fields is not None else {}
            index_archived_book(cfg,db,project,member,candidates,entries,previous,only_run=run_id)
            return result
        from .experiment_observations import cached_book_visible
        use_current = not notebook_path(cfg,pid,uid).is_file() or not cached_book_visible(cfg,pid,uid)
        refs,collectors,status = references(cfg,pid,uid,allow_unavailable=catalog_page is None and use_current)
        if catalog_page is not None:
            return save_index(cfg,db,project,member,refs,collectors,status,[],{},[],catalog_page)
        index = evidence_index if evidence_index is not None else project_evidence(cfg)
        return save_index(cfg,db,project,member,refs,collectors,status,book_entries(cfg,pid,uid),
                          index.get((pid,uid),{}),summary(cfg,project,member,refs))


def publish(cfg, *, batch_size=256, drain=False):
    from .notebooks import book_entries
    if not team_sharing_enabled(cfg):
        raise ValueError('此工作区尚未启用团队共享')
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError('每批至少生成一份实验本')
    counts = Counter(updated=0, unchanged=0, materialized=0, pending=0, failed=0)
    evidence = project_evidence(cfg)
    books = [({'id':p['id'],'name':p['name']},m) for p in project_memberships(cfg) for m in p['members']]
    with ledger(cfg) as db:
        cursor = db.execute("SELECT value FROM progress WHERE name='book'").fetchone()
        offset = cursor[0]%len(books) if cursor and books else 0
        books = books[offset:]+books[:offset]
        available = math.inf if drain else batch_size
        # Rotate the first book each cycle so busy multi-member installations make progress everywhere.
        with db:
            db.execute("INSERT OR REPLACE INTO progress VALUES ('book',?)",(offset+1,))
        for project,member in books:
            pid,uid = project['id'],member['id']
            try:
                previous = run_archive.previous_rows(db,pid,uid)
                candidates = {}
                refs,collectors,status = references(cfg,pid,uid,allow_unavailable=True,archive_candidates=candidates)
                entries = book_entries(cfg,pid,uid)
                # An outage must neither erase the last combined catalogue nor block filesystem-only capture.
                if status=='unavailable':
                    counts['tracking_unavailable'] += 1
                if status!='unavailable' or not notebook_path(cfg,pid,uid).is_file():
                    previews = summary(cfg,project,member,refs)
                    _,changed = save_index(cfg,db,project,member,refs,collectors,status,entries,evidence.get((pid,uid),{}),previews)
                    counts['updated' if changed else 'unchanged'] += 1
                    if len(refs)>PAGE_SIZE:
                        for page in range(1, (len(refs)+PAGE_SIZE-1)//PAGE_SIZE + 1):
                            save_index(cfg,db,project,member,refs,collectors,status,[],{},[],page)
                known = load_book_versions(db,pid,uid)
                book_root = notebook_path(cfg,pid,uid).with_suffix('')
                present = {kind:{p.stem for p in (book_root/kind).glob('*.ipynb')} for kind in ('observation','run')}
                for ref in refs:
                    kind,ident = ref['kind'],ref['id']
                    saved = known.get((kind,ident))
                    source = record_source(project,member,ref,entries)
                    if saved and saved[0] == source and ident in present[kind] and ref.get('status') != 'RUNNING':
                        continue
                    if available < 1:
                        counts['pending'] += 1
                        continue
                    available -= 1
                    try:
                        _,changed = materialize(cfg,db,project,member,ref,entries)
                        counts['materialized'] += int(changed)
                    except (OSError, KeyError, ValueError, TrackingUnavailable, RunNotFound) as exc:
                        counts['failed'] += 1
                        print(f'{pid}/{uid}/{ident} {type(exc).__name__}',flush=True)
                if status in ('ok', 'no_experiment'):
                    index_archived_book(cfg,db,project,member,candidates,entries,previous)
            except (OSError, KeyError, ValueError, TrackingUnavailable, RunNotFound) as exc:
                counts['failed'] += 1
                print(f'{pid}/{uid} {type(exc).__name__}',flush=True)
    return dict(counts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    parser.add_argument('--batch-size',type=int,default=256)
    parser.add_argument('--drain',action='store_true',help='首次回填：本次遍历完成全部待生成实验本')
    args = parser.parse_args()
    counts = publish(load_config(args.config),batch_size=args.batch_size,drain=args.drain)
    print(json.dumps(counts))
    raise SystemExit(1 if counts.get('failed') else 0)
