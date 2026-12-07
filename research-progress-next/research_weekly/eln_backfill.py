"""Read-only migration of a frozen research edition into ELN JSON records."""

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import itertools
import json
import os
import re
import shutil
from pathlib import Path, PurePosixPath
import tempfile
from urllib.parse import quote

from .core import locked, no_symlinks, read_text
from .eln_model import (
    SCHEMA_VERSION,
    assess_comparability,
    normalize_experiment,
    normalize_project,
    normalize_source,
    validate_experiment,
)


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _write_json(path, value):
    _atomic_bytes(path, _json_bytes(value))


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _valid_date(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _safe_name(identifier, used):
    name = quote(str(identifier), safe="-._~")
    if not name or len(name.encode("utf-8")) > 140:
        name = hashlib.sha256(str(identifier).encode("utf-8")).hexdigest()
    candidate = name
    number = 2
    while candidate.lower() in used:
        candidate = f"{name}-{number}"
        number += 1
    used.add(candidate.lower())
    return candidate


def _asset_index(edition, output, *, edition_only=False):
    """Locate review originals/figures without ever writing near the edition."""
    roots = []
    for parent in ((edition,) if edition_only else (edition, edition.parent.parent, edition.parent.parent.parent)):
        for kind in ("originals", "figures"):
            directory = parent / kind
            if directory.is_dir() and not directory.is_symlink() and directory not in roots:
                roots.append(directory)
    result = {}
    for directory in roots:
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if not path.is_file() or path.is_symlink():
                continue
            expected = path.stem.lower()
            if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
                continue
            # The filename is only a lookup hint; the bytes must actually match.
            if _sha256(path) != expected or expected in result:
                continue
            relative = os.path.relpath(str(path), str(output))
            result[expected] = PurePosixPath(relative.replace(os.sep, "/")).as_posix()
    return result


def _source_key(raw):
    return raw.get("id") or raw.get("source_id")


def _source_associations(projects, records, assets):
    associations = defaultdict(set)
    for project in projects:
        pid = project["id"]
        for source_id in project.get("source_ids", []):
            associations[source_id].add(pid)
        for result in project.get("results", []):
            for source_id in result.get("source_ids", []):
                associations[source_id].add(pid)
        for physical in project.get("physical", []):
            for item in physical.get("sources", []) + physical.get("figures", []):
                source_id = _source_key(item)
                if source_id:
                    associations[source_id].add(pid)
    for record in records:
        for source_id in record.get("source_ids", []) + record.get("result_source_ids", []):
            if record.get("project_id"):
                associations[source_id].add(record["project_id"])
    for asset in assets:
        for source_id in asset.get("source_ids", []):
            associations[source_id].update(asset.get("project_ids", []))
    return associations


def _collect_sources(summary, associations, originals):
    """Keep every summary source and add physical/figure sources not listed there."""
    collected = {}
    related = defaultdict(list)

    def add(raw, project_ids=()):
        source_id = _source_key(raw)
        if not source_id:
            return
        item = dict(raw)
        item["id"] = source_id
        item["project_ids"] = sorted(set(item.get("project_ids", [])) | set(project_ids))
        if source_id in collected:
            previous = collected[source_id]
            previous["project_ids"] = sorted(set(previous.get("project_ids", [])) | set(item["project_ids"]))
            if item != previous:
                related[source_id].append(item)
            return
        sha = item.get("sha256") or item.get("verified_sha256") or item.get("observed_sha256")
        if sha and str(sha).lower() in originals:
            item["local_path"] = originals[str(sha).lower()]
            item["availability"] = "local_original"
            item["remote_status"] = "remote_path_not_accessed"
        else:
            item["local_path"] = None
            item["availability"] = "remote_only_unavailable"
            item["remote_status"] = "remote_path_not_accessed" if item.get("path") or item.get("url") else "no_remote_path"
        collected[source_id] = item

    for raw in summary.get("sources", []):
        add(raw, associations.get(_source_key(raw), ()))
    for project in summary.get("projects", []):
        for physical in project.get("physical", []):
            for raw in physical.get("sources", []) + physical.get("figures", []):
                add(raw, (project["id"],))
    for asset in summary.get("assets", []):
        for source_id in asset.get("source_ids", []):
            if source_id not in collected:
                raw = dict(asset)
                raw.update({"id": source_id, "kind": "asset", "title": asset.get("name")})
                add(raw, asset.get("project_ids", []))
    sources = []
    for source_id in sorted(collected):
        raw = collected[source_id]
        if related[source_id]:
            raw["related_records"] = related[source_id]
        source = normalize_source(raw, historical=True)
        source["legacy"] = raw
        sources.append(source)
    return sources


def _evidence(source_ids, source_by_id):
    rows = []
    for source_id in source_ids:
        source = source_by_id.get(source_id)
        if source is None:
            rows.append({
                "source_id": source_id, "role": "result_evidence", "path": None,
                "date": None, "date_kind": None, "sha256": None, "local_path": None,
                "availability": "referenced_source_missing", "remote_status": "unknown",
            })
            continue
        rows.append({
            "source_id": source_id, "role": "result_evidence", "path": source.get("path"),
            "date": source.get("date"), "date_kind": source.get("date_kind"),
            "sha256": source.get("sha256"), "local_path": source.get("local_path"),
            "availability": source.get("availability"), "remote_status": source.get("remote_status"),
        })
    return rows


def _result_time(result, source_by_id):
    date = result.get("date")
    if _valid_date(date):
        return date, "历史结果证据日期（非执行时间）"
    for source_id in result.get("source_ids", []):
        source = source_by_id.get(source_id)
        if source and _valid_date(source.get("date")):
            return source["date"], source.get("date_kind") or "历史来源证据日期（非执行时间）"
    return None, "历史缺失（无可确认的证据日期）"


def _experiment(project, result, index, source_by_id, revision):
    experiment_id = f"hist-{project['id']}-{index:03d}"
    evidence_at, date_kind = _result_time(result, source_by_id)
    owners = project.get("owners") or project.get("directory_owners") or []
    raw_metric = result.get("metric")
    results = {
        "metrics": [] if isinstance(raw_metric, str) or raw_metric is None else raw_metric,
        "metric_text": raw_metric if isinstance(raw_metric, str) else None,
        "tables": result.get("tables") or [],
        "statistics": result.get("statistics") or [],
        "artifacts": result.get("artifacts") or [],
        "comparisons": ([{"delta": result.get("delta"), "baseline": result.get("baseline")}]
                        if result.get("delta") is not None else []),
        "best": result.get("best"),
    }
    raw = {
        "id": experiment_id,
        "project_id": project["id"],
        "kind": "historical_result",
        "basic": {
            "project": {"id": project["id"], "name": project.get("name")},
            "experiment": {"id": experiment_id, "kind": "historical_result"},
            "name": result.get("title"),
            "owner": owners[0] if owners else None,
            "collaborators": owners[1:],
            "times": {"started_at": None, "completed_at": None,
                      "evidence_at": evidence_at, "date_kind": date_kind},
            "status": "historical_result",
            "question": project.get("question"),
            "hypothesis": None,
            "purpose": project.get("description"),
        },
        "datasets": ([{
            "name": result.get("dataset"), "source": None, "version": None, "path": None,
            "time_range": None, "sample_size": None, "inclusion": None, "exclusion": None,
            "split": result.get("split"), "preprocessing": None, "features": None,
            "scripts": [], "checksum": None, "dvc": None,
        }] if result.get("dataset") is not None or result.get("split") is not None else []),
        "design": {
            "baseline": result.get("baseline"), "groups": [], "params": None,
            "model": result.get("model"), "seeds": [], "repeats": None, "metrics": [],
            "success": None, "stop": None,
            "comparison": {"protocol": result.get("protocol"), "delta": result.get("delta")},
            "code": None, "environment": None, "workflow": None, "hardware": None,
        },
        "execution": {
            "command": None, "log": None, "error": None, "resource": None,
            "run_number": None, "mlflow": {"run_id": None, "run_url": None, "tracking_uri": None},
        },
        "results": results,
        "interpretation": {
            "conclusion": result.get("claim"), "supports": [], "does_not_support": [],
            "robustness": [], "negative": [], "anomalies": [],
            "limitations": project.get("limits") or [], "risks": [], "review": project.get("reliable"),
            "next": None,
        },
        "evidence": _evidence(result.get("source_ids", []), source_by_id),
        "legacy": result,
        "provenance": {
            "edition_revision": revision, "project_id": project["id"],
            "result_index": index, "record_type": "representative_result",
        },
    }
    experiment = normalize_experiment(raw, historical=True)
    errors = validate_experiment(experiment)
    if errors:
        raise ValueError(f"Invalid historical experiment {experiment_id}: {', '.join(errors)}")
    return experiment


def _load_mlflow_mapping(path):
    if not path:
        return {}
    raw = _read_json(path)
    if isinstance(raw, dict) and isinstance(raw.get("experiments"), (dict, list)):
        raw = raw["experiments"]
    rows = []
    if isinstance(raw, dict):
        for experiment_id, value in raw.items():
            rows.append((experiment_id, value))
    elif isinstance(raw, list):
        for value in raw:
            if isinstance(value, dict):
                rows.append((value.get("experiment_id") or value.get("id"), value))
    else:
        raise ValueError("MLflow mapping must be an object or a list")
    result = {}
    for experiment_id, value in rows:
        if not experiment_id:
            raise ValueError("MLflow mapping entry has no experiment_id")
        if isinstance(value, str):
            value = {"run_id": value}
        if not isinstance(value, dict):
            raise ValueError(f"Invalid MLflow mapping for {experiment_id}")
        nested = value.get("mlflow") if isinstance(value.get("mlflow"), dict) else value
        result[experiment_id] = {key: nested.get(key) for key in ("run_id", "run_url", "tracking_uri")
                                 if nested.get(key) is not None}
    return result


def apply_mlflow_mapping(experiments, mapping):
    """Apply run metadata supplied later; no MLflow package or service is used."""
    if not isinstance(mapping, dict):
        mapping = _load_mlflow_mapping(mapping)
    for experiment in experiments:
        update = mapping.get(experiment["id"])
        if not update:
            continue
        experiment["execution"]["mlflow"].update(update)
        supplied = {"execution.mlflow." + key for key, value in update.items() if value is not None}
        experiment["missing_fields"] = [row for row in experiment["missing_fields"]
                                        if row.get("field") not in supplied]
        experiment["gaps"] = [row for row in experiment["gaps"]
                              if row.get("field") not in supplied]
    return experiments


def _leaf_completeness(experiment):
    ignored = {"missing_fields", "gaps", "legacy", "provenance"}
    recorded = 0

    def walk(value):
        nonlocal recorded
        if isinstance(value, dict):
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif value is not None:
            recorded += 1

    for key, value in experiment.items():
        if key not in ignored:
            walk(value)
    missing = len(experiment.get("missing_fields", []))
    total = recorded + missing
    return {"recorded_fields": recorded, "missing_fields": missing, "total_fields": total,
            "completeness": (recorded / total if total else 0.0)}


def carry_run_links(previous, summary):
    """Legacy ELN ids use row position. Reconcile explicit mappings by stable source result instead."""
    mapping = {}
    positions = defaultdict(list)
    for project in summary["projects"]:
        for number, row in enumerate(project["results"], 1):
            key = row.get("id") or json.dumps(row, sort_keys=True)
            positions[project["id"], key].append(f"hist-{project['id']}-{number:03d}")
    for path in sorted((previous / "experiments").glob("*.json")):
        old = json.loads(path.read_text(encoding="utf-8"))
        run = {k: v for k, v in old["execution"]["mlflow"].items() if v}
        if run:
            legacy = old["legacy"]
            key = legacy.get("id") or json.dumps(legacy, sort_keys=True)
            matches = positions[old["project_id"], key]
            if len(matches) != 1 or matches[0] in mapping:
                raise ValueError(f"需先核对历史运行映射 {old['id']}，仍使用上一版实验索引")
            mapping[matches[0]] = run
    return mapping


def managed_revision(directory):
    if directory.parent.name != "editions" or directory.parent.parent.name != "eln":
        return None
    marker = directory / ".managed"
    if not marker.is_file() or marker.is_symlink():
        return None
    revision = read_text(marker, 80).strip()
    if re.fullmatch("[0-9a-f]{64}", revision) and directory.name.startswith(revision[:12] + "-"):
        return revision
    return None


class UnpublishedEdition(ValueError):
    pass


def revoked_editions(root):
    policy = root / "revoked-editions.json"
    if not os.path.lexists(policy):
        return None
    value = json.loads(read_text(no_symlinks(policy), 100000))
    revisions = value.get("revisions")
    if (value.get("schema_version") != 1 or not isinstance(revisions, list)
            or not all(isinstance(r,str) and re.fullmatch("[0-9a-f]{64}",r) for r in revisions)):
        raise UnpublishedEdition("实验本来源审核清单无效")
    return set(revisions)


def reviewed_edition(root, revision):
    """A protected live registry follows only the current, non-revoked results edition."""
    revoked = revoked_editions(root)
    if revoked is None:
        return None
    output = root.parent / "research-results"
    current = read_text(no_symlinks(output / "current"), 80).strip()
    if (not revision or revision in revoked or current != revision or not re.fullmatch("[0-9a-f]{64}",current)
            or not no_symlinks(output / current / "summary.json").is_file()):
        raise UnpublishedEdition("实验本正在同步经权限核验的成果版本")
    return output / current


def publish_edition(edition, root, revision, mapping, *, current_file=None):
    """Build beside the current registry and replace the pointer only after all files exist."""
    editions = root / "editions"
    editions.mkdir(parents=True, exist_ok=True)
    destination = Path(tempfile.mkdtemp(prefix=revision[:12] + "-", dir=editions))
    published = False
    try:
        allowed = reviewed_edition(root, revision)
        if allowed is not None and no_symlinks(Path(edition)).resolve() != allowed.resolve():
            raise UnpublishedEdition("实验本来源与已发布目录不符")
        index = _build_registry(edition, destination, mapping, edition_only=allowed is not None)
        (destination / ".managed").write_text(revision + "\n", encoding="utf-8")
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            pointer = Path(tmp) / "registry"
            pointer.symlink_to(destination.relative_to(root), target_is_directory=True)
            if current_file and read_text(current_file, 80).strip() != revision:
                raise ValueError("生成期间成果版本已切换，需重新同步")
            reviewed_edition(root, revision)
            os.replace(pointer, root / "registry")
            published = True
        return index
    finally:
        if not published:
            shutil.rmtree(destination)


def backfill(edition, output, update_mlflow=None):
    output = Path(output)
    directory = output.resolve()
    if output.name == "registry" and output.parent.name == "eln":
        allowed = reviewed_edition(output.parent, managed_revision(directory))
        if allowed is not None and no_symlinks(Path(edition)).resolve() != allowed.resolve():
            raise UnpublishedEdition("手工更新的来源与当前已发布成果不符")
    if not managed_revision(directory):
        return _build_registry(edition, directory, update_mlflow)

    # Keep already published files immutable, including when the CLI receives the active symlink.
    root = directory.parent.parent
    active = root / "registry"
    with locked({"roots": {"state": root.parent}}, "eln-publication"):
        current = active.resolve()
        if not active.is_symlink() or output.resolve() != current:
            raise ValueError("请通过当前 registry 更新已发布版本")
        revision = managed_revision(current)
        summary = _read_json(Path(edition) / "summary.json")
        if not revision or summary.get("revision") != revision:
            raise ValueError("更新运行映射时必须使用当前冻结成果版本")
        mapping = carry_run_links(current, summary)
        updates = update_mlflow if isinstance(update_mlflow, dict) else _load_mlflow_mapping(update_mlflow)
        for experiment_id, fields in updates.items():
            mapping.setdefault(experiment_id, {}).update(fields)
        return publish_edition(edition, root, revision, mapping)


def _build_registry(edition, output, update_mlflow=None, *, edition_only=False):
    edition = Path(edition).resolve()
    output = Path(output).resolve()
    if not (edition / "summary.json").is_file():
        raise ValueError(f"Not a frozen edition: {edition}")
    if output == edition or edition in output.parents:
        raise ValueError("Output must not be inside the read-only edition")
    summary = _read_json(edition / "summary.json")
    projects_raw = summary.get("projects", [])
    revision = summary.get("revision") or edition.name
    originals = _asset_index(edition, output, edition_only=edition_only)
    associations = _source_associations(projects_raw, summary.get("records", []), summary.get("assets", []))
    sources = _collect_sources(summary, associations, originals)
    source_by_id = {source["id"]: source for source in sources}
    records_by_project = defaultdict(list)
    unassigned_records = []
    project_ids = {project["id"] for project in projects_raw}
    for record in summary.get("records", []):
        item = dict(record)
        item.update({"record_type": "catalogue_history", "training_run": False})
        if item.get("project_id") in project_ids:
            records_by_project[item["project_id"]].append(item)
        else:
            unassigned_records.append(item)

    experiments = []
    experiments_by_project = defaultdict(list)
    for project in projects_raw:
        for index, result in enumerate(project.get("results", []), 1):
            item = _experiment(project, result, index, source_by_id, revision)
            experiments.append(item)
            experiments_by_project[project["id"]].append(item)
    mapping = update_mlflow if isinstance(update_mlflow, dict) else _load_mlflow_mapping(update_mlflow)
    unknown_mappings = sorted(set(mapping) - {item["id"] for item in experiments})
    if unknown_mappings:
        raise ValueError("MLflow mapping references unknown experiments: " + ", ".join(unknown_mappings))
    apply_mlflow_mapping(experiments, mapping)

    used_names = set()
    source_paths = {source["id"]: "sources/" + _safe_name(source["id"], used_names) + ".json"
                    for source in sources}
    project_paths = {}
    experiment_paths = {}
    project_records = []
    for raw in projects_raw:
        physical_path = edition / "projects" / (str(raw["id"]) + ".json")
        physical = raw.get("physical", [])
        if physical_path.is_file():
            physical_document = _read_json(physical_path)
            physical = physical_document.get("physical", physical)
        pid = raw["id"]
        assets = [dict(asset, asset_id=f"asset-{summary['assets'].index(asset) + 1:03d}")
                  for asset in summary.get("assets", []) if pid in asset.get("project_ids", [])]
        project = normalize_project({
            "id": pid, "name": raw.get("name"), "direction_id": raw.get("direction_id"),
            "secondary_direction_ids": raw.get("secondary_direction_ids"),
            "owners": raw.get("owners"), "directory_owners": raw.get("directory_owners"),
            "description": raw.get("description"), "question": raw.get("question"),
            "stage": raw.get("stage"), "stage_detail": raw.get("stage_detail"),
            "source_ids": raw.get("source_ids"), "gaps": raw.get("gaps"),
        }, historical=True)
        project["history_records"] = records_by_project[pid]
        project["experiment_ids"] = [item["id"] for item in experiments_by_project[pid]]
        project["assets"] = assets
        project["physical"] = physical
        project["legacy"] = {key: value for key, value in raw.items() if key != "physical"}
        project["provenance"] = {"edition_revision": revision, "project_file": f"projects/{pid}.json"}
        project_paths[pid] = "projects/" + _safe_name(pid, used_names) + ".json"
        for item in experiments_by_project[pid]:
            experiment_paths[item["id"]] = "experiments/" + _safe_name(item["id"], used_names) + ".json"
        project_records.append(project)

    output.mkdir(parents=True, exist_ok=True)
    for project in project_records:
        _write_json(output / project_paths[project["id"]], project)
    for experiment in experiments:
        _write_json(output / experiment_paths[experiment["id"]], experiment)
    for source in sources:
        _write_json(output / source_paths[source["id"]], source)

    project_index = [{"id": project["id"], "name": project["name"], "path": project_paths[project["id"]],
                      "experiment_ids": project["experiment_ids"],
                      "history_record_ids": [row.get("id") for row in project["history_records"]]}
                     for project in project_records]
    index = {
        "schema_version": SCHEMA_VERSION, "edition_revision": revision,
        "source_as_of": summary.get("as_of"), "title": summary.get("title"),
        "counts": {"directions": len(summary.get("directions", [])), "projects": len(project_records),
                   "history_records": len(summary.get("records", [])), "experiments": len(experiments),
                   "sources": len(sources), "edition_sources": len(summary.get("sources", [])),
                   "assets": len(summary.get("assets", [])), "conflicts": len(summary.get("conflicts", [])),
                   "figures": sum(len(physical.get("figures", [])) for project in project_records
                                  for physical in project.get("physical", []))},
        "directions": summary.get("directions", []), "projects": project_index,
        "sources": [{"id": source["id"], "path": source_paths[source["id"]],
                     "availability": source["availability"], "project_ids": source["project_ids"]}
                    for source in sources],
        "unassigned_history_records": unassigned_records,
        "files": {"migration_map": "migration-map.json", "gaps": "gaps.json",
                  "conflicts": "conflicts.json", "incomparable": "incomparable.json",
                  "completeness": "completeness.json"},
        "notes": ["history_records 是目录/路线记录，不是训练 run。",
                  "文件修改时间仅保留为证据时间，不作为执行时间。",
                  "文本指标保留原文，未转换为数值，历史结果默认不可排名。"],
    }
    _write_json(output / "index.json", index)

    migration_map = {
        "schema_version": SCHEMA_VERSION, "edition_revision": revision,
        "projects": project_paths, "experiments": experiment_paths, "sources": source_paths,
        "history_records": {record["id"]: project_paths[record["project_id"]]
                            for record in summary.get("records", []) if record.get("id") and record.get("project_id") in project_paths},
        "assets": [{"asset_id": asset["asset_id"], "project_id": project["id"],
                    "project_path": project_paths[project["id"]], "source_ids": asset.get("source_ids", [])}
                   for project in project_records for asset in project["assets"]],
        "figures": [{"project_id": project["id"], "source_id": figure.get("source_id"),
                     "sha256": figure.get("sha256"),
                     "local_path": originals.get(str(figure.get("sha256", "")).lower())}
                    for project in project_records for physical in project.get("physical", [])
                    for figure in physical.get("figures", [])],
    }
    _write_json(output / "migration-map.json", migration_map)
    gaps = {
        "schema_version": SCHEMA_VERSION,
        "projects": [{"project_id": project["id"], "editorial_gaps": project["gaps"],
                      "missing_fields": project["missing_fields"]} for project in project_records],
        "experiments": [{"experiment_id": item["id"], "project_id": item["project_id"],
                         "missing_fields": item["missing_fields"]} for item in experiments],
        "sources": [{"source_id": source["id"], "availability": source["availability"],
                     "remote_status": source["remote_status"], "missing_fields": source["missing_fields"]}
                    for source in sources if source["availability"] != "local_original" or source["missing_fields"]],
        "totals": {"project_gaps": sum(len(project["gaps"]) for project in project_records),
                   "experiment_missing_fields": sum(len(item["missing_fields"]) for item in experiments),
                   "remote_only_sources": sum(source["availability"] != "local_original" for source in sources)},
    }
    _write_json(output / "gaps.json", gaps)
    _write_json(output / "conflicts.json", {
        "schema_version": SCHEMA_VERSION, "edition_revision": revision,
        "count": len(summary.get("conflicts", [])), "conflicts": summary.get("conflicts", []),
    })
    pairs = []
    for project in project_records:
        items = experiments_by_project[project["id"]]
        for left, right in itertools.combinations(items, 2):
            assessment = assess_comparability([left, right])
            if not assessment["rankable"]:
                pairs.append({"project_id": project["id"], "experiment_ids": [left["id"], right["id"]],
                              **assessment})
    _write_json(output / "incomparable.json", {
        "schema_version": SCHEMA_VERSION, "ranking_allowed": False,
        "note": "历史结果缺少完整对齐元数据；未知或不一致时不得排名。", "pairs": pairs,
    })
    _write_json(output / "completeness.json", {
        "schema_version": SCHEMA_VERSION,
        "experiments": [{"experiment_id": item["id"], "project_id": item["project_id"],
                         **_leaf_completeness(item)} for item in experiments],
        "sources": {"total": len(sources),
                    "local_originals": sum(source["availability"] == "local_original" for source in sources),
                    "remote_only_unavailable": sum(source["availability"] != "local_original" for source in sources)},
        "projects": {"total": len(project_records),
                     "with_history_records": sum(bool(project["history_records"]) for project in project_records),
                     "with_experiments": sum(bool(project["experiment_ids"]) for project in project_records)},
    })
    return index


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import a frozen research edition into the ELN schema")
    parser.add_argument("--edition", required=True, help="Frozen edition directory (read-only)")
    parser.add_argument("--output", required=True, help="Destination directory")
    parser.add_argument("--update-mlflow", help="Optional JSON experiment-to-run mapping")
    args = parser.parse_args(argv)
    index = backfill(args.edition, args.output, args.update_mlflow)
    print(json.dumps({"output": str(Path(args.output).resolve()), **index["counts"]}, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
