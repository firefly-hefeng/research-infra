from datetime import date
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib
from unittest.mock import patch

from paperlib import frontier_cli, frontier_columns, frontier_covers, frontier_curator, frontier_daily, frontier_push, frontier_sources, literature_digest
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
        if 'items' in payload and 'candidates' not in payload and 'frontier_items' not in payload:
            self.calls.append(('daily', len(payload.get('items') or [])))
            items = payload.get('items') or []
            return {
                'pulse_summary': '今日聚焦精神心理跨量表验证、音频大模型听评评测与开源专名转写。',
                'sharp_takes': {
                    f'D{i}': {
                        'highlight': '明确量化了跨队列或临床听评场景下的核心指标差异。',
                        'drawback': '仍需补齐多语种与跨医院设备鲁棒性验证。',
                    }
                    for i in range(1, len(items) + 1)
                },
            }
        if 'frontier_items' in payload:
            self.calls.append(('column', len(payload.get('frontier_items') or [])))
            is_retry = 'grounding_feedback' in payload
            dname = payload.get('direction_name') or '研究方向'
            f_items = payload.get('frontier_items') or []
            r_items = payload.get('representative_items') or []
            body = '本期围绕跨队列验证与方法对照展开 [F1]' + ('，并与既往代表作 [R1] 形成清晰对照。' if r_items else '。') + ' [F99]'
            if self._hallucinate_first and not is_retry:
                body = '实验在 8888 例队列取得 97.6% 精度 [F1]。'
            return {
                'headline': f'{dname}近30天深度观察：验证边界与新方法',
                'subheadline': '整合本期前沿论文与方向代表作对照',
                'short_label': dname[:8],
                'summary': f'围绕「{dname}」梳理近 30 天关键突破与既有基线差异 [F1]。',
                'tldr': [f'本期核心进展聚焦 {f_items[0]["title"][:20]} [F1]。'] if f_items else ['本期汇总。'],
                'sections': [{'heading': '核心态势与方法对照', 'body': body, 'cited_ids': ['F1', 'F99']}],
                'comparison_rows': [
                    {'ref_id': 'F1', 'focus': '临床语音评估', 'cohort_or_data': '原文未披露', 'breakthrough': '验证泛化边界', 'open_resource': '期刊原文'},
                    {'ref_id': 'F99', 'focus': '伪造条目应被拦截', 'cohort_or_data': '无', 'breakthrough': '无', 'open_resource': '无'},
                ] if f_items else [],
                'team_takeaways': ['跨院验证前先对齐量表口径与对照基线 [F1]。'],
                'frontier_notes': {'F1': {'takeaway': '验证了跨队列稳定性边界。', 'team_usage': '复用于多中心消融。', 'caveat': '原文未披露多语种表现。'}},
                'representative_notes': {'R1': {'role_statement': '本方向核心对照基线。', 'contrast_with_frontier': '本期前沿补齐了前瞻性验证。'}} if r_items else {},
            }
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

        # 1. Dry-run commits nothing (adaptive 4-7 slots + 3-4 focus domain columns).
        dry = frontier_curator.refresh_edition(self.lib, scope='daily', dry_run=True, today=TODAY, llm=fake_llm, collector=collector, direction_phrases=['抑郁语音'])
        self.assertTrue(dry['dry_run'])
        self.assertEqual(len(dry['features']), 4)
        self.assertGreaterEqual(len(dry['columns']), 3)
        self.assertLessEqual(len(dry['columns']), 4)
        self.assertIsNone(frontier_curator.read_frontier_view(self.lib, today=TODAY))
        # Grounding guard must have triggered retry on both candidate deep eval and domain columns!
        call_tiers = [t for t, _ in fake_llm.calls]
        self.assertEqual(call_tiers[:3], ['fast', 'deep', 'deep'])
        self.assertIn('column', call_tiers)
        # Hallucinated [F99] ref and hallucinated 97.6% must never survive into any column!
        for col in dry['columns']:
            self.assertNotIn('[F99]', col['sections'][0]['body'])
            self.assertNotIn('97.6%', col['sections'][0]['body'])
            self.assertTrue(all(r['ref_id'] != 'F99' for r in col['comparison_rows']))

        # 2. Real commit populates frontier_editions + 30-day eval cache + column cache + exposure log.
        fake_llm_2 = _FakeLLM(hallucinate_first=False)
        res = frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm_2, collector=collector, direction_phrases=['抑郁语音'])
        self.assertEqual(res['mode'], 'deepseek')
        self.assertEqual(res['features_count'], 4)
        self.assertEqual(res['news_count'], 1)
        self.assertGreaterEqual(res['columns_count'], 3)
        self.assertGreaterEqual(res['representatives_count'], 1)

        # Verify immutable metadata backfill (spoofed URL/date from LLM must never leak) and v3 digest contract.
        digest_v3 = literature_digest.read(self.lib, today=TODAY)
        self.assertEqual(digest_v3['schema_version'], 3)
        self.assertEqual(len(digest_v3['frontier']['columns']), res['columns_count'])
        self.assertGreaterEqual(len(digest_v3['frontier']['representatives']), 1)
        feat_ids = {f['id'] for f in digest_v3['frontier']['features']}
        news_ids = {n['id'] for n in digest_v3['frontier']['news']}
        self.assertEqual(len(feat_ids & news_ids), 0, 'features and news must have zero overlap')
        for item in digest_v3['frontier']['items']:
            self.assertNotIn('evil.invalid', item['url'])
            self.assertNotEqual(item['date'], '2099-01-01')
        # Empty direction ('neuro_speech') stays 0 rather than receiving chest CT filler.
        self.assertEqual(digest_v3['frontier']['direction_counts']['neuro_speech'], 0)

        # 3. Second daily run on identical content MUST hit BOTH candidate eval cache AND column bundle cache!
        # Only the lightweight daily briefing summary pass (1 call) may run for the daily scope.
        fake_llm_3 = _FakeLLM()
        res2 = frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm_3, collector=collector, direction_phrases=['抑郁语音'])
        self.assertEqual([t for t, _ in fake_llm_3.calls if t != 'daily'], [], 'Unchanged candidates and column bundles must hit SQLite cache with 0 fast/deep/column LLM calls')
        self.assertGreaterEqual(res2['usage']['cache_hits'], 5)
        self.assertEqual(res2['usage']['columns_cache_hits'], res['columns_count'])
        self.assertEqual(res2['usage']['columns_generated'], 0)
        self.assertIsNotNone(digest_v3['frontier']['daily_briefing'])
        self.assertEqual(len(digest_v3['frontier']['daily_archive']), 1)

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

        # 2. Reject generic logos/avatars, GitHub default OG, AND HF title-page/model text thumbnails!
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://opengraph.githubassets.com/abc/org/repo'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://example.com/site-logo.png'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://example.com/diagram.svg'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://cdn-thumbnails.huggingface.co/social-thumbnails/papers/2611.27810.png'))
        self.assertFalse(frontier_covers._is_candidate_image_url_ok('https://cdn-thumbnails.huggingface.co/social-thumbnails/models/FunAudioLLM/SenseVoiceSmall.png'))
        self.assertTrue(frontier_covers._is_candidate_image_url_ok('https://research.google/media/hero-speech.png'))

        def _make_png(w, h, fn):
            rows = bytearray()
            for y in range(h):
                rows.append(0)
                for x in range(w):
                    rows.extend(fn(x, y))
            def _chunk(t, d):
                return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
            ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
            return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) + _chunk(b'IDAT', zlib.compress(bytes(rows))) + _chunk(b'IEND', b'')

        # Real colorful multi-module architecture diagram PNG (should PASS Good Main Figure gate!).
        diagram_png = _make_png(640, 380, lambda x, y: (
            (55, 130, 220) if (40 <= x <= 200 and 60 <= y <= 200)
            else (235, 165, 50) if (240 <= x <= 420 and 80 <= y <= 240)
            else (60, 175, 120) if (450 <= x <= 600 and 100 <= y <= 280)
            else (255, 255, 255)
        ))
        # Real monochrome B&W paper first-page title text screenshot PNG (MUST be REJECTED!).
        bw_title_png = _make_png(640, 380, lambda x, y: (
            (28, 28, 28) if (y % 22 in range(6, 12) and 60 <= x <= 580 and (x // 8) % 3 != 0)
            else (255, 255, 255)
        ))
        self.assertIsNotNone(frontier_covers.evaluate_paper_figure(diagram_png, ('.png', 640, 380), caption='Figure 1: System overview'))
        self.assertIsNone(frontier_covers.evaluate_paper_figure(bw_title_png, ('.png', 640, 380), caption='Figure 1: overview'))
        self.assertIsNone(frontier_covers.evaluate_paper_figure(diagram_png, ('.png', 640, 380), caption='Table 1: Ablation results'))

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
            self.assertTrue(resolved['cover_url'].startswith('./api/frontier-cover/frt-'))
            self.assertEqual(resolved['cover_kind'], 'source')
            self.assertEqual(len(calls), 2)

            # Cached file must be discoverable for same-origin serving.
            cached_cid = resolved['cover_url'].rsplit('/', 1)[-1]
            found = frontier_covers.existing_cover_file(self.lib, cached_cid)
            self.assertIsNotNone(found)
            self.assertEqual(found[1], 'image/png')

            # Second resolution MUST hit local cache with zero additional network requests.
            resolved2 = frontier_covers.resolve_cover(self.lib, item, dry_run=False, allow_network=True)
            self.assertEqual(resolved2['cover_url'], resolved['cover_url'])
            self.assertEqual(len(calls), 2)

        # 4. Wikimedia Commons open-license domain cover is opt-in (off by default to prefer bespoke iconic covers).
        wiki_json = json.dumps({
            'query': {'pages': {'1': {'imageinfo': [{
                'mime': 'image/png',
                'thumbwidth': 1200,
                'thumbheight': 630,
                'thumburl': 'https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Acoustic_wave.png/1280px-Acoustic_wave.png',
                'extmetadata': {
                    'LicenseShortName': {'value': 'CC BY-SA 4.0'},
                    'Artist': {'value': '<b>Lab Author</b>'},
                },
            }]}}}
        }).encode()

        def fake_wiki(url, **kwargs):
            return wiki_json if 'commons.wikimedia.org' in url else png_1200x630

        with patch.object(frontier_covers.screening_mod, '_public_https_get', side_effect=fake_wiki):
            # Default: returns None so caller uses bespoke studio iconic cover (frontier-1..8.webp).
            self.assertIsNone(frontier_covers.resolve_column_cover(self.lib, 'psych', [], dry_run=False, allow_network=True))
            with patch.dict(os.environ, {'PAPER_FRONTIER_WIKI_COVERS': '1'}):
                w_res = frontier_covers.resolve_column_cover(self.lib, 'psych', [], dry_run=False, allow_network=True)
                self.assertIsNotNone(w_res)
                self.assertEqual(w_res['cover_kind'], 'wiki')
                self.assertIn('Wikimedia Commons', w_res['cover_credit'])
                self.assertIn('Lab Author', w_res['cover_credit'])
                self.assertNotIn('<b>', w_res['cover_credit'])

        # 5. arXiv HTML Figure 1 extraction: skips B&W text figure, picks colorful diagram & caches locally.
        arxiv_html = (
            b'<html><body>'
            b'<figure><img src="bw_text.png"><figcaption>Figure 1: Plain text example.</figcaption></figure>'
            b'<figure><img src="fig1_arch.png"><figcaption>Figure 2: Overall architecture of SLP-Bench acoustic alignment.</figcaption></figure>'
            b'</body></html>'
        )

        def fake_arxiv(url, **kwargs):
            if url.rstrip('/').endswith('/2611.27810'):
                return arxiv_html
            return bw_title_png if 'bw_text' in url else diagram_png

        arxiv_item = {'canonical_id': cid, 'landing_url': 'https://arxiv.org/abs/2611.27810', 'external_id': 'arxiv:2611.27810'}
        with patch.object(frontier_covers.screening_mod, '_public_https_get', side_effect=fake_arxiv):
            fig = frontier_covers.extract_arxiv_figure1(self.lib, arxiv_item, dry_run=False, allow_network=True)
            self.assertIsNotNone(fig)
            self.assertEqual(fig['cover_kind'], 'arxiv_figure')
            self.assertIn('arXiv:2611.27810', fig['cover_credit'])
            self.assertIn('SLP-Bench', fig['cover_caption'])
            self.assertTrue(fig['cover_url'].startswith('./api/frontier-cover/frt-'))

    def test_prefix_reader_arxiv_relative_paths_and_pdf_figure_extractor(self):
        # 1. arXiv relative path resolution handles both '<id>v1/fig.png' (no double-ID!) and plain 'fig.png'.
        self.assertEqual(
            frontier_covers._resolve_arxiv_img_url(
                'https://arxiv.org/html/2505.16420', '', '2505.16420', '2505.16420v1/zspec_vs_zphot.png',
            ),
            'https://arxiv.org/html/2505.16420v1/zspec_vs_zphot.png',
        )
        self.assertEqual(
            frontier_covers._resolve_arxiv_img_url(
                'https://arxiv.org/html/2407.04051', '', '2407.04051', '2407.04051v3/img/overview-funaudiollm.png',
            ),
            'https://arxiv.org/html/2407.04051v3/img/overview-funaudiollm.png',
        )
        self.assertEqual(
            frontier_covers._resolve_arxiv_img_url(
                'https://arxiv.org/html/2611.27810', '', '2611.27810', 'fig1_arch.png',
            ),
            'https://arxiv.org/html/2611.27810/fig1_arch.png',
        )

        # 2. Paper figure visual gate allows near-square diagrams (1235x1106) while rejecting ultra-thin strips (1600x424).
        self.assertTrue(frontier_covers.passes_visual_gate(('.png', 1235, 1106), allow_paper_figure=True))
        self.assertFalse(frontier_covers.passes_visual_gate(('.png', 1600, 424), allow_paper_figure=True))
        self.assertFalse(frontier_covers.passes_visual_gate(('.png', 1235, 1106), allow_paper_figure=False))

        # 3. _public_https_prefix truncates >400 KB HTML cleanly WITHOUT raising ValueError('外部检索响应体过大').
        big_html = b'<html><head><meta property="og:image" content="https://research.google/img/card.png"></head>' + (b'x' * 450_000) + b'</html>'

        class _FakeResp:
            def __init__(self, data, url):
                self._data = data
                self._url = url
            def read(self, n=-1):
                return self._data[:n] if n and n > 0 else self._data
            def geturl(self):
                return self._url
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        class _FakeOpener:
            def open(self, req, timeout=8):
                return _FakeResp(big_html, req.full_url)

        with patch.object(frontier_covers.screening_mod, '_validate_public_https', side_effect=lambda u: u), \
             patch.object(frontier_covers.urllib.request, 'build_opener', return_value=_FakeOpener()):
            raw_prefix, final_url = frontier_covers._public_https_prefix('https://research.google/blog/speech-post/', max_bytes=200_000)
            self.assertEqual(len(raw_prefix), 200_000)
            self.assertEqual(final_url, 'https://research.google/blog/speech-post/')
            og = frontier_covers.extract_og_image_url('https://research.google/blog/speech-post/')
            self.assertEqual(og, 'https://research.google/img/card.png')
            # huggingface.co is deliberately excluded so text-card social thumbnails never leak in.
            self.assertEqual(frontier_covers.extract_og_image_url('https://huggingface.co/FunAudioLLM/SenseVoiceSmall'), '')

        # 4. Poppler PDF figure extraction: real colorful diagram passes; B&W title page or no-Figure-1 returns None!
        def _make_png(w, h, fn):
            rows = bytearray()
            for y in range(h):
                rows.append(0)
                for x in range(w):
                    rows.extend(fn(x, y))
            def _chunk(t, d):
                return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
            ihdr = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
            return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) + _chunk(b'IDAT', zlib.compress(bytes(rows))) + _chunk(b'IEND', b'')

        # Make a valid colorful PNG >= 8 KB so pdfimages size + pixel quality gate both exercise realistically.
        colorful_png = _make_png(680, 420, lambda x, y: (
            ((x * 3 + y) % 210, 120 + (y % 90), 210 - (x % 90)) if (50 <= x <= 630 and 40 <= y <= 380)
            else (255, 255, 255)
        ))
        self.assertGreaterEqual(len(colorful_png), 8_000)
        fake_pdf = b'%PDF-1.4\n%fake-pdf-content\n'

        def fake_run_pdfimages(cmd, **kwargs):
            out_prefix = Path(cmd[-1])
            out_prefix.with_name('img-000.png').write_bytes(colorful_png)
            return type('P', (), {'returncode': 0, 'stdout': b''})()

        item_a = {'canonical_id': 'frt-' + '11' * 10, 'url': 'https://arxiv.org/abs/2612.11111'}
        with patch.object(frontier_covers.shutil, 'which', side_effect=lambda name: f'/usr/bin/{name}'), \
             patch.object(frontier_covers.screening_mod, '_public_https_get', return_value=fake_pdf) as mock_get, \
             patch.object(frontier_covers.subprocess, 'run', side_effect=fake_run_pdfimages):
            res_a = frontier_covers.extract_pdf_figure_or_preview(self.lib, item_a, dry_run=False, allow_network=True)
            self.assertIsNotNone(res_a)
            self.assertEqual(res_a['cover_kind'], 'pdf_figure')
            self.assertTrue(res_a['cover_url'].startswith('./api/frontier-cover/frt-'))
            # Repeat call hits local cover cache with zero extra downloads!
            res_a2 = frontier_covers.extract_pdf_figure_or_preview(self.lib, item_a, dry_run=False, allow_network=True)
            self.assertEqual(res_a2['cover_url'], res_a['cover_url'])
            self.assertEqual(mock_get.call_count, 1)

        bbox_xml = (
            b'<html xmlns="http://www.w3.org/1999/xhtml"><body><doc>'
            b'<page width="612.0" height="792.0">'
            b'<word xMin="72" yMin="360" xMax="105" yMax="372">Figure</word>'
            b'<word xMin="110" yMin="360" xMax="120" yMax="372">1:</word>'
            b'</page></doc></body></html>'
        )

        def fake_run_pdftoppm(cmd, **kwargs):
            bin_name = Path(cmd[0]).name
            if bin_name == 'pdfimages':
                return type('P', (), {'returncode': 0, 'stdout': b''})()
            if bin_name == 'pdftotext':
                return type('P', (), {'returncode': 0, 'stdout': bbox_xml})()
            if bin_name == 'pdftoppm':
                Path(cmd[-1] + '.png').write_bytes(colorful_png)
                return type('P', (), {'returncode': 0, 'stdout': b''})()
            return type('P', (), {'returncode': 1, 'stdout': b''})()

        item_b = {'canonical_id': 'frt-' + '22' * 10, 'oa_pdf_url': 'https://arxiv.org/pdf/2612.22222.pdf'}
        with patch.object(frontier_covers.shutil, 'which', side_effect=lambda name: f'/usr/bin/{name}'), \
             patch.object(frontier_covers.screening_mod, '_public_https_get', return_value=fake_pdf), \
             patch.object(frontier_covers.subprocess, 'run', side_effect=fake_run_pdftoppm):
            res_b = frontier_covers.extract_pdf_figure_or_preview(self.lib, item_b, dry_run=False, allow_network=True)
            self.assertIsNotNone(res_b)
            self.assertEqual(res_b['cover_kind'], 'pdf_fig1')
            self.assertIn('Figure 1', res_b['cover_credit'])

        # When PDF has NO raster figures and NO Figure 1 caption, MUST return None (never page-1 title screenshot!).
        def fake_run_no_fig(cmd, **kwargs):
            return type('P', (), {'returncode': 0, 'stdout': b'<html xmlns="http://www.w3.org/1999/xhtml"><body/></html>'})()

        item_c = {'canonical_id': 'frt-' + '33' * 10, 'oa_pdf_url': 'https://arxiv.org/pdf/2612.33333.pdf'}
        with patch.object(frontier_covers.shutil, 'which', side_effect=lambda name: f'/usr/bin/{name}'), \
             patch.object(frontier_covers.screening_mod, '_public_https_get', return_value=fake_pdf), \
             patch.object(frontier_covers.subprocess, 'run', side_effect=fake_run_no_fig):
            self.assertIsNone(frontier_covers.extract_pdf_figure_or_preview(self.lib, item_c, dry_run=False, allow_network=True))

    def test_frontier_deep_reading_reuses_lens_reader_and_library_cache(self):
        from paperlib.lens_reader import LensReader

        merged = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        collector = lambda **kwargs: (list(merged), {})
        fake_llm = _FakeLLM(hallucinate_first=False)
        frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm, collector=collector)

        view = frontier_curator.read_frontier_view(self.lib, today=TODAY)
        arxiv_entry = next(i for i in view['items'] if 'arxiv.org' in (i.get('url') or ''))
        jmir_entry = next(i for i in view['items'] if 'jmir.org' in (i.get('url') or ''))

        reader = LensReader(self.lib)
        reader.model.configured = True
        reader.model.name = 'deepseek-v4-pro'
        reader.model.cache_key = 'deepseek-v4-pro\x1ftest'
        md_calls = []

        def fake_ask_markdown(instruction, user_text, reading=True):
            md_calls.append((instruction, user_text))
            return '> **一句话核心洞见**：测试精读结论。\n\n## 1. 论文要解决什么任务与痛点？\n测试完整输出 (p.1)。'

        # 1. External arXiv paper -> downloads open PDF, runs FULL_PAPER_READING_PROMPT, persists permanent cache.
        with patch.object(reader.model, 'ask_markdown', side_effect=fake_ask_markdown), \
             patch.object(frontier_covers.screening_mod, '_public_https_get', return_value=b'%PDF-1.4\nbody'), \
             patch('paperlib.lens_reader._extract_pdf_bytes_text', return_value='Page one acoustic speech methods.\fPage two results.'):
            avail = reader.read_frontier(arxiv_entry['id'], generate=False)
            self.assertEqual(avail['status'], 'available')
            queued = reader.read_frontier(arxiv_entry['id'], generate=True)
            self.assertEqual(queued['status'], 'queued')
            reader.wait_idle(timeout=5)
            ready = reader.read_frontier(arxiv_entry['id'], generate=False)
            self.assertEqual(ready['status'], 'ready')
            self.assertTrue(ready['cached'])
            self.assertEqual(ready['source_mode'], 'open_pdf')
            self.assertEqual(ready['total_pages'], 2)
            self.assertIn('测试精读结论', ready['markdown'])
            self.assertEqual(len(md_calls), 1)
            # Repeat open hits permanent cache with zero extra LLM calls.
            ready2 = reader.read_frontier(arxiv_entry['id'], generate=False)
            self.assertEqual(ready2['status'], 'ready')
            self.assertEqual(len(md_calls), 1)

        # 2. Paywalled journal item with no open PDF -> honest abstract_only fallback with anti-hallucination addendum.
        with patch.object(reader.model, 'ask_markdown', side_effect=fake_ask_markdown):
            reader.read_frontier(jmir_entry['id'], generate=True)
            reader.wait_idle(timeout=5)
            jmir_res = reader.read_frontier(jmir_entry['id'], generate=False)
            self.assertEqual(jmir_res['status'], 'ready')
            self.assertEqual(jmir_res['source_mode'], 'abstract_only')
            self.assertEqual(jmir_res['coverage'], 'abstract_only')
            self.assertIn('公开摘要未披露', md_calls[-1][0])

        # 3. Item whose DOI matches an in-library paper with PDF -> directly reuses paper_deep_readings cache!
        local_pid = 'e' * 64
        pdf_file = self.lib.root / 'inbox' / 'jmir_local.pdf'
        pdf_file.parent.mkdir(parents=True, exist_ok=True)
        pdf_file.write_bytes(b'%PDF-1.4\nlocal paper bytes')
        card = {'title': jmir_entry['original_title'], 'doi': jmir_entry['doi'], 'year': 2026}
        with self.lib.db() as db:
            db.execute(
                "INSERT INTO papers(id,filename,source,pdf,status,card,error,created,updated,notes,favorite) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (local_pid, 'jmir_local.pdf', 'inbox/jmir_local.pdf', '', 'ready', json.dumps(card, ensure_ascii=False),
                 None, '2026-12-01T10:00:00+08:00', '2026-12-01T10:00:00+08:00', '', 0),
            )
            db.execute(
                "INSERT INTO paper_deep_readings(paper_id, edition, model, status, stage, result, updated_at) "
                "VALUES(?,?,?,'ready','',?,?)",
                (local_pid, 'ed1', reader.model.cache_key, json.dumps({'markdown': '## 1. 复用馆内\n馆内已缓存全文精读。', 'total_pages': 14}), 1700000000.0),
            )
        reused = reader.read_frontier(jmir_entry['id'], generate=False)
        self.assertEqual(reused['status'], 'ready')
        self.assertEqual(reused['matched_paper_id'], local_pid)
        self.assertEqual(reused['total_pages'], 14)
        self.assertIn('馆内已缓存全文精读', reused['markdown'])

    def test_daily_briefing_gate_resource_probing_atom_feed_and_optional_feishu_push(self):
        merged = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        collector = lambda **kwargs: (list(merged), {})
        fake_llm = _FakeLLM(hallucinate_first=False)
        res = frontier_curator.refresh_edition(self.lib, scope='daily', today=TODAY, llm=fake_llm, collector=collector, direction_phrases=['抑郁语音'])
        self.assertGreaterEqual(res['daily_entries_count'], 4)

        # 1. Verify daily briefing archive & reading tiers.
        briefing, archive = frontier_daily.read_daily_briefing(self.lib, day=TODAY.isoformat())
        self.assertIsNotNone(briefing)
        self.assertEqual(briefing['day'], TODAY.isoformat())
        self.assertEqual(briefing['issue_no'], 1)
        self.assertEqual(len(archive), 1)
        tc = briefing['tier_counts']
        self.assertEqual(tc['must_read'] + tc['focus'] + tc['skim'], len(briefing['leaderboard']))
        self.assertIsNotNone(briefing['spotlight'])
        self.assertTrue(briefing['spotlight']['highlight'])
        self.assertTrue(briefing['spotlight']['drawback'])

        # 2. Pre-publish gate catches mismatched counts & unsafe cover URLs.
        bad_gate = frontier_daily.verify_edition_gate(
            [{'id': 'c1', 'headline': 'ok', 'cover_url': 'https://evil.example/a.png', 'sections': []}],
            {**briefing, 'tier_counts': {'must_read': 99, 'focus': 0, 'skim': 0}},
            [],
            [],
        )
        self.assertFalse(bad_gate['ok'])
        self.assertGreaterEqual(len(bad_gate['errors']), 2)

        # 3. Resource prober only badges verified reachable links & caches probe results.
        probe_calls = []

        def fake_probe(url, timeout=4):
            probe_calls.append(url)
            return ('ok-repo' in url, 200 if 'ok-repo' in url else 404)

        sample_items = [
            {'id': 'x1', 'url': 'https://arxiv.org/abs/2612.00001', 'corroborated_by': ['arxiv']},
            {'id': 'x2', 'url': 'https://arxiv.org/abs/2612.00002', 'corroborated_by': ['arxiv']},
        ]
        raws = {
            'x1': {'abstract': 'Code at https://github.com/soniclab/ok-repo and demo https://huggingface.co/spaces/sonic/ok-repo'},
            'x2': {'abstract': 'Broken code at https://github.com/soniclab/dead-404'},
        }
        with patch.object(frontier_daily, '_probe_public_https_url', side_effect=fake_probe):
            probed = frontier_daily.probe_verified_resources(self.lib, sample_items, raw_by_id=raws, allow_network=True)
            self.assertEqual(probed[0]['resource_badges'], ['code', 'demo'])
            self.assertEqual(probed[1]['resource_badges'], [])
            first_count = len(probe_calls)
            # Second call MUST hit SQLite probe cache with 0 new probes.
            probed2 = frontier_daily.probe_verified_resources(self.lib, sample_items, raw_by_id=raws, allow_network=True)
            self.assertEqual(len(probe_calls), first_count)
            self.assertEqual(probed2[0]['resource_badges'], ['code', 'demo'])

        # 4. Standard Atom 1.0 RSS feeds (all / columns / daily / direction).
        xml_all = frontier_daily.render_atom_feed(self.lib, public_origin='https://rmp.wuwangwo.top', scope='all')
        self.assertIn('<feed xmlns="http://www.w3.org/2005/Atom"', xml_all)
        self.assertIn('每日声学研究简报', xml_all)
        xml_cols = frontier_daily.render_atom_feed(self.lib, scope='columns', direction='psych')
        self.assertIn('精神心理与情感计算', xml_cols)

        # 5. Optional Feishu push: silent skip when unconfigured, dry-run card preview, strict host validation.
        skipped = frontier_push.push_feishu_digest(self.lib, webhook_url='')
        self.assertTrue(skipped['skipped'])
        dry_push = frontier_push.push_feishu_digest(self.lib, dry_run=True)
        self.assertTrue(dry_push['ok'])
        self.assertEqual(dry_push['payload']['msg_type'], 'interactive')
        with self.assertRaises(ValueError):
            frontier_push._validate_feishu_webhook('https://evil.example/open-apis/bot/v2/hook/abc')

    def test_dual_source_representative_pool_merges_local_starred_and_external_classics(self):
        # Seed a real local starred + deep-read paper in SQLite alongside external high-cited classics.
        local_pid = 'b' * 64
        card = {
            'title': 'Depression Speech Biomarkers: Multi-Center Meta-Analysis',
            'authors': ['Li Wei', 'Chen Ming'],
            'year': 2024,
            'category': '精神心理与情感计算',
            'doi': '10.1000/meta.dep.2024',
            'summary': '系统综述多中心抑郁语音声学标志物与量表混杂控制范式。',
            'tags': ['抑郁语音', '元分析'],
        }
        with self.lib.db() as db:
            db.execute(
                "INSERT INTO papers(id,filename,source,pdf,status,card,error,created,updated,notes,favorite) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (local_pid, 'meta.pdf', 'inbox/meta.pdf', '', 'ready', json.dumps(card, ensure_ascii=False),
                 None, '2026-11-01T10:00:00+08:00', '2026-11-01T10:00:00+08:00', '', 0),
            )
            db.executescript("""
                CREATE TABLE IF NOT EXISTS paper_stars(paper_id TEXT, member_subject TEXT, member_name TEXT, note TEXT, first_starred_at REAL, active INTEGER);
                CREATE TABLE IF NOT EXISTS paper_categories(paper_id TEXT, category_id TEXT, is_primary INTEGER, source TEXT, status TEXT);
                CREATE TABLE IF NOT EXISTS paper_deep_readings(paper_id TEXT, edition TEXT, model TEXT, status TEXT);
            """)
            db.execute("INSERT INTO paper_categories VALUES(?,?,?,?,?)", (local_pid, 'psych', 1, 'auto', 'active'))
            db.execute("INSERT INTO paper_stars VALUES(?,?,?,?,?,1)", (local_pid, 'u1', '张三', '必读基线', 1700000000.0))
            db.execute("INSERT INTO paper_stars VALUES(?,?,?,?,?,1)", (local_pid, 'u2', '李四', '推荐', 1700000100.0))
            db.execute("INSERT INTO paper_deep_readings VALUES(?,?,?,?)", (local_pid, 'v1', 'deepseek-v4-pro', 'ready'))

        external_picks = [
            # Duplicate DOI of local paper — MUST dedupe in favor of in_library=True!
            {'id': 'ext-dup', 'core_folder_id': 'psych', 'title': 'Depression Speech Biomarkers: Multi-Center Meta-Analysis',
             'doi': '10.1000/meta.dep.2024', 'year': 2024, 'cited_by_count': 120, 'url': 'https://doi.org/10.1000/meta.dep.2024', 'score': 86, 'tier': 'S'},
            # High-cited external classic in audio_llm
            {'id': 'ext-salmonn', 'core_folder_id': 'audio_llm', 'title': 'SALMONN: Towards Generic Hearing Abilities for Large Language Models',
             'year': 2024, 'cited_by_count': 380, 'venue': 'ICLR 2024', 'url': 'https://openreview.net/forum?id=14rn7HpKVk', 'score': 88, 'tier': 'S'},
        ]
        reps = frontier_columns.build_representative_pool(self.lib, external_picks=external_picks, today=TODAY)
        psych_reps = [r for r in reps if r['core_folder_id'] == 'psych']
        self.assertEqual(len(psych_reps), 1, 'Duplicate DOI must collapse in favor of in-library representative')
        self.assertTrue(psych_reps[0]['in_library'])
        self.assertEqual(psych_reps[0]['paper_id'], local_pid)
        self.assertIn('团队高星入库', psych_reps[0]['rep_basis'])
        self.assertEqual(psych_reps[0]['literature_role'], 'representative')

        audio_reps = [r for r in reps if r['core_folder_id'] == 'audio_llm']
        self.assertEqual(len(audio_reps), 1)
        self.assertFalse(audio_reps[0]['in_library'])
        self.assertIn('高被引奠基 · 380引', audio_reps[0]['rep_basis'])

    def test_cli_status_and_dry_run(self):
        merged = frontier_sources.merge_and_canonicalize([_sample_candidates()], today=TODAY)
        with patch.object(frontier_sources, 'collect_frontier_candidates', return_value=(merged, {})):
            code = frontier_cli.main(['--root', str(self.lib.root), 'refresh', '--scope', 'daily', '--dry-run'])
            self.assertEqual(code, 0)
            code2 = frontier_cli.main(['--root', str(self.lib.root), 'status'])
            self.assertEqual(code2, 0)


if __name__ == '__main__':
    unittest.main()
