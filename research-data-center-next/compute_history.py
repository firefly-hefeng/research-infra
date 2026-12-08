"""Sample the saved monitor snapshot and publish calendar resource reports."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import sqlite3

from platform_data import SERVERS, metrics, now, read_public_json, stamp

INTERVAL = 300
MAX_AGE = 150
ACTIVE_THRESHOLD = 10
RAW_RETENTION_DAYS = 400
SHANGHAI = dt.timezone(dt.timedelta(hours=8))
KINDS = ('week', 'month')
DB_NAME = 'compute-history.sqlite3'
SCHEMA = """
CREATE TABLE IF NOT EXISTS tracking (started INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS samples (
    slot INTEGER NOT NULL, server TEXT NOT NULL, attempted REAL NOT NULL,
    status TEXT NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (slot, server), UNIQUE (server, attempted)
);
CREATE TABLE IF NOT EXISTS reports (
    kind TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
    generated INTEGER NOT NULL, complete INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (kind, start)
);
"""


def timestamp(value):
    valid = stamp(value)
    return dt.datetime.fromisoformat(valid.replace('Z', '+00:00')).timestamp() if valid else None


def slot_at(at):
    return int(at.timestamp()) // INTERVAL * INTERVAL


def local_date(seconds):
    return dt.datetime.fromtimestamp(seconds, SHANGHAI).date()


def midnight(date):
    return int(dt.datetime.combine(date, dt.time(), SHANGHAI).timestamp())


def iso(seconds):
    return dt.datetime.fromtimestamp(seconds, SHANGHAI).isoformat()


def period_start(kind, date):
    return date - dt.timedelta(days=date.weekday()) if kind == 'week' else date.replace(day=1)


def next_period(kind, start):
    return start + dt.timedelta(days=7) if kind == 'week' else (start + dt.timedelta(days=32)).replace(day=1)


def account_sample(gpus):
    """Use PIDs only to deduplicate this observation; persist account totals."""
    observed_cards = partial_cards = unknown_cards = complete_cards = 0
    accounts = {}
    host_pids = defaultdict(set)
    for gpu in gpus or []:
        if gpu['processes'] is None:
            continue
        observed_cards += 1
        if gpu.get('processes_omitted'):
            partial_cards += 1
        elif gpu.get('processes_omitted') == 0:
            complete_cards += 1
        else:
            unknown_cards += 1
        card_pids = defaultdict(dict)
        for process in gpu['processes']:
            user, pid = process['user'], process['pid']
            if not user.strip():
                continue
            memory = process['used_memory_bytes']
            if card_pids[user].get(pid) is None:
                card_pids[user][pid] = memory
        for user, processes in card_pids.items():
            host_pids[user].update(processes)
            readings = [value for value in processes.values() if value is not None]
            accounts.setdefault(user, {'cards': []})['cards'].append({
                'index': gpu['index'], 'processes': len(processes), 'vram_bytes': sum(readings) if readings else None,
                'vram_complete': len(readings) == len(processes) and gpu.get('processes_omitted') == 0,
            })
    for user, account in accounts.items():
        account['processes'] = len(host_pids[user])
    return {'observed_cards': observed_cards, 'partial_cards': partial_cards, 'unknown_cards': unknown_cards,
            'complete_cards': complete_cards, 'accounts': accounts}


def sample_rows(snapshot, at):
    generated = timestamp(snapshot.get('generated_at'))
    sampled_at = at.timestamp()
    if (snapshot.get('schema_version') != '1.0' or generated is None
            or not -5 <= sampled_at - generated <= MAX_AGE):
        return
    permitted = {server['id'] for server in SERVERS}
    for row in snapshot.get('servers', []):
        server, status = row.get('id'), row.get('status')
        attempted = timestamp(row.get('attempted_at'))
        if (server not in permitted or status not in ('online', 'partial', 'unreachable')
                or attempted is None or not 0 <= generated - attempted <= MAX_AGE):
            continue
        data = {}
        if status != 'unreachable':
            observed = timestamp(row.get('observed_at'))
            if (observed is None or not attempted <= observed <= generated
                    or sampled_at - observed > MAX_AGE or row.get('stale') is True):
                continue
            values = metrics(row)
            data = {
                'cpu': values['cpu']['usage_percent'],
                'memory': values['memory']['used_percent'],
                'gpus': [[gpu['uuid'] or str(gpu['index']), gpu['index'], gpu['utilization_percent'],
                          gpu['memory_used_bytes']] for gpu in values['gpus'] or []],
                'account_sample': account_sample(values['gpus']),
                'disks': [[disk['mount'], disk['used_percent']] for disk in values['disks']
                          if disk['used_percent'] is not None],
            }
        yield slot_at(at), server, attempted, status, json.dumps(data, separators=(',', ':'))


class Series:
    def __init__(self):
        self.samples = self.total = 0
        self.peak = self.latest = None

    def add(self, value):
        if value is not None:
            self.samples += 1
            self.total += value
            self.peak = value if self.peak is None else max(value, self.peak)
            self.latest = value

    def result(self):
        return {'samples': self.samples, 'mean': round(self.total / self.samples, 2) if self.samples else None,
                'peak': self.peak, 'latest': self.latest}


class Host:
    def __init__(self):
        self.status = Counter()
        self.cpu, self.memory, self.gpu, self.active = (Series() for _ in range(4))
        self.cards, self.disks = {}, defaultdict(Series)
        self.observed_card_samples = self.partial_card_samples = self.total_card_samples = 0
        self.unknown_card_samples = self.complete_card_samples = 0
        self.accounts = {}

    def add_accounts(self, data):
        self.total_card_samples += len(data.get('gpus', []))
        sample = data.get('account_sample')
        if sample is None:  # Historical samples contain device metrics alone.
            return
        self.observed_card_samples += sample['observed_cards']
        self.partial_card_samples += sample.get('partial_cards', 0)
        self.complete_card_samples += sample.get('complete_cards', 0)
        # Old samples did not record whether omitted-process counts were known.
        self.unknown_card_samples += sample.get('unknown_cards', max(0, sample['observed_cards']
                                                                    - sample.get('partial_cards', 0)
                                                                    - sample.get('complete_cards', 0)))
        for user, record in sample['accounts'].items():
            usage = self.accounts.setdefault(user, {
                'user': user, 'active_slots': 0, 'gpu_samples': 0, 'peak_gpus': 0,
                'peak_processes': 0, 'peak_vram_bytes': None,
            })
            account_cards = record['cards']
            usage['active_slots'] += 1
            usage['gpu_samples'] += len(account_cards)
            usage['peak_gpus'] = max(usage['peak_gpus'], len(account_cards))
            usage['peak_processes'] = max(usage['peak_processes'], record['processes'])
            memory = [card['vram_bytes'] for card in account_cards if card['vram_bytes'] is not None]
            if memory:
                usage['peak_vram_bytes'] = max(usage['peak_vram_bytes'] or 0, sum(memory))

    def add(self, status, data, detail=False):
        self.status[status] += 1
        self.cpu.add(data.get('cpu'))
        self.memory.add(data.get('memory'))
        for identity, index, utilization, memory in data.get('gpus', []):
            self.gpu.add(utilization)
            active = None if utilization is None else 100 * (utilization >= ACTIVE_THRESHOLD)
            self.active.add(active)
            if detail:
                if identity not in self.cards:
                    self.cards[identity] = [index, Series(), Series(), Series()]
                card = self.cards[identity]
                card[0] = index
                card[1].add(utilization)
                card[2].add(active)
                card[3].add(memory)
        if detail:
            self.add_accounts(data)
            for mount, usage in data.get('disks', []):
                self.disks[mount].add(usage)

    def result(self):
        return {'observed_slots': sum(self.status.values()), 'status': dict(self.status),
                'cpu': self.cpu.result(), 'memory': self.memory.result(), 'gpu': self.gpu.result(),
                'gpu_active_percent': self.active.result()['mean']}

    def detail(self):
        return {**self.result(), 'cards': [
            {'index': index, 'gpu': gpu.result(), 'gpu_active_percent': active.result()['mean'],
             'vram_bytes': memory.result()} for index, gpu, active, memory in sorted(
                 self.cards.values(), key=lambda card: card[0])],
            'disks': [{'mount': mount, **series.result()} for mount, series in sorted(self.disks.items())],
            'account_coverage': {'observed_card_samples': self.observed_card_samples,
                                 'partial_card_samples': self.partial_card_samples,
                                 'unknown_card_samples': self.unknown_card_samples,
                                 'complete_card_samples': self.complete_card_samples,
                                 'total_card_samples': self.total_card_samples},
            'accounts': sorted(self.accounts.values(), key=lambda row: (-row['gpu_samples'], row['user']))}


class AccountTotals:
    """Observed peaks and paired-sample estimates; missing intervals add no time."""
    def __init__(self):
        self.active_server_slots = self.gpu_samples = 0
        self.peak_gpus = self.peak_processes = 0
        self.peak_vram_bytes = None
        self.vram_incomplete_samples = 0
        self.gpu_seconds = self.vram_gib_seconds = 0
        self.paired_intervals = self.vram_paired_intervals = 0
        self.servers = set()
        self.slot = None
        self.slot_gpus = self.slot_processes = self.slot_vram = 0

    def observe(self, slot, server, record):
        if slot != self.slot:
            self.slot = slot
            self.slot_gpus = self.slot_processes = self.slot_vram = 0
        cards = record['cards']
        if any(card.get('vram_complete') is not True for card in cards):
            self.vram_incomplete_samples += 1
        self.servers.add(server)
        self.active_server_slots += 1
        self.gpu_samples += len(cards)
        self.slot_gpus += len(cards)
        self.slot_processes += record['processes']
        self.peak_gpus = max(self.peak_gpus, self.slot_gpus)
        self.peak_processes = max(self.peak_processes, self.slot_processes)
        values = [card['vram_bytes'] for card in cards if card.get('vram_bytes') is not None]
        if values:
            self.slot_vram += sum(values)
            self.peak_vram_bytes = max(self.peak_vram_bytes or 0, self.slot_vram)

    def interval(self, server, seconds, pairs):
        self.servers.add(server)
        self.paired_intervals += 1
        self.gpu_seconds += seconds * len(pairs)
        # A known subtotal is not a complete account-memory measurement.
        if all(a.get('vram_complete') is True and b.get('vram_complete') is True
               and a.get('vram_bytes') is not None and b.get('vram_bytes') is not None for a, b in pairs):
            self.vram_paired_intervals += 1
            self.vram_gib_seconds += seconds * sum((a['vram_bytes'] + b['vram_bytes']) / 2
                                                   for a, b in pairs) / 2**30

    def result(self):
        return {'server_ids': sorted(self.servers), 'active_server_slots': self.active_server_slots,
                'gpu_samples': self.gpu_samples, 'peak_gpus': self.peak_gpus,
                'peak_processes': self.peak_processes, 'peak_vram_bytes': self.peak_vram_bytes,
                'peak_vram_is_lower_bound': self.peak_vram_bytes is not None and self.vram_incomplete_samples > 0,
                'estimated_gpu_hours': round(self.gpu_seconds / 3600, 4) if self.paired_intervals else None,
                'estimated_vram_gib_hours': round(self.vram_gib_seconds / 3600, 4) if self.vram_paired_intervals else None,
                'paired_intervals': self.paired_intervals, 'vram_paired_intervals': self.vram_paired_intervals}


class AccountSummary:
    def __init__(self, lower, upper):
        self.lower, self.upper = lower, upper
        self.previous = {}
        self.accounts = {}

    def account(self, user, server):
        # Numeric UIDs are local to a host. Named logins are grouped as names,
        # without asserting that they identify the same human across machines.
        key = f'uid:{server}:{user}' if user.isdecimal() else f'login:{user}'
        if key not in self.accounts:
            self.accounts[key] = {'user': user, 'totals': AccountTotals(),
                                  'servers': defaultdict(AccountTotals), 'days': defaultdict(AccountTotals)}
        return self.accounts[key]

    @staticmethod
    def cards(data):
        identities = {index: identity for identity, index, *_ in data.get('gpus', [])
                      if identity and identity != str(index)}
        return {user: {identities[card['index']]: card for card in record['cards'] if card['index'] in identities}
                for user, record in data.get('account_sample', {}).get('accounts', {}).items()}

    def add(self, slot, server, attempted, data):
        if self.lower <= slot < self.upper:
            for user, record in data.get('account_sample', {}).get('accounts', {}).items():
                account = self.account(user, server)
                for totals in (account['totals'], account['servers'][server], account['days'][local_date(slot)]):
                    totals.observe(slot, server, record)
        previous = self.previous.get(server)
        self.previous[server] = (slot, attempted, data)
        if not previous:
            return
        before, before_attempt, before_data = previous
        if slot - before != INTERVAL or not 0 < attempted - before_attempt <= INTERVAL + MAX_AGE:
            return
        left, right = self.cards(before_data), self.cards(data)
        start, end = max(before, self.lower), min(slot, self.upper)
        if end <= start:
            return
        for user in left.keys() & right.keys():
            pairs = [(left[user][identity], right[user][identity]) for identity in left[user].keys() & right[user].keys()]
            if not pairs:
                continue
            account = self.account(user, server)
            for totals in (account['totals'], account['servers'][server]):
                totals.interval(server, end - start, pairs)
            cursor = start
            while cursor < end:
                day = local_date(cursor)
                stop = min(end, midnight(day + dt.timedelta(days=1)))
                account['days'][day].interval(server, stop - cursor, pairs)
                cursor = stop

    def result(self, hosts, expected_slots):
        coverage = {'expected_server_slots': expected_slots * len(hosts),
                    'observed_server_slots': sum(host['observed_slots'] for host in hosts)}
        for field in ('observed_card_samples', 'partial_card_samples', 'unknown_card_samples',
                      'complete_card_samples', 'total_card_samples'):
            coverage[field] = sum(host['account_coverage'][field] for host in hosts)
        accounts = []
        for key, row in self.accounts.items():
            accounts.append({'identity_key': key, 'user': row['user'], **row['totals'].result(),
                             'servers': [{'server_id': server, **totals.result()} for server, totals in sorted(row['servers'].items())],
                             'days': [{'date': day.isoformat(), **totals.result()} for day, totals in sorted(row['days'].items())]})
        accounts.sort(key=lambda row: (-(row['estimated_gpu_hours'] or 0), -row['gpu_samples'], row['identity_key']))
        return {'group_by': 'unix_login', 'identity_note': '按服务器登录名归集；同名不代表已核实同一自然人，数字UID按服务器分别统计。',
                'estimation_note': 'GPU小时仅估算相邻5分钟采样中两端均出现的同账号同GPU；断档与单点不外推。共享卡按账号分别计，不能相加当作设备独占时长。显存积分仅含两端清单与显存均完整的区间。',
                'cpu_status': 'not_collected', 'memory_status': 'not_collected',
                'coverage': coverage, 'accounts': accounts}


def summarize(db, kind, start, end, first, current_slot, at):
    lower, upper = max(midnight(start), first), min(midnight(end), current_slot + INTERVAL)
    names = {server['id']: server['name'] for server in SERVERS}
    hosts, daily = defaultdict(Host), defaultdict(Host)
    accounts = AccountSummary(lower, upper)
    for slot, server, attempted, status, payload in db.execute(
            'SELECT slot, server, attempted, status, data FROM samples WHERE slot >= ? AND slot < ? ORDER BY slot, server',
            (lower - INTERVAL, min(upper + INTERVAL, current_slot + 1))):
        # Preserve retired-node raw history without reintroducing it into the
        # active roster, account totals or coverage when reports are rebuilt.
        if server not in names:
            continue
        data = json.loads(payload)
        accounts.add(slot, server, attempted, data)
        if lower <= slot < upper:
            hosts[server].add(status, data, detail=True)
            daily[local_date(slot), server].add(status, data)

    days = []
    day = local_date(lower)
    while midnight(day) < upper:
        tomorrow = day + dt.timedelta(days=1)
        expected = (min(upper, midnight(tomorrow)) - max(lower, midnight(day))) // INTERVAL
        days.append({'date': day.isoformat(), 'expected_slots': expected,
                     'servers': [{'id': server, **daily[day, server].result()} for server in names]})
        day = tomorrow
    servers = [{'id': server, 'name': name, **hosts[server].detail()} for server, name in names.items()]
    expected_slots = max(0, (upper - lower) // INTERVAL)
    return {'schema_version': '1.0', 'kind': kind, 'start': start.isoformat(),
            'end': (end - dt.timedelta(days=1)).isoformat(), 'complete': current_slot >= midnight(end),
            'generated_at': at.astimezone(SHANGHAI).isoformat(), 'tracked_from': iso(lower),
            'expected_slots': expected_slots, 'interval_minutes': INTERVAL // 60,
            'gpu_active_threshold_percent': ACTIVE_THRESHOLD,
            'servers': servers, 'account_summary': accounts.result(servers, expected_slots),
            'days': days}


def publish(db, first, current_slot, at, force):
    for kind in KINDS:
        current = period_start(kind, local_date(current_slot))
        last_complete = db.execute('SELECT MAX(start) FROM reports WHERE kind = ? AND complete = 1', (kind,)).fetchone()[0]
        start = (next_period(kind, dt.date.fromisoformat(last_complete)) if last_complete
                 else period_start(kind, local_date(first)))
        while start <= current:
            end = next_period(kind, start)
            saved = db.execute('SELECT generated FROM reports WHERE kind = ? AND start = ?',
                               (kind, start.isoformat())).fetchone()
            if start != current or force or not saved or saved[0] // 3600 < current_slot // 3600:
                report = summarize(db, kind, start, end, first, current_slot, at)
                db.execute('INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?)',
                           (kind, report['start'], report['end'], int(at.timestamp()),
                            report['complete'], json.dumps(report, ensure_ascii=False, separators=(',', ':'))))
            start = end


def update(path, snapshot, at, force=False):
    current_slot = slot_at(at)
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
        with db:
            db.execute('BEGIN IMMEDIATE')
            first = db.execute('SELECT started FROM tracking').fetchone()
            if first is None:
                first = (current_slot,)
                db.execute('INSERT INTO tracking VALUES (?)', first)
            before = db.total_changes
            db.executemany('INSERT OR IGNORE INTO samples VALUES (?, ?, ?, ?, ?)', sample_rows(snapshot, at))
            captured = db.total_changes - before
        # Keep a good sample even if report publication fails and needs a retry.
        with db:
            db.execute('BEGIN IMMEDIATE')
            publish(db, first[0], current_slot, at, force)
            db.execute('DELETE FROM samples WHERE slot < ?', (current_slot - RAW_RETENTION_DAYS * 86400,))
        return captured


def read_reports(state_dir, kind=None, start=None):
    empty = {'schema_version': '1.0', 'reports': []}
    path = state_dir / DB_NAME if state_dir else None
    if path is None or not path.is_file():
        return None if kind else empty
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        if kind:
            row = db.execute('SELECT data FROM reports WHERE kind = ? AND start = ?', (kind, start)).fetchone()
            return json.loads(row[0]) if row else None
        rows = db.execute('SELECT kind, start, end, complete FROM reports ORDER BY start DESC, kind')
        return {**empty, 'reports': [{'kind': kind, 'start': start, 'end': end, 'complete': bool(complete)}
                                     for kind, start, end, complete in rows]}


def rebuild_reports(path, at):
    """Back up SQLite, then rebuild only periods whose raw retention is intact."""
    if not path.is_file():
        raise FileNotFoundError('尚无算力历史库可重建')
    backup = path.with_name(path.name + '.before-rebuild-' + at.strftime('%Y%m%dT%H%M%S%f') + '.bak')
    if backup.exists():
        raise FileExistsError('重建备份已存在，请保留原备份后重试')
    backup.touch(mode=0o600, exist_ok=False)
    current_slot = slot_at(at)
    rebuilt = retained = 0
    with closing(sqlite3.connect(path, timeout=15)) as db:
        with closing(sqlite3.connect(backup)) as saved:
            db.backup(saved)
        with db:
            db.execute('BEGIN IMMEDIATE')
            first_row = db.execute('SELECT started FROM tracking').fetchone()
            if first_row:
                first = first_row[0]
                cutoff = current_slot - RAW_RETENTION_DAYS * 86400
                for kind in KINDS:
                    start = period_start(kind, local_date(first))
                    current = period_start(kind, local_date(current_slot))
                    while start <= current:
                        end = next_period(kind, start)
                        if max(midnight(start), first) < cutoff:
                            retained += bool(db.execute('SELECT 1 FROM reports WHERE kind=? AND start=?',
                                                        (kind, start.isoformat())).fetchone())
                        else:
                            report = summarize(db, kind, start, end, first, current_slot, at)
                            db.execute('INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?)',
                                       (kind, report['start'], report['end'], int(at.timestamp()),
                                        report['complete'], json.dumps(report, ensure_ascii=False, separators=(',', ':'))))
                            rebuilt += 1
                        start = end
    return {'rebuilt_reports': rebuilt, 'retained_older_reports': retained, 'backup_file': str(backup)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--state-dir', required=True, type=Path)
    parser.add_argument('--publish', action='store_true', help='Refresh the current reports immediately.')
    parser.add_argument('--rebuild', action='store_true', help='Back up the database and rebuild reports covered by retained raw samples.')
    args = parser.parse_args()
    if args.rebuild:
        print(json.dumps(rebuild_reports(args.state_dir / DB_NAME, now())))
        return
    snapshot = read_public_json(args.root, 'data/server-resources.json') or {}
    print(json.dumps({'captured_servers': update(args.state_dir / DB_NAME, snapshot, now(), args.publish)}))


if __name__ == '__main__':
    main()
