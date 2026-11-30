import csv

import pytest

from research_weekly import team_framework
from research_weekly.core import read_text
from research_weekly.notebook_projects import import_inventory, project_memberships
from test_system import env


def test_owner_import_merge_and_later_member_registration(env, tmp_path, monkeypatch):
    cfg = env[0]
    person = cfg['members'][0]
    framework = {'levels': [{'projects': [{'id': 'S20', 'name': '人工名称',
                                          'members': [person['name'], '协作成员']}]}]}
    monkeypatch.setattr(team_framework, 'read', lambda config: framework)
    sheet = tmp_path / 'inventory.csv'
    with sheet.open('w', newline='', encoding='utf-8-sig') as stream:
        csv.writer(stream).writerows([
            ['候选编号', '候选项目名称', '项目负责人', '来源账号', '归并后项目 ID（填写）'],
            ['H-001', '训练目录', person['name'], 'owner', 'S20']])
    assert import_inventory(cfg, sheet) == 1
    before, = project_memberships(cfg)
    assert before['id'] == 'S20' and before['name'] == '人工名称'
    assert [m['name'] for m in before['members']] == [person['name'], '协作成员']
    cfg['members'].append({'id': 'new_member', 'name': '协作成员'})
    assert project_memberships(cfg) == [before]
    assert not (cfg['roots']['members'] / 'new_member').exists()
    snapshot = cfg['roots']['state'] / 'project-catalog.json'
    original = read_text(snapshot)
    with sheet.open('a', newline='', encoding='utf-8') as stream:
        csv.writer(stream).writerow(['H-002', '未登记', '未核实姓名', 'other', ''])
    with pytest.raises(ValueError):
        import_inventory(cfg, sheet)
    assert read_text(snapshot) == original
