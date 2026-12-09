import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(BASE))
import install

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

team=load('workflow_team',BASE/'deploy-team.py')
bundle=load('workflow_team_bundle',BASE/'sounex-skill/scripts/bundle.py')


class TeamInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve();self.home=self.base/'member'
        self.opt=self.base/'opt';self.opt.mkdir()
        self.archive=self.base/'release.zip';bundle.build(self.archive)
        self.digest=hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.contents,self.manifest,self.names=install.package(self.archive,self.digest)
        # The test runs as a normal developer; privileged path checks are tested separately.
        self.admin=patch.object(team,'safe_admin_path');self.admin.start();self.addCleanup(self.admin.stop)
        self.target=team.materialize(self.opt,self.contents,self.manifest,self.digest)
        team.activate(self.opt,self.target);self.root=self.opt/'current'

    def attach(self,check=False):
        return install.shared_links(self.home,self.root,self.names,team.CLIENTS,check)

    def test_migrate_private_install_repeat_and_preserve_mlflow(self):
        old=install.install(self.archive,self.digest,self.home,team.CLIENTS)
        mlflow=self.home/'.codex/skills/lab-mlflow';mlflow.symlink_to('/opt/lab-mlflow')
        self.attach(True)
        self.assertEqual((self.home/'.codex/skills/sounex-skill').resolve(),Path(old['root']))
        self.attach();self.assertEqual(self.attach()['links'],3 * len(self.names))
        self.assertTrue(Path(old['root']).is_dir())
        self.assertEqual(str(mlflow.readlink()),'/opt/lab-mlflow')
        for client in team.CLIENTS:
            for name in self.names:
                p=self.home/('.'+client)/'skills'/name
                self.assertTrue(p.is_symlink());self.assertTrue((p/'SKILL.md').is_file())
                self.assertIn(str(self.root),str(p.readlink()))

    def test_foreign_conflict_prevents_all_writes(self):
        foreign=self.home/'.claude/skills/lab-project-review';foreign.mkdir(parents=True)
        (foreign/'SKILL.md').write_text('personal')
        with self.assertRaisesRegex(ValueError,'同名'):self.attach()
        self.assertFalse((self.home/'.codex').exists())
        self.assertEqual((foreign/'SKILL.md').read_text(),'personal')

    def test_readonly_preflight_does_not_create_home(self):
        self.assertTrue(self.attach(True)['checked_only'])
        self.assertFalse(self.home.exists())

    def test_central_upgrade_updates_all_links_and_retains_old_release(self):
        self.attach();old=self.target
        changed=dict(self.contents);changed['SKILL.md']+=b'\nnew\n'
        new=team.materialize(self.opt,changed,self.manifest,'f'*64)
        team.activate(self.opt,new)
        self.assertEqual((self.home/'.codex/skills/sounex-skill').resolve(),new)
        self.assertTrue(old.is_dir())
        self.assertEqual(team.materialize(self.opt,changed,self.manifest,'f'*64),new)
        (new/'SKILL.md').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'被修改'):
            team.materialize(self.opt,changed,self.manifest,'f'*64)

    def test_directory_itself_is_configurable_and_complete(self):
        for _ in range(2):
            team.publish_distribution(self.opt,self.archive,self.digest,self.manifest,self.contents)
        descriptor = json.loads((self.opt/'release.json').read_text())
        contents, manifest, _ = install.package(self.opt/descriptor['archive'], descriptor['sha256'])
        self.assertEqual(manifest['name'], 'sounex-skill')
        self.assertEqual((self.opt/'SKILL.md').read_bytes(), contents['SKILL.md'])
        self.assertTrue((self.opt/'dependencies/lab-mlflow/scripts/tracking.py').is_file())
        self.assertTrue((self.opt/'configure.py').is_file())

    def test_unmanaged_central_pointer_is_not_replaced(self):
        self.root.unlink();self.root.mkdir();(self.root/'personal').write_text('keep')
        with self.assertRaisesRegex(ValueError,'非托管'):team.activate(self.opt,self.target)
        self.assertEqual((self.root/'personal').read_text(),'keep')

    def test_one_click_prefers_shared_and_refuses_descriptor_mismatch(self):
        (self.base/'release.json').write_text(json.dumps(dict(archive='release.zip',sha256=self.digest)))
        with patch.object(install,'require_server',return_value='101'), \
             patch.object(install,'BASE',self.base),patch.object(install,'SHARED',self.root), \
             patch.object(Path,'home',return_value=self.home),patch.object(sys,'argv',['install.py']), \
             contextlib.redirect_stdout(io.StringIO()):
            install.main()
            self.assertEqual((self.home/'.codex/skills/sounex-skill').readlink(),self.root)
            marker=self.target.parent/'.workflow-install.json'
            marker.write_text(json.dumps(dict(sha256='0'*64)))
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as error:
                install.main()
            self.assertEqual(error.exception.code,1)

    def test_admin_rejects_symlink_path(self):
        self.admin.stop()
        malicious=self.base/'redirect';malicious.symlink_to(self.opt)
        with self.assertRaisesRegex(ValueError,'软链接'):team.safe_admin_path(malicious)


if __name__=='__main__':unittest.main()
