from datetime import date
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.team_updates import collect_team_updates


class PortalTeamUpdatesTests(unittest.TestCase):
    def test_filters_unstarred_papers_and_ranks_by_weight_and_real_date(self):
        pid_hi = 'a' * 64
        pid_lo = 'b' * 64
        pid_zero = 'c' * 64
        res = collect_team_updates(
            publications_payload={
                'items': [{'resource_id': 'r1', 'title': '帕金森跨设备语音评测集 v2 发布', 'published_at': '2026-12-07T14:00:00+08:00'}]
            },
            progress_payload={
                'items': [{'id': 'tu-1', 'kind': 'finding', 'label': '关键发现', 'text': '抑郁语音跨语料 AUROC 提升 3.2%。', 'event_date': '2026-12-06', 'has_quantitative_result': True, 'url': '#progress/team?section=digest'}]
            },
            papers_payload={
                'mode': 'recommended',
                'items': [
                    {'id': pid_hi, 'title': '高星推荐论文', 'stars': 3, 'created': '2026-11-01T08:00:00+08:00', 'starred_at': '2026-12-07T10:00:00+08:00'},
                    {'id': pid_lo, 'title': '仅1星论文不应刷屏', 'stars': 1, 'created': '2026-12-08T08:00:00+08:00'},
                    {'id': pid_zero, 'title': '普通入库PDF不应提醒', 'stars': 0, 'created': '2026-12-08T09:00:00+08:00'},
                ],
            },
            today=date(2026, 12, 8),
            fetch_live=False,
        )
        titles = [row['text'] for row in res['items']]
        self.assertIn('帕金森跨设备语音评测集 v2 发布', titles)
        self.assertIn('抑郁语音跨语料 AUROC 提升 3.2%。', titles)
        self.assertIn('高星推荐论文', titles)
        self.assertNotIn('仅1星论文不应刷屏', titles)
        self.assertNotIn('普通入库PDF不应提醒', titles)
        # Publication + finding should outrank recommended paper.
        self.assertEqual(titles[-1], '高星推荐论文')
        paper_row = next(r for r in res['items'] if r['text'] == '高星推荐论文')
        self.assertEqual(paper_row['event_date'], '2026-12-07', 'must use starred_at rather than old acquisition created date')


if __name__ == '__main__':
    unittest.main()
