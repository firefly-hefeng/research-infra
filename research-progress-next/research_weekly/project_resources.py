"""Describe measured project storage and explicitly recorded inputs without opening files."""
from collections import defaultdict
from pathlib import PurePosixPath

MEASURED = {'complete', 'partial', 'limited'}


def resource_identity(root, resource):
    target = resource.get('target')
    if target:
        return root['node'], target
    if resource.get('device') is not None and resource.get('inode') is not None:
        return root['node'], resource['device'], resource['inode']
    return root['node'], resource['path']


def node_totals(roots):
    """Remove nested registration roots per node. Shared volumes across nodes stay separate."""
    groups = defaultdict(list)
    for root in roots:
        groups[root['node']].append(root)
    totals = []
    for node, rows in sorted(groups.items()):
        chosen = []
        for row in sorted(rows, key=lambda r: (len(PurePosixPath(r['path']).parts), r['path'])):
            if any(PurePosixPath(row['path']).is_relative_to(p['path']) for p in chosen):
                continue
            chosen.append(row)
        measured = [row for row in chosen if row['status'] in MEASURED]
        totals.append({'node': node, 'disk_bytes': sum(r['disk_bytes'] for r in measured) if measured else None,
                       'partial': any(r['status'] != 'complete' for r in chosen),
                       'measured_roots': len(measured), 'registered_roots': len(chosen)})
    return totals


def annotate(projects):
    users = defaultdict(set)
    for project in projects:
        for root in project.get('storage', {}).get('roots', []):
            for resource in root.get('resources', []):
                users[resource_identity(root, resource)].add(project['id'])
    result = []
    for project in projects:
        storage = project.get('storage', {})
        entries, known = [], set()
        for root in storage.get('roots', []):
            for resource in root.get('resources', []):
                key = resource_identity(root, resource)
                if key in known:
                    continue
                known.add(key)
                # Sharing a reference identifies reuse of a stored object, not its scientific equivalence.
                entries.append({**resource, 'node': root['node'], 'observed_at': root['observed_at'],
                                'referenced_by': sorted(users[key]), 'reuse': 'shared_reference' if len(users[key]) > 1 else 'single_reference'})
        datasets = []
        for experiment in project.get('experiments', []):
            if experiment.get('dataset'):
                datasets.append({'name': experiment['dataset'], 'experiment_id': experiment['id'],
                                 'source': experiment.get('source', ''), 'basis': 'experiment_record'})
        result.append({**project, 'resources': {
            'schema_version': 1, 'observed_at': storage.get('observed_at'),
            'nodes': node_totals(storage.get('roots', [])), 'entries': entries,
            'datasets': datasets, 'coverage': 'registered_directories',
            'note': '目录按节点去除嵌套后统计；同一共享盘在不同节点的数值可能重合。资源清单最多记录每个根目录 80 项。'}})
    return result
