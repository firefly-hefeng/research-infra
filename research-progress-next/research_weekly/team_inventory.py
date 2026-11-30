"""Read the shared project inventory workbook without modifying the original or its project assignments."""
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime
from functools import lru_cache
import json
from pathlib import PurePosixPath
import sqlite3
from zipfile import BadZipFile

from flask import Blueprint, abort, current_app, jsonify, request, send_file
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from . import team_framework
from .core import child, read_text
from .daily_reports import team_sharing_enabled
from .experiment_observations import _database

blueprint = Blueprint('team_inventory', __name__, url_prefix='/api/team-inventory')
FILENAME = '科研项目与成果盘点（含来源和负责人）.xlsx'
CANDIDATE_FIELDS = {
    'id': '候选编号', 'name': '候选项目名称', 'owner': '项目负责人', 'host': '来源主机',
    'directory': '实验来源目录（主机及完整路径）', 'project_id': '归并后项目 ID（填写）',
    'question': '研究问题与具体内容', 'progress': '探索进展与路线', 'result': '已记录结果',
    'limitation': '限制与未决问题', 'next_step': '下一步验证',
}
MATERIAL_FIELDS = {
    'name': '项目材料或模型成果', 'purpose': '用途及证据范围', 'host': '主机或来源',
    'path': '关键文件或目录', 'status': '核验状态', 'date': '观察或登记日期',
}


def source_path():
    cfg = current_app.config['RESEARCH']
    if not team_sharing_enabled(cfg):
        abort(403, '此部署尚未启用团队材料共享')
    path = child(cfg['roots']['state'], 'team-inventory', FILENAME)
    if not path.is_file():
        abort(404, '尚未导入科研项目与成果盘点表')
    return path


def cell_text(value):
    if isinstance(value, datetime):
        if value.time() == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat(sep=' ', timespec='seconds')
    if isinstance(value, date):
        return value.isoformat()
    return '' if value is None else str(value)


@lru_cache(maxsize=2)
def read_workbook(path, stamp):
    """The inode/size/mtime stamp invalidates the cache when maintenance replaces a workbook."""
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    sheets, sheets_rows, candidates = [], [], []
    materials = []
    try:
        for index, sheet in enumerate(book.worksheets):
            if sheet.sheet_state != 'visible':
                continue
            stream = enumerate(sheet.values, start=1)
            # All inventory worksheets start with a title, usage note and header row.
            next(stream, None)
            note = next(stream, (2, ()))[1]
            headings = next(stream, (3, ()))[1]
            columns = [cell_text(value) for value in headings]
            while columns and not columns[-1]:
                columns.pop()
            if not columns:
                raise ValueError(f'工作表「{sheet.title}」缺少第 3 行表头')
            rows = []
            for number, values in stream:
                cells = [cell_text(v) for v in values[:len(columns)]]
                if not any(cells):
                    continue
                cells.extend([''] * (len(columns) - len(cells)))
                rows.append({'number': number, 'values': cells})
                if sheet.title not in ('项目总表', '关键成果和文件'):
                    continue
                by_header = dict(zip(columns, cells))
                if sheet.title == '项目总表':
                    item = {key: by_header.get(label, '') for key, label in CANDIDATE_FIELDS.items()}
                    if item['id']:
                        candidates.append({**item, 'sheet': index, 'row': number})
                else:
                    item = {key: by_header.get(label, '') for key, label in MATERIAL_FIELDS.items()}
                    materials.append({**item, 'sheet': index, 'row': number})
            sheets.append({'index': index, 'name': sheet.title, 'description': cell_text(note[0]) if note else '',
                           'columns': columns, 'count': len(rows), 'data_start_row': rows[0]['number'] if rows else 4})
            sheets_rows.append(rows)
    finally:
        book.close()
    return sheets, sheets_rows, candidates, materials


def inventory():
    path = source_path()
    stat = path.stat()
    try:
        return read_workbook(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
    except (BadZipFile, InvalidFileException, ValueError) as exc:
        current_app.logger.warning('Invalid project inventory: %s', type(exc).__name__)
        abort(503, '盘点表暂时无法读取，请核对工作簿格式')


def reviewed_materials(cfg, rows, project_ids):
    """Link only reviewed material/source/path triples. Changed or ambiguous identities stay in the sheet."""
    path = child(cfg['roots']['state'], 'team-inventory', 'material-links.json')
    if not path.exists():
        return {}
    try:
        doc = json.loads(read_text(path, 1_000_000))
        if doc['version'] != 1 or not isinstance(doc['links'], list):
            raise ValueError('Invalid project-material mapping')
        approved = defaultdict(set)
        for entry in doc['links']:
            if not all(isinstance(entry.get(key), str) and entry[key] for key in ('name', 'host', 'path', 'project_id')):
                raise ValueError('Invalid material identity')
            approved[(entry['name'], entry['host'], entry['path'])].add(entry['project_id'])
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        current_app.logger.warning('Invalid reviewed material links; showing source worksheets only')
        return {}
    matched = defaultdict(list)
    for row in rows:
        pids = approved.get((row['name'], row['host'], row['path']), set())
        if len(pids) == 1 and pids <= project_ids:
            matched[next(iter(pids))].append(row)
    return matched


def project_records(cfg, candidates, materials, project_ids):
    # Index only identities. An optional collector is not required to browse the workbook.
    roots = defaultdict(set)
    path = _database(cfg)
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)) as db:
                for node, directory, project in db.execute('SELECT node, path, project FROM roots WHERE active=1'):
                    roots[(str(node), directory)].add(project)
        except sqlite3.Error:
            current_app.logger.warning('Experiment directory index temporarily unavailable')
    # A recorded deliverable directly inside a candidate directory provides a source link,
    # even when nobody has approved merging the whole candidate into the current project.
    material_dirs = defaultdict(set)
    for project, records in materials.items():
        for record in records:
            if record['host'] in ('47', '101') and record['path'].startswith('/'):
                material_dirs[(record['host'], str(PurePosixPath(record['path']).parent))].add(project)
    result = defaultdict(list)
    for row in candidates:
        assigned = row['project_id'].strip()
        if assigned:
            if assigned in project_ids:
                result[assigned].append({**row, 'match': '盘点表归并 ID'})
            continue
        locations = [line.split(maxsplit=1) for line in row['directory'].splitlines()]
        keys = [(loc[0], loc[1]) for loc in locations if len(loc) == 2]
        registered = set().union(*(roots[key] for key in keys)) & project_ids
        related = set().union(*(material_dirs[key] for key in keys)) & project_ids
        if len(registered | related) == 1:
            project = next(iter(registered | related))
            match = '实验记录本登记目录一致' if registered else '来源主机和目录与成果文件一致'
            result[project].append({**row, 'match': match})
    return result


@blueprint.get('')
def index():
    cfg = current_app.config['RESEARCH']
    sheets, _, candidates, material_rows = inventory()
    ids = {p['id'] for level in team_framework.read(cfg)['levels'] for p in level['projects']}
    materials = reviewed_materials(cfg, material_rows, ids)
    return jsonify(filename=FILENAME, sheets=sheets,
                   projects=project_records(cfg, candidates, materials, ids),
                   materials=materials,
                   download_url='api/team-inventory/workbook')


def integer_arg(name, default, minimum, maximum=None):
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        abort(400, '无效的工作表分页参数')
    if value < minimum or (maximum is not None and value > maximum):
        abort(400, '工作表分页参数超出范围')
    return value


@blueprint.get('/sheets/<int:sheet_index>')
def sheet_page(sheet_index):
    sheets, sheets_rows, _, _ = inventory()
    for sheet, rows in zip(sheets, sheets_rows):
        if sheet['index'] == sheet_index:
            break
    else:
        abort(404, '工作表不存在')
    offset = integer_arg('offset', 0, 0)
    limit = integer_arg('limit', 30, 1, 100)
    row = integer_arg('row', None, 1)
    query = request.args.get('q', '').strip().casefold()
    if len(query) > 256:
        abort(400, '工作表查询过长')
    if query:
        rows = [r for r in rows if any(query in cell.casefold() for cell in r['values'])]
    if row is not None:
        position = next((i for i, record in enumerate(rows) if record['number'] == row), None)
        if position is None:
            abort(404, '当前工作表或筛选结果中没有该行')
        offset = position // limit * limit
    return jsonify(**sheet, offset=offset, limit=limit, total=len(rows), rows=rows[offset:offset + limit])


@blueprint.get('/workbook')
def workbook_download():
    return send_file(source_path(), as_attachment=True, download_name=FILENAME,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
