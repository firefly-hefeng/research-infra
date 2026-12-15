"""Refresh the canonical Feishu view on the server, retaining the last good view."""
import argparse
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from . import team_framework
from .core import child, load_config, locked, now, read_text, write_json
from .members import split_member_names

DEFAULT_API_BASE = 'https://open.feishu.cn/open-apis'
_MULTI_SPLIT_RE = re.compile(r'[、，,;；\n]+')


class SyncError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _api_base(cfg):
    raw = (cfg.get('framework_sync', {}) or {}).get('api_base')
    if not raw:
        return None
    if not isinstance(raw, str) or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise SyncError('飞书接口地址格式无效')
    base = raw.rstrip('/')
    if base == DEFAULT_API_BASE:
        return None
    parsed = urlsplit(base)
    if (cfg.get('demo') is True and parsed.scheme == 'http'
            and parsed.hostname in ('127.0.0.1', 'localhost')
            and parsed.port is not None and parsed.username is None and parsed.password is None
            and not parsed.query and not parsed.fragment):
        return base
    raise SyncError('飞书接口地址不受支持')


def _request(path, token=None, payload=None, *, api_base=None):
    headers = {'Content-Type': 'application/json; charset=utf-8'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    origin = (api_base or DEFAULT_API_BASE).rstrip('/')
    req = Request(origin + path, headers=headers,
                  data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with build_opener(NoRedirect()).open(req, timeout=25) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise SyncError('飞书响应超过大小限制')
        body = json.loads(raw)
        if body.get('code') != 0:
            # The remote message can contain credentials or personal input. Retain only code.
            raise SyncError('飞书接口未成功，错误码 ' + str(body.get('code'))[:20])
        return body
    except HTTPError as exc:
        code = None
        try:
            code = json.loads(exc.read(40_000)).get('code')
        except (ValueError, OSError):
            pass
        if code == 99991672:
            raise SyncError('飞书应用缺少多维表格读取权限（99991672）') from None
        raise SyncError(f'飞书请求失败（HTTP {exc.code}，接口错误码 {code}）') from None
    except (URLError, OSError, json.JSONDecodeError) as exc:
        raise SyncError('飞书接口暂不可用：' + type(exc).__name__) from None


def _call(path, token=None, payload=None, *, api_base=None):
    if api_base is None:
        return _request(path, token=token, payload=payload)
    return _request(path, token=token, payload=payload, api_base=api_base)


def _pages(path, token, *, api_base=None, **query):
    result, seen = [], set()
    for _ in range(100):
        data = _call(path + '?' + urlencode({'page_size': 100, **query}), token, api_base=api_base).get('data', {})
        items = data.get('items')
        if not isinstance(items, list):
            raise SyncError('飞书分页结果无效')
        result.extend(items)
        if not data.get('has_more'):
            return result
        cursor = data.get('page_token')
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise SyncError('飞书分页未完成')
        seen.add(cursor)
        query['page_token'] = cursor
    raise SyncError('飞书分页超过上限')


def _text(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        if not value:
            return ''
        if all(isinstance(item, dict) and ('name' in item or 'en_name' in item or 'label' in item)
               and 'text' not in item for item in value):
            return '、'.join(part for part in (_text(item).strip() for item in value) if part)
        return ''.join(_text(item) for item in value)
    if isinstance(value, dict):
        if isinstance(value.get('text'), str):
            return value['text'] or (value['link'] if isinstance(value.get('link'), str) else '')
        for key in ('name', 'en_name', 'label', 'link', 'full_address'):
            if isinstance(value.get(key), str):
                return value[key]
        if 'value' in value:
            return _text(value['value'])
        if not value:
            return ''
    raise SyncError('飞书字段类型变化，需要核对')


def _split_multi(text, *, is_members=False):
    if is_members:
        return split_member_names(text)
    result, seen = [], set()
    for part in _MULTI_SPLIT_RE.split(text):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _multiple(value, *, is_members=False):
    if value is None:
        return []
    if isinstance(value, bool):
        return ['true' if value else 'false']
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, str):
        return _split_multi(value, is_members=is_members)
    if isinstance(value, dict):
        if 'value' in value and not any(k in value for k in ('text', 'name', 'en_name', 'label')):
            return _multiple(value['value'], is_members=is_members)
        if isinstance(value.get('name'), str) and 'text' not in value:
            return _split_multi(value['name'], is_members=is_members)
        if isinstance(value.get('en_name'), str) and 'text' not in value:
            return _split_multi(value['en_name'], is_members=is_members)
        if isinstance(value.get('label'), str) and 'text' not in value:
            return _split_multi(value['label'], is_members=is_members)
        return _split_multi(_text(value), is_members=is_members)
    if isinstance(value, list):
        if not value:
            return []
        if all(isinstance(item, dict) and ('text' in item or 'link' in item)
               and not ('name' in item and 'text' not in item) for item in value):
            return _split_multi(''.join(_text(item) for item in value), is_members=is_members)
        items, seen = [], set()
        for entry in value:
            for part in _multiple(entry, is_members=is_members):
                if part not in seen:
                    seen.add(part)
                    items.append(part)
        return items
    raise SyncError('飞书多选字段类型变化，需要核对')


def fetch(cfg):
    settings = cfg.get('framework_sync', {}) or {}
    existing = {}
    state_path = child(cfg['roots']['state'], team_framework.FILE_NAME)
    if state_path.is_file():
        try:
            existing = json.loads(read_text(state_path, 2_000_000))
        except (OSError, ValueError):
            existing = {}
    source = settings.get('source_url') or existing.get('source_url')
    if not source:
        raise SyncError('未配置飞书模型能力主表链接')
    target = team_framework.source_info(source, cfg=cfg)
    base, table_id, view_id = target['base_token'], target['table_id'], target['view_id']
    api_base = _api_base(cfg)
    app_id = os.environ.get(settings.get('app_id_env', 'RMP_FEISHU_APP_ID'))
    secret = os.environ.get(settings.get('app_secret_env', 'RMP_FEISHU_APP_SECRET'))
    if not app_id or not secret:
        raise SyncError('服务器未配置飞书读取凭证')
    token = _call('/auth/v3/tenant_access_token/internal', payload={
        'app_id': app_id, 'app_secret': secret}, api_base=api_base).get('tenant_access_token')
    if not isinstance(token, str) or not token:
        raise SyncError('未取得飞书读取令牌')
    prefix = f'/bitable/v1/apps/{base}/tables/{table_id}'
    fields = _pages(prefix + '/fields', token, api_base=api_base, view_id=view_id)
    by_name = {f['field_name']: f for f in fields if isinstance(f, dict) and f.get('field_name')}

    def options(name):
        field = by_name.get(name)
        raw_opts = (field or {}).get('property') or {}
        opts = raw_opts.get('options') if isinstance(raw_opts, dict) else None
        if not isinstance(opts, list) or not opts:
            raise SyncError(f'飞书视图缺少分类选项字段：{name}')
        return [{'id': o['id'], 'label': o['name']} for o in opts]

    records = []
    for row in _pages(prefix + '/records', token, api_base=api_base, view_id=view_id):
        raw = row.get('fields') or {}
        normalized = {
            name: (_multiple(raw.get(name), is_members=(key == 'members'))
                   if key in ('products', 'members') else _text(raw.get(name)))
            for key, name in team_framework.PROJECT_FIELDS.items()
        }
        for name in (team_framework.GROUP_FIELD, team_framework.SECTION_FIELD):
            normalized[name] = _text(raw.get(name))
        records.append({'id': row['record_id'], 'fields': normalized})
    view_name = settings.get('view_name') or existing.get('view_name') or '模型能力主表'
    snapshot = {'schema_version': 1, 'source_url': source,
                'view_name': view_name, 'group_field': team_framework.GROUP_FIELD,
                'observed_at': now(cfg).isoformat(), 'levels': options(team_framework.GROUP_FIELD),
                'sections': options(team_framework.SECTION_FIELD), 'records': records}
    result = team_framework.project_view(snapshot, cfg=cfg)
    if not result['project_count']:
        raise SyncError('飞书返回空项目列表，保留上次成功数据')
    encoded = (json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(encoded) > team_framework.MAX_SNAPSHOT_BYTES:
        raise SyncError('飞书项目快照超过大小限制，保留上次成功数据')
    return snapshot


def sync(cfg):
    """Called by the scheduled collector, never by a public GET request."""
    if not cfg.get('framework_sync', {}).get('enabled'):
        return {'status': 'disabled'}
    with locked(cfg, 'team-framework-sync'):
        result = {'attempted_at': now(cfg).isoformat()}
        try:
            snapshot = fetch(cfg)
            view = team_framework.install(cfg['roots']['state'], snapshot, cfg=cfg)
            mapping_aligned = False
            try:
                from . import project_mapping
                mapping_aligned = project_mapping.align_with_framework(cfg) is not None
            except Exception:
                mapping_aligned = False
            result.update(status='ready', observed_at=view['observed_at'],
                          revision=view['revision'], project_count=view['project_count'],
                          placeholder_count=view['placeholder_count'],
                          skipped_count=len(view['skipped_rows']),
                          skipped_rows=view['skipped_rows'],
                          warnings=view['warnings'],
                          mapping_aligned=mapping_aligned)
        except (SyncError, KeyError, TypeError, ValueError, OSError) as exc:
            current = team_framework.read(cfg)
            result.update(status='cached' if current['state'] == 'ready' else 'unavailable',
                          observed_at=current.get('observed_at'), revision=current.get('revision'),
                          error=str(exc)[:200] if isinstance(exc, SyncError) else type(exc).__name__)
        write_json(child(cfg['roots']['state'], 'team-framework-sync.json'), result)
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    print(json.dumps(sync(load_config(args.config)), ensure_ascii=False))
