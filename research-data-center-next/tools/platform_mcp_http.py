"""Serve the unauthenticated research-platform MCP only on 127.0.0.1."""
import argparse
from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import Response

try:
    from .platform_mcp import create_server
    from .platform_mcp_source import DEFAULT_ORIGINS, PlatformSource
except ImportError:
    from platform_mcp import create_server
    from platform_mcp_source import DEFAULT_ORIGINS, PlatformSource


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _valid_host(value):
    if (not isinstance(value, str) or not value or value.endswith(":")
            or any(char.isspace() for char in value)):
        return False
    try:
        parsed = urlsplit("//" + value)
        # Accessing port also rejects malformed and out-of-range values.
        parsed.port
        return (parsed.hostname in LOOPBACK_HOSTS and parsed.username is None
                and parsed.password is None and parsed.path == "" and not parsed.query
                and not parsed.fragment)
    except ValueError:
        return False


def _valid_origin(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        parsed = urlsplit(value)
        # Accessing port also rejects malformed and out-of-range values.
        parsed.port
        return (parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS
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


def build_app(source=None):
    server = create_server(
        source,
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
