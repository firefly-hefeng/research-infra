"""Private central index of automatically observed runs and their revisions."""
from contextlib import closing
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import sqlite3

from .core import read_text
from .experiment_collector import digest, encoded, object_file, scope_file, scope_token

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
        CREATE TABLE IF NOT EXISTS visibility_receipts(root TEXT PRIMARY KEY, sha TEXT, hidden INTEGER);
        CREATE TABLE IF NOT EXISTS withdrawn_observations(
            id TEXT, root TEXT, version INTEGER, seen TEXT, sha TEXT, data BLOB,
            present INTEGER, withdrawn_at TEXT, PRIMARY KEY(id,version));
        CREATE INDEX IF NOT EXISTS withdrawn_by_root ON withdrawn_observations(root,withdrawn_at);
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
        db.execute("UPDATE roots SET active=1-coalesce((SELECT hidden FROM visibility_receipts WHERE root=roots.id),0) WHERE id=?",
                   (r["root_id"],))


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
        last = previous[1] if previous else db.execute(
            'SELECT coalesce(max(version),0) FROM withdrawn_observations WHERE id=?', (item['id'],)).fetchone()[0]
        version = last+1
        if previous:
            db.execute("INSERT INTO revisions SELECT id,version,seen,sha,data FROM observations WHERE id=?", (item["id"],))
        db.execute("INSERT OR REPLACE INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                   (item["id"],root,item["title"],item["updated_at"],observed,1,sha,version,blob))


def _load_scope(path, rule, sha):
    with gzip.open(scope_file(path,rule['node'],rule['root_id']),'rb') as file:
        data = file.read(8*1024*1024+1)
    if len(data)>8*1024*1024 or digest(data)!=sha:
        raise ValueError('未能验证节点权限清单')
    items = json.loads(data)
    if not isinstance(items,list) or not all(isinstance(v,str) and len(v)==32 for v in items):
        raise ValueError('节点权限清单格式无效')
    return set(items)


def _withheld(rule, directory, sources, denied):
    rel = Path(directory).relative_to(rule['path'])
    return (any(scope_token('dir',p) in denied for p in (rel,*rel.parents))
            or any(scope_token('file',rel/source['name']) in denied for source in sources))


def _withdraw(db, rule, denied, observed):
    """Move every version of a withdrawn source into the private audit table in one transaction."""
    if not denied:
        return
    root = rule['root_id']
    rows = db.execute('''SELECT id,json_extract(data,'$.directory'),json_extract(data,'$.sources') FROM observations WHERE root=?
        UNION ALL SELECT v.id,json_extract(v.data,'$.directory'),json_extract(v.data,'$.sources')
        FROM revisions v JOIN observations o ON o.id=v.id WHERE o.root=?''',(root,root))
    hidden = {ident for ident,directory,sources in rows
              if _withheld(rule,directory,json.loads(sources),denied)}
    for ident in hidden:
        db.execute('''INSERT INTO withdrawn_observations SELECT id,root,version,seen,sha,data,present,?
                      FROM observations WHERE id=?''',(observed,ident))
        db.execute('''INSERT INTO withdrawn_observations SELECT id,?,version,seen,sha,data,NULL,?
                      FROM revisions WHERE id=?''',(root,observed,ident))
        db.execute('DELETE FROM revisions WHERE id=?',(ident,))
        db.execute('DELETE FROM observations WHERE id=?',(ident,))


def cached_book_visible(cfg, project, member):
    database = _database(cfg)
    if not database.is_file():
        return True
    with closing(sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='withdrawn_observations'").fetchone():
            return True
        where, args = _book_scope(cfg, db, project, member, include_inactive=True)
        revoked = db.execute('''SELECT 1 FROM withdrawn_observations w JOIN roots r ON r.id=w.root
                               WHERE 1=1''' + where + ' LIMIT 1', args).fetchone()
    return not revoked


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
                    receipt = db.execute('SELECT sha FROM visibility_receipts WHERE root=?',(rule['root_id'],)).fetchone()
                    scope_sha = report.get('scope_sha256')
                    if receipt and not scope_sha:
                        raise ValueError('节点权限清单缺失')
                    changed_scope = bool(scope_sha and (not receipt or receipt[0]!=scope_sha))
                    if changed_scope or report["digest"] != old_sha or report["status"] == "ok" and old_status != "ok":
                        items = _load_object(path,rule,report)
                        if scope_sha:
                            denied = _load_scope(path,rule,scope_sha)
                            if any(_withheld(rule,r['directory'],r['sources'],denied) for r in items):
                                raise ValueError('节点观测包含已撤回来源')
                            if changed_scope:
                                _withdraw(db,rule,denied,observed)
                                hidden = int(scope_token('dir','.') in denied)
                                db.execute('INSERT OR REPLACE INTO visibility_receipts VALUES(?,?,?)',(rule['root_id'],scope_sha,hidden))
                                db.execute('UPDATE roots SET active=? WHERE id=?',(1-hidden,rule['root_id']))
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


def _sources(db, book=None, cfg=None):
    where, args = _book_scope(cfg, db, *book) if book and cfg else ((" AND r.project=? AND r.member=?", book) if book else ("", ()))
    rows = db.execute("SELECT node,path,observed,status,coverage FROM roots r WHERE active=1"+where+" ORDER BY node,path",args)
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


def _book_scope(cfg, db, project, member, *, include_inactive=False):
    from .project_mapping import canonical_project, root_projects
    project = canonical_project(cfg, project)
    roots = [rid for rid, book in root_projects(cfg, db, include_inactive=include_inactive).items()
             if book == (project, member)]
    return (' AND r.id IN (' + ','.join('?' for _ in roots) + ')', roots) if roots else (' AND 0', [])


def observations_page(cfg, project_id, member_id, *, limit=30, offset=0):
    p = _database(cfg)
    result = {"observations":[],"total":0,"next_offset":None,"collectors":[]}
    if not p.exists():
        return result
    book = (project_id,member_id)
    limit,offset = min(max(1,int(limit)),100),max(0,int(offset))
    with closing(sqlite3.connect(p,timeout=10)) as db:
        db.execute('BEGIN')
        scope, args = _book_scope(cfg, db, *book)
        result["total"] = db.execute("SELECT count(*)"+JOIN+scope,args).fetchone()[0]
        rows = db.execute("SELECT o.data,o.seen,o.present,o.version"+JOIN+scope+
                          " ORDER BY o.updated DESC,o.id LIMIT ? OFFSET ?", (*args,limit,offset))
        result["observations"] = [_item(row) for row in rows]
        result["collectors"] = _sources(db,book,cfg)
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
        scope, args = _book_scope(cfg, db, *book)
        rows = db.execute("SELECT o.id,o.title,o.updated,o.version,o.present" + JOIN + scope +
                          " ORDER BY o.updated DESC,o.id", args)
        result["observations"] = [
            {"id": ident, "title": title, "updated_at": updated, "revision": version, "present": bool(present)}
            for ident, title, updated, version, present in rows
        ]
        result["collectors"] = _sources(db, book, cfg)
    return result


def observation_detail(cfg, project_id, member_id, ident):
    p = _database(cfg)
    if not p.exists():
        return None
    with closing(sqlite3.connect(p,timeout=10)) as db:
        db.execute('BEGIN')
        scope, args = _book_scope(cfg, db, project_id, member_id)
        row = db.execute("SELECT o.data,o.seen,o.present,o.version"+JOIN+scope+" AND o.id=?",
                         (*args,ident)).fetchone()
    return _item(row) if row else None


def observation_versions(cfg, project_id, member_id, ident, *, before=None, limit=10):
    """Return persisted revisions for one attributed directory, newest first."""
    database = _database(cfg)
    if not database.exists():
        return None
    with closing(sqlite3.connect(database, timeout=10)) as db:
        db.execute("BEGIN")
        scope, args = _book_scope(cfg, db, project_id, member_id)
        current = db.execute("SELECT o.version" + JOIN + scope + " AND o.id=?",
                             (*args, ident)).fetchone()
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
    from .project_mapping import root_projects
    p = _database(cfg)
    if not p.exists():
        return {}
    with closing(sqlite3.connect(p,timeout=10)) as db:
        db.execute('BEGIN')
        projects = root_projects(cfg, db)
        counts = {}
        for root, count in db.execute('SELECT r.id,count(*)'+JOIN+' GROUP BY r.id'):
            book = projects[root]
            counts[book] = counts.get(book, 0) + count
        return counts


def recent_observations(cfg, limit=6):
    from .project_mapping import root_projects
    result = {"items":[],"capture_summary":{"observations":0,"books":0,"last_observed_at":None},"collectors":[]}
    p = _database(cfg)
    if not p.exists():
        return result
    with closing(sqlite3.connect(p,timeout=10)) as db:
        db.execute('BEGIN')
        projects = root_projects(cfg, db)
        summary = result["capture_summary"]
        counts = list(db.execute('SELECT r.id,count(*)' + JOIN + ' GROUP BY r.id'))
        summary.update(observations=sum(count for _, count in counts),
                       books=len({projects[root] for root, _ in counts}))
        summary["last_observed_at"] = db.execute(
            "SELECT max(observed) FROM roots WHERE active=1 AND status IN ('ok','partial')").fetchone()[0]
        rows = db.execute("SELECT r.id,r.member,o.id,o.title,o.updated,o.seen,r.node"+JOIN+
                          " ORDER BY o.updated DESC,o.id LIMIT ?",(min(max(1,int(limit)),100),))
        result["items"] = [dict(zip(("project_id","member_id","id","title","updated_at","observed_at","node"),
                                    (projects[row[0]][0], *row[1:]))) for row in rows]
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
