from pathlib import Path

import pytest

from research_weekly.notebook_roots import build_registry, pin_aliases


HEAD = ['候选编号','归并后项目 ID（填写）','来源账号','项目负责人','实验来源目录（主机及完整路径）']
PROJECTS = [{'id':'H-1','members':[{'id':'m1','name':'成员甲'}]}]


def test_verified_shared_mount_deduplicates_only_its_own_roots():
    locations = '\n'.join(f'{node} {p}' for node in ('47','101') for p in
                          ('/data/share/public/a/repo','/data/users/a/projects/repo'))
    rows = [HEAD,['H-1','','a','成员甲',locations]]
    result = build_registry(rows,PROJECTS,['/data/share'])['roots']
    assert len(result) == 3
    assert [r['node'] for r in result if r['path'].startswith('/data/share/')] == ['101']
    assert all(r['member_id']=='m1' for r in result)


def test_unresolved_owner_and_nonproject_path_rejected():
    with pytest.raises(ValueError):
        build_registry([HEAD,['H-1','','a','成员乙','47 /data/users/a/projects/repo']],PROJECTS)
    with pytest.raises(ValueError):
        build_registry([HEAD,['H-1','','a','成员甲','47 /data/users/a/../b/repo']],PROJECTS)


def test_pin_only_verified_release_below_registered_parent(tmp_path):
    release = tmp_path/'releases'/'v1'
    release.mkdir(parents=True)
    alias = tmp_path/'model'
    alias.symlink_to(release,target_is_directory=True)
    row = {'node':'101','project_id':'H-1','member_id':'m1','path':str(alias)}
    override = {'node':'101','path':str(alias),'target':str(release)}
    result = pin_aliases({'roots':[row]},[override])['roots'][0]
    assert Path(result['path']) == release and Path(result['source_alias']) == alias
    with pytest.raises(ValueError):
        pin_aliases({'roots':[row]},[{**override,'target':str(tmp_path.parent)}])
