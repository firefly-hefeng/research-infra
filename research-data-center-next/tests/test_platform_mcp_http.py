import asyncio
import importlib.util
import json
import threading
import time
import unittest

try:
    from test_platform_mcp import EXPERIMENT, PAPER, SyntheticSource
except ImportError:
    from tests.test_platform_mcp import EXPERIMENT, PAPER, SyntheticSource

from tools.platform_mcp import TOOL_NAMES


HAS_SDK = importlib.util.find_spec("mcp") is not None
HAS_UVICORN = importlib.util.find_spec("uvicorn") is not None
CALLS = {
    "evidence_bundle": {"kind":"asset", "ids":["reg-a"]},
    "research_brief": {"query": "unit"},
    "platform_overview": {}, "asset_catalog": {"kind": "bench"}, "project_context": {"project_id": "AD-S20"},
    "member_reports": {"week": "2026-W50"}, "literature_digest": {},
    "team_progress": {},
    "member_progress": {},
    "direction_progress": {},
    "direction_methods": {},
    "data_storage": {"registry_id": "reg-a"},
    "compute_resources": {"view": "reports", "kind": "week", "start": "2026-11-09"},
    "workspace_documents": {"document_id": "guide"},
    "paper_catalog": {"paper_id": PAPER},
    "paper_graph": {"paper_id": PAPER},
    "research_experiments": {"experiment_id": EXPERIMENT},
}


async def exercise_official_client(test, url, http_client=None):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url, http_client=http_client) as (rx, tx, _):
        async with ClientSession(rx, tx) as client:
            hello = await client.initialize()
            test.assertEqual(hello.serverInfo.name, "research-platform")
            tools = (await client.list_tools()).tools
            test.assertEqual({tool.name for tool in tools}, TOOL_NAMES)
            test.assertEqual(len(tools), 17)
            for tool in tools:
                test.assertTrue(tool.annotations.readOnlyHint)
                test.assertFalse(tool.annotations.destructiveHint)
                test.assertTrue(tool.annotations.idempotentHint)
                test.assertFalse(tool.annotations.openWorldHint)
                result = await client.call_tool(tool.name, CALLS[tool.name])
                test.assertFalse(result.isError, result.content)
                payload = result.structuredContent
                test.assertEqual(payload["schema_version"], "1.0")
                test.assertEqual(payload["mode"], "server_loopback")
                test.assertIn(payload["status"], {"ok", "partial"})
                test.assertIsInstance(payload["reads"], list)
                test.assertEqual(json.loads(result.content[0].text), payload)
            invalid = await client.call_tool("paper_catalog", {"limit": 0})
            test.assertTrue(invalid.isError)


@unittest.skipUnless(HAS_SDK, "安装 tools/requirements-platform-mcp.txt 后运行")
class PlatformMcpAsgiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import httpx
        from tools.platform_mcp_http import build_app

        self.app = build_app(SyntheticSource())
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:8772",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_no_credential_initialize_all_ten_tools_and_annotations(self):
        async with self.app.router.lifespan_context(self.app):
            await exercise_official_client(self, "http://127.0.0.1:8772/mcp", self.client)

    async def test_host_origin_and_no_auth_or_discovery_surface(self):
        payload = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                       "clientInfo": {"name": "boundary-test", "version": "1"}},
        }
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        async with self.app.router.lifespan_context(self.app):
            response = await self.client.post("/mcp", headers=headers, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn("WWW-Authenticate", response.headers)
            self.assertNotIn("Set-Cookie", response.headers)
            for host in ("example.invalid", "127.0.0.1.evil.invalid", "user@127.0.0.1:8772"):
                with self.subTest(host=host):
                    denied = await self.client.post("/mcp", headers={**headers, "Host": host}, json=payload)
                    self.assertEqual(denied.status_code, 400)
            for origin in ("https://example.invalid", "null", "https://127.0.0.1:8772"):
                with self.subTest(origin=origin):
                    denied = await self.client.post("/mcp", headers={**headers, "Origin": origin}, json=payload)
                    self.assertEqual(denied.status_code, 403)
            for forwarded in ("http://127.0.0.1:18772", "http://localhost:18772"):
                with self.subTest(forwarded=forwarded):
                    allowed = await self.client.post(
                        "/mcp", headers={**headers, "Origin": forwarded}, json=payload,
                    )
                    self.assertEqual(allowed.status_code, 200, allowed.text)
            for path in (
                "/mcp/oauth/authorize", "/mcp/oauth/token",
                "/.well-known/oauth-protected-resource/mcp",
            ):
                with self.subTest(path=path):
                    self.assertEqual((await self.client.get(path)).status_code, 404)


@unittest.skipUnless(HAS_SDK and HAS_UVICORN, "需安装 MCP SDK 与 Uvicorn")
class PlatformMcpRealUvicornTest(unittest.TestCase):
    def test_real_loopback_socket_without_credentials_and_every_tool(self):
        import uvicorn
        from tools.platform_mcp_http import build_app

        config = uvicorn.Config(
            build_app(SyntheticSource()), host="127.0.0.1", port=0,
            log_level="critical", access_log=False, proxy_headers=False,
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(server.started, "Uvicorn did not start")
        self.addCleanup(self._stop, server, thread)
        socket = server.servers[0].sockets[0]
        address, port = socket.getsockname()[:2]
        self.assertEqual(address, "127.0.0.1")
        asyncio.run(exercise_official_client(self, f"http://127.0.0.1:{port}/mcp"))

    @staticmethod
    def _stop(server, thread):
        server.should_exit = True
        thread.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
