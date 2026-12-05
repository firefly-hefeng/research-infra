import json

import pytest

from research_weekly import project_inventory_evidence as evidence
from research_weekly.model_api import ModelOutputError, ModelUnavailable


def config(tmp_path):
    return {"roots": {"state": tmp_path}, "summary": {"model": "test"}}


def diagnostic(tmp_path):
    return json.loads(next((tmp_path / "project-card-source-diagnostics").glob("*.json")).read_text())


def test_selection_repair_receives_failed_ids_and_error(tmp_path, monkeypatch):
    calls = []

    def provider(settings, messages, **kwargs):
        calls.append(json.loads(json.dumps(messages)))
        return {"items": [9]} if len(calls) == 1 else {"items": [0]}

    monkeypatch.setattr(evidence, "complete_json", provider)
    assert evidence._selection(config(tmp_path), "P", ["有来源的结果。"] ) == ["有来源的结果。"]
    assert json.loads(calls[1][-2]["content"]) == {"items": [9]}
    assert calls[1][-2]["role"] == "assistant"
    assert "校验错误" in json.loads(calls[1][-1]["content"])
    receipt = diagnostic(tmp_path)
    assert receipt["status"] == "generated"
    assert receipt["attempts"] == 2
    assert len(receipt["failures"]) == 1


def test_network_failures_retry_three_times_then_extract_current_sources(tmp_path, monkeypatch):
    calls = []

    def unavailable(*args, **kwargs):
        calls.append(True)
        raise ValueError("provider network failure with secret")

    monkeypatch.setattr(evidence, "complete_json", unavailable)
    cfg = config(tmp_path)
    candidates = ["原文一。", "原文二。", "原文三。"]
    assert evidence._selection(cfg, "P", candidates) == candidates[:2]
    assert len(calls) == 4
    receipt = diagnostic(tmp_path)
    assert receipt["status"] == "extractive"
    assert receipt["attempts"] == 4
    assert len(receipt["failures"]) == 4
    assert "secret" not in json.dumps(receipt)
    # Extractive fallback is not treated as a validated model cache next time.
    assert evidence._selection(cfg, "P", candidates) == candidates[:2]
    assert len(calls) == 8


def test_unavailable_configuration_is_not_silently_downgraded(tmp_path, monkeypatch):
    calls = []

    def disabled(*args, **kwargs):
        calls.append(True)
        raise ModelUnavailable("no approved model")

    monkeypatch.setattr(evidence, "complete_json", disabled)
    with pytest.raises(ModelUnavailable):
        evidence._selection(config(tmp_path), "P", ["原文。"])
    assert len(calls) == 1
    assert not (tmp_path / "project-card-source-choices").exists()


def test_diagnostics_discard_unsolicited_text_and_reasoning(tmp_path, monkeypatch):
    def malformed(*args, **kwargs):
        return {"items": ["sk-secret"], "reasoning_content": "private thinking", "api_key": "private key"}

    monkeypatch.setattr(evidence, "complete_json", malformed)
    assert evidence._selection(config(tmp_path), "P", ["原文。"] ) == ["原文。"]
    receipt = diagnostic(tmp_path)
    serialized = json.dumps(receipt)
    assert "secret" not in serialized and "thinking" not in serialized and "private" not in serialized
    assert receipt["failures"][0]["response"] == {"items": [{"invalid_type": "str"}]}


def test_truncated_output_can_recover_on_last_retry(tmp_path, monkeypatch):
    calls = []

    def truncated_then_valid(*args, **kwargs):
        calls.append(True)
        if len(calls) < 4:
            raise ModelOutputError("truncated")
        return {"items": [0]}

    monkeypatch.setattr(evidence, "complete_json", truncated_then_valid)
    assert evidence._selection(config(tmp_path), "P", ["原文。"] ) == ["原文。"]
    receipt = diagnostic(tmp_path)
    assert receipt["status"] == "generated" and receipt["attempts"] == 4
    assert len(receipt["failures"]) == 3


def test_corrupt_cache_is_rebuilt_from_current_candidates(tmp_path, monkeypatch):
    from hashlib import sha256

    path = tmp_path / "project-card-source-choices" / (sha256(b"P").hexdigest() + ".json")
    path.parent.mkdir()
    path.write_text("not-json")
    monkeypatch.setattr(evidence, "complete_json", lambda *args, **kwargs: {"items": [0]})
    assert evidence._selection(config(tmp_path), "P", ["原文。"] ) == ["原文。"]
    assert json.loads(path.read_text())["mode"] == "api"


def test_expired_run_deadline_uses_sources_without_another_model_call(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "monotonic", lambda: 100)
    monkeypatch.setattr(evidence, "complete_json", lambda *args, **kwargs: pytest.fail("deadline already expired"))
    cfg = config(tmp_path)
    cfg["project_cards"] = {"deadline_monotonic": 99}
    assert evidence._selection(cfg, "P", ["原文。"] ) == ["原文。"]
    receipt = diagnostic(tmp_path)
    assert receipt["status"] == "extractive" and receipt["attempts"] == 0


def test_model_timeout_is_bounded_by_remaining_run_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "monotonic", lambda: 100)
    settings_seen = []

    def provider(settings, *args, **kwargs):
        settings_seen.append(settings)
        return {"items": [0]}

    monkeypatch.setattr(evidence, "complete_json", provider)
    cfg = config(tmp_path)
    cfg["summary"]["timeout_seconds"] = 300
    cfg["project_cards"] = {"deadline_monotonic": 112}
    assert evidence._selection(cfg, "P", ["原文。"] ) == ["原文。"]
    assert settings_seen[0]["timeout_seconds"] == 12
    assert cfg["summary"]["timeout_seconds"] == 300
