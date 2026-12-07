"""Daily/weekly/name intake forwarding keeps the existing portal boundary."""
from email.message import Message
import io
import unittest
from unittest import mock
import progress_proxy


class Handler:
    command='POST'
    valid=True
    origin=True
    authenticated=True

    def __init__(self, path):
        self.path='/progress'+path
        self.headers=Message()
        for key,value in {'Content-Length':'2','Content-Type':'application/json',
                          'X-Requested-With':'ResearchWeekly','Authorization':'Bearer fixture',
                          'Cookie':'fixture=private'}.items():
            self.headers[key]=value
        self.rfile=io.BytesIO(b'{}');self.connection=self;self.result=None
    def _valid_host(self):return self.valid
    def _same_origin(self):return self.origin
    def _authenticated(self):return self.authenticated
    def _json(self,data,status):self.result=(status,data)
    def _send(self,status,data,content_type,**kwargs):self.result=(status,data)
    def settimeout(self,value):pass


class ProgressProxyTests(unittest.TestCase):
    def test_only_explicit_intake_endpoints_forward(self):
        endpoints = {'/api/uploads': b'{}', '/api/daily/uploads': b'a' * 125_000, '/api/members': b'{}',
                     '/api/notebooks/H-001/alice/entries': b'{}'}
        for endpoint, body in endpoints.items():
            with self.subTest(endpoint=endpoint):
                conn=mock.Mock();response=conn.getresponse.return_value
                response.status=201;response.read.return_value=b'{"ok":true}'
                response.getheader.return_value='application/json'
                handler=Handler(endpoint)
                handler.headers.replace_header('Content-Length', str(len(body)))
                handler.rfile = io.BytesIO(body)
                with mock.patch.object(progress_proxy,'HTTPConnection',return_value=conn):
                    progress_proxy.proxy_progress(handler)
                self.assertEqual(handler.result[0],201)
                args,kwargs=conn.request.call_args
                self.assertEqual(args,('POST',endpoint))
                self.assertEqual(kwargs['body'], body)
                self.assertNotIn('Authorization',kwargs['headers'])
                self.assertNotIn('Cookie',kwargs['headers'])
                self.assertEqual(kwargs['headers']['X-Requested-With'],'ResearchWeekly')
                self.assertEqual(kwargs['headers']['Origin'],'http://127.0.0.1:8766')
                conn.close.assert_called_once()

    def test_denied_origins_auth_and_extra_writes_never_connect(self):
        with mock.patch.object(progress_proxy,'HTTPConnection') as conn:
            for field in ['valid','origin','authenticated']:
                handler=Handler('/api/members');setattr(handler,field,False)
                progress_proxy.proxy_progress(handler)
                self.assertIn(handler.result[0],(401,403))
            for endpoint in ['/api/daily','/api/members/alice','/api/daily/uploads/','/api/summarize',
                             '/api/notebooks/H-001/alice', '/api/notebooks/H-001/alice/entries/',
                             '/api/notebooks//alice/entries', '/api/notebooks/H-001//entries',
                             '/api/notebooks/-H-001/alice/entries', '/api/notebooks/H-001/Alice/entries',
                             '/api/notebooks/H-001/a/entries', '/api/notebooks/H-001%2Fother/alice/entries',
                             '/api/notebooks/' + 'a' * 97 + '/alice/entries',
                             '/api/notebooks/H-001/' + 'a' * 33 + '/entries']:
                handler=Handler(endpoint);progress_proxy.proxy_progress(handler)
                self.assertEqual(handler.result[0],405)
            limits = {'/api/uploads': 100_000, '/api/members': 100_000,
                      '/api/notebooks/H-001/alice/entries': 100_000,
                      '/api/daily/uploads': progress_proxy.DAILY_UPLOAD_MAX_BODY}
            for endpoint, limit in limits.items():
                with self.subTest(endpoint=endpoint):
                    handler = Handler(endpoint)
                    handler.headers.replace_header('Content-Length', str(limit + 1))
                    progress_proxy.proxy_progress(handler)
                    self.assertEqual(handler.result[0], 413)
            conn.assert_not_called()

    def test_only_listed_full_reads_accept_larger_responses(self):
        document = b'x' * 2_000_001
        cases = [
            ('/api/eln', 200), ('/api/eln/overview?project=S20', 200), ('/api/eln/export.json', 200),
            ('/api/eln/overview/', 502), ('/api/eln/export.csv', 502), ('/api/other', 502),
            ('/api/team/project-cards', 200), ('/api/team/project-cards/', 502),
            ('/api/team-inventory/workbook', 200),
            ('/api/team/project-cards/images/' + 'a' * 64 + '/' + 'b' * 64, 200),
            ('/api/team/project-cards/images/arbitrary/filename', 502),
        ]
        with mock.patch.object(progress_proxy, 'HTTPConnection') as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = 'application/json'
            for path, expected in cases:
                with self.subTest(path=path):
                    response.read.side_effect = io.BytesIO(document).read
                    handler = Handler(path)
                    handler.command = 'GET'
                    progress_proxy.proxy_progress(handler)
                    self.assertEqual(handler.result[0], expected)
            response.read.side_effect = io.BytesIO(b'x' * 8_000_001).read
            handler = Handler('/api/eln/export.json')
            handler.command = 'GET'
            progress_proxy.proxy_progress(handler)
            self.assertEqual(handler.result[0], 502)

    def test_notebook_entries_reject_other_write_methods(self):
        with mock.patch.object(progress_proxy,'HTTPConnection') as conn:
            for method in ['PUT','PATCH','DELETE']:
                handler=Handler('/api/notebooks/H-001/alice/entries');handler.command=method
                progress_proxy.proxy_progress(handler)
                self.assertEqual(handler.result[0],405)
            conn.assert_not_called()


if __name__=='__main__':
    unittest.main()


class ResultManagementProxyTests(unittest.TestCase):
    def test_cookie_is_forwarded_for_verified_member_operations(self):
        for method, path in [('GET','/api/research-results/management'), ('POST','/api/research-results/management'), ('POST','/api/report-draft')]:
            handler=Handler(path);handler.command=method
            handler.headers['X-RMP-Subject']='forged'
            conn=mock.Mock();response=conn.getresponse.return_value
            response.status=200;response.read.return_value=b'{}';response.getheader.return_value='application/json'
            with mock.patch.object(progress_proxy,'HTTPConnection',return_value=conn):
                progress_proxy.proxy_progress(handler)
            self.assertEqual(handler.result[0],200)
            forwarded=conn.request.call_args.kwargs['headers']
            self.assertEqual(forwarded['Cookie'],'fixture=private')
            self.assertNotIn('X-RMP-Subject',forwarded)
            self.assertNotIn('Authorization',forwarded)
