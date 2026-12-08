"""CLI entry point for automated systemd frontier curation, inspection and rollback."""
import argparse
import json
import os
from pathlib import Path
import sys

from . import frontier_curator
from .library import Library


def main(argv=None):
    parser = argparse.ArgumentParser(description='Sonic Lab automated research frontier edition CLI')
    parser.add_argument(
        '--root',
        type=Path,
        default=Path(os.environ.get('PAPER_ROOT', '.')),
        help='Path to the paper library root directory (default: $PAPER_ROOT or cwd)',
    )
    sub = parser.add_subparsers(dest='action', required=True)

    ref = sub.add_parser('refresh', help='Collect multi-source items and publish a new frontier edition')
    ref.add_argument('--scope', choices=('daily', 'briefs', 'weekly'), default='daily')
    ref.add_argument('--dry-run', action='store_true', help='Run collection and scoring without committing to SQLite')
    ref.add_argument('--force', action='store_true', help='Bypass 30-day eval cache and weekly query cache')

    sub.add_parser('status', help='Show the latest published frontier edition and recent archive ids')

    rb = sub.add_parser('rollback', help='Restore an archived frontier edition by edition_id')
    rb.add_argument('--edition-id', required=True)

    args = parser.parse_args(argv)
    lib = Library(args.root)

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    if args.action == 'refresh':
        res = frontier_curator.refresh_edition(lib, scope=args.scope, dry_run=args.dry_run, force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.action == 'status':
        view = frontier_curator.read_frontier_view(lib)
        with lib.db() as db:
            frontier_curator.install(db)
            recent_ids = [
                {'edition_id': r['edition_id'], 'scope': r['scope'], 'mode': r['mode']}
                for r in db.execute(
                    'SELECT edition_id, scope, mode FROM frontier_editions ORDER BY published_at DESC LIMIT 10'
                )
            ]
            cache_count = db.execute('SELECT COUNT(*) FROM frontier_candidate_evals').fetchone()[0]
        summary = {
            'latest': {
                'edition_id': view['edition_id'],
                'edition_at': view['edition_at'],
                'scope': view['scope'],
                'mode': view['mode'],
                'stale': view['stale'],
                'features_count': len(view['features']),
                'news_count': len(view['news']),
                'items_count': len(view['items']),
                'team_picks_count': len(view['team_picks']),
                'direction_counts': view['direction_counts'],
                'failed_sources': view['failed_sources'],
                'usage': view['usage'],
            } if view else None,
            'cached_candidate_evals': cache_count,
            'recent_editions': recent_ids,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.action == 'rollback':
        res = frontier_curator.rollback_edition(lib, args.edition_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == '__main__':
    raise SystemExit(main())
