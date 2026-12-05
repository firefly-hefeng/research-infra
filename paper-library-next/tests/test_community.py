"""Behavior of published folders, personal state, core-vs-custom isolation and dynamic hot tags."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import patch

from paperlib.community import CORE, Community, _DIRECTION_CACHE
from paperlib.library import Library


class CommunityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = Library(directory.name)
        self.store = Community(self.library)
        self.p = 'a' * 64
        self.q = 'b' * 64
        self.created = 1800000000
        for pid, category, title, kw in [
            (self.p, '临床验证与纵向追踪', '帕金森纵向队列', ['帕金森', '步态与构音']),
            (self.q, '未知方向', '新的题录', []),
        ]:
            stamp = datetime.fromtimestamp(self.created, timezone.utc).isoformat()
            with self.library.db() as db:
                db.execute('INSERT INTO papers(id,filename,source,status,created,updated) VALUES(?,?,?,?,?,?)',
                           (pid, title+'.pdf', pid, 'bibliography', stamp, stamp))
                meta = {'category': category, 'title': title, 'summary': '纵向样本研究', 'tags': [category, *kw]}
                db.execute('INSERT INTO bibliographic_imports VALUES(?,?,?,?,?)', (pid, 'local', json.dumps(meta), pid, stamp))
        self.no_model = patch.object(self.store, '_model', return_value=None)
        self.model = self.no_model.start()
        self.addCleanup(self.no_model.stop)

    def action(self, action, who='a', **kwargs):
        return self.store.dispatch(action, kwargs, who, who.upper())

    def folder(self):
        return self.action('folder', name='帕金森队列', scope_rule='收录帕金森队列文献', lens_type='neuro_speech')['id']

    def item(self, who='a', pid=None):
        return self.store.snapshot(who)['papers'][pid or self.p]

    def restrict(self, pid):
        with self.library.db() as db:
            meta = json.loads(db.execute('SELECT metadata FROM bibliographic_imports WHERE paper_id=?',
                                         (pid,)).fetchone()[0])
            meta['fulltext_policy'] = 'restricted'
            db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?', (json.dumps(meta), pid))

    def test_legacy_and_editable_folders(self):
        folders = self.store.snapshot('a')['folders']
        self.assertEqual(len(folders), 6)
        self.assertEqual([f['id'] for f in folders], list(CORE))
        self.assertTrue(all(len(f['reading_questions']) == 2 for f in folders))
        self.assertEqual(self.item()['folders'][0]['id'], 'neuro_speech')
        self.assertEqual(self.item()['legacy_tags'], ['临床验证与纵向追踪'])
        self.assertFalse(self.item(pid=self.q)['folders'])
        key = self.folder()
        self.assertEqual(key, self.folder())
        auto_topic = self.action('folder', name='自然对话抑郁', scope_rule='关注自然访谈抑郁特征', lens_type='auto', reading_questions=[])['id']
        self.assertTrue(auto_topic.startswith('topic-'))
        for who, fid in [('b', key), ('a', 'neuro_speech')]:
            with self.assertRaises(ValueError):
                self.action('folder', who, id=fid, name='改名', scope_rule='收录随访队列')
        self.action('folder', id=key, name='改名', scope_rule='收录随访队列', lens_type='neuro_speech')
        self.assertIn('改名', [f['name'] for f in self.store.snapshot('a')['folders']])
        self.action('backfill', folder_id=key, paper_ids=[self.p])
        self.assertEqual([(x['id'], x['primary']) for x in self.item()['folders']], [('neuro_speech', True), (key, False)])
        self.action('archive', folder_id=key)
        self.action('archive', folder_id=key)
        self.assertEqual([x['id'] for x in self.item()['folders']], ['neuro_speech'])

    def test_approval_limits_and_rejection(self):
        key = self.folder()
        candidate = self.action('candidates', folder_id=key)['candidates'][0]
        self.assertEqual(candidate['paper_id'], self.p)
        self.assertIsNone(candidate['confidence'])
        self.assertFalse(candidate['selected'])
        self.assertEqual(self.action('backfill', folder_id=key, paper_ids=[self.p,self.q])['added'], 1)
        self.action('assign', paper_id=self.p, folder_ids=['neuro_speech', 'psych', 'data_review'])
        self.assertEqual(self.action('backfill', folder_id=key, paper_ids=[self.p])['added'], 0)
        key2 = self.action('folder', name='第二个自建专题', scope_rule='收录帕金森研究', lens_type='auto')['id']
        self.assertEqual(self.action('backfill', folder_id=key2, paper_ids=[self.p])['added'], 1)
        with self.assertRaises(ValueError):
            self.action('assign', paper_id=self.p, folder_ids=['neuro_speech', 'psych', 'representation', 'data_review'])
        self.action('assign', paper_id=self.p, folder_ids=[key, 'neuro_speech'])
        self.assertEqual(self.item()['folders'][0]['id'], key)
        self.action('archive', folder_id=key)
        self.assertEqual(self.item()['folders'][0]['id'], 'neuro_speech')

    def test_atomic_backfill_and_privacy(self):
        key = self.folder()
        with self.assertRaises(ValueError):
            self.action('backfill', folder_id=key, paper_ids=[self.p, 'missing'])
        self.assertEqual(len(self.item()['folders']), 1)
        self.action('tags', paper_id=self.p, tags=['待精读', '待精读', '组会'])
        self.assertEqual(self.item()['tags'], ['待精读', '组会'])
        self.assertFalse(self.item('b')['tags'])
        self.assertFalse(self.item('')['tags'])
        with self.assertRaises(ValueError):
            self.action('star', '', paper_id=self.p, active=True)

    def test_star_decay_retries_and_concurrent_people(self):
        with patch('paperlib.community.time.time', return_value=self.created):
            with ThreadPoolExecutor(5) as pool:
                list(pool.map(lambda who: self.action('star', who, paper_id=self.p, active=True, note='读摘要'), ['a','a','b','a','b']))
            self.assertAlmostEqual(self.item()['score'], 2.45)
            self.assertEqual(self.item()['stars'], 2)
        with patch('paperlib.community.time.time', return_value=self.created + 144*3600):
            self.action('star', paper_id=self.p, active=False)
            self.action('star', paper_id=self.p, active=True, note='读结果')
            self.assertAlmostEqual(self.item()['score'], 1.0)
            self.assertEqual(self.item()['note'], '读结果')
            self.assertEqual(self.item('b')['note'], '读摘要')
        with self.assertRaises(ValueError):
            self.action('star', paper_id=self.p, active=True, note='a'*141)

    def test_forecast_uses_age_of_each_active_vote_without_member_identity(self):
        with patch('paperlib.community.time.time', return_value=self.created):
            self.action('star', 'first', paper_id=self.p, active=True)
            self.action('star', 'withdrawn', paper_id=self.p, active=True)
        with patch('paperlib.community.time.time', return_value=self.created + 4 * 86400):
            self.action('star', 'second', paper_id=self.p, active=True)
            self.action('star', 'withdrawn', paper_id=self.p, active=False)
            self.action('tags', 'second', paper_id=self.p, tags=['我的笔记'])
            item = self.item('other')
        self.assertEqual(item['created_age_days'], 4)
        self.assertEqual(sorted(item['star_ages_days']), [0, 4])
        self.assertAlmostEqual(item['score'], 1 + 2 ** (-1/3))
        self.assertEqual(item['tags'], [])
        self.assertNotIn('second', json.dumps(item))

    def test_home_ranks_active_team_votes_and_falls_back_to_real_import_dates(self):
        day = 86400
        newer = datetime.fromtimestamp(self.created + day, timezone.utc).isoformat()
        with self.library.db() as db:
            db.execute("UPDATE papers SET created=? WHERE id=?", (newer, self.q))
            db.execute("UPDATE papers SET notes='私人笔记' WHERE id=?", (self.p,))
            for key in ('d', 'e', 'f'):
                db.execute('INSERT INTO papers(id,filename,source,status,created,updated,card) VALUES(?,?,?,?,?,?,?)',
                           (key*64, key+'.pdf', key, 'ready', newer, newer,
                            json.dumps({'title': '卡片 '+key}) if key != 'f' else None))
        with patch('paperlib.community.time.time', return_value=self.created):
            self.action('star', 'a', paper_id=self.p, active=True, note='私有身份不应出现在首页')
            self.action('star', 'b', paper_id=self.p, active=True)
            self.action('star', 'c', paper_id=self.p, active=True)
            self.action('star', 'c', paper_id=self.p, active=False)
        with patch('paperlib.community.time.time', return_value=self.created + 9*day):
            self.action('star', 'member', paper_id=self.q, active=True)
            result = self.store.home()
        self.assertEqual(result['mode'], 'recommended')
        self.assertEqual([(row['id'], row['stars']) for row in result['items']], [(self.q, 1), (self.p, 2)])
        self.assertEqual(result['items'][0], {'id': self.q, 'title': '新的题录', 'stars': 1, 'created': newer})
        with patch('paperlib.community.time.time', return_value=self.created + 30*day):
            result = self.store.home()
        self.assertEqual(result['mode'], 'recent')
        self.assertEqual([row['id'] for row in result['items']], [self.q, 'd'*64, 'e'*64])
        self.assertEqual(result['items'][1]['title'], '卡片 d')
        self.assertTrue(all(set(row) == {'id','stars','title','created'} for row in result['items']))

    def test_home_week_counts_visible_papers_and_distinct_current_first_stars(self):
        # Sunday afternoon UTC is already Monday in Shanghai, in the next ISO week-year.
        start = datetime.fromisoformat('2025-12-28T16:00:00+00:00').timestamp()
        with self.library.db() as db:
            db.execute("UPDATE papers SET created='2025-12-28T15:59:59Z' WHERE id=?", (self.p,))
            db.execute("UPDATE papers SET created='2025-12-29T00:00:00+08:00' WHERE id=?", (self.q,))
            for key in ('c', 'd', 'e', 'f', '0'):
                created = '2025-12-28T16:00:01Z' if key != '0' else '2025-12-30T00:00:00Z'
                db.execute('INSERT INTO papers(id,filename,source,status,created,updated,card) VALUES(?,?,?,?,?,?,?)',
                           (key*64, key+'.pdf', key, 'ready', created, created,
                            json.dumps({'title':key}) if key != 'f' else None))
        with patch('paperlib.community.time.time', return_value=start - 1):
            self.action('star', 'returning', paper_id=self.p, active=True)
            self.action('star', 'returning', paper_id=self.p, active=False)
        with patch('paperlib.community.time.time', return_value=start):
            self.action('star', 'returning', paper_id=self.p, active=True)
            self.action('star', 'member1', paper_id=self.q, active=True)
            self.action('star', 'member1', paper_id=self.q, active=True)
            self.action('star', 'member2', paper_id=self.q, active=True)
            self.action('star', 'member3', paper_id='c'*64, active=True)
            self.action('star', 'member3', paper_id='c'*64, active=False)
            self.assertEqual(self.store.home()['week'], {'id':'2026-W01','new_count':1,'recommended_count':1})
        with patch('paperlib.community.time.time', return_value=start + 10):
            self.action('star', 'member3', paper_id='c'*64, active=True)
            self.assertEqual(self.store.home()['week'], {'id':'2026-W01','new_count':4,'recommended_count':2})
            with self.library.db() as db:
                db.execute("UPDATE papers SET created='unknown' WHERE id=?", (self.p,))
            self.assertIsNone(self.store.home()['week']['new_count'])


    def test_core_only_distribution_and_custom_isolation(self):
        key = self.folder()
        seen_payloads = []
        reply = {'matches': [
            {'id': key, 'confidence': .99, 'quote': '帕金森', 'reason': '不能自动加入成员专题'},
            {'id': 'psych', 'confidence': .92, 'quote': '纵向样本', 'reason': '精神心理关联'},
            {'id': 'representation', 'confidence': .90, 'quote': '不存在的引文', 'reason': '无效'},
            {'id': 'data_review', 'confidence': .78, 'quote': '纵向样本', 'reason': '低置信度'},
        ]}
        class FakeModel:
            def ask(_, prompt, payload):
                seen_payloads.append(payload)
                return reply
        self.model.return_value = FakeModel()
        self.store.assign_uploaded(self.p, key, 'a', 'A')
        self.assertTrue(all(f['id'] in CORE for f in seen_payloads[0]['folders']))
        links = self.item()['folders']
        self.assertEqual([(f['id'], f['primary']) for f in links], [('psych', True), (key, False)])
        with self.library.db() as db:
            db.execute("UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?",
                       (json.dumps({'title': '帕金森障碍语音检测与痴呆停顿研究', 'category': '', 'tags': []}), self.q))
        self.model.return_value = None
        res = self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(res['source'], 'keyword_auto')
        q_folders = [f['id'] for f in self.item(pid=self.q)['folders']]
        self.assertIn('neuro_speech', q_folders)
        self.assertNotIn(key, q_folders)

    def test_legacy_audio_model_cross_topic_and_manual_decisions(self):
        def metadata(title, category='采集协议与基础工具', tags=()):
            value = dict(title=title, category=category, tags=list(tags))
            with self.library.db() as db:
                db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?',
                           (json.dumps(value), self.q))

        def folders():
            return [(f['id'], f['primary']) for f in self.item(pid=self.q)['folders']]

        for title, tags in [
            ('Qwen2-Audio Technical Report', []),
            ('SECap: Speech Emotion Captioning with Large Language Model', []),
            ('SpeechT-RAG: Reliable Depression Detection in LLMs Using Speech Timing Information', []),
            ('Interpretable health assessment', ['audio language models']),
        ]:
            with self.subTest(title=title):
                metadata(title, tags=tags)
                self.assertEqual(folders(), [('data_review', True), ('audio_llm', False)])
        for title in ['Large language models for depression detection on social media',
                      'Self-supervised speech encoders for memory loss',
                      '自监督声学表征大模型用于临床语音筛查',
                      'Large language models for hate speech detection']:
            with self.subTest(title=title):
                metadata(title)
                self.assertEqual(folders(), [('data_review', True)])

        metadata('Qwen2-Audio', category='未知方向')
        self.assertEqual(folders(), [])
        self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(folders(), [('audio_llm', True)])
        self.action('assign', paper_id=self.q, folder_ids=['psych'])
        metadata('Qwen2-Audio')
        self.assertEqual(folders(), [('psych', True)])
        self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(folders(), [('psych', True)])

    def test_explicit_audio_model_survives_two_competing_upload_directions(self):
        meta = {'category': '', 'title': 'Qwen2-Audio for depression and anxiety: dataset benchmark',
                'tags': ['depression', 'anxiety', 'dataset', 'benchmark']}
        with self.library.db() as db:
            db.execute('UPDATE bibliographic_imports SET metadata=? WHERE paper_id=?',
                       (json.dumps(meta), self.q))
        result = self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(result['added'], 2)
        links = self.item(pid=self.q)['folders']
        self.assertEqual([(link['id'], link['primary']) for link in links],
                         [('data_review', True), ('audio_llm', False)])

    def test_model_backfill_validates_the_batch(self):
        key = self.folder()
        class Model:
            def ask(_, prompt, payload):
                if 'papers' not in payload:
                    return {'terms':['parkinson']}
                return {'results':[{'paper_id':self.p, 'confidence':.95, 'quote':'帕金森', 'reason':'人群吻合'}]}
        self.model.return_value = Model()
        response = self.action('candidates', folder_id=key)
        self.assertEqual(response['source'],'model')
        self.assertTrue(response['candidates'][0]['selected'])
        self.model.return_value = type('Broken', (), {'ask':lambda *args: {'results':[]}})()
        response = self.action('candidates',folder_id=key)
        self.assertEqual(response['source'],'keyword')
        self.assertFalse(response['candidates'][0]['selected'])
        self.assertIsNone(response['candidates'][0]['confidence'])

    def test_restricted_classification_stores_only_the_verified_page(self):
        self.restrict(self.q)
        quote = 'A sentence from restricted page two.'
        free_text = 'PRIVATE model explanation: ' + quote
        reply = {'matches': [{'id': 'representation', 'confidence': .95, 'quote': quote, 'reason': free_text}]}
        self.model.return_value = type('Model', (), {'ask': lambda *args: reply})()
        with patch.object(self.library, 'text', return_value='unrelated first page\f' + quote):
            result = self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(result['added'], 1)
        with self.library.db() as db:
            saved = db.execute('SELECT reason FROM paper_categories WHERE paper_id=?', (self.q,)).fetchone()[0]
        self.assertEqual(saved, '按照已核对的文献资料归入本专题（PDF 第 2 页）')
        self.assertEqual(self.item('', self.q)['folders'][0]['reason'], saved)
        self.assertNotIn(quote, json.dumps(self.store.snapshot('a'), ensure_ascii=False))

    def test_restricted_snapshot_redacts_legacy_and_later_restricted_reasons(self):
        quote = 'This excerpt used to be in an unrestricted record.'
        legacy = 'Model reason · 第1页：' + quote
        with self.library.db() as db:
            self.store._link(db, self.q, 'representation', True, 'ai_auto', legacy, .9)
        self.assertEqual(self.item('', self.q)['folders'][0]['reason'], legacy)
        self.restrict(self.q)
        safe = self.item('', self.q)['folders'][0]
        self.assertEqual(safe['reason'], '按照已核对的文献资料归入本专题')
        self.assertEqual((safe['id'], safe['confidence']), ('representation', .9))

    def test_restricted_backfill_does_not_publish_free_text_from_model(self):
        key = self.folder()
        class Ranker:
            def ask(_, instruction, data):
                if 'papers' not in data:
                    return {'terms': ['帕金森']}
                self.restrict(self.p)
                return {'results': [{'paper_id': self.p, 'confidence': .91, 'quote': '纵向样本研究',
                                     'reason': '复制出的模型说明'}]}
        self.model.return_value = Ranker()
        result = self.action('candidates', folder_id=key)['candidates'][0]
        self.assertEqual(result['reason'], '已核对题录与专题收录范围')
        self.assertNotIn('quote', result)
        self.assertTrue(result['selected'])

    def test_new_restriction_during_model_call_prevents_stale_write(self):
        class Reclassify:
            def ask(_, instruction, data):
                self.restrict(self.q)
                return {'matches': [{'id':'representation', 'confidence':.98, 'quote':'新的题录', 'reason':'逐字引文'}]}
        self.model.return_value = Reclassify()
        result = self.store.assign_uploaded(self.q, None, 'a', 'A')
        self.assertEqual(result['source'], 'stale')
        self.assertFalse(self.item('', self.q)['folders'])

    def test_core_migration_from_old_categories_is_idempotent(self):
        with self.library.db() as db:
            db.execute("""INSERT INTO categories(id,name,kind,accent,scope_rule,lens_type,reading_questions,created_at)
                VALUES('clinical','临床队列旧','core','blue','old','clinical','[]',1),
                      ('model','模型旧','core','violet','old','model','[]',2),
                      ('topic-old','旧自定义','custom','teal','old','clinical','[]',99)""")
            db.execute("INSERT INTO paper_categories VALUES(?, 'clinical', 1, 'manual', 'active', NULL, '')", (self.p,))
            db.execute("INSERT INTO paper_categories VALUES(?, 'model', 1, 'ai_auto', 'active', 0.9, 'ok')", (self.q,))
        migrated = Community(self.library)
        snap = migrated.snapshot('a')
        core_ids = [f['id'] for f in snap['folders'] if f['kind'] == 'core']
        self.assertEqual(core_ids, list(CORE))
        custom = next(f for f in snap['folders'] if f['id'] == 'topic-old')
        self.assertEqual(custom['lens_type'], 'neuro_speech')
        self.assertEqual(snap['papers'][self.p]['folders'][0]['id'], 'neuro_speech')
        self.assertEqual(snap['papers'][self.q]['folders'][0]['id'], 'representation')

    def test_dynamic_hot_tags_and_legacy_exclusion(self):
        _DIRECTION_CACHE.update(ts=0.0, url='', terms=[])
        class ProgressAPI(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({'directions': [
                    {'id': 'd1', 'title': '步态与构音障碍', 'methods': [{'name': '停顿特征提取'}]},
                ]}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        srv = ThreadingHTTPServer(('127.0.0.1', 0), ProgressAPI)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with patch.dict(os.environ, {'PAPER_PROGRESS_API_BASE': f'http://127.0.0.1:{srv.server_port}'}):
            snap = self.store.snapshot('a')
        tag_names = [t['tag'] for t in snap['hot_tags']]
        self.assertNotIn('临床验证与纵向追踪', tag_names)
        self.assertIn('步态与构音', tag_names)
        self.assertEqual(snap['hot_tags'][0]['tag'], '步态与构音')
        self.assertTrue(snap['hot_tags'][0]['from_direction'])
        _DIRECTION_CACHE.update(ts=0.0, url='', terms=[])
