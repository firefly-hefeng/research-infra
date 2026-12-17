"""Comprehensive unittest suite for Feishu framework sync, project mapping stability, and MLflow aggregation."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from research_weekly import (
    auto_notebook,
    core,
    experiment_observations as observations,
    framework_sync,
    members,
    mlflow_reader,
    notebook_projects,
    period_reports,
    project_context,
    project_mapping as mapping,
    results_management,
    run_archive,
    team_framework as fw,
)
from research_weekly.app import create_app

SANDBOX_BASE = 'SandboxBaseToken001'
SANDBOX_TABLE = 'tblSandbox001'
SANDBOX_VIEW = 'vewSandbox001'
SANDBOX_URL = f'https://wcn5kauqqbj1.feishu.cn/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}'
HEADERS = {'X-Requested-With': 'ResearchWeekly'}


def _make_row(rec_id, pid, name, level='核心模型', section='1. 认知筛查',
              member_list=None, stage='开发中', purpose='语音认知障碍筛查模型',
              result='AUC 0.85', next_step='扩充验证集'):
    values = {label: [] if key in ('products', 'members') else '' for key, label in fw.PROJECT_FIELDS.items()}
    values.update({
        '归并项目ID': pid,
        '模型 / 能力名称': name,
        '当前流程阶段': stage,
        '一句话用途': purpose,
        '主力人员': list(member_list) if member_list is not None else ['邓霁轩'],
        '已有实测与成熟度': result,
        '进入下一步门槛': next_step,
        fw.GROUP_FIELD: level,
        fw.SECTION_FIELD: section,
    })
    return {'id': rec_id, 'fields': values}


def _make_snapshot(records=None, *, source_url=SANDBOX_URL, observed_at='2026-12-15T10:00:00+08:00'):
    if records is None:
        records = [
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查', member_list=['邓霁轩']),
            _make_row('recExp', 'AD-EXPLAIN', 'AD 可解释特征分析',
                      purpose='五维可解释声学与语言特征消融', member_list=['邓霁轩', '陆梓健']),
            _make_row('recVox', 'VOXMEM-EVID', '音频记忆证据检索',
                      level='基础能力', section='2. 语音表征', member_list=['靳驰骋']),
            _make_row('recDep', 'DEP-PARA', '副语言抑郁评估',
                      level='核心模型', section='2. 语音表征', member_list=['白露']),
        ]
    return {
        'schema_version': 1,
        'source_url': source_url,
        'view_name': '测试模型能力主表',
        'group_field': fw.GROUP_FIELD,
        'observed_at': observed_at,
        'levels': [{'id': 'optL1', 'label': '核心模型'}, {'id': 'optL2', 'label': '基础能力'}],
        'sections': [{'id': 'optS1', 'label': '1. 认知筛查'}, {'id': 'optS2', 'label': '2. 语音表征'}],
        'records': records,
    }


class ProgressWorkspaceCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # Resolve macOS /var -> /private/var symlink so core.no_symlinks accepts temp paths.
        self.root = Path(self._tmp.name).resolve()
        raw = {
            'team_name': '隔离测试团队',
            'demo': True,
            'timezone': 'Asia/Shanghai',
            'paths': {k: str(self.root / k) for k in ('members', 'team', 'knowledge', 'state')},
            'members': [
                {'id': 'dengjixuan', 'name': '邓霁轩'},
                {'id': 'luzijian', 'name': '陆梓健'},
                {'id': 'jinchicheng', 'name': '靳驰骋'},
                {'id': 'bailu', 'name': '白露'},
            ],
            'security': {'allowed_origins': ['http://127.0.0.1:8766', 'http://127.0.0.1:18081'], 'https': False},
            'summary': {'mode': 'extractive', 'max_report_bytes': 65536, 'max_total_bytes': 1_000_000, 'timeout_seconds': 15},
            'framework_sync': {'enabled': True, 'source_url': SANDBOX_URL},
        }
        self.cfg_path = self.root / 'config.json'
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        self.cfg = core.load_config(self.cfg_path)
        core.init_dirs(self.cfg, provision_members=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _install_snapshot(self, records=None, **kwargs):
        snap = _make_snapshot(records, **kwargs)
        return fw.install(self.cfg['roots']['state'], snap, cfg=self.cfg)

    def _resolver(self):
        return mapping.Resolver(self.cfg, *period_reports._allowed(self.cfg))


class TestFeishuConfigAndDirtyRows(ProgressWorkspaceCase):
    def test_config_driven_source_url_and_ssrf_protection(self):
        # Works natively via cfg['framework_sync']['source_url'] without monkeypatching globals.
        view = self._install_snapshot()
        self.assertEqual(view['state'], 'ready')
        self.assertEqual(view['table_id'], SANDBOX_TABLE)
        self.assertEqual(view['view_id'], SANDBOX_VIEW)
        self.assertEqual(fw.read(self.cfg)['project_count'], 4)

        # Reject SSRF and mismatched URLs.
        bad_urls = [
            f'http://wcn5kauqqbj1.feishu.cn/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}',
            f'https://evil.example.com/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}',
            f'https://wcn5kauqqbj1.feishu.cn/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}#frag',
            f'https://wcn5kauqqbj1.feishu.cn/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}&extra=1',
            f'https://user@wcn5kauqqbj1.feishu.cn/base/{SANDBOX_BASE}?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}',
            f'https://wcn5kauqqbj1.feishu.cn/base/OtherBase?table={SANDBOX_TABLE}&view={SANDBOX_VIEW}',
        ]
        for bad in bad_urls:
            with self.assertRaises(ValueError, msg=f'Should reject {bad}'):
                fw.source_base(bad, cfg=self.cfg)

        # allowed_base_token mismatch also rejected.
        bad_cfg = deepcopy(self.cfg)
        bad_cfg['framework_sync']['allowed_base_token'] = 'DifferentToken'
        with self.assertRaises(ValueError):
            fw.source_base(SANDBOX_URL, cfg=bad_cfg)

        # Custom loopback api_base allowed in demo=True, rejected when demo=False or external host.
        demo_cfg = deepcopy(self.cfg)
        demo_cfg['framework_sync']['api_base'] = 'http://127.0.0.1:19999'
        self.assertEqual(framework_sync._api_base(demo_cfg), 'http://127.0.0.1:19999')
        prod_cfg = deepcopy(demo_cfg)
        prod_cfg['demo'] = False
        with self.assertRaises(framework_sync.SyncError):
            framework_sync._api_base(prod_cfg)
        evil_api_cfg = deepcopy(demo_cfg)
        evil_api_cfg['framework_sync']['api_base'] = 'https://attacker.example.com/open-apis'
        with self.assertRaises(framework_sync.SyncError):
            framework_sync._api_base(evil_api_cfg)

    def test_dirty_draft_rows_and_duplicate_ids_do_not_break_valid_projects(self):
        records = [
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查', member_list=['邓霁轩']),
            # Pure placeholder row with both group and section auto-filled by Feishu grouped view
            {'id': 'recEmpty1', 'fields': {fw.GROUP_FIELD: '核心模型', fw.SECTION_FIELD: '1. 认知筛查', '归并项目ID': '   ', '主力人员': []}},
            # Draft row: name filled, missing project ID
            _make_row('recDraft1', '', '刚新建还没起编号的草稿'),
            # Draft row: missing level selection
            _make_row('recDraft2', 'NEW-DRAFT', '尚未选层级的项目', level=''),
            # Duplicate project ID across two rows: BOTH must be quarantined
            _make_row('recDup1', 'DUP-01', '重复项目甲', member_list=['邓霁轩']),
            _make_row('recDup2', 'DUP-01', '重复项目乙', member_list=['陆梓健']),
            _make_row('recVox', 'VOXMEM-EVID', '音频记忆证据检索',
                      level='基础能力', section='2. 语音表征', member_list=['靳驰骋']),
        ]
        view = self._install_snapshot(records)
        self.assertEqual(view['project_count'], 2)
        self.assertEqual(view['placeholder_count'], 1)
        valid_ids = [p['id'] for lvl in view['levels'] for p in lvl['projects']]
        self.assertEqual(valid_ids, ['AD-S20', 'VOXMEM-EVID'])

        skipped_by_rec = {row['record_id']: row for row in view['skipped_rows']}
        self.assertEqual(set(skipped_by_rec), {'recDraft1', 'recDraft2', 'recDup1', 'recDup2'})
        self.assertEqual(skipped_by_rec['recDraft1']['code'], 'missing_project_id')
        self.assertEqual(skipped_by_rec['recDraft2']['code'], 'missing_level')
        self.assertEqual(skipped_by_rec['recDup1']['code'], 'duplicate_project_id')
        self.assertEqual(skipped_by_rec['recDup2']['code'], 'duplicate_project_id')
        self.assertIn('recDup1', skipped_by_rec['recDup1']['reason'])
        self.assertIn('recDup2', skipped_by_rec['recDup1']['reason'])
        self.assertEqual(len(view['warnings']), 4)

    def test_polymorphic_feishu_fields_and_first_run_fetch(self):
        self.assertEqual(framework_sync._text(None), '')
        self.assertEqual(framework_sync._text(1.5), '1.5')
        self.assertEqual(framework_sync._text([
            {'type': 'text', 'text': 'AUC 0.89\n'},
            {'type': 'url', 'text': '评测报告', 'link': 'https://example.test/r'},
        ]), 'AUC 0.89\n评测报告')
        self.assertEqual(framework_sync._text({'type': 'url', 'text': '', 'link': 'https://example.test/only'}),
                         'https://example.test/only')
        self.assertEqual(framework_sync._text({'id': 'opt1', 'name': '核心模型'}), '核心模型')
        self.assertEqual(framework_sync._text([{'id': 'ou_1', 'name': '邓霁轩'}, {'id': 'ou_2', 'name': '陆梓健'}]),
                         '邓霁轩、陆梓健')
        self.assertEqual(framework_sync._text({'type': 1, 'value': [{'text': '公式结果'}]}), '公式结果')

        self.assertEqual(framework_sync._multiple(None, is_members=True), [])
        self.assertEqual(framework_sync._multiple('邓霁轩、陆梓健, 白露', is_members=True),
                         ['邓霁轩', '陆梓健', '白露'])
        self.assertEqual(framework_sync._multiple([
            {'id': 'ou_1', 'name': '邓霁轩(Jixuan)'},
            {'id': 'ou_2', 'name': ' 陆梓健 '},
        ], is_members=True), ['邓霁轩(Jixuan)', '陆梓健'])
        self.assertEqual(framework_sync._multiple([
            {'type': 'text', 'text': '邓霁轩'},
            {'type': 'text', 'text': '、白露'},
        ], is_members=True), ['邓霁轩', '白露'])
        self.assertEqual(framework_sync._multiple(['App/小程序', 'Web端']), ['App/小程序', 'Web端'])

        # First run when team-framework.json does NOT exist yet!
        def fake_request(path, token=None, payload=None):
            if 'tenant_access_token' in path:
                return {'code': 0, 'tenant_access_token': 'tok'}
            if '/fields?' in path:
                self.assertIn(SANDBOX_BASE, path)
                self.assertIn(SANDBOX_TABLE, path)
                self.assertIn(SANDBOX_VIEW, path)
                return {'code': 0, 'data': {'items': [
                    {'field_name': fw.GROUP_FIELD, 'property': {'options': [{'id': 'l1', 'name': '核心模型'}]}},
                    {'field_name': fw.SECTION_FIELD, 'property': {'options': [{'id': 's1', 'name': '1. 认知筛查'}]}},
                ]}}
            return {'code': 0, 'data': {'items': [
                {'record_id': 'recPoly1', 'fields': {
                    '归并项目ID': [{'type': 'text', 'text': 'AD-S20'}],
                    '模型 / 能力名称': [{'type': 'text', 'text': 'S20语音认知筛查'}],
                    '当前流程阶段': {'id': 'stg1', 'name': '2-开发验证'},
                    '当前产品上线版本名称': 2.1,
                    '对应产品 / 场景': ['App/小程序', '临床筛查'],
                    '主力人员': [{'id': 'ou_1', 'name': '邓霁轩(Jixuan)'}],
                    '已有实测与成熟度': [{'type': 'text', 'text': 'AUC 0.91 '}, {'type': 'url', 'text': '详情', 'link': 'https://example.test'}],
                    fw.GROUP_FIELD: {'id': 'l1', 'name': '核心模型'},
                    fw.SECTION_FIELD: '1. 认知筛查',
                }},
                {'record_id': 'recDraftOnly', 'fields': {
                    '模型 / 能力名称': '半成品草稿',
                    fw.GROUP_FIELD: '核心模型',
                }},
            ], 'has_more': False}}

        with patch.dict(os.environ, {'RMP_FEISHU_APP_ID': 'app', 'RMP_FEISHU_APP_SECRET': 'sec'}), \
                patch.object(framework_sync, '_request', side_effect=fake_request):
            res = framework_sync.sync(self.cfg)
        self.assertEqual(res['status'], 'ready')
        self.assertEqual(res['project_count'], 1)
        self.assertEqual(res['skipped_count'], 1)
        self.assertEqual(res['skipped_rows'][0]['record_id'], 'recDraftOnly')
        loaded = fw.read(self.cfg)
        proj = loaded['levels'][0]['projects'][0]
        self.assertEqual(proj['id'], 'AD-S20')
        self.assertEqual(proj['version'], '2.1')
        self.assertEqual(proj['members'], ['邓霁轩(Jixuan)'])
        self.assertEqual(proj['products'], ['App/小程序', '临床筛查'])

    def test_member_name_normalization_and_same_name_disambiguation(self):
        self.assertTrue(members.names_match('邓霁轩', '邓霁轩(Jixuan)'))
        self.assertTrue(members.names_match('邓霁轩', '邓霁轩（Jixuan Deng）'))
        self.assertTrue(members.names_match('邓霁轩', 'Jixuan (邓霁轩)'))
        self.assertTrue(members.names_match('邓霁轩', '  邓 霁 轩\u200b '))
        # Same-name disambiguators must never collide!
        self.assertFalse(members.names_match('张三（语音组）', '张三（算法组）'))
        self.assertFalse(members.names_match('张三', '张三（语音组）'))

        # Verify notebook_projects & Resolver.allowed resolve '邓霁轩(Jixuan)' to 'dengjixuan'
        self._install_snapshot([
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查', member_list=['  邓霁轩(Jixuan)  ', '陆梓健、白露']),
        ])
        projs = {p['id']: p for p in notebook_projects.project_memberships(self.cfg)}
        member_ids = {m['id'] for m in projs['AD-S20']['members']}
        self.assertEqual(member_ids, {'dengjixuan', 'luzijian', 'bailu'})
        r = self._resolver()
        self.assertTrue(r.allowed('AD-S20', 'dengjixuan'))
        self.assertTrue(r.allowed('AD-S20', 'luzijian'))
        self.assertTrue(r.allowed('AD-S20', 'bailu'))
        self.assertFalse(r.allowed('AD-S20', 'jinchicheng'))


class TestMappingStabilitySuggestionsAndMLflow(ProgressWorkspaceCase):
    def _seed_mapping(self):
        self._install_snapshot()
        r = self._resolver()
        now_iso = '2026-12-15T10:00:00+08:00'
        r.resolve(root_id='root-s20', node='101', path='/data/users/dengjixuan/ad_s20_infer',
                  member_id='dengjixuan', source_project_id='cand-s20', source_name='ad_s20_exp',
                  basis='public_project', observed_at=now_iso)
        r.resolve(root_id='root-vox', node='101', path='/data/users/jinchicheng/voxmem_evid_exp',
                  member_id='jinchicheng', source_project_id='cand-vox', source_name='voxmem_evid_exp',
                  basis='public_project', observed_at=now_iso)
        r.resolve(root_id='root-dep', node='101', path='/data/users/bailu/dep_para_probe',
                  member_id='bailu', source_project_id='cand-dep', source_name='抑郁副语言探针',
                  basis='public_project', observed_at=now_iso)
        doc = mapping.reconcile(self.cfg, r, {'101': now_iso})
        for rid, pid in (('root-s20', 'AD-S20'), ('root-vox', 'VOXMEM-EVID'), ('root-dep', 'DEP-PARA')):
            mapping.decide(self.cfg, rid, pid, expected_revision=mapping.read(self.cfg)['revision'], reviewer='hefeng')
        return doc

    def test_text_edits_and_new_rows_keep_confirmed_mappings_alive_and_surgical_degrade(self):
        self._seed_mapping()
        pub0 = mapping.public_view(self.cfg)
        self.assertFalse(pub0['stale'])
        self.assertEqual(pub0['counts'], {'confirmed': 3})
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-s20'), 'AD-S20')

        # 1. Human edits text in AD-S20 AND adds a brand-new row NEW-01 (changes framework revision!)
        edited_records = [
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查（v2）', stage='3-灰度验证',
                      result='AUC 0.89（最新实测）', next_step='准备全量上线', member_list=['邓霁轩(Jixuan)']),
            _make_row('recExp', 'AD-EXPLAIN', 'AD 可解释特征分析', member_list=['邓霁轩', '陆梓健']),
            _make_row('recVox', 'VOXMEM-EVID', '音频记忆证据检索',
                      level='基础能力', section='2. 语音表征', member_list=['靳驰骋']),
            _make_row('recDep', 'DEP-PARA', '副语言抑郁评估',
                      level='核心模型', section='2. 语音表征', member_list=['白露']),
            _make_row('recNew', 'NEW-01', '新增方向', member_list=['陆梓健']),
        ]
        new_view = self._install_snapshot(edited_records, observed_at='2026-12-15T11:00:00+08:00')
        self.assertNotEqual(new_view['revision'], pub0['framework']['revision'])

        # EVEN BEFORE align_with_framework(), live reads must NOT cascade unavailable!
        pub1 = mapping.public_view(self.cfg)
        self.assertFalse(pub1['stale'])
        self.assertEqual(pub1['counts'], {'confirmed': 3})
        by_root = {r['root_id']: r for r in pub1['rows']}
        self.assertEqual(by_root['root-s20']['project_name'], 'S20语音认知筛查（v2）')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-s20'), 'AD-S20')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-vox'), 'VOXMEM-EVID')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-dep'), 'DEP-PARA')

        # 2. Delete VOXMEM-EVID + remove 白露 from DEP-PARA + reuse AD-EXPLAIN; AD-S20 untouched!
        degraded_records = [
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查（v2）', member_list=['邓霁轩']),
            _make_row('recDep', 'DEP-PARA', '副语言抑郁评估',
                      level='核心模型', section='2. 语音表征', member_list=['陆梓健']),  # 白露 removed!
        ]
        self._install_snapshot(degraded_records, observed_at='2026-12-15T12:00:00+08:00')
        pub2 = mapping.public_view(self.cfg)
        self.assertFalse(pub2['stale'])
        by_root2 = {r['root_id']: r for r in pub2['rows']}
        # AD-S20 stays confirmed!
        self.assertEqual(by_root2['root-s20']['status'], 'confirmed')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-s20'), 'AD-S20')
        # VOXMEM-EVID deleted -> ONLY root-vox degrades to unavailable!
        self.assertEqual(by_root2['root-vox']['status'], 'unavailable')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-vox'), 'cand-vox')
        # 白露 removed -> ONLY root-dep degrades to conflict!
        self.assertEqual(by_root2['root-dep']['status'], 'conflict')
        self.assertEqual(mapping.canonical_project(self.cfg, 'cand-dep'), 'cand-dep')

        # 3. Record ID reused on AD-S20 -> ONLY root-s20 degrades to conflict!
        reused_records = [
            _make_row('recS20NEW', 'AD-S20', 'S20 重建行', member_list=['邓霁轩']),
            _make_row('recVox', 'VOXMEM-EVID', '音频记忆证据检索',
                      level='基础能力', section='2. 语音表征', member_list=['靳驰骋']),
        ]
        self._install_snapshot(reused_records, observed_at='2026-12-15T13:00:00+08:00')
        pub3 = mapping.public_view(self.cfg)
        by_root3 = {r['root_id']: r for r in pub3['rows']}
        self.assertEqual(by_root3['root-s20']['status'], 'conflict')
        self.assertIn('飞书条目已变化', by_root3['root-s20']['reason'])
        self.assertEqual(by_root3['root-vox']['status'], 'confirmed')

        # 4. align_with_framework persists aligned state and NEVER revives scan-missing roots.
        aligned = mapping.align_with_framework(self.cfg)
        self.assertIsNotNone(aligned)
        self.assertEqual(aligned['framework']['revision'], fw.read(self.cfg)['revision'])
        # Mark root-vox missing in a new scan, then edit Feishu -> must remain unavailable!
        empty_resolver = self._resolver()
        mapping.reconcile(self.cfg, empty_resolver, {'101': '2026-12-15T14:00:00+08:00'})
        self._install_snapshot(reused_records, observed_at='2026-12-15T14:30:00+08:00')
        reused_records[1]['fields']['已有实测与成熟度'] = '更新说明'
        self._install_snapshot(reused_records, observed_at='2026-12-15T15:00:00+08:00')
        after_align = mapping.align_with_framework(self.cfg)
        vox_row = next(r for r in after_align['rows'] if r['root_id'] == 'root-vox')
        self.assertEqual(vox_row['status'], 'unavailable')
        self.assertEqual(vox_row['reason'], mapping.SCAN_MISSING_REASON)
        # Calling decide() on a scan-missing root must NOT prematurely revive it to confirmed!
        after_decide_missing = mapping.decide(
            self.cfg, 'root-vox', 'VOXMEM-EVID',
            expected_revision=after_align['revision'], reviewer='hefeng',
        )
        vox_after_decide = next(r for r in after_decide_missing['rows'] if r['root_id'] == 'root-vox')
        self.assertEqual(vox_after_decide['status'], 'unavailable')

    def test_auto_confirmed_record_id_replacement_stays_conflict_across_repeated_scans(self):
        self._install_snapshot()
        r1 = self._resolver()
        row1 = r1.resolve(
            root_id='root-auto', node='101', path='/data/users/dengjixuan/ad_s20_infer',
            member_id='dengjixuan', source_project_id='cand-auto', source_name='ad_s20_infer',
            basis='team_manifest', claimed_project_id='AD-S20', observed_at='2026-12-15T10:00:00+08:00',
        )
        self.assertEqual(row1['status'], 'confirmed')
        mapping.reconcile(self.cfg, r1, {'101': '2026-12-15T10:00:00+08:00'})

        # Replace AD-S20's Feishu record_id -> Scan 1 marks conflict
        replaced = _make_snapshot()['records']
        replaced[0]['id'] = 'recS20Replaced'
        self._install_snapshot(replaced, observed_at='2026-12-15T11:00:00+08:00')
        r2 = self._resolver()
        row2 = r2.resolve(
            root_id='root-auto', node='101', path='/data/users/dengjixuan/ad_s20_infer',
            member_id='dengjixuan', source_project_id='cand-auto', source_name='ad_s20_infer',
            basis='team_manifest', claimed_project_id='AD-S20', observed_at='2026-12-15T11:00:00+08:00',
        )
        self.assertEqual(row2['status'], 'conflict')
        mapping.reconcile(self.cfg, r2, {'101': '2026-12-15T11:00:00+08:00'})

        # Scan 2 MUST STAY conflict and NEVER silently rebind to recS20Replaced!
        r3 = self._resolver()
        row3 = r3.resolve(
            root_id='root-auto', node='101', path='/data/users/dengjixuan/ad_s20_infer',
            member_id='dengjixuan', source_project_id='cand-auto', source_name='ad_s20_infer',
            basis='team_manifest', claimed_project_id='AD-S20', observed_at='2026-12-15T12:00:00+08:00',
        )
        self.assertEqual(row3['status'], 'conflict')
        self.assertIn('飞书条目已变化', row3['reason'])

        # Even across conflict -> scan_missing -> align_with_framework -> reappear, bound_project_id must NOT be lost!
        mapping.reconcile(self.cfg, self._resolver(), {'101': '2026-12-15T12:30:00+08:00'})
        replaced[1]['fields']['已有实测与成熟度'] = '无关文案改动'
        self._install_snapshot(replaced, observed_at='2026-12-15T13:00:00+08:00')
        mapping.align_with_framework(self.cfg)
        r4 = self._resolver()
        row4 = r4.resolve(
            root_id='root-auto', node='101', path='/data/users/dengjixuan/ad_s20_infer',
            member_id='dengjixuan', source_project_id='cand-auto', source_name='ad_s20_infer',
            basis='team_manifest', claimed_project_id='AD-S20', observed_at='2026-12-15T13:30:00+08:00',
        )
        self.assertEqual(row4['status'], 'conflict')
        self.assertIn('飞书条目已变化', row4['reason'])

    def test_delete_then_recreate_same_id_new_record_never_silently_hijacks(self):
        self._install_snapshot()
        # Both manual-confirmed and auto-confirmed roots pointing to AD-S20 (recS20)
        r0 = self._resolver()
        r0.resolve(root_id='r-manual', node='101', path='/data/users/dengjixuan/s20_m',
                   member_id='dengjixuan', source_project_id='cand-m', source_name='s20_m',
                   basis='public_project', observed_at='2026-12-15T10:00:00+08:00')
        r0.resolve(root_id='r-auto', node='101', path='/data/users/dengjixuan/s20_a',
                   member_id='dengjixuan', source_project_id='cand-a', source_name='s20_a',
                   basis='team_manifest', claimed_project_id='AD-S20', observed_at='2026-12-15T10:00:00+08:00')
        doc0 = mapping.reconcile(self.cfg, r0, {'101': '2026-12-15T10:00:00+08:00'})
        mapping.decide(self.cfg, 'r-manual', 'AD-S20', expected_revision=doc0['revision'], reviewer='hefeng')

        # Step 1: Delete AD-S20 from Feishu & align
        without_s20 = [row for row in _make_snapshot()['records'] if row['id'] != 'recS20']
        self._install_snapshot(without_s20, observed_at='2026-12-15T11:00:00+08:00')
        mapping.align_with_framework(self.cfg)
        pub_del = {r['root_id']: r['status'] for r in mapping.public_view(self.cfg)['rows']}
        self.assertEqual(pub_del['r-manual'], 'unavailable')
        self.assertEqual(pub_del['r-auto'], 'conflict')

        # Step 2: Re-create AD-S20 with a brand-new record_id 'recS20BrandNew' -> BOTH must be conflict, NEVER confirmed!
        recreated = [_make_row('recS20BrandNew', 'AD-S20', '全新同名AD-S20', member_list=['邓霁轩']), *without_s20]
        self._install_snapshot(recreated, observed_at='2026-12-15T12:00:00+08:00')
        mapping.align_with_framework(self.cfg)
        pub_new = {r['root_id']: r for r in mapping.public_view(self.cfg)['rows']}
        self.assertEqual(pub_new['r-manual']['status'], 'conflict')
        self.assertIn('飞书条目已变化', pub_new['r-manual']['reason'])
        self.assertEqual(pub_new['r-auto']['status'], 'conflict')
        self.assertIn('飞书条目已变化', pub_new['r-auto']['reason'])

    def test_post_decide_survives_concurrent_refresh_conflict_and_scale_suggestions(self):
        # Zero-width characters in Feishu project ID are stripped cleanly
        records = [
            _make_row(f'recP{i:02d}', f'\u200bPROJ-{i:02d} ', f'方向模型 {i:02d}',
                      purpose=f'用于场景 {i:02d} 的语音识别与评估', member_list=['邓霁轩'])
            for i in range(1, 25)
        ]
        view = self._install_snapshot(records)
        self.assertEqual(view['project_count'], 24)
        r = self._resolver()
        for i in range(1, 33):
            target_idx = ((i - 1) % 24) + 1
            row = r.resolve(
                root_id=f'root-scale-{i:02d}', node='101',
                path=f'/data/users/dengjixuan/exp_proj_{target_idx:02d}_run{i}',
                member_id='dengjixuan', source_project_id=f'auto-scale-{i:02d}',
                source_name=f'exp_proj_{target_idx:02d}_run{i}',
                basis='public_project', observed_at='2026-12-15T10:00:00+08:00',
            )
            self.assertEqual(row['status'], 'pending')
            self.assertEqual(row['suggestions'][0]['project_id'], f'PROJ-{target_idx:02d}')
        doc = mapping.reconcile(self.cfg, r, {'101': '2026-12-15T10:00:00+08:00'})

        # Concurrent MappingConflict during post-decide refresh returns 200 + refresh_status='deferred'
        raw = json.loads(self.cfg_path.read_text(encoding='utf-8'))
        raw['project_mapping'] = {'allow_demo_admin': True}
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        app = create_app(self.cfg_path)
        app.testing = True
        client = app.test_client()
        with patch.dict(os.environ, {'RESULTS_MEMBER_AUTH_PORT': ''}), \
                patch.object(period_reports, 'refresh', side_effect=mapping.MappingConflict('concurrent sync')):
            resp = client.post('/api/team/project-mappings', json={
                'root_id': 'root-scale-01', 'project_id': 'PROJ-01',
                'expected_revision': doc['revision'], 'note': '并发确认测试',
            }, headers=HEADERS)
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual(body['refresh_status'], 'deferred')
        row1 = next(x for x in body['rows'] if x['root_id'] == 'root-scale-01')
        self.assertEqual(row1['status'], 'confirmed')
        self.assertEqual(row1['project_id'], 'PROJ-01')

    def test_english_directory_suggestions_never_auto_confirm(self):
        self._install_snapshot([
            _make_row('recS20', 'AD-S20', 'S20语音认知筛查', member_list=['邓霁轩']),
            _make_row('recExp', 'AD-EXPLAIN', 'AD 可解释特征分析',
                      purpose='五维可解释声学与语言特征消融', member_list=['邓霁轩']),
            _make_row('recVox', 'VOXMEM-EVID', '音频记忆证据检索',
                      level='基础能力', section='2. 语音表征', member_list=['靳驰骋']),
            _make_row('recAI', 'AI', '通用人工智能研究', member_list=['邓霁轩']),
        ])
        r = self._resolver()
        # English folder name 'ad_s20_eval_v2' -> recommends AD-S20, stays pending!
        row_s20 = r.resolve(root_id='r1', node='101', path='/data/users/dengjixuan/ad_s20_eval_v2',
                            member_id='dengjixuan', source_project_id='auto-001', source_name='ad_s20_eval_v2',
                            basis='public_project')
        self.assertEqual(row_s20['status'], 'pending')
        self.assertEqual(row_s20['project_id'], 'auto-001')
        self.assertTrue(row_s20['suggestions'])
        self.assertEqual(row_s20['suggestions'][0]['project_id'], 'AD-S20')
        self.assertGreaterEqual(row_s20['suggestions'][0]['score'], 0.90)

        # English folder 'voxmem_evid_exp' -> recommends VOXMEM-EVID for jinchicheng, NOT for dengjixuan!
        row_vox = r.resolve(root_id='r2', node='101', path='/data/users/jinchicheng/voxmem_evid_exp',
                            member_id='jinchicheng', source_project_id='auto-002', source_name='voxmem_evid_exp',
                            basis='public_project')
        self.assertEqual(row_vox['status'], 'pending')
        self.assertEqual(row_vox['suggestions'][0]['project_id'], 'VOXMEM-EVID')

        row_unauth = r.resolve(root_id='r3', node='101', path='/data/users/dengjixuan/voxmem_evid_exp',
                               member_id='dengjixuan', source_project_id='auto-003', source_name='voxmem_evid_exp',
                               basis='public_project')
        self.assertFalse(any(s['project_id'] == 'VOXMEM-EVID' for s in row_unauth['suggestions']))

        # Short 2-char project ID 'AI' must NOT falsely match 'train_baseline'
        row_train = r.resolve(root_id='r4', node='101', path='/data/users/dengjixuan/train_baseline',
                              member_id='dengjixuan', source_project_id='auto-004', source_name='train_baseline',
                              basis='public_project')
        self.assertFalse(any(s['project_id'] == 'AI' for s in row_train['suggestions']))

        # Purpose-only Chinese match surfaces AD-EXPLAIN
        row_purpose = r.resolve(root_id='r5', node='47', path='/data/users/dengjixuan/exp_custom',
                                member_id='dengjixuan', source_project_id='auto-005', source_name='五维可解释声学特征消融',
                                basis='public_project')
        self.assertEqual(row_purpose['status'], 'pending')
        self.assertEqual(row_purpose['suggestions'][0]['project_id'], 'AD-EXPLAIN')

    def test_api_decide_auth_confirm_rebind_unbind_and_missing_snapshots(self):
        self._install_snapshot()
        r = self._resolver()
        r.resolve(root_id='root-trial', node='47', path='/data/users/dengjixuan/exp_ad_explain_v2_trial',
                  member_id='dengjixuan', source_project_id='auto-exp-v2', source_name='exp_ad_explain_v2_trial',
                  basis='public_project', observed_at='2026-12-15T10:00:00+08:00')
        mapping.reconcile(self.cfg, r, {'47': '2026-12-15T10:00:00+08:00'})

        # Default config without allow_demo_admin must still reject unauthenticated POST with 401
        app = create_app(self.cfg_path)
        app.testing = True
        client = app.test_client()
        get_resp = client.get('/api/team/project-mappings').get_json()
        self.assertFalse(get_resp['can_manage'])
        self.assertEqual(get_resp['rows'][0]['suggestions'][0]['project_id'], 'AD-EXPLAIN')
        resp_unauth = client.post('/api/team/project-mappings', json={
            'root_id': 'root-trial', 'project_id': 'AD-EXPLAIN',
            'expected_revision': get_resp['revision'], 'note': 'test',
        }, headers=HEADERS)
        self.assertEqual(resp_unauth.status_code, 401)

        # Non-manager authenticated user gets 403
        with patch.object(results_management, 'member_identity', return_value={'subject': 'a' * 64, 'name': '邓霁轩'}):
            resp_non_mgr = client.post('/api/team/project-mappings', json={
                'root_id': 'root-trial', 'project_id': 'AD-EXPLAIN',
                'expected_revision': get_resp['revision'], 'note': 'test',
            }, headers=HEADERS)
            self.assertEqual(resp_non_mgr.status_code, 403)

        # Opt-in allow_demo_admin in demo=True enables confirm / rebind / unbind even without node activity snapshots!
        raw = json.loads(self.cfg_path.read_text(encoding='utf-8'))
        raw['project_mapping'] = {'allow_demo_admin': True}
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        demo_app = create_app(self.cfg_path)
        demo_app.testing = True
        demo_client = demo_app.test_client()
        with patch.dict(os.environ, {'RESULTS_MEMBER_AUTH_PORT': ''}):
            v0 = demo_client.get('/api/team/project-mappings').get_json()
            self.assertTrue(v0['can_manage'])
            # Confirm -> AD-EXPLAIN
            r1 = demo_client.post('/api/team/project-mappings', json={
                'root_id': 'root-trial', 'project_id': 'AD-EXPLAIN',
                'expected_revision': v0['revision'], 'note': '确认归并',
            }, headers=HEADERS)
            self.assertEqual(r1.status_code, 200)
            v1 = r1.get_json()
            self.assertEqual(v1['rows'][0]['status'], 'confirmed')
            self.assertEqual(v1['rows'][0]['project_id'], 'AD-EXPLAIN')
            self.assertEqual(v1['aliases'], {'auto-exp-v2': 'AD-EXPLAIN'})
            # Stale revision -> 409
            r_stale = demo_client.post('/api/team/project-mappings', json={
                'root_id': 'root-trial', 'project_id': 'AD-S20',
                'expected_revision': v0['revision'], 'note': 'stale',
            }, headers=HEADERS)
            self.assertEqual(r_stale.status_code, 409)
            # Rebind -> AD-S20
            r2 = demo_client.post('/api/team/project-mappings', json={
                'root_id': 'root-trial', 'project_id': 'AD-S20',
                'expected_revision': v1['revision'], 'note': '改绑',
            }, headers=HEADERS)
            self.assertEqual(r2.status_code, 200)
            v2 = r2.get_json()
            self.assertEqual(v2['rows'][0]['project_id'], 'AD-S20')
            self.assertEqual(v2['aliases'], {'auto-exp-v2': 'AD-S20'})
            # Unbind -> None (returns to pending)
            r3 = demo_client.post('/api/team/project-mappings', json={
                'root_id': 'root-trial', 'project_id': None,
                'expected_revision': v2['revision'], 'note': '解除',
            }, headers=HEADERS)
            self.assertEqual(r3.status_code, 200)
            v3 = r3.get_json()
            self.assertEqual(v3['rows'][0]['status'], 'pending')
            self.assertEqual(v3['aliases'], {})

            # Non-string / unhashable payload types (S42) must return HTTP 400, never 500
            for bad_payload in (
                {'root_id': 'root-trial', 'project_id': ['AD-S20'], 'expected_revision': v3['revision'], 'note': ''},
                {'root_id': ['root-trial'], 'project_id': 'AD-S20', 'expected_revision': v3['revision'], 'note': ''},
                {'root_id': 'root-trial', 'project_id': {'id': 'AD-S20'}, 'expected_revision': v3['revision'], 'note': ''},
                {'root_id': 'root-trial', 'project_id': 'AD-S20', 'expected_revision': 123, 'note': ''},
                {'root_id': 'root-trial', 'project_id': 'AD-S20', 'expected_revision': v3['revision'], 'note': ['bad']},
            ):
                r_bad = demo_client.post('/api/team/project-mappings', json=bad_payload, headers=HEADERS)
                self.assertEqual(r_bad.status_code, 400)
            with self.assertRaises(ValueError):
                mapping.decide(self.cfg, 'root-trial', ['AD-S20'], expected_revision=v3['revision'], reviewer='hefeng')

    def test_oversized_framework_snapshot_rejected_before_overwrite(self):
        """Regression for S40: snapshot exceeding MAX_SNAPSHOT_BYTES must fail without overwriting healthy state."""
        before = self._install_snapshot()
        huge_records = [
            _make_row('recHuge1', 'AD-S20', '超大快照测试',
                      result='x' * (fw.MAX_SNAPSHOT_BYTES + 100), member_list=['邓霁轩']),
        ]
        with self.assertRaises(ValueError):
            self._install_snapshot(huge_records)
        after = fw.read(self.cfg)
        self.assertEqual(after['state'], 'ready')
        self.assertEqual(after['revision'], before['revision'])

    def test_overlapping_short_ids_and_numeric_word_boundaries_in_suggestions(self):
        """Regression for S39: longer/multi-token IDs beat short prefixes and S20 does not collide with S200."""
        self._install_snapshot([
            _make_row('recAD', 'AD', 'AD 总方向', member_list=['邓霁轩']),
            _make_row('recS20Only', 'S20', 'S20 专项', member_list=['邓霁轩']),
            _make_row('recADS20', 'AD-S20', 'AD S20 筛查模型', member_list=['邓霁轩']),
            _make_row('recADS200', 'AD-S200', 'AD S200 扩展模型', member_list=['邓霁轩']),
        ])
        r = self._resolver()
        row_s20 = r.resolve(
            root_id='r-overlap', node='101', path='/data/users/dengjixuan/exp_ad_s20_run',
            member_id='dengjixuan', source_project_id='auto-overlap', source_name='exp_ad_s20_run',
            basis='public_project',
        )
        self.assertEqual(row_s20['status'], 'pending')
        self.assertEqual(row_s20['suggestions'][0]['project_id'], 'AD-S20')
        row_s200 = r.resolve(
            root_id='r-num', node='101', path='/data/users/dengjixuan/exp_ad_s200_run',
            member_id='dengjixuan', source_project_id='auto-num', source_name='exp_ad_s200_run',
            basis='public_project',
        )
        self.assertEqual(row_s200['status'], 'pending')
        self.assertEqual(row_s200['suggestions'][0]['project_id'], 'AD-S200')
        self.assertFalse(any(s['project_id'] == 'AD-S20' for s in row_s200['suggestions']))

    def test_mlflow_and_disk_observations_survive_feishu_text_edit_and_aggregate_aliases(self):
        self._install_snapshot()
        raw = json.loads(self.cfg_path.read_text(encoding='utf-8'))
        raw['notebooks'] = {
            'capture_state': str(self.root / 'capture'),
            'tracking_uri': 'http://127.0.0.1:1',
            'projects': [{'id': 'H-1', 'name': '历史实验目录', 'members': ['dengjixuan']}],
        }
        self.cfg_path.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        self.cfg = core.load_config(self.cfg_path)

        # Seed SQLite observation root under old project ID H-1
        db_path = observations._database(self.cfg)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path) as db:
            observations._schema(db)
            db.execute(
                'INSERT INTO roots(id,node,project,member,path,active,status,observed) VALUES(?,?,?,?,?,1,?,?)',
                ('root-h1', '101', 'H-1', 'dengjixuan', '/data/users/dengjixuan/ad_s20_infer',
                 'ok', '2026-12-15T02:00:00+00:00'),
            )
            obs_rec = {'id': '0' * 31 + '1', 'title': 'S20 基线训练',
                       'updated_at': '2026-12-15T02:00:00+00:00', 'member_id': 'dengjixuan',
                       'node': '101', 'state': 'finished', 'metrics': {'auc': 0.87}}
            db.execute(
                'INSERT INTO observations(id,root,title,updated,seen,present,sha,version,data) VALUES(?,?,?,?,?,1,?,1,?)',
                ('0' * 31 + '1', 'root-h1', 'S20 基线训练', obs_rec['updated_at'], obs_rec['updated_at'],
                 'a' * 64, json.dumps(obs_rec)),
            )

        # Seed progress-digest.json referencing AD-S20 at initial framework revision
        fw_v1 = fw.read(self.cfg)
        core.write_json(core.child(self.cfg['roots']['team'], 'progress-digest.json'), {
            'revision': 'dig-1',
            'framework_revision': fw_v1['revision'],
            'period': {'from': '2026-12-08', 'to': '2026-12-15'},
            'sources': [{'id': 'src1', 'kind': 'daily', 'member_id': 'dengjixuan',
                         'title': '邓霁轩日报', 'url': '#team?date=2026-12-15', 'date': '2026-12-15'}],
            'directions': [{'id': 'AD-S20', 'done': [{'text': '完成训练', 'evidence': [
                {'source_id': 'src1', 'quote': 'S20 测试集 AUC 达到 0.87'}]}]}],
        })

        # Confirm merge H-1 -> AD-S20
        r = self._resolver()
        r.resolve(root_id='root-h1', node='101', path='/data/users/dengjixuan/ad_s20_infer',
                  member_id='dengjixuan', source_project_id='H-1', source_name='历史实验目录',
                  basis='registered_root', observed_at='2026-12-15T10:00:00+08:00')
        doc = mapping.reconcile(self.cfg, r, {'101': '2026-12-15T10:00:00+08:00'})
        mapping.decide(self.cfg, 'root-h1', 'AD-S20', expected_revision=doc['revision'], reviewer='hefeng')

        # Fake MLflow server holding one historical run under research/H-1/dengjixuan
        # and one new run under research/AD-S20/dengjixuan.
        old_run_id = '1' * 32
        new_run_id = '2' * 32
        experiments = {
            'research/H-1/dengjixuan': '10',
            'research/AD-S20/dengjixuan': '20',
        }
        runs = {
            old_run_id: {
                'info': {'experiment_id': '10', 'run_id': old_run_id, 'run_name': 'legacy-h1-run',
                         'start_time': 1000, 'end_time': 2000, 'status': 'FINISHED'},
                'data': {'tags': [{'key': 'research.project_id', 'value': 'H-1'},
                                  {'key': 'research.member_id', 'value': 'dengjixuan'}],
                         'params': [], 'metrics': [{'key': 'val_auc', 'value': 0.84}]},
            },
            new_run_id: {
                'info': {'experiment_id': '20', 'run_id': new_run_id, 'run_name': 'canonical-s20-run',
                         'start_time': 3000, 'end_time': 4000, 'status': 'FINISHED'},
                'data': {'tags': [{'key': 'research.project_id', 'value': 'AD-S20'},
                                  {'key': 'research.member_id', 'value': 'dengjixuan'}],
                         'params': [], 'metrics': [{'key': 'val_auc', 'value': 0.89}]},
            },
        }

        def fake_mlflow(reader, endpoint, fields, **kwargs):
            if endpoint == 'experiments/get-by-name':
                if reader.name not in experiments:
                    return None
                return {'experiment': {'experiment_id': experiments[reader.name], 'name': reader.name}}
            if endpoint == 'runs/search':
                return {'runs': [row for row in runs.values() if row['info']['experiment_id'] in fields['experiment_ids']]}
            if endpoint == 'runs/get':
                return {'run': runs[fields['run_id']]}
            if endpoint == 'metrics/get-history':
                return {'metrics': [{'key': fields['metric_key'], 'step': 1, 'timestamp': 100, 'value': 0.84}]}
            if endpoint == 'artifacts/list':
                return {'files': []}
            raise AssertionError(endpoint)

        with patch.object(mlflow_reader.Reader, 'request', fake_mlflow):
            # Publish notebooks: historical run under H-1 + new run under AD-S20
            auto_notebook.generate(self.cfg, {'id': 'H-1', 'name': '历史实验目录'},
                                   {'id': 'dengjixuan', 'name': '邓霁轩'}, run_id=old_run_id)
            auto_notebook.generate(self.cfg, {'id': 'AD-S20', 'name': 'S20语音认知筛查'},
                                   {'id': 'dengjixuan', 'name': '邓霁轩'}, run_id=new_run_id)

            # NOW simulate a human editing progress text in Feishu (framework revision changes!)
            updated_rows = _make_snapshot()['records']
            updated_rows[0]['fields']['已有实测与成熟度'] = 'AUC 0.89（人工在飞书刚改完一句进度）'
            self._install_snapshot(updated_rows, observed_at='2026-12-15T12:00:00+08:00')

            # 1. Disk observations stay mapped to AD-S20 (and queryable via both AD-S20 and old H-1)
            with sqlite3.connect(db_path) as db:
                self.assertEqual(mapping.root_projects(self.cfg, db)['root-h1'], ('AD-S20', 'dengjixuan'))
            self.assertEqual(observations.observations_page(self.cfg, 'AD-S20', 'dengjixuan')['total'], 1)
            self.assertEqual(observations.observations_page(self.cfg, 'H-1', 'dengjixuan')['total'], 1)

            # 2. Archived MLflow runs aggregate BOTH old H-1 and new AD-S20 under AD-S20 without duplication
            archived = run_archive.page(self.cfg, 'AD-S20', 0, 20)
            self.assertEqual(archived['total'], 2)
            self.assertEqual({row['run_id'] for row in archived['mlflow_runs']}, {old_run_id, new_run_id})
            # Querying via old alias H-1 also resolves cleanly to AD-S20
            archived_alias = run_archive.page(self.cfg, 'H-1', 0, 20)
            self.assertEqual(archived_alias['total'], 2)

            # 3. Live notebook endpoints aggregate BOTH runs, preserve reported_progress, and serve old run history!
            app = create_app(self.cfg_path)
            app.testing = True
            client = app.test_client()
            for query_pid in ('AD-S20', 'H-1'):
                resp = client.get(f'/api/notebooks/{query_pid}/dengjixuan')
                self.assertEqual(resp.status_code, 200)
                body = resp.get_json()
                self.assertEqual(body['project']['id'], 'AD-S20')
                self.assertEqual({row['id'] for row in body['runs']}, {old_run_id, new_run_id})
                self.assertEqual(body['observation_total'], 1)
                self.assertTrue(body['reported_progress']['items'])
            # Old run history & notebook export reachable through canonical AD-S20!
            hist = client.get(f'/api/notebooks/AD-S20/dengjixuan/runs/{old_run_id}/history?metric=val_auc')
            self.assertEqual(hist.status_code, 200)
            self.assertEqual(hist.get_json()['points'][0]['value'], 0.84)
            dl = client.get(f'/api/notebooks/AD-S20/dengjixuan/notebook.ipynb?run={old_run_id}')
            self.assertEqual(dl.status_code, 200)
            # Project context endpoint resolves old alias H-1 -> AD-S20 with both MLflow runs!
            ctx = client.get('/api/team/project-cards/H-1/context')
            self.assertEqual(ctx.status_code, 200)
            ctx_json = ctx.get_json()
            self.assertEqual(ctx_json['project']['id'], 'AD-S20')
            self.assertEqual(ctx_json['counts']['mlflow_runs'], 2)

            # Opening a legacy run through AD-S20 also cached a copy there.
            # Revoking its root must hide it immediately, even during an outage.
            index_url = '/api/notebooks/AD-S20/dengjixuan/notebook.ipynb'
            self.assertEqual(client.get(index_url).status_code, 200)
            with patch.object(mlflow_reader.Reader, 'request', side_effect=mlflow_reader.TrackingUnavailable()):
                cached = client.get(index_url)
                self.assertEqual(cached.headers.get('X-Notebook-Snapshot'), 'last-success')
                with sqlite3.connect(db_path) as db:
                    db.execute("UPDATE roots SET active=0 WHERE id='root-h1'")
                remaining = run_archive.page(self.cfg, 'AD-S20', 0, 20)
                self.assertEqual([run['run_id'] for run in remaining['mlflow_runs']], [new_run_id])
                self.assertEqual(client.get(index_url).status_code, 503)
                with sqlite3.connect(db_path) as db:
                    db.execute("UPDATE roots SET active=1 WHERE id='root-h1'")

            # 4. Now remove 邓霁轩 from AD-S20 in Feishu -> aggregation IMMEDIATELY stops!
            kicked_rows = _make_snapshot()['records']
            kicked_rows[0]['fields']['主力人员'] = ['陆梓健']
            self._install_snapshot(kicked_rows, observed_at='2026-12-15T13:00:00+08:00')
            with sqlite3.connect(db_path) as db:
                self.assertEqual(mapping.root_projects(self.cfg, db)['root-h1'], ('H-1', 'dengjixuan'))
            self.assertEqual(mapping.canonical_project(self.cfg, 'H-1'), 'H-1')
            self.assertEqual(mapping.public_view(self.cfg)['rows'][0]['status'], 'conflict')
            self.assertEqual(run_archive.page(self.cfg, 'AD-S20', 0, 20)['total'], 0)

    def test_period_reports_refresh_after_member_removal_keeps_conflict_and_preserves_other_discovered_roots(self):
        """Regression for Stage B 2D: removing a member from AD-S20 must mark ONLY AD-S20 roots as conflict,
        never cascade scan_missing/unavailable onto AD-S20 or unrelated AD-EXPLAIN discovered roots."""
        from datetime import date
        from research_weekly import project_discovery

        self._install_snapshot()
        db_path = observations._database(self.cfg)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(db_path) as db:
            observations._schema(db)
            db.execute(
                'INSERT INTO roots(id,node,project,member,path,active,status,observed) VALUES(?,?,?,?,?,1,?,?)',
                ('root-101-ads20', '101', 'AD-S20', 'dengjixuan', '/data/users/dengjixuan/ad_s20_infer',
                 'ok', '2026-12-15T02:00:00+00:00'),
            )
        eval_path = Path('/data/share/public/dengjixuan/ad_s20_eval_v2')
        explain_path = Path('/data/share/public/dengjixuan/exp_ad_explain_v2_trial')
        eval_cid = project_discovery.candidate_id('101', eval_path)
        explain_cid = project_discovery.candidate_id('101', explain_path)
        snap_path = self.root / 'activity-101.json'
        core.write_json(snap_path, {
            'schema_version': 1, 'node': '101', 'observed_at': '2026-12-15T02:00:00+00:00',
            'roots': [{'root_id': 'root-101-ads20', 'status': 'ok', 'linux_account': 'dengjixuan',
                       'linux_uid': 1001, 'days': {'2026-12-15': {'代码': 2}}}],
            'discovered': [
                {'path': str(eval_path), 'candidate_id': eval_cid, 'node': '101',
                 'account': 'dengjixuan', 'linux_uid': 1001, 'member_id': 'dengjixuan',
                 'basis': 'public_project', 'claimed_project_id': '', 'name': 'ad_s20_eval_v2',
                 'status': 'ok', 'days': {'2026-12-15': {'代码': 1}}},
                {'path': str(explain_path), 'candidate_id': explain_cid, 'node': '101',
                 'account': 'dengjixuan', 'linux_uid': 1001, 'member_id': 'dengjixuan',
                 'basis': 'public_project', 'claimed_project_id': '', 'name': 'exp_ad_explain_v2_trial',
                 'status': 'ok', 'days': {'2026-12-15': {'代码': 3}}},
            ],
        })
        today = date(2026, 12, 15)
        local_cfg = {**self.cfg, 'framework_sync': {**self.cfg['framework_sync'], 'enabled': False}}
        with patch.object(project_discovery, 'lab_accounts', return_value={'dengjixuan': 1001}):
            period_reports.refresh(local_cfg, {'101': snap_path}, today)
            # Confirm eval_cid -> AD-S20 and explain_cid -> AD-EXPLAIN
            mapping.decide(local_cfg, eval_cid, 'AD-S20',
                           expected_revision=mapping.read(local_cfg)['revision'], reviewer='hefeng')
            mapping.decide(local_cfg, explain_cid, 'AD-EXPLAIN',
                           expected_revision=mapping.read(local_cfg)['revision'], reviewer='hefeng')
            period_reports.refresh(local_cfg, {'101': snap_path}, today)
            before = {r['root_id']: r['status'] for r in mapping.public_view(local_cfg)['rows']}
            self.assertEqual(before, {'root-101-ads20': 'confirmed', eval_cid: 'confirmed', explain_cid: 'confirmed'})

            # Remove 邓霁轩 from AD-S20 ONLY (still a member of AD-EXPLAIN!)
            kicked = _make_snapshot()['records']
            kicked[0]['fields']['主力人员'] = ['陆梓健']
            self._install_snapshot(kicked, observed_at='2026-12-15T14:00:00+08:00')
            mapping.align_with_framework(local_cfg)
            period_reports.refresh(local_cfg, {'101': snap_path}, today)

            after = {r['root_id']: r for r in mapping.public_view(local_cfg)['rows']}
            self.assertEqual(after['root-101-ads20']['status'], 'conflict')
            self.assertEqual(after[eval_cid]['status'], 'conflict')
            # Unrelated AD-EXPLAIN root MUST stay confirmed (NOT dropped to unavailable)!
            self.assertEqual(after[explain_cid]['status'], 'confirmed')
            self.assertEqual(after[explain_cid]['project_id'], 'AD-EXPLAIN')


if __name__ == '__main__':
    unittest.main()
