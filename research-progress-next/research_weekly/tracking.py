"""Training-side MLflow entry point. Importing this module does not require MLflow."""
from contextlib import contextmanager
import os
import re
import subprocess


def experiment_name(project_id, member_id):
    for key in (project_id, member_id):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", key):
            raise ValueError("项目或成员编号无效")
    return f"research/{project_id}/{member_id}"


def git_tags(repository):
    """Capture the training checkout when the run starts, including untracked changes."""
    def git(*args):
        return subprocess.run(["git", "-C", os.fspath(repository), *args], check=True,
                              capture_output=True, timeout=15).stdout
    try:
        sha = git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
            return {"research.git.dirty": "unknown"}
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return {"research.git.dirty": "unknown"}
    tags = {"mlflow.source.git.commit": sha}
    try:
        status = git("--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=normal")
        tags["research.git.dirty"] = "true" if status else "false"
    except (OSError, subprocess.SubprocessError):
        tags["research.git.dirty"] = "unknown"
    return tags


@contextmanager
def notebook_run(project_id, member_id, *, repository=".", name=None, data_version=None):
    """Use inside a training script with MLFLOW_TRACKING_URI set to the team's server."""
    import mlflow

    if not os.environ.get("MLFLOW_TRACKING_URI"):
        raise ValueError("请将 MLFLOW_TRACKING_URI 设为实验室的 MLflow Tracking 地址")
    experiment = mlflow.set_experiment(experiment_name(project_id, member_id))
    tags = {**git_tags(repository), "research.project_id": project_id, "research.member_id": member_id}
    # MLflow may infer a different checkout from the process cwd when the requested repository is unreadable.
    tags["research.git.commit"] = tags.get("mlflow.source.git.commit", "")
    if data_version:
        tags["research.data_version"] = str(data_version)
    with mlflow.start_run(experiment_id=experiment.experiment_id, run_name=name, tags=tags) as run:
        yield run
