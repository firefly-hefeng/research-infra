import json
import os
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote

from paperlib.community_http import CommunityRoutes
from paperlib.library import Library, digest
from paperlib.screening import _validate_public_https
from test_library import pdf_bytes


class DiscoveryRadarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.lib = Library(Path(self.temp.name) / 'lib')
        seed_pdf = self.lib.root / 'inbox' / 'seed-parkinson.pdf'
        seed_pdf.write_bytes(pdf_bytes('Seed LTAS Parkinson speech paper.'))
        self.seed_id = digest(seed_pdf)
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
                        'summary': 'LTAS spectral moments in Parkinson speech under DBS.',
                        'venue': 'Interspeech 2023',
                        'year': 2023,
                        'doi': '10.21437/Interspeech.2023-1722',
                        'authors': ['Jan Svihlik'],
                        'tags': ['帕金森病'],
                        'fulltext_policy': 'public',
                    }, ensure_ascii=False),
                    '0' * 64,
                    '2026-01-01',
                ),
            )
        self.routes = CommunityRoutes(self.lib)
        self.radar = self.routes.radar
        self.addCleanup(self.radar.wait_idle)

    def _mock_sources(self):
        oa = lambda q, year_from=None: [
            {
                'title': 'Spectral Moments in Parkinsonian Dysarthria',
                'authors': ['Jan Svihlik'],
                'year': 2023,
                'published_date': '2023-08-01',
                'venue': 'Interspeech',
                'doi': '10.21437/Interspeech.2023-1722',
                'cited_by_count': 42,
                'citation_known': True,
                'is_preprint': False,
                'abstract': 'Duplicate of existing library study.',
                'landing_url': 'https://doi.org/10.21437/Interspeech.2023-1722',
                'oa_pdf_url': '',
                'sources': ['openalex'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'https://openalex.org/Wseed',
            },
            {
                'title': 'Multicenter Parkinson Dysarthria Cross-lingual Biomarkers',
                'authors': ['Elena Gomez', 'Carlos Ruiz'],
                'year': 2025,
                'published_date': '2025-11-10',
                'venue': 'IEEE Journal of Biomedical and Health Informatics',
                'doi': '10.1109/JBHI.2025.1001',
                'cited_by_count': 18,
                'citation_known': True,
                'is_preprint': False,
                'abstract': 'Prospective multi-center validation across Parkinson cohorts with 95% CI evaluation.',
                'landing_url': 'https://ieeexplore.ieee.org/document/1001',
                'oa_pdf_url': 'https://arxiv.org/pdf/2511.00011.pdf',
                'sources': ['openalex'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'https://openalex.org/Wext1',
            },
        ]
        pm = lambda q, year_from=None: [
            {
                'title': 'Digital Therapeutics Randomized Controlled Trial for Adolescent Depression Speech',
                'authors': ['S. Nair'],
                'year': 2025,
                'published_date': '2025-10-15',
                'venue': 'npj Digital Medicine',
                'doi': '10.1038/s41746-025-0001',
                'cited_by_count': 0,
                'citation_known': False,
                'is_preprint': False,
                'abstract': 'Randomized controlled trial of counseling chatbot therapy and depression monitoring across 240 participants.',
                'landing_url': 'https://pubmed.ncbi.nlm.nih.gov/39001122/',
                'oa_pdf_url': '',
                'sources': ['pubmed'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'pmid:39001122',
            }
        ]
        ax = lambda q, year_from=None: [
            {
                'title': 'Audio-LLM with Long-Term Personalized Spoken Memory Retrieval',
                'authors': ['Wei Zhang'],
                'year': 2026,
                'published_date': '2026-11-18',
                'venue': 'arXiv',
                'doi': '',
                'cited_by_count': 0,
                'citation_known': False,
                'is_preprint': True,
                'abstract': 'Novel audio large language model memory retrieval and abstention benchmark with open-source github.com/lab/voxmem code.',
                'landing_url': 'https://arxiv.org/abs/2611.01234',
                'oa_pdf_url': 'https://arxiv.org/pdf/2611.01234.pdf',
                'sources': ['arxiv'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'arxiv:2611.01234',
            }
        ]
        epmc = lambda q, year_from=None: [
            {
                'title': 'medRxiv Preprint on Rare Genetic Neuropathy Speech Phenotyping',
                'authors': ['H. Park'],
                'year': 2026,
                'published_date': '2026-11-22',
                'venue': 'medRxiv',
                'doi': '10.1101/2026.11.22.1000',
                'cited_by_count': 0,
                'citation_known': True,
                'is_preprint': True,
                'abstract': 'Prospective genetic cohort study examining vocal cord phenotypes across hereditary movement disorders.',
                'landing_url': 'https://doi.org/10.1101/2026.11.22.1000',
                'oa_pdf_url': 'https://www.medrxiv.org/content/10.1101/2026.11.22.1000.full.pdf',
                'sources': ['europepmc'],
                'in_library': False,
                'paper_id': '',
                'stars': 0,
                'has_reading': False,
                'external_id': 'PPR:PPR8801',
            }
        ]
        return oa, pm, ax, epmc

    def test_refresh_tiered_llm_cache_ttl_and_manual_cooldown(self):
        oa, pm, ax, epmc = self._mock_sources()
        calls = []

        def fake_ask(tier, instruction, payload):
            calls.append(tier)
            cands = payload['candidates']
            if tier == 'fast':
                return {'evaluated': [{'candidate_id': c['candidate_id'], 'core_folder_id': c['suggested_direction'], 'decision': 'include', 'score': 90} for c in cands]}
            return {
                'items': [
                    {
                        'candidate_id': c['candidate_id'],
                        'core_folder_id': c['suggested_direction'],
                        'semantic_scores': {'relevance': 9.0, 'novelty': 8.2, 'learning': 8.5},
                        'role': '临床队列',
                        'reason': '命中团队研究方向与近期进度热点，具备直接对照参考价值。',
                        'focus_points': '关注队列划分与混杂控制。',
                        'caveat': '摘要阶段细节需全文核对。',
                    }
                    for c in cands
                ]
            }

        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'deepseek-hosted', 'PAPER_LENS_API_KEY': 'ds-test'}), \
                patch('paperlib.community._fetch_direction_terms', return_value=(['voxmem'], ['VoxMem 长程记忆', '帕金森'])), \
                patch('paperlib.screening._search_openalex', side_effect=oa), \
                patch('paperlib.screening._search_pubmed', side_effect=pm), \
                patch('paperlib.screening._search_arxiv', side_effect=ax), \
                patch('paperlib.screening._search_europepmc', side_effect=epmc), \
                patch('paperlib.screening.ScreeningLLM.ask_json', side_effect=fake_ask):
            out = self.radar.refresh_now()

        self.assertEqual(out['mode'], 'deepseek')
        self.assertEqual(calls, ['fast', 'deep'])
        # Duplicate library paper must be excluded from external pool; 4 unique external papers remain.
        self.assertEqual(out['count'], 4)
        snap = self.radar.snapshot('subA')
        titles = {i['title'] for i in snap['items']}
        self.assertNotIn('Spectral Moments in Parkinsonian Dysarthria', titles)
        self.assertTrue(all('score_breakdown' in i and 'tier' in i for i in snap['items']))
        self.assertFalse(snap['meta']['stale'])

        # Auto-refresh triggers asynchronously only when stale (> 24h).
        self.radar.enable_auto_refresh()
        with patch.object(self.radar, 'trigger_refresh') as trig:
            self.radar.snapshot('subA')
            trig.assert_not_called()
            with self.lib.db() as db:
                db.execute("UPDATE discovery_external_meta SET refreshed_at=? WHERE key='default'", (time.time() - 90000,))
            stale_snap = self.radar.snapshot('subA')
            self.assertTrue(stale_snap['meta']['stale'])
            trig.assert_called_once_with(manual=False)

        # Manual refresh respects 10-minute cooldown.
        with self.lib.db() as db:
            db.execute("UPDATE discovery_external_meta SET last_manual_at=? WHERE key='default'", (time.time(),))
        cd = self.radar.trigger_refresh(manual=True)
        self.assertFalse(cd['started'])
        self.assertGreater(cd['next_allowed_in'], 0)

    def test_empty_refresh_is_cached_and_failed_refresh_preserves_last_result(self):
        self.radar.enable_auto_refresh()
        with ExitStack() as stack:
            stack.enter_context(patch('paperlib.community._fetch_direction_terms', return_value=([], [])))
            sources = [
                stack.enter_context(patch(f'paperlib.screening._search_{source}', return_value=[]))
                for source in ('openalex', 'pubmed', 'arxiv', 'europepmc')
            ]
            self.assertEqual(self.radar.snapshot()['meta']['status'], 'refreshing')
            self.radar.wait_idle()
            self.assertEqual(self.radar.snapshot()['meta']['mode'], 'empty')
            self.assertFalse(self.radar.snapshot()['meta']['stale'])
            for search in sources:
                self.assertEqual(search.call_count, 1)
                search.side_effect = TimeoutError('request timed out')

            old_refresh = time.time() - 90000
            item = {'id': 'ext-cached', 'title': 'Cached audio study', 'doi': ''}
            with self.lib.db() as db:
                db.execute("UPDATE discovery_external_meta SET refreshed_at=? WHERE key='default'", (old_refresh,))
                db.execute('INSERT INTO discovery_external_pool VALUES(?,?,?,?,?,?)',
                           (item['id'], 'audio_llm', 80, 'A', json.dumps(item), old_refresh))
            self.assertEqual(self.radar.snapshot()['meta']['status'], 'refreshing')
            self.radar.wait_idle()
            cached = self.radar.snapshot()
            self.assertEqual(cached['items'], [item])
            self.assertEqual(cached['meta']['refreshed_at'], old_refresh)
            self.assertEqual(cached['meta']['status'], 'ready')
            self.assertEqual(len(cached['meta']['source_errors']), 4)
            for search in sources:
                self.assertEqual(search.call_count, 2)
            with patch('paperlib.discovery_radar.time.monotonic', return_value=time.monotonic() + 601):
                self.assertEqual(self.radar.snapshot()['meta']['status'], 'refreshing')
                self.radar.wait_idle()
            for search in sources:
                self.assertEqual(search.call_count, 3)

    def test_member_dismiss_isolation_explicit_import_and_no_auto_import(self):
        oa, pm, ax, epmc = self._mock_sources()
        with patch.dict(os.environ, {'PAPER_LENS_PROVIDER': 'loopback', 'PAPER_LENS_BASE_URL': '', 'PAPER_LENS_MODEL': ''}), \
                patch('paperlib.community._fetch_direction_terms', return_value=([], [])), \
                patch('paperlib.screening._search_openalex', side_effect=oa), \
                patch('paperlib.screening._search_pubmed', side_effect=pm), \
                patch('paperlib.screening._search_arxiv', side_effect=ax), \
                patch('paperlib.screening._search_europepmc', side_effect=epmc):
            out = self.radar.refresh_now()
        self.assertEqual(out['mode'], 'extractive')
        self.assertEqual(out['count'], 4)
        # Crucial invariant: refreshing external discovery MUST NOT import into papers table!
        with self.lib.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM papers').fetchone()[0], 1)

        user_a, user_b = 'a' * 64, 'b' * 64

        class AuthStub(BaseHTTPRequestHandler):
            def do_GET(self):
                ck = self.headers.get('Cookie', '')
                if 'sid=A' in ck:
                    self.send_response(204)
                    self.send_header('X-RMP-Subject', user_a)
                    self.send_header('X-RMP-Member-Name', quote('陆永骅'))
                elif 'sid=B' in ck:
                    self.send_response(204)
                    self.send_header('X-RMP-Subject', user_b)
                    self.send_header('X-RMP-Member-Name', quote('屠宇航'))
                else:
                    self.send_response(401)
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(('127.0.0.1', 0), AuthStub)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def call(cookie, method='GET', path='/api/community', body=None):
            captured = {}
            h = SimpleNamespace(
                server=SimpleNamespace(server_address=('127.0.0.1', 4186)),
                client_address=('127.0.0.1', 12345),
                headers={'Cookie': cookie} if cookie else {},
                body=lambda: body or {},
                json=lambda record, status=200, extra=None: captured.update(status=status, data=record, extra=extra or {}),
            )
            self.routes.handle(h, method, path, '')
            return captured

        with patch.dict(os.environ, {'PAPER_LOCAL_DEMO': '0', 'PAPER_MEMBER_AUTH_PORT': str(srv.server_port)}):
            snap_a1 = call('sid=A')['data']['external_discovery']
            snap_b1 = call('sid=B')['data']['external_discovery']
            self.assertEqual(len(snap_a1['items']), 4)
            target_hide = snap_a1['items'][0]['id']
            dismiss_res = call('sid=A', 'POST', '/api/community/external-dismiss', {'id': target_hide})
            self.assertEqual(dismiss_res['extra'].get('Cache-Control'), 'private, no-store')
            self.assertEqual(dismiss_res['extra'].get('Vary'), 'Cookie')

            snap_a2 = call('sid=A')['data']['external_discovery']
            snap_b2 = call('sid=B')['data']['external_discovery']
            self.assertEqual(len(snap_a2['items']), 3)
            self.assertEqual(len(snap_b2['items']), 4)

            # SSRF guard blocks private network URLs inside _validate_public_https.
            with self.assertRaises(ValueError):
                _validate_public_https('https://127.0.0.1/internal.pdf')

            pdf_item = next(i for i in snap_b2['items'] if i.get('oa_pdf_url'))
            bib_item = next(i for i in snap_b2['items'] if not i.get('oa_pdf_url'))
            oa_pdf = pdf_bytes('Fetched OA PDF for discovery import.')

            def fake_dl(url, lib):
                tmp = lib.safe('.paperlib/radar-dl.part')
                tmp.write_bytes(oa_pdf)
                ident = digest(tmp)
                rel = f'library/uploads/{ident}.pdf'
                dest = lib.safe(rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp.replace(dest)
                return ident, True, rel

            with patch('paperlib.screening._download_public_pdf', side_effect=fake_dl):
                imp_pdf = call('sid=B', 'POST', '/api/community/external-import', {'id': pdf_item['id']})
            self.assertEqual(imp_pdf['data']['import_mode'], 'pdf')
            self.assertTrue(imp_pdf['data']['fulltext_available'])
            self.assertTrue(imp_pdf['data']['added'])
            self.assertEqual(imp_pdf['extra'].get('Cache-Control'), 'private, no-store')

            imp_bib = call('sid=B', 'POST', '/api/community/external-import', {'id': bib_item['id']})
            self.assertEqual(imp_bib['data']['import_mode'], 'bibliography')
            self.assertFalse(imp_bib['data']['fulltext_available'])

            # Imported papers automatically vanish from external discovery snapshot!
            snap_b3 = call('sid=B')['data']['external_discovery']
            remaining_ids = {i['id'] for i in snap_b3['items']}
            self.assertNotIn(pdf_item['id'], remaining_ids)
            self.assertNotIn(bib_item['id'], remaining_ids)
