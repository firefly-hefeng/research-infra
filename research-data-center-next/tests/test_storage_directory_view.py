"""Read compatibility and scope enforcement during the directory-index rollout."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

import storage_tree as tree
import storage_tree_full as full


def row(rel, size, kind='directory', status='complete'):
    return dict(relative=rel, name=rel.rpartition('/')[2], kind=kind, status=status,
                disk_bytes=size, logical_bytes=size, mtime_ns=1, uid=7, listing_complete=True)


class DirectoryViewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name).resolve()
        self.root = dict(node='101', path='/data/share/datasets', shared=True,
                         id=tree.digest('101:/data/share/datasets'))
        self.config = dict(enabled=True, scan_mode='full', roots=[self.root], directory_depth=3)
        tree.write(self.state / 'settings.json', self.config)
        tree.write(self.state / 'workers' / (tree.digest('101') + '.json'), dict(observed_at=tree.stamp()))
        self.heads = self.state / 'heads' / (self.root['id'] + '.json')
        self.rows = [row('', 5000), row('folder', 400), row('folder/sub', 300),
                     row('folder/sub/end', 200), row('folder/sub/end/deeper', 100),
                     row('folder/sub/file', 100, 'file'), row('symlink', 0, 'link')]
        for n in range(101):
            self.rows.extend([row(f'folder-{n:03d}', n), row(f'file-{n:03d}', 1000+n, 'file')])

    def save(self, sqlite=True, mode=None):
        head = dict(scope='', observed_at=tree.stamp(), current=self.rows[0],
                    source='storage_scan', status='partial', counts=dict(restricted=1))
        if mode:
            head['index_mode'] = mode
        if sqlite:
            directory = self.state / 'snapshots'
            directory.mkdir(exist_ok=True)
            head['database'] = 'snapshot.sqlite3'
            with closing(full.connect(directory / head['database'])) as db:
                full.schema(db, 'test')
                for item in self.rows:
                    rel = item['relative']
                    full.insert(db, item, None, rel.rpartition('/')[0] if rel else None)
                db.execute("UPDATE entries SET device='1',inode='2' WHERE status='unreadable'")
                db.commit()
        else:
            tree.write(tree.snapshot_path(self.state, self.root, ''), dict(head, tree=self.rows))
        tree.write(self.heads, {'': head})

    def view(self, rel='', **options):
        return tree.directory(self.state, self.config, self.root['id'], rel, **options)

    def enqueue(self, rel):
        return tree.enqueue(self.state, self.root['id'], rel)

    def check_legacy(self):
        self.assertEqual(tree.index(self.state)['directory_depth'], 3)
        first = self.view()
        self.assertEqual((first['directory_depth'], first['total']), (3, 102))
        self.assertEqual(len(first['items']), 100)
        second = self.view(page=2)
        self.assertEqual([item['disk_bytes'] for item in second['items']], [1, 0])
        self.assertEqual(self.view(q='file')['total'], 0)
        self.assertEqual(self.view(sort='name_desc')['items'][0]['name'], 'folder-100')
        self.assertEqual(self.view('folder/sub')['total'], 1)
        self.assertEqual(self.view('folder/sub')['items'][0]['disk_bytes'], 200)
        for path in ('folder/sub/end', 'folder/sub/end/deeper', 'file-000', 'missing', 'symlink'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.view(path)
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.enqueue(path)
        self.assertFalse((self.state / 'jobs').exists())
        # Turning the compatibility view off preserves detailed legacy results.
        del self.config['directory_depth']
        self.assertIsNone(self.view()['directory_depth'])
        self.assertEqual(self.view()['total'], 204)
        self.assertEqual(self.view('folder/sub/end')['items'][0]['name'], 'deeper')

    def test_legacy_sqlite_directory_filter_precedes_pagination(self):
        self.save()
        self.check_legacy()

    def test_legacy_json_directory_filter_precedes_pagination(self):
        self.save(sqlite=False)
        self.check_legacy()

    def test_child_scans_validate_before_sharing_root_job(self):
        self.rows.append(row('closed', 0, status='unreadable'))
        self.save()
        job = self.enqueue('folder/sub')
        self.assertEqual(job['relative'], '')
        self.assertEqual(self.enqueue('folder'), job)
        self.assertEqual(self.enqueue(''), job)
        self.assertEqual(self.view('folder')['job'], job)
        self.assertEqual(len(list((self.state / 'jobs').glob('*.json'))), 1)
        for rel in ('closed', 'missing', 'folder/sub/end'):
            with self.assertRaises(ValueError):
                self.enqueue(rel)

    def test_missing_snapshot_does_not_allow_unverified_child_to_queue_root(self):
        self.save()
        (self.state / 'snapshots' / 'snapshot.sqlite3').unlink()
        with self.assertRaises(ValueError):
            self.enqueue('folder')
        self.assertFalse((self.state / 'jobs').exists())
        self.assertEqual(self.enqueue('')['relative'], '')

    def test_json_cold_fallback_keeps_logical_size_only(self):
        self.root['storage_tier'] = 'cold'
        self.save(sqlite=False)
        view = self.view('folder/sub')
        self.assertIsNone(view['current']['disk_bytes'])
        self.assertIsNone(view['items'][0]['disk_bytes'])
        self.assertEqual(view['items'][0]['logical_bytes'], 200)

    def test_new_index_ignores_legacy_totals_and_stale_child_heads(self):
        self.rows.extend([row('restricted', 600, status='restricted_total'),
                          row('restricted/sub', 300), row('closed', 0, status='unreadable')])
        self.save(mode='directories')
        self.legacy_total()
        heads = tree.read(self.heads)
        heads['restricted'] = dict(heads[''], database='stale.sqlite3', current=row('restricted', 1))
        tree.write(self.heads, heads)
        result = self.view()
        summaries = [result['root'], tree.index(self.state)['roots'][0]]
        for summary in summaries:
            self.assertEqual((summary['index_mode'], summary['restricted_count']), ('directories', 1))
        self.assertEqual(result['index_mode'], 'directories')
        item = result['items'][0]
        self.assertEqual((item['status'], item['disk_bytes']), ('restricted_total', 600))
        self.assertTrue(item['included_in_parent'])
        self.assertFalse(item['listing_complete'])
        self.assertIsNone(self.view(q='closed')['items'][0]['logical_bytes'])
        for path in ('restricted', 'restricted/sub'):
            with self.assertRaises(ValueError):
                self.view(path)
            with self.assertRaises(ValueError):
                self.enqueue(path)

    def legacy_total(self):
        receipt = dict(uid=7, device=1, inode=2, disk_bytes=9999, logical_bytes=9999, observed_at=tree.stamp())
        tree.write(self.state / 'restricted-totals.json', {self.root['id']: {'closed': receipt}})

    def test_legacy_totals_stay_independent(self):
        self.rows.append(row('closed', 0, status='unreadable'))
        self.save()
        self.legacy_total()
        item = self.view()['items'][0]
        self.assertEqual((item['status'], item['logical_bytes']), ('restricted_total', 9999))
        self.assertFalse(item.get('included_in_parent'))
        with self.assertRaises(ValueError):
            self.enqueue('closed')
