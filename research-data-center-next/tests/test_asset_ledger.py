"""Public-upload to ledger behavior; uses synthetic assets and a fake Feishu table."""
import copy
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import threading
import tempfile
import unittest
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
import uuid

import asset_ledger
from asset_ledger import (
    KEY_FIELD, INFO_FIELD, Feishu, LedgerError, Queue,
    check_access, fetch_ledger_snapshot, locked, plain,
)
from shared_assets import ROOTS, collect, publication_digest, validated_aliases
from resource_library import add_shared_assets, apply_ledger_snapshot, load_library
from resource_reconcile import reconcile, storage_inventory


class FakeFeishu:
    def __init__(self):
        self.rows, self.creates, self.updates = {}, 0, 0
        self.fail_create = self.fail_update = self.fail_get = None
        self.lose_create_response = False
        self.bad_readback = False
        self.rich_readback = False
        self.table_rows = {}

    def _rows_for(self, table):
        if table in self.table_rows:
            return self.table_rows[table]
        return self.rows

    def fields(self, table):
        return [dict(field_name=name, type=1, is_primary=name == '数据名称')
                for name in ('数据名称', KEY_FIELD, INFO_FIELD)]

    def find(self, table, field, value):
        return [copy.deepcopy(row) for row in self._rows_for(table).values()
                if plain(row['fields'].get(field)) == value]

    def list_records(self, table):
        return [copy.deepcopy(row) for row in self._rows_for(table).values()]

    def get(self, table, record):
        if self.fail_get:
            raise self.fail_get
        store = self._rows_for(table)
        if record not in store:
            raise LedgerError('1254043')
        row = copy.deepcopy(store[record])
        if self.bad_readback:
            row['fields'][INFO_FIELD] = 'not persisted'
        elif self.rich_readback:
            rich = {}
            for k, v in row['fields'].items():
                if isinstance(v, str) and '\n' in v:
                    head, tail = v.split('\n', 1)
                    rich[k] = [{'type': 'text', 'text': head + '\r\n'}, {'type': 'text', 'text': None}, {'type': 'text', 'text': tail}]
                else:
                    rich[k] = [{'type': 'text', 'text': v}]
            row['fields'] = rich
        return row

    def create(self, table, fields, token):
        if self.fail_create:
            raise self.fail_create
        self.creates += 1
        record = dict(record_id='rec' + str(self.creates), fields=copy.deepcopy(fields))
        self._rows_for(table)[record['record_id']] = record
        if self.lose_create_response:
            self.lose_create_response = False
            raise LedgerError('transport_or_response', uncertain=True)
        return copy.deepcopy(record)

    def update(self, table, record, fields):
        if self.fail_update:
            raise self.fail_update
        store = self._rows_for(table)
        if record not in store:
            raise LedgerError('1254043')
        self.updates += 1
        store[record]['fields'].update(fields)


class LedgerFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.share = self.root/'share'
        for name in ROOTS.values():
            (self.share/name).mkdir(parents=True)
        self.config = dict(base_token='basetest', tables={'dataset': dict(table_id='tbltest', name_field='数据名称')})
        self.queue = Queue(self.root/'queue.sqlite3', self.config)
        self.addCleanup(self.queue.db.close)
        self.client = FakeFeishu()
        self.card = dict(schema='sounex.asset.v1', kind='dataset', visibility='lab',
                         title='测试数据（合成）', version='v1', summary='Only a synthetic fixture',
                         source='Synthetic', license='CC0', usage='Test only', quantity='1 file',
                         ledger_sync=dict(ready=True, version='v1'))
        self.asset = self.share/'datasets'/'fixture'
        self.asset.mkdir()
        (self.asset/'README.md').write_text('# Fixture\n', encoding='utf-8')

    def submit(self):
        if isinstance(self.card.get('ledger_sync'), dict):
            keys = ['title', 'version', 'summary', 'source', 'license', 'usage', 'quantity']
            keys += [key for key in ['task', 'split', 'metric'] if key in self.card]
            aliases = validated_aliases(self.card) if self.card.get('aliases') else None
            self.card['ledger_sync']['metadata_sha256'] = publication_digest(
                self.card['kind'], {key: self.card[key].strip() for key in keys}, aliases)
        (self.asset/'sounex-asset.json').write_text(json.dumps(self.card))
        return self.queue.enqueue(collect(self.share))

    def retry(self):
        self.queue.db.execute('UPDATE jobs SET retry_at=0')
        self.queue.db.commit()
        self.queue.run(self.client)

    def receipt(self):
        return self.queue.receipts()['items'][0]


class LedgerTests(LedgerFixture):
    def test_cli_rejects_unsupported_dry_run_before_consulting_state(self):
        for command in ('run', 'sync-all', 'sync-asset', 'unbind', 'snapshot', 'status', 'check'):
            argv = ['asset_ledger.py', command, '--config', str(self.root / 'missing.json'), '--dry-run']
            with self.subTest(command=command), patch('sys.argv', argv), redirect_stderr(io.StringIO()) as err, \
                    patch.object(asset_ledger, 'load_config') as load:
                with self.assertRaises(SystemExit) as rejected:
                    asset_ledger.main()
                self.assertEqual(rejected.exception.code, 2)
                self.assertIn('--dry-run is only supported by audit-report', err.getvalue())
                load.assert_not_called()

    def test_cli_file_snapshot_logs_only_summary_even_when_previous_retained(self):
        config = self.root / 'config.json'
        config.write_text(json.dumps(self.config))
        path = self.root / 'snapshot.json'
        self.client.rows['recA'] = {'record_id': 'recA', 'fields': {'数据名称': 'Fixture', '人工意见': 'private'}}

        def snapshot(*options, expected=0):
            argv = ['asset_ledger.py', 'snapshot', '--config', str(config), *options]
            with patch('sys.argv', argv), patch.object(asset_ledger, 'Feishu', return_value=self.client), \
                    redirect_stdout(io.StringIO()) as output:
                previous = os.umask(0o077)
                try:
                    self.assertEqual(asset_ledger.main(), expected)
                finally:
                    os.umask(previous)
            return json.loads(output.getvalue())

        for flag in ('--out', '--output', '--snapshot-out'):
            summary = snapshot(flag, str(path))
            self.assertEqual(summary, {'written': True, 'retained_previous': False, 'complete_tables': 1,
                                       'configured_tables': 1, 'tables': {'dataset': {'status': 'complete', 'count': 1}}})
        saved = path.read_bytes()
        self.assertEqual(json.loads(saved)['tables'][0]['records'][0]['human_fields']['人工意见'], 'private')
        self.assertEqual(snapshot()['schema'], 'sounex.ledger-snapshot.v1')
        with patch.object(self.client, 'list_records', side_effect=LedgerError('1254302')):
            summary = snapshot('--out', str(path), expected=2)
        self.assertFalse(summary['written'])
        self.assertTrue(summary['retained_previous'])
        self.assertEqual(summary['tables']['dataset'], {'status': 'unavailable', 'count': 0})
        self.assertEqual(path.read_bytes(), saved)

    def test_title_match_must_not_claim_another_location(self):
        self.client.rows['rechuman'] = {'record_id': 'rechuman', 'fields': {
            '数据名称': self.card['title'], '存放位置或领取入口': '/data/share/datasets/other'}}
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'existing_title_requires_admin_binding')
        self.assertEqual((self.client.creates, self.client.updates), (0, 0))

    def test_verified_identity_selects_current_location_but_preserves_manual_text(self):
        old = '/data/share/datasets/fixture'
        cold = '/data/share_cold/datasets/fixture'
        fields = {'数据名称': self.card['title'], '路径': old,
                  KEY_FIELD: 'sounex:dataset:fixture', INFO_FIELD: '共享目录：' + cold}
        row = {'record_id': 'rechuman', 'fields': fields}
        table = self.config['tables']['dataset']
        self.assertEqual(asset_ledger.extract_snapshot_record(row, table)['path'], cold)
        self.assertEqual(fields['路径'], old)
        fields['路径'] = '/data/share/datasets/other'
        self.assertEqual(asset_ledger.extract_snapshot_record(row, table)['path'], fields['路径'])
        fields['路径'] = old
        fields[KEY_FIELD] = 'sounex:dataset:other'
        self.assertEqual(asset_ledger.extract_snapshot_record(row, table)['path'], old)

    def test_create_readback_and_duplicate_upload(self):
        self.assertEqual(self.submit(), 1)
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rec1')
        self.assertIsNotNone(self.receipt()['verified_at'])
        self.assertEqual(self.submit(), 0)
        self.retry()
        self.assertEqual(self.client.creates, 1)

    def test_update_new_version_preserves_manual_fields_and_original_record(self):
        self.submit()
        self.queue.run(self.client)
        self.client.rows['rec1']['fields'].update({'人工意见': '保留这句话', '数据名称': '人工修改的名字'})
        self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
        self.submit()
        self.queue.run(self.client)
        self.assertEqual((self.client.creates, self.client.updates), (1, 1))
        fields = self.client.rows['rec1']['fields']
        self.assertEqual(fields['人工意见'], '保留这句话')
        self.assertEqual(fields['数据名称'], '人工修改的名字')
        self.assertIn('版本：v2', fields[INFO_FIELD])
        self.assertEqual(self.receipt()['version'], 'v2')

    def test_metadata_reversion_queues_a_new_update(self):
        self.submit()
        self.queue.run(self.client)
        self.card['summary'] = 'revised'
        self.submit()
        self.queue.run(self.client)
        self.card['summary'] = 'Only a synthetic fixture'
        self.assertEqual(self.submit(), 1)
        self.queue.run(self.client)
        self.assertEqual(self.client.updates, 2)

    def test_legacy_private_partial_and_wrong_marker_are_not_written(self):
        for change in ({'ledger_sync': None}, {'visibility': 'private'},
                       {'ledger_sync': {'ready': True, 'version': 'v0'}}):
            with self.subTest(change=change):
                old = copy.deepcopy(self.card)
                self.card.update(change)
                self.assertEqual(self.submit(), 0)
                self.card = old
        self.asset.rename(self.asset.with_name('.upload-partial'))
        self.assertEqual(self.queue.enqueue(collect(self.share)), 0)

    def test_linked_root_or_metadata_never_enters_queue(self):
        self.submit()
        other = self.share/'datasets'/'link'
        other.symlink_to(self.asset, target_is_directory=True)
        self.assertEqual(len(collect(self.share)['items']), 1)
        (self.asset/'sounex-asset.json').unlink()
        (self.root/'outside.json').write_text(json.dumps(self.card))
        (self.asset/'sounex-asset.json').symlink_to(self.root/'outside.json')
        self.assertEqual(collect(self.share)['items'], [])

    def test_permission_denied_and_rate_limit_retry_without_false_success(self):
        self.submit()
        for code in ('1254302', '1254290'):
            self.client.fail_create = LedgerError(code)
            self.retry()
            self.assertEqual(self.receipt()['state'], 'retry')
            self.assertEqual(self.receipt()['error'], code)
            self.assertIsNone(self.receipt()['verified_at'])
        self.client.fail_create = None
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')

    def test_lost_create_response_reconciles_without_duplicate(self):
        self.submit()
        self.client.lose_create_response = True
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'uncertain')
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.client.creates, 1)

    def test_unknown_create_outcome_never_recreates_even_after_read_denial(self):
        self.submit()
        self.client.fail_create = LedgerError('timeout', uncertain=True)
        self.queue.run(self.client)
        self.client.fail_create = None
        with patch.object(self.client, 'find', side_effect=LedgerError('1254302')):
            self.retry()
        self.assertEqual(self.receipt()['state'], 'uncertain')
        self.retry()
        self.assertEqual(self.client.creates, 0)
        self.assertEqual(self.receipt()['error'], 'create_outcome_unknown')

    def test_worker_crash_after_create_recovers_from_persisted_identity(self):
        self.submit()
        def crash(*args):
            raise SystemExit('simulated crash after server accepted row')
        with patch.object(self.queue, 'bind', side_effect=crash), self.assertRaises(SystemExit):
            self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'creating')
        self.retry()
        self.assertEqual(self.client.creates, 1)
        self.assertEqual(self.receipt()['state'], 'synced')

    def test_readback_mismatch_is_not_success(self):
        self.submit()
        self.client.bad_readback = True
        self.queue.run(self.client)
        self.assertNotEqual(self.receipt()['state'], 'synced')
        self.client.bad_readback = False
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.client.creates, 1)

    def test_unique_unbound_human_row_auto_claims_preserving_human_fields(self):
        self.client.rows['rechuman'] = dict(
            record_id='rechuman',
            fields={
                '数据名称': '  ' + self.card['title'] + ' \n',
                '申请状态': '已获批',
                '负责人': '张研究员',
                '人工意见': 'original',
            },
        )
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rechuman')
        self.assertEqual(self.client.creates, 0)
        self.assertEqual(self.client.updates, 1)
        fields = self.client.rows['rechuman']['fields']
        self.assertEqual(fields[KEY_FIELD], 'sounex:dataset:fixture')
        self.assertEqual(fields['申请状态'], '已获批')
        self.assertEqual(fields['负责人'], '张研究员')
        self.assertEqual(fields['人工意见'], 'original')
        self.assertEqual(fields['数据名称'], '  ' + self.card['title'] + ' \n')

    def test_zero_width_fullwidth_and_unicode_nfc_title_and_key_normalization(self):
        # Full-width spaces (\u3000), zero-width space (\u200b), BOM (\ufeff), and NFD combining mark
        self.card['title'] = 'Café\u0020E-DAIC'
        self.client.rows['reczw'] = dict(
            record_id='reczw',
            fields={'数据名称': '\ufeff\u3000Cafe\u0301\u3000E-DAIC\u200b', '备注': '含不可见字符'},
        )
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'reczw')
        self.assertEqual(self.client.creates, 0)
        self.assertEqual(self.client.rows['reczw']['fields']['备注'], '含不可见字符')
        # If human accidentally pastes a zero-width char into KEY_FIELD, next version update cleans it safely.
        self.client.rows['reczw']['fields'][KEY_FIELD] = 'sounex:dataset:fixture\u200b'
        self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.client.rows['reczw']['fields'][KEY_FIELD], 'sounex:dataset:fixture')

    def test_alias_auto_claim_and_strict_mode_toggle(self):
        self.client.rows['recedaic'] = dict(
            record_id='recedaic',
            fields={'数据名称': [{'type': 'text', 'text': 'E-'}, {'type': 'text', 'text': 'DAIC '}], '备注': '临床预登记'},
        )
        self.card['title'] = 'Extended DAIC-WOZ 抑郁访谈语料'
        self.card['aliases'] = ['E-DAIC']
        # When auto_claim_unique_title is explicitly disabled, fall back to strict admin binding.
        self.config['auto_claim_unique_title'] = False
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'existing_title_requires_admin_binding')
        self.assertEqual(self.client.creates, 0)
        # Re-enabling auto-claim binds cleanly via alias without overwriting 备注 or 数据名称.
        self.config['auto_claim_unique_title'] = True
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'recedaic')
        self.assertEqual(self.client.rows['recedaic']['fields']['备注'], '临床预登记')
        self.assertEqual(self.client.creates, 0)

    def test_duplicate_same_title_and_conflicting_id_block_until_admin_binds(self):
        self.client.rows['rechuman1'] = dict(record_id='rechuman1', fields={'数据名称': self.card['title'], '人工意见': 'first'})
        self.client.rows['rechuman2'] = dict(record_id='rechuman2', fields={'数据名称': '  ' + self.card['title'] + '  ', '人工意见': 'second'})
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'existing_title_requires_admin_binding')
        self.assertEqual(self.client.creates, 0)
        # Adding admin binding immediately unblocks without waiting for backoff.
        self.config['bindings'] = {'sounex:dataset:fixture': 'rechuman1'}
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rechuman1')
        self.assertEqual(self.client.rows['rechuman1']['fields']['人工意见'], 'first')

    def test_same_title_with_conflicting_asset_id_or_local_binding_blocks(self):
        self.client.rows['recother'] = dict(
            record_id='recother',
            fields={'数据名称': self.card['title'], KEY_FIELD: 'sounex:dataset:other-asset', '备注': 'keep'},
        )
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'existing_title_conflicting_asset_id')
        self.assertEqual(self.client.creates, 0)
        self.assertEqual(self.client.updates, 0)
        # Even if Feishu KEY_FIELD is cleared, a record already bound in local SQLite to another asset must block.
        self.client.rows['recother']['fields'][KEY_FIELD] = ''
        self.queue.bind('sounex:dataset:other-asset', 'tbltest', 'recother')
        self.retry()
        self.assertEqual(self.receipt()['error'], 'record_already_bound_to_other_asset')
        self.assertEqual(self.client.updates, 0)

    def test_uncertain_recovery_falls_back_to_list_records_scan(self):
        self.submit()
        self.client.lose_create_response = True
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'uncertain')
        # Withdrawn asset or malformed response must NEVER downgrade 'uncertain' to 'retry'.
        self.queue.db.execute('UPDATE jobs SET retry_at=0')
        self.queue.db.commit()
        self.queue.run(self.client, active_assets=set())
        self.assertEqual(self.receipt()['state'], 'uncertain')
        self.assertEqual(self.receipt()['error'], 'publication_not_currently_shared')
        with patch.object(self.client, 'find', side_effect=TypeError('malformed')):
            self.retry()
        self.assertEqual(self.receipt()['state'], 'uncertain')
        self.assertEqual(self.receipt()['error'], 'invalid_response')
        # Simulate search index lag where find() misses, but list_records() sees the created row.
        with patch.object(self.client, 'find', return_value=[]):
            self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rec1')
        self.assertEqual(self.client.creates, 1)

    def test_bound_record_deleted_reports_clear_error_and_allows_safe_unbind(self):
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        # Human deletes rec1 in Feishu; then asset upgrades to v2.
        del self.client.rows['rec1']
        self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'retry')
        self.assertEqual(self.receipt()['error'], 'bound_record_deleted')
        self.assertEqual(self.client.creates, 1)
        # Wrong expected_record_id is rejected safely.
        with self.assertRaisesRegex(LedgerError, 'binding_record_mismatch'):
            self.queue.unbind('sounex:dataset:fixture', expected_record_id='recwrong')
        # Admin confirms unbind; backoff is cleared and next run cleanly creates replacement row.
        unbound = self.queue.unbind('sounex:dataset:fixture', expected_record_id='rec1')
        self.assertEqual(unbound['unbound_record_id'], 'rec1')
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rec2')
        self.assertEqual(self.receipt()['version'], 'v2')

    def test_unbind_on_already_synced_asset_clears_false_synced_and_requeues(self):
        # S56: asset was synced (digest D), remote row deleted, unbind runs WITHOUT modifying sounex-asset.json.
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rec1')
        del self.client.rows['rec1']
        unbound = self.queue.unbind('sounex:dataset:fixture', expected_record_id='rec1')
        self.assertTrue(unbound['requeued'])
        # Receipt must NOT remain falsely synced with record_id=None!
        self.assertEqual(self.receipt()['state'], 'pending')
        self.assertIsNone(self.receipt()['record_id'])
        self.assertIsNone(self.receipt()['verified_at'])
        # Re-enqueuing unchanged manifest must not suppress replacement; run() creates rec2 cleanly.
        self.assertEqual(self.submit(), 0)
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'rec2')
        self.assertEqual(self.client.creates, 2)

    def test_plain_rich_text_polymorphic_values_and_no_readback_loop(self):
        self.assertEqual(plain(None), '')
        self.assertEqual(plain(True), '')
        self.assertEqual(plain(42), '42')
        self.assertEqual(plain({'type': 1, 'value': [{'text': 'line1\r\n'}, {'type': 'url', 'link': 'https://example.org'}]}),
                         'line1\nhttps://example.org')
        self.assertEqual(plain([{'text': None}, {'type': 'text', 'text': 'hello'}, {'type': 'mention', 'name': '张三'}]),
                         'hello张三')
        self.assertEqual(plain([{'id': 'u1', 'name': '张三'}, {'id': 'u2', 'name': '李四'}]), '张三, 李四')
        self.assertEqual(plain(['标签A', '标签B']), '标签A, 标签B')
        self.client.rich_readback = True
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual((self.client.creates, self.client.updates), (1, 0))
        # Re-running readback on existing rich-text record must NOT trigger spurious PUT updates.
        self.card['summary'] = 'updated summary'
        self.submit()
        self.queue.run(self.client)
        self.assertEqual((self.client.creates, self.client.updates), (1, 1))
        self.assertEqual(self.receipt()['state'], 'synced')

    def test_snapshot_to_reconcile_full_bidirectional_loop_with_dirty_paths(self):
        full_cfg = {
            'base_token': 'basetest',
            'tables': {
                'dataset': {'table_id': 'tblds', 'name_field': '数据名称'},
                'model': {'table_id': 'tblmd', 'name_field': '模型名称'},
                'bench': {'table_id': 'tblbn', 'name_field': 'Bench 名称'},
            },
            'bindings': {},
        }
        q = Queue(self.root / 'full.sqlite3', full_cfg)
        self.addCleanup(q.db.close)
        client = FakeFeishu()
        client.table_rows = {'tblds': {}, 'tblmd': {}, 'tblbn': {}}
        # 1) Synced dataset on disk + human edits display name & business columns in Feishu
        self.submit()
        # 2) Unregistered dataset on disk (no ledger_sync ready, not in Feishu)
        unreg = self.share / 'datasets' / 'disk-only'
        unreg.mkdir()
        (unreg / 'README.md').write_text('# Disk Only\n', encoding='utf-8')
        (unreg / 'sounex-asset.json').write_text(json.dumps({
            **self.card, 'title': 'Disk Only', 'ledger_sync': None,
        }))
        q.enqueue(collect(self.share))
        q.run(client)
        client.table_rows['tblds']['rec1']['fields'].update({
            '数据名称': '人工微调后的展示名',
            '申请状态': '已入库验收',
            '负责人': '王研究员',
            '内部谈判备注': '仅管理员私有可见，不得透传公开门户',
        })
        # 3) Human adds unlanded row with dirty path, a blank row, a valid 101-prefixed path,
        #    and a path/version drifted row.
        client.table_rows['tblds']['recblank'] = dict(record_id='recblank', fields={'数据名称': '   '})
        client.table_rows['tblds']['recpending'] = dict(
            record_id='recpending',
            fields={'数据名称': '待申请新语料', '存储路径': '待申请', '备注': '等待伦理审批'},
        )
        client.table_rows['tblds']['recnode'] = dict(
            record_id='recnode',
            fields={'数据名称': '私有节点数据', '存储路径': '101:/data/users/alice/raw'},
        )
        client.table_rows['tblmd']['recmd1'] = dict(
            record_id='recmd1',
            fields={'模型名称': '仅表内模型', '备注': '尚未下载'},
        )
        # 4) Synced model whose Feishu path column was later edited by human -> triggers path_mismatch!
        model_dir = self.share / 'models' / 'm-drift'
        model_dir.mkdir()
        (model_dir / 'README.md').write_text('# Model Drift\n', encoding='utf-8')
        model_card = {
            **self.card, 'kind': 'model', 'title': 'Model Drift',
            'ledger_sync': {'ready': True, 'version': 'v1'},
        }
        model_card['ledger_sync']['metadata_sha256'] = publication_digest(
            'model', {k: model_card[k].strip() for k in ('title', 'version', 'summary', 'source', 'license', 'usage', 'quantity')},
        )
        (model_dir / 'sounex-asset.json').write_text(json.dumps(model_card))
        q.enqueue(collect(self.share))
        q.run(client)
        m_rec_id = next(r['record_id'] for r in client.table_rows['tblmd'].values()
                        if r['fields'].get(KEY_FIELD) == 'sounex:model:m-drift')
        client.table_rows['tblmd'][m_rec_id]['fields']['存储路径'] = '/data/share/models/wrong-dir'

        # Upgrade disk fixture to v2 WITHOUT re-running ledger sync -> triggers version_mismatch!
        self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
        self.card['ledger_sync']['metadata_sha256'] = publication_digest(
            'dataset', {k: self.card[k].strip() for k in ('title', 'version', 'summary', 'source', 'license', 'usage', 'quantity')},
        )
        (self.asset / 'sounex-asset.json').write_text(json.dumps(self.card))

        shared_snap = collect(self.share)
        as_of = shared_snap['observed_at']
        snap = fetch_ledger_snapshot(client, full_cfg, observed_at=as_of)
        self.assertEqual(snap['schema'], 'sounex.ledger-snapshot.v1')
        ds_table = next(t for t in snap['tables'] if t['kind'] == 'dataset')
        self.assertEqual(ds_table['status'], 'complete')
        self.assertNotIn('recblank', {r['record_id'] for r in ds_table['records']})
        rec1_snap = next(r for r in ds_table['records'] if r['record_id'] == 'rec1')
        self.assertEqual(rec1_snap['path'], '/data/share/datasets/fixture')
        self.assertEqual(rec1_snap['version'], 'v1')
        self.assertEqual(rec1_snap['human_fields']['申请状态'], '已入库验收')
        self.assertEqual(rec1_snap['human_fields']['数据名称'], '人工微调后的展示名')
        recnode_snap = next(r for r in ds_table['records'] if r['record_id'] == 'recnode')
        self.assertEqual((recnode_snap['path'], recnode_snap['node']), ('/data/users/alice/raw', '101'))

        inv = storage_inventory(shared=shared_snap, as_of=as_of, max_age_hours=36)
        report = reconcile(inv, snap, as_of=as_of, max_age_hours=36)
        codes = {f['code'] for f in report['findings']}
        self.assertEqual(codes, {'version_mismatch', 'path_mismatch', 'unregistered', 'unmapped_ledger'})
        dirty_finding = next(f for f in report['findings'] if (f.get('record') or {}).get('record_id') == 'recpending')
        self.assertEqual(dirty_finding['code'], 'unmapped_ledger')
        self.assertIn('detail', dirty_finding)
        self.assertEqual(dirty_finding['record']['human_fields']['备注'], '等待伦理审批')

        # Portal card alignment preserves disk facts and projects Feishu human fields read-only.
        payload = {'items': [], 'sources': []}
        add_shared_assets(payload, shared_snap, q.receipts())
        # Note: fixture digest is v2 while receipt is v1, so explicitly bind via asset_id match in snapshot!
        apply_ledger_snapshot(payload, snap)
        fixture_card = next(i for i in payload['items'] if i['shared_location'] == '/data/share/datasets/fixture')
        self.assertEqual(fixture_card['version'], 'v2')
        self.assertEqual(fixture_card['title'], self.card['title'])
        self.assertEqual(fixture_card['card']['ledger_human_fields']['申请状态'], '已入库验收')
        self.assertNotIn('内部谈判备注', fixture_card['card']['ledger_human_fields'])
        self.assertEqual(rec1_snap['human_fields']['内部谈判备注'], '仅管理员私有可见，不得透传公开门户')
        self.assertEqual(fixture_card['ledger_entry']['record_id'], 'rec1')
        self.assertNotIn('recpending', {i['id'] for i in payload['items']})

    def test_snapshot_default_path_columns_and_human_prose_node_extraction(self):
        cfg = {
            'base_token': 'basetest',
            'tables': {
                'dataset': {'table_id': 'tblds', 'name_field': '数据名称'},
                'model': {'table_id': 'tblmd', 'name_field': '模型名称'},
                'bench': {'table_id': 'tblbn', 'name_field': 'Bench 名称'},
            },
            'node_hosts': {'compute-box.local': '47'},
            'bindings': {},
        }
        client = FakeFeishu()
        client.table_rows = {
            'tblds': {
                # 1) Default '存放位置或领取入口' with multiline Chinese header + file subpath
                'recml': dict(record_id='recml', fields={
                    '数据名称': 'Synth-Multiline',
                    '存放位置或领取入口': '实际存放地址\n/data/share/datasets/synth-a/archive_v1.zip\n来源：https://example.org/a',
                }),
                # 2) Chinese punctuation truncation (。 and （) + cold-path note after primary /data/share
                'reczh': dict(record_id='reczh', fields={
                    '数据名称': 'Synth-CN-Punct',
                    '实际存放地址': '/data/share/datasets/synth-b/releases/v1/payload。对象存储入口。\n冷盘：/data/share_cold/public/synth-b',
                }),
                # 3) Feishu Markdown-linked IPv4 node prefix + semicolon Chinese comment (RFC 5737 test IP)
                'recmdip': dict(record_id='recmdip', fields={
                    '数据名称': 'Synth-Md-IP',
                    '存放位置或领取入口': '[47.0.2.10](http://47.0.2.10):/data/users/member1/synth-c；备注：私有待验收',
                }),
                # 4) Plain IPv4 prefix + custom node_hosts alias
                'recplainip': dict(record_id='recplainip', fields={
                    '数据名称': 'Synth-Plain-IP',
                    '存放位置或领取入口': '101.0.2.20:/data/users/member2/synth-d；官方：https://example.org/d',
                }),
                'rechost': dict(record_id='rechost', fields={
                    '数据名称': 'Synth-Host-Alias',
                    '存放位置或领取入口': 'compute-box.local:/data/users/member3/synth-e（临时）',
                }),
                # 5) External / non-company paths, URLs with /data/share substring, Chinese notes -> unmapped_ledger
                'recext1': dict(record_id='recext1', fields={
                    '数据名称': 'Synth-External-Projects',
                    '存放位置或领取入口': '外机：/projects/ext-lab/raw/corpus',
                }),
                'recext2': dict(record_id='recext2', fields={
                    '数据名称': 'Synth-External-Mnt',
                    '存放位置或领取入口': '/mnt/hd/external_backup/speech_v1',
                }),
                'recurl': dict(record_id='recurl', fields={
                    '数据名称': 'Synth-URL-Only',
                    '存放位置或领取入口': '官方链接：https://example.org/data/share/datasets/not-a-local-path',
                }),
                'recprose': dict(record_id='recprose', fields={
                    '数据名称': 'Synth-Not-Acquired',
                    '存放位置或领取入口': '未取得。无存放位置',
                }),
                'rectrav': dict(record_id='rectrav', fields={
                    '数据名称': 'Synth-Traversal',
                    '存放位置或领取入口': '实际存放地址\n/data/share/datasets/../secret',
                }),
            },
            'tblmd': {
                'recmodelok': dict(record_id='recmodelok', fields={
                    '模型名称': 'Synth-Model-1',
                    '共享位置': '/data/share/models/synth-encoder/releases/r1',
                }),
                'recmodelno': dict(record_id='recmodelno', fields={
                    '模型名称': 'Synth-Model-CacheOnly',
                    '共享位置': '仅有缓存元数据，无可用权重入口。',
                }),
            },
            'tblbn': {
                # Multiple /data/share entries -> picks first fixed reproducible entry and trims trailing slash
                'recbench': dict(record_id='recbench', fields={
                    'Bench 名称': 'Synth-Bench',
                    '共享位置': '固定复现入口 /data/share/bench/synth-bench/1.6.3/ 。当前版本快捷入口 /data/share/bench/synth-bench/current/ 。',
                }),
                'recbenchblank': dict(record_id='recbenchblank', fields={}),
            },
        }
        as_of = '2026-12-15T16:00:00+00:00'
        snap = fetch_ledger_snapshot(client, cfg, observed_at=as_of)
        by_kind = {t['kind']: {r['record_id']: r for r in t['records']} for t in snap['tables']}

        self.assertEqual((by_kind['dataset']['recml']['path'], by_kind['dataset']['recml']['node']),
                         ('/data/share/datasets/synth-a/archive_v1.zip', 'share'))
        self.assertEqual((by_kind['dataset']['reczh']['path'], by_kind['dataset']['reczh']['node']),
                         ('/data/share/datasets/synth-b/releases/v1/payload', 'share'))
        self.assertEqual((by_kind['dataset']['recmdip']['path'], by_kind['dataset']['recmdip']['node']),
                         ('/data/users/member1/synth-c', '47'))
        self.assertEqual((by_kind['dataset']['recplainip']['path'], by_kind['dataset']['recplainip']['node']),
                         ('/data/users/member2/synth-d', '101'))
        self.assertEqual((by_kind['dataset']['rechost']['path'], by_kind['dataset']['rechost']['node']),
                         ('/data/users/member3/synth-e', '47'))
        self.assertEqual((by_kind['model']['recmodelok']['path'], by_kind['model']['recmodelok']['node']),
                         ('/data/share/models/synth-encoder/releases/r1', 'share'))
        self.assertEqual((by_kind['bench']['recbench']['path'], by_kind['bench']['recbench']['node']),
                         ('/data/share/bench/synth-bench/1.6.3', 'share'))
        self.assertNotIn('recbenchblank', by_kind['bench'])

        # URL containing '/data/share/...' and external paths must NOT be misparsed as share or 101/47.
        for rid in ('recext1', 'recext2', 'recurl', 'recprose', 'rectrav'):
            self.assertIsNone(by_kind['dataset'][rid].get('node'))

        # Reconcile runs cleanly with 0 crashes and classifies every external/prose/traversal row as unmapped_ledger.
        inv = {'assets': [], 'coverage': [], 'gaps': [], 'member_candidates': []}
        report = reconcile(inv, snap, as_of=as_of, max_age_hours=36)
        unmapped_ids = {(f.get('record') or {}).get('record_id')
                        for f in report['findings'] if f['code'] == 'unmapped_ledger'}
        self.assertEqual(unmapped_ids, {'recext1', 'recext2', 'recurl', 'recprose', 'rectrav', 'recmodelno'})

    def test_snapshot_partial_failure_honesty_and_cli_unbind_and_ssrf_guard(self):
        # SSRF guard: reject non-Feishu remote URLs while allowing loopback and official Feishu API.
        for bad in ('http://evil.example', 'https://evil.example/open-apis', 'http://169.254.169.254:80',
                    'https://user:pass@open.feishu.cn/open-apis', 'http://127.0.0.1:8080?x=1'):
            with self.assertRaises(ValueError):
                asset_ledger.validate_api_base(bad)
        self.assertEqual(asset_ledger.validate_api_base('https://open.feishu.cn/open-apis'),
                         'https://open.feishu.cn/open-apis')
        self.assertEqual(asset_ledger.validate_api_base('http://127.0.0.1:18081/'),
                         'http://127.0.0.1:18081')

        # Partial table failure marks failed table 'unavailable', never empty 'complete'.
        partial_cfg = {
            'base_token': 'basetest',
            'tables': {
                'dataset': {'table_id': 'tblds', 'name_field': '数据名称'},
                'model': {'table_id': 'tblmd', 'name_field': '模型名称'},
            },
            'bindings': {},
        }
        client = FakeFeishu()
        client.table_rows = {
            'tblds': {'rec1': dict(record_id='rec1', fields={'数据名称': 'OK DS'})},
            'tblmd': {},
        }
        orig_list = client.list_records
        def flaky_list(table_id):
            if table_id == 'tblmd':
                raise LedgerError('1254302')
            return orig_list(table_id)
        with patch.object(client, 'list_records', side_effect=flaky_list):
            snap = fetch_ledger_snapshot(client, partial_cfg, observed_at='2026-12-15T10:00:00+00:00')
        by_kind = {t['kind']: t for t in snap['tables']}
        self.assertEqual(by_kind['dataset']['status'], 'complete')
        self.assertEqual(len(by_kind['dataset']['records']), 1)
        self.assertEqual(by_kind['model']['status'], 'unavailable')
        self.assertEqual(by_kind['model']['error'], '1254302')
        self.assertEqual(by_kind['bench']['status'], 'unavailable')
        self.assertEqual(by_kind['bench']['error'], 'table_not_configured')

        # CLI `unbind` removes deleted binding cleanly.
        state = self.root / 'unbind-state'
        cfg_file = self.root / 'unbind-cfg.json'
        cfg_file.write_text(json.dumps(self.config))
        state.mkdir(mode=0o700)
        q2 = Queue(state / 'outbox.sqlite3', self.config)
        q2.bind('sounex:dataset:fixture', 'tbltest', 'recdead')
        q2.db.close()
        out_buf = io.StringIO()
        previous_umask = os.umask(0o077)
        try:
            with patch('sys.argv', ['asset_ledger.py', 'unbind', '--config', str(cfg_file),
                                    '--state-dir', str(state), '--asset', 'sounex:dataset:fixture',
                                    '--record-id', 'recdead']), redirect_stdout(out_buf):
                self.assertEqual(asset_ledger.main(), 0)
        finally:
            os.umask(previous_umask)
        self.assertEqual(json.loads(out_buf.getvalue())['unbound_record_id'], 'recdead')

    def test_wrong_asset_binding_and_duplicate_ids_do_not_write(self):
        self.client.rows['recother'] = dict(record_id='recother', fields={KEY_FIELD: 'sounex:dataset:other'})
        self.config['bindings'] = {'sounex:dataset:fixture': 'recother'}
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'record_owned_by_another_asset')
        self.assertEqual(self.client.updates, 0)
        self.config['bindings'] = {}
        for key in ('rec2', 'rec3'):
            self.client.rows[key] = dict(record_id=key, fields={KEY_FIELD: 'sounex:dataset:fixture'})
        self.retry()
        self.assertEqual(self.receipt()['error'], 'multiple_or_conflicting_records')
        self.assertEqual(self.client.creates, 0)

    def test_pending_older_version_blocks_new_version_until_resolved(self):
        self.submit()
        self.client.fail_create = LedgerError('1254302')
        self.queue.run(self.client)
        self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
        self.submit()
        self.assertEqual(self.receipt()['state'], 'blocked_by_previous')
        self.assertEqual(self.receipt()['error'], '1254302')
        self.client.fail_create = None
        self.retry()
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['version'], 'v2')
        self.assertEqual(self.client.creates, 1)

    def test_queue_survives_restart_and_refuses_target_change(self):
        self.submit()
        other = Queue(self.root/'queue.sqlite3', self.config)
        try:
            other.run(self.client)
        finally:
            other.db.close()
        self.assertEqual(self.receipt()['state'], 'synced')
        with self.assertRaisesRegex(LedgerError, 'target_changed'):
            Queue(self.root/'queue.sqlite3', dict(self.config, base_token='another'))

    def test_schema_probe_never_claims_write_permission(self):
        self.assertIn('write_not_yet_verified', check_access(self.client, self.config)['dataset'])
        with patch.object(self.client, 'fields', return_value=[]), self.assertRaisesRegex(LedgerError, 'text_columns_missing'):
            check_access(self.client, self.config)

    def test_cli_preserves_pending_queue_when_credentials_are_missing(self):
        self.submit()
        config = self.root/'config.json'
        config.write_text(json.dumps(self.config))
        state = self.root/'private-state'
        args = ['asset_ledger.py', 'run', '--config', str(config), '--share', str(self.share), '--state-dir', str(state)]
        with patch('sys.argv', args), patch.dict(os.environ, RMP_FEISHU_APP_ID='', RMP_FEISHU_APP_SECRET=''), redirect_stdout(io.StringIO()):
            previous_umask = os.umask(0o077)
            try:
                self.assertEqual(asset_ledger.main(), 1)
            finally:
                os.umask(previous_umask)
        status = json.loads((state/'status.json').read_text())
        self.assertEqual(status['worker_error'], 'credentials_missing')
        self.assertEqual(status['items'][0]['state'], 'pending')
        self.assertEqual((state/'outbox.sqlite3').stat().st_mode & 0o777, 0o600)

    def test_single_writer_lock(self):
        with locked(self.root/'state'):
            with self.assertRaisesRegex(LedgerError, 'worker_already_running'):
                with locked(self.root/'state'):
                    self.fail('second writer entered')

    def test_withdrawn_publication_does_not_write_pending_content(self):
        self.submit()
        self.queue.run(self.client, active_assets=set())
        self.assertEqual(self.client.creates, 0)
        self.assertEqual(self.receipt()['error'], 'publication_not_currently_shared')

    def test_directory_receipt_matches_current_metadata_and_hides_queue_details(self):
        self.submit()
        self.queue.run(self.client)
        payload = {'items': [], 'sources': []}
        add_shared_assets(payload, collect(self.share), self.queue.receipts())
        receipt = payload['items'][0]['ledger_sync']
        self.assertEqual(receipt['state'], 'synced')
        self.assertNotIn('client_token', receipt)
        self.assertNotIn('digest', receipt)
        self.card['summary'] = 'new description awaiting submission'
        self.submit()
        payload = {'items': [], 'sources': []}
        add_shared_assets(payload, collect(self.share), {'items': [dict(self.receipt(), digest='stale')]})
        self.assertEqual(payload['items'][0]['ledger_sync']['state'], 'requested')
        self.assertIsNone(payload['items'][0]['ledger_sync']['verified_at'])

    def test_bench_upload_checker_requires_task_split_metric(self):
        source = Path(__file__).resolve().parents[2]/'skills/sounex-skill/scripts/asset_check.py'
        spec = importlib.util.spec_from_file_location('asset_check_fixture', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.card['kind'] = 'bench'
        self.submit()
        (self.asset/'README.md').write_text('Synthetic fixture only')
        release = self.asset/'releases/v1'
        (release/'payload').mkdir(parents=True)
        (release/'payload/sample.txt').write_bytes(b'test')
        (release/'manifest.jsonl').write_text('{"path":"sample.txt","bytes":4}\n')
        result = module.check(self.asset.resolve(), 'bench')
        self.assertEqual(len(result['issues']), 3)
        self.card.update(task='classification', split='test', metric='accuracy')
        self.submit()
        result = module.check(self.asset.resolve(), 'bench')
        self.assertEqual(result['issues'], [])
        with self.assertRaisesRegex(ValueError, 'published'):
            module.request_ledger(self.asset, 'bench', result)

    def test_skill_marks_only_checked_published_metadata_and_worker_accepts_it(self):
        source = Path(__file__).resolve().parents[2]/'skills/sounex-skill/scripts/asset_check.py'
        spec = importlib.util.spec_from_file_location('asset_check_submission', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.card.pop('ledger_sync')
        self.submit()
        root = self.asset.resolve()
        (root/'README.md').write_text('Synthetic publication for testing only')
        release = root/'releases/v1'
        (release/'payload').mkdir(parents=True)
        (release/'payload/sample.txt').write_bytes(b'test')
        (release/'manifest.jsonl').write_text('{"path":"sample.txt","bytes":4}\n')
        result = module.check(root, 'dataset')
        # Redirect only the formal share root in the test; never write real /data/share.
        def fixture_path(value):
            return self.share.resolve() if str(value) == '/data/share' else Path(value)
        with patch.object(module, 'Path', side_effect=fixture_path):
            self.assertEqual(module.request_ledger(root, 'dataset', result)['state'], 'requested')
            result = module.check(root, 'dataset')
            changed = json.loads((root/'sounex-asset.json').read_text())
            changed['license'] = 'changed during validation'
            (root/'sounex-asset.json').write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, 'changed during check'):
                module.request_ledger(root, 'dataset', result)
            self.assertEqual(self.queue.enqueue(collect(self.share)), 0)
            result = module.check(root, 'dataset')
            module.request_ledger(root, 'dataset', result)
        self.assertEqual(self.queue.enqueue(collect(self.share)), 1)
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')

    def test_skill_request_ledger_signs_aliases_consistently_with_shared_assets(self):
        source = Path(__file__).resolve().parents[2]/'skills/sounex-skill/scripts/asset_check.py'
        spec = importlib.util.spec_from_file_location('asset_check_aliases', source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.card.pop('ledger_sync')
        self.card['aliases'] = ['  E-DAIC  ', 'E-DAIC']
        self.submit()
        root = self.asset.resolve()
        (root/'README.md').write_text('Synthetic publication with aliases')
        release = root/'releases/v1'
        (release/'payload').mkdir(parents=True)
        (release/'payload/sample.txt').write_bytes(b'test')
        (release/'manifest.jsonl').write_text('{"path":"sample.txt","bytes":4}\n')
        result = module.check(root, 'dataset')
        self.assertEqual(result['issues'], [])
        def fixture_path(value):
            return self.share.resolve() if str(value) == '/data/share' else Path(value)
        with patch.object(module, 'Path', side_effect=fixture_path):
            self.assertEqual(module.request_ledger(root, 'dataset', result)['state'], 'requested')
        self.client.rows['recpre'] = dict(record_id='recpre', fields={'数据名称': 'E-DAIC', '备注': '保留'})
        self.assertEqual(self.queue.enqueue(collect(self.share)), 1)
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.receipt()['record_id'], 'recpre')
        self.assertEqual(self.client.rows['recpre']['fields']['备注'], '保留')


class HTTPIntegrationTests(LedgerFixture):
    def test_http_upload_create_update_readback_and_idempotency(self):
        table, calls = self.client, []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle_api(self):
                url = urlsplit(self.path)
                body = json.loads(self.rfile.read(int(self.headers['Content-Length']))) if self.headers.get('Content-Length') else None
                calls.append((self.command, url.path, parse_qs(url.query), body, self.headers.get('Authorization')))
                if url.path.endswith('/tenant_access_token/internal'):
                    result = dict(code=0, tenant_access_token='synthetic-token')
                else:
                    self.server.auth_ok &= self.headers.get('Authorization') == 'Bearer synthetic-token'
                    if url.path.endswith('/fields'):
                        data = dict(items=table.fields('tbltest'), has_more=False)
                    elif url.path.endswith('/records/search'):
                        flt = (body or {}).get('filter') or {}
                        conds = flt.get('conditions') or []
                        if conds:
                            condition = conds[0]
                            items = table.find('tbltest', condition['field_name'], condition['value'][0])
                        else:
                            items = table.list_records('tbltest')
                        data = dict(items=items, has_more=False)
                    elif self.command == 'POST':
                        token = parse_qs(url.query)['client_token'][0]
                        self.server.uuid_ok &= uuid.UUID(token).version == 4
                        data = dict(record=table.create('tbltest', body['fields'], token))
                    elif self.command == 'PUT':
                        rec_id = url.path.rsplit('/', 1)[-1]
                        if rec_id not in table.rows:
                            raw = json.dumps(dict(code=1254004, msg='RecordIdNotFound')).encode()
                            self.send_response(404)
                            self.send_header('Content-Type', 'application/json')
                            self.send_header('Content-Length', str(len(raw)))
                            self.end_headers()
                            self.wfile.write(raw)
                            return
                        table.update('tbltest', rec_id, body['fields'])
                        data = dict(record=table.get('tbltest', rec_id))
                    else:
                        rec_id = url.path.rsplit('/', 1)[-1]
                        if rec_id not in table.rows:
                            raw = json.dumps(dict(code=1254004, msg='RecordIdNotFound')).encode()
                            self.send_response(404)
                            self.send_header('Content-Type', 'application/json')
                            self.send_header('Content-Length', str(len(raw)))
                            self.end_headers()
                            self.wfile.write(raw)
                            return
                        data = dict(record=table.get('tbltest', rec_id))
                        # Feishu can return text as multi-segment rich text with URLs and CRLF.
                        rich = {}
                        for k, v in data['record']['fields'].items():
                            if isinstance(v, str) and '\n' in v:
                                head, tail = v.split('\n', 1)
                                rich[k] = [{'type': 'text', 'text': head + '\r\n'}, {'type': 'text', 'text': tail}]
                            else:
                                rich[k] = [{'type': 'text', 'text': v}]
                        data['record']['fields'] = rich
                    result = dict(code=0, data=data)
                raw = json.dumps(result).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = handle_api

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.auth_ok = server.uuid_ok = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(asset_ledger, 'API', f'http://127.0.0.1:{server.server_port}'), patch.dict(os.environ,
                    RMP_FEISHU_APP_ID='synthetic-app', RMP_FEISHU_APP_SECRET='synthetic-secret'):
                client = Feishu(self.config)
                check_access(client, self.config)
                self.submit()
                self.queue.run(client)
                self.assertEqual(self.receipt()['state'], 'synced')
                table.rows['rec1']['fields']['人工意见'] = 'keep'
                self.card['version'] = self.card['ledger_sync']['version'] = 'v2'
                self.submit()
                self.queue.run(client)
                self.submit()
                self.queue.run(client)
                self.assertEqual((table.creates, table.updates), (1, 1))
                self.assertEqual(self.receipt()['state'], 'synced')
                self.assertTrue(server.auth_ok and server.uuid_ok)
                self.assertEqual(table.rows['rec1']['fields']['人工意见'], 'keep')
                update, = [row for row in calls if row[0] == 'PUT']
                self.assertEqual(set(update[3]['fields']), {KEY_FIELD, INFO_FIELD})
                self.assertNotIn('synthetic-secret', json.dumps(self.queue.receipts()))

                # Test CLI `snapshot` subcommand over real HTTP loopback API.
                cfg_path = self.root / 'http-config.json'
                cfg_path.write_text(json.dumps(self.config))
                snap_out = self.root / 'ledger-snapshot.json'
                buf = io.StringIO()
                previous_umask = os.umask(0o077)
                try:
                    with patch('sys.argv', ['asset_ledger.py', 'snapshot', '--config', str(cfg_path),
                                            '--out', str(snap_out), '--api-base', f'http://127.0.0.1:{server.server_port}']), redirect_stdout(buf):
                        self.assertEqual(asset_ledger.main(), 0)
                finally:
                    os.umask(previous_umask)
                saved_snap = json.loads(snap_out.read_text(encoding='utf-8'))
                ds = next(t for t in saved_snap['tables'] if t['kind'] == 'dataset')
                self.assertEqual(ds['status'], 'complete')
                self.assertEqual(ds['records'][0]['record_id'], 'rec1')
                self.assertEqual(ds['records'][0]['version'], 'v2')
                self.assertEqual(ds['records'][0]['human_fields']['人工意见'], 'keep')

                # Test HTTP 404 + Feishu 1254004 body maps cleanly to bound_record_deleted (not http_404/transport).
                del table.rows['rec1']
                self.card['version'] = self.card['ledger_sync']['version'] = 'v3'
                self.submit()
                self.queue.run(client)
                self.assertEqual(self.receipt()['error'], 'bound_record_deleted')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_sync_all_pipeline_partial_snapshot_retention_and_lock_conflict(self):
        # 2-table Feishu loopback mock with toggleable failure on model table
        store = {'tblds': {}, 'tblmd': {}}
        state = {'fail_model': False, 'seq': 0}

        class SyncAllHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle_api(self):
                url = urlsplit(self.path)
                body = json.loads(self.rfile.read(int(self.headers['Content-Length']))) if self.headers.get('Content-Length') else None
                if url.path.endswith('/tenant_access_token/internal'):
                    res = dict(code=0, tenant_access_token='tok')
                else:
                    segs = [s for s in url.path.split('/') if s]
                    tid = segs[5]
                    if tid == 'tblmd' and state['fail_model'] and url.path.endswith('/records/search'):
                        res = dict(code=1254302, msg='Forbidden')
                    elif url.path.endswith('/fields'):
                        name_f = '数据名称' if tid == 'tblds' else '模型名称'
                        res = dict(code=0, data=dict(items=[
                            dict(field_name=name_f, type=1, is_primary=True),
                            dict(field_name=KEY_FIELD, type=1, is_primary=False),
                            dict(field_name=INFO_FIELD, type=1, is_primary=False),
                        ], has_more=False))
                    elif url.path.endswith('/records/search'):
                        flt = (body or {}).get('filter') or {}
                        conds = flt.get('conditions') or []
                        rows = list(store[tid].values())
                        if conds:
                            c = conds[0]
                            rows = [r for r in rows if plain(r['fields'].get(c['field_name'])) == c['value'][0]]
                        res = dict(code=0, data=dict(items=rows, has_more=False))
                    elif self.command == 'POST':
                        state['seq'] += 1
                        rec = dict(record_id='rec' + str(state['seq']), fields=copy.deepcopy(body['fields']))
                        store[tid][rec['record_id']] = rec
                        res = dict(code=0, data=dict(record=rec))
                    elif self.command == 'PUT':
                        rid = segs[-1]
                        store[tid][rid]['fields'].update(body['fields'])
                        res = dict(code=0, data=dict(record=store[tid][rid]))
                    else:
                        rid = segs[-1]
                        res = dict(code=0, data=dict(record=store[tid][rid]))
                raw = json.dumps(res).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = handle_api

        server = ThreadingHTTPServer(('127.0.0.1', 0), SyncAllHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            api = f'http://127.0.0.1:{server.server_port}'
            cfg = {
                'base_token': 'basetest',
                'tables': {
                    'dataset': {'table_id': 'tblds', 'name_field': '数据名称'},
                    'model': {'table_id': 'tblmd', 'name_field': '模型名称'},
                },
                'bindings': {},
            }
            cfg_path = self.root / 'sync-all-cfg.json'
            cfg_path.write_text(json.dumps(cfg))
            state_dir = self.root / 'sync-all-state'
            snap_out = state_dir / 'snapshot.json'
            shared_out = self.root / 'shared-snap.json'
            reconcile_dir = self.root / 'reconcile-state'
            reconcile_cfg = self.root / 'reconcile.json'
            reconcile_cfg.write_text(json.dumps({
                'enabled': True,
                'state_dir': str(reconcile_dir),
                'shared_snapshot': str(shared_out),
                'ledger_snapshot': str(snap_out),
                'max_age_hours': 36,
            }))
            self.submit()
            buf = io.StringIO()
            prev_umask = os.umask(0o077)
            try:
                with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'), \
                     patch('sys.argv', ['asset_ledger.py', 'sync-all', '--config', str(cfg_path),
                                        '--state-dir', str(state_dir), '--share', str(self.share),
                                        '--snapshot-out', str(snap_out), '--shared-out', str(shared_out),
                                        '--reconcile-config', str(reconcile_cfg), '--api-base', api]), \
                     redirect_stdout(buf):
                    code = asset_ledger.main()
            finally:
                os.umask(prev_umask)
            summary = json.loads(buf.getvalue())
            # Bench table isn't configured, so reconcile status is 'partial' -> exit code 2, push & snapshot complete!
            self.assertEqual(code, 2)
            self.assertEqual(summary['push']['synced_items'], 1)
            self.assertTrue(summary['snapshot']['written'])
            self.assertEqual(summary['snapshot']['complete_tables'], 2)
            self.assertEqual(summary['reconcile']['findings'], 0)
            healthy_bytes = snap_out.read_bytes()

            # Without reconcile-config, all configured tables complete -> exit code 0!
            buf2 = io.StringIO()
            prev_umask = os.umask(0o077)
            try:
                with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'), \
                     patch('sys.argv', ['asset_ledger.py', 'sync-all', '--config', str(cfg_path),
                                        '--state-dir', str(state_dir), '--share', str(self.share),
                                        '--snapshot-out', str(snap_out), '--api-base', api]), \
                     redirect_stdout(buf2):
                    self.assertEqual(asset_ledger.main(), 0)
            finally:
                os.umask(prev_umask)
            self.assertEqual(json.loads(buf2.getvalue())['status'], 'ok')
            healthy_bytes = snap_out.read_bytes()

            # Partial table failure (model 1254302) -> MUST retain previous healthy snapshot and return exit 2!
            state['fail_model'] = True
            buf3 = io.StringIO()
            prev_umask = os.umask(0o077)
            try:
                with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'), \
                     patch('sys.argv', ['asset_ledger.py', 'sync-all', '--config', str(cfg_path),
                                        '--state-dir', str(state_dir), '--share', str(self.share),
                                        '--snapshot-out', str(snap_out), '--api-base', api]), \
                     redirect_stdout(buf3):
                    self.assertEqual(asset_ledger.main(), 2)
            finally:
                os.umask(prev_umask)
            s3 = json.loads(buf3.getvalue())
            self.assertFalse(s3['snapshot']['written'])
            self.assertTrue(s3['snapshot']['retained_previous'])
            self.assertEqual(snap_out.read_bytes(), healthy_bytes)

            # Concurrent single-writer lock conflict -> exit 1!
            state['fail_model'] = False
            buf4 = io.StringIO()
            with locked(state_dir):
                prev_umask = os.umask(0o077)
                try:
                    with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'), \
                         patch('sys.argv', ['asset_ledger.py', 'sync-all', '--config', str(cfg_path),
                                            '--state-dir', str(state_dir), '--share', str(self.share),
                                            '--api-base', api]), \
                         redirect_stdout(buf4):
                        self.assertEqual(asset_ledger.main(), 1)
                finally:
                    os.umask(prev_umask)
            self.assertEqual(json.loads(buf4.getvalue())['error'], 'worker_already_running')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class AssetPublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.share = self.root / 'share'
        for name in ROOTS.values():
            (self.share / name).mkdir(parents=True)
        self.src = self.root / 'src'
        (self.src / 'sub').mkdir(parents=True)
        (self.src / 'sample.txt').write_bytes(b'hello world\n')
        (self.src / 'sub' / 'meta.csv').write_bytes(b'id,val\n1,2\n')
        self.meta_path = self.root / 'semantic.json'
        self.meta = {
            'title': 'Synthetic Published Corpus',
            'version': '1.0.0',
            'summary': 'Deterministic atomic publish fixture.',
            'source': 'Synthetic Test Harness',
            'license': 'CC0',
            'quantity': '2 files',
            'usage': 'Unit test only.',
            'aliases': ['Synth-Pub'],
        }
        self.meta_path.write_text(json.dumps(self.meta), encoding='utf-8')
        script = Path(__file__).resolve().parents[2] / 'skills/sounex-skill/scripts/asset_publish.py'
        spec = importlib.util.spec_from_file_location('asset_publish_mod', script)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_dry_run_publish_no_overwrite_version_upgrade_and_mcp_receipt(self):
        # 1) --dry-run creates ZERO files and ZERO .staging-* dirs
        dry = self.mod.publish('dataset', 'synth-pub', self.src, self.meta_path,
                               share_root=self.share, request_ledger_sync=True, dry_run=True)
        self.assertEqual(dry['status'], 'dry_run')
        self.assertEqual(dry['files']['count'], 2)
        self.assertEqual(list((self.share / 'datasets').iterdir()), [])

        # 2) First atomic publish with --request-ledger-sync + mock loopback MCP
        catalog_id = dry['catalog_id']
        mcp_state = {'version': '1.0.0', 'state': 'synced'}

        class McpHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length))
                self.server.calls.append(req['params']['name'])
                reply = {
                    'jsonrpc': '2.0', 'id': req['id'],
                    'result': {'structuredContent': {'status': 'ok', 'data': {'items': [{
                        'id': catalog_id, 'kind': 'dataset', 'title': self.server.title,
                        'version': mcp_state['version'],
                        'ledger_sync': {'state': mcp_state['state'], 'version': mcp_state['version'],
                                        'record_id': 'recpub1', 'verified_at': '2026-12-15T16:00:00+00:00'},
                    }]}}},
                }
                raw = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        mcp_srv = ThreadingHTTPServer(('127.0.0.1', 0), McpHandler)
        mcp_srv.title = self.meta['title']
        mcp_srv.calls = []
        t = threading.Thread(target=mcp_srv.serve_forever, daemon=True)
        t.start()
        try:
            mcp_url = f'http://127.0.0.1:{mcp_srv.server_port}/mcp'
            with patch.dict(os.environ, {'HTTP_PROXY': 'http://127.0.0.1:1', 'http_proxy': 'http://127.0.0.1:1'}):
                res = self.mod.publish('dataset', 'synth-pub', self.src, self.meta_path,
                                       share_root=self.share, request_ledger_sync=True, verify_mcp=mcp_url)
            self.assertEqual(res['status'], 'published')
            self.assertEqual(res['files']['state'], 'published')
            self.assertEqual(res['index']['state'], 'indexed')
            self.assertEqual(res['ledger']['state'], 'synced')
            self.assertEqual(res['ledger']['record_id'], 'recpub1')
            self.assertEqual(mcp_srv.calls, ['asset_catalog'])
            # Verify shared_assets.collect accepts the published manifest + signed aliases!
            collected = collect(self.share)
            self.assertEqual(len(collected['items']), 1)
            self.assertTrue(collected['items'][0]['ledger_requested'])
            self.assertEqual(collected['items'][0]['aliases'], ['Synth-Pub'])
            # Verify manifest.jsonl has SHA-256 and exact byte sizes
            mlines = [json.loads(line) for line in Path(res['files']['manifest']).read_text().splitlines()]
            self.assertEqual([m['path'] for m in mlines], ['sample.txt', 'sub/meta.csv'])
            self.assertTrue(all(len(m['sha256']) == 64 for m in mlines))

            # 3) Re-publishing without --update-version MUST refuse overwrite
            with self.assertRaises(FileExistsError):
                self.mod.publish('dataset', 'synth-pub', self.src, self.meta_path, share_root=self.share)

            # 4) --update-version with SAME version MUST refuse overwrite
            with self.assertRaises(FileExistsError):
                self.mod.publish('dataset', 'synth-pub', self.src, self.meta_path,
                                 share_root=self.share, update_version=True)

            # 5) --update-version with 1.1.0 preserves releases/1.0.0 and does NOT claim synced for stale MCP v1.0.0!
            (self.src / 'sample.txt').write_bytes(b'updated v2\n')
            meta2 = self.root / 'semantic-v2.json'
            meta2.write_text(json.dumps({**self.meta, 'version': '1.1.0'}))
            res2 = self.mod.publish('dataset', 'synth-pub', self.src, meta2,
                                    share_root=self.share, update_version=True,
                                    request_ledger_sync=True, verify_mcp=mcp_url)
            self.assertEqual(res2['version'], '1.1.0')
            self.assertEqual(res2['ledger']['state'], 'requested')
            self.assertEqual((self.share / 'datasets/synth-pub/releases/1.0.0/payload/sample.txt').read_bytes(), b'hello world\n')
            self.assertEqual((self.share / 'datasets/synth-pub/releases/1.1.0/payload/sample.txt').read_bytes(), b'updated v2\n')
            # Zero leftover .staging-* dirs
            self.assertFalse(any(p.name.startswith('.staging-') for p in (self.share / 'datasets').iterdir()))
        finally:
            mcp_srv.shutdown()
            mcp_srv.server_close()
            t.join(timeout=2)

    def test_security_rejections_rollback_cleanup_and_bench_required_fields(self):
        # Traversal slug rejected
        with self.assertRaises(ValueError):
            self.mod.publish('dataset', '../escape', self.src, self.meta_path, share_root=self.share)
        # Non-loopback MCP rejected (SSRF guard)
        with self.assertRaises(ValueError):
            self.mod.publish('dataset', 'ok-slug', self.src, self.meta_path,
                             share_root=self.share, verify_mcp='http://evil.example:8772/mcp', dry_run=True)
        # Missing bench required fields (task/split/metric) rejected
        with self.assertRaisesRegex(ValueError, 'task'):
            self.mod.publish('bench', 'my-bench', self.src, self.meta_path, share_root=self.share)
        # Symlink escape inside source rejected with zero staging leftover
        outside = self.root / 'secret.txt'
        outside.write_text('secret')
        bad_src = self.root / 'bad-src'
        bad_src.mkdir()
        (bad_src / 'leak.txt').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.mod.publish('dataset', 'bad-link', bad_src, self.meta_path, share_root=self.share)
        self.assertEqual(list((self.share / 'datasets').iterdir()), [])

        # Mid-copy failure rolls back and cleans up .staging-* completely
        real_copy = self.mod._copy_with_sha256
        calls = {'n': 0}

        def failing_copy(s, d):
            calls['n'] += 1
            if calls['n'] == 2:
                raise OSError('simulated disk full')
            return real_copy(s, d)

        with patch.object(self.mod, '_copy_with_sha256', side_effect=failing_copy), self.assertRaises(OSError):
            self.mod.publish('dataset', 'rollback-ds', self.src, self.meta_path, share_root=self.share)
        self.assertEqual(list((self.share / 'datasets').iterdir()), [])

    def test_update_version_metadata_failure_rolls_back_release_and_mcp_strict_synced_proof(self):
        # AP-08b: publish v1.0.0, then fail while committing sounex-asset.json during --update-version 1.1.0.
        self.mod.publish('dataset', 'rollback-up', self.src, self.meta_path, share_root=self.share)
        meta2 = self.root / 'semantic-up2.json'
        meta2.write_text(json.dumps({**self.meta, 'version': '1.1.0'}))
        real_write = self.mod._atomic_write_text

        def fail_target_manifest(path, content, mode=0o644):
            if Path(path) == self.share / 'datasets' / 'rollback-up' / 'sounex-asset.json':
                raise OSError('simulated metadata commit error')
            return real_write(path, content, mode)

        with patch.object(self.mod, '_atomic_write_text', side_effect=fail_target_manifest), self.assertRaises(OSError):
            self.mod.publish('dataset', 'rollback-up', self.src, meta2, share_root=self.share, update_version=True)
        # Orphan releases/1.1.0 MUST be rolled back so retrying --update-version succeeds cleanly!
        self.assertFalse((self.share / 'datasets' / 'rollback-up' / 'releases' / '1.1.0').exists())
        retry_res = self.mod.publish('dataset', 'rollback-up', self.src, meta2, share_root=self.share, update_version=True)
        self.assertEqual(retry_res['version'], '1.1.0')
        self.assertTrue((self.share / 'datasets' / 'rollback-up' / 'releases' / '1.0.0').is_dir())
        self.assertTrue((self.share / 'datasets' / 'rollback-up' / 'releases' / '1.1.0').is_dir())

        # AP-11b & AP-11c: MCP item without ledger_sync.version on stale 1.0.0 OR missing verified_at must NEVER return synced!
        catalog_id = retry_res['catalog_id']
        scenarios = [
            {'version': '1.0.0', 'ledger_sync': {'state': 'synced', 'record_id': 'rec1', 'verified_at': '2026-12-15T16:00:00Z'}},
            {'version': '1.1.0', 'ledger_sync': {'state': 'synced', 'version': '1.1.0', 'record_id': 'rec1', 'verified_at': None}},
        ]
        idx = {'i': 0}

        class StrictMcpHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
                cur = scenarios[idx['i']]
                reply = {'jsonrpc': '2.0', 'id': req['id'], 'result': {'structuredContent': {'status': 'ok', 'data': {
                    'items': [{'id': catalog_id, 'kind': 'dataset', 'title': self.server.title, **cur}],
                }}}}
                raw = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = ThreadingHTTPServer(('127.0.0.1', 0), StrictMcpHandler)
        srv.title = self.meta['title']
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f'http://127.0.0.1:{srv.server_port}/mcp'
            obs1 = self.mod.verify_mcp_catalog(url, 'dataset', 'rollback-up', self.meta['title'], '1.1.0', requested=True)
            self.assertEqual(obs1['ledger']['state'], 'requested')
            idx['i'] = 1
            obs2 = self.mod.verify_mcp_catalog(url, 'dataset', 'rollback-up', self.meta['title'], '1.1.0', requested=True)
            self.assertEqual(obs2['ledger']['state'], 'requested')
            self.assertIsNone(obs2['ledger']['verified_at'])
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


class PlanASyncOwnerColdAndAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.share = self.root / 'share'
        self.cold = self.root / 'share_cold'
        for name in ROOTS.values():
            (self.share / name).mkdir(parents=True)
            (self.cold / name).mkdir(parents=True)
        self.src = self.root / 'src'
        self.src.mkdir()
        (self.src / 'clip.wav').write_bytes(b'RIFFdemo')
        self.meta_path = self.root / 'meta.json'
        self.meta = {
            'title': 'Plan A Speech Corpus',
            'version': '1.0.0',
            'summary': 'Synthetic dataset for Plan A sync, owner and cold migration tests.',
            'source': 'Synthetic Harness',
            'license': 'CC0',
            'quantity': '1 clip',
            'usage': 'Test only.',
        }
        self.meta_path.write_text(json.dumps(self.meta), encoding='utf-8')
        script = Path(__file__).resolve().parents[2] / 'skills/sounex-skill/scripts/asset_publish.py'
        spec = importlib.util.spec_from_file_location('asset_publish_plan_a', script)
        self.pub = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pub)

    def _start_mock_feishu(self, *, dataset_extra_fields=()):
        state = {
            'records': {'tblds': {}, 'tblmd': {}, 'tblbn': {}},
            'next_id': 1,
            'fields': {
                'tblds': [
                    {'field_name': '数据名称', 'type': 1, 'is_primary': True},
                    {'field_name': KEY_FIELD, 'type': 1},
                    {'field_name': INFO_FIELD, 'type': 1},
                    {'field_name': '跟进人', 'type': 1},
                    {'field_name': '备注', 'type': 1},
                    *list(dataset_extra_fields),
                ],
                'tblmd': [
                    {'field_name': '模型名称', 'type': 1, 'is_primary': True},
                    {'field_name': KEY_FIELD, 'type': 1},
                    {'field_name': INFO_FIELD, 'type': 1},
                ],
                'tblbn': [
                    {'field_name': 'Bench 名称', 'type': 1, 'is_primary': True},
                    {'field_name': KEY_FIELD, 'type': 1},
                    {'field_name': INFO_FIELD, 'type': 1},
                ],
            },
            'update_calls': [],
            'create_calls': [],
        }

        class MockFeishuHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _reply(self, payload, status=200):
                raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = self.path.split('?', 1)[0]
                parts = path.strip('/').split('/')
                if path.endswith('/fields'):
                    tid = parts[-2]
                    return self._reply({'code': 0, 'data': {'items': state['fields'][tid], 'has_more': False}})
                if '/records/' in path:
                    tid, rid = parts[-3], parts[-1]
                    row = state['records'][tid].get(rid)
                    if not row:
                        return self._reply({'code': 1254043, 'msg': 'not found'}, 404)
                    return self._reply({'code': 0, 'data': {'record': copy.deepcopy(row)}})
                return self._reply({'code': 404}, 404)

            def do_POST(self):
                path = self.path.split('?', 1)[0]
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
                if path.endswith('/auth/v3/tenant_access_token/internal'):
                    return self._reply({'code': 0, 'tenant_access_token': 'tok-mock-plan-a'})
                parts = path.strip('/').split('/')
                if path.endswith('/records/search'):
                    tid = parts[-3]
                    rows = list(state['records'][tid].values())
                    conds = ((body.get('filter') or {}).get('conditions')) or []
                    if conds:
                        fname = conds[0]['field_name']
                        want = conds[0]['value'][0]
                        rows = [r for r in rows if plain(r['fields'].get(fname)) == want]
                    return self._reply({'code': 0, 'data': {'items': copy.deepcopy(rows), 'has_more': False}})
                if path.endswith('/records'):
                    tid = parts[-2]
                    rid = f"recpa{state['next_id']}"
                    state['next_id'] += 1
                    rec = {'record_id': rid, 'fields': copy.deepcopy(body['fields'])}
                    state['records'][tid][rid] = rec
                    state['create_calls'].append((tid, rid, copy.deepcopy(body['fields'])))
                    return self._reply({'code': 0, 'data': {'record': copy.deepcopy(rec)}})
                return self._reply({'code': 404}, 404)

            def do_PUT(self):
                path = self.path.split('?', 1)[0]
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
                parts = path.strip('/').split('/')
                tid, rid = parts[-3], parts[-1]
                row = state['records'][tid].get(rid)
                if not row:
                    return self._reply({'code': 1254043, 'msg': 'not found'}, 404)
                row['fields'].update(body['fields'])
                state['update_calls'].append((tid, rid, copy.deepcopy(body['fields'])))
                return self._reply({'code': 0, 'data': {'record': copy.deepcopy(row)}})

        srv = ThreadingHTTPServer(('127.0.0.1', 0), MockFeishuHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        return f'http://127.0.0.1:{srv.server_port}', state

    def _start_portal(self, ledger_cfg_path, ledger_state_dir, feishu_api):
        import catalog
        import server as portal_server
        db_path = self.root / 'catalog.sqlite3'
        catalog.import_catalog({
            'schema_version': catalog.SCHEMA_VERSION,
            'generated_at': '2026-12-16T00:00:00Z',
            'sources': [],
            'assets': [],
        }, db_path)
        srv = portal_server.create_server(
            db_path, host='127.0.0.1', port=0,
            asset_ledger_config=ledger_cfg_path,
            asset_ledger_state_dir=ledger_state_dir,
            share_root=self.share,
            cold_share_root=self.cold,
            asset_ledger_api_base=feishu_api,
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        return f'http://127.0.0.1:{srv.server_port}'

    def _post_sync(self, portal_url, body_obj, headers=None):
        hdrs = {'Content-Type': 'application/json', 'X-Requested-With': 'SounexAssetCLI'}
        if headers:
            hdrs.update(headers)
        raw = json.dumps(body_obj, ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(portal_url + '/internal/asset-ledger/sync', data=raw, headers=hdrs, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode('utf-8'))

    def test_internal_sync_security_boundaries_and_full_lifecycle_with_cold_move(self):
        feishu_api, fstate = self._start_mock_feishu()
        cfg = {
            'base_token': 'basetest',
            'auto_claim_unique_title': True,
            'tables': {
                'dataset': {'table_id': 'tblds', 'name_field': '数据名称', 'owner_field': '跟进人'},
                'model': {'table_id': 'tblmd', 'name_field': '模型名称'},
                'bench': {'table_id': 'tblbn', 'name_field': 'Bench 名称'},
            },
            'bindings': {},
        }
        cfg_path = self.root / 'ledger.json'
        cfg_path.write_text(json.dumps(cfg), encoding='utf-8')
        state_dir = self.root / 'ledger-state'
        portal_url = self._start_portal(cfg_path, state_dir, feishu_api)
        sync_url = portal_url + '/internal/asset-ledger/sync'

        with patch.dict(os.environ, RMP_FEISHU_APP_ID='app-secret-id', RMP_FEISHU_APP_SECRET='top-secret-key-999'):
            # 1) Security checks: reject proxy/gateway/browser headers & missing CLI header & bad payloads
            for bad_hdr in (
                {'X-Forwarded-For': '203.0.113.5'},
                {'X-Real-IP': '198.51.100.7'},
                {'Forwarded': 'for=192.0.2.1'},
                {'Via': '1.1 gateway'},
                {'Origin': portal_url},
                {'Referer': portal_url + '/'},
            ):
                code, resp = self._post_sync(portal_url, {'kind': 'dataset', 'slug': 'plan-a'}, headers=bad_hdr)
                self.assertEqual(code, 403, bad_hdr)
                self.assertEqual(resp['error']['code'], 'proxy_or_browser_forbidden')

            req_no_cli = urllib.request.Request(
                sync_url, data=b'{"kind":"dataset","slug":"plan-a"}',
                headers={'Content-Type': 'application/json'}, method='POST',
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_no_cli, timeout=5)
            self.assertEqual(ctx.exception.code, 403)

            for bad_body in (
                {'kind': 'dataset', 'slug': '../escape'},
                {'kind': 'dataset', 'slug': 'plan-a', 'extra': 'forged'},
                {'kind': 'dataset', 'slug': 'plan-a', 'storage_tier': 's3'},
            ):
                code, _ = self._post_sync(portal_url, bad_body)
                self.assertEqual(code, 400, bad_body)

            # Unsigned disk manifest MUST be rejected (HTTP 400)
            unsigned_dir = self.share / 'datasets' / 'unsigned-ds'
            unsigned_dir.mkdir()
            (unsigned_dir / 'sounex-asset.json').write_text(json.dumps({
                **self.meta, 'schema': 'sounex.asset.v1', 'kind': 'dataset', 'visibility': 'lab', 'owner': '研发甲',
            }), encoding='utf-8')
            code, resp = self._post_sync(portal_url, {'kind': 'dataset', 'slug': 'unsigned-ds', 'owner': '研发甲'})
            self.assertEqual(code, 400)
            self.assertEqual(resp['error']['code'], 'invalid_asset_manifest')

            # Symlinked asset dir MUST be rejected (HTTP 400)
            (self.share / 'datasets' / 'sym-ds').symlink_to(unsigned_dir)
            code, resp = self._post_sync(portal_url, {'kind': 'dataset', 'slug': 'sym-ds'})
            self.assertEqual(code, 400)

            # 2) asset_publish --sync-ledger-url requires --owner and rejects non-loopback SSRF URL
            with self.assertRaisesRegex(ValueError, '--owner'):
                self.pub.publish('dataset', 'plan-a', self.src, self.meta_path,
                                 share_root=self.share, sync_ledger_url=sync_url)
            with self.assertRaisesRegex(ValueError, 'loopback'):
                self.pub.publish('dataset', 'plan-a', self.src, self.meta_path,
                                 share_root=self.share, owner='研发甲',
                                 sync_ledger_url='http://example.com:8765/internal/asset-ledger/sync')

            # 3) Full hot publish + immediate synchronous Feishu write + owner backfill
            #    Also verify BUG-R4-07: proxy env vars (HTTP_PROXY/http_proxy/ALL_PROXY) MUST be bypassed for loopback sync.
            with patch.dict(os.environ, {
                'HTTP_PROXY': 'http://127.0.0.1:1',
                'http_proxy': 'http://127.0.0.1:1',
                'ALL_PROXY': 'http://127.0.0.1:1',
            }):
                res = self.pub.publish(
                    'dataset', 'plan-a', self.src, self.meta_path,
                    share_root=self.share, owner='研发甲', sync_ledger_url=sync_url,
                )
            self.assertEqual(res['status'], 'published')
            self.assertEqual(res['owner'], '研发甲')
            self.assertEqual(res['storage_tier'], 'hot')
            self.assertEqual(res['files']['state'], 'published')
            self.assertEqual(res['ledger']['state'], 'synced')
            rec_id = res['ledger']['record_id']
            self.assertTrue(rec_id and res['ledger']['verified_at'])
            self.assertNotIn('top-secret-key-999', json.dumps(res))
            self.assertNotIn('top-secret-key-999', (state_dir / 'status.json').read_text(encoding='utf-8'))

            # Verify Feishu row has owner in both 平台入库信息 and empty 跟进人 column
            row = fstate['records']['tblds'][rec_id]['fields']
            self.assertEqual(row['跟进人'], '研发甲')
            self.assertIn('负责人：研发甲', row[INFO_FIELD])
            self.assertIn('共享目录：/data/share/datasets/plan-a', row[INFO_FIELD])

            # Caller forging different owner than signed disk manifest MUST be rejected
            code, _ = self._post_sync(portal_url, {'kind': 'dataset', 'slug': 'plan-a', 'owner': '伪造人'})
            self.assertEqual(code, 400)

            # 4) Human modifies 跟进人 in Feishu; --update-meta with new owner updates 平台入库信息 WITHOUT overwriting human's 跟进人!
            row['跟进人'] = '人类维护者'
            row['备注'] = '重要伦理批件号-001'
            upd = self.pub.update_meta(
                'dataset', 'plan-a', share_root=self.share, owner='研发乙', sync_ledger_url=sync_url,
            )
            self.assertEqual(upd['status'], 'published')
            self.assertEqual(upd['ledger']['state'], 'synced')
            self.assertEqual(upd['ledger']['record_id'], rec_id)
            row = fstate['records']['tblds'][rec_id]['fields']
            self.assertEqual(row['跟进人'], '人类维护者')
            self.assertEqual(row['备注'], '重要伦理批件号-001')
            self.assertIn('负责人：研发乙', row[INFO_FIELD])

            # 5) --move-to-cold migrates hot -> cold, updates SAME Feishu row to /data/share_cold, 0 duplicate rows!
            moved = self.pub.move_to_cold(
                'dataset', 'plan-a', share_root=self.share, cold_root=self.cold,
                sync_ledger_url=sync_url,
            )
            self.assertEqual(moved['status'], 'published')
            self.assertEqual(moved['storage_tier'], 'cold')
            self.assertEqual(moved['ledger']['state'], 'synced')
            self.assertEqual(moved['ledger']['record_id'], rec_id)
            hot = self.share / 'datasets' / 'plan-a'
            self.assertTrue(hot.is_symlink())
            self.assertTrue(hot.samefile(self.cold / 'datasets' / 'plan-a'))
            self.assertTrue((self.cold / 'datasets' / 'plan-a' / 'releases' / '1.0.0' / 'payload' / 'clip.wav').is_file())
            self.assertIn('迁至冷盘', (self.cold / 'datasets' / 'plan-a' / 'README.md').read_text(encoding='utf-8'))
            self.assertEqual(len(fstate['records']['tblds']), 1)
            row = fstate['records']['tblds'][rec_id]['fields']
            self.assertIn('共享目录：/data/share_cold/datasets/plan-a', row[INFO_FIELD])
            self.assertIn('存储层级：冷盘', row[INFO_FIELD])
            self.assertEqual(row['跟进人'], '人类维护者')

            # Remove unrelated unsigned/symlink test dirs so reconcile sees only plan-a on cold -> 0 findings!
            (self.share / 'datasets' / 'sym-ds').unlink()
            shutil.rmtree(unsigned_dir)
            shared_snap = collect(self.share, cold_share=self.cold)
            client = Feishu(cfg, api_base=feishu_api)
            ledger_snap = fetch_ledger_snapshot(client, cfg, observed_at=shared_snap['observed_at'])
            inv = storage_inventory(shared=shared_snap, as_of=shared_snap['observed_at'], max_age_hours=36)
            rep = reconcile(inv, ledger_snap, as_of=shared_snap['observed_at'], max_age_hours=36)
            self.assertEqual(rep['findings'], [])

            # An unchanged local digest cannot stand in for a live receipt after deletion.
            del fstate['records']['tblds'][rec_id]
            retry = asset_ledger.sync_asset(cfg, state_dir, self.share, kind='dataset', slug='plan-a',
                                            storage_tier='cold', cold_share=self.cold, api_base=feishu_api)
            self.assertFalse(retry['ok'])
            self.assertIsNone(retry['verified_at'])
            self.assertEqual(retry['error'], 'bound_record_deleted')
            self.assertFalse(fstate['records']['tblds'])

    def test_move_to_cold_rollback_no_overwrite_root_readme_and_unreachable_sync(self):
        # 1) Ensure root README across hot & cold without overwriting existing custom README
        (self.share / 'models' / 'README.md').write_text('# Custom Models Root\n', encoding='utf-8')
        rm_res = self.pub.ensure_root_readme(share_root=self.share, cold_root=self.cold)
        self.assertEqual(rm_res['status'], 'ok')
        self.assertEqual((self.share / 'models' / 'README.md').read_text(encoding='utf-8'), '# Custom Models Root\n')
        self.assertTrue((self.share / 'datasets' / 'README.md').is_file())
        self.assertTrue((self.cold / 'datasets' / 'README.md').is_file())

        # 2) Publish hot asset with unreachable sync endpoint -> honest partial / sync_failed, exit code 2
        buf = io.StringIO()
        with redirect_stdout(buf):
            exit_code = self.pub.main([
                '--kind', 'dataset', '--slug', 'offline-ds',
                '--source-dir', str(self.src), '--meta', str(self.meta_path),
                '--share-root', str(self.share), '--owner', '研发丙',
                '--sync-ledger-url', 'http://127.0.0.1:1/internal/asset-ledger/sync',
            ])
        self.assertEqual(exit_code, 2)
        out = json.loads(buf.getvalue())
        self.assertEqual(out['status'], 'partial')
        self.assertEqual(out['files']['state'], 'published')
        self.assertEqual(out['ledger']['state'], 'sync_failed')
        self.assertEqual(out['ledger']['error'], 'sync_endpoint_unreachable')

        # 3) --move-to-cold refuses overwrite if cold target already exists
        (self.cold / 'datasets' / 'offline-ds').mkdir()
        with self.assertRaises(FileExistsError):
            self.pub.move_to_cold('dataset', 'offline-ds', share_root=self.share, cold_root=self.cold)
        (self.cold / 'datasets' / 'offline-ds').rmdir()

        # 4) Mid-migration failure rolls back cold target and preserves hot directory untouched
        orig_rename = os.rename
        def fail_hot_backup(src, dst):
            if Path(src) == self.share / 'datasets' / 'offline-ds':
                raise OSError('simulated cross-step failure')
            return orig_rename(src, dst)

        with patch('os.rename', side_effect=fail_hot_backup), self.assertRaises(OSError):
            self.pub.move_to_cold('dataset', 'offline-ds', share_root=self.share, cold_root=self.cold)
        self.assertTrue((self.share / 'datasets' / 'offline-ds' / 'releases' / '1.0.0' / 'payload' / 'clip.wav').is_file())
        self.assertFalse((self.cold / 'datasets' / 'offline-ds').exists())

    def test_optional_audit_column_writeback_and_graceful_skip(self):
        # Case A: audit_field not configured -> audit_column_not_configured, 0 writes
        feishu_api, fstate = self._start_mock_feishu(
            dataset_extra_fields=({'field_name': '平台巡检状态', 'type': 1},),
        )
        fstate['records']['tblds']['recaud1'] = {
            'record_id': 'recaud1',
            'fields': {'数据名称': '语料A', '备注': '保留人工备注'},
        }
        fstate['records']['tblds']['recaud2'] = {
            'record_id': 'recaud2',
            'fields': {'数据名称': '语料B', '平台巡检状态': '[巡检] 旧差异'},
        }
        report = {
            'schema': 'sounex.resource-reconciliation.v1',
            'status': 'complete',
            'gaps': [],
            'generated_at': '2026-12-16T00:00:00+00:00',
            'ledger': {'dataset': {'ready': True}, 'model': {'ready': True}, 'bench': {'ready': True}},
            'findings': [{
                'id': 'difference-abc', 'code': 'path_mismatch', 'kind': 'dataset',
                'title': '同一资源的位置不一致', 'detail': '目录已移至冷盘',
                'record': {'record_id': 'recaud1'}, 'related_records': [],
                'status': 'open', 'observation': 'present',
            }],
        }
        cfg_no_col = {
            'base_token': 'basetest',
            'tables': {'dataset': {'table_id': 'tblds', 'name_field': '数据名称'}},
            'bindings': {},
        }
        with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'):
            client = Feishu(cfg_no_col, api_base=feishu_api)
            res_skip = asset_ledger.write_audit_issues(client, cfg_no_col, report)
            self.assertEqual(res_skip['status'], 'audit_column_not_configured')
            self.assertEqual(fstate['update_calls'], [])
            self.assertEqual(fstate['create_calls'], [])

            # Case B: audit_field configured -> writes ONLY audit_field on existing rows, clears resolved '[巡检]'
            cfg_with_col = {
                'base_token': 'basetest',
                'tables': {
                    'dataset': {'table_id': 'tblds', 'name_field': '数据名称', 'audit_field': '平台巡检状态'},
                    'model': {'table_id': 'tblmd', 'name_field': '模型名称', 'audit_field': '平台巡检状态'},
                },
                'bindings': {},
            }
            res_ok = asset_ledger.write_audit_issues(client, cfg_with_col, report)
            self.assertEqual(res_ok['status'], 'ok')
            self.assertEqual(res_ok['tables']['dataset']['updated'], 1)
            self.assertEqual(res_ok['tables']['dataset']['cleared'], 1)
            # model table lacks 平台巡检状态 column -> gracefully marked audit_column_not_configured!
            self.assertEqual(res_ok['tables']['model']['status'], 'audit_column_not_configured')
            self.assertEqual(fstate['create_calls'], [])
            # Verify ONLY audit_field was written and human 备注 stayed untouched
            self.assertTrue(all(set(fields.keys()) == {'平台巡检状态'} for _, _, fields in fstate['update_calls']))
            self.assertIn('同一资源的位置不一致', fstate['records']['tblds']['recaud1']['fields']['平台巡检状态'])
            self.assertEqual(fstate['records']['tblds']['recaud1']['fields']['备注'], '保留人工备注')
            self.assertEqual(fstate['records']['tblds']['recaud2']['fields']['平台巡检状态'], '正常')

            # Case C (BUG-R4-02): partial/not_rechecked report MUST NOT clear existing [巡检] warnings to 正常!
            fstate['records']['tblds']['recaud3'] = {
                'record_id': 'recaud3',
                'fields': {'数据名称': '语料C', '平台巡检状态': '[巡检] 共享资源目录缺少 README.md 说明文件'},
            }
            partial_report = {
                'schema': 'sounex.resource-reconciliation.v1',
                'status': 'partial',
                'gaps': [{'scope': '/data/share/datasets', 'reason': '扫描未完成'}],
                'ledger': {'dataset': {'ready': True}, 'model': {'ready': True}, 'bench': {'ready': True}},
                'findings': [{
                    'id': 'difference-not-rechecked', 'code': 'missing_readme', 'kind': 'dataset',
                    'title': '共享资源目录缺少 README.md 说明文件',
                    'record': {'record_id': 'recaud3'}, 'related_records': [],
                    'status': 'open', 'observation': 'not_rechecked',
                }],
            }
            before_updates = len(fstate['update_calls'])
            res_partial = asset_ledger.write_audit_issues(client, cfg_with_col, partial_report)
            self.assertEqual(res_partial['tables']['dataset']['cleared'], 0)
            self.assertEqual(len(fstate['update_calls']), before_updates)
            self.assertEqual(
                fstate['records']['tblds']['recaud3']['fields']['平台巡检状态'],
                '[巡检] 共享资源目录缺少 README.md 说明文件',
            )

            # Case D: audit-report --dry-run previews archive_only & duplicate_ledger & clears with ZERO PUT writes!
            fstate['records']['tblds']['recaud4'] = {
                'record_id': 'recaud4', 'fields': {'数据名称': '压缩包语料', '平台巡检状态': ''},
            }
            fstate['records']['tblds']['recaud5'] = {
                'record_id': 'recaud5', 'fields': {'数据名称': '重名语料', '平台巡检状态': ''},
            }
            dry_report = {
                'schema': 'sounex.resource-reconciliation.v1',
                'status': 'complete',
                'gaps': [],
                'ledger': {'dataset': {'ready': True}, 'model': {'ready': True}, 'bench': {'ready': True}},
                'findings': [
                    {
                        'id': 'difference-arch', 'code': 'archive_only', 'kind': 'dataset',
                        'title': '目录仅含未解压压缩包，需解压整理', 'detail': '台账路径直接指向压缩包文件',
                        'record': {'record_id': 'recaud4'}, 'related_records': [],
                        'status': 'open', 'observation': 'present',
                    },
                    {
                        'id': 'difference-dup', 'code': 'duplicate_ledger', 'kind': 'dataset',
                        'title': '台账存在重复路径或同名记录，需核对去重', 'detail': '重复名称：重名语料',
                        'record': None, 'related_records': ['recaud4', 'recaud5'],
                        'status': 'open', 'observation': 'present',
                    },
                ],
            }
            cfg_path = self.root / 'audit-dry-cfg.json'
            cfg_path.write_text(json.dumps(cfg_with_col), encoding='utf-8')
            rep_path = self.root / 'audit-dry-report.json'
            rep_path.write_text(json.dumps(dry_report), encoding='utf-8')
            before_dry_updates = len(fstate['update_calls'])
            buf = io.StringIO()
            prev_umask = os.umask(0o077)
            try:
                with patch('sys.argv', ['asset_ledger.py', 'audit-report', '--config', str(cfg_path),
                                        '--reconcile-report', str(rep_path), '--api-base', feishu_api, '--dry-run']), \
                     redirect_stdout(buf):
                    rc = asset_ledger.main()
            finally:
                os.umask(prev_umask)
            self.assertEqual(rc, 0)
            dry_out = json.loads(buf.getvalue())
            self.assertTrue(dry_out['dry_run'])
            self.assertEqual(len(fstate['update_calls']), before_dry_updates)
            ds_dry = dry_out['tables']['dataset']
            self.assertEqual((ds_dry['updated'], ds_dry['cleared']), (0, 0))
            self.assertEqual(ds_dry['would_update'], 2)
            self.assertEqual(ds_dry['would_clear'], 2)  # recaud1 & recaud3 had '[巡检]...' and are now clean in dry_report
            planned_by_id = {p['record_id']: p for p in ds_dry['planned']}
            self.assertIn('目录仅含未解压压缩包', planned_by_id['recaud4']['proposed'])
            self.assertIn('台账存在重复路径或同名记录', planned_by_id['recaud4']['proposed'])
            self.assertIn('台账存在重复路径或同名记录', planned_by_id['recaud5']['proposed'])
            self.assertEqual(planned_by_id['recaud1']['action'], 'clear')
            self.assertEqual(planned_by_id['recaud1']['proposed'], '正常')
            # Confirm actual Feishu records were NOT mutated during --dry-run!
            self.assertEqual(fstate['records']['tblds']['recaud4']['fields']['平台巡检状态'], '')
            self.assertEqual(fstate['records']['tblds']['recaud5']['fields']['平台巡检状态'], '')

    def test_cold_embedded_paths_and_cross_tier_duplicate_fail_closed(self):
        # BUG-R4-01: embedded/annotated/node-prefixed /data/share_cold paths must NOT truncate to /data/share
        for raw, expected in (
            ('/data/share_cold/datasets/demo-cold（冷盘归档）', '/data/share_cold/datasets/demo-cold'),
            ('冷盘路径：/data/share_cold/models/qwen-cold\n备注：已归档', '/data/share_cold/models/qwen-cold'),
            ('101:/data/share_cold/bench/b1', '/data/share_cold/bench/b1'),
            ('存放：/data/share_cold/public/rmp/datasets/a\n旧入口：/data/share/datasets/a',
             '/data/share_cold/public/rmp/datasets/a'),
        ):
            self.assertEqual(asset_ledger._parse_snapshot_path(raw), (expected, 'share'))

        # BUG-R4-03a: asset_publish refuses cross-tier duplicate slug (hot -> cold and cold -> hot)
        self.pub.publish('dataset', 'dup-tier', self.src, self.meta_path,
                         share_root=self.share, cold_root=self.cold, storage_tier='hot')
        with self.assertRaisesRegex(FileExistsError, '--move-to-cold'):
            self.pub.publish('dataset', 'dup-tier', self.src, self.meta_path,
                             share_root=self.share, cold_root=self.cold, storage_tier='cold')
        self.pub.publish('dataset', 'cold-only', self.src, self.meta_path,
                         share_root=self.share, cold_root=self.cold, storage_tier='cold')
        with self.assertRaisesRegex(FileExistsError, 'opposite storage tier'):
            self.pub.publish('dataset', 'cold-only', self.src, self.meta_path,
                             share_root=self.share, cold_root=self.cold, storage_tier='hot')

        # BUG-R4-03b: manual duplicate across hot+cold fails closed in collect/enqueue/sync_asset and keeps unique catalog IDs
        shutil.copytree(self.share / 'datasets' / 'dup-tier', self.cold / 'datasets' / 'dup-tier')
        snap = collect(self.share, cold_share=self.cold)
        dup_items = [r for r in snap['items'] if r['location'].endswith('/dup-tier')]
        self.assertEqual(len(dup_items), 2)
        self.assertEqual(len({r['id'] for r in dup_items}), 2)
        self.assertTrue(all(r.get('tier_conflict') and not r.get('ledger_requested') for r in dup_items))

        cfg = {'base_token': 'basetest', 'tables': {'dataset': {'table_id': 'tblds', 'name_field': '数据名称'}}, 'bindings': {}}
        q = Queue(self.root / 'dup-outbox.sqlite3', cfg)
        self.addCleanup(q.db.close)
        synthetic_dup_snap = {
            'schema_version': 1, 'observed_at': '2026-12-16T12:00:00+00:00',
            'rejected': {'dataset': 0, 'model': 0, 'bench': 0},
            'items': [
                {'id': 'shared-dataset-same', 'kind': 'dataset', 'location': '/data/share/datasets/dup-tier', 'storage_tier': 'hot',
                 'declared': True, 'ledger_requested': True, 'has_readme': True, 'fields': {**self.meta}},
                {'id': 'shared-dataset-same', 'kind': 'dataset', 'location': '/data/share_cold/datasets/dup-tier', 'storage_tier': 'cold',
                 'declared': True, 'ledger_requested': True, 'has_readme': True, 'fields': {**self.meta}},
            ],
        }
        self.assertEqual((q.enqueue(synthetic_dup_snap), q.enqueue(synthetic_dup_snap)), (0, 0))
        payload = {'items': [], 'sources': []}
        add_shared_assets(payload, synthetic_dup_snap)
        self.assertEqual(len({i['id'] for i in payload['items']}), 2)
        with self.assertRaisesRegex(ValueError, 'both hot and cold'):
            asset_ledger.sync_asset(cfg, self.root / 'dup-state', self.share,
                                    kind='dataset', slug='dup-tier', storage_tier='hot', cold_share=self.cold)

    def test_round5_hardening_sha256_cold_verify_symlink_releases_signing_rollback_and_version_binding(self):
        # 1) D3-02: Chinese/space literal and embedded paths must NOT truncate into container roots or false duplicates
        cases = [
            ('/data/share/datasets/中文 目录/sub dir', '/data/share/datasets/中文 目录/sub dir'),
            ('冷盘：/data/share_cold/datasets/中文 目录（备注）', '/data/share_cold/datasets/中文 目录'),
            ('/data/share/datasets/set one', '/data/share/datasets/set one'),
            ('/data/share/datasets/set two', '/data/share/datasets/set two'),
            ('/data/share/datasets/abc中文', '/data/share/datasets/abc中文'),
        ]
        parsed_records = []
        for idx, (raw, expected) in enumerate(cases):
            got_path, got_node = asset_ledger._parse_snapshot_path(raw)
            self.assertEqual((got_path, got_node), (expected, 'share'), raw)
            parsed_records.append({'record_id': f'reczh{idx}', 'path': got_path, 'node': got_node})
        snap = {
            'schema': 'sounex.ledger-snapshot.v1',
            'tables': [
                {'kind': 'dataset', 'table_id': 'tblds', 'status': 'complete',
                 'observed_at': '2026-12-16T12:00:00+00:00', 'records': parsed_records},
                {'kind': 'model', 'table_id': 'tblmd', 'status': 'complete',
                 'observed_at': '2026-12-16T12:00:00+00:00', 'records': []},
                {'kind': 'bench', 'table_id': 'tblbn', 'status': 'complete',
                 'observed_at': '2026-12-16T12:00:00+00:00', 'records': []},
            ],
        }
        rep = reconcile({'assets': [], 'coverage': [], 'gaps': [], 'member_candidates': []},
                        snap, as_of='2026-12-16T12:00:00+00:00', max_age_hours=36)
        self.assertEqual(rep['findings'], [])

        # 2) D2-07: EIO during request_ledger signing rolls back new publish AND restores signed v1 on --update-version
        orig_replace = os.replace
        def fail_manifest_sign(src_p, dst_p):
            if Path(dst_p) == self.share / 'datasets' / 'sign-fail' / 'sounex-asset.json' and Path(src_p).parent == Path(dst_p).parent:
                raise OSError(5, 'Input/output error')
            return orig_replace(src_p, dst_p)
        with patch('os.replace', side_effect=fail_manifest_sign), self.assertRaises(OSError):
            self.pub.publish('dataset', 'sign-fail', self.src, self.meta_path,
                             share_root=self.share, request_ledger_sync=True)
        self.assertFalse((self.share / 'datasets' / 'sign-fail').exists())

        self.pub.publish('dataset', 'sign-up', self.src, self.meta_path,
                         share_root=self.share, request_ledger_sync=True)
        orig_v1_manifest = (self.share / 'datasets' / 'sign-up' / 'sounex-asset.json').read_text(encoding='utf-8')
        meta_v2 = self.root / 'meta-v2.json'
        meta_v2.write_text(json.dumps({**self.meta, 'version': '2.0.0'}), encoding='utf-8')
        replace_hits = {'n': 0}
        def fail_second_target_manifest(src_p, dst_p):
            if Path(dst_p) == self.share / 'datasets' / 'sign-up' / 'sounex-asset.json':
                replace_hits['n'] += 1
                if replace_hits['n'] == 2:
                    raise OSError(5, 'Input/output error')
            return orig_replace(src_p, dst_p)
        with patch('os.replace', side_effect=fail_second_target_manifest), self.assertRaises(OSError):
            self.pub.publish('dataset', 'sign-up', self.src, meta_v2,
                             share_root=self.share, update_version=True, request_ledger_sync=True)
        self.assertFalse((self.share / 'datasets' / 'sign-up' / 'releases' / '2.0.0').exists())
        self.assertEqual((self.share / 'datasets' / 'sign-up' / 'sounex-asset.json').read_text(encoding='utf-8'), orig_v1_manifest)

        # 3) D3-09: symlinked releases/ dir on --update-version rejected BEFORE external write or manifest change
        ext_rel = self.root / 'ext-releases'
        (self.share / 'datasets' / 'sign-up' / 'releases').rename(ext_rel)
        (self.share / 'datasets' / 'sign-up' / 'releases').symlink_to(ext_rel)
        with self.assertRaisesRegex(ValueError, 'releases directory must not be a symlink'):
            self.pub.publish('dataset', 'sign-up', self.src, meta_v2,
                             share_root=self.share, update_version=True, request_ledger_sync=True)
        self.assertFalse((ext_rel / '2.0.0').exists())
        self.assertEqual((self.share / 'datasets' / 'sign-up' / 'sounex-asset.json').read_text(encoding='utf-8'), orig_v1_manifest)
        (self.share / 'datasets' / 'sign-up' / 'releases').unlink()
        ext_rel.rename(self.share / 'datasets' / 'sign-up' / 'releases')

        # 4) D2-08: same-size silent payload corruption on cold copy aborts migration and preserves hot original
        real_copy = self.pub._copy_with_sha256
        def silent_corrupt_copy(src_f, dst_f):
            res = real_copy(src_f, dst_f)
            if src_f.name == 'clip.wav':
                dst_f.write_bytes(b'CORRUPTd')  # exact same 8-byte length as b'RIFFdemo'
            return res
        with patch.object(self.pub, '_copy_with_sha256', side_effect=silent_corrupt_copy), \
             self.assertRaisesRegex(ValueError, 'SHA-256'):
            self.pub.move_to_cold('dataset', 'sign-up', share_root=self.share, cold_root=self.cold)
        self.assertTrue((self.share / 'datasets' / 'sign-up' / 'releases' / '1.0.0' / 'payload' / 'clip.wav').read_bytes() == b'RIFFdemo')
        self.assertFalse((self.cold / 'datasets' / 'sign-up').exists())

        # 5) D4-06 + D1-01/02/03 on Portal: divergent disk version returns 409 manifest_version_mismatch (never false synced),
        #    and duplicate Host/X-Requested-With & Sec-Fetch-Dest/User are rejected with 403.
        feishu_api, _ = self._start_mock_feishu()
        cfg = {
            'base_token': 'basetest',
            'tables': {'dataset': {'table_id': 'tblds', 'name_field': '数据名称'}},
            'bindings': {},
        }
        cfg_path = self.root / 'r5-ledger.json'
        cfg_path.write_text(json.dumps(cfg), encoding='utf-8')
        portal_url = self._start_portal(cfg_path, self.root / 'r5-state', feishu_api)
        sync_url = portal_url + '/internal/asset-ledger/sync'
        local_share = self.root / 'divergent-47-share'
        (local_share / 'datasets').mkdir(parents=True)
        with patch.dict(os.environ, RMP_FEISHU_APP_ID='app', RMP_FEISHU_APP_SECRET='sec'):
            # Server share has v1.0.0 signed
            self.pub.publish('dataset', 'div-ds', self.src, self.meta_path,
                             share_root=self.share, owner='研发甲', request_ledger_sync=True)
            # Local divergent disk publishes v2.0.0 and tries to sync against server seeing v1.0.0 -> MUST fail with 409!
            div_res = self.pub.publish('dataset', 'div-ds', self.src, meta_v2,
                                       share_root=local_share, owner='研发甲', sync_ledger_url=sync_url)
            self.assertEqual(div_res['status'], 'partial')
            self.assertEqual(div_res['ledger']['state'], 'sync_failed')
            self.assertEqual(div_res['ledger']['error'], 'manifest_version_mismatch')

            # Portal rejects Sec-Fetch-Dest / Sec-Fetch-User with 403
            for hdr in ({'Sec-Fetch-Dest': 'document'}, {'Sec-Fetch-User': '?1'}):
                code, resp = self._post_sync(portal_url, {'kind': 'dataset', 'slug': 'div-ds'}, headers=hdr)
                self.assertEqual(code, 403, hdr)
                self.assertEqual(resp['error']['code'], 'proxy_or_browser_forbidden')

            # Portal with non-existent config file returns 503 ledger_sync_not_configured (not 404)
            portal_missing_cfg = self._start_portal(self.root / 'absent-ledger.json', self.root / 'r5-state-2', feishu_api)
            code, resp = self._post_sync(portal_missing_cfg, {'kind': 'dataset', 'slug': 'div-ds'})
            self.assertEqual(code, 503)
            self.assertEqual(resp['error']['code'], 'ledger_sync_not_configured')


if __name__ == '__main__':
    unittest.main()
