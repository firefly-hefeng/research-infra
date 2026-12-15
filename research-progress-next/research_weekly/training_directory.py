"""Publish the minimal, current training directory to the two lab nodes' shared mount."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from .core import load_config
from .experiment_collector import registry
from .experiment_observations import _database
from .project_context import notebook_memberships


def path_scope(node, path):
    return "shared" if Path("/data/share/public") in Path(path).parents else node


def export(cfg, rules_file, target):
    projects = notebook_memberships(cfg)
    data = {"version": 1, "projects": projects, "accounts": {}, "roots": []}
    revoked = set()
    db_path = _database(cfg)
    if db_path.is_file():
        with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='visibility_receipts'").fetchone():
                revoked = {(path_scope(node, path), Path(path)) for node,path in db.execute(
                    "SELECT r.node,r.path FROM roots r JOIN visibility_receipts v ON v.root=r.id WHERE v.hidden=1")}
    data["withheld_roots"] = sorted(sha256((node+"\0"+str(path)).encode()).hexdigest() for node,path in revoked)
    def allowed(node, path):
        candidate = Path(path)
        return all((path_scope(node, parent),parent) not in revoked for parent in (candidate,*candidate.parents))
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
        if not allowed(rule["node"],rule["path"]):
            continue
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
    private = cfg["roots"]["state"] / "automatic-reports" / "bindings.json"
    data["auto_bindings"] = []
    if private.is_file():
        bindings = json.loads(private.read_bytes())
        if bindings.get("schema_version") != 1:
            raise ValueError("无法识别自动发现归属清册")
        for row in bindings["bindings"]:
            path = Path(row["path"])
            node = row["node"]
            account = row["linux_account"]
            scope = "shared" if row["shared"] else node
            basis = row["basis"]
            base = Path("/data/share/public") if row["shared"] else Path("/data/users")
            if (node not in ("101", "47") or not allowed(node,path) or basis not in ("registered_root","public_project","team_manifest","exp_binding")
                    or (basis == "exp_binding" and row.get("mapping_status") != "confirmed")
                    or base not in path.parents or ".." in path.parts
                    or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}",account)
                    or len(path.relative_to(base).parts) < 2 or path.relative_to(base).parts[0] != account
                    or type(row["linux_uid"]) is not int or row["linux_uid"] < 0
                    or row["member_id"] not in members.get(row["project_id"], set())):
                continue
            key = sha256((scope+"\0"+str(path)).encode()).hexdigest()
            data["auto_bindings"].append({"scope":scope,"path_hash":key,"account":account,"uid":row["linux_uid"],
                                         "project_id":row["project_id"],"member_id":row["member_id"],"basis":basis,
                                         "observed_at":row["observed_at"]})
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
