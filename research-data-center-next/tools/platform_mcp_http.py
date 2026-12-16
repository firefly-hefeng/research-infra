"""Serve the unauthenticated research-platform MCP only on 127.0.0.1."""
import argparse
import ipaddress
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request as UrlRequest, build_opener

import anyio
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response

try:
    from .platform_mcp import create_server
    from .platform_mcp_source import DEFAULT_ORIGINS, NoRedirect, PlatformSource, loopback
except ImportError:
    from platform_mcp import create_server
    from platform_mcp_source import DEFAULT_ORIGINS, NoRedirect, PlatformSource, loopback


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
SYNC_MAX_BODY = 8192
SYNC_MAX_RESPONSE = 1_048_576
SYNC_TIMEOUT = 30
FORBIDDEN_SYNC_HEADERS = frozenset({
    "x-forwarded-for", "x-real-ip", "forwarded", "via",
    "x-forwarded-host", "x-forwarded-proto", "origin", "referer",
})


def _valid_host(value):
    if (not isinstance(value, str) or not value or value.endswith(":")
            or any(char.isspace() for char in value)):
        return False
    try:
        parsed = urlsplit("//" + value)
        port = parsed.port
        return (parsed.hostname in LOOPBACK_HOSTS
                and (port is None or 1 <= port <= 65535)
                and parsed.username is None
                and parsed.password is None and parsed.path == "" and not parsed.query
                and not parsed.fragment)
    except ValueError:
        return False


def _valid_origin(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
        return (parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS
                and (port is None or 1 <= port <= 65535)
                and parsed.username is None and parsed.password is None and parsed.path == ""
                and not parsed.query and not parsed.fragment)
    except ValueError:
        return False


class LoopbackBoundary:
    """DNS-rebinding protection that also permits SSH-forwarded loopback ports."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        if len(hosts) != 1 or not _valid_host(hosts[0]):
            return await Response("Only loopback Host values are allowed.", status_code=400)(scope, receive, send)
        origins = headers.getlist("origin")
        if origins and (len(origins) != 1 or not _valid_origin(origins[0])):
            return await Response("Only loopback Origin values are allowed.", status_code=403)(scope, receive, send)
        return await self.app(scope, receive, send)


def _forward_ledger_sync(portal_origin, raw_body):
    target = loopback(portal_origin) + "/internal/asset-ledger/sync"
    req = UrlRequest(
        target,
        data=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Requested-With": "SounexAssetCLI",
        },
        method="POST",
    )
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=SYNC_TIMEOUT) as response:
            status = getattr(response, "status", 200)
            body = response.read(SYNC_MAX_RESPONSE + 1)
        if len(body) > SYNC_MAX_RESPONSE:
            return 502, {"ok": False, "error": "portal_sync_invalid_response"}
        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            return 502, {"ok": False, "error": "portal_sync_invalid_response"}
        return status, data
    except HTTPError as exc:
        if exc.code in {300, 301, 302, 303, 307, 308}:
            return 502, {"ok": False, "error": "portal_sync_redirect_refused"}
        try:
            err_body = exc.read(65_536)
            err_data = json.loads(err_body.decode("utf-8")) if err_body else None
            if isinstance(err_data, dict):
                return exc.code, err_data
        except (OSError, ValueError, TypeError):
            pass
        return 502, {"ok": False, "error": "portal_sync_unavailable"}
    except (URLError, TimeoutError, OSError, ValueError, TypeError):
        return 502, {"ok": False, "error": "portal_sync_unavailable"}


def _make_ledger_sync_endpoint(portal_origin):
    async def internal_asset_ledger_sync(request):
        client = request.client
        if client and client.host and client.host != "testclient":
            try:
                if not ipaddress.ip_address(client.host).is_loopback:
                    return JSONResponse(
                        {"error": {"code": "loopback_only", "message": "Direct loopback connections only."}},
                        status_code=403,
                    )
            except ValueError:
                return JSONResponse(
                    {"error": {"code": "loopback_only", "message": "Direct loopback connections only."}},
                    status_code=403,
                )
        if any(name.lower() in FORBIDDEN_SYNC_HEADERS or name.lower().startswith("sec-fetch-")
               for name in request.headers.keys()):
            return JSONResponse(
                {"error": {"code": "proxy_or_browser_forbidden", "message": "Direct local CLI loopback requests only."}},
                status_code=403,
            )
        if request.headers.getlist("x-requested-with") != ["SounexAssetCLI"]:
            return JSONResponse(
                {"error": {"code": "missing_cli_header", "message": "X-Requested-With: SounexAssetCLI header is required."}},
                status_code=403,
            )
        if request.url.query:
            return JSONResponse(
                {"error": {"code": "invalid_query", "message": "Query parameters are not allowed."}},
                status_code=400,
            )
        media_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            return JSONResponse(
                {"error": {"code": "invalid_content_type", "message": "Use application/json."}},
                status_code=415,
            )
        lengths = request.headers.getlist("content-length")
        if len(lengths) > 1:
            return JSONResponse(
                {"error": {"code": "length_required", "message": "A single Content-Length header is required."}},
                status_code=400,
            )
        if len(lengths) == 1:
            try:
                declared = int(lengths[0])
            except ValueError:
                return JSONResponse(
                    {"error": {"code": "invalid_request", "message": "Invalid Content-Length header."}},
                    status_code=400,
                )
            if declared > SYNC_MAX_BODY:
                return JSONResponse(
                    {"error": {"code": "body_too_large", "message": f"Request body must not exceed {SYNC_MAX_BODY} bytes."}},
                    status_code=413,
                )
            if declared < 1:
                return JSONResponse(
                    {"error": {"code": "invalid_request", "message": "Empty request body."}},
                    status_code=400,
                )
        chunks = []
        total = 0
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > SYNC_MAX_BODY:
                return JSONResponse(
                    {"error": {"code": "body_too_large", "message": f"Request body must not exceed {SYNC_MAX_BODY} bytes."}},
                    status_code=413,
                )
            chunks.append(chunk)
        if total == 0:
            return JSONResponse(
                {"error": {"code": "invalid_request", "message": "Empty request body."}},
                status_code=400,
            )
        raw_body = b"".join(chunks)
        status, payload = await anyio.to_thread.run_sync(_forward_ledger_sync, portal_origin, raw_body)
        return JSONResponse(payload, status_code=status)

    return internal_asset_ledger_sync


def build_app(source=None):
    resolved_source = source if source is not None else PlatformSource()
    origins = getattr(resolved_source, "origins", None)
    portal_origin = loopback(origins["portal"]) if isinstance(origins, dict) and origins.get("portal") else DEFAULT_ORIGINS["portal"]
    server = create_server(
        resolved_source,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        max_request_body_size=65536,
        # LoopbackBoundary handles arbitrary local SSH-forwarded ports; the SDK's
        # static allow-list cannot express that documented access pattern.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    app = server.streamable_http_app()
    app.router.redirect_slashes = False
    app.add_route("/internal/asset-ledger/sync", _make_ledger_sync_endpoint(portal_origin), methods=["POST"])
    app.add_middleware(LoopbackBoundary)
    return app


def _port(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 1–65535 之间。")
    return port


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=_port, default=8772)
    parser.add_argument("--local-platform-origin", default=DEFAULT_ORIGINS["portal"])
    parser.add_argument("--local-progress-origin", default=DEFAULT_ORIGINS["progress"])
    parser.add_argument("--local-papers-origin", default=DEFAULT_ORIGINS["papers"])
    args = parser.parse_args()
    source = PlatformSource(
        portal=args.local_platform_origin,
        progress=args.local_progress_origin,
        papers=args.local_papers_origin,
    )
    app = build_app(source)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
