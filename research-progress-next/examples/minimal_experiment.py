#!/usr/bin/env python
"""Deterministic synthetic regression; copy this file beside tracking.py or install research_weekly."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import sys
import tempfile

import mlflow

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if (PROJECT_ROOT / "research_weekly").is_dir():
    sys.path.insert(0, str(PROJECT_ROOT))
try:
    from research_weekly.tracking import experiment_name, notebook_run
except ImportError:
    from tracking import experiment_name, notebook_run


def build_parser():
    parser = argparse.ArgumentParser(description="记录一个可复现的合成线性回归 MLflow 运行")
    parser.add_argument("--project", default="demo")
    parser.add_argument("--member", default="demo")
    parser.add_argument("--tracking-uri", default=os.getenv("MLFLOW_TRACKING_URI", "sqlite:///var/mlflow/tracking.db"))
    parser.add_argument("--public-url", default=os.getenv("MLFLOW_TRACKING_PUBLIC_URL"))
    parser.add_argument("--artifact-root", default="var/mlflow/artifacts")
    parser.add_argument("--name", default="minimal-regression")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=0.1)
    parser.add_argument("--data-version", default="synthetic-linear-v1")
    parser.add_argument("--experiment-id")
    parser.add_argument("--owner")
    parser.add_argument("--research-direction", default="MLflow 接入验证")
    parser.add_argument("--hypothesis", default="梯度更新应降低固定合成训练集上的均方误差")
    parser.add_argument("--eln-path")
    parser.add_argument("--conclusion")
    parser.add_argument("--evaluation-protocol", default="fixed-synthetic-mse")
    parser.add_argument("--data-split", default="train:x=0.00..0.79;validation:x=0.80..0.99")
    parser.add_argument("--fail", action="store_true", help="在首步后故意失败，用于验证失败记录")
    return parser


def _run_url(args, run):
    base = args.public_url or (args.tracking_uri if args.tracking_uri.startswith(("http://", "https://")) else None)
    if not base:
        return None
    return base.rstrip("/") + "/#/experiments/" + run.info.experiment_id + "/runs/" + run.info.run_id


def _svg(points):
    width, height, pad = 640, 360, 48
    maximum = max(value for _, value in points) or 1.0
    minimum = min(value for _, value in points)
    span = maximum - minimum or 1.0
    coordinates = []
    for index, (step, value) in enumerate(points):
        x = pad + index * (width - 2 * pad) / max(1, len(points) - 1)
        y = height - pad - (value - minimum) * (height - 2 * pad) / span
        coordinates.append(f"{x:.2f},{y:.2f}")
    circles = "".join(f'<circle cx="{xy.split(",")[0]}" cy="{xy.split(",")[1]}" r="3"/>'
                      for xy in coordinates)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            '<rect width="100%" height="100%" fill="white"/>'
            f'<line x1="{pad}" y1="{height-pad}" x2="{width-pad}" y2="{height-pad}" stroke="black"/>'
            f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height-pad}" stroke="black"/>'
            '<text x="320" y="342" text-anchor="middle" font-family="sans-serif" font-size="14">Epoch</text>'
            '<text x="16" y="180" transform="rotate(-90 16 180)" text-anchor="middle" font-family="sans-serif" font-size="14">Training MSE</text>'
            f'<polyline points="{" ".join(coordinates)}" fill="none" stroke="#2563eb" stroke-width="2"/>'
            f'<g fill="#2563eb">{circles}</g></svg>')


def run_experiment(args):
    if args.epochs < 1 or not math.isfinite(args.learning_rate) or args.learning_rate <= 0:
        raise ValueError("epochs 必须为正整数，learning-rate 必须为有限正数")
    os.environ["MLFLOW_TRACKING_URI"] = args.tracking_uri
    mlflow.set_tracking_uri(args.tracking_uri)
    name = experiment_name(args.project, args.member)
    if mlflow.get_experiment_by_name(name) is None:
        mlflow.create_experiment(name, artifact_location=Path(args.artifact_root).resolve().as_uri())
    config = {"seed": args.seed, "epochs": args.epochs, "learning_rate": args.learning_rate,
              "data_version": args.data_version, "evaluation_protocol": args.evaluation_protocol,
              "data_split": args.data_split, "model": "full-batch linear gradient descent",
              "target": "y=2*x+1", "train_count": 80, "validation_count": 20}
    train = [(index / 100, 2 * (index / 100) + 1) for index in range(80)]
    validation = [(index / 100, 2 * (index / 100) + 1) for index in range(80, 100)]
    rng = random.Random(args.seed)
    weight, bias = rng.uniform(-0.1, 0.1), rng.uniform(-0.1, 0.1)
    losses = []
    with notebook_run(args.project, args.member, name=args.name, data_version=args.data_version,
                      experiment_id=args.experiment_id, owner=args.owner,
                      research_direction=args.research_direction, hypothesis=args.hypothesis,
                      eln_path=args.eln_path, evaluation_protocol=args.evaluation_protocol,
                      data_split=args.data_split) as run:
        mlflow.log_dict(config, "config/config.json")
        mlflow.log_params({"seed": args.seed, "epochs": args.epochs, "learning_rate": args.learning_rate})
        for metric in ("train_loss", "validation_loss"):
            mlflow.set_tags({"research.metric." + metric + ".unit": "dimensionless",
                             "research.metric." + metric + ".aggregation": "last",
                             "research.metric." + metric + ".direction": "min"})
        for epoch in range(1, args.epochs + 1):
            gradient_weight = 2 * sum((weight * x + bias - y) * x for x, y in train) / len(train)
            gradient_bias = 2 * sum(weight * x + bias - y for x, y in train) / len(train)
            weight -= args.learning_rate * gradient_weight
            bias -= args.learning_rate * gradient_bias
            train_loss = sum((weight * x + bias - y) ** 2 for x, y in train) / len(train)
            validation_loss = sum((weight * x + bias - y) ** 2 for x, y in validation) / len(validation)
            mlflow.log_metrics({"train_loss": train_loss, "validation_loss": validation_loss}, step=epoch)
            losses.append((epoch, train_loss))
            if args.fail:
                raise RuntimeError("intentional example failure")
        conclusion = args.conclusion or (f"合成数据上最终训练 MSE={losses[-1][1]:.8f}，"
                                         f"验证 MSE={validation_loss:.8f}；不代表真实科研数据效果。")
        mlflow.set_tag("research.conclusion", conclusion)
        mlflow.log_dict({"weight": weight, "bias": bias, "seed": args.seed,
                         "objective": "mean_squared_error"}, "model/model.json")
        with tempfile.TemporaryDirectory(prefix="minimal-mlflow-") as directory:
            chart = Path(directory) / "loss.svg"
            chart.write_text(_svg(losses), encoding="utf-8")
            mlflow.log_artifact(str(chart), artifact_path="charts")
            log = Path(directory) / "run.log"
            log.write_text("".join(f"epoch={epoch} train_loss={loss:.12g}\n" for epoch, loss in losses),
                           encoding="utf-8")
            mlflow.log_artifact(str(log), artifact_path="logs")
        return {"run_id": run.info.run_id, "mlflow_experiment_id": run.info.experiment_id,
                "mlflow_run_url": _run_url(args, run), "conclusion": conclusion}


def utf8_console():
    # MLflow 3.18 prints a runner emoji when a fluent run ends; Windows consoles may default to GBK.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(arguments=None):
    utf8_console()
    args = build_parser().parse_args(arguments)
    print(json.dumps(run_experiment(args), ensure_ascii=False))


if __name__ == "__main__":
    main()
