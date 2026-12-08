import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_weekly import app as app_mod
from research_weekly import team_updates
from research_weekly.core import child, write_json


class TeamUpdatesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg_path = self.root / 'config.json'
        cfg = {
            'team_name': '测试团队',
            'timezone': 'Asia/Shanghai',
            'paths': {
                'members': str(self.root / 'members'),
                'team': str(self.root / 'team'),
                'knowledge': str(self.root / 'knowledge'),
                'state': str(self.root / 'state'),
            },
            'members': [{'id': 'lin', 'name': '林同学'}],
            'security': {'team_reports_shared': True, 'transport': 'ssh-tunnel'},
            'progress_digest': {'enabled': True},
            'summary': {'mode': 'extractive', 'api_base': 'https://api.deepseek.com', 'model': 'deepseek-v4-pro', 'timeout_seconds': 30, 'max_report_bytes': 65536},
        }
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
        self.flask_app = app_mod.create_app(self.cfg_path)
        self.client = self.flask_app.test_client()

    def test_extract_uses_real_source_event_date_not_generated_at(self):
        doc = {
            'generated_at': '2026-12-08T09:00:00+08:00',
            'engine': 'DeepSeek V4 Pro',
            'sources': [
                {'id': 'daily:lin:2026-12-03', 'kind': 'daily', 'date': '2026-12-03', 'title': '林同学 · 2026-12-03 日报'},
                {'id': 'daily:lin:2026-12-07', 'kind': 'daily', 'date': '2026-12-07', 'title': '林同学 · 2026-12-07 日报'},
            ],
            'research_brief': {
                'overview': [{'text': '近两周聚焦帕金森构音障碍基线对齐。', 'source_ids': ['daily:lin:2026-12-03'], 'evidence': []}],
                'findings': [{'text': '跨设备语音 AUROC 达到 0.844，较原基线提升 3.2%。补充细节略。', 'source_ids': ['daily:lin:2026-12-07'], 'evidence': []}],
            },
            'team': {'done': [], 'results': []},
        }
        items = team_updates.extract_from_digest(doc, today=dt.date(2026, 12, 8))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['kind'], 'finding')
        self.assertEqual(items[0]['event_date'], '2026-12-07', 'must resolve real report date, not generated_at')
        self.assertTrue(items[0]['has_quantitative_result'])
        self.assertEqual(items[1]['event_date'], '2026-12-03')

    def test_refine_numeric_grounding_guard_rejects_hallucinated_numbers(self):
        cfg = json.loads(self.cfg_path.read_text(encoding='utf-8'))
        items = [{
            'id': 'tu-1',
            'kind': 'finding',
            'label': '关键发现',
            'text': '跨设备语音 AUROC 达到 0.844。',
            'raw_text': '跨设备语音 AUROC 达到 0.844。',
            'event_date': '2026-12-07',
            'source_ids': ['daily:lin:2026-12-07'],
        }]
        cache_path = self.root / 'state' / 'cache.json'
        # Fake DeepSeek returns fabricated 98.5% -> guard MUST keep original grounded text!
        with patch.object(team_updates.model_api, 'complete_json', return_value={'items': [{'id': 'tu-1', 'text': '跨设备语音准确率达 98.5%。'}]}):
            out = team_updates.refine_with_deepseek(cfg, items, cache_path=cache_path)
        self.assertEqual(out[0]['text'], '跨设备语音 AUROC 达到 0.844。')

    def test_http_endpoint_returns_team_updates(self):
        weekly_path = self.root / 'team' / 'weekly' / '2026-W49.json'
        weekly_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(weekly_path, {'week': '2026-W49', 'submitted': 5, 'generated_at': '2026-12-07T09:00:00+08:00'})
        res = self.client.get('/api/team-updates')
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body['schema_version'], 1)
        self.assertEqual(len(body['items']), 1)
        self.assertIn('2026-W49', body['items'][0]['text'])


if __name__ == '__main__':
    unittest.main()
