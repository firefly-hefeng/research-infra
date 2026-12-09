"""Portable entry point for evidence-based card drafts and private reconciliation reports."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.version_info < (3, 10):
        raise SystemExit('请使用 Python 3.10+；101/47 可用 /data/services/miniforge3/bin/python')
    if len(sys.argv) < 2 or sys.argv[1] not in {'cards', 'reconcile', 'workflow'}:
        raise SystemExit('用法: resource_maintenance.py cards|reconcile|workflow --help')
    source = ROOT / 'dependencies/resource-maintenance' if (ROOT / 'source-info.json').is_file() else ROOT.parents[1] / 'research-data-center-next'
    sys.path.insert(0, str(source))
    if sys.argv[1] == 'cards':
        from resource_curation import main as command
    elif sys.argv[1] == 'workflow':
        from resource_workflow import main as command
    else:
        from resource_reconcile import main as command
    command(sys.argv[2:])


if __name__ == '__main__':
    main()
