import json
import importlib.util
import os
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from paperlib.lens_reader import LensReader, LocalModel, _checked_answers, _checked_facts, _loopback_url, _pdf_text
from paperlib.library import Library, digest
from test_library import pdf_bytes


class LensReaderTests(unittest.TestCase):
    questions = ['研究比较了什么？', '如何评估结果？', '是否外部验证？']
    text = 'Study volunteers provided short recordings. The recordings used a standard recording protocol.'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.lib = Library(Path(self.temp.name) / 'lib')
        self.path = self.lib.root / 'inbox' / 'protocol.pdf'
        self.path.write_bytes(pdf_bytes(self.text))
        self.ident = digest(self.path)
        self.lib.scan(settle_seconds=0)
        with self.lib.db() as db:
            db.execute("UPDATE papers SET status='bibliography' WHERE id=?", (self.ident,))
            db.execute("INSERT INTO bibliographic_imports VALUES(?,?,?,?,?)",
                       (self.ident, 'demo', json.dumps({'title': 'Protocol'}), '0'*64, '2026-01-01'))
        # Poppler isn't required for this fixture. Use the verified PDF's reading-order text.
        cache = self.lib.safe('.paperlib/insights/source')
        cache.mkdir(parents=True)
        (cache / (self.ident + '.txt')).write_text(self.text, encoding='utf-8')
        self.folder = dict(id='model', name='模型', lens_type='model', reading_questions=self.questions)
        self.requests = []
        owner = self

        class ModelEndpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append(payload)
                data = json.loads(payload['messages'][1]['content'])
                if 'source' in data:
                    if 'questions' in data:
                        result = {'answers': [
                            {'source_id': 'p1-b1', 'quote': 'volunteers provided short recordings',
                             'answer': '研究记录了志愿者的发声样本。'},
                            {'source_id': '', 'quote': '', 'answer': ''},
                            {'source_id': '', 'quote': '', 'answer': ''},
                        ][:len(data['questions'])]}
                    else:
                        result = {'answers': [
                            {'question': '该研究如何标准化采集协议并减少设备偏差？',
                             'source_id': 'p1-b1', 'quote': 'The recordings used a standard recording protocol.',
                             'answer': '采用了统一的标准录音协议以保障可比性。'},
                        ]}
                    if 'base_questions' in data:
                        result['base_answers'] = [
                            {'source_id': 'p1-b1', 'quote': 'volunteers provided short recordings',
                             'answer': '规范志愿者短时录音采集流程。'},
                            {'source_id': 'p1-b1', 'quote': 'standard recording protocol',
                             'answer': '采用统一标准协议采集样本。'},
                            {'source_id': '', 'quote': '', 'answer': ''},
                        ]
                    if 'facts' in data:
                        result['facts'] = {'population': {'source_id': 'p1-b1', 'quote': 'volunteers provided short recordings',
                                                         'answer': '参加录音的志愿者。'}}
                else:
                    result = {'questions': owner.questions}
                content = '<think>internal text</think>' + json.dumps(result)
                response = json.dumps({'choices': [{'finish_reason': 'stop',
                                       'message': {'reasoning_content': 'private', 'content': content}}]}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(('127.0.0.1', 0), ModelEndpoint)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.env = patch.dict(os.environ, {'PAPER_LENS_BASE_URL': f'http://127.0.0.1:{self.http.server_port}/v1',
                                           'PAPER_LENS_MODEL': 'fixture'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.reader = LensReader(self.lib)

    def finish(self):
        worker = self.reader._worker
        if worker:
            worker.join(timeout=4)
            self.assertFalse(worker.is_alive())

    def test_shared_queue_and_versioned_cache(self):
        g = lambda _: self.reader.read(self.ident, self.folder, generate=True)
        self.assertEqual(self.reader.read(self.ident, self.folder)['status'], 'available')
        with ThreadPoolExecutor(max_workers=4) as clients:
            list(clients.map(g, range(6)))
        self.finish()
        result = self.reader.read(self.ident, self.folder)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['answers'][0]['page'], 1)
        self.assertEqual(result['answers'][0]['quote'], 'volunteers provided short recordings')
        self.assertIsNone(result['answers'][1]['page'])
        self.assertEqual(result['facts']['population']['page'], 1)
        self.assertEqual(len(result['base_answers']), 3)
        self.assertEqual(result['base_answers'][0]['page'], 1)
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('internal text', str(result))
        later = LensReader(self.lib)
        self.assertEqual(later.read(self.ident, self.folder, True), result)
        # force=True bypasses the ready cache and re-runs analysis cleanly.
        forced = later.read(self.ident, self.folder, generate=True, force=True)
        self.assertEqual(forced['status'], 'queued')
        self.reader = later
        self.finish()
        self.assertEqual(later.read(self.ident, self.folder)['status'], 'ready')
        edited = {**self.folder, 'reading_questions': ['使用什么模型？', *self.questions[1:]]}
        self.assertEqual(later.read(self.ident, edited)['status'], 'available')
        next_view = later.read(self.ident, {**self.folder, 'id': 'neuro_speech'})
        self.assertEqual(next_view['status'], 'available')
        self.assertEqual(next_view['facts'], result['facts'])
        self.assertEqual(next_view['base_answers'], result['base_answers'])
        # Custom topic without preset questions uses AI-derived focus questions & cached base layer!
        auto_topic = {'id': 'topic-auto', 'name': '标准录音专题', 'lens_type': 'auto',
                      'scope_rule': '关注录音协议标准化', 'reading_questions': []}
        self.assertEqual(later.read(self.ident, auto_topic, True)['status'], 'queued')
        self.reader = later
        self.finish()
        auto_res = later.read(self.ident, auto_topic)
        self.assertEqual(auto_res['status'], 'ready')
        self.assertEqual(auto_res['answers'][0]['question'], '该研究如何标准化采集协议并减少设备偏差？')
        self.assertEqual(auto_res['base_answers'], result['base_answers'])
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': ''}):
            self.assertEqual(LensReader(self.lib).read(self.ident, self.folder)['status'], 'ready')

    def test_restriction_never_reuses_unrestricted_quotes(self):
        self.reader.read(self.ident, self.folder, generate=True)
        self.finish()
        with self.lib.db() as db:
            db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?',
                       (json.dumps({'title': 'Protocol', 'fulltext_policy': 'restricted'}), self.ident))
        self.assertEqual(self.reader.read(self.ident, self.folder)['status'], 'available')
        self.reader.read(self.ident, self.folder, generate=True)
        self.finish()
        new = self.reader.read(self.ident, self.folder)
        self.assertEqual(new['status'], 'ready')
        self.assertTrue(new['restricted'])
        self.assertEqual(new['answers'][0]['quote'], '')
        self.assertEqual(new['facts']['population']['quote'], '')
        self.assertEqual(new['answers'][0]['page'], 1)
        self.path.unlink()
        self.assertEqual(self.reader.read(self.ident, self.folder)['status'], 'unavailable')

    def test_questions_and_unconfigured_behavior(self):
        self.assertEqual(self.reader.draft_questions('临床验证', '用于选择队列研究'), self.questions)
        with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': 'https://remote.example/v1'}):
            other = LensReader(self.lib)
            self.assertFalse(other.model.configured)
            self.assertEqual(other.read(self.ident, self.folder, True)['status'], 'unconfigured')
        for url in ('http://user:pw@127.0.0.1/v1', 'http://127.0.0.1.example/v1', 'http://[2001:db8::1]/v1',
                    'http://127.0.0.1/v1?q=1'):
            with self.assertRaises(ValueError):
                _loopback_url(url)
        self.assertEqual(_loopback_url('http://localhost:8000/v1'), 'http://127.0.0.1:8000/v1')
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': ''}):
            with self.assertRaises(ValueError):
                LocalModel().ask('test', {})

    def test_hosted_provider_requires_explicit_mode_official_origin_and_private_key(self):
        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER':'deepseek-hosted','PAPER_LENS_API_KEY':'fixture-key'}):
            for url in ('http://api.deepseek.com', 'https://api.deepseek.com.example/v1',
                        'https://api.deepseek.com:8000/v1','https://example.com@api.deepseek.com/v1',
                        'https://api.deepseek.com/v1?tracking=yes','https://api.deepseek.com/other'):
                with patch.dict(os.environ, {'PAPER_LENS_BASE_URL':url}):
                    self.assertFalse(LocalModel(allow_hosted=True).configured)
            with patch.dict(os.environ, {'PAPER_LENS_BASE_URL':''}):
                self.assertFalse(LocalModel().configured)  # Existing batch ranking only uses loopback.
                model = LocalModel(allow_hosted=True)
                self.assertTrue(model.configured)
                self.assertEqual(model.url, 'https://api.deepseek.com/v1')
                with self.assertRaises(ValueError):
                    model.ask('create a topic', {'scope':'internal'})
                with patch.dict(os.environ, {'PAPER_LENS_API_KEY':''}):
                    self.assertFalse(LocalModel(allow_hosted=True).configured)

    def test_hosted_uses_only_independent_public_abstract_without_pdf_or_team_fields(self):
        source = 'In the published abstract, an open recording task is presented for use in a speech benchmark.'
        url = 'https://example.org/published/paper'
        manifest = Path(self.temp.name) / 'public-abstracts.json'
        with self.lib.db() as db:
            db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?',
                       (json.dumps({'title':'internal draft', 'fulltext_policy':'restricted'}), self.ident))
        self.path.unlink()
        env = {'PAPER_LENS_PROVIDER':'deepseek-hosted','PAPER_LENS_BASE_URL':'https://api.deepseek.com',
               'PAPER_LENS_API_KEY':'fixture-key','PAPER_LENS_PUBLIC_ABSTRACTS':str(manifest)}
        with patch.dict(os.environ, env), patch('paperlib.lens_reader.build_opener') as transport, \
                patch.object(self.lib, 'record_pdf_path', side_effect=AssertionError('private PDF access')), \
                patch('paperlib.lens_reader._pdf_text', side_effect=AssertionError('private cache access')):
            manifest.write_text('{}', encoding='utf-8')
            blocked = LensReader(self.lib)
            self.assertEqual(blocked.read(self.ident,self.folder,True)['status'], 'unavailable')
            transport.assert_not_called()
            item = {'answer':'摘要介绍了一项面向语音基准的公开采集任务。',
                    'source_id':'abstract', 'quote':'an open recording task'}
            reply = {'answers':[item], 'base_answers':[item]*3, 'facts':{'modality':item}}
            response = transport.return_value.open.return_value.__enter__.return_value
            response.read.return_value = json.dumps({'choices':[{'message':{'content':json.dumps(reply)}}]}).encode()
            manifest.write_text(json.dumps({self.ident:{'url':url,'abstract':source}}), encoding='utf-8')
            self.reader = LensReader(self.lib)
            folder = {**self.folder, 'name':'INTERNAL_TOPIC', 'reading_questions':['INTERNAL_QUESTION']}
            self.assertEqual(self.reader.read(self.ident,folder,True)['status'],'queued')
            self.finish()
            sent = transport.return_value.open.call_args.args[0]
            self.assertEqual(sent.full_url, 'https://api.deepseek.com/v1/chat/completions')
            self.assertEqual(sent.get_header('Authorization'), 'Bearer fixture-key')
            payload = json.loads(json.loads(sent.data)['messages'][1]['content'])
            self.assertEqual(payload['source'],source)
            for private in (self.text, 'internal draft','INTERNAL_TOPIC','INTERNAL_QUESTION',self.ident):
                self.assertNotIn(private, str(payload))
            got = self.reader.read(self.ident,folder)
            self.assertEqual(got['status'],'ready')
            self.assertEqual(got['coverage'],'public_abstract')
            self.assertEqual(got['public_source_url'],url)
            self.assertEqual(got['base_answers'][0]['page'],None)
            self.assertEqual(got['facts']['modality']['page'],None)
            self.assertTrue(got['restricted'])
            self.assertFalse(got['answers'][0]['quote'])
            snapshot={'folders':[{**folder,'archived':False}],
                      'papers':{self.ident:{'folders':[{'id':folder['id']}]}}}
            self.assertEqual(self.reader.catalog_states(snapshot),{self.ident:{folder['id']:'ready'}})
            manifest.write_text('{}', encoding='utf-8')
            revoked = LensReader(self.lib)
            self.assertEqual(revoked.catalog_states(snapshot),{})
            self.assertEqual(revoked.read(self.ident,folder,True)['status'],'unavailable')
            self.assertEqual(transport.return_value.open.call_count,1)

    def test_ungrounded_and_restricted_verbatim_answers_rejected(self):
        sources = {'p1-b1': {'page': 1, 'quote': self.text + ' Cross-\nlingual test.'}}
        # Minor punctuation / dash / hyphen-line-wrap drift should be accepted cleanly.
        ok = _checked_answers({'answers': [{'source_id': 'p1-b1', 'answer': '跨语言测试', 'quote': 'Cross-lingual test.'}]},
                              ['语言？'], sources, False)
        self.assertEqual(ok[0]['page'], 1)
        item = {'source_id': 'p1-b1', 'answer': '摘要', 'quote': 'invented evidence text'}
        with self.assertRaises(ValueError):
            _checked_answers({'answers': [item]}, ['证据？'], sources, False)
        item.update(quote=self.text, answer=self.text)
        with self.assertRaises(ValueError):
            _checked_answers({'answers': [item]}, ['证据？'], sources, True)

    def test_universal_facts_require_specific_evidence(self):
        source = 'The sample had 21 participants. Python source code is available upon request.'
        sources = {'p1-b1': {'page': 1, 'quote': source}}
        item = {'source_id': 'p1-b1', 'quote': source, 'answer': '42名受试者'}
        facts = {'sample': item, 'availability': {**item, 'answer': '已开源'},
                 'modality': {**item, 'answer': '使用 EEG', 'quote': 'unseen evidence'}}
        result = _checked_facts({'facts': facts}, sources, True)
        self.assertNotIn('modality', result)
        self.assertNotIn('sample', result)
        self.assertEqual(result['availability']['answer'], '作者说明了访问条件，开源许可待核实。')
        self.assertEqual(result['availability']['quote'], '')

    def test_get_does_not_extract_or_hash_pdf(self):
        with patch('paperlib.lens_reader._pdf_text', side_effect=AssertionError('unnecessary extraction')), \
                patch('paperlib.lens_reader.digest', side_effect=AssertionError('unnecessary PDF hash')):
            self.assertEqual(self.reader.read(self.ident, self.folder)['status'], 'available')

    def test_catalog_states_use_current_membership_version_original_and_model(self):
        second = {**self.folder, 'id':'clinical'}
        snapshot = {'folders': [{**f,'archived':False} for f in (self.folder, second)],
                    'papers': {self.ident: {'folders':[{'id':'model'}, {'id':'clinical'}]},
                               'b'*64: {'folders':[{'id':'clinical'}]}}}
        with patch.object(self.lib, 'record_pdf_path', side_effect=AssertionError('unneeded stat')):
            self.assertEqual(self.reader.catalog_states(snapshot), {})
        # A queued job must not be reported as a completed reading, including
        # when an unrelated legacy "full_text" overview exists.
        with patch.object(self.reader, '_wake'):
            self.reader.read(self.ident, self.folder, True)
            self.assertEqual(self.reader.catalog_states(snapshot), {self.ident: {'model':'queued'}})
        self.reader.read(self.ident, second, True)
        self.finish()
        with patch.object(self.lib, 'record_pdf_path', wraps=self.lib.record_pdf_path) as path, \
                patch.object(self.lib, 'record', side_effect=AssertionError('per-paper DB lookup')), \
                patch('paperlib.lens_reader.digest', side_effect=AssertionError('unnecessary PDF digest')), \
                patch('paperlib.lens_reader._pdf_text', side_effect=AssertionError('unexpected PDF read')):
            later = LensReader(self.lib)
            self.assertEqual(later.catalog_states(snapshot), {self.ident: {'model':'ready', 'clinical':'ready'}})
            self.assertEqual(path.call_count, 1)
        # Same visible model alias, different serving endpoint.
        with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': 'http://127.0.0.1:1/v1'}):
            self.assertEqual(LensReader(self.lib).catalog_states(snapshot), {})
        with patch.dict(os.environ, {'PAPER_LENS_MODEL':'another-model'}):
            self.assertEqual(LensReader(self.lib).catalog_states(snapshot), {})
        snapshot['folders'][0]['reading_questions'] = ['更新的问题？', *self.questions[1:]]
        self.assertEqual(self.reader.catalog_states(snapshot), {self.ident: {'clinical':'ready'}})
        snapshot['folders'][1]['archived'] = True
        self.assertEqual(self.reader.catalog_states(snapshot), {})
        snapshot['folders'][1]['archived'] = False
        self.path.unlink()
        self.assertEqual(self.reader.catalog_states(snapshot), {})

    @unittest.skipUnless(importlib.util.find_spec('pypdf'), 'pypdf 可选')
    def test_optional_pypdf_on_a_real_pdf_without_poppler(self):
        self.lib.safe(f'.paperlib/insights/source/{self.ident}.txt').unlink()
        with patch('paperlib.lens_reader.shutil.which', return_value=None):
            self.assertIn(self.text, _pdf_text(self.lib, self.ident))
