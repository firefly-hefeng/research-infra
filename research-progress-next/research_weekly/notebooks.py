"""Append-only electronic notebooks owned by each registered project/member pair."""
from contextlib import contextmanager
import io
import json
from pathlib import Path
import re
import sqlite3
import uuid

from flask import Blueprint, abort, current_app, jsonify, request, send_file

from .core import child, now
from .daily_reports import team_sharing_enabled
from .experiment_observations import observation_counts, observation_detail, observation_versions, observations_page, preview_snapshot, recent_observations
from .mlflow_reader import Reader, RunNotFound, TrackingUnavailable, tracking_uri
from .project_context import notebook_memberships as project_memberships
from .eln_api import load_registry, registry_root
from .eln_model import normalize_experiment, validate_experiment

blueprint = Blueprint("notebooks", __name__, url_prefix="/api/notebooks")
NOTE_FIELDS = ("question", "method", "result", "next_step")
RECORD_FIELDS = {
    "schema_version", "id", "experiment_id", "project_id", "kind", "name", "owner",
    "collaborators", "times", "status", "question", "hypothesis", "purpose", "basic",
    "datasets", "design", "execution", "results", "interpretation", "evidence", "gaps",
    "missing_fields", "legacy", "provenance",
}


def config():
    cfg = current_app.config["RESEARCH"]
    if not team_sharing_enabled(cfg):
        abort(403, "此工作区尚未启用团队共享")
    return cfg


@blueprint.get("/tracking.py")
def training_helper():
    config()
    return send_file(Path(__file__).with_name("tracking.py"), mimetype="text/x-python",
                     as_attachment=True, download_name="tracking.py")


@contextmanager
def database(cfg):
    path = child(cfg["roots"]["state"], "experiment-notebooks.sqlite3")
    db = sqlite3.connect(path, timeout=8)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS notebooks (
                project TEXT NOT NULL, member TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY(project, member))""")
            db.execute("""CREATE TABLE IF NOT EXISTS entries (
                project TEXT NOT NULL, member TEXT NOT NULL, id TEXT NOT NULL, created_at TEXT NOT NULL,
                content TEXT NOT NULL, PRIMARY KEY(project, member, id))""")
            yield db
    finally:
        db.close()


def book(cfg, project_id, member_id):
    from .project_mapping import canonical_project
    project_id = canonical_project(cfg, project_id)
    project = next((p for p in project_memberships(cfg) if p["id"] == project_id), None)
    member = next((m for m in (project or {}).get("members", []) if m["id"] == member_id), None)
    if not member:
        abort(404, "未找到该项目的成员记录本")
    return {"id": project["id"], "name": project["name"]}, member


def ensure_books(db, pairs, timestamp):
    db.executemany("INSERT OR IGNORE INTO notebooks VALUES(?, ?, ?)",
                   ((p, m, timestamp) for p, m in pairs))


@blueprint.get("")
def index():
    cfg = config()
    projects = project_memberships(cfg)
    counts = observation_counts(cfg)
    for project in projects:
        for member in project['members']:
            member['observation_count'] = counts.get((project['id'], member['id']), 0)
    with database(cfg) as db:
        ensure_books(db, ((p["id"], m["id"]) for p in projects for m in p["members"]), now(cfg).isoformat())
    payload = {"projects": projects, "mlflow_configured": bool(tracking_uri(cfg))}
    snapshot = preview_snapshot(cfg)
    if snapshot:
        payload["capture_snapshot"] = snapshot
    return jsonify(payload)


@blueprint.get('/observed')
def observed():
    cfg = config()
    limit = request.args.get('limit', 6, type=int)
    if not 1 <= limit <= 30:
        abort(400, '最近实验数量须在 1 到 30 之间')
    people = {(p['id'],m['id']):(p['name'],m['name']) for p in project_memberships(cfg) for m in p['members']}
    page = recent_observations(cfg, limit=limit)
    items = []
    for item in page['items']:
        names = people.get((item['project_id'],item['member_id']))
        if names:
            items.append({**item, 'project_name':names[0], 'member_name':names[1], 'observation_id':item['id']})
    return jsonify({**page, 'items':items})


def entry_json(row):
    return {"id": row[0], "created_at": row[1], **json.loads(row[2])}


def book_entries(cfg, project_id, member_id):
    from .project_mapping import canonical_project, public_view
    canonical = canonical_project(cfg, project_id)
    aliases = public_view(cfg)['aliases']
    projects = [canonical, *(old for old, target in aliases.items() if target == canonical)]
    with database(cfg) as db:
        ensure_books(db, [(canonical, member_id)], now(cfg).isoformat())
        return [entry_json(row) for row in db.execute(
            "SELECT id, created_at, content FROM entries WHERE project IN (" + ','.join('?' for _ in projects) +
            ") AND member=? ORDER BY created_at DESC, id DESC", (*projects, member_id))]


def _tracking_runs(cfg, canonical, member_id, token):
    from .project_mapping import member_source_projects
    source_pids = member_source_projects(cfg, canonical, member_id)
    if len(source_pids) == 1 or token:
        return Reader(cfg, canonical, member_id).runs(token)
    primary = Reader(cfg, canonical, member_id).runs('')
    merged = list(primary['runs'])
    seen = {r['id'] for r in merged}
    status = primary['tracking_status']
    for spid in source_pids[1:]:
        extra = Reader(cfg, spid, member_id).runs('')
        if extra['tracking_status'] == 'ok':
            status = 'ok'
        for run in extra['runs']:
            if run['id'] not in seen:
                seen.add(run['id'])
                merged.append(run)
    merged.sort(key=lambda r: (r.get('start_time') or 0, r.get('id') or ''), reverse=True)
    return {'tracking_status': status, 'runs': merged,
            'more_runs': primary['more_runs'], 'next_page_token': primary['next_page_token']}


def _check_run_reader(cfg, canonical, member_id, run_id):
    from .project_mapping import member_source_projects
    if not tracking_uri(cfg):
        abort(503, "尚未配置 MLflow Tracking")
    source_pids = member_source_projects(cfg, canonical, member_id)
    last_not_found = None
    for spid in source_pids:
        reader = Reader(cfg, spid, member_id)
        try:
            reader.check_run(run_id)
            return reader
        except RunNotFound as exc:
            last_not_found = exc
    raise last_not_found or RunNotFound()


@blueprint.get("/<project_id>/<member_id>")
def detail(project_id, member_id):
    from .auto_notebook import project_evidence
    cfg = config()
    project, member = book(cfg, project_id, member_id)
    canonical = project['id']
    entries = book_entries(cfg, canonical, member_id)
    offset = request.args.get('observation_offset', 0, type=int)
    if offset < 0:
        abort(400, '目录实验页码无效')
    page = observations_page(cfg, canonical, member_id, offset=offset)
    selected = None
    if request.args.get('observation'):
        selected = observation_detail(cfg, canonical, member_id, request.args['observation'])
        if selected is None:
            abort(404, '此项目与成员下未找到该实验')
    tracking = {"runs": [], "tracking_status": "not_configured", "more_runs": False, "next_page_token": ""}
    if tracking_uri(cfg):
        token = request.args.get("page_token", "")
        if len(token) > 4096:
            abort(400, "运行分页标记过长")
        try:
            tracking = _tracking_runs(cfg, canonical, member_id, token)
        except TrackingUnavailable:
            tracking["tracking_status"] = "unavailable"
    return jsonify(project=project, member=member, entries=entries, **tracking,
                   observations=page['observations'], observation_total=page['total'],
                   next_observation_offset=page['next_offset'], collectors=page['collectors'],
                   selected_observation=selected, reported_progress=project_evidence(cfg).get((canonical, member_id),
                       {'revision': None, 'period': None, 'items': []}))


@blueprint.get("/<project_id>/<member_id>/observations/<ident>/revisions")
def observed_versions(project_id, member_id, ident):
    cfg = config()
    book(cfg, project_id, member_id)
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        abort(404, "未找到该目录记录")
    before = request.args.get("before")
    if before is not None and not re.fullmatch(r"[1-9][0-9]{0,8}", before):
        abort(400, "历史版本页码无效")
    result = observation_versions(cfg, project_id, member_id, ident,
                                  before=int(before) if before is not None else None)
    if result is None:
        abort(404, "此项目与成员下未找到该目录记录")
    return jsonify(result)


@blueprint.get("/<project_id>/<member_id>/notebook.ipynb")
def export_notebook(project_id, member_id):
    from .auto_notebook import generate, notebook_path
    cfg = config()
    project, member = book(cfg,project_id,member_id)
    observation, run_id = request.args.get('observation'), request.args.get('run')
    page_value = request.args.get('page')
    if page_value is not None and not re.fullmatch(r'[1-9]\d{0,6}',page_value):
        abort(400,'目录页无效')
    page = int(page_value) if page_value is not None else None
    if sum(bool(option) for option in (observation,run_id,page)) > 1 or (run_id and not valid_run_id(run_id)):
        abort(400, '请选择一项有效实验')
    snapshot = False
    try:
        value, _ = generate(cfg,project,member,observation=observation,run_id=run_id,catalog_page=page)
    except KeyError:
        abort(404, '此记录本未找到指定实验')
    except TrackingUnavailable:
        from .experiment_observations import cached_book_visible
        canonical = project['id']
        value = notebook_path(cfg, canonical, member_id)
        if (observation or run_id or page or not value.is_file()
                or not cached_book_visible(cfg, canonical, member_id)):
            raise
        snapshot = True
    filename = f"{project['id']}-{member_id}"
    if observation or run_id:
        filename += '-' + (observation or run_id)
    elif page:
        filename += f'-page-{page}'
    response = send_file(io.BytesIO(value) if isinstance(value,bytes) else value,
                         mimetype='application/x-ipynb+json', as_attachment=True,
                         download_name=filename+'.ipynb', max_age=0)
    response.headers['X-Notebook-Snapshot'] = 'last-success' if snapshot else 'current'
    return response


def valid_run_id(run_id):
    return isinstance(run_id, str) and re.fullmatch("[0-9a-f]{32}", run_id)


def normal_entry():
    if not request.is_json:
        abort(415, "实验记录须使用 application/json")
    data = request.get_json()
    allowed = {"request_id", "title", "run_id", "experiment_id", "observation_id", "record", *NOTE_FIELDS}
    if not isinstance(data, dict) or set(data) - allowed:
        abort(400, "实验记录字段无效")
    try:
        ident = uuid.UUID(str(data.get("request_id", ""))).hex
    except ValueError:
        abort(400, "需要有效的记录请求编号")
    fields = {}
    for key in ("title", *NOTE_FIELDS):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value) > (180 if key == "title" else 8000):
            abort(400, "记录标题限 180 字，每项内容限 8000 字")
        fields[key] = value.strip()
    if not fields["title"] or not any(fields[k] for k in NOTE_FIELDS):
        abort(400, "请填写标题及至少一项实验内容")
    run_id = data.get("run_id", "")
    if run_id not in ("", None) and not valid_run_id(run_id):
        abort(400, "无效的 MLflow 运行编号")
    fields["run_id"] = run_id or None
    for key in ("experiment_id", "observation_id"):
        value = data.get(key)
        if value not in (None, "") and (not isinstance(value, str) or len(value) > 256):
            abort(400, f"{key} 格式无效")
        if value not in (None, ""):
            fields[key] = value
    if data.get("record") is not None:
        raw = data["record"]
        if not isinstance(raw, dict) or set(raw) - RECORD_FIELDS:
            abort(400, "record 含未定义的顶级字段")
        record = normalize_experiment(raw)
        errors = validate_experiment(record)
        if errors:
            abort(400, "record 结构化实验记录无效：" + ", ".join(errors))
        fields["record"] = record
    return ident, fields


def replay(db, key, content):
    row = db.execute("SELECT id, created_at, content FROM entries WHERE project=? AND member=? AND id=?", key).fetchone()
    if row and row[2] != content:
        abort(409, "该请求编号已用于另一份记录")
    return entry_json(row) if row else None


def validate_links(cfg, project_id, member_id, fields):
    record = fields.get("record")
    if record and record.get("project_id") != project_id:
        abort(400, "record 不属于当前项目")
    experiment_id = fields.get("experiment_id")
    if experiment_id:
        registry = load_registry(registry_root(cfg))
        experiment = next((row for row in registry["experiments"] if row.get("id") == experiment_id), None)
        if experiment is None or experiment.get("project_id") != project_id:
            abort(404, "此项目中未找到该 ELN 实验")
        if record and record.get("id") != experiment_id:
            abort(400, "record 与 experiment_id 不一致")
    observation_id = fields.get("observation_id")
    if observation_id and observation_detail(cfg, project_id, member_id, observation_id) is None:
        abort(404, "此项目与成员下未找到该目录实验")


@blueprint.post("/<project_id>/<member_id>/entries")
def append(project_id, member_id):
    cfg = config()
    project, _ = book(cfg, project_id, member_id)
    canonical = project['id']
    ident, fields = normal_entry()
    key = (canonical, member_id, ident)
    content = json.dumps(fields, ensure_ascii=False)
    with database(cfg) as db:
        previous = replay(db, key, content)
    if previous:
        return jsonify(entry=previous), 200
    validate_links(cfg, canonical, member_id, fields)
    if fields["run_id"]:
        _check_run_reader(cfg, canonical, member_id, fields["run_id"])
    # Recheck inside the same write transaction so concurrent retries converge.
    created = now(cfg).isoformat()
    with database(cfg) as db:
        ensure_books(db, [(canonical, member_id)], created)
        previous = replay(db, key, content)
        if previous:
            return jsonify(entry=previous), 200
        db.execute("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", (*key, created, content))
    return jsonify(entry={"id": ident, "created_at": created, **fields}), 201


def configured_reader(cfg, project_id, member_id):
    if not tracking_uri(cfg):
        abort(503, "尚未配置 MLflow Tracking")
    return Reader(cfg, project_id, member_id)


@blueprint.get("/<project_id>/<member_id>/runs/<run_id>/history")
@blueprint.get("/<project_id>/<member_id>/runs/<run_id>/artifacts")
def run_details(project_id, member_id, run_id):
    cfg = config()
    project, _ = book(cfg, project_id, member_id)
    canonical = project['id']
    if not valid_run_id(run_id):
        abort(404, "未找到运行")
    reader = _check_run_reader(cfg, canonical, member_id, run_id)
    if request.path.endswith("/history"):
        metric = request.args.get("metric", "").strip()
        if not metric or len(metric) > 250:
            abort(400, "请选择有效的指标")
        return jsonify(reader.history(run_id, metric))
    path = request.args.get("path", "")
    if len(path) > 1024 or path.startswith("/") or "\\" in path or ".." in path.split("/"):
        abort(400, "产物目录无效")
    return jsonify(reader.artifacts(run_id, path))


@blueprint.errorhandler(TrackingUnavailable)
def unavailable(error):
    return jsonify(error="MLflow 暂时不可用，请检查跟踪服务连接"), 503


@blueprint.errorhandler(RunNotFound)
def missing(error):
    return jsonify(error="该记录本中未找到此运行"), 404
