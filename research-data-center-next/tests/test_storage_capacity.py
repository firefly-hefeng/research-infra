from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import storage_tree as t
import storage_tree_full as f
from tools import storage_tree_capacity as c, storage_tree_summary as summary
from tools.storage_tree_worker import run_once


class FolderSizes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / 'data'
        self.data.mkdir()
        self.state = self.base / 'state'
        self.work = self.base / 'work'
        self.root = dict(path=str(self.data), id=t.digest('101:' + str(self.data)), node='101',
                         shared=False, projects=[])
        t.write(self.state/'settings.json', dict(enabled=True, scan_mode='full',
                                                directory_depth=3, roots=[self.root]))
        run_once(self.state, '101')
        path = str(self.base / 'read.sock')
        self.sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.sock.close)
        self.sock.bind(path)
        self.sock.listen(1)
        for p in (patch.object(summary,'SOCKET',path),
                  patch.object(c,'root_for',self.approved),
                  patch.object(c,'check_mount',lambda fd,m:c.mount_id(fd))):
            p.start()
            self.addCleanup(p.stop)

    def approved(self, identifier):
        if identifier != self.root['id']:
            raise ValueError()
        return str(self.data)

    def scan(self):
        failures = []
        def respond():
            try:
                with self.sock.accept()[0] as conn:
                    c.serve(conn)
            except Exception as exc:
                failures.append(exc)
        thread=threading.Thread(target=respond,daemon=True)
        thread.start()
        t.enqueue(self.state,self.root['id'],'')
        result=run_once(self.state,'101',work_dir=self.work)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures,[])
        self.assertEqual(result['status'],'complete')
        return t.saved(self.state,self.root,'')

    def test_only_folder_rows_with_complete_deep_totals(self):
        deep=self.data/'a/b/c/cannot-index/e'
        deep.mkdir(parents=True)
        (deep/'secret.bin').write_bytes(b'x'*73)
        os.link(deep/'secret.bin',deep/'second-name')
        (self.data/'top.bin').write_bytes(b'abc')
        (self.data/'empty').mkdir()
        (self.data/'alias').symlink_to(deep,target_is_directory=True)
        (self.data/'TF-BS').mkdir()
        (self.data/'TF-BS'/'ignored').write_bytes(b'ignore')
        head=self.scan()
        self.assertEqual(head['current']['logical_bytes'],76)
        self.assertEqual(head['counts']['entries'],4)
        path=self.state/'snapshots'/head['database']
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute('SELECT max(depth),count(*),count(distinct kind) FROM entries').fetchone(),(3,5,1))
        db.close()
        for name in (b'cannot-index',b'secret.bin',b'top.bin',b'second-name',b'alias',b'TF-BS'):
            self.assertNotIn(name,path.read_bytes())
        view=t.directory(self.state,t.settings(self.state),self.root['id'],'a/b')
        self.assertEqual(view['items'][0]['logical_bytes'],73)
        with self.assertRaises(ValueError):
            t.directory(self.state,t.settings(self.state),self.root['id'],'a/b/c')

    def test_no_names_in_privileged_response_and_no_restricted_descendants(self):
        hidden=self.data/'restricted'/'never-publish'
        hidden.mkdir(parents=True)
        (hidden/'secret').write_bytes(b'abc')
        records=[]
        with c.anchor(str(self.data)) as (fd,m):
            c.measure(fd,m,False,records.append)
        for name in ('restricted','never-publish','secret'):
            self.assertNotIn(name,json.dumps(records))
        with patch.object(summary.os,'access',return_value=False):
            head=self.scan()
        self.assertEqual(head['counts']['restricted'],1)
        self.assertEqual(head['current']['logical_bytes'],3)
        self.assertNotIn(b'never-publish',(self.state/'snapshots'/head['database']).read_bytes())
        cfg=t.settings(self.state)
        row=t.directory(self.state,cfg,self.root['id'])['items'][0]
        self.assertEqual((row['status'],row['logical_bytes'],row['included_in_parent']),('restricted_total',3,True))
        with self.assertRaises(ValueError):
            t.directory(self.state,cfg,self.root['id'],'restricted')

    def test_request_and_scope_guards(self):
        for n,p in [('101','/etc'),('101','/data/users/root'),('101','/data/users/a/..'),
                    ('47','/data/share/models'),('101','/data/share_cold/public/rmp/other')]:
            self.assertFalse(c.allowed(n,p))
        self.assertTrue(c.allowed('101','/data/share_cold/public/rmp/library-20261130'))
        self.assertTrue(c.allowed('47','/data/users/alice'))
        a,b=socket.socketpair()
        with a,b:
            a.sendall(b'/data/users/alice\n')
            with self.assertRaises(ValueError):
                c.serve(b)
        (self.base/'alias').symlink_to(self.data,target_is_directory=True)
        with self.assertRaises(OSError):
            with c.anchor(str(self.base/'alias')):
                self.fail()

    def test_failed_or_mismatched_scan_does_not_publish(self):
        (self.data/'child').mkdir()
        head=self.scan()
        job=t.job_status(self.state,self.root,'')
        job['status']='queued'
        t.write(self.state/'jobs'/(job['id']+'.json'),job)
        with patch.object(summary,'read_totals',return_value=({},'wrong')):
            result=run_once(self.state,'101',work_dir=self.work)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(t.saved(self.state,self.root,''),head)
