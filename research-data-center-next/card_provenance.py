"""Field-level authorship, independent of factual verification and publication."""
from datetime import datetime
import hashlib
import json
import re

ORIGINS = {'llm': '大模型生成', 'server': '服务器采集', 'source': '来源资料摘录', 'human': '人工填写'}


def value_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('来源时间必须包含时区')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('来源时间必须包含时区')
    return parsed


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 2048


def validate_provenance(value, fields):
    if not isinstance(value, dict) or set(value) - set(fields):
        raise ValueError('来源记录只能对应已支持的卡片字段')
    for field, row in value.items():
        if not isinstance(row, dict) or set(row) - {'origin', 'model', 'recorded_at', 'sources', 'value_sha256', 'review'}:
            raise ValueError('无效的字段来源记录: ' + field)
        if row.get('origin') not in ORIGINS or not re.fullmatch('[0-9a-f]{64}', row.get('value_sha256', '')):
            raise ValueError('来源类型或内容摘要无效: ' + field)
        timestamp(row.get('recorded_at'))
        if row['origin'] == 'llm' and not nonempty(row.get('model')):
            raise ValueError('大模型生成内容必须记录模型或 Agent 标识')
        sources = row.get('sources')
        if not isinstance(sources, list) or not 1 <= len(sources) <= 20:
            raise ValueError('字段必须关联 1–20 项来源')
        for source in sources:
            if not isinstance(source, dict) or set(source) - {'reference', 'sha256', 'observed_at'} or not nonempty(source.get('reference')):
                raise ValueError('无效的来源引用')
            timestamp(source.get('observed_at'))
            if source.get('sha256') is not None and not re.fullmatch('[0-9a-f]{64}', source['sha256']):
                raise ValueError('无效的来源摘要')
        review = row.get('review')
        if review is not None:
            if not isinstance(review, dict) or set(review) != {'reviewer', 'reviewed_at', 'value_sha256'} or not nonempty(review['reviewer']):
                raise ValueError('人工核验必须记录核验人、时间和内容摘要')
            timestamp(review['reviewed_at'])
            if not re.fullmatch('[0-9a-f]{64}', review['value_sha256']):
                raise ValueError('无效的人工核验摘要')
    return value


def describe(row, value):
    if not row:
        return {'origin': 'unknown', 'verification': 'unrecorded', 'label': '生成方式未记录'}
    matches = row['value_sha256'] == value_digest(value)
    review = row.get('review') or {}
    verified = matches and review.get('value_sha256') == row['value_sha256']
    status = 'confirmed' if verified else 'pending' if matches else 'changed'
    label = ORIGINS[row['origin']] + ' · ' + {'confirmed': '人工已核验', 'pending': '待核验', 'changed': '内容已变更，需重新核验'}[status]
    return dict(row, verification=status, label=label)


def project(item):
    card = item['card']
    values = dict(card['metadata'], summary=item.get('summary'), size=card.get('size'), location=card.get('location'))
    records = card.get('provenance', {})
    validate_provenance(records, values)
    card['content_sources'] = {field: describe(records.get(field), value)
                               for field, value in values.items() if value is not None and value != [] and value != ''}
    card['generation'] = {'contains_llm': any(row['origin'] == 'llm' for row in records.values()),
                          'unrecorded_fields': [key for key, row in card['content_sources'].items() if row['origin'] == 'unknown']}


def markdown_sources(card):
    lines = ['## 内容来源与核验', '', '生成方式与核验状态分开记录；人工核验不会移除“大模型生成”标记。', '']
    for field, source in card.get('content_sources', {}).items():
        if source['origin'] == 'unknown':
            continue
        lines += ['### ' + field, '', source['label'], '']
        details = ['模型 / Agent：' + source['model']] if source.get('model') else []
        details += ['记录时间：' + source['recorded_at']]
        for ref in source['sources']:
            details += ['来源：' + ref['reference'] + '；观测时间：' + ref['observed_at'] +
                        ('；SHA-256：' + ref['sha256'] if ref.get('sha256') else '')]
        if source.get('review'):
            details += ['核验记录：' + source['review']['reviewer'] + '；' + source['review']['reviewed_at']]
        lines += ['    ' + line for detail in details for line in detail.splitlines()] + ['']
    unknown = card.get('generation', {}).get('unrecorded_fields', [])
    if unknown:
        lines += ['以下旧资料未记录生成方式，不推定为人工核验：' + '、'.join(unknown), '']
    return lines
