"""Public-upload to ledger behavior; uses synthetic assets and a fake Feishu table."""
import copy
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import tempfile
import unittest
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


if __name__ == '__main__':
    unittest.main()
