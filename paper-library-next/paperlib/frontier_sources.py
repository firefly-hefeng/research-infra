"""Multi-source heterogeneous collectors for automated research frontier & domain briefs.

Pure Python standard library; every external HTTP fetch passes through screening._public_https_get
so SSRF protection, public IP checks, redirect limits and size caps stay unified.
"""
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import urllib.parse
import xml.etree.ElementTree as ET

from . import community as community_mod
from . import literature_digest
from . import screening as screening_mod


SHANGHAI = timezone(timedelta(hours=8))
WATCHLIST_PATH = Path(__file__).resolve().with_name('frontier_watchlist.json')

# Two complementary query tracks per official direction: clinical/domain + technical/benchmark.
DIRECTION_QUERIES_V2 = {
    'psych': (
        'depression emotion speech acoustic multimodal mental health',
        'affective computing vocal biomarker psychiatric interview speech',
    ),
    'neuro_speech': (
        'Parkinson Alzheimer dysarthria speech acoustic biomarker',
        'cognitive impairment dementia voice prosody respiratory cough audio',
    ),
    'representation': (
        'self-supervised speech representation paralinguistic disentanglement',
        'speech foundation model ASR speaker diarization robust transcription',
    ),
    'audio_llm': (
        'audio large language model spoken dialogue reasoning hallucination',
        'speech language model clinical audio benchmark abstention memory',
    ),
    'intervention': (
        'digital therapeutics speech music therapy mental health randomized trial',
        'voice-based clinical intervention mobile health depression cognitive therapy',
    ),
    'data_review': (
        'clinical speech corpus benchmark evaluation dataset systematic review',
        'dysarthric speech dataset ASR leaderboard meta-analysis audio benchmark',
    ),
}

SPEECH_DOMAIN_RE = re.compile(
    r'\b(?:audio|acoustic\w*|auditory|speech|spoken|speakers?|voices?|vocal\w*|phonation|phonetic\w*|'
    r'prosod\w*|paralinguistic\w*|dysarthri\w*|dysphoni\w*|stutter\w*|asr|tts|whisper|sensevoice|cosyvoice|'
    r'transcrib\w*|diariz\w*|diaris\w*|cough|respiratory\s+sound|heart\s+sound|speechllm|audio[\s\-]?llm|'
    r'wav2vec|hubert|wavlm|emotion2vec|qwen[\s\-]?audio|slp[\s\-]?bench)\b'
    r'|音频|语音|声学|构音障碍|言语|副语言|嗓音|转写|语音大模型',
    re.I,
)

PRERELEASE_TAG_RE = re.compile(r'(?:^|[-._])(?:alpha\d*|beta\d*|rc\d*|nightly\d*|dev\d*|canary\d*|pre\d*)(?:$|[-._])', re.I)

SOURCE_BUDGETS = {
    'openalex': 24,
    'pubmed': 24,
    'arxiv': 28,
    'europepmc': screening_mod.EUROPE_PMC_HTTP_TIMEOUT + 5,
    'hf_daily_papers': 18,
    'hf_models': 18,
    'hf_datasets': 18,
    'github_releases': 22,
    'leaderboards': 16,
    'blogs': 18,
    'clinical_trials': 20,
}

URL_AUTHORITY_ORDER = {
    'paper_peer_reviewed': 5,
    'clinical_pilot': 4,
    'regulatory_approval': 5,
    'model_release': 4,
    'dataset_benchmark': 4,
    'leaderboard_update': 4,
    'research_blog': 3,
    'paper_preprint': 2,
}


def load_watchlist(path=None):
    target = Path(path) if path else WATCHLIST_PATH
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {'hf_orgs': [], 'hf_pipeline_tags': [], 'github_releases': [], 'leaderboards': [], 'blogs': [], 'clinical_trials': {}}


def _parse_iso_day(value):
    text = str(value or '').strip()
    if not text:
        return ''
    m = re.match(r'^(\d{4}-\d{2}-\d{2})', text)
    if m:
        try:
            date.fromisoformat(m.group(1))
            return m.group(1)
        except ValueError:
            return ''
    try:
        parsed = parsedate_to_datetime(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(SHANGHAI).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return ''


def _within_window(day_str, today, days=literature_digest.RECENT_DAYS):
    if not day_str:
        return False
    try:
        parsed = date.fromisoformat(day_str)
    except ValueError:
        return False
    return today - timedelta(days=days - 1) <= parsed <= today


def _strip_html(text):
    cleaned = re.sub(r'<[^>]+>', ' ', str(text or ''))
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', cleaned)
    return ' '.join(cleaned.split())


def _canonical_url_key(url):
    try:
        parsed = urllib.parse.urlsplit(str(url or '').strip())
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return ''
        path = parsed.path.rstrip('/')
        return parsed.hostname.lower() + path.lower()
    except ValueError:
        return ''


def _extract_arxiv_id(text):
    if not text:
        return ''
    m = re.search(r'arxiv(?:\.org/(?:abs|pdf)/|:|\.)(\d{4}\.\d{4,5})(?:v\d+)?', str(text), re.I)
    return m.group(1) if m else ''


def _token_set(text):
    return set(re.findall(r'[a-z0-9]{2,}|[\u4e00-\u9fff]{2}', str(text or '').casefold()))


def _title_jaccard(a, b):
    sa, sb = _token_set(a), _token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def canonical_keys_for(item):
    keys = []
    doi = screening_mod._clean_doi(item.get('doi'))
    if doi:
        keys.append('doi:' + doi.casefold())
    arxiv_id = (
        _extract_arxiv_id(item.get('external_id'))
        or _extract_arxiv_id(item.get('landing_url'))
        or _extract_arxiv_id(doi)
    )
    if arxiv_id:
        keys.append('arxiv:' + arxiv_id)
    ext = str(item.get('external_id') or '').strip().casefold()
    if ext.startswith(('hf:', 'gh:', 'nct:', 'lb:')):
        keys.append(ext)
    url_key = _canonical_url_key(item.get('landing_url'))
    if url_key:
        keys.append('url:' + url_key)
    norm_t = screening_mod._norm_title(item.get('title'))
    if norm_t:
        keys.append('title:' + norm_t)
    return keys


def canonical_id_for(item):
    keys = canonical_keys_for(item)
    primary = keys[0] if keys else ('raw:' + str(item.get('title') or ''))
    digest_hex = hashlib.sha256(('frontier:' + primary).encode('utf-8')).hexdigest()[:20]
    return f'frt-{digest_hex}'


def content_hash_for(item):
    material = {
        'title': str(item.get('title') or '').strip(),
        'abstract': str(item.get('abstract') or '').strip()[:1500],
        'venue': str(item.get('venue') or '').strip(),
        'published_date': str(item.get('published_date') or ''),
        'content_kind': str(item.get('content_kind') or ''),
        'maturity_stage': str(item.get('maturity_stage') or ''),
    }
    return hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:24]


def _match_direction_hint(item):
    hint = str(item.get('_direction_hint') or '').strip()
    meta = {
        'title': item.get('title') or '',
        'tags': list(item.get('tags') or []),
        'summary': item.get('abstract') or '',
        'abstract': '',
        'overview': '',
    }
    matches = community_mod._keyword_core_matches(meta)
    if matches:
        return matches[0][0]
    if hint in community_mod.CORE:
        return hint
    combined = f"{item.get('title') or ''} {item.get('abstract') or ''}".casefold()
    if any(k in combined for k in ('leaderboard', 'benchmark', 'corpus', 'dataset', 'survey', 'meta-analysis')):
        return 'data_review'
    if any(k in combined for k in ('llm', 'language model', 'dialogue', 'reasoning', 'hallucination')):
        return 'audio_llm'
    if any(k in combined for k in ('depression', 'anxiety', 'emotion', 'mental health', 'psychiat')):
        return 'psych'
    if any(k in combined for k in ('trial', 'therapy', 'therapeutic', 'intervention', 'fda', 'clinical pilot')):
        return 'intervention'
    if any(k in combined for k in ('parkinson', 'alzheimer', 'dysarthria', 'dementia', 'cognitive', 'cough')):
        return 'neuro_speech'
    return 'representation'


def _infer_content_kind(item):
    explicit = str(item.get('content_kind') or '').strip()
    if explicit:
        return explicit
    if item.get('is_preprint'):
        return 'paper_preprint'
    return 'paper_peer_reviewed'


def _infer_maturity_stage(item, kind):
    explicit = str(item.get('maturity_stage') or '').strip()
    if explicit:
        return explicit
    if kind in ('model_release', 'dataset_benchmark', 'leaderboard_update'):
        return 'production_release' if item.get('has_weights_or_release') else 'research_prototype'
    if kind == 'clinical_pilot':
        return 'pilot_trial'
    if kind == 'regulatory_approval':
        return 'production_release'
    return 'research_prototype'


def _build_paper_queries(direction_phrases=None, extra_direction_queries=None):
    """Build balanced per-direction queries covering all 6 official directions."""
    per_dir = {k: list(v) for k, v in DIRECTION_QUERIES_V2.items()}
    if isinstance(extra_direction_queries, dict):
        for fid, terms in extra_direction_queries.items():
            if fid in per_dir and isinstance(terms, list):
                for q in terms[:2]:
                    text = str(q or '').strip()
                    if 4 <= len(text) <= 120 and text not in per_dir[fid]:
                        per_dir[fid].append(text)
    zh_hints = {
        '抑郁': ('psych', 'depression speech vocal biomarker cross-corpus'),
        '帕金森': ('neuro_speech', 'Parkinson dysarthria speech acoustic'),
        '阿尔茨海默': ('neuro_speech', 'Alzheimer cognitive impairment speech pause'),
        '情绪': ('psych', 'speech emotion recognition multimodal'),
        '记忆': ('audio_llm', 'spoken dialogue memory audio language model'),
        '拒答': ('audio_llm', 'audio LLM abstention hallucination calibration'),
        '数字疗法': ('intervention', 'digital therapeutics mental health speech trial'),
        '转写': ('representation', 'robust automatic speech recognition clinical terminology'),
    }
    for phrase in direction_phrases or []:
        text = str(phrase or '').strip()
        if not text:
            continue
        if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9\- /]{2,48}', text):
            if text not in per_dir['representation']:
                per_dir['representation'].append(text)
        else:
            for zh, (fid, en) in zh_hints.items():
                if zh in text and en not in per_dir[fid]:
                    per_dir[fid].append(en)
    return per_dir


def _search_arxiv_six_directions(per_dir, since_date):
    """Search arXiv across speech/audio categories for all 6 directions, fixing the 2-direction blind spot."""
    ns = {'atom': 'http://www.w3.org/2005/Atom', 'arxiv': 'http://arxiv.org/schemas/atom'}
    tracks = [
        ('neuro_speech', '(cat:cs.SD OR cat:eess.AS) AND (all:Parkinson OR all:Alzheimer OR all:dysarthria OR all:dementia OR all:clinical)', 'submittedDate', '8'),
        ('psych', '(cat:cs.SD OR cat:eess.AS OR cat:cs.CL) AND (all:depression OR all:emotion OR all:mental health) AND (all:speech OR all:audio OR all:voice)', 'submittedDate', '8'),
        ('audio_llm', '(cat:cs.SD OR cat:eess.AS OR cat:cs.CL) AND (all:"audio language model" OR all:"speech language model" OR all:"spoken dialogue" OR all:hallucination)', 'submittedDate', '8'),
        ('representation', '(cat:cs.SD OR cat:eess.AS) AND (all:"speech representation" OR all:paralinguistic OR all:ASR OR all:diarization OR all:benchmark)', 'submittedDate', '8'),
    ]
    seen = set()
    results = []
    for direction, q, sort_by, max_res in tracks:
        params = {'search_query': q, 'start': '0', 'max_results': max_res, 'sortBy': sort_by, 'sortOrder': 'descending'}
        url = 'https://export.arxiv.org/api/query?' + urllib.parse.urlencode(params)
        raw_xml = screening_mod._public_https_get(url, headers={'Accept': 'application/atom+xml, application/xml'}, timeout=16)
        root = ET.fromstring(raw_xml)
        for entry in root.findall('atom:entry', ns):
            title = ' '.join((entry.findtext('atom:title', '', ns) or '').split())
            if not title:
                continue
            entry_id = (entry.findtext('atom:id', '', ns) or '').strip()
            arxiv_id = re.sub(r'v\d+$', '', entry_id.rsplit('/', 1)[-1]) if entry_id else ''
            key = arxiv_id or screening_mod._norm_title(title)
            if key in seen:
                continue
            seen.add(key)
            pub_date = _parse_iso_day(entry.findtext('atom:published', '', ns))
            if since_date and pub_date and pub_date < since_date.isoformat():
                continue
            summary = ' '.join((entry.findtext('atom:summary', '', ns) or '').split())[:2800]
            year = int(pub_date[:4]) if pub_date else None
            landing = f'https://arxiv.org/abs/{arxiv_id}' if arxiv_id else entry_id
            pdf_url = f'https://arxiv.org/pdf/{arxiv_id}.pdf' if arxiv_id else ''
            doi = screening_mod._clean_doi(entry.findtext('arxiv:doi', '', ns))
            authors = [' '.join((au.findtext('atom:name', '', ns) or '').split()) for au in entry.findall('atom:author', ns)[:10]]
            results.append({
                'title': title,
                'authors': [a for a in authors if a],
                'year': year,
                'published_date': pub_date,
                'venue': 'arXiv',
                'doi': doi,
                'cited_by_count': 0,
                'citation_known': False,
                'is_preprint': True,
                'content_kind': 'paper_preprint',
                'maturity_stage': 'research_prototype',
                'abstract': summary,
                'landing_url': landing if landing.startswith(('http://', 'https://')) else '',
                'oa_pdf_url': pdf_url,
                'sources': ['arxiv'],
                'external_id': f'arxiv:{arxiv_id}' if arxiv_id else '',
                '_direction_hint': direction,
            })
    return results


def fetch_hf_daily_papers(today, days=literature_digest.RECENT_DAYS):
    """Fetch Hugging Face Daily Papers JSON API and filter for speech/audio/clinical domain."""
    url = 'https://huggingface.co/api/daily_papers?limit=60'
    payload = json.loads(screening_mod._public_https_get(url, timeout=14).decode('utf-8', 'replace'))
    if not isinstance(payload, list):
        return []
    results = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        paper = row.get('paper') if isinstance(row.get('paper'), dict) else row
        title = ' '.join(str(paper.get('title') or row.get('title') or '').split())
        summary = ' '.join(str(paper.get('summary') or row.get('summary') or '').split())[:2800]
        if not title or not SPEECH_DOMAIN_RE.search(f'{title} {summary}'):
            continue
        pub_date = _parse_iso_day(paper.get('publishedAt') or row.get('publishedAt'))
        if not _within_window(pub_date, today, days):
            continue
        arxiv_id = str(paper.get('id') or '').strip()
        if arxiv_id and not re.fullmatch(r'\d{4}\.\d{4,5}', arxiv_id):
            arxiv_id = _extract_arxiv_id(arxiv_id)
        landing = f'https://arxiv.org/abs/{arxiv_id}' if arxiv_id else f'https://huggingface.co/papers/{urllib.parse.quote(str(paper.get("id") or ""))}'
        upvotes = int(paper.get('upvotes') or row.get('upvotes') or 0)
        gh_repo = str(paper.get('githubRepo') or '').strip()
        authors = [
            str(a.get('name') or '').strip()
            for a in (paper.get('authors') or [])[:8]
            if isinstance(a, dict) and a.get('name')
        ]
        thumb = str(row.get('thumbnail') or paper.get('thumbnail') or '').strip()
        # Never forward HF auto-generated first-page title screenshots as cover hints.
        if 'cdn-thumbnails.huggingface.co/social-thumbnails/' in thumb.lower():
            thumb = ''
        results.append({
            'title': title,
            'authors': authors,
            'year': int(pub_date[:4]),
            'published_date': pub_date,
            'venue': 'Hugging Face Papers · arXiv' if arxiv_id else 'Hugging Face Papers',
            'doi': '',
            'cited_by_count': upvotes,
            'community_upvotes': upvotes,
            'citation_known': upvotes > 0,
            'is_preprint': True,
            'has_code': bool(gh_repo),
            'content_kind': 'paper_preprint',
            'maturity_stage': 'research_prototype',
            'abstract': (summary + (f' Official repository: {gh_repo}' if gh_repo else ''))[:2800],
            'landing_url': landing,
            'oa_pdf_url': f'https://arxiv.org/pdf/{arxiv_id}.pdf' if arxiv_id else '',
            'cover_image_hint': thumb if thumb.startswith('https://') else '',
            'sources': ['hf_daily_papers'],
            'external_id': f'arxiv:{arxiv_id}' if arxiv_id else f'hf:paper/{title[:40]}',
            'is_brief_hint': upvotes >= 15,
        })
    return results


def fetch_hf_hub_releases(watchlist, today, kind='models', days=literature_digest.RECENT_DAYS):
    """Fetch recent speech/audio model or dataset releases from Hugging Face Hub API."""
    whitelisted_orgs = {str(o).casefold() for o in (watchlist.get('hf_orgs') or [])}
    min_likes = int(watchlist.get('hf_min_likes') or 10)
    tags = list(watchlist.get('hf_pipeline_tags') or ['automatic-speech-recognition', 'audio-classification'])
    endpoint = 'models' if kind == 'models' else 'datasets'
    queries = []
    if kind == 'models':
        for tag in tags[:3]:
            queries.append({'pipeline_tag': tag, 'sort': 'lastModified', 'direction': '-1', 'limit': '20'})
        queries.append({'search': 'speech', 'sort': 'trendingScore', 'direction': '-1', 'limit': '15'})
    else:
        queries.append({'search': 'speech', 'sort': 'lastModified', 'direction': '-1', 'limit': '20'})
        queries.append({'search': 'audio benchmark', 'sort': 'trendingScore', 'direction': '-1', 'limit': '15'})

    seen = set()
    results = []
    for params in queries:
        url = f'https://huggingface.co/api/{endpoint}?' + urllib.parse.urlencode(params)
        payload = json.loads(screening_mod._public_https_get(url, timeout=14).decode('utf-8', 'replace'))
        if not isinstance(payload, list):
            continue
        for row in payload:
            if not isinstance(row, dict):
                continue
            repo_id = str(row.get('id') or row.get('modelId') or '').strip()
            if not repo_id or '/' not in repo_id or repo_id in seen:
                continue
            org = repo_id.split('/', 1)[0]
            org_trusted = org.casefold() in whitelisted_orgs
            likes = int(row.get('likes') or 0)
            downloads = int(row.get('downloads') or 0)
            if not org_trusted and likes < min_likes:
                continue
            pub_date = _parse_iso_day(row.get('lastModified') or row.get('createdAt'))
            if not _within_window(pub_date, today, days):
                continue
            row_tags = [str(t) for t in (row.get('tags') or []) if isinstance(t, str)]
            tag_blob = ' '.join(row_tags[:20])
            card_desc = str((row.get('cardData') or {}).get('description') or row.get('description') or '').strip()
            hay = f'{repo_id} {tag_blob} {card_desc}'
            if not SPEECH_DOMAIN_RE.search(hay) and not (row.get('pipeline_tag') in tags):
                continue
            seen.add(repo_id)
            license_tag = next((t.split(':', 1)[1] for t in row_tags if t.startswith('license:')), '')
            landing = f'https://huggingface.co/{repo_id}' if kind == 'models' else f'https://huggingface.co/datasets/{repo_id}'
            summary_parts = []
            if card_desc:
                summary_parts.append(_strip_html(card_desc)[:600])
            if row.get('pipeline_tag'):
                summary_parts.append(f"Task: {row['pipeline_tag']}")
            if license_tag:
                summary_parts.append(f'License: {license_tag}')
            summary_parts.append(f'Hugging Face likes={likes}, downloads={downloads}')
            if row_tags:
                summary_parts.append('Tags: ' + ', '.join(row_tags[:8]))
            results.append({
                'title': f'{repo_id} ({endpoint[:-1]} release)',
                'authors': [org],
                'year': int(pub_date[:4]),
                'published_date': pub_date,
                'venue': org if org_trusted else f'Hugging Face {endpoint.title()}',
                'doi': '',
                'cited_by_count': likes,
                'community_likes': likes,
                'community_downloads': downloads,
                'org_trusted': org_trusted,
                'has_license': bool(license_tag),
                'has_weights_or_release': True,
                'has_code': True,
                'citation_known': True,
                'is_preprint': False,
                'content_kind': 'model_release' if kind == 'models' else 'dataset_benchmark',
                'maturity_stage': 'production_release' if (org_trusted and license_tag) else 'research_prototype',
                'abstract': ' · '.join(summary_parts)[:2400],
                'landing_url': landing,
                'oa_pdf_url': '',
                'tags': row_tags[:8],
                'sources': ['hf_' + endpoint],
                'external_id': f'hf:{endpoint[:-1]}:{repo_id}',
                'is_brief_hint': True,
            })
    return results


def fetch_github_releases(watchlist, today, days=literature_digest.RECENT_DAYS):
    """Fetch official GitHub Releases via public Atom feeds (zero REST rate-limit pressure)."""
    ns = {'atom': 'http://www.w3.org/2005/Atom'}
    results = []
    for entry_cfg in (watchlist.get('github_releases') or [])[:12]:
        repo = str(entry_cfg.get('repo') or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
            continue
        feed_url = f'https://github.com/{repo}/releases.atom'
        try:
            raw_xml = screening_mod._public_https_get(feed_url, headers={'Accept': 'application/atom+xml, application/xml'}, timeout=10)
            root = ET.fromstring(raw_xml)
        except Exception:
            continue
        for item in root.findall('atom:entry', ns)[:4]:
            pub_date = _parse_iso_day(item.findtext('atom:updated', '', ns))
            if not _within_window(pub_date, today, days):
                continue
            title = ' '.join((item.findtext('atom:title', '', ns) or '').split())
            link_el = item.find('atom:link', ns)
            href = (link_el.get('href') or '').strip() if link_el is not None else ''
            if href.startswith('/'):
                href = 'https://github.com' + href
            tag = href.rsplit('/', 1)[-1] if '/releases/tag/' in href else title
            if PRERELEASE_TAG_RE.search(tag or title):
                continue
            notes = _strip_html(item.findtext('atom:content', '', ns))[:2200]
            if entry_cfg.get('speech_filter') and not SPEECH_DOMAIN_RE.search(f'{title} {notes}'):
                continue
            label = str(entry_cfg.get('label') or repo.split('/', 1)[0])
            results.append({
                'title': f'{repo} {title}'.strip(),
                'authors': [label],
                'year': int(pub_date[:4]),
                'published_date': pub_date,
                'venue': f'{label} · GitHub Release',
                'doi': '',
                'cited_by_count': 0,
                'org_trusted': True,
                'has_license': True,
                'has_weights_or_release': True,
                'has_code': True,
                'citation_known': False,
                'is_preprint': False,
                'content_kind': 'model_release',
                'maturity_stage': 'production_release',
                'abstract': notes or f'{repo} published official release {title}.',
                'landing_url': href or f'https://github.com/{repo}/releases',
                'oa_pdf_url': '',
                'sources': ['github_releases'],
                'external_id': f'gh:{repo}@{tag}'.lower(),
                '_direction_hint': str(entry_cfg.get('direction') or 'representation'),
                'is_brief_hint': True,
            })
    return results


def fetch_leaderboard_updates(watchlist, today, days=literature_digest.RECENT_DAYS):
    """Track recent leaderboard updates from whitelisted Hugging Face Spaces commits."""
    results = []
    for lb in (watchlist.get('leaderboards') or [])[:5]:
        api_url = str(lb.get('api_url') or '').strip()
        landing = str(lb.get('landing_url') or '').strip()
        if not api_url or not landing:
            continue
        try:
            commits = json.loads(screening_mod._public_https_get(api_url, timeout=12).decode('utf-8', 'replace'))
        except Exception:
            continue
        if not isinstance(commits, list):
            continue
        for c in commits[:10]:
            if not isinstance(c, dict):
                continue
            pub_date = _parse_iso_day(c.get('date'))
            if not _within_window(pub_date, today, days):
                continue
            msg = ' '.join(str(c.get('title') or c.get('message') or '').split())
            if not msg or re.match(r'^(?:merge|fix typo|chore|ci|readme typo)', msg, re.I):
                continue
            cid = str(c.get('id') or '')[:12]
            name = str(lb.get('name') or 'Speech Leaderboard')
            results.append({
                'title': f'{name}: {msg}',
                'authors': ['Hugging Face Audio'],
                'year': int(pub_date[:4]),
                'published_date': pub_date,
                'venue': name,
                'doi': '',
                'cited_by_count': 0,
                'org_trusted': True,
                'has_weights_or_release': True,
                'has_code': True,
                'citation_known': False,
                'is_preprint': False,
                'content_kind': 'leaderboard_update',
                'maturity_stage': 'production_release',
                'abstract': f'{name} updated on {pub_date}: {msg}',
                'landing_url': f'{landing}/commit/{cid}' if cid else landing,
                'oa_pdf_url': '',
                'sources': ['leaderboards'],
                'external_id': f'lb:{lb.get("id")}:{pub_date}',
                '_direction_hint': str(lb.get('direction') or 'data_review'),
                'is_brief_hint': True,
            })
            break  # One freshest substantive update per leaderboard per window.
    return results


def fetch_research_blogs(watchlist, today, days=literature_digest.RECENT_DAYS):
    """Fetch speech/audio/clinical posts from whitelisted official research blog RSS/Atom feeds."""
    ns = {'atom': 'http://www.w3.org/2005/Atom'}
    results = []
    for blog in (watchlist.get('blogs') or [])[:6]:
        feed_url = str(blog.get('feed_url') or '').strip()
        if not feed_url:
            continue
        try:
            raw = screening_mod._public_https_get(feed_url, headers={'Accept': 'application/rss+xml, application/atom+xml, application/xml'}, timeout=12)
            root = ET.fromstring(raw)
        except Exception:
            continue
        entries = root.findall('.//item') or root.findall('atom:entry', ns)
        for item in entries[:25]:
            title = ' '.join((item.findtext('title') or item.findtext('atom:title', '', ns) or '').split())
            if not title:
                continue
            pub_raw = (
                item.findtext('pubDate')
                or item.findtext('atom:published', '', ns)
                or item.findtext('atom:updated', '', ns)
                or ''
            )
            pub_date = _parse_iso_day(pub_raw)
            if not _within_window(pub_date, today, days):
                continue
            link = (item.findtext('link') or '').strip()
            if not link:
                link_el = item.find('atom:link', ns)
                link = (link_el.get('href') or '').strip() if link_el is not None else ''
            raw_desc = (
                item.findtext('description')
                or item.findtext('atom:summary', '', ns)
                or item.findtext('atom:content', '', ns)
                or ''
            )
            img_hint = ''
            enc = item.find('enclosure')
            if enc is not None and str(enc.get('type') or '').startswith('image/') and enc.get('url'):
                img_hint = str(enc.get('url')).strip()
            if not img_hint:
                for child_el in item:
                    if child_el.tag.endswith(('}content', '}thumbnail')) and child_el.get('url'):
                        cand_img = str(child_el.get('url')).strip()
                        if cand_img.startswith('https://'):
                            img_hint = cand_img
                            break
            if not img_hint:
                m_img = re.search(r'<img[^>]+src=["\'](https://[^"\']+)["\']', raw_desc, re.I)
                if m_img:
                    img_hint = m_img.group(1)
            desc = _strip_html(raw_desc)[:2200]
            if blog.get('speech_filter') and not SPEECH_DOMAIN_RE.search(f'{title} {desc}'):
                continue
            name = str(blog.get('name') or 'Research Blog')
            results.append({
                'title': title,
                'authors': [name],
                'year': int(pub_date[:4]),
                'published_date': pub_date,
                'venue': name,
                'doi': '',
                'cited_by_count': 0,
                'org_trusted': True,
                'has_code': bool(re.search(r'github\.com|huggingface\.co', desc, re.I)),
                'citation_known': False,
                'is_preprint': False,
                'content_kind': 'research_blog',
                'maturity_stage': 'research_prototype',
                'abstract': desc,
                'landing_url': link,
                'oa_pdf_url': '',
                'cover_image_hint': img_hint if img_hint.startswith('https://') else '',
                'sources': ['blogs'],
                'external_id': '',
                'is_brief_hint': False,
            })
    return results


def fetch_clinical_trials(watchlist, today, days=literature_digest.RECENT_DAYS):
    """Fetch recent speech/voice clinical studies from ClinicalTrials.gov v2 JSON API."""
    cfg = watchlist.get('clinical_trials') or {}
    if not cfg.get('enabled', True):
        return []
    since = (today - timedelta(days=days - 1)).isoformat()
    params = {
        'query.term': str(cfg.get('query') or '(speech OR voice OR acoustic) AND (depression OR Parkinson OR Alzheimer)'),
        'filter.advanced': f'AREA[LastUpdatePostDate]RANGE[{since},MAX]',
        'pageSize': str(min(20, int(cfg.get('page_size') or 12))),
        'sort': 'LastUpdatePostDate:desc',
    }
    url = 'https://clinicaltrials.gov/api/v2/studies?' + urllib.parse.urlencode(params)
    data = json.loads(screening_mod._public_https_get(url, timeout=16).decode('utf-8', 'replace'))
    results = []
    for study in (data.get('studies') or []):
        proto = (study or {}).get('protocolSection') or {}
        ident = proto.get('identificationModule') or {}
        status_mod = proto.get('statusModule') or {}
        desc_mod = proto.get('descriptionModule') or {}
        design_mod = proto.get('designModule') or {}
        sponsor_mod = proto.get('sponsorCollaboratorsModule') or {}

        nct = str(ident.get('nctId') or '').strip()
        title = ' '.join(str(ident.get('briefTitle') or ident.get('officialTitle') or '').split())
        if not nct or not title:
            continue
        summary = ' '.join(str(desc_mod.get('briefSummary') or '').split())[:2200]
        if not SPEECH_DOMAIN_RE.search(f'{title} {summary}'):
            continue
        pub_date = _parse_iso_day(
            (status_mod.get('lastUpdatePostDateStruct') or {}).get('date')
            or (status_mod.get('studyFirstPostDateStruct') or {}).get('date')
        )
        if not _within_window(pub_date, today, days):
            continue
        overall_status = str(status_mod.get('overallStatus') or '').strip()
        phases = [str(p) for p in (design_mod.get('phases') or []) if p]
        sponsor = str((sponsor_mod.get('leadSponsor') or {}).get('name') or 'ClinicalTrials.gov').strip()
        stage = 'pilot_trial'
        if overall_status in ('COMPLETED', 'APPROVED_FOR_MARKETING') and study.get('hasResults'):
            stage = 'pilot_trial'
        results.append({
            'title': title,
            'authors': [sponsor],
            'year': int(pub_date[:4]),
            'published_date': pub_date,
            'venue': f'ClinicalTrials.gov · {sponsor}',
            'doi': '',
            'cited_by_count': 0,
            'org_trusted': True,
            'authority_registry': 'clinicaltrials',
            'citation_known': False,
            'is_preprint': False,
            'content_kind': 'clinical_pilot',
            'maturity_stage': stage,
            'abstract': f'NCT={nct}; Status={overall_status}; Phase={",".join(phases) or "N/A"}; {summary}'[:2400],
            'landing_url': f'https://clinicaltrials.gov/study/{urllib.parse.quote(nct)}',
            'oa_pdf_url': '',
            'sources': ['clinical_trials'],
            'external_id': f'nct:{nct.lower()}',
            '_direction_hint': 'intervention',
            'is_brief_hint': True,
        })
    return results


def merge_and_canonicalize(buckets, *, today=None, window_days=literature_digest.RECENT_DAYS, enforce_recent=True):
    """Stage 0 deterministic hard gates + cross-source canonical entity resolution."""
    ref_today = today or datetime.now(SHANGHAI).date()
    merged = []
    key_index = {}

    def _authority_rank(item):
        kind = _infer_content_kind(item)
        url = str(item.get('landing_url') or '')
        bonus = 1 if (item.get('doi') or 'jmir.org' in url or 'nature.com' in url or 'clinicaltrials.gov' in url) else 0
        return URL_AUTHORITY_ORDER.get(kind, 1) + bonus

    def _merge_record(target, src):
        for s in src.get('sources') or []:
            if s not in target['sources']:
                target['sources'].append(s)
        if len(str(src.get('abstract') or '')) > len(str(target.get('abstract') or '')):
            target['abstract'] = src['abstract']
        if _authority_rank(src) > _authority_rank(target) and src.get('landing_url'):
            target['landing_url'] = src['landing_url']
            target['venue'] = src.get('venue') or target.get('venue')
            target['content_kind'] = _infer_content_kind(src)
        if not target.get('doi') and src.get('doi'):
            target['doi'] = src['doi']
        if not target.get('oa_pdf_url') and src.get('oa_pdf_url'):
            target['oa_pdf_url'] = src['oa_pdf_url']
        if not target.get('cover_image_hint') and src.get('cover_image_hint'):
            target['cover_image_hint'] = src['cover_image_hint']
        if not target.get('authors') and src.get('authors'):
            target['authors'] = src['authors']
        target['cited_by_count'] = max(int(target.get('cited_by_count') or 0), int(src.get('cited_by_count') or 0))
        target['community_upvotes'] = max(int(target.get('community_upvotes') or 0), int(src.get('community_upvotes') or 0))
        target['community_likes'] = max(int(target.get('community_likes') or 0), int(src.get('community_likes') or 0))
        target['has_code'] = bool(target.get('has_code') or src.get('has_code'))
        target['org_trusted'] = bool(target.get('org_trusted') or src.get('org_trusted'))
        target['is_preprint'] = bool(target.get('is_preprint') and src.get('is_preprint'))
        target['is_brief_hint'] = bool(target.get('is_brief_hint') or src.get('is_brief_hint'))
        if len(str(src.get('published_date') or '')) > len(str(target.get('published_date') or '')):
            target['published_date'] = src['published_date']

    for bucket in buckets:
        for raw in (bucket or []):
            if not isinstance(raw, dict):
                continue
            item = dict(raw)
            title = ' '.join(str(item.get('title') or '').split())
            url = str(item.get('landing_url') or '').strip()
            if not title or not url.startswith(('http://', 'https://')):
                continue
            pub_date = _parse_iso_day(item.get('published_date'))
            if enforce_recent and not _within_window(pub_date, ref_today, window_days):
                continue
            item['title'] = title[:400]
            item['published_date'] = pub_date or str(item.get('year') or '')
            item['doi'] = screening_mod._clean_doi(item.get('doi'))
            item['sources'] = list(dict.fromkeys(str(s) for s in (item.get('sources') or []) if s))
            kind = _infer_content_kind(item)
            item['content_kind'] = kind
            item['maturity_stage'] = _infer_maturity_stage(item, kind)
            direction = _match_direction_hint(item)
            item['_matched_core'] = direction

            # Hard speech-modality gate for specialized speech directions.
            if direction in literature_digest.SPEECH_DIRECTIONS:
                if not literature_digest.speech_evidence(item) and not SPEECH_DOMAIN_RE.search(title):
                    continue

            keys = canonical_keys_for(item)
            existing = next((key_index[k] for k in keys if k in key_index), None)
            if existing is None:
                # Near-duplicate title fallback (Jaccard >= 0.88).
                for cand in merged:
                    if _title_jaccard(cand['title'], title) >= 0.88:
                        existing = cand
                        break
            if existing is not None:
                _merge_record(existing, item)
                for k in keys:
                    key_index.setdefault(k, existing)
                continue

            item['canonical_id'] = canonical_id_for(item)
            item['content_hash'] = content_hash_for(item)
            merged.append(item)
            for k in keys:
                key_index[k] = item

    for item in merged:
        item['corroborated_by'] = list(item['sources'])
        item['content_hash'] = content_hash_for(item)
    return merged


def collect_frontier_candidates(
    *,
    scope='daily',
    direction_phrases=None,
    extra_direction_queries=None,
    watchlist=None,
    today=None,
):
    """Collect multi-source external candidates with per-source isolation and timeouts."""
    ref_today = today or datetime.now(SHANGHAI).date()
    wl = watchlist if isinstance(watchlist, dict) else load_watchlist()
    since = ref_today - timedelta(days=literature_digest.RECENT_DAYS - 1)
    per_dir = _build_paper_queries(direction_phrases, extra_direction_queries)

    requests = {}
    if scope in ('daily', 'all'):
        oa_queries = [
            f'({per_dir["psych"][0]}) OR ({per_dir["neuro_speech"][0]})',
            f'({per_dir["representation"][0]}) OR ({per_dir["audio_llm"][0]})',
        ]
        oa_queries_2 = [
            f'({per_dir["intervention"][0]}) OR ({per_dir["data_review"][0]})',
        ]
        pm_queries = [
            f'({per_dir["psych"][0]}) OR ({per_dir["neuro_speech"][0]})',
            f'({per_dir["intervention"][0]}) OR ({per_dir["data_review"][0]})',
        ]
        epmc_queries = [
            f'({per_dir["neuro_speech"][0]}) OR ({per_dir["psych"][0]})',
            per_dir['data_review'][0],
        ]
        requests.update({
            'openalex': (lambda: screening_mod._search_openalex(oa_queries, since) + screening_mod._search_openalex(oa_queries_2, since),),
            'pubmed': (screening_mod._search_pubmed, pm_queries, since),
            'arxiv': (_search_arxiv_six_directions, per_dir, since),
            'europepmc': (screening_mod._search_europepmc, epmc_queries, ref_today.year),
            'hf_daily_papers': (fetch_hf_daily_papers, ref_today),
            'hf_models': (fetch_hf_hub_releases, wl, ref_today, 'models'),
            'hf_datasets': (fetch_hf_hub_releases, wl, ref_today, 'datasets'),
            'github_releases': (fetch_github_releases, wl, ref_today),
            'leaderboards': (fetch_leaderboard_updates, wl, ref_today),
            'blogs': (fetch_research_blogs, wl, ref_today),
            'clinical_trials': (fetch_clinical_trials, wl, ref_today),
        })
    elif scope == 'briefs':
        requests.update({
            'hf_daily_papers': (fetch_hf_daily_papers, ref_today),
            'hf_models': (fetch_hf_hub_releases, wl, ref_today, 'models'),
            'hf_datasets': (fetch_hf_hub_releases, wl, ref_today, 'datasets'),
            'github_releases': (fetch_github_releases, wl, ref_today),
            'leaderboards': (fetch_leaderboard_updates, wl, ref_today),
        })
    elif scope == 'weekly':
        # Evergreen / seminal papers across the last 5 years for representative baselines.
        year_from = max(2020, ref_today.year - 5)
        oa_queries = [
            f'({per_dir["psych"][0]}) OR ({per_dir["neuro_speech"][0]}) OR ({per_dir["intervention"][0]})',
            f'({per_dir["representation"][0]}) OR ({per_dir["audio_llm"][0]}) OR ({per_dir["data_review"][0]})',
        ]
        requests.update({
            'openalex': (screening_mod._search_openalex, oa_queries, year_from),
            'pubmed': (screening_mod._search_pubmed, [per_dir['psych'][0], per_dir['neuro_speech'][0], per_dir['intervention'][0]], year_from),
        })

    results, errors = screening_mod._fetch_in_parallel(requests, default_timeout=20, timeouts=SOURCE_BUDGETS)
    enforce_recent = scope != 'weekly'
    merged = merge_and_canonicalize(results.values(), today=ref_today, enforce_recent=enforce_recent)
    return merged, errors
