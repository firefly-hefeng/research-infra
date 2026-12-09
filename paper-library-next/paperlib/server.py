import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from . import frontier_covers
from . import frontier_daily
from . import literature_digest
from .worker import Scheduler, configuration
from .providers import public_settings, save_settings
from .insights import public_insight
from .graph import literature_graph
from .community_http import CommunityRoutes

WEB = Path(__file__).resolve().parent.parent / 'web'


def fulltext_restricted(paper):
    return (paper.get('bibliography') or {}).get('fulltext_policy') == 'restricted'


def catalog_paper(paper):
    """Publish reading metadata, without workspace paths, notes or processing errors."""
    result = {key: paper[key] for key in (
        'id', 'filename', 'status', 'created', 'updated', 'available', 'fulltext_available'
    ) if key in paper}
    result.update(notes='', favorite=False, card=None, bibliography=None)
    result['insight'] = public_insight(paper.get('insight'))
    card = paper.get('card')
    if card:
        result['card'] = {key: card[key] for key in (
            'schema_version', 'title', 'summary', 'venue', 'doi', 'year_note', 'year',
            'category', 'authors', 'tags', 'contributions', 'limitations',
            'needs_review', 'review_reason', 'updated_at'
        ) if key in card}
        reading = card.get('reading') or {}
        result['card']['reading'] = {key: reading[key] for key in (
            'takeaway', 'background', 'problem', 'method', 'experiments', 'results',
            'discussion', 'reproduction'
        ) if key in reading}
        if reading.get('result_table'):
            result['card']['reading']['result_table'] = {
                key: reading['result_table'][key] for key in ('caption', 'columns', 'rows')
                if key in reading['result_table']}
        if reading.get('resources'):
            result['card']['reading']['resources'] = [
                {key: resource[key] for key in ('label', 'url', 'kind') if key in resource}
                for resource in reading['resources'] if isinstance(resource, dict)]
        result['card']['evidence'] = [
            {key: evidence[key] for key in ('field', 'page', 'quote') if key in evidence}
            for evidence in card.get('evidence', []) if isinstance(evidence, dict)]
    bibliography = paper.get('bibliography')
    if bibliography:
        result['bibliography'] = {key: bibliography[key] for key in (
            'title', 'summary', 'venue', 'doi', 'year', 'category', 'authors', 'tags',
            'url', 'review_state', 'fulltext_policy', 'source_record_ids', 'imported_at'
        ) if key in bibliography}
        result['bibliography']['provenance'] = [
            {key: source[key] for key in ('label', 'sha256', 'record_id') if key in source}
            for source in bibliography.get('provenance', []) if isinstance(source, dict)
        ]
    return result


def serve(library, host='127.0.0.1', port=4186):
    password = os.environ.get('PAPER_PASSWORD', '')
    if host not in ('127.0.0.1', 'localhost', '::1') and len(password) < 12:
        raise ValueError('非本机监听需要至少 12 位的 PAPER_PASSWORD')
    public_origin = os.environ.get('PAPER_PUBLIC_ORIGIN', '').rstrip('/')
    allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}', f'[::1]:{port}'}
    if public_origin:
        parsed = urlsplit(public_origin)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise ValueError('PAPER_PUBLIC_ORIGIN 必须为完整 http(s) 地址')
        allowed_hosts.add(parsed.netloc)
    sessions, attempts = {}, {}
    session_lock = threading.Lock()
    scheduler = Scheduler(library)
    community = CommunityRoutes(library)
    if os.environ.get('PAPER_EXTERNAL_DISCOVERY_ENABLED', '1') != '0':
        community.radar.enable_auto_refresh()
    scheduler_thread = threading.Thread(target=scheduler.loop, daemon=True)

    class Handler(BaseHTTPRequestHandler):
        server_version = 'PaperLibrary/1.0'

        def log_message(self, fmt, *args):
            print('%s %s' % (self.log_date_time_string(), fmt % args), flush=True)

        def send_headers(self, status, content_type, length=None, extra=None):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'same-origin')
            extra_keys = {k.lower() for k in (extra or {})}
            if 'cache-control' not in extra_keys:
                self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; frame-src 'self'; object-src 'none'; frame-ancestors 'self'")
            if length is not None:
                self.send_header('Content-Length', str(length))
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()

        def json(self, data, status=200, extra=None):
            data = json.dumps(data, ensure_ascii=False).encode()
            self.send_headers(status, 'application/json; charset=utf-8', len(data), extra)
            self.wfile.write(data)

        def body(self):
            length = int(self.headers.get('Content-Length', '0'))
            if length > 128000 or length < 0:
                raise ValueError('请求过大')
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('仅接受 JSON 请求')
            value = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(value, dict):
                raise ValueError('请求必须是对象')
            return value

        def authenticated(self):
            if not password:
                return True
            cookie = dict(x.strip().split('=', 1) for x in self.headers.get('Cookie', '').split(';') if '=' in x)
            with session_lock:
                return sessions.get(cookie.get('paper_session'), 0) > time.time()

        def boundary(self, write=False):
            host_header = self.headers.get('Host', '')
            if host_header not in allowed_hosts:
                self.json({'error': 'Host 未获允许；远程部署需配置 PAPER_PUBLIC_ORIGIN'}, 403)
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in {f'http://{host_header}', f'https://{host_header}', public_origin}:
                self.json({'error': '跨站请求被拒绝'}, 403)
                return False
            if write and self.headers.get('X-Paper-Library') != '1':
                self.json({'error': '缺少请求校验头'}, 403)
                return False
            return True

        def dispatch(self, method):
            if not self.boundary(method != 'GET'):
                return
            path = urlsplit(self.path).path
            if path == '/api/login' and method == 'POST':
                body = self.body()
                with session_lock:
                    ip = self.client_address[0]
                    recent = [t for t in attempts.get(ip, []) if time.time() - t < 60]
                    attempts[ip] = recent
                    if len(recent) >= 8:
                        self.json({'error': '尝试过于频繁，请一分钟后重试'}, 429)
                        return
                    if not isinstance(body.get('password'), str) or not hmac.compare_digest(body['password'].encode('utf-8'), password.encode('utf-8')):
                        recent.append(time.time())
                        self.json({'error': '密码不正确'}, 401)
                        return
                    token = secrets.token_urlsafe(32)
                    sessions[token] = time.time() + 86400
                    for key in list(sessions):
                        if sessions[key] < time.time():
                            sessions.pop(key)
                secure = '; Secure' if public_origin.startswith('https:') else ''
                self.json({'ok': True}, extra={'Set-Cookie': f'paper_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400{secure}'})
                return
            if path.startswith('/api/') and not self.authenticated():
                self.json({'error': '请登录后访问文献库', 'login_required': True}, 401)
                return
            if path == '/api/community' or path.startswith('/api/community/'):
                community.handle(self, method, path, urlsplit(self.path).query)
            elif path in ('/api/literature-digest', '/api/frontier-edition') and method == 'GET':
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if set(params) - {'direction', 'day'} or len(params.get('direction', [])) > 1 or len(params.get('day', [])) > 1:
                    raise ValueError('仅支持 direction 与 day 参数')
                self.json(literature_digest.read(
                    library,
                    direction=params.get('direction', [''])[0],
                    day=params.get('day', [''])[0],
                ))
            elif path == '/api/frontier/feed.xml' and method == 'GET':
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if set(params) - {'scope', 'direction', 'tier'}:
                    raise ValueError('仅支持 scope、direction 与 tier 参数')
                xml_bytes = frontier_daily.render_atom_feed(
                    library,
                    public_origin=public_origin or 'https://rmp.wuwangwo.top',
                    scope=params.get('scope', ['all'])[0] or 'all',
                    direction=params.get('direction', [''])[0],
                    tier=params.get('tier', [''])[0],
                ).encode('utf-8')
                self.send_headers(200, 'application/atom+xml; charset=utf-8', len(xml_bytes),
                                  {'Cache-Control': 'private, max-age=300'})
                self.wfile.write(xml_bytes)
            elif path == '/api/home' and method == 'GET':
                self.json(community.store.home())
            elif path == '/api/graph' and method == 'GET':
                self.json(literature_graph(library.papers()))
            elif path in ('/api/catalog', '/api/state') and method == 'GET':
                papers = library.papers()
                for item in papers:
                    try:
                        library.record_pdf_path(item)
                        item['available'] = True
                    except (ValueError, FileNotFoundError):
                        item['available'] = False
                    item['fulltext_available'] = item['available'] and not fulltext_restricted(item)
                if path == '/api/catalog':
                    self.json({'papers': [catalog_paper(item) for item in papers],
                               'jobs': [], 'agent': {'configured': False, 'enabled': False},
                               'running': False, 'access': {'can_manage': False}})
                else:
                    self.json({'root': str(library.root), 'inbox': str(library.root / 'inbox'),
                               'papers': papers, 'jobs': library.jobs(),
                               'agent': public_settings(configuration(library)),
                               'running': scheduler.active.locked(), 'scheduler_error': scheduler.last_error,
                               'access': {'can_manage': True}})
            elif path == '/api/settings' and method == 'GET':
                self.json(public_settings(configuration(library)))
            elif path == '/api/settings' and method == 'PATCH':
                save_settings(library, self.body())
                self.json(public_settings(configuration(library)))
            elif path == '/api/scan' and method == 'POST':
                self.body()
                self.json(library.scan())
            elif path == '/api/run' and method == 'POST':
                self.body()
                scheduler.trigger()
                self.json({'started': True}, 202)
            elif re.fullmatch(r'/api/papers/[a-f0-9]{64}/reading', path) and method == 'POST':
                self.body()
                paper_id = path.split('/')[-2]
                scheduler.trigger(paper_ids=[paper_id])
                self.json({'started': True, 'task': 'reading', 'paper_id': paper_id}, 202)
            elif re.fullmatch(r'/api/papers/[a-f0-9]{64}', path) and method == 'PATCH':
                self.json(library.edit(path.split('/')[-1], self.body()))
            elif re.fullmatch(r'/api/papers/[a-f0-9]{64}/pdf', path) and method == 'GET':
                try:
                    paper_id = path.split('/')[-2]
                    paper = library.record(paper_id)
                    if fulltext_restricted(paper):
                        self.json({'error': '此批导入仅开放题录；原文需按团队授权访问。'}, 403)
                        return
                    pdf = library.record_pdf_path(paper)
                except (KeyError, ValueError, FileNotFoundError):
                    self.json({'error': '未找到这篇论文的 PDF 原文'}, 404)
                    return
                self.send_file(pdf, 'application/pdf', ranges=True)
            elif path == '/api/export' and method == 'GET':
                self.json({'schema_version': 1, 'papers': library.papers()}, extra={'Content-Disposition': 'attachment; filename="paper-library.json"'})
            elif path == '/api/skill' and method == 'GET':
                self.send_file(WEB.parent / 'skills/paper-curator/SKILL.md', 'text/plain; charset=utf-8')
            elif method == 'GET' and path in ('/', '/manage', '/app.js', '/style.css', '/graph.js', '/graph.css',
                                              '/community.js', '/community.css', '/lens.js', '/lens.css', '/upload.js',
                                              '/screening.js', '/screening.css', '/frontier.js', '/frontier.css',
                                              '/vendor/swiper/swiper-bundle.min.js', '/vendor/swiper/swiper-bundle.min.css',
                                              '/literature-shell.css', '/discovery-design.css', '/catalog-design.css',
                                              '/vendor/katex/katex.min.js', '/vendor/katex/katex.min.css'):
                file = WEB / ('index.html' if path in ('/', '/manage') else path[1:])
                # Use stable types: Windows may associate .js with text/plain.
                content_type = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html'}[file.suffix]
                self.send_file(file, content_type + '; charset=utf-8')
            elif method == 'GET' and re.fullmatch(r'/api/frontier-cover/frt-[0-9a-f]{20}', path):
                found = frontier_covers.existing_cover_file(library, path.rsplit('/', 1)[-1])
                if not found:
                    self.json({'error': '未找到该条目的封面缓存'}, 404)
                    return
                file, mime = found
                self.send_file(file, mime, extra={'Cache-Control': 'private, max-age=86400'})
            elif method == 'GET' and re.fullmatch(r'/frontier-[1-8]\.webp', path):
                file = WEB / path[1:]
                if not file.is_file():
                    self.json({'error': '文件不存在'}, 404)
                    return
                self.send_file(file, 'image/webp')
            elif method == 'GET' and re.fullmatch(r'/vendor/katex/fonts/[A-Za-z0-9_-]+\.woff2', path):
                font_root = (WEB / 'vendor/katex/fonts').resolve()
                file = (WEB / path[1:]).resolve()
                if file.parent != font_root or not file.is_file():
                    self.json({'error': '文件不存在'}, 404)
                    return
                self.send_file(file, 'font/woff2', extra={'Cache-Control': 'public, max-age=31536000, immutable'})
            else:
                self.json({'error': '接口不存在'}, 404)

        def send_file(self, file, mime, ranges=False, extra=None):
            size = file.stat().st_size
            start, end, status = 0, size - 1, 200
            headers = dict(extra or {})
            if ranges:
                headers['Accept-Ranges'] = 'bytes'
            requested = self.headers.get('Range') if ranges else None
            if requested:
                match = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
                if not match or not any(match.groups()):
                    self.send_headers(416, mime, 0, {'Content-Range': f'bytes */{size}'})
                    return
                a, b = match.groups()
                if a:
                    start, end = int(a), min(int(b), size - 1) if b else size - 1
                else:
                    start = max(0, size - int(b))
                if start >= size or end < start or (not a and int(b) == 0):
                    self.send_headers(416, mime, 0, {'Content-Range': f'bytes */{size}'})
                    return
                status = 206
                headers['Content-Range'] = f'bytes {start}-{end}/{size}'
            self.send_headers(status, mime, end - start + 1, headers)
            with file.open('rb') as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def handle_request(self, method):
            self.connection.settimeout(30)
            try:
                self.dispatch(method)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except PermissionError as exc:
                self.json({'error': str(exc)}, 403)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                self.json({'error': str(exc)}, 400)
            except BlockingIOError:
                self.json({'error': '已有整理进程正在运行'}, 409)
            except Exception as exc:
                print('Request failed:', type(exc).__name__, str(exc), flush=True)
                self.json({'error': '服务端处理失败，请检查日志'}, 500)

        def do_GET(self):
            self.handle_request('GET')

        def do_POST(self):
            self.handle_request('POST')

        def do_PATCH(self):
            self.handle_request('PATCH')

    # One server per library; CLI scans and commits use a separate writer lock.
    with library.lock('server', blocking=False):
        httpd = ThreadingHTTPServer((host, port), Handler)
        scheduler_thread.start()
        if os.environ.get('PAPER_EXTERNAL_DISCOVERY_ENABLED', '1') != '0':
            threading.Thread(target=community.radar.run_schedule, args=(scheduler.stop,), daemon=True).start()
        print(f'Paper Library: http://{host}:{port} | {library.root}', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            scheduler.stop.set()
            httpd.server_close()
