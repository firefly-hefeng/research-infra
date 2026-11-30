"""Render a portable, source-linked reading copy of the reviewed project catalogue."""
import html
import re
from base64 import urlsafe_b64encode
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit


def val(value):
    if isinstance(value, dict):
        return "；".join(f"{key} {val(v)}" for key, v in value.items() if v is not None and v != "")
    if isinstance(value, list):
        return "、".join(val(x) for x in value)
    return "" if value is None else str(value)


def safe(value):
    text = html.escape(val(value), quote=False).replace("\n", " ")
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", text)


def anchor(kind, key):
    key = str(key)
    suffix = key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else urlsafe_b64encode(key.encode()).decode().rstrip("=")
    return kind + "-" + suffix


def citations(ids):
    return " · ".join(f"[{safe(s)}](#{anchor('source', s)})" for s in dict.fromkeys(ids or []))


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |",
            *["| " + " | ".join(r) + " |" for r in rows], ""]


def facts(rows):
    return [f"- **{key}**　{safe(value)}" for key, value in rows if value is not None and value != "" and value != []]


def location(row):
    parts = [row.get(k) for k in ("host", "path", "locator") if row.get(k)]
    return safe(" · ".join(val(part) for part in parts))


def render(data):
    projects = {p["id"]: p for p in data["projects"]}
    directions = {d["id"]: d for d in data["directions"]}
    title = data.get("title") or "团队成果总结"
    evidence_labels = {"controlled": "受控对照", "development": "开发/回顾评测",
                       "engineering": "工程验收", "exploratory": "探索阶段"}
    best_labels = {"comparable_best": "同协议最优", "single_high": "单次最高", "reliable": "可靠结果",
                   "incomparable": "不可直接比较", "undetermined": "目前无法可靠判定"}
    review_label = "人工审阅版" if data.get("review_status", "human_reviewed") == "human_reviewed" else "Agent 自动整理版"
    out = [f"# {safe(title)}", "",
           f"{safe(data['as_of'])}　·　{review_label}　·　{len(directions)} 个核心方向　·　{len(projects)} 个具体项目", "",
           safe(data["overview"]), "", citations(data.get("overview_source_ids")), "",
           " · ".join(f"[{safe(d['name'])}](#{anchor('direction', d['id'])})" for d in directions.values()), ""]
    generation = data.get("generation", {})
    if generation:
        out += facts([("生成方式", generation.get("note")), ("基于扫描", generation.get("based_on_scan_at")),
                      ("基线版本", generation.get("baseline_revision")), ("模型", generation.get("model")),
                      ("输入指纹", generation.get("input_sha256"))]) + [""]
    out += ["## 核心方向", ""]
    out += table(["主要研究方向", "代表性成果与适用范围", "证据状态", "当前阶段"], [
        [f"[{safe(d['name'])}](#{anchor('direction', d['id'])})", safe(d["conclusion"]),
         safe(evidence_labels.get(d.get("evidence_status"), d.get("evidence_status"))), safe(d["stage"])]
        for d in directions.values()])
    for d in directions.values():
        out += [f'<a id="{anchor("direction", d["id"])}"></a>', "", f"## {safe(d['name'])}", "", safe(d["conclusion"]), ""]
        if d.get("source_ids"):
            out += [citations(d["source_ids"]), ""]
        out += facts([("科学问题", d["question"]), ("主要技术路线", d["route"]), ("当前阶段", d["stage"]),
                      ("证据状态", evidence_labels.get(d.get("evidence_status"), d.get("evidence_status"))),
                      ("证据摘要", d.get("evidence_note")), ("验证范围", d.get("reliability")), ("需要补充", d.get("gaps"))]) + [""]
        lead_figures = [f for ident in d.get("representative_ids", d["project_ids"])
                        for g in projects[ident].get("physical", []) for f in g.get("figures", []) if f.get("featured")]
        for f in lead_figures[:1]:
            out += [f"#### 方向代表图：{safe(f.get('title') or '原始结果图')}", "",
                    f"![{safe(f.get('title') or '原始结果图')}](https://rmp.wuwangwo.top/progress/{f['url']})", "",
                    safe(f.get("caption")), "", location(f), ""]
        out += table(["所属项目", "负责人", "核心结论"], [
            [f"[{safe(projects[i]['name'])}](#{anchor('project', i)})", safe(projects[i]["owners"]), safe(projects[i]["conclusion"])]
            for i in d["project_ids"]])
        for ident in d["project_ids"]:
            p = projects[ident]
            out += [f'<a id="{anchor("project", ident)}"></a>', "", f"### {safe(p['name'])}", "", safe(p.get("description")), "", safe(p["conclusion"]), "",
                    citations(p["source_ids"]), ""]
            out += facts([("最优状态", best_labels.get(p.get("best_status"), p.get("best_status"))),
                          ("最优判定", p.get("best")), ("证据状态", evidence_labels.get(p.get("evidence_status"), p.get("evidence_status"))),
                          ("可靠性摘要", p.get("evidence_note")), ("重复验证与可靠结果", p.get("reliable")),
                          ("局限及风险", p.get("limits"))]) + [""]
            groups = p.get("physical", [])
            figs = sorted((f for g in groups for f in g.get("figures", [])), key=lambda f: not f.get("featured"))
            for f in figs:
                out += [f"#### {safe(f.get('title') or '原始结果图')}", "",
                        f"![{safe(f.get('title') or '原始结果图')}](https://rmp.wuwangwo.top/progress/{f['url']})", "",
                        safe(f.get("caption")), ""]
                out += facts([("实验", f.get("model") or f.get("experiment")), ("评价数据", f.get("dataset")), ("指标", f.get("metric") or f.get("metrics")),
                              ("坐标及对照", f.get("axes")), ("统计标注", f.get("statistics")), ("图表局限", f.get("limitations") or f.get("quality")),
                              (f.get("date_kind") or "日期", f.get("date")), ("原件 SHA-256", f.get("original_sha256") or f.get("sha256")),
                              ("展示图 SHA-256", f.get("sha256") if f.get("original_sha256") != f.get("sha256") and f.get("original_sha256") else None)]) + ["", location(f), ""]
            representative = list(p.get("representative_result_ids", []))
            results = sorted(p.get("results", []), key=lambda r: representative.index(r["id"]) if r.get("id") in representative else len(representative))
            for r in results:
                out += [f"#### {safe(r['title'])}", "", safe(r.get("claim")), ""]
                out += facts([("依据类型", r.get("evidence_type")), ("模型与版本", r.get("model")), ("数据与版本", r.get("dataset")), ("划分", r.get("split")),
                              ("评价协议", r.get("protocol")), ("关键指标", r.get("metric")), ("基线", r.get("baseline")),
                              ("与基线之差", r.get("delta")), ("实验或记录日期", r.get("date"))]) + ["", citations(r.get("source_ids")), ""]
            review = p.get("evidence_review", {})
            if review:
                out += ["#### 实验原件复核", "", safe(review["limit"]), "", citations(review["source_ids"]), ""]
                for item in review["tables"]:
                    out += [f"**{safe(item['title'])}**", ""]
                    out += table(list(map(safe, item["columns"])), [list(map(safe, row)) for row in item["rows"]])
                    out += [safe(item["caption"]), "", citations(item["source_ids"]), ""]
            if not figs:
                out += ["**缺失图表**　本项目尚无经核验、可在团队页面展示的原始结果图；建议补充能直接比较核心科学问题的原图。", ""]
            raw_sources = [s for g in groups for s in g.get("sources", []) if s.get("table") or s.get("metrics")]
            if raw_sources:
                out += ["<details>", "<summary>原始指标、配置摘要与表格补充</summary>", ""]
            for source in raw_sources:
                out += [f"#### {safe(source.get('title') or PurePosixPath(source['path']).name)}", "", location(source), ""]
                out += facts([("指标", source.get("metrics")), ("读表说明", source.get("context")), ("原件日期", source.get("date"))]) + [""]
                tab = source.get("table")
                if isinstance(tab, dict) and tab.get("locator"):
                    out += [safe(tab["locator"]), ""]
                rows = tab.get("rows") if isinstance(tab, dict) else tab
                if rows and isinstance(rows[0], (list, dict)):
                    head = (tab.get("headers") or tab.get("columns")) if isinstance(tab, dict) else None
                    head = head or (list(rows[0]) if isinstance(rows[0], dict) else [f"列 {i+1}" for i in range(len(rows[0]))])
                    out += table(list(map(safe, head)), [[safe(r.get(k)) for k in head] if isinstance(r,dict) else list(map(safe,r)) for r in rows])
            if raw_sources:
                out += ["</details>", ""]
            out += facts([("主要负责人", p.get("owners")), ("负责人依据", p.get("owner_basis")), ("科学问题", p.get("question")),
                          ("路线", p.get("route")), ("次要关联", [directions[x]["name"] for x in p.get("secondary_direction_ids", [])]),
                          ("当前阶段", p.get("stage")), ("待补验证", p.get("gaps"))]) + [""]
    out += ["## 跨方向验证进展", ""]
    out += table(["方向", "当前证据能支持什么", "主要验证缺口"], [
        [safe(d["name"]), safe(d["reliability"]), safe(d["gaps"])] for d in directions.values()])
    for key, heading in (("assets", "可复用成果资产"), ("conflicts", "证据缺口与待核实的冲突"), ("actions", "建议优先补做的工作")):
        out += [f"## {heading}", ""]
        for row in data.get(key, []):
            out += [f"### {safe(row.get('name') or row.get('title'))}", "", safe(row.get("detail") or row.get("status")), ""]
            out += facts([("类型", row.get("type")), ("所属项目", [projects[i]["name"] for i in row.get("project_ids", [])]),
                          ("归属待核的关联项目", [projects[i]["name"] for i in row.get("related_project_ids", [])]),
                          ("审阅状态", row.get("status") if row.get("detail") else None),
                          ("优先级", row.get("priority")), ("定位", row.get("path"))]) + ["", citations(row.get("source_ids")), ""]
    out += ["## 扫描与归属", ""]
    scope = data["scope"]
    counts = scope.get("totals", {})
    out += facts([("统计方法", scope.get("coverage_note")), ("审阅边界", scope.get("reading_note")),
                  ("扫描的根目录", counts.get("scanned_roots")), ("缺失根目录", counts.get("missing_roots")),
                  ("列举文件项（含重合）", counts.get("files")), ("可读的选取来源", counts.get("verified_sources")),
                  ("有变更的来源", counts.get("changed_source_count"))]) + [""]
    out += table(["服务器", "团队原目录", "检查状态", "文件数"], [
        [safe(r.get(k)) for k in ("host","path","status","files")] for r in scope.get("archive_roots", [])])
    for s in scope.get("changed_sources", []):
        out += [f"- {location(s)}　旧 {safe(s.get('previous_sha256'))}，本次 {safe(s.get('sha256'))}。"]
    if data.get("discovery"):
        extra = data["discovery"]
        out += ["", "### 原表其他工作区", "",
                "下表记录其他页签中的归属线索。目录存在或保存 Git 记录本身不能证明已有实验成果。", ""]
        out += table(["主机", "目录", "现场状态", "列举文件数", "结果候选数"], [
            [safe(row.get(k)) for k in ("host","path","state","files","evidence_candidates")] for row in extra["rows"]])
    out += ["", *table(["原表记录", "负责人", "归并项目与依据", "登记路径与出处"], [
        [safe(r["id"]) + " " + safe(r["name"]), safe(r.get("owner")), safe(projects[r["project_id"]]["name"]) + " · " + safe(r.get("role")),
         safe(r.get("roots")) + " " + citations(r.get("source_ids"))] for r in data["records"]])]
    out += ["## 可复核的原始来源", ""]
    for s in data["sources"]:
        sid = s["id"]
        out += [f'<a id="{anchor("source", sid)}"></a>', "", f"### {safe(sid)}　{safe(s.get('title') or '来源记录')}", "",
                location(s), ""]
        if s.get("quoted_text"):
            out += ["> " + safe(s["quoted_text"]), ""]
        out += facts([("日期", s.get("date")), ("日期口径", s.get("date_type")), ("核验状态", s.get("status")),
                      ("记录的 SHA-256", s.get("sha256")), ("本次实测 SHA-256", s.get("observed_sha256"))])
        url = s.get("url")
        if url and url.startswith(("api/", "/progress/")):
            url = urljoin("https://rmp.wuwangwo.top/progress/", url)
        if url and urlsplit(url).scheme in ("https", "http") and not any(c in url for c in "\r\n<>"):
            out += [f"[打开来源](<{url}>)"]
        out += [""]
    return "\n".join(out).rstrip() + "\n"

