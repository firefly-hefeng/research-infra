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

from .team_access import shared_directory, team_name, team_readable


SKIP_DIRS = {".git", ".hg", ".svn", "__pycache__", "node_modules", "site-packages", ".venv",
             "venv", ".cache", ".ssh", ".gnupg", ".aws", "checkpoints", "weights", "raw",
             "recordings", "predictions", "samples", "participants", "patients", "subjects",
             "envs", "conda_pkgs", "conda-meta", "vendor", "vendor_tools", "dist-packages",
             "python_packages", "overlay", "_external", "private"}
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
                    r"消融|训练|验证|划分|数据集|置信|结果|独立|样本量|队列|平衡准确率|"
                    r"(?<![A-Za-z])BA(?![A-Za-z])", re.I)
RESEARCH_CONTEXT = re.compile(
    r"项目背景|研究背景|研究问题|研究目标|研究目的|项目目标|研究动机|旨在|用于|希望|"
    r"解决.{0,32}问题|(?:项目|研究|模型|方法).{0,24}(?:目标|目的|面向)|"
    r"\b(?:objective|motivation|research question|problem statement)\b|"
    r"\bwe (?:aim|study|investigate|propose)\b", re.I)
PRIVATE_PART = re.compile(
    r"(?:^|[-_. ])(?:private|personal|restricted|sensitive|backups?|bak|credentials?|secrets?|"
    r"checkpoints?|(?:agent|codex|claude|cursor|kimi)[-_ ]?(?:cache|sessions?|state|history)|"
    r"chat[-_ ]?(?:history|logs?|sessions?)|conversations?|rollouts?)(?:$|[-_. ])|"
    r"备份|私有|私人|个人缓存|个人对话|受限|保密|凭据", re.I)
FILTER_VERSION = 3


def protected_name(name):
    return not team_name(name) or bool(PRIVATE_PART.search(name) or SENSITIVE.search(name))

DEFAULT_PREFIXES = ("/data/users/", "/data/share/", "/data/rmp/research-progress/data/")


def utc(timestamp=None):
    if timestamp is None:
        return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).isoformat(timespec="seconds")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(stream):
    sha = hashlib.sha256()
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
    if ".." in candidate.parts or any(protected_name(part) for part in candidate.parts[1:]):
        raise ValueError("受限目录不采集")
    if candidate.resolve() != candidate:
        raise ValueError("扫描根目录不能是软链接")
    root = candidate.resolve()
    allowed = [Path(p).resolve() for p in prefixes]
    if not any(root == parent or parent in root.parents for parent in allowed):
        raise ValueError("扫描根目录不在允许范围内")
    if not root.is_dir():
        raise ValueError("扫描根目录不是可用目录")
    # Anchor descent to opened directories, including every component of the registered path.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root.anchor, flags)
    try:
        production = any(root == Path(p) or Path(p) in root.parents for p in DEFAULT_PREFIXES)
        current = Path(root.anchor)
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            current /= part
            if production and not team_readable(os.fstat(fd), fd, 1):
                raise ValueError("项目路径祖先未对团队开放")
            if any(current == boundary or boundary in current.parents for boundary in allowed):
                try:
                    os.stat("sounex-project.json", dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    if not shared_directory(fd):
                        raise ValueError("项目路径声明受限")
        if not shared_directory(fd):
            raise ValueError("目录不具备实验室成员读取权限")
        return root, fd
    except BaseException:
        os.close(fd)
        raise


def visible_directories(root, root_fd):
    try:
        for relative, dirs, names, directory_fd in os.fwalk(".", dir_fd=root_fd, follow_symlinks=False):
            if not shared_directory(directory_fd):
                dirs[:] = []
                continue
            visible = []
            for name in dirs:
                if name.lower() in SKIP_DIRS or protected_name(name):
                    continue
                try:
                    info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) and team_readable(info, f"/proc/self/fd/{directory_fd}/{name}", 5):
                        visible.append(name)
                except OSError:
                    continue
            dirs[:] = sorted(visible, key=lambda name: source_priority(os.path.join(relative, name)))
            yield os.path.normpath(os.path.join(str(root), relative)), names, dirs, directory_fd
    finally:
        os.close(root_fd)


def safe_text(raw, limit):
    text = raw.decode("utf-8-sig", "replace")
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if len(stripped) > 500 or SENSITIVE.search(stripped):
            continue
        if METRIC.search(stripped) or RESEARCH_CONTEXT.search(stripped) or stripped.startswith(("#", "实验", "结果")):
            lines.append(f"{number}: {stripped}")
        if len(lines) >= 200 or sum(len(x) for x in lines) >= limit:
            break
    return "\n".join(lines)[:limit]


def source_priority(relative):
    """Prefer project accounts and aggregate measurements over incidental run receipts."""
    parts = PurePosixPath(relative.replace("\\", "/")).parts
    name = parts[-1].lower()
    depth = len(parts) - 1
    if name.startswith("readme") and depth == 0:
        category = 0
    elif re.search(r"aggregate|metrics?|evaluation|benchmark|comparison|ablation", name):
        category = 1
    elif name.startswith("readme") or re.search(r"protocol|research|report", name):
        category = 2
    elif re.search(r"summary|results?|training", name):
        category = 3
    else:
        category = 4
    # A high-volume per-invocation summary is not a project evaluation, even
    # when its filename happens to contain "result" or "summary".
    if any(part.lower() in {"runs", "receipts", "runtime_rehydration", "transfer"} for part in parts):
        category += 6
    return category, depth, relative.casefold()


def keep_source(row, item, root, limit):
    """Keep a bounded best-source set, so filesystem traversal cannot crowd it out."""
    if limit <= 0:
        row["sources_skipped"] = row.get("sources_skipped", 0) + 1
        return
    score = lambda source: source_priority(os.path.relpath(source["path"], root))
    if len(row["sources"]) < limit:
        row["sources"].append(item)
        return
    row["sources_skipped"] = row.get("sources_skipped", 0) + 1
    worst = max(range(len(row["sources"])), key=lambda index: score(row["sources"][index]))
    if score(item) < score(row["sources"][worst]):
        row["sources"][worst] = item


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


def atomic_gzip_stream(path, metadata, checkpoints):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=4, mtime=0) as packed:
                packed.write(json.dumps({"host": metadata["host"], "started_at": metadata["started_at"],
                                         "roots": []}, ensure_ascii=False, separators=(",", ":"))[:-2].encode())
                first = True
                for checkpoint in checkpoints:
                    row = json.loads(gzip.decompress(checkpoint.read_bytes()))
                    packed.write(b"" if first else b",")
                    packed.write(json.dumps(row, ensure_ascii=False, allow_nan=False,
                                            separators=(",", ":")).encode())
                    first = False
                packed.write(b'],"coverage":')
                packed.write(json.dumps(metadata["coverage"], ensure_ascii=False, allow_nan=False,
                                        separators=(",", ":")).encode())
                packed.write(b',"ended_at":')
                packed.write(json.dumps(metadata["ended_at"], separators=(",", ":")).encode())
                packed.write(b"}")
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
    max_metadata_per_root = int(registry.get("max_metadata_per_root", 2000))
    max_sources_per_root = int(registry.get("max_sources_per_root", 200))
    started = utc()
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(cache_path))
    connection.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha256 TEXT)").close()
    output = Path(output)
    # Both nodes publish to the same NFS directory. A different registry, node or output
    # must never resume or remove another scanner's state.
    scope = digest(json.dumps([FILTER_VERSION, node, str(output.resolve()), registry],
                              ensure_ascii=False, sort_keys=True).encode())[:32]
    checkpoint_dir = Path(registry.get("checkpoint_dir", str(output.parent / "checkpoints"))) / scope
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    in_progress = checkpoint_dir / ".scan-in-progress"
    resume = in_progress.exists()
    cycle = in_progress.read_text(encoding="utf-8") if resume else os.urandom(16).hex() + "\n"
    if not resume:
        in_progress.write_text(cycle, encoding="utf-8")
    checkpoints, seen, source_count = [], 0, 0
    for index, spec in enumerate(registry.get("roots", [])):
        checkpoint = checkpoint_dir / (f"{index:04d}-" + digest((spec["project_id"] + spec["path"]).encode())[:16] + ".json.gz")
        completed = checkpoint.with_suffix(".done")
        if resume and checkpoint.is_file() and completed.is_file() and completed.read_text(encoding="utf-8") == cycle:
            previous = json.loads(gzip.decompress(checkpoint.read_bytes()))
            seen = max(seen, previous.get("coverage", {}).get("files_seen", 0))
            source_count += len(previous.get("sources", []))
            checkpoints.append(checkpoint)
            continue
        if completed.exists():
            completed.unlink()
        if checkpoint.exists():
            checkpoint.unlink()
        project = spec["project_id"]
        row = {"project_id": project, "root": spec["path"], "files": [], "sources": [], "errors": []}
        try:
            root, root_fd = safe_root(spec, prefixes)
        except (ValueError, OSError) as exc:
            row.update(status="rejected", error_type=type(exc).__name__)
            atomic_gzip(checkpoint, row)
            completed.write_text(cycle, encoding="utf-8")
            checkpoints.append(checkpoint)
            continue
        row["status"] = "scanned"
        audience = spec.get("audience", "private")
        for directory, names, dirs, directory_fd in visible_directories(root, root_fd):
            for name in sorted(names, key=source_priority):
                seen += 1
                if seen > max_files:
                    row["status"] = "partial"
                    row["errors"].append("file_budget")
                    dirs[:] = []
                    break
                extension = Path(name).suffix.lower()
                relative = os.path.relpath(os.path.join(directory, name), root)
                if extension not in EXTENSIONS or protected_name(name):
                    continue
                path = os.path.join(directory, name)
                try:
                    info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
                    with os.fdopen(fd, "rb") as stream:
                        info = os.fstat(fd)
                        if not stat.S_ISREG(info.st_mode) or not team_readable(info, fd, 4):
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
                            signature = file_digest(stream)
                            connection.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                                               (key, info.st_mtime_ns, info.st_size, signature)).close()
                        item = {"path": relative, "size": info.st_size, "mtime_utc": utc(info.st_mtime), "sha256": signature}
                        if len(row["files"]) < max_metadata_per_root:
                            row["files"].append(item)
                        else:
                            row["metadata_skipped"] = row.get("metadata_skipped", 0) + 1
                        if (audience != "team" or info.st_size > max_file_bytes or
                                (not HINT.search(relative) and extension not in {".md", ".json", ".csv", ".tsv"})):
                            continue
                        stream.seek(0)
                        raw = stream.read(max_file_bytes + 1)
                    if extension in TEXT_EXTENSIONS:
                        text = safe_text(raw, max_text_bytes)
                    elif extension in {".csv", ".tsv"}:
                        text = table_text(raw, extension, max_text_bytes)
                    else:
                        continue
                    if text:
                        signature = digest(raw)
                        keep_source(row, {"id": source_id(node, str(path), signature), "host": node,
                                          "path": str(path), "locator": "聚合指标与团队文本摘录",
                                          "sha256": signature, "date": utc(info.st_mtime),
                                          "date_type": "源文件修改日（UTC）", "status": "verified", "text": text},
                                    root, max_sources_per_root)
                except OSError as exc:
                    row["status"] = "partial"
                    if len(row["errors"]) < 32:
                        row["errors"].append(type(exc).__name__)
        connection.commit()
        row["sources"].sort(key=lambda source: source_priority(os.path.relpath(source["path"], root)))
        row["coverage"] = {"files_seen": seen}
        source_count += len(row["sources"])
        atomic_gzip(checkpoint, row)
        completed.write_text(cycle, encoding="utf-8")
        checkpoints.append(checkpoint)
    connection.close()
    metadata = {"host": node, "started_at": started, "ended_at": utc(),
                "coverage": {"visibility_filter_version": FILTER_VERSION, "max_files": max_files, "max_file_bytes": max_file_bytes,
                             "max_text_bytes": max_text_bytes, "max_metadata_per_root": max_metadata_per_root,
                             "max_sources_per_root": max_sources_per_root,
                             "files_seen": seen, "source_count": source_count}}
    atomic_gzip_stream(output, metadata, checkpoints)
    in_progress.unlink()
    if seen <= 10000:
        roots = [json.loads(gzip.decompress(path.read_bytes())) for path in checkpoints]
    else:
        roots = [{"project_id": spec["project_id"], "root": spec["path"], "checkpoint": str(checkpoints[index])}
                 for index, spec in enumerate(registry.get("roots", []))]
    return {"host": node, "roots": roots, "coverage": metadata["coverage"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    command = sub.add_parser("scan")
    for name in ("registry", "node", "cache", "out"):
        command.add_argument("--" + name, required=True)
    args = parser.parse_args()
    if args.command != "scan":
        parser.error("请指定 scan 子命令")
    result = scan(args.registry, args.node, args.cache, args.out)
    print(json.dumps({"host": result["host"], "roots": len(result["roots"]),
                      "sources": result["coverage"]["source_count"]}, ensure_ascii=False))
