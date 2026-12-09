import errno
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

p=Path(__file__).resolve().parents[1]/'scripts/member_source.py'
s=importlib.util.spec_from_file_location('member_source',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)


class RootTests(unittest.TestCase):
    def test_opaque_locations_do_not_grant_arbitrary_roots(self):
        from pathlib import PosixPath
        if os.name!='posix':self.skipTest('POSIX paths')
        rows=[{'role':r,'node':n,'path':p} for r,n,p in [
          ('asset_root','shared','/data/share/bench/public-suite'),('observed_location','shared','/data/share/bench/observed'),
          ('asset_root','47','/data/share/models/other'),('asset_root','101','/data/share/datasets'),
          ('asset_root','101','/data/share/datasets/../tools'),('asset_root','101','/data/users/a/private')]]
        self.assertEqual(m.asset_roots({'sections':{'locations':{'items':rows}}},'101'),[PosixPath('/data/share/bench/public-suite')])

    def test_exact_project_id_and_published_location_only(self):
        if os.name!='posix':self.skipTest('POSIX paths')
        root=Path('/data/users/fixture/projects/demo')
        ml={'nearest':lambda p,s,d:(root,{'id-a'},[]) if root in (p,*p.parents) else (None,set(),[])}
        directory={'roots':[{'node':'101','project_id':'id-a','path':str(root)}]}
        self.assertEqual(m.project_roots('id-a','101',None,Path('/'),ml,{},directory),[root])
        self.assertEqual(m.project_roots('id-b','101',str(root),root,ml,{},directory),[])
        self.assertEqual(m.project_roots('id-a','47',None,Path('/'),ml,{},directory),[])
        self.assertEqual(m.project_roots('id-a','101',str(root/'src'),root,ml,{},directory),[])


@unittest.skipUnless(os.name=='posix','Linux member permissions')
class SourceTests(unittest.TestCase):
    def setUp(self):
        import stat
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name);(self.p/'src').mkdir();(self.p/'README.md').write_bytes('a\n说明\nc\n'.encode())
        (self.p/'subject-001.csv').write_text('hidden');(self.p/'eval.py').write_text('score=1\n')
        self.fd=os.open(self.p,m.DIR_FLAGS);self.addCleanup(os.close,self.fd)
        def opened(fd,n):
            info=os.stat(n,dir_fd=fd,follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or not info.st_mode&4:raise PermissionError('denied')
            return os.open(n,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        self.access={'team_name':lambda n: not n.startswith('.'),'shared_directory':lambda fd:True,'open_team_file':opened}

    def read(self,path='.',mode='guide',start=1,count=2):
        return m.inspect_at(self.fd,path,mode,start,count,self.access)

    def test_guide_never_lists_subjects_complete_hash_and_lines(self):
        with patch.object(os,'listdir',side_effect=AssertionError), patch.object(os,'scandir',side_effect=AssertionError):
            guide=self.read()
        self.assertEqual({i['name'] for i in guide['entries']},{'README.md','eval.py','src'})
        self.assertEqual(guide['scope'],'common_names_only')
        x=self.read('README.md','lines',2,1)
        self.assertEqual(x['lines'],['说明']);self.assertEqual(x['start_line'],2)
        self.assertEqual(x['sha256'],hashlib.sha256((self.p/'README.md').read_bytes()).hexdigest())
        self.assertEqual(self.read('README.md','hash')['sha256'],x['sha256'])
        self.assertNotIn('lines',self.read('README.md','stat'));self.assertNotIn('sha256',self.read('README.md','stat'))

    def test_restricted_originals_and_oversize(self):
        for path in ('./README.md','../eval.py','/etc/passwd','raw/train.py','.git/config','secret.py',
                     'participants/README.md','recording.wav','metadata.csv','file/data\\README.md','root/../eval.py'):
            with self.subTest(path=path),self.assertRaises(m.Boundary):self.read(path,'lines')
        (self.p/'x.py').write_bytes(b'x'*(m.MAX_BYTES+1))
        with self.assertRaisesRegex(m.Boundary,'size_limit'):self.read('x.py','lines')
        (self.p/'x.py').write_bytes(b'\x00foo')
        with self.assertRaisesRegex(m.Boundary,'non_text'):self.read('x.py','lines')
        (self.p/'x.py').write_text("password = 'not-a-real-secret'")
        with self.assertRaisesRegex(m.Boundary,'sensitive_content'):self.read('x.py','lines')
        (self.p/'x.py').write_bytes(b'x'*9000)
        with self.assertRaisesRegex(m.Boundary,'excerpt_limit'):self.read('x.py','lines')

    def test_nonregular_symlink_hardlink_acl_and_missing(self):
        (self.p/'linkdir').symlink_to(self.p/'src');(self.p/'linked.py').symlink_to(self.p/'eval.py')
        os.link(self.p/'eval.py',self.p/'hard.py');os.mkfifo(self.p/'pipe.py')
        (self.p/'secretless.py').touch();(self.p/'secretless.py').chmod(0o600)
        for name in ['linked.py','pipe.py','secretless.py']:
            with self.subTest(name=name),self.assertRaises(PermissionError):self.read(name,'lines')
        with self.assertRaisesRegex(m.Boundary,'restricted_file'):self.read('hard.py','hash')
        with self.assertRaises(OSError):self.read('linkdir','guide')
        with self.assertRaises(FileNotFoundError):self.read('missing.py','lines')
