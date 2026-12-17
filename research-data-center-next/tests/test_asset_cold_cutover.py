"""Cold cutover uses temporary synthetic assets only. No ledger or network access."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PORTAL = Path(__file__).resolve().parents[1]
publisher = load_module(PORTAL.parent / 'skills/sounex-skill/scripts/asset_publish.py')
catalog = load_module(PORTAL / 'shared_assets.py')
PAYLOAD = Path('releases/1.0.0/payload/clip.wav')


class ColdCutoverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.share, self.cold = root / 'hot', root / 'cold'
        self.roots = dict(share_root=self.share, cold_root=self.cold)
        for volume in self.roots.values():
            for library in publisher.ROOTS.values():
                (volume / library).mkdir(parents=True)
        self.source = root / 'source'
        self.source.mkdir()
        (self.source / 'clip.wav').write_bytes(b'original')
        self.meta = root / 'meta.json'
        self.meta.write_text(json.dumps(dict(
            title='Synthetic corpus', version='1.0.0', summary='Cold cutover test',
            source='Fixture', license='CC0', usage='Test only', quantity='1 clip',
        )), encoding='utf-8')
        self.hot = self.share / 'datasets/fixture'
        self.target = self.cold / 'datasets/fixture'
        publisher.publish('dataset', 'fixture', self.source, self.meta,
                          request_ledger_sync=True, **self.roots)

    def move(self):
        return publisher.move_to_cold('dataset', 'fixture', **self.roots)

    def assert_restored(self):
        self.assertFalse(self.hot.is_symlink())
        self.assertEqual((self.hot / PAYLOAD).read_bytes(), b'original')
        self.assertFalse(os.path.lexists(self.target))
        self.assertEqual(list(self.hot.parent.iterdir()), [self.hot])

    @unittest.skipUnless(os.name == 'posix', 'Linux catalog requires directory handles and symlinks')
    def test_private_recovery_and_single_signed_cold_catalog_item(self):
        source_mode = self.hot.stat().st_mode
        files = self.move()['files']
        backup = Path(files['source_backup'])
        self.assertEqual(Path(files['compatibility_link']), self.hot)
        self.assertTrue(self.hot.is_symlink() and self.hot.samefile(self.target))
        self.assertEqual((self.hot / PAYLOAD).read_bytes(), b'original')
        self.assertEqual((backup / PAYLOAD).read_bytes(), b'original')
        self.assertFalse(backup.samefile(self.target))
        self.assertEqual(backup.stat().st_mode, source_mode)
        self.assertFalse(catalog.ID.fullmatch(backup.parent.name))
        self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
        items = catalog.collect(self.share, cold_share=self.cold)['items']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['location'], '/data/share_cold/datasets/fixture')
        self.assertTrue(items[0]['ledger_requested'])

    @unittest.skipUnless(os.name == 'posix', 'Requires server mode bits')
    def test_private_payload_is_not_republished_with_broader_permissions(self):
        (self.hot / PAYLOAD).chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'restricted asset'):
            self.move()
        self.assert_restored()
        self.assertEqual((self.hot / PAYLOAD).stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_write_during_copy_stops_before_publication(self):
        copy = publisher._copy_tree_safe

        def write_after_copy(*args, **kwargs):
            result = copy(*args, **kwargs)
            (self.hot / 'late.txt').write_bytes(b'hot')
            return result

        with patch.object(publisher, '_copy_tree_safe', write_after_copy), \
                self.assertRaisesRegex(ValueError, 'hot source changed during copy'):
            self.move()
        self.assertEqual((self.hot / 'late.txt').read_bytes(), b'hot')
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_concurrent_writes_on_both_volumes_survive_abort(self):
        verify = publisher._verify_cold_copy_digests

        def append_files(*args):
            verify(*args)
            (self.hot / 'late.txt').write_bytes(b'hot')
            (self.target / 'late.txt').write_bytes(b'cold')

        with patch.object(publisher, '_verify_cold_copy_digests', append_files), \
                self.assertRaisesRegex(ValueError, 'hot source changed'):
            self.move()
        self.assertEqual((self.hot / 'late.txt').read_bytes(), b'hot')
        self.assertFalse(self.target.exists())
        failed, = self.target.parent.glob('.failed-cold-*')
        self.assertEqual((failed / 'late.txt').read_bytes(), b'cold')
        self.assertNotIn('ledger_sync', json.loads((failed / 'sounex-asset.json').read_bytes()))

    def test_nfs_root_mtime_change_only_at_rename(self):
        rename = os.rename

        def nfs_rename(src, dst):
            rename(src, dst)
            if Path(src) == self.hot:
                os.utime(dst, (100, 100))

        with patch.object(os, 'rename', nfs_rename):
            backup = Path(self.move()['files']['source_backup'])
        self.assertTrue(self.hot.samefile(self.target))
        self.assertEqual((backup / PAYLOAD).read_bytes(), b'original')
        self.assertEqual((self.hot / PAYLOAD).read_bytes(), b'original')

    def test_child_mtime_change_at_rename_still_stops_cutover(self):
        rename = os.rename

        def edited(src, dst):
            rename(src, dst)
            if Path(src) == self.hot:
                os.utime(Path(dst) / PAYLOAD, (100, 100))

        with patch.object(os, 'rename', edited), \
                self.assertRaisesRegex(ValueError, 'hot source changed during cutover'):
            self.move()
        self.assert_restored()

    def test_same_size_replacement_during_cutover_restores_live_source(self):
        rename = os.rename

        def replace_after_rename(src, dst):
            rename(src, dst)
            if Path(src) == self.hot:
                replacement = self.share / 'replacement'
                replacement.write_bytes(b'new-data')
                os.replace(replacement, Path(dst) / PAYLOAD)

        with patch.object(os, 'rename', replace_after_rename), \
                self.assertRaisesRegex(ValueError, 'hot source changed during cutover'):
            self.move()
        self.assertFalse(self.hot.is_symlink())
        self.assertEqual((self.hot / PAYLOAD).read_bytes(), b'new-data')
        self.assertFalse(self.target.exists())

    def test_lock_excludes_publish_metadata_and_move(self):
        lock = self.hot.parent / '.publishing-fixture'
        lock.mkdir()
        with self.assertRaises(FileExistsError):
            self.move()
        with self.assertRaises(FileExistsError):
            publisher.update_meta('dataset', 'fixture', owner='Maintainer', **self.roots)
        with self.assertRaises(FileExistsError):
            publisher.publish('dataset', 'fixture', self.source, self.meta,
                              storage_tier='cold', **self.roots)
        self.assertTrue(lock.is_dir())
        self.assertFalse(self.target.exists())

    def test_link_creation_failure_restores_original(self):
        with patch.object(Path, 'symlink_to', side_effect=OSError('no link')), \
                self.assertRaisesRegex(OSError, 'no link'):
            self.move()
        self.assert_restored()

    @unittest.skipUnless(os.name == 'posix', 'Requires server symlink behavior')
    def test_link_verification_failure_restores_original(self):
        with patch.object(Path, 'samefile', return_value=False), \
                self.assertRaisesRegex(OSError, 'verify the hot compatibility link'):
            self.move()
        self.assert_restored()

    @unittest.skipUnless(os.name == 'posix', 'Requires server symlink behavior')
    def test_signing_failure_restores_only_hot_catalog_item(self):
        checker = publisher._load_asset_check()
        with patch.object(publisher, '_load_asset_check', return_value=checker), \
                patch.object(checker, 'request_ledger', side_effect=ValueError('invalid card')), \
                self.assertRaisesRegex(ValueError, 'invalid card'):
            self.move()
        self.assert_restored()
        item, = catalog.collect(self.share, cold_share=self.cold)['items']
        self.assertEqual(item['location'], '/data/share/datasets/fixture')
        self.assertTrue(item['ledger_requested'])

    def test_concurrently_recreated_hot_path_is_never_replaced(self):
        def occupy(*args, **kwargs):
            self.hot.mkdir()
            (self.hot / 'late.txt').write_bytes(b'new task')
            raise FileExistsError('occupied')

        with patch.object(Path, 'symlink_to', occupy), \
                self.assertRaisesRegex(OSError, 'retained source'):
            self.move()
        self.assertEqual((self.hot / 'late.txt').read_bytes(), b'new task')
        backup, = self.hot.parent.glob('.migration-backup-*/original')
        self.assertEqual((backup / PAYLOAD).read_bytes(), b'original')
        self.assertEqual((self.target / PAYLOAD).read_bytes(), b'original')
        self.assertNotIn('ledger_sync', json.loads((self.target / 'sounex-asset.json').read_bytes()))
