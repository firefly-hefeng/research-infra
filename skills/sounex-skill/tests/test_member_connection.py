"""The member installer only changes the selected connection and ordinary managed skills."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import configure


class ConnectionTests(unittest.TestCase):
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
            with patch.dict(os.environ, {"SOUNEX_TEST_BEARER":"fixture-value"}):
                got=configure.verify_connection(url=f"http://127.0.0.1:{server.server_port}/mcp",token_name="SOUNEX_TEST_BEARER")
            self.assertEqual(got["overview"],{"bench":2})
            self.assertEqual([r[0] for r in requests],["initialize","notifications/initialized","tools/list","tools/call"])
            self.assertTrue(all(r[1:3] == ("/mcp","Bearer fixture-value") for r in requests))
            self.assertTrue(all(r[3] == "fixture-session" for r in requests[1:]))
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

    def test_endpoint_and_tool_policy_are_preserved(self):
        for url in ("http://example.invalid/mcp","https://user:token@example.invalid/mcp","https://example.invalid/mcp?token=value"):
            with self.assertRaises(ValueError):
                configure.http_target(url)
        old={"enabled":True,"transport":{"url":"https://example.invalid/mcp"}}
        with self.assertRaises(ValueError):
            configure.check_existing(old,None,"https://elsewhere.invalid/mcp",None)
        for changed in ({"enabled":False},{"enabled_tools":[]},{"disabled_tools":["platform_overview"]}):
            with self.assertRaises(ValueError):
                configure.check_existing({**old,**changed},None,"https://example.invalid/mcp",None)

    def test_login_helper_settings_are_an_explicit_allowlist(self):
        env={"SSH_ASKPASS":"/member/helper","SSH_ASKPASS_REQUIRE":"force","DISPLAY":":0","OTHER_SECRET":"keep"}
        with patch.dict(os.environ,env,clear=True):
            self.assertEqual(configure.auth_options(False),{})
            self.assertEqual(set(configure.auth_options(True)),set(configure.ASKPASS))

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
