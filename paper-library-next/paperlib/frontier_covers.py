"""Option B real-source cover image extraction, binary dimension validation & local same-origin cache.

Pure Python standard library (zero Pillow dependency). Every outbound HTTP request passes through
screening._public_https_get so SSRF, private IP blocking, redirect limits and size caps remain strict.
Cached covers live under <library.root>/.paperlib/frontier_covers/ and are served same-origin to satisfy
Content-Security-Policy (img-src 'self' data:).
"""
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import struct
import tempfile
import time
import urllib.parse

from . import screening as screening_mod


MAX_HTML_BYTES = 160_000
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MIN_WIDTH = 600
MIN_HEIGHT = 300
MIN_ASPECT = 1.20
MAX_ASPECT = 2.70
COVER_CACHE_TTL_DAYS = 45
CANONICAL_ID_RE = re.compile(r'^frt-[0-9a-f]{20}$')

# Domains that commonly publish meaningful landscape editorial/model/paper thumbnails.
OG_ELIGIBLE_HOSTS = (
    'huggingface.co',
    'research.google',
    'blog.google',
    'deepmind.google',
    'ai.meta.com',
    'github.com',
    'jmir.org',
    'www.jmir.org',
    'nature.com',
    'www.nature.com',
    'thelancet.com',
    'www.thelancet.com',
    'science.org',
    'www.science.org',
)

# Reject site-wide logos, icons, avatars, or generic placeholders masquerading as article covers.
REJECTED_URL_RE = re.compile(
    r'(?:favicon|apple-touch-icon|site[-_]?icon|default[-_]?og|og[-_]?default|placeholder|'
    r'avatar|spinner|badge|social[-_]?share[-_]?default|logo(?:[-_.\/]|$)|'
    r'opengraph\.githubassets\.com|cdn-avatars\.huggingface\.co)',
    re.I,
)

EXT_TO_MIME = {
    '.webp': 'image/webp',
    '.jpg': 'image/jpeg',
    '.png': 'image/png',
}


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


def passes_visual_gate(info):
    """Require high-resolution landscape aspect ratio suitable for hero carousel covers."""
    if not info:
        return False
    _, w, h = info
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
    """Fetch initial HTML bytes from eligible domains and extract og:image / twitter:image."""
    url = str(landing_url or '').strip()
    if not url.startswith('https://'):
        return ''
    host = (urllib.parse.urlsplit(url).hostname or '').lower()
    if not any(host == d or host.endswith('.' + d) for d in OG_ELIGIBLE_HOSTS):
        return ''
    try:
        raw = screening_mod._public_https_get(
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
    resolved = urllib.parse.urljoin(url, picked)
    return resolved if resolved.startswith('https://') else ''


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
    """Option B: Try real source cover image first (cached locally); return None to fallback to studio theme."""
    cid = str(item.get('canonical_id') or item.get('id') or '').strip()
    if not CANONICAL_ID_RE.fullmatch(cid):
        return None

    # 1. Reuse already-cached local real cover (zero network overhead on repeat editions!).
    cached = existing_cover_file(library, cid)
    if cached:
        return {'cover_url': f'./api/frontier-cover/{cid}', 'cover_kind': 'source'}

    if not allow_network:
        return None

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
            return {'cover_url': f'./api/frontier-cover/{cid}', 'cover_kind': 'source', 'cover_size': [w, h]}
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
        return {'cover_url': f'./api/frontier-cover/{cid}', 'cover_kind': 'source', 'cover_size': [w, h]}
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
