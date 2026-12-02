"""Use only registered projects and explicitly identified experiments from node snapshots."""
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import PurePosixPath
import sqlite3

from .experiment_observations import _database


STATE_LABELS = {"finished": "完成", "running": "运行中", "failed": "失败", "unknown": "待核实", "stopped": "中止"}


def _describe(values):
    return "、".join(dict.fromkeys(str(v) for v in values if v))


def _labels(fields):
    return "，".join(f"{key}={value}" for key, value in fields.items()
                     if "/" not in str(value) and len(str(value)) < 80)


def _experiment_rows(project, identifier, observations):
    labels = [o["card_experiment"] for o in observations]
    kinds = {v.get("experiment_type", "unknown") for v in labels}
    kind = kinds.pop() if len(kinds) == 1 else "unknown"
    states = Counter(STATE_LABELS.get(o.get("card_state", o["state"]), "待核实") for o in observations)
    state = next(iter(states)) if len(states) == 1 else "、".join(f"{k} {v}" for k, v in states.items())
    methods = _describe(_labels(o["conditions"]) for o in observations)
    datasets = _describe(_labels(o["dataset"]) for o in observations)
    archived = [o for o in observations if not o.get("present", True)]
    archive_note = ""
    if archived:
        last_seen = max((o.get("seen") or "")[:10] for o in archived)
        archive_note = f"{len(archived)} 个运行目录已移出已登记位置。上次观测于 {last_seen}（UTC）。"
    exp = {"project_id": project, "experiment_id": identifier, "name": _describe(
               val.get("experiment_name") for val in labels) or identifier,
           "type": kind if kind in {"training", "exploration"} else "unknown", "status": state,
           "question": "", "method": methods, "dataset": datasets,
           "protocol": _describe(v.get("protocol") for v in labels), "result": "",
           "limitations": archive_note, "date": "",
           "run_refs": list(dict.fromkeys(v["run_id"] for v in labels if v.get("run_id"))),
           "source": "、".join(o["id"] for o in observations)}
    metrics, figures = [], []
    for obs in observations:
        run = obs["card_experiment"].get("run_id") or obs["id"]
        scope = _describe([run, obs["card_experiment"].get("protocol"), _labels(obs["dataset"])])
        ref = {"project_id": project, "experiment_id": identifier}
        for name, value in obs["metrics"].items():
            metrics.append({**ref, "name": name, "value": value, "scope": scope, "unit": ""})
        for metric, points in obs["history"].items():
            if len(points) < 2 or len({p["axis"] for p in points}) != 1:
                continue
            axis = {"step": "训练步数", "epoch": "轮次", "index": "记录序号"}.get(points[0]["axis"], "记录序号")
            figure_id = hashlib.sha256(f'{project}/{identifier}/{obs["id"]}/{metric}'.encode()).hexdigest()[:24]
            figures.append({**ref, "figure_id": figure_id, "kind": "line", "title": metric,
                            "caption": scope, "data": {"columns": [axis, metric], "x_label": axis,
                                "y_label": metric, "rows": [[p["step"], p["value"]] for p in points]}})
    return exp, metrics, figures


def collect_observations(cfg, project_ids, aliases, material_paths):
    """Keep unidentified legacy output directories in coverage, outside the experiment count."""
    db_path = _database(cfg)
    if not db_path.is_file():
        return [], [], [], {}
    verified_roots = defaultdict(set)
    for (node, path), project in material_paths.items():
        verified_roots[(node, str(PurePosixPath(path).parent))].add(project)
    groups, coverage = defaultdict(list), defaultdict(list)
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        roots = db.execute("SELECT id,node,project,path,status,observed FROM roots WHERE active=1 ORDER BY id")
        for root_id, node, registered, root_path, status, observed in roots:
            project = registered if registered in project_ids else aliases.get(registered)
            verified = verified_roots.get((node, root_path), set())
            if not project and len(verified) == 1:
                project = next(iter(verified))
            if project not in project_ids or (verified and verified != {project}):
                continue
            unknown = 0
            rows = db.execute("SELECT data,present,seen FROM observations WHERE root=? ORDER BY id", (root_id,))
            for raw, present, seen in rows:
                obs = json.loads(raw)
                label = obs.get("card_experiment", {})
                if not label.get("id"):
                    unknown += int(present)
                    continue
                obs.update(present=bool(present), seen=seen)
                groups[(project, label["id"])].append(obs)
            scan_state = {"ok": "已盘点", "partial": "部分可读", "pending": "待采集"}.get(status, "暂不可读")
            coverage[project].append((node, scan_state, unknown, observed or ""))
    experiments, metrics, figures = [], [], []
    for (project, identifier), rows in sorted(groups.items()):
        exp, measured, charts = _experiment_rows(project, identifier, rows)
        experiments.append(exp)
        metrics.extend(measured)
        figures.extend(charts)
    notes = {}
    for project, scopes in coverage.items():
        nodes = _describe(sorted({s[0] for s in scopes}))
        statuses = _describe(sorted({s[1] for s in scopes}))
        notes[project] = f"节点 {nodes}，{len(scopes)} 个登记目录（{statuses}）"
        last = max(s[3] for s in scopes)
        if last:
            notes[project] += f"，最近采集 {last[:10]}（UTC）"
        unknown = sum(s[2] for s in scopes)
        if unknown:
            notes[project] += f"。{unknown} 个输出目录缺少明确实验编号，未按目录计入实验数"
    return experiments, metrics, figures, notes
