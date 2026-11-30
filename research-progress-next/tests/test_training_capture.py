import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from research_weekly import mlflow_reader, tracking


def test_declared_inputs_capture_only_supported_options(tmp_path):
    manifest = tmp_path / "train.jsonl"
    manifest.write_text("record-1\n", encoding="utf8")
    config = tmp_path / "training.json"
    config.write_text(json.dumps({"training": {"epochs": 3, "token": "secret-token"},
                                  "data": {"dataset_name": "test-benchmark"}}))
    params, datasets = tracking.launch_inputs(["--config", str(config), "--train-manifest", str(manifest),
        "--dataset=s3://name:password@bucket/redacted?X-Amz-Signature=secret",
        "--seed", "17", "--lr", "nan", "--api-key", "supersecret"])
    assert params["config.training.epochs"] == "3" and params["launch.seed"] == "17"
    assert params["launch.config.sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert "launch.lr" not in params
    assert [(d["source"], d["origin"]) for d in datasets] == [
        ("test-benchmark", "config"), (str(manifest), "argument"), ("s3://bucket/redacted", "argument")]
    assert datasets[1]["digest"] == "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()
    serialized = json.dumps([params, datasets])
    assert all(word not in serialized for word in ("password", "secret", "record-1"))


def test_mlflow_dataset_projection_preserves_origins_and_hides_uri_credentials():
    declared = {"name": "split.csv", "source": "split.csv", "digest": None, "origin": "argument", "context": "test"}
    run = {"info": {"run_id": "test"}, "data": {"tags": [
        {"key": "research.input.0", "value": json.dumps(declared)},
        {"key": "research.capture", "value": "autolog"},
        {"key": "research.environment", "value": json.dumps({"python": "3.11", "packages": {"torch": "2.6"},
            "gpus": [{"name": "GPU", "driver": "1", "memory_mib": 1024}], "API_KEY": "private"})}]},
        "inputs": {"dataset_inputs": [{"dataset": {"name": "array", "digest": "abcdef",
                  "source": json.dumps({"uri": "https://x:private@server/data?token=private"})},
                  "tags": [{"key": "mlflow.data.context", "value": "train"}]}]}}
    result = mlflow_reader.project_run(run)
    assert result["capture"] == "autolog" and result["environment"]["packages"]["torch"] == "2.6"
    assert result["datasets"] == [declared, {"name": "array", "source": "https://server/data",
                                             "digest": "abcdef", "context": "train", "origin": "mlflow"}]
    assert "private" not in json.dumps(result)


@pytest.mark.parametrize("exit_code,status", [(0, "FINISHED"), (7, "FAILED")])
def test_script_launch_preserves_identity_arguments_and_final_status(tmp_path, monkeypatch, exit_code, status):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("RANK", raising=False)
    monkeypatch.delenv("SLURM_PROCID", raising=False)
    monkeypatch.delenv("RESEARCH_PROJECT_ID", raising=False)
    monkeypatch.setenv("RESEARCH_MEMBER_ID", "m1")
    monkeypatch.setenv("MLFLOW_RUN_ID", "foreign-run")
    (tmp_path / ".research-notebook.json").write_text('{"project_id":"H-101"}')
    (tmp_path / "companion.py").write_text("value=3")
    script = tmp_path / "train.py"
    script.write_text("from pathlib import Path\nimport companion, sys\n"
        "assert __name__=='__main__' and Path(__file__).name=='train.py' and companion.value==3\n"
        "assert sys.argv[1:] == ['--epochs','2']\n"
        "with open('calls','a') as f:f.write('X')\nraise SystemExit(" + str(exit_code) + ")")
    completed = []
    active = SimpleNamespace(info=SimpleNamespace(run_id="owned"))
    def start(project, member, repository, command):
        assert (project, member) == ("H-101", "m1") and "MLFLOW_RUN_ID" not in os.environ
        return SimpleNamespace(end_run=lambda status: completed.append(status), active_run=lambda: active), "owned"
    monkeypatch.setattr(tracking, "start_capture", start)
    with pytest.raises(SystemExit) as caught:
        tracking.main(["--", str(script), "--epochs", "2"])
    assert caught.value.code == exit_code and completed == [status]
    assert Path("calls").read_text() == "X" and os.environ["MLFLOW_RUN_ID"] == "foreign-run"


def test_unavailable_tracking_or_secondary_rank_runs_module_once(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RANK", "0")
    (tmp_path / "capture_job.py").write_text("with open('runs','a') as f:f.write('X')")
    attempts = []
    def down(*args):
        attempts.append(1)
        raise ConnectionError("private token")
    monkeypatch.setattr(tracking, "start_capture", down)
    args = ["--project", "p", "--member", "m", "--", "-m", "capture_job"]
    tracking.main(args)
    monkeypatch.setenv("RANK", "1")
    tracking.main(args)
    assert attempts == [1] and Path("runs").read_text() == "XX"
    message = capsys.readouterr().err
    assert "原训练将照常执行一次" in message and "private token" not in message


@pytest.mark.skipif(os.name != "posix", reason="POSIX scheduler cancellation")
def test_signal_marks_run_killed_and_preserves_scheduler_exit(tmp_path):
    (tmp_path / "train.py").write_text("from pathlib import Path\nimport time\nPath('ready').touch()\ntime.sleep(30)")
    start = """from pathlib import Path
from types import SimpleNamespace
from research_weekly import tracking
active=SimpleNamespace(info=SimpleNamespace(run_id='owned'))
tracking.start_capture=lambda *args:(SimpleNamespace(active_run=lambda:active,
    end_run=lambda status:Path('result').write_text(status)), 'owned')
tracking.main(['--project','p','--member','m','--','train.py'])
"""
    env = {**os.environ, "PYTHONPATH": str(Path(tracking.__file__).resolve().parents[1]), "RANK": "0"}
    child = subprocess.Popen([sys.executable, "-c", start], cwd=tmp_path, env=env)
    try:
        until = time.monotonic() + 8
        while not (tmp_path / "ready").exists() and time.monotonic() < until:
            time.sleep(.02)
        assert (tmp_path / "ready").exists()
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=8) == -signal.SIGTERM
        assert (tmp_path / "result").read_text() == "KILLED"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
