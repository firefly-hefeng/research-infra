"""Bounded /progress/ reverse proxy for the existing loopback-only registry."""
from http.client import HTTPConnection, HTTPException
import re
from urllib.parse import urlsplit

FULL_JSON_READS = {'/api/eln', '/api/eln/overview', '/api/eln/export.json', '/api/team/project-cards'}
CARD_IMAGE = re.compile(r'/api/team/project-cards/images/[0-9a-f]{64}/[0-9a-f]{64}\Z')
DAILY_UPLOAD_MAX_BODY = 20 * 1024 * 1024 + 100_000
NOTEBOOK_ENTRIES = re.compile(r'/api/notebooks/[A-Za-z0-9][A-Za-z0-9_-]{0,95}/[a-z][a-z0-9_-]{1,31}/entries\Z')


def proxy_progress(handler):
    if not handler._valid_host() or not handler._same_origin():
        return handler._json({'error':'请求来源不允许'},403)
    if not handler._authenticated():
        return handler._json({'error':'资源中心访问验证未通过'},401)
    parsed=urlsplit(handler.path)
    if parsed.path == '/progress':
        target = '/progress/' + ('?' + parsed.query if parsed.query else '')
        return handler._send(308,b'', 'text/plain', extra_headers={'Location':target})
    path=parsed.path[len('/progress'):]
    if not path.startswith('/') or path.startswith('//') or '\\' in path:
        return handler._json({'error':'无效路径'},400)
    if handler.command not in ('GET','HEAD','POST') or (handler.command=='POST' and path not in {'/api/report-draft','/api/uploads','/api/daily/uploads','/api/members','/api/research-experiments','/api/research-results/management'} and not NOTEBOOK_ENTRIES.fullmatch(path)):
        return handler._json({'error':'该路径不接受此操作'},405)
    body=None
    headers={}
    if (path == '/api/research-results/management' or (path == '/api/report-draft' and handler.command == 'POST')) and handler.headers.get('Cookie'):
        headers['Cookie'] = handler.headers['Cookie']
    if handler.command=='POST':
        if handler.headers.get('Transfer-Encoding') or len(handler.headers.get_all('Content-Length',[]))!=1:
            return handler._json({'error':'必须提供单个 Content-Length'},411)
        try: length=int(handler.headers['Content-Length'])
        except ValueError: return handler._json({'error':'无效长度'},400)
        limit = DAILY_UPLOAD_MAX_BODY if path == '/api/daily/uploads' else 100_000
        if not 0 <= length <= limit:
            return handler._json({'error':'上传超过大小限制'},413)
        handler.connection.settimeout(15)
        try: body=handler.rfile.read(length)
        except OSError: return handler._json({'error':'上传超时'},408)
        if len(body)!=length:
            return handler._json({'error':'上传数据不完整'},400)
        headers={**headers, 'Content-Type':handler.headers.get('Content-Type',''),
                 'X-Requested-With':handler.headers.get('X-Requested-With',''),
                 'Origin':'http://127.0.0.1:8766'}
    conn=HTTPConnection('127.0.0.1',8766,timeout=20)
    try:
        conn.request(handler.command, path+('?' + parsed.query if parsed.query else ''), body=body, headers=headers)
        response=conn.getresponse()
        response_limit = 2_000_000
        if handler.command == 'GET':
            if path in FULL_JSON_READS:
                response_limit = 8_000_000
            elif CARD_IMAGE.fullmatch(path):
                response_limit = 16 * 1024 * 1024
            elif path == '/api/team-inventory/workbook':
                response_limit = 32 * 1024 * 1024
        data=response.read(response_limit + 1)
        if len(data)>response_limit:
            return handler._json({'error':'模块响应超过限制'},502)
        handler._send(response.status,data,response.getheader('Content-Type','application/json'))
    except (OSError,HTTPException):
        handler._json({'error':'科研进度模块暂时不可用，请联系维护人员'},503)
    finally:
        conn.close()
