"""Publish a complete historical notebook alongside each successfully frozen results edition."""
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from .core import child, locked, read_text
from .eln_backfill import backfill


def _carry_run_links(previous, summary):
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


def sync_registry(cfg):
    if cfg.get("notebooks", {}).get("eln_registry"):
        return {"status": "custom_registry"}
    state = cfg["roots"]["state"]
    result_root = Path(cfg.get("results_agent", {}).get("output") or state / "research-results")
    root = child(state, "eln")
    active = root / "registry"
    editions = child(root, "editions")
    with locked(cfg, "eln-publication"):
        previous = None
        if os.path.lexists(active):
            previous = active.resolve()
            # Only pointers published by this runner belong to the automatic workflow.
            if not active.is_symlink() or previous.parent != editions or not (previous / ".managed").is_file():
                return {"status": "custom_registry"}
        revision = read_text(child(result_root, "current"), 80).strip()
        if not re.fullmatch("[0-9a-f]{64}", revision):
            raise ValueError("无效的冻结成果版本号")
        if previous and read_text(child(previous, ".managed"), 80).strip() == revision:
            return {"status": "unchanged", "revision": revision}
        edition = child(result_root, revision)
        with child(edition, "summary.json").open(encoding="utf-8") as stream:
            summary = json.load(stream)
        if summary.get("revision") != revision:
            raise ValueError("冻结成果版本与索引不一致")
        mapping = _carry_run_links(previous, summary) if previous else {}
        editions.mkdir(parents=True, exist_ok=True)
        destination = Path(tempfile.mkdtemp(prefix=revision[:12] + "-", dir=editions))
        published = False
        try:
            index = backfill(edition, destination, update_mlflow=mapping)
            (destination / ".managed").write_text(revision + "\n", encoding="utf-8")
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                pointer = Path(tmp) / "registry"
                pointer.symlink_to(destination.relative_to(root), target_is_directory=True)
                if read_text(child(result_root, "current"), 80).strip() != revision:
                    raise ValueError("生成期间成果版本已切换，需重新同步")
                os.replace(pointer, active)
                published = True
            return {"status": "published", "revision": revision, "counts": index["counts"]}
        finally:
            if not published:
                shutil.rmtree(destination)
