"""Compact member-facing resource discovery from one library snapshot and one project-index page."""
import hashlib
import json

try:
    from .platform_mcp_progress import search_terms
    from .platform_mcp_source import REGISTRY_ID, Unavailable
except ImportError:
    from platform_mcp_progress import search_terms
    from platform_mcp_source import REGISTRY_ID, Unavailable


def _text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(_text(v) for v in value if isinstance(v, (str, list)))
    return ""


def matching_assets(rows, kind, query):
    """Mirror the public catalogue's literal AND search or the published topic's alternative terms."""
    alternatives = search_terms(query)
    words = [s.casefold() for s in alternatives] if len(alternatives) > 1 else query.casefold().split()
    hits = {}
    for row in rows:
        if kind and row.get("kind") != kind:
            continue
        card = row.get("card") or {}
        metadata = card.get("metadata") or {}
        status = card.get("storage_review") or {}
        search = [row.get(k) for k in ("id", "title", "summary", "aliases", "use_cases")]
        search.extend((metadata.get("tasks"), status.get("label"), status.get("state")))
        haystack = _text(search).casefold()
        match = any(w in haystack for w in words) if len(alternatives) > 1 else all(w in haystack for w in words)
        if match:
            ident = row.get("id") or row.get("registry_id")
            if not isinstance(ident, str) or not REGISTRY_ID.fullmatch(ident):
                raise Unavailable("匹配条目缺少可用的公开编号。")
            hits.setdefault(ident, row)
    return list(hits.values())


def _call(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def _clip(value, field, clipped, limit=120):
    value = _text(value)
    if len(value) > limit:
        clipped.append(field)
        return value[:limit] + "…"
    return value or None


def _asset_item(row):
    ident = row.get("id") or row["registry_id"]
    card = row.get("card") or {}
    meta = card.get("metadata") or {}
    storage = card.get("storage_review") or {}
    clipped = []
    license_statement = _clip(meta.get("license"), "license", clipped)
    fields = {"version": row.get("version") or meta.get("version"),
              "license": license_statement, "quantity": row.get("count_label") or meta.get("quantity")}
    if row["kind"] == "dataset":
        fields.update(splits=meta.get("splits"), labels=meta.get("labels") or meta.get("annotations"))
    elif row["kind"] == "model":
        fields.update(framework=meta.get("framework") or meta.get("runtime"))
    else:
        fields.update(metric=meta.get("metric"), protocol=meta.get("protocol") or meta.get("splits"))
    item = {"id": ident, "title": _clip(row.get("title"), "title", clipped),
            "source": row.get("source"), "summary": _clip(row.get("summary"), "summary", clipped),
            "version": _clip(fields["version"], "version", clipped),
            "license": {"status": "recorded" if license_statement else "unrecorded", "statement": license_statement},
            "quantity": _clip(fields["quantity"], "quantity", clipped),
            "storage_state": storage.get("state"), "observed_at": row.get("observed_at"),
            "missing_fields": [key for key, value in fields.items() if not _text(value)],
            "detail": _call("asset_catalog", asset_id=ident)}
    if clipped:
        item["clipped_fields"] = clipped
    return item


def _coverage(query, total, items, revision, follow):
    truncated = len(items) < total
    return {"query": query, "status": "ok" if total else "empty", "total": total, "truncated": truncated,
            "revision": revision, "items": items, "next": follow if truncated else None}


def _unavailable(query):
    return {"query": query, "status": "unavailable", "total": None, "truncated": None,
            "revision": None, "items": [], "next": None}


def build(source, project_context, queries, limit):
    reads, issues, coverage = [], [], {}
    try:
        raw, origin = source.get("library")
        rows = raw.get("items")
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise Unavailable("公共资源目录没有提供有效条目列表。")
        reads.append(origin)
    except (Unavailable, OSError):
        rows = None
        reads.append({"key": "library", "path": "/api/platform/library", "status": "failed"})
        issues.append({"source": "/api/platform/library", "message": "未取得公共资源目录。"})
    for kind in ("dataset", "model", "bench"):
        query = queries[kind]
        coverage[kind] = _unavailable(query)
        if rows is None:
            continue
        try:
            matches = matching_assets(rows, kind, query)
            ids = [r.get("id") or r["registry_id"] for r in matches]
            revision = hashlib.sha256(json.dumps(ids, ensure_ascii=False).encode()).hexdigest()
            coverage[kind] = _coverage(query, len(matches), [_asset_item(r) for r in matches[:limit]], revision,
                    _call("asset_catalog", kind=kind, query=query, offset=limit, limit=limit))
        except (Unavailable, AttributeError, TypeError, KeyError):
            issues.append({"source": "/api/platform/library", "kind": kind, "message": "该库的公开摘要字段不完整。"})

    query = queries["project"]
    try:
        page = project_context(query=query, offset=0, limit=limit)
        data = page["data"]
        total, projects = data["count"], data["projects"]
        if (type(total) is not int or total < 0 or not isinstance(projects, list)
                or len(projects) != min(limit, total) or not isinstance(data.get("revision"), str)):
            raise ValueError
        items = []
        for p in projects:
            ident = p["id"]
            if not isinstance(ident, str) or not REGISTRY_ID.fullmatch(ident):
                raise ValueError
            clipped = []
            items.append({"id": ident, "title": _clip(p.get("name"), "title", clipped),
                          "source": p.get("basis"), "stage": _clip(p.get("stage"), "stage", clipped),
                          "as_of": p.get("as_of"), "matched_fields": p.get("matched_fields", []),
                          "missing_fields": [] if p.get("stage") else ["stage"],
                          **({"clipped_fields": clipped} if clipped else {}),
                          "detail": _call("project_context", project_id=ident, limit=3)})
        coverage["project"] = _coverage(query, total, items, data["revision"],
                _call("project_context", query=query, offset=limit, limit=limit))
        reads.extend(page["reads"])
    except (Unavailable, OSError, KeyError, TypeError, ValueError):
        coverage["project"] = _unavailable(query)
        path = "/api/team/project-cards/context-index"
        reads.append({"key": "project_index", "path": path, "status": "failed"})
        issues.append({"source": path, "message": "未取得可验证的团队项目目录页。"})
    return coverage, reads, issues
