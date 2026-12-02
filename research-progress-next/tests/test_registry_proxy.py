import io
import importlib.util
from email.message import Message
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('progress_proxy',Path(__file__).parents[1]/'deploy/registry/progress_proxy.py')
proxy=importlib.util.module_from_spec(spec);spec.loader.exec_module(proxy)

class Handler:
    command='GET';path='/progress/api/public';valid=True;origin=True;authenticated=True
    def __init__(self):self.headers=Message();self.rfile=io.BytesIO(b'{}');self.connection=self;self.result=None
    def _valid_host(self):return self.valid
    def _same_origin(self):return self.origin
    def _authenticated(self):return self.authenticated
    def _json(self,data,status):self.result=(status,data)
    def _send(self,status,data,content_type,**kwargs):self.result=(status,data)
    def settimeout(self,value):pass

@pytest.mark.parametrize('field,status',[('valid',403),('origin',403),('authenticated',401)])
def test_proxy_respects_registry_boundary(field,status,monkeypatch):
    def forbidden(*a,**kw):raise AssertionError('must not reach backend')
    monkeypatch.setattr(proxy,'HTTPConnection',forbidden)
    h=Handler();setattr(h,field,False);proxy.proxy_progress(h);assert h.result[0]==status

@pytest.mark.parametrize('endpoint,length',[('/api/uploads',2),('/api/daily/uploads',2),('/api/members',2),
                                            ('/api/daily/uploads',125_000),
                                            ('/api/notebooks/H-001/alice/entries',2)])
def test_proxy_routes_upload_without_forwarding_credentials(monkeypatch,endpoint,length):
    seen={}
    class Conn:
        def __init__(self,host,port,timeout):assert (host,port)==('127.0.0.1',8766)
        def request(self,method,path,body,headers):seen.update(method=method,path=path,body=body,headers=headers)
        def getresponse(self):return self
        status=201
        def read(self,n):return b'{"ok":true}'
        def getheader(self,*args):return 'application/json'
        def close(self):pass
    monkeypatch.setattr(proxy,'HTTPConnection',Conn)
    h=Handler();h.command='POST';h.path='/progress'+endpoint
    body = b'{}' if length == 2 else b'a' * length
    h.rfile=io.BytesIO(body)
    for key,value in {'Content-Length':str(length),'Content-Type':'application/json','X-Requested-With':'ResearchWeekly','Authorization':'Bearer TEST_ONLY','Cookie':'test=private'}.items():h.headers[key]=value
    proxy.proxy_progress(h)
    assert h.result[0]==201 and seen['path']==endpoint and seen['body']==body
    assert 'Authorization' not in seen['headers'] and 'Cookie' not in seen['headers']
    assert seen['headers']['X-Requested-With']=='ResearchWeekly'
    assert seen['headers']['Origin']=='http://127.0.0.1:8766'

@pytest.mark.parametrize('endpoint',[
    '/api/notebooks/H-001/alice', '/api/notebooks/H-001/alice/entries/',
    '/api/notebooks//alice/entries', '/api/notebooks/H-001//entries',
    '/api/notebooks/-H-001/alice/entries', '/api/notebooks/H-001/Alice/entries',
    '/api/notebooks/H-001/a/entries', '/api/notebooks/H-001%2Fother/alice/entries',
    '/api/notebooks/'+'a'*97+'/alice/entries', '/api/notebooks/H-001/'+'a'*33+'/entries'])
def test_proxy_rejects_invalid_notebook_entry_paths(monkeypatch,endpoint):
    def forbidden(*a,**kw):raise AssertionError('must not reach backend')
    monkeypatch.setattr(proxy,'HTTPConnection',forbidden)
    h=Handler();h.command='POST';h.path='/progress'+endpoint
    proxy.proxy_progress(h);assert h.result[0]==405

@pytest.mark.parametrize('method',['PUT','PATCH','DELETE'])
def test_proxy_rejects_other_notebook_entry_methods(monkeypatch,method):
    def forbidden(*a,**kw):raise AssertionError('must not reach backend')
    monkeypatch.setattr(proxy,'HTTPConnection',forbidden)
    h=Handler();h.command=method;h.path='/progress/api/notebooks/H-001/alice/entries'
    proxy.proxy_progress(h);assert h.result[0]==405

def test_proxy_rejects_unknown_write_and_large_payload():
    h=Handler();h.command='POST';h.path='/progress/api/team';proxy.proxy_progress(h);assert h.result[0]==405
    h.path='/progress/api/uploads';h.headers['Content-Length']='100001';proxy.proxy_progress(h);assert h.result[0]==413
    h.path='/progress/api/daily/uploads';h.headers.replace_header('Content-Length',str(proxy.DAILY_UPLOAD_MAX_BODY+1));proxy.proxy_progress(h);assert h.result[0]==413
    h=Handler();h.command='POST';h.path='/progress/api/notebooks/H-001/alice/entries';h.headers['Content-Length']='100001';proxy.proxy_progress(h);assert h.result[0]==413


@pytest.mark.parametrize('path,limit', [
    ('/api/team/project-cards', 8_000_000), ('/api/team-inventory/workbook', 32 * 1024 * 1024),
    ('/api/team/project-cards/images/' + 'a' * 64 + '/' + 'b' * 64, 16 * 1024 * 1024),
    ('/api/team/project-cards/images/custom/path', 2_000_000),
])
def test_card_reads_have_exact_route_budgets(monkeypatch, path, limit):
    from unittest.mock import Mock
    conn = Mock()
    reply = conn.getresponse.return_value
    reply.status = 200
    reply.read.return_value = b'x'
    reply.getheader.return_value = 'application/octet-stream'
    monkeypatch.setattr(proxy, 'HTTPConnection', lambda *a, **kw: conn)
    handler = Handler()
    handler.path = '/progress' + path
    proxy.proxy_progress(handler)
    assert handler.result == (200, b'x')
    reply.read.assert_called_once_with(limit + 1)
    conn.request.assert_called_once_with('GET', path, body=None, headers={})


@pytest.mark.parametrize('method',['GET','POST'])
def test_management_forwards_cookie_for_gateway_validation(monkeypatch,method):
    from unittest.mock import Mock
    conn=Mock();reply=conn.getresponse.return_value
    reply.status=200;reply.read.return_value=b'{}';reply.getheader.return_value='application/json'
    monkeypatch.setattr(proxy,'HTTPConnection',lambda *a,**kw:conn)
    handler=Handler();handler.command=method;handler.path='/progress/api/research-results/management'
    for key,value in {'Cookie':'session=opaque','Content-Length':'2','X-Requested-With':'ResearchWeekly','X-RMP-Subject':'forged'}.items():handler.headers[key]=value
    proxy.proxy_progress(handler)
    assert handler.result[0]==200
    assert conn.request.call_args.kwargs['headers']['Cookie']=='session=opaque'
    assert 'X-RMP-Subject' not in conn.request.call_args.kwargs['headers']
