"""Portable static report for an ELN registry; source records stay read-only."""
import argparse
import csv
from copy import deepcopy
import hashlib
from html import escape
import json
from pathlib import Path
from urllib.parse import quote

from .core import atomic_write, atomic_write_bytes
from .eln_api import (
    experiment_detail, filtered_overview, load_registry, metrics_csv, project_detail,
    resolve_local_source, _http_url,
)


CSS = """
:root{color-scheme:light;--ink:#17243a;--muted:#5d697b;--line:#d9e0ea;--paper:#fff;--wash:#f4f7fb;--accent:#185a9d;--warn:#8a4b08;--bad:#a52727}
*{box-sizing:border-box}body{margin:0;background:var(--wash);color:var(--ink);font:16px/1.65 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
header,main,footer{max-width:1180px;margin:auto;padding:24px}header{background:var(--paper);border-bottom:1px solid var(--line);max-width:none}header>div{max-width:1132px;margin:auto}h1{font-size:1.85rem;line-height:1.3;margin:.2em 0}h2{font-size:1.25rem;margin-top:1.8em;border-bottom:2px solid var(--line);padding-bottom:.35em}h3{font-size:1.05rem}a{color:var(--accent);text-underline-offset:3px}.muted{color:var(--muted)}.notice{padding:12px 16px;border-left:4px solid var(--accent);background:#eaf2fa}.warning{border-left-color:var(--warn);background:#fff5e8}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}.card{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:16px}.card h2,.card h3{border:0;margin:0 0 .4em}.counts{display:flex;flex-wrap:wrap;gap:10px}.count{background:var(--paper);border:1px solid var(--line);padding:8px 14px;border-radius:6px}table{border-collapse:collapse;width:100%;background:var(--paper);font-size:.93rem}th,td{border:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}th{background:#edf2f8}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--paper);border:1px solid var(--line);padding:14px;border-radius:6px;max-height:38em;overflow:auto}code{overflow-wrap:anywhere}.tags{display:flex;flex-wrap:wrap;gap:8px;padding:0;list-style:none}.tags li{background:var(--paper);border:1px solid var(--line);padding:4px 9px;border-radius:4px}.bad{color:var(--bad)}figure{margin:16px 0;padding:12px;background:var(--paper);border:1px solid var(--line)}figure img{display:block;max-width:100%;height:auto;margin:auto}figcaption{color:var(--muted);margin-top:8px}nav a{margin-right:16px}footer{color:var(--muted);font-size:.9rem}@media(max-width:640px){header,main,footer{padding:16px}table{display:block;overflow-x:auto}.grid{grid-template-columns:1fr}}@media print{body{background:#fff}nav,footer{display:none}.card,pre,table{break-inside:avoid}main{max-width:none}}
"""


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def _section(title, value):
    return f"<section><h2>{escape(title)}</h2><pre>{escape(_json_text(value))}</pre></section>"


def _page(title, body, prefix=""):
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{escape(title)}</title><link rel=\"stylesheet\" href=\"{prefix}assets/eln.css\"></head>"
            f"<body><header><div><nav><a href=\"{prefix}index.html\">研究总览</a>"
            f"<a href=\"{prefix}completeness.html\">完整性与缺失</a></nav><h1>{escape(title)}</h1></div></header>"
            f"<main>{body}</main><footer>便携静态 ELN 报告 · 证据时间不等于实验执行时间 · 未知信息不参与排名</footer></body></html>")


def _safe_name(identifier, used):
    name = quote(str(identifier), safe="-._~")
    if not name or len(name.encode("utf-8")) > 140:
        name = hashlib.sha256(str(identifier).encode("utf-8")).hexdigest()
    candidate = name
    number = 2
    while candidate.lower() in used:
        candidate = f"{name}-{number}"
        number += 1
    used.add(candidate.lower())
    return candidate


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _copy_verified(path, destination, expected=None):
    actual = _sha256(path)
    if expected is not None and actual.lower() != str(expected).lower():
        return None
    atomic_write_bytes(destination, path.read_bytes())
    return actual


def _source_label(source):
    title = source.get("title") or source.get("id") or "未命名来源"
    return f"{title}（{source.get('id')}）"


def _source_html(source, evidence_assets, prefix=""):
    source_id = source.get("id")
    rows = [f"<strong>{escape(_source_label(source))}</strong>"]
    if source.get("path"):
        rows.append(f"<div>登记路径：<code>{escape(str(source['path']))}</code></div>")
    if source_id in evidence_assets:
        asset = evidence_assets[source_id]
        rows.append(f"<div><a href=\"{prefix}{escape(asset['path'], quote=True)}\">本地原件</a> · SHA-256 <code>{asset['sha256']}</code></div>")
    else:
        rows.append("<div class=\"muted\">无可复制的已校验本地原件；远程路径仅保留文本，不生成链接。</div>")
    return "<div class=\"card\">" + "".join(rows) + "</div>"


def _experiment_link(experiment, names, prefix=""):
    ident = experiment.get("id")
    title = experiment.get("basic", {}).get("name") or ident
    return f"<a href=\"{prefix}experiments/{names[ident]}.html\">{escape(str(title))}</a><br><code>{escape(str(ident))}</code>"


def _mlflow_html(experiment):
    url = _http_url(experiment.get("execution", {}).get("mlflow", {}).get("run_url"))
    return f'<a href="{escape(url, quote=True)}" rel="noreferrer">MLflow 运行</a>' if url else "无可用 HTTP(S) MLflow 链接"


def build_report(registry_path, output):
    registry = load_registry(registry_path)
    output = Path(output).resolve()
    root = Path(registry["root"]).resolve()
    if output == root or root in output.parents:
        raise ValueError("静态报告输出不能写入只读 registry")
    output.mkdir(parents=True, exist_ok=True)
    atomic_write(output / "assets" / "eln.css", CSS.strip() + "\n")

    sources = {row.get("id"): row for row in registry["sources"]}
    evidence_assets = {}
    evidence_warnings = []
    for source_id, source in sorted(sources.items(), key=lambda row: str(row[0])):
        path = resolve_local_source(registry, source)
        if path is None:
            continue
        expected = source.get("sha256")
        suffix = path.suffix.lower() if len(path.suffix) <= 16 else ""
        temporary_name = (expected or _sha256(path)).lower() + suffix
        actual = _copy_verified(path, output / "assets" / "evidence" / temporary_name, expected)
        if actual is None:
            evidence_warnings.append({"source_id": source_id, "reason": "sha256_mismatch"})
            continue
        evidence_assets[source_id] = {
            "path": "assets/evidence/" + temporary_name, "sha256": actual,
            "source_path": source.get("local_path"),
        }

    figure_assets = {}
    figure_warnings = []
    for project in registry["projects"]:
        for physical in project.get("physical", []):
            for figure in physical.get("figures", []):
                source_id = figure.get("source_id") or figure.get("id")
                expected = figure.get("sha256") or (sources.get(source_id) or {}).get("sha256")
                path = resolve_local_source(registry, sources.get(source_id, {}))
                if path is None or not expected:
                    figure_warnings.append({"source_id": source_id, "reason": "local_original_or_sha256_missing"})
                    continue
                suffix = path.suffix.lower() if len(path.suffix) <= 16 else ""
                name = str(expected).lower() + suffix
                actual = _copy_verified(path, output / "assets" / "figures" / name, expected)
                if actual is None:
                    figure_warnings.append({"source_id": source_id, "reason": "sha256_mismatch"})
                    continue
                figure_assets[source_id] = {"path": "assets/figures/" + name, "sha256": actual,
                                            "source_path": sources[source_id].get("local_path")}

    used_projects, used_experiments = set(), set()
    project_names = {row["id"]: _safe_name(row["id"], used_projects) for row in registry["projects"]}
    experiment_names = {row["id"]: _safe_name(row["id"], used_experiments) for row in registry["experiments"]}
    overview = filtered_overview(registry)
    for project in overview["projects"]:
        project["report_path"] = "projects/" + project_names[project["id"]] + ".html"
    for experiment in overview["experiments"]:
        experiment["report_path"] = "experiments/" + experiment_names[experiment["id"]] + ".html"
    overview["evidence_assets"] = evidence_assets
    overview["figure_assets"] = figure_assets
    overview["asset_warnings"] = {"evidence": evidence_warnings, "figures": figure_warnings}
    atomic_write(output / "overview.json", _json_text(overview) + "\n")
    csv_text = metrics_csv(overview)
    atomic_write(output / "metrics.csv", csv_text)

    cards = []
    for project in overview["projects"]:
        cards.append(f'<article class="card"><h2><a href="projects/{project_names[project["id"]]}.html">'
                     f'{escape(str(project.get("name") or project["id"]))}</a></h2>'
                     f'<div class="muted">{escape(str(project.get("direction") or "未登记方向"))} · '
                     f'{len(project.get("experiment_ids", []))} 项实验</div>'
                     f'<p>{escape(str(project.get("conclusion") or "未记录项目结论"))}</p></article>')
    recent = "".join("<li>" + _experiment_link(row, experiment_names) +
                     f" · 证据时间 {escape(str(row.get('basic', {}).get('times', {}).get('evidence_at') or '历史缺失'))}</li>"
                     for row in overview["recent"])
    failed = "".join("<li>" + _experiment_link(row, experiment_names) + "</li>" for row in overview["failed"])
    review = "".join("<li>" + _experiment_link(row, experiment_names) + "</li>" for row in overview["review"])
    counts = "".join(f'<span class="count">{escape(label)}：{value}</span>' for label, value in (
        ("项目", len(overview["projects"])), ("实验", len(overview["experiments"])),
        ("待复核", len(overview["review"])), ("失败", len(overview["failed"])),
        ("本地原件", len(evidence_assets)), ("已校验原图", len(figure_assets))))
    body = (f'<div class="notice">筛选与排序使用 basic.times.evidence_at（证据时间），不是实验执行时间。'
            f'历史缺失不补造，文本指标不转为数值。</div><div class="counts">{counts}</div>'
            f'<h2>项目</h2><div class="grid">{"".join(cards)}</div>'
            f'<h2>按证据时间排列的实验</h2><ul>{recent or "<li>无记录</li>"}</ul>'
            f'<h2>待复核</h2><ul>{review or "<li>无此状态的历史记录</li>"}</ul>'
            f'<h2>失败</h2><ul>{failed or "<li>无失败状态记录；不推断历史失败</li>"}</ul>'
            '<p><a href="overview.json">完整 overview.json</a> · <a href="metrics.csv">逐实验指标 metrics.csv</a></p>'
            + _section("冲突", overview["conflicts"]) + _section("不可直接比较", overview["incomparable"]))
    atomic_write(output / "index.html", _page("电子实验记录总览", body))

    for project_raw in registry["projects"]:
        detail = project_detail(registry, project_raw["id"])
        project = detail["project"]
        experiments = detail["experiments"]
        exp_list = "".join("<li>" + _experiment_link(row, experiment_names, "../") + "</li>" for row in experiments)
        figures = []
        for figure in project.get("figures", []):
            source_id = figure.get("source_id") or figure.get("id")
            if source_id in figure_assets:
                asset = figure_assets[source_id]
                figures.append(f'<figure><img src="../{escape(asset["path"], quote=True)}" alt="{escape(str(figure.get("title") or source_id), quote=True)}">'
                               f'<figcaption>{escape(str(figure.get("title") or source_id))} · SHA-256 <code>{asset["sha256"]}</code></figcaption></figure>')
            else:
                figures.append(f'<div class="notice warning">原图 {escape(str(source_id))} 未复制：本地原件缺失或 SHA-256 未通过校验。登记信息：<code>{escape(_json_text(figure))}</code></div>')
        source_cards = [_source_html(sources[source_id], evidence_assets, "../") for source_id in project.get("source_ids", [])
                        if source_id in sources]
        body = (f'<p><a href="../index.html">返回总览</a></p><div class="grid">'
                f'<div class="card"><h2>一句话结论</h2>{escape(str(project.get("conclusion") or "未记录"))}</div>'
                f'<div class="card"><h2>阶段与负责人</h2>{escape(_json_text({"stage": project.get("stage"), "owners": project.get("owners")}))}</div></div>'
                f'<h2>实验与下钻</h2><ul>{exp_list or "<li>未登记实验</li>"}</ul>'
                + _section("研究问题与项目记录", {"question": project.get("question"), "description": project.get("description"),
                                                  "status": project.get("status")})
                + _section("里程碑", project.get("milestones"))
                + _section("最新结果", project.get("latest_result"))
                + _section("可靠结果与既有复核", project.get("reliable_results"))
                + '<h2>原图</h2>' + ("".join(figures) or '<p class="muted">未登记原图。</p>')
                + _section("结果表", project.get("tables")) + _section("时间线", project.get("timeline"))
                + _section("风险与下一步", {"risks": project.get("risks"), "next": project.get("next")})
                + _section("缺失与限制", {"gaps": project.get("gaps"), "missing_fields": project.get("missing_fields")})
                + '<h2>来源与本地原件</h2><div class="grid">' + "".join(source_cards) + '</div>')
        atomic_write(output / "projects" / (project_names[project_raw["id"]] + ".html"),
                     _page(str(project.get("name") or project_raw["id"]), body, "../"))

    incomparable_pairs = overview["incomparable"].get("pairs", [])
    for experiment_raw in registry["experiments"]:
        detail = experiment_detail(registry, experiment_raw["id"])
        experiment = detail["experiment"]
        project_id = experiment["project_id"]
        related = "".join("<li>" + _experiment_link(row, experiment_names, "../") + "</li>"
                          for row in experiment.get("related_experiments", []))
        evidence_cards = [_source_html(sources[row.get("source_id")], evidence_assets, "../")
                          for row in experiment.get("evidence", []) if row.get("source_id") in sources]
        incomparable = [row for row in incomparable_pairs if experiment["id"] in row.get("experiment_ids", [])]
        interpretation = experiment.get("interpretation", {})
        body = (f'<p><a href="../projects/{project_names[project_id]}.html">所属项目：'
                f'{escape(str(experiment.get("project_name") or project_id))}</a></p>'
                f'<div class="notice">证据时间：{escape(str(experiment.get("basic", {}).get("times", {}).get("evidence_at") or "历史缺失"))}；'
                f'{escape(str(experiment.get("basic", {}).get("times", {}).get("date_kind") or "未记录时间口径"))}</div>'
                f'<p>{_mlflow_html(experiment)}</p>'
                + _section("基本信息与状态", experiment.get("basic"))
                + _section("数据集、版本与划分", experiment.get("datasets"))
                + _section("参数、模型与评测协议", experiment.get("design"))
                + _section("执行、日志、失败与异常", {"execution": experiment.get("execution"),
                                                      "anomalies": interpretation.get("anomalies")})
                + _section("指标、文本指标与结果表", experiment.get("results"))
                + _section("结论、负结果、局限、风险与后续行动", interpretation)
                + '<h2>证据与本地原件</h2><div class="grid">' + ("".join(evidence_cards) or '<p>无已登记来源</p>') + '</div>'
                + _section("缺失字段", experiment.get("missing_fields"))
                + _section("不可直接比较", incomparable)
                + f'<h2>相关实验</h2><ul>{related or "<li>无同项目其他实验</li>"}</ul>')
        atomic_write(output / "experiments" / (experiment_names[experiment["id"]] + ".html"),
                     _page(str(experiment.get("basic", {}).get("name") or experiment["id"]), body, "../"))

    completeness = overview.get("completeness", {})
    rows = []
    for row in completeness.get("experiments", []):
        ident = row.get("experiment_id")
        link = f'<a href="experiments/{experiment_names[ident]}.html">{escape(str(ident))}</a>' if ident in experiment_names else escape(str(ident))
        rows.append(f'<tr><td>{link}</td><td>{row.get("recorded_fields", "")}</td><td>{row.get("missing_fields", "")}</td>'
                    f'<td>{row.get("completeness", "")}</td></tr>')
    gaps = overview.get("gaps", {})
    body = ('<div class="notice">完整性只描述字段记录情况，不代表科学质量；空列表可能是明确记录，null 表示未知。</div>'
            '<table><thead><tr><th>实验</th><th>已记录字段</th><th>缺失字段</th><th>完整性</th></tr></thead><tbody>'
            + "".join(rows) + '</tbody></table>' + _section("项目、实验与来源缺失", gaps)
            + _section("来源完整性", completeness.get("sources", {}))
            + _section("原件与原图校验警告", overview["asset_warnings"]))
    atomic_write(output / "completeness.html", _page("完整性与缺失", body))
    return {
        "output": str(output), "projects": len(registry["projects"]),
        "experiments": len(registry["experiments"]), "sources": len(registry["sources"]),
        "html_pages": 3 + len(registry["projects"]) + len(registry["experiments"]),
        "evidence_files": sum(path.is_file() for path in (output / "assets" / "evidence").glob("*")),
        "figure_files": sum(path.is_file() for path in (output / "assets" / "figures").glob("*")),
        "metric_rows": max(0, len(list(csv.reader(csv_text.splitlines()))) - 1),
        "asset_warnings": len(evidence_warnings) + len(figure_warnings),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成便携、可下钻的静态 ELN 报告")
    parser.add_argument("--registry", required=True, help="ELN registry 目录（只读）")
    parser.add_argument("--output", required=True, help="静态报告输出目录")
    args = parser.parse_args(argv)
    result = build_report(args.registry, args.output)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return result


if __name__ == "__main__":
    main()
