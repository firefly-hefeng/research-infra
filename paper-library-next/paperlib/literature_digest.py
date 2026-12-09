"""Team literature editions, with an optional private view of a member's project directions."""
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import sqlite3
import threading
import time
from urllib.request import ProxyHandler, build_opener

from .community import CORE, _keyword_core_matches
from .lens_reader import _loopback_url
from .providers import NoRedirect


SHANGHAI = timezone(timedelta(hours=8))
RECENT_DAYS = 30
RETRIEVAL_VERSION = 2
SPEECH_DIRECTIONS = {'neuro_speech', 'representation', 'audio_llm', 'data_review'}
SPEECH_TERMS = re.compile(
    r'\b(?:audio|acoustic\w*|auditory|speech|spoken|speakers?|voices?|vocal\w*|phonation|phonetic\w*|'
    r'prosod\w*|paralinguistic\w*|dysarthri\w*|dysphoni\w*|stutter\w*|asr|diariz\w*|diaris\w*)\b'
    r'|音频|语音|声学|构音障碍|言语|副语言|嗓音', re.I)
OTHER_MODALITY = re.compile(r'\b(?:gait|tabular|radiology|radiological|tomography|chest CT|histopathology|'
                           r'image segmentation)\b', re.I)
_lock = threading.Lock()
_profiles = {}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS literature_editions (
        refreshed_at REAL PRIMARY KEY, mode TEXT NOT NULL, failed_sources TEXT NOT NULL,
        items TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS literature_retrieval_versions (
        refreshed_at REAL PRIMARY KEY, version INTEGER NOT NULL)""")
    # A pre-upgrade live pool is valid evidence for the first edition (when radar tables exist).
    try:
        row = db.execute("""SELECT * FROM discovery_external_meta WHERE key='default'
                            AND refreshed_at > 0 ORDER BY refreshed_at DESC LIMIT 1""").fetchone()
    except sqlite3.OperationalError:
        row = None
    if row and not db.execute('SELECT 1 FROM literature_editions LIMIT 1').fetchone():
        items = [json.loads(r[0]) for r in db.execute('SELECT payload FROM discovery_external_pool')]
        record(db, row['refreshed_at'], row['mode'], json.loads(row['source_errors']), items, legacy=True)


def record(db, stamp, mode, errors, items, legacy=False):
    fields = ('id', 'core_folder_id', 'title', 'doi', 'landing_url', 'published_date', 'year',
              'venue', 'sources', 'is_preprint', 'score', 'tier', 'reason', 'evidence_type', 'caveat', 'direction_only')
    entries = []
    for item in items:
        entry = {key: item.get(key) for key in fields}
        if item.get('core_folder_id') in SPEECH_DIRECTIONS:
            entry['speech_evidence'] = speech_evidence(item)
            if not entry['speech_evidence']:
                continue
        # Older PubMed/Europe PMC parsers substituted January 1 for year-only dates.
        if (legacy and str(entry['published_date']).endswith('-01-01') and entry['sources']
                and set(entry['sources']) <= {'pubmed', 'europepmc'}):
            entry['published_date'] = str(entry['year'] or '')
        entries.append(entry)
    db.execute('INSERT OR IGNORE INTO literature_editions VALUES(?,?,?,?)',
               (stamp, mode, json.dumps(sorted(errors)), json.dumps(entries, ensure_ascii=False)))
    if not legacy:
        db.execute('INSERT OR IGNORE INTO literature_retrieval_versions VALUES(?,?)', (stamp, RETRIEVAL_VERSION))
    return len(entries)


def speech_evidence(item):
    title = ' '.join(filter(None, (item.get('title'), item.get('original_title'))))
    match = SPEECH_TERMS.search(title)
    if match:
        return {'field': 'title', 'term': match.group()}
    if OTHER_MODALITY.search(title):
        return None
    match = SPEECH_TERMS.search(item.get('abstract') or '')
    if match:
        return {'field': 'abstract', 'term': match.group()}
    return None


def needs_first_refresh(db):
    last = db.execute("""SELECT COALESCE(version,0) FROM literature_editions
                      LEFT JOIN literature_retrieval_versions USING(refreshed_at)
                      ORDER BY refreshed_at DESC LIMIT 1""").fetchone()
    return last is None or last[0] < RETRIEVAL_VERSION


def is_recent(item, today):
    try:
        published = date.fromisoformat(item.get('published_date') or '')
    except (TypeError, ValueError):
        return False
    return today - timedelta(days=RECENT_DAYS - 1) <= published <= today


def _direction_profile(name):
    base = os.environ.get('PAPER_PROGRESS_API_BASE', '').strip()
    if not base and os.environ.get('PAPER_MEMBER_AUTH_PORT'):
        base = 'http://127.0.0.1:8766'
    if not base or not name or name == '团队成员':
        return [], 'unmatched'
    with _lock:
        if _profiles.get('base') != base or time.monotonic() >= _profiles.get('expires', 0):
            try:
                url = _loopback_url(base) + '/api/team/framework'
                with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=2) as response:
                    payload = json.loads(response.read(1_000_001))
                if not isinstance(payload.get('levels'), list) or not payload.get('observed_at'):
                    raise ValueError('缺少团队项目归属')
                matches = {}
                for level in payload['levels']:
                    for project in level['projects']:
                        meta = {'title': project['name'], 'tags': [project['section']], 'summary': project['purpose']}
                        keys = [key for key, _, _ in _keyword_core_matches(meta)]
                        for member in project['members']:
                            matches.setdefault(member, set()).update(keys)
                _profiles.update(base=base, matches=matches, expires=time.monotonic()+600, available=True)
            except (OSError, KeyError, TypeError, ValueError):
                _profiles.update(base=base, matches={}, expires=time.monotonic()+30, available=False)
        keys = sorted(_profiles['matches'].get(name, ()))
        status = 'matched' if keys else ('unmatched' if _profiles['available'] else 'unavailable')
        return keys, status


def read(library, direction='', subject='', name='', day='', today=None):
    if direction and direction not in CORE:
        raise ValueError('未知文献方向')
    today = today or datetime.now(SHANGHAI).date()
    keys, status = _direction_profile(name) if subject else ([], 'team')
    if direction:
        keys = [direction]
    with library.db() as db:
        install(db)
        row = db.execute("""SELECT literature_editions.*, COALESCE(version,0) AS retrieval_version
                         FROM literature_editions LEFT JOIN literature_retrieval_versions USING(refreshed_at)
                         ORDER BY refreshed_at DESC LIMIT 1""").fetchone()
        try:
            dismissed = {r[0] for r in db.execute(
                'SELECT item_id FROM member_external_dismissals WHERE member_subject=?', (subject,)
            )} if subject else set()
        except sqlite3.OperationalError:
            dismissed = set()
        try:
            meta = db.execute("SELECT status,source_errors,error_message FROM discovery_external_meta WHERE key='default'").fetchone()
        except sqlite3.OperationalError:
            meta = None
    stamp = row['refreshed_at'] if row else 0
    # Prefer a committed automated frontier_editions snapshot when present and at least as fresh.
    from . import frontier_curator
    frontier_view = frontier_curator.read_frontier_view(library, direction=direction, dismissed=dismissed, day=day, today=today)
    if frontier_view and frontier_view['published_at'] >= stamp:
        all_items = frontier_view['items']
        recent_for_caller = [
            i for i in all_items
            if i.get('core_folder_id') in keys or (not keys and not subject)
        ]
        return {
            'schema_version': 3,
            'edition_at': frontier_view['edition_at'],
            'stale': frontier_view['stale'],
            'mode': frontier_view['mode'],
            'retrieval_version': frontier_view['retrieval_version'],
            'failed_sources': frontier_view['failed_sources'],
            'last_attempt': {'status': meta['status'], 'failed_sources': sorted(json.loads(meta['source_errors'])),
                             'failed': bool(meta['error_message'])} if meta else {},
            'profile': status,
            'direction_ids': keys,
            'directions': {key: info[0] for key, info in CORE.items()},
            'recent_days': RECENT_DAYS,
            'team_picks': frontier_view['team_picks'],
            'recent': recent_for_caller,
            'frontier': {
                'edition_id': frontier_view['edition_id'],
                'scope': frontier_view['scope'],
                'mode': frontier_view['mode'],
                'direction_counts': frontier_view['direction_counts'],
                'columns': frontier_view['columns'],
                'archived_columns': frontier_view['archived_columns'],
                'representatives': frontier_view['representatives'],
                'daily_briefing': frontier_view['daily_briefing'],
                'daily_archive': frontier_view['daily_archive'],
                'features': frontier_view['features'],
                'news': frontier_view['news'],
                'items': all_items,
                'usage': frontier_view['usage'],
            },
        }

    entries = [i for i in (json.loads(row['items']) if row else []) if i['id'] not in dismissed and
               (i['core_folder_id'] not in SPEECH_DIRECTIONS or i.get('speech_evidence') or speech_evidence(i))]
    entries.sort(key=lambda i: (-(i['score'] or 0), i['id']))
    selected = {}
    for item in entries:
        if item['tier'] in {'A', 'S'} and not item.get('direction_only'):
            selected.setdefault(item['core_folder_id'], item)
    all_recent = sorted((i for i in entries if is_recent(i, today)),
                        key=lambda i: (i['published_date'], i['score'] or 0), reverse=True)
    dir_counts = {key: 0 for key in CORE}
    for i in all_recent:
        fid = i.get('core_folder_id')
        if fid in dir_counts:
            dir_counts[fid] += 1
    return {
        'schema_version': 1, 'edition_at': datetime.fromtimestamp(stamp, SHANGHAI).isoformat() if stamp else None,
        'stale': not stamp or time.time() - stamp > 86400, 'mode': row['mode'] if row else None,
        'retrieval_version': row['retrieval_version'] if row else None,
        'failed_sources': json.loads(row['failed_sources']) if row else [],
        'last_attempt': {'status': meta['status'], 'failed_sources': sorted(json.loads(meta['source_errors'])),
                         'failed': bool(meta['error_message'])} if meta else {},
        'profile': status, 'direction_ids': keys, 'directions': {key: info[0] for key, info in CORE.items()},
        'recent_days': RECENT_DAYS, 'team_picks': list(selected.values()),
        'recent': [i for i in all_recent if i['core_folder_id'] in keys or (not keys and not subject)],
        'frontier': {
            'edition_id': None,
            'scope': 'legacy',
            'mode': row['mode'] if row else None,
            'direction_counts': dir_counts,
            'features': [],
            'news': [],
            'items': all_recent,
            'usage': {},
        },
    }
