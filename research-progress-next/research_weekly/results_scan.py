"""Bounded, read-only scans of explicitly registered research result directories."""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import tempfile


SKIP_DIRS = {".git", ".hg", ".svn", "__pycache__", "node_modules", "site-packages", ".venv",
             "venv", ".cache", ".ssh", ".gnupg", ".aws", "checkpoints", "weights", "raw",
             "recordings", "predictions", "samples", "participants", "patients", "subjects"}
EXTENSIONS = {".md", ".rst", ".txt", ".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".csv",
              ".tsv", ".log", ".pdf", ".docx", ".pptx", ".html", ".ipynb", ".png", ".jpg",
              ".jpeg", ".svg", ".webp", ".tif", ".tiff"}
TEXT_EXTENSIONS = {".md", ".rst", ".txt", ".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".log"}
HINT = re.compile(r"result|metric|score|summary|aggregate|experiment|report|evaluation|benchmark|"
                  r"comparison|ablation|protocol|training|config|manifest|readme|acceptance|"
                  r"结果|实验|指标|对比|统计|总结|验证|复现", re.I)
SENSITIVE = re.compile(r"credential|token\.json|\.env|private[_-]?key|password|secret|"
                       r"individual|participant|patient|subject|transcript|身份证|病例|患者|逐字稿", re.I)
METRIC = re.compile(r"metric|score|dataset|split|model|protocol|baseline|seed|confidence|mean|std|"
                    r"auc|accuracy|macro|micro|f1|mae|rmse|uar|pearson|spearman|sensitivity|"
                    r"specificity|error|loss|epoch|step|recall|precision|版本|指标|准确|评估|基线|"
                    r"消融|训练|验证|划分|数据集|置信|结果|独立|样本量|队列", re.I)
DEFAULT_PREFIXES = ("/data/users/", "/data/share/", "/data/rmp/research-progress/data/")


def utc(timestamp=None):
    if timestamp is None:
        return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat(timespec="seconds")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    sha = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def source_id(host, path, signature):
    return "scan-" + host + "-" + digest(path.encode())[:10] + "-" + signature[:12]


def safe_root(spec, prefixes):
    raw = spec.get("path", "")
    if not isinstance(raw, str) or not raw.startswith("/") and not re.match(r"^[A-Za-z]:[\\/]", raw):
        raise ValueError("扫描根目录必须是绝对路径")
    candidate = Path(raw)
    if candidate.is_symlink():
        raise ValueError("扫描根目录不能是软链接")
    root = candidate.resolve()
    allowed = [Path(p).resolve() for p in prefixes]
    if not any(root == parent or parent in root.parents for parent in allowed):
        raise ValueError("扫描根目录不在允许范围内")
    if not root.is_dir():
        raise ValueError("扫描根目录不是可用目录")
    return root


def safe_text(raw, limit):
    text = raw.decode("utf-8-sig", "replace")
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if len(stripped) > 500 or SENSITIVE.search(stripped):
            continue
        if METRIC.search(stripped) or stripped.startswith(("#", "实验", "结果")):
            lines.append(f"{number}: {stripped}")
        if len(lines) >= 200 or sum(len(x) for x in lines) >= limit:
            break
    return "\n".join(lines)[:limit]


def table_text(raw, extension, limit):
    text = raw.decode("utf-8-sig", "replace")
    delimiter = "\t" if extension == ".tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header = next(reader, [])
    if not header or len(header) > 70 or any(SENSITIVE.search(x) for x in header):
        return ""
    if not any(METRIC.search(x) for x in header):
        return ""
    rows = [",".join(header)]
    for index, row in enumerate(reader):
        if index >= 50:
            break
        if any(len(x) > 160 or SENSITIVE.search(x) for x in row):
            continue
        rows.append(",".join(row))
    return "\n".join(rows)[:limit]


def atomic_gzip(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=4, mtime=0) as packed:
                packed.write(json.dumps(data, ensure_ascii=False, allow_nan=False,
                                        separators=(",", ":")).encode())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def scan(registry_path, node, cache_path, output):
    registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    prefixes = registry.get("allowed_prefixes", list(DEFAULT_PREFIXES))
    max_files = int(registry.get("max_files", 200000))
    max_file_bytes = int(registry.get("max_file_bytes", 2 * 1024 * 1024))
    max_text_bytes = int(registry.get("max_text_bytes", 20000))
    started = utc()
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(cache_path)
    connection.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha256 TEXT)").close()
    snapshot = {"host": node, "started_at": started, "roots": [], "coverage": {
        "max_files": max_files, "max_file_bytes": max_file_bytes, "max_text_bytes": max_text_bytes}}
    seen = 0
    try:
        for spec in registry.get("roots", []):
            project = spec["project_id"]
            row = {"project_id": project, "root": spec["path"], "files": [], "sources": [], "errors": []}
            snapshot["roots"].append(row)
            try:
                root = safe_root(spec, prefixes)
            except (ValueError, OSError) as exc:
                row.update(status="rejected", error_type=type(exc).__name__)
                continue
            row["status"] = "scanned"
            audience = spec.get("audience", "private")
            for directory, dirs, names in os.walk(root, followlinks=False):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and
                           not os.path.islink(os.path.join(directory, d))]
                for name in names:
                    seen += 1
                    if seen > max_files:
                        row["status"] = "partial"
                        row["errors"].append("file_budget")
                        dirs[:] = []
                        break
                    extension = Path(name).suffix.lower()
                    relative = os.path.relpath(os.path.join(directory, name), root)
                    if extension not in EXTENSIONS or name.startswith(".") or SENSITIVE.search(relative):
                        continue
                    path = os.path.join(directory, name)
                    try:
                        info = os.lstat(path)
                        if not stat.S_ISREG(info.st_mode):
                            continue
                        key = str(path)
                        cursor = connection.execute("SELECT mtime_ns,size,sha256 FROM files WHERE path=?", (key,))
                        try:
                            cached = cursor.fetchone()
                        finally:
                            cursor.close()
                        if cached and cached[:2] == (info.st_mtime_ns, info.st_size):
                            signature = cached[2]
                        else:
                            signature = file_digest(path)
                            connection.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                                               (key, info.st_mtime_ns, info.st_size, signature)).close()
                        item = {"path": relative, "size": info.st_size, "mtime_utc": utc(info.st_mtime), "sha256": signature}
                        row["files"].append(item)
                        if (audience != "team" or info.st_size > max_file_bytes or
                                (not HINT.search(relative) and extension not in {".md", ".json", ".csv", ".tsv"})):
                            continue
                        with open(path, "rb") as stream:
                            raw = stream.read(max_file_bytes + 1)
                        if extension in TEXT_EXTENSIONS:
                            text = safe_text(raw, max_text_bytes)
                        elif extension in {".csv", ".tsv"}:
                            text = table_text(raw, extension, max_text_bytes)
                        else:
                            continue
                        if text:
                            signature = digest(raw)
                            row["sources"].append({"id": source_id(node, str(path), signature), "host": node,
                                                   "path": str(path), "locator": "聚合指标与团队文本摘录",
                                                   "sha256": signature, "date": utc(info.st_mtime),
                                                   "date_type": "源文件修改日（UTC）", "status": "verified", "text": text})
                    except OSError as exc:
                        row["status"] = "partial"
                        if len(row["errors"]) < 32:
                            row["errors"].append(type(exc).__name__)
        connection.commit()
    finally:
        connection.close()
    snapshot["ended_at"] = utc()
    snapshot["coverage"].update(files_seen=seen, source_count=sum(len(r["sources"]) for r in snapshot["roots"]))
    atomic_gzip(Path(output), snapshot)
    return snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("scan")
    for name in ("registry", "node", "cache", "out"):
        command.add_argument("--" + name, required=True)
    args = parser.parse_args()
    result = scan(args.registry, args.node, args.cache, args.out)
    print(json.dumps({"host": result["host"], "roots": len(result["roots"]),
                      "sources": result["coverage"]["source_count"]}, ensure_ascii=False))
