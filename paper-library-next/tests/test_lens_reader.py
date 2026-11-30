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

from paperlib.lens_reader import LensReader, LocalModel, _loopback_url, _pdf_text
from paperlib.library import Library, digest
from paperlib.reading_prompt import (
    DEFAULT_HOSTED_MODEL,
    normalize_reading_markdown,
    prepare_full_paper_text,
)
from test_library import pdf_bytes


SAMPLE_MARKDOWN = """
> **一句话核心洞见**：在脑深部刺激开关状态下对比朗读音的频谱矩变化。
> **代码与数据开源**：论文未找到公开代码仓库。
> **研究对象与数据**：帕金森病患者队列，共 32 名受试者朗读录音 (p.1)。

## 1. 论文要解决什么任务与痛点？
- **任务直白解释**：分析神经刺激对构音障碍声学频谱分布的影响 (p.1)。
- **具体输入 → 输出样例**：输入一段朗读元音波形，输出 LTAS 一至四阶频谱矩指标 $M_1, M_2$ (p.2)。

## 2. 论文如何评估与验证？
$$
F_1 = \\frac{2PR}{P + R}
$$

## 3. 核心方法是什么？为什么比基线更有效？
输入 → 分帧傅里叶变换 → 计算 LTAS 谱矩 → 临床相关性检验 (p.3)。

## 4. 关键发现、可信度体检与论文局限
- **核心发现提炼**：高阶频谱矩显著反映刺激状态改变 (p.4)。

## 5. 延伸思考与可落地启发
- 可在多中心独立录音设备上检验跨麦克风稳健性。
""".strip()


class LensReaderTests(unittest.TestCase):
    text = (
        'Title: Acoustic Spectral Moments in Hypokinetic Dysarthria.\n'
        'Study volunteers provided short recordings under standardized conditions. '
        'The recordings used a standard recording protocol across all clinical sessions.'
    )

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
                       (self.ident, 'demo', json.dumps({'title': 'Protocol', 'venue': 'Interspeech', 'year': 2023}), '0' * 64, '2026-01-01'))
        cache = self.lib.safe('.paperlib/insights/source')
        cache.mkdir(parents=True)
        (cache / (self.ident + '.txt')).write_text(self.text, encoding='utf-8')
        self.requests = []
        self.reply_mode = 'ok'
        owner = self

        class ModelEndpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append(payload)
                user_msg = payload['messages'][1]['content']
                if 'papers' in user_msg and 'scope' not in user_msg:
                    body = {'results': []}
                    content = json.dumps(body)
                elif owner.reply_mode == 'fail':
                    self.send_response(503)
                    self.end_headers()
                    return
                elif user_msg.lstrip().startswith('{'):
                    content = json.dumps({'questions': ['问题一？', '问题二？', '问题三？']})
                else:
                    body_md = SAMPLE_MARKDOWN if owner.reply_mode == 'ok' else SAMPLE_MARKDOWN.replace('32 名受试者', '64 名受试者（新版）')
                    content = '<think>hidden chain of thought</think>\n' + body_md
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
        self.env = patch.dict(os.environ, {
            'PAPER_LENS_BASE_URL': f'http://127.0.0.1:{self.http.server_port}/v1',
            'PAPER_LENS_MODEL': 'fixture-local',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.reader = LensReader(self.lib)
        self.addCleanup(self.reader.wait_idle)

    def test_single_flight_and_persistent_cache(self):
        self.assertEqual(self.reader.read(self.ident)['status'], 'available')
        with ThreadPoolExecutor(max_workers=4) as clients:
            results = list(clients.map(lambda _: self.reader.read(self.ident, generate=True), range(6)))
        self.assertTrue(all(r['status'] in ('queued', 'ready') for r in results))
        self.reader.wait_idle()

        result = self.reader.read(self.ident)
        self.assertEqual(result['status'], 'ready')
        self.assertTrue(result['cached'])
        self.assertEqual(result['coverage'], 'full_text')
        self.assertEqual(result['total_pages'], 1)
        self.assertIn('[Page 1]', self.requests[0]['messages'][1]['content'])
        self.assertIn(self.text, self.requests[0]['messages'][1]['content'])
        self.assertNotIn('hidden chain of thought', result['markdown'])
        self.assertEqual(len(self.requests), 1)

        # New instance hits SQLite cache directly with 0 model calls.
        later = LensReader(self.lib)
        self.addCleanup(later.wait_idle)
        hit = later.read(self.ident, generate=True)
        self.assertEqual(hit['status'], 'ready')
        self.assertEqual(hit['markdown'], result['markdown'])
        self.assertEqual(len(self.requests), 1)

        # Even if model config is temporarily absent, cached report stays readable.
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': ''}):
            offline = LensReader(self.lib)
            self.assertEqual(offline.read(self.ident)['status'], 'ready')

    def test_first_success_survives_force_model_prompt_and_file_timestamp_changes(self):
        self.reader.read(self.ident, generate=True)
        self.reader.wait_idle()
        v1 = self.reader.read(self.ident)
        self.assertEqual(v1['status'], 'ready')
        self.reply_mode = 'fail'
        self.assertEqual(self.reader.read(self.ident, generate=True, force=True), v1)
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': 'a-different-model'}), \
                patch('paperlib.lens_reader.PROMPT_VERSION', 777):
            after_upgrade = LensReader(self.lib)
            for generate, force in ((False, False), (True, False), (True, True)):
                self.assertEqual(after_upgrade.read(self.ident, generate=generate, force=force), v1)
            self.assertEqual(after_upgrade.catalog_states({'papers': {self.ident: {}}}), {self.ident: 'ready'})
        self.assertEqual(len(self.requests), 1)

    def test_failure_can_be_retried_without_a_second_successful_run(self):
        self.reply_mode = 'fail'
        self.reader.read(self.ident, generate=True)
        self.reader.wait_idle()
        self.assertEqual(self.reader.read(self.ident)['status'], 'error')
        self.reply_mode = 'ok'
        self.assertEqual(self.reader.read(self.ident, generate=True)['status'], 'queued')
        self.reader.wait_idle()
        done = self.reader.read(self.ident)
        self.assertEqual(done['status'], 'ready')
        self.assertEqual(self.reader.read(self.ident, generate=True, force=True), done)
        self.assertEqual(len(self.requests), 2)

    def test_legacy_abstract_table_is_not_a_full_reading_and_first_full_report_wins(self):
        with self.lib.db() as db:
            db.execute('CREATE TABLE paper_lens_readings(paper_id TEXT, status TEXT, result TEXT)')
            db.execute("INSERT INTO paper_lens_readings VALUES(?, 'ready', ?)",
                       (self.ident, json.dumps({'coverage': 'public_abstract', 'answers': []})))
        self.assertEqual(self.reader.read(self.ident)['status'], 'available')
        self.reader.read(self.ident, generate=True)
        self.reader.wait_idle()
        first = self.reader.read(self.ident)
        with self.lib.db() as db:
            db.execute("""INSERT INTO paper_deep_readings(paper_id, edition, model, status, result, updated_at)
                VALUES(?, 'later-edition', 'later-model', 'ready', ?, ?)""",
                (self.ident, json.dumps({'markdown': 'later report'}), first['generated_at'] + 100))
        self.assertEqual(self.reader.read(self.ident, generate=True, force=True), first)
        self.assertEqual(len(self.requests), 1)

    def test_hosted_deepseek_v4_pro_sends_full_pdf_and_thinking_config(self):
        with self.lib.db() as db:
            db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?',
                       (json.dumps({'title': 'Restricted Protocol', 'fulltext_policy': 'restricted'}), self.ident))
        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'fixture-key'}):
            for bad_url in ('http://api.deepseek.com', 'https://api.deepseek.com.example/v1',
                            'https://api.deepseek.com:8000/v1', 'https://example.com@api.deepseek.com/v1',
                            'https://api.deepseek.com/v1?tracking=yes', 'https://api.deepseek.com/other'):
                with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': bad_url}):
                    self.assertFalse(LocalModel(allow_hosted=True).configured)
            with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': '', 'PAPER_LENS_MODEL': ''}):
                self.assertFalse(LocalModel().configured)  # community classifier stays loopback-only
                model = LocalModel(allow_hosted=True)
                self.assertTrue(model.configured)
                self.assertEqual(model.url, 'https://api.deepseek.com/v1')
                self.assertEqual(model.name, DEFAULT_HOSTED_MODEL)
                with self.assertRaises(ValueError):
                    model.ask('tool json', {'scope': 'internal'})
                with patch.dict(os.environ, {'PAPER_LENS_API_KEY': ''}):
                    self.assertFalse(LocalModel(allow_hosted=True).configured)

        env = {
            'PAPER_LENS_PROVIDER': 'deepseek-hosted',
            'PAPER_LENS_BASE_URL': 'https://api.deepseek.com',
            'PAPER_LENS_API_KEY': 'fixture-ds-key',
            'PAPER_LENS_MODEL': '',
        }
        with patch.dict(os.environ, env), patch('paperlib.lens_reader.build_opener') as transport:
            reply_md = SAMPLE_MARKDOWN + '\n\n\\[a^2 + b^2 = c^2\\]'
            res = transport.return_value.open.return_value.__enter__.return_value
            res.read.return_value = json.dumps({'choices': [{'finish_reason': 'stop',
                                               'message': {'content': reply_md}}]}).encode()
            hosted_reader = LensReader(self.lib)
            self.addCleanup(hosted_reader.wait_idle)
            self.assertEqual(hosted_reader.read(self.ident, generate=True)['status'], 'queued')
            hosted_reader.wait_idle()

            sent = transport.return_value.open.call_args.args[0]
            self.assertEqual(sent.full_url, 'https://api.deepseek.com/v1/chat/completions')
            self.assertEqual(sent.get_header('Authorization'), 'Bearer fixture-ds-key')
            req_body = json.loads(sent.data)
            self.assertEqual(req_body['model'], 'deepseek-v4-pro')
            self.assertEqual(req_body['thinking'], {'type': 'enabled'})
            self.assertEqual(req_body['reasoning_effort'], 'high')
            self.assertNotIn('temperature', req_body)
            self.assertIn('[Page 1]', req_body['messages'][1]['content'])
            self.assertIn(self.text, req_body['messages'][1]['content'])

            got = hosted_reader.read(self.ident)
            self.assertEqual(got['status'], 'ready')
            self.assertEqual(got['model'], 'deepseek-v4-pro')
            self.assertEqual(got['model_label'], 'DeepSeek V4 Pro')
            self.assertTrue(got['restricted'])
            self.assertIn('$$\na^2 + b^2 = c^2\n$$', got['markdown'])

    def test_prepare_full_paper_text_and_normalization(self):
        page1 = 'Abstract\nHyphen-\nated spectral speech analysis.\fMethods\n' + ('Body sentence. ' * 40)
        page_refs = '\fReferences\n' + ('[1] Author A et al. Reference citation entry.\n' * 80)
        trimmed, stats = prepare_full_paper_text(page1 + page_refs, limit=1400)
        self.assertEqual(stats['coverage'], 'body_without_references')
        self.assertTrue(stats['references_trimmed'])
        self.assertFalse(stats['truncated'])
        self.assertIn('Hyphenated', trimmed)
        self.assertIn('Body sentence.', trimmed)
        self.assertNotIn('[1] Author A et al.', trimmed)

        with self.assertRaises(ValueError):
            prepare_full_paper_text('   \f  ')
        with self.assertRaises(ValueError):
            prepare_full_paper_text('\ufffd' * 60 + 'abc')

        norm = normalize_reading_markdown('<think>r</think>\n```markdown\n## 1. Title\nText with \\(x+y\\) and \\[z=1\\] inside.\\n' + 'x' * 50 + '\n```')
        self.assertIn('$x+y$', norm)
        self.assertIn('$$\nz=1\n$$', norm)
        with self.assertRaises(ValueError):
            normalize_reading_markdown('<think>unclosed\n## 1. Test ' + 'a' * 50)

    def test_loopback_validation_and_get_does_not_extract(self):
        with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': 'https://remote.example/v1'}):
            other = LensReader(self.lib)
            self.assertFalse(other.model.configured)
            self.assertEqual(other.read(self.ident, generate=True)['status'], 'unconfigured')
        for url in ('http://user:pw@127.0.0.1/v1', 'http://127.0.0.1.example/v1', 'http://[2001:db8::1]/v1',
                    'http://127.0.0.1/v1?q=1'):
            with self.assertRaises(ValueError):
                _loopback_url(url)
        self.assertEqual(_loopback_url('http://localhost:8000/v1'), 'http://127.0.0.1:8000/v1')
        with patch('paperlib.lens_reader._pdf_text', side_effect=AssertionError('unnecessary extraction')), \
                patch('paperlib.lens_reader.digest', side_effect=AssertionError('unnecessary PDF hash')):
            self.assertEqual(self.reader.read(self.ident)['status'], 'available')

    def test_catalog_states_preserve_success_across_models_and_require_original(self):
        snapshot = {'papers': {self.ident: {'folders': []}, 'b' * 64: {'folders': []}}}
        with patch.object(self.lib, 'record_pdf_path', side_effect=AssertionError('unneeded stat')):
            self.assertEqual(self.reader.catalog_states(snapshot), {})

        with patch.object(self.reader._executor, 'submit') as submit:
            submit.return_value = None
            self.reader.read(self.ident, generate=True)
            self.assertEqual(self.reader.catalog_states(snapshot), {self.ident: 'queued'})
        with self.reader._gate:
            self.reader._active.clear()

        self.reader.read(self.ident, generate=True)
        self.reader.wait_idle()
        with patch.object(self.lib, 'record_pdf_path', wraps=self.lib.record_pdf_path) as path, \
                patch('paperlib.lens_reader.digest', side_effect=AssertionError('unnecessary PDF digest')), \
                patch('paperlib.lens_reader._pdf_text', side_effect=AssertionError('unexpected PDF read')):
            later = LensReader(self.lib)
            self.assertEqual(later.catalog_states(snapshot), {self.ident: 'ready'})
            self.assertEqual(path.call_count, 1)

        with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': 'http://127.0.0.1:1/v1'}):
            self.assertEqual(LensReader(self.lib).catalog_states(snapshot), {self.ident: 'ready'})
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': 'another-model'}):
            self.assertEqual(LensReader(self.lib).catalog_states(snapshot), {self.ident: 'ready'})

        self.path.unlink()
        self.assertEqual(self.reader.catalog_states(snapshot), {})

    @unittest.skipUnless(importlib.util.find_spec('pypdf'), 'pypdf 可选')
    def test_optional_pypdf_on_a_real_pdf_without_poppler(self):
        self.lib.safe(f'.paperlib/insights/source/{self.ident}.txt').unlink()
        with patch('paperlib.lens_reader.shutil.which', return_value=None):
            self.assertIn('Acoustic Spectral Moments', _pdf_text(self.lib, self.ident))
