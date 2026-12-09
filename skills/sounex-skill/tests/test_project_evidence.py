"""Verify category-aware paging of the member-facing project_context response."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('project_evidence', ROOT / 'scripts/project_evidence.py')
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


def page(pid, off, limit, totals, rev='v1', archive='ok'):
    return {'status': 'ok', 'data': {'found': True, 'project': {'id': pid},
            'counts': totals.copy(), 'revision': rev, 'mlflow_revision': 'm',
            'mlflow_archive_status': archive, 'activity_revision': 'a',
            'offset': off, 'limit': limit,
            'next_offset': off + limit if max(totals.values()) > off + limit else None,
            **{k: [{'test_id': i} for i in range(off, min(n, off + limit))] for k, n in totals.items()}}}


class ProjectEvidenceTests(unittest.TestCase):
    def test_all_categories_reconcile_despite_empty_pages(self):
        totals = {'experiments': 2, 'metrics': 1, 'result_evidence': 0, 'directory_activity': 3,
                  'observations': 4, 'mlflow_runs': 6}
        seen = []
        def fetch(pid, off, limit):
            seen.append(off)
            return page(pid, off, limit, totals)
        value = evidence.read_project(fetch, 'P1', 2, True)
        self.assertEqual(seen, [0, 2, 4])
        self.assertEqual(value['counts'], totals)
        self.assertEqual(value['pages'], 3)
        self.assertEqual({k: [r['test_id'] for r in v] for k, v in value['records'].items()},
                         {k: list(range(n)) for k, n in totals.items()})

    def test_archive_unavailable_is_explicit_and_summary_does_not_copy_rows(self):
        value = evidence.read_project(lambda p,o,l:page(p,o,l,{'mlflow_runs':0},archive='unavailable'), 'P1')
        self.assertEqual(value['mlflow_archive_status'], 'unavailable')
        self.assertNotIn('records', value)
        self.assertEqual(value['counts'], {'mlflow_runs':0})

    def test_restarts_from_zero_for_each_revision_including_activity(self):
        for key in ('revision','activity_revision','mlflow_revision'):
            with self.subTest(key=key):
                offsets = []
                def changed(p,o,l):
                    offsets.append(o)
                    r = page(p,o,l,{'experiments':2})
                    r['data'][key] = 'old' if len(offsets)==1 else 'new'
                    return r
                v = evidence.read_project(changed, 'P1', 1, True)
                self.assertEqual(offsets, [0,1,0,1])
                self.assertEqual(len(v['records']['experiments']), 2)
                self.assertEqual(v['revisions'][key],'new')

    def test_repeated_revision_churn_fails_instead_of_mixing(self):
        with self.assertRaises(evidence.Changed):
            evidence.read_project(lambda p,o,l:page(p,o,l,{'experiments':2},rev=str(o)), 'P1', 1)

    def test_rejects_incomplete_or_foreign_pages(self):
        def damaged(p,o,l):
            r = page(p,o,l,{'mlflow_runs':4,'metrics':1})
            if o: r['data'].update(mutate)
            return r
        for mutate in ({'next_offset':0},{'mlflow_runs':[]},{'project':{'id':'wrong'}},{'found':False},
                       {'offset':0},{'counts':{'mlflow_runs':-1}},{'revision':''}):
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                evidence.read_project(damaged, 'P1', 2, True)
        with self.assertRaises(ValueError):
            evidence.read_project(lambda *_: {'status':'partial','data':{}}, 'P1')

    def test_inputs_do_not_query_an_invalid_target(self):
        for args in [('../path',20), ('P',0), ('P',51)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                evidence.read_project(lambda *_: self.fail('queried invalid target'), *args)
