"""The forced-command probe must retain per-card account visibility."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tools.collect_server_resources import REMOTE_PROBE


class ProbeCoverageTests(unittest.TestCase):
    def setUp(self):
        self.source = (Path(__file__).resolve().parents[1] / 'tools/server_resource_probe.py').read_text()
        self.scope = {}
        # Load helpers only: tests must never query the test host's GPUs.
        exec(self.source.split('\ncpu={', 1)[0], self.scope)
        self.devices = '\n'.join(f'{i}, GPU-{i}, GPU model, 72000, 0, 0, 30' for i in range(8))

    def test_forced_command_and_central_probe_use_identical_protocol(self):
        self.assertEqual(self.source.strip(), REMOTE_PROBE.strip())

    def test_all_eight_idle_cards_report_known_complete_process_coverage(self):
        with patch.object(self.scope['subprocess'], 'check_output', side_effect=[self.devices, '']):
            cards = self.scope['gpu_readings']()
        self.assertEqual(len(cards), 8)
        self.assertTrue(all(card['processes'] == [] and card['processes_omitted'] == 0 for card in cards))

    def test_process_query_failure_preserves_devices_without_claiming_idle(self):
        with patch.object(self.scope['subprocess'], 'check_output',
                          side_effect=[self.devices, subprocess.TimeoutExpired('nvidia-smi', 15)]):
            cards = self.scope['gpu_readings']()
        self.assertEqual(len(cards), 8)
        self.assertTrue(all(card['processes'] is None and card['processes_omitted'] is None for card in cards))
        self.assertIn({'component': 'gpu', 'code': 'processes_unavailable'}, self.scope['errors'])


if __name__ == '__main__':
    unittest.main()
