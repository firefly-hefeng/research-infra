#!/usr/bin/env python
"""Search, export and optionally compare runs without contacting a default remote server."""
import argparse
import json
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if (PROJECT_ROOT / "research_weekly").is_dir():
    sys.path.insert(0, str(PROJECT_ROOT))
from research_weekly.mlflow_tools import compare_runs, export_runs, search_runs


def main(arguments=None):
    parser = argparse.ArgumentParser(description="查询并导出同一项目成员的 MLflow 运行")
    parser.add_argument("--project", required=True)
    parser.add_argument("--member", required=True)
    parser.add_argument("--tracking-uri", default=os.getenv("MLFLOW_TRACKING_URI"))
    parser.add_argument("--public-url", default=os.getenv("MLFLOW_TRACKING_PUBLIC_URL"))
    parser.add_argument("--status", choices=("SCHEDULED", "RUNNING", "FINISHED", "FAILED", "KILLED"))
    parser.add_argument("--filter", dest="filter_string")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--json", default="var/mlflow-exports/runs.json")
    parser.add_argument("--csv", default="var/mlflow-exports/metrics.csv")
    parser.add_argument("--metric", help="指定后才比较；缺少同口径元数据的运行会列为 incomparable")
    parser.add_argument("--unit")
    parser.add_argument("--aggregation")
    parser.add_argument("--direction", choices=("min", "max", "lower", "higher"))
    args = parser.parse_args(arguments)
    rows = search_runs(args.project, args.member, status=args.status, filter_string=args.filter_string,
                       limit=args.limit, tracking_uri=args.tracking_uri, public_url=args.public_url)
    exported = export_runs(rows, args.json, args.csv, tracking_uri=args.tracking_uri)
    result = {"run_ids": [row["id"] for row in rows], "export": exported}
    if args.metric:
        result["comparison"] = compare_runs(rows, args.metric, unit=args.unit,
                                            aggregation=args.aggregation, direction=args.direction)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
