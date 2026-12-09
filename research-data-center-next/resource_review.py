"""Administrator-only card review HTTP surface, separate from read-only MCP."""
import hashlib
import hmac
from http.cookies import SimpleCookie, CookieError
import json
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

import resource_workflow as workflow

PREFIX = '/api/admin/resource-cards'
COOKIE = 'sounex_card_review'
TTL = 60 * 60


class ReviewAccess:
    def __init__(self, cfg):
        self.cfg = cfg
        self.sessions = {}
        self.failures = []
        self.lock = threading.Lock()
        reviewers = cfg.get('reviewers', [])
        if not isinstance(reviewers, list) or any(
            not isinstance(v, dict) or set(v) != {'name', 'token_sha256'}
            or not isinstance(v['name'], str) or not v['name'].strip() or len(v['name']) > 100
            or not re.fullmatch('[0-9a-f]{64}', str(v['token_sha256'])) for v in reviewers):
            raise ValueError('审核人须配置姓名和高熵独立令牌的 SHA-256')
        if len({v['token_sha256'] for v in reviewers}) != len(reviewers):
            raise ValueError('审核令牌不能共用')
        self.reviewers = reviewers
        self.origins = cfg.get('review_origins', [])
        if not isinstance(self.origins, list) or any(
            not isinstance(v, str) or not v.startswith('https://') or urlsplit(v).path
            or urlsplit(v).query or urlsplit(v).fragment or urlsplit(v).username for v in self.origins):
            raise ValueError('review_origins 只能配置准确的 HTTPS 来源，不带路径')

    def identity(self, handler):
        try:
            cookie = SimpleCookie()
            raw = handler.headers.get('Cookie', '')
            if len(raw) > 4096:
                return None
            cookie.load(raw)
            token = cookie[COOKIE].value if COOKIE in cookie else ''
        except CookieError:
            return None
        with self.lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v['expires'] > time.time()}
            return self.sessions.get(token)

    def cookie(self, token, *, expire=False):
        secure = '; Secure' if self.origins else ''
        return f'{COOKIE}={token}; Path={PREFIX}; HttpOnly; SameSite=Strict; Max-Age={0 if expire else TTL}{secure}'

    def login(self, token):
        with self.lock:
            self.failures = [v for v in self.failures if v > time.time() - 60]
            if len(self.failures) >= 10:
                return None
            digest = hashlib.sha256(token.encode()).hexdigest()
            reviewer = next((v['name'] for v in self.reviewers if hmac.compare_digest(v['token_sha256'], digest)), None)
            if not reviewer:
                self.failures.append(time.time())
                return None
            token = secrets.token_urlsafe(32)
            session = dict(reviewer=reviewer, csrf=secrets.token_urlsafe(32), expires=time.time() + TTL)
            self.sessions[token] = session
            return token, session


def handle(handler):
    """Called before general API routing, never accepts the shared catalog token as admin."""
    access = handler.server.card_review
    if not access:
        return handler._error(503, 'review_disabled', '资源审核尚未配置；正式卡片继续使用已确认内容。')
    if (not handler._valid_host() or len(handler.headers.get_all('Host', [])) != 1
            or len(handler.headers.get_all('Origin', [])) > 1):
        return handler._error(403, 'invalid_host', '请求来源无效。')
    origin = handler.headers.get('Origin')
    if not handler._same_origin() and origin not in access.origins:
        return handler._error(403, 'invalid_origin', '请从本网站打开审核页面。')
    if not handler._authenticated():
        return handler._error(401, 'unauthenticated', '请先登录科研工作台。')
    parsed = urlsplit(handler.path)
    route = parsed.path.removeprefix(PREFIX)
    if parsed.query:
        return handler._error(400, 'invalid_query', '审核接口不接受查询参数。')
    session = access.identity(handler)
    if handler.command in ('GET', 'HEAD'):
        if route == '/session':
            return handler._json(dict(configured=bool(access.reviewers), authenticated=bool(session),
                                      reviewer=session['reviewer'] if session else None, csrf=session['csrf'] if session else None))
        if not session:
            return handler._error(403, 'review_forbidden', '只有指定审核人可以查看草稿和原始依据。')
        try:
            if route == '':
                return handler._json(workflow.listing(access.cfg))
            if re.fullmatch('/[0-9a-f]{32}', route):
                return handler._json(workflow.detail(access.cfg, route[1:]))
            return handler._error(404, 'not_found', '审核记录不存在。')
        except (KeyError, FileNotFoundError):
            return handler._error(404, 'not_found', '审核记录不存在。')
    if handler.command != 'POST':
        return handler._error(405, 'method_not_allowed', '只允许查看或明确的审核操作。')
    if route != '/session' and not session:
        return handler._error(403, 'review_forbidden', '需要独立的管理员审核身份。')
    if route != '/session' and not hmac.compare_digest(
            handler.headers.get('X-Review-CSRF', '').encode('utf-8'), session['csrf'].encode('utf-8')):
        return handler._error(403, 'invalid_csrf', '请刷新审核页面后重试。')
    try:
        lengths = handler.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or handler.headers.get('Transfer-Encoding'):
            return handler._error(411, 'length_required', '需要明确的 JSON 长度。')
        length = int(lengths[0])
        if not 0 <= length <= 12000:
            return handler._error(413, 'too_large', '审核请求过大。')
        if handler.headers.get_content_type() != 'application/json':
            return handler._error(415, 'invalid_content_type', '请提交 JSON。')
        handler.connection.settimeout(10)
        body = json.loads(handler.rfile.read(length))
        if not isinstance(body, dict):
            raise ValueError('需要 JSON 对象')
        if route == '/session':
            if set(body) != {'token'} or not isinstance(body['token'], str) or not 32 <= len(body['token']) <= 256:
                raise ValueError('请填写独立的审核令牌')
            result = access.login(body['token'])
            if not result:
                return handler._error(403, 'invalid_reviewer', '审核凭据不正确，或尝试次数过多。')
            token, session = result
            return handler._json(dict(authenticated=True, reviewer=session['reviewer'], csrf=session['csrf']),
                                 extra_headers={'Set-Cookie': access.cookie(token)})
        if route == '/logout':
            with access.lock:
                access.sessions = {k: v for k, v in access.sessions.items() if v is not session}
            return handler._json(dict(authenticated=False), extra_headers={'Set-Cookie': access.cookie('', expire=True)})
        if not re.fullmatch('/[0-9a-f]{32}/decision', route):
            return handler._error(404, 'not_found', '审核记录不存在。')
        if set(body) != {'decision', 'note', 'candidate_sha256'} or not all(isinstance(v, str) for v in body.values()):
            raise ValueError('需要 decision、note、candidate_sha256；审核人由服务器身份确定')
        return handler._json(workflow.decide(access.cfg, route.split('/')[1], body['decision'],
                                            session['reviewer'], body['note'], body['candidate_sha256']))
    except (ValueError, UnicodeError) as exc:
        return handler._error(409, 'review_conflict', str(exc)[:200])
    except KeyError:
        return handler._error(404, 'not_found', '审核记录不存在。')
