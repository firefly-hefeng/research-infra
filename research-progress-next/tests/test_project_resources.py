from research_weekly.project_resources import annotate, node_totals
from research_weekly.project_storage import attach_storage, measure


def root(path='/data/users/a/study', node='101', **extra):
    return dict(path=path, node=node, status='complete', disk_bytes=100, observed_at='2026-12-02T12:00:00Z', **extra)


def test_totals_remove_nested_roots_keep_nodes_and_unknown_separate():
    rows=[root(),root('/data/users/a/study/checkpoints'),root(node='47')]
    totals=node_totals(rows)
    assert [r['disk_bytes'] for r in totals]==[100,100]
    rows[0]['status']='unreadable'
    assert node_totals(rows)[0]['disk_bytes'] is None


def test_reference_reuse_and_datasets_keep_evidence():
    model=dict(kind='model',path='/data/users/a/study/model',target='/data/share/models/M',basis='symlink')
    p=[{'id':v,'storage':{'roots':[root(resources=[model])]},'experiments':[{'id':'E1','dataset':'D v1','source':'report'}]} for v in ('P1','P2')]
    output=annotate(p)
    assert output[0]['resources']['entries'][0]['referenced_by']==['P1','P2']
    assert output[0]['resources']['datasets'][0]['experiment_id']=='E1'
    assert 'resources' not in p[0]


def test_no_storage_still_provides_recorded_inputs(tmp_path):
    result=attach_storage(tmp_path, {'projects':[{'id':'P','experiments':[{'id':'E','dataset':'D'}]}]})
    assert result['projects'][0]['resources']['datasets'][0]['name']=='D'
    assert result['projects'][0]['resources']['nodes']==[]


def test_scan_captures_weight_and_shared_reference_without_following(tmp_path):
    (tmp_path/'model.pt').write_bytes(b'weight')
    (tmp_path/'data').symlink_to('/data/share/datasets/known')
    row=measure(root(str(tmp_path.resolve())),[],100)
    assert row['links']==1
    assert {r['kind'] for r in row['resources']}=={'weight','dataset'}
    assert row['counters']['weight_bytes']==6


def test_dependency_files_count_as_disk_usage_not_model_resources(tmp_path):
    folder=tmp_path/'envs'/'python'/'site-packages'
    folder.mkdir(parents=True)
    (folder/'dependency.pth').write_bytes(b'path')
    (folder/'nfkc.bin').write_bytes(b'tokenizer')
    (tmp_path/'model.pth').write_bytes(b'weight')
    row=measure(root(str(tmp_path.resolve())),[],100)
    assert row['logical_bytes']==19 and row['files']==3
    assert [r['name'] for r in row['resources']]==['model.pth']
    assert row['counters']['weight_files']==1
