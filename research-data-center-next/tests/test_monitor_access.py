import base64
import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

from tools import install_monitor_access as install
from tools import setup_server_monitor as setup
from tools.collect_server_resources import REMOTE_PROBE

probe_namespace = {}
probe_source = (Path(__file__).resolve().parents[1] / 'tools/server_resource_probe.py').read_text(encoding='utf-8')
exec(probe_source.split("cpu={'logical_cores'", 1)[0], probe_namespace)
probe = types.SimpleNamespace(**probe_namespace)


def key(byte):
    raw = struct.pack('>I', 11) + b'ssh-ed25519' + struct.pack('>I', 32) + bytes([byte]) * 32
    return 'ssh-ed25519 ' + base64.b64encode(raw).decode()


class MonitorAccessTests(unittest.TestCase):
    def test_restricted_line_preserves_all_existing_lines_and_is_idempotent(self):
        previous = ('# administrator keys\n' + key(1) + ' retained\n').encode()
        updated, changed = install.append_restricted(previous, key(2) + ' ignored comment')
        self.assertTrue(changed)
        self.assertTrue(updated.startswith(previous))
        self.assertEqual(updated.count(b'rdc-readonly-monitor'), 1)
        self.assertIn(('restrict,command="' + install.FORCED_COMMAND + '"').encode(), updated)
        self.assertEqual(install.append_restricted(updated, key(2)), (updated, False))

    def test_existing_general_key_is_never_relabelled_as_restricted(self):
        for existing in (key(2), 'command="/bin/sh" ' + key(2)):
            with self.assertRaisesRegex(ValueError, 'different_restrictions'):
                install.append_restricted((existing + '\n').encode(), key(2))

    def test_invalid_public_keys_and_option_injection_are_rejected(self):
        for value in ('ssh-rsa AAAA', 'restrict ' + key(1), 'ssh-ed25519 bad!', 'ssh-ed25519 AAAA', ''):
            with self.assertRaises(ValueError):
                install.public_key(value)
        line = install.authorized_line(key(1) + '\ncommand="/bin/sh"')
        self.assertEqual(line.count('command='), 1)
        self.assertNotIn('\n', line)

    def test_fixed_probe_bytes_match_collector_and_ignore_original_command(self):
        self.assertEqual(install.REMOTE_PROBE, REMOTE_PROBE)
        self.assertNotIn('SSH_ORIGINAL_COMMAND', REMOTE_PROBE)
        self.assertIn('query-compute-apps', REMOTE_PROBE)
        self.assertNotIn('/data/users', REMOTE_PROBE)
        compile(REMOTE_PROBE, '<fixed-system-probe>', 'exec')

    def test_gpu_job_label_returns_only_whitelisted_basename(self):
        argv = b'/private/python\x00train.py\x00--name\x00safe-job\x00--output-dir\x00/data/users/private/path\x00TOKEN=private'
        with mock.patch('builtins.open', mock.mock_open(read_data=argv)):
            self.assertEqual(probe.gpu_job_label(123, '/private/python'), 'safe-job')
        argv = b'/private/python\x00train_v2.py\x00--output-dir\x00/data/users/private/safe-output\x00'
        with mock.patch('builtins.open', mock.mock_open(read_data=argv)):
            self.assertEqual(probe.gpu_job_label(123, '/private/python'), 'safe-output')
        with mock.patch('builtins.open', mock.mock_open(read_data=b'/private/train_v2.py\x00')):
            self.assertEqual(probe.gpu_job_label(123, '/private/python'), 'train_v2.py')

    def test_process_omissions_are_counted_per_card_with_one_lookup_budget_per_host(self):
        cards = "0,GPU-A,Test,8000,100,5,40\n1,GPU-B,Test,8000,200,25,50"
        rows = [f"GPU-A,{pid},/bin/python,2" for pid in range(1, 61)]
        rows.extend(["GPU-B,61,/bin/python,3", "GPU-B,62,/bin/python,4",  # denied and exited
                     "GPU-A,invalid,/bin/python,4", "GPU-B,64,/bin/python,[N/A]",
                     "GPU-B,65,/bin/python,6", "GPU-A,66,/bin/python,8", "GPU-A,broken"])

        def owner(path, **kwargs):
            if path == '/proc/61':
                raise PermissionError()
            if path == '/proc/62':
                raise FileNotFoundError()
            return types.SimpleNamespace(st_uid=1010)

        with mock.patch.object(probe.subprocess, 'check_output', side_effect=[cards, '\n'.join(rows)]), \
                mock.patch.object(probe.os, 'stat', side_effect=owner) as lookup, \
                mock.patch.dict(probe_namespace, {'pwd': None, 'gpu_job_label': lambda pid, process: process}):
            first, second = probe.gpu_readings()
        self.assertEqual(len(first['processes']), 60)
        self.assertEqual(first['processes_omitted'], 3)
        self.assertEqual(second['processes_omitted'], 3)
        self.assertEqual(second['processes'], [{'pid': 64, 'user': '1010', 'process': 'python',
                                               'job': 'python', 'used_memory_bytes': None}])
        lookup.assert_any_call('/proc/64', follow_symlinks=False)
        self.assertEqual(lookup.call_count, 63)

    def test_failed_process_query_retains_gpu_reading_with_unknown_coverage(self):
        card = "0,GPU-A,Test,8000,100,5,40"
        with mock.patch.object(probe.subprocess, 'check_output',
                               side_effect=[card, probe.subprocess.TimeoutExpired('test-command', 5)]), \
                mock.patch.dict(probe_namespace, {'errors': []}):
            gpu, = probe.gpu_readings()
            self.assertIn({'component': 'gpu', 'code': 'processes_unavailable'}, probe_namespace['errors'])
        self.assertEqual(gpu['utilization_percent'], 5)
        self.assertEqual(gpu['memory_used_bytes'], 100 * 1048576)
        self.assertIsNone(gpu['processes'])
        self.assertIsNone(gpu['processes_omitted'])
        with mock.patch.object(probe.subprocess, 'check_output', side_effect=[card, '']):
            gpu, = probe.gpu_readings()
        self.assertEqual((gpu['processes'], gpu['processes_omitted']), ([], 0))

    def test_timer_and_service_only_touch_monitor_snapshot_and_private_key(self):
        units = setup.units()
        self.assertEqual(set(units), {'research-server-monitor.service', 'research-server-monitor.timer'})
        service = units['research-server-monitor.service']
        self.assertIn('User=rmp', service)
        self.assertIn('NoNewPrivileges=true', service)
        self.assertIn('--timeout 45', service)
        self.assertIn('TimeoutStartSec=60', service)
        self.assertIn('OnUnitInactiveSec=60', units['research-server-monitor.timer'])
        self.assertNotIn('password', service)
        self.assertNotIn('research-data-center.service', units['research-server-monitor.timer'])

    @unittest.skipUnless(sys.platform.startswith('linux'), 'File ownership/dirfd check requires Linux')
    def test_atomic_install_does_not_follow_target_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / 'original'
            original.write_bytes(b'preserve')
            target = root / 'authorized_keys'
            target.symlink_to(original)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                install.atomic(target, b'forbidden', os.getuid(), os.getgid(), 0o600)
            self.assertEqual(original.read_bytes(), b'preserve')


if __name__ == '__main__':
    unittest.main()
