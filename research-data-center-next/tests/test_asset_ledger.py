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
from asset_ledger import KEY_FIELD, INFO_FIELD, Feishu, LedgerError, Queue, check_access, locked
from shared_assets import ROOTS, collect, publication_digest
from resource_library import add_shared_assets


class FakeFeishu:
    def __init__(self):
        self.rows, self.creates, self.updates = {}, 0, 0
        self.fail_create = self.fail_update = self.fail_get = None
        self.lose_create_response = False
        self.bad_readback = False

    def fields(self, table):
        return [dict(field_name=name, type=1, is_primary=name == '数据名称')
                for name in ('数据名称', KEY_FIELD, INFO_FIELD)]

    def find(self, table, field, value):
        return [copy.deepcopy(row) for row in self.rows.values() if row['fields'].get(field) == value]

    def get(self, table, record):
        if self.fail_get:
            raise self.fail_get
        row = copy.deepcopy(self.rows[record])
        if self.bad_readback:
            row['fields'][INFO_FIELD] = 'not persisted'
        return row

    def create(self, table, fields, token):
        if self.fail_create:
            raise self.fail_create
        self.creates += 1
        record = dict(record_id='rec' + str(self.creates), fields=copy.deepcopy(fields))
        self.rows[record['record_id']] = record
        if self.lose_create_response:
            self.lose_create_response = False
            raise LedgerError('transport_or_response', uncertain=True)
        return copy.deepcopy(record)

    def update(self, table, record, fields):
        if self.fail_update:
            raise self.fail_update
        self.updates += 1
        self.rows[record]['fields'].update(fields)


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
            self.card['ledger_sync']['metadata_sha256'] = publication_digest(
                self.card['kind'], {key: self.card[key].strip() for key in keys})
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

    def test_same_title_needs_binding_not_another_row(self):
        self.client.rows['rechuman'] = dict(record_id='rechuman', fields={'数据名称': self.card['title'], '人工意见': 'original'})
        self.submit()
        self.queue.run(self.client)
        self.assertEqual(self.receipt()['error'], 'existing_title_requires_admin_binding')
        self.assertEqual(self.client.creates, 0)
        self.config['bindings'] = {'sounex:dataset:fixture': 'rechuman'}
        self.retry()
        self.assertEqual(self.receipt()['state'], 'synced')
        self.assertEqual(self.client.rows['rechuman']['fields']['人工意见'], 'original')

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
                        condition = body['filter']['conditions'][0]
                        data = dict(items=table.find('tbltest', condition['field_name'], condition['value'][0]), has_more=False)
                    elif self.command == 'POST':
                        token = parse_qs(url.query)['client_token'][0]
                        self.server.uuid_ok &= uuid.UUID(token).version == 4
                        data = dict(record=table.create('tbltest', body['fields'], token))
                    elif self.command == 'PUT':
                        table.update('tbltest', url.path.rsplit('/', 1)[-1], body['fields'])
                        data = dict(record=table.get('tbltest', url.path.rsplit('/', 1)[-1]))
                    else:
                        data = dict(record=table.get('tbltest', url.path.rsplit('/', 1)[-1]))
                        # Feishu can return text as rich-text segments.
                        data['record']['fields'] = {k: [{'text': v}] for k, v in data['record']['fields'].items()}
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
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
