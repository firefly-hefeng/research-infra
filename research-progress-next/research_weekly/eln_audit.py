"""Metadata-only research workspace audit with streaming SHA-256 hashes.

No training, configuration, notebook or metric file contents are parsed.  The
only JSON read is an optional ELN ``index.json`` used for conservative project
attribution.  Secret files and release copies are never hashed.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile


AUDIT_SCHEMA_VERSION = "1.0"
HASH_BLOCK_SIZE = 1024 * 1024
EXCLUDED_DIRECTORIES = {
    ".git": "vcs", "__pycache__": "cache", ".pytest_cache": "cache",
    ".mypy_cache": "cache", ".ruff_cache": "cache", ".tox": "cache",
    ".nox": "cache", ".venv": "venv", "venv": "venv", "env": "venv",
    "node_modules": "node_modules", "site-packages": "venv",
}
CODE_SUFFIXES = {".py", ".r", ".sh", ".bash", ".ps1", ".jl", ".sql", ".m",
                 ".c", ".cc", ".cpp", ".java", ".scala"}
CONFIG_SUFFIXES = {".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf"}
WEIGHT_SUFFIXES = {".pt", ".pth", ".ckpt", ".bin", ".safetensors", ".onnx",
                   ".h5", ".hdf5", ".joblib", ".pkl"}
FIGURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".gif", ".bmp", ".eps"}
REPORT_SUFFIXES = {".md", ".txt", ".docx", ".pdf", ".html", ".htm", ".pptx", ".tex", ".rst"}
METRIC_WORDS = ("metric", "result", "score", "eval", "summary", "trainer_state", "history")
SECRET_NAMES = {".netrc", ".npmrc", ".pypirc", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdb", ".keystore"}


def sha256_file(path, block_size=HASH_BLOCK_SIZE):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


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


def _relative(path, root):
    return PurePosixPath(path.relative_to(root).as_posix()).as_posix()


def _is_release_path(relative):
    parts = tuple(part.lower() for part in PurePosixPath(relative).parts)
    return any(parts[index:index + 2] == ("var", "releases") for index in range(len(parts) - 1))


def _is_secret(name):
    lower = name.lower()
    if lower.startswith(".env") or lower in SECRET_NAMES or Path(lower).suffix in SECRET_SUFFIXES:
        return True
    return any(word in lower for word in ("credential", "credentials", "secret", "secrets", "password", "passwd"))


def categorize(relative):
    """Classify from path metadata only, never from file contents."""
    path = PurePosixPath(relative)
    name = path.name.lower()
    suffix = path.suffix.lower()
    parts = {part.lower() for part in path.parts}
    if "mlruns" in parts or "mlflow" in parts or name == "mlmodel":
        return "mlflow"
    if suffix == ".dvc" or name in {"dvc.yaml", "dvc.lock"}:
        return "dvc"
    if suffix == ".ipynb":
        return "notebook"
    if suffix in WEIGHT_SUFFIXES:
        return "model_weight"
    if suffix in FIGURE_SUFFIXES:
        return "figure"
    if suffix == ".log" or suffix in {".out", ".err"} or "log" in parts:
        return "log"
    if suffix == ".json":
        if name.startswith(("config", "settings", "params", "hparams")):
            return "config"
        return "metrics_json" if any(word in name for word in METRIC_WORDS) else "json"
    if suffix in {".csv", ".tsv"}:
        return "metrics_csv" if any(word in name for word in METRIC_WORDS) else "table_csv"
    if suffix in CONFIG_SUFFIXES:
        return "config"
    if suffix in CODE_SUFFIXES:
        return "training_or_analysis_code"
    if suffix in REPORT_SUFFIXES:
        return "report"
    return None


def _normal_identifier(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _project_rules(workspace):
    ids = set()
    experiment_projects = {}
    index_path = workspace / "index.json"
    if index_path.is_file() and not index_path.is_symlink():
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
            for project in index.get("projects", []):
                if isinstance(project, dict) and project.get("id"):
                    project_id = str(project["id"])
                    ids.add(project_id)
                    for experiment_id in project.get("experiment_ids", []):
                        experiment_projects[str(experiment_id)] = project_id
        except (OSError, ValueError, TypeError, AttributeError):
            # A malformed index cannot support attribution; auditing continues.
            pass
    projects = workspace / "projects"
    if projects.is_dir() and not projects.is_symlink():
        for path in projects.glob("*.json"):
            if path.is_file() and not path.is_symlink():
                ids.add(path.stem)
    return ids, experiment_projects


def _attribute(relative, project_ids, experiment_projects):
    path = PurePosixPath(relative)
    candidates = set()
    if path.stem in experiment_projects:
        candidates.add(experiment_projects[path.stem])
    normalized = {_normal_identifier(project_id): project_id for project_id in project_ids}
    for part in path.parts:
        project_id = normalized.get(_normal_identifier(part))
        if project_id:
            candidates.add(project_id)
    if path.stem in project_ids:
        candidates.add(path.stem)
    return (next(iter(candidates)) if len(candidates) == 1 else None), sorted(candidates)


def _tools_for(relative, category):
    path = PurePosixPath(relative)
    suffix = path.suffix.lower()
    tools = set()
    if category == "mlflow":
        tools.add("MLflow")
    if category == "dvc":
        tools.add("DVC")
    if category == "notebook":
        tools.add("Jupyter")
    if suffix in {".pt", ".pth"}:
        tools.add("PyTorch")
    if suffix == ".ckpt":
        tools.add("checkpoint tooling (unspecified)")
    if suffix == ".safetensors":
        tools.add("Safetensors")
    if suffix == ".onnx":
        tools.add("ONNX")
    if suffix in {".h5", ".hdf5"}:
        tools.add("HDF5")
    return tools


def _release_inventory(root):
    counts = Counter()
    total_bytes = 0
    errors = []
    if not root.is_dir():
        return {"files": 0, "bytes": 0, "by_category": {}, "errors": []}
    for base, directories, names in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories
                                if not (Path(base) / name).is_symlink())
        for name in sorted(names):
            path = Path(base) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                category = categorize(path.name) or "other"
                counts[category] += 1
                total_bytes += stat.st_size
            except OSError as error:
                errors.append(str(error))
    return {"files": sum(counts.values()), "bytes": total_bytes,
            "by_category": dict(sorted(counts.items())), "errors": errors}


def _open_atomic_gzip(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    raw = os.fdopen(fd, "wb")
    compressed = gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0)
    return raw, compressed, temporary


def audit_workspace(workspace, output):
    workspace = Path(workspace).resolve()
    output = Path(output).resolve()
    if not workspace.is_dir():
        raise ValueError(f"Workspace is not a directory: {workspace}")
    output.mkdir(parents=True, exist_ok=True)
    project_ids, experiment_projects = _project_rules(workspace)
    excluded = Counter()
    excluded_examples = []
    errors = []
    release_copies = {"files": 0, "bytes": 0, "by_category": {}, "errors": []}
    records = []
    tool_counts = Counter()
    tool_categories = defaultdict(Counter)
    files_path = output / "files.jsonl.gz"
    raw, compressed, temporary = _open_atomic_gzip(files_path)
    try:
        def walk_error(error):
            errors.append(str(error))

        for base, directories, names in os.walk(workspace, topdown=True, onerror=walk_error, followlinks=False):
            base_path = Path(base)
            kept = []
            for name in sorted(directories):
                path = base_path / name
                try:
                    relative = _relative(path, workspace)
                except ValueError:
                    continue
                if path.is_symlink():
                    excluded["symlink_directories"] += 1
                    excluded_examples.append({"path": relative, "reason": "symlink_directories"})
                    continue
                if path == output or output in path.parents:
                    excluded["output_directories"] += 1
                    continue
                if _is_release_path(relative):
                    release = _release_inventory(path)
                    for key in ("files", "bytes"):
                        release_copies[key] += release[key]
                    for category, count in release["by_category"].items():
                        release_copies["by_category"][category] = release_copies["by_category"].get(category, 0) + count
                    release_copies["errors"].extend(release["errors"])
                    excluded["release_directories"] += 1
                    excluded_examples.append({"path": relative, "reason": "release_copies"})
                    continue
                reason = EXCLUDED_DIRECTORIES.get(name.lower())
                if reason:
                    excluded[reason + "_directories"] += 1
                    excluded_examples.append({"path": relative, "reason": reason})
                    continue
                kept.append(name)
            directories[:] = kept
            for name in sorted(names):
                path = base_path / name
                relative = _relative(path, workspace)
                if path.is_symlink():
                    excluded["symlink_files"] += 1
                    continue
                if _is_secret(name):
                    excluded["secret_files"] += 1
                    excluded_examples.append({"path": relative, "reason": "secret"})
                    continue
                category = categorize(relative)
                if category is None:
                    excluded["unrecognized_files"] += 1
                    continue
                try:
                    stat = path.stat()
                    if not path.is_file():
                        excluded["non_regular_files"] += 1
                        continue
                    digest = sha256_file(path)
                    project_id, candidates = _attribute(relative, project_ids, experiment_projects)
                    record = {
                        "path": relative, "size": stat.st_size,
                        "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                        "sha256": digest, "category": category, "project_id": project_id,
                        "project_candidates": candidates,
                    }
                    records.append(record)
                    compressed.write((json.dumps(record, ensure_ascii=False, sort_keys=True,
                                                   separators=(",", ":")) + "\n").encode("utf-8"))
                    for tool in _tools_for(relative, category):
                        tool_counts[tool] += 1
                        tool_categories[tool][category] += 1
                except OSError as error:
                    errors.append(f"{relative}: {error}")
        compressed.close()
        raw.flush()
        os.fsync(raw.fileno())
        raw.close()
        os.replace(temporary, files_path)
    finally:
        if not compressed.closed:
            compressed.close()
        if not raw.closed:
            raw.close()
        if os.path.exists(temporary):
            os.unlink(temporary)

    records.sort(key=lambda row: row["path"])
    categories = Counter(row["category"] for row in records)
    extensions = Counter(PurePosixPath(row["path"]).suffix.lower() or "<none>" for row in records)
    projects = Counter(row["project_id"] or "<unattributed>" for row in records)
    duplicate_map = defaultdict(list)
    for row in records:
        duplicate_map[(row["sha256"], row["size"])].append(row["path"])
    duplicate_groups = [{"sha256": key[0], "size": key[1], "count": len(paths), "paths": paths}
                        for key, paths in sorted(duplicate_map.items()) if len(paths) > 1]
    inventory = {
        "schema_version": AUDIT_SCHEMA_VERSION, "files": len(records),
        "bytes": sum(row["size"] for row in records),
        "by_category": dict(sorted(categories.items())), "by_extension": dict(sorted(extensions.items())),
        "by_project": dict(sorted(projects.items())), "unattributed_files": projects["<unattributed>"],
    }
    duplicates = {
        "schema_version": AUDIT_SCHEMA_VERSION, "groups": duplicate_groups,
        "duplicate_files": sum(group["count"] for group in duplicate_groups),
        "redundant_copies": sum(group["count"] - 1 for group in duplicate_groups),
        "scope": "regular inventory only; var/release copies and secrets excluded",
    }
    tool_usage = {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "method": "path and file-type evidence only; file contents were not parsed",
        "tools": [{"tool": tool, "files": tool_counts[tool],
                   "by_category": dict(sorted(tool_categories[tool].items()))}
                  for tool in sorted(tool_counts)],
    }
    summary = {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "workspace_name": workspace.name, "files": len(records), "bytes": inventory["bytes"],
        "by_category": inventory["by_category"], "known_project_ids": sorted(project_ids),
        "excluded": dict(sorted(excluded.items())), "excluded_examples": excluded_examples,
        "release_copies": release_copies, "errors": errors,
        "outputs": {"files": "files.jsonl.gz", "inventory": "inventory.json",
                    "duplicates": "duplicates.json", "tool_usage": "tool-usage.json"},
        "content_policy": "metadata and hashes only; no per-sample content collected",
    }
    _write_json(output / "summary.json", summary)
    _write_json(output / "inventory.json", inventory)
    _write_json(output / "duplicates.json", duplicates)
    _write_json(output / "tool-usage.json", tool_usage)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Audit research files without reading research contents")
    parser.add_argument("--workspace", required=True, help="Workspace root")
    parser.add_argument("--output", required=True, help="Audit output directory")
    args = parser.parse_args(argv)
    summary = audit_workspace(args.workspace, args.output)
    print(json.dumps({"output": str(Path(args.output).resolve()), "files": summary["files"],
                      "bytes": summary["bytes"], "release_copies": summary["release_copies"]["files"],
                      "errors": len(summary["errors"])}, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
