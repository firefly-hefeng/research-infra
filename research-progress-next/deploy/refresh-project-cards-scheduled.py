"""Run model-based card regeneration every three days at 04:00 in Asia/Shanghai.

The daily systemd timer delegates date selection here so month lengths cannot
shorten the interval. Missed runs are skipped: neither a daytime service start
nor a reboot shifts the fixed 2026-12-05 anchor. For an intentional manual run,
use the ordinary refresh-project-cards CLI directly.
"""
import argparse
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo


ANCHOR_DATE = date(2026, 12, 5)
SCHEDULE_ZONE = ZoneInfo("Asia/Shanghai")


def schedule_decision(now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The schedule requires a timezone-aware datetime")
    local = now.astimezone(SCHEDULE_ZONE)
    days = (local.date() - ANCHOR_DATE).days
    if days < 0 or days % 3:
        return "not_due_date"
    # The timer targets 04:00. A busy server may start later in that hour, but a
    # queued or manually started service must not become a daytime catch-up run.
    if local.hour != 4:
        return "outside_start_window"
    return "due"


def next_scheduled_at(now):
    """Return the next anchored 04:00 deadline, including an exact current one."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The schedule requires a timezone-aware datetime")
    local = now.astimezone(SCHEDULE_ZONE)
    days = (local.date() - ANCHOR_DATE).days
    day = ANCHOR_DATE if days < 0 else local.date() + timedelta(days=(-days) % 3)
    deadline = datetime.combine(day, time(4), tzinfo=SCHEDULE_ZONE)
    return deadline if deadline >= local else deadline + timedelta(days=3)


def main(argv=None, *, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--status", action="store_true", help="只查询调度状态和下次实际生成时间，不执行任务")
    args = parser.parse_args(argv)
    checked_at = now if now is not None else datetime.now(SCHEDULE_ZONE)
    decision = schedule_decision(checked_at)
    print(json.dumps({"status": "schedule" if args.status else "starting" if decision == "due" else "skipped",
                      "reason": decision,
                      "checked_at": checked_at.astimezone(SCHEDULE_ZONE).isoformat(),
                      "anchor_date": ANCHOR_DATE.isoformat(), "interval_days": 3,
                      "next_scheduled_at": next_scheduled_at(checked_at).isoformat()},
                     ensure_ascii=False), flush=True)
    if args.status or decision != "due":
        return 0
    # Replace this process so the model worker's failure/timeout reaches systemd.
    # --force bypasses both evidence selection and prose/edition reuse.
    config_path = str(Path(args.config).expanduser().resolve())
    os.execv(sys.executable, [sys.executable, "-m", "research_weekly.cli", "--config",
                             config_path, "refresh-project-cards", "--mode", "api", "--force"])


if __name__ == "__main__":
    raise SystemExit(main())
