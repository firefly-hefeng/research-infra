import gzip
import hashlib
import json
from pathlib import Path

from research_weekly.eln_audit import audit_workspace, sha256_file


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_audit_exclusions_hash_duplicates_categories_and_attribution(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    write_json(workspace / "index.json", {"projects": [{"id": "P-1", "experiment_ids": ["hist-P-1-001"]}]})
    payload = b"print('metadata fixture')\n"
    (workspace / "train.py").write_bytes(payload)
    (workspace / "analysis.py").write_bytes(payload)
    (workspace / "metrics.json").write_bytes(b'{"auc": 0.5}\n')
    (workspace / "scores.csv").write_bytes(b"metric,value\nauc,0.5\n")
    (workspace / "model.pt").write_bytes(b"weights")
    (workspace / "plot.png").write_bytes(b"figure")
    (workspace / "report.md").write_bytes(b"report")
    (workspace / "analysis.ipynb").write_bytes(b"{}")
    (workspace / "dvc.yaml").write_bytes(b"stages: {}\n")
    (workspace / "mlruns" / "1").mkdir(parents=True)
    (workspace / "mlruns" / "1" / "meta.yaml").write_bytes(b"run_id: 1\n")
    (workspace / "projects" / "P-1").mkdir(parents=True)
    (workspace / "projects" / "P-1" / "config.yaml").write_bytes(b"seed: 1\n")
    (workspace / "experiments").mkdir()
    (workspace / "experiments" / "hist-P-1-001.json").write_bytes(b"{}")

    for directory in (".git", "__pycache__", ".venv", "node_modules"):
        (workspace / directory).mkdir()
        (workspace / directory / "train.py").write_bytes(b"must not be scanned")
    (workspace / "var" / "releases").mkdir(parents=True)
    (workspace / "var" / "releases" / "train.py").write_bytes(b"release copy")
    (workspace / ".env").write_bytes(b"DO_NOT_READ=1")
    (workspace / "credentials.json").write_bytes(b"{}")
    (workspace / "id_rsa").write_bytes(b"private")

    output = workspace / "audit-output"
    summary = audit_workspace(workspace, output)
    assert {path.name for path in output.iterdir()} == {
        "files.jsonl.gz", "summary.json", "duplicates.json", "inventory.json", "tool-usage.json"
    }
    with gzip.open(output / "files.jsonl.gz", "rt", encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream]
    paths = {record["path"] for record in records}
    assert "train.py" in paths and "metrics.json" in paths
    assert not any(part in path for path in paths for part in (".git", ".venv", "node_modules", "var/releases", ".env", "credentials", "id_rsa"))
    train = next(record for record in records if record["path"] == "train.py")
    assert train["sha256"] == hashlib.sha256(payload).hexdigest()
    assert train["project_id"] is None
    attributed = next(record for record in records if record["path"] == "projects/P-1/config.yaml")
    assert attributed["project_id"] == "P-1"
    experiment = next(record for record in records if record["path"] == "experiments/hist-P-1-001.json")
    assert experiment["project_id"] == "P-1"
    assert summary["release_copies"]["files"] == 1
    assert summary["excluded"]["secret_files"] == 3
    assert summary["excluded"]["vcs_directories"] == 1
    assert summary["excluded"]["venv_directories"] == 1
    assert summary["excluded"]["node_modules_directories"] == 1

    duplicates = json.loads((output / "duplicates.json").read_text(encoding="utf-8"))
    group = next(group for group in duplicates["groups"] if "train.py" in group["paths"])
    assert group["paths"] == ["analysis.py", "train.py"]
    inventory = json.loads((output / "inventory.json").read_text(encoding="utf-8"))
    for category in ("training_or_analysis_code", "metrics_json", "metrics_csv", "model_weight",
                     "figure", "report", "notebook", "mlflow", "dvc", "config"):
        assert inventory["by_category"][category] >= 1
    tools = json.loads((output / "tool-usage.json").read_text(encoding="utf-8"))
    assert {row["tool"] for row in tools["tools"]} >= {"MLflow", "DVC", "Jupyter", "PyTorch"}


def test_streaming_hash_uses_requested_block_size(tmp_path):
    path = tmp_path / "large.bin"
    content = b"abcdefgh" * 200000
    path.write_bytes(content)
    assert sha256_file(path, block_size=17) == hashlib.sha256(content).hexdigest()
