from copy import deepcopy

from research_weekly.eln_model import (
    BASIC_FIELDS,
    DATASET_FIELDS,
    DESIGN_FIELDS,
    EXECUTION_FIELDS,
    HISTORICAL_MISSING,
    INTERPRETATION_FIELDS,
    RESULT_FIELDS,
    SCHEMA_VERSION,
    assess_comparability,
    can_rank,
    normalize_experiment,
    normalize_project,
    normalize_source,
    validate_experiment,
    validate_source,
)


def complete_experiment(experiment_id="E-1"):
    return normalize_experiment({
        "id": experiment_id,
        "project_id": "P-1",
        "basic": {
            "project": {"id": "P-1", "name": "项目"},
            "experiment": {"id": experiment_id, "kind": "run"},
            "name": "对照实验",
        },
        "datasets": [{
            "name": "dataset-a", "source": "registry", "version": "v1",
            "path": "/data/a", "split": {"test": "subject-independent"},
        }],
        "design": {"comparison": {"protocol": "frozen-protocol"}},
        "results": {"metrics": [{"name": "AUC", "value": 0.8,
                                 "unit": "ratio", "aggregation": "subject_mean"}]},
    })


def test_historical_none_and_missing_reason_cover_full_shape():
    experiment = normalize_experiment({
        "id": "hist-P-1-001", "project_id": "P-1", "name": "历史结果",
        "results": {"metrics": "AUC 0.81（原文）"},
    }, historical=True)
    assert experiment["schema_version"] == SCHEMA_VERSION
    assert set(experiment["basic"]) == set(BASIC_FIELDS)
    assert set(experiment["design"]) == set(DESIGN_FIELDS)
    assert set(experiment["execution"]) == set(EXECUTION_FIELDS)
    assert set(experiment["results"]) == set(RESULT_FIELDS)
    assert set(experiment["interpretation"]) == set(INTERPRETATION_FIELDS)
    assert experiment["basic"]["times"]["started_at"] is None
    assert experiment["results"]["metrics"] == []
    assert experiment["results"]["metric_text"] == "AUC 0.81（原文）"
    assert not validate_experiment(experiment)
    missing = {row["field"]: row["reason"] for row in experiment["missing_fields"]}
    assert missing["basic.times.started_at"] == HISTORICAL_MISSING
    assert missing["design.params"] == HISTORICAL_MISSING
    assert set(complete_experiment()["datasets"][0]) == set(DATASET_FIELDS)


def test_project_history_is_not_training_run_and_source_validation():
    project = normalize_project({"id": "P-1", "name": "项目", "history_records": [{"id": "H-1"}]}, historical=True)
    assert project["history_records"][0]["record_type"] == "catalogue_history"
    assert project["history_records"][0]["training_run"] is False
    source = normalize_source({"id": "S-1", "path": "/remote/file", "sha256": "bad"}, historical=True)
    assert validate_source(source) == ["sha256"]
    assert source["availability"] == "remote_only_unavailable"


def test_comparability_requires_aligned_protocol_and_numeric_metric():
    left = complete_experiment("E-1")
    right = complete_experiment("E-2")
    right["results"]["metrics"][0]["value"] = 0.7
    assessment = assess_comparability([left, right], metric_name="AUC")
    assert assessment["comparable"] and assessment["rankable"]
    assert can_rank([left, right], metric_name="AUC")

    unknown = deepcopy(right)
    unknown["datasets"][0]["version"] = None
    assert not can_rank([left, unknown], metric_name="AUC")
    assert "dataset_version_unknown" in assess_comparability([left, unknown])["reasons"]

    mismatch = deepcopy(right)
    mismatch["datasets"][0]["split"] = {"test": "random"}
    mismatch_assessment = assess_comparability([left, mismatch], metric_name="AUC")
    assert not mismatch_assessment["comparable"]
    assert not mismatch_assessment["rankable"]

    wrong_unit = deepcopy(right)
    wrong_unit["results"]["metrics"][0]["unit"] = "percent"
    assert not can_rank([left, wrong_unit], metric_name="AUC")


def test_missing_metric_metadata_or_prose_cannot_rank():
    left = complete_experiment("E-1")
    right = complete_experiment("E-2")
    right["results"]["metrics"][0]["aggregation"] = None
    assert not can_rank([left, right], metric_name="AUC")
    prose = normalize_experiment({"id": "E-3", "project_id": "P-1", "name": "文本",
                                  "results": {"metrics": "约 0.8"}}, historical=True)
    assert not can_rank([left, prose], metric_name="AUC")
    assert prose["results"]["metric_text"] == "约 0.8"
