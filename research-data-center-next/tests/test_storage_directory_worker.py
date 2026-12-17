"""Exercise the directory worker against a fake collector and a real private queue."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import storage_tree as tree
import storage_tree_full as full
from tools import storage_tree_worker as worker


class DirectoryWorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name).resolve()
        self.work = self.state / 'work'
        self.root = dict(node='101', path='/data/share/models', shared=True,
                         id=tree.digest('101:/data/share/models'))
        self.config = dict(roots=[self.root], enabled=True, scan_mode='full', directory_depth=3)
        tree.write(self.state / 'settings.json', self.config)
        self.heads = self.state / 'heads' / (self.root['id'] + '.json')
        tree.write(self.heads, {'': {'previous': True}})
        self.previous = self.heads.read_bytes()
        self.assertEqual(worker.queue_all(self.state, if_idle=True)['queued'], 1)
        self.jobfile = self.state / 'jobs' / (tree.scope_key(self.root, '') + '.json')
        self.original = tree.read(self.jobfile)
        self.scan = Mock(side_effect=self.collect)
        module = SimpleNamespace(scan_directories=self.scan)
        for stub in (patch.dict(sys.modules, {'tools.storage_tree_summary': module}),
                     patch.object(full, 'scan', side_effect=AssertionError('detailed scan'))):
            stub.start()
            self.addCleanup(stub.stop)

    def collect(self, database, root, identity, notify):
        self.assertEqual(root, self.root)
        self.assertEqual(identity, self.original['generation'])
        self.assertEqual(database, self.work / (self.original['id']+'-'+tree.digest(identity)+'.sqlite3'))
        notify(dict(phase='scanning', scanned_entries=1))
        self.assertEqual(tree.read(self.jobfile)['progress']['scanned_entries'], 1)
        database.parent.mkdir(exist_ok=True)
        current = dict(relative='', name='models', kind='directory', status='complete',
                       disk_bytes=1024, logical_bytes=1200, uid=7, listing_complete=True)
        with closing(full.connect(database)) as db:
            full.schema(db, identity)
            full.insert(db, current, None, None)
            db.commit()
        return dict(index_mode='directories', current=current, status='complete',
                    counts=dict(entries=0, restricted=0), observed_at=tree.stamp())

    def once(self):
        return worker.run_once(self.state, '101', work_dir=self.work)

    def test_cli_does_not_import_progress_or_require_progress_code(self):
        argv = ['worker', '--state', str(self.state), 'once', '--node', '101', '--work-dir', str(self.work)]
        output = io.StringIO()
        with patch.object(sys, 'argv', argv), redirect_stdout(output), \
                patch.dict(sys.modules, {'research_weekly.project_storage': None}):
            worker.main()
        self.assertEqual(json.loads(output.getvalue())['status'], 'complete')
        self.scan.assert_called_once()
        view = tree.directory(self.state, self.config, self.root['id'])
        self.assertEqual(view['index_mode'], 'directories')
        self.assertEqual(view['current']['logical_bytes'], 1200)
        self.assertEqual(view['job']['mode'], 'full')
        self.assertFalse(list(self.work.iterdir()))

    def test_retry_keeps_original_generation_and_publishes_partial(self):
        tree.write(self.jobfile, dict(self.original, status='running'))
        self.scan.side_effect = [dict(status='running')]
        self.assertEqual(self.once()['status'], 'queued')
        self.assertEqual(self.previous, self.heads.read_bytes())
        self.assertEqual(worker.queue_all(self.state, if_idle=True)['skipped'], 'queue_busy')
        self.scan.side_effect = lambda *args: dict(self.collect(*args), status='partial')
        job = self.once()
        self.assertEqual(job['scan_status'], 'partial')
        self.assertEqual(job['generation'], self.original['generation'])
        self.assertEqual(tree.read(self.heads)['']['status'], 'partial')

    def test_child_tasks_and_manipulated_jobs_cannot_start_either_collector(self):
        child = tree.scope_key(self.root, 'sub')
        for change in (dict(id=child, relative='sub'), dict(mode='bounded'),
                       dict(registered_path='/data/share/models/sub'), dict(generation='../wrong'),
                       dict(generation=None), dict(id='../bad')):
            with self.subTest(change=change):
                modified = dict(self.original, **change)
                path = self.jobfile.with_name(child + '.json') if modified['id'] == child else self.jobfile
                if path != self.jobfile:
                    self.jobfile.unlink()
                tree.write(path, modified)
                bounded = Mock(side_effect=AssertionError('bounded scan'))
                job = worker.run_once(self.state, '101', bounded, work_dir=self.work, full_helpers=(None, None))
                self.assertEqual(job['status'], 'failed')
                self.assertEqual(self.heads.read_bytes(), self.previous)
                self.scan.assert_not_called()
                self.assertFalse(self.work.exists())

    def test_missing_helper_or_failed_or_wrong_format_result_preserves_previous_head(self):
        for result in (OSError('private'), IndexError('empty response'), None, dict(status='mount_unavailable'),
                       dict(status='complete', index_mode='files'),
                       dict(status='partial', index_mode='directories', current=dict(relative='sub'))):
            with self.subTest(result=result):
                tree.write(self.jobfile, self.original)
                self.scan.side_effect = [result]
                self.assertEqual(self.once()['status'], 'failed')
                self.assertEqual(self.heads.read_bytes(), self.previous)
        tree.write(self.jobfile, self.original)
        with patch.dict(sys.modules, {'tools.storage_tree_summary': None}):
            self.assertEqual(self.once()['status'], 'failed')
        self.assertEqual(self.heads.read_bytes(), self.previous)
