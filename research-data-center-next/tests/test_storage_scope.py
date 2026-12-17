import hashlib
from pathlib import Path
import tempfile
import unittest
import storage_tree as tree
from tools.storage_tree_worker import configure_scope,queue_all,import_totals


class ScopeTests(unittest.TestCase):
    def test_only_complete_approved_aggregate_batch_can_be_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            roots=tree.member_roots({'101':['alice'],'47':['bob']})
            tree.write(state/'settings.json',dict(enabled=True,scan_mode='full',roots=roots))
            inventory=[dict(root='/data/share/datasets',relative='locked',device=1,inode=20,uid=4,mode=448)]
            row=dict(id=hashlib.sha256(b'/data/share/datasets/locked').hexdigest(),status='complete',
                     observed_at=tree.stamp(),disk_bytes=4096,logical_bytes=3)
            target=state/'restricted-totals.json'
            self.assertEqual(import_totals(state,inventory,[row])['measured'],1)
            self.assertFalse(target.exists())
            import_totals(state,inventory,[row],apply=True)
            initial=target.read_bytes()
            for bad in ([],[row,row],[dict(row,disk_bytes=-1)],[dict(row,status='unavailable')]):
                with self.assertRaises(ValueError):
                    import_totals(state,inventory,bad,apply=True)
                self.assertEqual(initial,target.read_bytes())

    def test_only_explicit_cold_member_or_public_library_once(self):
        members = {'101':['alice'], '47':['bob']}
        base = '/data/share_cold/'
        paths = [base+'public/bob', base+'public/rmp/library-20261130', base+'datasets', base+'models']
        roots = tree.member_roots(members, paths)
        cold = [r for r in roots if r.get('storage_tier') == 'cold']
        self.assertCountEqual([r['path'] for r in cold], paths)
        self.assertTrue(all(r['node']=='101' and r['shared'] for r in cold))
        self.assertEqual([r for r in roots if r not in cold], tree.member_roots(members))
        for bad in ('', 'public/rmp', 'public/root', 'public/missing', 'public/bob/..', 'bench',
                    'public/rmp/doctor-20261217', 'public/rmp/library-20261130/../secret'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                tree.member_roots(members, [base + bad])
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            tree.write(state/'settings.json',dict(enabled=True,scan_mode='full',roots=roots))
            self.assertEqual(configure_scope(state,members)['removed'],[])
            self.assertEqual(len(configure_scope(state,members,cold_paths=[])['removed']),4)

    def test_only_member_and_key_roots_no_nested_or_system(self):
        roots=tree.member_roots({'101':['alice','bob'],'47':['alice']})
        self.assertEqual(len(roots),7)
        self.assertTrue({"/data/share/bench", "/data/share/incoming"}.isdisjoint({r["path"] for r in roots}))
        self.assertEqual(sum(r['path']=='/data/share/public/alice' for r in roots),1)
        self.assertFalse(any(r['path'] in ['/','/data','/etc','/home','/data/share'] for r in roots))
        for bad in ['../alice','root','rmp','alice/project','ALICE']:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                tree.member_roots({'101':[bad],'47':['alice']})

    def test_scope_apply_hides_old_roots_retains_evidence_and_cancels_jobs(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            old=dict(node='101',path='/data/users/alice/projects/p',projects=['P'])
            old['id']=tree.digest('101:'+old['path'])
            tree.write(state/'settings.json',dict(enabled=True,scan_mode='full',roots=[old]))
            tree.write(state/'heads'/(old['id']+'.json'),{'evidence':'preserve'})
            queue_all(state)
            inventory={'101':['alice'],'47':['alice']}
            configure_scope(state,inventory)
            self.assertEqual(len(tree.settings(state)['roots']),1)
            with tree.lock(state/('worker-'+tree.digest('47')+'.lock')):
                with self.assertRaises(BlockingIOError):configure_scope(state,inventory,True)
            configure_scope(state,inventory,True)
            self.assertEqual(tree.job_status(state,old,'')['status'],'cancelled')
            self.assertTrue((state/'heads'/(old['id']+'.json')).is_file())
            self.assertNotIn(old['id'],[r['id'] for r in tree.index(state)['roots']])
            self.assertEqual(queue_all(state,if_idle=True)['queued'],5)
            root=next(r for r in tree.settings(state)['roots'] if r['path']=='/data/users/alice' and r['node']=='101')
            self.assertEqual(root['projects'],['P'])
            with self.assertRaises(ValueError):tree.directory(state,tree.settings(state),old['id'])


if __name__=='__main__':unittest.main()
