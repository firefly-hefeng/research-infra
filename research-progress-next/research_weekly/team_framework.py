"""Read the team lead's ordered Feishu view from the progress service's private state."""
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import os
import re
from urllib.parse import parse_qs, urlsplit

from .members import split_member_names

TABLE_ID = 'tblsbLoOmK401eac'
VIEW_ID = 'vewzQJi3fo'
BASE_DIGEST = 'ca9fe5756548f797646763178540b6f6741300e01e31a29433cfe53088519162'
DEFAULT_HOST = 'wcn5kauqqbj1.feishu.cn'
GROUP_FIELD = '落地层级'
SECTION_FIELD = '所属板块'
PROJECT_FIELDS = {
    'id': '归并项目ID', 'name': '模型 / 能力名称', 'stage': '当前流程阶段',
    'route': '产研流程去向', 'purpose': '一句话用途', 'version': '当前产品上线版本名称',
    'products': '对应产品 / 场景', 'members': '主力人员', 'result': '已有实测与成熟度',
    'limit': '硬限制与风险', 'next': '进入下一步门槛',
}
FILE_NAME = 'team-framework.json'
MAX_SNAPSHOT_BYTES = 2_000_000
_HOST_RE = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+feishu\.cn')
_TOKEN_RE = re.compile(r'[A-Za-z0-9_-]{1,64}')
_PRODUCT_SPLIT_RE = re.compile(r'[、，,;；\n]+')
_ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060\ufeff]')


def _strip_invisible(value):
    return _ZERO_WIDTH_RE.sub('', value).strip()


def parse_source_url(url):
    """Parse and SSRF-validate an https://*.feishu.cn/base/<token>?table=...&view=... URL."""
    if not isinstance(url, str) or not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise ValueError('需要指定的团队人工分类视图链接')
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    base = re.fullmatch(r'/base/([A-Za-z0-9]{1,64})', parsed.path)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (parsed.scheme != 'https' or parsed.username is not None or parsed.password is not None
            or parsed.port is not None or parsed.netloc.lower() != host
            or not _HOST_RE.fullmatch(host) or not base or parsed.fragment
            or set(query) != {'table', 'view'}
            or len(query['table']) != 1 or len(query['view']) != 1):
        raise ValueError('需要指定的团队人工分类视图链接')
    table_id, view_id = query['table'][0], query['view'][0]
    if not _TOKEN_RE.fullmatch(table_id) or not _TOKEN_RE.fullmatch(view_id):
        raise ValueError('需要指定的团队人工分类视图链接')
    return {'url': url, 'host': host, 'base_token': base[1], 'table_id': table_id, 'view_id': view_id}


def _configured_target(cfg=None):
    settings = cfg.get('framework_sync') if isinstance(cfg, dict) and isinstance(cfg.get('framework_sync'), dict) else {}
    env_url = os.environ.get('RMP_FEISHU_FRAMEWORK_SOURCE_URL', '').strip()
    cfg_url = settings.get('source_url') or (env_url or None)
    allowed_base = (settings.get('allowed_base_token') or settings.get('base_token')
                    or os.environ.get('RMP_FEISHU_FRAMEWORK_BASE_TOKEN') or '').strip()
    base_digest = (settings.get('base_digest') or '').strip()
    table_id = (settings.get('table_id') or os.environ.get('RMP_FEISHU_FRAMEWORK_TABLE_ID') or '').strip()
    view_id = (settings.get('view_id') or os.environ.get('RMP_FEISHU_FRAMEWORK_VIEW_ID') or '').strip()
    host = (settings.get('host') or '').strip().lower()
    if not any((cfg_url, allowed_base, base_digest, table_id, view_id, host)):
        return {'host': DEFAULT_HOST, 'base_digest': BASE_DIGEST, 'table_id': TABLE_ID, 'view_id': VIEW_ID}
    if cfg_url:
        parsed = parse_source_url(cfg_url)
        digest = hashlib.sha256(parsed['base_token'].encode()).hexdigest()
        if allowed_base and parsed['base_token'] != allowed_base:
            raise ValueError('飞书配置 source_url 与 allowed_base_token 不一致')
        if base_digest and digest != base_digest:
            raise ValueError('飞书配置 source_url 与 base_digest 不一致')
        if table_id and parsed['table_id'] != table_id:
            raise ValueError('飞书配置 source_url 与 table_id 不一致')
        if view_id and parsed['view_id'] != view_id:
            raise ValueError('飞书配置 source_url 与 view_id 不一致')
        if host and parsed['host'] != host:
            raise ValueError('飞书配置 source_url 与 host 不一致')
        return {'host': parsed['host'], 'base_digest': digest,
                'table_id': parsed['table_id'], 'view_id': parsed['view_id']}
    if host and not _HOST_RE.fullmatch(host):
        raise ValueError('飞书配置 host 无效')
    expected_digest = hashlib.sha256(allowed_base.encode()).hexdigest() if allowed_base else (base_digest or BASE_DIGEST)
    return {'host': host or DEFAULT_HOST, 'base_digest': expected_digest,
            'table_id': table_id or TABLE_ID, 'view_id': view_id or VIEW_ID}


def source_info(url, *, cfg=None):
    info = parse_source_url(url)
    target = _configured_target(cfg)
    if (info['host'] != target['host']
            or hashlib.sha256(info['base_token'].encode()).hexdigest() != target['base_digest']
            or info['table_id'] != target['table_id']
            or info['view_id'] != target['view_id']):
        raise ValueError('需要指定的团队人工分类视图链接')
    return info


def source_base(url, *, cfg=None):
    return source_info(url, cfg=cfg)['base_token']


def _options(items):
    opts = []
    for item in items:
        if (not isinstance(item, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', item['id'])
                or not isinstance(item['label'], str) or not item['label'].strip()):
            raise ValueError('飞书分类选项不完整')
        opts.append({'id': item['id'], 'label': item['label']})
    if (not opts or len({item['id'] for item in opts}) != len(opts)
            or len({item['label'] for item in opts}) != len(opts)):
        raise ValueError('飞书分类选项为空或重复')
    return opts


def _has_business_content(fields):
    for field in PROJECT_FIELDS.values():
        value = fields.get(field)
        if value is None:
            continue
        if isinstance(value, str):
            if value.strip():
                return True
            continue
        if isinstance(value, list):
            if any((isinstance(v, str) and v.strip()) or (not isinstance(v, str) and v not in (None, '', []))
                   for v in value):
                return True
            continue
        return True
    return False


def _clean_products(value):
    items = [value] if isinstance(value, str) else list(value)
    result, seen = [], set()
    for item in items:
        if not isinstance(item, str):
            raise ValueError('产品字段项必须为文本')
        for part in _PRODUCT_SPLIT_RE.split(item):
            text = part.strip()
            if text and text not in seen:
                seen.add(text)
                result.append(text)
    return result


def project_view(snapshot, *, cfg=None):
    info = source_info(snapshot['source_url'], cfg=cfg)
    if snapshot['schema_version'] != 1 or snapshot['group_field'] != GROUP_FIELD:
        raise ValueError('飞书视图分组已变化，请核对人工层级')
    if not snapshot['view_name'].strip() or not datetime.fromisoformat(snapshot['observed_at'].replace('Z', '+00:00')).tzinfo:
        raise ValueError('飞书快照需要视图名称与带时区的采集时间')
    levels = [{**option, 'projects': []} for option in _options(snapshot['levels'])]
    sections = _options(snapshot['sections'])
    groups = {level['label']: level for level in levels}
    section_ids = {item['label']: item['id'] for item in sections}
    record_ids, project_ids = set(), set()
    empty_count = 0
    skipped_rows = []
    candidates = []
    id_records = defaultdict(list)

    def skip(record_id, code, reason, *, pid='', name=''):
        skipped_rows.append({'record_id': record_id, 'code': code, 'project_id': pid,
                             'name': name, 'reason': reason})

    for row in snapshot['records']:
        if not isinstance(row, dict) or not isinstance(row.get('fields'), dict):
            raise ValueError('飞书记录格式无效')
        record_id = row['id']
        if not isinstance(record_id, str) or not re.fullmatch(r'rec[A-Za-z0-9]+', record_id) or record_id in record_ids:
            raise ValueError('飞书记录编号无效或重复')
        record_ids.add(record_id)
        fields = row['fields']
        if not _has_business_content(fields):
            empty_count += 1
            continue
        project = {}
        invalid_field = None
        for key, field in PROJECT_FIELDS.items():
            value = fields.get(field)
            if key in ('products', 'members'):
                if value is None:
                    project[key] = []
                elif isinstance(value, str):
                    project[key] = split_member_names(value) if key == 'members' else _clean_products(value)
                elif isinstance(value, list) and all(isinstance(v, str) for v in value):
                    project[key] = split_member_names(value) if key == 'members' else _clean_products(value)
                else:
                    invalid_field = f'飞书多选字段无效：{field}'
                    break
            elif value is None:
                project[key] = ''
            elif isinstance(value, str):
                project[key] = _strip_invisible(value) if key in ('id', 'name') else value
            else:
                invalid_field = f'飞书字段类型无效：{field}'
                break
        if invalid_field:
            raw_id = fields.get(PROJECT_FIELDS['id'])
            raw_name = fields.get(PROJECT_FIELDS['name'])
            skip(record_id, 'invalid_field', invalid_field,
                 pid=_strip_invisible(raw_id) if isinstance(raw_id, str) else '',
                 name=_strip_invisible(raw_name) if isinstance(raw_name, str) else '')
            continue
        pid, name = project['id'], project['name']
        if not pid:
            skip(record_id, 'missing_project_id',
                 f'草稿行缺少归并项目ID（名称：{name or "未填写"}），已跳过', name=name)
            continue
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', pid):
            skip(record_id, 'invalid_project_id',
                 f'归并项目ID「{pid}」格式无效，已跳过', pid=pid, name=name)
            continue
        if not name:
            skip(record_id, 'missing_name',
                 f'项目「{pid}」缺少模型 / 能力名称，已跳过', pid=pid)
            continue
        raw_level = fields.get(GROUP_FIELD)
        level_label = _strip_invisible(raw_level) if isinstance(raw_level, str) else ('' if raw_level is None else None)
        if not level_label or level_label not in groups:
            code = 'missing_level' if not level_label else 'unknown_level'
            reason = (f'项目「{pid}」尚未选择落地层级，已跳过' if not level_label
                      else f'项目「{pid}」的落地层级「{raw_level}」不在视图选项中，已跳过')
            skip(record_id, code, reason, pid=pid, name=name)
            continue
        raw_section = fields.get(SECTION_FIELD)
        section = _strip_invisible(raw_section) if isinstance(raw_section, str) else ('' if raw_section is None else None)
        if section is None or (section and section not in section_ids):
            skip(record_id, 'unknown_section',
                 f'项目「{pid}」的所属板块「{raw_section}」不在视图选项中，已跳过', pid=pid, name=name)
            continue
        candidates.append((record_id, level_label, section, project))
        id_records[pid].append(record_id)

    duplicates = {pid: rids for pid, rids in id_records.items() if len(rids) > 1}
    for record_id, level_label, section, project in candidates:
        pid = project['id']
        if pid in duplicates:
            rids = '、'.join(duplicates[pid])
            skip(record_id, 'duplicate_project_id',
                 f'归并项目ID「{pid}」在飞书表中重复出现（记录 {rids}），已隔离冲突行',
                 pid=pid, name=project['name'])
            continue
        project_ids.add(pid)
        groups[level_label]['projects'].append({**project, 'record_id': record_id, 'section': section,
                                                'section_id': section_ids.get(section, '')})

    if skipped_rows and not project_ids:
        raise ValueError(skipped_rows[0]['reason'])

    warnings = [f"[{item['record_id']}] {item['reason']}" for item in skipped_rows]
    content = {'source_url': snapshot['source_url'], 'view_name': snapshot['view_name'],
               'levels': levels, 'sections': sections}
    revision = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {**content, 'state': 'ready', 'revision': revision, 'observed_at': snapshot['observed_at'],
            'table_id': info['table_id'], 'view_id': info['view_id'],
            'project_count': len(project_ids), 'placeholder_count': empty_count,
            'skipped_rows': skipped_rows, 'warnings': warnings}


def install(state_dir, snapshot, *, cfg=None):
    from .core import atomic_write_bytes, child
    result = project_view(snapshot, cfg=cfg)
    encoded = (json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(encoded) > MAX_SNAPSHOT_BYTES:
        raise ValueError('飞书项目快照超过大小限制，保留上次成功数据')
    atomic_write_bytes(child(state_dir, FILE_NAME), encoded)
    return result


def read(cfg):
    from .core import child, read_text
    path = child(cfg['roots']['state'], FILE_NAME)
    try:
        return project_view(json.loads(read_text(path, MAX_SNAPSHOT_BYTES)), cfg=cfg)
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return {'state': 'unavailable', 'levels': [], 'sections': [], 'revision': None,
                'view_name': '', 'source_url': '', 'observed_at': None, 'table_id': '', 'view_id': '',
                'project_count': 0, 'placeholder_count': 0, 'skipped_rows': [], 'warnings': []}


def categories(framework):
    """Only these server-supplied nodes may be used for new agent classifications."""
    return [{'id': p['id'], 'title': p['name'], 'level': group['label'], 'section': p['section'],
             'baseline': {'question': p['purpose'], 'progress': p['result'], 'next': p['next'],
                          'updated_at': framework['observed_at'], 'url': '#notebooks?project=' + p['id']}}
            for group in framework['levels'] for p in group['projects']]
