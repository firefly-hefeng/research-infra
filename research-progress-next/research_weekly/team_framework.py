"""Read the team lead's ordered Feishu view from the progress service's private state."""
from datetime import datetime
import hashlib
import json
import re
from urllib.parse import parse_qs, urlsplit

TABLE_ID = 'tblsbLoOmK401eac'
VIEW_ID = 'vewzQJi3fo'
BASE_DIGEST = 'ca9fe5756548f797646763178540b6f6741300e01e31a29433cfe53088519162'
GROUP_FIELD = '落地层级'
SECTION_FIELD = '所属板块'
PROJECT_FIELDS = {
    'id': '归并项目ID', 'name': '模型 / 能力名称', 'stage': '当前流程阶段',
    'route': '产研流程去向', 'purpose': '一句话用途', 'version': '当前产品上线版本名称',
    'products': '对应产品 / 场景', 'members': '主力人员', 'result': '已有实测与成熟度',
    'limit': '硬限制与风险', 'next': '进入下一步门槛',
}
FILE_NAME = 'team-framework.json'


def source_base(url):
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    base = re.fullmatch(r'/base/([A-Za-z0-9]+)', parsed.path)
    if (parsed.scheme != 'https' or parsed.netloc != 'wcn5kauqqbj1.feishu.cn' or not base
            or hashlib.sha256(base[1].encode()).hexdigest() != BASE_DIGEST
            or query != {'table': [TABLE_ID], 'view': [VIEW_ID]} or parsed.fragment):
        raise ValueError('需要指定的团队人工分类视图链接')
    return base[1]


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


def project_view(snapshot):
    source_base(snapshot['source_url'])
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
    for row in snapshot['records']:
        record_id = row['id']
        if not re.fullmatch(r'rec[A-Za-z0-9]+', record_id) or record_id in record_ids:
            raise ValueError('飞书记录编号无效或重复')
        record_ids.add(record_id)
        fields = row['fields']
        if not any(value for key, value in fields.items() if key != GROUP_FIELD):
            empty_count += 1
            continue
        project = {}
        for key, field in PROJECT_FIELDS.items():
            value = fields.get(field)
            if key in ('products', 'members'):
                if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
                    raise ValueError(f'飞书多选字段无效：{field}')
            elif not isinstance(value, str):
                raise ValueError(f'飞书字段缺失：{field}')
            project[key] = value
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', project['id'])
                or project['id'] in project_ids or not project['name'].strip()):
            raise ValueError('有内容的能力行缺少有效的归并项目 ID、名称，或 ID 重复')
        level = groups.get(fields.get(GROUP_FIELD))
        section = fields.get(SECTION_FIELD)
        if level is None or (section and section not in section_ids):
            raise ValueError('项目与人工分组或板块选项不匹配')
        project_ids.add(project['id'])
        level['projects'].append({**project, 'record_id': record_id, 'section': section or '',
                                  'section_id': section_ids.get(section, '')})
    content = {'source_url': snapshot['source_url'], 'view_name': snapshot['view_name'],
               'levels': levels, 'sections': sections}
    revision = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {**content, 'state': 'ready', 'revision': revision, 'observed_at': snapshot['observed_at'],
            'project_count': len(project_ids), 'placeholder_count': empty_count}


def install(state_dir, snapshot):
    from .core import child, write_json
    result = project_view(snapshot)
    write_json(child(state_dir, FILE_NAME), snapshot)
    return result


def read(cfg):
    from .core import child, read_text
    path = child(cfg['roots']['state'], FILE_NAME)
    try:
        return project_view(json.loads(read_text(path, 2_000_000)))
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return {'state': 'unavailable', 'levels': [], 'sections': [], 'revision': None,
                'view_name': '', 'source_url': '', 'observed_at': None, 'project_count': 0,
                'placeholder_count': 0}


def categories(framework):
    """Only these server-supplied nodes may be used for new agent classifications."""
    return [{'id': p['id'], 'title': p['name'], 'level': group['label'], 'section': p['section'],
             'baseline': {'question': p['purpose'], 'progress': p['result'], 'next': p['next'],
                          'updated_at': framework['observed_at'], 'url': '#notebooks?project=' + p['id']}}
            for group in framework['levels'] for p in group['projects']]
