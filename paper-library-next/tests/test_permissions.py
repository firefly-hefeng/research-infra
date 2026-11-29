import os
from contextlib import nullcontext
from pathlib import Path, PosixPath
import stat
import tempfile
import unittest
from unittest.mock import patch

from paperlib.insights import source_text, write_import_log
from paperlib.library import Library, digest
from paperlib.providers import save_settings
from paperlib.worker import write_job_json
from test_library import pdf_bytes


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'papers'
        self.library = Library(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def import_log_writer(self):
        path = self.library.safe('.paperlib/insights/permissions.json')
        path.parent.mkdir(mode=0o700, exist_ok=True)
        return lambda: write_import_log(path, {'private': 'value'}), lambda: path

    def source_writer(self):
        pdf = self.root / 'inbox' / 'source.pdf'
        pdf.write_bytes(pdf_bytes())
        ident = digest(pdf)
        self.library.scan(settle_seconds=0)
        cache = self.library.safe('.paperlib/insights/source/' + ident + '.txt')
        return lambda: source_text(self.library, ident), lambda: cache

    def assert_private_mode(self, path):
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def check_posix(self, write, output):
        real_fchmod = os.fchmod
        calls = []

        def checked_fchmod(fd, mode):
            # The descriptor must still be open; path-based chmod is forbidden here.
            os.fstat(fd)
            calls.append(mode)
            return real_fchmod(fd, mode)

        with patch.object(os, 'fchmod', side_effect=checked_fchmod), \
                patch.object(os, 'chmod', side_effect=AssertionError('POSIX must not use path chmod')):
            write()
        self.assertTrue(calls)
        self.assertEqual(set(calls), {0o600})
        self.assert_private_mode(output())
        return calls

    def check_windows_fallback(self, write, output, source=False):
        # Path(temporary) would otherwise consult the simulated os.name on POSIX.
        path_compat = patch('paperlib.insights.Path', PosixPath) if source and os.name != 'nt' else nullcontext()
        with path_compat, patch.object(self.library, 'lock', return_value=nullcontext()), \
                patch.object(os, 'name', 'nt'), \
                patch.object(os, 'fchmod', side_effect=AssertionError('Windows must not use fchmod'), create=True), \
                patch.object(os, 'chmod', wraps=os.chmod) as fallback:
            write()
        self.assertTrue(fallback.call_count)
        for call in fallback.call_args_list:
            self.assertEqual(call.args[1], 0o600)
        self.assertTrue(output().is_file())
        return fallback

    @unittest.skipIf(os.name == 'nt', 'POSIX descriptor permissions')
    def test_provider_settings_prefer_open_fd_and_remain_0600(self):
        self.check_posix(lambda: save_settings(self.library, {'api_model': 'private-model'}),
                         lambda: self.library.safe('.paperlib/providers.json'))

    @unittest.skipIf(os.name == 'nt', 'POSIX descriptor permissions')
    def test_job_json_prefers_open_fd_and_remains_0600(self):
        self.check_posix(lambda: write_job_json(self.library, '.paperlib/jobs/permissions.json', {'private': 'value'}),
                         lambda: self.library.safe('.paperlib/jobs/permissions.json'))

    @unittest.skipIf(os.name == 'nt', 'POSIX descriptor permissions')
    def test_import_log_prefers_open_fd_and_remains_0600(self):
        write, output = self.import_log_writer()
        self.check_posix(write, output)

    @unittest.skipIf(os.name == 'nt', 'POSIX descriptor permissions')
    def test_source_and_metadata_prefer_open_fd_and_remain_0600(self):
        write, output = self.source_writer()
        calls = self.check_posix(write, output)
        self.assertEqual(len(calls), 2)
        self.assert_private_mode(output().with_suffix('.meta.json'))

    def test_windows_fallback_uses_chmod_without_fchmod(self):
        provider = (lambda: save_settings(self.library, {'api_model': 'private-model'}),
                    lambda: self.library.safe('.paperlib/providers.json'))
        job = (lambda: write_job_json(self.library, '.paperlib/jobs/windows.json', {'private': 'value'}),
               lambda: self.library.safe('.paperlib/jobs/windows.json'))
        for name, (write, output) in {'provider': provider, 'job': job, 'import_log': self.import_log_writer()}.items():
            with self.subTest(writer=name):
                self.check_windows_fallback(write, output)
        write, output = self.source_writer()
        fallback = self.check_windows_fallback(write, output, source=True)
        self.assertEqual(fallback.call_count, 2)
        self.assertTrue(output().with_suffix('.meta.json').is_file())


if __name__ == '__main__':
    unittest.main()
