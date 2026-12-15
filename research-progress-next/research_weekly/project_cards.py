"""Build reader-facing project cards from one immutable inventory workbook."""
from base64 import b64decode
from binascii import Error as Base64Error
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from os import fstat
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from flask import Blueprint, abort, current_app, jsonify, request, send_file
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .team_inventory import CANDIDATE_FIELDS, cell_text, source_path


blueprint = Blueprint('project_cards', __name__, url_prefix='/api/team/project-cards')
IMAGE_SIGNATURES = {'image/png': b'\x89PNG\r\n\x1a\n', 'image/jpeg': b'\xff\xd8\xff'}
# A slash between words is common in project descriptions (低/中/高 or 代码/镜像/权重).
# Accept an attached path only when it starts at a known Unix filesystem root.
SERVER_PATH = re.compile(
    r"""(?:(?<![/\w])/(?:[\w.+@~-]+/)+|(?<![/A-Za-z0-9])/(?:data|home|mnt|opt|srv|tmp|var|Users|root|workspace)/)"""
    r"""[^\s，。；、：（）《》"'<>\]\[()`]*"""
)
PROJECT_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}')
MAX_IMAGE_BYTES = 16 * 1024 * 1024
PROJECTS = '项目卡片'
EXPERIMENTS = '卡片实验'
METRICS = '卡片指标'
FIGURES = '卡片图表'
IMAGE_PARTS = '卡片图像'


def public_text(value):
    return SERVER_PATH.sub('项目目录', cell_text(value).strip())


def public_id(value):
    ident = cell_text(value).strip()
    if '/' in ident or '\\' in ident:
        return 'id-' + sha256(ident.encode()).hexdigest()[:24]
    return ident


def strings(value):
    """A scalar is one statement; a JSON array preserves individual statements."""
    if not isinstance(value, str) or not value.strip().startswith('['):
        text = public_text(value)
        return [text] if text else []
    try:
        items = json.loads(value)
    except ValueError:
        return [public_text(value)]
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        raise ValueError('项目卡的文字列表格式有误')
    return list(dict.fromkeys(text for item in items if (text := public_text(item))))


def sheet_rows(book, name, required):
    if name not in book.sheetnames:
        raise ValueError(f'盘点表缺少工作表「{name}」')
    sheet = book[name]
    if sheet.sheet_state != 'visible' and name != IMAGE_PARTS:
        return
    rows = iter(sheet.values)
    next(rows, None)
    next(rows, None)
    headers = [cell_text(value).strip() for value in next(rows, ())]
    columns = {h for h in headers if h}
    if not set(required) <= columns or len(columns) != sum(bool(h) for h in headers):
        raise ValueError(f'「{name}」表头无效')
    for row in rows:
        if any(value is not None and value != '' for value in row):
            yield dict(zip(headers, row))


def project(row):
    pid = cell_text(row.get('project_id')).strip()
    if not PROJECT_ID.fullmatch(pid):
        raise ValueError('项目卡缺少正式项目编号')
    result = {key: public_text(row.get(key)) for key in (
        'name', 'level', 'section', 'stage', 'version', 'overview', 'progress', 'as_of', 'coverage')}
    for key in ('members', 'owners', 'methods', 'results', 'limitations', 'next_steps'):
        result[key] = strings(row.get(key))
    for key in ('research_context', 'training_evidence'):
        items = json.loads(row.get(key) or '[]')
        if not isinstance(items, list) or len(items) > 40 or any(
                not isinstance(item, dict) or not isinstance(item.get('text'), str) for item in items):
            raise ValueError('项目研究来源格式有误')
        result[key] = [{**item, 'text': public_text(item['text'])} for item in items]
    return {**result, 'id': pid, 'experiments': [], 'metrics': [], 'figures': [], 'result_evidence': []}


def legacy_cards(book):
    """Pre-card workbooks contain candidates. Group only explicit formal assignments."""
    groups = defaultdict(list)
    for row in sheet_rows(book, '项目总表', [CANDIDATE_FIELDS['id']]):
        pid = cell_text(row.get(CANDIDATE_FIELDS['project_id'])).strip()
        if PROJECT_ID.fullmatch(pid):
            groups[pid].append({key: public_text(row.get(column)) for key, column in CANDIDATE_FIELDS.items()})
    cards = []
    for pid, rows in groups.items():
        card = project({'project_id': pid})
        names = {r['name'] for r in rows if r['name']}
        card['name'] = names.pop() if len(names) == 1 else pid
        for source, field in [('question', 'overview'), ('progress', 'progress'), ('result', 'results'),
                              ('limitation', 'limitations'), ('next_step', 'next_steps')]:
            values = list(dict.fromkeys(r[source] for r in rows if r[source]))
            card[field] = '\n'.join(values) if field in ('overview', 'progress') else values
        card['coverage'] = '来自已归并的盘点记录，实验明细尚未登记。'
        cards.append(card)
    return cards


def experiment(row):
    kind = cell_text(row.get('type')).strip()
    aliases = {'训练类': 'training', '探索类': 'exploration', 'training': 'training', 'exploration': 'exploration'}
    record = {key: public_text(row.get(key)) for key in (
        'name', 'status', 'date', 'question', 'method', 'dataset', 'protocol', 'result')}
    return {**record, 'id': public_id(row.get('experiment_id')), 'type': aliases.get(kind, 'unknown'),
            'limitation': public_text(row.get('limitations')), 'run_refs': [public_id(v) for v in strings(row.get('run_refs'))],
            'version': public_text(row.get('version'))}


def cell(value):
    if value is None or isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return value
    if isinstance(value, str):
        return public_text(value)
    raise ValueError('绘图或指标包含无效数据')


def figure(row, data):
    record = {key: public_text(row.get(key)) for key in ('title', 'caption', 'kind')}
    record.update(id=public_id(row.get('figure_id')), experiment_id=public_id(row.get('experiment_id')))
    for key in ('alt', 'x_label', 'y_label', 'unit', 'license', 'attribution', 'license_text'):
        record[key] = public_text(data.get(key))
    if record['kind'] not in ('line', 'bar', 'table', 'image'):
        raise ValueError('未知的项目图表类型')
    columns, rows = data.get('columns', []), data.get('rows', [])
    if (not isinstance(columns, list) or not all(isinstance(v, str) for v in columns)
            or not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != len(columns) for r in rows)):
        raise ValueError('图表数据与列名不一致')
    record['columns'] = [public_text(c) for c in columns]
    record['rows'] = [[cell(v) for v in r] for r in rows]
    return record


def image_asset(parts, descriptor):
    """A registered image is contained in this workbook; never resolve external filenames."""
    mime = descriptor.get('mime')
    if mime not in IMAGE_SIGNATURES or not parts or sorted(parts) != list(range(len(parts))):
        return None
    if sum(len(part) for part in parts.values()) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        return None
    try:
        data = b64decode(''.join(parts[n] for n in range(len(parts))), validate=True)
    except (Base64Error, ValueError):
        return None
    digest = sha256(data).hexdigest()
    if (digest != descriptor.get('sha256') or len(data) > MAX_IMAGE_BYTES
            or not data.startswith(IMAGE_SIGNATURES[mime])):
        return None
    return digest, mime, data


def generated_cards(book, revision):
    projects = {}
    for row in sheet_rows(book, PROJECTS, ['project_id', 'name']):
        item = project(row)
        if item['id'] in projects or not item['name']:
            raise ValueError('重复的项目编号或项目名称缺失')
        projects[item['id']] = item

    experiment_ids = set()
    for row in sheet_rows(book, EXPERIMENTS, ['project_id', 'experiment_id', 'name', 'type']):
        pid = public_id(row['project_id'])
        item = experiment(row)
        pair = (pid, item['id'])
        if pid not in projects or not item['id'] or not item['name'] or pair in experiment_ids:
            raise ValueError('实验编号或归属无效')
        experiment_ids.add(pair)
        projects[pid]['experiments'].append(item)

    def parent(row):
        pid = public_id(row['project_id'])
        eid = public_id(row.get('experiment_id'))
        if pid not in projects or (eid and (pid, eid) not in experiment_ids):
            raise ValueError('项目材料引用了未知项目或实验')
        return projects[pid]

    for row in sheet_rows(book, METRICS, ['project_id', 'name', 'value']):
        metric = {key: public_text(row.get(key)) for key in ('name', 'unit', 'scope')}
        metric.update(experiment_id=public_id(row.get('experiment_id')), value=cell(row.get('value')))
        parent(row)['metrics'].append(metric)

    result_ids = set()
    if '卡片结果' in book.sheetnames:
        for row in sheet_rows(book, '卡片结果', ['project_id', 'result_id', 'text']):
            card = parent(row)
            identifier = public_id(row['result_id'])
            if not identifier or (card['id'], identifier) in result_ids:
                raise ValueError('项目结果编号无效或重复')
            result_ids.add((card['id'], identifier))
            evidence = json.loads(row.get('evidence') or '[]')
            if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence):
                raise ValueError('项目结果依据格式无效')
            refs = strings(row.get('source_ids'))
            source_ids = {e.get('id') for e in evidence}
            if source_ids - set(refs):
                raise ValueError('结果依据引用未登记来源')
            item = {k: public_text(row.get(k)) for k in ('text', 'metric', 'dataset', 'protocol', 'revision')}
            item.update(id=identifier, source_ids=refs,
                trace_status='linked' if refs and set(refs) == source_ids else 'needs_review',
                evidence=[{k: public_text(e.get(k)) for k in ('id', 'title', 'locator', 'quote')} for e in evidence])
            card['result_evidence'].append(item)

    chunks = defaultdict(dict)
    if IMAGE_PARTS in book.sheetnames:
        for row in sheet_rows(book, IMAGE_PARTS, ['project_id', 'figure_id', 'part', 'data']):
            pair = public_id(row['project_id']), public_id(row['figure_id'])
            part, data = row['part'], row['data']
            if not isinstance(part, int) or part < 0 or part in chunks[pair] or not isinstance(data, str):
                raise ValueError('图片分块格式无效')
            chunks[pair][part] = data

    assets, figure_ids, image_ids = {}, set(), set()
    for row in sheet_rows(book, FIGURES, ['project_id', 'figure_id', 'kind', 'data']):
        data = json.loads(row['data'] or '{}')
        if not isinstance(data, dict):
            raise ValueError('项目图表数据应为对象')
        card = parent(row)
        item = figure(row, data)
        pair = (card['id'], item['id'])
        if not item['id'] or pair in figure_ids:
            raise ValueError('项目图表编号无效或重复')
        figure_ids.add(pair)
        if item['kind'] == 'image':
            image_ids.add(pair)
            asset = image_asset(chunks.get(pair), data)
            if asset:
                digest, mime, content = asset
                assets[digest] = mime, content
                item['image_url'] = f'api/team/project-cards/images/{revision}/{digest}'
        card['figures'].append(item)
    if chunks.keys() - image_ids:
        raise ValueError('工作簿中有未关联到项目图表的图像分块')
    return list(projects.values()), assets


class WorkbookReplaced(OSError):
    pass


def fingerprint(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


@lru_cache(maxsize=2)
def _edition(path, stamp):
    # Hash and parse the very same bytes even when an import atomically replaces the path.
    with path.open('rb') as source:
        if fingerprint(fstat(source.fileno())) != stamp:
            raise WorkbookReplaced('工作簿已替换')
        data = source.read()
        if fingerprint(fstat(source.fileno())) != stamp:
            raise WorkbookReplaced('工作簿在读取时被修改')
    revision = sha256(data).hexdigest()
    with BytesIO(data) as archive:
        book = load_workbook(archive, read_only=True, data_only=True, keep_links=False)
        try:
            if PROJECTS in book.sheetnames:
                projects, assets = generated_cards(book, revision)
                mode = 'generated'
            else:
                projects, assets = legacy_cards(book), {}
                mode = 'legacy'
        finally:
            book.close()
    return {'mode': mode, 'revision': revision, 'projects': projects}, assets


def _read(path):
    path = Path(path)
    for _ in range(3):
        try:
            return _edition(path, fingerprint(path.stat()))
        except WorkbookReplaced:
            continue
    raise WorkbookReplaced('工作簿正在更新，请重试')


def build_cards(path):
    """Read one XLSX edition. Treat the returned cached payload as immutable."""
    payload, _ = _read(path)
    return payload


def current_edition():
    path = source_path()
    try:
        return _read(path)
    except (OSError, ValueError, TypeError, KeyError, BadZipFile, InvalidFileException, ParseError) as exc:
        current_app.logger.warning('Cannot build project cards: %s', type(exc).__name__)
        abort(503, '项目盘点表暂时无法读取，请核对工作簿格式')


def published_cards():
    payload, _ = current_edition()
    from .project_card_edition import apply_edition
    from .project_storage import attach_storage
    from .project_evaluations import attach_evaluations
    cfg = current_app.config['RESEARCH']
    return attach_storage(cfg['roots']['state'], apply_edition(cfg, attach_evaluations(cfg, payload)))


@blueprint.get('')
def index():
    return jsonify(published_cards())


@blueprint.get('/context-index')
def context_index():
    from .project_context import discoveries, notebook_contexts
    payload = published_cards()
    query = request.args.get('q', '').strip().casefold()
    terms = [t for t in dict.fromkeys([query, *request.args.get('aliases', '').casefold().split('|')]) if t]
    try:
        offset = int(request.args.get('offset', 0))
        limit = int(request.args['limit']) if 'limit' in request.args else None
    except ValueError:
        abort(400)
    if (len(query) > 180 or len(terms) > 8 or any(len(t) > 180 for t in terms)
            or not 0 <= offset <= 100000 or (limit is not None and not 1 <= limit <= 50)):
        abort(400)
    projects = {p['id']: {**{k: p[k] for k in ('id', 'name', 'stage', 'members', 'section') if k in p},
                           'basis': 'published_card'} for p in payload['projects']}
    for entry in notebook_contexts(current_app.config['RESEARCH']):
        projects.setdefault(entry['id'], entry)
    for pid, entry in discoveries(current_app.config['RESEARCH']).items():
        project = projects.setdefault(pid, {**{k:entry[k] for k in ('id','name','members','as_of','pending_merge')},
                                            'basis': 'discovered_project'})
        project['contributors'] = entry.get('contributors', [])
    from .members import registered_members
    members = registered_members(current_app.config['RESEARCH'])
    identities = {m['id']: m['name'] for m in members}
    aliases = defaultdict(set)
    for project in projects.values():
        for member in project.get('contributors', []):
            identities[member['id']] = member['name']
            if member.get('linux_account'):
                aliases[member['linux_account'].casefold()].add(member['id'])
    for mid, name in identities.items():
        for key in (mid, name):
            aliases[key.casefold()].add(mid)
    member_ids = aliases.get(query, set())
    resolved = next(iter(member_ids)) if len(member_ids) == 1 else None
    cards = {c['id']: c for c in payload['projects']}
    items = []
    for p in projects.values():
        card = cards.get(p['id'], {})
        fields = {'id': p['id'], 'name': p['name'], 'section': p.get('section', ''),
                  'members': ' '.join([*p.get('members', []), *card.get('owners', [])])}
        for k in ('overview', 'progress', 'stage', 'keywords', 'methods'):
            val = card.get(k)
            if isinstance(val, str):
                fields[k] = val
            elif isinstance(val, list):
                fields[k] = ' '.join(v if isinstance(v, str) else str(v.get('name') or v.get('text') or '')
                                     for v in val if isinstance(v, (str, dict)))
        abstract = card.get('abstract')
        if isinstance(abstract, dict):
            fields['abstract'] = abstract.get('text') or ''
        hits = [key for key, value in fields.items() if any(t in value.casefold() for t in terms)]
        if resolved and (identities[resolved] in p.get('members', []) or identities[resolved] in card.get('owners', [])
                         or any(m['id'] == resolved for m in p.get('contributors', []))):
            hits.append('member_identity')
        if terms and not hits:
            continue
        row = {**p, 'context_url': '/progress/api/team/project-cards/' + p['id'] + '/context'}
        if hits:
            row['matched_fields'] = hits
        items.append(row)
    if query:
        items.sort(key=lambda p: (p['id'].casefold() != query, p['name'].casefold() != query,
                                  'name' not in p['matched_fields'], p['basis'] != 'published_card', p['id']))
    version = sha256(json.dumps([payload['revision'], items, resolved], ensure_ascii=False,
                                sort_keys=True).encode()).hexdigest()
    end = offset + limit if limit is not None else len(items)
    return jsonify(schema_version=1, revision=version, count=len(items), offset=offset, limit=limit,
                   next_offset=end if end < len(items) else None, projects=items[offset:end],
                   resolved_member={'id': resolved, 'name': identities[resolved]} if resolved else None)


@blueprint.get('/<project_id>/notebook.ipynb')
def discovered_notebook(project_id):
    from .project_context import discoveries, journal_entries
    from .project_mapping import canonical_project
    from .shared_progress import shared_config
    cfg = shared_config()
    if not PROJECT_ID.fullmatch(project_id):
        abort(404)
    canonical = canonical_project(cfg, project_id)
    found = discoveries(cfg)
    entry = found.get(canonical) or found.get(project_id)
    if entry is None:
        abort(404)
    lines = ['# ' + entry['name'], '', '## 项目来源', '', '负责人归属：' + '、'.join(entry['members']),
             '', '最新观测：' + entry['as_of'], '', '## 按日期记录的项目材料变化', '']
    history = journal_entries(cfg, entry)
    for event in history:
        counts = '、'.join(f'{key} {n} 份' for key,n in sorted(event['files'].items()))
        identity = f" · 来源账号编号 {event['source_account_id']}" if event.get('source_account_id') else ''
        lines.append(f"- {event['date']} · {event['node']} · {counts} · 来源 {event['source_id']}{identity} · 修订 {event['revision']} · 观测于 {event['observed_at']}")
    if not history:
        lines.append('目前没有可核实的文件更新。')
    lines.extend(['', '## 证据边界', '', '日期为文件修改日。科学结论需要独立的实验和评测来源。'])
    response = jsonify(nbformat=4, nbformat_minor=5, metadata={'sounex': {'project_id':project_id, 'observed_at':entry['as_of']}},
                       cells=[{'cell_type':'markdown','id':'project-journal','metadata':{},'source':'\n'.join(lines)}])
    response.headers['Content-Disposition'] = f'attachment; filename="{project_id}.ipynb"'
    response.headers['Cache-Control'] = 'private, no-cache'
    return response


def context_response(cfg, project_id, data, offset, limit):
    from .run_archive import page
    archive = page(cfg, project_id, offset, limit)
    total = archive.pop('total')
    data.update(archive)
    data['counts']['mlflow_runs'] = total
    if offset + limit < total:
        data['next_offset'] = offset + limit
    response = jsonify(data)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@blueprint.get('/<project_id>/context')
def project_context(project_id):
    """Return one shared project with versioned, paged evidence from its published card."""
    if not PROJECT_ID.fullmatch(project_id):
        abort(404)
    try:
        offset = int(request.args.get('offset', 0))
        limit = int(request.args.get('limit', 20))
    except ValueError:
        abort(400, '分页参数须为整数')
    if offset < 0 or not 1 <= limit <= 50:
        abort(400, 'offset 须为非负数，limit 范围为 1–50')
    from werkzeug.exceptions import HTTPException
    from .shared_progress import shared_config
    from .project_mapping import canonical_project
    cfg = shared_config()
    canonical = canonical_project(cfg, project_id)
    try:
        payload = published_cards()
    except HTTPException as exc:
        if exc.code != 404:
            raise
        payload = {'projects': [], 'mode': 'notebook_roots', 'revision': ''}
    card = next((row for row in payload['projects'] if row['id'] == canonical), None)
    from .project_context import discoveries, directory_context, notebook_contexts
    found = discoveries(cfg)
    discovered = found.get(canonical) or (found.get(project_id) if canonical == project_id else None)
    activity = directory_context(discovered, offset, limit) if discovered else None
    if card is None:
        notebooks = notebook_contexts(cfg, canonical, offset, limit)
        if not notebooks:
            if activity:
                return context_response(cfg, canonical, activity, offset, limit)
            abort(404, '未找到已发布项目或已归属的团队项目目录')
        if activity:
            record = notebooks[0]
            record['directory_activity'] = activity['directory_activity']
            record['counts'].update(activity['counts'])
            record['next_offset'] = record['next_offset'] or activity['next_offset']
            record['activity_revision'] = activity['revision']
        return context_response(cfg, canonical, notebooks[0], offset, limit)
    summary_keys = ('id', 'name', 'owners', 'members', 'level', 'section', 'stage', 'version',
                    'as_of', 'overview', 'progress', 'methods', 'results', 'limitations',
                    'next_steps', 'coverage', 'abstract')
    summary = {key: card[key] for key in summary_keys if key in card}
    evaluation = {k: card['evaluation'][k] for k in ('status', 'summary', 'source_revalidated', 'source_workbook_revision')
                  if k in card.get('evaluation', {})}
    pages, counts = {}, {}
    # Return only published, reader-facing text and scientific evidence. Physical
    # storage, raw server directories and unscreened research sources stay with the UI.
    for key in ('experiments', 'metrics', 'result_evidence'):
        rows = card.get(key, [])
        pages[key] = rows[offset:offset + limit]
        counts[key] = len(rows)
    if activity:
        pages['directory_activity'] = activity['directory_activity']
        pages['activity_revision'] = activity['revision']
        counts.update(activity['counts'])
    data = dict(schema_version=1, revision=payload['revision'], mode=payload['mode'],
                       project=summary, evaluation=evaluation, **pages, counts=counts, offset=offset, limit=limit,
                       next_offset=offset + limit if any(n > offset + limit for n in counts.values()) else None,
                       project_url='/progress/#project?id=' + canonical,
                       notebooks_url='/progress/api/notebooks')
    return context_response(cfg, canonical, data, offset, limit)


@blueprint.get('/images/<revision>/<digest>')
def image(revision, digest):
    payload, assets = current_edition()
    if revision != payload['revision'] or digest not in assets:
        abort(404)
    mime, content = assets[digest]
    response = send_file(BytesIO(content), mimetype=mime, etag=digest)
    response.headers['Cache-Control'] = 'private, no-cache'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response
