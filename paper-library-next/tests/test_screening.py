from datetime import date, timedelta
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
import urllib.error
from urllib.parse import parse_qs, quote, urlsplit
from unittest.mock import patch

from paperlib.community_http import CommunityRoutes
from paperlib.library import Library, digest
from paperlib.screening import (
    SOURCE_TIMEOUTS,
    ScreeningAgent,
    ScreeningLLM,
    _fast_screen_candidates,
    _compose_rubric_score,
    _fetch_in_parallel,
    _heuristic_screen,
    _merge_and_dedupe,
    _reading_priority,
    _search_arxiv,
    _search_europepmc,
    _search_openalex,
    _snowball_openalex,
    _validate_public_https,
)
from test_library import pdf_bytes


class ScreeningTests(unittest.TestCase):
    def test_flash_wire_request_disables_thinking_and_distinguishes_output_limit(self):
        requests = []
        def send(req, timeout):
            requests.append(json.loads(req.data))
            choice = {'message': {'content': '{}'}, 'finish_reason': 'stop'}
            if len(requests) == 3:
                choice = {'message': {'content': None}, 'finish_reason': 'length'}
            return io.BytesIO(json.dumps({'choices': [choice]}).encode())

        opener = SimpleNamespace(open=send)
        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'test'}, clear=True), \
                patch('paperlib.screening.urllib.request.build_opener', return_value=opener):
            llm = ScreeningLLM()
            self.assertEqual(llm.ask_json('fast', 'plan', {}), {})
            llm.ask_json('deep', 'brief', {})
            with self.assertRaisesRegex(ValueError, '已用完输出额度'):
                llm.ask_json('fast', 'triage', {})
        self.assertEqual(requests[0]['thinking'], {'type': 'disabled'})
        self.assertNotIn('reasoning_effort', requests[0])
        self.assertEqual(requests[1]['thinking'], {'type': 'enabled'})
        with patch.dict(os.environ, {'PAPER_LENS_BASE_URL': 'http://127.0.0.1:8000', 'PAPER_LENS_MODEL': 'custom'}, clear=True), \
                patch('paperlib.screening.urllib.request.build_opener', return_value=opener):
            ScreeningLLM().ask_json('fast', 'triage', {})
        self.assertNotIn('thinking', requests[-1])

    def test_flash_batches_keep_valid_scores_and_report_coverage(self):
        pool = [dict(candidate_id=f'C{i}', title='Clinical speech', year=2024, venue='Test',
                     cited_by_count=1, sources=['library'], abstract='example') for i in range(36)]
        calls = []
        def ask(tier, prompt, payload):
            ids = [c['candidate_id'] for c in payload['candidates']]
            calls.append(ids)
            if len(calls) == 2:
                raise ValueError('初筛模型已用完输出额度')
            rows = [dict(candidate_id=cid, decision='include', score=75) for cid in ids]
            if len(calls) == 1:
                rows[1]['score'] = True
                rows.extend([dict(candidate_id='C12', decision='include', score=99),
                             dict(candidate_id=ids[0], decision='exclude', score=0)])
            return {'evaluated': rows}

        plan = {'inclusion_criteria': ['clinical'], 'exclusion_criteria': []}
        scores, audit = _fast_screen_candidates(SimpleNamespace(ask_json=ask), 'clinical speech', plan, pool)
        self.assertEqual([len(batch) for batch in calls], [12, 12, 12])
        self.assertEqual(audit['requested'], 36)
        self.assertEqual(audit['scored'], 23)
        self.assertEqual(audit['issues'], ['部分候选缺少有效评分', '快筛模型已用完输出额度'])
        self.assertEqual(scores['C0']['score'], 75)
        self.assertNotIn('C12', scores)
        self.assertIn('C35', scores)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.lib = Library(Path(self.temp.name) / 'lib')
        # Seed 1 real library paper that shares DOI with one OpenAlex hit for dedupe verification.
        self.pdf_path = self.lib.root / 'inbox' / 'seed-ltas.pdf'
        self.pdf_path.write_bytes(pdf_bytes('Seed Parkinson LTAS acoustic study.'))
        self.seed_id = digest(self.pdf_path)
        self.lib.scan(settle_seconds=0)
        with self.lib.db() as db:
            db.execute("UPDATE papers SET status='bibliography' WHERE id=?", (self.seed_id,))
            db.execute(
                'INSERT INTO bibliographic_imports VALUES(?,?,?,?,?)',
                (
                    self.seed_id,
                    'seed',
                    json.dumps({
                        'title': 'Spectral Moments in Parkinsonian Dysarthria',
                        'summary': '在帕金森患者脑深部刺激开启与关闭条件下比较频谱矩变化。',
                        'venue': 'Interspeech',
                        'year': 2023,
                        'doi': '10.21437/Interspeech.2023-1722',
                        'authors': ['Jan Svihlik', 'Jan Rusz'],
                        'tags': ['帕金森病', '构音障碍'],
                        'fulltext_policy': 'public',
                    }, ensure_ascii=False),
                    '0' * 64,
                    '2026-01-01',
                ),
            )
        self.routes = CommunityRoutes(self.lib)
        self.screener = self.routes.screener
        self.addCleanup(self.screener.wait_idle)

    def _mock_openalex(self, *args, **kwargs):
        return [
            {
                'title': 'Spectral Moments in Parkinsonian Dysarthria',
                'authors': ['Jan Svihlik', 'Jan Rusz'],
                'year': 2023,
                'venue': 'Interspeech',
                'doi': '10.21437/interspeech.2023-1722',
                'cited_by_count': 42,
                'abstract': 'We investigate LTAS-based spectral moments in hypokinetic dysarthria under DBS.',
                'landing_url': 'https://doi.org/10.21437/Interspeech.2023-1722',
                'oa_pdf_url': '',
                'sources': ['openalex'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'https://openalex.org/W1',
            },
            {
                'title': 'Cross-lingual Acoustic Biomarkers for Early Parkinson Screening',
                'authors': ['Elena Gomez', 'Carlos Ruiz'],
                'year': 2024,
                'venue': 'IEEE Journal of Biomedical and Health Informatics',
                'doi': '10.1109/JBHI.2024.000123',
                'cited_by_count': 31,
                'abstract': 'Multi-center Spanish and Czech voice cohorts validate articulation and pause biomarkers.',
                'landing_url': 'https://ieeexplore.ieee.org/document/10001',
                'oa_pdf_url': 'https://example.org/open-paper.pdf',
                'sources': ['openalex'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'https://openalex.org/W2',
            },
        ]

    def _mock_pubmed(self, *args, **kwargs):
        return [
            {
                'title': 'Clinical Validation of Sustained Vowel Shimmer in Neurological Cohorts',
                'authors': ['M. Patel'],
                'year': 2022,
                'venue': 'Journal of Speech Disorders',
                'doi': '10.1000/jsd.2022.99',
                'cited_by_count': 0,
                'abstract': 'Clinical validation across 120 Parkinsonian speakers and healthy controls.',
                'landing_url': 'https://pubmed.ncbi.nlm.nih.gov/35001234/',
                'oa_pdf_url': '',
                'sources': ['pubmed'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'pmid:35001234',
            }
        ]

    def _mock_arxiv(self, *args, **kwargs):
        return [
            {
                'title': 'Shortcut-Free Speech Foundation Encoders for Dysarthria Severity',
                'authors': ['Wei Zhang', 'Lin Li'],
                'year': 2025,
                'venue': 'arXiv',
                'doi': '',
                'cited_by_count': 0,
                'abstract': 'Self-supervised speech encoder mitigating channel shortcuts across medical voice corpora.',
                'landing_url': 'https://arxiv.org/abs/2501.00111',
                'oa_pdf_url': 'https://arxiv.org/pdf/2501.00111.pdf',
                'sources': ['arxiv'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'arxiv:2501.00111',
            },
            {
                'title': 'Unrelated Quantum Annealing Hardware Survey',
                'authors': ['K. Sato'],
                'year': 2024,
                'venue': 'arXiv',
                'doi': '',
                'cited_by_count': 0,
                'abstract': 'Hardware overview unrelated to medical acoustics.',
                'landing_url': 'https://arxiv.org/abs/2401.99999',
                'oa_pdf_url': '',
                'sources': ['arxiv'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'arxiv:2401.99999',
            },
        ]

    def test_tiered_pipeline_dedup_and_no_auto_import(self):
        llm_requests = []

        def fake_ask(tier, instruction, payload):
            llm_requests.append((tier, payload))
            if 'year_from' in payload and 'candidates' not in payload:
                return {
                    'topic_summary': '帕金森病构音障碍声学标志物与跨语言临床验证',
                    'inclusion_criteria': ['研究帕金森或构音障碍声学特征', '包含定量实验或临床队列'],
                    'exclusion_criteria': ['与语音及医疗完全无关的硬件研究'],
                    'english_queries': ['Parkinson dysarthria acoustic biomarker'],
                    'chinese_terms': ['帕金森病', '构音障碍'],
                }
            if tier == 'fast':
                cands = payload['candidates']
                evaluated = []
                for idx, c in enumerate(cands):
                    if 'Quantum' in c['title']:
                        evaluated.append({'candidate_id': c['candidate_id'], 'decision': 'exclude', 'score': 10, 'short_reason': '与语音临床研究无关'})
                    else:
                        evaluated.append({'candidate_id': c['candidate_id'], 'decision': 'include', 'score': 94 - idx * 4, 'short_reason': '主题直接命中'})
                return {'evaluated': evaluated}

            # Deep brief includes one bogus candidate_id 'C999' to test strict grounding filter.
            cids = [c['candidate_id'] for c in payload['candidates'] if 'Quantum' not in c['title']]
            bad_cid = next((c['candidate_id'] for c in payload['candidates'] if 'Quantum' in c['title']), None)
            recs = [
                {
                    'candidate_id': cids[0],
                    'score': 95,
                    'role': '库内代表',
                    'reason': '团队库内已有且匹配高频词与 DBS 队列设定。',
                    'focus_points': '盯住频谱矩随刺激开启的上升趋势。',
                    'caveat': '需核对跨语言设备差异。',
                    'matrix': {'dataset_cohort': '帕金森 DBS 队列', 'method_signal': 'LTAS 谱矩', 'key_result': '显著区分刺激状态', 'open_status': '团队已有原件'},
                },
                {
                    'candidate_id': 'C999',
                    'score': 99,
                    'role': '幻觉论文',
                    'reason': '应被系统过滤丢弃。',
                },
                {
                    'candidate_id': cids[1],
                    'score': 91,
                    'role': '代表方法',
                    'reason': '多中心跨语言验证构音标志物。',
                    'focus_points': '重点关注跨西班牙语与捷克语队列泛化方式。',
                    'caveat': '跨年龄分布控制仍有限。',
                    'matrix': {'dataset_cohort': '多中心跨语言队列', 'method_signal': '构音与停顿特征', 'key_result': 'AUC 提升', 'open_status': '含开放 PDF'},
                },
            ]
            if len(cids) > 2:
                recs.append({
                    'candidate_id': cids[2],
                    'score': 87,
                    'role': '最新前沿',
                    'reason': '抗捷径自监督语音编码器提升严重度泛化。',
                    'focus_points': '观察说话人/通道解耦训练损失。',
                    'caveat': '尚未经过多中心临床落地验证。',
                    'matrix': {'dataset_cohort': '多语料基准', 'method_signal': 'SSL 解耦编码器', 'key_result': '跨通道稳健', 'open_status': 'arXiv 开放 PDF'},
                })
            return {
                'landscape_overview': '该方向当前主要沿着临床声学标志物统计验证与自监督抗捷径表征两条路径推进。',
                'reading_roadmap': [{'phase': '1小时速览', 'candidate_ids': [cids[0], cids[1], 'C999'], 'goal': '先读库内基础与多中心跨语言综述。'}],
                'recommendations': recs,
                'excluded_highlights': [{'candidate_id': bad_cid, 'reason': '属于量子硬件综述，非医学语音研究'}] if bad_cid else [],
            }

        env = {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'ds-test-key'}
        with patch.dict(os.environ, env), \
                patch.object(self.screener.llm, 'ask_json', side_effect=fake_ask), \
                patch('paperlib.screening._search_openalex', side_effect=self._mock_openalex), \
                patch('paperlib.screening._search_pubmed', side_effect=self._mock_pubmed), \
                patch('paperlib.screening._search_arxiv', side_effect=self._mock_arxiv), \
                patch('paperlib.screening._search_europepmc', return_value=[]), \
                patch('paperlib.screening._snowball_openalex', return_value=[]):
            self.screener = ScreeningAgent(self.lib)
            with patch.object(self.screener.llm, 'ask_json', side_effect=fake_ask):
                self.assertTrue(self.screener.llm.configured)
                self.assertEqual(self.screener.llm.fast_model, 'deepseek-flash')
                self.assertEqual(self.screener.llm.deep_model, 'deepseek-v4-pro')
                started = self.screener.start('调研帕金森构音障碍跨语言声学标志物', {'scope': 'hybrid', 'limit': 5}, 'subA', '陆永骅')
                self.screener.wait_idle()

        run = self.screener.get_run(started['id'], 'subA')
        self.assertEqual(run['status'], 'ready')
        res = run['result']
        self.assertEqual(res['mode'], 'deepseek')
        # Fast tier used for planning + triage; deep tier used for final brief.
        self.assertEqual([tier for tier, _ in llm_requests], ['fast', 'fast', 'deep'])
        recs = res['recommendations']
        self.assertFalse(any(r['candidate_id'] == 'C999' for r in recs))
        self.assertTrue(all(r['title'] != '幻觉论文' for r in recs))
        # Seed library paper + OpenAlex duplicate merged into 1 record with in_library=True.
        merged_seed = next(r for r in recs if r['paper_id'] == self.seed_id)
        self.assertTrue(merged_seed['in_library'])
        self.assertEqual(set(merged_seed['sources']), {'library', 'openalex'})
        self.assertEqual(merged_seed['cited_by_count'], 42)
        # Roadmap also filtered invalid C999 cleanly.
        self.assertNotIn('C999', res['reading_roadmap'][0]['candidate_ids'])
        # Crucial rule: NO external papers were auto-imported into library!
        with self.lib.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM papers').fetchone()[0], 1)

    def test_source_timeout_degrades_gracefully(self):
        with patch.dict(os.environ, {'PAPER_LENS_MODEL': '', 'PAPER_LENS_BASE_URL': '', 'PAPER_LENS_PROVIDER': 'loopback'}):
            agent = ScreeningAgent(self.lib)
            self.addCleanup(agent.wait_idle)
            with patch('paperlib.screening._search_openalex', side_effect=self._mock_openalex), \
                    patch('paperlib.screening._search_pubmed', side_effect=urllib.error.URLError('timeout')), \
                    patch('paperlib.screening._search_arxiv', side_effect=self._mock_arxiv), \
                    patch('paperlib.screening._search_europepmc', return_value=[]), \
                    patch('paperlib.screening._snowball_openalex', return_value=[]):
                started = agent.start('Parkinson dysarthria', {'scope': 'hybrid', 'limit': 4}, 'subA', '陆永骅')
                agent.wait_idle()
        run = agent.get_run(started['id'], 'subA')
        self.assertEqual(run['status'], 'ready')
        self.assertEqual(run['result']['mode'], 'extractive')
        self.assertIn('pubmed', run['result']['retrieval']['source_errors'])
        self.assertGreaterEqual(len(run['result']['recommendations']), 2)

    def test_member_isolation_and_http_headers(self):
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

        def call(cookie, method='GET', path='/api/community/screening', body=None, query=''):
            captured = {}
            h = SimpleNamespace(
                server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                client_address=('127.0.0.1', 12345),
                headers={'Cookie': cookie} if cookie else {},
                body=lambda: body or {},
                json=lambda record, status=200, extra=None: captured.update(status=status, data=record, extra=extra or {}),
            )
            self.routes.handle(h, method, path, query)
            return captured

        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '0', 'PAPER_MEMBER_AUTH_PORT': str(srv.server_port)}), \
                patch('paperlib.screening._search_openalex', side_effect=self._mock_openalex), \
                patch('paperlib.screening._search_pubmed', return_value=[]), \
                patch('paperlib.screening._search_arxiv', return_value=[]), \
                patch('paperlib.screening._search_europepmc', return_value=[]), \
                patch('paperlib.screening._snowball_openalex', return_value=[]):
            created = call('sid=userA', 'POST', '/api/community/screening', {'query': 'Parkinson speech', 'options': {'scope': 'external'}})
            self.routes.screener.wait_idle()
            run_id = created['data']['id']
            list_a = call('sid=userA')
            list_b = call('sid=userB')
            with self.assertRaises(ValueError):
                call('sid=userB', 'GET', '/api/community/screening', None, query=f'id={run_id}')
            with self.assertRaises(ValueError):
                call('sid=userB', 'POST', '/api/community/screening/delete', {'id': run_id})

        self.assertEqual(created['extra'].get('Cache-Control'), 'private, no-store')
        self.assertEqual(created['extra'].get('Vary'), 'Cookie')
        self.assertEqual(len(list_a['data']['runs']), 1)
        self.assertEqual(list_b['data']['runs'], [])
        self.assertEqual(list_b['extra'].get('Cache-Control'), 'private, no-store')

    def test_explicit_import_oa_pdf_bibliography_fallback_and_ssrf_guard(self):
        for bad in (
            'http://example.com/a.pdf',
            'https://127.0.0.1/secret.pdf',
            'https://10.0.0.5/internal.pdf',
            'https://169.254.169.254/latest/meta-data',
        ):
            with self.assertRaises(ValueError):
                _validate_public_https(bad)

        with patch('paperlib.screening._search_openalex', side_effect=self._mock_openalex), \
                patch('paperlib.screening._search_pubmed', side_effect=self._mock_pubmed), \
                patch('paperlib.screening._search_arxiv', side_effect=self._mock_arxiv), \
                patch('paperlib.screening._search_europepmc', return_value=[]), \
                patch('paperlib.screening._snowball_openalex', return_value=[]):
            started = self.screener.start('Parkinson dysarthria cross-lingual', {'scope': 'external', 'limit': 5}, 'subA', '陆永骅')
            self.screener.wait_idle()
        run = self.screener.get_run(started['id'], 'subA')
        recs = run['result']['recommendations']
        pdf_cand = next(r for r in recs if r.get('oa_pdf_url') and not r['in_library'])
        bib_cand = next(r for r in recs if not r.get('oa_pdf_url') and not r['in_library'])
        fail_pdf_cand = next((r for r in recs if r.get('oa_pdf_url') and r['candidate_id'] != pdf_cand['candidate_id'] and not r['in_library']), None)

        fake_pdf = pdf_bytes('Downloaded OA PDF content for screening import.')

        def fake_dl(url, lib):
            if fail_pdf_cand and url == fail_pdf_cand['oa_pdf_url']:
                raise ValueError('外部链接返回内容不是有效 PDF')
            tmp = lib.safe('.paperlib/qa-oa.part')
            tmp.write_bytes(fake_pdf)
            ident = digest(tmp)
            rel = f'library/uploads/{ident}.pdf'
            dest = lib.safe(rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp.replace(dest)
            return ident, True, rel

        ids_to_import = [pdf_cand['candidate_id'], bib_cand['candidate_id']]
        if fail_pdf_cand:
            ids_to_import.append(fail_pdf_cand['candidate_id'])

        with patch('paperlib.screening._download_public_pdf', side_effect=fake_dl):
            res = self.screener.import_candidates(
                started['id'],
                ids_to_import,
                'subA',
                '陆永骅',
                self.routes.store,
                new_topic={'name': '帕金森声学专项', 'scope_rule': '帕金森跨语言声学标志物'},
            )

        by_cid = {i['candidate_id']: i for i in res['items']}
        self.assertEqual(by_cid[pdf_cand['candidate_id']]['import_mode'], 'pdf')
        self.assertTrue(by_cid[pdf_cand['candidate_id']]['added'])
        self.assertEqual(by_cid[bib_cand['candidate_id']]['import_mode'], 'bibliography')
        if fail_pdf_cand:
            self.assertEqual(by_cid[fail_pdf_cand['candidate_id']]['import_mode'], 'bibliography')
            self.assertIn('已导入完整题录', by_cid[fail_pdf_cand['candidate_id']]['warning'])

        # Custom topic was created and holds imported papers.
        snap = self.routes.store.snapshot('subA')
        self.assertTrue(any(f['id'] == res['folder_id'] and f['name'] == '帕金森声学专项' for f in snap['folders']))
        for item in res['items']:
            self.assertIn(res['folder_id'], [link['id'] for link in snap['papers'][item['paper_id']]['folders']])

    def test_rubric_presets_renormalization_novelty_cap_and_criteria_demotion(self):
        today = date(2026, 12, 1)
        fresh_date = (today - timedelta(days=12)).isoformat()
        fresh_preprint = {
            'title': 'Real-time Speech Foundation Models for Early Neurodegeneration Screening',
            'authors': ['L. Chen'],
            'year': 2026,
            'published_date': fresh_date,
            'venue': 'arXiv',
            'doi': '',
            'cited_by_count': 0,
            'citation_known': True,
            'is_preprint': True,
            'oa_pdf_url': 'https://arxiv.org/pdf/2611.01234.pdf',
            'sources': ['arxiv'],
            'abstract': 'We propose a novel speaker-disentangled foundation speech encoder with baseline and ablation evaluation across public speech benchmarks and open-source github.com/lab/speech code.',
        }
        clinical_review = {
            'title': 'Systematic Review and Meta-Analysis of Dysarthria Biomarkers Across 6000 Patients',
            'authors': ['A. Smith'],
            'year': 2022,
            'published_date': '2022-05-01',
            'venue': 'Movement Disorders',
            'doi': '10.1002/mds.29001',
            'cited_by_count': 190,
            'citation_known': True,
            'is_preprint': False,
            'oa_pdf_url': '',
            'sources': ['openalex', 'pubmed'],
            'abstract': 'PRISMA systematic review and meta-analysis synthesizing 48 multicenter clinical trials with 95% CI across 6000 patients.',
        }

        fresh_frontier = _compose_rubric_score(
            fresh_preprint,
            {'relevance': 8.5, 'novelty': 9.2, 'learning': 8.0},
            preset_key='frontier',
            today=today,
        )
        fresh_clinical = _compose_rubric_score(
            fresh_preprint,
            {'relevance': 8.5, 'novelty': 9.2, 'learning': 8.0},
            preset_key='clinical',
            today=today,
        )
        review_clinical = _compose_rubric_score(
            clinical_review,
            {'relevance': 8.5, 'novelty': 9.0, 'learning': 8.5},
            preset_key='clinical',
            today=today,
        )
        review_frontier = _compose_rubric_score(
            clinical_review,
            {'relevance': 8.5, 'novelty': 9.0, 'learning': 8.5},
            preset_key='frontier',
            today=today,
        )

        # <45-day 0-citation preprint is exempted from momentum penalty and renormalized.
        bd_fresh = {b['key']: b for b in fresh_frontier['score_breakdown']}
        self.assertIsNone(bd_fresh['momentum']['score'])
        self.assertEqual(fresh_frontier['coverage'], 0.94)
        self.assertEqual(fresh_frontier['evidence_type'], '开源方法')
        self.assertTrue(fresh_frontier['has_code'])
        self.assertIn(fresh_frontier['tier'], ('S', 'A'))

        # Survey novelty is strictly capped at 4.0 even if model outputs 9.0.
        bd_review = {b['key']: b for b in review_clinical['score_breakdown']}
        self.assertEqual(bd_review['novelty']['score'], 4.0)
        self.assertEqual(review_clinical['evidence_type'], '系统综述/Meta')

        # Switching presets shifts relative advantage as designed.
        self.assertGreater(review_clinical['score'], fresh_clinical['score'])
        self.assertGreater(fresh_frontier['score'], review_frontier['score'])

        # Violating an exclusion criterion demotes to tier C and caps <= 49.
        demoted = _compose_rubric_score(
            fresh_preprint,
            {'relevance': 9.0, 'novelty': 9.0, 'learning': 9.0},
            preset_key='balanced',
            criteria_checks=[{'criterion': '仅限临床语音研究', 'kind': 'exclude', 'status': 'fail', 'evidence': '非目标队列'}],
            today=today,
        )
        self.assertTrue(demoted['excluded_by_criteria'])
        self.assertEqual(demoted['tier'], 'C')
        self.assertLessEqual(demoted['score'], 49)

    def test_openalex_inclusive_date_filter_for_search_and_citing_works(self):
        with patch('paperlib.screening._public_https_get', return_value=b'{"results": []}') as fetch, \
                patch('paperlib.screening._validate_public_https'):
            _search_openalex(['voice'], year_from=2025)
            _search_openalex(['voice'])
            cited_url = 'https://api.openalex.org/works?filter=cites%3AW42&language=en'
            _snowball_openalex([{'_cited_by_api_url': cited_url}], set(), set(), year_from=2025)
            _snowball_openalex([{'_cited_by_api_url': 'https://api.openalex.org/works'}], set(), set(), year_from=2025)
        urls = [urlsplit(call.args[0]) for call in fetch.call_args_list]
        self.assertEqual([url.path for url in urls], ['/works'] * 4)
        queries = [parse_qs(url.query) for url in urls]
        self.assertEqual(queries[0]['filter'], ['from_publication_date:2025-01-01'])
        self.assertNotIn('filter', queries[1])
        self.assertEqual(queries[2]['filter'], ['cites:W42,from_publication_date:2025-01-01'])
        self.assertEqual(queries[2]['language'], ['en'])
        self.assertEqual(queries[3]['filter'], ['from_publication_date:2025-01-01'])

    def test_europepmc_slow_success_survives_partial_timeout(self):
        # Both HTTP requests must start before either is allowed to complete.
        parallel = threading.Barrier(2)
        queries = []
        def service(url, *, timeout):
            query = parse_qs(urlsplit(url).query)['query'][0]
            queries.append(query)
            parallel.wait(timeout=2)
            if 'SRC:PPR' in query or timeout < 23.5:
                raise TimeoutError('simulated slow Europe PMC response')
            return json.dumps({'resultList': {'result': [
                {'title': 'Parkinson voice study', 'source': 'MED', 'id': '111', 'pubYear': '2025'}
            ]}}).encode()

        with patch('paperlib.screening._public_https_get', side_effect=service):
            rows = _search_europepmc(['Parkinson speech', 'voice medicine'], 2025)
        self.assertEqual([r['external_id'] for r in rows], ['MED:111'])
        self.assertEqual(len(queries), 2)
        self.assertTrue(all('Parkinson speech' in q and 'voice medicine' in q for q in queries))
        with patch('paperlib.screening._public_https_get', side_effect=TimeoutError('read timed out')):
            with self.assertRaisesRegex(RuntimeError, 'Europe PMC'):
                _search_europepmc(['voice'])

    def test_search_deadlines_allow_23s_europepmc_beside_an_unavailable_source(self):
        class TimedResponse:
            def __init__(self, seconds, title):
                self.seconds, self.title = seconds, title

            def result(self, timeout):
                if timeout < self.seconds:
                    raise TimeoutError('request exceeded its budget')
                return [self.title]

        with patch('paperlib.screening.ThreadPoolExecutor') as executor:
            executor.return_value.submit.side_effect = lambda f, *args: TimedResponse(*args)
            results, errors = _fetch_in_parallel({
                'pubmed': (None, 100, 'never arrives'),
                'arxiv': (None, 1, 'fast result'),
                'europepmc': (None, 23.5, 'normal Europe PMC result'),
            }, timeouts=SOURCE_TIMEOUTS)
            executor.return_value.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
        self.assertEqual(results, {'arxiv': ['fast result'], 'europepmc': ['normal Europe PMC result']})
        self.assertEqual(set(errors), {'pubmed'})

    def test_europepmc_arxiv_dual_track_and_snowball_pipeline(self):
        epmc_payload = json.dumps({
            'resultList': {
                'result': [{
                    'id': 'PPR9001',
                    'source': 'PPR',
                    'title': 'Preprint Voice Phenotyping in Rare Genetic Neuropathy.',
                    'doi': '10.1101/2026.11.01.123456',
                    'firstPublicationDate': '2026-11-15',
                    'pubYear': '2026',
                    'bookOrReportDetails': {'publisher': 'medRxiv'},
                    'abstractText': '<p>Prospective multicenter medRxiv preprint evaluating voice markers in n=140 patients.</p>',
                    'authorString': 'Alice Wang, Bob Li',
                    'citedByCount': 1,
                    'fullTextUrlList': {'fullTextUrl': [{'url': 'https://www.medrxiv.org/content/10.1101/test.pdf', 'documentStyle': 'pdf'}]},
                }]
            }
        }).encode('utf-8')
        with patch('paperlib.screening._public_https_get', return_value=epmc_payload):
            epmc_rows = _search_europepmc(['genetic neuropathy voice'], year_from=2025)
        self.assertEqual(len(epmc_rows), 1)
        self.assertTrue(epmc_rows[0]['is_preprint'])
        self.assertEqual(epmc_rows[0]['published_date'], '2026-11-15')
        self.assertEqual(epmc_rows[0]['oa_pdf_url'], 'https://www.medrxiv.org/content/10.1101/test.pdf')
        self.assertNotIn('<p>', epmc_rows[0]['abstract'])

        # Dual-track arXiv deduplicates identical arxiv_id across relevance and submittedDate feeds.
        atom_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>http://arxiv.org/abs/2611.00077v2</id>
            <published>2026-11-18T10:00:00Z</published>
            <title>Fresh ArXiv Acoustic Method</title>
            <summary>Abstract with sufficient detail for evaluation across speech benchmarks.</summary>
            <author><name>Z. Liu</name></author>
          </entry>
        </feed>"""
        with patch('paperlib.screening._public_https_get', return_value=atom_xml):
            ax_rows = _search_arxiv(['acoustic biomarker'], year_from=2025)
        self.assertEqual(len(ax_rows), 1)
        self.assertEqual(ax_rows[0]['published_date'], '2026-11-18')
        self.assertEqual(ax_rows[0]['external_id'], 'arxiv:2611.00077')

        # OpenAlex 1-hop snowball fetches co-referenced & citing papers, skipping existing ones.
        seed = {
            'doi': '10.1109/JBHI.2024.000123',
            '_referenced_works': ['W9001', 'W9002'],
            '_cited_by_api_url': 'https://api.openalex.org/works?filter=cites:W2401',
        }
        snow_resp_ref = json.dumps({'results': [
            {'id': 'https://openalex.org/W9001', 'title': 'Foundational Dysarthria Corpus Paper', 'publication_year': 2020, 'publication_date': '2020-04-01', 'doi': 'https://doi.org/10.1000/found.1', 'cited_by_count': 240, 'primary_location': {'source': {'display_name': 'Interspeech'}}, 'abstract_inverted_index': {'Clinical': [0], 'dysarthria': [1], 'corpus': [2], 'baseline': [3], 'benchmark': [4], 'with': [5], 'multi-center': [6], 'recordings': [7], 'across': [8], '120': [9], 'patients.': [10]}},
        ]}).encode('utf-8')
        snow_resp_cite = json.dumps({'results': [
            {'id': 'https://openalex.org/W9999', 'title': 'Latest Follow-up Clinical Trial 2026', 'publication_year': 2026, 'publication_date': '2026-10-01', 'doi': 'https://doi.org/10.1000/cite.2', 'cited_by_count': 12, 'primary_location': {'source': {'display_name': 'Neurology'}}, 'abstract_inverted_index': {'Randomized': [0], 'controlled': [1], 'trial': [2], 'validating': [3], 'speech': [4], 'markers': [5], 'in': [6], 'n=200': [7], 'patients': [8], 'with': [9], 'Parkinson.': [10]}},
        ]}).encode('utf-8')

        def fake_snow_get(url, **kwargs):
            if 'cites:W2401' in parse_qs(urlsplit(url).query).get('filter', []):
                return snow_resp_cite
            return snow_resp_ref

        with patch('paperlib.screening._public_https_get', side_effect=fake_snow_get), \
                patch('paperlib.screening._validate_public_https', return_value='https://api.openalex.org/ok'):
            snow = _snowball_openalex([seed], set(), set(), year_from=None)
        self.assertEqual(len(snow), 2)
        self.assertEqual({s['snowball_relation'] for s in snow}, {'共引奠基', '最新跟进'})

        # End-to-end pipeline handles snowball timeout gracefully and supports clinical preset.
        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'loopback', 'PAPER_LENS_BASE_URL': '', 'PAPER_LENS_MODEL': ''}), \
                patch('paperlib.screening._search_openalex', side_effect=self._mock_openalex), \
                patch('paperlib.screening._search_pubmed', side_effect=self._mock_pubmed), \
                patch('paperlib.screening._search_arxiv', side_effect=self._mock_arxiv), \
                patch('paperlib.screening._search_europepmc', return_value=epmc_rows), \
                patch('paperlib.screening._snowball_openalex', side_effect=TimeoutError('snowball timed out')):
            agent = ScreeningAgent(self.lib)
            self.addCleanup(agent.wait_idle)
            started = agent.start('Parkinson dysarthria clinical trial', {'scope': 'hybrid', 'preset': 'clinical', 'snowball': True, 'limit': 4}, 'subA', '陆永骅')
            agent.wait_idle()
        res = agent.get_run(started['id'], 'subA')['result']
        self.assertIn('snowball', res['retrieval']['source_errors'])
        self.assertEqual(res['calibration']['preset'], 'clinical')
        self.assertEqual(res['retrieval']['counts_by_source']['europepmc'], 1)
        self.assertTrue(all('score_breakdown' in r and 'tier' in r for r in res['recommendations']))

    def test_source_neutral_quality_first_ranking_and_blind_llm_payloads(self):
        # 1. Identical papers with in_library=True vs False must score identically.
        base_paper = {
            'title': 'Multicenter Validation of Speech Biomarkers in Parkinson Disease',
            'authors': ['A. Kim'],
            'year': 2024,
            'published_date': '2024-06-01',
            'venue': 'Movement Disorders',
            'doi': '10.1002/mds.30001',
            'cited_by_count': 65,
            'citation_known': True,
            'is_preprint': False,
            'oa_pdf_url': '',
            'abstract': 'Prospective multicenter clinical validation across 240 patients and controls with AUC=0.91 and p < 0.001.',
        }
        lib_variant = {**base_paper, 'in_library': True, 'sources': ['library', 'openalex']}
        ext_variant = {**base_paper, 'in_library': False, 'sources': ['openalex']}
        sem = {'relevance': 8.5, 'novelty': 7.5, 'learning': 8.0}
        rubric_lib = _compose_rubric_score(lib_variant, sem, preset_key='balanced', today=date(2026, 12, 1))
        rubric_ext = _compose_rubric_score(ext_variant, sem, preset_key='balanced', today=date(2026, 12, 1))
        self.assertEqual(rubric_lib['score'], rubric_ext['score'])
        self.assertEqual(rubric_lib['score_breakdown'], rubric_ext['score_breakdown'])

        # 2. Weak library papers must not crowd out or outrank strong external papers.
        with self.lib.db() as db:
            for i in range(18):
                pid = f'weak{i:02d}' + '0' * 58
                db.execute(
                    'INSERT OR IGNORE INTO papers(id,filename,source,status,created,updated) VALUES(?,?,?,?,?,?)',
                    (pid, f'weak-{i}.pdf', '', 'bibliography', '2025-01-01', '2025-01-01'),
                )
                db.execute(
                    'INSERT OR IGNORE INTO bibliographic_imports VALUES(?,?,?,?,?)',
                    (
                        pid,
                        'seed',
                        json.dumps({
                            'title': f'Small Exploratory Speech Note {i}',
                            'summary': f'Preliminary note {i} mentioning speech.',
                            'venue': 'Local Workshop',
                            'year': 2019,
                            'doi': f'10.9999/weak.{i}',
                            'authors': ['X. Wu'],
                            'tags': ['语音'],
                            'fulltext_policy': 'public',
                        }, ensure_ascii=False),
                        pid,
                        '2025-01-01',
                    ),
                )

        # Direct pool test with 18 mediocre library items + 1 top external paper.
        mediocre_bucket = [
            {
                'title': f'Small Exploratory Parkinson Speech Note {i}',
                'authors': ['X. Wu'],
                'year': 2019,
                'venue': 'Workshop',
                'doi': f'10.9999/weak.{i}',
                'cited_by_count': 0,
                'citation_known': False,
                'abstract': 'Short note on speech.',
                'sources': ['library'],
                'in_library': True,
                'paper_id': f'p{i}',
                'stars': 5,
                'has_reading': True,
            }
            for i in range(18)
        ]
        strong_external = {
            'title': 'Multicenter RCT of Parkinson Speech Biomarkers',
            'authors': ['J. Smith'],
            'year': 2025,
            'published_date': '2025-08-01',
            'venue': 'Nature',
            'doi': '10.1038/nature.2025.888',
            'cited_by_count': 180,
            'citation_known': True,
            'is_preprint': False,
            'oa_pdf_url': 'https://example.org/nature-rct.pdf',
            'abstract': 'Multicenter randomized controlled trial with 400 Parkinson speech patients and healthy controls showing AUC=0.94 and 95% CI.',
            'sources': ['openalex', 'pubmed'],
            'in_library': False,
            'paper_id': '',
            'stars': 0,
            'has_reading': False,
        }
        merged_pool, _, _ = _merge_and_dedupe(
            [mediocre_bucket, [strong_external]],
            {},
            {},
            query_terms=['Parkinson speech biomarker', 'Parkinson'],
        )
        self.assertEqual(merged_pool[0]['doi'], '10.1038/nature.2025.888')

        # 3. DeepSeek payloads blind to in_library / 'library', while final recommendations hydrate in_library=True.
        captured_payloads = []

        def fake_blind_ask(tier, instruction, payload):
            if 'candidates' in payload:
                captured_payloads.append((tier, payload))
            if 'year_from' in payload and 'candidates' not in payload:
                return {
                    'topic_summary': '帕金森语音生物标志物',
                    'inclusion_criteria': ['帕金森语音研究'],
                    'exclusion_criteria': ['无关主题'],
                    'english_queries': ['Parkinson speech biomarker'],
                    'chinese_terms': ['帕金森', '语音'],
                }
            if tier == 'fast':
                return {
                    'evaluated': [
                        {'candidate_id': c['candidate_id'], 'decision': 'include', 'score': 90 if 'Nature' in c['venue'] or 'Interspeech' in c['venue'] else 65, 'short_reason': 'ok'}
                        for c in payload['candidates']
                    ]
                }
            return {
                'landscape_overview': '综述概览',
                'reading_roadmap': [{'phase': '精读', 'candidate_ids': [c['candidate_id'] for c in payload['candidates'][:2]], 'goal': '对比'}],
                'recommendations': [
                    {
                        'candidate_id': c['candidate_id'],
                        'semantic_scores': {'relevance': 9.0, 'novelty': 8.0, 'learning': 8.5},
                        'role': '代表方法',
                        'reason': '高质量代表研究',
                        'focus_points': '实验设计',
                        'caveat': '无明显缺陷',
                    }
                    for c in payload['candidates'][:2]
                ],
                'excluded_highlights': [],
            }

        env = {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'ds-test-key'}
        with patch.dict(os.environ, env), \
                patch('paperlib.screening._search_openalex', side_effect=lambda *a, **kw: [strong_external, *self._mock_openalex(*a, **kw)]), \
                patch('paperlib.screening._search_pubmed', return_value=[]), \
                patch('paperlib.screening._search_arxiv', return_value=[]), \
                patch('paperlib.screening._search_europepmc', return_value=[]), \
                patch('paperlib.screening._snowball_openalex', return_value=[]):
            agent = ScreeningAgent(self.lib)
            self.addCleanup(agent.wait_idle)
            with patch.object(agent.llm, 'ask_json', side_effect=fake_blind_ask):
                started = agent.start('Parkinson speech biomarker', {'scope': 'hybrid', 'limit': 3}, 'subA', '陆永骅')
                agent.wait_idle()

        self.assertEqual([t for t, _ in captured_payloads], ['fast', 'fast', 'deep'])
        fast_ids = [c['candidate_id'] for tier, pl in captured_payloads if tier == 'fast' for c in pl['candidates']]
        self.assertEqual(len(fast_ids), len(set(fast_ids)))
        for tier, pl in captured_payloads:
            for c in pl['candidates']:
                self.assertNotIn('in_library', c)
                src_list = c.get('external_sources') if tier == 'fast' else c.get('sources')
                self.assertNotIn('library', src_list or [])

        res = agent.get_run(started['id'], 'subA')['result']
        self.assertEqual(res['retrieval']['fast_triage'], {'requested': len(fast_ids), 'scored': len(fast_ids), 'issues': []})
        self.assertEqual(res['recommendations'][0]['doi'], '10.1038/nature.2025.888')
        self.assertTrue(any(r['in_library'] and r['paper_id'] == self.seed_id for r in res['recommendations']))

    def test_one_star_adds_one_priority_point_and_complete_ties_keep_their_order(self):
        self.assertEqual([_reading_priority(80, {'stars': n}) for n in (0, 1, 2, 3, 8)], [80, 81, 82, 83, 83])
        entry = self._mock_openalex()[0]
        a = {**entry, 'candidate_id': 'A', 'stars': 0, 'in_library': True}
        b = {**entry, 'candidate_id': 'B', 'stars': 0, 'in_library': False}
        for pool in ([a, b], [b, a]):
            picked = _heuristic_screen(pool, {'english_queries': ['Parkinson speech']}, limit=2)
            self.assertEqual([r['candidate_id'] for r in picked['recommendations']], [p['candidate_id'] for p in pool])

    def test_active_team_stars_prioritize_close_results_without_changing_academic_scores(self):
        stored, nearby = self._mock_openalex()
        strongest = {**nearby, 'title': 'Parkinson speech validation cohort', 'doi': '10.1000/validation'}
        academic = {stored['title']: 80, nearby['title']: 82, strongest['title']: 84}
        expected = [strongest['title'], stored['title'], nearby['title']]
        for n in range(7):
            self.routes.store.dispatch('star', {'paper_id': self.seed_id, 'active': True}, str(n), str(n))

        def fixed_rubric(item, *args, **kwargs):
            rubric = _compose_rubric_score(item, *args, **kwargs)
            return {**rubric, 'score': academic[item['title']]}

        def assess(tier, prompt, payload):
            if 'candidates' not in payload:
                return {'english_queries': ['Parkinson speech']}
            candidates = payload['candidates']
            self.assertTrue(all('stars' not in c for c in candidates))
            if tier == 'fast':
                return {'evaluated': [
                    {'candidate_id': c['candidate_id'], 'decision': 'include', 'score': academic[c['title']]}
                    for c in candidates
                ]}
            self.assertEqual([c['title'] for c in candidates], expected)
            # Reverse the model output to verify the explicit final ordering.
            return {'recommendations': [{'candidate_id': c['candidate_id']} for c in reversed(candidates)]}

        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'unit-test'}), \
                patch('paperlib.screening._search_openalex', return_value=[stored, nearby, strongest]), \
                patch('paperlib.screening._search_pubmed', return_value=[]), \
                patch('paperlib.screening._search_arxiv', return_value=[]), \
                patch('paperlib.screening._search_europepmc', return_value=[]), \
                patch('paperlib.screening._compose_rubric_score', side_effect=fixed_rubric):
            agent = ScreeningAgent(self.lib)
            with patch.object(agent.llm, 'ask_json', side_effect=assess):
                run = agent.start('Parkinson speech', {'scope': 'external', 'limit': 3, 'snowball': False}, 'tester', 'Tester')
                agent.wait_idle()
            result = agent.get_run(run['id'], 'tester')['result']
            self.assertEqual(result['mode'], 'deepseek')
            fallback = _heuristic_screen(result['pool'], result['plan'], limit=3)
        titles = {p['candidate_id']: p['title'] for p in result['pool']}
        for outcome in (result, fallback):
            self.assertEqual([titles[r['candidate_id']] for r in outcome['recommendations']], expected)
            self.assertEqual([r['score'] for r in outcome['recommendations']], [84, 80, 82])
