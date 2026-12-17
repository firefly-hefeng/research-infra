"""The read-only research-platform MCP tools; transport lives in platform_mcp_http."""
import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlencode

try:
    from .platform_mcp_source import (
        EXPERIMENT_ID, PATHS, REGISTRY_ID, NotFound, PlatformSource, Unavailable,
    )
    from .platform_mcp_progress import ProgressTools, search_terms
    from .platform_mcp_brief import build as build_brief, matching_assets
    from .platform_mcp_bundle import build as build_bundle
except ImportError:
    from platform_mcp_source import (
        EXPERIMENT_ID, PATHS, REGISTRY_ID, NotFound, PlatformSource, Unavailable,
    )
    from platform_mcp_progress import ProgressTools, search_terms
    from platform_mcp_brief import build as build_brief, matching_assets
    from platform_mcp_bundle import build as build_bundle


PAPER_ID = re.compile(r"[0-9a-f]{64}", re.ASCII)
TOOL_NAMES = {
    "team_progress", "member_progress", "direction_progress", "direction_methods",
    "platform_overview", "research_brief", "evidence_bundle", "asset_catalog", "project_context", "member_reports", "literature_digest",
    "data_storage", "compute_resources", "workspace_documents", "paper_catalog",
    "paper_graph", "research_experiments",
}


def _query(value, label="查询"):
    if not isinstance(value, str) or len(value) > 180:
        raise ValueError(f"{label}必须是最长 180 字的字符串。")
    return value.strip()


def _limit(value, maximum=50):
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"limit 仅允许 1 至 {maximum}。")
    return value


def _record_path(key, identity="", query=None):
    path = PATHS[key].format(identity=identity)
    if query:
        path += "?" + urlencode(query)
    return path


def _read(origin):
    return {"key": origin["key"], "path": origin["path"], "status": origin["status"]}


def envelope(data, reads, issues=()):
    issues = list(issues)
    return {
        "schema_version": "1.0",
        "mode": "server_loopback",
        "status": "partial" if issues else "ok",
        "data": data,
        "reads": [_read(read) for read in reads],
        "issues": issues,
    }


def _rows(document, key):
    value = document.get(key)
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise Unavailable(f"来源缺少可识别的 {key} 对象列表。")
    return value


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


def _paper_text(paper):
    values = []
    for name in ("card", "bibliography"):
        record = paper.get(name)
        if isinstance(record, dict):
            for key in ("title", "authors", "tags", "summary"):
                values.append(record.get(key))
    insight = paper.get("insight")
    if isinstance(insight, dict):
        values.extend(insight.get(key) for key in ("abstract", "summary"))
    return " ".join(_strings(values)).casefold()


class PlatformTools:
    def __init__(self, source):
        self.source = source
        self.progress = ProgressTools(source)

    def _progress(self, scope, query="", limit=2, *, include_project_members=False):
        result = self.progress.query(scope, query, limit, include_project_members=include_project_members)
        reads = []
        for key, value in result["data"].items():
            origin = value.get("source")
            if isinstance(origin, dict) and {"key", "path", "status"} <= origin.keys():
                reads.append(origin)
        for issue in result["issues"]:
            key = next((key for key, path in PATHS.items() if path == issue.get("source")), "progress")
            reads.append({"key": key, "path": issue.get("source", "unknown"), "status": "failed"})
        return envelope(result["data"], reads, result["issues"])

    def team_progress(self, limit=2, include_project_members=False):
        if not isinstance(include_project_members, bool):
            raise ValueError("include_project_members 须为布尔值。")
        return self._progress("team", "", limit, include_project_members=include_project_members)

    def member_progress(self, member="", limit=2):
        return self._progress("member", member, limit)

    def direction_progress(self, direction="", limit=2):
        return self._progress("direction", direction, limit)

    def direction_methods(self, direction=""):
        return self._progress("methods", direction)

    def _single(self, key, identity="", query=None, missing=False):
        try:
            data, origin = self.source.get(key, identity=identity, query=query)
        except NotFound:
            if not missing:
                raise
            origin = {"key": key, "path": _record_path(key, identity, query), "status": "ok"}
            data = {"found": False}
        else:
            if identity or query:
                data = {**data, "found": True}
        return envelope(data, [origin])

    def platform_overview(self):
        snapshot = self._single("library", query={"view": "summary"})
        snapshot["data"].update({
            "centers": {"assets": "asset_catalog", "projects": "project_context",
                        "reports": "member_reports", "papers": "literature_digest",
                        "compute": "compute_resources"},
            "run_policy": {"document_id": "sounex-run-policy", "tool": "workspace_documents"},
            "intake_documents": {kind: "sounex-intake-" + kind for kind in ("dataset", "model", "bench")},
            "access": "实验室团队共享视图；个人私有目录与受限原件不在查询范围。",
        })
        return snapshot

    def research_brief(self, query, limit=2, dataset_query="", model_query="", bench_query="", project_query=""):
        query = _query(query)
        if not query:
            raise ValueError("请提供从研究目标选取的主题词或资源名称。")
        limit = _limit(limit, 3)
        queries = {kind: _query(value) or query for kind, value in (
            ("dataset", dataset_query), ("model", model_query), ("bench", bench_query), ("project", project_query))}
        coverage, reads, issues = build_brief(self.source, self.project_context, queries, limit)
        return envelope({"query": query, "coverage": coverage}, reads, issues)

    def evidence_bundle(self, kind, ids, sections=None, limit=5):
        data, reads, issues = build_bundle(self.source, kind, ids, sections, limit)
        return envelope(data, reads, issues)

    def asset_catalog(self, kind="", query="", asset_id="", limit=12, offset=0):
        if kind not in ("", "dataset", "model", "bench"):
            raise ValueError("kind 仅允许 dataset、model 或 bench。")
        query = _query(query)
        limit = _limit(limit)
        if type(offset) is not int or offset < 0:
            raise ValueError("offset 须为非负整数。")
        if asset_id:
            if not REGISTRY_ID.fullmatch(asset_id) or query or kind or offset:
                raise ValueError("详情只需目录返回的 asset_id。")
            return self._single("asset", asset_id, missing=True)
        terms = search_terms(query)
        params = {"kind": kind} if kind else {}
        if query and len(terms) == 1:
            params["q"] = query
        raw, origin = self.source.get("library", query=params or None)
        rows = _rows(raw, "items")
        if len(terms) > 1:
            # All aliases must see one edition of the published directory.
            rows = matching_assets(rows, "", query)
        keys = ("id", "kind", "title", "summary", "version", "updated_at", "ledger_sync")
        end = offset + limit
        ids = [row.get("id", row.get("registry_id")) for row in rows]
        revision = hashlib.sha256(json.dumps(ids, ensure_ascii=False).encode()).hexdigest()
        return envelope({"total": len(rows), "offset": offset, "next_offset": end if end < len(rows) else None,
                         **({"search_terms": list(terms)} if len(terms) > 1 else {}),
                         "revision": revision,
                         "items": [{k: r[k] for k in keys if k in r} for r in rows[offset:end]]}, [origin])

    def project_context(self, project_id="", offset=None, limit=None, query=""):
        query = _query(query)
        page_requested = offset is not None or limit is not None
        offset = 0 if offset is None else offset
        if type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError("offset 须为 0 至 100000 的整数。")
        limit = _limit(20 if limit is None else limit)
        if not project_id:
            params = {"offset": offset, "limit": limit} if page_requested else {}
            if query:
                params["q"] = query
                terms = search_terms(query)
                if len(terms) > 1:
                    params["aliases"] = "|".join(terms)
            return self._single("project_index", query=params or None)
        if query:
            raise ValueError("按项目 ID 取详情时无需再传关键词。")
        if not REGISTRY_ID.fullmatch(project_id):
            raise ValueError("请提供项目目录中的项目编号和有效 offset。")
        return self._single("project", project_id, {"offset": offset, "limit": limit}, missing=True)

    def member_reports(self, week, member=""):
        if not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", week) or (member and not REGISTRY_ID.fullmatch(member)):
            raise ValueError("请输入 ISO 周 YYYY-Www 和有效成员编号。")
        dt.date.fromisocalendar(int(week[:4]), int(week[-2:]), 1)
        return self._single("activity", query={"week": week, **({"member": member} if member else {})})

    def literature_digest(self, direction=""):
        if direction not in ("", "psych", "neuro_speech", "representation", "audio_llm", "intervention", "data_review"):
            raise ValueError("该方向不在文献推荐目录中。")
        return self._single("literature_digest", query={"direction": direction} if direction else None)

    def data_storage(self, registry_id=""):
        registry_id = _query(registry_id, "登记 ID")
        if registry_id and not REGISTRY_ID.fullmatch(registry_id):
            raise ValueError("registry_id 仅允许字母、数字、点、下划线和连字符，且最长 180 字。")
        if not registry_id:
            return self._single("library")
        return self._single("registry", registry_id, missing=True)

    def compute_resources(self, view="snapshot", kind="", start=""):
        if view not in {"snapshot", "reports"}:
            raise ValueError("view 仅允许 snapshot 或 reports。")
        if not isinstance(kind, str) or not isinstance(start, str):
            raise ValueError("kind 和 start 必须是字符串。")
        if view == "snapshot":
            if kind or start:
                raise ValueError("服务器快照不接受 kind/start。")
            return self._single("servers")
        if bool(kind) != bool(start):
            raise ValueError("kind/start 必须同时为空或同时提供。")
        if not kind:
            return self._single("reports")
        if kind not in {"week", "month"}:
            raise ValueError("kind 仅允许 week 或 month。")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start, re.ASCII):
            raise ValueError("start 必须为 ISO YYYY-MM-DD 日期。")
        try:
            parsed = dt.date.fromisoformat(start)
        except ValueError as exc:
            raise ValueError("start 必须为真实存在的 ISO 日期。") from exc
        if parsed.isoformat() != start:
            raise ValueError("start 必须为 ISO YYYY-MM-DD 日期。")
        return self._single("reports", query={"kind": kind, "start": start}, missing=True)

    def workspace_documents(self, document_id=""):
        document_id = _query(document_id, "文档 ID")
        if document_id and not REGISTRY_ID.fullmatch(document_id):
            raise ValueError("document_id 仅允许字母、数字、点、下划线和连字符，且最长 180 字。")
        try:
            raw, origin = self.source.get("documents")
        except NotFound:
            raise Unavailable("文档索引尚未发布。") from None
        if not document_id:
            return envelope(raw, [origin])
        item = next((row for row in _rows(raw, "items") if row.get("id") == document_id), None)
        if item is None:
            return envelope({"found": False}, [origin])
        data = {**item, "found": True}
        if str(item.get("source_mode", "")).startswith("feishu_"):
            return envelope(data, [origin])
        reads = [origin]
        issues = []
        try:
            body, body_origin = self.source.read_markdown(item.get("url"))
            data["body"] = body
            reads.append(body_origin)
        except (Unavailable, OSError, ValueError) as exc:
            message = str(exc) if isinstance(exc, Unavailable) else "平台文档正文读取失败。"
            path = item.get("url") if isinstance(item.get("url"), str) else "/docs/invalid"
            reads.append({"key": "document_body", "path": path, "status": "failed"})
            issues.append({"source": path, "message": message})
        return envelope(data, reads, issues)

    def paper_catalog(self, paper_id="", query="", limit=10):
        paper_id = _query(paper_id, "文献 ID")
        query = _query(query)
        limit = _limit(limit)
        if paper_id and not PAPER_ID.fullmatch(paper_id):
            raise ValueError("paper_id 必须为 64 位小写十六进制。")
        if paper_id and query:
            raise ValueError("paper_id 与 query 只能提供一项。")
        raw, origin = self.source.get("catalog")
        papers = _rows(raw, "papers")
        if paper_id:
            matches = [paper for paper in papers if paper.get("id") == paper_id]
        elif query:
            needle = query.casefold()
            matches = [paper for paper in papers if needle in _paper_text(paper)]
        else:
            matches = papers
        data = {**raw, "papers": matches[:limit], "found": bool(matches)}
        return envelope(data, [origin])

    def paper_graph(self, paper_id=""):
        paper_id = _query(paper_id, "文献 ID")
        if paper_id and not PAPER_ID.fullmatch(paper_id):
            raise ValueError("paper_id 必须为 64 位小写十六进制。")
        raw, origin = self.source.get("graph")
        if not paper_id:
            return envelope(raw, [origin])
        nodes, edges = _rows(raw, "nodes"), _rows(raw, "edges")
        related_edges = [edge for edge in edges if paper_id in {edge.get("source"), edge.get("target")}]
        related_ids = {paper_id}
        for edge in related_edges:
            related_ids.update((edge.get("source"), edge.get("target")))
        data = {**raw, "nodes": [node for node in nodes if node.get("id") in related_ids],
                "edges": related_edges}
        reads = [origin]
        issues = []
        paper = None
        try:
            catalog, catalog_origin = self.source.get("catalog")
            reads.append(catalog_origin)
            paper = next((row for row in _rows(catalog, "papers") if row.get("id") == paper_id), None)
        except (Unavailable, OSError, ValueError) as exc:
            reads.append({"key": "catalog", "path": PATHS["catalog"], "status": "failed"})
            message = str(exc) if isinstance(exc, Unavailable) else "文献题录读取失败。"
            issues.append({"source": PATHS["catalog"], "message": message})
        data["paper"] = paper
        data["found"] = paper is not None or any(node.get("id") == paper_id for node in data["nodes"])
        return envelope(data, reads, issues)

    def research_experiments(self, experiment_id=""):
        experiment_id = _query(experiment_id, "实验 ID")
        if experiment_id and not EXPERIMENT_ID.fullmatch(experiment_id):
            raise ValueError("experiment_id 必须为 32 位小写十六进制。")
        if not experiment_id:
            return self._single("experiments")
        return self._single("experiment", experiment_id, missing=True)


def create_server(source=None, **transport_settings):
    from anyio import to_thread
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP(
        "research-platform",
        instructions="所有工具均为团队共享视图的只读查询。先看日期、来源和 issues，再用稳定 ID 查详情；飞书原件、PDF、数据集和权重不由本服务抓取。",
        **transport_settings,
    )
    readonly = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    )
    api = PlatformTools(source or PlatformSource())

    @server.tool(annotations=readonly)
    async def platform_overview() -> dict[str, object]:
        """获取三库数量、三份入库规范和各中心查询入口。"""
        return await to_thread.run_sync(api.platform_overview)

    @server.tool(annotations=readonly)
    async def research_brief(query: str, limit: int = 2, dataset_query: str = "", model_query: str = "",
                             bench_query: str = "", project_query: str = "") -> dict[str, object]:
        """用研究主题词首次查询数据、模型、Bench、项目摘要。可为各库单给关键词；每类1–3条，按返回的稳定ID和调用提示取证。"""
        return await to_thread.run_sync(api.research_brief, query, limit, dataset_query, model_query, bench_query, project_query)

    @server.tool(annotations=readonly)
    async def evidence_bundle(kind: str, ids: list[str], sections: list[str] | None = None, limit: int = 5) -> dict[str, object]:
        """按1–8个资源或项目ID批量取指定分节。kind 取 asset/project；sections 取 overview、specification、locations、evidence、runs。路径须以成员账号实读。"""
        return await to_thread.run_sync(api.evidence_bundle, kind, ids, sections, limit)

    @server.tool(annotations=readonly)
    async def asset_catalog(kind: str = "", query: str = "", asset_id: str = "", limit: int = 12, offset: int = 0) -> dict[str, object]:
        """按类型、关键词分页查三库。按 next_offset 续查，revision 变化时重读。传一个 asset_id 查详情。"""
        return await to_thread.run_sync(api.asset_catalog, kind, query, asset_id, limit, offset)

    @server.tool(annotations=readonly)
    async def project_context(project_id: str = "", offset: int | None = None, limit: int | None = None, query: str = "") -> dict[str, object]:
        """按主题、成员或唯一关联的 Linux 账号分页检索公开项目，以 next_offset 续页。按项目 ID 分页取背景、进展、证据与归档运行。"""
        return await to_thread.run_sync(api.project_context, project_id, offset, limit, query)

    @server.tool(annotations=readonly)
    async def member_reports(week: str, member: str = "") -> dict[str, object]:
        """按北京时间 ISO 周取团队日报和周报。member 取名册中的成员编号。"""
        return await to_thread.run_sync(api.member_reports, week, member)

    @server.tool(annotations=readonly)
    async def literature_digest(direction: str = "") -> dict[str, object]:
        """查看团队文献精选或指定研究方向的近期论文和依据。"""
        return await to_thread.run_sync(api.literature_digest, direction)

    @server.tool(annotations=readonly)
    async def team_progress(limit: int = 2, include_project_members: bool = False) -> dict[str, object]:
        """按人工层级、板块与项目 ID 整理团队进展。limit 为每栏证据条数（1–8）。实验归属核对可用 include_project_members 读取飞书主力人员及记录编号。"""
        return await to_thread.run_sync(api.team_progress, limit, include_project_members)

    @server.tool(annotations=readonly)
    async def member_progress(member: str = "", limit: int = 2) -> dict[str, object]:
        """留空列出成员，或以稳定 ID、完整姓名、已唯一关联的 Linux 账号读取成员进展与证据。"""
        return await to_thread.run_sync(api.member_progress, member, limit)

    @server.tool(annotations=readonly)
    async def direction_progress(direction: str = "", limit: int = 2) -> dict[str, object]:
        """留空列出方向。主题词返回各来源的候选 ID，按稳定 ID 或完整名称读取方向基线与近期进展。"""
        return await to_thread.run_sync(api.direction_progress, direction, limit)

    @server.tool(annotations=readonly)
    async def direction_methods(direction: str = "") -> dict[str, object]:
        """按主题查候选方向 ID，用方向 ID 取方法、指标、对照、适用范围与证据。"""
        return await to_thread.run_sync(api.direction_methods, direction)

    @server.tool(annotations=readonly)
    async def data_storage(registry_id: str = "") -> dict[str, object]:
        """浏览数据与模型公开目录，或按合法登记 ID 读取公开登记对象。"""
        return await to_thread.run_sync(api.data_storage, registry_id)

    @server.tool(annotations=readonly)
    async def compute_resources(view: str = "snapshot", kind: str = "", start: str = "") -> dict[str, object]:
        """读取服务器快照或已保存算力报告；报告 kind/start 必须成对提供。"""
        return await to_thread.run_sync(api.compute_resources, view, kind, start)

    @server.tool(annotations=readonly)
    async def workspace_documents(document_id: str = "") -> dict[str, object]:
        """读取文档目录或指定条目；平台 Markdown 附正文，飞书只保留导读与原链接。"""
        return await to_thread.run_sync(api.workspace_documents, document_id)

    @server.tool(annotations=readonly)
    async def paper_catalog(paper_id: str = "", query: str = "", limit: int = 10) -> dict[str, object]:
        """按 64 位 ID 或题名、作者、标签、摘要检索公开题录，limit 为 1–50。"""
        return await to_thread.run_sync(api.paper_catalog, paper_id, query, limit)

    @server.tool(annotations=readonly)
    async def paper_graph(paper_id: str = "") -> dict[str, object]:
        """读取文献关系图；指定 ID 时仅返回相关节点、边和该论文公开题录。"""
        return await to_thread.run_sync(api.paper_graph, paper_id)

    @server.tool(annotations=readonly)
    async def research_experiments(experiment_id: str = "") -> dict[str, object]:
        """读取已有实验列表或 32 位 ID 的完整记录，绝不启动实验。"""
        return await to_thread.run_sync(api.research_experiments, experiment_id)

    return server
