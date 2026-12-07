import json
import os
from pathlib import Path
import sqlite3

import pytest

from research_weekly import experiment_collector as collector
from research_weekly import experiment_observations as index
from research_weekly.experiment_formats import parse_record


@pytest.fixture
def public_files(request):
    old_mask=os.umask(0o022)
    request.addfinalizer(lambda: os.umask(old_mask))


@pytest.fixture
def example(tmp_path, public_files):
    root = tmp_path/"project"
    run = root/"baseline"
    run.mkdir(parents=True)
    rules = tmp_path/"roots.json"
    choices = [{"node":"101","path":str(root),"member_id":"m1","project_id":"H-1"},
               {"node":"47","path":str(tmp_path/"other"),"member_id":"m2","project_id":"H-2"}]
    rules.write_text(json.dumps({"schema_version":1,"roots":choices}))
    return {"roots":{"state":tmp_path/"state"}}, collector.registry(rules), run, tmp_path/"exchange"/"101.json", tmp_path/"cache.db"


def write(path, value):
    path.write_text(json.dumps(value),encoding="utf-8")


def test_revoked_team_inputs_never_parse_and_prior_versions_stay_private(example, monkeypatch):
    cfg,rules,run,snapshot,cache=example
    def refresh():
        collector.scan(rules,'101',cache,snapshot)
        index.import_snapshot(cfg,rules,snapshot)
    target=run/'metrics.json'
    write(target,{'loss':0.5})
    refresh()
    oid=index.observation_references(cfg,'H-1','m1')['observations'][0]['id']
    parsed=[]
    original=collector.read_record
    def observe(*args):
        parsed.append(args[2])
        return original(*args)
    monkeypatch.setattr(collector,'read_record',observe)
    target.chmod(0o600)
    refresh()
    assert str(target) not in parsed and index.observation_detail(cfg,'H-1','m1',oid) is None
    assert index.observation_versions(cfg,'H-1','m1',oid) is None
    assert not index.cached_book_visible(cfg,'H-1','m1')
    from research_weekly.period_reports import auto_path, visible_auto_path
    cfg['summary']={'max_report_bytes':65536}
    report=auto_path(cfg,'m1','daily','2026-12-07')
    report.parent.mkdir(parents=True)
    report.write_text(f'[观测 {oid}，版本 1](/progress/api/notebooks/H-1/m1?observation={oid})')
    assert visible_auto_path(cfg,'m1','daily','2026-12-07') is None
    with sqlite3.connect(index._database(cfg)) as db:
        assert db.execute('SELECT count(*) FROM withdrawn_observations').fetchone()[0]==1
    target.chmod(0o644)
    refresh()
    assert [v['revision'] for v in index.observation_versions(cfg,'H-1','m1',oid)['versions']]==[2]
    assert visible_auto_path(cfg,'m1','daily','2026-12-07') is None
    (run/'sounex-project.json').write_text('{"visibility":"private"}')
    parsed.clear()
    refresh()
    assert not parsed and index.observation_counts(cfg)=={}
    (run/'sounex-project.json').unlink()
    run.chmod(0o700)
    refresh()
    assert not parsed
    run.chmod(0o755)
    (run.parent/'sounex-project.json').write_text('{"visibility":"private"}')
    refresh()
    assert not parsed and not index.recent_observations(cfg)['items']


def test_incremental_capture_and_versions(example):
    cfg,rules,run,snapshot,cache=example
    write(run/"trainer_state.json",{"log_history":[{"step":1,"loss":0.5},{"step":2,"loss":0.25}]})
    write(run/"run-manifest.json",{"git_commit":"a"*40,"dataset_version":"v1","config":{"seed":7}})
    # No credentials or sample-level material can reach the exported packet.
    write(run/"config.json",{"api_token":"CANARY-CREDENTIAL", "seed":1,"model":"hf_FAKEsecret00000000"})
    write(run/"summary.json",{"recording_id":"CANARY-PERSON","accuracy":0.99})
    hidden=run/"private-scores";hidden.mkdir()
    write(hidden/"metrics.json",{"loss":100,"patient_id":"CANARY-PRIVATE"})
    assert collector.scan(rules,"101",cache,snapshot)["roots"][0]["observations"] == 1
    result=index.import_snapshot(cfg,rules,snapshot)
    assert result["changed_roots"] == 1
    page=index.observations_page(cfg,"H-1","m1")
    row=page["observations"][0]
    assert row["metrics"]["loss"]==0.25 and row["history"]["loss"][-1]=={"axis":"step","step":2,"value":0.25}
    assert row["environment"]["git_commit"]=="a"*40 and row["dataset"]=={"dataset_version":"v1"}
    assert not any(text in json.dumps(row) for text in ("CANARY","FAKEsecret"))
    assert row["revision"]==1 and page["collectors"][0]["status"]=="ok"
    assert index.observations_page(cfg,"H-2","m2")["collectors"][0]["status"]=="pending"
    assert index.observation_detail(cfg,"H-2","m2",row["id"]) is None
    packet=collector.object_file(snapshot,"101",rules[0]["root_id"])
    stamp=packet.stat().st_mtime_ns
    assert collector.scan(rules,"101",cache,snapshot)["roots"][0]["counts"]["parsed_files"]==0
    assert packet.stat().st_mtime_ns==stamp and index.import_snapshot(cfg,rules,snapshot)["changed_roots"]==0
    write(run/"trainer_state.json",{"log_history":[{"step":3,"loss":0.125}]})
    collector.scan(rules,"101",cache,snapshot);index.import_snapshot(cfg,rules,snapshot)
    assert index.observation_detail(cfg,"H-1","m1",row["id"])["revision"]==2
    with sqlite3.connect(index._database(cfg)) as db:
        assert db.execute("SELECT count(*) FROM revisions").fetchone()==(1,)
    assert index.observation_counts(cfg)=={("H-1","m1"):1}
    overview=index.recent_observations(cfg)
    assert overview["items"][0]["project_id"]=="H-1"
    assert overview["capture_summary"]["observations"]==overview["capture_summary"]["books"]==1


def test_missing_corrupt_and_deleted_outputs_preserve_last_observation(example):
    cfg,rules,run,snapshot,cache=example
    write(run/"metrics.json",{"AUROC":0.81,"patient_count":10})
    collector.scan(rules,"101",cache,snapshot);index.import_snapshot(cfg,rules,snapshot)
    (run/"metrics.json").write_text('{"AUROC":')
    assert collector.scan(rules,"101",cache,snapshot)["roots"][0]["status"]=="partial"
    index.import_snapshot(cfg,rules,snapshot)
    assert index.observations_page(cfg,"H-1","m1")["observations"][0]["metrics"]=={"auroc":0.81}
    (run/"metrics.json").unlink()
    collector.scan(rules,"101",cache,snapshot);index.import_snapshot(cfg,rules,snapshot)
    assert not index.observations_page(cfg,"H-1","m1")["observations"][0]["present"]
    peer=snapshot.with_name("47.json")
    assert collector.scan(rules,"47",cache,peer)["roots"][0]["status"]=="unreadable"
    index.import_snapshot(cfg,rules,peer)
    assert index.observations_page(cfg,"H-2","m2")["collectors"][0]["status"]=="unreadable"


def test_symlinks_are_not_followed_and_nested_projects_are_isolated(example):
    cfg,rules,run,snapshot,cache=example
    private=run.parents[1]/"private-records";private.mkdir()
    write(private/"metrics.json",{"loss":999})
    (run/"link").symlink_to(private,target_is_directory=True)
    (run/"metrics.json").symlink_to(private/"metrics.json")
    child=run/"separate";child.mkdir();write(child/"metrics.json",{"loss":100})
    raw={k:v for k,v in rules[0].items() if k!="root_id"}
    raw.update(project_id="H-3",path=str(child))
    registry=run.parents[1]/"extend.json"
    write(registry,{"schema_version":1,"roots":[{k:v for k,v in r.items() if k!="root_id"} for r in rules]+[raw]})
    rules=collector.registry(registry)
    collector.scan(rules,"101",cache,snapshot);index.import_snapshot(cfg,rules,snapshot)
    assert index.observation_counts(cfg)=={("H-3","m1"):1}


def test_tampered_blob_is_rejected_and_node_failures_do_not_erase_other_nodes(example):
    cfg,rules,run,snapshot,cache=example
    write(run/"metrics.json",{"loss":1.0})
    collector.scan(rules,"101",cache,snapshot)
    item=collector.object_file(snapshot,"101",rules[0]["root_id"])
    item.write_bytes(b"invalid")
    with pytest.raises(ValueError,match="could not be verified"):
        index.import_snapshot(cfg,rules,snapshot)
    assert index.observation_counts(cfg)=={}


def test_training_formats_distinguish_metric_axes_and_preserve_bounds():
    rows=[dict(epoch=i,loss=i/100) for i in range(350)]
    result=parse_record("history.aggregate.json",json.dumps(rows).encode())
    assert result["truncated"] and result["history"]["loss"][0]["axis"]=="epoch"
    assert (result["history"]["loss"][0]["step"], result["history"]["loss"][-1]["step"])==(0,349)
    assert parse_record("results.csv",b"Filename,Stage-1 Answer\ncase1,sensitive\n") is None
    assert parse_record("metrics.csv",b"Filename,accuracy\nexample.wav,0.9\n") is None
    partial=parse_record("metrics.jsonl",b'{"step":8,"loss":1}\n{"step":9,')
    assert partial["truncated"] and len(partial["history"]["loss"])==1
    csv=parse_record("metrics.csv",b"epoch,train_loss,eval_loss\n1,2.4,1.8\n")
    assert csv["metrics"]=={"train_loss":2.4,"eval_loss":1.8}


def test_scanning_budget_expands_existing_root_without_new_identity(example):
    cfg, rules, run, snapshot, cache = example
    nested = run / "fold"
    nested.mkdir()
    write(run/"metrics.json", {"loss": 0.9})
    write(nested/"metrics.json", {"loss": 0.5})
    path = cache.parent/"adjusted.json"
    raw = [{k:v for k,v in r.items() if k!="root_id"} for r in rules]
    raw[0].update(max_directories=2, max_depth=1)
    write(path, {"schema_version":1,"roots":raw})
    restricted = collector.registry(path)
    assert restricted[0]["root_id"] == rules[0]["root_id"]
    assert collector.scan(restricted,"101",cache,snapshot)["roots"][0]["status"] == "partial"
    index.import_snapshot(cfg,restricted,snapshot)
    first = index.observation_references(cfg,"H-1","m1")["observations"][0]
    raw[0].update(max_directories=50_000, max_depth=16)
    write(path, {"schema_version":1,"roots":raw})
    expanded = collector.registry(path)
    assert collector.scan(expanded,"101",cache,snapshot)["roots"][0]["status"] == "ok"
    index.import_snapshot(cfg,expanded,snapshot)
    refs = index.observation_references(cfg,"H-1","m1")
    assert refs["collectors"][0]["status"] == "ok"
    assert len(refs["observations"]) == 2 and first in refs["observations"]
    for key,bad in (("max_depth",25),("max_depth",False),("max_directories",-1),("max_directories",100_001)):
        raw[0][key] = bad
        write(path,{"schema_version":1,"roots":raw})
        with pytest.raises(ValueError):
            collector.registry(path)
        raw[0].pop(key)
