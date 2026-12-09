#!/usr/bin/env python3
"""Package the workflow and validate structure only; never run business commands."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid_constant(value):
        raise ValueError('Non-finite JSON number: ' + value)
    value = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique,
                       parse_constant=invalid_constant)
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object: ' + str(path))
    return value


def inside(base, relative):
    base = base.resolve()
    p = Path(relative)
    if p.is_absolute() or '..' in p.parts:
        raise ValueError('Unsafe package path: ' + str(relative))
    target = base / p
    try:
        target.resolve().relative_to(base)
    except ValueError:
        raise ValueError('Path escapes package: ' + str(relative)) from None
    if any(part.is_symlink() for part in [target, *target.parents] if part != base and base in part.parents):
        raise ValueError('Package inputs cannot be symlinks: ' + str(relative))
    return target


def context(root=ROOT):
    manifest = read(root / 'manifest.json')
    bundled = (root / 'source-info.json').is_file()
    repo = root.parents[1]
    policy = root / 'references/member-policy.md' if bundled else inside(repo, manifest['policy_source'])
    protocol = root / 'references/ingestion-protocol.md' if bundled else inside(repo, manifest['ingestion_protocol_source'])
    result = dict(mode='bundle' if bundled else 'source', policy=str(policy),
                  ingestion_protocol=str(protocol), version=manifest['version'],
                  policy_revision=manifest['policy_revision'], stages={})
    for item in manifest['stages']:
        name = item['skill']
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', name):
            raise ValueError('Invalid stage name')
        result['stages'][item['id']] = str(inside(root, 'stages/' + name + '/SKILL.md'))
    for name, source in manifest['dependencies'].items():
        directory = inside(root, 'dependencies/' + name) if bundled else inside(repo, source)
        result[name.replace('-', '_')] = str(directory / 'SKILL.md')
    result['training_access'] = str(root / 'dependencies/lab-mlflow/scripts/team_access.py' if bundled
                                    else inside(repo, manifest['training_access_source']))
    result['training_tracker'] = str(root / 'dependencies/lab-mlflow/scripts/tracking.py' if bundled
                                     else inside(repo, manifest['training_tracker_source']))
    return result


def validate(root=ROOT):
    m = read(root / 'manifest.json')
    if m['schema_version'] != 1 or m['name'] != 'sounex-skill':
        raise ValueError('Unsupported workflow manifest')
    ids = [s['id'] for s in m['stages']]
    if len(ids) != len(set(ids)) or len(ids) != 12:
        raise ValueError('Expected twelve distinct stages')
    info = context(root)
    paths = [root / 'SKILL.md', *(Path(p) for p in info['stages'].values()),
             Path(info['lab_mlflow']), Path(info['paper_curator'])]
    expected = ['sounex-skill', *(s['skill'] for s in m['stages']), 'lab-mlflow', 'paper-curator']
    for p, name in zip(paths, expected):
        text = p.read_text(encoding='utf-8')
        if not text.startswith('---\n') or not re.search(r'^name: ' + re.escape(name) + r'$', text, re.M):
            raise ValueError('Skill name mismatch: ' + str(p))
        if not re.search(r'^description: \S.+$', text, re.M):
            raise ValueError('Missing skill description: ' + str(p))
    for p in [info['policy'], info['ingestion_protocol'], info['training_access'], info['training_tracker'], root / 'agents/openai.yaml', root / 'references/execution.md',
              root / 'assets/project-config.example.json', root / 'assets/stage-report.md', root / 'assets/receipt.example.json']:
        if not Path(p).is_file():
            raise ValueError('Missing required resource: ' + str(p))
    if info['mode'] == 'bundle':
        receipt = read(root / 'source-info.json')
        actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()
                  and p.name != 'source-info.json' and '__pycache__' not in p.parts}
        if actual != set(receipt['files']):
            raise ValueError('Bundle file set differs from build receipt')
        for rel, expected_hash in receipt['files'].items():
            if hashlib.sha256(inside(root, rel).read_bytes()).hexdigest() != expected_hash:
                raise ValueError('Bundle content changed: ' + rel)
    return dict(valid=True, validation='structure_and_file_integrity_only', stages=len(ids), mode=info['mode'])


def files_in(directory):
    for p in sorted(directory.rglob('*')):
        if any(part.startswith('.') or part == '__pycache__' for part in p.relative_to(directory).parts):
            continue
        if p.is_symlink():
            raise ValueError('Dependency contains symlink: ' + str(p))
        if p.is_file():
            yield p


def build(output, root=ROOT):
    validate(root)
    info = context(root)
    if info['mode'] != 'source':
        raise ValueError('Rebuild from the source repository, not from an installed bundle')
    output = Path(output)
    if output.exists():
        raise ValueError('Output already exists; choose a new version/path')
    m = read(root / 'manifest.json')
    contents = {}
    for name in ['SKILL.md', 'manifest.json']:
        contents[name] = (root / name).read_bytes()
    for name in ['stages', 'scripts', 'assets', 'references', 'agents']:
        for p in files_in(root / name):
            contents[p.relative_to(root).as_posix()] = p.read_bytes()
    contents['references/member-policy.md'] = Path(info['policy']).read_bytes()
    contents['references/ingestion-protocol.md'] = Path(info['ingestion_protocol']).read_bytes()
    # Keep the three live standards next to the current intake guide for offline use.
    docs = Path(info['ingestion_protocol']).parent
    contents['references/asset-ledger-sync.md'] = inside(docs, 'asset-ledger-sync.md').read_text(encoding='utf-8').replace(
        '(incoming-guide.md)', '(ingestion-protocol.md)').encode('utf-8')
    for name in ('resource-card-standard.md', 'resource-reconciliation.md', 'resource-card-review.md'):
        contents['references/' + name] = inside(docs, name).read_bytes()
    for name in ('card_provenance.py', 'dataset_cards.py', 'resource_curation.py', 'resource_reconcile.py', 'resource_workflow.py', 'resource_library.py', 'shared_assets.py'):
        contents['dependencies/resource-maintenance/' + name] = inside(docs.parent, name).read_bytes()
    contents['dependencies/resource-maintenance/resource_model_api.py'] = inside(root.parents[1], 'research-progress-next/research_weekly/model_api.py').read_bytes()
    for name in ('resource-card-workflow.example.json', 'research-resource-cards.service', 'research-resource-cards.timer', 'resource-reconciliation.example.json', 'research-resource-reconcile.service', 'research-resource-reconcile.timer'):
        contents['assets/' + name] = inside(docs.parent, 'deploy/' + name).read_bytes()
    for name in ('datasets', 'models', 'bench'):
        contents['references/intake/' + name + '.md'] = inside(docs, 'intake/' + name + '.md').read_bytes()
    for name in m['dependencies']:
        dependency = Path(info[name.replace('-', '_')]).parent
        for p in files_in(dependency):
            contents['dependencies/' + name + '/' + p.relative_to(dependency).as_posix()] = p.read_bytes()
    contents['dependencies/lab-mlflow/scripts/team_access.py'] = Path(info['training_access']).read_bytes()
    contents['dependencies/lab-mlflow/scripts/tracking.py'] = Path(info['training_tracker']).read_bytes()
    try:
        revision = subprocess.check_output(['git', '-C', str(root.parents[1]), 'rev-parse', 'HEAD'], universal_newlines=True, stderr=subprocess.DEVNULL).strip()
        dirty = bool(subprocess.check_output(['git', '-C', str(root.parents[1]), 'status', '--porcelain'], universal_newlines=True))
    except (OSError, subprocess.CalledProcessError):
        revision, dirty = None, None
    receipt = dict(schema_version=1, version=m['version'], policy_revision=m['policy_revision'],
                   source_commit=revision, working_tree_dirty=dirty,
                   files={name: hashlib.sha256(raw).hexdigest() for name, raw in sorted(contents.items())})
    contents['source-info.json'] = (json.dumps(receipt, ensure_ascii=False, indent=2) + '\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, raw in sorted(contents.items()):
            # Use the policy release date so identical inputs produce identical ZIP bytes.
            date = datetime.strptime(m['policy_revision'], '%Y-%m-%d')
            item = zipfile.ZipInfo('sounex-skill/' + name, (date.year, date.month, date.day, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, raw, compress_type=zipfile.ZIP_DEFLATED)
    return dict(output=str(output.resolve()), files=len(contents), source_commit=revision, working_tree_dirty=dirty)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def positive(value):
    return type(value) is int and value > 0


def check_config(value, training=False):
    if value.get('schema_version') != 1:
        raise ValueError('Unsupported configuration')
    for key in ['project_root', 'project_id', 'member_id', 'linux_user', 'node', 'report_dir']:
        if not nonempty(value.get(key)):
            raise ValueError('Missing project configuration: ' + key)
    if not (Path(value['project_root']).is_absolute() or PurePosixPath(value['project_root']).is_absolute()):
        raise ValueError('project_root must be absolute')
    paths = value.get('paths')
    if not isinstance(paths, dict):
        raise ValueError('Configuration paths must be an object')
    for key in ['datasets', 'models', 'bench']:
        path = paths.get(key)
        if not nonempty(path) or not (Path(path).is_absolute() or PurePosixPath(path).is_absolute()):
            raise ValueError('Missing absolute deployment path: ' + key)
    if training:
        policy = value.get('checkpoint_policy') or {}
        if not isinstance(policy, dict):
            raise ValueError('Checkpoint policy must be an object')
        if not all(nonempty(policy.get(k)) for k in ['save_trigger', 'recovery_requirements', 'retention_and_review']):
            raise ValueError('Training requires a declared save, recovery and retention policy')
        for key in ['max_count', 'max_total_bytes']:
            if policy.get(key) is not None and not positive(policy[key]):
                raise ValueError('Checkpoint budgets must be positive integers or null: ' + key)
        if not (positive(policy.get('max_count')) or positive(policy.get('max_total_bytes'))):
            raise ValueError('Training requires a checkpoint count or byte budget')
        if not isinstance(policy.get('roles'), list) or not policy['roles'] or not all(nonempty(v) for v in policy['roles']):
            raise ValueError('Declare checkpoint roles')
    return dict(valid=True, validation='structure_only', training_checks=training)


def iso_time(value):
    if hasattr(datetime, 'fromisoformat'):
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    # The nodes still supply Python 3.6 as /usr/bin/python3.
    value = re.sub(r'([+-]\d\d):(\d\d)$', r'\1\2', value.replace('Z', '+0000'))
    for layout in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z',
                   '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d'):
        try:
            return datetime.strptime(value, layout)
        except ValueError:
            continue
    raise ValueError('Invalid ISO date/time')


def check_receipt(value, root=ROOT):
    m = read(root / 'manifest.json')
    if value.get('schema_version') != 1 or value.get('policy_revision') != m['policy_revision']:
        raise ValueError('Receipt policy version mismatch')
    if value.get('stage') not in {s['id'] for s in m['stages']}:
        raise ValueError('Unknown stage')
    for key in ['project_id', 'member_id', 'observed_at']:
        if not nonempty(value.get(key)):
            raise ValueError('Missing receipt field: ' + key)
    when = iso_time(value['observed_at'])
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError('Receipt time needs a timezone')
    status = value.get('status')
    if status not in {'complete', 'needs_information', 'blocked', 'partial'}:
        raise ValueError('Unknown receipt status')
    if not isinstance(value.get('scope'), list) or not value['scope'] or not all(nonempty(x) for x in value['scope']):
        raise ValueError('Receipt must declare its actual scope')
    for key in ['evidence', 'findings', 'outputs']:
        if not isinstance(value.get(key), list):
            raise ValueError('Receipt needs a list: ' + key)
    for item in value['evidence']:
        if not isinstance(item, dict) or not all(nonempty(item.get(k)) for k in ['check', 'reference', 'result']):
            raise ValueError('Evidence requires check, reference and result')
        if item['result'] not in {'pass', 'fail', 'not_checked', 'observed'}:
            raise ValueError('Unknown evidence result')
    for item in value['findings']:
        if not isinstance(item, dict) or item.get('severity') not in {'blocking', 'followup'} or not all(nonempty(item.get(k)) for k in ['description', 'owner', 'review_date']):
            raise ValueError('Findings require severity, description, owner and review date')
        iso_time(item['review_date'])
    if not all(nonempty(x) for x in value['outputs']):
        raise ValueError('Output references must be nonempty strings')
    if status == 'complete':
        if not value['evidence'] or any(x['result'] in {'fail', 'not_checked'} for x in value['evidence']) or any(x['severity'] == 'blocking' for x in value['findings']):
            raise ValueError('Complete requires evidence without failed, unchecked or blocking items')
    elif not nonempty(value.get('next_owner')):
        raise ValueError('Incomplete work needs a next owner')
    return dict(valid=True, validation='structure_only', stage=value['stage'], status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command')
    sub.required = True
    sub.add_parser('context')
    sub.add_parser('validate')
    p = sub.add_parser('build'); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('check-config'); p.add_argument('file', type=Path); p.add_argument('--training', action='store_true')
    p = sub.add_parser('check-receipt'); p.add_argument('file', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'context': result = context()
        elif args.command == 'validate': result = validate()
        elif args.command == 'build': result = build(args.output)
        elif args.command == 'check-config': result = check_config(read(args.file), args.training)
        else: result = check_receipt(read(args.file))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, 'ERROR: ' + str(exc) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
