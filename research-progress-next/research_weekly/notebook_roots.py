"""Build the private collector registry from the reviewed, owner-labelled inventory."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re

from .core import load_config, write_json
from .members import name_key
from .notebook_projects import _inventory_rows, project_memberships


def build_registry(rows, projects, shared_prefixes=()):
    rows = iter(rows)
    required = {'候选编号', '来源账号', '项目负责人', '实验来源目录（主机及完整路径）'}
    headers = next((r for r in rows if required.issubset(r)), None)
    if headers is None:
        raise ValueError('项目总表缺少来源目录或负责人列')
    projects_by_id = {p['id']: p for p in projects}
    roots = {}
    for values in rows:
        if not any(values):
            continue
        row = dict(zip(headers, values))
        pid = str(row.get('归并后项目 ID（填写）') or row['候选编号'] or '').strip()
        account = str(row['来源账号'] or '').strip()
        owner = name_key(str(row['项目负责人'] or '').strip())
        matches = [p['id'] for p in projects_by_id.get(pid, {}).get('members', [])
                   if name_key(p['name']) == owner]
        if not account or len(matches) != 1:
            raise ValueError(f'{pid} 未找到唯一的已登记负责人')
        lines = str(row['实验来源目录（主机及完整路径）'] or '').strip().splitlines()
        if not lines:
            raise ValueError(f'{pid} 未填写来源目录')
        for line in lines:
            match = re.fullmatch(r'(47|101)\s+(/[^\x00-\x1f]+)', line.strip())
            if not match:
                raise ValueError(f'{pid} 的节点或来源目录无效')
            node, raw = match.groups()
            path = PurePosixPath(raw)
            if (str(path) != raw or '..' in path.parts or len(path.parts) < 5
                    or path.parts[:3] not in (('/', 'data', 'users'), ('/', 'data', 'share'))):
                raise ValueError(f'{pid} 目录需要定位到 /data 下的单个成员项目')
            # Only directories on a separately verified common mount share an identity across nodes.
            shared = any(PurePosixPath(prefix) in path.parents for prefix in shared_prefixes)
            key = ('shared' if shared else node, raw)
            item = {'node': node, 'path': raw, 'member_id': matches[0], 'project_id': pid}
            other = roots.get(key)
            if other and (other['project_id'], other['member_id']) != (pid, matches[0]):
                raise ValueError(f'{pid} 的目录已有其他归属')
            if not other or node == '101':
                roots[key] = item
    if not roots:
        raise ValueError('没有已登记的项目目录')
    return {'schema_version': 1, 'roots': sorted(roots.values(), key=lambda r: (r['node'], r['path']))}


def pin_aliases(registry, aliases):
    """Resolve only reviewed, exact root aliases inside the same member subtree at registration."""
    roots = {(r['node'],r['path']):r for r in registry['roots']}
    for alias in aliases:
        key = (alias['node'],alias['path'])
        if key not in roots:
            raise ValueError('目录别名不在原始登记范围内')
        source = Path(alias['path'])
        target = Path(alias['target'])
        if (not source.is_symlink() or source.resolve(strict=True) != target
                or target == source.parent or source.parent not in target.parents or not target.is_dir()):
            raise ValueError('已复核的目录别名指向发生改变')
        if (key[0],str(target)) in roots:
            raise ValueError('别名的实际目录已另行登记')
        item = roots.pop(key)
        roots[(key[0],str(target))] = {**item, 'path':str(target), 'source_alias':str(source)}
    return {**registry, 'roots':sorted(roots.values(),key=lambda r:(r['node'],r['path']))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--inventory', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--shared-prefix', action='append', default=[],
                        help='已核验两台节点使用同一文件系统的绝对挂载点')
    parser.add_argument('--pinned-aliases', type=Path, help='可选的经核对节点、来源别名和实际目录 JSON 清单；在能访问这些目录的主机运行')
    args = parser.parse_args()
    projects = project_memberships(load_config(args.config))
    registry = build_registry(_inventory_rows(args.inventory), projects, args.shared_prefix)
    if args.pinned_aliases:
        registry = pin_aliases(registry,json.loads(args.pinned_aliases.read_text(encoding="utf8")))
    write_json(args.out, registry)
    print(f"已核对并导出 {len(registry['roots'])} 个项目根目录")


if __name__ == '__main__':
    main()
