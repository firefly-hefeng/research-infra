"""Dataset Card projection: reviewed overrides + source metadata, no filesystem scan."""
import json

FIELDS = ('maintainer', 'version', 'license', 'languages', 'modalities', 'tasks', 'diseases',
          'biological_models', 'model_architectures', 'collection', 'annotations', 'splits',
          'limitations', 'citation', 'usage', 'summary', 'description')
LISTS = {'languages', 'modalities', 'tasks', 'diseases', 'biological_models', 'model_architectures'}


def validate_observation(card):
    from pathlib import PurePosixPath
    for key in ('size', 'status', 'location', 'files_checked_at', 'files_note'):
        if card.get(key) is not None and not isinstance(card[key], str):
            raise ValueError('Invalid observation text')
    location = card.get('location')
    if location and (not location.startswith(('/data/share/datasets/', '/data/share/models/')) or '..' in PurePosixPath(location).parts):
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
        custom = overrides['cards'].get(item['id'], {})
        if not isinstance(custom, dict) or set(custom) - set(FIELDS) - {'evidence', 'reviewed_at', 'related_ids', 'size', 'status', 'location', 'files', 'files_checked_at', 'files_note', 'formats', 'preview'}:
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
        item['summary'] = metadata.pop('summary') or item['summary']
        if custom.get('status'): item['status'] = custom['status']
        if custom.get('size'): item['count_label'] = custom['size']
        location = custom.get('location') or source.get('current_path')
        # Only already-published catalog locations. Never expose personal paths from ledger.
        if not isinstance(location, str) or not location.startswith(('/data/share/datasets/', '/data/share/models/')):
            location = None
        item['card'] = {'schema_version': '1.0', 'metadata': metadata,
                        'size': item.get('count_label'), 'location': location,
                        'observed_at': item.get('observed_at'), 'reviewed_at': custom.get('reviewed_at'),
                        'evidence': custom.get('evidence') or '来自现有资料说明及来源记录；空值表示尚未确认。',
                        'related_ids': [v for v in related if v in known], 'preview': {'available': False, 'reason': '尚未发布经授权的示例记录。'},
                        'files': custom.get('files', []), 'files_note': custom.get('files_note', '尚无已核对的文件清单。'),
                        'files_checked_at': custom.get('files_checked_at'), 'formats': custom.get('formats') or item.get('formats', [])}
        if custom.get('preview'): item['card']['preview'] = custom['preview']
    return items


def card_readme(item):
    """Export YAML-compatible JSON values in frontmatter and an escaped plain-text body."""
    card = item['card']; meta = card['metadata']
    header = {'pretty_name': item['title'], 'language': meta.get('languages', []), 'license': meta.get('license'),
              'task_categories': meta.get('tasks', []), 'tags': meta.get('modalities', []) + meta.get('diseases', []),
              'resource_id': item['id'], 'version': meta.get('version')}
    lines = ['---'] + [key + ': ' + json.dumps(value, ensure_ascii=False) for key, value in header.items()] + ['---', '', "# " + {"dataset": "Dataset", "model": "Model", "bench": "Benchmark"}[item["kind"]] + " Card", '']
    for title, value in [('简介', item['summary']), ('数据内容', meta.get('description')), ('采集与来源', meta.get('collection')),
                         ('标注与字段', meta.get('annotations')), ('数据划分', meta.get('splits')), ('评测指标', meta.get('metric')), ('规模', card['size']),
                         ('使用限制', meta.get('limitations')), ('使用指南', meta.get('usage')), ('引用', meta.get('citation'))]:
        lines += ['## ' + title, ''] + ['    ' + line for line in (value or '待补充').splitlines()] + ['']
    review = card.get('storage_review')
    if review:
        lines.extend(['## 原件与成员读取核对', '', review['checked_at'] + ' · ' + review['label'], '', review['note'], ''])
        lines.extend('    ' + p['scope'] + '  ' + p['path'] for p in review['locations'])
    return '\n'.join(lines)
