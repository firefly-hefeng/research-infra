#!/usr/bin/env python3
"""Read and reconcile one published project card through the existing Sounex MCP."""
import argparse
import json
from pathlib import Path
import re
import sys


class Changed(ValueError):
    """Sources changed between pages."""


def _snapshot(fetch, project_id, limit, records):
    offset, pages, snapshot = 0, 0, None
    rows = {}
    while True:
        reply = fetch(project_id, offset, limit)
        if reply.get('status') != 'ok':
            raise ValueError('平台响应不完整，本次未核实全卡。')
        data = reply['data']
        if data.get('found') is False or data.get('project', {}).get('id') != project_id:
            raise ValueError('未找到请求的项目，或返回的项目 ID 不符。')
        totals = data.get('counts')
        if (not data.get('revision') or not isinstance(totals, dict) or not totals
                or any(type(n) is not int or n < 0 for n in totals.values())
                or data.get('offset') != offset or data.get('limit') != limit
                or 'next_offset' not in data):
            raise ValueError('缺少有效的版本、总数或分页信息。')
        versions = {k: v for k, v in data.items() if k == 'revision' or k.endswith('_revision')}
        mark = (versions, totals, data.get('mlflow_archive_status'))
        if snapshot is None:
            snapshot = mark
            summary = {k: data[k] for k in ('project', 'evaluation', 'mode', 'project_url',
                       'notebook_url', 'notebooks_url', 'limitations', 'mlflow_archive_status') if k in data}
            counts = dict.fromkeys(totals, 0)
            if records:
                rows = {k: [] for k in totals}
        elif mark != snapshot:
            raise Changed('翻页期间来源版本、归档状态或条数发生变化。')
        pages += 1
        for key, total in totals.items():
            page = data.get(key)
            if not isinstance(page, list) or len(page) != min(limit, max(total-offset, 0)):
                raise ValueError('证据分类缺页或条数不符：' + key)
            counts[key] += len(page)
            if records:
                rows[key].extend(page)
        expected = offset + limit if any(n > offset + limit for n in totals.values()) else None
        if data['next_offset'] != expected:
            raise ValueError('服务端下一页与各类证据总数不符。')
        if expected is None:
            if counts != totals:
                raise ValueError('按类汇总与平台计数不符。')
            summary.update(pages=pages, counts=counts, revisions=versions)
            if records:
                summary['records'] = rows
            return summary
        offset = expected


def read_project(fetch, project_id, limit=20, records=False):
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,180}', project_id) or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('请输入有效项目编号及 1–50 的每页条数。')
    try:
        return _snapshot(fetch, project_id, limit, records)
    except Changed:
        return _snapshot(fetch, project_id, limit, records)


def main():
    parser = argparse.ArgumentParser(description='按证据类型核对完整项目卡，不改项目或客户端配置。')
    parser.add_argument('project_id')
    parser.add_argument('--limit', type=int, default=20)
    parser.add_argument('--records', action='store_true', help='同时输出各类可见记录；默认仅输出卡片摘要及逐类总数')
    args = parser.parse_args()
    # The installed bootstrap provides the same MCP transport used by configure's connection check.
    share = Path('/data/share/tools/sounex-skill')
    if not (share / 'configure.py').is_file():
        parser.exit(1, '请在已接入 Sounex 的 101 或 47 服务器执行。\n')
    sys.path.insert(0, str(share))
    import configure
    configure.require_server()
    send = configure.http_messages(configure.LOOPBACK)
    configure.rpc(send, 1, 'initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                  'clientInfo': {'name': 'sounex-project-evidence', 'version': '1'}})
    send({'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}})
    from itertools import count
    identifiers = count(2)

    def fetch(project_id, offset, limit):
        result = configure.rpc(send, next(identifiers), 'tools/call', {'name': 'project_context',
                               'arguments': dict(project_id=project_id, offset=offset, limit=limit)})
        if result.get('isError'):
            raise ValueError('成员 MCP 未能读取所选项目卡。')
        return result.get('structuredContent') or json.loads(result['content'][0]['text'])

    print(json.dumps(read_project(fetch, args.project_id, args.limit, args.records), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (KeyError, ValueError, OSError) as exc:
        sys.exit('未完成项目卡回读：' + str(exc))
