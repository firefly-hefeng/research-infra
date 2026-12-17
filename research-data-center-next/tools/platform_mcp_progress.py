"""Progress projections for the platform MCP, without a stdio entry point."""
import re

try:
    from .platform_mcp_source import PATHS, Unavailable
except ImportError:
    from platform_mcp_source import PATHS, Unavailable


def selected(row, keys):
    return {k: row[k] for k in keys.split() if k in row}


def search_terms(query):
    # Topic discovery only. A mention identifies a candidate, never a diagnosis or a validated task.
    terms = ('抑郁', '忧郁', '抑鬱', '憂鬱', 'depression', 'depressive', 'MDD')
    aliases = {'抑郁症', '忧郁症', '抑鬱症', '憂鬱症', '重性抑郁障碍', '重性抑鬱障礙', 'major depressive disorder'}
    return terms if query.casefold() in aliases.union(s.casefold() for s in terms) else (query,)


def topic_candidates(items, query):
    terms = [s.casefold() for s in search_terms(query)]
    return [r for r in items if any(t in str(r.get(k) or '').casefold()
                                    for k in ('id', 'name', 'title', 'question', 'summary') for t in terms)]


def options(items):
    return {'found': bool(items), 'match_mode': 'candidates',
            'candidates': [selected(r, 'id name title registered_direction_id') for r in items]}


def rows(doc, key):
    items = doc.get(key)
    if not isinstance(items, list) or not all(isinstance(r, dict) for r in items):
        raise Unavailable("来源缺少可识别的记录列表。")
    return items


def manual_framework(raw, *, include_project_members=False):
    """Expose the ordered grouping and project identities, without copying private project fields."""
    if raw.get("state") != "ready":
        raise Unavailable("人工分类尚未同步或快照无效，本次不能据此归类。")

    def labels(row, keys):
        if any(not isinstance(row.get(key), str) for key in keys):
            raise Unavailable("人工分类的名称或编号无效。")
        return {key: row[key] for key in keys}

    sections = [labels(s, ("id", "label")) for s in rows(raw, "sections")]
    levels = []
    for entry in rows(raw, "levels"):
        level = labels(entry, ("id", "label"))
        level["projects"] = []
        for project in rows(entry, "projects"):
            item = labels(project, ("id", "name", "section_id"))
            if include_project_members:
                # Only the formal roster from this same snapshot can support experiment binding.
                members = project.get("members")
                if isinstance(members, list) and all(isinstance(m, str) for m in members):
                    item["members"] = list(members)
                if isinstance(project.get("stage"), str):
                    item["stage"] = project["stage"]
                record_id = project.get("record_id")
                if isinstance(record_id, str) and re.fullmatch(r"rec[A-Za-z0-9]{1,64}", record_id):
                    item["record_id"] = record_id
            level["projects"].append(item)
        levels.append(level)
    header = labels(raw, ("state", "view_name", "revision", "observed_at"))
    return {**header, "levels": levels, "sections": sections}


def match(items, query):
    needle = query.strip().casefold()
    exact = [r for r in items if needle == str(r.get("id") or "").casefold()]
    names = exact or [r for r in items if needle in {str(r.get("title") or "").casefold(), str(r.get("name") or "").casefold()}]
    if len(names) > 1:
        raise Unavailable("同名记录有多条，请使用列表中的稳定 ID。")
    return next(iter(names), None)


def evidence(row, doc, fields, limit):
    if not isinstance(row, dict):
        raise Unavailable("来源缺少相应的进展栏目。")
    columns, counts, ids = {}, {}, set()
    for k in fields:
        if k not in row:
            continue
        claims = rows(row, k)
        counts[k] = len(claims)
        columns[k] = []
        for claim in claims[:limit]:
            item = selected(claim, "text text_withheld text_redacted basis source_ids")
            refs = [selected(ref, "source_id quote quote_withheld quote_excerpt") for ref in (claim.get("evidence") or [])]
            item["evidence"] = refs
            ids.update(item.get("source_ids") or [])
            ids.update(ref.get("source_id") for ref in refs)
            columns[k].append(item)
    if not counts:
        raise Unavailable("此版本没有提供可读取的进展栏目。")
    refs = [selected(r, "id kind title date week member_id url original_url sha256") for r in rows(doc, "sources") if r.get("id") in ids]
    return {"claims": columns, "available_counts": counts, "sources": refs}


class ProgressTools:
    def __init__(self, source):
        self.source = source

    def query(self, scope, query="", limit=2, *, include_project_members=False):
        if not isinstance(query, str) or len(query) > 180 or not 1 <= limit <= 8:
            raise ValueError("查询最长 180 字，每栏可读取 1 至 8 条。")
        query = query.strip()
        result, issues = {}, []
        if scope == 'member' and query and query.isascii() and not query.startswith(('m_', 'linux-')):
            try:
                idx, origin = self.source.get('project_index', query={'q': query, 'limit': 1})
                resolved = idx.get('resolved_member') or {}
                if resolved.get('id'):
                    query = resolved['id']
                    result['member_resolution'] = {'source': origin, **selected(resolved, 'id name')}
            except (Unavailable, OSError):
                issues.append({'source': PATHS['project_index'], 'message': '账号归属索引未取得，仍按输入值查询进展。'})

        def read(key, project):
            try:
                source, origin = self.source.get(key)
                if source.get("audience", "team") != "team":
                    raise Unavailable("此来源不属于团队成员共读范围。")
                data = project(source)
                result[key] = {"source": origin, **data}
            except (Unavailable, OSError, KeyError, TypeError, ValueError) as exc:
                msg = str(exc) if isinstance(exc, Unavailable) else "读取失败或结构不兼容。"
                issues.append({"source": PATHS[key], "message": msg})

        def member_roster(raw):
            people = rows(raw, "members")
            if any(not isinstance(m.get(k), str) or not m[k].strip() for m in people for k in ("id", "name")):
                raise Unavailable("成员名册中缺少有效姓名或编号。")
            return {"members": [selected(m, "id name") for m in people]}

        def digest(raw):
            document = raw.get("document")
            status = selected(raw.get("status") or {}, "state")
            if not isinstance(document, dict):
                raise Unavailable("共享进度汇总尚未提供可读版本（状态 " + str(status.get("state", "unknown")) + "）。")
            out = {**selected(document, "period revision generated_at counts"), "refresh": status}
            if scope == "team":
                if document.get("research_brief"):
                    out["research_brief"] = evidence(document["research_brief"], document,
                            tuple(document["research_brief"]), limit)
                out.update(evidence(document.get("team"), document, ("done", "results", "blockers", "next"), limit))
            else:
                records = rows(document, "members" if scope == "member" else "directions")
                if query:
                    entry = match(records, query)
                    out["found"] = entry is not None
                    if entry is None and scope == 'direction':
                        out.update(options(topic_candidates(records, query)))
                    if entry:
                        out["record"] = {**selected(entry, "id name title report_count last_report_at"),
                                         **evidence(entry, document, ("done", "results", "blockers", "next"), limit)}
                else:
                    out["items"] = [selected(r, "id name title report_count last_report_at") for r in records]
            return out

        def review(raw):
            out = selected(raw, "edition version generated_at source_window")
            if scope == "team":
                return {**out, **evidence(raw.get("lab"), raw, ("progress", "result", "limit", "next"), limit)}
            if scope == "member":
                members = rows(raw, "members")
                if not query:
                    return {**out, "items": [selected(m, "id name") for m in members]}
                entry = match(members, query)
                return {**out, "found": entry is not None,
                        **({"record": {**selected(entry, "id name"), **evidence(entry, raw, ("progress", "result", "limit", "next"), limit)}} if entry else {})}
            topics = rows(raw, "topics")
            # Review topic titles and registered direction titles may differ; preserve explicit IDs only.
            did = result.get("directions", {}).get("record", {}).get("id") or result.get("digest", {}).get("record", {}).get("id") or query
            linked = [t for t in topics if t.get("direction_id") == did] if query else topics
            return {**out, "topics": [{**selected(t, "key title direction_id"),
                                      **(evidence(t, raw, ("progress", "result", "limit", "next"), limit) if query else {})} for t in linked]}

        def directory(raw):
            items = rows(raw, "items")
            if not query:
                return {"items": [selected(r, "id title lead updated_at") for r in items], "unavailable": raw.get("unavailable", [])}
            item = match(items, query)
            if item is None:
                return {**options(topic_candidates(items, query)), "unavailable": raw.get("unavailable", [])}
            return {"found": bool(item), **({"record": selected(item, "id title question progress next lead updated_at evidence")} if item else {}),
                    "unavailable": raw.get("unavailable", [])}

        def methods(raw):
            edition = selected(raw, "schema_version status as_of")
            if raw.get("status") == "not_published":
                raise Unavailable("方向方法目录尚未发布。")
            items = rows(raw, "directions")
            if not query:
                return {**edition, "items": [{**selected(r, "id kind title summary registered_direction_id"),
                                   "method_count": len(rows(r, "methods"))} for r in items]}
            current = match(items, query)
            matches = [current] if current else [r for r in items if r.get("registered_direction_id") == query]
            if not matches:
                return {**edition, **options(topic_candidates(items, query)), 'directions': [], 'sources': []}
            records, used = [], set()
            for entry in matches:
                row = selected(entry, "id kind title question summary registered_direction_id owner contributors verification_contacts next_step next_step_basis source_ids")
                used.update(row.get("source_ids") or [])
                for person in [row.get("owner") or {}, *row.get("contributors", []), *row.get("verification_contacts", [])]:
                    if isinstance(person, dict):
                        used.update(person.get("source_ids") or [])
                row["methods"] = []
                for method in rows(entry, "methods"):
                    m = selected(method, "name result metric comparison scope status source_ids")
                    row["methods"].append(m)
                    used.update(m.get("source_ids") or [])
                records.append(row)
            return {**edition, "found": bool(records), "directions": records, "sources": [
                selected(s, "id kind title url quote origin_id member_id fingerprint") for s in rows(raw, "sources") if s.get("id") in used]}

        if scope == "methods":
            read("methods", methods)
        else:
            if scope == "team":
                read("framework", lambda raw: manual_framework(raw, include_project_members=include_project_members))
                if include_project_members:
                    read("member_roster", member_roster)
            if scope == "direction":
                read("directions", directory)
            read("digest", digest)
            read("review", review)
        if not result:
            raise ValueError("；".join(i["source"] + " " + i["message"] for i in issues))
        state = result.get("digest", {}).get("refresh", {}).get("state")
        if state and state != "ready":
            issues.append({"source": PATHS["digest"], "message": f"汇总刷新状态为 {state}；当前文档的日期和版本见返回值。"})
        return {"mode": self.source.mode, "status": "partial" if issues else "ok", "data": result, "issues": issues}
