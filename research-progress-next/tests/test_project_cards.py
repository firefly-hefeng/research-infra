from base64 import b64encode
from hashlib import sha256
import json

from flask import Flask
from openpyxl import Workbook
import pytest

from research_weekly.project_cards import blueprint, build_cards, public_text
from research_weekly.team_inventory import FILENAME


def test_public_search_fields_account_resolution_and_stable_pages(monkeypatch):
    from research_weekly import members, project_cards, project_context
    app = Flask(__name__)
    app.config['RESEARCH'] = {}
    app.register_blueprint(blueprint)
    cards = [
        {'id':'P1','name':'情感筛查','members':['甲'],'abstract':{'text':'评估抑郁症状'}},
        {'id':'P2','name':'访谈','members':['乙'],'keywords':['depression']},
        {'id':'AD','name':'认知基准','members':[],'private_notes':'抑郁'},
    ]
    monkeypatch.setattr(project_cards,'published_cards',lambda: {'revision':'r','projects':cards})
    monkeypatch.setattr(project_context,'notebook_contexts',lambda cfg: [])
    monkeypatch.setattr(members,'registered_members',lambda cfg: [{'id':'member-a','name':'甲'}])
    contributor = {'id':'member-a','name':'甲','linux_account':'account-a'}
    discovered = {'id':'candidate','name':'试验','members':['甲'],'contributors':[contributor],
                  'as_of':'2026-12-01','pending_merge':True}
    monkeypatch.setattr(project_context,'discoveries',lambda cfg: {'candidate':discovered})
    client = app.test_client()
    base = '/api/team/project-cards/context-index'
    params = {'q':'MDD','aliases':'抑郁|depression','limit':1}
    a = client.get(base,query_string=params).get_json()
    b = client.get(base,query_string={**params,'offset':1}).get_json()
    assert (a['count'],a['next_offset'],b['next_offset'],a['revision']) == (2,1,None,b['revision'])
    assert [p['matched_fields'] for p in a['projects']+b['projects']] == [['abstract'],['keywords']]
    assert all(p['id'] in p['context_url'] for p in a['projects']+b['projects'])
    matched = client.get(base,query_string={'q':'account-a'}).get_json()
    assert matched['resolved_member'] == {'id':'member-a','name':'甲'}
    assert {p['id'] for p in matched['projects']} == {'P1','candidate'}
    discovered['contributors'].append({'id':'b','name':'乙','linux_account':'account-a'})
    ambiguous = client.get(base,query_string={'q':'account-a'}).get_json()
    assert ambiguous['resolved_member'] is None and ambiguous['count']==0
    assert client.get(base,query_string={'limit':51}).status_code==400


def sheet(book, name, columns, rows):
    page = book.create_sheet(name)
    for row in [[name], ['供团队维护'], columns, *rows]:
        page.append(row)
    return page


def workbook(path, *, broken_reference=False, image_mime='image/png', image_bytes=b'\x89PNG\r\n\x1a\npreview',
             omit_image_chunk=False):
    book = Workbook()
    book.remove(book.active)
    sheet(book, '项目卡片', ['project_id', 'name', 'stage', 'overview', 'methods', 'members', 'limitations'],
          [['P1', '模型筛查', '科研审阅中', '结合两种方法，在/data/private/model/result.csv 记录结果。', '["基线","对照"]',
            '["甲","乙"]', '限定于开发集'], ['P2', '第二个项目']])
    sheet(book, '卡片实验', ['project_id', 'experiment_id', 'name', 'type', 'status', 'result', 'source'],
          [['P1', 'run', '微调', 'training', '完成', '命中增多', '/secret/path/one'],
           ['P1', 'review', '错误分析', '探索类', '中止', '样本不足', '/secret/path/two'],
           ['P2', 'run', '独立验证', '未定', '状态待核实']])
    sheet(book, '卡片指标', ['project_id', 'experiment_id', 'name', 'value', 'unit', 'scope'],
          [['P1', 'run', '缺失', None], ['P1', 'run', '差值', 0, '个百分点', '开发集']])
    image_desc = {'mime': image_mime, 'sha256': sha256(image_bytes).hexdigest(), 'attribution': '项目组'}
    line_desc = {'columns': ['训练步', '命中率'], 'rows': [[12, 0], [20, None], [24, 60.5]],
                 'x_label': '训练步', 'y_label': '命中率', 'unit': '%'}
    sheet(book, '卡片图表', ['project_id', 'figure_id', 'experiment_id', 'kind', 'title', 'data'],
          [['P1', 'curve', 'missing' if broken_reference else 'run', 'line', '验证曲线', json.dumps(line_desc)],
           ['P1', 'photo', '', 'image', '结构图', json.dumps(image_desc)]])
    encoded = b64encode(image_bytes).decode()
    chunks = [['P1', 'photo', 0, encoded[:8]]]
    if not omit_image_chunk:
        chunks.append(['P1', 'photo', 1, encoded[8:]])
    sheet(book, '卡片图像', ['project_id', 'figure_id', 'part', 'data'], chunks).sheet_state = 'hidden'
    book.save(path)
    book.close()


@pytest.fixture
def cards_app(tmp_path):
    root = tmp_path / 'team-inventory'
    root.mkdir()
    app = Flask(__name__)
    cfg = {'roots': {'state': tmp_path}, 'security': {'team_reports_shared': True}}
    app.config['RESEARCH'] = cfg
    app.register_blueprint(blueprint)
    return app.test_client(), cfg, root / FILENAME


def test_only_this_workbook_contributes_to_the_cards(cards_app):
    client, cfg, path = cards_app
    assert client.get('/api/team/project-cards').status_code == 404
    workbook(path)
    context = client.get('/api/team/project-cards/P1/context?limit=1').get_json()
    assert context['project']['id'] == 'P1' and context['counts']['experiments'] == 2
    assert [e['id'] for e in context['experiments']] == ['run'] and context['next_offset'] == 1
    later = client.get('/api/team/project-cards/P1/context?offset=1&limit=1').get_json()
    assert later['experiments'][0]['id'] == 'review' and later['next_offset'] is None
    assert 'storage' not in context and '/secret/path' not in str(context)
    assert client.get('/api/team/project-cards/P2/context?limit=0').status_code == 400
    assert client.get('/api/team/project-cards/MISSING/context').status_code == 404
    payload = build_cards(path)
    assert payload['mode'] == 'generated'
    assert payload['revision'] == sha256(path.read_bytes()).hexdigest()
    assert '/data/private' not in str(payload)
    assert '/secret/path' not in str(payload)
    first, second = payload['projects']
    assert first['members'] == ['甲', '乙']
    assert first['methods'] == ['基线', '对照']
    assert [(e['type'], e['status']) for e in first['experiments']] == [('training', '完成'), ('exploration', '中止')]
    assert second['experiments'][0]['type'] == 'unknown'
    assert [m['value'] for m in first['metrics']] == [None, 0]
    assert first['figures'][0]['rows'] == [[12, 0], [20, None], [24, 60.5]]
    response = client.get('/api/team/project-cards').json['projects']
    assert [{key: row[key] for key in original} for row, original in zip(response, payload['projects'])] == payload['projects']
    cfg['security']['team_reports_shared'] = False
    assert client.get('/api/team/project-cards/P1/context').status_code == 403
    assert client.get('/api/team/project-cards').status_code == 403
    assert client.get('/' + first['figures'][1]['image_url']).status_code == 403


def test_slash_separated_terms_in_project_descriptions_are_not_paths():
    sentences = ['原尝试增加的低/中/高三档因阈值未经临床拟合验证已撤回；缺独立新中心盲测。',
                 '按统一仓库模板提交代码/镜像/权重链接与黄金样本；明确二分类阈值口径。']
    assert [public_text(s) for s in sentences] == sentences
    assert public_text('检查 /private/实验/记录.csv 及/data/owner/work/results.csv。') == '检查 项目目录 及项目目录。'


@pytest.mark.parametrize(('mime', 'content'), [('image/png', b'\x89PNG\r\n\x1a\nexample'),
                                                 ('image/jpeg', b'\xff\xd8\xff\xe0example')])
def test_image_served_only_in_its_authorized_workbook_revision(cards_app, mime, content):
    client, _, path = cards_app
    workbook(path, image_mime=mime, image_bytes=content)
    image_url = '/' + build_cards(path)['projects'][0]['figures'][1]['image_url']
    response = client.get(image_url)
    assert (response.status_code, response.mimetype, response.data) == (200, mime, content)
    changed = path.with_suffix('.new.xlsx')
    workbook(changed, image_mime=mime, image_bytes=content, omit_image_chunk=True)
    changed.replace(path)
    assert 'image_url' not in build_cards(path)['projects'][0]['figures'][1]
    assert client.get(image_url).status_code == 404


def test_workbook_rejects_unresolved_experiment_references(cards_app):
    client, _, path = cards_app
    workbook(path, broken_reference=True)
    with pytest.raises(ValueError, match='未知项目或实验'):
        build_cards(path)
    assert client.get('/api/team/project-cards').status_code == 503


def test_legacy_skips_unassigned_rows_and_does_not_count_candidates_as_runs(tmp_path):
    path = tmp_path / FILENAME
    book = Workbook()
    sheet(book, '项目总表', ['候选编号', '候选项目名称', '归并后项目 ID（填写）', '已记录结果'],
          [['H-1', '共用名', None, '未归并结果'], ['H-2', '已确认的项目', 'P', '可读结论']])
    book.save(path)
    book.close()
    payload = build_cards(path)
    assert payload['mode'] == 'legacy'
    assert [(p['id'], p['results'], p['experiments']) for p in payload['projects']] == [('P', ['可读结论'], [])]


@pytest.mark.parametrize('problem', ['orphan_project', 'orphan_image', 'nonfinite', 'duplicate_id'])
def test_inconsistent_card_rows_are_never_silently_published(tmp_path, problem):
    from openpyxl import load_workbook
    path = tmp_path / FILENAME
    workbook(path)
    book = load_workbook(path)
    if problem == 'orphan_project':
        book['卡片指标']['A4'] = 'UNREGISTERED'
    elif problem == 'orphan_image':
        book['卡片图像']['B4'] = 'unregistered-figure'
    elif problem == 'nonfinite':
        book['卡片图表']['F4'] = '{"columns":["步","率"],"rows":[[10,NaN]]}'
    else:
        book['卡片实验'].append(['P1', 'run', '同一实验 ID 被重复登记', '训练类'])
    book.save(path)
    book.close()
    with pytest.raises(ValueError):
        build_cards(path)


def test_oversize_or_wrong_image_bytes_keep_the_readable_figure_only(cards_app, monkeypatch):
    from research_weekly import project_cards
    client, _, path = cards_app
    monkeypatch.setattr(project_cards, 'MAX_IMAGE_BYTES', 8)
    workbook(path)
    photo = build_cards(path)['projects'][0]['figures'][1]
    assert photo['title'] == '结构图' and 'image_url' not in photo
    monkeypatch.setattr(project_cards, 'MAX_IMAGE_BYTES', 1024)
    workbook(path, image_mime='image/png', image_bytes=b'plain text')
    payload = build_cards(path)
    assert 'image_url' not in payload['projects'][0]['figures'][1]
    url = '/api/team/project-cards/images/' + payload['revision'] + '/' + sha256(b'plain text').hexdigest()
    assert client.get(url).status_code == 404
