import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from research_weekly.mlflow_record import appendix
from research_weekly.mlflow_reader import TrackingUnavailable

SKILL = Path(__file__).resolve().parents[1]/"skills/lab-mlflow/scripts/lab_mlflow.py"
spec = importlib.util.spec_from_file_location("lab_mlflow",SKILL)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.mark.parametrize("module", [None, "package.train"])
def test_bound_entrypoint_preserves_command_and_runs_once(tmp_path, monkeypatch, module):
    script = tmp_path / "package" / "train.py"
    script.parent.mkdir()
    script.touch()
    cli.once(tmp_path / cli.BINDING, {"project_id": "P"})
    monkeypatch.delenv("LAB_MLFLOW_WRAPPED_PID", raising=False)
    monkeypatch.setattr(cli.sys.modules["__main__"], "__spec__", SimpleNamespace(name=module))
    monkeypatch.setattr(cli.sys, "argv", [str(script), "--seed", "17"])
    calls = []
    monkeypatch.setattr(cli.os, "execv", lambda program, argv: calls.append((program, argv)))
    cli.track_entrypoint(script)
    monkeypatch.setenv("LAB_MLFLOW_WRAPPED_PID", str(cli.os.getpid()))
    cli.track_entrypoint(script)
    target = ["-m", module] if module else [str(script)]
    assert calls == [(cli.sys.executable, [cli.sys.executable, str(SKILL), "run", "--root",
                                           str(tmp_path), "--", *target, "--seed", "17"])]


def test_roles_and_immutable_project_binding(tmp_path):
    root = tmp_path/"team"
    root.mkdir()
    catalog = {"accounts":{"alice":["A"],"bob":["B"]},
               "projects":[{"id":p,"name":p,"members":[{"id":m,"name":m} for m in "AB"]} for p in ["P","Q"]],
               "roots":[{"node":"47","project_id":"Q","path":str(root)}]}
    settings={"node":"47"}
    identity=tmp_path/"member.json"
    assert cli.resolve(root,settings,catalog,"bob",identity)==("Q","B")
    with pytest.raises(ValueError):
        cli.resolve(root,settings,catalog,"bob",identity,member="A")
    with pytest.raises(ValueError):
        cli.resolve(tmp_path,settings,catalog,"alice",identity)
    path=root/cli.BINDING
    cli.once(path,{"project_id":"Q"})
    before=path.stat().st_mtime_ns
    cli.once(path,{"project_id":"Q"})
    assert path.stat().st_mtime_ns == before
    with pytest.raises(ValueError):
        cli.once(path,{"project_id":"P"})
    original = "项目自己的既有协作约定。\n"
    (root/"AGENTS.md").write_text(original,encoding="utf-8")
    cli.persist_guidance(root)
    cli.persist_guidance(root)
    guide = (root/"AGENTS.md").read_text(encoding="utf-8")
    assert guide.startswith(original) and guide.count("<!-- lab-mlflow:v1 -->")==1


class Pages:
    def __init__(self, duplicate=False):
        self.duplicate = duplicate

    def experiment_id(self):
        return "1"

    def request(self, endpoint, fields):
        if endpoint=="runs/get":
            return {"run":{"info":{"run_id":"abc","experiment_id":"1"},
                           "inputs":{"dataset_inputs":[{"dataset":{"digest":"raw123"}}]},
                           "outputs":{"model_outputs":[{"model_id":"model1"}]},
                           "data":{"tags":[{"key":"api_key","value":"private-test"}],
                                   "metrics":[{"key":"diverged","value":float("nan")}]}}}
        if endpoint=="metrics/get-history":
            more="page_token" not in fields or self.duplicate
            return {"metrics":[{"key":fields["metric_key"],"step":1 if more else 2,"value":1.5}],
                    "next_page_token":"page2" if more else ""}
        assert endpoint=="artifacts/list"
        if fields["path"]=="reports":
            return {"files":[{"path":"reports/summary.csv","file_size":28}]}
        return {"files":[{"path":"reports","is_dir":True},{"path":"lab-eln","is_dir":True}]}


def test_appendix_all_metrics_native_fields_and_nested_artifacts():
    record=appendix(Pages(),"abc",["metric"+str(i) for i in range(7)])
    assert len(record["metric_history"])==8
    assert record["run"]["data"]["metrics"][0]["value"]=="nan"
    assert all([p["step"] for p in points]==[1,2] for points in record["metric_history"].values())
    assert record["run"]["outputs"]["model_outputs"][0]["model_id"]=="model1"
    assert record["run"]["inputs"]["dataset_inputs"][0]["dataset"]["digest"]=="raw123"
    assert "private-test" not in str(record)
    assert [row["path"] for row in record["artifacts"]]==["reports","reports/summary.csv"]
    with pytest.raises(TrackingUnavailable):
        appendix(Pages(duplicate=True),"abc",["loss"])
