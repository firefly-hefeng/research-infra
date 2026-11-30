#!/usr/bin/env python
"""Backfill a real registry experiment JSON; this example never supplies synthetic metrics."""
import argparse
import copy
import json
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if (PROJECT_ROOT / "research_weekly").is_dir():
    sys.path.insert(0, str(PROJECT_ROOT))
from research_weekly.mlflow_tools import backfill_record


def main(arguments=None):
    parser = argparse.ArgumentParser(description="将真实 registry 实验 JSON 幂等补录到项目 history")
    parser.add_argument("--record", required=True, help="含 project_id/member_id/历史日期/真实 metrics 的 JSON")
    parser.add_argument("--source", action="append", required=True, help="来源文件；可重复，将记录路径和 SHA-256")
    parser.add_argument("--mapping", required=True, help="要写出的新 mapping JSON，不覆盖其他内容")
    parser.add_argument("--tracking-uri", default=os.getenv("MLFLOW_TRACKING_URI"))
    parser.add_argument("--public-url", default=os.getenv("MLFLOW_TRACKING_PUBLIC_URL"))
    parser.add_argument("--project", help="仅当原记录缺 project_id 时补充")
    parser.add_argument("--member", help="仅当原记录缺 member_id 时补充")
    args = parser.parse_args(arguments)
    with Path(args.record).open(encoding="utf-8") as stream:
        original = json.load(stream)
    if not isinstance(original, dict):
        parser.error("record JSON 顶层必须是对象")
    record = copy.deepcopy(original)
    if not record.get("project_id") and args.project:
        record["project_id"] = args.project
    if not record.get("member_id") and args.member:
        record["member_id"] = args.member
    result = backfill_record(record, args.source, mapping_path=args.mapping,
                             tracking_uri=args.tracking_uri, public_url=args.public_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
