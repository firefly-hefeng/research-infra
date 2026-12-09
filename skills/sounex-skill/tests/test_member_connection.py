"""Member installation, connection verification, and routing to the local client's rule handler."""
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import configure
import install


class ConnectionTests(unittest.TestCase):
    def test_only_verified_server_updates_its_client(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            release = root / "release"
            release.mkdir()
            (release / "bundle.zip").write_bytes(b"fixture")
            (release / "release.json").write_text(json.dumps(dict(version="test", sha256="a"*64, archive="bundle.zip")))
            old = {"transport": {"url": configure.LOOPBACK}, "enabled_tools": ["platform_overview"]}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(configure, "require_server", return_value="47"))
                stack.enter_context(patch.object(configure.shutil, "which", return_value="/bin/codex"))
                stack.enter_context(patch.object(configure, "codex_record", return_value=old))
                stack.enter_context(patch.object(configure, "setup_lock", return_value=contextlib.nullcontext()))
                stack.enter_context(patch.object(configure, "verify_connection", return_value={"tools": 15}))
                stack.enter_context(patch.object(configure, "package", return_value=(
                    {"SKILL.md": b"server skill"}, {"name": "sounex-skill","version":"test"}, [])))
                rules = stack.enter_context(patch.object(configure, "configure_rules", return_value={"state":"checked"}))
                add = stack.enter_context(patch.object(configure.subprocess, "run"))
                for client in ("codex", "generic"):
                    home = root / client
                    args = ["configure.py", "--local", "--release-dir", str(release), "--client", client,
                            "--skills-dir", str(home / "skills"), "--project-root", str(root)]
                    with self.subTest(client=client), patch.dict(os.environ, {"CODEX_HOME":str(home)}), \
                            patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()) as out:
                        configure.main()
                        record = json.loads(out.getvalue())
                        self.assertEqual(record["node"], "47")
                        self.assertEqual((Path(record["skill"])/"SKILL.md").read_bytes(), b"server skill")
                        self.assertEqual(rules.call_args.kwargs["project_root"], root)
                        self.assertEqual(record.get("codex_mcp") if client=="codex" else record["mcp"]["url"],
                                         "kept" if client=="codex" else configure.LOOPBACK)
                add.assert_not_called()

    def test_off_server_cli_rejects_all_routes_without_local_writes(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            env = dict(os.environ, HOME=raw, USERPROFILE=raw, CODEX_HOME=str(root/"codex"))
            for script, args in [
                ("configure.py", ["--host","lab101"]), ("configure.py", ["--url",configure.LOOPBACK]),
                ("configure.py", ["--local","--release-dir",raw,"--client","generic","--skills-dir",raw]),
                ("install.py", []), ("install.py", ["--archive", str(root/"absent.zip"), "--sha256","a"*64]),
            ]:
                with self.subTest(script=script, args=args):
                    # In CI on an actual server, emulate an unregistered hostname in a fresh process.
                    bootstrap = ("import runpy,socket,sys; socket.gethostname=lambda:'unknown-test-host';"
                                 "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')")
                    cmd = [sys.executable, "-B", "-c", bootstrap, str(Path(configure.__file__).parent/script), *args]
                    completed = subprocess.run(cmd, cwd=root, env=env, capture_output=True)
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertEqual(list(root.iterdir()), [])

    def test_bootstrap_allowlist_matches_released_machine_registry(self):
        registry = json.loads((Path(configure.__file__).parent/"sounex-skill/references/machines.json").read_bytes())
        expected = {host.casefold():n["node"] for n in registry["nodes"] for host in n["hostnames"]}
        self.assertEqual(install.SERVER_HOSTS, expected)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux node and system file ownership")
    def test_known_node_must_match_trusted_system_record(self):
        import stat
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "lab-mlflow.json"
            with patch.object(install, "SERVER_CONFIG", cfg):
                for hostname, node in install.SERVER_HOSTS.items():
                    cfg.write_text(json.dumps({"node":node,"tracking_uri":"http://127.0.0.1:5050"}))
                    with patch.object(install.socket, "gethostname", return_value=hostname), \
                            patch.object(install.os, "fstat", return_value=SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG|0o644)):
                        self.assertEqual(install.require_server(), node)
                        cfg.write_text(json.dumps({"node":"other","tracking_uri":"http://127.0.0.1:5050"}))
                        with self.assertRaises(ValueError): install.require_server()
                        cfg.unlink()
                        cfg.symlink_to("/dev/null")
                        with self.assertRaises(ValueError): install.require_server()
                        cfg.unlink()

    def read_project_status(self, record):
        machine = runpy.run_path(str(Path(configure.__file__).parent / "sounex-skill/scripts/machine.py"))
        def runner(*args, **kwargs):
            return subprocess.CompletedProcess(args, 0, json.dumps(record), "")
        return machine["project_status"]({"lab_mlflow":{"cli":"lab-mlflow"}}, Path.cwd(), runner=runner)

    def test_private_status_without_team_identifiers_is_observable(self):
        status = self.read_project_status({"scope":"private", "linux_account":"member", "linux_uid":1017,
                                           "node":"test", "team_notebook":False, "experiment_exists":True})
        self.assertEqual(status["scope"], "private")
        self.assertEqual(status["state"], "verified")
        self.assertNotIn("project", status)
        self.assertFalse(status["team_notebook"])
        self.assertEqual(self.read_project_status({"scope":"private"})["state"], "unavailable")

    def test_team_status_supports_current_and_earlier_wrappers(self):
        record = {"project":"team-id","member":"member-id","checkout":"/team/test","automatic":True}
        for extra in ({}, {"scope":"team"}):
            result = self.read_project_status({**record, **extra})
            self.assertEqual((result["state"],result["scope"],result["project"]), ("verified","team","team-id"))
        self.assertEqual(self.read_project_status({**record,"scope":"unrecognized"})["state"], "unavailable")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux server member bin")
    def test_nonlogin_codex_is_owned_by_the_effective_member(self):
        import pwd
        from types import SimpleNamespace
        uid = os.getuid() or 65117
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            home = base/"member"
            bindir = home/".local/bin"
            bindir.mkdir(parents=True)
            binary = home/"tool"
            binary.write_text("#!/bin/sh\\nexit 0\\n")
            binary.chmod(0o700)
            launcher = bindir/"codex"
            launcher.symlink_to(binary)
            if os.getuid() == 0:
                for f in (home, home/".local", bindir, binary, launcher):
                    os.chown(f, uid, os.getgid(), follow_symlinks=False)
            user = SimpleNamespace(pw_uid=uid, pw_gid=os.getgid(), pw_dir=str(home), pw_name="fixture")
            with patch.object(configure.shutil, "which",return_value=None), \
                    patch.object(pwd,"getpwuid",return_value=user), \
                    patch.object(os,"getuid", return_value=uid), patch.object(os,"geteuid",return_value=uid), \
                    patch.dict(os.environ, {"HOME":str(base/"unrelated")}):
                self.assertEqual(configure.find_codex(), str(launcher))
                with patch.object(os,"geteuid",return_value=uid+1):
                    self.assertIsNone(configure.find_codex())
                binary.chmod(0o600)
                self.assertIsNone(configure.find_codex())
                binary.chmod(0o777)
                self.assertIsNone(configure.find_codex())
                other = base/"other"
                other.write_text("unrelated")
                other.chmod(0o755)
                launcher.unlink()
                launcher.symlink_to(other)
                self.assertIsNone(configure.find_codex())

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux VS Code Remote extension')
    def test_scoped_vscode_launcher_without_path_or_local_bin(self):
        import pwd,platform
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as raw:
            h=Path(raw)/'member';e=h/'.vscode-server/extensions';uid=os.getuid() or 65117
            def binary(name):
                p=e/name/'bin/linux-x86_64/codex';p.parent.mkdir(parents=True);p.write_text('fixture');p.chmod(0o755);return p
            old=binary('openai.chatgpt-26.2.9-linux-x64');new=binary('openai.chatgpt-26.10.1-linux-x64')
            ignored=binary('thirdparty.chatgpt-99.1.0-linux-x64')
            alien=binary('openai.chatgpt-99.1.1-linux-arm64')
            user=SimpleNamespace(pw_dir=str(h),pw_uid=uid,pw_gid=os.getgid(),pw_name='fixture')
            with patch.object(configure.shutil,'which',return_value=None), patch.object(pwd,'getpwuid',return_value=user), \
                 patch.object(os,'getuid',return_value=uid),patch.object(os,'geteuid',return_value=uid), \
                 patch.object(platform,'machine',return_value='x86_64'):
                self.assertEqual(configure.find_codex(),str(new))
                new.parent.chmod(0o777)
                self.assertEqual(configure.find_codex(),str(old))
                old.unlink();old.symlink_to(ignored)
                self.assertIsNone(configure.find_codex())

    def test_success_requires_native_codex_readback(self):
        configure.check_existing(None)
        with self.assertRaisesRegex(ValueError,"未读回"):
            configure.check_existing(None,required=True)
        with self.assertRaises(ValueError):
            configure.check_existing({"enabled":False},required=True)

    def test_cannot_run_cached_helper_when_local_receipt_disagrees_with_release(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = Path(raw)/'skills'/'sounex-skill'
            contents = {'SKILL.md':b'fixture', 'scripts/agent_rules.py':b'# released'}
            configure.install_skill(contents, 'a'*64, dest)
            helper = dest/'scripts/agent_rules.py'
            helper.write_bytes(b'# different')
            receipt = dest/'.sounex-install.json'
            changed = json.loads(receipt.read_bytes())
            changed['files']['scripts/agent_rules.py'] = hashlib.sha256(helper.read_bytes()).hexdigest()
            receipt.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError,'发行包'):
                configure.install_skill(contents, 'a'*64, dest)
            self.assertEqual(helper.read_bytes(), b'# different')

    def test_authorized_http_verifies_session_and_live_read(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = message["method"]
                requests.append((method,self.path,self.headers.get("Authorization"),self.headers.get("Mcp-Session-Id")))
                if method == "notifications/initialized":
                    self.send_response(202)
                    self.end_headers()
                    return
                result = {"initialize":{"protocolVersion":"2025-03-26"},
                          "tools/list":{"tools":[{"name":v} for v in ("platform_overview","asset_catalog","project_context","member_reports")]},
                          "tools/call":{"structuredContent":{"status":"ok","data":{"counts":{"bench":2}}}}}[method]
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Mcp-Session-Id","fixture-session")
                self.end_headers()
                self.wfile.write(json.dumps({"jsonrpc":"2.0","id":message["id"],"result":result}).encode())

            def log_message(self,*args): pass

        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with patch.object(configure, "LOOPBACK", f"http://127.0.0.1:{server.server_port}/mcp"):
                got=configure.verify_connection()
            self.assertEqual(got["overview"],{"bench":2})
            self.assertEqual([r[0] for r in requests],["initialize","notifications/initialized","tools/list","tools/call"])
            self.assertTrue(all(r[1:3] == ("/mcp",None) for r in requests))
            self.assertTrue(all(r[3] == "fixture-session" for r in requests[1:]))
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

    def test_scoped_service_probes_preserve_user_deny_and_validate_sample(self):
        def verify(policy,shape=True):
            calls=[]
            def send(msg):
                method=msg['method']
                if method=='notifications/initialized':return
                if method=='initialize':data={'protocolVersion':'2025-03-26'}
                elif method=='tools/list':data={'tools':[{'name':name} for name in configure.MEMBER_TOOLS]}
                else:
                    name=msg['params']['name'];calls.append(name)
                    payload=({'counts':{'bench':1}} if name=='platform_overview' else
                             {'coverage':{k:{'items':[{'id':'registered-test'}] if k=='bench' else []}
                                          for k in ('dataset','model','bench','project')}} if name=='research_brief' else
                             {'items':[{'id':'registered-test' if shape else 'unrelated','status':'ok',
                                        'sections':{'locations':{'status':'empty','items':[]}}}]})
                    data={'structuredContent':{'status':'ok','data':payload}}
                return {'id':msg['id'],'result':data}
            with patch.object(configure,'http_messages',return_value=send):return configure.verify_connection(policy),calls
        got,calls=verify({});self.assertEqual(calls,['platform_overview','research_brief','evidence_bundle'])
        self.assertEqual(got['probes']['evidence_bundle'],'ok')
        got,calls=verify({'disabled_tools':['evidence_bundle']});self.assertNotIn('evidence_bundle',calls)
        self.assertNotIn('evidence_bundle',got['probes'])
        self.assertEqual(verify({},False)[0]['probes']['evidence_bundle'],'failed')
        got,calls=verify({'enabled_tools':['platform_overview']});self.assertEqual(calls,['platform_overview'])

    def test_joint_release_needs_only_its_declared_base_and_preserves_parallel_edits(self):
        import compose_evidence_release as composed
        ancestor=b'alpha\nmiddle\nomega\n'
        active=ancestor.replace(b'alpha',b'active')
        ours=ancestor.replace(b'omega',b'evidence')
        self.assertEqual(composed.merge(ancestor,ours,active),b'active\nmiddle\nevidence\n')
        with self.assertRaisesRegex(ValueError,'Overlapping'):
            composed.merge(ancestor,ancestor.replace(b'alpha',b'evidence'),active)
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)/'different.zip';base.write_bytes(b'wrong base')
            with self.assertRaisesRegex(ValueError,'approved'):
                composed.build(base,Path(td)/'output.zip','0'*40)
            self.assertFalse((Path(td)/'output.zip').exists())

    def test_readiness_distinguishes_service_client_file_and_model(self):
        tools=set(configure.MEMBER_TOOLS);probes=dict(platform_overview='ok',research_brief='ok',evidence_bundle='ok')
        def report(policy,**kw):return configure.capability_report(tools,policy,probes,**kw)
        self.assertEqual(report({})['status'],'ready')
        blocked=report({'enabled_tools':['platform_overview'],'disabled_tools':['evidence_bundle']})
        self.assertEqual(blocked['status'],'degraded')
        self.assertFalse(blocked['tools']['evidence_bundle']['client_allowed'])
        self.assertTrue(blocked['tools']['evidence_bundle']['server_advertised'])
        self.assertEqual(blocked['model_connectivity'],'not_tested')
        self.assertEqual(report(None,registered=False)['status'],'client_unverified')
        self.assertEqual(configure.capability_report(tools,{},dict(probes,evidence_bundle='no_sample'))['status'],'degraded')

    def test_endpoint_and_tool_policy_are_preserved(self):
        old={"enabled":True,"transport":{"url":configure.LOOPBACK}}
        configure.check_existing(old)
        for changed in ({"enabled":False},{"enabled_tools":[]},{"disabled_tools":["platform_overview"]},
                        {"transport":{"url":"https://elsewhere.invalid/mcp"}},
                        {"transport":{"url":configure.LOOPBACK,"bearer_token_env_var":"MEMBER_TOKEN"}}):
            with self.assertRaises(ValueError):
                configure.check_existing({**old,**changed})

    def test_installed_skill_preserves_edits_and_retires_only_intact_old_product(self):
        with tempfile.TemporaryDirectory() as t:
            skills=Path(t)/"skills"
            old=skills/"sonics-skill"
            content={"SKILL.md":b"# previous skill","manifest.json":b'{"name":"sonics-skill"}'}
            configure.install_skill(content, "a"*64,old)
            old.joinpath("SKILL.md").write_bytes(b"personal edit")
            self.assertEqual(configure.retire_old_skills(skills)["sonics-skill"],"personal_changes_preserved")
            with self.assertRaises(ValueError):
                configure.install_skill(content,"a"*64,old)
            old.joinpath("SKILL.md").write_bytes(content["SKILL.md"])
            archived=Path(configure.retire_old_skills(skills)["sonics-skill"])
            self.assertFalse(old.exists())
            self.assertTrue(archived.is_dir())
            self.assertTrue(archived.is_relative_to(skills.parent/".sounex-prior-skills"))
            self.assertEqual(archived.joinpath("SKILL.md").read_bytes(),content["SKILL.md"])
            self.assertEqual(configure.retire_old_skills(skills),{})
            typo=skills/"soincs-skill"
            configure.install_skill({**content,"manifest.json":b'{"name":"soincs-skill"}'},"b"*64,typo)
            self.assertTrue(Path(configure.retire_old_skills(skills)["soincs-skill"]).is_dir())
            typo.mkdir()
            (typo/"note.txt").write_text("member-owned")
            self.assertEqual(configure.retire_old_skills(skills)["soincs-skill"],"existing_link_or_personal_skill_preserved")

    def test_managed_current_link_is_verified_without_replacement(self):
        with tempfile.TemporaryDirectory() as t:
            home=Path(t);shared=home/"share";current=shared/"current";current.mkdir(parents=True)
            files={"SKILL.md":b"immutable published skill"}
            (current/"SKILL.md").write_bytes(files["SKILL.md"])
            link=home/"skills"/"sounex-skill";link.parent.mkdir()
            try: link.symlink_to(current,target_is_directory=True)
            except OSError as e: self.skipTest(str(e))
            with patch.object(configure,"SHARE",str(shared)):
                configure.install_skill(files,hashlib.sha256(files["SKILL.md"]).hexdigest(),link)
                self.assertTrue(link.is_symlink())
                (current/"SKILL.md").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    configure.install_skill(files,"a"*64,link)


if __name__ == "__main__":
    unittest.main()
