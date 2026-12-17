"""Local package portability and receipt rejection checks; no business services."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('workflow_bundle', ROOT / 'scripts/bundle.py')
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class PortablePackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.work.cleanup)
        cls.archive = Path(cls.work.name) / 'workflow.zip'
        bundle.build(cls.archive)

    def extract(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        with zipfile.ZipFile(self.archive) as archive:
            archive.extractall(work.name)
        return (Path(work.name) / 'sounex-skill').resolve()

    def test_ordinary_research_guidance_is_discoverable_in_fresh_sessions(self):
        root=self.extract()
        entry=(root/'SKILL.md').read_text('utf-8')
        self.assertIn('普通科研目标',entry.split('---',2)[1])
        ui=(root/'agents/openai.yaml').read_text('utf-8')
        self.assertIn('allow_implicit_invocation: true',ui)
        self.assertNotIn('default_prompt: "配置',ui)
        for scope in ('global','project'):
            with self.subTest(scope=scope):
                guide=(root/'assets'/('agents-'+scope+'.md')).read_text('utf-8')
                for evidence in ('research_brief','lab-mlflow','Run','私有'):
                    self.assertIn(evidence,guide)
        global_guide=(root/'assets/agents-global.md').read_text('utf-8')
        for marker in ('/data/share/README.md','/data/share/datasets','/data/share/models','/data/share/bench','/data/share/public'):
            self.assertIn(marker,global_guide)
        self.assertIn('非科研',entry)
        self.assertIn('仅咨询',entry)
        self.assertIn('同一个 MLflow Run',entry)
        self.assertIn('detail.arguments',(root/'references/platform.md').read_text('utf-8'))
        history=json.loads((root/'references/managed-rule-history.json').read_bytes())
        self.assertEqual(set(history['sha256']),{'global','project'})

    def test_published_member_examples_work_without_naming_tools(self):
        root = self.extract()
        policy = root/'references/member-policy.md'
        manifest = json.loads((ROOT/'manifest.json').read_bytes())
        self.assertEqual(policy.read_bytes(), (ROOT.parents[1]/manifest['policy_source']).read_bytes())
        for name, minimum in [('member-policy.md',2),('upload-standard.md',1),('training-code-standard.md',1)]:
            text = (root/'references'/name).read_text('utf-8')
            prompts = [line[2:] for line in text.splitlines()
                       if line.startswith('> ') and not line.startswith('> 配置 data/share/tools/')]
            self.assertGreaterEqual(len(prompts), minimum, name)
            for prompt in prompts:
                self.assertNotRegex(prompt.lower(), r'sounex|\bmcp\b|\bmlflow\b')
        self.assertIn('> 配置 data/share/tools/sounex-skill',policy.read_text('utf-8'))
        # Only inspect member requests. Operator commands and internal routing legitimately name tools.
        import re
        for path in root.rglob('*.md'):
            text=path.read_text('utf-8')
            for line in text.splitlines():
                for quoted in re.findall('[“「]([^”」]+)[”」]',line):
                    self.assertNotRegex(quoted.lower(),r'^(请)?(依照|依據|根据|按照|使用|调用)\s*(sounex[- ]?skill|mcp|mlflow)')

    def test_cli_works_outside_source_repository(self):
        root = self.extract()
        for command in ['context', 'validate']:
            result = subprocess.run([sys.executable, str(root / 'scripts/bundle.py'), command],
                                    cwd=root.parent, check=True, capture_output=True, text=True)
            value = json.loads(result.stdout)
            self.assertEqual(value['mode'], 'bundle')
            if command == 'context':
                for key in ['policy', 'ingestion_protocol', 'lab_mlflow', 'paper_curator', 'training_access']:
                    self.assertTrue(Path(value[key]).is_file())
                    self.assertTrue(Path(value[key]).is_relative_to(root))
                self.assertEqual(set(value['stages']), {stage['id'] for stage in bundle.read(ROOT / 'manifest.json')['stages']})

    @unittest.skipIf(sys.version_info < (3, 10), 'Resource maintenance requires Python 3.10+')
    def test_card_and_reconcile_commands_work_without_source_repo(self):
        root = self.extract()
        script = root / 'scripts/resource_maintenance.py'
        for command in ('cards', 'reconcile', 'workflow'):
            subprocess.run([sys.executable, str(script), command, '--help'], cwd=root.parent,
                           check=True, capture_output=True, text=True)
        config = root / 'assets/resource-reconciliation.example.json'
        self.assertFalse(json.loads(config.read_text())['enabled'])
        result = subprocess.run([sys.executable, str(script), 'reconcile', 'run', '--config', str(config)],
                                cwd=root.parent, check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout)['status'], 'disabled')
        workflow_config = root / 'assets/resource-card-workflow.example.json'
        result = subprocess.run([sys.executable, str(script), 'workflow', 'run', '--config', str(workflow_config)],
                                cwd=root.parent, check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout)['status'], 'disabled')
        self.assertTrue((root / 'dependencies/resource-maintenance/resource_model_api.py').is_file())
        self.assertTrue((root / 'references/resource-card-review.md').is_file())

    def test_policy_and_original_dependencies_are_unchanged(self):
        root = self.extract()
        source, packaged = bundle.context(), bundle.context(root)
        self.assertEqual(Path(source['policy']).read_bytes(), Path(packaged['policy']).read_bytes())
        self.assertEqual(Path(source['ingestion_protocol']).read_bytes(), Path(packaged['ingestion_protocol']).read_bytes())
        for key in ['lab_mlflow', 'paper_curator']:
            src, dst = Path(source[key]).parent, Path(packaged[key]).parent
            source_files = {p.relative_to(src): p.read_bytes() for p in bundle.files_in(src)}
            if key == 'lab_mlflow':
                source_files[Path('scripts/team_access.py')] = Path(source['training_access']).read_bytes()
                source_files[Path('scripts/tracking.py')] = Path(source['training_tracker']).read_bytes()
            target_files = {p.relative_to(dst): p.read_bytes() for p in bundle.files_in(dst)}
            self.assertEqual(source_files, target_files)
        guide = Path(packaged['ingestion_protocol'])
        for library in ('datasets', 'models', 'bench'):
            relative = f'intake/{library}.md'
            self.assertIn('](' + relative + ')', guide.read_text(encoding='utf-8'))
            self.assertEqual((guide.parent / relative).read_bytes(),
                             (Path(source['ingestion_protocol']).parent / relative).read_bytes())
        self.assertFalse((root / 'references/templates/incoming-submission.schema.json').exists())

    def test_tampering_missing_and_extra_files_are_rejected(self):
        for change in ['tamper', 'missing', 'extra']:
            with self.subTest(change=change):
                root = self.extract()
                path = root / 'dependencies/lab-mlflow/SKILL.md'
                if change == 'tamper':
                    path.write_text(path.read_text() + '\nUnexpected edit\n')
                elif change == 'missing':
                    path.unlink()
                else:
                    (root / 'unrecorded.txt').write_text('unrecorded')
                with self.assertRaises((ValueError, OSError)):
                    bundle.validate(root)

    def test_existing_output_is_never_overwritten(self):
        before = self.archive.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already exists'):
            bundle.build(self.archive)
        self.assertEqual(self.archive.read_bytes(), before)

    def test_bundle_cannot_be_rebuilt_as_source(self):
        root = self.extract()
        with self.assertRaisesRegex(ValueError, 'source repository'):
            bundle.build(root.parent / 'second.zip', root)

    def test_package_path_traversal_and_symlinks_are_rejected(self):
        root = self.extract()
        for name in ['../outside', '/tmp/outside']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                bundle.inside(root, name)
        (root / 'linked').symlink_to(root / 'references', target_is_directory=True)
        with self.assertRaises(ValueError):
            bundle.inside(root, 'linked/execution.md')
        with self.assertRaises(ValueError):
            list(bundle.files_in(root))


class ConfigurationAndReceiptTests(unittest.TestCase):
    def config(self):
        value = bundle.read(ROOT / 'assets/project-config.example.json')
        value.update(project_root='/tmp/workflow-fixture', project_id='fixture-project',
                     member_id='fixture-member', linux_user='fixture-user', node='fixture-node')
        return value

    def receipt(self):
        value = bundle.read(ROOT / 'assets/receipt.example.json')
        value.update(project_id='fixture-project', member_id='fixture-member',
                     observed_at='2026-12-04T10:00:00+08:00', status='complete',
                     scope=['fixture code review'],
                     evidence=[dict(check='fixture test', reference='fixture-only:result', result='pass')])
        return value

    def test_unfilled_templates_are_not_accepted(self):
        with self.assertRaises(ValueError):
            bundle.check_config(bundle.read(ROOT / 'assets/project-config.example.json'))
        with self.assertRaises(ValueError):
            bundle.check_receipt(bundle.read(ROOT / 'assets/receipt.example.json'))

    def test_basic_configuration_does_not_imply_training_readiness(self):
        value = self.config()
        self.assertEqual(bundle.check_config(value)['validation'], 'structure_only')
        with self.assertRaises(ValueError):
            bundle.check_config(value, training=True)
        value['checkpoint_policy'].update(save_trigger='each fixture epoch', max_count=2,
            roles=['latest', 'best'], recovery_requirements='fixture complete optimizer state',
            retention_and_review='fixture owner reviews after run')
        self.assertTrue(bundle.check_config(value, training=True)['valid'])
        for bad in [0, -1, True, 1.5]:
            value['checkpoint_policy']['max_total_bytes'] = bad
            with self.subTest(budget=bad), self.assertRaises(ValueError):
                bundle.check_config(value, training=True)

    def test_member_does_not_need_a_manual_disk_review(self):
        value = self.config()
        for key in ('review_exception', 'review_interval_days', 'large_file_threshold_mib'):
            value.pop(key, None)
        self.assertTrue(bundle.check_config(value)['valid'])

    def test_receipt_reports_only_structure_validation(self):
        self.assertEqual(bundle.check_receipt(self.receipt())['validation'], 'structure_only')

    def test_complete_rejects_failed_unchecked_or_absent_evidence(self):
        for evidence in [[], [dict(check='test', reference='fixture', result='fail')],
                         [dict(check='test', reference='fixture', result='not_checked')]]:
            value = self.receipt()
            value['evidence'] = evidence
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                bundle.check_receipt(value)

    def test_blocking_findings_require_incomplete_status_and_owner(self):
        value = self.receipt()
        value['findings'] = [dict(severity='blocking', description='Fixture missing evidence',
                                  owner='fixture-member', review_date='2026-12-07')]
        with self.assertRaises(ValueError):
            bundle.check_receipt(value)
        value['status'] = 'blocked'
        with self.assertRaises(ValueError):
            bundle.check_receipt(value)
        value['next_owner'] = 'fixture-member'
        self.assertTrue(bundle.check_receipt(value)['valid'])

    def test_unknown_stage_version_and_naive_time_are_rejected(self):
        for key, bad in [('stage', 'unknown'), ('policy_revision', 'old'),
                         ('observed_at', '2026-12-04T10:00:00'), ('scope', [])]:
            value = self.receipt()
            value[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                bundle.check_receipt(value)

    def test_ambiguous_or_nonobject_json_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.json'
            for raw in ['{"schema_version":1,"schema_version":2}', '{"value":NaN}', '[]']:
                path.write_text(raw)
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    bundle.read(path)


if __name__ == '__main__':
    unittest.main()
