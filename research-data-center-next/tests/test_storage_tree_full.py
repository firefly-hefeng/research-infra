from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'research-progress-next'))
from research_weekly.project_storage import entries_at, tree_entry, measure
import storage_tree as tree
from storage_tree_full import scan, publish, connect
from tools.storage_tree_worker import queue_all, run_once


class FullStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.data=self.base/'data';self.data.mkdir()
        self.state=self.base/'state';self.work=self.base/'work'
        self.root=dict(node='local',path=str(self.data),projects=[],shared=False,aliases=['local'])
        self.root['id']=tree.digest('local:'+str(self.data))
        self.db=self.work/'scan.sqlite3'
        self.helpers=(entries_at,tree_entry)
        tree.write(self.state/'settings.json',dict(enabled=True,scan_mode='full',roots=[self.root]))
        run_once(self.state,'local',measure)

    def finish(self):
        result=scan(self.db,self.root,'','generation',self.helpers)
        publish(self.state,self.root,'',self.db,'generation',result)
        return result

    def view(self,rel='',**kwargs):
        return tree.directory(self.state,tree.settings(self.state),self.root['id'],rel,**kwargs)

    def test_more_than_old_limit_all_entries_paged_without_truncation(self):
        for i in range(20005):
            (self.data/f'{i:05}.txt').touch()
        result=self.finish()
        self.assertEqual(result['status'],'complete')
        self.assertEqual(result['counts']['entries'],20005)
        self.assertEqual(self.view()['total'],20005)
        self.assertEqual(len(self.view(page=201)['items']),5)
        self.assertEqual(self.view(q='20004')['items'][0]['name'],'20004.txt')
        self.assertFalse(self.db.exists())

    def test_resume_finished_directory_without_rewalking_it(self):
        (self.data/'nested').mkdir();(self.data/'nested/file').write_bytes(b'abc')
        first=scan(self.db,self.root,'','generation',self.helpers,stop_after_directories=1)
        self.assertEqual(first['status'],'running')
        visited=[]
        @contextmanager
        def tracked(path,identity):
            visited.append(path)
            with entries_at(path,identity) as result: yield result
        result=scan(self.db,self.root,'','generation',(tracked,tree_entry))
        self.assertNotIn(self.data,visited)
        self.assertEqual(result['current']['logical_bytes'],3)
        self.assertEqual(result['status'],'complete')

    def test_size_order_across_types_and_pages(self):
        (self.data/'a-small-directory').mkdir()
        for number in range(105):
            (self.data/f'file-{number:03d}').write_bytes(b'x' * (8192 + number * 8192))
        self.finish()
        first = self.view(sort='size')['items']
        second = self.view(page=2, sort='size')['items']
        self.assertEqual(first[0]['name'], 'file-104')
        self.assertEqual(second[-1]['name'], 'a-small-directory')
        values = [row['disk_bytes'] for row in first + second]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(len({row['name'] for row in first + second}), 106)
        self.assertEqual(self.view(sort='file_size')['items'][0]['name'], 'file-104')

    def test_interrupted_listing_is_retried_without_stale_duplicates(self):
        (self.data/'old').touch()
        def stop(progress): raise RuntimeError('simulate process termination after checkpoint')
        with self.assertRaises(RuntimeError): scan(self.db,self.root,'','generation',self.helpers,stop)
        (self.data/'old').unlink();(self.data/'new').write_bytes(b'new')
        result=self.finish()
        self.assertEqual(result['counts']['files'],1)
        self.assertEqual([r['name'] for r in self.view()['items']],['new'])

    def test_unknown_sizes_follow_measured_entries_across_pages_in_legacy_snapshot(self):
        for number in range(105):
            (self.data/f'file-{number:03d}').write_bytes(b'x')
        for name in ('denied', 'mounted'):
            (self.data/name).mkdir()
        result=scan(self.db,self.root,'','generation',self.helpers)
        # Legacy indices retained inode sizes while the API hid them as unknown.
        with connect(self.db) as db:
            for name,status in [('denied','unreadable'),('mounted','mount_boundary')]:
                db.execute('UPDATE entries SET status=?,disk_bytes=?,logical_bytes=? WHERE name=?',
                           (status,2**40,2**40,name))
        publish(self.state,self.root,'',self.db,'generation',result)
        for sort in ('size','file_size'):
            first=self.view(sort=sort)['items']
            second=self.view(page=2,sort=sort)['items']
            self.assertEqual(len(first),100)
            self.assertTrue(all(row['disk_bytes'] is not None for row in first+second[:-2]))
            self.assertEqual({row['name'] for row in second[-2:]},{'denied','mounted'})
            self.assertTrue(all(row['logical_bytes'] is None for row in second[-2:]))

    def test_sparse_hardlinks_and_symlinks_never_duplicate_or_follow(self):
        with (self.data/'weight').open('wb') as f: f.truncate(128*1024**2)
        os.link(self.data/'weight',self.data/'alias')
        (self.data/'outside').symlink_to(self.base,target_is_directory=True)
        result=self.finish()
        self.assertEqual(result['current']['logical_bytes'],128*1024**2)
        self.assertLess(result['current']['disk_bytes'],128*1024**2)
        self.assertEqual(result['counts']['entries'],3)
        self.assertEqual({r['status'] for r in self.view()['items']},{'file','hardlink','link'})

    def test_uncommitted_parent_and_children_recover_together(self):
        for name in ['a','b']:
            (self.data/name).mkdir();(self.data/name/'file').write_text(name)
        visited=[]
        @contextmanager
        def interrupted(path,identity):
            visited.append(path)
            if len(visited)==3: raise RuntimeError('termination before next batch commit')
            with entries_at(path,identity) as result:yield result
        with self.assertRaises(RuntimeError):
            scan(self.db,self.root,'','generation',(interrupted,tree_entry))
        result=self.finish()
        self.assertEqual(result['counts']['entries'],4)
        self.assertEqual(result['counts']['files'],2)
        self.assertEqual(result['current']['logical_bytes'],2)
        for name in ['a','b']:
            self.assertEqual(self.view(name)['items'][0]['name'],'file')

    def test_read_error_is_reported_after_other_directories_finish(self):
        for name in ['allowed','denied']:
            (self.data/name).mkdir();(self.data/name/'file').write_bytes(b'abc')
        @contextmanager
        def partial(path,identity):
            if path.name=='denied': raise PermissionError('permission fixture')
            with entries_at(path,identity) as result: yield result
        result=scan(self.db,self.root,'','generation',(partial,tree_entry))
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['counts']['errors'],1)
        self.assertEqual(result['current']['logical_bytes'],3)
        publish(self.state,self.root,'',self.db,'generation',result)
        self.assertEqual(self.view('allowed')['total'],1)
        self.assertEqual(self.view('denied')['current']['status'],'unreadable')

    def test_full_job_does_not_expire_or_stop_at_legacy_limit(self):
        for i in range(3): (self.data/str(i)).touch()
        job=tree.enqueue(self.state,self.root['id'],'')
        job['updated_at']='2000-01-01T00:00:00Z'
        tree.write(self.state/'jobs'/(job['id']+'.json'),job)
        result=run_once(self.state,'local',measure,limit=1,seconds=0,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(result['status'],'complete')
        self.assertEqual(result['counts']['files'],3)
        self.assertEqual(tree.index(self.state)['scan_summary']['complete'],1)

    def test_failed_scan_retains_previous_complete_snapshot(self):
        self.finish()
        when=self.view()['observed_at']
        self.data.rename(self.base/'moved')
        tree.enqueue(self.state,self.root['id'],'')
        result=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(result['scan_status'],'missing')
        self.assertEqual(self.view()['observed_at'],when)

    def test_time_slice_requeues_same_generation_and_eventually_finishes(self):
        (self.data/'nested').mkdir();(self.data/'nested/file').write_text('data')
        original=tree.enqueue(self.state,self.root['id'],'')
        first=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers,slice_seconds=0)
        self.assertEqual(first['status'],'queued')
        self.assertEqual(first['generation'],original['generation'])
        self.assertEqual(tree.enqueue(self.state,self.root['id'],'')['generation'],original['generation'])
        # Simulate a process dying after it marked this saved checkpoint running.
        first['status']='running'
        tree.write(self.state/'jobs'/(first['id']+'.json'),first)
        second=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(second['status'],'complete')
        self.assertEqual(second['generation'],original['generation'])
        self.assertEqual(self.view('nested')['items'][0]['name'],'file')

    def test_interrupted_job_is_requeued_when_another_scope_runs_first(self):
        (self.data/'nested').mkdir()
        self.finish()
        child=tree.enqueue(self.state,self.root['id'],'nested')
        root=tree.enqueue(self.state,self.root['id'],'')
        root.update(status='running',progress=dict(scanned_entries=123))
        tree.write(self.state/'jobs'/(root['id']+'.json'),root)
        result=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(result['id'],child['id'])
        waiting=tree.read(self.state/'jobs'/(root['id']+'.json'))
        self.assertEqual(waiting['status'],'queued')
        self.assertEqual(waiting['generation'],root['generation'])
        self.assertEqual(waiting['progress']['scanned_entries'],123)

    def test_checkpoint_cannot_be_reused_for_other_job_or_replaced_root(self):
        (self.data/'child').mkdir()
        scan(self.db,self.root,'','generation',self.helpers,stop_after_directories=1)
        with self.assertRaises(ValueError): scan(self.db,self.root,'','other-generation',self.helpers)
        self.data.rename(self.base/'old-root');self.data.mkdir()
        self.assertEqual(scan(self.db,self.root,'','generation',self.helpers)['status'],'changed')

    def test_nightly_round_queues_both_nodes_only_when_idle(self):
        other = dict(self.root, node='other')
        other['id'] = tree.digest('other:' + other['path'])
        tree.write(self.state/'settings.json', dict(enabled=True, scan_mode='full', roots=[self.root, other]))
        self.assertEqual(queue_all(self.state, if_idle=True), {'queued': 2})
        paths = sorted((self.state/'jobs').glob('*.json'))
        before = {p: p.read_bytes() for p in paths}
        self.assertEqual({tree.read(p)['node'] for p in paths}, {'local', 'other'})
        self.assertEqual(queue_all(self.state, if_idle=True), {'queued': 0, 'skipped': 'queue_busy', 'pending': 2})
        self.assertEqual({p: p.read_bytes() for p in paths}, before)

    def test_busy_other_node_preserves_completed_jobs_until_next_round(self):
        queue_all(self.state, if_idle=True)
        path = self.state/'jobs'/(tree.scope_key(self.root, '')+'.json')
        completed = tree.read(path)
        completed['status'] = 'complete'
        tree.write(path, completed)
        previous = path.read_bytes()
        # A child/manual task on either node also prevents a second automatic round.
        busy = dict(completed, id='fixture-other', node='other', relative='child', status='running')
        other_path = self.state/'jobs/fixture-other.json'
        tree.write(other_path, busy)
        self.assertEqual(queue_all(self.state, if_idle=True)['skipped'], 'queue_busy')
        self.assertEqual(path.read_bytes(), previous)
        busy['status'] = 'complete'
        tree.write(other_path, busy)
        self.assertEqual(queue_all(self.state, if_idle=True), {'queued': 1})
        self.assertNotEqual(tree.read(path)['generation'], completed['generation'])

    def test_manual_queue_still_preserves_active_job_and_queues_other_roots(self):
        queue_all(self.state)
        path = self.state/'jobs'/(tree.scope_key(self.root, '')+'.json')
        before = path.read_bytes()
        other = dict(self.root, node='other')
        other['id'] = tree.digest('other:' + other['path'])
        tree.write(self.state/'settings.json', dict(enabled=True, scan_mode='full', roots=[self.root, other]))
        self.assertEqual(queue_all(self.state), {'queued': 1})
        self.assertEqual(path.read_bytes(), before)

    def test_disabled_or_bounded_mode_cannot_queue_daily_full_scan(self):
        for enabled, mode in [(False, 'full'), (True, 'bounded')]:
            tree.write(self.state/'settings.json', dict(enabled=enabled, scan_mode=mode, roots=[self.root]))
            with self.assertRaises(ValueError):
                queue_all(self.state, if_idle=True)
        self.assertFalse(list((self.state/'jobs').glob('*.json')))


if __name__=='__main__': unittest.main()
