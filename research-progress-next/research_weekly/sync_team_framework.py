"""Capture the selected Feishu view on the signed-in workstation, or install its reviewed export."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen
from uuid import uuid4

from . import team_framework as framework


def capture(url, port, tab_id=None, *, cfg=None):
    info = framework.source_info(url, cfg=cfg)
    session = 'progress-framework-' + uuid4().hex

    def call(action, args):
        body = json.dumps({'action': action, 'args': args, 'session': session}).encode()
        req = Request(f'http://127.0.0.1:{port}/command', body, {'Content-Type': 'application/json'})
        with urlopen(req, timeout=30) as response:
            raw = response.read(3_000_001)
        if len(raw) > 3_000_000:
            raise ValueError('视图超过单次采集容量')
        data = json.loads(raw)
        if not data.get('ok'):
            raise ValueError('浏览器读取未完成，请检查团队工作站的浏览器连接与飞书登录')
        return data['data']

    tabs = call('list_browser_tabs', {})['tabs']
    matches = [tab for tab in tabs if tab['url'].split('#')[0] == url and
               (tab_id is None or tab['tabId'] == tab_id)]
    if len(matches) > 1:
        raise ValueError('多个标签页打开了同一视图，请刷新目标页并用 --tab-id 指定，避免导入旧分类')
    chosen = matches[0] if matches else None
    if chosen is None:
        raise ValueError('请在已登录浏览器打开指定飞书视图后重试')
    call('attach_tab', {'tabId': chosen['tabId']})
    try:
        # The grid is rendered in canvas. Use the view's own loaded row order and option metadata.
        js = """(() => {
          const [url, tableId, viewId, groupName, sectionName, names] = TARGET;
          if (location.href.split('#')[0] !== url || window.bitableStore?.getActiveTableId() !== tableId)
            throw new Error('view changed');
          const table = bitableStore.base.getTableById(tableId);
          const view = table.getViewById(viewId);
          const fields = new Map(table.getFieldIds().map(id => {
            const f = table.getFieldById(id); return [f.name, f];
          }));
          const grouping = view.getGroupInfos();
          if (grouping.length !== 1 || grouping[0].fieldId !== fields.get(groupName).id)
            throw new Error('grouping changed');
          const options = field => field.property.options.map(({id, name}) => ({id, label: name}));
          const levels = options(fields.get(groupName));
          if (grouping[0].desc) levels.reverse();
          const ids = view.getVisibleRecords();
          if (ids.length !== view.getAllRecordsCount() || table.getLoadedRecordCount() !== table.getRecordCount())
            throw new Error('expand all groups and load all records');
          const records = ids.map(id => {
            const entry = {};
            for (const name of names) {
              const f = fields.get(name);
              const value = table.getCellValue(id, f.id);
              if (f.type === 3 || f.type === 4) {
                const byId = new Map(f.property.options.map(o => [o.id, o.name]));
                const label = key => { if (!byId.has(key)) throw new Error('unknown option'); return byId.get(key); };
                entry[name] = f.type === 4 ? (value || []).map(label) : (value ? label(value) : '');
              } else if (f.type === 1) entry[name] = (value || []).map(v => v.text || '').join('');
              else throw new Error('field type changed');
            }
            return {id, fields:entry};
          });
          return JSON.stringify({schema_version:1, source_url:url, view_name:view.name,
            group_field:groupName, observed_at:new Date().toISOString(), levels,
            sections:options(fields.get(sectionName)), records});
        })()"""
        names = [*framework.PROJECT_FIELDS.values(), framework.GROUP_FIELD, framework.SECTION_FIELD]
        args = [url, info['table_id'], info['view_id'], framework.GROUP_FIELD, framework.SECTION_FIELD, names]
        value = call('evaluate', {'code': js.replace('TARGET', json.dumps(args, ensure_ascii=False))})
        if value.get('type') != 'string':
            raise ValueError('飞书视图结构已改变或数据未加载完整，未替换快照')
        snapshot = json.loads(value['value'])
        framework.project_view(snapshot, cfg=cfg)
        return snapshot
    finally:
        call('close_session', {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    export = commands.add_parser('export')
    export.add_argument('--url', required=True)
    export.add_argument('--out', required=True, type=Path)
    export.add_argument('--port', type=int, default=10086)
    export.add_argument('--tab-id', type=int, help='选择已刷新且完整加载的源标签页')
    install = commands.add_parser('install')
    install.add_argument('--config', required=True)
    install.add_argument('--file', required=True, type=Path)
    args = parser.parse_args()
    if args.action == 'export':
        snapshot = capture(args.url, args.port, args.tab_id)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=args.out.parent, encoding='utf8', delete=False) as tmp:
            name = tmp.name
            json.dump(snapshot, tmp, ensure_ascii=False)
        try:
            os.replace(name, args.out)
        finally:
            Path(name).unlink(missing_ok=True)
        result = framework.project_view(snapshot)
    else:
        from .core import load_config, read_text
        cfg = load_config(args.config)
        result = framework.install(cfg['roots']['state'],
                                   json.loads(read_text(args.file, 2_000_000)), cfg=cfg)
    print(f"{result['view_name']} · {len(result['levels'])} 层 · {result['project_count']} 个具名项目")


if __name__ == '__main__':
    main()
