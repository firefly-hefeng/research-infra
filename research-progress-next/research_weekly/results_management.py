"""Human revisions and evidence-linked algorithm summaries for result readers."""
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
import json
import os
import re
import sqlite3
from urllib.parse import unquote, urlsplit

from flask import abort, current_app, jsonify, request

from .core import child

FIELDS = ('algorithm', 'summary', 'progress', 'result', 'limits', 'next_step')


def member_identity():
    """Resolve the browser cookie at the same loopback identity service as papers."""
    port = os.environ.get('RESULTS_MEMBER_AUTH_PORT', '')
    origin = urlsplit(os.environ.get('RESULTS_PUBLIC_ORIGIN', 'https://rmp.wuwangwo.top'))
    cookie = request.headers.get('Cookie')
    if not port or not cookie:
        return None
    conn = HTTPConnection('127.0.0.1', int(port), timeout=3)
    try:
        conn.request('GET', '/internal/mcp/member', headers={'Cookie': cookie, 'Host': origin.netloc})
        response = conn.getresponse()
        subject = response.getheader('X-RMP-Subject', '')
        if response.status == 204 and re.fullmatch('[0-9a-f]{64}', subject):
            name = unquote(response.getheader('X-RMP-Member-Name') or response.getheader('X-RMP-Name') or '')
            return {'subject': subject, 'name': re.sub(r'[\x00-\x1f]', '', name).strip()[:80]}
    except (OSError, HTTPException):
        abort(503, '登录服务暂时无法核验身份，请稍后再试')
    finally:
        conn.close()
    return None


def can_manage(identity):
    cfg = current_app.config['RESEARCH'].get('results_management', {})
    names = cfg.get('manager_names', []) + [n.strip() for n in os.environ.get('RESULTS_MANAGER_NAMES', '').split(',') if n.strip()]
    subjects = cfg.get('manager_subjects', []) + [s.strip() for s in os.environ.get('RESULTS_MANAGER_SUBJECTS', '').split(',') if re.fullmatch('[0-9a-f]{64}', s.strip())]
    return bool(identity and (identity['subject'] in subjects or identity['name'] and identity['name'] in names))


@contextmanager
def database():
    path = child(current_app.config['RESEARCH']['roots']['state'], 'result-revisions.sqlite3')
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute('''CREATE TABLE IF NOT EXISTS revisions (
            target_type TEXT NOT NULL, target_id TEXT NOT NULL, version INTEGER NOT NULL,
            catalogue_revision TEXT NOT NULL, author_subject TEXT NOT NULL, author_name TEXT NOT NULL,
            updated_at TEXT NOT NULL, content TEXT NOT NULL,
            PRIMARY KEY(target_type, target_id, version))''')
        yield db
    finally:
        db.close()


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return '、'.join(text(v) for v in value)
    if isinstance(value, dict):
        return '，'.join(str(k) + ' ' + text(v) for k, v in value.items())
    return '' if value is None else str(value)


def default_summary(row, projects, *, direction=False):
    choices = []
    for project in projects:
        representatives = project.get('representative_result_ids', [])
        results = project.get('results', [])
        ordered = sorted(results, key=lambda result: result.get('id') not in representatives)
        for result in ordered:
            if result.get('source_ids'):
                choices.append((project, result))
    # A direction is a portfolio of projects, not the first three experiments.
    chosen = choices if direction else choices[:3]
    result_text = []
    refs = []
    for project, result in chosen:
        description = text(result.get('claim') or result.get('title'))
        conditions = ' · '.join(filter(None, [text(result.get(k)) for k in ('metric', 'dataset', 'protocol', 'split')]))
        result_text.append(' '.join(filter(None, [project.get('name'), description, conditions])))
        if result.get('id'):
            refs.append({'project_id': project['id'], 'result_id': result['id']})
    if direction:
        result_text = []
        for project in projects:
            supported = [r for p, r in chosen if p['id'] == project['id']]
            conclusion = text(project.get('conclusion')) or '；'.join(dict.fromkeys(
                text(r.get('claim') or r.get('title')) for r in supported))
            result_text.append(project.get('name', project['id']) + '：' + (conclusion or '尚无可核对的项目结果。'))
    return {
        'algorithm': text(row.get('method_overview') or row.get('route')) if direction else '、'.join(dict.fromkeys(text(r.get('model') or r.get('title')) for _, r in chosen)),
        'summary': text(row.get('question') or row.get('description')),
        'progress': text(row.get('conclusion') or row.get('stage')),
        'result': '\n'.join(result_text),
        'limits': text(row.get('limits') or row.get('reliability') or row.get('evidence_note')),
        'next_step': text(row.get('next_step') or row.get('gaps')),
        'source_ids': list(dict.fromkeys([
            *(row.get('source_ids', []) if direction else []),
            *(row.get('method_source_ids', []) if direction else []),
            *(s for p in projects for s in p.get('source_ids', []) if direction),
            *(s for _, r in chosen for s in r.get('source_ids', [])),
        ])),
        'result_refs': refs,
    }


def revision_json(row, catalogue_revision):
    return {**json.loads(row['content']), 'version': row['version'],
            'catalogue_revision': row['catalogue_revision'], 'updated_at': row['updated_at'],
            'author': row['author_name'] or '项目管理者',
            'needs_review': row['catalogue_revision'] != catalogue_revision}


def summaries(catalogue):
    from .direction_card_edition import load_overviews
    overviews = load_overviews(current_app.config['RESEARCH'], catalogue)
    targets = []
    with database() as db:
        latest = {(r['target_type'], r['target_id']): r for r in db.execute('''SELECT r.* FROM revisions r
            JOIN (SELECT target_type,target_id,MAX(version) version FROM revisions GROUP BY target_type,target_id) latest
            USING(target_type,target_id,version)''')}
    for kind, key in (('direction', 'directions'), ('project', 'projects')):
        for row in catalogue.get(key, []):
            projects = [p for p in catalogue['projects'] if p.get('direction_id') == row['id']] if kind == 'direction' else [row]
            original = default_summary(row, projects, direction=kind == 'direction')
            edit = latest.get((kind, row['id']))
            targets.append({'target_type': kind, 'target_id': row['id'], 'name': row.get('name', row['id']),
                            'automatic': original, 'manual': revision_json(edit, catalogue['revision']) if edit else None,
                            'overview': overviews.get(row['id']) if kind == 'direction' else None})
    return targets


def validate(body, catalogue):
    if not isinstance(body, dict) or set(body) != {'target_type', 'target_id', 'catalogue_revision', 'expected_version', 'content'}:
        abort(400, '需要目标、来源版号、修订号与完整内容')
    kind, ident = body['target_type'], body['target_id']
    if kind not in ('direction', 'project') or not isinstance(ident, str):
        abort(400, '请选择方向或项目')
    collection = catalogue.get('directions' if kind == 'direction' else 'projects', [])
    row = next((r for r in collection if r['id'] == ident), None)
    if row is None:
        abort(404, '当前成果版本中没有此方向或项目')
    if body['catalogue_revision'] != catalogue['revision']:
        abort(409, '成果数据已更新，请重新读取后核对并保存')
    if type(body['expected_version']) is not int or body['expected_version'] < 0:
        abort(400, '修订号格式错误')
    content = body['content']
    if not isinstance(content, dict) or set(content) != {*FIELDS, 'source_ids', 'result_refs'}:
        abort(400, '内容须包含算法、简介、进展、结果、限制、下一步和来源')
    for field in FIELDS:
        if not isinstance(content[field], str) or len(content[field]) > 4000:
            abort(400, '各段内容须为不超过 4000 字的文字')
    if not content['summary'].strip():
        abort(400, '请填写项目或方向简介')
    projects = [p for p in catalogue['projects'] if p.get('direction_id') == ident] if kind == 'direction' else [row]
    available_results = {(p['id'], r['id']): r for p in projects for r in p.get('results', []) if r.get('id')}
    allowed_sources = set(row.get('source_ids', []))
    for p in projects:
        allowed_sources.update(p.get('source_ids', []))
        for r in p.get('results', []):
            allowed_sources.update(r.get('source_ids', []))
    refs = content['source_ids']
    if not isinstance(refs, list) or len(refs) > 100 or any(not isinstance(s, str) or s not in allowed_sources for s in refs):
        abort(400, '来源编号必须属于当前方向或项目')
    links = content['result_refs']
    if not isinstance(links, list) or len(links) > 30:
        abort(400, '结果引用格式无效')
    for link in links:
        if not isinstance(link, dict) or set(link) != {'project_id', 'result_id'} or any(not isinstance(v, str) for v in link.values()):
            abort(400, '结果引用须填写项目编号和结果编号')
        result = available_results.get((link['project_id'], link['result_id']))
        if not result or not set(result.get('source_ids', [])) <= set(refs):
            abort(400, '结果引用不属于当前目标，或缺少结果来源')
    if content['result'].strip() and not refs:
        abort(400, '结果说明需要可追溯的来源编号')
    return copy.deepcopy(content)


def register(blueprint, edition_dir):
    @blueprint.route('/api/research-results/management', methods=['GET', 'POST'])
    def management():
        catalogue = json.loads((edition_dir() / 'catalogue.json').read_bytes())
        identity = member_identity()
        editable = can_manage(identity)
        if request.method == 'GET':
            return jsonify(schema_version=1, catalogue_revision=catalogue['revision'],
                           can_manage=editable, items=summaries(catalogue))
        if not identity:
            abort(401, '请先完成飞书登录')
        if not editable:
            abort(403, '此账号尚未登记为成果管理者')
        # Enforce the request contract even when this blueprint is embedded independently.
        origin = request.headers.get('Origin')
        allowed = current_app.config['RESEARCH'].get('security', {}).get('allowed_origins', [])
        if (origin and origin not in allowed) or request.headers.get('X-Requested-With') != 'ResearchWeekly':
            abort(403, '请从本站提交修改')
        if request.content_length is None or request.content_length > 60_000:
            abort(413, '上传内容须小于 60 KB')
        body = request.get_json()
        content = validate(body, catalogue)
        with database() as db, db:
            db.execute('BEGIN IMMEDIATE')
            if edition_dir().name != catalogue['revision']:
                abort(409, '成果数据已更新，请重新读取后核对并保存')
            version = db.execute('SELECT MAX(version) FROM revisions WHERE target_type=? AND target_id=?',
                                 (body['target_type'], body['target_id'])).fetchone()[0] or 0
            if version != body['expected_version']:
                abort(409, '另一位管理者已保存修改，请重新读取后再编辑')
            db.execute('INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)',
                       (body['target_type'], body['target_id'], version + 1, catalogue['revision'],
                        identity['subject'], identity['name'], datetime.now(timezone.utc).isoformat(),
                        json.dumps(content, ensure_ascii=False, allow_nan=False)))
        return jsonify(status='saved', version=version + 1, catalogue_revision=catalogue['revision'])
