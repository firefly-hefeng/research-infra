"""Option B real-source cover & paper figure extraction, binary validation & local same-origin cache.

Pure Python standard library (zero Pillow dependency). Every outbound HTTP request enforces
screening._validate_public_https + _PublicRedirectHandler so SSRF, private IP blocking,
redirect limits and size caps remain strict.
Cached covers live under <library.root>/.paperlib/frontier_covers/ and are served same-origin to satisfy
Content-Security-Policy (img-src 'self' data:).
"""
from html.parser import HTMLParser
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

from . import screening as screening_mod


COVER_PIPELINE_VERSION = 2
MAX_HTML_BYTES = 260_000
MAX_ARXIV_HTML_BYTES = 950_000
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_PDF_BYTES = 18 * 1024 * 1024
MIN_WIDTH = 600
MIN_HEIGHT = 300
MIN_ASPECT = 1.20
MAX_ASPECT = 2.70
PAPER_FIG_MIN_WIDTH = 520
PAPER_FIG_MIN_HEIGHT = 260
PAPER_FIG_MIN_ASPECT = 0.90
PAPER_FIG_MAX_ASPECT = 2.90
COVER_CACHE_TTL_DAYS = 45
CANONICAL_ID_RE = re.compile(r'^frt-[0-9a-f]{20}$')
ARXIV_ID_RE = re.compile(r'(?:arxiv\.org/(?:abs|pdf|html)/|arxiv:)(\d{4}\.\d{4,5}(?:v\d+)?)', re.I)
_ORIG_PUBLIC_HTTPS_GET = screening_mod._public_https_get

# Domains that publish authentic editorial / research artwork (excludes HF text-card social thumbnails).
OG_ELIGIBLE_HOSTS = (
    'research.google',
    'blog.google',
    'deepmind.google',
    'ai.meta.com',
    'openai.com',
    'anthropic.com',
    'jmir.org',
    'www.jmir.org',
    'nature.com',
    'www.nature.com',
    'thelancet.com',
    'www.thelancet.com',
    'science.org',
    'www.science.org',
)

# Reject site logos, avatars, generic GitHub OG cards, AND Hugging Face title-page / repo-name text cards.
REJECTED_URL_RE = re.compile(
    r'(?:favicon|apple-touch-icon|site[-_]?icon|default[-_]?og|og[-_]?default|placeholder|'
    r'avatar|spinner|badge|social[-_]?share[-_]?default|logo(?:[-_.\/]|$)|'
    r'opengraph\.githubassets\.com|cdn-avatars\.huggingface\.co|'
    r'cdn-thumbnails\.huggingface\.co/social-thumbnails/)',
    re.I,
)

# Semantic hints for distinguishing true main/architecture figures from tables, prompts, or appendix junk.
MAIN_FIGURE_POS_RE = re.compile(
    r'\b(?:fig(?:ure)?\.?\s*1\b|overview|arch(?:itecture)?|framework|pipeline|workflow|'
    r'diagram|system|method|model|paradigm|illustration|teaser|spectrogram|waveform|structure)\b',
    re.I,
)
MAIN_FIGURE_NEG_RE = re.compile(
    r'\b(?:table\s*\d|confusion\s*matrix|prompt\s*template|appendix|supplementary|'
    r'questionnaire|checklist|consort|prisma|screenshot|title[-_ ]?page|orcid|qr[-_ ]?code|cc[-_ ]?by)\b',
    re.I,
)

EXT_TO_MIME = {
    '.webp': 'image/webp',
    '.jpg': 'image/jpeg',
    '.png': 'image/png',
}

# Open-license scientific visual queries for domain columns (Wikimedia Commons fallback).
DIRECTION_WIKI_QUERIES = {
    'psych': 'sound wave oscilloscope spectrogram acoustic',
    'neuro_speech': 'human brain neural tractography mri',
    'representation': 'audio spectrogram waveform signal processing',
    'audio_llm': 'microphone recording studio audio waveform',
    'intervention': 'music therapy headphones acoustic clinic',
    'data_review': 'anechoic chamber acoustic laboratory microphone',
}

OPEN_LICENSE_RE = re.compile(r'\b(?:cc0|public\s+domain|cc[- ]by(?:[- ]sa)?)\b', re.I)


class _MetaImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.og_image = ''
        self.twitter_image = ''

    def handle_starttag(self, tag, attrs):
        if tag.lower() != 'meta':
            return
        kv = {str(k or '').lower(): str(v or '').strip() for k, v in attrs}
        prop = kv.get('property', '').lower()
        name = kv.get('name', '').lower()
        content = kv.get('content', '').strip()
        if not content:
            return
        if prop in ('og:image', 'og:image:secure_url') and not self.og_image:
            self.og_image = content
        elif name in ('twitter:image', 'twitter:image:src') and not self.twitter_image:
            self.twitter_image = content


class _ArxivFigureParser(HTMLParser):
    """Extract substantive figure images + captions from arxiv.org/html/<id> (supports <figure> and ltx_graphics)."""

    def __init__(self):
        super().__init__()
        self._in_figure = False
        self._in_caption = False
        self._cur_imgs = []
        self._cur_cap = []
        self.base_href = ''
        self.figures = []
        self._fallback_imgs = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        kv = {str(k or '').lower(): str(v or '').strip() for k, v in attrs}
        if t == 'base' and not self.base_href and kv.get('href'):
            self.base_href = kv['href']
        elif t == 'figure':
            self._in_figure = True
            self._cur_imgs = []
            self._cur_cap = []
        elif self._in_figure and t == 'figcaption':
            self._in_caption = True
        elif t == 'img':
            src = kv.get('src', '')
            if not src or src.startswith('data:'):
                return
            if self._in_figure:
                self._cur_imgs.append(src)
            else:
                cls = kv.get('class', '').lower()
                if 'ltx_graphics' in cls:
                    self._fallback_imgs.append((src, kv.get('alt', '')[:180]))

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == 'figcaption':
            self._in_caption = False
        elif t == 'figure' and self._in_figure:
            self._in_figure = False
            if self._cur_imgs:
                cap = ' '.join(''.join(self._cur_cap).split())[:180]
                for img_src in self._cur_imgs:
                    self.figures.append((img_src, cap))

    def handle_data(self, data):
        if self._in_caption and data:
            self._cur_cap.append(data)

    def candidates(self):
        seen = set()
        out = []
        for src, cap in [*self.figures, *self._fallback_imgs]:
            if src not in seen:
                seen.add(src)
                out.append((src, cap))
        return out


def _public_https_prefix(url, *, headers=None, timeout=8, max_bytes=MAX_HTML_BYTES):
    """Fetch only the initial prefix (up to max_bytes) of a public HTTPS resource without failing on larger bodies."""
    if screening_mod._public_https_get is not _ORIG_PUBLIC_HTTPS_GET:
        raw = screening_mod._public_https_get(url, headers=headers, timeout=timeout, max_bytes=max_bytes)
        return raw[:max_bytes], url
    screening_mod._validate_public_https(url)
    req = urllib.request.Request(url, headers=screening_mod._ua_headers(headers))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), screening_mod._PublicRedirectHandler())
    with opener.open(req, timeout=timeout) as res:
        raw = res.read(max_bytes)
        final_url = res.geturl() or url
    return raw, final_url


def extract_arxiv_id(item):
    for field in (item.get('external_id'), item.get('landing_url'), item.get('url'), item.get('oa_pdf_url'), item.get('doi')):
        m = ARXIV_ID_RE.search(str(field or ''))
        if m:
            return m.group(1)
    return ''


def _resolve_arxiv_img_url(final_url, base_href, arxiv_id, src):
    """Resolve arXiv HTML relative image paths accurately for both '<id>v1/fig.png' and 'fig.png' forms."""
    clean_src = str(src or '').strip()
    if not clean_src:
        return ''
    if clean_src.startswith(('https://', 'http://', '//')):
        return urllib.parse.urljoin(final_url, clean_src)
    bare_id = re.sub(r'v\d+$', '', str(arxiv_id or ''), flags=re.I)
    if base_href:
        base = urllib.parse.urljoin(final_url, base_href)
        if not base.endswith('/'):
            base += '/'
        return urllib.parse.urljoin(base, clean_src)
    # arXiv HTML served at /html/2505.16420 uses relative paths like "2505.16420v1/fig1.png" (relative to /html/).
    if bare_id and clean_src.lower().startswith(bare_id.lower()):
        return urllib.parse.urljoin(f'https://arxiv.org/html/{arxiv_id}', clean_src)
    join_base = final_url if final_url.endswith('/') else final_url + '/'
    return urllib.parse.urljoin(join_base, clean_src)


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def analyze_png_pixels(raw, *, max_uncompressed=24_000_000):
    """Pure-Python PNG pixel sampler (no Pillow): measures color richness & non-white fill to reject B&W text pages."""
    if not isinstance(raw, (bytes, bytearray)) or not raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return None
    buf = bytes(raw)
    pos = 8
    w = h = bit_depth = color_type = interlace = 0
    palette = None
    idat_parts = []
    n = len(buf)
    while pos + 8 <= n:
        length = struct.unpack('>I', buf[pos:pos + 4])[0]
        ctype = buf[pos + 4:pos + 8]
        chunk_end = pos + 8 + length
        if chunk_end + 4 > n:
            break
        data = buf[pos + 8:chunk_end]
        pos = chunk_end + 4
        if ctype == b'IHDR' and len(data) >= 13:
            w, h, bit_depth, color_type, _comp, _filt, interlace = struct.unpack('>IIBBBBB', data[:13])
        elif ctype == b'PLTE':
            palette = data
        elif ctype == b'IDAT':
            idat_parts.append(data)
        elif ctype == b'IEND':
            break
    if not (w and h and idat_parts) or bit_depth != 8 or interlace != 0:
        return None
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if not bpp:
        return None
    stride = w * bpp
    expected = (stride + 1) * h
    if expected > max_uncompressed:
        return None
    try:
        dec = zlib.decompress(b''.join(idat_parts))
    except zlib.error:
        return None
    if len(dec) < expected:
        return None

    step_y = max(1, h // 64)
    step_x = max(1, w // 64)
    prev = bytearray(stride)
    cur = bytearray(stride)
    total = non_white = dark_mono = chromatic = 0
    hue_buckets = set()

    for y in range(h):
        row_off = y * (stride + 1)
        ftype = dec[row_off]
        src_start = row_off + 1
        if ftype == 0:
            cur[:] = dec[src_start:src_start + stride]
        elif ftype == 1:
            for i in range(stride):
                cur[i] = (dec[src_start + i] + (cur[i - bpp] if i >= bpp else 0)) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (dec[src_start + i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (dec[src_start + i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                cur[i] = (dec[src_start + i] + _paeth(left, up, up_left)) & 0xFF
        else:
            return None

        if y % step_y == 0:
            for x in range(0, w, step_x):
                idx = x * bpp
                if color_type == 0:
                    r = g = b = cur[idx]
                    a = 255
                elif color_type == 4:
                    r = g = b = cur[idx]
                    a = cur[idx + 1]
                elif color_type == 2:
                    r, g, b, a = cur[idx], cur[idx + 1], cur[idx + 2], 255
                elif color_type == 6:
                    r, g, b, a = cur[idx], cur[idx + 1], cur[idx + 2], cur[idx + 3]
                elif color_type == 3 and palette:
                    p = cur[idx] * 3
                    if p + 3 <= len(palette):
                        r, g, b = palette[p], palette[p + 1], palette[p + 2]
                    else:
                        r = g = b = 255
                    a = 255
                else:
                    continue
                if a < 255:
                    r = (r * a + 255 * (255 - a)) // 255
                    g = (g * a + 255 * (255 - a)) // 255
                    b = (b * a + 255 * (255 - a)) // 255
                total += 1
                mx, mn = max(r, g, b), min(r, g, b)
                if mn < 238:
                    non_white += 1
                if (mx - mn) >= 24:
                    chromatic += 1
                    hue_buckets.add((r // 48, g // 48, b // 48))
                elif mx < 160:
                    dark_mono += 1
        prev, cur = cur, prev

    if total == 0:
        return None
    return {
        'non_white_ratio': non_white / total,
        'chromatic_ratio': chromatic / total,
        'dark_mono_ratio': dark_mono / total,
        'hue_buckets': len(hue_buckets),
    }


def evaluate_paper_figure(raw, info, *, caption='', src=''):
    """Decide whether a candidate paper image is a genuinely good main figure (rejects B&W text/table/blank pages).

    Returns a comparable quality rank tuple on pass, or None to reject and fall back to an iconic cover.
    """
    if not passes_visual_gate(info, allow_paper_figure=True):
        return None
    text_sig = f'{caption or ""} {src or ""}'
    if MAIN_FIGURE_NEG_RE.search(text_sig):
        return None

    ext, w, h = info
    aspect = w / float(h)
    color_score = 0.0
    if ext == '.png':
        metrics = analyze_png_pixels(raw)
        if metrics is None:
            # Reject raw header-only stubs only if real IDAT is missing AND file is tiny; allow valid large PNGs.
            if b'IDAT' not in raw or len(raw) < 6_000:
                return None
            if (len(raw) / float(w * h)) < 0.04:
                return None
        else:
            nw = metrics['non_white_ratio']
            ch = metrics['chromatic_ratio']
            dm = metrics['dark_mono_ratio']
            hues = metrics['hue_buckets']
            # Reject blank canvases, solid dark masks, and monochrome B&W text/title/table screenshots.
            if nw < 0.06 or nw > 0.94:
                return None
            if ch < 0.020 or hues < 2:
                return None
            if dm > 0.08 and ch < 0.035:
                return None
            color_score = min(1.0, ch * 3.0) + min(1.0, hues / 12.0)
    else:
        # JPEG / WebP real figures: reject ultra-sparse blank white sheets.
        if len(raw) < 10_000 or (len(raw) / float(w * h)) < 0.04:
            return None
        color_score = 0.8

    is_main_cue = 1 if MAIN_FIGURE_POS_RE.search(text_sig) else 0
    in_hero_band = 1 if (1.15 <= aspect <= 2.45) else 0
    ideal_penalty = abs(aspect - 1.65)
    return (is_main_cue, in_hero_band, round(color_score, 3), -round(ideal_penalty, 3), min(w * h, 1_800_000))


def extract_arxiv_figure1(library, item, *, dry_run=False, allow_network=True):
    """Fetch the best high-quality main figure from arxiv.org/html/<id>; returns None if none passes quality gate."""
    arxiv_id = extract_arxiv_id(item)
    if not arxiv_id or not allow_network or os.environ.get('PAPER_FRONTIER_ARXIV_FIGURES', '1') == '0':
        return None
    base_url = f'https://arxiv.org/html/{arxiv_id}'
    try:
        raw_html, final_url = _public_https_prefix(
            base_url,
            headers={'Accept': 'text/html,application/xhtml+xml;q=0.9'},
            timeout=10,
            max_bytes=MAX_ARXIV_HTML_BYTES,
        )
    except Exception:
        return None
    parser = _ArxivFigureParser()
    try:
        parser.feed(raw_html.decode('utf-8', 'replace'))
    except Exception:
        pass
    best = None
    best_rank = None
    for src, caption in parser.candidates()[:8]:
        img_url = _resolve_arxiv_img_url(final_url, parser.base_href, arxiv_id, src)
        if not _is_candidate_image_url_ok(img_url):
            continue
        if MAIN_FIGURE_NEG_RE.search(f'{caption} {src}'):
            continue
        cid = 'frt-' + hashlib.sha256(('figv2:' + img_url).encode('utf-8')).hexdigest()[:20]
        credit = f'arXiv:{arxiv_id} 原论文主图'
        cached = existing_cover_file(library, cid)
        if cached:
            return {
                'cover_url': f'./api/frontier-cover/{cid}',
                'cover_kind': 'arxiv_figure',
                'cover_caption': caption,
                'cover_credit': credit,
                'cover_version': COVER_PIPELINE_VERSION,
            }
        try:
            raw = screening_mod._public_https_get(
                img_url,
                headers={'Accept': 'image/webp,image/jpeg,image/png,*/*;q=0.5'},
                timeout=10,
                max_bytes=MAX_IMAGE_BYTES,
            )
        except Exception:
            continue
        info = parse_image_info(raw)
        rank = evaluate_paper_figure(raw, info, caption=caption, src=src)
        if rank is None:
            continue
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best = (cid, info, raw, caption, credit)
        # Fast-path when we already found an explicit Figure 1 / overview diagram in ideal landscape proportion.
        if rank[0] == 1 and rank[1] == 1:
            break
    if not best:
        return None
    cid, info, raw, caption, credit = best
    ext, w, h = info
    if not dry_run:
        _save_cover_atomic(library, cid, ext, raw)
    return {
        'cover_url': f'./api/frontier-cover/{cid}',
        'cover_kind': 'arxiv_figure',
        'cover_caption': caption,
        'cover_credit': credit,
        'cover_size': [w, h],
        'cover_version': COVER_PIPELINE_VERSION,
    }


def parse_image_info(data):
    """Inspect magic bytes and parse (ext, width, height) for PNG, JPEG, or WebP without Pillow."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 24:
        return None
    buf = bytes(data)

    # PNG
    if buf.startswith(b'\x89PNG\r\n\x1a\n') and len(buf) >= 24 and buf[12:16] == b'IHDR':
        w, h = struct.unpack('>II', buf[16:24])
        return ('.png', w, h) if w > 0 and h > 0 else None

    # WebP (VP8 / VP8L / VP8X)
    if buf[:4] == b'RIFF' and buf[8:12] == b'WEBP' and len(buf) >= 30:
        chunk = buf[12:16]
        if chunk == b'VP8 ' and len(buf) >= 30:
            w = struct.unpack('<H', buf[26:28])[0] & 0x3FFF
            h = struct.unpack('<H', buf[28:30])[0] & 0x3FFF
            return ('.webp', w, h) if w > 0 and h > 0 else None
        if chunk == b'VP8L' and len(buf) >= 25 and buf[20] == 0x2F:
            bits = struct.unpack('<I', buf[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return ('.webp', w, h) if w > 0 and h > 0 else None
        if chunk == b'VP8X' and len(buf) >= 30:
            w = int.from_bytes(buf[24:27], 'little') + 1
            h = int.from_bytes(buf[27:30], 'little') + 1
            return ('.webp', w, h) if w > 0 and h > 0 else None
        return None

    # JPEG
    if buf[:2] == b'\xff\xd8':
        pos = 2
        n = len(buf)
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while pos + 4 <= n:
            if buf[pos] != 0xFF:
                pos += 1
                continue
            while pos < n and buf[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = buf[pos]
            pos += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack('>H', buf[pos:pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            if marker in sof_markers and pos + 7 <= n:
                h, w = struct.unpack('>HH', buf[pos + 3:pos + 7])
                return ('.jpg', w, h) if w > 0 and h > 0 else None
            pos += seg_len
    return None


def passes_visual_gate(info, *, allow_paper_figure=False):
    """Validate resolution & aspect ratio; allow wider/squarer proportions for real paper figures."""
    if not info:
        return False
    _, w, h = info
    if allow_paper_figure:
        if w < PAPER_FIG_MIN_WIDTH or h < PAPER_FIG_MIN_HEIGHT:
            return False
        aspect = w / float(h)
        return PAPER_FIG_MIN_ASPECT <= aspect <= PAPER_FIG_MAX_ASPECT
    if w < MIN_WIDTH or h < MIN_HEIGHT:
        return False
    aspect = w / float(h)
    return MIN_ASPECT <= aspect <= MAX_ASPECT


def cover_dir(library):
    target = library.safe('.paperlib/frontier_covers')
    target.mkdir(parents=True, exist_ok=True)
    return target


def existing_cover_file(library, canonical_id):
    """Locate a validated cached cover file for canonical_id (returns (Path, mime) or None)."""
    cid = str(canonical_id or '').strip()
    if not CANONICAL_ID_RE.fullmatch(cid):
        return None
    root = library.safe('.paperlib/frontier_covers').resolve()
    if not root.is_dir():
        return None
    for ext, mime in EXT_TO_MIME.items():
        candidate = (root / (cid + ext)).resolve()
        if candidate.parent == root and candidate.is_file():
            return candidate, mime
    return None


def extract_og_image_url(landing_url):
    """Fetch initial HTML bytes from eligible domains (prefix-streamed) and extract og:image / twitter:image."""
    url = str(landing_url or '').strip()
    if not url.startswith('https://'):
        return ''
    host = (urllib.parse.urlsplit(url).hostname or '').lower()
    if not any(host == d or host.endswith('.' + d) for d in OG_ELIGIBLE_HOSTS):
        return ''
    try:
        raw, final_url = _public_https_prefix(
            url,
            headers={'Accept': 'text/html,application/xhtml+xml;q=0.9'},
            timeout=8,
            max_bytes=MAX_HTML_BYTES,
        )
    except Exception:
        return ''
    parser = _MetaImageParser()
    try:
        parser.feed(raw.decode('utf-8', 'replace'))
    except Exception:
        pass
    picked = parser.og_image or parser.twitter_image
    if not picked:
        return ''
    resolved = urllib.parse.urljoin(final_url, picked)
    return resolved if resolved.startswith('https://') else ''


def _open_pdf_url_for(item):
    oa = str(item.get('oa_pdf_url') or '').strip()
    if oa.startswith('https://'):
        return oa
    arxiv_id = extract_arxiv_id(item)
    if arxiv_id:
        return f'https://arxiv.org/pdf/{arxiv_id}.pdf'
    return ''


def _locate_figure1_crop_box(pdf_path, dpi=150):
    """Use pdftotext -bbox on pages 1-3 to locate 'Figure 1' / 'Fig. 1' caption and compute crop box above it."""
    pdftotext_bin = shutil.which('pdftotext')
    if not pdftotext_bin:
        return None
    try:
        proc = subprocess.run(
            [pdftotext_bin, '-bbox', '-f', '1', '-l', '3', str(pdf_path), '-'],
            capture_output=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        root = ET.fromstring(proc.stdout)
    except ET.ParseError:
        return None
    ns_strip = lambda tag: tag.rsplit('}', 1)[-1] if '}' in tag else tag
    pages = [el for el in root.iter() if ns_strip(el.tag) == 'page']
    for page_idx, page_el in enumerate(pages, 1):
        try:
            pw = float(page_el.attrib.get('width', 0))
            ph = float(page_el.attrib.get('height', 0))
        except ValueError:
            continue
        if pw <= 0 or ph <= 0:
            continue
        words = [w for w in page_el.iter() if ns_strip(w.tag) == 'word']
        for i, w in enumerate(words):
            txt = (w.text or '').strip()
            nxt = (words[i + 1].text or '').strip() if i + 1 < len(words) else ''
            is_fig1 = (
                (re.fullmatch(r'fig(?:ure)?\.?', txt, re.I) and re.match(r'^1(?:\b|:|\.)', nxt))
                or bool(re.match(r'^fig(?:ure)?\.?1(?:\b|:|\.)', txt, re.I))
            )
            if not is_fig1:
                continue
            try:
                y_cap = float(w.attrib.get('yMin', 0))
            except ValueError:
                continue
            # Standard paper layout: Figure 1 sits above its caption (leave top margin >= 26% of page height).
            if y_cap < ph * 0.26:
                continue
            scale = dpi / 72.0
            top_pt = max(24.0, y_cap - ph * 0.44)
            bot_pt = min(ph - 20.0, y_cap + 28.0)
            left_pt = pw * 0.05
            width_pt = pw * 0.90
            height_pt = max(140.0, bot_pt - top_pt)
            return (
                page_idx,
                int(round(left_pt * scale)),
                int(round(top_pt * scale)),
                int(round(width_pt * scale)),
                int(round(height_pt * scale)),
            )
    return None


def extract_pdf_figure_or_preview(library, item, *, dry_run=False, allow_network=True):
    """Extract a high-quality main diagram from open PDF via Poppler (never falls back to page-1 title screenshots!)."""
    if not allow_network or os.environ.get('PAPER_FRONTIER_PDF_FIGURES', '1') == '0':
        return None
    pdfimages_bin = shutil.which('pdfimages')
    pdftoppm_bin = shutil.which('pdftoppm')
    if not pdfimages_bin and not pdftoppm_bin:
        return None
    pdf_url = _open_pdf_url_for(item)
    if not pdf_url:
        return None
    cid = 'frt-' + hashlib.sha256(('pdfv2:' + pdf_url).encode('utf-8')).hexdigest()[:20]
    arxiv_id = extract_arxiv_id(item)
    credit_base = f'arXiv:{arxiv_id}' if arxiv_id else '原论文 PDF'
    if existing_cover_file(library, cid):
        return {
            'cover_url': f'./api/frontier-cover/{cid}',
            'cover_kind': 'pdf_figure',
            'cover_caption': '',
            'cover_credit': f'{credit_base} 原论文主图',
            'cover_version': COVER_PIPELINE_VERSION,
        }
    try:
        raw_pdf = screening_mod._public_https_get(
            pdf_url,
            headers={'Accept': 'application/pdf,*/*;q=0.5'},
            timeout=15,
            max_bytes=MAX_PDF_BYTES,
        )
    except Exception:
        return None
    if not raw_pdf or not raw_pdf.startswith(b'%PDF-'):
        return None

    with tempfile.TemporaryDirectory(prefix='frontier-pdf-') as tmpdir:
        tmp = Path(tmpdir)
        pdf_path = tmp / 'paper.pdf'
        pdf_path.write_bytes(raw_pdf)

        # Tier A: Extract real embedded raster figures from pages 1-4 via pdfimages and enforce quality gate.
        if pdfimages_bin:
            try:
                subprocess.run(
                    [pdfimages_bin, '-png', '-f', '1', '-l', '4', str(pdf_path), str(tmp / 'img')],
                    capture_output=True,
                    timeout=12,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            best = None
            best_rank = None
            for img_path in sorted(tmp.glob('img-*.png'))[:16]:
                try:
                    data = img_path.read_bytes()
                except OSError:
                    continue
                if len(data) < 8_000 or len(data) > MAX_IMAGE_BYTES:
                    continue
                info = parse_image_info(data)
                rank = evaluate_paper_figure(data, info, src=img_path.name)
                if rank is None:
                    continue
                full_rank = (*rank, len(data))
                if best_rank is None or full_rank > best_rank:
                    best_rank = full_rank
                    best = (info, data)
            if best:
                info, data = best
                ext, w, h = info
                if not dry_run:
                    _save_cover_atomic(library, cid, ext, data)
                return {
                    'cover_url': f'./api/frontier-cover/{cid}',
                    'cover_kind': 'pdf_figure',
                    'cover_caption': '',
                    'cover_credit': f'{credit_base} 原论文主图',
                    'cover_size': [w, h],
                    'cover_version': COVER_PIPELINE_VERSION,
                }

        # Tier B: Strict Figure 1 region crop ONLY (when Figure 1 caption is found AND crop passes color/diagram gate).
        # Deliberately NEVER falls back to page-1 title/abstract screenshots!
        if pdftoppm_bin:
            crop = _locate_figure1_crop_box(pdf_path, dpi=150)
            if crop:
                page_idx, cx, cy, cw, ch = crop
                out_prefix = tmp / 'fig1'
                cmd = [
                    pdftoppm_bin, '-png', '-r', '150', '-f', str(page_idx), '-l', str(page_idx),
                    '-x', str(cx), '-y', str(cy), '-W', str(cw), '-H', str(ch),
                    '-singlefile', str(pdf_path), str(out_prefix),
                ]
                try:
                    subprocess.run(cmd, capture_output=True, timeout=12, check=False)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                png_path = tmp / 'fig1.png'
                if png_path.is_file():
                    try:
                        data = png_path.read_bytes()
                    except OSError:
                        data = b''
                    info = parse_image_info(data)
                    if data and len(data) <= MAX_IMAGE_BYTES and evaluate_paper_figure(data, info, caption='Figure 1') is not None:
                        ext, w, h = info
                        if not dry_run:
                            _save_cover_atomic(library, cid, ext, data)
                        return {
                            'cover_url': f'./api/frontier-cover/{cid}',
                            'cover_kind': 'pdf_fig1',
                            'cover_caption': '',
                            'cover_credit': f'{credit_base} 原论文 Figure 1',
                            'cover_size': [w, h],
                            'cover_version': COVER_PIPELINE_VERSION,
                        }
    return None


def _is_candidate_image_url_ok(url):
    text = str(url or '').strip()
    if not text.startswith('https://') or len(text) > 1024:
        return False
    if REJECTED_URL_RE.search(text):
        return False
    path_lower = urllib.parse.urlsplit(text).path.lower()
    if path_lower.endswith(('.svg', '.ico', '.gif')):
        return False
    return True


def resolve_cover(library, item, *, dry_run=False, allow_network=True):
    """Good Main Figure vs Iconic Fallback resolver.

    Priority:
      1. Good main figure from arXiv HTML (passes resolution, proportion & pixel color/diagram gate);
      2. Good main figure from open PDF (pdfimages / strict Figure 1 crop passing the same quality gate);
      3. Authentic non-template editorial image (Google/DeepMind/Meta/Nature/JMIR; bans HF title screenshots);
      4. Return None -> caller renders distinctive iconic studio visual (frontier-1..8.webp) with zero collision.
    """
    cid = str(item.get('canonical_id') or item.get('id') or '').strip()
    if not CANONICAL_ID_RE.fullmatch(cid):
        return None
    src_cid = 'frt-' + hashlib.sha256(('srcv2:' + cid).encode('utf-8')).hexdigest()[:20]

    # 1. Fast local cache hit for previously vetted v2 editorial cover.
    if existing_cover_file(library, src_cid):
        return {'cover_url': f'./api/frontier-cover/{src_cid}', 'cover_kind': 'source', 'cover_version': COVER_PIPELINE_VERSION}

    if not allow_network:
        return None

    # 2. Prefer real high-quality paper main figure (arXiv HTML -> PDF main figure) BEFORE generic hints/OG!
    fig = extract_arxiv_figure1(library, item, dry_run=dry_run, allow_network=True)
    if fig:
        return fig

    pdf_fig = extract_pdf_figure_or_preview(library, item, dry_run=dry_run, allow_network=True)
    if pdf_fig:
        return pdf_fig

    # 3. Authentic editorial artwork (explicit non-title hint or research blog og:image).
    candidates = []
    hint = str(item.get('cover_image_hint') or '').strip()
    if _is_candidate_image_url_ok(hint):
        candidates.append(hint)
    if not candidates:
        og = extract_og_image_url(item.get('landing_url') or item.get('url'))
        if _is_candidate_image_url_ok(og):
            candidates.append(og)

    for img_url in candidates[:2]:
        try:
            raw = screening_mod._public_https_get(
                img_url,
                headers={'Accept': 'image/webp,image/jpeg,image/png,*/*;q=0.5'},
                timeout=10,
                max_bytes=MAX_IMAGE_BYTES,
            )
        except Exception:
            continue
        info = parse_image_info(raw)
        if not passes_visual_gate(info):
            continue
        ext, w, h = info
        if dry_run:
            return {
                'cover_url': f'./api/frontier-cover/{src_cid}',
                'cover_kind': 'source',
                'cover_size': [w, h],
                'cover_version': COVER_PIPELINE_VERSION,
            }
        _save_cover_atomic(library, src_cid, ext, raw)
        return {
            'cover_url': f'./api/frontier-cover/{src_cid}',
            'cover_kind': 'source',
            'cover_size': [w, h],
            'cover_version': COVER_PIPELINE_VERSION,
        }
    return None


def _save_cover_atomic(library, cid, ext, raw):
    target_dir = cover_dir(library)
    fd, tmp_path = tempfile.mkstemp(suffix='.part', dir=target_dir)
    tmp = Path(tmp_path)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(raw)
        dest = target_dir / (cid + ext)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _strip_tags(text):
    return ' '.join(re.sub(r'<[^>]+>', ' ', str(text or '')).split())


def fetch_wikimedia_domain_cover(library, direction_id, *, dry_run=False, allow_network=True):
    """Optional Wikimedia Commons CC0/CC-BY domain cover (opt-in via PAPER_FRONTIER_WIKI_COVERS=1)."""
    query = DIRECTION_WIKI_QUERIES.get(direction_id)
    if not query or not allow_network or os.environ.get('PAPER_FRONTIER_WIKI_COVERS', '0') != '1':
        return None
    params = urllib.parse.urlencode({
        'action': 'query',
        'format': 'json',
        'generator': 'search',
        'gsrnamespace': '6',
        'gsrsearch': query,
        'gsrlimit': '8',
        'prop': 'imageinfo',
        'iiprop': 'url|size|mime|extmetadata',
        'iiurlwidth': '1280',
    })
    api_url = f'https://commons.wikimedia.org/w/api.php?{params}'
    try:
        payload = json.loads(
            screening_mod._public_https_get(
                api_url,
                headers={'Accept': 'application/json'},
                timeout=8,
                max_bytes=200_000,
            ).decode('utf-8', 'replace')
        )
    except Exception:
        return None
    pages = (payload.get('query') or {}).get('pages') or {}
    if not isinstance(pages, dict):
        return None
    for page in pages.values():
        infos = page.get('imageinfo') or []
        if not infos or not isinstance(infos[0], dict):
            continue
        ii = infos[0]
        mime = str(ii.get('mime') or '').lower()
        if mime not in ('image/jpeg', 'image/png', 'image/webp'):
            continue
        w = int(ii.get('thumbwidth') or ii.get('width') or 0)
        h = int(ii.get('thumbheight') or ii.get('height') or 0)
        if not passes_visual_gate(('.jpg', w, h)):
            continue
        meta = ii.get('extmetadata') or {}
        lic = _strip_tags((meta.get('LicenseShortName') or {}).get('value') or '')
        if not OPEN_LICENSE_RE.search(lic):
            continue
        thumb = str(ii.get('thumburl') or ii.get('url') or '').strip()
        if not _is_candidate_image_url_ok(thumb):
            continue
        cid = 'frt-' + hashlib.sha256(('wiki:' + thumb).encode('utf-8')).hexdigest()[:20]
        artist = _strip_tags((meta.get('Artist') or {}).get('value') or '')[:48]
        credit = f'Wikimedia Commons · {artist + " · " if artist else ""}{lic}'
        if existing_cover_file(library, cid):
            return {'cover_url': f'./api/frontier-cover/{cid}', 'cover_kind': 'wiki', 'cover_credit': credit}
        try:
            raw = screening_mod._public_https_get(
                thumb,
                headers={'Accept': 'image/webp,image/jpeg,image/png,*/*;q=0.5'},
                timeout=10,
                max_bytes=MAX_IMAGE_BYTES,
            )
        except Exception:
            continue
        info = parse_image_info(raw)
        if not passes_visual_gate(info):
            continue
        ext, rw, rh = info
        if not dry_run:
            _save_cover_atomic(library, cid, ext, raw)
        return {'cover_url': f'./api/frontier-cover/{cid}', 'cover_kind': 'wiki', 'cover_credit': credit, 'cover_size': [rw, rh]}
    return None


def resolve_column_cover(library, direction_id, items, *, dry_run=False, allow_network=True, used_urls=None):
    """Good Main Figure -> Distinctive Studio Iconic Cover resolver for domain columns (zero duplicate URLs)."""
    blocked = set(used_urls or ())
    # Priority 1a: Reuse any already-vetted v2 real paper figure or editorial cover attached to this column's items.
    for it in (items or []):
        existing_url = str(it.get('cover_url') or '').strip()
        existing_kind = str(it.get('cover_kind') or '')
        if (existing_url.startswith('./api/frontier-cover/frt-')
                and existing_url not in blocked
                and (existing_kind in ('arxiv_figure', 'pdf_figure', 'pdf_fig1')
                     or int(it.get('cover_version') or 0) >= COVER_PIPELINE_VERSION)):
            return {
                'cover_url': existing_url,
                'cover_kind': existing_kind or 'source',
                'cover_credit': str(it.get('cover_credit') or ''),
                'cover_caption': str(it.get('cover_caption') or ''),
                'cover_version': COVER_PIPELINE_VERSION,
            }

    # Priority 1b: Extract a high-quality main figure from top arXiv/PDF papers or authentic research blogs.
    if allow_network:
        ordered = sorted(
            list(items or []),
            key=lambda x: (
                1 if (extract_arxiv_id(x) or x.get('oa_pdf_url')) else 0,
                1 if x.get('content_kind') in ('paper_peer_reviewed', 'paper_preprint', 'research_blog') else 0,
                int(x.get('score') or 0),
            ),
            reverse=True,
        )
        for it in ordered[:5]:
            resolved = resolve_cover(library, it, dry_run=dry_run, allow_network=True)
            if resolved and resolved.get('cover_url') not in blocked:
                return {'cover_credit': '', 'cover_caption': '', **resolved}

        # Priority 2 (opt-in): Open-license scientific imagery via Wikimedia Commons when PAPER_FRONTIER_WIKI_COVERS=1.
        wiki = fetch_wikimedia_domain_cover(library, direction_id, dry_run=dry_run, allow_network=True)
        if wiki and wiki.get('cover_url') not in blocked:
            return {'cover_version': COVER_PIPELINE_VERSION, **wiki}

    # Priority 3: Return None so caller renders a unique bespoke studio iconic cover (frontier-1..8.webp).
    return None


def prune_old_covers(library, max_age_days=COVER_CACHE_TTL_DAYS):
    root = library.safe('.paperlib/frontier_covers')
    if not root.is_dir():
        return 0
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for path in root.iterdir():
        if not path.is_file():
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            pass
    return removed
