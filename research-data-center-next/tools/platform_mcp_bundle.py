"""Bounded projections of already published library cards and team project contexts.

This module never opens member files. A locator identifies a registered directory or
a historical storage observation. The reader's effective UID must still check access.
"""
import hashlib
import json
import math
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

try:
    from .platform_mcp_source import REGISTRY_ID, PATHS, NotFound, Unavailable
except ImportError:
    from platform_mcp_source import REGISTRY_ID, PATHS, NotFound, Unavailable

SECTIONS = ('overview', 'specification', 'locations', 'evidence', 'runs')
ROOTS = {'dataset': 'datasets', 'model': 'models', 'bench': 'bench'}
NON_PAYLOAD = {'restricted_located', 'access_limited', 'source_only', 'application_pending', 'held_elsewhere',
               'unlocated', 'identity_unresolved', 'download_incomplete', 'empty'}
SENSITIVE = re.compile(r'(?:/(?:data/users|home|root|Users|private|etc|var/lib|run/secrets)(?:/|\b)|'
                       r'[A-Za-z]:[\\/]|(?:^|\s)(?:sudo|bash|sh|curl|wget|python[23]?|torchrun)\s|'
                       r'(?:password|authorization|api[_-]?key|token|secret)\s*[:=])', re.I)
BLOCK_NAMES = {'private', 'personal', 'secrets', 'credentials', 'restricted', '受限', '私人', '个人'}
ASSET_FIELDS = ('description', 'tasks', 'modalities', 'languages', 'collection', 'annotations', 'splits',
                'protocol', 'metric', 'framework', 'model_architectures', 'diseases', 'biological_models',
                'usage', 'limitations', 'license', 'citation')
PROJECT_FIELDS = ('methods', 'results', 'limitations', 'next_steps', 'coverage')
EVIDENCE = {
    'result_evidence': ('id', 'text', 'metric', 'dataset', 'protocol', 'revision', 'trace_status', 'source_ids'),
    'experiments': ('id', 'name', 'date', 'question', 'method', 'dataset', 'protocol', 'result', 'limitation', 'run_refs'),
    'metrics': ('experiment_id', 'name', 'value', 'unit', 'scope'),
    'observations': ('observation_id', 'version', 'node', 'state', 'source_modified_at'),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def args(kind, ids, sections, limit):
    if kind not in ('asset', 'project'):
        raise ValueError('kind 必须为 asset 或 project。')
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 8
            or any(not isinstance(i, str) or not REGISTRY_ID.fullmatch(i) for i in ids)):
        raise ValueError('请提交 1 至 8 个已查询到的稳定 ID。')
    sections = ['overview', 'locations'] if sections is None else sections
    if (not isinstance(sections, list) or not 1 <= len(sections) <= len(SECTIONS)
            or any(not isinstance(s, str) or s not in SECTIONS for s in sections)):
        raise ValueError('sections 可使用 overview、specification、locations、evidence、runs。')
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('分节 limit 须为 1 至 10。')
    return list(dict.fromkeys(ids)), list(dict.fromkeys(sections))


def safe_value(value, limit, clipped, key):
    if isinstance(value, str):
        if SENSITIVE.search(value) or any(ord(c) < 32 and c not in '\r\n\t' for c in value):
            clipped.add(key)
            return None
        v = value.strip()
        if len(v) > 420:
            clipped.add(key)
            v = v[:420] + '…'
        return v or None
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    if isinstance(value, list):
        if len(value) > limit:
            clipped.add(key)
        vals = [safe_value(v, limit, clipped, key) for v in value[:limit] if type(v) in (str, int, float)]
        return [v for v in vals if v is not None] or None
    return None


def fields(obj, keys, limit):
    clipped, data, missing = set(), {}, []
    for k in keys:
        val = safe_value(obj.get(k), limit, clipped, k)
        if val is not None:
            data[k] = val
        else:
            missing.append(k)
    return {'status': 'ok' if data else 'not_published', 'fields': data, 'missing_fields': missing,
            'clipped_or_withheld_fields': sorted(clipped)}


def collection(items, limit, total=None, **extra):
    size = len(items) if total is None else total
    return {'status': 'ok' if size else 'empty', 'items': items[:limit], 'total': size,
            'truncated': size > len(items[:limit]), **extra}


def safe_path(path, scope, kind, root=False):
    if not isinstance(path, str) or len(path) > 600 or not path.startswith('/'):
        return False
    p = PurePosixPath(path)
    if (str(p) != path or any(x.startswith('.') or x.casefold() in BLOCK_NAMES or
            not re.fullmatch(r'[\w.+() -]{1,180}', x) for x in p.parts[1:])):
        return False
    prefix = ('/', 'data', 'share', ROOTS[kind])
    if root:
        return p.parts[:4] == prefix and len(p.parts) == 5
    # Indexed probes sometimes concern a single participant file. This public locator
    # never repeats those filenames or promotes their parent to a verified asset root.
    if p.suffix.casefold() in {'.wav','.flac','.mp3','.m4a','.mp4','.csv','.tsv','.jsonl','.xlsx','.nii','.srt','.txt'}:
        return False
    if scope == 'share':
        return p.parts[:4] == prefix and len(p.parts) >= 5
    if scope == 'share_cold':
        return p.parts[:3] == ('/', 'data', 'share_cold') and len(p.parts) >= 4
    return scope in ('101','47') and p.parts[:3] in (('/', 'data', 'datasets'), ('/', 'data', 'models')) and len(p.parts) >= 4


def asset(row, sections, limit):
    card = row.get('card') or {}
    meta, rec = card.get('metadata') or {}, card.get('storage_review') or {}
    kind = row['kind']
    if kind not in ROOTS:
        raise ValueError('unrecognized kind')
    state = rec.get('state')
    version = fields({'version':row.get('version') or meta.get('version')}, ('version',), 1)['fields'].get('version')
    out = {}
    if 'overview' in sections:
        out['overview'] = fields({**row, 'version':version, 'quantity':row.get('count_label') or card.get('size')},
                                 ('kind','title','summary','quantity','version','observed_at','status'), limit)
    if 'specification' in sections:
        out['specification'] = fields(meta, ASSET_FIELDS, limit)
        out['specification']['usage_rights'] = 'member_verification_required'
    if 'locations' in sections:
        locations = []
        direct = row.get('shared_location') or card.get('location')
        def add(node, path, role, scope, source, stamp):
            locations.append({'node':node, 'path':path, 'role':role, 'scope':scope, 'source':source,
                              'version':version, 'observed_at':safe_value(stamp, 1, set(), 'time'),
                              'access':'member_check_required'})
        if state not in NON_PAYLOAD:
            review_paths = {v.get('path') for v in rec.get('locations', []) if isinstance(v, dict)}
            # Storage review can copy an observed file into both location fields. Never upgrade it into a root.
            if safe_path(direct, 'share', kind, root=True) and (direct not in review_paths or row.get('source') == 'shared'):
                add('shared', direct, 'asset_root', 'share', 'shared_location' if row.get('shared_location') else
                    'card.location', row.get('observed_at') or card.get('observed_at'))
            for entry in rec.get('locations', []):
                scope, path = entry.get('scope'), entry.get('path')
                if safe_path(path, scope, kind) and not any(v['path'] == path and v['scope'] == scope for v in locations):
                    add('shared' if scope in ('share','share_cold') else scope, path, 'observed_location',
                        scope, 'card.storage_review.locations', rec.get('checked_at'))
        out['locations'] = collection(locations, limit, storage_state=state)
        if not locations:
            out['locations']['status'] = 'withheld' if state in {'access_limited','restricted_located'} else 'not_published'
    if 'evidence' in sections:
        out['evidence'] = fields({**card, 'storage_state':state, 'checked_at':rec.get('checked_at')},
                                ('evidence','formats','size','versions','storage_state','checked_at'), limit)
    if 'runs' in sections:
        out['runs'] = {'status':'not_applicable'}
    return out


def project(obj, sections, limit, ident):
    pr = obj.get('project') or {}
    if pr.get('id') != ident:
        raise ValueError('unverified project identity')
    out, counts = {}, obj.get('counts') or {}
    if 'overview' in sections:
        out['overview'] = fields(pr, ('id','name','stage','overview','progress','abstract','version','as_of'), limit)
    if 'specification' in sections:
        out['specification'] = fields(pr, PROJECT_FIELDS, limit)
    if 'locations' in sections:
        out['locations'] = {**collection([], limit), 'status':'not_published', 'reason':'member_project_binding_required'}
    if 'evidence' in sections:
        groups = {}
        for key, keys in EVIDENCE.items():
            if key not in obj and key not in counts:
                groups[key] = {'status':'not_published', 'items':[], 'total':None, 'truncated':None}
                continue
            records = obj.get(key, [])
            vals = [fields(v, keys, limit) for v in records[:limit]]
            groups[key] = collection(vals, limit, counts.get(key, len(records)))
        out['evidence'] = {'groups':groups, 'status':'ok' if any(v['status']=='ok' for v in groups.values()) else
                           'empty' if all(v['status']=='empty' for v in groups.values()) else 'not_published'}
    if 'runs' in sections:
        status = obj.get('mlflow_archive_status')
        if status != 'ok':
            out['runs'] = {'status':status if status in ('unavailable','not_indexed') else 'not_published',
                           'items':[], 'total':None, 'truncated':None}
        else:
            vals = []
            for v in obj.get('mlflow_runs', [])[:limit]:
                rid = v.get('run_id','')
                if not re.fullmatch(r'[0-9a-f]{32}',rid):
                    raise ValueError('invalid archived run id')
                clean = fields(v, ('run_id','status','start_time','end_time'), limit)['fields']
                metrics = v.get('metrics') or {}
                safe = {k:value for k,value in metrics.items() if re.fullmatch(r'[\w./ -]{1,100}',k)
                        and not k.startswith('/') and type(value) in (int,float) and math.isfinite(value)}
                clean['metrics'] = dict(list(safe.items())[:limit])
                clean['metric_count'] = len(safe)
                url = urlsplit(v.get('notebook_url') or '')
                if (url.scheme in ('','https') and url.netloc in ('','rmp.wuwangwo.top')
                        and re.fullmatch(r'/progress/api/notebooks/'+re.escape(ident)+r'/[A-Za-z0-9._-]+/notebook\.ipynb',url.path)
                        and url.query=='run='+rid and not url.fragment):
                    clean['notebook_url'] = v['notebook_url']
                vals.append(clean)
            out['runs'] = collection(vals, limit, counts['mlflow_runs'], revision=obj.get('mlflow_revision'))
    return out


SECTION_BYTES = 6144


def _bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode())


def bound_section(sec):
    """Keep this view within its UTF-8 budget; retain counts, source and detail links."""
    if _bytes(sec) <= SECTION_BYTES:
        return
    sec['size_truncated'] = True
    groups = list(sec.get('groups', {}).values()) or [sec]
    while _bytes(sec) > SECTION_BYTES:
        pages = [g for g in groups if g.get('items')]
        if pages:
            group = max(pages, key=lambda g: _bytes(g['items']))
            group['items'].pop()
            group['truncated'] = True
            continue
        visible = sec.get('fields', {})
        if not visible:
            raise ValueError('Unexpected oversized section metadata')
        key = max(visible, key=lambda k: _bytes(visible[k]))
        value = visible[key]
        if isinstance(value, list) and len(value) > 1:
            visible[key] = value[:max(1,len(value)//2)]
        elif isinstance(value, str) and len(value) > 40:
            visible[key] = value[:len(value)//2] + '…'
        else:
            visible.pop(key)
        sec['clipped_or_withheld_fields'] = sorted(set(sec['clipped_or_withheld_fields']) | {key})


def build(source, kind, ids, sections=None, limit=5):
    order, sections = args(kind, ids, sections, limit)
    reads, issues, results = [], [], []
    lookup = {}
    if kind == 'asset':
        try:
            snapshot, origin = source.get('library')
            records = snapshot['items']
            if not isinstance(records,list):
                raise ValueError('library must contain a list')
            for row in records:
                rid = row.get('id') or row.get('registry_id')
                if rid in order:
                    if rid in lookup:
                        lookup[rid] = None  # duplicate identity fails closed for that item only
                    else:
                        lookup[rid] = row
            reads.append(origin)
        except (Unavailable, OSError, KeyError, TypeError, AttributeError, ValueError):
            reads.append({'key':'library','path':PATHS['library'],'status':'failed'})
            issues.append({'source':PATHS['library'],'message':'资源目录不可用。'})
    for ident in order:
        key = 'library' if kind == 'asset' else 'project'
        path = PATHS[key].format(identity=ident)
        item = {'id':ident, 'kind':kind, 'source':path, 'status':'ok', 'sections':{}}
        results.append(item)
        try:
            if kind == 'asset':
                if reads[0]['status'] != 'ok':
                    item['status'] = 'unavailable'
                    continue
                if ident not in lookup:
                    item['status'] = 'not_found'
                    continue
                selected = asset(lookup[ident], sections, limit)
                follow = {'tool':'asset_catalog','arguments':{'asset_id':ident}}
            else:
                obj, origin = source.get('project', identity=ident, query={'offset':0,'limit':limit})
                reads.append(origin)
                selected = project(obj, sections, limit, ident)
                follow = {'tool':'project_context','arguments':{'project_id':ident,'offset':0,'limit':limit}}
                item['source_revision'] = safe_value(obj.get('revision'), 1, set(), 'revision')
                if obj.get('next_offset') is not None:
                    item['next_page'] = {'tool':'project_context','arguments':{'project_id':ident,
                                         'offset':obj['next_offset'],'limit':limit}}
            for section in selected.values():
                bound_section(section)
            item.update(sections=selected, detail=follow, projection_revision=digest(selected))
            if any(v.get('status')=='unavailable' for v in selected.values()):
                item['status']='partial'
                issues.append({'source':path,'id':ident,'message':'一项已请求的证据来源不可用。'})
        except NotFound:
            reads.append({'key':key,'path':path,'status':'ok'})
            item['status'] = 'not_found'
        except (Unavailable, OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            if kind == 'project' and not any(r.get('key')=='project' and path in r.get('path','') for r in reads):
                reads.append({'key':key,'path':path,'status':'failed'})
            item['status']='unavailable'
            issues.append({'source':path,'id':ident,'message':'公开来源未能提供有效的分节记录。'})
    return {'kind':kind, 'sections':sections, 'requested':len(ids), 'unique':len(order), 'section_bytes':SECTION_BYTES,
            'returned':sum(r['status'] in ('ok','partial') for r in results), 'items':results}, reads, issues
