"""Fixed, unauthenticated loopback readers for the platform's public JSON APIs."""
import json
import re
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


DEFAULT_ORIGINS = {
    "portal": "http://127.0.0.1:8765",
    "progress": "http://127.0.0.1:8766",
    "papers": "http://127.0.0.1:4186",
}
ROUTES = {
    "home_updates": ("portal", "/api/home/team-updates"),
    "framework": ("progress", "/api/team/framework"),
    "member_roster": ("progress", "/api/public"),
    "digest": ("progress", "/api/progress-digest"),
    "review": ("progress", "/api/lab-review?format=json"),
    "directions": ("progress", "/api/directions"),
    "methods": ("progress", "/api/direction-methods"),
    "library": ("portal", "/api/platform/library"),
    "asset": ("portal", "/api/platform/library/{identity}"),
    "project_index": ("progress", "/api/team/project-cards/context-index"),
    "project": ("progress", "/api/team/project-cards/{identity}/context"),
    "activity": ("progress", "/api/team/activity"),
    "literature_digest": ("papers", "/api/literature-digest"),
    "registry": ("portal", "/api/resource-mapping/{identity}"),
    "servers": ("portal", "/api/platform/servers"),
    "reports": ("portal", "/api/platform/compute-reports"),
    "documents": ("portal", "/api/workspace-docs"),
    "catalog": ("papers", "/api/catalog"),
    "graph": ("papers", "/api/graph"),
    "experiments": ("progress", "/api/research-experiments"),
    "experiment": ("progress", "/api/research-experiments/{identity}"),
}
PATHS = {key: path for key, (_, path) in ROUTES.items()}
LIMIT = 16 * 1024 * 1024
TIMEOUT = 20
REGISTRY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,179}", re.ASCII)
EXPERIMENT_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
TEXT_TYPES = {"text/plain", "text/markdown", "text/x-markdown"}


class Unavailable(ValueError):
    """An upstream could not provide a safe public response."""


class NotFound(Unavailable):
    """The upstream answered that a particular record does not exist."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def loopback(origin):
    """Accept only an explicit HTTP loopback origin, never a remote base URL."""
    if not isinstance(origin, str):
        raise ValueError("本机来源必须是 HTTP 回环地址。")
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("本机来源地址无效。") from exc
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or port is None or parsed.username is not None or parsed.password is not None
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("请使用带端口的 HTTP 回环来源地址，不得包含凭据、路径、query 或 fragment。")
    return origin.rstrip("/")


def limited_read(stream, limit=LIMIT):
    raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Unavailable("来源响应超过 16 MiB 读取上限。")
    return raw


def _failure(status):
    if status in {300, 301, 302, 303, 307, 308}:
        return Unavailable("来源请求发生重定向，已停止读取。")
    if status in {401, 403}:
        return Unavailable(f"上游接口未开放或当前服务账户无读取权限（HTTP {status}）。")
    if status == 404:
        return NotFound("上游记录不存在或该接口尚未发布（HTTP 404）。")
    return Unavailable(f"上游服务暂未提供可读资料（HTTP {status}）。")


def markdown_path(value):
    """Validate a platform-owned /docs Markdown or text URL before any request."""
    if not isinstance(value, str) or len(value) > 2048:
        raise Unavailable("平台文档正文地址无效。")
    parsed = urlsplit(value)
    path = parsed.path
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment
            or not path.startswith("/docs/") or "\\" in path or "%" in path
            or any(ord(char) < 32 for char in path)):
        raise Unavailable("仅允许读取平台 /docs/ 下经校验的 Markdown 或文本正文。")
    pure = PurePosixPath(path)
    if (pure.suffix.lower() not in {".md", ".markdown", ".txt"}
            or any(part in {"", ".", ".."} for part in pure.parts[2:])):
        raise Unavailable("仅允许读取平台 /docs/ 下经校验的 Markdown 或文本正文。")
    return quote(path, safe="/-._~")


class PlatformSource:
    """Read only fixed routes on three separately configured loopback services."""

    mode = "server_loopback"

    def __init__(self, *, portal=None, progress=None, papers=None):
        configured = {"portal": portal, "progress": progress, "papers": papers}
        self.origins = {
            name: loopback(configured[name] or DEFAULT_ORIGINS[name]) for name in DEFAULT_ORIGINS
        }
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def _route(self, key, identity="", query=None):
        if key not in ROUTES:
            raise ValueError("未登记的上游读取路由。")
        service, template = ROUTES[key]
        if "{identity}" in template:
            pattern = EXPERIMENT_ID if key == "experiment" else REGISTRY_ID
            if not isinstance(identity, str) or not pattern.fullmatch(identity):
                raise ValueError("记录 ID 不符合白名单。")
            path = template.format(identity=quote(identity, safe=""))
        else:
            if identity:
                raise ValueError("此来源不接受记录 ID。")
            path = template
        if query:
            allowed = {"reports": {"kind", "start"}, "library": {"kind", "q", "view"},
                       "project_index": {"q", "aliases", "offset", "limit"}, "project": {"offset", "limit"}, "activity": {"week", "member"},
                       "literature_digest": {"direction"}}
            if key not in allowed or not set(query) <= allowed[key] or (key == "reports" and set(query) != allowed[key]):
                raise ValueError("此来源不接受这些查询参数。")
            path += "?" + urlencode(query)
        return service, path

    def _request(self, service, path, accept):
        request = Request(self.origins[service] + path, headers={"Accept": accept}, method="GET")
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                if response.status != 200:
                    raise _failure(response.status)
                content_type = response.headers.get_content_type().lower()
                raw = limited_read(response)
        except HTTPError as exc:
            raise _failure(exc.code) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise Unavailable("已配置的本机上游服务未响应。") from exc
        return raw, content_type

    def get(self, key, identity="", query=None):
        service, path = self._route(key, identity, query)
        raw, content_type = self._request(service, path, "application/json")
        if content_type != "application/json" and not content_type.endswith("+json"):
            raise Unavailable("来源返回了网页或其他非 JSON 内容。")
        try:
            data = json.loads(raw)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise Unavailable("来源没有返回完整 JSON。") from exc
        if not isinstance(data, dict):
            raise Unavailable("来源 JSON 顶层必须是对象。")
        return data, {"key": key, "path": path, "status": "ok", "mode": self.mode}

    def read_markdown(self, url):
        path = markdown_path(url)
        raw, content_type = self._request("portal", path, "text/plain, text/markdown")
        if content_type not in TEXT_TYPES:
            raise Unavailable("平台文档正文不是允许的 Markdown 或文本类型。")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Unavailable("平台文档正文不是有效 UTF-8 文本。") from exc
        if re.match(r"^\s*(?:<!doctype\s+html|<html\b|<head\b|<body\b)", text, re.IGNORECASE):
            raise Unavailable("平台文档正文地址返回了网页，已停止读取。")
        if not text.strip():
            raise Unavailable("平台文档正文为空。")
        return text, {"key": "document_body", "path": path, "status": "ok", "mode": self.mode}
