from datetime import date
import json
from openpyxl import Workbook

from research_weekly.team_inventory import FILENAME, project_records, reviewed_materials
from test_system import env


def test_original_rows_search_and_download(env):
    cfg, app, _ = env
    app.config['RESEARCH']['security']['team_reports_shared'] = True
    book = Workbook()
    table = book.active
    table.title = '项目总表'
    table.append(['项目总表'])
    table.append(['按候选查证据'])
    table.append(['候选编号', '候选项目名称', '项目负责人', '梳理日期'])
    table.append(['H-01', '双说话人', '甲', date(2026, 11, 30)])
    table.append([None])
    table.append(['H-02', '多说话人', '乙', None])
    path = cfg['roots']['state'] / 'team-inventory' / FILENAME
    path.parent.mkdir()
    book.save(path)
    client = app.test_client()
    manifest = client.get('/api/team-inventory').json
    assert manifest['sheets'][0]['count'] == 2
    endpoint = '/api/team-inventory/sheets/0'
    assert client.get(endpoint + '?limit=1&row=6').json['offset'] == 1
    assert client.get(endpoint + '?q=双').json['rows'] == [
        {'number': 4, 'values': ['H-01', '双说话人', '甲', '2026-11-30']}]
    assert client.get(endpoint + '?row=5').status_code == 404
    assert client.get(endpoint + '?limit=0').status_code == 400
    assert client.get('/api/team-inventory/workbook').data == path.read_bytes()
    app.config['RESEARCH']['demo'] = False
    app.config['RESEARCH']['security']['team_reports_shared'] = False
    assert client.get('/api/team-inventory/workbook').status_code == 403


def test_candidates_require_exact_host_and_directory(env):
    cfg, _, _ = env
    def row(identifier, directory, assigned=''):
        return {'id': identifier, 'directory': directory, 'project_id': assigned, 'owner': '甲'}
    materials = {'A': [{'host': '101', 'path': '/data/x/MOSS/readme.md'}],
                 'B': [{'host': '47', 'path': '/data/x/other/method.py'}]}
    candidates = [row('explicit', '', 'B'), row('directory', '101 /data/x/MOSS'),
                  row('wrong-host', '47 /data/x/MOSS'), row('ambiguous', '101 /data/x/MOSS\n47 /data/x/other'),
                  row('name-only', '101 /data/other/MOSS'), row('unlisted-assignment', '101 /data/x/MOSS', 'C')]
    linked = project_records(cfg, candidates, materials, {'A', 'B'})
    assert [r['id'] for r in linked['A']] == ['directory']
    assert [r['id'] for r in linked['B']] == ['explicit']


def test_replaced_workbook_requires_same_material_source_and_path(env):
    cfg, _, _ = env
    root = cfg['roots']['state'] / 'team-inventory'
    root.mkdir()
    record = {'host': '101', 'path': '/data/project/a.txt', 'name': '模型'}
    bindings = [{**record, 'project_id': 'A'},
                {**record, 'path': '/same', 'project_id': 'A'},
                {**record, 'path': '/same', 'project_id': 'B'}]
    (root / 'material-links.json').write_text(json.dumps({'version': 1, 'links': bindings}))
    workbook_rows = [record, {**record, 'host': '47'}, {**record, 'path': '/changed'},
                     {**record, 'path': '/same'}, {**record, 'name': '新模型'}]
    assert reviewed_materials(cfg, workbook_rows, {'A','B'}) == {'A': [record]}
