from datetime import date
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from paperlib import frontier_cli, frontier_covers, frontier_curator, frontier_sources, literature_digest
from paperlib.library import Library


TODAY = date(2026, 12, 8)


def _sample_candidates():
    return [
        {
            'title': 'Cross-Dataset Generalizability of Speech Biomarkers for Depression Assessment',
            'authors': ['Alice Chen', 'Bo Li'],
            'year': 2026,
            'published_date': '2026-11-16',
            'venue': 'JMIR',
            'doi': '10.2196/105737',
            'cited_by_count': 0,
            'citation_known': True,
            'is_preprint': False,
            'content_kind': 'paper_peer_reviewed',
            'maturity_stage': 'research_prototype',
            'abstract': 'Multi-center prospective cohort comparing depression scales and speech acoustic biomarkers across 420 participants.',
            'landing_url': 'https://www.jmir.org/2026/1/e105737/',
            'oa_pdf_url': '',
            'sources': ['openalex', 'pubmed'],
            '_direction_hint': 'psych',
        },
        {
            'title': 'SLP-Bench: Evaluating Speech Language Models Against Clinical Listener Ratings',
            'authors': ['Carol Wu'],
            'year': 2026,
            'published_date': '2026-11-28',
            'venue': 'arXiv',
            'doi': '',
            'cited_by_count': 28,
            'community_upvotes': 28,
            'citation_known': True,
            'is_preprint': True,
            'has_code': True,
            'content_kind': 'paper_preprint',
            'maturity_stage': 'research_prototype',
            'abstract': 'Clinical speech benchmark evaluating audio LLM hallucination and acoustic fidelity against expert speech-language pathologists.',
            'landing_url': 'https://arxiv.org/abs/2611.27810',
            'oa_pdf_url': 'https://arxiv.org/pdf/2611.27810.pdf',
            'sources': ['arxiv', 'hf_daily_papers'],
            'external_id': 'arxiv:2611.27810',
            '_direction_hint': 'audio_llm',
        },
        {
            'title': 'FunAudioLLM/Search-ASR (model release)',
            'authors': ['FunAudioLLM'],
            'year': 2026,
            'published_date': '2026-12-06',
            'venue': 'FunAudioLLM',
            'doi': '',
            'cited_by_count': 85,
            'community_likes': 85,
            'community_downloads': 2400,
            'org_trusted': True,
            'has_license': True,
            'has_weights_or_release': True,
            'has_code': True,
            'content_kind': 'model_release',
            'maturity_stage': 'production_release',
            'abstract': 'Open-weight speech recognition model supporting hotword retrieval and entity spelling verification in clinical interviews.',
            'landing_url': 'https://huggingface.co/FunAudioLLM/Search-ASR',
            'oa_pdf_url': '',
            'sources': ['hf_models'],
            'external_id': 'hf:model:FunAudioLLM/Search-ASR',
            '_direction_hint': 'representation',
            'is_brief_hint': True,
        },
        {
            'title': 'Hugging Face Audio · Open ASR Leaderboard: Add Lokutor Conv 2.0 and Nur-V1',
            'authors': ['Hugging Face Audio'],
            'year': 2026,
            'published_date': '2026-12-01',
            'venue': 'Hugging Face Audio',
            'doi': '',
            'cited_by_count': 0,
            'org_trusted': True,
            'has_weights_or_release': True,
            'has_code': True,
            'content_kind': 'leaderboard_update',
            'maturity_stage': 'production_release',
            'abstract': 'Open ASR leaderboard updated on 2026-12-01 with multilingual transcription benchmarks.',
            'landing_url': 'https://huggingface.co/spaces/hf-audio/open_asr_leaderboard',
            'oa_pdf_url': '',
            'sources': ['leaderboards'],
            'external_id': 'lb:open-asr-leaderboard:2026-12-01',
            '_direction_hint': 'data_review',
            'is_brief_hint': True,
        },
        {
            'title': 'Prospective Clinical Trial of Voice-Guided Digital Cognitive Therapy for Depression',
            'authors': ['Stanford Health'],
            'year': 2026,
            'published_date': '2026-12-02',
            'venue': 'ClinicalTrials.gov · Stanford Health',
            'doi': '',
            'cited_by_count': 0,
            'org_trusted': True,
            'authority_registry': 'clinicaltrials',
            'content_kind': 'clinical_pilot',
            'maturity_stage': 'pilot_trial',
            'abstract': 'NCT=NCT06891234; Status=RECRUITING; Phase=PHASE2; Prospective voice digital therapeutic trial.',
            'landing_url': 'https://clinicaltrials.gov/study/NCT06891234',
            'oa_pdf_url': '',
            'sources': ['clinical_trials'],
            'external_id': 'nct:nct06891234',
            '_direction_hint': 'intervention',
            'is_brief_hint': True,
        },
        # Must be rejected by Stage 0 speech modality gate (chest CT in neuro_speech).
        {
            'title': 'Deep Learning Chest CT Segmentation in Parkinson Patients',
            'authors': ['Offtopic'],
            'year': 2026,
            'published_date': '2026-12-05',
            'venue': 'Radiology',
            'doi': '10.9999/ct.1',
            'content_kind': 'paper_peer_reviewed',
            'abstract': 'Chest CT image segmentation without acoustic measurements.',
            'landing_url': 'https://example.org/ct',
            'sources': ['pubmed'],
            '_direction_hint': 'neuro_speech',
        },
        # Must be rejected by Stage 0 30-day date gate.
        {
            'title': 'Old Speech Biomarker Study',
            'authors': ['Old Author'],
            'year': 2026,
            'published_date': '2026-10-01',
            'venue': 'Interspeech',
            'doi': '10.9999/old.1',
            'content_kind': 'paper_peer_reviewed',
            'abstract': 'Speech study outside 30-day window.',
            'landing_url': 'https://example.org/old-speech',
            'sources': ['openalex'],
            '_direction_hint': 'psych',
        },
    ]


class _FakeLLM:
    def __init__(self, *, hallucinate_first=False):
        self.configured = True
        self.calls = []
        self._hallucinate_first = hallucinate_first

    def info(self):
        return {'configured': True, 'label': 'deepseek-flash 快筛 · deepseek-v4-pro 精排'}

    def ask_json(self, tier, instruction, payload):
        self.calls.append((tier, len(payload.get('candidates') or [])))
        if tier == 'fast':
            return {
                'evaluated': [
                    {
                        'candidate_id': c['candidate_id'],
                        'core_folder_id': c['suggested_direction'],
                        'content_kind': c['suggested_kind'],
                        'maturity_stage': 'production_release' if c['suggested_kind'] in ('model_release', 'leaderboard_update') else ('pilot_trial' if c['suggested_kind'] == 'clinical_pilot' else 'research_prototype'),
                        'decision': 'include',
                        'fast_score': 88,
                        'is_brief_candidate': c['suggested_kind'] in ('model_release', 'leaderboard_update', 'clinical_pilot'),
                    }
                    for c in payload['candidates']
                ]
            }
        # Deep tier
        is_retry = 'grounding_feedback' in payload
        items = []
        for idx, c in enumerate(payload['candidates'], 1):
            note = '做跨队列验证时可对照语料与量表一致性。'
            if self._hallucinate_first and idx == 1 and not is_retry:
                note = '在 9999 例受试者上取得 99.8% 准确率。'
            items.append({
                'candidate_id': c['candidate_id'],
                'core_folder_id': c['suggested_direction'],
                'content_kind': c['content_kind'],
                'maturity_stage': c['maturity_stage'],
                'semantic_scores': {'relevance': 9.0, 'novelty': 8.2, 'learning': 8.5, 'actionability': 8.6, 'stage_clarity': 8.4},
                'editorial_title': f'中文编辑标题 {idx}：{c["title"][:18]}',
                'short_label': f'前沿主题{idx}',
                'editorial_note': note,
                'reason': note,
                'focus_points': '核对数据集划分与评测指标。',
                'caveat': '原文未披露跨医院外部验证。',
                'is_brief': c['content_kind'] in ('leaderboard_update', 'clinical_pilot'),
                # Model tries to spoof URL/date — backend MUST ignore and keep raw immutable metadata!
                'url': 'https://evil.invalid/spoof',
                'published_date': '2099-01-01',
            })
        return {'items': items}


class FrontierPipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name) / 'papers')

    def test_long_project_vocabulary_keeps_topic_terms_in_fallback(self):
        project_terms = ['project%d' % n for n in range(70)]
        related = {'_matched_core': 'psych', 'title': 'Acoustic speech biomarkers for depression'}
        unrelated = {'_matched_core': 'psych', 'title': 'Abstract algebra seminar'}
        self.assertGreaterEqual(frontier_curator._heuristic_relevance(related, project_terms)['relevance'],
                                frontier_curator.MIN_RELEVANCE_SCORE)
        self.assertLess(frontier_curator._heuristic_relevance(unrelated, project_terms)['relevance'],
                        frontier_curator.MIN_RELEVANCE_SCORE)

    def test_stage0_gates_and_cross_source_dedupe(self):
        cands = _sample_candidates()
        # Add duplicate mirror of JMIR paper with preprint link to verify canonical dedupe + URL authority.
        cands.append({
            'title': 'Cross-Dataset Generalizability of Speech Biomarkers for Depression Assessment',
            'authors': ['Alice Chen'],
            'year': 2026,
            'published_date': '2026-11-16',
            'venue': 'arXiv',
            'doi': '10.2196/105737',
            'is_preprint': True,
            'content_kind': 'paper_preprint',
            'abstract': 'Shorter mirror.',
            'landing_url': 'https://arxiv.org/abs/2611.99999',
            'sources': ['arxiv'],
            '_direction_hint': 'psych',
        })
        merged = frontier_sources.merge_and_canonicalize([cands], today=TODAY)
        self.assertEqual(len(merged), 5, 'CT off-modality, >30d item, and duplicate DOI must be filtered/merged')
        jmir = next(i for i in merged if i['doi'] == '10.2196/105737')
        self.assertEqual(jmir['landing_url'], 'https://www.jmir.org/2026/1/e105737/')
        self.assertIn('arxiv', jmir['corroborated_by'])
        self.assertIn('openalex', jmir['corroborated_by'])

    def test_non_paper_collectors_parse_atom_and_json(self):
        watchlist = frontier_sources.load_watchlist()
        atom_xml = b'''<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>v2.1.0 Stable Speech Release</title><updated>2026-12-05T10:00:00Z</updated>
            <link href="/FunAudioLLM/SenseVoice/releases/tag/v2.1.0"/>
            <content>Improved speech recognition and emotion tags.</content></entry>
          <entry><title>v2.2.0-alpha1</title><updated>2026-12-06T10:00:00Z</updated>
            <link href="/FunAudioLLM/SenseVoice/releases/tag/v2.2.0-alpha1"/>
            <content>Pre-release.</content></entry>
        </feed>'''
        with patch.object(frontier_sources.screening_mod, '_public_https_get', return_value=atom_xml):
            gh = frontier_sources.fetch_github_releases({'github_releases': [{'repo': 'FunAudioLLM/SenseVoice', 'direction': 'representation'}]}, TODAY)
        self.assertEqual(len(gh), 1)
        self.assertIn('v2.1.0', gh[0]['title'])

        ct_json = json.dumps({
            'studies': [{
                'protocolSection': {
                    'identificationModule': {'nctId': 'NCT06891234', 'briefTitle': 'Speech Biomarker Trial in Depression'},
                    'statusModule': {'overallStatus': 'RECRUITING', 'lastUpdatePostDateStruct': {'date': '2026-12-03'}},
                    'descriptionModule': {'briefSummary': 'Acoustic voice markers evaluated in outpatient clinic.'},
                    'designModule': {'phases': ['PHASE2']},
                    'sponsorCollaboratorsModule': {'leadSponsor': {'name': 'Clinic Hospital'}},
                }
            }]
        }).encode()
        with patch.object(frontier_sources.screening_mod, '_public_https_get', return_value=ct_json):
            ct = frontier_sources.fetch_clinical_trials(watchlist, TODAY)
        self.assertEqual(len(ct), 1)
        self.assertEqual(ct[0]['content_kind'], 'clinical_pilot')
        self.assertEqual(ct[0]['maturity_stage'], 'pilot_trial')

    def test_rubrics_grounding_retry_incremental_cache_and_v2_digest(self):
        merged = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        fake_llm = _FakeLLM(hallucinate_first=True)
        collector = lambda **kwargs: (list(merged), {})

        # 1. Dry-run commits nothing (adaptive 4-7 slots: 4 non-leaderboard features + 1 leaderboard brief).
        dry = frontier_curator.refresh_edition(self.lib, scope='daily', dry_run=True, today=TODAY, llm=fake_llm, collector=collector, direction_phrases=['抑郁语音'])
        self.assertTrue(dry['dry_run'])
        self.assertEqual(len(dry['features']), 4)
        self.assertIsNone(frontier_curator.read_frontier_view(self.lib, today=TODAY))
        # Grounding guard must have triggered retry (2 deep calls + 1 fast call).
        self.assertEqual([t for t, _ in fake_llm.calls], ['fast', 'deep', 'deep'])

        # 2. Real commit populates frontier_editions + 30-day eval cache + exposure log.
        fake_llm_2 = _FakeLLM(hallucinate_first=False)
        res = frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm_2, collector=collector, direction_phrases=['抑郁语音'])
        self.assertEqual(res['mode'], 'deepseek')
        self.assertEqual(res['features_count'], 4)
        self.assertEqual(res['news_count'], 1)

        # Verify immutable metadata backfill (spoofed URL/date from LLM must never leak).
        digest_v2 = literature_digest.read(self.lib, today=TODAY)
        self.assertEqual(digest_v2['schema_version'], 2)
        feat_ids = {f['id'] for f in digest_v2['frontier']['features']}
        news_ids = {n['id'] for n in digest_v2['frontier']['news']}
        self.assertEqual(len(feat_ids & news_ids), 0, 'features and news must have zero overlap')
        for item in digest_v2['frontier']['items']:
            self.assertNotIn('evil.invalid', item['url'])
            self.assertNotEqual(item['date'], '2099-01-01')
        # Empty direction ('neuro_speech') stays 0 rather than receiving chest CT filler.
        self.assertEqual(digest_v2['frontier']['direction_counts']['neuro_speech'], 0)

        # 3. Second daily run on identical content MUST hit 30-day eval cache with ZERO DeepSeek calls!
        fake_llm_3 = _FakeLLM()
        res2 = frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm_3, collector=collector, direction_phrases=['抑郁语音'])
        self.assertEqual(fake_llm_3.calls, [], 'Unchanged candidates must reuse 30-day eval cache with 0 LLM calls')
        self.assertGreaterEqual(res2['usage']['cache_hits'], 5)

        # 4. Rollback restores earlier edition cleanly.
        rb = frontier_curator.rollback_edition(self.lib, res['edition_id'])
        self.assertTrue(rb['ok'])
        self.assertEqual(rb['restored_from'], res['edition_id'])

    def test_exposure_decay_rotates_repeatedly_featured_items(self):
        base = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        evals = []
        for idx, raw in enumerate(base):
            ev = {
                'core_folder_id': raw['_matched_core'],
                'content_kind': raw['content_kind'],
                'maturity_stage': raw['maturity_stage'],
                'semantic_scores': {'relevance': 8.5, 'novelty': 8.0, 'learning': 8.0, 'actionability': 8.0, 'stage_clarity': 8.0},
                'editorial_title': raw['title'],
                'short_label': f'短标{idx}',
                'editorial_note': '测试导读。',
                'reason': '测试理由。',
                'eval_mode': 'deepseek',
            }
            evals.append(frontier_curator._materialize_entry(raw, ev, today=TODAY))
        day1_feats, _, _ = frontier_curator.select_edition_slots(evals, exposure_counts={}, today=TODAY)
        heavy_exposure = {day1_feats[0]['id']: 6}
        day7_feats, _, _ = frontier_curator.select_edition_slots(evals, exposure_counts=heavy_exposure, today=TODAY)
        self.assertNotEqual(day1_feats[0]['id'], day7_feats[0]['id'], '6 days of exposure must rotate the lead slot')

    def test_adaptive_4_to_7_slots_and_unique_theme_covers(self):
        dirs = ['psych', 'neuro_speech', 'representation', 'audio_llm', 'intervention', 'data_review']
        entries = []
        for idx in range(10):
            fid = dirs[idx % len(dirs)]
            kind = 'model_release' if idx in (2, 7) else ('clinical_pilot' if idx == 4 else 'paper_peer_reviewed')
            entries.append({
                'id': f'frt-{idx:020x}',
                'date': f'2026-12-{8 - (idx % 7):02d}',
                'title': f'Distinct Acoustic Speech Research Advance Topic {idx}',
                'original_title': f'Distinct Acoustic Speech Research Advance Topic {idx}',
                'core_folder_id': fid,
                'direction_id': fid,
                'content_kind': kind,
                'maturity_stage': 'production_release' if kind == 'model_release' else 'research_prototype',
                'score': 90 - idx,
                'relevance': 8.5,
                'tier': 'S' if idx < 4 else 'A',
                'brief': kind == 'model_release',
            })
        feats, news, _ = frontier_curator.select_edition_slots(entries, exposure_counts={}, today=TODAY)
        self.assertEqual(len(feats), 7, '10 high-scoring candidates must adaptively fill up to 7 carousel slides')
        self.assertEqual(len(news), 3, 'Remaining qualified items must populate 3 domain briefs')
        self.assertEqual(len({f['id'] for f in feats} & {n['id'] for n in news}), 0)
        arts = [f['art'] for f in feats]
        self.assertEqual(len(set(arts)), 7, 'All 7 slides must receive distinct theme cover slots without collision')
        self.assertTrue(all(1 <= a <= 8 for a in arts))

        # Respect explicit max_features cap (e.g. 5).
        feats5, _, _ = frontier_curator.select_edition_slots(entries, exposure_counts={}, today=TODAY, max_features=5)
        self.assertEqual(len(feats5), 5)

    def test_option_b_real_covers_parser_gate_cache_and_rejection(self):
        # 1. Binary header parsers: real WebP asset, synthetic PNG, synthetic JPEG.
        webp_path = Path(__file__).resolve().parent.parent / 'web' / 'frontier-4.webp'
        webp_info = frontier_covers.parse_image_info(webp_path.read_bytes())
        self.assertEqual(webp_info, ('.webp', 1280, 720))
        self.assertTrue(frontier_covers.passes_visual_gate(webp_info))

        png_1200x630 = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', 1200, 630) + b'\x08\x02\x00\x00\x00'
        self.assertEqual(frontier_covers.parse_image_info(png_1200x630), ('.png', 1200, 630))
        self.assertTrue(frontier_covers.passes_visual_gate(frontier_covers.parse_image_info(png_1200x630)))

        # Minimal JPEG with SOF0 marker (height=720, width=1280).
        jpg_1280x720 = b'\xff\xd8\xff\xc0' + struct.pack('>HBHHB', 11, 8, 720, 1280, 3) + b'\x00' * 16
        self.assertEqual(frontier_covers.parse_image_info(jpg_1280x720), ('.jpg', 1280, 720))
        self.assertTrue(frontier_covers.passes_visual_gate(frontier_covers.parse_image_info(jpg_1280x720)))

        # Visual quality gate rejects tiny or portrait images.
        self.assertFalse(frontier_covers.passes_visual_gate(('.png', 400, 220)))
        self.assertFalse(frontier_covers.passes_visual_gate(('.png', 600, 900)))
        self.assertFalse(frontier_covers.passes_visual_gate(('.png', 1200, 1100)))  # aspect 1.09 < 1.20

        # 2. Reject generic logos/avatars/GitHub default OG placeholders.
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://opengraph.githubassets.com/abc/org/repo'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://example.com/site-logo.png'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://example.com/diagram.svg'))
        self.assertTrue(frontier_covers._is_candidate_image_url_ok('https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/2611.27810.png'))

        # 3. OG HTML extraction + atomic local cache write + cache hit on repeat run.
        cid = 'frt-' + 'a1b2c3d4e5' * 2
        html_bytes = b'<html><head><meta property="og:image" content="https://research.google/media/hero-speech.png"></head></html>'
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if url.endswith('/post/'):
                return html_bytes
            return png_1200x630

        item = {'canonical_id': cid, 'landing_url': 'https://research.google/blog/post/'}
        with patch.object(frontier_covers.screening_mod, '_public_https_get', side_effect=fake_get):
            resolved = frontier_covers.resolve_cover(self.lib, item, dry_run=False, allow_network=True)
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved['cover_url'], f'./api/frontier-cover/{cid}')
            self.assertEqual(resolved['cover_kind'], 'source')
            self.assertEqual(len(calls), 2)

            # Cached file must be discoverable for same-origin serving.
            found = frontier_covers.existing_cover_file(self.lib, cid)
            self.assertIsNotNone(found)
            self.assertEqual(found[1], 'image/png')

            # Second resolution MUST hit local cache with zero additional network requests.
            resolved2 = frontier_covers.resolve_cover(self.lib, item, dry_run=False, allow_network=True)
            self.assertEqual(resolved2['cover_url'], f'./api/frontier-cover/{cid}')
            self.assertEqual(len(calls), 2)

    def test_cli_status_and_dry_run(self):
        merged = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        with patch.object(frontier_sources, 'collect_frontier_candidates', return_value=(merged, {})):
            code = frontier_cli.main(['--root', str(self.lib.root), 'refresh', '--scope', 'daily', '--dry-run'])
            self.assertEqual(code, 0)
            code2 = frontier_cli.main(['--root', str(self.lib.root), 'status'])
            self.assertEqual(code2, 0)


if __name__ == '__main__':
    unittest.main()
