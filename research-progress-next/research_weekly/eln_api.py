"""Read-only API and export helpers for the migrated electronic lab notebook."""
from copy import deepcopy
import csv
from datetime import date
from functools import lru_cache
from io import StringIO
import json
import math
import os
from pathlib import Path
from threading import Lock
from urllib.parse import quote, urlsplit

from flask import Blueprint, Response, abort, current_app, jsonify, request, send_file

from .core import no_symlinks
from .daily_reports import team_sharing_enabled
from .eln_backfill import UnpublishedEdition, managed_revision, reviewed_edition
from .eln_model import assess_comparability


blueprint = Blueprint("eln", __name__, url_prefix="/api/eln")
FILTER_NAMES = ("direction", "project", "owner", "status", "from", "to")
FAILED_STATUSES = {"failed", "failure", "error", "crashed", "aborted", "killed", "失败"}
REVIEW_STATUSES = {
    "review", "needs_review", "review_required", "pending_review", "under_review", "待复核",
}
CSV_FIELDS = (
    "project", "experiment", "project_id", "project_name", "experiment_id", "experiment_name",
    "protocol", "dataset", "version", "split", "metric", "unit", "aggregation", "value",
    "metric_text", "evidence_at", "evidence", "mlflow", "eln", "source_ids",
)


def registry_root(cfg):
    configured = cfg.get("notebooks", {}).get("eln_registry")
    return Path(configured) if configured else Path(cfg["roots"]["state"]) / "eln" / "registry"


def _registry_path(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("ELN 索引包含无效文件路径")
    path = (root / relative).resolve()
    root = root.resolve()
    if path == root or root not in path.parents:
        raise ValueError("ELN 索引文件不能超出 registry")
    return no_symlinks(path)


def _read_json(path):
    return json.loads(no_symlinks(path).read_text(encoding="utf-8"))


def _quoted_name(identifier):
    # This matches eln_backfill for ordinary identifiers; migration-map remains authoritative.
    return quote(str(identifier), safe="-._~") + ".json"


_snapshot_lock = Lock()


@lru_cache(maxsize=2)
def _published_snapshot(root, revision):
    return _read_registry(root)


def load_registry(registry):
    """Read the resolved edition once per server process; callers own the returned objects."""
    root = no_symlinks(Path(registry).resolve())
    revision = managed_revision(root)
    link = Path(registry)
    publication = link.parent if link.name == "registry" and link.parent.name == "eln" else None
    if revision:
        publication = root.parent.parent
    if publication is not None:
        reviewed_edition(publication, revision)
    if not revision:
        return _read_registry(root)
    # lru_cache alone permits duplicate concurrent fills of the same key.
    with _snapshot_lock:
        snapshot = _published_snapshot(root, revision)
    return deepcopy(snapshot)


@blueprint.app_errorhandler(UnpublishedEdition)
def pending_registry(error):
    return jsonify(error=str(error)), 503, {"Cache-Control": "no-store"}


def _read_registry(root):
    index = _read_json(_registry_path(root, "index.json"))
    projects = []
    experiments = []
    sources = []
    for row in index.get("projects", []):
        project = _read_json(_registry_path(root, row["path"]))
        projects.append(project)

    migration = {}
    migration_name = index.get("files", {}).get("migration_map")
    if migration_name:
        migration = _read_json(_registry_path(root, migration_name))
    experiment_paths = dict(migration.get("experiments", {}))
    for row in index.get("experiments", []):
        if isinstance(row, dict) and row.get("id") and row.get("path"):
            experiment_paths[row["id"]] = row["path"]
    for project in projects:
        for experiment_id in project.get("experiment_ids", []):
            relative = experiment_paths.get(experiment_id, "experiments/" + _quoted_name(experiment_id))
            experiments.append(_read_json(_registry_path(root, relative)))
    # Also accept registries whose index lists experiments independently of projects.
    known = {item.get("id") for item in experiments}
    for experiment_id, relative in experiment_paths.items():
        if experiment_id not in known:
            experiments.append(_read_json(_registry_path(root, relative)))

    for row in index.get("sources", []):
        sources.append(_read_json(_registry_path(root, row["path"])))

    companions = {}
    for name in ("gaps", "conflicts", "incomparable", "completeness"):
        relative = index.get("files", {}).get(name)
        companions[name] = _read_json(_registry_path(root, relative)) if relative else {}
    return {
        "root": root, "index": index, "projects": projects, "experiments": experiments,
        "sources": sources, **companions,
    }


def _config():
    cfg = current_app.config["RESEARCH"]
    if not team_sharing_enabled(cfg):
        abort(403, "此工作区尚未启用团队共享")
    return cfg


def _directions(index):
    return {row.get("id"): row for row in index.get("directions", []) if isinstance(row, dict)}


def _evidence_at(experiment):
    return experiment.get("basic", {}).get("times", {}).get("evidence_at")


def _sort_experiments(experiments):
    dated = [item for item in experiments if _evidence_at(item) is not None]
    undated = [item for item in experiments if _evidence_at(item) is None]
    return (sorted(dated, key=lambda item: (_evidence_at(item), item.get("id") or ""), reverse=True) +
            sorted(undated, key=lambda item: item.get("id") or ""))


def _http_url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    return value if parsed.scheme in ("http", "https") and parsed.netloc else None


def resolve_local_source(registry, source):
    """Resolve only the exact original declared by a source, never request-supplied paths."""
    if source.get("availability") != "local_original":
        return None
    value = source.get("local_path")
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlsplit(value)
    if parsed.scheme and not (len(parsed.scheme) == 1 and value[1:3] in (":\\", ":/")):
        return None
    try:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = Path(registry["root"]) / candidate
        root = Path(registry["root"])
        revision = managed_revision(root)
        if revision:
            allowed = reviewed_edition(root.parent.parent, revision)
            if allowed is not None:
                candidate = Path(os.path.normpath(candidate))
                if (candidate.parent not in (allowed/"figures",allowed/"originals")
                        or not source.get("sha256") or candidate.stem != source["sha256"]):
                    return None
                no_symlinks(candidate)
        candidate = no_symlinks(candidate.resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return None
    return candidate if candidate.is_file() and not candidate.is_symlink() else None


def _source_url(source):
    return "/api/eln/evidence/" + quote(str(source["id"]), safe="") if source.get("availability") == "local_original" else None


def _public_experiment(experiment, project, sources):
    item = deepcopy(experiment)
    item["project_name"] = project.get("name")
    item["eln_path"] = "#notebooks?experiment=" + quote(str(item.get("id")), safe="")
    item["project_path"] = "#notebooks?project=" + quote(str(project.get("id")), safe="")
    mlflow = item.get("execution", {}).get("mlflow", {})
    item["mlflow_url"] = _http_url(mlflow.get("run_url"))
    for evidence in item.get("evidence", []):
        source = sources.get(evidence.get("source_id"))
        evidence["evidence_url"] = _source_url(source) if source else None
    return item


def _project_summary(project, experiments, directions):
    item = deepcopy(project)
    ordered = _sort_experiments(experiments)
    legacy = project.get("legacy") if isinstance(project.get("legacy"), dict) else {}
    latest = ordered[0] if ordered else None
    item.update({
        "direction": project.get("direction_id"),
        "direction_detail": directions.get(project.get("direction_id")),
        "conclusion": (legacy.get("conclusion") or legacy.get("claim") or
                       (latest or {}).get("interpretation", {}).get("conclusion")),
        "best": legacy.get("best") if legacy.get("best") is not None else next(
            (row.get("results", {}).get("best") for row in ordered
             if row.get("results", {}).get("best") is not None), None),
        "reliable": legacy.get("reliable") if legacy.get("reliable") is not None else next(
            (row.get("interpretation", {}).get("review") for row in ordered
             if row.get("interpretation", {}).get("review") is not None), None),
        "experiment_ids": [row.get("id") for row in ordered],
        "url": "#notebooks?project=" + quote(str(project.get("id")), safe=""),
    })
    item["gaps"] = deepcopy(project.get("gaps") or [])
    return item


def _date_bound(value, name):
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        abort(400, f"{name} 筛选须使用 YYYY-MM-DD")


def filtered_overview(registry, filters=None, *, compact=False):
    filters = filters or {}
    normalized = {name: filters.get(name) or None for name in FILTER_NAMES}
    normalized["from"] = _date_bound(normalized["from"], "from")
    normalized["to"] = _date_bound(normalized["to"], "to")
    if normalized["from"] and normalized["to"] and normalized["from"] > normalized["to"]:
        abort(400, "from 不能晚于 to")
    normalized["time_field"] = "basic.times.evidence_at"
    normalized["time_semantics"] = "证据时间，不是实验执行时间；缺失证据时间的记录不参与时间区间筛选"

    directions = _directions(registry["index"])
    sources = {row.get("id"): row for row in registry["sources"]}
    projects_by_id = {row.get("id"): row for row in registry["projects"]}
    selected = []
    for experiment in registry["experiments"]:
        project = projects_by_id.get(experiment.get("project_id"), {})
        basic = experiment.get("basic", {})
        if normalized["direction"] and normalized["direction"] not in (
                [project.get("direction_id"), *project.get("secondary_direction_ids", [])]):
            continue
        if normalized["project"] and experiment.get("project_id") != normalized["project"]:
            continue
        owners = [*(project.get("owners") or []), *(project.get("directory_owners") or []),
                  basic.get("owner"), *(basic.get("collaborators") or [])]
        if normalized["owner"] and normalized["owner"] not in owners:
            continue
        if normalized["status"] and basic.get("status") != normalized["status"]:
            continue
        evidence_day = (_evidence_at(experiment) or "")[:10]
        if normalized["from"] and (not evidence_day or evidence_day < normalized["from"]):
            continue
        if normalized["to"] and (not evidence_day or evidence_day > normalized["to"]):
            continue
        selected.append(_public_experiment(experiment, project, sources))

    selected_ids = {row.get("id") for row in selected}
    by_project = {project_id: [] for project_id in projects_by_id}
    for row in selected:
        by_project.setdefault(row.get("project_id"), []).append(row)
    include_unfiltered_empty = not any(normalized[name] for name in FILTER_NAMES)
    projects = []
    for project_id, rows in by_project.items():
        if not rows and not include_unfiltered_empty:
            continue
        projects.append(_project_summary(projects_by_id[project_id], rows, directions))
    projects.sort(key=lambda row: str(row.get("id") or ""))
    selected = _sort_experiments(selected)
    review = [row for row in selected if str(row.get("basic", {}).get("status", "")).lower() in REVIEW_STATUSES]
    failed = [row for row in selected if str(row.get("basic", {}).get("status", "")).lower() in FAILED_STATUSES]

    project_ids = {row.get("id") for row in projects}
    conflicts_doc = registry.get("conflicts") or {}
    conflicts = [row for row in conflicts_doc.get("conflicts", [])
                 if not isinstance(row, dict) or not row.get("project_ids") or project_ids.intersection(row["project_ids"])]
    incomparable = deepcopy(registry.get("incomparable") or {})
    if isinstance(incomparable.get("pairs"), list):
        incomparable["pairs"] = [row for row in incomparable["pairs"]
                                  if set(row.get("experiment_ids", [])) <= selected_ids]
    completeness = deepcopy(registry.get("completeness") or {})
    if isinstance(completeness.get("experiments"), list):
        completeness["experiments"] = [row for row in completeness["experiments"]
                                       if row.get("experiment_id") in selected_ids]
    overview = {
        "counts": {
            "projects": len(projects), "experiments": len(selected), "review": len(review),
            "failed": len(failed), "sources": len(sources),
            "local_originals": sum(row.get("availability") == "local_original" for row in sources.values()),
        },
        "conflicts": conflicts, "incomparable": incomparable, "completeness": completeness,
        "filters": normalized,
    }
    if compact:
        # Detail documents, full exports and the default API retain the original fields.
        project_fields = ("id", "name", "owners", "stage", "status", "question", "description",
                          "assets", "experiment_ids", "gaps", "missing_fields")
        overview.update(
            index={k: registry["index"][k] for k in ("directions", "source_as_of") if k in registry["index"]},
            projects=[{k: row[k] for k in project_fields if k in row} for row in projects],
            experiments=selected, review=[row["id"] for row in review], failed=[row["id"] for row in failed],
        )
        return overview
    gaps = deepcopy(registry.get("gaps") or {})
    if isinstance(gaps.get("projects"), list):
        gaps["projects"] = [row for row in gaps["projects"] if row.get("project_id") in project_ids]
    if isinstance(gaps.get("experiments"), list):
        gaps["experiments"] = [row for row in gaps["experiments"] if row.get("experiment_id") in selected_ids]
    overview.update(index=deepcopy(registry["index"]), projects=projects, experiments=selected,
                    recent=selected, review=review, failed=failed, gaps=gaps)
    return overview


def _request_filters(extra=()):
    unknown = set(request.args) - set(FILTER_NAMES) - set(extra)
    if unknown:
        abort(400, "不支持的 ELN 筛选字段")
    return {name: request.args.get(name) for name in FILTER_NAMES}


def project_detail(registry, project_id):
    project = next((row for row in registry["projects"] if row.get("id") == project_id), None)
    if project is None:
        abort(404, "未找到 ELN 项目")
    directions = _directions(registry["index"])
    sources = {row.get("id"): row for row in registry["sources"]}
    experiments = [_public_experiment(row, project, sources) for row in registry["experiments"]
                   if row.get("project_id") == project_id]
    experiments = _sort_experiments(experiments)
    summary = _project_summary(project, experiments, directions)
    legacy = project.get("legacy") if isinstance(project.get("legacy"), dict) else {}
    figures = []
    for physical in project.get("physical", []):
        for figure in physical.get("figures", []):
            item = deepcopy(figure)
            source_id = item.get("source_id") or item.get("id")
            item["evidence_url"] = _source_url(sources[source_id]) if source_id in sources else None
            figures.append(item)
    tables = [{"experiment_id": row.get("id"), "experiment_name": row.get("basic", {}).get("name"),
               "table": deepcopy(table)} for row in experiments for table in row.get("results", {}).get("tables", [])]
    timeline = [{"kind": "history", **deepcopy(row)} for row in project.get("history_records", [])]
    timeline += [{"kind": "experiment", "experiment_id": row.get("id"),
                  "title": row.get("basic", {}).get("name"),
                  "evidence_at": _evidence_at(row),
                  "date_kind": row.get("basic", {}).get("times", {}).get("date_kind")} for row in experiments]
    summary.update({
        "milestones": deepcopy(legacy.get("milestones") if legacy.get("milestones") is not None
                               else project.get("history_records", [])),
        "latest_result": experiments[0] if experiments else None,
        "reliable_results": [row for row in experiments if row.get("results", {}).get("best")
                             or row.get("interpretation", {}).get("review")],
        "figures": figures, "tables": tables, "timeline": timeline,
        "risks": deepcopy(legacy.get("risks", legacy.get("limits"))),
        "next": deepcopy(legacy.get("next") or legacy.get("next_step") or
                          (experiments[0].get("interpretation", {}).get("next") if experiments else None)),
    })
    return {"project": summary, "experiments": experiments,
            "direction": directions.get(project.get("direction_id"))}


def experiment_detail(registry, experiment_id):
    experiment = next((row for row in registry["experiments"] if row.get("id") == experiment_id), None)
    if experiment is None:
        abort(404, "未找到 ELN 实验")
    project = next((row for row in registry["projects"] if row.get("id") == experiment.get("project_id")), None)
    if project is None:
        abort(404, "未找到实验所属项目")
    sources = {row.get("id"): row for row in registry["sources"]}
    item = _public_experiment(experiment, project, sources)
    item["next_action"] = deepcopy(item.get("interpretation", {}).get("next"))
    related = [_public_experiment(row, project, sources) for row in registry["experiments"]
               if row.get("project_id") == project.get("id") and row.get("id") != experiment_id]
    item["related_experiments"] = _sort_experiments(related)
    return {"experiment": item, "project": _project_summary(project, [experiment], _directions(registry["index"]))}


def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value


def _protocol(experiment):
    comparison = experiment.get("design", {}).get("comparison")
    return comparison.get("protocol") if isinstance(comparison, dict) else comparison


def metrics_csv(overview):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for experiment in overview["experiments"]:
        datasets = experiment.get("datasets", [])
        common = {
            "project": experiment.get("project_id"), "experiment": experiment.get("id"),
            "project_id": experiment.get("project_id"), "project_name": experiment.get("project_name"),
            "experiment_id": experiment.get("id"), "experiment_name": experiment.get("basic", {}).get("name"),
            "protocol": _protocol(experiment),
            "dataset": datasets[0].get("name") if len(datasets) == 1 else [row.get("name") for row in datasets],
            "version": datasets[0].get("version") if len(datasets) == 1 else [row.get("version") for row in datasets],
            "split": datasets[0].get("split") if len(datasets) == 1 else [row.get("split") for row in datasets],
            "evidence_at": _evidence_at(experiment), "evidence": _evidence_at(experiment),
            "mlflow": experiment.get("mlflow_url"), "eln": experiment.get("eln_path"),
            "source_ids": [row.get("source_id") for row in experiment.get("evidence", [])],
        }
        for metric in experiment.get("results", {}).get("metrics", []):
            writer.writerow({key: _csv_value(value) for key, value in {
                **common, "metric": metric.get("name"), "unit": metric.get("unit"),
                "aggregation": metric.get("aggregation"), "value": metric.get("value"),
            }.items()})
        metric_text = experiment.get("results", {}).get("metric_text")
        if metric_text is not None:
            writer.writerow({key: _csv_value(value) for key, value in {
                **common, "metric": "metric_text", "metric_text": metric_text,
            }.items()})
    return stream.getvalue()


@blueprint.get("")
@blueprint.get("/overview")
def overview():
    cfg = _config()
    view = request.args.get("view", "full")
    if view not in ("compact", "full"):
        abort(400, "不支持的 ELN 总览视图")
    overview = filtered_overview(load_registry(registry_root(cfg)), _request_filters(("view",)), compact=view == "compact")
    return jsonify(overview)


@blueprint.get("/projects/<project_id>")
def project(project_id):
    cfg = _config()
    return jsonify(project_detail(load_registry(registry_root(cfg)), project_id))


@blueprint.get("/compare")
def compare():
    cfg = _config()
    left, right = request.args.get("left"), request.args.get("right")
    if not left or not right or left == right:
        abort(400, "请选择两条不同的实验记录")
    registry = load_registry(registry_root(cfg))
    records = {row["id"]: row for row in registry["experiments"] if row["id"] in (left, right)}
    if len(records) != 2:
        abort(404, "实验记录不存在")
    pair = [records[left], records[right]]
    metric = request.args.get("metric") or None
    assessment = assess_comparability(pair, metric)
    reasons = assessment["reasons"]
    if pair[0]["project_id"] != pair[1]["project_id"]:
        reasons.append("project_mismatch")
    dataset_names = [[ds.get("name") for ds in row.get("datasets", [])] for row in pair]
    if any(not name for group in dataset_names for name in group):
        reasons.append("dataset_name_unknown")
    elif dataset_names[0] != dataset_names[1]:
        reasons.append("dataset_name_mismatch")
    delta = None
    if not reasons and assessment["rankable"]:
        measurements = [[item["value"] for item in row["results"]["metrics"]
                         if item.get("name") == assessment["metric"]] for row in pair]
        if any(len(group) != 1 for group in measurements):
            reasons.append("metric_ambiguous")
        else:
            difference = measurements[1][0] - measurements[0][0]
            if math.isfinite(difference):
                delta = difference
            else:
                reasons.append("metric_value_not_numeric")
    return jsonify(left=left, right=right, metric=assessment["metric"], reasons=reasons, delta=delta)


@blueprint.get("/experiments/<experiment_id>")
def experiment(experiment_id):
    cfg = _config()
    return jsonify(experiment_detail(load_registry(registry_root(cfg)), experiment_id))


@blueprint.get("/sources/<source_id>")
def source(source_id):
    cfg = _config()
    registry = load_registry(registry_root(cfg))
    item = next((row for row in registry["sources"] if row.get("id") == source_id), None)
    if item is None:
        abort(404, "未找到 ELN 来源")
    return jsonify(source=item, evidence_url=_source_url(item))


@blueprint.get("/evidence/<source_id>")
def evidence(source_id):
    cfg = _config()
    registry = load_registry(registry_root(cfg))
    item = next((row for row in registry["sources"] if row.get("id") == source_id), None)
    if item is None:
        abort(404, "未找到 ELN 来源")
    path = resolve_local_source(registry, item)
    if path is None:
        abort(404, "该来源没有可发送的本地原件")
    response = send_file(path, as_attachment=True, download_name=path.name,
                         mimetype="application/octet-stream", conditional=True)
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; sandbox"
    return response


@blueprint.get("/export.json")
def export_json():
    cfg = _config()
    return jsonify(filtered_overview(load_registry(registry_root(cfg)), _request_filters()))


@blueprint.get("/export.csv")
def export_csv():
    cfg = _config()
    content = metrics_csv(filtered_overview(load_registry(registry_root(cfg)), _request_filters()))
    return Response(content, mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": "attachment; filename=eln-metrics.csv",
    })
