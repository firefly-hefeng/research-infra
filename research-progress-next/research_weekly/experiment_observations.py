"""Private central index of automatically observed runs and their revisions."""
from contextlib import closing
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sqlite3

from .core import read_text
from .experiment_collector import digest, encoded, object_file

DB_NAME = "experiment-observations.sqlite3"
MAX_OBJECT = 192 * 1024 * 1024


def _database(cfg):
    return Path(cfg.get("notebooks", {}).get("capture_state") or cfg["roots"]["state"]) / DB_NAME


def preview_snapshot(cfg):
    marker = _database(cfg).with_name("preview-capture-snapshot.json")
    if not marker.is_file():
        return None
    try:
        data = json.loads(read_text(marker, 4096))
        return {key: _timestamp(data[key]) for key in ("captured_at", "last_observed_at")}
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS roots(
            id TEXT PRIMARY KEY, node TEXT, project TEXT, member TEXT, path TEXT, active INTEGER,
            observed TEXT, status TEXT DEFAULT 'pending', coverage TEXT DEFAULT '{}', sha TEXT);
        CREATE INDEX IF NOT EXISTS book_roots ON roots(project, member, active);
        CREATE TABLE IF NOT EXISTS observations(
            id TEXT PRIMARY KEY, root TEXT, title TEXT, updated TEXT, seen TEXT, present INTEGER,
            sha TEXT, version INTEGER, data BLOB);
        CREATE INDEX IF NOT EXISTS observations_by_root ON observations(root,updated DESC,id);
        CREATE INDEX IF NOT EXISTS observations_by_updated ON observations(updated DESC,id);
        CREATE TABLE IF NOT EXISTS revisions(
            id TEXT, version INTEGER, seen TEXT, sha TEXT, data BLOB, PRIMARY KEY(id,version));
    """)


def _timestamp(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Observation time must include timezone")
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _register(db, rules):
    db.execute("UPDATE roots SET active=0")
    for r in rules:
        db.execute("INSERT OR IGNORE INTO roots(id,node,project,member,path,active) VALUES(?,?,?,?,?,1)",
                   (r["root_id"],r["node"],r["project_id"],r["member_id"],r["path"]))
        db.execute("UPDATE roots SET active=1 WHERE id=?", (r["root_id"],))


def _load_object(path, rule, report):
    with gzip.open(object_file(path,rule["node"],rule["root_id"]),"rb") as stream:
        data = stream.read(MAX_OBJECT + 1)
    if len(data) > MAX_OBJECT or digest(data) != report["digest"]:
        raise ValueError("Root snapshot changed or exceeded the import limit")
    items = json.loads(data)
    if not isinstance(items,list) or len(items) != report["observations"]:
        raise ValueError("Root observation count mismatch")
    seen = set()
    for item in items:
        if not isinstance(item,dict) or any(item[k] != rule[k] for k in ("node","project_id","member_id")):
            raise ValueError("Observation does not belong to the registered root")
        rel = Path(item["directory"]).relative_to(rule["path"])
        if ".." in rel.parts or item["id"] != digest(encoded([rule["root_id"],str(rel)]))[:32] or item["id"] in seen:
            raise ValueError("Unexpected or duplicate observation identity")
        seen.add(item["id"])
        _timestamp(item["updated_at"])
        if not all(isinstance(item[k],dict) for k in ("metrics","history","conditions","dataset","environment")):
            raise ValueError("Malformed observation")
    return items


def _save(db, rule, items, observed, status):
    root = rule["root_id"]
    if status == "ok":
        # Previous evidence is kept even after files move; only claim disappearance for a complete scan.
        db.execute("UPDATE observations SET present=0 WHERE root=?", (root,))
    for item in items:
        blob = encoded(item)
        sha = digest(blob)
        previous = db.execute("SELECT sha,version FROM observations WHERE id=?", (item["id"],)).fetchone()
        if previous and previous[0] == sha:
            db.execute("UPDATE observations SET seen=?,present=1 WHERE id=?", (observed,item["id"]))
            continue
        version = previous[1] + 1 if previous else 1
        if previous:
            db.execute("INSERT INTO revisions SELECT id,version,seen,sha,data FROM observations WHERE id=?", (item["id"],))
        db.execute("INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                   (item["id"],root,item["title"],item["updated_at"],observed,1,sha,version,blob))


def import_snapshot(cfg, rules, path):
    path = Path(path)
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Node manifest exceeds size limit")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    allowed = {r["root_id"]:r for r in rules if r["node"] == manifest["node"]}
    reports = manifest.get("roots")
    if (manifest.get("schema_version") != 1 or not allowed or not isinstance(reports,list)
            or len(reports) != len(allowed) or {r["root_id"] for r in reports} != set(allowed)):
        raise ValueError("Node manifest does not cover its registered roots")
    database = _database(cfg)
    database.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    result = {"node":manifest["node"],"roots":len(reports),"changed_roots":0}
    failures = []
    with closing(sqlite3.connect(database,timeout=30)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        _schema(db)
        with db:
            _register(db,rules)
        for report in reports:
            rule = allowed[report["root_id"]]
            if any(report.get(k) != v for k,v in rule.items()):
                raise ValueError("Node manifest does not match its registered attribution")
            observed = _timestamp(report["observed_at"])
            if report["status"] not in ("ok","partial","unreadable"):
                raise ValueError("Invalid coverage status")
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    old_sha,last,old_status = db.execute("SELECT sha,observed,status FROM roots WHERE id=?", (rule["root_id"],)).fetchone()
                    if last and observed < last:
                        continue
                    if report["digest"] != old_sha or report["status"] == "ok" and old_status != "ok":
                        items = _load_object(path,rule,report)
                        _save(db,rule,items,observed,report["status"])
                        result["changed_roots"] += 1
                    elif report["status"] == "ok":
                        db.execute("UPDATE observations SET seen=? WHERE root=? AND present=1", (observed,rule["root_id"]))
                    db.execute("UPDATE roots SET observed=?,status=?,coverage=?,sha=? WHERE id=?",
                               (observed,report["status"],encoded(report["counts"]),report["digest"],rule["root_id"]))
            except (OSError,EOFError,ValueError,KeyError,TypeError) as exc:
                # The producer can replace a blob just before the new manifest becomes visible. Retry next timer tick.
                failures.append(str(exc))
        if failures:
            raise ValueError(f"{len(failures)} root snapshots could not be verified: {failures[0]}")
    return result


def _sources(db, book=None):
    where, args = (" AND project=? AND member=?", book) if book else ("",())
    rows = db.execute("SELECT node,path,observed,status,coverage FROM roots WHERE active=1"+where+" ORDER BY node,path",args)
    output = []
    for node,path,observed,status,counts in rows:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(observed)).total_seconds() if observed else None
        output.append({"node":node,"path":path,"observed_at":observed,"status":status,"counts":json.loads(counts),
                       "stale":age is None or age > 1200})
    return output


def _item(row):
    data,seen,present,version = row
    return {**json.loads(data),"observed_at":seen,"present":bool(present),"revision":version}


JOIN = " FROM observations o JOIN roots r ON o.root=r.id WHERE r.active=1"
BOOK = " AND r.project=? AND r.member=?"


def observations_page(cfg, project_id, member_id, *, limit=30, offset=0):
    p = _database(cfg)
    result = {"observations":[],"total":0,"next_offset":None,"collectors":[]}
    if not p.exists():
        return result
    book = (project_id,member_id)
    limit,offset = min(max(1,int(limit)),100),max(0,int(offset))
    with closing(sqlite3.connect(p,timeout=10)) as db:
        result["total"] = db.execute("SELECT count(*)"+JOIN+BOOK,book).fetchone()[0]
        rows = db.execute("SELECT o.data,o.seen,o.present,o.version"+JOIN+BOOK+
                          " ORDER BY o.updated DESC,o.id LIMIT ? OFFSET ?", (*book,limit,offset))
        result["observations"] = [_item(row) for row in rows]
        result["collectors"] = _sources(db,book)
        if offset+limit < result["total"]:
            result["next_offset"] = offset+limit
    return result


def observation_references(cfg, project_id, member_id):
    """Read the whole notebook directory without loading the histories and evidence blobs."""
    result = {"observations": [], "collectors": []}
    p = _database(cfg)
    if not p.exists():
        return result
    book = (project_id, member_id)
    with closing(sqlite3.connect(p, timeout=10)) as db:
        # Use one snapshot for both queries so the index and coverage describe the same import.
        db.execute("BEGIN")
        rows = db.execute("SELECT o.id,o.title,o.updated,o.version,o.present" + JOIN + BOOK +
                          " ORDER BY o.updated DESC,o.id", book)
        result["observations"] = [
            {"id": ident, "title": title, "updated_at": updated, "revision": version, "present": bool(present)}
            for ident, title, updated, version, present in rows
        ]
        result["collectors"] = _sources(db, book)
    return result


def observation_detail(cfg, project_id, member_id, ident):
    p = _database(cfg)
    if not p.exists():
        return None
    with closing(sqlite3.connect(p,timeout=10)) as db:
        row = db.execute("SELECT o.data,o.seen,o.present,o.version"+JOIN+BOOK+" AND o.id=?",
                         (project_id,member_id,ident)).fetchone()
    return _item(row) if row else None


def observation_versions(cfg, project_id, member_id, ident, *, before=None, limit=10):
    """Return persisted revisions for one attributed directory, newest first."""
    database = _database(cfg)
    if not database.exists():
        return None
    with closing(sqlite3.connect(database, timeout=10)) as db:
        db.execute("BEGIN")
        current = db.execute("SELECT o.version" + JOIN + BOOK + " AND o.id=?",
                             (project_id, member_id, ident)).fetchone()
        if not current:
            return None
        before = current[0] + 1 if before is None else min(before, current[0] + 1)
        rows = db.execute("""SELECT version,seen,sha,data FROM (
            SELECT version,seen,sha,data FROM observations WHERE id=?
            UNION ALL SELECT version,seen,sha,data FROM revisions WHERE id=?
            ) WHERE version < ? ORDER BY version DESC LIMIT ?""", (ident, ident, before, limit + 1)).fetchall()
    versions = []
    for version, seen, sha, blob in rows[:limit]:
        record = json.loads(blob)
        versions.append({"revision": version, "observed_at": seen, "sha256": sha,
                         **{key: record.get(key) for key in ("state", "updated_at", "metrics", "conditions",
                                                             "dataset", "environment", "sources", "truncated")}})
    return {"observation_id": ident, "current_revision": current[0], "versions": versions,
            "next_before": versions[-1]["revision"] if len(rows) > limit else None}


def observation_counts(cfg):
    p = _database(cfg)
    if not p.exists():
        return {}
    with closing(sqlite3.connect(p,timeout=10)) as db:
        return {(project,member):count for project,member,count in db.execute(
            "SELECT r.project,r.member,count(*)"+JOIN+" GROUP BY r.project,r.member")}


def recent_observations(cfg, limit=6):
    result = {"items":[],"capture_summary":{"observations":0,"books":0,"last_observed_at":None},"collectors":[]}
    p = _database(cfg)
    if not p.exists():
        return result
    with closing(sqlite3.connect(p,timeout=10)) as db:
        summary = result["capture_summary"]
        number,books = db.execute("SELECT coalesce(sum(c),0),count(*) FROM (SELECT count(*) AS c"+JOIN+
                                  " GROUP BY r.project,r.member)").fetchone()
        summary.update(observations=number,books=books)
        summary["last_observed_at"] = db.execute(
            "SELECT max(observed) FROM roots WHERE active=1 AND status IN ('ok','partial')").fetchone()[0]
        rows = db.execute("SELECT r.project,r.member,o.id,o.title,o.updated,o.seen,r.node"+JOIN+
                          " ORDER BY o.updated DESC,o.id LIMIT ?",(min(max(1,int(limit)),100),))
        result["items"] = [dict(zip(("project_id","member_id","id","title","updated_at","observed_at","node"),row)) for row in rows]
        by_node = {}
        for r in _sources(db):
            item = by_node.setdefault(r["node"],{"node":r["node"],"observed_at":None,"roots":0,"partial":0,
                                                 "unreadable":0,"pending":0,"status":"ok","stale":False})
            item["roots"] += 1
            if r["observed_at"] and (not item["observed_at"] or item["observed_at"] < r["observed_at"]):
                item["observed_at"] = r["observed_at"]
            if r["status"] != "ok":
                item[r["status"]] += 1
            item["stale"] |= r["stale"]
        for n in by_node.values():
            if n["pending"] == n["roots"]:
                n["status"] = "pending"
            elif n["unreadable"] == n["roots"]:
                n["status"] = "unreadable"
            elif n["pending"] or n["unreadable"] or n["partial"]:
                n["status"] = "partial"
        result["collectors"] = list(by_node.values())
    return result
