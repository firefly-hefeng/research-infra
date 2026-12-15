import copy
import hashlib

import pytest

from research_weekly import team_framework as fw


@pytest.fixture
def snapshot(monkeypatch):
    monkeypatch.setattr(fw, 'BASE_DIGEST', hashlib.sha256(b'fixture').hexdigest())
    def row(number, level):
        values = {name: [] if key in ('members', 'products') else '' for key, name in fw.PROJECT_FIELDS.items()}
        values.update({'归并项目ID': 'TEST-' + str(number), '模型 / 能力名称': '实验 ' + str(number),
                       '主力人员': ['张三', '李四'], fw.GROUP_FIELD:level, fw.SECTION_FIELD:'板块'})
        return {'id':'rec' + str(number), 'fields':values}
    return {'schema_version':1, 'source_url':f'https://wcn5kauqqbj1.feishu.cn/base/fixture?table={fw.TABLE_ID}&view={fw.VIEW_ID}',
            'view_name':'样例', 'group_field':fw.GROUP_FIELD, 'observed_at':'2026-11-30T12:00:00+08:00',
            'levels':[{'id':'optb','label':'乙层'}, {'id':'opta','label':'甲层'}],
            'sections':[{'id':'opts','label':'板块'}],
            'records':[row(3,'乙层'),row(1,'乙层'),{'id':'rec4','fields':{fw.GROUP_FIELD:'甲层'}},row(2,'甲层')]}


def test_human_order_ids_members_and_placeholders(snapshot):
    view = fw.project_view(snapshot)
    categories = fw.categories(view)
    assert [x['id'] for x in categories] == ['TEST-3','TEST-1','TEST-2']
    assert [x['level'] for x in categories] == ['乙层','乙层','甲层']
    assert view['levels'][0]['projects'][0]['members'] == ['张三','李四']
    assert view['placeholder_count'] == 1 and view['project_count'] == 3
    assert fw.project_view({**snapshot,'observed_at':'2026-12-01T00:00:00Z'})['revision'] == view['revision']
    assert fw.project_view({**snapshot,'levels':snapshot['levels'][::-1]})['revision'] != view['revision']


@pytest.mark.parametrize('change', ['wrong-base', 'wrong-view', 'all-invalid'])
def test_failed_import_keeps_previous_state(tmp_path, snapshot, change):
    cfg = {'roots':{'state':tmp_path}}
    before = fw.install(tmp_path,snapshot)
    broken = copy.deepcopy(snapshot)
    if change == 'all-invalid':
        for row in broken['records']:
            if row['fields'].get('归并项目ID'):
                row['fields']['归并项目ID'] = ''
    else:
        old = 'fixture' if change == 'wrong-base' else fw.VIEW_ID
        broken['source_url'] = broken['source_url'].replace(old, 'unrelated')
    with pytest.raises(ValueError):
        fw.install(tmp_path,broken)
    assert fw.read(cfg) == before


@pytest.mark.parametrize('change,expected_code,expected_count', [
    ('unknown-group', 'unknown_level', 2),
    ('duplicate-project', 'duplicate_project_id', 1),
    ('incomplete', 'missing_project_id', 2),
])
def test_dirty_rows_are_skipped_or_isolated_without_breaking_valid_projects(tmp_path, snapshot, change, expected_code, expected_count):
    broken = copy.deepcopy(snapshot)
    if change == 'unknown-group':
        broken['records'][0]['fields'][fw.GROUP_FIELD] = '自动创造的层级'
    elif change == 'duplicate-project':
        broken['records'][0]['fields']['归并项目ID'] = 'TEST-2'
    elif change == 'incomplete':
        broken['records'][0]['fields']['归并项目ID'] = ''
    view = fw.install(tmp_path, broken)
    assert view['project_count'] == expected_count
    assert view['skipped_rows']
    assert all(item['code'] == expected_code for item in view['skipped_rows'])
    assert len(view['warnings']) == len(view['skipped_rows'])


def test_missing_snapshot_has_no_default_categories(tmp_path):
    assert fw.categories(fw.read({'roots':{'state':tmp_path}})) == []
