"""Dataset Card projection: reviewed overrides + source metadata, no filesystem scan."""
import json
import re
from card_provenance import project as project_provenance, validate_provenance, markdown_sources

FIELDS = ('maintainer', 'version', 'license', 'languages', 'modalities', 'tasks', 'diseases',
          'biological_models', 'model_architectures', 'collection', 'annotations', 'splits',
          'limitations', 'citation', 'usage', 'summary', 'description', 'precision', 'framework',
          'inputs', 'outputs', 'requirements', 'base_model', 'metric', 'protocol', 'data_version',
          'baseline', 'results', 'evaluation')
LISTS = {'languages', 'modalities', 'tasks', 'diseases', 'biological_models', 'model_architectures'}
COMMON_SECTIONS = [('简介', 'description'), ('来源与采集', 'collection')]
TYPE_SECTIONS = {
    'dataset': [('标注与字段', 'annotations'), ('数据划分', 'splits')],
    'model': [('模型架构', 'model_architectures'), ('基础模型', 'base_model'), ('权重精度', 'precision'),
              ('运行框架', 'framework'), ('输入', 'inputs'), ('输出', 'outputs'),
              ('运行环境与硬件', 'requirements'), ('评测说明', 'evaluation')],
    'bench': [('评测数据版本', 'data_version'), ('评测划分', 'splits'), ('评测指标', 'metric'),
              ('运行与评分规则', 'protocol'), ('基线', 'baseline'), ('结果与证据', 'results')],
}
FIELD_LABELS = dict((key, label) for label, key in COMMON_SECTIONS + sum(TYPE_SECTIONS.values(), []))
FIELD_LABELS.update(maintainer='维护人', version='固定版本', license='许可与访问限制', tasks='用途与任务',
                    usage='使用方法', citation='引用方式', size='规模与统计口径', location='获取位置')
REQUIRED = ('description', 'collection', 'maintainer', 'version', 'license', 'tasks', 'usage', 'citation', 'size', 'location')


def confirmed(value):
    """Placeholders and dates accidentally mapped to prose are not complete metadata."""
    if isinstance(value, list):
        return bool(value) and all(confirmed(v) for v in value)
    return isinstance(value, str) and bool(value.strip()) and not (
        re.match(r'^(待|尚未|未确认|未核实|未知|不详|unknown\b|TBD\b|已在共享盘发现)', value.strip(), re.I)
        or re.fullmatch(r'\d{4}-\d{2}-\d{2}', value.strip())
        or re.fullmatch(r'(不适用|无|N/A)[。.]?', value.strip(), re.I))


def finalize_cards(payload):
    """Common JSON/README/UI contract, also applied to newly discovered shared assets."""
    counts = {}
    for item in payload['items']:
        card = item['card']; meta = card['metadata']
        for field in FIELDS:
            meta.setdefault(field, [] if field in LISTS else None)
        kind = item['kind']
        required = list(REQUIRED) + [key for _, key in TYPE_SECTIONS[kind] if key != 'base_model']
        values = {**meta, 'size': card.get('size'), 'location': card.get('location')}
        labels = dict(FIELD_LABELS, **{key: title for title, key in TYPE_SECTIONS[kind]})
        missing = [{'field': key, 'label': labels[key]} for key in required if not confirmed(values.get(key))]
        card['schema_version'] = '2.1'
        project_provenance(item)
        card['resource_type'] = kind
        card['sections'] = [{'title': title, 'field': key, 'value': meta.get(key),
                             'source': card['content_sources'].get(key)}
                            for title, key in COMMON_SECTIONS + TYPE_SECTIONS[kind]]
        card['quality'] = {'required_count': len(required), 'missing': missing,
                           'complete_count': len(required) - len(missing)}
        card.setdefault('ledger_refs', [])
        card['ledger_refs'] = item.get('ledger_refs', card['ledger_refs'])
        for row in missing:
            counts[row['field']] = counts.get(row['field'], 0) + 1
    payload['card_audit'] = {'total': len(payload['items']), 'missing_counts': counts,
                           'note': '字段齐全程度不代表许可获批或内容已独立验证；以来源、核对日期和原件权限为准。'}
    return payload


def apply_card_editorials(payload, data_root):
    """Apply authored prose after discovery, before the access/storage review."""
    path = data_root / 'dataset-card-overrides.json'
    overrides = json.loads(path.read_text(encoding='utf-8'))['cards'] if path.is_file() else {}
    index = data_root / 'resource-card-index.json'
    if index.is_file():
        records = json.loads(index.read_text(encoding='utf-8'))['items']
        hidden = {row['item']['id'] for row in records if row['publication'] != 'published'}
        payload['items'] = [item for item in payload['items'] if item['id'] not in hidden]
    visible = {item['id'] for item in payload['items']}
    for item in payload['items']:
        item['card']['related_ids'] = [v for v in item['card'].get('related_ids', []) if v in visible]
        custom = overrides.get(item['id'], {})
        meta = item['card']['metadata']
        for key in FIELDS:
            if key not in custom: continue
            value = custom[key]
            if key in LISTS:
                if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
                    raise ValueError('Invalid list metadata')
            elif value is not None and not isinstance(value, str):
                raise ValueError('Invalid text metadata')
            if key == 'summary': item['summary'] = value or item['summary']
            else: meta[key] = value
        if 'provenance' in custom:
            validate_provenance(custom['provenance'], (*FIELDS, 'size', 'location'))
            item['card']['provenance'] = custom['provenance']
        for key in ('reviewed_at', 'evidence'):
            if custom.get(key): item['card'][key] = custom[key]
    return payload


def validate_observation(card):
    from pathlib import PurePosixPath
    for key in ('size', 'status', 'location', 'files_checked_at', 'files_note'):
        if card.get(key) is not None and not isinstance(card[key], str):
            raise ValueError('Invalid observation text')
    location = card.get('location')
    if location and (not location.startswith((
            '/data/share/datasets/', '/data/share/models/', '/data/share/bench/',
            '/data/share_cold/datasets/', '/data/share_cold/models/', '/data/share_cold/bench/'))
            or '..' in PurePosixPath(location).parts):
        raise ValueError('Invalid shared location')
    files = card.get('files', [])
    if not isinstance(files, list) or len(files) > 100:
        raise ValueError('Invalid file observation list')
    for f in files:
        if not isinstance(f, dict) or set(f) != {'name', 'bytes', 'type'} or not isinstance(f['name'], str) or not isinstance(f['type'], str):
            raise ValueError('Invalid file observation')
        if '/' in f['name'] or f['name'] in ('.', '..') or f['name'].startswith('.'):
            raise ValueError('Invalid displayed file name')
        if f['bytes'] is not None and (type(f['bytes']) is not int or f['bytes'] < 0):
            raise ValueError('Invalid file size')
    if not isinstance(card.get('formats', []), list) or any(not isinstance(v, str) for v in card.get('formats', [])):
        raise ValueError('Invalid formats')
    preview = card.get('preview')
    if preview is not None:
        if not isinstance(preview, dict) or type(preview.get('available')) is not bool:
            raise ValueError('Invalid preview')
        if not isinstance(preview.get('rows'), list) or len(preview['rows']) > 20:
            raise ValueError('Invalid preview rows')
        allowed = {'sample', 'task_file', 'format', 'sample_rate_hz', 'channels', 'frames', 'duration_seconds', 'bits_per_sample', 'file', 'bytes', 'audio_file'}
        for row in preview['rows']:
            if not isinstance(row, dict) or set(row) - allowed or any(type(v) not in (str, int, float) for v in row.values()):
                raise ValueError('Unsupported preview field')
            if 'audio_file' in row and (not isinstance(row['audio_file'], str) or '/' in row['audio_file'] or '\\' in row['audio_file'] or not row['audio_file'].endswith('.wav') or row['audio_file'].startswith('.')):
                raise ValueError('Invalid preview audio reference')
        if not isinstance(preview.get('schemas'), list):
            raise ValueError('Invalid preview schema')
        for schema in preview['schemas']:
            if not isinstance(schema, dict) or not isinstance(schema.get('file'), str) or not isinstance(schema.get('columns'), list) or any(not isinstance(c, str) for c in schema['columns']):
                raise ValueError('Invalid preview columns')


def enrich_cards(data_root, items, mapping):
    path = data_root / 'dataset-card-overrides.json'
    overrides = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema_version': '1.0', 'cards': {}}
    if overrides.get('schema_version') != '1.0' or not isinstance(overrides.get('cards'), dict):
        raise ValueError('Invalid dataset card overrides')
    known = {item['id'] for item in items}
    # A live ledger can omit a formerly visible row. Keep its editorial record dormant.
    sources = {entry['asset_id']: entry for entry in mapping['items']}
    for item in items:
        source = sources.get(item.get('asset_id', item['id']), {})
        doc = source.get('documentation', {})
        research = doc.get('research', {})
        metadata = {field: [] if field in LISTS else None for field in FIELDS}
        metadata.update(summary=item['summary'], description=item['summary'],
                        version=(source.get('version') or {}).get('release_id'),
                        license=(doc.get('license') or {}).get('detail') if (doc.get('license') or {}).get('state') not in (None, 'unknown') else None,
                        languages=item.get('languages') or research.get('languages', []), modalities=research.get('modalities', []),
                        tasks=item.get('use_cases', []),
                        maintainer=(doc.get('maintainer') or {}).get('name'),
                        collection=research.get('background') or None,
                        limitations='\n'.join(research.get('caveats', [])) or item.get('usage_note'),
                        usage='\n'.join(research.get('getting_started', [])) or item.get('usage_note'))
        config = doc.get('model_configuration') or {}
        io = research.get('inference_io') or {}
        metadata.update(model_architectures=config.get('architectures') or [],
                        precision=config.get('torch_dtype'),
                        framework=('transformers ' + str(config['transformers_version'])) if config.get('transformers_version') else None,
                        inputs=io.get('input') if isinstance(io, dict) else None,
                        outputs=io.get('output') if isinstance(io, dict) else None)
        # Published, dated source fields are facts; directory names are not version evidence.
        for field in ('annotations', 'splits', 'citation', 'requirements', 'evaluation'):
            if isinstance(research.get(field), str): metadata[field] = research[field]
        custom = overrides['cards'].get(item['id'], {})
        if not isinstance(custom, dict) or set(custom) - set(FIELDS) - {'provenance', 'evidence', 'reviewed_at', 'related_ids', 'size', 'status', 'location', 'files', 'files_checked_at', 'files_note', 'formats', 'preview'}:
            raise ValueError('Unknown card field')
        for key in FIELDS:
            if key not in custom:
                continue
            value = custom[key]
            if key in LISTS:
                if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
                    raise ValueError('Invalid list metadata')
            elif value is not None and not isinstance(value, str):
                raise ValueError('Invalid text metadata')
            metadata[key] = value
        related = custom.get('related_ids', [])
        if not isinstance(related, list) or any(not isinstance(v, str) or v == item['id'] for v in related):
            raise ValueError('Invalid explicit related resource ID')
        for key in ('evidence', 'reviewed_at'):
            if custom.get(key) is not None and not isinstance(custom[key], str):
                raise ValueError('Invalid editorial provenance')
        validate_observation(custom)
        validate_provenance(custom.get('provenance', {}), (*FIELDS, 'size', 'location'))
        item['summary'] = metadata.pop('summary') or item['summary']
        if custom.get('status'): item['status'] = custom['status']
        if custom.get('size'): item['count_label'] = custom['size']
        location = custom.get('location') or source.get('current_path')
        # Only already-published catalog locations. Never expose personal paths from ledger.
        if not isinstance(location, str) or not location.startswith((
                '/data/share/datasets/', '/data/share/models/', '/data/share/bench/',
                '/data/share_cold/datasets/', '/data/share_cold/models/', '/data/share_cold/bench/')):
            location = None
        quantity = doc.get('quantity') or {}
        size_bytes = quantity.get('size_bytes')
        size_detail = None
        if type(size_bytes) is int and size_bytes >= 0:
            size_detail = f"{size_bytes / 1024 ** 3:.2f} GiB（{size_bytes:,} 字节）" if size_bytes >= 1024 ** 3 else f"{size_bytes:,} 字节"
            size_detail += '；' + (quantity.get('scope') or '统计范围见来源说明。')
            if quantity.get('as_of'): size_detail += ' 核对时间：' + quantity['as_of']
        item['card'] = {'schema_version': '1.0', 'metadata': metadata,
                        'size': item.get('count_label'), 'location': location,
                        'size_detail': size_detail,
                        'observed_at': item.get('observed_at'), 'reviewed_at': custom.get('reviewed_at'),
                        'provenance': custom.get('provenance', {}),
                        'evidence': custom.get('evidence') or '来自现有资料说明及来源记录；空值表示尚未确认。',
                        'source_facts_at': research.get('reviewed_at') or research.get('local_observed_at'),
                        'related_ids': [v for v in related if v in known], 'preview': {'available': False, 'reason': '尚未发布经授权的示例记录。'},
                        'files': custom.get('files', []), 'files_note': custom.get('files_note', '尚无已核对的文件清单。'),
                        'files_checked_at': custom.get('files_checked_at'), 'formats': custom.get('formats') or item.get('formats', [])}
        if custom.get('preview'): item['card']['preview'] = custom['preview']
    return items


def card_readme(item):
    """Export YAML-compatible JSON values in frontmatter and an escaped plain-text body."""
    card = item['card']; meta = card['metadata']
    header = {'pretty_name': item['title'], 'resource_type': item['kind'], 'language': meta.get('languages', []), 'license': meta.get('license'),
              'task_categories': meta.get('tasks', []), 'tags': meta.get('modalities', []) + meta.get('diseases', []),
              'resource_id': item['id'], 'version': meta.get('version'), 'ledger_refs': card.get('ledger_refs', []),
              'content_sources': card.get('content_sources', {}), 'generation': card.get('generation', {})}
    lines = ['---'] + [key + ': ' + json.dumps(value, ensure_ascii=False) for key, value in header.items()] + ['---', '', "# " + {"dataset": "Dataset", "model": "Model", "bench": "Benchmark"}[item["kind"]] + " Card", '']
    sections = [('简介', item['summary'])]
    if meta.get('description') and meta['description'] != item['summary']:
        sections.append(('详细说明', meta['description']))
    sections += [(title, meta.get(key)) for title, key in COMMON_SECTIONS + TYPE_SECTIONS[item['kind']] if key != 'description']
    for title, value in sections + [('规模与统计口径', '\n'.join(v for v in (card.get('size'), card.get('size_detail')) if v)), ('固定版本', meta.get('version')),
                         ('维护人', meta.get('maintainer')), ('许可与访问限制', meta.get('license')),
                         ('使用限制', meta.get('limitations')), ('使用指南', meta.get('usage')), ('引用', meta.get('citation'))]:
        if isinstance(value, list): value = '、'.join(value)
        lines += ['## ' + title, ''] + ['    ' + line for line in (value or '待补充').splitlines()] + ['']
    lines += ['## 待补信息', '', '、'.join(row['label'] for row in card.get('quality', {}).get('missing', [])) or '见各字段来源与核对说明。', '']
    review = card.get('storage_review')
    if review:
        lines.extend(['## 原件与成员读取核对', '', review['checked_at'] + ' · ' + review['label'], '', review['note'], ''])
        lines.extend('    ' + p['scope'] + '  ' + p['path'] for p in review['locations'])
    lines.extend(markdown_sources(card))
    return '\n'.join(lines)
