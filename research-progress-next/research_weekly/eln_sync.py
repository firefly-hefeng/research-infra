"""Publish a complete historical notebook alongside each successfully frozen results edition."""
import json
import os
from pathlib import Path
import re

from .core import child, locked, read_text
from .eln_backfill import carry_run_links, publish_edition, reviewed_edition, revoked_editions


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
        reviewed_edition(root, revision)
        if previous and read_text(child(previous, ".managed"),80).strip() in (revoked_editions(root) or ()):
            previous = None
        if previous and read_text(child(previous, ".managed"), 80).strip() == revision:
            return {"status": "unchanged", "revision": revision}
        edition = child(result_root, revision)
        with child(edition, "summary.json").open(encoding="utf-8") as stream:
            summary = json.load(stream)
        if summary.get("revision") != revision:
            raise ValueError("冻结成果版本与索引不一致")
        mapping = carry_run_links(previous, summary) if previous else {}
        index = publish_edition(edition, root, revision, mapping, current_file=child(result_root, "current"))
        return {"status": "published", "revision": revision, "counts": index["counts"]}
