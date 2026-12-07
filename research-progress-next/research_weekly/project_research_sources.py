"""Read project context and aggregate training evidence, outside short result excerpts.

Only registered team roots and explicitly project-tagged MLflow runs are used.
The optional private source index selects reviewed aggregate files, never supplies
new metric values. Every refresh rereads the files and records their signatures.
"""
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from .core import child, read_text, write_json
from .mlflow_reader import Reader, TrackingUnavailable, finite, tracking_uri
from .results_agent import read_snapshot
from .team_access import open_team_root, open_team_file, shared_directory, team_name

INDEX = "project-research-sources.json"
SECRET = re.compile(r"api[_-]?key|password|passwd|bearer\s|sk-[a-z0-9]{15,}|hf_[a-z0-9]{15,}|身份证|手机号|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)
CONTEXT = re.compile(r"背景|目标|目的|用于|旨在|任务|研究|筛查|识别|检测|评估|预测|问答|定位|理解|合成|生成|对话|goal|purpose|task|approach|aim|overview|introduction", re.I)
TECHNICAL = re.compile(r"https?://|(?:^|\s)/(?:data|home|mnt|tmp)/|```|\b(?:pip|sudo|conda|wget|curl)\b|--[a-z]", re.I)
ACTIVITY = re.compile(r"迁移|搬迁|搬到|迁至|验收|逐位|服务器|部署|本次|当前任务|用户(?:要求|已确认)|允许|禁止|命令|回滚|不恢复|重新加载|路径|目录|CPU|显卡", re.I)
DEPENDENCIES = {"envs", "vendor", "site-packages", "conda-meta", "node_modules", ".venv", "venv"}
PREFLIGHT_RUN = re.compile(
    r"(?<![a-z0-9])(?:pre[-_\s]?flight|dry[-_\s]?run|sanity[-_\s]?(?:check|test)|"
    r"smoke(?:[-_\s]?test)?|integration[-_.\s]?test|test[-_.\s]?tracking|demo)(?![a-z0-9])|"
    r"预检|冒烟|连通性测试|集成测试", re.I)


def _safe(value):
    return isinstance(value, str) and 4 <= len(value) <= 2000 and not SECRET.search(value)


def _metadata(value):
    return isinstance(value, str) and 0 < len(value) <= 600 and not SECRET.search(value) and not TECHNICAL.search(value)


def required_scope(cfg):
    return cfg.get('results_agent',{}).get('required_visibility_filter_version')


def scoped_snapshot(cfg, snapshot):
    required = required_scope(cfg)
    return not required or snapshot.get('coverage',{}).get('visibility_filter_version') == required


def confirmed_excerpt(cfg, node, root, source):
    """Match the snapshot to an accessible file on its own filesystem before model selection."""
    from .results_scan import safe_text
    if not _local_source(cfg,node,source.get('path','')):
        return False
    try:
        body, signature = _file(source['path'], {root})
    except (OSError, ValueError, KeyError):
        return False
    excerpt = source.get('text','')
    return (isinstance(excerpt,str) and bool(excerpt) and signature==source.get('sha256')
            and safe_text(body,len(excerpt))==excerpt)


def _roots(cfg, projects, aliases):
    found, context = defaultdict(set), defaultdict(list)
    for location in cfg.get("results_agent", {}).get("snapshots", []):
        snapshot = read_snapshot(location)
        node = str(snapshot.get("host", ""))
        for root in snapshot["roots"]:
            raw = root.get("project_id")
            pid = raw if raw in projects else aliases.get(raw)
            if pid not in projects or root.get("status") == "rejected" or not root.get("root"):
                continue
            base = Path(root["root"])
            found[(node, pid)].add(str(base))
            if not scoped_snapshot(cfg,snapshot):
                continue
            for source in root.get("sources", []):
                path = Path(source.get("path", ""))
                if source.get("status") != "verified" or not source.get("sha256"):
                    continue
                try:
                    relative = path.relative_to(base)
                except ValueError:
                    continue
                # Background comes from the project's own short documentation,
                # not a copied dependency README deep inside source snapshots.
                if len(relative.parts) > 2 or DEPENDENCIES.intersection(relative.parts) or path.suffix.lower() not in {".md", ".rst", ".txt"}:
                    continue
                if not _local_source(cfg, node, path):
                    continue
                if required_scope(cfg):
                    if not confirmed_excerpt(cfg,node,base,source):
                        continue
                else:
                    try:
                        handle = _open_project_file(path, {base})
                        os.close(handle)
                    except (OSError,ValueError):
                        continue
                for numbered in source.get("text", "").splitlines():
                    match = re.fullmatch(r"(\d+): (.+)", numbered)
                    if not match:
                        continue
                    # Keep original research sentences, not instructions or the
                    # activity-only paragraphs beside them in operational notes.
                    for text in re.findall(r"[^。！？]+[。！？]?", match[2]):
                        text = text.lstrip("#*- ").strip()
                        if (len(text) < 20 or not _safe(text) or not CONTEXT.search(text)
                                or TECHNICAL.search(text) or ACTIVITY.search(text) or any(c in text for c in "`|")):
                            continue
                        item = {"text": text, "source": {"node": node, "path": str(path),
                                "sha256": source["sha256"], "line": int(match[1])}}
                        if len(context[pid]) < 6 and text not in {r["text"] for r in context[pid]}:
                            context[pid].append(item)
    return found, context


def _local_source(cfg, node, path):
    local = cfg.get('project_cards', {}).get('reader_node', '101')
    return Path('/data/users') not in Path(path).parents or str(node) == str(local)


def _open_project_file(path, registered):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError("source path must be an ordinary registered file")
    roots = [Path(root) for root in registered if Path(root) in path.parents]
    if not roots:
        raise ValueError("source outside this project's registered roots")
    # A nested directory cannot bypass a marker or ACL on the registered root.
    root = max(roots, key=lambda r: len(r.parts))
    parent = open_team_root(root)
    try:
        for name in path.parent.relative_to(root).parts:
            if not team_name(name):
                raise PermissionError('受限来源目录')
            fd = os.open(name, os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY, dir_fd=parent)
            os.close(parent)
            parent = fd
            if not shared_directory(parent):
                raise PermissionError('目录未对团队开放')
        return open_team_file(parent,path.name)
    finally:
        os.close(parent)


def _file(path, registered):
    with os.fdopen(_open_project_file(path, registered),'rb') as stream:
        before = os.fstat(stream.fileno())
        limit = 2 * 1024 * 1024
        if before.st_size > limit:
            raise ValueError("source exceeds aggregate size limit")
        raw = stream.read(limit + 1)
        if len(raw) > limit or os.fstat(stream.fileno()).st_ctime_ns != before.st_ctime_ns:
            raise ValueError('source changed during verification')
    return raw, sha256(raw).hexdigest()


def _pointer(document, selector):
    if not isinstance(selector, list) or not selector:
        raise ValueError("JSON selector must be a nonempty key list")
    value = document
    for key in selector:
        value = value[key]
    return value


def _reviewed(index, registered, output, diagnostics, cfg=None):
    for entry in index.get("sources", []):
        pid, node = entry.get("project_id"), str(entry.get("node", ""))
        try:
            roots = registered.get((node, pid), set())
            if not all(_local_source(cfg or {},node,s['path']) for s in [entry,*entry.get('bindings',[])]):
                raise ValueError('本机无法核实远端本地文件权限')
            raw, signature = _file(entry["path"], roots)
            provenance = {"node": node, "path": entry["path"], "sha256": signature}
            if entry["kind"] == "quotes":
                # An explicit excerpt may include generic population caveats
                # removed by the scanner's conservative patient-word filter.
                if signature != entry["sha256"]:
                    raise ValueError("reviewed text changed; re-review required")
                source = raw.decode("utf-8-sig")
                for quote in entry["quotes"]:
                    text = quote["text"]
                    if not _safe(text) or text not in source:
                        raise ValueError("reviewed quote is absent or unsafe")
                    group = quote.get("group", "research_context")
                    if group not in {"research_context", "training_evidence"}:
                        raise ValueError("unknown evidence group")
                    output[pid][group].append({"text": text, "source": provenance})
            elif entry["kind"] == "json_metrics":
                document = json.loads(raw)
                for binding in entry.get("bindings", []):
                    other_raw, _ = _file(binding["path"], roots)
                    if _pointer(document, binding["selector"]) != _pointer(json.loads(other_raw), binding["other_selector"]):
                        raise ValueError("model identity does not match the registered runtime")
                model = _pointer(document, entry["model_selector"])
                if not _metadata(model):
                    raise ValueError("invalid model identity")
                for spec in entry["measurements"]:
                    value = _pointer(document, spec["selector"])
                    if not finite(value):
                        raise ValueError("metric is not finite")
                    measurement = {k: spec[k] for k in ("metric", "unit", "dataset", "split", "protocol", "scope", "higher_is_better")}
                    measurement.update(value=value, model=model)
                    text = (f"模型：{model}；数据：{spec['dataset']}；指标：{spec['metric']} = {value}{spec['unit']}；"
                            f"划分：{spec['split']}；协议：{spec['protocol']}；适用范围：{spec['scope']}")
                    if not _safe(text):
                        raise ValueError("unsafe aggregate metadata")
                    output[pid]["training_evidence"].append({"text": text, "source": {
                        **provenance, "selector": spec["selector"]}, "measurements": [measurement]})
            else:
                raise ValueError("unknown source reader")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            diagnostics.append({"project_id": pid, "source": entry.get("path"), "error": str(exc)[:240]})


def _metric_name(key):
    # The raw key is retained alongside the canonical label; loss is never accuracy.
    tail = re.split(r"[/._-]", key.casefold())[-1]
    return {"accuracy": "accuracy", "acc": "accuracy", "loss": "loss", "auc": "AUC", "auroc": "AUC",
            "mae": "MAE", "rmse": "RMSE", "f1": "F1", "ba": "BA"}.get(tail)


def _mlflow(cfg, project_ids, output, diagnostics):
    if not tracking_uri(cfg):
        return
    reader = Reader(cfg, "project-card-evidence", "reader")
    try:
        experiments, token = [], None
        for _ in range(10):
            page = reader.request("experiments/search", {"max_results": 1000,
                **({"page_token": token} if token else {})}, post=True)
            experiments.extend(str(e["experiment_id"]) for e in page.get("experiments", [])
                               if e.get("lifecycle_stage") == "active")
            token = page.get("next_page_token")
            if not token:
                break
        if not experiments:
            return
        for pid in sorted(project_ids):
            if not re.fullmatch(r"[A-Za-z0-9_-]+", pid):
                continue
            # Orchestration and evaluation jobs can precede the last real training
            # run. Look through a bounded history, then keep two measured runs.
            page = reader.request("runs/search", {"experiment_ids": experiments, "max_results": 100,
                "filter": f"tags.`research.project_id` = '{pid}' AND attributes.status = 'FINISHED'",
                "order_by": ["attributes.start_time DESC"]}, post=True)
            kept = 0
            for run in page.get("runs", []):
                info, data = run.get("info", {}), run.get("data", {})
                tags = {x["key"]: x["value"] for x in data.get("tags", [])}
                if tags.get("research.project_id") != pid or info.get("status") != "FINISHED":
                    continue
                name = tags.get("mlflow.runName") or "已登记运行"
                run_purpose = " / ".join(str(value) for value in
                    (name, tags.get("research.stage"), tags.get("research.arm")) if value)
                if PREFLIGHT_RUN.search(run_purpose):
                    continue
                protocol = tags.get("research.evaluation_protocol", "未登记评测协议")
                split = tags.get("research.data_split", "未登记数据划分")
                dataset = tags.get("research.dataset") or tags.get("research.data_version") or "未登记数据版本"
                stage = " / ".join(dict.fromkeys(x for x in (tags.get("research.stage"), tags.get("research.arm")) if x)) or name
                if not all(_metadata(t) for t in (name, protocol, split, str(dataset), str(stage))):
                    continue
                picked = []
                metrics = data.get("metrics", [])
                # Select recent runs, never the run with the highest reported score.
                for item in sorted(metrics, key=lambda m: ("loss" in m.get("key", "").lower(), m.get("key", ""))):
                    metric = _metric_name(item.get("key", ""))
                    if not metric or not finite(item.get("value")) or len(picked) >= 4:
                        continue
                    value = item["value"]
                    scope = f"运行阶段：{stage}；原始指标：{item['key']}；记录步数：{item.get('step', 0)}；该运行末次记录，不能视为项目最佳或独立测试结果"
                    measured = dict(metric=metric, value=value, unit="", dataset=dataset, split=split,
                                    protocol=protocol, model=name, scope=scope,
                                    higher_is_better=metric not in {"loss", "MAE", "RMSE"})
                    text = (f"MLflow运行：{name}；指标：{metric} = {value}；{scope}；"
                            f"数据划分：{split}；评测协议：{protocol}")
                    if _safe(text):
                        picked.append(measured)
                        output[pid]["training_evidence"].append({"text": text, "measurements": [measured],
                            "source": {"kind": "mlflow", "run_id": info["run_id"], "experiment_id": info["experiment_id"],
                                       "metric_key": item["key"], "step": item.get("step", 0), "timestamp": item.get("timestamp")}})
                if picked:
                    kept += 1
                if kept >= 2:
                    break
    except (TrackingUnavailable, KeyError, TypeError, ValueError) as exc:
        diagnostics.append({"source": "mlflow", "error": type(exc).__name__})


def collect_research_sources(cfg, projects, aliases):
    registered, context = _roots(cfg, projects, aliases)
    output = {pid: {"research_context": [], "training_evidence": []} for pid in projects}
    for pid, (_, row) in projects.items():
        purpose = "，".join(part.strip() for part in re.split(r"[，,；;。]", row.get("purpose", ""))
                           if part.strip() and not ACTIVITY.search(part))
        text = f"项目登记名称：{row['name']}；所属方向：{row.get('section', '')}" + (f"；登记用途：{purpose}" if purpose else "")
        if _safe(text):
            output[pid]["research_context"].append({"text": text, "source": {"kind": "team_framework", "project_id": pid}})
        output[pid]["research_context"].extend(context.get(pid, []))
    state = cfg["roots"]["state"]
    path = Path(cfg.get("project_cards", {}).get("research_sources") or child(state, INDEX))
    diagnostics = []
    if path.is_file():
        index = json.loads(read_text(path, 2 * 1024 * 1024))
        if index.get("schema_version") != 1:
            raise ValueError("unsupported project research source index")
        _reviewed(index, registered, output, diagnostics, cfg)
        if index.get("include_mlflow"):
            _mlflow(cfg, set(projects), output, diagnostics)
    write_json(child(state, "project-research-source-status.json"), {"projects": {
        pid: {key: len(items) for key, items in groups.items()} for pid, groups in output.items()}, "errors": diagnostics})
    return output
