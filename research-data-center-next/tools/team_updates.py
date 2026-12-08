"""Portal backend aggregator for homepage '团队动态' (publications + progress updates + stars>=2 papers)."""
from datetime import date, datetime, timedelta, timezone
import json
import math
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit


SHANGHAI = timezone(timedelta(hours=8))
WINDOW_DAYS = 21
MAX_ITEMS = 8
MIN_PAPER_STARS = 2
QUANT_RE = re.compile(
    r'(?:\d+(?:\.\d+)?\s*%|\b(?:AUROC|AUC|F1|WER|CER|EER|RMSE|MAE|ACC|BA)\b|'
    r'\b\d+(?:\.\d+)?\s*(?:ms|s|Hz|kHz|GiB|GB|小时|例|份|项|篇)\b)',
    re.I,
)

KIND_WEIGHTS = {
    'publication': 1.00,
    'finding': 0.95,
    'result': 0.95,
    'done': 0.88,
    'overview': 0.85,
    'weekly': 0.80,
    'paper_recommended': 0.65,
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _loopback_base(raw):
    text = str(raw or '').strip().rstrip('/')
    if not text:
        return ''
    parsed = urlsplit(text)
    if parsed.scheme not in ('http', 'https') or parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
        return ''
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return ''
    return text


def _fetch_loopback_json(base, path, timeout=2.0):
    clean = _loopback_base(base)
    if not clean:
        return None
    req = urllib.request.Request(clean + path, headers={'Accept': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=timeout) as res:
        if res.status != 200:
            return None
        raw = res.read(2_000_001)
    if len(raw) > 2_000_000:
        return None
    return json.loads(raw.decode('utf-8', 'replace'))


def _parse_day(value):
    text = str(value or '').strip()
    m = re.match(r'^(\d{4}-\d{2}-\d{2})', text)
    if not m:
        return ''
    try:
        date.fromisoformat(m.group(1))
        return m.group(1)
    except ValueError:
        return ''


def _score_event(kind, event_date, has_quant, today):
    try:
        age = max(0, (today - date.fromisoformat(event_date)).days)
    except ValueError:
        age = 14
    weight = KIND_WEIGHTS.get(kind, 0.75)
    decay = math.exp(-(math.log(2.0) / 7.0) * age)
    return round(weight * decay + (0.15 if has_quant else 0.0), 4)


def collect_team_updates(
    *,
    publications_payload=None,
    progress_payload=None,
    papers_payload=None,
    today=None,
    fetch_live=True,
):
    """Aggregate and rank internal team updates from verified sources, excluding unstarred PDF ingestions."""
    ref_today = today or datetime.now(SHANGHAI).date()
    source_status = {}

    if progress_payload is None and fetch_live:
        prog_base = os.environ.get('RMP_PROGRESS_API_BASE', 'http://127.0.0.1:8766')
        try:
            progress_payload = _fetch_loopback_json(prog_base, '/api/team-updates')
            source_status['progress'] = 'ok' if progress_payload is not None else 'unavailable'
        except (OSError, ValueError, urllib.error.URLError):
            source_status['progress'] = 'unavailable'
    elif progress_payload is not None:
        source_status['progress'] = 'ok'

    if papers_payload is None and fetch_live:
        paper_base = os.environ.get('RMP_PAPERS_API_BASE', 'http://127.0.0.1:4186')
        try:
            papers_payload = _fetch_loopback_json(paper_base, '/api/home')
            source_status['papers'] = 'ok' if papers_payload is not None else 'unavailable'
        except (OSError, ValueError, urllib.error.URLError):
            source_status['papers'] = 'unavailable'
    elif papers_payload is not None:
        source_status['papers'] = 'ok'

    events = []

    # 1. Published shared resources / datasets / models (highest base weight).
    for row in (publications_payload or {}).get('items') or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get('title') or '').strip()
        day = _parse_day(row.get('published_at'))
        if not title or not day:
            continue
        age = (ref_today - date.fromisoformat(day)).days
        if not (0 <= age <= WINDOW_DAYS):
            continue
        events.append({
            'id': f'pub:{row.get("resource_id") or title[:24]}:{day}',
            'kind': 'publication',
            'label': '资源发布',
            'text': title,
            'date': str(row.get('published_at')),
            'event_date': day,
            'url': '#ingestion',
            'action': '查看发布记录 →',
            'has_quantitative_result': bool(QUANT_RE.search(title)),
            'priority_score': _score_event('publication', day, bool(QUANT_RE.search(title)), ref_today),
        })

    # 2. Progress updates (real event_date resolved from daily/weekly reports).
    for row in (progress_payload or {}).get('items') or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get('text') or '').strip()
        day = _parse_day(row.get('event_date') or row.get('date'))
        if not text or not day:
            continue
        age = (ref_today - date.fromisoformat(day)).days
        if not (-1 <= age <= WINDOW_DAYS):
            continue
        kind = str(row.get('kind') or 'finding')
        has_q = bool(row.get('has_quantitative_result') or QUANT_RE.search(text))
        events.append({
            'id': str(row.get('id') or f'prog:{day}:{text[:20]}'),
            'kind': kind,
            'label': str(row.get('label') or '团队进展'),
            'text': text,
            'date': day,
            'event_date': day,
            'url': str(row.get('url') or '#progress/team?section=digest'),
            'action': str(row.get('action') or '查看进展记录 →'),
            'has_quantitative_result': has_q,
            'priority_score': _score_event(kind, day, has_q, ref_today),
        })

    # 3. High-star team recommended papers ONLY (stars >= 2; ordinary PDF ingestions excluded!).
    starred_map = (papers_payload or {}).get('starred_at') if isinstance((papers_payload or {}).get('starred_at'), dict) else {}
    for paper in (papers_payload or {}).get('items') or []:
        if not isinstance(paper, dict):
            continue
        pid = str(paper.get('id') or '')
        title = str(paper.get('title') or '').strip()
        stars = int(paper.get('stars') or 0)
        if not re.fullmatch(r'[a-f0-9]{64}', pid) or not title or stars < MIN_PAPER_STARS:
            continue
        raw_date = str(paper.get('starred_at') or starred_map.get(pid) or paper.get('created') or '')
        day = _parse_day(raw_date)
        if not day:
            continue
        age = (ref_today - date.fromisoformat(day)).days
        if not (0 <= age <= WINDOW_DAYS):
            continue
        events.append({
            'id': f'paper:{pid[:16]}:{day}',
            'kind': 'paper_recommended',
            'label': f'团队推荐（{stars} 人）',
            'text': title,
            'date': raw_date,
            'event_date': day,
            'url': f'#papers/reader?paper={pid}',
            'action': '查看馆藏论文 →',
            'has_quantitative_result': False,
            'priority_score': _score_event('paper_recommended', day, False, ref_today),
        })

    events.sort(key=lambda e: (e['priority_score'], e['event_date'], e['id']), reverse=True)
    seen = set()
    deduped = []
    for ev in events:
        key = re.sub(r'\s+', '', ev['text'].casefold())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(ev)
        if len(deduped) >= MAX_ITEMS:
            break

    return {
        'schema_version': 1,
        'generated_at': datetime.now(SHANGHAI).isoformat(timespec='seconds'),
        'window_days': WINDOW_DAYS,
        'min_paper_stars': MIN_PAPER_STARS,
        'sources': source_status,
        'items': deduped,
    }
