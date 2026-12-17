"""Round 3 deterministic scripting & backend safety tests.

Covers:
1. skills/sounex-skill/scripts/exp_init.py (--list, bind, --framework-file, --progress-origin,
   --mcp-url, fail-closed auth/missing/duplicate, symlink escape rejection, overwrite protection, --dry-run)
2. Backend .sounex-project.json safe ingestion across project_discovery, period_reports,
   project_mapping.Resolver, and training_directory (Day-1 confirmed, forged/unauthorized conflict,
   symlink/oversized/malformed safely ignored)
3. research_weekly.sync_pipeline (exit codes 0/2/1, --dry-run zero-mutation, lock contention)
4. skills/sounex-skill/scripts/bundle.py validate + temp-dir build
"""
from datetime import date
import fcntl
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
PROGRESS_ROOT = REPO_ROOT / 'research-progress-next'
EXP_INIT_SCRIPT = REPO_ROOT / 'skills' / 'sounex-skill' / 'scripts' / 'exp_init.py'
BUNDLE_SCRIPT = REPO_ROOT / 'skills' / 'sounex-skill' / 'scripts' / 'bundle.py'

if str(PROGRESS_ROOT) not in sys.path:
    sys.path.insert(0, str(PROGRESS_ROOT))

from research_weekly import (
    core,
    experiment_observations,
    period_reports,
    project_discovery,
    project_mapping,
    sync_pipeline,
    team_framework,
    training_directory,
)

SANDBOX_BASE_TOKEN = 'Round3SandboxBaseToken01'
SANDBOX_TABLE_ID = 'tblRound3Table001'
SANDBOX_VIEW_ID = 'vewRound3View001'
SANDBOX_SOURCE_URL = (
    f'https://sandbox.feishu.cn/base/{SANDBOX_BASE_TOKEN}'
    f'?table={SANDBOX_TABLE_ID}&view={SANDBOX_VIEW_ID}'
)
LEVELS = [
    {'id': 'optL1', 'label': '诊断和分析模型'},
    {'id': 'optL2', 'label': '模型基座与能力设计'},
]
SECTIONS = [
    {'id': 'optS1', 'label': '1. 认知障碍(AD)筛查'},
    {'id': 'optS2', 'label': '4. 音频记忆与防幻觉拒答'},
]


def _make_record(record_id, pid, name, *, members, level='诊断和分析模型',
                 section='1. 认知障碍(AD)筛查', stage='2-模型研发', purpose='测试用途'):
    return {
        'id': record_id,
        'fields': {
            team_framework.GROUP_FIELD: level,
            team_framework.SECTION_FIELD: section,
            '归并项目ID': pid,
            '模型 / 能力名称': name,
            '当前流程阶段': stage,
            '产研流程去向': '标准流程',
            '一句话用途': purpose,
            '当前产品上线版本名称': '',
            '对应产品 / 场景': ['产品A'],
            '主力人员': members,
            '已有实测与成熟度': 'AUC 0.85',
            '硬限制与风险': '需外部复核',
            '进入下一步门槛': '完成外部测试',
        },
    }


def _make_snapshot(records, *, observed_at='2026-12-16T10:00:00+08:00'):
    return {
        'schema_version': 1,
        'source_url': SANDBOX_SOURCE_URL,
        'view_name': '沙盒模型能力主表',
        'group_field': team_framework.GROUP_FIELD,
        'observed_at': observed_at,
        'levels': LEVELS,
        'sections': SECTIONS,
        'records': records,
    }


def _make_env(base_dir, *, api_base=None, framework_enabled=False, snapshots_dir=None):
    base = Path(base_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    members_dir = base / 'members'
    team_dir = base / 'team'
    knowledge_dir = base / 'knowledge'
    state_dir = base / 'state'
    cfg_raw = {
        'team_name': '测试团队',
        'demo': True,
        'timezone': 'Asia/Shanghai',
        'paths': {
            'members': str(members_dir),
            'team': str(team_dir),
            'knowledge': str(knowledge_dir),
            'state': str(state_dir),
        },
        'members': [
            {'id': 'dengjixuan', 'name': '邓霁轩'},
            {'id': 'bailu', 'name': '白露'},
            {'id': 'lijiale', 'name': '李佳乐'},
        ],
        'notebooks': {'projects': []},
        'security': {'allowed_origins': ['http://127.0.0.1:8766'], 'https': False, 'team_reports_shared': True},
        'summary': {'mode': 'extractive', 'max_report_bytes': 65536, 'max_total_bytes': 524288,
                    'max_upload_bytes': 20971520, 'timeout_seconds': 30},
        'framework_sync': {
            'enabled': framework_enabled,
            'source_url': SANDBOX_SOURCE_URL,
            **({'api_base': api_base} if api_base else {}),
        },
        **({'report_snapshot_dir': str(snapshots_dir)} if snapshots_dir else {}),
    }
    cfg_path = base / 'progress.json'
    cfg_path.write_text(json.dumps(cfg_raw, ensure_ascii=False, indent=2), encoding='utf-8')
    cfg = core.load_config(cfg_path)
    core.init_dirs(cfg, provision_members=True)
    return cfg, cfg_path


def _run_cli(script_or_module, args, *, is_module=False, cwd=None, env=None):
    cmd = [sys.executable, '-m', script_or_module, *args] if is_module else [sys.executable, str(script_or_module), *args]
    run_env = dict(os.environ)
    run_env['PYTHONPATH'] = str(PROGRESS_ROOT)
    if env:
        run_env.update(env)
    return subprocess.run(cmd, cwd=str(cwd or REPO_ROOT), env=run_env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)


def _start_http_server(handler_cls):
    server = HTTPServer(('127.0.0.1', 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


class ExpInitCliTests(unittest.TestCase):
    def test_exp_init_list_and_bind_via_framework_file_and_overwrite_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, cfg_path = _make_env(root / 'env')
            raw_snap = _make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩(Jixuan)', '李佳乐']),
                _make_record('recADEX', 'AD-EXPLAIN', 'AD 五维可解释声学指标', members=['邓霁轩']),
                _make_record('recVOX1', 'VOXMEM-EVID', 'VoxMem 音频长期记忆', members=['白露'],
                             level='模型基座与能力设计', section='4. 音频记忆与防幻觉拒答'),
                _make_record('recDRAFT', '', '未填 ID 草稿行', members=['邓霁轩']),
                _make_record('recAUTO', 'auto-sample', '自动发现候选误填', members=['邓霁轩']),
                _make_record('recDUP1', 'DUP-ID', '重复方向一', members=['邓霁轩']),
                _make_record('recDUP2', 'DUP-ID', '重复方向二', members=['邓霁轩']),
            ])
            fw_file = cfg['roots']['state'] / 'team-framework.json'
            fw_file.write_text(json.dumps(raw_snap, ensure_ascii=False, indent=2), encoding='utf-8')

            # 1. --list excludes draft & duplicate IDs, filters by member
            listed = _run_cli(EXP_INIT_SCRIPT, [
                '--list', '--framework-file', str(fw_file), '--config', str(cfg_path), '--member', 'dengjixuan',
            ])
            self.assertEqual(listed.returncode, 0, listed.stderr)
            payload = json.loads(listed.stdout)
            self.assertEqual([p['id'] for p in payload['projects']], ['AD-S20', 'AD-EXPLAIN'])
            self.assertEqual(payload['member_filter'], {'id': 'dengjixuan', 'name': '邓霁轩'})

            # 2. --dry-run validates everything and writes zero files
            exp_dir = root / 'exp_s20_run'
            dry = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(exp_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--dry-run',
            ])
            self.assertEqual(dry.returncode, 0, dry.stderr)
            dry_json = json.loads(dry.stdout)
            self.assertTrue(dry_json['dry_run'])
            self.assertEqual(dry_json['status'], 'would_bind')
            self.assertFalse(exp_dir.exists())

            # 3. Real bind creates .sounex-project.json and credential-free .env.mlflow
            bound = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(exp_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(bound.returncode, 0, bound.stderr)
            receipt = json.loads(bound.stdout)
            self.assertEqual(receipt['status'], 'bound')
            self.assertIn('source ', receipt['source_command'])
            binding_path = exp_dir / '.sounex-project.json'
            env_path = exp_dir / '.env.mlflow'
            self.assertTrue(binding_path.is_file() and env_path.is_file())
            binding = json.loads(binding_path.read_text(encoding='utf-8'))
            self.assertEqual(binding['schema'], 'sounex.exp-binding.v1')
            self.assertEqual(binding['project_id'], 'AD-S20')
            self.assertEqual(binding['member_id'], 'dengjixuan')
            self.assertEqual(binding['feishu_record_id'], 'recAD20')
            self.assertIn('created_at', binding)
            env_text = env_path.read_text(encoding='utf-8')
            self.assertIn('export MLFLOW_TRACKING_URI=http://127.0.0.1:5050', env_text)
            self.assertIn('export MLFLOW_EXPERIMENT_NAME=research/AD-S20/dengjixuan', env_text)
            self.assertIn('export SOUNEX_PROJECT_ID=AD-S20', env_text)
            self.assertIn('export SOUNEX_MEMBER_ID=dengjixuan', env_text)
            # Verify .env.mlflow is directly sourceable in POSIX sh
            sourced = subprocess.run(
                ['/bin/sh', '-c', '. "$1" && printf "%s|%s|%s|%s" "$MLFLOW_TRACKING_URI" "$MLFLOW_EXPERIMENT_NAME" "$SOUNEX_PROJECT_ID" "$SOUNEX_MEMBER_ID"',
                 'sh', str(env_path)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True,
            )
            self.assertEqual(sourced.stdout, 'http://127.0.0.1:5050|research/AD-S20/dengjixuan|AD-S20|dengjixuan')

            # 4. Idempotent re-run succeeds with already_bound
            again = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(exp_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(json.loads(again.stdout)['status'], 'already_bound')

            # 5. Overwrite different binding without --force fails closed
            blocked = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(exp_dir), '--project-id', 'AD-EXPLAIN', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(blocked.returncode, 2)
            self.assertEqual(json.loads(binding_path.read_text(encoding='utf-8'))['project_id'], 'AD-S20')

            # 6. Overwrite with --force succeeds
            forced = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(exp_dir), '--project-id', 'AD-EXPLAIN', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--force',
            ])
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertTrue(json.loads(forced.stdout)['overwritten'])
            self.assertEqual(json.loads(binding_path.read_text(encoding='utf-8'))['project_id'], 'AD-EXPLAIN')
            self.assertEqual(json.loads(binding_path.read_text(encoding='utf-8'))['feishu_record_id'], 'recADEX')

    def test_exp_init_fail_closed_auth_missing_duplicate_credentials_and_ssrf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, cfg_path = _make_env(root / 'env')
            raw_snap = _make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
                _make_record('recDUP1', 'DUP-ID', '重复方向一', members=['邓霁轩']),
                _make_record('recDUP2', 'DUP-ID', '重复方向二', members=['邓霁轩']),
            ])
            fw_file = cfg['roots']['state'] / 'team-framework.json'
            fw_file.write_text(json.dumps(raw_snap, ensure_ascii=False, indent=2), encoding='utf-8')

            # Unauthorized member
            d1 = root / 'unauth'
            r1 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(d1), '--project-id', 'AD-S20', '--member', 'bailu',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(r1.returncode, 2)
            self.assertFalse(d1.exists())

            # Nonexistent project
            d2 = root / 'missing_proj'
            r2 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(d2), '--project-id', 'NO-SUCH-PID', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(r2.returncode, 2)
            self.assertFalse(d2.exists())

            # Duplicate Feishu project_id isolated and rejected
            d3 = root / 'dup_proj'
            r3 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(d3), '--project-id', 'DUP-ID', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(r3.returncode, 2)
            self.assertFalse(d3.exists())

            # Credentials / query in --mlflow-uri rejected
            for bad_uri in ('http://user:pass@127.0.0.1:5050', 'http://127.0.0.1:5050?token=secret'):
                d4 = root / 'bad_uri'
                r4 = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(d4), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                    '--mlflow-uri', bad_uri, '--framework-file', str(fw_file), '--config', str(cfg_path),
                ])
                self.assertEqual(r4.returncode, 2)
                self.assertFalse(d4.exists())

            # Non-loopback SSRF rejected
            r5 = _run_cli(EXP_INIT_SCRIPT, ['--list', '--progress-origin', 'http://169.254.169.254:8766'])
            self.assertEqual(r5.returncode, 2)
            r6 = _run_cli(EXP_INIT_SCRIPT, ['--list', '--mcp-url', 'http://evil.example.com:8772/mcp'])
            self.assertEqual(r6.returncode, 2)

    def test_exp_init_rejects_symlink_escapes_even_with_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, cfg_path = _make_env(root / 'env')
            fw_file = cfg['roots']['state'] / 'team-framework.json'
            fw_file.write_text(json.dumps(_make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
            ]), ensure_ascii=False), encoding='utf-8')

            real_dir = root / 'real_target'
            real_dir.mkdir()
            link_dir = root / 'link_dir'
            link_dir.symlink_to(real_dir)

            # Direct symlink dir
            r1 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(link_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--force',
            ])
            self.assertEqual(r1.returncode, 2)
            self.assertFalse((real_dir / '.sounex-project.json').exists())

            # Symlink ancestor dir
            r2 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(link_dir / 'nested'), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--force',
            ])
            self.assertEqual(r2.returncode, 2)

            # .. traversal segment
            r3 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(real_dir) + '/../escape', '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(r3.returncode, 2)

            # Symlink .sounex-project.json inside real dir refused even with --force
            victim = root / 'victim.txt'
            victim.write_text('KEEP_ME', encoding='utf-8')
            (real_dir / '.sounex-project.json').symlink_to(victim)
            r4 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(real_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--force',
            ])
            self.assertEqual(r4.returncode, 2)
            self.assertEqual(victim.read_text(encoding='utf-8'), 'KEEP_ME')

            # Symlink .env.mlflow inside real dir refused even with --force
            (real_dir / '.sounex-project.json').unlink()
            (real_dir / '.env.mlflow').symlink_to(victim)
            r5 = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(real_dir), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path), '--force',
            ])
            self.assertEqual(r5.returncode, 2)
            self.assertEqual(victim.read_text(encoding='utf-8'), 'KEEP_ME')

    def test_exp_init_via_progress_origin_and_mcp_url(self):
        class MockHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code, body):
                raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == '/api/team/framework':
                    self._send(200, {
                        'state': 'ready',
                        'revision': 'rev-http-1',
                        'observed_at': '2026-12-16T10:00:00+08:00',
                        'levels': [{
                            'id': 'optL1', 'label': '诊断和分析模型',
                            'projects': [
                                {'id': 'AD-S20', 'name': 'S20 语音认知风险二分类模型', 'record_id': 'recAD20',
                                 'section': '1. 认知障碍(AD)筛查', 'stage': '2-研发', 'members': ['邓霁轩', '李佳乐']},
                                {'id': 'VOXMEM-EVID', 'name': 'VoxMem 记忆', 'record_id': 'recVOX1',
                                 'section': '4. 音频记忆', 'stage': '2-研发', 'members': ['白露']},
                                {'id': 'auto-leaked-http', 'name': '未归并候选', 'record_id': 'recAUTO1',
                                 'section': '1. 认知障碍(AD)筛查', 'stage': '0', 'members': ['邓霁轩']},
                                {'id': 'DUP-HTTP', 'name': '重复项目A', 'record_id': 'recDUPA',
                                 'section': '1. 认知障碍(AD)筛查', 'stage': '1', 'members': ['邓霁轩']},
                                {'id': 'DUP-HTTP', 'name': '重复项目B', 'record_id': 'recDUPB',
                                 'section': '1. 认知障碍(AD)筛查', 'stage': '1', 'members': ['邓霁轩']},
                            ],
                        }],
                    })
                elif self.path == '/api/public':
                    self._send(200, {
                        'members': [
                            {'id': 'dengjixuan', 'name': '邓霁轩'},
                            {'id': 'bailu', 'name': '白露'},
                        ],
                    })
                else:
                    self._send(404, {'error': 'not found'})

            def do_POST(self):
                if self.path not in ('/mcp', '/legacy/mcp'):
                    self._send(404, {'error': 'not found'})
                    return
                length = int(self.headers.get('Content-Length', '0'))
                req = json.loads(self.rfile.read(length).decode('utf-8'))
                method = req.get('method')
                if method == 'initialize':
                    self._send(200, {'jsonrpc': '2.0', 'id': req['id'], 'result': {'protocolVersion': '2025-03-26'}})
                    return
                if method == 'notifications/initialized':
                    self.send_response(202)
                    self.end_headers()
                    return
                if method == 'tools/call':
                    name = req['params']['name']
                    args = req['params'].get('arguments') or {}
                    if name == 'team_progress':
                        if self.path == '/legacy/mcp' and 'include_project_members' in args:
                            self._send(200, {'jsonrpc': '2.0', 'id': req['id'], 'error': {'code': -32602, 'message': 'unknown parameter'}})
                            return
                        extras = {'members': ['邓霁轩'], 'record_id': 'recAD20'} if args.get('include_project_members') else {}
                        self._send(200, {'jsonrpc': '2.0', 'id': req['id'], 'result': {'structuredContent': {
                            'status': 'ok',
                            'data': {'member_roster': {'members': [
                                {'id': 'dengjixuan', 'name': '邓霁轩'}, {'id': 'bailu', 'name': '白露'},
                                {'id': 'deng2', 'name': '邓霁轩(Sam)'},
                            ]}, 'framework': {
                                'state': 'ready', 'revision': 'rev-mcp-1', 'observed_at': '2026-12-16T10:00:00+08:00',
                                'sections': [{'id': 'optS1', 'label': '1. 认知障碍(AD)筛查'}],
                                'levels': [{'id': 'optL1', 'label': '诊断和分析模型', 'projects': [
                                    {'id': 'AD-S20', 'name': 'S20 模型', 'section_id': 'optS1', **extras},
                                    {'id': 'BRAND-NEW', 'name': '未出卡新方向', 'section_id': 'optS1'},
                                    {'id': 'auto-leaked-mcp', 'name': '自动候选泄漏', 'section_id': 'optS1'},
                                    {'id': 'DUP-MCP', 'name': '重复MCP一', 'section_id': 'optS1'},
                                    {'id': 'DUP-MCP', 'name': '重复MCP二', 'section_id': 'optS1'},
                                ]}],
                            }},
                        }}})
                        return
                    if name == 'project_context':
                        q = args.get('query', '')
                        if q:
                            resolved = {'dengjixuan': {'id': 'dengjixuan', 'name': '邓霁轩'},
                                        'bailu': {'id': 'bailu', 'name': '白露'}}.get(q)
                            self._send(200, {'jsonrpc': '2.0', 'id': req['id'], 'result': {'structuredContent': {
                                'status': 'ok', 'data': {'count': 0, 'projects': [], 'resolved_member': resolved},
                            }}})
                            return
                        self._send(200, {'jsonrpc': '2.0', 'id': req['id'], 'result': {'structuredContent': {
                            'status': 'ok', 'data': {
                                'count': 2, 'offset': 0, 'limit': 50, 'next_offset': None,
                                'projects': [
                                    {'id': 'AD-S20', 'name': 'S20 模型', 'members': ['白露'], 'stage': '2-研发',
                                     'contributors': [{'id': 'bailu', 'name': '白露'}]},
                                    # Unofficial auto-discovered project must never leak into authoritative Feishu list.
                                    {'id': 'auto-12345678', 'name': '未归并候选', 'members': ['邓霁轩']},
                                ],
                            },
                        }}})
                        return
                self._send(400, {'jsonrpc': '2.0', 'id': req.get('id'), 'error': {'code': -32600, 'message': 'bad'}})

        server, port = _start_http_server(MockHandler)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                # Progress origin mode filters auto-* and dual-isolates duplicate IDs
                r_http_list = _run_cli(EXP_INIT_SCRIPT, [
                    '--list', '--progress-origin', f'http://127.0.0.1:{port}',
                ])
                self.assertEqual(r_http_list.returncode, 0, r_http_list.stderr)
                http_ids = [p['id'] for p in json.loads(r_http_list.stdout)['projects']]
                self.assertEqual(http_ids, ['AD-S20', 'VOXMEM-EVID'])

                # Progress origin refuses binding auto-* and duplicate IDs
                for bad_pid in ('auto-leaked-http', 'DUP-HTTP'):
                    r_bad = _run_cli(EXP_INIT_SCRIPT, [
                        '--dir', str(root / f'bad_{bad_pid}'), '--project-id', bad_pid, '--member', 'dengjixuan',
                        '--progress-origin', f'http://127.0.0.1:{port}',
                    ])
                    self.assertEqual(r_bad.returncode, 2)

                exp_http = root / 'exp_http'
                r_http = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(exp_http), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                    '--progress-origin', f'http://127.0.0.1:{port}',
                ])
                self.assertEqual(r_http.returncode, 0, r_http.stderr)
                b_http = json.loads((exp_http / '.sounex-project.json').read_text(encoding='utf-8'))
                self.assertEqual(b_http['feishu_record_id'], 'recAD20')

                # MCP list excludes auto-* candidates and dual-isolates duplicate IDs
                r_mcp_all = _run_cli(EXP_INIT_SCRIPT, [
                    '--list', '--mcp-url', f'http://127.0.0.1:{port}/mcp',
                ])
                self.assertEqual(r_mcp_all.returncode, 0, r_mcp_all.stderr)
                self.assertEqual([p['id'] for p in json.loads(r_mcp_all.stdout)['projects']], ['AD-S20', 'BRAND-NEW'])

                r_mcp_list = _run_cli(EXP_INIT_SCRIPT, [
                    '--list', '--mcp-url', f'http://127.0.0.1:{port}/mcp', '--member', 'dengjixuan',
                ])
                self.assertEqual(r_mcp_list.returncode, 0, r_mcp_list.stderr)
                mcp_ids = [p['id'] for p in json.loads(r_mcp_list.stdout)['projects']]
                self.assertEqual(mcp_ids, ['AD-S20'])

                # MCP authorized bind succeeds
                exp_mcp = root / 'exp_mcp'
                r_mcp_ok = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(exp_mcp), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                    '--mcp-url', f'http://127.0.0.1:{port}/mcp',
                ])
                self.assertEqual(r_mcp_ok.returncode, 0, r_mcp_ok.stderr)
                self.assertTrue((exp_mcp / '.sounex-project.json').is_file())
                self.assertEqual(json.loads((exp_mcp / '.sounex-project.json').read_text())['feishu_record_id'], 'recAD20')

                # MCP unauthorized bind fails closed
                r_mcp_unauth = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(root / 'exp_mcp_bad'), '--project-id', 'AD-S20', '--member', 'bailu',
                    '--mcp-url', f'http://127.0.0.1:{port}/mcp',
                ])
                self.assertEqual(r_mcp_unauth.returncode, 2)
                self.assertFalse((root / 'exp_mcp_bad').exists())
                alias = _run_cli(EXP_INIT_SCRIPT, [
                    '--list', '--mcp-url', f'http://127.0.0.1:{port}/mcp', '--member', 'deng2',
                ])
                self.assertEqual(alias.returncode, 0, alias.stderr)
                self.assertEqual(json.loads(alias.stdout)['projects'], [])

                # MCP project without a formal roster fails closed
                r_mcp_nomem = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(root / 'exp_mcp_new'), '--project-id', 'BRAND-NEW', '--member', 'dengjixuan',
                    '--mcp-url', f'http://127.0.0.1:{port}/mcp',
                ])
                self.assertEqual(r_mcp_nomem.returncode, 2)

                legacy = ['--mcp-url', f'http://127.0.0.1:{port}/legacy/mcp']
                listing = _run_cli(EXP_INIT_SCRIPT, ['--list', *legacy])
                self.assertEqual(listing.returncode, 0, listing.stderr)
                self.assertEqual(json.loads(listing.stdout)['count'], 2)
                blocked = _run_cli(EXP_INIT_SCRIPT, [
                    '--dir', str(root / 'legacy'), '--project-id', 'AD-S20', '--member', 'bailu', *legacy,
                ])
                self.assertEqual(blocked.returncode, 2)
                self.assertIn('--progress-origin', blocked.stderr)
                self.assertFalse((root / 'legacy').exists())
        finally:
            server.shutdown()
            server.server_close()


class BackendExpBindingTests(unittest.TestCase):
    def test_resolver_day1_confirmed_vs_forgery_deleted_stale_and_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, cfg_path = _make_env(root / 'env')
            snap = _make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩', '李佳乐']),
                _make_record('recVOX1', 'VOXMEM-EVID', 'VoxMem 音频长期记忆', members=['白露'],
                             level='模型基座与能力设计', section='4. 音频记忆与防幻觉拒答'),
            ])
            team_framework.install(cfg['roots']['state'], snap, cfg=cfg)
            fw_file = cfg['roots']['state'] / 'team-framework.json'

            people, memberships = period_reports._allowed(cfg)
            resolver = project_mapping.Resolver(cfg, people, memberships)

            # 1. Legitimate Day-1 binding via exp_init.py -> confirmed
            dir_ok = root / 'deng_exp_ok'
            r = _run_cli(EXP_INIT_SCRIPT, [
                '--dir', str(dir_ok), '--project-id', 'AD-S20', '--member', 'dengjixuan',
                '--framework-file', str(fw_file), '--config', str(cfg_path),
            ])
            self.assertEqual(r.returncode, 0, r.stderr)
            row_ok = resolver.resolve(
                root_id='auto-ok', node='101', path=dir_ok, member_id='dengjixuan',
                source_project_id='auto-ok', source_name='deng_exp_ok', basis='exp_binding',
            )
            self.assertEqual(row_ok['status'], 'confirmed')
            self.assertEqual(row_ok['project_id'], 'AD-S20')
            self.assertIn('实验绑定文件', row_ok['reason'])

            # 2. Attack A: unauthorized member writes own member_id claiming AD-S20 -> conflict
            dir_unauth = root / 'bailu_steal_own_id'
            dir_unauth.mkdir()
            (dir_unauth / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'AD-S20',
                'member_id': 'bailu', 'feishu_record_id': 'recAD20',
            }), encoding='utf-8')
            row_unauth = resolver.resolve(
                root_id='auto-unauth', node='101', path=dir_unauth, member_id='bailu',
                source_project_id='auto-unauth', source_name='bailu_steal_own_id', basis='exp_binding',
            )
            self.assertEqual(row_unauth['status'], 'conflict')
            self.assertNotEqual(row_unauth['project_id'], 'AD-S20')

            # 3. Attack B: unauthorized member forges victim member_id='dengjixuan' -> conflict
            dir_forged = root / 'bailu_forge_victim'
            dir_forged.mkdir()
            (dir_forged / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'AD-S20',
                'member_id': 'dengjixuan', 'feishu_record_id': 'recAD20',
            }), encoding='utf-8')
            row_forged = resolver.resolve(
                root_id='auto-forged', node='101', path=dir_forged, member_id='bailu',
                source_project_id='auto-forged', source_name='bailu_forge_victim', basis='exp_binding',
            )
            self.assertEqual(row_forged['status'], 'conflict')
            self.assertIn('成员编号', row_forged['reason'])

            # 4. Attack C: deleted/nonexistent project_id -> conflict
            dir_deleted = root / 'deng_deleted_proj'
            dir_deleted.mkdir()
            (dir_deleted / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'DELETED-404',
                'member_id': 'dengjixuan', 'feishu_record_id': 'recOLD1',
            }), encoding='utf-8')
            row_deleted = resolver.resolve(
                root_id='auto-deleted', node='101', path=dir_deleted, member_id='dengjixuan',
                source_project_id='auto-deleted', source_name='deng_deleted_proj', basis='exp_binding',
            )
            self.assertEqual(row_deleted['status'], 'conflict')
            self.assertIn('不在当前飞书清单中', row_deleted['reason'])

            # 5. Stale feishu_record_id -> conflict
            dir_stale_rid = root / 'deng_stale_rid'
            dir_stale_rid.mkdir()
            (dir_stale_rid / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'AD-S20',
                'member_id': 'dengjixuan', 'feishu_record_id': 'recWRONG999',
            }), encoding='utf-8')
            row_stale_rid = resolver.resolve(
                root_id='auto-stale-rid', node='101', path=dir_stale_rid, member_id='dengjixuan',
                source_project_id='auto-stale-rid', source_name='deng_stale_rid', basis='exp_binding',
            )
            self.assertEqual(row_stale_rid['status'], 'conflict')
            self.assertIn('记录编号', row_stale_rid['reason'])

            # 6. Symlink / oversized / malformed .sounex-project.json safely ignored -> pending (no crash)
            for label, setup_fn in (
                ('symlink', lambda d: (d / '.sounex-project.json').symlink_to(dir_ok / '.sounex-project.json')),
                ('oversized', lambda d: (d / '.sounex-project.json').write_bytes(b' ' * 17000)),
                ('malformed', lambda d: (d / '.sounex-project.json').write_text('{bad json', encoding='utf-8')),
                ('bad_schema', lambda d: (d / '.sounex-project.json').write_text(json.dumps({
                    'schema': 'other.v9', 'project_id': 'AD-S20', 'member_id': 'dengjixuan',
                }), encoding='utf-8')),
            ):
                d_bad = root / f'bad_{label}'
                d_bad.mkdir()
                setup_fn(d_bad)
                self.assertIsNone(project_discovery.read_exp_binding(d_bad))
                row_bad = resolver.resolve(
                    root_id=f'auto-bad-{label}', node='101', path=d_bad, member_id='dengjixuan',
                    source_project_id=f'auto-bad-{label}', source_name=f'bad_{label}', basis='public_project',
                )
                self.assertEqual(row_bad['status'], 'pending', label)
                self.assertEqual(row_bad['project_id'], f'auto-bad-{label}')

    def test_registered_bindings_are_scoped_to_node_path_and_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, _ = _make_env(root / 'env')
            team_framework.install(cfg['roots']['state'], _make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
            ]), cfg=cfg)
            path = Path('/data/users/dengjixuan/same')
            with sqlite3.connect(experiment_observations._database(cfg)) as db:
                experiment_observations._schema(db)
                db.executemany(
                    "INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)",
                    [(f'r-{node}', node, 'OLD', 'dengjixuan', str(path)) for node in ('101', '47')],
                )
            snapshots = {}
            for node in ('101', '47'):
                row = {'root_id': f'r-{node}', 'status': 'ok', 'days': {},
                       'linux_account': 'dengjixuan', 'linux_uid': 1001}
                if node == '47':
                    row['binding_origin'] = project_discovery.candidate_id(node, path)
                    row['exp_binding'] = {'project_id': 'AD-S20', 'member_id': 'dengjixuan',
                                          'feishu_record_id': 'recAD20'}
                snapshots[node] = root / f'activity-{node}.json'
                core.write_json(snapshots[node], {
                    'schema_version': 1, 'node': node, 'observed_at': '2026-12-16T09:00:00+08:00',
                    'roots': [row], 'discovered': [],
                })
            with mock.patch.object(project_discovery, 'lab_accounts', return_value={'dengjixuan': 1001}), \
                 mock.patch.object(project_mapping, 'read_exp_binding', side_effect=AssertionError('local fallback')):
                period_reports.refresh(cfg, snapshots, date(2026, 12, 16))
                rows = {r['root_id']: r for r in project_mapping.public_view(cfg)['rows']}
                self.assertEqual(rows['r-101']['status'], 'pending')
                self.assertEqual(rows['r-47']['status'], 'confirmed')
                self.assertEqual(rows['r-47']['project_id'], 'AD-S20')

    def test_discovery_refresh_and_training_directory_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cfg, _ = _make_env(root / 'env')
            team_framework.install(cfg['roots']['state'], _make_snapshot([
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
                _make_record('recVOX1', 'VOXMEM-EVID', 'VoxMem 音频长期记忆', members=['白露'],
                             level='模型基座与能力设计', section='4. 音频记忆与防幻觉拒答'),
            ]), cfg=cfg)

            # Part A: project_discovery.find_projects discovers .sounex-project.json locally & respects private
            local_root, public_root = root / 'local', root / 'public'
            account = pwd.getpwuid(os.getuid()).pw_name
            uid = os.getuid()
            for parent in (local_root, public_root):
                (parent / account).mkdir(parents=True)
                (parent / account).chmod(0o755)

            exp_local = local_root / account / 'ad_s20_day1'
            exp_local.mkdir()
            exp_local.chmod(0o755)
            (exp_local / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'AD-S20',
                'member_id': 'dengjixuan', 'feishu_record_id': 'recAD20',
            }), encoding='utf-8')
            (exp_local / '.sounex-project.json').chmod(0o644)

            exp_priv = local_root / account / 'private_override'
            exp_priv.mkdir()
            exp_priv.chmod(0o755)
            (exp_priv / 'sounex-project.json').write_text(json.dumps({'visibility': 'private'}), encoding='utf-8')
            (exp_priv / 'sounex-project.json').chmod(0o644)
            (exp_priv / '.sounex-project.json').write_text(json.dumps({
                'schema': 'sounex.exp-binding.v1', 'project_id': 'AD-S20', 'member_id': 'dengjixuan',
            }), encoding='utf-8')
            (exp_priv / '.sounex-project.json').chmod(0o644)

            exp_sym = public_root / account / 'public_bad_symlink'
            exp_sym.mkdir()
            exp_sym.chmod(0o755)
            (exp_sym / 'README.md').write_text('hello', encoding='utf-8')
            (exp_sym / 'train.py').write_text('print(1)', encoding='utf-8')
            (exp_sym / '.sounex-project.json').symlink_to(exp_local / '.sounex-project.json')

            rules = [{'node': '101', 'path': str(local_root / account / 'registered_anchor'), 'member_id': 'dengjixuan'}]
            shared_patch = mock.patch.object(project_discovery, 'shared_directory', return_value=True)
            with mock.patch.object(project_discovery, 'LOCAL', local_root), \
                 mock.patch.object(project_discovery, 'PUBLIC', public_root), \
                 mock.patch.object(project_discovery, 'lab_accounts', return_value={account: uid}), \
                 shared_patch:
                found, _ = project_discovery.find_projects(
                    rules, '101', period_reports._eligible_dir, public=public_root, local=local_root,
                )
            by_name = {row['name']: row for row in found}
            self.assertIn('ad_s20_day1', by_name)
            self.assertNotIn('private_override', by_name)
            self.assertIn('public_bad_symlink', by_name)
            self.assertEqual(by_name['ad_s20_day1']['basis'], 'exp_binding')
            self.assertEqual(by_name['ad_s20_day1']['claimed_project_id'], 'AD-S20')
            self.assertEqual(by_name['public_bad_symlink']['basis'], 'public_project')
            self.assertEqual(by_name['public_bad_symlink']['claimed_project_id'], '')

            with mock.patch.object(project_discovery, 'LOCAL', local_root):
                rule = {'node': '47', 'path': str(exp_local)}
                identity = {}
                period_reports._root_activity(rule, set(), 0, 0, identity=identity, accounts={account: uid})
                self.assertEqual(identity['exp_binding']['project_id'], 'AD-S20')
                self.assertEqual(identity['binding_origin'], project_discovery.candidate_id('47', exp_local))
                mismatch = {}
                period_reports._root_activity(rule, set(), 0, 0, identity=mismatch, accounts={account: uid + 1})
                self.assertNotIn('exp_binding', mismatch)

            # Part B: period_reports.refresh + training_directory.build with exp_binding
            db_path = experiment_observations._database(cfg)
            with sqlite3.connect(db_path) as db:
                experiment_observations._schema(db)
                db.execute(
                    "INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)",
                    ('r-deng', '101', 'AD-S20', 'dengjixuan', '/data/users/dengjixuan/base_anchor'),
                )
                db.execute(
                    "INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)",
                    ('r-bailu', '101', 'VOXMEM-EVID', 'bailu', '/data/users/bailu/base_anchor'),
                )
            p_ok = Path('/data/users/dengjixuan/day1_s20_exp')
            p_forge = Path('/data/users/bailu/forged_s20_exp')
            cid_ok = project_discovery.candidate_id('101', p_ok)
            cid_forge = project_discovery.candidate_id('101', p_forge)
            snap_file = root / 'activity-101.json'
            core.write_json(snap_file, {
                'schema_version': 1, 'node': '101', 'observed_at': '2026-12-16T09:00:00+08:00',
                'roots': [],
                'discovered': [
                    {
                        'node': '101', 'account': 'dengjixuan', 'linux_uid': 1001,
                        'source_account_id': project_discovery.account_id('dengjixuan', 1001),
                        'member_id': 'dengjixuan', 'path': str(p_ok), 'candidate_id': cid_ok,
                        'name': 'day1_s20_exp', 'claimed_project_id': 'AD-S20', 'basis': 'exp_binding',
                        'exp_binding': {'project_id': 'AD-S20', 'member_id': 'dengjixuan', 'feishu_record_id': 'recAD20'},
                        'status': 'ok', 'days': {'2026-12-16': {'代码': 2}},
                    },
                    {
                        'node': '101', 'account': 'bailu', 'linux_uid': 1002,
                        'source_account_id': project_discovery.account_id('bailu', 1002),
                        'member_id': 'bailu', 'path': str(p_forge), 'candidate_id': cid_forge,
                        'name': 'forged_s20_exp', 'claimed_project_id': '', 'basis': 'exp_binding',
                        'exp_binding': {'project_id': 'AD-S20', 'member_id': 'dengjixuan', 'feishu_record_id': 'recAD20'},
                        'status': 'ok', 'days': {'2026-12-16': {'代码': 1}},
                    },
                ],
            })
            with mock.patch.object(project_discovery, 'lab_accounts', return_value={'dengjixuan': 1001, 'bailu': 1002}):
                period_reports.refresh(cfg, {'101': snap_file}, date(2026, 12, 16))
            view = project_mapping.public_view(cfg)
            rows = {r['root_id']: r for r in view['rows']}
            self.assertEqual(rows[cid_ok]['status'], 'confirmed')
            self.assertEqual(rows[cid_ok]['project_id'], 'AD-S20')
            self.assertEqual(rows[cid_forge]['status'], 'conflict')
            self.assertNotEqual(rows[cid_forge]['project_id'], 'AD-S20')

            # Verify training_directory exports confirmed exp_binding into auto_bindings
            rules_file = root / 'rules.json'
            rules_file.write_text(json.dumps({'schema_version': 1, 'roots': []}), encoding='utf-8')
            td_out = root / 'training-dir.json'
            training_directory.export(cfg, rules_file, td_out)
            td_doc = json.loads(td_out.read_text(encoding='utf-8'))
            exp_entries = [b for b in td_doc['auto_bindings'] if b['basis'] == 'exp_binding']
            self.assertEqual(len(exp_entries), 1)
            self.assertEqual(exp_entries[0]['project_id'], 'AD-S20')
            self.assertEqual(exp_entries[0]['member_id'], 'dengjixuan')


class SyncPipelineTests(unittest.TestCase):
    def _mock_feishu_server(self, state):
        class FeishuHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code, body):
                raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                if state.get('fail'):
                    self._send(500, {'code': 50000})
                    return
                if self.path == '/auth/v3/tenant_access_token/internal':
                    self._send(200, {'code': 0, 'tenant_access_token': 'tok-round3'})
                    return
                self._send(404, {'code': 404})

            def do_GET(self):
                if state.get('fail'):
                    self._send(500, {'code': 50000})
                    return
                if '/fields?' in self.path:
                    self._send(200, {'code': 0, 'data': {'has_more': False, 'items': [
                        {'field_name': team_framework.GROUP_FIELD, 'property': {'options': [
                            {'id': o['id'], 'name': o['label']} for o in LEVELS
                        ]}},
                        {'field_name': team_framework.SECTION_FIELD, 'property': {'options': [
                            {'id': o['id'], 'name': o['label']} for o in SECTIONS
                        ]}},
                    ]}})
                    return
                if '/records?' in self.path:
                    self._send(200, {'code': 0, 'data': {'has_more': False, 'items': [
                        {'record_id': r['id'], 'fields': r['fields']} for r in state['records']
                    ]}})
                    return
                self._send(404, {'code': 404})

        return _start_http_server(FeishuHandler)

    def test_sync_pipeline_healthy_dry_run_degraded_and_fatal(self):
        feishu_state = {
            'fail': False,
            'records': [
                _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
            ],
        }
        server, port = self._mock_feishu_server(feishu_state)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                snaps_dir = root / 'snaps'
                snaps_dir.mkdir()
                cfg, cfg_path = _make_env(
                    root / 'env',
                    api_base=f'http://127.0.0.1:{port}',
                    framework_enabled=True,
                    snapshots_dir=snaps_dir,
                )
                with sqlite3.connect(experiment_observations._database(cfg)) as db:
                    experiment_observations._schema(db)
                    db.execute(
                        "INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)",
                        ('r-deng', '101', 'AD-S20', 'dengjixuan', '/data/users/dengjixuan/ad_s20'),
                    )
                core.write_json(snaps_dir / 'activity-101.json', {
                    'schema_version': 1, 'node': '101', 'observed_at': '2026-12-16T09:00:00+08:00',
                    'roots': [{'root_id': 'r-deng', 'status': 'ok', 'days': {'2026-12-16': {'代码': 1}}}],
                    'discovered': [],
                })
                env_vars = {'RMP_FEISHU_APP_ID': 'app-test', 'RMP_FEISHU_APP_SECRET': 'sec-test'}

                # 1. --dry-run writes zero state files and exits 0
                dry = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16', '--dry-run',
                ], is_module=True, env=env_vars)
                self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
                dry_doc = json.loads(dry.stdout)
                self.assertTrue(dry_doc['dry_run'])
                self.assertEqual(dry_doc['framework_status'], 'ready')
                self.assertEqual(dry_doc['refresh_status'], 'dry_run')
                self.assertFalse((cfg['roots']['state'] / 'team-framework.json').exists())
                self.assertFalse((cfg['roots']['state'] / 'sync-pipeline-status.json').exists())
                self.assertFalse((cfg['roots']['state'] / 'sync-pipeline.lock').exists())

                # 2. Healthy full run -> exit 0
                ok = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16',
                ], is_module=True, env=env_vars)
                self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
                ok_doc = json.loads(ok.stdout)
                self.assertEqual(ok_doc['status'], 'healthy')
                self.assertEqual(ok_doc['framework_status'], 'ready')
                self.assertEqual(ok_doc['refresh_status'], 'ok')
                self.assertFalse(ok_doc['stale'])
                self.assertEqual(ok_doc['mapping_counts']['confirmed'], 1)
                self.assertEqual(ok_doc['warnings'], [])
                self.assertTrue((cfg['roots']['state'] / 'sync-pipeline-status.json').is_file())

                # The production service must never publish a partial node set.
                index = cfg['roots']['state'] / 'automatic-reports' / 'project-index.json'
                before = index.read_bytes()
                missing = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16', '--require-nodes', '101', '47',
                ], is_module=True, env=env_vars)
                self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)
                missing_doc = json.loads(missing.stdout)
                self.assertEqual(missing_doc['refresh_status'], 'unavailable')
                self.assertIsNone(missing_doc['refresh'])
                self.assertIn('47', ''.join(missing_doc['warnings']))
                self.assertEqual(index.read_bytes(), before)

                # 3. Degraded run: Feishu draft row warning -> exit 2
                feishu_state['records'].append(_make_record('recDRAFT', '', '半填草稿', members=['邓霁轩']))
                warn_run = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16',
                ], is_module=True, env=env_vars)
                self.assertEqual(warn_run.returncode, 2, warn_run.stdout + warn_run.stderr)
                warn_doc = json.loads(warn_run.stdout)
                self.assertEqual(warn_doc['status'], 'degraded')
                self.assertEqual(warn_doc['skipped_count'], 1)
                self.assertTrue(warn_doc['warnings'])

                # 4. Degraded run: clean Feishu but mapping conflict from forged binding -> exit 2
                feishu_state['records'] = [
                    _make_record('recAD20', 'AD-S20', 'S20 语音认知风险二分类模型', members=['邓霁轩']),
                ]
                with sqlite3.connect(experiment_observations._database(cfg)) as db:
                    db.execute(
                        "INSERT INTO roots(id,node,project,member,path,active) VALUES (?,?,?,?,?,1)",
                        ('r-bailu', '101', 'AD-S20', 'bailu', '/data/users/bailu/forged_ad'),
                    )
                conflict_run = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16',
                ], is_module=True, env=env_vars)
                self.assertEqual(conflict_run.returncode, 2, conflict_run.stdout + conflict_run.stderr)
                conflict_doc = json.loads(conflict_run.stdout)
                self.assertEqual(conflict_doc['status'], 'degraded')
                self.assertEqual(conflict_doc['mapping_counts']['conflict'], 1)
                self.assertEqual(conflict_doc['warnings'], [])

                # 5. Degraded run: Feishu API failure falls back to cached -> exit 2
                feishu_state['fail'] = True
                cached_run = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(cfg_path), '--today', '2026-12-16',
                ], is_module=True, env=env_vars)
                self.assertEqual(cached_run.returncode, 2, cached_run.stdout + cached_run.stderr)
                cached_doc = json.loads(cached_run.stdout)
                self.assertEqual(cached_doc['framework_status'], 'cached')
                self.assertEqual(cached_doc['status'], 'degraded')

                # 6. Fatal exit 1: missing config
                bad_cfg = _run_cli('research_weekly.sync_pipeline', [
                    '--config', str(root / 'does-not-exist.json'),
                ], is_module=True)
                self.assertEqual(bad_cfg.returncode, 1)
                self.assertEqual(json.loads(bad_cfg.stdout)['status'], 'fatal')

                # 7. Fatal exit 1: exclusive lock contention
                lock_path = cfg['roots']['state'] / 'sync-pipeline.lock'
                with open(lock_path, 'a+', encoding='utf-8') as lock_fh:
                    fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    try:
                        locked_run = _run_cli('research_weekly.sync_pipeline', [
                            '--config', str(cfg_path), '--today', '2026-12-16',
                        ], is_module=True, env=env_vars)
                    finally:
                        fcntl.flock(lock_fh, fcntl.LOCK_UN)
                self.assertEqual(locked_run.returncode, 1)
                self.assertEqual(json.loads(locked_run.stdout)['status'], 'fatal')
        finally:
            server.shutdown()
            server.server_close()


class BundleValidationTests(unittest.TestCase):
    def test_sounex_skill_bundle_validate_and_temp_build(self):
        val = _run_cli(BUNDLE_SCRIPT, ['validate'])
        self.assertEqual(val.returncode, 0, val.stdout + val.stderr)
        self.assertTrue(json.loads(val.stdout)['valid'])

        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp).resolve() / 'sounex-skill.zip'
            built = _run_cli(BUNDLE_SCRIPT, ['build', '--out', str(archive)])
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
            self.assertIn('sounex-skill/scripts/exp_init.py', names)
            self.assertIn('sounex-skill/stages/lab-project-init/SKILL.md', names)


if __name__ == '__main__':
    unittest.main()
