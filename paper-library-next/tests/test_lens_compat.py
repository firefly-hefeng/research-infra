import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from paperlib.community_http import CommunityRoutes


class LegacyLensResponseTests(unittest.TestCase):
    def request(self, response, *, method='GET', path='/api/community/lens', query='', body=None):
        reader = Mock()
        reader.read.return_value = response
        handler = SimpleNamespace(json=lambda value: value, body=lambda: body)
        with patch('paperlib.community_http.member_for', return_value=('member', '团队成员')):
            value = CommunityRoutes.handle(SimpleNamespace(reader=reader), handler, method, path, query)
        reader.read.assert_called_once_with('paper', generate=method == 'POST', force=False)
        return value

    def test_old_tab_receives_saved_sections_and_original_preamble(self):
        markdown = '> 快览\n\n## 1. 研究问题\n第一段 (p. 2)\n\n## 2. 方法\n### 子问题\n第二段'
        saved = {'status': 'ready', 'markdown': markdown, 'cached': True}
        expected = [
            {'question': '研究问题', 'answer': '> 快览\n\n第一段 (p. 2)'},
            {'question': '方法', 'answer': '### 子问题\n第二段'},
        ]
        for method in ('GET', 'POST'):
            with self.subTest(method=method):
                value = self.request(saved, method=method, query='paper_id=paper&folder_id=psych',
                                     body={'paper_id': 'paper', 'folder_id': 'psych'})
                self.assertEqual(value, {**saved, 'answers': expected})
        self.assertNotIn('answers', saved)

    def test_legacy_tab_can_also_read_unsectioned_report(self):
        markdown = '正文没有二级标题。'
        saved = {'status': 'ready', 'markdown': markdown}
        result = self.request(saved, method='POST', body={'folder_id': 'psych', 'paper_id': 'paper'})
        self.assertEqual(result['answers'], [{'question': '论文精读报告', 'answer': markdown}])

    def test_modern_clients_and_unfinished_states_are_unchanged(self):
        saved = {'status': 'ready', 'markdown': '## 任务\n一段结果。'}
        for path, query in [('/api/community/lens', 'paper_id=paper'),
                            ('/api/community/reading', 'paper_id=paper&folder_id=psych')]:
            with self.subTest(path=path):
                self.assertIs(self.request(saved, path=path, query=query), saved)
        queued = {'status': 'queued', 'stage': '正在精读'}
        self.assertIs(self.request(queued, query='paper_id=paper&folder_id=psych'), queued)
