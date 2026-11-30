import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import mlflow
import pytest

from research_weekly import mlflow_tools
from research_weekly.mlflow_reader import Reader, RunNotFound


ROOT = Path(__file__).resolve().parents[1]


class LocalServer:
    def __init__(self, root):
        self.root = root
        self.database = root / "tracking.db"
        self.artifacts = root / "artifacts"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.uri = f"http://127.0.0.1:{self.port}"
        self.process = None

    def start(self):
        command = [sys.executable, "-m", "mlflow", "server", "--host", "127.0.0.1", "--port", str(self.port),
                   "--backend-store-uri", "sqlite:///" + self.database.as_posix(),
                   "--serve-artifacts", "--artifacts-destination", str(self.artifacts),
                   "--allowed-hosts", "127.0.0.1:*,localhost:*"]
        environment = {**os.environ, "DO_NOT_TRACK": "true", "MLFLOW_DISABLE_TELEMETRY": "true",
                       "MLFLOW_DISABLE_AGENT_HINT": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        self.log = (self.root / "server.log").open("ab")
        self.process = subprocess.Popen(command, cwd=self.root, env=environment,
                                        stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.log.flush()
                raise RuntimeError("MLflow server exited: " + (self.root / "server.log").read_text(errors="replace"))
            try:
                with urlopen(self.uri + "/health", timeout=1) as response:
                    if response.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("MLflow server did not become healthy")

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.process is not None:
            self.log.close()
            self.process = None


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    controller = LocalServer(tmp_path_factory.mktemp("mlflow-server"))
    controller.start()
    try:
        yield controller
    finally:
        controller.stop()


def run_minimal(server, tmp_path, seed, data_version="synthetic-linear-v1"):
    command = [sys.executable, str(ROOT / "examples/minimal_experiment.py"), "--project", "p1", "--member", "alice",
               "--tracking-uri", server.uri, "--artifact-root", str(tmp_path / "client-artifacts"),
               "--seed", str(seed), "--epochs", "3", "--experiment-id", "registry-exp-1", "--owner", "alice",
               "--eln-path", "ELN/p1/entry.md", "--data-version", data_version]
    environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    environment.update({"DO_NOT_TRACK": "true", "MLFLOW_DISABLE_TELEMETRY": "true",
                        "MLFLOW_HTTP_REQUEST_TIMEOUT": "15", "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "1",
                        "PYTHONIOENCODING": "utf-8"})
    completed = subprocess.run(command, cwd=tmp_path, env=environment, capture_output=True, timeout=90)
    stdout, stderr = completed.stdout.decode("utf-8", "replace"), completed.stderr.decode("utf-8", "replace")
    assert completed.returncode == 0, stdout + stderr
    return json.loads(stdout.strip().splitlines()[-1])


def test_real_mlflow_examples_restart_tools_backfill_and_failure(server, tmp_path):
    first = run_minimal(server, tmp_path, 11)
    run_id = first["run_id"]
    server.stop()
    server.start()
    client = mlflow.MlflowClient(tracking_uri=server.uri)
    persisted = client.get_run(run_id)
    assert persisted.info.status == "FINISHED"
    assert persisted.data.params["seed"] == "11" and persisted.data.params["epochs"] == "3"
    assert persisted.data.tags["research.project_id"] == "p1"
    assert persisted.data.tags["research.member_id"] == "alice"
    assert persisted.data.tags["research.experiment_id"] == "registry-exp-1"
    assert persisted.data.tags["research.owner"] == "alice"
    assert persisted.data.tags["research.data_version"] == "synthetic-linear-v1"
    assert persisted.data.tags["research.eln_path"] == "ELN/p1/entry.md"
    assert "最终训练 MSE" in persisted.data.tags["research.conclusion"]
    assert persisted.data.tags["research.environment"]
    assert len(client.get_metric_history(run_id, "train_loss")) == 3
    assert [point.step for point in client.get_metric_history(run_id, "train_loss")] == [1, 2, 3]
    for directory, filename in (("config", "config.json"), ("model", "model.json"),
                                ("charts", "loss.svg"), ("logs", "run.log")):
        assert client.list_artifacts(run_id, directory)[0].path == directory + "/" + filename
        downloaded = Path(client.download_artifacts(run_id, directory + "/" + filename,
                                                   str(tmp_path / "downloads")))
        content = downloaded.read_text(encoding="utf-8")
        assert content
        if filename.endswith(".json"):
            assert isinstance(json.loads(content), dict)
        if filename.endswith(".svg"):
            assert "<polyline" in content
        if filename.endswith(".log"):
            assert "epoch=3" in content

    second = run_minimal(server, tmp_path, 12)
    rows = mlflow_tools.search_runs("p1", "alice", status="finished", limit=10, tracking_uri=server.uri)
    assert {row["id"] for row in rows} == {run_id, second["run_id"]}
    filtered = mlflow_tools.search_runs("p1", "alice", filter_string="params.seed = '11'",
                                       tracking_uri=server.uri)
    assert [row["id"] for row in filtered] == [run_id]
    comparison = mlflow_tools.compare_runs(rows, "validation_loss")
    assert len(comparison["comparable"]) == 2 and not comparison["incomparable"]
    assert {row["rank"] for row in comparison["comparable"]} == {1, 2}

    with mlflow_tools.start_run("p1", "alice", tracking_uri=server.uri, name="other-data",
                                config={"purpose": "incomparability check"}, params={"seed": 13},
                                data_version="other-data", data_split="fixed-test",
                                evaluation_protocol="fixed-synthetic-mse") as other_run:
        mlflow.log_metric("validation_loss", 0.25, step=1)
        mlflow.set_tags({"research.metric.validation_loss.unit": "dimensionless",
                         "research.metric.validation_loss.aggregation": "last",
                         "research.metric.validation_loss.direction": "min"})
    rows = mlflow_tools.search_runs("p1", "alice", tracking_uri=server.uri)
    normal_rows = [row for row in rows if row["id"] != other_run.info.run_id]
    other_row = next(row for row in rows if row["id"] == other_run.info.run_id)
    comparison = mlflow_tools.compare_runs(normal_rows + [other_row], "validation_loss")
    assert any(row["run_id"] == other_run.info.run_id and "comparison_semantics_mismatch" in row["reasons"]
               for row in comparison["incomparable"])
    exported = mlflow_tools.export_runs(rows, tmp_path / "export/runs.json", tmp_path / "export/metrics.csv",
                                        tracking_uri=server.uri)
    assert exported["run_count"] == 3 and exported["metric_point_count"] == 13
    exported_rows = json.loads((tmp_path / "export/runs.json").read_text(encoding="utf-8"))
    assert any(len(row["metric_history"].get("train_loss", [])) == 3 for row in exported_rows)
    assert (tmp_path / "export/metrics.csv").read_text(encoding="utf-8").count("train_loss") >= 6

    reader = Reader({"notebooks": {"tracking_uri": server.uri,
                                  "tracking_public_url": "https://notebook.example/mlflow"}}, "p1", "alice")
    projected = reader.check_run(run_id)
    assert projected["mlflow_run_url"].startswith("https://notebook.example/mlflow/#/experiments/")
    assert projected["data_version"] == "synthetic-linear-v1" and projected["eln_path"] == "ELN/p1/entry.md"
    with pytest.raises(RunNotFound):
        Reader({"notebooks": {"tracking_uri": server.uri}}, "p1", "bob").check_run(run_id)
    linked = mlflow_tools.update_eln_link(run_id, "ELN/p1/corrected.md", tracking_uri=server.uri)
    assert linked["eln_path"] == "ELN/p1/corrected.md"

    with pytest.raises(RuntimeError, match="secret-token"):
        with mlflow_tools.start_run("p1", "alice", tracking_uri=server.uri, name="failed-example",
                                    config={"mode": "failure test"}, data_version="synthetic-linear-v1",
                                    data_split="fixed-test", evaluation_protocol="fixed-synthetic-mse") as failed_run:
            mlflow.log_metric("validation_loss", 1.0, step=1)
            raise RuntimeError("secret-token must not be copied")
    failed = client.get_run(failed_run.info.run_id)
    assert failed.info.status == "FAILED" and failed.data.tags["research.error.type"] == "RuntimeError"
    assert "secret-token" not in json.dumps(failed.data.tags)
    assert mlflow_tools.search_runs("p1", "alice", status="FAILED", tracking_uri=server.uri)[0]["id"] == failed_run.info.run_id
    assert mlflow_tools.check_connection(server.uri)["ok"] is True
    assert mlflow_tools.check_connection(server.uri)["mlflow_version"] == "3.18.0"

    source = tmp_path / "registry-source.json"
    source.write_text('{"observed": true, "note": "real source fixture"}\n', encoding="utf-8")
    record = {"project_id": "p1", "member_id": "alice", "experiment_id": "depalign-real-1",
              "name": "DepAlign historical evaluation", "date": "2025-02-03",
              "research_direction": "depalign-final", "hypothesis": "registry hypothesis",
              "data_version": "depalign-v3", "data_split": "subject-independent-test",
              "evaluation_protocol": "registry-protocol-v2", "params": {"seed": 23},
              "metrics": {"ccc": {"value": 0.625, "step": 4, "unit": "dimensionless",
                                   "aggregation": "last", "direction": "max"}},
              "conclusion": "registry conclusion"}
    original = copy.deepcopy(record)
    mapping_path = tmp_path / "backfill/mapping.json"
    imported = mlflow_tools.backfill_record(record, [source], mapping_path=mapping_path, tracking_uri=server.uri)
    repeated = mlflow_tools.backfill_record(record, [source], mapping_path=mapping_path, tracking_uri=server.uri)
    assert imported["created"] is True and repeated["created"] is False
    assert imported["run_id"] == repeated["run_id"] and record == original
    assert imported["sources"][0]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    historical = client.get_run(imported["run_id"])
    assert historical.info.experiment_id == client.get_experiment_by_name("research/p1/history").experiment_id
    assert historical.info.start_time == int(datetime(2025, 2, 3, tzinfo=timezone.utc).timestamp() * 1000)
    assert historical.data.tags["research.backfill"] == "true"
    assert historical.data.tags["research.backfill.historical_date"].startswith("2025-02-03")
    assert historical.data.tags["research.backfill.recorded_at"] == imported["recorded_at"]
    assert source.name in historical.data.tags["research.backfill.source.0"]
    assert historical.data.metrics["ccc"] == 0.625
    assert client.get_metric_history(imported["run_id"], "ccc")[0].step == 4
    assert client.list_artifacts(imported["run_id"], "backfill")[0].path == "backfill/mapping.json"
    assert json.loads(mapping_path.read_text(encoding="utf-8"))["record"] == original
