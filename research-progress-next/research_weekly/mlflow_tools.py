"""Command-line-friendly MLflow helpers using only the standard library and MLflow."""
from contextlib import contextmanager
import copy
import csv
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import math
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit, urlunsplit

from .mlflow_reader import http_url, project_run
from .tracking import experiment_name, notebook_run, research_tags


STATUSES = {"SCHEDULED", "RUNNING", "FINISHED", "FAILED", "KILLED"}


def _tracking_uri(tracking_uri=None):
    value = tracking_uri or os.getenv("MLFLOW_TRACKING_URI")
    if not value:
        raise ValueError("请通过 tracking_uri 或 MLFLOW_TRACKING_URI 指定 MLflow Tracking 地址")
    return value


def _client(tracking_uri=None):
    from mlflow import MlflowClient

    return MlflowClient(tracking_uri=_tracking_uri(tracking_uri))


def _safe_uri(value):
    """Remove userinfo, query and fragment before displaying a tracking URI."""
    try:
        url = urlsplit(value)
        if not url.scheme:
            return value.split("?", 1)[0].split("#", 1)[0]
        host = url.hostname or ""
        if ":" in host:
            host = "[" + host + "]"
        if url.port:
            host += ":" + str(url.port)
        return urlunsplit((url.scheme, host, url.path, "", ""))
    except ValueError:
        return "<invalid tracking URI>"


def connection_info(tracking_uri=None, public_url=None):
    try:
        uri = _tracking_uri(tracking_uri)
    except ValueError:
        uri = None
    try:
        version = metadata.version("mlflow")
    except metadata.PackageNotFoundError:
        version = None
    base = http_url(public_url, base=True) or (http_url(uri, base=True) if uri else None)
    return {"tracking_uri": _safe_uri(uri) if uri else None, "public_url": base, "mlflow_version": version}


def check_connection(tracking_uri=None, public_url=None):
    result = connection_info(tracking_uri, public_url)
    try:
        _client(tracking_uri).search_experiments(max_results=1)
    except Exception as exc:
        result.update(ok=False, error={"type": type(exc).__name__,
                                      "summary": type(exc).__name__ + " while contacting MLflow"})
        return result
    result.update(ok=True, error=None)
    return result


def _public_url(tracking_uri, public_url=None):
    return http_url(public_url, base=True) or http_url(_tracking_uri(tracking_uri), base=True)


def _run_dict(run, public_url=None):
    result = project_run(run.to_dictionary(), public_url)
    result["tags"] = {key: value for key, value in run.data.tags.items() if key.startswith("research.")}
    result["artifact_uri"] = getattr(run.info, "artifact_uri", None)
    return result


@contextmanager
def start_run(project_id, member_id, *, tracking_uri=None, repository=".", name=None,
              config=None, params=None, **fields):
    """Start a schema-conformant run, save full JSON config and record safe failures."""
    import mlflow

    mlflow.set_tracking_uri(_tracking_uri(tracking_uri))
    with notebook_run(project_id, member_id, repository=repository, name=name, **fields) as run:
        if config is not None:
            if not isinstance(config, dict):
                raise TypeError("config 必须是 JSON 对象")
            mlflow.log_dict(config, "config/config.json")
        if params:
            mlflow.log_params({str(key): value for key, value in params.items()})
        yield run


def search_runs(project_id, member_id, *, status=None, filter_string=None, limit=100,
                tracking_uri=None, public_url=None):
    """Search only inside the caller's project/member experiment with bounded pages."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("limit 必须是 1 到 1000 的整数")
    if status is not None:
        status = str(status).upper()
        if status not in STATUSES:
            raise ValueError("未知运行状态")
    if filter_string is not None:
        if not isinstance(filter_string, str) or len(filter_string) > 2000 or any(ord(c) < 32 for c in filter_string):
            raise ValueError("filter_string 过长或含控制字符")
    client = _client(tracking_uri)
    experiment = client.get_experiment_by_name(experiment_name(project_id, member_id))
    if experiment is None or experiment.lifecycle_stage == "deleted":
        return []
    clauses = []
    if status:
        clauses.append("attributes.status = '" + status + "'")
    if filter_string and filter_string.strip():
        # MLflow 3.18's SQL-store parser does not accept a parenthesized standalone clause.
        clauses.append(filter_string.strip())
    rows, token = [], None
    base = _public_url(tracking_uri, public_url)
    while len(rows) < limit:
        page = client.search_runs([experiment.experiment_id], filter_string=" AND ".join(clauses),
                                  max_results=min(100, limit - len(rows)),
                                  order_by=["attributes.start_time DESC"], page_token=token)
        rows.extend(_run_dict(run, base) for run in page)
        token = getattr(page, "token", None)
        if not token or not page:
            break
    return rows[:limit]


def _comparison_direction(value):
    aliases = {"min": "min", "lower": "min", "max": "max", "higher": "max"}
    return aliases.get(str(value).lower()) if value is not None else None


def compare_runs(runs, metric, *, unit=None, aggregation=None, direction=None):
    """Rank against the first run only when all comparison semantics match exactly."""
    comparable, incomparable = [], []
    reference = None
    for row in runs:
        run_id = row.get("id") or row.get("run_id")
        reasons = []
        metadata_for_metric = (row.get("metric_metadata") or {}).get(metric, {})
        actual_unit = unit if unit is not None else metadata_for_metric.get("unit")
        actual_aggregation = aggregation if aggregation is not None else metadata_for_metric.get("aggregation")
        actual_direction = _comparison_direction(direction if direction is not None
                                                 else metadata_for_metric.get("direction"))
        values = {key: row.get(key) for key in ("data_version", "data_split", "evaluation_protocol")}
        for key, value in values.items():
            if not isinstance(value, str) or not value.strip():
                reasons.append("missing_" + key)
        if actual_unit is None:
            reasons.append("missing_unit")
        if not isinstance(actual_aggregation, str) or not actual_aggregation.strip():
            reasons.append("missing_aggregation")
        if actual_direction is None:
            reasons.append("missing_direction")
        value = (row.get("metrics") or {}).get(metric)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            reasons.append("missing_metric")
        signature = (values["data_version"], values["data_split"], values["evaluation_protocol"],
                     metric, actual_unit, actual_aggregation, actual_direction)
        if reference is None:
            reference = signature
        elif signature != reference:
            reasons.append("comparison_semantics_mismatch")
        if reasons:
            incomparable.append({"run_id": run_id, "reasons": reasons})
        else:
            comparable.append({"run_id": run_id, "value": float(value), "unit": actual_unit,
                               "aggregation": actual_aggregation, "direction": actual_direction})
    baseline_id = None
    if comparable:
        baseline_id, baseline = comparable[0]["run_id"], comparable[0]["value"]
        reverse = comparable[0]["direction"] == "max"
        comparable.sort(key=lambda row: row["value"], reverse=reverse)
        for rank, row in enumerate(comparable, 1):
            row["rank"] = rank
            row["delta"] = row["value"] - baseline
    return {"metric": metric, "baseline_run_id": baseline_id,
            "comparable": comparable, "incomparable": incomparable}


def export_runs(runs, json_path, csv_path, *, tracking_uri=None, include_history=True):
    """Export run JSON and a long metric table with one row per logged step."""
    json_path, csv_path = Path(json_path), Path(csv_path)
    if json_path.resolve() == csv_path.resolve():
        raise ValueError("JSON 与 CSV 输出路径必须不同")
    rows = copy.deepcopy(list(runs))
    client = _client(tracking_uri) if include_history else None
    points = []
    for row in rows:
        history = {}
        for metric, latest in (row.get("metrics") or {}).items():
            if client is not None:
                values = [{"step": point.step, "timestamp": point.timestamp, "value": point.value}
                          for point in client.get_metric_history(row["id"], metric)]
            else:
                values = [{"step": None, "timestamp": None, "value": latest}]
            history[metric] = values
            for point in values:
                points.append({"run_id": row["id"], "project_id": row.get("project_id"),
                               "member_id": row.get("member_id"), "metric": metric, **point})
        row["metric_history"] = history
    json_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with json_path.open("w", encoding="utf-8") as stream:
        json.dump(rows, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("run_id", "project_id", "member_id", "metric",
                                                   "step", "timestamp", "value"))
        writer.writeheader()
        writer.writerows(points)
    return {"json_path": str(json_path), "csv_path": str(csv_path),
            "run_count": len(rows), "metric_point_count": len(points)}


def _history_timestamp(record):
    value = next((record[key] for key in ("experiment_date", "date", "start_time", "timestamp")
                  if record.get(key) is not None), None)
    if value is None:
        raise ValueError("历史记录需要 experiment_date、date、start_time 或 timestamp")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        milliseconds = int(value * 1000 if value < 100_000_000_000 else value)
        historical = datetime.fromtimestamp(milliseconds / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
        return milliseconds, historical
    if not isinstance(value, str) or not value.strip():
        raise ValueError("历史日期无效")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("历史日期必须是 ISO 日期或 Unix 时间") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    milliseconds = int(parsed.timestamp() * 1000)
    return milliseconds, parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _metric_rows(record):
    raw = record.get("metrics") or {}
    rows = []
    if isinstance(raw, dict):
        raw = [{"name": name, **(value if isinstance(value, dict) else {"value": value})}
               for name, value in raw.items()]
    if not isinstance(raw, list):
        raise ValueError("metrics 必须是对象或数组")
    shared = record.get("metric_metadata") or {}
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("指标项必须是对象")
        name = item.get("name") or item.get("key") or item.get("metric")
        value = item.get("value")
        if (not isinstance(name, str) or not name or len(name) > 250 or any(ord(c) < 32 for c in name)
                or not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)):
            raise ValueError("指标需要有效名称和有限数值")
        step = item.get("step", 0)
        if type(step) is not int or step < 0:
            raise ValueError("指标 step 必须是非负整数")
        details = {**shared.get(name, {}), **item}
        rows.append({"name": name, "value": float(value), "step": step,
                     "timestamp": item.get("timestamp"), "unit": details.get("unit"),
                     "aggregation": details.get("aggregation"), "direction": details.get("direction")})
    return rows


def _source_rows(source_files):
    rows = []
    for source in source_files:
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        rows.append({"path": str(path), "sha256": digest.hexdigest(), "size": path.stat().st_size})
    if not rows:
        raise ValueError("至少需要一个真实来源文件")
    return rows


def _backfill_key(record, sources):
    payload = {"record": record, "sources": sources}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _write_new_mapping(path, mapping):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if json.loads(path.read_text(encoding="utf-8")) == mapping:
                return
        except (OSError, ValueError):
            pass
        raise FileExistsError("补录 mapping 已存在且内容不同；请指定一个新文件")
    with path.open("x", encoding="utf-8") as stream:
        json.dump(mapping, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def backfill_record(record, source_files, *, mapping_path, tracking_uri=None, public_url=None):
    """Import one real registry record into research/{project}/history exactly once."""
    if not isinstance(record, dict):
        raise TypeError("record 必须是 JSON 对象")
    record = copy.deepcopy(record)
    project_id, member_id = record.get("project_id"), record.get("member_id")
    experiment_name(project_id, member_id)
    history_name = experiment_name(project_id, "history")
    start_time, historical_date = _history_timestamp(record)
    metrics = _metric_rows(record)
    sources = _source_rows(source_files)
    key = _backfill_key(record, sources)
    client = _client(tracking_uri)
    experiment = client.get_experiment_by_name(history_name)
    if experiment is None:
        experiment_id = client.create_experiment(history_name)
    else:
        experiment_id = experiment.experiment_id
    existing = client.search_runs([experiment_id], filter_string='tags."research.backfill.key" = \'' + key + "'",
                                  max_results=2)
    created = not existing
    recorded_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    if existing:
        run = existing[0]
        recorded_at = run.data.tags.get("research.backfill.recorded_at", recorded_at)
    else:
        fields = {name: record.get(name) for name in
                  ("experiment_id", "owner", "research_direction", "hypothesis", "data_version", "code_version",
                   "eln_path", "conclusion", "evaluation_protocol", "data_split") if record.get(name) is not None}
        tags = research_tags(project_id, member_id, backfill=True, **fields)
        tags.update({"research.backfill.key": key, "research.backfill.recorded_at": recorded_at,
                     "research.backfill.historical_date": historical_date,
                     "research.backfill.source_count": str(len(sources))})
        for index, source in enumerate(sources):
            tags["research.backfill.source." + str(index)] = json.dumps(source, ensure_ascii=False,
                                                                         separators=(",", ":"))
        name = record.get("name") or record.get("title") or record.get("experiment_id") or "backfill-" + key[:12]
        run = client.create_run(experiment_id, start_time=start_time, run_name=str(name), tags=tags)
    run_id = run.info.run_id
    try:
        if created:
            params = record.get("params") or {}
            if not isinstance(params, dict):
                raise ValueError("params 必须是对象")
            for name, value in params.items():
                if not isinstance(value, (dict, list)):
                    client.log_param(run_id, str(name), value)
            for metric in metrics:
                timestamp = metric["timestamp"]
                if timestamp is not None:
                    timestamp, _ = _history_timestamp({"timestamp": timestamp})
                client.log_metric(run_id, metric["name"], metric["value"], step=metric["step"],
                                  timestamp=timestamp if timestamp is not None else start_time)
                for detail in ("unit", "aggregation", "direction"):
                    if metric[detail] is not None:
                        client.set_tag(run_id, "research.metric." + metric["name"] + "." + detail,
                                       str(metric[detail]))
            source_mapping = {"schema_version": 1, "backfill_key": key, "historical_date": historical_date,
                              "recorded_at": recorded_at, "record": record, "sources": sources}
            with tempfile.TemporaryDirectory(prefix="research-backfill-") as directory:
                artifact = Path(directory) / "mapping.json"
                artifact.write_text(json.dumps(source_mapping, ensure_ascii=False, indent=2), encoding="utf-8")
                client.log_artifact(run_id, str(artifact), artifact_path="backfill")
        client.set_terminated(run_id, "FINISHED")
    except BaseException as exc:
        client.set_tag(run_id, "research.error.type", type(exc).__name__[:120])
        client.set_tag(run_id, "research.error.summary", type(exc).__name__[:120] + " during backfill")
        client.set_terminated(run_id, "FAILED")
        raise
    run = client.get_run(run_id)
    base = _public_url(tracking_uri, public_url)
    projected = _run_dict(run, base)
    mapping = {"schema_version": 1, "backfill_key": key, "run_id": run_id,
               "mlflow_run_url": projected["mlflow_run_url"], "historical_date": historical_date,
               "recorded_at": recorded_at, "record": record, "sources": sources}
    _write_new_mapping(mapping_path, mapping)
    return {**mapping, "created": created}


def update_eln_link(run_id, eln_path, mlflow_url=None, *, tracking_uri=None, public_url=None):
    if not isinstance(eln_path, str) or not eln_path.strip() or len(eln_path) > 2048 or any(ord(c) < 32 for c in eln_path):
        raise ValueError("eln_path 无效")
    client = _client(tracking_uri)
    client.get_run(run_id)  # Do not create tags on a nonexistent run.
    client.set_tag(run_id, "research.eln_path", eln_path.strip())
    if mlflow_url is not None and not http_url(mlflow_url):
        raise ValueError("mlflow_url 必须是不含凭据和查询参数的 HTTP(S) 地址")
    base = _public_url(tracking_uri, public_url)
    run = client.get_run(run_id)
    if mlflow_url:
        client.set_tag(run_id, "research.mlflow_run_url", mlflow_url)
        run = client.get_run(run_id)
    return _run_dict(run, base)
