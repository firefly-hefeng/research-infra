"""Documented access must match optional catalog auth; snapshots never imply live access."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

from server import agent_manifest, openapi_document

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('agent_reader',ROOT/'tools/agent_client.py')
client=importlib.util.module_from_spec(spec);spec.loader.exec_module(client)

class AgentAccessTests(unittest.TestCase):
    def test_manifest_matches_loopback_mcp_contract_and_optional_backend_auth(self):
        contract=json.loads((ROOT/'docs/agent-contract.json').read_text(encoding='utf-8'))
        for enabled in (False,True):
            manifest=agent_manifest(enabled)
            self.assertEqual(manifest['version'],'1.5')
            self.assertEqual(manifest['authentication']['catalog_token_enabled'],enabled)
            self.assertFalse(manifest['authentication']['self_service_agent_tokens'])
            self.assertIn('Feishu',manifest['authentication']['public_platform'])
            self.assertIn('not an MCP credential',manifest['authentication']['backend_bearer'])
            self.assertIn('signed-in browser',manifest['authentication']['browser'])
            self.assertIn('offline',manifest['authentication']['browser'])
            self.assertEqual(manifest['documentation']['start'],'/docs/agent-guide.md')
            self.assertEqual(manifest['documentation']['platform_mcp'],'/docs/platform-mcp.md')
            self.assertEqual(manifest['modules']['papers'],'/papers/api/export')
            self.assertEqual(manifest['mcp'],contract['mcp'])
            self.assertEqual(bool(openapi_document(enabled)['security']),enabled)
            serialized=json.dumps(manifest).lower()
            self.assertNotIn('oauth',serialized)
            self.assertNotIn('stdio',serialized)
        mcp=contract['mcp']
        self.assertEqual(set(mcp),{'url','bind','authentication','transport','tools','read_only','boundary','guide'})
        self.assertEqual(mcp['url'],'http://127.0.0.1:8772/mcp')
        self.assertEqual(mcp['bind'],'127.0.0.1:8772')
        self.assertEqual(mcp['transport'],'streamable_http')
        self.assertEqual(mcp['guide'],'/docs/platform-mcp.md')
        from tools.platform_mcp import TOOL_NAMES
        self.assertEqual(set(mcp['tools']),TOOL_NAMES)
        self.assertIn('research_brief',mcp['tools'])
        self.assertIn('evidence_bundle',mcp['tools'])
        self.assertTrue(mcp['read_only'])
        self.assertNotIn('mcp_oauth_bearer',contract['access'])
        self.assertEqual(openapi_document()['externalDocs']['url'],'/docs/agent-guide.md')

    def test_offline_snapshot_keeps_failed_sources_and_never_connects(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'context.json'
            value={'schema_version':'1.0','mode':'offline_snapshot','generated_at':'2026-11-15T00:00:00Z',
                   'sources':{'one':{'url':'/api/platform/library','status':'ok','data':{'items':[{'id':'stable-id'}]}},
                              'two':{'url':'/progress/api/progress-digest','status':'failed','error_code':'503'}}}
            path.write_text(json.dumps(value),encoding='utf-8')
            output,error=io.StringIO(),io.StringIO()
            with contextlib.redirect_stdout(output),contextlib.redirect_stderr(error):
                self.assertEqual(client.main(['--snapshot',str(path),'library']),0)
            self.assertEqual(json.loads(output.getvalue())['items'][0]['id'],'stable-id')
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(error):
                self.assertEqual(client.main(['--snapshot',str(path),'progress']),1)
            self.assertIn('not an empty result',error.getvalue())
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(client.main(['--snapshot',str(path),'context']),0)

    def test_client_rejects_credentials_in_url_and_reports_login_without_following(self):
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(client.main(['--base-url','https://name:secret@example.invalid','library']),1)
        self.assertNotIn('secret',error.getvalue())
        self.assertIsNone(client.NoRedirect().redirect_request(None,None,302,'login',{},'https://example.invalid'))

    def test_fixed_snapshot_sources_match_contract(self):
        contract=json.loads((ROOT/'docs/agent-contract.json').read_text(encoding='utf-8'))
        self.assertFalse(contract['access']['personal_agent_token_self_service'])
        self.assertTrue(all(x['method']=='GET' for x in contract['reads']))
        self.assertEqual(len({x['url'] for x in contract['reads']}),11)
        expected={x['snapshot_key']:x['url'] for x in contract['reads']}
        expected.update(guide='/docs/agent-guide.md',contract='/docs/agent-contract.json')
        self.assertEqual(len(expected),13)
        script=(ROOT/'static/agent-context.js').read_text(encoding='utf-8')
        exported=dict(re.findall(r'\{ name: "([^"]+)", label: "[^"]+", url: "([^"]+)"(?:, text: true)? \}',script))
        self.assertEqual(exported,expected)
        self.assertIn('paper_shared_notes',contract['snapshot']['contains'])
        for name in ('agent-guide.md','agent-status.md','agent-maintenance.md','platform-mcp.md'):
            self.assertTrue((ROOT/'docs'/name).is_file())

    def test_ledger_service_requires_queue_but_not_optional_reconciliation_directory(self):
        service=(ROOT/'deploy/research-asset-ledger.service').read_text(encoding='utf-8')
        paths=next(line.split('=',1)[1].split() for line in service.splitlines() if line.startswith('ReadWritePaths='))
        self.assertIn('/var/lib/research-data-center/state/asset-ledger',paths)
        self.assertIn('-/var/lib/research-data-center/state/resource-reconciliation',paths)

    @unittest.skipUnless(Path('/usr/bin/findmnt').is_file(), 'Linux mount checks')
    def test_snapshot_and_ledger_services_require_both_expected_mounts(self):
        # Exercise the actual preflight commands against an isolated fstab, never host disks.
        hot = 'server:/assets /data/share nfs4 defaults 0 0\n'
        cold = 'bucket /data/share_cold fuse.ossfs defaults 0 0\n'
        with tempfile.TemporaryDirectory() as folder:
            table = Path(folder) / 'fstab'
            for name in ('research-shared-assets', 'research-asset-ledger'):
                unit = (ROOT / 'deploy' / (name + '.service')).read_text(encoding='utf-8').splitlines()
                self.assertIn('AssertPathIsMountPoint=/data/share', unit)
                self.assertIn('AssertPathIsMountPoint=/data/share_cold', unit)
                self.assertTrue(any(line.startswith('RequiresMountsFor=') and '/data/share_cold' in line.split()
                                    for line in unit))
                guards = [shlex.split(line.split('=', 1)[1]) for line in unit
                          if line.startswith('ExecStartPre=/usr/bin/findmnt ')]
                self.assertEqual(len(guards), 2)
                for mounts, allowed in ((hot + cold, True), (hot.replace('nfs4', 'nfs') + cold, True),
                                        (hot, False), (cold, False), (hot + cold.replace('fuse.ossfs', 'ext4'), False),
                                        (hot.replace('nfs4', 'ext4') + cold, False)):
                    with self.subTest(service=name, mounts=mounts):
                        table.write_text(mounts, encoding='utf-8')
                        self.assertEqual(all(subprocess.run([*cmd, '--fstab', '--tab-file', str(table)],
                                                            capture_output=True, timeout=5).returncode == 0
                                             for cmd in guards), allowed)

    def test_loopback_service_uses_three_upstreams_without_oauth_state(self):
        service=(ROOT/'deploy/research-progress-mcp.service').read_text(encoding='utf-8')
        self.assertIn('tools/platform_mcp_http.py',service)
        for origin in ('http://127.0.0.1:8765','http://127.0.0.1:8766','http://127.0.0.1:4186'):
            self.assertIn(origin,service)
        self.assertNotIn('oauth',service.lower())
        self.assertNotIn('StateDirectory',service)
