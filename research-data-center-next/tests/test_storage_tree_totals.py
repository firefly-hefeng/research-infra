import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import storage_tree_totals as totals


def entry(root='/data/share/datasets', rel='private'):
    return dict(root=root, relative=rel, device=1, inode=123, uid=12, mode=0o700)


class TotalsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.data = self.root / 'private'
        self.data.mkdir()
        self.nested = self.data / 'nested'
        self.nested.mkdir()
        self.file = self.nested / 'hidden-file'
        self.file.write_bytes(b'abc')
        os.link(self.file, self.data / 'alias')
        (self.data / 'outside').symlink_to(self.root, target_is_directory=True)
        info = self.data.stat()
        self.item = dict(root=str(self.root), relative=self.data.name, device=info.st_dev,
                         inode=info.st_ino, uid=info.st_uid, mode=info.st_mode)
        # Local fixtures do not have a production mount. Exercise the actual
        # O_NOFOLLOW opens, traversal, fstat and fdinfo checks on this mount.
        mocked = patch.object(totals, 'verify_mount', lambda fd, mount: totals.mount_id(fd))
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_allow_list_and_batch_overlap(self):
        for root in ('/data/share/datasets', '/data/share/models',
                     '/data/share/public/alice', '/data/share_cold/public/bob'):
            totals.validate([entry(root)])
        for root in ('/data/share', '/data/share_cold/datasets', '/data/share/public/rmp',
                     '/data/share/public/root', '/data/share_cold/public/rmp', '/data/users/z'):
            with self.subTest(root=root), self.assertRaises(ValueError):
                totals.validate([entry(root)])
        for rel in ('', '/etc', '../escape', 'a/../b', 'a//b', 'a/TF-BS', 'tfbs', 'x/.storage-tree'):
            with self.subTest(rel=rel), self.assertRaises(ValueError):
                totals.validate([entry(rel=rel)])
        with self.assertRaises(ValueError):
            totals.validate([entry(), dict(entry(rel='private/nested'), inode=700)])
        with self.assertRaises(ValueError):
            totals.validate([entry(), entry(rel='alias')])

    def test_totals_deduplicate_and_omit_names(self):
        result = totals.measure(self.item)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['id'], hashlib.sha256(str(self.data).encode()).hexdigest())
        self.assertEqual(result['logical_bytes'], 3)
        self.assertEqual(result['disk_bytes'],
                         sum(f.stat().st_blocks * 512 for f in (self.data, self.nested, self.file)))
        self.assertNotIn(self.data.name, json.dumps(result))
        self.assertNotIn(self.file.name, json.dumps(result))
        masked = dict(self.item, mode=stat.S_IMODE(self.item['mode']))
        self.assertEqual(totals.measure(masked)['logical_bytes'], 3)

    def test_cold_logical_only(self):
        real = totals.anchored
        with patch.object(totals, 'anchored', lambda item: real(self.item)):
            result = totals.measure(entry('/data/share_cold/public/alice'))
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['logical_bytes'], 3)
        self.assertIsNone(result['disk_bytes'])

    def test_replaced_or_inaccessible_never_reports_zero(self):
        for field in ('device', 'inode', 'mode', 'uid'):
            result = totals.measure(dict(self.item, **{field: self.item[field]+1}))
            self.assertEqual(result['status'], 'unavailable')
            self.assertIsNone(result['disk_bytes'])
            self.assertIsNone(result['logical_bytes'])
        with patch.object(totals, 'mount_id', side_effect=[1, 2]):
            self.assertEqual(totals.measure(self.item)['status'], 'unavailable')
        with patch.object(totals.os, 'scandir', side_effect=PermissionError('secret')):
            result = totals.measure(self.item)
            self.assertEqual(result['status'], 'unavailable')
            self.assertNotIn('secret', json.dumps(result))
        alias = self.root / 'symlink'
        alias.symlink_to(self.data, target_is_directory=True)
        self.assertEqual(totals.measure(dict(self.item, relative='symlink'))['status'], 'unavailable')

    def test_restricted_descendant_not_traversed(self):
        (self.data / 'TFBS').mkdir()
        result = totals.measure(self.item)
        self.assertEqual(result['status'], 'unavailable')
        self.assertIsNone(result['logical_bytes'])

    def test_cli_refuses_unapproved_paths_and_no_error_text(self):
        process = subprocess.run([sys.executable, '-B', totals.__file__, '--workers', '4'],
                                 input=json.dumps([self.item]), text=True, cwd=self.root,
                                 capture_output=True)
        self.assertEqual(process.returncode, 1)
        self.assertFalse(process.stdout or process.stderr)
