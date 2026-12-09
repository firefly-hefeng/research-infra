import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'research-progress-next'))
from research_weekly.project_storage import measure
from server import create_server
import storage_tree as tree
from tools.storage_tree_worker import run_once


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.data = self.base / 'data'
        self.data.mkdir()
        self.state = self.base / 'state'
        self.root = dict(node='local', path=str(self.data), projects=['P'], shared=False, aliases=['local'])
        self.root['id'] = tree.digest('local:' + str(self.data))
        tree.write(self.state / 'settings.json', dict(enabled=True, roots=[self.root]))
        run_once(self.state, 'local', measure)

    def view(self, rel='', **kwargs):
        return tree.directory(self.state, tree.settings(self.state), self.root['id'], rel, **kwargs)

    def scan(self, rel='', limit=20000):
        # In tests explicitly expire the rate limiter rather than sleeping.
        jobfile = self.state / 'jobs' / (tree.scope_key(self.root, rel) + '.json')
        job = tree.read(jobfile)
        if job:
            job['updated_at'] = '2000-01-01T00:00:00Z'
            tree.write(jobfile, job)
        tree.enqueue(self.state, self.root['id'], rel)
        return run_once(self.state, 'local', measure, limit=limit)

    def test_size_sort_puts_large_file_before_small_directory(self):
        (self.data/'a-small-directory').mkdir()
        (self.data/'z-large-file.bin').write_bytes(b'x' * 131072)
        self.scan()
        self.assertEqual(self.view(sort='size')['items'][0]['name'], 'z-large-file.bin')
        self.assertEqual(self.view(sort='file_size')['items'][0]['name'], 'z-large-file.bin')

    def test_unknown_not_empty_then_scan_and_subtree(self):
        self.assertIsNone(self.view()['current']['disk_bytes'])
        self.assertFalse(self.view()['current']['listing_complete'])
        (self.data / 'checkpoints').mkdir()
        (self.data / 'checkpoints/model.pt').write_bytes(b'weight')
        self.assertEqual(self.scan()['status'], 'complete')
        self.assertEqual(self.view()['current']['logical_bytes'], 6)
        self.assertEqual(self.view('checkpoints')['items'][0]['name'], 'model.pt')
        (self.data / 'checkpoints/extra.txt').write_bytes(b'extra')
        self.scan('checkpoints')
        self.assertEqual(self.view('checkpoints')['current']['logical_bytes'], 11)
        self.assertEqual(self.view()['current']['logical_bytes'], 6)  # parent remains dated
        self.assertEqual(self.view()['items'][0]['logical_bytes'], 11)
        (self.data / 'checkpoints/new.txt').write_bytes(b'new')
        self.scan()  # newest ancestor invalidates old child overlay
        self.assertEqual(self.view('checkpoints')['current']['logical_bytes'], 14)

    def test_reuse_project_seed_and_shared_aliases(self):
        row = dict(node='101', path='/data/share/public/alice/project', status='complete',
                   disk_bytes=1200, logical_bytes=2000, observed_at=tree.stamp(), children=[dict(name='outputs',disk_bytes=900)])
        roots = tree.import_roots({'projects':[dict(id='P',storage=dict(roots=[row,dict(row,node='47')]))]})
        self.assertEqual(len(roots), 3)
        shared = next(r for r in roots if r['projects'])
        self.assertEqual(shared['aliases'], ['101','47'])
        tree.write(self.state/'settings.json', dict(enabled=True, roots=roots))
        v=tree.directory(self.state, tree.settings(self.state), shared['id'])
        self.assertEqual(v['current']['status'], 'summary_only')
        self.assertFalse(v['current']['listing_complete'])
        self.assertEqual(v['items'][0]['name'], 'outputs')
        self.assertEqual(v['total'], 1)

    def test_symlinks_hardlinks_sparse_and_limit(self):
        with (self.data/'sparse.bin').open('wb') as f:
            f.truncate(128*1024**2)
        os.link(self.data/'sparse.bin', self.data/'hardlink')
        (self.data/'escape').symlink_to(self.base, target_is_directory=True)
        self.scan()
        v=self.view()
        self.assertEqual(v['current']['logical_bytes'], 128*1024**2)
        self.assertLess(v['current']['disk_bytes'], v['current']['logical_bytes'])
        self.assertEqual({r['status'] for r in v['items']}, {'file','link','hardlink'})
        with self.assertRaises(ValueError): tree.enqueue(self.state,self.root['id'],'escape')
        self.scan(limit=1)
        self.assertEqual(self.view()['scan_status'], 'limited')
        self.assertFalse(self.view()['current']['listing_complete'])

    def test_ancestor_symlink_and_disappeared_root_keep_old_snapshot(self):
        self.scan()
        before=self.view()['observed_at']
        renamed=self.base/'original'
        self.data.rename(renamed)
        self.data.symlink_to(renamed,target_is_directory=True)
        job=self.scan()
        self.assertEqual(job['status'],'failed')
        self.assertEqual(self.view()['observed_at'],before)
        (renamed/'nested').mkdir()
        result=measure(dict(path=str(self.data/'nested')),[],10,tree=True)
        self.assertEqual(result['status'],'link')

    def test_no_client_path_or_unseen_child_and_dedup(self):
        for rel in ('../data','/etc','a/../b','a//b','.', 'unknown'):
            with self.assertRaises(ValueError): tree.enqueue(self.state,self.root['id'],rel)
        a=tree.enqueue(self.state,self.root['id'],'')
        b=tree.enqueue(self.state,self.root['id'],'')
        self.assertEqual(a,b)
        self.assertEqual(len(list((self.state/'jobs').glob('*.json'))),1)
        # Read/list operations must not call the scanner.
        with patch('research_weekly.project_storage.measure', side_effect=AssertionError('scan in GET')):
            tree.index(self.state)
            self.view()

    def test_partial_permission_and_time_budget(self):
        (self.data/'child').mkdir()
        (self.data/'child/a').write_text('data')
        from research_weekly import project_storage as ps
        original=ps.entries_at
        def denied(path, identity):
            if path.name=='child': raise PermissionError('denied')
            return original(path, identity)
        with patch.object(ps,'entries_at',side_effect=denied):
            result=measure(self.root,[],100,tree=True)
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['tree'][0]['status'],'partial')
        self.assertEqual(measure(self.root,[],100,tree=True,seconds=0)['status'],'limited')

    def test_unvisited_directory_does_not_claim_zero_content_size(self):
        (self.data/'first').mkdir()
        (self.data/'first/large').write_bytes(b'actual content')
        (self.data/'second').mkdir()
        self.scan(limit=1)
        child=self.view()['items'][0]
        self.assertEqual(child['status'], 'unscanned')
        self.assertIsNone(child['logical_bytes'])
        self.assertIsNone(child['disk_bytes'])
        self.assertIsNone(self.view(child['relative'])['current']['logical_bytes'])

    def test_pagination_and_hostile_names_are_metadata(self):
        for i in range(105): (self.data/f'{i:03}.txt').write_text('x')
        (self.data/'<img src=x onerror=alert(1)>').write_text('x')
        self.scan()
        self.assertEqual(len(self.view()['items']),100)
        self.assertEqual(len(self.view(page=2)['items']),6)
        self.assertEqual(self.view(q='<img')['total'],1)

    def test_http_auth_csrf_and_no_arbitrary_paths(self):
        server=create_server(self.base/'unused.db',port=0,storage_state=self.state,token='secret')
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def request(method,path,body=None,headers=None):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            c.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers or {})
            r=c.getresponse(); data=r.read(); c.close(); return r.status,json.loads(data)
        endpoint='/api/platform/storage/scan'
        body=dict(root=self.root['id'],relative='')
        headers={'Authorization':'Bearer secret','Content-Type':'application/json','X-Storage-Request':'scan'}
        self.assertEqual(request('GET','/api/platform/storage')[0],401)
        self.assertEqual(request('GET','/api/platform/storage',headers=headers)[0],200)
        self.assertEqual(request('POST',endpoint,body)[0],403)
        self.assertEqual(request('POST',endpoint,body,dict(headers,Origin='http://evil.test'))[0],403)
        self.assertEqual(request('POST',endpoint,dict(body,path='/etc'),headers)[0],400)
        self.assertEqual(request('POST',endpoint,dict(body,relative='../'),headers)[0],400)
        self.assertEqual(request('POST',endpoint,body,headers)[0],202)


if __name__=='__main__':
    unittest.main()
