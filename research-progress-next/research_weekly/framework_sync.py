"""Refresh the canonical Feishu view on the server, retaining the last good view."""
import argparse
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

from . import team_framework
from .core import child, load_config, locked, now, read_text, write_json


class SyncError(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(path, token=None, payload=None):
    headers = {'Content-Type': 'application/json; charset=utf-8'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = Request('https://open.feishu.cn/open-apis' + path, headers=headers,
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


def _pages(path, token, **query):
    result, seen = [], set()
    for _ in range(100):
        data = _request(path + '?' + urlencode({'page_size': 100, **query}), token).get('data', {})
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
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ''.join(_text(item) for item in value)
    if isinstance(value, dict) and isinstance(value.get('text'), str):
        return value['text']
    raise SyncError('飞书字段类型变化，需要核对')


def _multiple(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise SyncError('飞书多选字段类型变化，需要核对')
    return [item if isinstance(item, str) else item['name'] for item in value]


def fetch(cfg):
    settings = cfg.get('framework_sync', {})
    existing = json.loads(read_text(child(cfg['roots']['state'], team_framework.FILE_NAME), 2_000_000))
    source = settings.get('source_url') or existing['source_url']
    base = team_framework.source_base(source)
    app_id = os.environ.get(settings.get('app_id_env', 'RMP_FEISHU_APP_ID'))
    secret = os.environ.get(settings.get('app_secret_env', 'RMP_FEISHU_APP_SECRET'))
    if not app_id or not secret:
        raise SyncError('服务器未配置飞书读取凭证')
    token = _request('/auth/v3/tenant_access_token/internal', payload={
        'app_id': app_id, 'app_secret': secret}).get('tenant_access_token')
    if not isinstance(token, str) or not token:
        raise SyncError('未取得飞书读取令牌')
    prefix = f'/bitable/v1/apps/{base}/tables/{team_framework.TABLE_ID}'
    fields = _pages(prefix + '/fields', token, view_id=team_framework.VIEW_ID)
    by_name = {f['field_name']: f for f in fields}
    def options(name):
        return [{'id': o['id'], 'label': o['name']}
                for o in by_name[name]['property']['options']]
    records = []
    for row in _pages(prefix + '/records', token, view_id=team_framework.VIEW_ID):
        raw = row['fields']
        normalized = {name: (_multiple(raw.get(name)) if key in ('products', 'members')
                             else _text(raw.get(name))) for key, name in team_framework.PROJECT_FIELDS.items()}
        for name in (team_framework.GROUP_FIELD, team_framework.SECTION_FIELD):
            normalized[name] = _text(raw.get(name))
        records.append({'id': row['record_id'], 'fields': normalized})
    snapshot = {'schema_version': 1, 'source_url': source,
                'view_name': existing['view_name'], 'group_field': team_framework.GROUP_FIELD,
                'observed_at': now(cfg).isoformat(), 'levels': options(team_framework.GROUP_FIELD),
                'sections': options(team_framework.SECTION_FIELD), 'records': records}
    result = team_framework.project_view(snapshot)
    if not result['project_count']:
        raise SyncError('飞书返回空项目列表，保留上次成功数据')
    return snapshot


def sync(cfg):
    """Called by the scheduled collector, never by a public GET request."""
    if not cfg.get('framework_sync', {}).get('enabled'):
        return {'status': 'disabled'}
    with locked(cfg, 'team-framework-sync'):
        result = {'attempted_at': now(cfg).isoformat()}
        try:
            snapshot = fetch(cfg)
            view = team_framework.install(cfg['roots']['state'], snapshot)
            result.update(status='ready', observed_at=view['observed_at'],
                          revision=view['revision'], project_count=view['project_count'])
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
