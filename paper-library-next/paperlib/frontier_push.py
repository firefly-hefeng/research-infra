"""Optional Feishu Custom Bot Webhook pusher for Sonic Lab daily columns & acoustic briefings.

Dormant by default: when PAPER_FEISHU_WEBHOOK_URL is unset, push_feishu_digest cleanly skips without
making any network call. When enabled, enforces HTTPS-only Feishu endpoints, optional HMAC-SHA256
signing, and per-day idempotency logging so the same day is never double-sent.
"""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request

from . import frontier_curator
from . import frontier_daily
from . import screening as screening_mod


SHANGHAI = timezone(timedelta(hours=8))
ALLOWED_FEISHU_HOSTS = ('open.feishu.cn', 'open.larksuite.com')


def install(db):
    db.execute("""
    CREATE TABLE IF NOT EXISTS frontier_push_log (
        channel TEXT NOT NULL,
        day TEXT NOT NULL,
        edition_id TEXT NOT NULL,
        pushed_at REAL NOT NULL,
        status TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (channel, day)
    )
    """)


def _validate_feishu_webhook(url):
    text = str(url or '').strip()
    if not text:
        return ''
    parsed = urllib.parse.urlsplit(text)
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or host not in ALLOWED_FEISHU_HOSTS or '/open-apis/bot/v2/hook/' not in parsed.path:
        raise ValueError('PAPER_FEISHU_WEBHOOK_URL 必须为官方飞书/Lark 自定义机器人 HTTPS Webhook 地址')
    return text


def _sign_feishu(timestamp_sec, secret):
    string_to_sign = f'{timestamp_sec}\n{secret}'
    digest = hmac.new(string_to_sign.encode('utf-8'), digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode('ascii')


def build_feishu_card(view, briefing, *, public_origin='https://rmp.wuwangwo.top'):
    """Construct a compact, high-density Feishu interactive card linking to Sonic Lab portal."""
    base = str(public_origin or 'https://rmp.wuwangwo.top').rstrip('/')
    day = (briefing or {}).get('day') or (view or {}).get('edition_at', '')[:10] or datetime.now(SHANGHAI).date().isoformat()
    issue_no = (briefing or {}).get('issue_no') or 1
    columns = (view or {}).get('columns') or []
    elements = []

    if briefing and briefing.get('pulse_summary'):
        elements.append({
            'tag': 'markdown',
            'content': f'**今日研究脉络**\n{briefing["pulse_summary"]}',
        })

    if columns:
        lines = ['**本期聚焦领域专栏（内部小公众号）**']
        for col in columns[:4]:
            cid = urllib.parse.quote(str(col.get('id') or ''))
            cnt = col.get('counts') or {}
            lines.append(
                f'• **{col.get("direction_name", "")}**：[{col.get("headline", "")}]({base}/#papers/frontier?issue={cid})'
                f'（前沿 {cnt.get("frontier", 0)} · 代表 {cnt.get("representative", 0)}）'
            )
        elements.append({'tag': 'markdown', 'content': '\n'.join(lines)})

    if briefing:
        must_reads = (briefing.get('tier_groups') or {}).get('must_read') or []
        focus_items = (briefing.get('tier_groups') or {}).get('focus') or []
        top_picks = (must_reads + focus_items)[:3]
        if top_picks:
            badge_icon = {'code': '💻', 'weights': '🤗', 'demo': '🔊', 'trial': '🏥'}
            lines = ['**今日高分精选（每日声学研究简报）**']
            for row in top_picks:
                iid = urllib.parse.quote(str(row.get('id') or ''))
                icons = ''.join(badge_icon.get(b, '') for b in (row.get('resource_badges') or []))
                tag = '🔥 精读必看' if row.get('reading_tier') == 'must_read' else '📌 重点关注'
                lines.append(
                    f'• {tag} [{row.get("title", "")}]({base}/#papers/frontier?item={iid})'
                    f'（{row.get("score", 0)}分 · {row.get("direction_name", "")}' + (f' {icons}' if icons else '') + '）'
                )
            elements.append({'tag': 'markdown', 'content': '\n'.join(lines)})

    elements.append({
        'tag': 'action',
        'actions': [
            {
                'tag': 'button',
                'text': {'tag': 'plain_text', 'content': '打开今日完整声学简报'},
                'type': 'primary',
                'url': f'{base}/#papers/frontier?tab=daily&day={day}',
            },
            {
                'tag': 'button',
                'text': {'tag': 'plain_text', 'content': '阅读全部领域专栏'},
                'type': 'default',
                'url': f'{base}/#papers/frontier',
            },
        ],
    })

    return {
        'msg_type': 'interactive',
        'card': {
            'config': {'wide_screen_mode': True},
            'header': {
                'template': 'turquoise',
                'title': {
                    'tag': 'plain_text',
                    'content': f'Sonic Lab 研究前沿与每日简报 · 第 {issue_no} 期（{day}）',
                },
            },
            'elements': elements,
        },
    }


def push_feishu_digest(
    library,
    *,
    webhook_url=None,
    webhook_secret=None,
    public_origin=None,
    dry_run=False,
    force=False,
):
    """Send today's Feishu interactive card once per day; cleanly skips when webhook is unset."""
    view = frontier_curator.read_frontier_view(library)
    briefing, _ = frontier_daily.read_daily_briefing(library)
    if not view and not briefing:
        return {'ok': False, 'skipped': True, 'reason': '尚无已发布的研究前沿快照'}

    day = (briefing or {}).get('day') or (view or {}).get('edition_at', '')[:10]
    edition_id = (view or {}).get('edition_id') or (briefing or {}).get('edition_id') or ''
    origin = public_origin or os.environ.get('PAPER_PUBLIC_ORIGIN') or 'https://rmp.wuwangwo.top'
    payload = build_feishu_card(view, briefing, public_origin=origin)

    if dry_run:
        return {'ok': True, 'dry_run': True, 'day': day, 'edition_id': edition_id, 'payload': payload}

    raw_url = webhook_url if webhook_url is not None else os.environ.get('PAPER_FEISHU_WEBHOOK_URL', '')
    if not str(raw_url or '').strip():
        return {'ok': True, 'skipped': True, 'reason': 'PAPER_FEISHU_WEBHOOK_URL 未配置，保持静默跳过'}
    url = _validate_feishu_webhook(raw_url)
    secret = webhook_secret if webhook_secret is not None else os.environ.get('PAPER_FEISHU_WEBHOOK_SECRET', '')

    with library.db() as db:
        install(db)
        prev = db.execute(
            "SELECT status, edition_id FROM frontier_push_log WHERE channel='feishu' AND day=?",
            (day,),
        ).fetchone()
        if prev and prev['status'] == 'sent' and not force:
            return {'ok': True, 'skipped': True, 'reason': f'{day} 已推送过飞书早报（幂等跳过）', 'day': day}

    wire_payload = dict(payload)
    if secret:
        ts = str(int(time.time()))
        wire_payload['timestamp'] = ts
        wire_payload['sign'] = _sign_feishu(ts, secret)

    body = json.dumps(wire_payload, ensure_ascii=False).encode('utf-8')
    screening_mod._validate_public_https(url)
    req = urllib.request.Request(
        url,
        data=body,
        method='POST',
        headers={'Content-Type': 'application/json; charset=utf-8', 'User-Agent': 'SonicLab-Frontier/1.0'},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), screening_mod._PublicRedirectHandler())
    try:
        with opener.open(req, timeout=10) as res:
            resp_json = json.loads(res.read(65536).decode('utf-8', 'replace') or '{}')
    except Exception as exc:
        with library.lock(), library.db() as db:
            install(db)
            db.execute(
                'INSERT OR REPLACE INTO frontier_push_log VALUES(?,?,?,?,?,?)',
                ('feishu', day, edition_id, time.time(), 'error', str(exc)[:240]),
            )
        raise

    ok = int(resp_json.get('code', resp_json.get('StatusCode', -1))) == 0
    status = 'sent' if ok else 'error'
    detail = str(resp_json.get('msg') or resp_json.get('StatusMessage') or '')[:240]
    with library.lock(), library.db() as db:
        install(db)
        db.execute(
            'INSERT OR REPLACE INTO frontier_push_log VALUES(?,?,?,?,?,?)',
            ('feishu', day, edition_id, time.time(), status, detail),
        )
    return {'ok': ok, 'channel': 'feishu', 'day': day, 'edition_id': edition_id, 'detail': detail}
