import importlib.util
import hashlib
from pathlib import Path
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[2]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
installer=load('workflow_install',BASE/'install.py')
bundle=load('workflow_bundle_install',BASE/'research-workflow/scripts/bundle.py')


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.home=self.base/'member';self.archive=self.base/'release.zip'
        bundle.build(self.archive);self.digest=hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def install(self):
        return installer.install(self.archive,self.digest,self.home,['codex','agents','claude'])

    def test_all_stages_discoverable_idempotent_and_original_mlflow_untouched(self):
        old=self.home/'.codex/skills/lab-mlflow';old.mkdir(parents=True)
        (old/'SKILL.md').write_text('existing')
        result=self.install()
        self.assertEqual(result,self.install())
        for client in result['clients']:
            for name in result['skills']:
                path=self.home/('.'+client)/'skills'/name
                self.assertTrue(path.is_symlink());self.assertTrue((path/'SKILL.md').is_file())
                if name!='research-workflow':
                    self.assertTrue((path/'../../references/execution.md').is_file())
        self.assertEqual((old/'SKILL.md').read_text(),'existing')
        self.assertTrue(bundle.validate(Path(result['root']))['valid'])

    def test_foreign_skill_conflict_does_not_partially_install(self):
        foreign=self.home/'.claude/skills/lab-project-review';foreign.mkdir(parents=True)
        (foreign/'SKILL.md').write_text('mine')
        with self.assertRaisesRegex(ValueError,'同名'):self.install()
        self.assertFalse((self.home/'.codex/skills/research-workflow').exists())
        self.assertEqual((foreign/'SKILL.md').read_text(),'mine')

    def test_bad_digest_and_modified_install_rejected(self):
        with self.assertRaises(ValueError):
            installer.install(self.archive,'0'*64,self.home,['codex'])
        result=self.install();Path(result['root'],'SKILL.md').write_text('changed')
        with self.assertRaisesRegex(ValueError,'被修改'):self.install()

    def test_update_keeps_old_release(self):
        first=self.install()
        import zipfile,json
        with zipfile.ZipFile(self.archive) as z:files={n:z.read(n) for n in z.namelist()}
        files['research-workflow/SKILL.md']+=b'\nUpdated release\n'
        receipt=json.loads(files['research-workflow/source-info.json'])
        receipt['files']['SKILL.md']=hashlib.sha256(files['research-workflow/SKILL.md']).hexdigest()
        files['research-workflow/source-info.json']=json.dumps(receipt).encode()
        second=self.base/'second.zip'
        with zipfile.ZipFile(second,'w') as z:
            for n,v in files.items():z.writestr(n,v)
        result=installer.install(second,hashlib.sha256(second.read_bytes()).hexdigest(),self.home,['codex'])
        self.assertNotEqual(first['root'],result['root']);self.assertTrue(Path(first['root']).is_dir())


if __name__=='__main__':unittest.main()
