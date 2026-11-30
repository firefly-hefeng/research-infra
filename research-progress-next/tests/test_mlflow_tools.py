import copy
import csv
import json

import pytest

from research_weekly import mlflow_tools, tracking
from research_weekly.mlflow_reader import project_run


def row(run_id, value, **overrides):
    result = {"id": run_id, "metrics": {"score": value}, "data_version": "data-v1",
              "data_split": "fixed-test", "evaluation_protocol": "protocol-v1",
              "metric_metadata": {"score": {"unit": "dimensionless", "aggregation": "mean", "direction": "max"}}}
    result.update(overrides)
    return result


def test_compare_runs_ranks_only_identical_semantics():
    first, second, third = row("first", 0.7), row("second", 0.9), row("third", 0.8, data_version="data-v2")
    original = copy.deepcopy([first, second, third])
    result = mlflow_tools.compare_runs([first, second, third], "score")
    assert result["baseline_run_id"] == "first"
    assert [(item["run_id"], item["rank"], item["delta"]) for item in result["comparable"]] == [
        ("second", 1, pytest.approx(0.2)), ("first", 2, 0.0)]
    assert result["incomparable"] == [{"run_id": "third", "reasons": ["comparison_semantics_mismatch"]}]
    assert [first, second, third] == original


@pytest.mark.parametrize("field", ["data_version", "data_split", "evaluation_protocol"])
def test_compare_runs_rejects_missing_protocol_fields(field):
    result = mlflow_tools.compare_runs([row("a", 1, **{field: None}), row("b", 2)], "score")
    assert not result["comparable"]
    assert "missing_" + field in result["incomparable"][0]["reasons"]


def test_compare_runs_rejects_missing_metric_metadata():
    result = mlflow_tools.compare_runs([row("a", 1, metric_metadata={})], "score")
    assert result["incomparable"][0]["reasons"] == ["missing_unit", "missing_aggregation", "missing_direction"]


def test_standard_projection_and_public_run_url():
    tags = {"research.project_id": "p", "research.member_id": "m", "research.experiment_id": "experiment-7",
            "research.owner": "owner", "research.research_direction": "direction", "research.hypothesis": "hypothesis",
            "research.data_version": "data", "research.data_split": "split", "research.evaluation_protocol": "protocol",
            "research.code_version": "code", "research.eln_path": "ELN/entry.md", "research.conclusion": "observed",
            "research.backfill": "true", "research.metric.score.unit": "ms",
            "research.metric.score.aggregation": "median", "research.metric.score.direction": "min"}
    run = {"info": {"run_id": "r/1", "experiment_id": "4"}, "data": {
        "tags": [{"key": key, "value": value} for key, value in tags.items()]}}
    result = project_run(run, "https://example.test/mlflow/")
    assert result["experiment_id"] == "experiment-7" and result["owner"] == "owner"
    assert result["eln_path"] == "ELN/entry.md" and result["backfill"] is True
    assert result["metric_metadata"]["score"] == {"unit": "ms", "aggregation": "median", "direction": "min"}
    assert result["mlflow_run_url"] == "https://example.test/mlflow/#/experiments/4/runs/r%2F1"


def test_failure_projection_never_copies_exception_message():
    class FakeMlflow:
        def set_tags(self, tags):
            self.tags = tags
    fake = FakeMlflow()
    tracking.record_failure(fake, RuntimeError("password=do-not-store"))
    assert fake.tags["research.error.type"] == "RuntimeError"
    assert "do-not-store" not in json.dumps(fake.tags)


def test_offline_export_writes_latest_metric_long_table(tmp_path):
    output = mlflow_tools.export_runs([row("run-1", 0.5)], tmp_path / "runs.json", tmp_path / "metrics.csv",
                                      include_history=False)
    assert output["metric_point_count"] == 1
    exported = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    assert exported[0]["metric_history"]["score"][0]["value"] == 0.5
    with (tmp_path / "metrics.csv").open(encoding="utf-8", newline="") as stream:
        assert list(csv.DictReader(stream))[0]["run_id"] == "run-1"


def test_search_rejects_unbounded_or_malformed_requests_before_connecting():
    with pytest.raises(ValueError):
        mlflow_tools.search_runs("p", "m", limit=0)
    with pytest.raises(ValueError):
        mlflow_tools.search_runs("p", "m", status="unknown")
    with pytest.raises(ValueError):
        mlflow_tools.search_runs("p", "m", filter_string="bad\nfilter")


def test_connection_info_redacts_uri_credentials():
    result = mlflow_tools.connection_info("https://user:password@example.test/mlflow?token=secret")
    assert result["tracking_uri"] == "https://example.test/mlflow"
    assert "password" not in json.dumps(result) and "secret" not in json.dumps(result)
