"""Publish the minimal, current training directory to the two lab nodes' shared mount."""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from .core import load_config
from .experiment_collector import registry
from .notebook_projects import project_memberships


def export(cfg, rules_file, target):
    projects = project_memberships(cfg)
    data = {"version": 1, "projects": projects, "accounts": {}, "roots": []}
    members = {p["id"]: {m["id"] for m in p["members"]} for p in projects}
    root = Path(cfg.get("results_agent", {}).get("output") or cfg["roots"]["state"] / "research-results")
    aliases = {}
    if (root / "current").exists():
        revision = (root / "current").read_text().strip()
        if not re.fullmatch("[a-f0-9]{64}", revision):
            raise ValueError("Invalid results revision")
        records = json.loads((root / revision / "catalogue.json").read_bytes())["records"]
        aliases = {r["id"]: r["project_id"] for r in records}
    for rule in registry(rules_file):
        pid, uid = rule["project_id"], rule["member_id"]
        canonical = aliases.get(pid)
        if canonical in members and uid in members[canonical]:
            pid = canonical
        if uid not in members.get(pid, set()):
            continue
        match = re.match(r"^/data/(?:users|share/public)/([\w.-]+)(?:/|$)", rule["path"])
        if match:
            ids = data["accounts"].setdefault(match[1], [])
            if uid not in ids:
                ids.append(uid)
        data["roots"].append({"node": rule["node"], "path": rule["path"], "project_id": pid})
    target = Path(target)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    if target.exists() and target.read_bytes() == raw:
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink()
            raise
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--registry", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    export(load_config(args.config), args.registry, args.output)
