import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_mlflow_lock_is_pinned_and_matches_direct_requirements():
    direct = (ROOT / "deploy/requirements-mlflow.in").read_text(encoding="utf-8")
    lock = (ROOT / "deploy/requirements-mlflow.lock").read_text(encoding="utf-8")
    assert "mlflow==3.18.0" in direct
    assert "Python 3.11.9" in lock and "pip freeze" in lock
    packages = {line.split("==", 1)[0].lower(): line for line in lock.splitlines()
                if line and not line.startswith("#") and "==" in line}
    assert packages["mlflow"].startswith("mlflow==3.18.0")
    assert packages["mlflow-skinny"].startswith("mlflow-skinny==3.18.0")
    assert packages["mlflow-tracing"].startswith("mlflow-tracing==3.18.0")
    assert packages["waitress"].startswith("waitress==")
    assert packages["gunicorn"].startswith("gunicorn==") and "platform_system" in packages["gunicorn"]
    for name, line in packages.items():
        if name != "gunicorn":
            assert " >" not in line and " <" not in line


def test_example_config_has_no_credentials_and_uses_project_var_paths():
    config = json.loads((ROOT / "config.mlflow.example.json").read_text(encoding="utf-8"))
    serialized = json.dumps(config).lower()
    assert "password" not in serialized and "token" not in serialized
    notebooks = config["notebooks"]
    assert notebooks["backend_store_uri"] == "sqlite:///var/mlflow/tracking.db"
    assert notebooks["artifacts_destination"] == "var/mlflow/artifacts"


def test_existing_service_and_backup_accept_the_mlflow_lock():
    service = (ROOT / "deploy/rmp-notebook-mlflow.service").read_text(encoding="utf-8")
    backup = (ROOT / "deploy/backup-notebook-mlflow.sh").read_text(encoding="utf-8")
    assert "python -m mlflow server" in service
    assert "--backend-store-uri sqlite://" in service and "--artifacts-destination" in service
    assert "/opt/rmp-notebook-mlflow/requirements.lock" in backup
    assert "requirements.lock >SHA256SUMS" in backup
