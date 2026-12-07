"""Rebuild a legacy result edition from file references verified on their source nodes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil

from .build_results import build


def rebuild(edition, decisions, seed, output):
    old = json.loads((edition / 'summary.json').read_bytes())
    seed.mkdir(mode=0o700, parents=True, exist_ok=True)

    def admitted(row):
        path = row.get('path')
        if not isinstance(path, str):
            return False
        digest = sha256(path.encode()).hexdigest()
        return decisions.get(str(row.get('host')), {}).get(digest) == 'ok'

    def selected(row, fields):
        return {key: row[key] for key in fields.split() if key in row}

    sources = [selected(row, 'id host path title date date_type sha256 status') for row in old['sources'] if admitted(row)]
    allowed = {row['id'] for row in sources}
    note_id = 'source-visibility-review'
    sources.append({'id': note_id, 'title': '团队来源权限复核记录', 'status': 'administrative',
                    'locator': '用于说明项目覆盖范围，未据此认定科学结果。'})

    def supported(row):
        return bool(row.get('source_ids')) and set(row['source_ids']) <= allowed

    def refs(row):
        return [identifier for identifier in row.get('source_ids', []) if identifier in allowed]

    projects = []
    records = []
    for item in old['records']:
        result = selected(item, 'id name owner project_id secondary_project_ids')
        result['source_ids'] = refs(item)
        records.append(result)
    for item in old['projects']:
        result = selected(item, 'id name direction_id secondary_direction_ids owners record_ids')
        result['source_ids'] = refs(item) or [note_id]
        result['results'] = [row for row in item.get('results', []) if supported(row)]
        ids = {row['id'] for row in result['results']}
        result['representative_result_ids'] = [ident for ident in item.get('representative_result_ids', []) if ident in ids]
        result['conclusion'] = (f"共有 {len(ids)} 条结果的全部来源通过团队访问权限复核。"
                                if ids else "项目已登记，当前没有全部来源通过权限复核的结果。")
        result['best_status'] = 'undetermined'
        result['best_result_ids'] = []
        projects.append(result)
    directions = []
    for item in old['directions']:
        result = selected(item, 'id name project_ids representative_ids')
        result.update(source_ids=refs(item), conclusion=f"收录 {len(item['project_ids'])} 个项目。",
                      question='', route='', stage='', reliability='', gaps='')
        directions.append(result)
    result_count = sum(len(item['results']) for item in projects)
    catalogue = {'schema_version': old.get('schema_version', 1), 'title': old['title'], 'as_of': old['as_of'],
                 'review_status': 'automatic', 'projects': projects, 'directions': directions, 'records': records,
                 'overview': f"按来源所在节点的权限核实 {len(allowed)} 条资料，可发布 {result_count} 条完整引用的结果。",
                 'overview_source_ids': [note_id], 'assets': [], 'conflicts': [], 'actions': [], 'sources': sources}

    groups = [g for p in old['projects'] for g in p.get('physical', [])] + old.get('unassigned_inventory', [])
    physical = []
    figures = seed / 'figures'
    figures.mkdir(exist_ok=True)
    for group in groups:
        row = {'id': group['id'], 'roots': [selected(v, 'host path status') for v in group.get('roots', []) if admitted(v)],
               'sources': [selected(v, 'source_id host path kind title date date_kind sha256 status')
                           for v in group.get('sources', []) if admitted(v)], 'figures': []}
        for figure in group.get('figures', []):
            if admitted(figure):
                name = Path(figure['asset']).name
                before = edition / 'figures' / name
                if not before.is_file() or sha256(before.read_bytes()).hexdigest() != name.partition('.')[0]:
                    raise ValueError('Historical figure does not match its image digest')
                shutil.copyfile(str(before), str(figures / name))
                row['figures'].append(selected(figure, 'asset host path source_id title date date_kind sha256 width height'))
        physical.append(row)
    discover = old.get('discovery', {})
    discover = {'rows': [selected(v, 'host path state') for v in discover.get('rows', []) if admitted(v)]}
    inventory = {'projects': physical, 'scope': {'coverage_note': '仅列入本次逐路径核对通过的团队来源。',
                                                'totals': {'verified_sources': len(allowed)}}}
    files = {'synthesis.json': catalogue, 'physical-evidence.json': inventory, 'discovery-index.json': discover}
    for name, contents in files.items():
        (seed / name).write_text(json.dumps(contents, ensure_ascii=False, sort_keys=True), encoding='utf-8')
    return build(seed/'synthesis.json', seed/'physical-evidence.json', output, seed/'discovery-index.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('edition', 'decisions', 'seed', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    decisions = {node: json.loads((args.decisions / (node+'-published-access.json')).read_bytes()) for node in ('101','47')}
    print(rebuild(args.edition, decisions, args.seed, args.output))
