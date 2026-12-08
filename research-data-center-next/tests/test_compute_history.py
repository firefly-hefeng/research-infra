import datetime as dt
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from compute_history import DB_NAME, read_reports, update, rebuild_reports


def sample(at, *, status='online', gpu=25):
    return {'schema_version': '1.0', 'generated_at': at.isoformat(), 'servers': [{
        'id': 'server-47', 'status': status, 'attempted_at': (at - dt.timedelta(seconds=5)).isoformat(),
        'observed_at': at.isoformat(), 'cpu': {'usage_percent': 40},
        'gpus': [{'index': 0, 'uuid': 'GPU-0', 'utilization_percent': gpu,
                  'memory_used_bytes': 1024, 'processes': [{'user': 'private-user'}]}],
        'disks': [{'mount': '/data/share', 'used_percent': 80},
                  {'mount': '/data/share_cold', 'filesystem': 'ossfs', 'used_percent': 90}],
    }]}


class ComputeHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.db = self.state / DB_NAME

    def test_capture_deduplicates_and_excludes_missing_metrics(self):
        at = dt.datetime.fromisoformat('2026-11-11T01:15:00+08:00')
        original = sample(at)
        self.assertEqual(update(self.db, original, at), 1)
        self.assertEqual(update(self.db, original, at + dt.timedelta(seconds=20)), 0)
        later = at + dt.timedelta(minutes=5)
        self.assertEqual(update(self.db, original, later), 0)
        self.assertEqual(update(self.db, sample(later, status='unreachable'), later), 1)
        last = later + dt.timedelta(minutes=10)
        self.assertEqual(update(self.db, sample(last, gpu=0), last, force=True), 1)
        report = read_reports(self.state, 'week', '2026-11-09')
        server = report['servers'][0]
        self.assertEqual(report['expected_slots'], 4)
        self.assertEqual(server['observed_slots'], 3)
        self.assertEqual(server['status']['unreachable'], 1)
        self.assertEqual(server['gpu']['mean'], 12.5)
        self.assertEqual(server['gpu_active_percent'], 50)
        self.assertEqual(server['cpu']['samples'], 2)
        self.assertEqual(server['disks'][0]['mount'], '/data/share')
        self.assertEqual(len(server['disks']), 1)
        self.assertIsNone(report['servers'][1]['gpu']['mean'])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertNotIn('private-user', json.dumps(db.execute('SELECT data FROM samples').fetchall()))

    def test_local_week_and_month_finalize_and_survive_raw_pruning(self):
        first = dt.datetime.fromisoformat('2026-11-30T23:55:00+08:00')
        december = first + dt.timedelta(minutes=5)
        monday = dt.datetime.fromisoformat('2026-12-07T00:00:00+08:00')
        for at in (first, december, monday):
            update(self.db, sample(at), at)
        november = read_reports(self.state, 'month', '2026-11-01')
        self.assertTrue(november['complete'])
        self.assertEqual(november['end'], '2026-11-30')
        self.assertEqual(november['expected_slots'], 1)
        self.assertEqual(november['days'][0]['date'], '2026-11-30')
        week = read_reports(self.state, 'week', '2026-11-30')
        self.assertTrue(week['complete'])
        self.assertEqual(week['expected_slots'], 1729)
        self.assertEqual(week['servers'][0]['observed_slots'], 2)
        self.assertFalse(read_reports(self.state, 'week', '2026-12-07')['complete'])
        after = monday + dt.timedelta(days=401)
        update(self.db, {}, after)
        self.assertEqual(read_reports(self.state, 'month', '2026-11-01'), november)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM samples').fetchone()[0], 0)

    def test_missing_state_is_read_only(self):
        self.assertEqual(read_reports(self.state)['reports'], [])
        self.assertIsNone(read_reports(self.state, 'week', '2026-11-09'))
        self.assertFalse(self.db.exists())

    def test_replayed_observations_and_stale_readings_do_not_count_as_account_use(self):
        at = dt.datetime.fromisoformat('2026-11-11T10:04:58+08:00')
        stale = sample(at - dt.timedelta(seconds=200))
        stale['generated_at'] = (at - dt.timedelta(seconds=90)).isoformat()
        self.assertEqual(update(self.db, stale, at), 0)
        stale = sample(at)
        stale['servers'][0]['stale'] = True
        self.assertEqual(update(self.db, stale, at), 0)

        fresh = sample(at)
        fresh['servers'][0]['gpus'][0]['processes'] = [
            {'user': 'reader', 'process': 'train', 'pid': 12, 'used_memory_bytes': 0}]
        self.assertEqual(update(self.db, fresh, at), 1)
        same_slot = at + dt.timedelta(seconds=1)
        self.assertEqual(update(self.db, sample(same_slot), same_slot), 0)
        next_slot = at + dt.timedelta(seconds=5)
        self.assertEqual(update(self.db, fresh, next_slot), 0)
        offline = sample(next_slot, status='unreachable')
        offline['servers'][0]['gpus'] = fresh['servers'][0]['gpus']
        self.assertEqual(update(self.db, offline, next_slot, force=True), 1)
        host = read_reports(self.state, 'week', '2026-11-09')['servers'][0]
        self.assertEqual(host['observed_slots'], 2)
        self.assertEqual(host['account_coverage']['observed_card_samples'], 1)
        self.assertEqual(host['accounts'], [{'user': 'reader', 'gpu_samples': 1, 'active_slots': 1,
                                            'peak_gpus': 1, 'peak_processes': 1, 'peak_vram_bytes': 0}])

    def test_account_observations_keep_server_identity_and_simultaneous_peaks(self):
        at = dt.datetime.fromisoformat('2026-11-11T10:00:00+08:00')

        def process(user, pid, memory):
            return {'user': user, 'pid': pid, 'process': 'private-process', 'job': 'private-job',
                    'used_memory_bytes': memory}

        def card(index, *processes):
            return {'index': index, 'uuid': f'GPU-{index}', 'processes': list(processes)}

        first = sample(at)
        first['servers'][0]['gpus'] = [
            card(0, process('a', 92001, 10), process('a', 92001, 10), process('b', 92002, None)),
            card(1, process('a', 92001, 8), process('a', 92003, 5))]
        first['servers'].append({**first['servers'][0], 'id': 'server-101',
                                 'gpus': [card(0, process('a', 92001, 66))]})
        self.assertEqual(update(self.db, first, at), 2)
        self.assertEqual(update(self.db, first, at + dt.timedelta(seconds=10)), 0)
        later = at + dt.timedelta(minutes=5)
        second = sample(later)
        second['servers'][0]['gpus'] = [card(0, process('a', 92001, 20)), card(1)]
        update(self.db, second, later, force=True)
        for kind, start in [('week', '2026-11-09'), ('month', '2026-11-01')]:
            report = read_reports(self.state, kind, start)
            first_host, second_host = report['servers'][:2]
            self.assertEqual(first_host['accounts'], [
                {'user': 'a', 'active_slots': 2, 'gpu_samples': 3, 'peak_gpus': 2,
                 'peak_processes': 2, 'peak_vram_bytes': 23},
                {'user': 'b', 'active_slots': 1, 'gpu_samples': 1, 'peak_gpus': 1,
                 'peak_processes': 1, 'peak_vram_bytes': None}])
            self.assertEqual(first_host['account_coverage'], {'observed_card_samples': 4, 'total_card_samples': 4,
                                                             'partial_card_samples': 0, 'unknown_card_samples': 4,
                                                             'complete_card_samples': 0})
            self.assertEqual(second_host['accounts'][0]['peak_vram_bytes'], 66)
        with closing(sqlite3.connect(self.db)) as db:
            for table in ('samples', 'reports'):
                saved = ''.join(row[0] for row in db.execute(f'SELECT data FROM {table}'))
                for private in ('private-process', 'private-job', '92001', '92002', '92003'):
                    self.assertNotIn(private, saved)

    def test_old_and_incomplete_samples_are_distinct_from_observed_empty_cards(self):
        at = dt.datetime.fromisoformat('2026-11-11T10:00:00+08:00')
        update(self.db, sample(at), at)
        with closing(sqlite3.connect(self.db)) as db, db:
            row = json.loads(db.execute('SELECT data FROM samples').fetchone()[0])
            del row['account_sample']
            db.execute('UPDATE samples SET data = ?', (json.dumps(row),))
        later = at + dt.timedelta(minutes=5)
        new = sample(later)
        new['servers'][0]['gpus'] = [{'index': 0}, {'index': 1, 'processes': []},
                                     {'index': 2, 'processes_omitted': 1, 'processes': [
                                         {'pid': 1, 'process': 'train', 'user': 'a', 'used_memory_bytes': 10},
                                         {'pid': 2, 'process': 'train', 'user': 'a', 'used_memory_bytes': None}]}]
        update(self.db, new, later, force=True)
        host = read_reports(self.state, 'week', '2026-11-09')['servers'][0]
        self.assertEqual(host['account_coverage'], {'observed_card_samples': 2, 'total_card_samples': 4,
                                                    'partial_card_samples': 1, 'unknown_card_samples': 1,
                                                    'complete_card_samples': 0})
        self.assertEqual(host['accounts'][0]['gpu_samples'], 1)
        self.assertEqual(host['accounts'][0]['peak_vram_bytes'], 10)

    def account_snapshot(self, at, hosts, *, complete=True):
        snapshot = sample(at)
        prototype = snapshot['servers'][0]
        snapshot['servers'] = []
        for server, users in hosts.items():
            cards = []
            for index, user, memory in users:
                card = {'index': index, 'uuid': f'GPU-{server}-{index}', 'processes': [
                    {'user': user, 'pid': index + 1, 'process': 'train', 'used_memory_bytes': memory}]}
                if complete:
                    card['processes_omitted'] = 0
                cards.append(card)
            snapshot['servers'].append({**prototype, 'id': server, 'gpus': cards})
        return snapshot

    def test_monthly_accounts_integrate_pairs_and_concurrent_cross_host_peaks(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        first = {'server-47': [(0, 'reader', 2**30), (1, 'reader', 2**30)],
                 'server-101': [(0, 'reader', 2**30)]}
        second = {'server-47': [(0, 'reader', 3 * 2**30)],
                  'server-101': [(0, 'reader', 3 * 2**30), (1, 'reader', 2**30)]}
        update(self.db, self.account_snapshot(at, first), at)
        later = at + dt.timedelta(minutes=5)
        update(self.db, self.account_snapshot(later, second), later, force=True)
        report = read_reports(self.state, 'month', '2026-12-01')
        overview = report['account_summary']
        row = overview['accounts'][0]
        self.assertEqual(row['server_ids'], ['server-101', 'server-47'])
        self.assertEqual(row['active_server_slots'], 4)
        self.assertEqual(row['gpu_samples'], 6)
        self.assertEqual(row['peak_gpus'], 3)  # Do not add each host's different-time peak of 2.
        self.assertEqual(row['peak_vram_bytes'], 7 * 2**30)
        self.assertEqual(row['paired_intervals'], 2)
        self.assertAlmostEqual(row['estimated_gpu_hours'], 2 * 5 / 60, places=4)
        self.assertAlmostEqual(row['estimated_vram_gib_hours'], 4 * 5 / 60, places=4)
        self.assertEqual(row['vram_paired_intervals'], 2)
        self.assertEqual(row['days'][0]['date'], '2026-12-08')
        self.assertEqual(len(row['servers']), 2)
        self.assertEqual(overview['cpu_status'], 'not_collected')
        self.assertEqual(overview['memory_status'], 'not_collected')
        self.assertEqual(overview['coverage']['complete_card_samples'], 6)
        self.assertEqual(overview['coverage']['unknown_card_samples'], 0)

    def test_single_points_missing_slots_and_unknown_memory_do_not_imply_use_duration(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        hosts = {'server-47': [(0, 'reader', 2**30)]}
        update(self.db, self.account_snapshot(at, hosts, complete=False), at, force=True)
        row = read_reports(self.state, 'month', '2026-12-01')['account_summary']['accounts'][0]
        self.assertIsNone(row['estimated_gpu_hours'])
        self.assertIsNone(row['estimated_vram_gib_hours'])
        gap = at + dt.timedelta(minutes=10)
        update(self.db, self.account_snapshot(gap, hosts, complete=False), gap, force=True)
        row = read_reports(self.state, 'month', '2026-12-01')['account_summary']['accounts'][0]
        self.assertIsNone(row['estimated_gpu_hours'])
        next_at = gap + dt.timedelta(minutes=5)
        update(self.db, self.account_snapshot(next_at, hosts, complete=False), next_at, force=True)
        overview = read_reports(self.state, 'month', '2026-12-01')['account_summary']
        row = overview['accounts'][0]
        self.assertAlmostEqual(row['estimated_gpu_hours'], 5 / 60, places=4)
        self.assertIsNone(row['estimated_vram_gib_hours'])
        self.assertEqual(overview['coverage']['unknown_card_samples'], 3)

    def test_numeric_uids_are_not_merged_across_servers(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        hosts = {'server-47': [(0, '1001', 0)], 'server-101': [(0, '1001', 0)]}
        update(self.db, self.account_snapshot(at, hosts), at, force=True)
        rows = read_reports(self.state, 'month', '2026-12-01')['account_summary']['accounts']
        self.assertEqual(len(rows), 2)
        self.assertEqual({row['identity_key'] for row in rows}, {'uid:server-47:1001', 'uid:server-101:1001'})

    def test_month_boundary_allocates_pair_to_the_preceding_month(self):
        at = dt.datetime.fromisoformat('2026-11-30T23:55:00+08:00')
        hosts = {'server-47': [(0, 'reader', 0)]}
        update(self.db, self.account_snapshot(at, hosts), at)
        later = at + dt.timedelta(minutes=5)
        update(self.db, self.account_snapshot(later, hosts), later, force=True)
        november = read_reports(self.state, 'month', '2026-11-01')['account_summary']['accounts'][0]
        december = read_reports(self.state, 'month', '2026-12-01')['account_summary']['accounts'][0]
        self.assertAlmostEqual(november['estimated_gpu_hours'], 5 / 60, places=4)
        self.assertEqual(november['estimated_vram_gib_hours'], 0)
        self.assertEqual(november['days'][0]['date'], '2026-11-30')
        self.assertIsNone(december['estimated_gpu_hours'])

    def test_rebuild_keeps_raw_samples_and_backs_up_old_report(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        hosts = {'server-47': [(0, 'reader', 2**30)]}
        update(self.db, self.account_snapshot(at, hosts), at)
        later = at + dt.timedelta(minutes=5)
        update(self.db, self.account_snapshot(later, hosts), later, force=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            raw_before = db.execute('SELECT * FROM samples ORDER BY slot').fetchall()
            for kind, start, data in db.execute('SELECT kind,start,data FROM reports').fetchall():
                old = json.loads(data)
                old.pop('account_summary')
                db.execute('UPDATE reports SET data=? WHERE kind=? AND start=?', (json.dumps(old), kind, start))
        result = rebuild_reports(self.db, later)
        self.assertEqual(result['rebuilt_reports'], 2)
        self.assertTrue(Path(result['backup_file']).is_file())
        self.assertIn('account_summary', read_reports(self.state, 'month', '2026-12-01'))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT * FROM samples ORDER BY slot').fetchall(), raw_before)
        with closing(sqlite3.connect(result['backup_file'])) as backup:
            self.assertNotIn('account_summary', json.loads(backup.execute('SELECT data FROM reports LIMIT 1').fetchone()[0]))

    def test_old_samples_keep_uuid_pairs_but_not_unrecorded_memory_completeness(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        hosts = {'server-47': [(0, 'reader', 2**30)]}
        for when in (at, at + dt.timedelta(minutes=5)):
            update(self.db, self.account_snapshot(when, hosts), when)
        with closing(sqlite3.connect(self.db)) as db, db:
            for slot, payload in db.execute('SELECT slot,data FROM samples').fetchall():
                data = json.loads(payload)
                account = data['account_sample']
                account.pop('complete_cards')
                account.pop('unknown_cards')
                for record in account['accounts'].values():
                    for card in record['cards']:
                        card.pop('vram_complete')
                db.execute('UPDATE samples SET data=? WHERE slot=?', (json.dumps(data), slot))
        rebuild_reports(self.db, at + dt.timedelta(minutes=5))
        overview = read_reports(self.state, 'month', '2026-12-01')['account_summary']
        row = overview['accounts'][0]
        self.assertAlmostEqual(row['estimated_gpu_hours'], 5 / 60, places=4)
        self.assertIsNone(row['estimated_vram_gib_hours'])
        self.assertTrue(row['peak_vram_is_lower_bound'])
        self.assertEqual(overview['coverage']['complete_card_samples'], 0)
        self.assertEqual(overview['coverage']['unknown_card_samples'], 2)

    def test_gpu_replacement_or_untrustworthy_attempt_spacing_breaks_interval(self):
        for case in ('replacement', 'attempt_gap', 'missing_uuid', 'unreachable'):
            with self.subTest(case=case):
                path = self.state / (case + '.sqlite3')
                at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
                hosts = {'server-47': [(0, 'reader', 2**30)]}
                update(path, self.account_snapshot(at, hosts), at)
                later = at + dt.timedelta(minutes=5)
                second = self.account_snapshot(later, hosts)
                if case == 'replacement':
                    second['servers'][0]['gpus'][0]['uuid'] = 'GPU-replaced'
                elif case == 'missing_uuid':
                    second['servers'][0]['gpus'][0].pop('uuid')
                elif case == 'unreachable':
                    second['servers'][0]['status'] = 'unreachable'
                else:
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute('UPDATE samples SET attempted=attempted-200')
                update(path, second, later, force=True)
                with closing(sqlite3.connect(path)) as db:
                    report = json.loads(db.execute("SELECT data FROM reports WHERE kind='month'").fetchone()[0])
                row = report['account_summary']['accounts'][0]
                self.assertIsNone(row['estimated_gpu_hours'])

    def test_retired_server_raw_history_is_excluded_from_rebuilt_reports(self):
        at = dt.datetime.fromisoformat('2026-12-08T10:00:00+08:00')
        later = at + dt.timedelta(minutes=5)
        for when in (at, later):
            update(self.db, self.account_snapshot(when, {'server-47': [(0, 'reader', 2**30)]}), when)
        with closing(sqlite3.connect(self.db)) as db, db:
            for slot, attempted, status, payload in db.execute('SELECT slot,attempted,status,data FROM samples').fetchall():
                data = json.loads(payload)
                record = data['account_sample']['accounts'].pop('reader')
                data['account_sample']['accounts']['retired-reader'] = record
                db.execute('INSERT INTO samples VALUES (?,?,?,?,?)',
                           (slot, 'server-139', attempted, status, json.dumps(data)))
            raw_before = db.execute("SELECT * FROM samples WHERE server='server-139' ORDER BY slot").fetchall()
        active = ({'id': 'server-47', 'name': '47'}, {'id': 'server-101', 'name': '101'})
        with patch('compute_history.SERVERS', active):
            rebuild_reports(self.db, later)
        for kind, start in (('week', '2026-12-07'), ('month', '2026-12-01')):
            report = read_reports(self.state, kind, start)
            self.assertEqual([host['id'] for host in report['servers']], ['server-47', 'server-101'])
            self.assertTrue(all([host['id'] for host in day['servers']] == ['server-47', 'server-101'] for day in report['days']))
            self.assertEqual([row['user'] for row in report['account_summary']['accounts']], ['reader'])
            self.assertNotIn('server-139', json.dumps(report))
            self.assertEqual(report['account_summary']['coverage']['expected_server_slots'], 4)
            self.assertEqual(report['account_summary']['coverage']['observed_server_slots'], 2)
            self.assertEqual(report['account_summary']['coverage']['total_card_samples'], 2)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM samples WHERE server='server-139' ORDER BY slot").fetchall(), raw_before)
