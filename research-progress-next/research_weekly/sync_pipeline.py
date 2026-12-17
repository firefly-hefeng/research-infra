"""Deterministic scheduled pipeline: Feishu framework sync -> mapping alignment -> snapshot refresh."""
import argparse
from collections import Counter
import contextlib
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import sys

from . import daily_reports, framework_sync, period_reports, project_mapping, team_framework
from .core import child, load_config, no_symlinks, now, write_json

STATUS_KEYS = ('confirmed', 'pending', 'conflict', 'unavailable')


class PipelineLockError(RuntimeError):
    """Raised when another sync_pipeline instance already holds the exclusive lock."""


@contextlib.contextmanager
def _pipeline_lock(cfg):
    state_dir = no_symlinks(cfg['roots']['state'])
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = child(state_dir, 'sync-pipeline.lock')
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PipelineLockError('另一轮 sync_pipeline 正在执行，未能获取排他锁') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _normalize_counts(raw_counts):
    counts = {key: int(raw_counts.get(key, 0)) for key in STATUS_KEYS}
    for key, value in raw_counts.items():
        if key not in counts:
            counts[key] = int(value)
    return counts


def _discover_snapshots(cfg, snapshots_dir):
    folder = Path(snapshots_dir) if snapshots_dir is not None else (
        Path(cfg['report_snapshot_dir']) if cfg.get('report_snapshot_dir') else None
    )
    if folder is None:
        return None, {}
    found = {}
    if folder.is_dir() and not folder.is_symlink():
        for node in ('101', '47'):
            candidate = folder / f'activity-{node}.json'
            if candidate.is_file() and not candidate.is_symlink():
                found[node] = candidate
    return folder, found


def _append_unique(items, text):
    if text and text not in items:
        items.append(text)


def run(cfg, *, snapshots_dir=None, snapshots_explicit=False, required_nodes=(), today=None, dry_run=False):
    """Run the deterministic sync + refresh pipeline and return a structured health summary."""
    ran_at = now(cfg).isoformat()
    target_day = today or now(cfg).date()
    warnings = []
    errors = []

    def execute():
        fw_enabled = bool((cfg.get('framework_sync') or {}).get('enabled'))
        if dry_run:
            if fw_enabled:
                try:
                    snapshot = framework_sync.fetch(cfg)
                    fw_view = team_framework.project_view(snapshot, cfg=cfg)
                    framework_status = 'ready'
                    fw_result = {
                        'status': 'ready',
                        'dry_run': True,
                        'observed_at': fw_view['observed_at'],
                        'revision': fw_view['revision'],
                        'project_count': fw_view['project_count'],
                        'placeholder_count': fw_view['placeholder_count'],
                        'skipped_count': len(fw_view['skipped_rows']),
                    }
                except (framework_sync.SyncError, KeyError, TypeError, ValueError, OSError) as exc:
                    fw_view = team_framework.read(cfg)
                    framework_status = 'cached' if fw_view.get('state') == 'ready' else 'unavailable'
                    err = str(exc)[:200] if isinstance(exc, framework_sync.SyncError) else type(exc).__name__
                    fw_result = {'status': framework_status, 'dry_run': True, 'error': err}
                    _append_unique(warnings, f'飞书同步降级（{framework_status}）：{err}')
            else:
                fw_view = team_framework.read(cfg)
                framework_status = 'disabled'
                fw_result = {'status': 'disabled', 'dry_run': True}
        else:
            fw_result = framework_sync.sync(cfg)
            framework_status = fw_result.get('status', 'unavailable')
            fw_view = team_framework.read(cfg)
            if framework_status in ('cached', 'unavailable'):
                err = fw_result.get('error') or '飞书同步未成功'
                _append_unique(warnings, f'飞书同步降级（{framework_status}）：{err}')
            elif framework_status == 'disabled' and fw_view.get('state') == 'ready':
                try:
                    project_mapping.align_with_framework(cfg)
                except (ValueError, OSError) as exc:
                    _append_unique(warnings, f'离线框架对齐失败：{exc}')

        for item in fw_view.get('warnings') or []:
            _append_unique(warnings, item)

        snap_folder, available = _discover_snapshots(cfg, snapshots_dir)
        refresh_result = None
        missing = sorted(set(required_nodes) - available.keys())
        if missing:
            refresh_status = 'unavailable'
            _append_unique(warnings, '缺少节点快照，保留现有项目与成员索引：' + '、'.join(missing))
        elif not available:
            refresh_status = 'skipped'
            if snapshots_explicit:
                _append_unique(warnings, f'指定的快照目录缺少有效节点快照（activity-101.json / activity-47.json）：{snap_folder}')
        elif dry_run:
            if not daily_reports.team_sharing_enabled(cfg):
                refresh_status = 'skipped'
                _append_unique(warnings, '此部署尚未启用团队项目共享，跳过快照刷新')
            else:
                refresh_status = 'dry_run'
                refresh_result = {'nodes': sorted(available), 'dry_run': True}
        else:
            local_cfg = {**cfg, 'framework_sync': {**(cfg.get('framework_sync') or {}), 'enabled': False}}
            try:
                refresh_result = period_reports.refresh(local_cfg, available, target_day)
                refresh_status = 'ok'
            except period_reports.EvidenceUnavailable as exc:
                refresh_status = 'unavailable'
                _append_unique(warnings, f'节点快照刷新降级：{exc}')
            except project_mapping.MappingConflict as exc:
                refresh_status = 'conflict'
                _append_unique(warnings, f'节点快照刷新冲突：{exc}')
            except (ValueError, KeyError, OSError) as exc:
                refresh_status = 'error'
                _append_unique(warnings, f'节点快照刷新失败：{exc}')

        if dry_run:
            doc = project_mapping.read(cfg)
            stale, effective_rows, _ = project_mapping._effective_state(cfg, doc, fw_view)
            mapping_counts = _normalize_counts(Counter(row['status'] for row in effective_rows))
            mapping_revision = doc.get('revision')
        else:
            view = project_mapping.public_view(cfg)
            stale = bool(view.get('stale'))
            mapping_counts = _normalize_counts(view.get('counts') or {})
            mapping_revision = view.get('revision')

        degraded = (
            framework_status in ('cached', 'unavailable')
            or fw_view.get('state') != 'ready'
            or bool(stale)
            or refresh_status in ('unavailable', 'conflict', 'error')
            or mapping_counts.get('conflict', 0) > 0
            or mapping_counts.get('unavailable', 0) > 0
            or bool(warnings)
        )
        exit_code = 2 if degraded else 0
        summary = {
            'schema_version': 1,
            'dry_run': bool(dry_run),
            'ran_at': ran_at,
            'today': target_day.isoformat(),
            'status': 'degraded' if degraded else 'healthy',
            'exit_code': exit_code,
            'framework_status': framework_status,
            'framework_state': fw_view.get('state'),
            'framework_revision': fw_view.get('revision'),
            'project_count': int(fw_view.get('project_count', 0)),
            'skipped_count': len(fw_view.get('skipped_rows') or []),
            'framework_sync': fw_result,
            'refresh_status': refresh_status,
            'refresh': refresh_result,
            'mapping_revision': mapping_revision,
            'mapping_counts': mapping_counts,
            'stale': bool(stale),
            'warnings': warnings,
            'errors': errors,
        }
        if not dry_run:
            write_json(child(cfg['roots']['state'], 'sync-pipeline-status.json'), summary)
        return summary

    if dry_run:
        return execute()
    with _pipeline_lock(cfg):
        return execute()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='执行确定性飞书主表同步、项目映射无损对齐与节点快照刷新流水线。'
    )
    parser.add_argument('--config', required=True, help='进度服务配置文件路径（progress.json）')
    parser.add_argument('--snapshots', type=Path, default=None, help='可选节点活动快照目录（覆盖 report_snapshot_dir）')
    parser.add_argument('--require-nodes', nargs='+', choices=('101', '47'), default=(),
                        help='刷新索引前必须具备的节点快照，缺失时保留已有索引')
    parser.add_argument('--today', default=None, help='可选北京时间日期覆盖 YYYY-MM-DD（用于确定性回放或测试）')
    parser.add_argument('--dry-run', action='store_true', help='仅做只读预演与健康检查，不写入任何状态文件或锁文件')
    args = parser.parse_args(argv)

    try:
        cfg = load_config(args.config)
        target_day = date.fromisoformat(args.today) if args.today else None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        fatal = {
            'schema_version': 1,
            'dry_run': bool(args.dry_run),
            'status': 'fatal',
            'exit_code': 1,
            'framework_status': 'unavailable',
            'refresh_status': 'skipped',
            'mapping_counts': _normalize_counts({}),
            'stale': True,
            'warnings': [],
            'errors': [f'配置或参数错误：{exc}'],
        }
        print(json.dumps(fatal, ensure_ascii=False, indent=2))
        return 1

    try:
        summary = run(
            cfg,
            snapshots_dir=args.snapshots,
            snapshots_explicit=(args.snapshots is not None),
            required_nodes=args.require_nodes,
            today=target_day,
            dry_run=args.dry_run,
        )
    except (PipelineLockError, OSError) as exc:
        fatal = {
            'schema_version': 1,
            'dry_run': bool(args.dry_run),
            'status': 'fatal',
            'exit_code': 1,
            'framework_status': 'unavailable',
            'refresh_status': 'skipped',
            'mapping_counts': _normalize_counts({}),
            'stale': True,
            'warnings': [],
            'errors': [str(exc)],
        }
        print(json.dumps(fatal, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(summary['exit_code'])


if __name__ == '__main__':
    raise SystemExit(main())
