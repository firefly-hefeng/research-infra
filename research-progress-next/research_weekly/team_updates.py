"""Date-accurate, evidence-backed team update extraction and optional DeepSeek refinement."""
import datetime as dt
import hashlib
import json
import math
import re

from . import daily_reports, model_api, progress_digest
from .core import child, date_range, digest, locked, now, read_text, write_json


WINDOW_DAYS = 21
MAX_UPDATES = 8
QUANT_RE = re.compile(
    r'(?:\d+(?:\.\d+)?\s*%|\b(?:AUROC|AUC|F1|WER|CER|EER|RMSE|MAE|MSE|ACC|BA|p\s*[<≤=]\s*0\.\d+)\b|'
    r'\b\d+(?:\.\d+)?\s*(?:ms|s|Hz|kHz|GiB|GB|小时|例|份|项|篇)\b)',
    re.I,
)

REFINE_PROMPT = """你是科研团队动态编辑。输入是已核验的团队科研进展条目列表（每条含 id、event_date、raw_text、source_ids）。
请将每条 raw_text 压缩为 1 句不超过 55 个汉字的完整中文团队动态短句，供工作台首页顶部展示：
1. 必须保留项目/研究对象名称、关键指标或限定条件，严禁截断成半句话。
2. 严禁编造输入未出现的数字、结论、百分比或日期。
3. 只能返回输入中存在的 id，不得新增或合并编造条目。
严格只输出合法 JSON 对象：
{"items": [{"id": "tu-...", "text": "..."}]}"""


def _first_sentence(text, limit=110):
    clean = ' '.join(str(text or '').split())
    if not clean:
        return ''
    match = re.match(r'^[\s\S]+?[。！？](?:[”」])?', clean)
    first = match.group(0) if match else clean
    if len(first) <= limit:
        return first
    return first[:limit - 1].rstrip('，、；, ') + '…'


def _event_date_for(item, source_map, fallback_date):
    dates = []
    for sid in item.get('source_ids') or []:
        src = source_map.get(sid)
        if not src:
            continue
        if src.get('date') and re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(src['date'])):
            dates.append(str(src['date']))
        elif src.get('week'):
            try:
                _, end = date_range(src['week'])
                dates.append(min(end, fallback_date))
            except ValueError:
                pass
    return max(dates) if dates else fallback_date


def _event_id(kind, event_date, text):
    key = f'{kind}:{event_date}:{text}'
    return 'tu-' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]


def _weight_for(kind):
    return {
        'finding': 0.95,
        'result': 0.95,
        'done': 0.88,
        'overview': 0.85,
        'weekly': 0.80,
    }.get(kind, 0.80)


def _rank_score(kind, event_date, has_quant, today):
    try:
        parsed = dt.date.fromisoformat(str(event_date)[:10])
        age = max(0, (today - parsed).days)
    except ValueError:
        age = 14
    decay = math.exp(-(math.log(2.0) / 7.0) * age)
    return round(_weight_for(kind) * decay + (0.15 if has_quant else 0.0), 4)


def extract_from_digest(doc, *, today=None, max_items=6):
    """Deterministically build date-accurate team updates from a verified progress_digest document."""
    if not isinstance(doc, dict):
        return []
    ref_today = today or dt.date.today()
    fallback_date = str(doc.get('generated_at') or '')[:10] or ref_today.isoformat()
    source_map = {
        s['id']: s for s in (doc.get('sources') or [])
        if isinstance(s, dict) and s.get('id')
    }
    brief = doc.get('research_brief') if isinstance(doc.get('research_brief'), dict) else {}
    team = doc.get('team') if isinstance(doc.get('team'), dict) else {}

    buckets = [
        ('finding', '关键发现', brief.get('findings') or []),
        ('result', '实验结果', team.get('results') or []),
        ('done', '阶段进展', team.get('done') or []),
        ('overview', '团队综述', brief.get('overview') or []),
    ]
    seen_texts = set()
    items = []
    for kind, label, rows in buckets:
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw_text = str(row.get('text') or '').strip()
            if not raw_text:
                continue
            short_text = _first_sentence(raw_text)
            norm = re.sub(r'\s+', '', short_text)
            if not norm or norm in seen_texts:
                continue
            seen_texts.add(norm)
            event_date = _event_date_for(row, source_map, fallback_date)
            try:
                age = (ref_today - dt.date.fromisoformat(event_date)).days
            except ValueError:
                age = 0
            if age > WINDOW_DAYS or age < -1:
                continue
            has_quant = bool(QUANT_RE.search(short_text))
            items.append({
                'id': _event_id(kind, event_date, short_text),
                'kind': kind,
                'label': label,
                'text': short_text,
                'raw_text': raw_text[:400],
                'event_date': event_date,
                'has_quantitative_result': has_quant,
                'priority_score': _rank_score(kind, event_date, has_quant, ref_today),
                'url': '#progress/team?section=digest',
                'action': '查看进展记录 →',
                'source_ids': list(row.get('source_ids') or []),
                'evidence': list(row.get('evidence') or [])[:2],
            })
    items.sort(key=lambda r: (r['priority_score'], r['event_date'], r['id']), reverse=True)
    return items[:max_items]


def _numbers_in(text):
    return set(re.findall(r'\d+(?:\.\d+)?', str(text or '')))


def refine_with_deepseek(cfg, items, *, cache_path=None):
    """Optionally compress extracted updates via configured DeepSeek API with numeric grounding guard."""
    if not items:
        return items
    sig = digest(json.dumps(
        [{'id': i['id'], 'raw_text': i['raw_text'], 'event_date': i['event_date']} for i in items],
        ensure_ascii=False, sort_keys=True,
    ))
    if cache_path and cache_path.exists():
        try:
            cached = json.loads(read_text(cache_path, 500_000))
            if cached.get('fingerprint') == sig and isinstance(cached.get('items'), list):
                return cached['items']
        except (OSError, ValueError):
            pass

    settings = model_api.progress_settings(cfg)
    if not settings.get('api_base') or not settings.get('model'):
        return items
    payload = [
        {'id': i['id'], 'event_date': i['event_date'], 'raw_text': i['raw_text'], 'source_ids': i['source_ids']}
        for i in items
    ]
    messages = [
        {'role': 'system', 'content': REFINE_PROMPT},
        {'role': 'user', 'content': json.dumps({'items': payload}, ensure_ascii=False)},
    ]
    try:
        res = model_api.complete_json(settings, messages, purpose='progress')
    except Exception:
        return items

    refined_map = {}
    for row in (res.get('items') or [] if isinstance(res, dict) else []):
        if isinstance(row, dict) and isinstance(row.get('id'), str) and isinstance(row.get('text'), str):
            text = ' '.join(row['text'].split()).strip()
            if 6 <= len(text) <= 90:
                refined_map[row['id']] = text

    out = []
    for item in items:
        cand = refined_map.get(item['id'])
        # Strict numeric grounding: reject refined text if it introduces digits absent from raw_text.
        if cand and _numbers_in(cand).issubset(_numbers_in(item['raw_text'])):
            out.append({**item, 'text': cand, 'refined': True})
        else:
            out.append(item)
    if cache_path:
        try:
            write_json(cache_path, {'fingerprint': sig, 'items': out})
        except OSError:
            pass
    return out


def read(cfg, *, allow_refine=False):
    """Read verified team updates derived from progress_digest (and weekly fallback if needed)."""
    if not daily_reports.team_sharing_enabled(cfg):
        return {'schema_version': 1, 'status': 'disabled', 'generated_at': None, 'engine': '', 'items': []}
    today = now(cfg).date()
    digest_res = progress_digest.read(cfg)
    doc = digest_res.get('document')
    items = extract_from_digest(doc, today=today, max_items=MAX_UPDATES) if doc else []
    if allow_refine and items:
        cache_path = child(cfg['roots']['state'], 'team-updates-cache.json')
        items = refine_with_deepseek(cfg, items, cache_path=cache_path)

    # Fallback to latest weekly archive summary when progress_digest has no recent updates.
    if not items:
        with locked(cfg):
            weekly_dir = child(cfg['roots']['team'], 'weekly')
            if weekly_dir.exists():
                for path in sorted(weekly_dir.glob('*.json'), reverse=True)[:2]:
                    try:
                        wdoc = json.loads(read_text(path, 2_000_000))
                    except (OSError, ValueError):
                        continue
                    week = str(wdoc.get('week') or path.stem)
                    submitted = int(wdoc.get('submitted') or 0)
                    if submitted <= 0:
                        continue
                    try:
                        _, end_day = date_range(week)
                    except ValueError:
                        end_day = str(wdoc.get('generated_at') or '')[:10] or today.isoformat()
                    text = f'最近一期周报汇总（{week}）收录了 {submitted} 份团队周报。'
                    items.append({
                        'id': _event_id('weekly', end_day, text),
                        'kind': 'weekly',
                        'label': '团队周报',
                        'text': text,
                        'event_date': end_day,
                        'has_quantitative_result': True,
                        'priority_score': _rank_score('weekly', end_day, True, today),
                        'url': f'#progress/team?week={week}&section=weekly',
                        'action': '查看本周周报 →',
                        'source_ids': [],
                        'evidence': [],
                    })
                    break

    public_items = [{k: v for k, v in item.items() if k != 'raw_text'} for item in items]
    return {
        'schema_version': 1,
        'status': (digest_res.get('status') or {}).get('state') or ('ready' if public_items else 'pending'),
        'generated_at': doc.get('generated_at') if doc else None,
        'engine': doc.get('engine', '') if doc else '',
        'items': public_items,
    }
