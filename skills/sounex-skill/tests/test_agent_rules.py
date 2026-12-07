"""Regression tests for immutable member bytes, safe filesystem publication, and entry-point scope."""
import concurrent.futures
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE=Path(__file__).resolve().parents[1]/'scripts/agent_rules.py'
spec=importlib.util.spec_from_file_location('sounex_agent_rules_test',SOURCE)
rules=importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)


@unittest.skipUnless(sys.platform.startswith('linux'),'Linux lab-server ownership and ACL tests')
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

    def test_automatic_project_requires_published_node_path_and_owner(self):
        fixture = self.root / 'fixture'
        project = self.root / 'MiXeD-项目'
        release = self.root / 'model-release'
        for path in (fixture/'references', fixture/'assets', project, release):
            path.mkdir(parents=True)
        (fixture/'assets/agents-project.md').write_bytes(self.body)
        (release/'sounex-project.json').write_text('{"visibility":"team"}')
        (release/'.research-notebook.json').write_text('{"project_id":"registered"}')
        inventory = fixture/'references/project-rule-scope.json'
        user = rules.pwd.getpwuid(os.geteuid())
        digest = hashlib.sha256(project.as_posix().encode('utf-8')).hexdigest()
        target = {'scope': '101', 'path_sha256': digest, 'uid': user.pw_uid}

        with patch.object(rules, 'ROOT', fixture), patch.object(rules, 'project_root', side_effect=lambda cwd,*_:cwd):
            def check(cwd=project, node='101'):
                return rules.automatic_project_rules(cwd, user, {'node':node}, {})

            for value in (None, '{', '{"schema_version":2,"targets":[]}', '{"schema_version":1,"targets":{}}'):
                if value is not None:
                    inventory.write_text(value)
                self.assertEqual(check()['reason'], 'project_rule_scope_unavailable')
            for changes in ({'uid':user.pw_uid + 1}, {'scope':'47'}, {'path_sha256':digest.upper()}):
                inventory.write_text(json.dumps({'schema_version':1,'targets':[{**target, **changes}]}))
                self.assertEqual(check()['reason'], 'project_outside_rule_scope')
            self.assertFalse((project/'AGENTS.md').exists())
            inventory.write_text(json.dumps({'schema_version':1,'targets':[target]}))
            other_user = Mock(pw_uid=user.pw_uid+1)
            denied = rules.automatic_project_rules(project, other_user, {'node':'101'}, {})
            self.assertEqual(denied['reason'], 'project_owner_mismatch')
            for _ in range(2):
                self.assertEqual(check(release)['reason'], 'project_outside_rule_scope')
            self.assertFalse((release/'AGENTS.md').exists())
            self.assertEqual(check()['status'], 'created')
            saved = (project/'AGENTS.md').stat()
            self.assertEqual(check(node='47')['reason'], 'project_outside_rule_scope')
            self.assertEqual(check()['status'], 'unchanged')
            inventory.write_text(json.dumps({'schema_version':1,'targets':[{**target, 'scope':'shared'}]}))
            for node in ('101','47'):
                self.assertEqual(check(node=node)['status'], 'unchanged')
            self.assertEqual((project/'AGENTS.md').stat().st_mtime_ns, saved.st_mtime_ns)

            # Direct owner-issued maintenance is independent of the automatic inventory.
            with patch.object(rules, 'server_context', return_value=({'node':'101'}, {})):
                dest = io.StringIO()
                with contextlib.redirect_stdout(dest):
                    self.assertEqual(rules.main(['--scope','project','--directory',str(release),'--apply']), 0)
                self.assertEqual(json.loads(dest.getvalue())[0]['status'], 'created')

    def test_automatic_project_still_requires_current_access_after_approval(self):
        user = rules.pwd.getpwuid(os.geteuid())
        project = self.root/'approved'
        home = self.root/'codex-home'
        installed = self.root/'skill'
        project.mkdir()
        home.mkdir()
        inventory = installed/'references/project-rule-scope.json'
        inventory.parent.mkdir(parents=True)
        inventory.write_text(json.dumps({'schema_version':1, 'targets':[{
            'scope':'101','path_sha256':hashlib.sha256(project.as_posix().encode()).hexdigest(),
            'uid':user.pw_uid}]}))
        ctx = ({'node':'101'}, {})
        for failing_check in ('check_location','resolve'):
            ml = {'nearest':Mock(return_value=(project,set(),[])), 'check_location':Mock(), 'resolve':Mock()}
            ml[failing_check].side_effect = PermissionError('no longer authorized')
            with (patch.object(rules, 'ROOT', installed), patch.object(rules, 'server_context', return_value=ctx),
                  patch.object(rules, 'confirmed_member', return_value=True), patch.object(rules.runpy,'run_path',return_value=ml),
                  patch.object(rules, 'member_global', return_value=True), patch.object(rules, 'safe_result') as maintain):
                maintain.return_value = {'scope':'global','status':'unchanged'}
                result = rules.after_local_configuration(home, project)
                self.assertEqual(result['state'], 'checked')
                self.assertEqual(result['targets'][0], {'scope':'global','status':'unchanged'})
                self.assertEqual(result['targets'][1], {'scope':'project','status':'skipped',
                                                        'reason':'project_access_unverified','applied':False})
                ml[failing_check].assert_called_once()
                maintain.assert_called_once_with(home,'global',True)
        self.assertFalse((project / rules.CANONICAL).exists())

    def test_explicit_server_new_project_and_current_prohibitions(self):
        user = rules.pwd.getpwuid(os.geteuid())
        home = self.root / user.pw_name
        projects = home / 'projects'
        projects.mkdir(parents=True)
        fresh = projects / 'new-study'
        fresh.mkdir()
        existing = projects / 'upstream'
        existing.mkdir()
        (existing / 'README.md').touch()
        elsewhere = home / 'other'
        elsewhere.mkdir()
        with patch.object(rules, 'MEMBER_WORKSPACES', self.root), patch.object(rules, 'project_root', return_value=None):
            def explicit(path):
                return rules.selected_server_project(path, user, {'node':'101'}, {})
            self.assertEqual(explicit(fresh)['status'], 'created')
            (fresh / 'train.py').touch()
            self.assertEqual(explicit(fresh)['status'], 'unchanged')
            self.assertEqual(explicit(existing)['reason'], 'unregistered_existing_directory')
            self.assertEqual(explicit(elsewhere)['reason'], 'project_outside_rule_scope')
            with patch.object(rules, 'project_root', side_effect=ValueError('withheld')):
                self.assertEqual(explicit(fresh)['reason'], 'project_access_unverified')
            with patch.object(rules, 'project_root', return_value=existing), patch.object(
                    rules, 'automatic_project_rules', return_value=rules.skipped('project_outside_rule_scope')) as reviewed:
                self.assertEqual(explicit(existing)['reason'], 'project_outside_rule_scope')
                reviewed.assert_called_once()
        self.assertFalse((existing / rules.CANONICAL).exists())
        self.assertFalse((elsewhere / rules.CANONICAL).exists())

class MemberClientRulesTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.base = Path(fixture.name).resolve()
        self.home = self.base / 'client'
        self.project = self.base / 'study'
        self.home.mkdir()
        self.project.mkdir()
        patched = patch.object(rules, 'server_context', return_value=None)
        patched.start()
        self.addCleanup(patched.stop)
        if os.name == 'posix' and os.geteuid() == 0:
            opened = patch.object(rules, 'open_directory', lambda p: os.open(p, rules.DIRECTORY))
            opened.start()
            self.addCleanup(opened.stop)

    def configure(self, **kw):
        return rules.after_configuration(self.home, self.project, **kw)['targets']

    def test_member_global_and_explicit_new_workspace_preserve_original(self):
        existing = self.project / rules.CANONICAL
        prefix = b'\xef\xbb\xbf# Member\r\nKeep my notes.\r\n'
        existing.write_bytes(prefix)
        states = self.configure(project_root=self.project)
        self.assertEqual([r['status'] for r in states], ['created','updated'])
        out = existing.read_bytes()
        self.assertTrue(out.startswith(prefix))
        self.assertNotIn(b'\n', out.replace(b'\r\n',b''))
        stamps = [(p / rules.CANONICAL).stat().st_mtime_ns for p in (self.home,self.project)]
        self.assertEqual([r['status'] for r in self.configure(project_root=self.project)], ['unchanged']*2)
        self.assertEqual(stamps, [(p / rules.CANONICAL).stat().st_mtime_ns for p in (self.home,self.project)])
        self.assertEqual(existing.read_bytes(), out)

    def test_only_explicit_or_codex_trusted_root_and_never_release(self):
        self.assertEqual(self.configure()[1]['status'],'skipped')
        self.assertFalse((self.project / rules.CANONICAL).exists())
        (self.home / 'config.toml').write_text('[projects.' + json.dumps(str(self.project)) +
                                               ']\ntrust_level = "trusted"\n', encoding='utf-8')
        child = self.project / 'src'
        child.mkdir()
        found = rules.after_configuration(self.home, child)['targets']
        self.assertEqual(found[1]['directory'], str(self.project))
        self.assertEqual(found[1]['status'],'created')
        self.assertFalse((child / rules.CANONICAL).exists())
        denied = rules.after_configuration(self.home, child, excluded_roots=[self.project])['targets']
        self.assertEqual(denied[1]['reason'],'excluded_project_directory')
        release_dir = self.base / 'download'
        release_dir.mkdir()
        for f in ('release.json','configure.py'): (release_dir / f).touch()
        self.assertEqual(self.configure(project_root=release_dir)[1]['reason'],'excluded_project_directory')
        misplaced = rules.after_configuration(release_dir, self.project)['targets']
        self.assertEqual(misplaced[0]['reason'],'excluded_global_directory')
        self.assertFalse((release_dir / rules.CANONICAL).exists())
        with patch.object(Path, 'home', return_value=self.base):
            selected = self.configure(project_root=self.project, excluded_roots=[self.base])
        self.assertEqual([t['status'] for t in selected], ['unchanged','unchanged'])
        generic = self.base / 'empty'
        generic.mkdir()
        result = rules.after_configuration(None, release_dir, project_root=generic)['targets']
        self.assertEqual([(t['scope'],t['status']) for t in result], [('project','created')])
        self.assertFalse((release_dir / rules.CANONICAL).exists())

    def test_conflicting_instructions_or_concurrent_publish(self):
        f = self.project / rules.CANONICAL
        f.write_bytes(b'<!-- sounex-skill:project:begin -->\n')
        self.assertEqual(self.configure(project_root=self.project)[1]['reason'],'ambiguous_managed_markers')
        self.assertEqual(f.read_bytes(), b'<!-- sounex-skill:project:begin -->\n')
        f.unlink()
        override = self.project / 'AGENTS.override.md'
        override.touch()
        self.assertEqual(self.configure(project_root=self.project)[1]['reason'],'override_present')
        override.unlink()
        def publish(_):
            return rules.maintain(self.project, 'project', b'new guidance', True)['status']
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            states = list(pool.map(publish, range(12)))
        self.assertEqual(sorted(states), ['created']+['unchanged']*11)
        self.assertEqual(f.read_bytes().count(rules.MARK), 2)
        self.assertEqual(list(self.project.iterdir()), [f])

    @unittest.skipUnless(os.name == 'nt', 'NTFS identity, access control and alternate streams')
    def test_windows_retains_dacl_and_alternate_stream_rejects_junction(self):
        f = self.project / rules.CANONICAL
        f.write_bytes(b'Keep me\r\n')
        stream = Path(str(f) + ':sounex-test')
        stream.write_bytes(b'member metadata')
        subprocess.run(['icacls.exe',str(f),'/inheritance:d'], check=True, stdout=subprocess.DEVNULL)
        def acl():
            return subprocess.check_output(['icacls.exe', str(f)])
        before = acl()
        self.assertEqual(self.configure(project_root=self.project)[1]['status'],'updated')
        self.assertEqual(acl(), before)
        self.assertEqual(stream.read_bytes(), b'member metadata')
        other = self.base / 'elsewhere'
        other.mkdir()
        alias = self.base / 'alias'
        # PowerShell's native junction creation works without symlink privileges.
        env = dict(os.environ, SOUNEX_TEST_ALIAS=str(alias), SOUNEX_TEST_OTHER=str(other))
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                        '$null = New-Item -ItemType Junction -Path $env:SOUNEX_TEST_ALIAS -Target $env:SOUNEX_TEST_OTHER'],
                       env=env,check=True)
        self.assertEqual(self.configure(project_root=alias)[1]['status'], 'conflict')
        self.assertFalse((other / rules.CANONICAL).exists())

    @unittest.skipUnless(sys.platform == 'darwin', 'Native macOS extended ACLs and xattrs')
    def test_darwin_retains_native_acl_and_extended_attributes(self):
        f = self.project / rules.CANONICAL
        f.write_bytes(b'Member note\n')
        subprocess.run(['/bin/chmod','+a','everyone allow readattr,readextattr,readsecurity',str(f)],check=True)
        subprocess.run(['/usr/bin/xattr','-w','org.sounex.test','member-data',str(f)],check=True)
        def access():
            return subprocess.check_output(['/bin/ls','-le',str(f)]).splitlines()[1:]
        acl = access()
        self.assertTrue(acl)
        self.assertEqual(self.configure(project_root=self.project)[1]['status'],'updated')
        self.assertEqual(access(),acl)
        self.assertEqual(subprocess.check_output(['/usr/bin/xattr','-p','org.sounex.test',str(f)]).strip(),b'member-data')


if __name__=='__main__':
    unittest.main()
