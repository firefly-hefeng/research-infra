from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import storage_tree as tree
from storage_tree_full import publish, schema
from tools import storage_tree_retention as keep


class RetentionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name).resolve()
        self.snapshots = self.state / 'snapshots'
        self.root = dict(path='/data/share/datasets', node='101')
        self.root['id'] = tree.digest('101:' + self.root['path'])
        self.other = {'id': tree.digest('47:/data/users/retired')}
        tree.write(self.state / 'settings.json', dict(scan_mode='full', roots=[self.root]))
        (self.state / 'jobs').mkdir()
        self.locks = ['queue.lock'] + ['worker-' + tree.digest(node) + '.lock' for node in keep.NODES]
        for name in self.locks:
            (self.state / name).touch()
        self.now = time.time_ns()
        self.old = self.save(self.root, '', 'expired')
        self.head = self.save(self.root, '', 'newer')

    def save(self, root, rel, generation, age=keep.WEEK_NS + 1):
        database = self.state / 'work.sqlite3'
        result = dict(status='complete', counts=dict(entries=0),
                      current=dict(relative=rel), observed_at=tree.stamp())
        with closing(sqlite3.connect(database)) as db:
            schema(db, generation)
            db.execute("INSERT INTO meta VALUES('result',?)", (json.dumps(result),))
            db.commit()
        head = publish(self.state, root, rel, database, generation, result)
        path = self.snapshots / head['database']
        os.utime(path, ns=(self.now - age,) * 2)
        return path

    def test_preview_identical_to_apply_protects_all_heads_and_seven_days(self):
        child = self.save(self.root, '子目录', 'child')
        retired = self.save(self.other, '', 'retired')
        boundary = self.save(self.other, 'dir', 'boundary', keep.WEEK_NS)
        recent = self.save(self.other, 'dir', 'recent', 100)
        current = self.save(self.other, 'dir', 'current')
        for name in ('notes.sqlite3', self.old.stem + '.copying', 'legacy.json'):
            (self.snapshots / name).write_bytes(b'keep')
        before = set(self.snapshots.iterdir())
        size = self.old.stat().st_size
        with patch.object(keep.time, 'time_ns', return_value=self.now):
            preview = keep.retention(self.state)
            self.assertEqual(set(self.snapshots.iterdir()), before)
            self.assertEqual((preview['eligible'], preview['eligible_bytes'], preview['removed']), (1, size, 0))
            result = keep.retention(self.state, apply=True)
            self.assertEqual(preview['manifest_sha256'], result['manifest_sha256'])
            self.assertEqual((result['removed'], result['retained'], result['referenced']), (1, 6, 4))
            self.assertEqual(set(self.snapshots.iterdir()), before - {self.old})
            self.assertTrue(all(p.exists() for p in (child, retired, boundary, recent, current, self.head)))
            self.assertEqual(keep.retention(self.state, apply=True)['removed'], 0)

    def test_active_scope_keeps_every_generation_and_locks_are_nonblocking(self):
        for name in self.locks:
            with tree.lock(self.state / name), self.assertRaises(BlockingIOError):
                keep.retention(self.state, apply=True)
        key = tree.scope_key(self.root, '')
        for status in ('running', 'queued'):
            tree.write(self.state / 'jobs' / (key + '.json'),
                       dict(id=key, node='101', root_id=self.root['id'], relative='', status=status))
            self.assertEqual(keep.retention(self.state, apply=True)['removed'], 0)
            self.assertTrue(self.old.exists())

    def test_bad_manifest_or_dangling_head_stops_whole_run(self):
        extra = self.state / 'heads' / (self.other['id'] + '.json')
        for content in ('{', '{"":{},"":{}}', '{"":{"database":"../invalid"}}',
                        json.dumps({'': {'database': tree.scope_key(self.other, '') + '-' + 'a'*24 + '.sqlite3'}})):
            extra.write_text(content)
            with self.assertRaises(ValueError):
                keep.retention(self.state, apply=True)
            self.assertTrue(self.old.exists())
        extra.unlink()
        self.old.write_bytes(b'not an index')
        os.utime(self.old, ns=(self.now-keep.WEEK_NS-1,) * 2)
        with self.assertRaises(sqlite3.Error):
            keep.retention(self.state, apply=True)
        self.assertTrue(self.old.exists())

    def test_symlinks_and_hardlinks_never_followed(self):
        alias = self.state / 'alias'
        alias.symlink_to(self.state, target_is_directory=True)
        with self.assertRaises(OSError):
            keep.retention(alias, apply=True)
        target = self.state / 'source'
        self.old.rename(target)
        self.old.symlink_to(target)
        with self.assertRaises(ValueError):
            keep.retention(self.state, apply=True)
        self.old.unlink()
        os.link(target, self.old)
        with self.assertRaises(ValueError):
            keep.retention(self.state, apply=True)
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_nlink, 2)

    def test_replaced_after_preview_is_never_unlinked(self):
        original = keep.verify_snapshot

        def replace(*args):
            original(*args)
            self.old.rename(self.state / 'renamed')
            self.old.write_bytes(b'replacement')

        with patch.object(keep, 'verify_snapshot', replace), self.assertRaises(ValueError):
            keep.retention(self.state, apply=True)
        self.assertEqual(self.old.read_bytes(), b'replacement')

    def test_cli_defaults_to_preview_and_omits_paths(self):
        result = subprocess.run([sys.executable, '-B', keep.__file__, '--state', str(self.state)],
                                cwd=self.state, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout)['eligible'], 1)
        self.assertNotIn(str(self.state), result.stdout)
        self.assertNotIn(self.old.name, result.stdout)
        self.assertTrue(self.old.exists())
