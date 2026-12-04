"""Calendar scheduling must preserve the three-day interval and force regeneration."""
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "project_card_schedule", ROOT / "deploy/refresh-project-cards-scheduled.py")
schedule = importlib.util.module_from_spec(spec)
spec.loader.exec_module(schedule)


@pytest.mark.parametrize("day", ["2026-12-05", "2026-12-08", "2026-12-11", "2026-12-29",
                                "2027-01-01", "2027-01-31", "2027-02-03", "2027-03-02"])
def test_due_dates_include_month_and_year_boundaries(day):
    assert schedule.schedule_decision(datetime.fromisoformat(day + "T04:00:01+08:00")) == "due"


def test_exact_three_day_spacing_continues_across_february_and_leap_year():
    start = datetime.fromisoformat("2026-12-05T04:00:00+08:00")
    selected = []
    for offset in range(500):
        instant = start + timedelta(days=offset)
        if schedule.schedule_decision(instant) == "due":
            selected.append(instant)
    assert selected[0] == start
    assert all(right - left == timedelta(days=3) for left, right in zip(selected, selected[1:]))
    assert datetime.fromisoformat("2028-02-28T04:00:00+08:00") in selected
    assert datetime.fromisoformat("2028-03-02T04:00:00+08:00") in selected


@pytest.mark.parametrize("instant,reason", [
    ("2026-12-02T04:00:00+08:00", "not_due_date"),
    ("2026-12-06T04:00:00+08:00", "not_due_date"),
    ("2026-12-07T04:00:00+08:00", "not_due_date"),
    ("2026-12-05T03:59:59+08:00", "outside_start_window"),
    ("2026-12-05T05:00:00+08:00", "outside_start_window"),
    ("2026-12-05T14:00:00+08:00", "outside_start_window"),
])
def test_skipped_days_and_late_restarts_do_not_trigger_daytime_catchup(instant, reason):
    assert schedule.schedule_decision(datetime.fromisoformat(instant)) == reason


def test_schedule_uses_beijing_time_regardless_of_host_timezone():
    assert schedule.schedule_decision(datetime.fromisoformat("2026-12-04T20:00:00+00:00")) == "due"
    assert schedule.schedule_decision(datetime.fromisoformat("2026-12-05T04:59:59+08:00")) == "due"
    with pytest.raises(ValueError, match="timezone-aware"):
        schedule.schedule_decision(datetime(2026, 12, 5, 4))


def test_due_run_executes_forced_api_worker_and_skip_never_launches_it(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(schedule.os, "execv", lambda executable, argv: calls.append((executable, argv)))
    path = tmp_path / "config.server.json"
    schedule.main(["--config", str(path)], now=datetime.fromisoformat("2026-12-05T04:00:30+08:00"))
    assert calls == [(schedule.sys.executable, [schedule.sys.executable, "-m", "research_weekly.cli", "--config",
                                              str(path), "refresh-project-cards", "--mode", "api", "--force"])]
    assert json.loads(capsys.readouterr().out)["status"] == "starting"
    schedule.main(["--config", str(path)], now=datetime.fromisoformat("2026-12-05T12:00:00+08:00"))
    assert len(calls) == 1 and json.loads(capsys.readouterr().out)["status"] == "skipped"


@pytest.mark.parametrize("instant,expected", [
    ("2026-12-04T03:00:00+08:00", "2026-12-05T04:00:00+08:00"),
    ("2026-12-05T02:00:00+08:00", "2026-12-05T04:00:00+08:00"),
    ("2026-12-05T04:00:00+08:00", "2026-12-05T04:00:00+08:00"),
    ("2026-12-05T05:00:00+08:00", "2026-12-08T04:00:00+08:00"),
    ("2026-12-08T12:00:00+08:00", "2026-12-11T04:00:00+08:00"),
    ("2026-12-30T04:00:00+08:00", "2027-01-01T04:00:00+08:00"),
])
def test_next_actual_deadline_is_anchored_without_month_reset(instant, expected):
    assert schedule.next_scheduled_at(datetime.fromisoformat(instant)).isoformat() == expected


def test_status_is_readonly_even_inside_the_due_start_window(monkeypatch, capsys):
    monkeypatch.setattr(schedule.os, "execv", lambda *args: pytest.fail("status must not launch the worker"))
    assert schedule.main(["--config", "unused.json", "--status"],
                         now=datetime.fromisoformat("2026-12-05T04:30:00+08:00")) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "schedule" and data["reason"] == "due"
    assert data["next_scheduled_at"] == "2026-12-08T04:00:00+08:00"


def test_timer_has_explicit_timezone_and_does_not_replay_missed_runs():
    timer = (ROOT / "deploy/research-project-cards.timer").read_text()
    service = (ROOT / "deploy/research-project-cards.service").read_text()
    assert "OnCalendar=*-*-* 04:00:00 Asia/Shanghai" in timer
    assert "Persistent=false" in timer and "RandomizedDelaySec=0" in timer
    assert "refresh-project-cards-scheduled.py --config" in service
    assert "TimeoutStartSec=45min" in service
