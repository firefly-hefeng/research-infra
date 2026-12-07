"""Exercise directory tracking through the same scan, import and notebook HTTP path."""
import json
import subprocess
import sys

from research_weekly import experiment_collector as collector, experiment_observations as index
from research_weekly.experiment_formats import parse_record
from test_notebooks import BASE, setup_notebook
from test_system import env
from test_experiment_observations import public_files


def test_plain_logs_have_real_axes_and_drop_sample_rows():
    row = parse_record('train.log', b'''step=1 loss=1.0 learning_rate=0.0001
step=2 loss=0.5 eval/accuracy=0.75
sample_id=private-record step=3 loss=999
step=4 loss=nan api_key=secret
Training completed.
''')
    assert row['state'] == 'finished'
    assert row['metrics']['loss'] == .5
    assert row['history']['loss'] == [
        {'axis': 'step', 'step': 1., 'value': 1.}, {'axis': 'step', 'step': 2., 'value': .5}]
    assert row['metrics']['eval/accuracy'] == .75
    assert 'secret' not in json.dumps(row) and 'private-record' not in json.dumps(row)
    assert parse_record('training.log', b'loss=0.8\nloss=0.2\n', tail=True)['history'] == {}
    partial = parse_record('train.log', b'step=1 loss=0.8\nstep=2 loss=0.')
    assert partial['truncated'] and partial['metrics']['loss'] == .8


def test_script_to_scan_to_versions_without_mlflow(env, monkeypatch, tmp_path, public_files):
    cfg, app = setup_notebook(env, monkeypatch)
    run = tmp_path / 'runs' / 'baseline'
    run.mkdir(parents=True)
    script = tmp_path / 'test_training.py'
    script.write_text("""from pathlib import Path
import json, sys
run = Path(sys.argv[1])
step = int(sys.argv[2])
(run/'training_args.json').write_text(json.dumps({'seed':17, 'batch_size':8}))
with (run/'train.log').open('a') as log:
    log.write(f'step={step} loss={1/step} eval_accuracy={step/20}\\n')
(run/'status.json').write_text(json.dumps({'status':'completed' if step==2 else 'running'}))
""")
    registry = tmp_path / 'roots.json'
    registry.write_text(json.dumps({'schema_version': 1, 'roots': [
        {'node':'test-node', 'path':str(run.parent), 'project_id':'H-001', 'member_id':'alice'}]}))
    rules = collector.registry(registry)
    cache, snapshot = tmp_path/'cache.sqlite3', tmp_path/'snapshot.json'
    for step in [1, 2]:
        subprocess.run([sys.executable, str(script), str(run), str(step)], check=True)
        collector.scan(rules, 'test-node', cache, snapshot)
        index.import_snapshot(cfg, rules, snapshot)
    client = app.test_client()
    book = client.get(BASE).json
    assert book['tracking_status'] == 'not_configured'
    record = book['observations'][0]
    assert record['conditions']['seed'] == 17 and record['metrics']['loss'] == .5
    assert record['history']['loss'][-1]['step'] == 2 and record['state'] == 'finished'
    url = BASE+'/observations/'+record['id']+'/revisions'
    revisions = client.get(url).json
    assert revisions['current_revision'] == 2
    assert [r['metrics']['loss'] for r in revisions['versions']] == [.5, 1.]
    assert revisions['versions'][1]['state'] == 'running'
    assert all(r['sources'][0]['sha256'] for r in revisions['versions'])
    assert client.get(url+'?before=2').json['versions'][0]['revision'] == 1
    assert client.get(url+'?before=0').status_code == 400
    assert client.get(url+'?before=invalid').status_code == 400
    assert client.get(url.replace('alice','bob')).status_code == 404
    # Replaying the same snapshot cannot manufacture a new revision.
    index.import_snapshot(cfg, rules, snapshot)
    assert client.get(url).json['current_revision'] == 2
    # A valid complete scan after removal preserves the old revisions for inspection.
    (run/'train.log').unlink()
    (run/'status.json').unlink()
    collector.scan(rules, 'test-node', cache, snapshot)
    index.import_snapshot(cfg, rules, snapshot)
    assert client.get(BASE).json['observations'][0]['present'] is False
    assert client.get(url).json['current_revision'] == 2
    cfg['demo'] = False
    cfg['security']['team_reports_shared'] = False
    assert client.get(url).status_code == 403


def test_revision_pages_are_stable_and_scoped(tmp_path, public_files):
    cfg = {'roots': {'state': tmp_path/'state'}}
    directory = tmp_path/'run'; directory.mkdir()
    registration = tmp_path/'roots.json'
    registration.write_text(json.dumps({'schema_version':1,'roots':[
        {'node':'node','path':str(directory),'project_id':'project','member_id':'member'}]}))
    rules=collector.registry(registration)
    for step in range(12):
        (directory/'metrics.json').write_text(json.dumps({'loss':step}))
        collector.scan(rules,'node',tmp_path/'cache',tmp_path/'snapshot.json')
        index.import_snapshot(cfg,rules,tmp_path/'snapshot.json')
    ident=index.observations_page(cfg,'project','member')['observations'][0]['id']
    first=index.observation_versions(cfg,'project','member',ident)
    second=index.observation_versions(cfg,'project','member',ident,before=first['next_before'])
    assert [r['revision'] for r in first['versions']+second['versions']]==list(range(12,0,-1))
    assert second['next_before'] is None
    assert index.observation_versions(cfg,'wrong','member',ident) is None
