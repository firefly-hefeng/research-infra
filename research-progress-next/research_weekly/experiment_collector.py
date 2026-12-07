"""Incremental node collector for the registered project/member training output roots."""
import argparse
import csv
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile

from .experiment_formats import TEXT_LOG_FILES, file_role, parse_record, sample
from .team_access import open_team_file, open_team_root, shared_directory, team_name

FORMAT_VERSION = 1
MAX_FILE = 2 * 1024 * 1024
MAX_DIRECTORIES = 15000
MAX_DEPTH = 10
MAX_ENTRIES = 6000
ROOT_BUDGET_LIMITS = {"max_directories": (1, 100_000), "max_depth": (0, 24)}
NODE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_SKIP = set("""env venv node_modules __pycache__ site-packages .git raw data datasets dataset audio audios
 videos images patients subjects participants predictions samples checkpoints_cache cache wandb-media
 private recordings transcripts exports backups secrets credentials""".split())
_PRIVATE = re.compile(r"(?:^|[-_.])(?:private|patient|patients|per[-_]sample|per[-_]subject|per[-_]patient|predictions|transcripts|secrets)(?:$|[-_.])",re.I)
_FORMAT_KEY = str(FORMAT_VERSION) + ":4"


def utc(stamp=None):
    when = datetime.now(timezone.utc) if stamp is None else datetime.fromtimestamp(stamp, timezone.utc)
    return when.isoformat(timespec="microseconds")


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",",":"), sort_keys=True, allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def registry(path):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema_version") != 1 or not isinstance(raw.get("roots"), list):
        raise ValueError("Unsupported observation root registry")
    rules, seen = [], set()
    for row in raw["roots"]:
        p = Path(row["path"])
        if (not p.is_absolute() or p == Path("/") or ".." in p.parts or not NODE_ID.fullmatch(row["node"])
                or not all(IDENTIFIER.fullmatch(row[k]) for k in ("project_id","member_id"))):
            raise ValueError("Invalid node, project/member identifier or absolute observation root")
        identity = (row["node"], str(p))
        if identity in seen:
            raise ValueError("Each host/path must have a single registered attribution")
        seen.add(identity)
        rule = {k:row[k] for k in ("node","project_id","member_id")}
        rule["path"] = str(p)
        # Budget adjustments change coverage, never the identity or historical revisions of a run.
        rule["root_id"] = digest(encoded(rule))[:32]
        for name, (minimum, maximum) in ROOT_BUDGET_LIMITS.items():
            if name in row:
                value = row[name]
                if type(value) is not int or not minimum <= value <= maximum:
                    raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")
                rule[name] = value
        rules.append(rule)
    return rules


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def object_file(snapshot, node, root_id):
    return Path(snapshot).parent / "objects" / node / (root_id + ".json.gz")


def scope_file(snapshot, node, root_id):
    return Path(snapshot).parent / 'visibility' / node / (root_id+'.json.gz')


def scope_token(kind, relative):
    return digest((kind+'\0'+str(relative)).encode())[:32]


def open_root(directory):
    """Open each component without traversing a symlink, including the configured root."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in Path(directory).parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def signature(s):
    return f"{_FORMAT_KEY}:{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns}:{s.st_ctime_ns}"


def read_record(fd, name, path, cache, counts):
    info = os.fstat(fd)
    sig = signature(info)
    previous = cache.execute("SELECT record FROM files WHERE path=? AND signature=?", (path,sig)).fetchone()
    if previous:
        cached = json.loads(previous[0])
        counts["cached_files"] += 1
        if cached.get("issue"):
            counts[cached["issue"]] += 1
        return cached.get("record")
    record, issue = None, ""
    if info.st_size > MAX_FILE and not (name.lower().endswith(".jsonl") or name.lower() in TEXT_LOG_FILES):
        issue = "oversize_files"
    else:
        with os.fdopen(fd, "rb", closefd=False) as file:
            if signature(os.fstat(file.fileno())) != sig:
                counts["changing_files"] += 1
                return None
            tail = info.st_size > MAX_FILE
            if tail:
                file.seek(-MAX_FILE, os.SEEK_END)
                file.readline(MAX_FILE)
            data = file.read(MAX_FILE + 1)
            if signature(os.fstat(file.fileno())) != sig:
                counts["changing_files"] += 1
                return None
        try:
            record = parse_record(name, data, tail=tail)
        except (ValueError, UnicodeError, RecursionError, TypeError, OverflowError, csv.Error):
            issue = "invalid_files"
        if record:
            record["source"] = {"name":name, "size":info.st_size, "mtime":utc(info.st_mtime),
                                "sha256":digest(data), "digest_scope":"tail" if tail else "file"}
            if record["truncated"]:
                issue = "limited_files"
        elif tail and not issue:
            issue = "limited_files"
    counts["parsed_files"] += 1
    if issue:
        counts[issue] += 1
    cache.execute("INSERT OR REPLACE INTO files(path,signature,record) VALUES(?,?,?)",
                  (path, sig, encoded({"record":record,"issue":issue})))
    return record


def allowed_dir(name):
    return team_name(name) and name.lower() not in _SKIP and not _PRIVATE.search(name)


def observations(rule, files):
    rows = []
    for directory, records in sorted(files.items()):
        events = [r for r in records if r["role"] != "context"
                  and (r["metrics"] or r["history"] or r["state"] != "unknown")]
        identities = [r["card_experiment"] for r in records if r.get("card_experiment")]
        if not events and not identities:
            continue
        # Use context written in the same run directory. Parent/sibling configurations can belong to another run.
        records = sorted(records, key=lambda r:(r["source"]["mtime"], r["source"]["name"]))
        path = str(Path(rule["path"]) / directory)
        observation_id = digest(encoded([rule["root_id"],directory]))[:32]
        item = {"id":observation_id, "node":rule["node"], "project_id":rule["project_id"], "member_id":rule["member_id"],
                "directory":path, "title":Path(path).name, "updated_at":max(r["source"]["mtime"] for r in (events or records)),
                "state":"unknown", "metrics":{}, "history":{}, "conditions":{}, "dataset":{}, "environment":{},
                "sources":[], "truncated":False}
        if identities and all(value == identities[0] for value in identities):
            item["card_experiment"] = identities[0]
        for record in records:
            item["sources"].append(record["source"])
            item["truncated"] |= record["truncated"]
            if record["state"] != "unknown":
                item["state"] = record["state"]
                item["card_state"] = record.get("card_state", record["state"])
            for field in ("conditions","dataset","environment"):
                item[field].update(record[field])
            if record["role"] == "context":
                continue
            item["metrics"].update(record["metrics"])
            for key, points in record["history"].items():
                # Different training coordinate systems must remain distinct.
                for point in points:
                    label = key + "@" + point["axis"]
                    item["history"].setdefault(label,{})[point["step"]] = point
        history = {}
        for label, by_step in item["history"].items():
            key, _axis = label.rsplit("@",1)
            plain = sum(k.startswith(key + "@") for k in item["history"]) == 1
            points = [v for _,v in sorted(by_step.items())]
            reduced = sample(points)
            history[key if plain else label] = reduced
            item["truncated"] |= len(reduced) != len(points)
        item["history"] = history
        rows.append(item)
    return rows


def scan_root(rule, excluded_roots, cache, denied=None):
    denied = denied if denied is not None else set()
    max_depth = rule.get("max_depth", MAX_DEPTH)
    max_directories = rule.get("max_directories", MAX_DIRECTORIES)
    counts = {k:0 for k in ("directories","matched_files","parsed_files","cached_files","read_errors","changing_files",
                             "invalid_files","oversize_files","limited_files","truncated_directories")}
    files = defaultdict(list)
    try:
        root_fd = open_team_root(rule["path"])
    except (PermissionError, NotADirectoryError):
        denied.add(scope_token('dir','.'))
        counts['read_errors'] = 1
        return "unreadable", counts, []
    except OSError:
        counts["read_errors"] = 1
        return "unreadable", counts, []
    try:
        def error(_exc):
            counts["read_errors"] += 1
        for base, children, names, fd in os.fwalk(".",onerror=error,follow_symlinks=False,dir_fd=root_fd):
            rel = Path(base)
            if not shared_directory(fd):
                denied.add(scope_token('dir',rel))
                children.clear()
                continue
            visible = []
            for name in children:
                target = rel/name
                permitted = allowed_dir(name) and str(Path(rule["path"])/target) not in excluded_roots
                if permitted:
                    try:
                        sub = os.open(name, os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY, dir_fd=fd)
                        try:
                            permitted = shared_directory(sub)
                        finally:
                            os.close(sub)
                    except OSError:
                        permitted = False
                if permitted:
                    visible.append(name)
                else:
                    denied.add(scope_token('dir',target))
            children[:] = sorted(visible)
            if len(rel.parts) >= max_depth and children:
                children[:] = []
                counts["truncated_directories"] += 1
            if counts["directories"] >= max_directories:
                counts["truncated_directories"] += 1
                break
            counts["directories"] += 1
            targets = sorted(n for n in names if file_role(n))
            if len(targets) > MAX_ENTRIES:
                counts["truncated_directories"] += 1
                targets = targets[:MAX_ENTRIES]
            for name in targets:
                counts["matched_files"] += 1
                try:
                    if not allowed_dir(name):
                        raise PermissionError('受限文件')
                    handle = open_team_file(fd,name)
                    try:
                        record = read_record(handle,name,str(Path(rule["path"])/rel/name),cache,counts)
                    finally:
                        os.close(handle)
                except PermissionError:
                    denied.add(scope_token('file',rel/name))
                    continue
                except OSError:
                    counts["read_errors"] += 1
                    continue
                if record:
                    files[str(rel)].append(record)
    finally:
        os.close(root_fd)
    incomplete = any(counts[k] for k in ("read_errors","invalid_files","changing_files","truncated_directories",
                                           "oversize_files","limited_files"))
    return "partial" if incomplete else "ok", counts, observations(rule,files)


def scan(rules, node, cache_file, snapshot):
    if not NODE_ID.fullmatch(node):
        raise ValueError("Invalid node")
    roots = [r for r in rules if r["node"] == node]
    if not roots:
        raise ValueError("No registered roots on this node")
    paths = {r["path"] for r in roots}
    snapshot = Path(snapshot)
    cache_file = Path(cache_file)
    cache_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (cache_file.parent/(cache_file.name+".lock")).open("a+b") as lock, closing(sqlite3.connect(cache_file)) as cache:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cache.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, signature TEXT, record BLOB)")
        previous = {}
        if snapshot.exists():
            prior = json.loads(snapshot.read_text(encoding="utf-8"))
            if prior.get("node") != node:
                raise ValueError("Snapshot destination already belongs to another node")
            previous = {r["root_id"]:r for r in prior["roots"]}
        reports = []
        for rule in roots:
            denied = set()
            with cache:
                status, counts, rows = scan_root(rule,paths-{rule["path"]},cache,denied)
            obj = encoded(rows)
            fingerprint = digest(obj)
            target = object_file(snapshot,node,rule["root_id"])
            old = previous.get(rule["root_id"], {})
            if fingerprint != old.get('digest') or not target.is_file():
                atomic(target,gzip.compress(obj,compresslevel=3,mtime=0))
            # Keep control metadata in the same private exchange as the observation blobs.
            discarded = encoded(sorted(denied))
            if len(discarded) > 8*1024*1024:
                discarded = encoded([scope_token('dir','.')])
                rows = []
                obj = encoded(rows)
                fingerprint = digest(obj)
                atomic(target,gzip.compress(obj,compresslevel=3,mtime=0))
            scope = scope_file(snapshot,node,rule['root_id'])
            scope_sha = digest(discarded)
            if not scope.is_file() or scope_sha != old.get('scope_sha256'):
                atomic(scope,gzip.compress(discarded,compresslevel=3,mtime=0))
            reports.append({**rule,"digest":fingerprint,"observed_at":utc(),"status":status,
                            "scope_sha256":scope_sha,
                            "observations":len(rows),"counts":counts})
        envelope = {"schema_version":FORMAT_VERSION,"node":node,"observed_at":utc(),"roots":reports}
        atomic(snapshot,encoded(envelope))
        return envelope


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest="command", required=True)
    producer = cmds.add_parser("scan")
    for flag in ("registry","node","cache","out"):
        producer.add_argument("--"+flag, required=True)
    consumer = cmds.add_parser("import")
    for flag in ("config","registry"):
        consumer.add_argument("--"+flag, required=True)
    consumer.add_argument("--snapshot", action="append",required=True)
    args = p.parse_args()
    rules = registry(args.registry)
    if args.command == "scan":
        report = scan(rules,args.node,args.cache,args.out)
        print(json.dumps({"node":args.node,"roots":len(report["roots"]),
                          "observations":sum(r["observations"] for r in report["roots"])}))
    else:
        from .core import load_config
        from .experiment_observations import import_snapshot
        cfg = load_config(args.config)
        errors = []
        for path in args.snapshot:
            try:
                print(json.dumps(import_snapshot(cfg,rules,path)))
            except (OSError,ValueError) as exc:
                errors.append(f"{Path(path).name}: {exc}")
        if errors:
            raise SystemExit("; ".join(errors))


if __name__ == "__main__":
    main()
