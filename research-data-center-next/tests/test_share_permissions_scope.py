import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from tools import share_read_permissions as policy


class PermissionsScopeTests(unittest.TestCase):
    def test_legacy_bench_hidden_symlink_and_private_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'share'
            root.mkdir(mode=0o755)
            entries = ['bench/adbench', 'incoming/pending', 'datasets/x', 'models/x',
                       'public/user/private-study', 'public/user/limited', 'public/user/.control']
            for relative in entries:
                directory = root / relative
                directory.mkdir(parents=True)
                path = directory / 'weights'
                path.write_text('fixture')
                path.chmod(0o604)
            (root/'public/user/limited').chmod(0o750)
            pub = root/'public/user'
            (pub/'alias').symlink_to(root/'incoming/pending', target_is_directory=True)
            (pub/'limited.data').write_text('private')
            (pub/'limited.data').chmod(0o640)
            (pub/'ordinary').write_text('already world-readable')
            (pub/'ordinary').chmod(0o604)
            original_umask = os.umask(0o022)
            try:
                with patch.object(policy, 'ROOT', str(root)), patch.object(policy, 'STATE', Path(tmp)/'state'), patch.object(policy.subprocess, 'check_output', return_value='10.0.0.202:/share nfs'):
                    policy.main()
            finally:
                os.umask(original_umask)
            self.assertTrue(all(stat.S_IMODE((root/relative/'weights').stat().st_mode) == 0o604 for relative in entries))
            self.assertEqual(stat.S_IMODE((pub/'limited.data').stat().st_mode), 0o640)
            self.assertEqual(stat.S_IMODE((pub/'ordinary').stat().st_mode), 0o644)
