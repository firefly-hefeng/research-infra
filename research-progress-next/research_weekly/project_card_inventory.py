"""Build the private project-card handoff from registered sources and published observations."""
from base64 import b64encode
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from openpyxl import Workbook, load_workbook

from . import project_figures, team_framework, team_inventory
from .core import atomic_write_bytes, child, locked, read_text
from .eln_api import load_registry, registry_root
from .experiment_observations import _database
from .project_card_observations import collect_observations
from .project_inventory_evidence import evidence_caption, project_evidence
from .project_research_sources import collect_research_sources
from .project_card_workbook import NOTE, SHEETS, update_parts
from .research_results import EDITION


def _lines(*items):
    values = []
    for item in items:
        if isinstance(item, list):
            items_to_add = item
        else:
            items_to_add = [item]
        for value in items_to_add:
            if isinstance(value, str) and value.strip() and value.strip() not in values:
                values.append(value.strip())
    return values


def _join(*items):
    return " · ".join(_lines(*items))


def _empty_seed():
    book = Workbook()
    for i, (name, fields) in enumerate((("项目总表", team_inventory.CANDIDATE_FIELDS),
                                        ("关键成果和文件", team_inventory.MATERIAL_FIELDS))):
        sheet = book.active if i == 0 else book.create_sheet()
        sheet.title = name
        sheet.append([name])
        sheet.append(["项目归并与材料登记"])
        sheet.append(list(fields.values()))
    out = BytesIO()
    book.save(out)
    book.close()
    # A first build without an existing file should yield the same revision on another worker.
    stable = BytesIO()
    with ZipFile(out) as source, ZipFile(stable, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "docProps/core.xml":
                content = re.sub(rb"(<dcterms:(?:created|modified)\b[^>]*>)[^<]+",
                                 rb"\g<1>2000-01-01T00:00:00Z", content)
            target.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    return stable.getvalue()


def _seed_tables(raw):
    book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        for name in SHEETS.keys() & set(book.sheetnames):
            header = iter(book[name].values)
            next(header, None)
            if tuple(next(header, ()))[:1] != (NOTE,):
                raise ValueError(f"已有人工工作表与自动盘点表同名：{name}")
        tables = []
        for name, fields in (("项目总表", team_inventory.CANDIDATE_FIELDS),
                             ("关键成果和文件", team_inventory.MATERIAL_FIELDS)):
            records = []
            if name in book.sheetnames:
                rows = iter(book[name].values)
                next(rows, None)
                next(rows, None)
                columns = list(next(rows, ()))
                if not columns or next(iter(fields.values())) not in columns:
                    raise ValueError(f"原表「{name}」缺少第三行表头")
                for index, values in enumerate(rows, 4):
                    cells = dict(zip(columns, values))
                    row = {key: team_inventory.cell_text(cells.get(field)) for key, field in fields.items()}
                    if any(row.values()):
                        records.append({**row, "row": index})
            tables.append(records)
        previous = set()
        scan_items = {}
        observed = defaultdict(set)
        for name in ("项目卡片", "卡片实验"):
            if name not in book.sheetnames:
                continue
            rows = iter(book[name].values)
            next(rows, None)
            next(rows, None)
            columns = next(rows, ())
            for values in rows:
                row = dict(zip(columns, values))
                if name == "项目卡片":
                    previous.update(json.loads(row.get("sources") or "[]"))
                    if row.get("scan_evidence"):
                        scan_items[row["project_id"]] = json.loads(row["scan_evidence"])
                    else:
                        # Earlier workbooks only recorded project-level snippets without scan timestamps.
                        scan_items[row["project_id"]] = [
                            {"text": text.removeprefix("扫描摘录 · "), "host": "未登记", "date": "日期未登记"}
                            for text in json.loads(row.get("results") or "[]") if text.startswith("扫描摘录 · ")]
                else:
                    source = (row.get("source_kind") or "").split("+")
                    previous.update(source)
                    if "observation" in source:
                        observed[row["project_id"]].add(row["experiment_id"])
        return tables[0], tables[1], previous, observed, scan_items
    finally:
        book.close()


def _edition(state, cfg, previous):
    root = Path(cfg.get("results_agent", {}).get("output") or child(state, "research-results"))
    pointer = root / "current"
    if not pointer.is_file():
        if "catalogue" in previous or cfg.get("results_agent", {}).get("output"):
            raise ValueError("已登记的成果目录缺少可读版本，保留上一版盘点")
        return {}
    revision = read_text(pointer, 80).strip()
    if not EDITION.fullmatch(revision):
        raise ValueError("已发布成果的版本指针无效")
    catalogue = json.loads(read_text(child(root, revision, "catalogue.json"), 100_000_000))
    if catalogue.get("revision") != revision:
        raise ValueError("成果目录与已发布版本不一致")
    return catalogue


def _aliases(candidates, catalogue, projects):
    assignments = defaultdict(set)
    for row in [*candidates, *catalogue.get("records", [])]:
        if row.get("id") and row.get("project_id"):
            assignments[row["id"]].add(row["project_id"])
    # Keep assignments within the manual framework; conflicting records need a human decision.
    return {alias: next(iter(ids)) for alias, ids in assignments.items()
            if len(ids) == 1 and ids <= projects.keys() and (alias not in projects or alias in ids)}


def _experiment_type(item):
    basic, design = item["basic"], item["design"]
    kind = (basic.get("experiment") or {}).get("kind")
    if kind in {"training", "exploration"}:
        return kind
    title = basic.get("name") or ""
    compare = design.get("comparison")
    protocol = compare.get("protocol") if isinstance(compare, dict) else ""
    if re.search(r"消融|对照|比较|消减|误差分析|敏感性分析|逐位一致|一致性|验收|工程联调|迁移验证",
                 _join(title, protocol)):
        return "exploration"
    if re.search(r"训练|微调", title):
        return "training"
    if basic.get("hypothesis") and (design.get("comparison") or design.get("baseline")):
        return "exploration"
    return "unknown"


# A historical registry may have a typed metric list or only a literal label/value line.
# Parse the latter only when *every* entry is unambiguous; retain ranges, comparisons,
# confidence intervals and score scales in their complete original form.
_SCALAR = re.compile(
    r"((?:[\w\- ]{0,36} )?(?:AUC|Macro-F1|F1|BA|FPR|MAE|RMSE|GS2|准确率|总准确率|"
    r"敏感度|特异度|召回|中位时延|最大绝对误差|达标率))\s*[:=]?\s+"
    r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(%|ms|秒|°|pp)?", re.I)


def _literal_metrics(text):
    if not text:
        return []
    values = []
    for fragment in re.split(r"[；;]", text):
        match = _SCALAR.fullmatch(fragment.strip())
        if not match:
            return []
        label, value, unit = match.groups()
        values.append({"name": label.strip(), "value": float(value), "unit": unit or ""})
    return values


def _eln(cfg, project_ids, aliases, records, previous):
    location = registry_root(cfg)
    if not (location / "index.json").is_file():
        if cfg.get("notebooks", {}).get("eln_registry") or "eln" in previous:
            raise ValueError("配置的实验记录本索引不可读，保留上一版盘点")
        return False
    for item in load_registry(location)["experiments"]:
        raw_pid = item.get("project_id")
        pid = aliases.get(raw_pid, raw_pid)
        if pid not in project_ids:
            continue
        basic, design = item["basic"], item["design"]
        result, interpretation = item["results"], item["interpretation"]
        eid = item["id"]
        times = basic.get("times") or {}
        date = times.get("completed_at") or times.get("started_at")
        datasets = [_join(d.get("name"), d.get("version"), d.get("split")) for d in item.get("datasets", [])]
        compare = design.get("comparison")
        protocol = compare.get("protocol") if isinstance(compare, dict) else compare
        scope = _join(datasets, protocol)
        mlflow = item.get("execution", {}).get("mlflow") or {}
        run_id = mlflow.get("run_id") if isinstance(mlflow, dict) else None
        record = dict(project_id=pid, experiment_id=eid, name=basic.get("name"), type=_experiment_type(item),
                      status={"historical_result": "历史结果记录"}.get(basic.get("status"), basic.get("status")),
                      question=basic.get("question") or basic.get("purpose"), method=design.get("model"),
                      dataset=_join(datasets), protocol=protocol, date=date, run_refs=[run_id] if run_id else [], source_kind="eln",
                      result=_join(result.get("metric_text"), interpretation.get("conclusion")),
                      limitations=_join(interpretation.get("limitations")),
                      source=[v.get("source_id") for v in item.get("evidence", []) if v.get("source_id")])
        records["卡片实验"].append(record)
        for metric in result.get("metrics") or _literal_metrics(result.get("metric_text")):
            if metric.get("name") and type(metric.get("value")) in (int, float) and isfinite(metric["value"]):
                records["卡片指标"].append(dict(project_id=pid, experiment_id=eid, name=metric["name"],
                                              value=metric["value"], unit=metric.get("unit"),
                                              scope=_join(scope, metric.get("scope"), metric.get("aggregation"))))
    return True


def _figures(state, projects, records):
    root = child(state, "project-figures")
    source = project_figures.installed_figures(root)
    # These contracts are validated by project_figures.install against the original releases.
    schemas = {
        "AD-S20": ("weights", "table", "推理发布包的模型组件", "已核验的权重清单，单位为十进制 GB。",
                   ["模型组件", "文件数", "占用（GB）"]),
        "RES-SPATIAL-AQA": ("spatial-validation", "line", "空间问答验证准确率",
                            "两个固定验证子集各 128 条。每个训练步按命中数 / 128 计算百分比。",
                            ["训练步数", "声源定位", "空间关系"]),
        "AD-EXPLAIN": ("bundle-verification", "bar", "可解释性模块验收", "按测试套件统计通过项数。",
                       ["测试套件", "通过项数"]),
    }
    for pid, (fid, kind, title, caption, cols) in schemas.items():
        if pid not in projects or pid not in source:
            continue
        rows = source[pid]["rows"]
        if not rows:
            continue
        if pid == "RES-SPATIAL-AQA":
            rows = [[step, sl / 128 * 100, sr / 128 * 100] for step, sl, sr in rows]
        elif pid == "AD-S20":
            rows = [[name, count, size / 1_000_000_000] for name, count, size in rows]
        data = {"columns": cols, "rows": rows, "alt": title, "x_label": cols[0]}
        if pid == "RES-SPATIAL-AQA":
            data.update(y_label="准确率（%）", unit="%")
        records["卡片图表"].append(dict(project_id=pid, figure_id=fid, kind=kind, title=title, caption=caption, data=data))
    pid, fid = "PIPE-MOSS-DIAR", "moss-architecture"
    if pid in projects and pid in source:
        image = child(root, "architecture.png").read_bytes()
        digest = sha256(image).hexdigest()
        if digest != project_figures.MOSS_SHA256:
            raise ValueError("MOSS 图件哈希与核对记录不符")
        data = dict(mime="image/png", sha256=digest, alt="MOSS 基础模型架构", attribution="OpenMOSS",
                    license="Apache-2.0", license_text=read_text(child(root, "LICENSE.txt")))
        records["卡片图表"].append(dict(project_id=pid, figure_id=fid, kind="image", title="MOSS 基础模型架构",
                                      caption="基础模型发行包的架构图，来自 OpenMOSS。", data=data))
        content = b64encode(image).decode("ascii")
        for index in range(0, len(content), 24000):
            records["卡片图像"].append(dict(project_id=pid, figure_id=fid, part=index // 24000,
                                         data=content[index:index + 24000]))


def refresh_inventory(cfg, *, output=None):
    """Build from the canonical workbook; an explicit output stages a complete independent copy."""
    state = Path(cfg["roots"]["state"])
    canonical = child(state, "team-inventory", team_inventory.FILENAME)
    target = Path(output) if output is not None else canonical
    with locked(cfg, "project-card-inventory"):
        original = canonical.read_bytes() if canonical.is_file() else _empty_seed()
        candidates, material_rows, previous, old_observed, previous_scans = _seed_tables(original)
        framework = team_framework.read(cfg)
        if framework["state"] != "ready":
            raise ValueError("飞书人工主表缺失或无法核验，保留上一版盘点")
        projects = {row["id"]: (level["label"], row) for level in framework["levels"] for row in level["projects"]}
        edition = _edition(state, cfg, previous)
        published = {p["id"]: p for p in edition.get("projects", [])}
        aliases = _aliases(candidates, edition, projects)
        materials = team_inventory.reviewed_materials(cfg, material_rows, projects.keys())
        linked = defaultdict(list)
        for row in candidates:
            pid = aliases.get(row["id"])
            if pid:
                linked[pid].append(row)
        material_ids = defaultdict(set)
        for pid, rows in materials.items():
            for row in rows:
                material_ids[row["host"], row["path"]].add(pid)
        material_paths = {key: next(iter(pids)) for key, pids in material_ids.items() if len(pids) == 1}

        records = {name: [] for name in SHEETS}
        sources = []
        if edition:
            sources.append("catalogue")
        if _eln(cfg, projects, aliases, records, previous):
            sources.append("eln")
        if _database(cfg).is_file():
            sources.append("observation")
        elif "observation" in previous or cfg.get("notebooks", {}).get("capture_state"):
            raise ValueError("已登记的节点观测库不可读，保留上一版盘点")
        snapshots = cfg.get("results_agent", {}).get("snapshots") or []
        if "snapshots" in previous and not snapshots:
            raise ValueError("原盘点使用的扫描快照缺失，保留上一版盘点")
        if snapshots:
            sources.append("snapshots")
        scan_evidence = project_evidence(cfg, set(projects), aliases, previous_scans)
        from .project_research_sources import required_scope
        enforce_scope = bool(required_scope(cfg))
        research_sources = collect_research_sources(cfg, projects, aliases)
        experiments, metrics, figures, coverage = collect_observations(cfg, set(projects), aliases, material_paths)
        active = defaultdict(set)
        for row in experiments:
            active[row["project_id"]].add(row["experiment_id"])
        for pid in old_observed.keys() & projects.keys():
            note = coverage.get(pid, "")
            if not enforce_scope and old_observed[pid] - active[pid] and (not note or any(status in note for status in
                    ("部分可读", "暂不可读", "待采集"))):
                raise ValueError(f"项目 {pid} 的节点采集不完整，保留已有实验")
        # ELN and a run manifest may intentionally share an experiment ID. Keep the reviewed
        # interpretation and attach observed runs, metrics and charts to that same record.
        eln = {(r["project_id"], r["experiment_id"]): r for r in records["卡片实验"]}
        for experiment in experiments:
            key = experiment["project_id"], experiment["experiment_id"]
            if key in eln:
                archived = eln[key]
                for field in ("method", "dataset", "protocol", "result", "question"):
                    archived[field] = archived.get(field) or experiment.get(field)
                if archived["type"] == "unknown":
                    archived["type"] = experiment["type"]
                archived["source"] = _lines(archived["source"], experiment.get("source"))
                archived["run_refs"] = _lines(archived.get("run_refs"), experiment.get("run_refs"))
                archived["source_kind"] = "eln+observation"
            else:
                records["卡片实验"].append({**experiment, "source_kind": "observation"})
        records["卡片指标"].extend(metrics)
        records["卡片图表"].extend(figures)
        if child(state, "project-figures", "index.json").is_file():
            sources.append("curated_figures")
        elif "curated_figures" in previous:
            raise ValueError("原有核验图表目录不可读，保留上一版盘点")
        _figures(state, projects, records)
        source_records = {s["id"]: s for s in edition.get("sources", [])}
        for pid, (level, raw) in projects.items():
            project = published.get(pid, {})
            representative = set(project.get("representative_result_ids", []))
            by_id = [r for r in project.get("results", []) if r.get("id") in representative and r.get("source_ids")]
            other_results = [_join(r.get("dataset"), r.get("protocol") or r.get("split"), r.get("claim"), r.get("metric"))
                             for r in project.get("results", []) if r.get("id") not in representative
                             and r.get("source_ids") and all(s in source_records for s in r["source_ids"])]
            # Preserve every registered finding, including those omitted from the short card.
            for index, finding in enumerate(project.get("results", [])):
                source_ids = finding.get("source_ids") or []
                evidence = []
                for source_id in source_ids:
                    source = source_records.get(source_id)
                    if source:
                        evidence.append({"id": source_id, "title": source.get("title") or source_id,
                            "locator": source.get("locator") or "", "quote": (source.get("quoted_text") or "")[:1600]})
                records["卡片结果"].append(dict(project_id=pid, result_id=finding.get("id") or f"legacy-{index + 1}",
                    text=finding.get("claim") or finding.get("title") or "结论待补充", metric=finding.get("metric"),
                    dataset=finding.get("dataset"), protocol=finding.get("protocol") or finding.get("split"),
                    source_ids=source_ids, evidence=evidence, revision=edition["revision"],
                    trace_status="linked" if source_ids and len(evidence) == len(set(source_ids)) else "needs_review"))
            framework_date = framework["observed_at"][:10]
            catalogue_date = str(edition.get("as_of") or "")[:10] if project else ""
            coverage_note = coverage.get(pid) or "未取得该项目已登记目录的观测记录。"
            dates = [f"飞书主表 {framework_date}"] if framework_date else []
            if catalogue_date:
                dates.append(f"成果盘点 {catalogue_date}")
            scanned = scan_evidence.get(pid, {})
            excerpts = scanned.get("items", [])
            records["项目卡片"].append(dict(project_id=pid, name=raw["name"], level=level, section=raw["section"],
                stage=raw["stage"], version=raw["version"], members=raw["members"], owners=_lines(raw.get("owners")),
                **research_sources.get(pid, {}),
                overview=project.get("description") or raw["purpose"],
                methods=_lines(project.get("route"), [r.get("model") for r in by_id]),
                progress=raw["result"] or ("" if enforce_scope else _join([r["progress"] for r in linked[pid]])),
                results=_lines(project.get("conclusion"), [r.get("claim") for r in by_id], other_results,
                               [] if enforce_scope else [r["result"] for r in linked[pid]], [evidence_caption(item) for item in excerpts]),
                limitations=_lines(raw["limit"], project.get("limits")), next_steps=_lines(raw["next"]),
                as_of=max(framework_date, catalogue_date), coverage=_join(*dates, coverage_note, scanned.get("coverage")), sources=sources, scan_evidence=excerpts))
        workbook = update_parts(original, records)
        if workbook != original or target != canonical or not target.exists():
            atomic_write_bytes(target, workbook)
        return {"projects": len(projects), "experiments": len(records["卡片实验"]), "metrics": len(records["卡片指标"]),
                "figures": len(records["卡片图表"]), "workbook_revision": sha256(workbook).hexdigest(),
                "changed": workbook != original or not canonical.exists()}
