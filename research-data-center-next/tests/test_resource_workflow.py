import copy
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import sys
import unittest
from unittest.mock import patch

import resource_workflow as flow
from server import create_server


class WorkflowFixture:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'asset'
        self.source.mkdir()
        (self.source / 'README.md').write_text('A public example dataset. Version v1.', encoding='utf-8')
        self.cfg = dict(schema='sounex.card-workflow.v1', enabled=True,
            state_dir=str(self.root / 'state'), data_root=str(self.root / 'data'),
            targets=[dict(card_id='demo', root=str(self.source), files=['README.md'])],
            provider=dict(mode='api', model='test-model', api_base='http://127.0.0.1:1', timeout_seconds=2),
            max_jobs=5, max_attempts=3)
        self.payload = dict(items=[dict(id='demo', title='示例数据集', kind='dataset', summary='原介绍',
                                        card=dict(metadata={'description':'原正文'}))])
        self.addCleanup(patch.stopall)
        patch('resource_library.load_library', side_effect=lambda *a: copy.deepcopy(self.payload)).start()
        patch('server.load_library', side_effect=lambda *a: copy.deepcopy(self.payload)).start()
        self.calls = 0

    def generate(self, cfg, evidence):
        self.calls += 1
        return dict(card_id=evidence['card_id'], fields={'description':dict(value='用于示例的公开数据集。', source_ids=['file-1'])})

    def run_worker(self):
        return flow.run(self.cfg, self.generate)

    def job(self, identity=None):
        return flow.detail(self.cfg, identity or flow.listing(self.cfg)['items'][0]['id'])

    def approve(self, job=None):
        job = job or self.job()
        return flow.decide(self.cfg, job['id'], 'publish', '测试审核人（合成数据）', '', job['bundle']['candidate_sha256'])


class WorkflowTests(WorkflowFixture, unittest.TestCase):
    def test_pending_is_private_and_publication_preserves_model_origin(self):
        self.assertEqual(self.run_worker()['pending'], 1)
        self.assertEqual(flow.library(self.cfg)[1]['items'][0]['card']['metadata']['description'], '原正文')
        self.approve()
        item = flow.library(self.cfg)[1]['items'][0]
        self.assertEqual(item['card']['metadata']['description'], '用于示例的公开数据集。')
        source = item['card']['content_sources']['description']
        self.assertEqual(source['origin'], 'llm')
        self.assertEqual(source['verification'], 'confirmed')
        self.assertNotIn('evidence', item['card']['publication'])
        self.assertEqual((self.source / 'README.md').read_text(), 'A public example dataset. Version v1.')

    def test_no_regeneration_after_publish_or_timestamp_changes(self):
        self.run_worker(); self.approve()
        self.assertEqual(self.run_worker()['unchanged'], 1)
        self.assertEqual(self.calls, 1)

    def test_source_reverted_to_old_bytes_is_a_new_review(self):
        original = (self.source / 'README.md').read_text()
        self.run_worker(); self.approve()
        (self.source / 'README.md').write_text('A changed source')
        self.run_worker(); self.approve()
        (self.source / 'README.md').write_text(original)
        self.assertEqual(self.run_worker()['pending'], 1)
        self.assertEqual(self.calls, 3)

    def test_rejection_requires_note_and_waits_for_changed_source(self):
        self.run_worker(); job = self.job()
        with self.assertRaises(ValueError):
            flow.decide(self.cfg, job['id'], 'reject', 'Reviewer', '', job['bundle']['candidate_sha256'])
        flow.decide(self.cfg, job['id'], 'reject', 'Reviewer', '请补上使用方法', job['bundle']['candidate_sha256'])
        with self.assertRaises(ValueError): flow.retry(self.cfg, job['id'])
        self.run_worker(); self.assertEqual(self.calls, 1)
        (self.source / 'README.md').write_text('Updated public README.')
        self.run_worker(); self.assertEqual(self.calls, 2)
        self.assertEqual(self.job(job['id'])['status'], 'rejected')

    def test_changed_source_blocks_review_and_new_draft_does_not_replace_published(self):
        self.run_worker(); self.approve()
        (self.source / 'README.md').write_text('New release v2.')
        self.run_worker(); job = self.job()
        item = flow.library(self.cfg)[1]['items'][0]
        self.assertEqual(item['card']['metadata']['description'], '用于示例的公开数据集。')
        self.assertTrue(item['card']['publication']['update_pending'])
        (self.source / 'README.md').write_text('New release v3.')
        with self.assertRaisesRegex(ValueError, '本次未发布'): self.approve(job)
        self.assertEqual(self.job(job['id'])['status'], 'conflict')

    def test_concurrent_editorial_change_is_not_silently_overwritten(self):
        self.run_worker(); job = self.job()
        self.payload['items'][0]['summary'] = '维护者刚修改'
        with self.assertRaises(ValueError): self.approve(job)
        flow.retry(self.cfg, job['id']); self.run_worker(); self.approve()

    def test_approval_on_different_cards_and_duplicate_clicks(self):
        self.payload['items'].append(dict(id='other', title='另一个资源', kind='model', summary='模型', card=dict(metadata={})))
        self.cfg['targets'].append(dict(card_id='other', root=str(self.source), files=['README.md']))
        self.run_worker()
        jobs = [self.job(v['id']) for v in flow.listing(self.cfg)['items']]
        self.approve(jobs[0]); self.approve(jobs[1])
        self.assertTrue(self.approve(jobs[1])['already_done'])
        self.assertEqual(sum(v['action']=='published' for v in self.job(jobs[1]['id'])['events']), 1)

    def test_failures_are_bounded_and_do_not_leak_provider_details(self):
        def broken(*_): raise RuntimeError('SECRET TOKEN')
        for _ in range(5): flow.run(self.cfg, broken)
        job = self.job()
        self.assertEqual(job['attempts'], 3)
        self.assertEqual(job['status'], 'failed')
        self.assertNotIn('SECRET', json.dumps(job))
        self.assertFalse((self.root / 'data').exists())

    def test_invalid_model_claim_and_disabled_worker(self):
        def invented(cfg, evidence):
            return dict(card_id='demo', fields={'license':dict(value='MIT', source_ids=['file-1'])})
        self.assertEqual(flow.run(self.cfg, invented)['failed'], 1)
        self.cfg['enabled'] = False
        with patch('resource_workflow.collect', side_effect=AssertionError):
            self.assertEqual(self.run_worker()['status'], 'disabled')

    def test_missing_file_hidden_card_and_symlink_never_published(self):
        self.run_worker(); job = self.job()
        (self.source / 'README.md').unlink()
        (self.source / 'README.md').symlink_to('/etc/hosts')
        with self.assertRaises(ValueError): self.approve(job)
        self.assertEqual(self.run_worker()['failed'], 1)
        self.assertTrue(flow.listing(self.cfg)['observations'][0]['error'])
        self.payload['items'] = []
        self.assertEqual(flow.library(self.cfg)[1]['items'], [])

    def test_tampered_candidate_and_digest_rejected(self):
        self.run_worker(); job = self.job()
        with self.assertRaises(ValueError): flow.decide(self.cfg, job['id'], 'publish', 'Reviewer', '', 'bad')
        with flow.database(self.cfg) as con, con:
            bundle = job['bundle']; bundle['candidate']['cards']['demo']['summary'] = 'injected'
            con.execute('UPDATE jobs SET bundle=? WHERE id=?', (json.dumps(bundle), job['id']))
        with self.assertRaises(ValueError): self.approve(job)

    def test_command_adapter_and_api_adapter_use_bounded_json(self):
        adapter = self.root / 'adapter.py'
        adapter.write_text("import json,sys\nm=json.load(open(sys.argv[1]));e=json.loads(m[1]['content'])\nassert 'existing' not in e\njson.dump({'card_id':e['card_id'],'fields':{'description':{'value':'只根据指定文件生成','source_ids':['file-1']}}},open(sys.argv[2],'w'))\n")
        self.cfg['provider'] = dict(mode='command', model='test-adapter', timeout_seconds=3,
            command=[sys.executable, str(adapter), '{prompt_file}', '{result_file}'])
        self.assertEqual(flow.run(self.cfg)['pending'], 1)
        self.assertFalse(list(Path(self.cfg['state_dir']).glob('agent-*')))

        captured = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                captured.append(data)
                proposal = {'card_id':'demo','fields':{'description':{'value':'API 草稿','source_ids':['file-1']}}}
                body = json.dumps({'choices':[{'message':{'content':json.dumps(proposal)}}]}).encode()
                self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
        provider = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        self.addCleanup(provider.server_close); self.addCleanup(provider.shutdown)
        self.cfg['provider'] = dict(mode='api', model='test-api', api_base=f'http://127.0.0.1:{provider.server_port}', timeout_seconds=3)
        self.assertEqual(flow.run(self.cfg)['pending'], 1)
        submitted = json.loads(captured[0]['messages'][1]['content'])
        self.assertNotIn('existing', submitted)
        self.assertEqual(submitted['sources'][0]['text'], (self.source / 'README.md').read_text())

    def test_command_timeout_leaves_a_failed_retryable_job(self):
        self.cfg['provider'] = dict(mode='command', model='test-adapter', timeout_seconds=1,
            command=[sys.executable, '-c', 'import time; time.sleep(30)'])
        self.assertEqual(flow.run(self.cfg)['failed'], 1)
        self.assertEqual(self.job()['status'], 'failed')
        self.assertFalse(list(Path(self.cfg['state_dir']).glob('agent-*')))


class HttpReviewTests(WorkflowFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.token = 'independent-high-entropy-test-token-' + 'x' * 32
        self.cfg['reviewers'] = [dict(name='管理员甲（测试）', token_sha256=hashlib.sha256(self.token.encode()).hexdigest())]
        path = self.root / 'workflow.json'; path.write_text(json.dumps(self.cfg))
        self.server = create_server(self.root / 'empty.sqlite', port=0, root=self.root, token='catalog-only', card_workflow_config=path)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True); thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.cookie = ''; self.csrf = ''

    def request(self, path='', body=None, *, csrf=True, extra=None):
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        headers = {'Authorization':'Bearer catalog-only', 'Cookie':self.cookie, 'Content-Type':'application/json'}
        if csrf: headers['X-Review-CSRF'] = self.csrf
        headers.update(extra or {})
        con.request('POST' if body is not None else 'GET', '/api/admin/resource-cards' + path,
                    json.dumps(body) if body is not None else None, headers)
        response = con.getresponse(); data = json.loads(response.read())
        result = response.status, data, response.getheader('Set-Cookie'); con.close(); return result

    def login(self):
        status, data, cookie = self.request('/session', {'token':self.token})
        self.assertEqual(status, 200); self.cookie = cookie.split(';')[0]; self.csrf = data['csrf']

    def test_catalog_token_cannot_read_drafts_or_publish(self):
        self.run_worker()
        self.assertEqual(self.request()[0], 403)
        self.assertEqual(self.request('/session', {'token':'catalog-only'})[0], 409)
        job = self.job()
        self.assertEqual(self.request('/' + job['id'] + '/decision', {'decision':'publish'})[0], 403)

    def test_admin_diff_csrf_identity_publish_and_logout(self):
        self.run_worker(); self.login(); job = self.job()
        self.assertEqual(self.request('/' + job['id'])[0], 200)
        body = dict(decision='publish', note='已核对示例', candidate_sha256=job['bundle']['candidate_sha256'])
        endpoint = '/' + job['id'] + '/decision'
        self.assertEqual(self.request(endpoint, body, csrf=False)[0], 403)
        self.assertEqual(self.request(endpoint, body, extra={'X-Review-CSRF':'\u00e9'})[0], 403)
        self.assertEqual(self.request(endpoint, body, extra={'Origin':'https://evil.example'})[0], 403)
        self.assertEqual(self.request(endpoint, dict(body, reviewer='impersonation'))[0], 409)
        self.assertEqual(self.request(endpoint, body)[0], 200)
        self.assertEqual(self.job()['reviewer'], '管理员甲（测试）')
        self.assertEqual(self.request('/logout', {})[0], 200)
        self.assertEqual(self.request()[0], 403)


if __name__ == '__main__': unittest.main()
