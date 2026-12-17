from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from unittest.mock import patch
import sys
import tempfile
import threading
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'research-progress-next'))
from research_weekly.project_storage import entries_at, tree_entry, measure
import storage_tree as tree
from storage_tree_full import scan, publish, connect, mounted
from tools.storage_tree_worker import queue_all, run_once, worker_heartbeat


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

    def test_slow_listing_keeps_worker_available_without_advancing_job(self):
        original=tree.enqueue(self.state,self.root['id'],'')
        worker=self.state/'workers'/(tree.digest('local')+'.json')
        tree.write(worker,dict(node='local',observed_at='2000-01-01T00:00:00+00:00'))
        self.assertFalse(tree.worker_status(self.state,'local')['available'])
        pulse=threading.Event()
        calls=[]
        def report(path,value):
            calls.append(threading.current_thread())
            if len(calls)==1:
                raise OSError('temporary write failure')
            tree.write(path,value)
            pulse.set()
        with patch('tools.storage_tree_worker.write',side_effect=report):
            with self.assertRaisesRegex(RuntimeError,'interrupted'):
                with worker_heartbeat(self.state,'local',interval=0.01):
                    self.assertTrue(pulse.wait(3))
                    self.assertTrue(tree.worker_status(self.state,'local')['available'])
                    self.assertEqual(tree.job_status(self.state,self.root,''),original)
                    raise RuntimeError('interrupted')
        self.assertFalse(calls[-1].is_alive())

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

    def test_rescanned_child_sorted_before_pagination_at_any_depth(self):
        folder=self.data/'level'
        folder.mkdir()
        (folder/'zz').mkdir()
        for i in range(101):
            (folder/f'f-{i:03}').write_bytes(b'x'*(8192+i))
        self.finish()
        self.assertEqual(self.view('level',sort='file_size',page=2)['items'][-1]['name'],'zz')
        (folder/'zz'/'burst').write_bytes(b'b'*65536)
        tree.enqueue(self.state,self.root['id'],'level/zz')
        result=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(result['status'],'complete')
        for field,order in [('disk_bytes','size'),('logical_bytes','file_size'),('mtime_ns','modified'),('name','name_desc')]:
            for reverse in [True,False]:
                sort=order if reverse else 'name' if field=='name' else order+'_asc'
                rows=sum((self.view('level',sort=sort,page=p)['items'] for p in [1,2]),[])
                self.assertEqual(len({r['name'] for r in rows}),102)
                values=[r[field] for r in rows]
                self.assertEqual(values, sorted(values,reverse=reverse))
                if field in ('disk_bytes','logical_bytes','name'):
                    self.assertEqual(rows[0 if reverse else -1]['name'],'zz')
        self.assertEqual(self.view('level',sort='file_size',q='zz')['items'][0]['logical_bytes'],65536)
        with self.assertRaises(ValueError):
            self.view(sort='name DESC')

    def test_missing_and_corrupt_index_can_rebuild_without_reading_old_children(self):
        (self.data/'child').mkdir()
        for content in [None,b'corrupt']:
            self.finish()
            path=self.state/'snapshots'/tree.saved(self.state,self.root,'')['database']
            if content is None:
                path.unlink()
            else:
                path.write_bytes(content)
            self.assertEqual(self.view()['scan_status'],'index_error')
            with self.assertRaises((sqlite3.Error,ValueError,OSError)):
                tree.enqueue(self.state,self.root['id'],'child')
            queue_all(self.state)
            self.assertEqual(run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)['status'],'complete')
            self.assertEqual(self.view()['total'],1)

    def test_mount_guard_rejects_fallback_and_preserves_previous_snapshot(self):
        mounts=self.base/'mountinfo'
        mounts.write_text('1 2 8:1 / /data rw - xfs /dev/x rw\n2 3 0:2 / /data/share rw - nfs nas rw\n')
        self.assertTrue(mounted(Path('/data/users/alice'),mounts))
        self.assertTrue(mounted(Path('/data/share/datasets'),mounts))
        self.assertFalse(mounted(Path('/data/share_cold/public/alice'),mounts))
        mounts.write_text('1 2 0:1 / /data/share_cold ro - fuse.ossfs cold rw\n')
        self.assertTrue(mounted(Path('/data/share_cold/public/alice'),mounts))
        self.assertFalse(mounted(Path('/data/share/models'),mounts))
        self.finish()
        old=tree.saved(self.state,self.root,'')
        tree.enqueue(self.state,self.root['id'],'')
        with patch('storage_tree_full.mounted',side_effect=[True,False]):
            failed=run_once(self.state,'local',measure,work_dir=self.work,full_helpers=self.helpers)
        self.assertEqual(failed['scan_status'],'mount_unavailable')
        self.assertEqual(tree.saved(self.state,self.root,''),old)

    def test_oss_inode_refresh_on_resume_listing_and_publish(self):
        self.root['storage_tier']='cold'
        nested=self.data/'nested'
        nested.mkdir()
        (nested/'payload').write_bytes(b'abc')
        scan(self.db,self.root,'','generation',self.helpers,stop_after_directories=1)
        with connect(self.db) as db:
            db.execute("UPDATE entries SET inode='-1'")
        db.close()
        with patch('storage_tree_full.OSS_MOUNT',self.base):
            result=scan(self.db,self.root,'','generation',self.helpers)
        self.assertEqual(result['status'],'complete')
        self.assertEqual(result['counts']['entries'],2)
        self.assertEqual(result['current']['logical_bytes'],3)

    def test_oss_recheck_never_accepts_changed_metadata_links_or_other_volumes(self):
        self.root['storage_tier']='cold'
        for name in ('device','mtime','uid','link','denied'):
            folder=self.data/name
            folder.mkdir()
            (folder/'payload').write_bytes(b'abc')
        scan(self.db,self.root,'','generation',self.helpers,stop_after_directories=1)
        with connect(self.db) as db:
            db.execute("UPDATE entries SET inode='-1' WHERE parent IS NOT NULL")
            db.execute("UPDATE entries SET device='-1' WHERE name='device'")
            db.execute("UPDATE entries SET data=json_set(data,'$.mtime_ns',-1) WHERE name='mtime'")
            db.execute("UPDATE entries SET data=json_set(data,'$.uid',-1) WHERE name='uid'")
        db.close()
        (self.data/'link').rename(self.base/'outside')
        (self.data/'link').symlink_to(self.base/'outside')
        @contextmanager
        def guarded(path,identity,**kwargs):
            if path.name=='denied':
                raise PermissionError(13,'fixture')
            with entries_at(path,identity,**kwargs) as result: yield result
        with patch('storage_tree_full.OSS_MOUNT',self.base):
            result=scan(self.db,self.root,'','generation',(guarded,tree_entry))
        self.assertEqual(result['counts']['files'],0)
        self.assertEqual(result['counts']['errors'],5)
        self.assertEqual(result['counts']['issue_reasons']['permission_denied'],1)
        self.assertEqual(result['status'],'partial')

    def test_oss_recheck_requires_both_mount_path_and_cold_registration(self):
        (self.data/'child').mkdir()
        for tier,mount in [('cold',self.base/'other'),('hot',self.base),('cold',self.base)]:
            path=self.work/(tier+'-'+mount.name+'.sqlite3')
            self.root['storage_tier']=tier
            scan(path,self.root,'','generation',self.helpers,stop_after_directories=1)
            with connect(path) as db:
                db.execute("UPDATE entries SET inode='-1'")
                if tier=='cold' and mount==self.base:
                    db.execute("UPDATE entries SET data=json_set(data,'$.uid',-1)")
            db.close()
            with patch('storage_tree_full.OSS_MOUNT',mount):
                self.assertEqual(scan(path,self.root,'','generation',self.helpers)['status'],'changed')

    def test_cold_object_sizes_and_error_categories(self):
        self.root['storage_tier']='cold'
        tree.write(self.state/'settings.json',dict(enabled=True,scan_mode='full',roots=[self.root]))
        for name in ['private','missing']:(self.data/name).mkdir()
        (self.data/'small').write_bytes(b'x')
        (self.data/'large').write_bytes(b'abc')
        @contextmanager
        def restricted(path,identity):
            if path.name=='private': raise PermissionError(13,'fixture')
            if path.name=='missing': raise FileNotFoundError(2,'fixture')
            with entries_at(path,identity) as result: yield result
        result=scan(self.db,self.root,'','generation',(restricted,tree_entry))
        self.assertEqual(result['counts']['issue_reasons'],{'permission_denied':1,'disappeared':1})
        publish(self.state,self.root,'',self.db,'generation',result)
        self.assertIsNone(tree.index(self.state)['roots'][0]['disk_bytes'])
        self.assertEqual(self.view()['items'][0]['name'],'large')
        self.assertEqual(self.view(sort='size_asc')['items'][0]['name'],'small')
        self.assertTrue(all(r['disk_bytes'] is None for r in self.view()['items']))
        self.assertEqual(self.view('private')['current']['error_code'],13)

    def test_restricted_metric_is_independent_not_browsable_and_identity_bound(self):
        self.root['shared']=True
        tree.write(self.state/'settings.json',dict(enabled=True,scan_mode='full',roots=[self.root]))
        for name in ('blocked','unknown'):(self.data/name).mkdir()
        (self.data/'regular').write_bytes(b'abc')
        @contextmanager
        def restricted(path,identity):
            if path.name in ('blocked','unknown'): raise PermissionError(13,'fixture')
            with entries_at(path,identity) as result: yield result
        result=scan(self.db,self.root,'','generation',(restricted,tree_entry))
        publish(self.state,self.root,'',self.db,'generation',result)
        st=(self.data/'blocked').stat()
        entry=dict(device=st.st_dev,inode=st.st_ino,uid=st.st_uid,disk_bytes=123456,
                   logical_bytes=55555,observed_at=tree.stamp())
        registry={self.root['id']:{'blocked':entry}}
        def update():tree.write(self.state/'restricted-totals.json',registry)
        update()
        for order in ('size','file_size'):
            rows=self.view(sort=order)['items']
            self.assertEqual([r['name'] for r in rows],['blocked','regular','unknown'])
            self.assertEqual(rows[0]['status'],'restricted_total')
            self.assertIsNone(rows[0]['uid'])
            self.assertEqual([r['name'] for r in self.view(sort=order+'_asc')['items']],['regular','blocked','unknown'])
        self.assertEqual(self.view()['current']['logical_bytes'],3)
        self.assertEqual(tree.index(self.state)['roots'][0]['restricted_count'],1)
        for path in ('blocked','blocked/secret'):
            with self.assertRaises(ValueError):self.view(path)
            with self.assertRaises(ValueError):tree.enqueue(self.state,self.root['id'],path)
        entry['inode']+=1
        update()
        self.assertEqual(self.view()['root']['restricted_count'],0)
        entry.update(inode=st.st_ino,observed_at='2000-01-01T00:00:00Z')
        update()
        self.assertEqual(self.view()['root']['restricted_count'],0)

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
        for sort in ('size','file_size','size_asc','file_size_asc'):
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
