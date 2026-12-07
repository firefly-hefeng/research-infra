"""Regression tests for immutable member bytes, safe filesystem publication, and entry-point scope."""
import concurrent.futures
import importlib.util
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'scripts/agent_rules.py'
if os.name=='posix':
    spec=importlib.util.spec_from_file_location('sounex_agent_rules_test',SOURCE)
    rules=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)


@unittest.skipUnless(os.name=='posix','Server rules use Linux directory descriptors and POSIX ACLs')
class AgentRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.root/'AGENTS.md'
        self.open_directory=rules.open_directory
        self.body='## Sounex\n\n复用共享资产。\n'.encode()
        # Root CI only: exercise ordinary file reads/writes inside its own temp fixture.
        # Privileged ancestor rejection is tested separately with the real effective UID.
        if os.geteuid()==0:
            self.stack=patch.object(rules,'open_directory',lambda p: os.open(p,rules.DIRECTORY))
            self.stack.start()
            self.addCleanup(self.stack.stop)

    def apply(self,apply=True,scope='project'):
        return rules.maintain(self.root,scope,self.body,apply)['status']

    def test_first_create_and_repeat_keep_file_and_time(self):
        self.assertEqual(self.apply(False),'created')
        self.assertFalse(self.path.exists())
        self.assertEqual(self.apply(),'created')
        st=self.path.stat();saved=self.path.read_bytes()
        self.assertEqual(st.st_uid,os.getuid())
        self.assertEqual(stat.S_IMODE(st.st_mode),0o644)
        self.assertEqual(self.apply(),'unchanged')
        self.assertEqual((self.path.stat().st_ino,self.path.stat().st_mtime_ns),(st.st_ino,st.st_mtime_ns))
        self.assertEqual(self.path.read_bytes(),saved)
        self.assertEqual(list(self.root.iterdir()),[self.path])

    def test_actual_blank_file_and_private_global(self):
        self.assertEqual(self.apply(scope='global'),'created')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.path.write_bytes(b'')
        self.assertEqual(self.apply(scope='global'),'updated')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.assertEqual(self.path.read_bytes().count(rules.MARK),2)

    def test_update_preserves_crlf_mode_user_xattr_and_trailing_notes(self):
        before=b'\xef\xbb\xbf# Member\r\n\r\nKeep.\r\n'
        self.path.write_bytes(before);self.path.chmod(0o640)
        os.setxattr(self.path,'user.sounex-check',b'original')
        self.apply()
        first=self.path.read_bytes()
        self.assertTrue(first.startswith(before))
        self.assertNotIn(b'\n',first.replace(b'\r\n',b''))
        tail=b'\r\n# A later member note\r\n'
        self.path.write_bytes(first+tail);self.body=b'New version\n'
        self.assertEqual(self.apply(False),'updated')
        self.assertEqual(self.path.read_bytes(),first+tail)
        self.assertEqual(self.apply(),'updated')
        out=self.path.read_bytes()
        self.assertTrue(out.startswith(before));self.assertTrue(out.endswith(tail))
        self.assertEqual(os.getxattr(self.path,'user.sounex-check'),b'original')
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o640)

    def test_existing_named_acl_is_preserved(self):
        self.path.write_bytes(b'# before\n')
        uid=65533 if os.getuid()!=65533 else 65532
        acl=struct.pack('<I',2)+b''.join(struct.pack('<HHI',*row) for row in [
            (1,6,0xffffffff),(2,0,uid),(4,4,0xffffffff),(16,4,0xffffffff),(32,0,0xffffffff)])
        try:
            os.setxattr(self.path,'system.posix_acl_access',acl)
        except OSError as exc:
            self.skipTest(str(exc))
        original=os.getxattr(self.path,'system.posix_acl_access')
        self.apply()
        self.assertEqual(os.getxattr(self.path,'system.posix_acl_access'),original)

    def test_override_lowercase_and_link_conflicts(self):
        for alias in ('agents.md','AGENTS.override.md','Agents.Override.md'):
            p=self.root/alias;p.touch()
            with self.assertRaises(rules.Conflict):
                self.apply()
            self.assertFalse(self.path.exists());p.unlink()
        foreign=self.root/'ordinary';foreign.write_bytes(b'keep')
        self.path.symlink_to(foreign)
        with self.assertRaises(rules.Conflict):self.apply()
        self.path.unlink();os.link(foreign,self.path)
        with self.assertRaises(rules.Conflict):self.apply()
        self.assertEqual(foreign.read_bytes(),b'keep')

    def test_directory_symlink_is_never_followed(self):
        saved=self.root
        self.root=saved/'linked'
        p=saved/'actual';p.mkdir();self.root.symlink_to(p,target_is_directory=True)
        with self.assertRaises(OSError):self.apply()
        self.assertFalse((p/'AGENTS.md').exists())

    def test_markers_and_encoding_must_be_unambiguous(self):
        for raw in [b'<!-- sounex-skill:project:begin -->\n',
                    b'<!-- sounex-skill:global:begin -->\n<!-- sounex-skill:global:end -->',
                    b'<!-- SOUNEX-SKILL:PROJECT:END -->\n',
                    b'<!-- sounex-skill:project:begin -->garbage',bytes([255,0,1])]:
            self.path.write_bytes(raw)
            with self.assertRaises(rules.Conflict):self.apply()
            self.assertEqual(self.path.read_bytes(),raw)

    def test_parallel_first_publication_and_update(self):
        for mode in ['create','update']:
            if mode=='update':self.body=b'Version 2\n'
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                states=list(pool.map(lambda _:self.apply(),range(16)))
            self.assertEqual(states.count('created' if mode=='create' else 'updated'),1)
            self.assertEqual(states.count('unchanged'),15)
            self.assertEqual(self.path.read_bytes().count(rules.MARK),2)

    def test_explicit_server_and_member_scope(self):
        user=type('User',(),dict(pw_name='member',pw_dir='/home/member',pw_uid=1027,pw_gid=1027,pw_shell='/bin/bash'))
        ctx={'node':'101','shared_accounts':['rmp','root']}
        db={'accounts':{},'auto_bindings':[{'account':'member','uid':1027,'scope':'101'}]}
        self.assertTrue(rules.confirmed_member(user,ctx,db))
        db['auto_bindings'][0]['uid']=1000
        self.assertFalse(rules.confirmed_member(user,ctx,db))
        with patch.object(rules,'workspace_member',return_value=True):
            self.assertTrue(rules.confirmed_member(user,ctx,{'accounts':{},'auto_bindings':[]}))
            user.pw_shell='/sbin/nologin'
            self.assertFalse(rules.confirmed_member(user,ctx,db))
            user.pw_shell='/bin/bash'
        ctx['shared_accounts'].append('member')
        self.assertFalse(rules.confirmed_member(user,ctx,{'accounts':{'member':['M']}}))
        with patch.dict(os.environ,{'CODEX_HOME':'/unrelated/location'}):
            self.assertFalse(rules.member_global(user,Path('/unrelated/location')))
        with patch.object(rules,'server_context',return_value=None):
            self.assertEqual(rules.after_local_configuration(self.root,self.root),{'state':'not_a_lab_server'})
        with patch.object(rules.os,'geteuid',return_value=0):
            with self.assertRaisesRegex(rules.Conflict,'privileged_ancestor_not_trusted'):
                self.open_directory(Path('/tmp'))

if __name__=='__main__':
    unittest.main()
