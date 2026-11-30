import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from email.message import Message
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote, urlencode
import zipfile

from paperlib.community_http import CommunityRoutes, MAX_UPLOAD, member_for
from paperlib.library import Library
from test_library import pdf_bytes


class MemberUploadTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.library = Library(Path(work.name) / 'papers')
        self.routes = CommunityRoutes(self.library)
        demo = patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '1', 'PAPER_MEMBER_AUTH_PORT': ''})
        demo.start()
        self.addCleanup(demo.stop)
        model = patch.object(self.routes.store, '_model', return_value=None)
        model.start()
        self.addCleanup(model.stop)
        self.data = pdf_bytes()
        self.ident = hashlib.sha256(self.data).hexdigest()

    def request(self, folder='', *, body=None, declared=None, client='127.0.0.1', headers=None, params=None, ctype='application/pdf'):
        content = self.data if body is None else body
        fields = Message()
        fields['Content-Type'] = ctype
        fields['Content-Length'] = str(len(content) if declared is None else declared)
        for key, value in (headers or {}).items():
            fields[key] = value
        handler = SimpleNamespace(server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                                  client_address=(client, 12345), rfile=io.BytesIO(content), headers=fields,
                                  json=lambda record, status=200: (status, record))
        query = urlencode({'filename': 'sample.pdf', 'folder_id': folder, **(params or {})})
        return self.routes.handle(handler, 'POST', '/api/community/upload', query)

    def test_upload_defaults_to_public_and_adds_duplicate_to_second_folder(self):
        status, first = self.request('neuro_speech')
        self.assertEqual(status, 200)
        self.assertEqual(first, {'paper_id': self.ident, 'added': True, 'warning': ''})
        pdf = self.library.pdf_path(self.ident)
        self.assertEqual(pdf.read_bytes(), self.data)
        self.assertEqual(self.library.record(self.ident)['bibliography']['fulltext_policy'], 'public')
        for folder in ['representation', 'representation', 'neuro_speech']:
            status, result = self.request(folder, params={'filename': 'new-name.pdf'})
            self.assertEqual(status, 200)
            self.assertEqual(result, {'paper_id': self.ident, 'added': False, 'warning': ''})
        self.assertEqual(len(self.library.papers()), 1)
        self.assertEqual(list(self.library.root.rglob('*.pdf')), [pdf])
        self.assertEqual(self.library.record(self.ident)['filename'], 'sample.pdf')
        links = self.routes.store.snapshot('local:developer')['papers'][self.ident]['folders']
        self.assertEqual([(row['id'], row['primary']) for row in links], [('neuro_speech', True), ('representation', False)])

    def test_upload_restricted_and_star_flags(self):
        status, res = self.request('psych', params={'filename': 'dep.pdf', 'restricted': '1', 'star': '1', 'note': '重点精读'})
        self.assertEqual(status, 200)
        self.assertEqual(self.library.record(self.ident)['bibliography']['fulltext_policy'], 'restricted')
        item = self.routes.store.snapshot('local:developer')['papers'][self.ident]
        self.assertTrue(item['starred'])
        self.assertEqual(item['recommendation'], '重点精读')

    def test_zip_archive_upload_into_custom_topic(self):
        topic = self.routes.store.dispatch('folder', {
            'name': '抑郁多模态专题', 'scope_rule': '抑郁症语音文本识别', 'lens_type': 'auto', 'reading_questions': [],
        }, 'local:developer', '本地开发成员')['id']
        pdf1 = pdf_bytes('Depression speech multimodal fusion study')
        pdf2 = pdf_bytes('Parkinson dysarthria longitudinal acoustic markers')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr('sub/../../depression_paper.pdf', pdf1)
            zf.writestr('parkinson.pdf', pdf2)
            zf.writestr('__MACOSX/._ghost.pdf', b'%PDF-ghost')
            zf.writestr('notes.txt', b'not a pdf')
        status, result = self.request(topic, body=buf.getvalue(), ctype='application/zip', params={'filename': 'bundle.zip'})
        self.assertEqual(status, 200)
        self.assertTrue(result['archive'])
        self.assertEqual(result['added'], 2)
        self.assertEqual(result['skipped'], 1)
        snap = self.routes.store.snapshot('local:developer')['papers']
        id1 = hashlib.sha256(pdf1).hexdigest()
        id2 = hashlib.sha256(pdf2).hexdigest()
        self.assertEqual(self.library.record(id1)['filename'], 'depression_paper.pdf')
        # Custom topic linked cleanly alongside auto-assigned official directions!
        self.assertIn(topic, [f['id'] for f in snap[id1]['folders']])
        self.assertIn('psych', [f['id'] for f in snap[id1]['folders']])
        self.assertIn(topic, [f['id'] for f in snap[id2]['folders']])
        self.assertIn('neuro_speech', [f['id'] for f in snap[id2]['folders']])

    def test_duplicate_can_supply_missing_primary(self):
        self.assertIn('待归类', self.request()[1]['warning'])
        self.assertEqual(self.request('data_review')[1]['warning'], '')
        links = self.routes.store.snapshot('local:developer')['papers'][self.ident]['folders']
        self.assertEqual([(r['id'], r['primary']) for r in links], [('data_review', True)])

    def test_pending_copy_reports_warning_without_archiving_it(self):
        path = self.library.safe('inbox/unreviewed.pdf')
        path.write_bytes(self.data)
        self.library.scan(settle_seconds=0)
        status, result = self.request('neuro_speech')
        self.assertEqual(status, 200)
        self.assertEqual(result['paper_id'], self.ident)
        self.assertFalse(result['added'])
        self.assertIn('待整理', result['warning'])
        self.assertEqual(self.library.record(self.ident)['status'], 'pending')
        self.assertIsNone(self.library.record(self.ident)['bibliography'])
        self.assertEqual(list(self.library.root.rglob('*.pdf')), [path])

    def test_size_truncation_and_invalid_content_leave_no_partial_file(self):
        for declared, data in [(0, b''), (MAX_UPLOAD + 1, b''), (12, b'%PDF-1.4'), (5, b'hello')]:
            with self.subTest(length=declared), self.assertRaises(ValueError):
                self.request(declared=declared, body=data)
            self.assertEqual(self.library.papers(), [])
            self.assertFalse(list(self.library.root.rglob('*.part')))
            self.assertFalse(list(self.library.root.rglob('*.pdf')))

    def test_trusted_member_name_header_and_client_claim_rejection(self):
        claim = {'name': 'member', 'subject': 'a' * 64}
        headers = {'X-RMP-Subject': claim['subject'], 'X-RMP-Name': claim['name']}
        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '0'}):
            self.assertEqual(self.request(headers=headers, params=claim)[0], 403)
        self.assertEqual(self.request(client='192.0.2.12', headers=headers, params=claim)[0], 403)
        self.assertEqual(self.library.papers(), [])

        class AuthStub(BaseHTTPRequestHandler):
            def do_GET(self):
                if (self.path == '/internal/mcp/member'
                        and self.headers.get('Host') == 'platform.example:8443'
                        and self.headers.get('Cookie') == 'rmp_session=abc'):
                    self.send_response(204)
                    self.send_header('X-RMP-Subject', 'c' * 64)
                    self.send_header('X-RMP-Member-Name', quote('陆永骅'))
                else:
                    self.send_response(401)
                self.end_headers()
            def log_message(self, *args):
                pass
        auth_srv = ThreadingHTTPServer(('127.0.0.1', 0), AuthStub)
        self.addCleanup(auth_srv.server_close)
        self.addCleanup(auth_srv.shutdown)
        threading.Thread(target=auth_srv.serve_forever, daemon=True).start()
        fake_handler = SimpleNamespace(
            server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
            client_address=('127.0.0.1', 12345),
            headers={'Cookie': 'rmp_session=abc', 'Host': 'other.example'},
        )
        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '0',
                                     'PAPER_MEMBER_AUTH_PORT': str(auth_srv.server_port),
                                     'PAPER_PUBLIC_ORIGIN': 'https://platform.example:8443'}):
            subj, member_name = member_for(fake_handler)
        self.assertEqual((subj, member_name), ('c' * 64, '陆永骅'))

        # Production origin or auth port disables PAPER_LOCAL_DEMO=1 fallback!
        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '1', 'PAPER_PUBLIC_ORIGIN': 'https://rmp.wuwangwo.top'}):
            self.assertEqual(member_for(SimpleNamespace(
                server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                client_address=('127.0.0.1', 12345),
                headers={},
            )), ('', ''))

        self.request('neuro_speech')
        handler = SimpleNamespace(server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                                  client_address=('127.0.0.1', 12345), headers=headers,
                                  json=lambda record, status=200, extra=None: (status, record),
                                  body=lambda: {**claim, 'active': True, 'paper_id': self.ident, 'note': '值得看看'})
        self.assertEqual(self.routes.handle(handler, 'POST', '/api/community/star', '')[0], 200)
        self.assertFalse(self.routes.store.snapshot(claim['subject'])['papers'][self.ident]['starred'])
        actual = self.routes.store.snapshot('local:developer')['papers'][self.ident]
        self.assertTrue(actual['starred'])
        self.assertEqual(actual['recommender'], '本地开发成员')

    def test_private_tags_and_snapshot_headers_isolated_between_feishu_members(self):
        self.request('psych')
        user_a, user_b = 'a' * 64, 'b' * 64

        class TwoUserAuth(BaseHTTPRequestHandler):
            def do_GET(self):
                cookie = self.headers.get('Cookie', '')
                if 'sid=userA' in cookie:
                    self.send_response(204)
                    self.send_header('X-RMP-Subject', user_a)
                    self.send_header('X-RMP-Member-Name', quote('陆永骅'))
                elif 'sid=userB' in cookie:
                    self.send_response(204)
                    self.send_header('X-RMP-Subject', user_b)
                    self.send_header('X-RMP-Member-Name', quote('屠宇航'))
                else:
                    self.send_response(401)
                self.end_headers()
            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(('127.0.0.1', 0), TwoUserAuth)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def call(cookie, method='GET', path='/api/community', body=None):
            captured = {}
            h = SimpleNamespace(
                server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                client_address=('127.0.0.1', 12345),
                headers={'Cookie': cookie} if cookie else {},
                body=lambda: body,
                json=lambda record, status=200, extra=None: captured.update(status=status, data=record, extra=extra or {}),
            )
            self.routes.handle(h, method, path, '')
            return captured

        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '0', 'PAPER_MEMBER_AUTH_PORT': str(srv.server_port)}):
            call('sid=userA', 'POST', '/api/community/tags', {'paper_id': self.ident, 'tags': ['陆哥私签']})
            call('sid=userB', 'POST', '/api/community/tags', {'paper_id': self.ident, 'tags': ['屠哥私签']})
            snap_a = call('sid=userA')
            snap_b = call('sid=userB')
            snap_anon = call('')

        self.assertEqual(snap_a['status'], 200)
        self.assertEqual(snap_a['data']['member']['name'], '陆永骅')
        self.assertEqual(snap_a['data']['member']['key'], user_a[:12])
        self.assertEqual(snap_b['data']['member']['key'], user_b[:12])
        self.assertNotEqual(snap_a['data']['member']['key'], snap_b['data']['member']['key'])
        self.assertEqual(snap_a['data']['papers'][self.ident]['tags'], ['陆哥私签'])
        self.assertEqual(snap_b['data']['papers'][self.ident]['tags'], ['屠哥私签'])
        self.assertEqual(snap_anon['data']['papers'][self.ident]['tags'], [])
        self.assertEqual(snap_a['extra'].get('Cache-Control'), 'private, no-store')
        self.assertEqual(snap_a['extra'].get('Vary'), 'Cookie')
