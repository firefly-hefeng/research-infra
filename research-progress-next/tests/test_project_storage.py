import os
from pathlib import Path

import pytest

from research_weekly.project_storage import allowed, attach_storage, combine, measure, plan, write


def test_same_path_ids_and_missing_nodes_are_explicit(tmp_path):
    path = '/data/users/member/projects/study'
    registered = {'roots': [{'node': '47', 'path': path, 'project_id': 'old'}]}
    catalogue = {'projects': [{'id': 'P'}], 'records': [{'id': 'old', 'project_id': 'P', 'roots': ['47  '+path]}]}
    mapping = plan(registered, catalogue, cards=[{'id': 'NEW'}])
    assert mapping['roots'] == [{'node': '47', 'path': path, 'projects': ['P']}]
    assert not allowed('/data/users/member') and not allowed(path+'/../../elsewhere')
    with pytest.raises(ValueError):
        combine(mapping, [])
    base = {'node': '47', 'revision': mapping['revision'], 'completed_at': '2026-12-02T09:00:00Z'}
    entry = dict(mapping['roots'][0], status='missing', observed_at=base['completed_at'],
                 disk_bytes=0, logical_bytes=0, files=0, links=0, errors=0, mount_boundaries=0, children=[])
    output = combine(mapping, [dict(base, roots=[entry])])
    payload = {'projects': [{'id':'P'}, {'id':'NEW'}]}
    write(tmp_path/'project-storage.json', output)
    enriched = attach_storage(tmp_path, payload)
    assert enriched['projects'][0]['storage']['roots'][0]['status'] == 'missing'
    assert enriched['projects'][1]['storage']['roots'] == []
    assert 'storage' not in payload['projects'][0]


@pytest.mark.skipif(not hasattr(os, 'O_DIRECTORY') or not hasattr(os.stat_result, 'st_blocks'), reason='Linux scan')
def test_directory_blocks_links_sparse_file_and_limit(tmp_path):
    group = tmp_path/'input'
    group.mkdir()
    data = group/'large.bin'
    with data.open('wb') as stream:
        stream.truncate(128*1024**2)
    os.link(data, group/'same')
    (group/'alias').symlink_to(data)
    entry = {'node':'101', 'path':str(tmp_path.resolve()), 'projects':['P']}
    evidence = []
    row = measure(entry, evidence, 12)
    assert row['status'] == 'complete'
    assert row['logical_bytes'] == 128*1024**2 and row['files'] == 1
    assert row['disk_bytes'] < row['logical_bytes'] and row['children'][0]['name'] == 'input'
    assert row['hardlinks_skipped'] == row['links'] == len(evidence) == 1
    assert Path(evidence[0][0]).parent == group
    assert measure(entry, [], 1)['status'] == 'limited'
