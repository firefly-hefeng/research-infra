import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_weekly_units_are_persistent_locked_oneshots():
    scan = (ROOT / "deploy/research-results-scan.service").read_text(encoding="utf-8")
    weekly = (ROOT / "deploy/research-results-weekly.service").read_text(encoding="utf-8")
    for unit in (scan, weekly):
        assert "Type=oneshot" in unit
        assert "flock -n" in unit
        assert "ProtectSystem=strict" in unit
        assert "TimeoutStartSec=" in unit
    assert "results_scan scan" in scan
    assert "refresh-results" in weekly
    for name, schedule in (("research-results-scan.timer", "08:30"), ("research-results-weekly.timer", "09:20")):
        timer = (ROOT / "deploy" / name).read_text(encoding="utf-8")
        assert "Persistent=true" in timer
        assert "Mon *-*-*" in timer and schedule in timer


def test_examples_have_no_credentials_and_remote_results_is_opt_in():
    config = json.loads((ROOT / "config.results-agent.example.json").read_text(encoding="utf-8"))
    assert config["summary"]["allow_remote_results"] is False
    assert config["summary"]["api_key_env"] == "RESEARCH_MODEL_API_KEY"
    assert "api_key" not in config["summary"]
    roots = json.loads((ROOT / "deploy/results-agent-roots.example.json").read_text(encoding="utf-8"))
    assert roots["roots"][0]["audience"] == "team"
    assert roots["allowed_prefixes"]
    environment = (ROOT / "deploy/research-results-agent.env.example").read_text(encoding="utf-8")
    assert "PASSWORD" not in environment and "TOKEN" not in environment and "API_KEY" not in environment
