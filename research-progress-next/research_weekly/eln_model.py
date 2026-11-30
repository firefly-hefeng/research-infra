"""Stable, dependency-free data model for the electronic lab notebook.

Historical imports keep unknown values as ``None``.  In particular, this module
never extracts numeric measurements from prose and never treats file mtimes as
execution times.
"""

from copy import deepcopy
import json


SCHEMA_VERSION = "1.0"
HISTORICAL_MISSING = "历史缺失"

DATASET_FIELDS = (
    "name", "source", "version", "path", "time_range", "sample_size",
    "inclusion", "exclusion", "split", "preprocessing", "features",
    "scripts", "checksum", "dvc",
)
DESIGN_FIELDS = (
    "baseline", "groups", "params", "model", "seeds", "repeats", "metrics",
    "success", "stop", "comparison", "code", "environment", "workflow",
    "hardware",
)
EXECUTION_FIELDS = ("command", "log", "error", "resource", "run_number", "mlflow")
RESULT_FIELDS = (
    "metrics", "tables", "statistics", "artifacts", "comparisons", "best",
    "metric_text",
)
INTERPRETATION_FIELDS = (
    "conclusion", "supports", "does_not_support", "robustness", "negative",
    "anomalies", "limitations", "risks", "review", "next",
)
BASIC_FIELDS = (
    "project", "experiment", "name", "owner", "collaborators", "times",
    "status", "question", "hypothesis", "purpose",
)


def _copy(value):
    return deepcopy(value) if value not in ("", []) else (None if value == "" else [])


def _first(mapping, *names):
    for name in names:
        if name in mapping and mapping[name] not in (None, ""):
            return deepcopy(mapping[name])
    return None


def _shape(raw, fields, list_fields=()):
    raw = raw if isinstance(raw, dict) else {}
    result = {field: _copy(raw.get(field)) for field in fields}
    for field in list_fields:
        if result[field] is None:
            result[field] = []
        elif not isinstance(result[field], list):
            result[field] = [result[field]]
    return result


def _missing(reason):
    return {"reason": reason}


def _walk_none(value, prefix=""):
    if value is None:
        yield prefix
    elif isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else key
            yield from _walk_none(child, path)


def compute_missing_fields(document, historical=False):
    """Return deterministic field/reason records for every unknown scalar.

    Empty lists are not automatically missing: an empty collaborator or risk
    list can be an explicit statement.  ``None`` always means unknown.
    """
    reason = HISTORICAL_MISSING if historical else "未记录"
    ignored = {"missing_fields", "gaps", "legacy"}
    paths = []
    for key, value in document.items():
        if key not in ignored:
            paths.extend(_walk_none(value, key))
    return [{"field": path, "reason": reason} for path in sorted(paths) if path]


def compute_gaps(document, historical=False):
    """Alias with explicit gap semantics used by completeness reports."""
    return compute_missing_fields(document, historical=historical)


def _merge_missing(document, historical):
    existing = document.get("missing_fields")
    rows = existing if isinstance(existing, list) else []
    rows = [deepcopy(row) for row in rows if isinstance(row, dict) and row.get("field")]
    seen = {(row["field"], row.get("reason")) for row in rows}
    for row in compute_missing_fields(document, historical=historical):
        key = (row["field"], row["reason"])
        if key not in seen:
            rows.append(row)
            seen.add(key)
    document["missing_fields"] = sorted(rows, key=lambda row: (row["field"], row.get("reason", "")))


def normalize_project(raw, historical=False):
    """Normalize a project without converting catalogue records into runs."""
    raw = raw if isinstance(raw, dict) else {}
    project = {
        "schema_version": SCHEMA_VERSION,
        "id": _first(raw, "id", "project_id"),
        "name": raw.get("name") or None,
        "direction_id": raw.get("direction_id") or None,
        "secondary_direction_ids": _shape(raw, ("secondary_direction_ids",), ("secondary_direction_ids",))["secondary_direction_ids"],
        "owners": _shape(raw, ("owners",), ("owners",))["owners"],
        "directory_owners": _shape(raw, ("directory_owners",), ("directory_owners",))["directory_owners"],
        "description": raw.get("description") or None,
        "question": raw.get("question") or None,
        "stage": raw.get("stage") or None,
        "status": raw.get("status") or raw.get("stage_detail") or None,
        "source_ids": _shape(raw, ("source_ids",), ("source_ids",))["source_ids"],
        "history_records": deepcopy(raw.get("history_records") or []),
        "experiment_ids": deepcopy(raw.get("experiment_ids") or []),
        "assets": deepcopy(raw.get("assets") or []),
        "physical": deepcopy(raw.get("physical") or []),
        "gaps": deepcopy(raw.get("gaps") or []),
        "missing_fields": deepcopy(raw.get("missing_fields") or []),
    }
    for record in project["history_records"]:
        if isinstance(record, dict):
            record.setdefault("record_type", "catalogue_history")
            record.setdefault("training_run", False)
    _merge_missing(project, historical)
    return project


def normalize_dataset(raw):
    return _shape(raw, DATASET_FIELDS, list_fields=("scripts",))


def normalize_metric(raw, name=None):
    """Preserve structured values verbatim; prose belongs in ``metric_text``."""
    if isinstance(raw, dict):
        metric = deepcopy(raw)
        metric["name"] = _first(raw, "name", "label", "metric") or name
        metric.setdefault("value", None)
        metric.setdefault("unit", None)
        metric.setdefault("aggregation", None)
        return metric
    return {"name": name, "value": _copy(raw), "unit": None, "aggregation": None}


def _metrics(raw):
    if raw is None or isinstance(raw, str):
        return []
    if isinstance(raw, dict):
        if any(key in raw for key in ("name", "label", "metric", "value")):
            return [normalize_metric(raw)]
        return [normalize_metric(value, name=key) for key, value in sorted(raw.items())]
    if isinstance(raw, list):
        return [normalize_metric(item) for item in raw]
    return [normalize_metric(raw)]


def normalize_experiment(raw, historical=False):
    raw = raw if isinstance(raw, dict) else {}
    basic_raw = raw.get("basic") if isinstance(raw.get("basic"), dict) else {}
    project = _first(basic_raw, "project") or {}
    if not isinstance(project, dict):
        project = {"id": _first(raw, "project_id"), "name": project}
    project.setdefault("id", _first(raw, "project_id"))
    project.setdefault("name", None)
    experiment_ref = _first(basic_raw, "experiment") or {}
    if not isinstance(experiment_ref, dict):
        experiment_ref = {"id": _first(raw, "id", "experiment_id"), "kind": experiment_ref}
    experiment_ref.setdefault("id", _first(raw, "id", "experiment_id"))
    experiment_ref.setdefault("kind", raw.get("kind") or "historical_result" if historical else raw.get("kind"))
    times = _shape(_first(basic_raw, "times") or raw.get("times"),
                   ("started_at", "completed_at", "evidence_at", "date_kind"))
    basic = {
        "project": project,
        "experiment": experiment_ref,
        "name": _first(basic_raw, "name") or raw.get("name") or None,
        "owner": _first(basic_raw, "owner") or raw.get("owner") or None,
        "collaborators": deepcopy(_first(basic_raw, "collaborators") or raw.get("collaborators") or []),
        "times": times,
        "status": _first(basic_raw, "status") or raw.get("status") or None,
        "question": _first(basic_raw, "question") or raw.get("question") or None,
        "hypothesis": _first(basic_raw, "hypothesis") or raw.get("hypothesis") or None,
        "purpose": _first(basic_raw, "purpose") or raw.get("purpose") or None,
    }
    datasets = raw.get("datasets")
    if isinstance(datasets, dict):
        datasets = [datasets]
    datasets = [normalize_dataset(item) for item in (datasets or [])]
    design = _shape(raw.get("design"), DESIGN_FIELDS,
                    list_fields=("groups", "seeds", "metrics"))
    execution = _shape(raw.get("execution"), EXECUTION_FIELDS)
    if execution["mlflow"] is None:
        execution["mlflow"] = {"run_id": None, "run_url": None, "tracking_uri": None}
    elif isinstance(execution["mlflow"], dict):
        execution["mlflow"] = _shape(execution["mlflow"], ("run_id", "run_url", "tracking_uri"))
    results_raw = raw.get("results") if isinstance(raw.get("results"), dict) else {}
    results = _shape(results_raw, RESULT_FIELDS,
                     list_fields=("metrics", "tables", "statistics", "artifacts", "comparisons"))
    if isinstance(results_raw.get("metrics"), str) and results["metric_text"] is None:
        results["metric_text"] = results_raw["metrics"]
    results["metrics"] = _metrics(results_raw.get("metrics"))
    interpretation = _shape(raw.get("interpretation"), INTERPRETATION_FIELDS,
                            list_fields=("supports", "does_not_support", "robustness",
                                         "negative", "anomalies", "limitations", "risks"))
    experiment = {
        "schema_version": SCHEMA_VERSION,
        "id": _first(raw, "id", "experiment_id"),
        "project_id": _first(raw, "project_id") or project.get("id"),
        "basic": basic,
        "datasets": datasets,
        "design": design,
        "execution": execution,
        "results": results,
        "interpretation": interpretation,
        "evidence": deepcopy(raw.get("evidence") or []),
        "gaps": deepcopy(raw.get("gaps") or []),
        "missing_fields": deepcopy(raw.get("missing_fields") or []),
    }
    if "legacy" in raw:
        experiment["legacy"] = deepcopy(raw["legacy"])
    if "provenance" in raw:
        experiment["provenance"] = deepcopy(raw["provenance"])
    _merge_missing(experiment, historical)
    experiment["gaps"] = deepcopy(experiment["missing_fields"])
    return experiment


def normalize_source(raw, historical=False):
    raw = raw if isinstance(raw, dict) else {}
    local_path = _first(raw, "local_path")
    path = _first(raw, "path", "url")
    source = {
        "schema_version": SCHEMA_VERSION,
        "id": _first(raw, "id", "source_id"),
        "kind": raw.get("kind") or raw.get("type") or None,
        "title": _first(raw, "title", "name"),
        "path": path,
        "host": raw.get("host") or None,
        "date": raw.get("date") or None,
        "date_kind": _first(raw, "date_kind", "date_type"),
        "sha256": _first(raw, "sha256", "verified_sha256", "observed_sha256"),
        "status": raw.get("status") or None,
        "project_ids": deepcopy(raw.get("project_ids") or []),
        "local_path": local_path,
        "availability": raw.get("availability") or ("local_original" if local_path else "remote_only_unavailable"),
        "remote_status": raw.get("remote_status") or ("remote_path_not_accessed" if path else "no_remote_path"),
        "missing_fields": deepcopy(raw.get("missing_fields") or []),
    }
    if "legacy" in raw:
        source["legacy"] = deepcopy(raw["legacy"])
    _merge_missing(source, historical)
    return source


def validate_project(document):
    errors = []
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version")
    for field in ("id", "name"):
        if not document.get(field):
            errors.append(field)
    if not isinstance(document.get("history_records", []), list):
        errors.append("history_records")
    return errors


def validate_experiment(document):
    errors = []
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version")
    if not document.get("id"):
        errors.append("id")
    if not document.get("project_id"):
        errors.append("project_id")
    basic = document.get("basic")
    if not isinstance(basic, dict):
        errors.append("basic")
    elif not basic.get("name"):
        errors.append("basic.name")
    for field in ("datasets", "design", "execution", "results", "interpretation", "evidence"):
        if field not in document:
            errors.append(field)
    return errors


def validate_source(document):
    errors = []
    if document.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version")
    if not document.get("id"):
        errors.append("id")
    sha = document.get("sha256")
    if sha is not None and (not isinstance(sha, str) or len(sha) != 64 or
                            any(char not in "0123456789abcdefABCDEF" for char in sha)):
        errors.append("sha256")
    return errors


def _same(left, right):
    return json.dumps(left, ensure_ascii=False, sort_keys=True, separators=(",", ":")) == json.dumps(
        right, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _protocol(experiment):
    comparison = experiment.get("design", {}).get("comparison")
    if isinstance(comparison, dict):
        return comparison.get("protocol")
    return comparison


def _metric_map(experiment):
    result = {}
    for metric in experiment.get("results", {}).get("metrics", []):
        if isinstance(metric, dict) and metric.get("name"):
            result[str(metric["name"])] = metric
    return result


def assess_comparability(experiments, metric_name=None):
    """Assess a pair or group; unknown metadata never permits ranking."""
    experiments = list(experiments)
    answer = {"comparable": False, "rankable": False, "metric": metric_name,
              "reasons": [], "checked_fields": [
                  "dataset.version", "dataset.split", "protocol", "metric", "unit", "aggregation"
              ]}
    if len(experiments) < 2:
        answer["reasons"].append("fewer_than_two_experiments")
        return answer
    dataset_sets = [item.get("datasets", []) for item in experiments]
    if any(not datasets for datasets in dataset_sets):
        answer["reasons"].append("dataset_unknown")
    else:
        versions = [[dataset.get("version") for dataset in datasets] for datasets in dataset_sets]
        if any(any(value is None for value in group) or not group for group in versions):
            answer["reasons"].append("dataset_version_unknown")
        elif any(not _same(versions[0], group) for group in versions[1:]):
            answer["reasons"].append("dataset_version_mismatch")
        splits = [[dataset.get("split") for dataset in datasets] for datasets in dataset_sets]
        if any(any(value is None for value in group) or not group for group in splits):
            answer["reasons"].append("dataset_split_unknown")
        elif any(not _same(splits[0], group) for group in splits[1:]):
            answer["reasons"].append("dataset_split_mismatch")
    protocols = [_protocol(item) for item in experiments]
    if any(value in (None, "") for value in protocols):
        answer["reasons"].append("protocol_unknown")
    elif any(not _same(protocols[0], value) for value in protocols[1:]):
        answer["reasons"].append("protocol_mismatch")
    maps = [_metric_map(item) for item in experiments]
    if metric_name:
        common = [metric_name] if all(metric_name in mapping for mapping in maps) else []
        if not common:
            answer["reasons"].append("metric_unknown")
    else:
        common = sorted(set.intersection(*(set(mapping) for mapping in maps))) if all(maps) else []
        if not common:
            answer["reasons"].append("no_common_metric")
    selected = common[0] if common else None
    answer["metric"] = selected
    numeric = True
    if selected:
        metrics = [mapping[selected] for mapping in maps]
        for field in ("unit", "aggregation"):
            values = [metric.get(field) for metric in metrics]
            if any(value in (None, "") for value in values):
                answer["reasons"].append(f"metric_{field}_unknown")
            elif any(not _same(values[0], value) for value in values[1:]):
                answer["reasons"].append(f"metric_{field}_mismatch")
        numeric = all(type(metric.get("value")) in (int, float) for metric in metrics)
        if not numeric:
            answer["reasons"].append("metric_value_not_numeric")
    answer["comparable"] = not any(reason.endswith("_mismatch") for reason in answer["reasons"]) and bool(selected)
    answer["rankable"] = not answer["reasons"] and numeric and bool(selected)
    return answer


def can_rank(experiments, metric_name=None):
    return assess_comparability(experiments, metric_name=metric_name)["rankable"]
