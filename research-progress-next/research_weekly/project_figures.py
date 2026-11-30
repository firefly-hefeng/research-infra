"""Serve curated team figures; import only named aggregate records from shared releases."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from flask import Blueprint, abort, current_app, jsonify, send_file

from .core import atomic_write_bytes, child, load_config, read_text, write_json
from .daily_reports import team_sharing_enabled

blueprint = Blueprint("project_figures", __name__, url_prefix="/api/team/project-figures")
S20 = Path("dengjixuan/ad_s20_20261111")
RMS = Path("liusizhe/rms-aqa-spatial-omni-20261025/runs/moss-w_only-s3407-C")
EXPLAIN = Path("dengjixuan/ad_explainability_20261128_v1/verification")
MOSS = Path("yanzicheng/MOSS")
# This reviewed release image contains the upstream model diagram, not a recording or prediction.
MOSS_SHA256 = "41d733ca1f4d7cc0dd11e59ffc1c4fb54559572ca920fa536f33c4650d729579"
ATTACHMENTS = {"architecture.png": "image/png", "LICENSE.txt": "text/plain"}


def figure_root():
    cfg = current_app.config["RESEARCH"]
    if not team_sharing_enabled(cfg):
        abort(403)
    return child(cfg["roots"]["state"], "project-figures")


def installed_figures(root):
    manifest = child(root, "index.json")
    figures = json.loads(read_text(manifest)) if manifest.is_file() else {}
    if not all(child(root, name).is_file() for name in ATTACHMENTS):
        figures.pop("PIPE-MOSS-DIAR", None)
    return figures


@blueprint.get("")
def catalog():
    return jsonify(installed_figures(figure_root()))


@blueprint.get("/PIPE-MOSS-DIAR/<name>")
def moss_asset(name):
    root = figure_root()
    if name not in ATTACHMENTS or "PIPE-MOSS-DIAR" not in installed_figures(root):
        abort(404)
    return send_file(child(root, name), mimetype=ATTACHMENTS[name])


def release_sizes(source):
    manifest = json.loads(read_text(source / "manifests/weights_runtime.manifest.json"))
    accepted = json.loads(read_text(source / "acceptance.json"))
    files = manifest["files"]
    count, total = manifest["file_count"], manifest["total_bytes"]
    if (count != len(files) or count != accepted["weights_verified"]
            or total != sum(file["size"] for file in files)):
        raise ValueError("S20 发布清单与验收记录不一致")
    groups = sorted(([g["name"], g["files"], g["bytes"]] for g in manifest["model_groups"]),
                    key=lambda row: -row[2])
    remaining_count = count - sum(row[1] for row in groups)
    remaining_bytes = total - sum(row[2] for row in groups)
    if remaining_count < 0 or remaining_bytes < 0 or (remaining_bytes and not remaining_count):
        raise ValueError("S20 分组计数超过发布总数")
    if remaining_count:
        groups.append(["其余清单文件", remaining_count, remaining_bytes])
    return groups


def rms_values(source):
    rows = []
    for path in source.glob("metrics-step-*.json"):
        match = re.fullmatch(r"metrics-step-([0-9]+)\.json", path.name)
        if not match:
            continue
        result = json.loads(read_text(path))
        scores = []
        for task in ("SL", "SR"):
            entry = result[task]
            good = entry["gs2"]
            if (entry["n"] != 128 or type(good) is not int or not 0 <= good <= 128
                    or entry["A_gs2"] != good / 128):
                raise ValueError(f"{path.name} 的验证样本或指标口径已变化")
            scores.append(good)
        rows.append([int(match[1]), *scores])
    return sorted(rows)


def bundle_counts(source):
    suite = ElementTree.fromstring(read_text(source / "test_results.xml"))
    counts = Counter()
    groups = {"tests.test_report_contract": "报告契约", "tests.test_client": "客户端"}
    for case in suite.iter("testcase"):
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            raise ValueError("验收存在未通过或跳过的测试，请重新核对")
        counts[groups[case.attrib["classname"]]] += 1
    summary = json.loads(read_text(source / "summary.json"))
    if summary["status"] != "passed" or not counts or sum(counts.values()) != summary["tests"]:
        raise ValueError("验收汇总和逐项测试记录不一致")
    return list(counts.items())


def install(public, state):
    """Rebuild this optional snapshot from the named source directories available on disk."""
    root = child(state, "project-figures")
    figures = {}
    if (public / S20 / "manifests/weights_runtime.manifest.json").is_file():
        figures["AD-S20"] = {"rows": release_sizes(public / S20)}
    rows = rms_values(public / RMS)
    if len(rows) >= 2:
        figures["RES-SPATIAL-AQA"] = {"rows": rows}
    if (public / EXPLAIN / "test_results.xml").is_file():
        figures["AD-EXPLAIN"] = {"rows": bundle_counts(public / EXPLAIN)}
    moss = public / MOSS
    image = moss / "assets/Model_Architecture.png"
    if image.is_file():
        png = image.read_bytes()
        if hashlib.sha256(png).hexdigest() != MOSS_SHA256:
            raise ValueError("MOSS 架构图已更新，需要重新核对图源")
        license_text = read_text(moss / "LICENSE")
        atomic_write_bytes(child(root, "architecture.png"), png)
        atomic_write_bytes(child(root, "LICENSE.txt"), license_text.encode())
        figures["PIPE-MOSS-DIAR"] = {}
    write_json(child(root, "index.json"), figures)
    return figures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--public-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.public_root.is_dir():
        parser.error("无法读取已登记的共享目录")
    installed = install(args.public_root, load_config(args.config)["roots"]["state"])
    print("已收录", len(installed), "个项目的图")
