"""Expose the three already-published, read-only resource views to the route preview."""
import errno
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socket
from socketserver import ThreadingUnixStreamServer
import stat
import sys
from urllib.parse import urlsplit

VIEWS = frozenset(('/api/platform/storage', '/api/platform/servers', '/api/platform/compute-reports'))
MAX_BYTES = 16 * 1024 * 1024

class PublishedView(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve_view()

    def do_HEAD(self):
        self.serve_view()

    def serve_view(self):
        url = urlsplit(self.path)
        if url.scheme or url.netloc or url.fragment or url.path not in VIEWS or len(self.path) > 8192:
            self.reply(404, b'{"error":"unknown published view"}')
            return
        conn = HTTPConnection('127.0.0.1', 8765, timeout=20)
        try:
            target = url.path + ('?' + url.query if url.query else '')
            conn.request('GET', target, headers={'Accept': 'application/json'})
            response = conn.getresponse()
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES or response.getheader('Content-Type', '').split(';')[0] != 'application/json':
                raise ValueError('unexpected published response')
            if response.status == 200 and url.path == '/api/platform/storage':
                data = json.loads(body)
                for key in ('enabled', 'scan_enabled'):
                    if key in data:
                        data[key] = False
                body = json.dumps(data,ensure_ascii=False,separators=(',', ':')).encode()
            self.reply(response.status, body)
        except (OSError, HTTPException, ValueError):
            self.reply(503, '{"error":"已发布的服务器资源数据暂时无法读取"}'.encode())
        finally:
            conn.close()

    def reply(self,status,body):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def log_message(self,*args):
        pass

if __name__ == '__main__':
    os.umask(0o077)
    path = Path(sys.argv[1])
    if os.path.lexists(path):
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise SystemExit('Unexpected file at preview socket')
        with socket.socket(socket.AF_UNIX) as existing:
            if existing.connect_ex(str(path)) != errno.ECONNREFUSED:
                raise SystemExit('Preview socket is in use')
        path.unlink()
    with ThreadingUnixStreamServer(str(path), PublishedView) as server:
        server.serve_forever()
