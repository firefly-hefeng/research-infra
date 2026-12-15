#!/usr/bin/env python3
"""Initialize Day-1 experiment directory binding (.sounex-project.json) and credential-free .env.mlflow."""
import argparse
from collections import defaultdict
import datetime as dt
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import tempfile
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

BINDING_FILENAME = '.sounex-project.json'
ENV_FILENAME = '.env.mlflow'
BINDING_SCHEMA = 'sounex.exp-binding.v1'
RECEIPT_SCHEMA = 'sounex.exp-init.v1'
DEFAULT_PROGRESS_ORIGIN = 'http://127.0.0.1:8766'
DEFAULT_MCP_URL = 'http://127.0.0.1:8772/mcp'
DEFAULT_MLFLOW_URI = 'http://127.0.0.1:5050'
LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_BINDING_BYTES = 16384
MAX_HTTP_BYTES = 4 * 1024 * 1024
HTTP_TIMEOUT = 15

ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z')
RECORD_ID_RE = re.compile(r'rec[A-Za-z0-9]{1,64}\Z')
_ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060\ufeff]')
_CJK_SPACE_RE = re.compile(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])')
_MEMBER_SPLIT_RE = re.compile(r'[、，,;；\n]+')
_CJK_SLASH_SPLIT_RE = re.compile(r'(?<=[\u4e00-\u9fff])\s*/\s*(?=[\u4e00-\u9fff])')
_CJK_WITH_LATIN_PAREN_RE = re.compile(
    r'^([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*\(\s*([a-z][a-z0-9 ._/-]{0,40})\s*\)$'
)
_LATIN_WITH_CJK_PAREN_RE = re.compile(
    r'^([a-z][a-z0-9 ._/-]{0,40})\s*\(\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*\)$'
)
_CJK_WITH_LATIN_SEP_RE = re.compile(
    r'^([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*[/|]\s*([a-z][a-z0-9 ._-]{0,40})$'
)
_LATIN_WITH_CJK_SEP_RE = re.compile(
    r'^([a-z][a-z0-9 ._-]{0,40})\s*[/|]\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)$'
)

GROUP_FIELD = '落地层级'
SECTION_FIELD = '所属板块'
PROJECT_FIELDS = {
    'id': '归并项目ID',
    'name': '模型 / 能力名称',
    'stage': '当前流程阶段',
    'members': '主力人员',
    'purpose': '一句话用途',
}


class InitError(ValueError):
    """Fail-closed validation or authorization error."""

    def __init__(self, message, *, code=2):
        super().__init__(message)
        self.code = code


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InitError('JSON 存在重复键：' + key)
        result[key] = value
    return result


def _strip_invisible(value):
    return _ZERO_WIDTH_RE.sub('', value).strip()


def split_member_names(values):
    """Split raw Feishu member tags or delimited strings into clean non-empty names."""
    if values is None:
        return []
    items = [values] if isinstance(values, str) else list(values)
    result, seen = [], set()
    for item in items:
        if not isinstance(item, str):
            continue
        cleaned = _ZERO_WIDTH_RE.sub('', item)
        for chunk in _MEMBER_SPLIT_RE.split(cleaned):
            for part in _CJK_SLASH_SPLIT_RE.split(chunk):
                text = ' '.join(part.split())
                if text and text not in seen:
                    seen.add(text)
                    result.append(text)
    return result


def member_name_keys(value):
    """Normalized match keys tolerating English aliases in parentheses, preserving Chinese disambiguators."""
    if not isinstance(value, str):
        return set()
    cleaned = _ZERO_WIDTH_RE.sub('', value)
    if any(unicodedata.category(c).startswith('C') and not c.isspace() for c in cleaned):
        return set()
    normalized = ' '.join(unicodedata.normalize('NFKC', cleaned).split()).casefold()
    if not normalized or len(normalized) > 80:
        return set()
    compact = _CJK_SPACE_RE.sub('', normalized)
    keys = {normalized, compact}
    for text in (normalized, compact):
        for pattern, group in (
            (_CJK_WITH_LATIN_PAREN_RE, 1),
            (_LATIN_WITH_CJK_PAREN_RE, 2),
            (_CJK_WITH_LATIN_SEP_RE, 1),
            (_LATIN_WITH_CJK_SEP_RE, 2),
        ):
            match = pattern.fullmatch(text)
            if match:
                base = match.group(group).strip()
                if base:
                    keys.add(base)
                    keys.add(_CJK_SPACE_RE.sub('', base))
    return keys


def names_match(first, second):
    return bool(member_name_keys(first) & member_name_keys(second))


def _check_no_symlinks(path_obj, *, raw_text=None):
    """Reject symlinks on every existing ancestor (allowing macOS /var and /tmp OS aliases only)."""
    if raw_text is not None:
        if not raw_text.strip():
            raise InitError('路径不能为空')
        if '\x00' in raw_text or any(ord(c) < 32 for c in raw_text):
            raise InitError('路径包含非法控制字符')
        if '..' in Path(raw_text).parts:
            raise InitError('路径不得包含 .. 相对穿越段')
    abs_path = Path(os.path.abspath(str(path_obj)))
    darwin_aliases = {Path('/var'), Path('/tmp')} if sys.platform == 'darwin' else set()
    chain = list(reversed(abs_path.parents)) + [abs_path]
    for part in chain:
        if part in darwin_aliases and part != abs_path:
            continue
        if part.is_symlink():
            raise InitError('禁止使用符号链接路径：' + str(part))
    return abs_path


def _read_regular_file(path, limit=MAX_FILE_BYTES):
    abs_path = _check_no_symlinks(Path(path), raw_text=str(path))
    try:
        fd = os.open(str(abs_path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise InitError('无法读取文件：' + str(abs_path), code=1) from exc
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise InitError('目标不是常规文件：' + str(abs_path))
        if info.st_size > limit:
            raise InitError('文件超过读取上限：' + str(abs_path))
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise InitError('文件读取过程中超过大小上限：' + str(abs_path))
    return raw


def _read_json_file(path, limit=MAX_FILE_BYTES):
    raw = _read_regular_file(path, limit=limit)
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError) as exc:
        raise InitError('JSON 文件格式无效：' + str(path)) from exc
    return data


def _validate_loopback_url(url, *, allow_path=False):
    if not isinstance(url, str) or not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise InitError('本机服务地址格式无效')
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise InitError('本机服务地址解析失败') from exc
    if (parsed.scheme != 'http' or parsed.hostname not in LOOPBACK_HOSTS
            or port is None or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        raise InitError('仅允许带端口的本机 HTTP 回环地址（127.0.0.1 / localhost / ::1），不得含凭据或参数')
    if not allow_path and parsed.path not in ('', '/'):
        raise InitError('进度服务 origin 不得包含额外路径')
    return url.rstrip('/') if not allow_path else url


def _validate_mlflow_uri(uri):
    if not isinstance(uri, str) or not uri or len(uri) > 512 or any(ch.isspace() or ord(ch) < 32 for ch in uri):
        raise InitError('MLflow 地址格式无效')
    try:
        parsed = urlsplit(uri)
        _ = parsed.port
    except ValueError as exc:
        raise InitError('MLflow 地址解析失败') from exc
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise InitError('MLflow 地址仅支持 http:// 或 https://')
    if parsed.username is not None or parsed.password is not None:
        raise InitError('MLflow 地址不得包含用户名或密码凭据')
    if parsed.query or parsed.fragment:
        raise InitError('MLflow 地址不得包含 query 参数或 fragment')
    return uri


def _http_opener():
    return build_opener(ProxyHandler({}), NoRedirect())


def _http_get_json(url, *, timeout=HTTP_TIMEOUT):
    req = Request(url, headers={'Accept': 'application/json'}, method='GET')
    try:
        with _http_opener().open(req, timeout=timeout) as resp:
            if resp.status != 200:
                raise InitError(f'接口返回异常状态（HTTP {resp.status}）：{url}', code=1)
            raw = resp.read(MAX_HTTP_BYTES + 1)
    except HTTPError as exc:
        raise InitError(f'接口请求失败（HTTP {exc.code}）：{url}', code=1) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise InitError(f'无法连接本机服务（{type(exc).__name__}）：{url}', code=1) from exc
    if len(raw) > MAX_HTTP_BYTES:
        raise InitError('接口响应超出大小限制', code=1)
    try:
        data = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError) as exc:
        raise InitError('接口返回了无效 JSON', code=1) from exc
    if not isinstance(data, dict):
        raise InitError('接口返回 JSON 顶层必须是对象', code=1)
    return data


def _extract_roster_entries(doc):
    entries = []
    if isinstance(doc, list):
        candidates = doc
    elif isinstance(doc, dict) and isinstance(doc.get('members'), list):
        candidates = doc['members']
    else:
        return entries
    for row in candidates:
        if isinstance(row, dict) and isinstance(row.get('id'), str) and isinstance(row.get('name'), str):
            uid, name = row['id'].strip(), row['name'].strip()
            if uid and name:
                entries.append({'id': uid, 'name': name})
    return entries


def _load_roster_from_files(*, config_path=None, members_file=None, framework_file=None):
    roster = {}

    def merge(entries):
        for entry in entries:
            roster[entry['id']] = entry['name']

    if config_path:
        cfg_abs = _check_no_symlinks(Path(config_path), raw_text=str(config_path))
        cfg = _read_json_file(cfg_abs)
        if not isinstance(cfg, dict):
            raise InitError('配置文件必须是 JSON 对象')
        merge(_extract_roster_entries(cfg))
        state_rel = (cfg.get('paths') or {}).get('state')
        if isinstance(state_rel, str) and state_rel:
            p = Path(state_rel).expanduser()
            state_dir = p if p.is_absolute() else cfg_abs.parent / p
            reg = state_dir / 'members.json'
            if reg.exists() and not reg.is_symlink():
                merge(_extract_roster_entries(_read_json_file(reg)))
    if members_file:
        merge(_extract_roster_entries(_read_json_file(members_file)))
    if framework_file:
        fw_abs = _check_no_symlinks(Path(framework_file), raw_text=str(framework_file))
        sibling = fw_abs.parent / 'members.json'
        if sibling.exists() and not sibling.is_symlink() and sibling.is_file():
            try:
                merge(_extract_roster_entries(_read_json_file(sibling)))
            except InitError:
                pass
    return roster


def _is_auto_candidate_id(pid):
    return isinstance(pid, str) and pid.casefold().startswith('auto-')


def _isolate_duplicate_projects(items):
    counts = defaultdict(int)
    for item in items:
        counts[item['id']] += 1
    return [item for item in items if counts[item['id']] == 1]


def _normalize_project_row(raw, *, level='', section=''):
    pid = _strip_invisible(str(raw.get('id') or ''))
    name = _strip_invisible(str(raw.get('name') or ''))
    if not pid or not ID_RE.fullmatch(pid) or _is_auto_candidate_id(pid) or not name:
        return None
    rid = raw.get('record_id')
    if isinstance(rid, str) and RECORD_ID_RE.fullmatch(rid.strip()):
        rid = rid.strip()
    else:
        rid = None
    members = split_member_names(raw.get('members') or [])
    contributors = []
    for item in raw.get('contributors') or []:
        if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id'].strip():
            contributors.append({'id': item['id'].strip(), 'name': str(item.get('name') or '').strip()})
    return {
        'id': pid,
        'name': name,
        'record_id': rid,
        'level': str(raw.get('level') or level or ''),
        'section': str(raw.get('section') or section or ''),
        'stage': str(raw.get('stage') or ''),
        'members': members,
        'members_known': 'members' in raw or bool(contributors),
        'contributors': contributors,
    }


def _parse_raw_framework_snapshot(doc):
    if doc.get('schema_version') != 1 or not isinstance(doc.get('records'), list):
        raise InitError('飞书框架快照格式无效')
    levels_raw = doc.get('levels')
    sections_raw = doc.get('sections')
    if not isinstance(levels_raw, list) or not levels_raw or not isinstance(sections_raw, list):
        raise InitError('飞书框架快照缺少分组选项')
    valid_levels = {item['label']: item['id'] for item in levels_raw
                    if isinstance(item, dict) and isinstance(item.get('label'), str) and item['label'].strip()
                    and isinstance(item.get('id'), str)}
    valid_sections = {item['label']: item['id'] for item in sections_raw
                      if isinstance(item, dict) and isinstance(item.get('label'), str) and item['label'].strip()
                      and isinstance(item.get('id'), str)}
    candidates = []
    id_records = defaultdict(list)
    seen_rids = set()
    for row in doc['records']:
        if not isinstance(row, dict) or not isinstance(row.get('fields'), dict):
            raise InitError('飞书框架快照记录格式无效')
        rid = row.get('id')
        if not isinstance(rid, str) or not RECORD_ID_RE.fullmatch(rid) or rid in seen_rids:
            raise InitError('飞书框架快照记录编号无效或重复')
        seen_rids.add(rid)
        fields = row['fields']
        raw_pid = fields.get(PROJECT_FIELDS['id'])
        raw_name = fields.get(PROJECT_FIELDS['name'])
        raw_level = fields.get(GROUP_FIELD)
        raw_section = fields.get(SECTION_FIELD)
        pid = _strip_invisible(raw_pid) if isinstance(raw_pid, str) else ''
        name = _strip_invisible(raw_name) if isinstance(raw_name, str) else ''
        level = _strip_invisible(raw_level) if isinstance(raw_level, str) else ''
        section = _strip_invisible(raw_section) if isinstance(raw_section, str) else ''
        if not pid or not ID_RE.fullmatch(pid) or _is_auto_candidate_id(pid) or not name or level not in valid_levels:
            continue
        if section and section not in valid_sections:
            continue
        raw_members = fields.get(PROJECT_FIELDS['members'])
        if raw_members is None:
            members = []
        elif isinstance(raw_members, str):
            members = split_member_names(raw_members)
        elif isinstance(raw_members, list) and all(isinstance(v, str) for v in raw_members):
            members = split_member_names(raw_members)
        else:
            continue
        stage = fields.get(PROJECT_FIELDS['stage'])
        candidates.append({
            'id': pid,
            'name': name,
            'record_id': rid,
            'level': level,
            'section': section,
            'stage': stage if isinstance(stage, str) else '',
            'members': members,
            'members_known': True,
            'contributors': [],
        })
        id_records[pid].append(rid)
    duplicates = {pid for pid, rids in id_records.items() if len(rids) > 1}
    projects = [item for item in candidates if item['id'] not in duplicates]
    if not projects:
        raise InitError('飞书框架快照中没有可用的有效项目')
    return {
        'projects': projects,
        'revision': doc.get('revision'),
        'observed_at': doc.get('observed_at'),
    }


def load_from_framework_file(framework_file, *, config_path=None, members_file=None):
    doc = _read_json_file(framework_file)
    if not isinstance(doc, dict):
        raise InitError('框架文件顶层必须是 JSON 对象')
    projects = []
    revision = None
    observed_at = None
    if 'records' in doc and 'levels' in doc:
        parsed = _parse_raw_framework_snapshot(doc)
        projects = parsed['projects']
        revision = parsed['revision']
        observed_at = parsed['observed_at']
    elif doc.get('state') == 'ready' and isinstance(doc.get('levels'), list):
        revision = doc.get('revision')
        observed_at = doc.get('observed_at')
        for level in doc['levels']:
            if not isinstance(level, dict):
                continue
            label = str(level.get('label') or '')
            for raw in level.get('projects') or []:
                if isinstance(raw, dict):
                    item = _normalize_project_row(raw, level=label)
                    if item:
                        projects.append(item)
    elif isinstance(doc.get('framework'), dict) and doc['framework'].get('state') == 'ready' and isinstance(doc.get('projects'), list):
        revision = doc['framework'].get('revision')
        observed_at = doc['framework'].get('observed_at')
        for raw in doc['projects']:
            if isinstance(raw, dict):
                item = _normalize_project_row(raw)
                if item:
                    projects.append(item)
    else:
        raise InitError('飞书框架文件未处于 ready 状态或结构不可识别')
    projects = _isolate_duplicate_projects(projects)
    if not projects:
        raise InitError('飞书框架文件中没有可用项目')
    roster = _load_roster_from_files(config_path=config_path, members_file=members_file, framework_file=framework_file)
    return {
        'source': {'kind': 'framework_file', 'origin': str(Path(framework_file)),
                   'revision': revision, 'observed_at': observed_at},
        'projects': projects,
        'roster': roster,
    }


def load_from_progress_origin(origin, *, config_path=None, members_file=None):
    base = _validate_loopback_url(origin, allow_path=False)
    fw = _http_get_json(base + '/api/team/framework')
    if fw.get('state') != 'ready' or not isinstance(fw.get('levels'), list):
        raise InitError('进度服务的飞书项目框架当前不可用（state=' + str(fw.get('state')) + '）')
    projects = []
    for level in fw['levels']:
        if not isinstance(level, dict):
            continue
        label = str(level.get('label') or '')
        for raw in level.get('projects') or []:
            if isinstance(raw, dict):
                item = _normalize_project_row(raw, level=label)
                if item:
                    projects.append(item)
    projects = _isolate_duplicate_projects(projects)
    if not projects:
        raise InitError('进度服务未返回任何有效飞书项目')
    roster = _load_roster_from_files(config_path=config_path, members_file=members_file)
    try:
        pub = _http_get_json(base + '/api/public')
        for entry in _extract_roster_entries(pub):
            roster[entry['id']] = entry['name']
    except InitError as exc:
        if 'HTTP 404' not in str(exc):
            raise
    return {
        'source': {'kind': 'progress_origin', 'origin': base,
                   'revision': fw.get('revision'), 'observed_at': fw.get('observed_at')},
        'projects': projects,
        'roster': roster,
    }


class _McpClient:
    def __init__(self, url):
        self.url = _validate_loopback_url(url, allow_path=True)
        self.opener = _http_opener()
        self.session_id = None
        self.seq = 0

    def _decode_response(self, raw, content_type):
        text = raw.decode('utf-8')
        if 'text/event-stream' in content_type:
            last_obj = None
            for line in text.splitlines():
                if line.startswith('data:'):
                    payload = line[5:].strip()
                    if payload:
                        last_obj = json.loads(payload)
            if isinstance(last_obj, dict):
                return last_obj
            raise InitError('MCP SSE 响应未包含有效 JSON-RPC 消息', code=1)
        data = json.loads(text)
        if not isinstance(data, dict):
            raise InitError('MCP 响应 JSON 顶层必须是对象', code=1)
        return data

    def send(self, payload, *, expect_reply=True):
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
        }
        if self.session_id:
            headers['Mcp-Session-Id'] = self.session_id
        req = Request(self.url, data=json.dumps(payload).encode('utf-8'), headers=headers, method='POST')
        try:
            with self.opener.open(req, timeout=HTTP_TIMEOUT) as resp:
                sid = resp.headers.get('Mcp-Session-Id')
                if sid:
                    self.session_id = sid
                if not expect_reply and resp.status in (200, 202, 204):
                    return None
                if resp.status != 200:
                    raise InitError(f'MCP 返回异常状态（HTTP {resp.status}）', code=1)
                raw = resp.read(MAX_HTTP_BYTES + 1)
                ctype = resp.headers.get('Content-Type', '').lower()
        except HTTPError as exc:
            raise InitError(f'MCP 请求失败（HTTP {exc.code}）', code=1) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise InitError(f'无法连接本机 MCP（{type(exc).__name__}）：{self.url}', code=1) from exc
        if len(raw) > MAX_HTTP_BYTES:
            raise InitError('MCP 响应超出大小限制', code=1)
        if not raw.strip():
            return None
        try:
            return self._decode_response(raw, ctype)
        except (UnicodeError, ValueError) as exc:
            raise InitError('MCP 响应 JSON 解析失败', code=1) from exc

    def initialize(self):
        self.seq += 1
        reply = self.send({
            'jsonrpc': '2.0',
            'id': self.seq,
            'method': 'initialize',
            'params': {
                'protocolVersion': '2025-03-26',
                'capabilities': {},
                'clientInfo': {'name': 'sounex-exp-init', 'version': '1'},
            },
        })
        if not isinstance(reply, dict) or 'error' in reply:
            raise InitError('MCP 初始化失败', code=1)
        try:
            self.send({'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}}, expect_reply=False)
        except InitError:
            pass

    def call_tool(self, name, arguments):
        self.seq += 1
        reply = self.send({
            'jsonrpc': '2.0',
            'id': self.seq,
            'method': 'tools/call',
            'params': {'name': name, 'arguments': arguments},
        })
        if not isinstance(reply, dict) or 'error' in reply or not isinstance(reply.get('result'), dict):
            raise InitError(f'MCP 工具调用失败：{name}', code=1)
        result = reply['result']
        if result.get('isError'):
            raise InitError(f'MCP 工具返回错误：{name}', code=1)
        structured = result.get('structuredContent')
        if isinstance(structured, dict):
            return structured
        content = result.get('content')
        if isinstance(content, list) and content and isinstance(content[0], dict) and isinstance(content[0].get('text'), str):
            try:
                parsed = json.loads(content[0]['text'])
            except ValueError as exc:
                raise InitError(f'MCP 工具返回内容不是有效 JSON：{name}', code=1) from exc
            if isinstance(parsed, dict):
                return parsed
        raise InitError(f'MCP 工具缺少结构化返回：{name}', code=1)


def load_from_mcp(mcp_url, *, member_hint=None, config_path=None, members_file=None):
    client = _McpClient(mcp_url)
    client.initialize()
    team = client.call_tool('team_progress', {'limit': 1})
    fw = (team.get('data') or {}).get('framework')
    if not isinstance(fw, dict) or fw.get('state') != 'ready' or not isinstance(fw.get('levels'), list):
        raise InitError('MCP 返回的飞书人工分类框架不可用')
    sections = {s['id']: s['label'] for s in (fw.get('sections') or [])
                if isinstance(s, dict) and isinstance(s.get('id'), str) and isinstance(s.get('label'), str)}
    raw_projects = []
    for level in fw['levels']:
        if not isinstance(level, dict):
            continue
        label = str(level.get('label') or '')
        for raw in level.get('projects') or []:
            if not isinstance(raw, dict):
                continue
            item = _normalize_project_row(raw, level=label, section=sections.get(raw.get('section_id'), ''))
            if item:
                raw_projects.append(item)
    unique_projects = _isolate_duplicate_projects(raw_projects)
    ordered_ids = [item['id'] for item in unique_projects]
    by_id = {item['id']: item for item in unique_projects}
    if not ordered_ids:
        raise InitError('MCP 飞书框架未返回任何有效项目')

    # Enrich authoritative Feishu projects with member rosters via project_context.
    offset = 0
    for _ in range(50):
        page = client.call_tool('project_context', {'offset': offset, 'limit': 50})
        data = page.get('data') or {}
        for raw in data.get('projects') or []:
            if not isinstance(raw, dict):
                continue
            pid = raw.get('id')
            if pid not in by_id:
                continue
            target = by_id[pid]
            if 'members' in raw and isinstance(raw['members'], list):
                target['members'] = split_member_names(raw['members'])
                target['members_known'] = True
            if isinstance(raw.get('contributors'), list):
                contribs = []
                for c in raw['contributors']:
                    if isinstance(c, dict) and isinstance(c.get('id'), str) and c['id'].strip():
                        contribs.append({'id': c['id'].strip(), 'name': str(c.get('name') or '').strip()})
                if contribs:
                    target['contributors'] = contribs
                    target['members_known'] = True
            if isinstance(raw.get('stage'), str) and raw['stage']:
                target['stage'] = raw['stage']
            if isinstance(raw.get('section'), str) and raw['section']:
                target['section'] = raw['section']
            if isinstance(raw.get('record_id'), str) and RECORD_ID_RE.fullmatch(raw['record_id']):
                target['record_id'] = raw['record_id']
        next_offset = data.get('next_offset')
        if next_offset is None or type(next_offset) is not int or next_offset <= offset:
            break
        offset = next_offset

    roster = _load_roster_from_files(config_path=config_path, members_file=members_file)
    if member_hint:
        try:
            q_reply = client.call_tool('project_context', {'query': member_hint, 'limit': 1})
            resolved = (q_reply.get('data') or {}).get('resolved_member')
            if isinstance(resolved, dict) and isinstance(resolved.get('id'), str) and isinstance(resolved.get('name'), str):
                roster[resolved['id'].strip()] = resolved['name'].strip()
        except InitError:
            pass
        if member_hint not in roster and not any(names_match(n, member_hint) for n in roster.values()):
            try:
                m_reply = client.call_tool('member_progress', {'member': member_hint, 'limit': 1})
                m_data = m_reply.get('data') or {}
                for section_key in ('member_resolution', 'digest', 'review'):
                    block = m_data.get(section_key) or {}
                    rec = block if section_key == 'member_resolution' else block.get('record')
                    if isinstance(rec, dict) and isinstance(rec.get('id'), str) and isinstance(rec.get('name'), str):
                        roster[rec['id'].strip()] = rec['name'].strip()
            except InitError:
                pass

    return {
        'source': {'kind': 'mcp', 'origin': client.url,
                   'revision': fw.get('revision'), 'observed_at': fw.get('observed_at')},
        'projects': [by_id[pid] for pid in ordered_ids],
        'roster': roster,
    }


def load_authoritative_projects(*, framework_file=None, progress_origin=None, mcp_url=None,
                                config_path=None, members_file=None, member_hint=None):
    if framework_file:
        return load_from_framework_file(framework_file, config_path=config_path, members_file=members_file)
    if progress_origin:
        return load_from_progress_origin(progress_origin, config_path=config_path, members_file=members_file)
    if mcp_url:
        return load_from_mcp(mcp_url, member_hint=member_hint, config_path=config_path, members_file=members_file)
    if config_path:
        cfg_abs = _check_no_symlinks(Path(config_path), raw_text=str(config_path))
        cfg = _read_json_file(cfg_abs)
        state_rel = (cfg.get('paths') or {}).get('state') if isinstance(cfg, dict) else None
        if not isinstance(state_rel, str) or not state_rel:
            raise InitError('配置文件缺少 paths.state，无法定位 team-framework.json')
        p = Path(state_rel).expanduser()
        state_dir = p if p.is_absolute() else cfg_abs.parent / p
        return load_from_framework_file(state_dir / 'team-framework.json',
                                        config_path=config_path, members_file=members_file)
    # Default: probe loopback progress service first, then loopback MCP on connection failure.
    try:
        return load_from_progress_origin(DEFAULT_PROGRESS_ORIGIN, config_path=config_path, members_file=members_file)
    except InitError as exc:
        if exc.code != 1:
            raise
        return load_from_mcp(DEFAULT_MCP_URL, member_hint=member_hint,
                             config_path=config_path, members_file=members_file)


def resolve_member(raw_member, roster):
    if not isinstance(raw_member, str) or not raw_member.strip() or len(raw_member.strip()) > 96:
        raise InitError('成员标识格式无效')
    if any(ord(c) < 32 for c in raw_member):
        raise InitError('成员标识不得包含控制字符')
    cleaned = _strip_invisible(raw_member)
    if cleaned in roster:
        return {'id': cleaned, 'name': roster[cleaned], 'in_roster': True}
    matches = [uid for uid, name in roster.items() if names_match(name, cleaned)]
    if len(matches) == 1:
        uid = matches[0]
        return {'id': uid, 'name': roster[uid], 'in_roster': True}
    if len(matches) > 1:
        raise InitError('成员姓名在名册中不唯一，请直接传入稳定成员 ID')
    return {'id': cleaned, 'name': cleaned, 'in_roster': False}


def is_member_authorized(project, member_info):
    if not project.get('members_known'):
        return False
    uid = member_info['id']
    name = member_info['name']
    for contributor in project.get('contributors') or []:
        if contributor.get('id') == uid:
            return True
    candidates = [name] if member_info.get('in_roster') else [uid]
    if member_info.get('in_roster') and uid != name:
        candidates.append(uid)
    for raw in split_member_names(project.get('members') or []):
        if any(names_match(cand, raw) for cand in candidates):
            return True
    return False


def _render_env_mlflow(env_map):
    lines = ['# Generated by sounex-skill exp_init.py (credential-free)']
    for key in ('MLFLOW_TRACKING_URI', 'MLFLOW_EXPERIMENT_NAME',
                'SOUNEX_PROJECT_ID', 'SOUNEX_MEMBER_ID',
                'RESEARCH_PROJECT_ID', 'RESEARCH_MEMBER_ID'):
        lines.append(f'export {key}={shlex.quote(env_map[key])}')
    return '\n'.join(lines) + '\n'


def _atomic_write_regular(directory, filename, content_bytes):
    target = directory / filename
    if target.is_symlink():
        raise InitError('拒绝覆盖符号链接目标：' + str(target))
    if target.exists() and not target.is_file():
        raise InitError('目标路径不是常规文件：' + str(target))
    fd, tmp_name = tempfile.mkstemp(prefix='.tmp-exp-init-', dir=str(directory))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def _check_existing_files(exp_dir, *, project_id, member_id, record_id, env_text, force):
    binding_path = exp_dir / BINDING_FILENAME
    env_path = exp_dir / ENV_FILENAME
    for p in (binding_path, env_path):
        if p.is_symlink():
            raise InitError('目标目录内存在符号链接文件，拒绝写入：' + str(p))
        if p.exists() and not p.is_file():
            raise InitError('目标目录内存在非常规文件，拒绝覆盖：' + str(p))
    same_binding = False
    existing_binding = None
    if binding_path.exists():
        try:
            existing_binding = _read_json_file(binding_path, limit=MAX_BINDING_BYTES)
        except InitError:
            if not force:
                raise InitError(f'目录已存在无法解析的 {BINDING_FILENAME}，如需覆盖请显式传入 --force') from None
        else:
            if (isinstance(existing_binding, dict)
                    and existing_binding.get('schema') == BINDING_SCHEMA
                    and existing_binding.get('project_id') == project_id
                    and existing_binding.get('member_id') == member_id
                    and (existing_binding.get('feishu_record_id') == record_id)):
                same_binding = True
            elif not force:
                prev_pid = existing_binding.get('project_id') if isinstance(existing_binding, dict) else None
                prev_mid = existing_binding.get('member_id') if isinstance(existing_binding, dict) else None
                raise InitError(
                    f'目录已绑定其他项目或成员（project_id={prev_pid}, member_id={prev_mid}），'
                    '拒绝覆盖；如确需改绑请传入 --force'
                )
    same_env = False
    if env_path.exists():
        try:
            old_env = _read_regular_file(env_path, limit=MAX_BINDING_BYTES).decode('utf-8')
        except (InitError, UnicodeError):
            if not force:
                raise InitError(f'目录已存在无法解析的 {ENV_FILENAME}，如需覆盖请显式传入 --force') from None
        else:
            if old_env == env_text:
                same_env = True
            elif not force:
                raise InitError(f'目录已存在不同内容的 {ENV_FILENAME}，如需覆盖请显式传入 --force')
    return same_binding, same_env, existing_binding


def run_list(catalog, *, raw_member=None):
    member_info = resolve_member(raw_member, catalog['roster']) if raw_member else None
    projects = catalog['projects']
    if member_info is not None:
        projects = [p for p in projects if is_member_authorized(p, member_info)]
    public_projects = [
        {k: p[k] for k in ('id', 'name', 'record_id', 'level', 'section', 'stage', 'members')}
        for p in projects
    ]
    return {
        'schema': RECEIPT_SCHEMA,
        'action': 'list',
        'source': catalog['source'],
        'member_filter': ({'id': member_info['id'], 'name': member_info['name']} if member_info else None),
        'count': len(public_projects),
        'projects': public_projects,
    }


def run_bind(catalog, *, raw_dir, project_id, raw_member, mlflow_uri=DEFAULT_MLFLOW_URI,
             mlflow_experiment=None, force=False, dry_run=False):
    if not isinstance(project_id, str) or not ID_RE.fullmatch(project_id):
        raise InitError('项目编号格式无效：' + str(project_id))
    if _is_auto_candidate_id(project_id):
        raise InitError('不允许绑定自动发现候选编号（auto-*），请选择飞书权威归并项目 ID')
    member_info = resolve_member(raw_member, catalog['roster'])
    member_id = member_info['id']
    if not ID_RE.fullmatch(member_id):
        raise InitError('无法将成员解析为有效英文/数字成员 ID，请直接传入稳定成员 ID：' + str(raw_member))
    project = next((p for p in catalog['projects'] if p['id'] == project_id), None)
    if project is None:
        raise InitError(f'飞书权威项目清单中不存在项目「{project_id}」，拒绝绑定')
    if not is_member_authorized(project, member_info):
        if not project.get('members_known'):
            raise InitError(f'当前来源未返回项目「{project_id}」的主力人员清单，按 fail-closed 拒绝绑定；请改用 --progress-origin 或 --framework-file')
        raise InitError(f'成员「{member_info["name"]}（{member_id}）」不在项目「{project_id}」的飞书主力人员清单中，拒绝绑定')

    uri = _validate_mlflow_uri(mlflow_uri)
    exp_name = mlflow_experiment if mlflow_experiment is not None else f'research/{project_id}/{member_id}'
    if not isinstance(exp_name, str) or not exp_name.strip() or len(exp_name) > 256 or any(ord(c) < 32 for c in exp_name):
        raise InitError('MLFLOW_EXPERIMENT_NAME 格式无效')

    exp_dir = _check_no_symlinks(Path(raw_dir), raw_text=str(raw_dir))
    if exp_dir.exists() and not exp_dir.is_dir():
        raise InitError('目标路径已存在但不是目录：' + str(exp_dir))

    env_map = {
        'MLFLOW_TRACKING_URI': uri,
        'MLFLOW_EXPERIMENT_NAME': exp_name,
        'SOUNEX_PROJECT_ID': project_id,
        'SOUNEX_MEMBER_ID': member_id,
        'RESEARCH_PROJECT_ID': project_id,
        'RESEARCH_MEMBER_ID': member_id,
    }
    env_text = _render_env_mlflow(env_map)

    same_binding, same_env, existing_binding = (False, False, None)
    if exp_dir.exists():
        same_binding, same_env, existing_binding = _check_existing_files(
            exp_dir,
            project_id=project_id,
            member_id=member_id,
            record_id=project.get('record_id'),
            env_text=env_text,
            force=force,
        )

    now_iso = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec='seconds')
    binding_doc = {
        'schema': BINDING_SCHEMA,
        'project_id': project_id,
        'member_id': member_id,
        'feishu_record_id': project.get('record_id'),
        'created_at': (existing_binding.get('created_at') if same_binding and isinstance(existing_binding, dict)
                       and isinstance(existing_binding.get('created_at'), str) else now_iso),
    }
    binding_bytes = (json.dumps(binding_doc, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(binding_bytes) > MAX_BINDING_BYTES:
        raise InitError('生成的绑定文件超过 16 KiB 上限')

    env_bytes = env_text.encode('utf-8')
    binding_path = exp_dir / BINDING_FILENAME
    env_path = exp_dir / ENV_FILENAME
    already_bound = same_binding and same_env
    overwritten = bool(existing_binding is not None and not same_binding)

    if not dry_run and not already_bound:
        if not exp_dir.exists():
            exp_dir.mkdir(parents=True, exist_ok=True)
        # Re-open with O_NOFOLLOW to close TOCTOU window on final directory component.
        dir_fd = os.open(str(exp_dir), os.O_RDONLY | os.O_DIRECTORY | getattr(os, 'O_NOFOLLOW', 0))
        os.close(dir_fd)
        _atomic_write_regular(exp_dir, BINDING_FILENAME, binding_bytes)
        _atomic_write_regular(exp_dir, ENV_FILENAME, env_bytes)

    status = 'already_bound' if already_bound else ('would_bind' if dry_run else 'bound')
    source_cmd = f'source {shlex.quote(str(env_path))}'
    return {
        'schema': RECEIPT_SCHEMA,
        'action': 'bind',
        'status': status,
        'dry_run': bool(dry_run),
        'overwritten': overwritten,
        'would_create_dir': bool(dry_run and not exp_dir.exists()),
        'source': catalog['source'],
        'directory': str(exp_dir),
        'project': {k: project[k] for k in ('id', 'name', 'record_id', 'level', 'section', 'stage')},
        'member': {'id': member_id, 'name': member_info['name']},
        'binding': binding_doc,
        'env': env_map,
        'files': [str(binding_path), str(env_path)],
        'source_command': source_cmd,
        'next_steps': [
            f'执行 {source_cmd} 加载本实验目录的 MLflow 与项目环境变量',
            f'在该目录内开展训练与评测，扫盘与 MLflow 归档将按飞书权威项目 {project_id} 自动归并',
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='查询飞书权威项目清单，或在实验目录 Day-1 生成 .sounex-project.json 与零凭据 .env.mlflow。'
    )
    parser.add_argument('--list', action='store_true', help='列出飞书权威项目清单（配合 --member 仅列出本人有权绑定的项目）')
    parser.add_argument('--dir', help='要绑定的实验目录路径（拒绝符号链接逃逸）')
    parser.add_argument('--project-id', help='飞书主表已登记的归并项目 ID（如 AD-S20）')
    parser.add_argument('--member', help='成员稳定 ID 或已登记姓名（如 dengjixuan）')
    parser.add_argument('--mlflow-uri', default=DEFAULT_MLFLOW_URI, help='团队 MLflow Tracking URI（默认 http://127.0.0.1:5050，禁止含凭据）')
    parser.add_argument('--mlflow-experiment', default=None, help='可选覆写 MLFLOW_EXPERIMENT_NAME（默认 research/<project_id>/<member_id>）')
    parser.add_argument('--force', action='store_true', help='允许覆盖已有不同绑定或已有 .env.mlflow（仍拒绝符号链接）')
    parser.add_argument('--dry-run', action='store_true', help='只执行全部鉴权与路径校验并打印回执，不创建目录或写入任何文件')

    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument('--mcp-url', help='本机回环平台 MCP 地址（如 http://127.0.0.1:8772/mcp）')
    source_group.add_argument('--progress-origin', help='本机回环进度服务地址（如 http://127.0.0.1:8766）')
    source_group.add_argument('--framework-file', help='本地飞书框架快照文件路径（team-framework.json）')

    parser.add_argument('--config', help='可选进度服务配置文件（progress.json），用于离线解析成员名册或定位本地快照')
    parser.add_argument('--members-file', help='可选成员名册 JSON 文件（离线搭配 --framework-file 使用）')

    args = parser.parse_args(argv)
    if args.list and (args.dir or args.project_id):
        parser.error('--list 模式不能与 --dir / --project-id 同时使用')
    if not args.list and not (args.dir and args.project_id and args.member):
        parser.error('请指定 --list，或同时提供 --dir、--project-id 与 --member 进行目录绑定')

    try:
        catalog = load_authoritative_projects(
            framework_file=args.framework_file,
            progress_origin=args.progress_origin,
            mcp_url=args.mcp_url,
            config_path=args.config,
            members_file=args.members_file,
            member_hint=args.member,
        )
        if args.list:
            receipt = run_list(catalog, raw_member=args.member)
        else:
            receipt = run_bind(
                catalog,
                raw_dir=args.dir,
                project_id=args.project_id,
                raw_member=args.member,
                mlflow_uri=args.mlflow_uri,
                mlflow_experiment=args.mlflow_experiment,
                force=args.force,
                dry_run=args.dry_run,
            )
    except InitError as exc:
        sys.stderr.write(json.dumps({'schema': RECEIPT_SCHEMA, 'ok': False, 'error': str(exc)}, ensure_ascii=False) + '\n')
        return exc.code
    except OSError as exc:
        sys.stderr.write(json.dumps({'schema': RECEIPT_SCHEMA, 'ok': False, 'error': f'文件系统错误：{exc}'}, ensure_ascii=False) + '\n')
        return 1

    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
