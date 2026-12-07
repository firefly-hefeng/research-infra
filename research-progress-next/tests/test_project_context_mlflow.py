"""Exercise the public project endpoint against the normal team notebook publisher."""
import json
import os
import sqlite3

import pytest

from research_weekly import auto_notebook, mlflow_reader
from research_weekly.experiment_observations import _database, _schema
from research_weekly.team_inventory import FILENAME
from test_project_cards import workbook
from test_system import env


DISCOVERED = "auto-" + "e" * 22
MEMBER = {"id": "alice", "name": "甲同学"}
SYNTHETIC_UID = os.getuid() if hasattr(os, "getuid") else 1100


@pytest.fixture
def publication(env, tmp_path, monkeypatch):
    cfg, app, _ = env
    inventory = cfg["roots"]["state"] / "team-inventory"
    inventory.mkdir()
    workbook(inventory / FILENAME)
    cfg["notebooks"] = {
        "capture_state": str(tmp_path / "team-publisher"),
        "tracking_uri": "http://127.0.0.1:1",
        "projects": [{"id": pid, "name": pid, "members": ["alice"]} for pid in ("P1", "root-project")],
    }
    database = _database(cfg)
    database.parent.mkdir()
    with sqlite3.connect(database) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,node,project,member,path,active,status,observed) VALUES(?,?,?,?,?,1,'ok',?)",
                   ("source", "101", "root-project", "alice", "/data/users/alice/projects/demo", "2026-12-01T00:00:00Z"))
    candidate = {"id": DISCOVERED, "name": "独立团队项目", "members": ["甲同学"],
                 "contributors": [dict(MEMBER, linux_account="alice", source_account_id=f"linux-alice-{SYNTHETIC_UID}")],
                 "as_of": "2026-12-01", "activity": [], "pending_merge": True}
    discovery = cfg["roots"]["state"] / "automatic-reports" / "project-index.json"
    discovery.parent.mkdir(exist_ok=True)
    discovery.write_text(json.dumps({"projects": {DISCOVERED: candidate}}), encoding="utf-8")

    # Replace only the team Tracking transport; generation, its SQLite publication
    # transaction, disk evidence, membership checks and the Flask route stay real.
    runs = {}
    experiments = {}
    def request(reader, endpoint, fields, **kwargs):
        if endpoint == "experiments/get-by-name":
            if reader.name not in experiments:
                return None
            return {"experiment": {"experiment_id": experiments[reader.name], "name": reader.name}}
        if endpoint == "runs/search":
            return {"runs": [row for row in runs.values() if row["info"]["experiment_id"] in fields["experiment_ids"]]}
        if endpoint == "runs/get":
            return {"run": runs[fields["run_id"]]}
        if endpoint == "metrics/get-history":
            return {"metrics": [{"key": "val_mae", "step": 2, "timestamp": 1234, "value": 0.125}]}
        if endpoint == "artifacts/list":
            return {"files": []}
        raise AssertionError(endpoint)
    monkeypatch.setattr(mlflow_reader.Reader, "request", request)

    def publish(pid, number, *, member="alice", status="FINISHED", write=True, tags=None,
                end_time=None, metric_values=None):
        rid = f"{number:032x}"
        name = "research/" + pid + "/" + member
        eid = experiments.setdefault(name, str(len(experiments) + 1))
        labels = {"research.project_id": pid, "research.member_id": member, "research.integration": "lab-mlflow/v1",
                  **(tags or {})}
        values = {"val_mae": 0.125} if metric_values is None else metric_values
        runs[rid] = {"info": {"experiment_id": eid, "run_id": rid, "run_name": "isolated training",
                              "start_time": 10000 + number, "end_time": end_time or 20000 + number, "status": status},
                     "data": {"tags": [{"key": k, "value": v} for k, v in labels.items() if v is not None],
                              "params": [{"key": "path", "value": "/private/member/raw-code"}],
                              "metrics": [{"key": key, "value": value} for key, value in values.items()]}}
        if write:
            file, changed = auto_notebook.generate(cfg, {"id": pid, "name": pid}, dict(MEMBER, id=member), run_id=rid)
            assert changed and json.loads(file.read_text())["metadata"]["research"]["run_id"] == rid
        return rid
    return cfg, app.test_client(), discovery, publish


def context(client, project, offset=0, limit=20):
    return client.get(f"/api/team/project-cards/{project}/context?offset={offset}&limit={limit}")


@pytest.mark.parametrize("pid,prior_field", [
    ("P1", "experiments"), ("root-project", "observations"), (DISCOVERED, "directory_activity"),
])
def test_project_categories_include_published_runs_and_preserve_other_evidence(publication, pid, prior_field):
    cfg, client, _, publish = publication
    original = context(client, pid).get_json()
    rid = publish(pid, 11)
    payload = context(client, pid).get_json()
    assert payload[prior_field] == original[prior_field]
    assert payload["counts"]["mlflow_runs"] == 1
    row, = payload["mlflow_runs"]
    assert row["run_id"] == rid and row["member_id"] == MEMBER["id"]
    assert row["status"] == "FINISHED" and row["metrics"]["val_mae"] == 0.125
    assert row["start_time"] == 10011 and row["end_time"] == 20011
    assert rid in row["notebook_url"] and pid in row["notebook_url"]
    assert "/private/member/raw-code" not in json.dumps(payload)
    cfg["demo"] = False
    cfg["security"]["team_reports_shared"] = False
    assert context(client, pid).status_code == 403


def test_current_membership_and_publisher_exclude_wrong_or_private_runs(publication, tmp_path):
    cfg, client, discovery, publish = publication
    allowed = publish(DISCOVERED, 21)
    unarchived = publish(DISCOVERED, 22, write=False)
    other_project = publish("root-project", 23)
    other_member = publish(DISCOVERED, 24, member="bob")
    # A plausible notebook in the right directory without a committed publication
    # must not turn a run that was merely registered in Tracking into team evidence.
    orphan = auto_notebook.notebook_path(cfg, DISCOVERED, "alice", run_id=unarchived)
    correct = auto_notebook.notebook_path(cfg, DISCOVERED, "alice", run_id=allowed)
    orphan.write_bytes(correct.read_bytes().replace(allowed.encode(), unarchived.encode()))
    # Same person and OS UID, but this run only exists in a separate node-private ledger.
    private_rid = "f" * 32
    private = tmp_path / "private-service" / str(SYNTHETIC_UID)
    private.mkdir(parents=True)
    (private / "notebooks").mkdir()
    (private / "notebooks" / (private_rid + ".ipynb")).write_text(json.dumps({
        "metadata": {"research": {"scope": "node-private", "linux_uid": SYNTHETIC_UID, "run_id": private_rid}},
        "cells": [{"source": "private-trained-curve"}]}))
    with sqlite3.connect(private / "tracking.sqlite3") as db:
        db.execute("CREATE TABLE runs(run_uuid TEXT)")
        db.execute("INSERT INTO runs VALUES (?)", (private_rid,))
    payload = context(client, DISCOVERED).get_json()
    assert [run["run_id"] for run in payload["mlflow_runs"]] == [allowed]
    serialized = json.dumps(payload)
    assert all(value not in serialized for value in (unarchived, other_project, other_member, private_rid,
                                                     "private-trained-curve"))
    published_index = json.loads(discovery.read_text())
    published_index["projects"][DISCOVERED].update(members=["丙同学"],
        contributors=[{"id": "carol", "name": "丙同学", "linux_account": "carol", "source_account_id": "linux-carol-1120"}])
    discovery.write_text(json.dumps(published_index))
    after = context(client, DISCOVERED).get_json()
    assert after["counts"]["mlflow_runs"] == 0 and after["mlflow_runs"] == []
    discovery.write_text(json.dumps({"projects": {}}))
    assert context(client, DISCOVERED).status_code == 404
    # A now-hidden root cannot be reopened through its historical notebook publication.
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("UPDATE roots SET active=0 WHERE id='source'")
        db.execute("INSERT INTO visibility_receipts VALUES('source','revision',1)")
    assert context(client, "root-project").status_code == 404


def test_run_pagination_uses_authorized_count_and_stable_pages(publication):
    _, client, _, publish = publication
    runs = {publish(DISCOVERED, i, end_time=21000 if i != 32 else 22000) for i in (35, 32, 34)}
    publish(DISCOVERED, 99, member="bob")
    seen = []
    for offset in range(3):
        payload = context(client, DISCOVERED, offset, 1).get_json()
        assert payload["counts"]["mlflow_runs"] == 3 and len(payload["mlflow_runs"]) == 1
        assert payload["next_offset"] == (offset + 1 if offset < 2 else None)
        seen.append(payload["mlflow_runs"][0]["run_id"])
        repeat = context(client, DISCOVERED, offset, 1).get_json()
        assert repeat["mlflow_runs"] == payload["mlflow_runs"]
    assert len(set(seen)) == 3 and set(seen) == runs and seen[0] == f"{32:032x}"
    beyond = context(client, DISCOVERED, 4, 1).get_json()
    assert beyond["mlflow_runs"] == [] and beyond["next_offset"] is None


def test_matching_root_and_discovery_show_one_copy_of_the_run(publication):
    cfg, client, _, publish = publication
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("INSERT INTO roots(id,node,project,member,path,active,status,observed) VALUES(?,?,?,?,?,1,'ok',?)",
                   ("overlap", "101", DISCOVERED, "alice", "/data/users/alice/projects/overlap", "2026-12-01T00:00:00Z"))
    rid = publish(DISCOVERED, 40, tags={"research.member_id": None, "research.project_id": None})
    payload = context(client, DISCOVERED).get_json()
    assert payload["mode"] == "notebook_roots"
    assert "directory_activity" in payload and "observations" in payload
    assert [s["run_id"] for s in payload["mlflow_runs"]] == [rid]
    assert payload["counts"]["mlflow_runs"] == 1


def test_eligible_status_metrics_and_rejected_run_metadata(publication):
    _, client, _, publish = publication
    metrics = {"val_mae": 0.0, "train_loss": 0.25, "test_f1": 0.75, "unranked": 9.0,
               "validation_loss": 0.5, "extra": 3.0}
    allowed = {publish(DISCOVERED, 50 + i, status=status, metric_values=metrics): status
               for i, status in enumerate(("FINISHED", "KILLED", "FAILED"))}
    rejected = [publish(DISCOVERED, 60, status="RUNNING"),
                publish(DISCOVERED, 61, tags={"research.project_id": "other-project"}),
                publish(DISCOVERED, 62, tags={"research.member_id": "bob"}),
                publish(DISCOVERED, 63, tags={"research.scope": "node-private"})]
    payload = context(client, DISCOVERED).get_json()
    assert payload["counts"]["mlflow_runs"] == 3
    assert {row["run_id"]: row["status"] for row in payload["mlflow_runs"]} == allowed
    for row in payload["mlflow_runs"]:
        assert row["metrics"] == {name: metrics[name] for name in auto_notebook.selected_metrics(metrics)}
    assert all(rid not in json.dumps(payload) for rid in rejected)


def test_previous_publication_is_reindexed_by_normal_publisher(publication):
    cfg, client, _, publish = publication
    rid = publish("P1", 70, tags={"research.project_id": None, "research.member_id": None})
    note = auto_notebook.notebook_path(cfg, "P1", "alice", run_id=rid)
    content = note.read_bytes()
    database = note.parents[3] / "publication.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("DROP TABLE archived_runs")
        assert db.execute("SELECT count(*) FROM files WHERE kind='run' AND ident=?", (rid,)).fetchone() == (1,)
    before = context(client, "P1").get_json()
    assert before["mlflow_runs"] == [] and before["mlflow_archive_status"] == "not_indexed"
    published = auto_notebook.publish(cfg)
    assert published["failed"] == 0 and published["materialized"] == 0
    assert note.read_bytes() == content
    after = context(client, "P1").get_json()
    assert [r["run_id"] for r in after["mlflow_runs"]] == [rid] and after["counts"]["mlflow_runs"] == 1
    assert after["mlflow_archive_status"] == "ok"
    assert auto_notebook.publish(cfg)["materialized"] == 0


def test_missing_notebook_cannot_be_backfilled_from_a_receipt_alone(publication):
    cfg, client, _, publish = publication
    rid = publish("P1", 80)
    note = auto_notebook.notebook_path(cfg, "P1", "alice", run_id=rid)
    note.unlink()
    with sqlite3.connect(note.parents[3] / "publication.sqlite3") as db:
        db.execute("DELETE FROM archived_runs")
    # The periodic process may budget a missing notebook for a future tick.
    # Spend its one available publication on a newer run in the same book.
    newer = publish("P1", 81, write=False)
    outcome = auto_notebook.publish(cfg, batch_size=1)
    assert outcome["pending"] > 0 and outcome["failed"] == 0
    assert not note.exists()
    assert [row["run_id"] for row in context(client, "P1").get_json()["mlflow_runs"]] == [newer]


@pytest.mark.parametrize("replacement", ["missing", "linked"])
def test_removed_published_file_does_not_occupy_an_authorized_page(publication, replacement):
    cfg, client, _, publish = publication
    previous = [publish(DISCOVERED, n) for n in (91, 92)]
    removed = publish(DISCOVERED, 93)
    assert context(client, DISCOVERED, limit=1).get_json()["mlflow_runs"][0]["run_id"] == removed
    note = auto_notebook.notebook_path(cfg, DISCOVERED, "alice", run_id=removed)
    note.unlink()
    if replacement == "linked":
        note.symlink_to(auto_notebook.notebook_path(cfg, DISCOVERED, "alice", run_id=previous[1]))
    current = context(client, DISCOVERED, limit=1).get_json()
    assert current["counts"]["mlflow_runs"] == 2
    assert [r["run_id"] for r in current["mlflow_runs"]] == [previous[1]] and current["next_offset"] == 1
    last = context(client, DISCOVERED, offset=1, limit=1).get_json()
    assert [r["run_id"] for r in last["mlflow_runs"]] == [previous[0]] and last["next_offset"] is None
