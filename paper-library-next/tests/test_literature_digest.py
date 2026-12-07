import io
import json
import os
from datetime import date, timedelta
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from paperlib import literature_digest as digest
from paperlib.discovery_radar import DiscoveryRadar
from paperlib.library import Library
from paperlib.screening import _search_pubmed


class DigestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lib = Library(Path(temp.name) / 'papers')
        self.radar = DiscoveryRadar(self.lib)
        self.today = date(2026, 12, 7)
        self.stamp = time.time()
        self.addCleanup(digest._profiles.clear)
        digest._profiles.clear()

    def item(self, key, direction, day, score=80, **extra):
        return dict(id=key, title=key+' speech research', core_folder_id=direction, published_date=day,
                    year=2026, sources=['openalex'], score=score, tier='A', **extra)

    def test_backfill_is_atomic_idempotent_and_failures_keep_edition(self):
        with self.lib.db() as db:
            sample = self.item('old', 'psych', '2026-01-01')
            sample['sources'] = ['pubmed']
            db.execute('INSERT INTO discovery_external_pool VALUES(?,?,?,?,?,?)',
                       ('old', 'psych', 80, 'A', json.dumps(sample), self.stamp))
            db.execute('UPDATE discovery_external_meta SET refreshed_at=?,mode=?,status=?',
                       (self.stamp, 'deepseek', 'ready'))
            digest.install(db)
            digest.install(db)
            db.execute("UPDATE discovery_external_meta SET source_errors=?,error_message='failure'",
                       (json.dumps({'arxiv': 'provider error'}),))
            self.assertEqual(db.execute('SELECT count(*) FROM literature_editions').fetchone()[0], 1)
        report = digest.read(self.lib, today=self.today)
        self.assertEqual(report['team_picks'][0]['published_date'], '2026')
        self.assertEqual(report['last_attempt'], {'status':'ready','failed_sources':['arxiv'],'failed':True})
        self.assertEqual(report['failed_sources'], [])

    def test_recent_limits_quality_and_member_isolation(self):
        rows = [
            self.item('first', 'psych', '2026-12-07'), self.item('second', 'audio_llm', '2026-11-08'),
            self.item('older', 'psych', '2026-11-07', 85), self.item('year', 'psych', '2026'),
            self.item('future', 'psych', '2026-12-08', 70),
            self.item('extra', 'psych', '2026-12-05', 99, direction_only=True),
        ]
        with self.lib.db() as db:
            digest.record(db, self.stamp, 'extractive', {}, rows)
            db.execute('INSERT INTO member_external_dismissals VALUES(?,?,?)', ('A', 'first', self.stamp))
        public = digest.read(self.lib, direction='psych', today=self.today)
        self.assertEqual([i['id'] for i in public['recent']], ['first','extra'])
        self.assertEqual([i['id'] for i in public['team_picks']], ['older','second'])
        members = {'Alice': (['psych'], 'matched'), 'Bob': (['audio_llm'], 'matched')}
        with patch.object(digest, '_direction_profile', side_effect=members.get):
            a = digest.read(self.lib, subject='A', name='Alice', today=self.today)
            b = digest.read(self.lib, subject='B', name='Bob', today=self.today)
        self.assertEqual([i['id'] for i in a['recent']], ['extra'])
        self.assertEqual([i['id'] for i in b['recent']], ['second'])
        with self.assertRaises(ValueError):
            digest.read(self.lib, direction='another-member')

    def test_existing_project_membership_and_exact_name(self):
        fixture = {'observed_at': '2026-12-07', 'levels': [{'projects': [
            {'name': '抑郁语音', 'purpose': '', 'section': '', 'members': ['同学甲']},
            {'name': '音频大模型', 'purpose': '', 'section': '', 'members': ['同学乙']},
        ]}]}
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps(fixture).encode())
        with patch.dict(os.environ, {'PAPER_PROGRESS_API_BASE': 'http://127.0.0.1:8766'}), \
                patch.object(digest, 'build_opener', return_value=opener):
            self.assertEqual(digest._direction_profile('同学甲'), (['psych'], 'matched'))
            self.assertEqual(digest._direction_profile('同学乙'), (['audio_llm'], 'matched'))
            self.assertEqual(digest._direction_profile('同学'), ([], 'unmatched'))
            opener.open.assert_called_once()

    def test_unattended_tick_observes_cooldown_and_cache(self):
        self.radar.enable_auto_refresh()
        with patch.object(self.radar, 'trigger_refresh') as trigger:
            self.radar.refresh_if_due()
            trigger.assert_called_once_with(manual=False)
            with self.lib.db() as db:
                db.execute('UPDATE discovery_external_meta SET refreshed_at=?', (time.time(),))
                digest.record(db, time.time(), 'empty', {}, [])
            self.radar.refresh_if_due()
            self.assertEqual(trigger.call_count, 1)

    def test_deployed_legacy_edition_is_upgraded_once_through_normal_scheduler(self):
        with self.lib.db() as db:
            db.execute('DROP TABLE literature_editions')
            db.execute('CREATE TABLE literature_editions (refreshed_at REAL PRIMARY KEY,mode TEXT,failed_sources TEXT,items TEXT)')
            db.execute('INSERT INTO literature_editions VALUES(?,?,?,?)', (self.stamp,'deepseek','[]','[]'))
            db.execute("UPDATE discovery_external_meta SET refreshed_at=?,status='ready'", (self.stamp,))
            digest.install(db)
            self.assertTrue(digest.needs_first_refresh(db))
        def publish():
            with self.lib.db() as db:
                digest.record(db,self.stamp+1,'extractive',{},[])
                db.execute("UPDATE discovery_external_meta SET refreshed_at=?,status='ready'", (self.stamp+1,))
        self.radar.enable_auto_refresh()
        with patch.object(self.radar,'refresh_now',side_effect=publish) as job:
            self.radar.refresh_if_due()
            self.radar.wait_idle()
            self.radar.refresh_if_due()
            self.assertEqual(job.call_count,1)
        self.assertEqual(digest.read(self.lib)['retrieval_version'],digest.RETRIEVAL_VERSION)

    def test_pubmed_preserves_publication_precision(self):
        xml = b'<root>'+b''.join(('<PubmedArticle><Article><ArticleTitle>A</ArticleTitle>'
              '<Journal><JournalIssue><PubDate>'+fields+'</PubDate></JournalIssue></Journal>'
              '</Article></PubmedArticle>').encode() for fields in (
                  '<Year>2026</Year><Month>Nov</Month><Day>28</Day>', '<Year>2026</Year>'))+b'</root>'
        with patch('paperlib.screening._public_https_get', side_effect=[b'{"esearchresult":{"idlist":["1","2"]}}',xml]):
            papers = _search_pubmed(['speech'], self.today - timedelta(days=29))
        self.assertEqual([p['published_date'] for p in papers], ['2026-11-28','2026'])

    def test_speech_directions_require_modality_evidence_in_topic_or_abstract(self):
        rows = []
        for key, title, abstract in [
            ('ct','A Chest CT Foundation Model','A medical imaging model.'),
            ('gait','Parkinsonian Gait Assessment','Gait and speech may be affected. We study gait.'),
            ('valid','Speech outcomes in dysarthria',''),
            ('abstract','Multimodal Parkinson assessment','We study voice impairments among speakers.'),
        ]:
            row = self.item(key,'neuro_speech','2026-12-05')
            row.update(title=title,abstract=abstract)
            rows.append(row)
        with self.lib.db() as db:
            digest.record(db,self.stamp,'deepseek',{},rows)
        results = digest.read(self.lib,direction='neuro_speech',today=self.today)['recent']
        self.assertEqual({r['id']:r['speech_evidence']['field'] for r in results},
                         {'valid':'title','abstract':'abstract'})
