"""Audit published card metadata without scanning disks or writing Feishu."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dataset_cards import FIELD_LABELS, finalize_cards
from resource_library import library_payload, query_library


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'data')
    parser.add_argument('--snapshot', type=Path, help='Saved authorized /api/platform/library response, including runtime shared assets')
    parser.add_argument('--format', choices=('json', 'markdown'), default='json')
    args = parser.parse_args()
    payload = json.loads(args.snapshot.read_text()) if args.snapshot else library_payload(args.data_dir)
    finalize_cards(payload)
    report = query_library(payload, view='audit')
    if args.format == 'json':
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    clean = lambda value: str(value).replace('|', '\\|').replace('\n', ' ')
    print('# 资源卡待补清单\n\n' + report['note'])
    print(f"\n共 {len(report['items'])} 张卡片。未填写、明确待确认、误填的纯日期均按缺失处理。\n")
    print('| 信息项 | 缺失卡片数 |\n| --- | ---: |')
    for field, count in sorted(payload['card_audit']['missing_counts'].items(), key=lambda pair: -pair[1]):
        print(f'| {FIELD_LABELS.get(field, field)} | {count} |')
    print('\n## 逐卡清单\n\n| 资源 ID | 名称 | 类型 | 待补内容 |\n| --- | --- | --- | --- |')
    for row in report['items']:
        print('| ' + ' | '.join(clean(v) for v in [row['id'], row['title'], row['kind'],
              '、'.join(v['label'] for v in row['missing']) or '核心字段已填写，仍须核对来源']) + ' |')


if __name__ == '__main__':
    main()
