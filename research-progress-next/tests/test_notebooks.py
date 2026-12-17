from concurrent.futures import ThreadPoolExecutor
import sqlite3
import subprocess

from research_weekly import mlflow_reader, notebooks
from research_weekly.tracking import git_tags
from test_system import env, HEADERS


def test_training_helper_uses_team_visibility(env):
    cfg, app, _ = env
    client = app.test_client()
    res = client.get('/api/notebooks/tracking.py')
    assert res.status_code == 200 and b'def notebook_run(' in res.data
    assert 'attachment' in res.headers['Content-Disposition']
    cfg['demo'] = False
    cfg['security']['team_reports_shared'] = False
    assert client.get('/api/notebooks/tracking.py').status_code == 403


BASE = "/api/notebooks/H-001/alice"
RUN = "a" * 32
ENTRY = {"request_id": "c" * 32, "title": "音频消融", "method": "固定划分，对比两组输入。"}


def setup_notebook(env, monkeypatch):
    cfg, app, _ = env
    projects = [{"id": "H-001", "name": "空间音频", "members": [{"id": "alice", "name": "甲同学"}]}]
    monkeypatch.setattr(notebooks, "project_memberships", lambda c: projects)
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    return cfg, app


def test_membership_and_retry(env, monkeypatch):
    cfg, app = setup_notebook(env, monkeypatch)
    client = app.test_client()
    assert client.get("/api/notebooks").json["projects"][0]["members"][0]["id"] == "alice"
    assert client.get(BASE).json["tracking_status"] == "not_configured"
    assert client.get(BASE.replace("alice", "bob")).status_code == 404
    assert client.post(BASE+"/entries", json=ENTRY).status_code == 403
    def post(i):
        return app.test_client().post(BASE+"/entries", json=ENTRY, headers=HEADERS).status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(post, range(4))) == [200, 200, 200, 201]
    assert client.post(BASE+"/entries", json={**ENTRY, "method": "改写"}, headers=HEADERS).status_code == 409
    assert client.post(BASE+"/entries", json={**ENTRY, "repository": "/tmp"}, headers=HEADERS).status_code == 400
    assert len(client.get(BASE).json["entries"]) == 1
    db = sqlite3.connect(cfg["roots"]["state"] / "experiment-notebooks.sqlite3")
    try:
        assert db.execute("SELECT count(*) FROM notebooks").fetchone() == (1,)
    finally:
        db.close()
    cfg["demo"] = False
    cfg["security"]["team_reports_shared"] = False
    for url in ("/api/notebooks", BASE, BASE+"/runs/"+RUN+"/history?metric=loss"):
        assert client.get(url).status_code == 403


def test_scoped_mlflow_and_outage(env, monkeypatch):
    cfg, app = setup_notebook(env, monkeypatch)
    cfg["notebooks"] = {"tracking_uri": "http://127.0.0.1:5000"}
    actual = []
    wrong_id = "b" * 32
    info = {"experiment_id": "12", "run_id": RUN, "status": "FINISHED", "run_name": "baseline"}
    def remote(reader, endpoint, fields, **kwargs):
        actual.append(endpoint)
        if endpoint == "experiments/get-by-name":
            assert fields["experiment_name"] == "research/H-001/alice"
            return {"experiment": {"experiment_id": "12", "name": reader.name}}
        if endpoint == "runs/search":
            assert fields["experiment_ids"] == ["12"]
            return {"runs": [{"info": info, "data": {"tags": [{"key": "mlflow.source.git.commit", "value": "f"*40}],
                         "params": [{"key": "lr", "value": ".001"}], "metrics": [{"key": "loss", "value": 0.2}]}}]}
        if endpoint == "runs/get":
            run_info = info if fields["run_id"] == RUN else {**info, "experiment_id": "13", "run_id": wrong_id}
            return {"run": {"info": run_info}}
        if endpoint == "metrics/get-history":
            return {"metrics": [{"step": 1, "timestamp": 300, "value": .2}], "next_page_token": "more"}
        if endpoint == "artifacts/list":
            return {"files": [{"path": "plots/results.png", "file_size": 12}]}
        raise AssertionError(endpoint)
    monkeypatch.setattr(mlflow_reader.Reader, "request", remote)
    client = app.test_client()
    payload = client.get(BASE).json
    assert payload["runs"][0]["git_commit"] == "f"*40
    assert payload["runs"][0]["metrics"] == {"loss": .2}
    assert client.get(f"{BASE}/runs/{RUN}/history?metric=loss").json["truncated"] is True
    assert client.get(f"{BASE}/runs/{RUN}/artifacts?path=plots").json["artifacts"][0]["size"] == 12
    assert client.get(f"{BASE}/runs/{wrong_id}/history?metric=loss").status_code == 404
    assert actual[-1] == "runs/get"
    assert client.post(BASE+"/entries", json={**ENTRY, "run_id": wrong_id}, headers=HEADERS).status_code == 404
    assert client.post(BASE+"/entries", json={**ENTRY, "run_id": RUN}, headers=HEADERS).status_code == 201
    def down(*args, **kwargs):
        raise mlflow_reader.TrackingUnavailable()
    monkeypatch.setattr(mlflow_reader.Reader, "request", down)
    assert client.get(BASE).json["tracking_status"] == "unavailable"
    assert client.get(BASE).json["entries"][0]["run_id"] == RUN
    assert client.post(BASE+"/entries", json={**ENTRY, "run_id": RUN}, headers=HEADERS).status_code == 200
    assert client.get(f"{BASE}/runs/{RUN}/history?metric=loss").status_code == 503


def test_merged_experiment_paging_keeps_older_alias_runs(env, monkeypatch):
    from research_weekly import project_mapping
    cfg, app = setup_notebook(env, monkeypatch)
    cfg["notebooks"] = {"tracking_uri": "http://127.0.0.1:5000"}
    monkeypatch.setattr(project_mapping, "member_source_projects", lambda *_: ["H-001", "H-OLD"])

    def run(i, experiment):
        return {"info": {"experiment_id": experiment, "run_id": f"{i:032x}",
                         "start_time": 100 - i, "status": "FINISHED"}, "data": {}}

    def remote(reader, endpoint, fields, **kwargs):
        if endpoint == "experiments/get-by-name":
            eid = "12" if reader.name == "research/H-001/alice" else "13"
            return {"experiment": {"experiment_id": eid, "name": reader.name}}
        assert endpoint == "runs/search"
        assert fields["experiment_ids"] == ["12", "13"]
        if fields.get("page_token") == "older":
            return {"runs": [run(50, "13"), run(51, "99")]}
        return {"runs": [run(i, "13" if i % 2 else "12") for i in range(50)], "next_page_token": "older"}

    monkeypatch.setattr(mlflow_reader.Reader, "request", remote)
    client = app.test_client()
    first = client.get(BASE).json
    assert first["more_runs"] and len(first["runs"]) == 50
    second = client.get(BASE, query_string={"page_token": first["next_page_token"]}).json
    assert not second["more_runs"]
    assert [r["id"] for r in second["runs"]] == [f"{50:032x}"]


def test_git_provenance_from_training_checkout(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()
    assert git_tags(tmp_path) == {"research.git.dirty": "unknown"}
    (tmp_path/"train.py").write_text("print(1)")
    git("add", "train.py")
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "initial")
    assert git_tags(tmp_path) == {"mlflow.source.git.commit": git("rev-parse", "HEAD"), "research.git.dirty": "false"}
    (tmp_path/"config.txt").write_text("seed=71")
    assert git_tags(tmp_path)["research.git.dirty"] == "true"


def test_missing_training_checkout_cannot_inherit_an_unrelated_cwd_commit():
    run = {"info": {"run_id": RUN}, "data": {"tags": [
        {"key": "research.git.commit", "value": ""},
        {"key": "mlflow.source.git.commit", "value": "f" * 40}]}}
    assert mlflow_reader.project_run(run)["git_commit"] is None
