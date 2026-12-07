"""Standalone training launcher and optional MLflow context for instrumented scripts."""
import argparse
from contextlib import contextmanager
import csv
import hashlib
from importlib import metadata
from importlib.util import find_spec
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit, urlunsplit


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


STANDARD_TAG_FIELDS = (
    "experiment_id", "owner", "research_direction", "hypothesis", "data_version", "code_version",
    "environment", "eln_path", "conclusion", "evaluation_protocol", "data_split", "backfill",
)


def research_tags(project_id, member_id, **fields):
    """Build the shared provenance schema, omitting facts the caller did not supply."""
    tags = {"research.project_id": str(project_id), "research.member_id": str(member_id)}
    for field in STANDARD_TAG_FIELDS:
        value = fields.get(field)
        if value is None:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            value = str(value)
        if value:
            tags["research." + field] = value
    return tags


def record_failure(mlflow, exc):
    """Retain the exception class without copying potentially sensitive exception text."""
    tags = {"research.error.type": type(exc).__name__[:120],
            "research.error.summary": type(exc).__name__[:120] + " during experiment execution"}
    try:
        mlflow.set_tags(tags)
    except Exception:
        print("MLflow 未能记录安全失败摘要（" + type(exc).__name__ + "）。", file=sys.stderr)


def project_notebook(mlflow, run_id, project, member, repository):
    run = mlflow.get_run(run_id)
    tags = run.data.tags
    url = ("https://rmp.wuwangwo.top/progress/api/notebooks/" + project + "/" + member
           + "/notebook.ipynb?run=" + run_id)
    summary = {"run_id":run_id,"status":run.info.status,"project_id":project,"member_id":member,
               "git_commit":tags.get("research.git.commit"),"data_version":tags.get("research.data_version"),
               "evaluation_protocol":tags.get("research.evaluation_protocol"),
               "metrics":{k:v for k,v in run.data.metrics.items() if math.isfinite(v)}}
    doc = {"nbformat":4,"nbformat_minor":5,"metadata":{"research":{"run_id":run_id,"project_id":project,"member_id":member}},
           "cells":[{"cell_type":"markdown","id":"experiment","metadata":{},
                     "source":"## 训练结束记录\n\n[查看管理端完整实验本]("+url+")"},
                    {"cell_type":"raw","id":"observed","metadata":{},"source":json.dumps(summary,ensure_ascii=False,indent=2)}]}
    destinations = [Path(repository)/".lab-mlflow"/"notebooks", Path.home()/".local"/"state"/"lab-mlflow"/"notebooks"]
    for directory in destinations:
        try:
            directory.mkdir(mode=0o700,parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=directory,delete=False,mode="w",encoding="utf-8") as f:
                json.dump(doc,f,ensure_ascii=False,allow_nan=False)
            target = directory/(run_id+".ipynb")
            os.replace(f.name,target)
            print("本次训练实验本 " + str(target), file=sys.stderr)
            return
        except OSError:
            if directory == destinations[-1]:
                raise


@contextmanager
def notebook_run(project_id, member_id, *, repository=".", name=None, data_version=None,
                 experiment_id=None, owner=None, research_direction=None, hypothesis=None,
                 eln_path=None, conclusion=None, evaluation_protocol=None, data_split=None,
                 code_version=None, environment=None, backfill=None):
    """Use inside a training script with MLFLOW_TRACKING_URI set to the team's server."""
    import mlflow

    if not os.environ.get("MLFLOW_TRACKING_URI"):
        raise ValueError("请将 MLFLOW_TRACKING_URI 设为实验室的 MLflow Tracking 地址")
    fields = dict(experiment_id=experiment_id, owner=owner, research_direction=research_direction,
                  hypothesis=hypothesis, data_version=data_version, code_version=code_version,
                  environment=environment, eln_path=eln_path, conclusion=conclusion,
                  evaluation_protocol=evaluation_protocol, data_split=data_split, backfill=backfill)
    active = mlflow.active_run()
    if active and active.data.tags.get("research.capture") == "autolog":
        if (active.data.tags.get("research.scope") != "node-private" and
                (active.data.tags.get("research.project_id"), active.data.tags.get("research.member_id")) != (project_id, member_id)):
            raise ValueError("训练启动器与脚本指定的项目或成员不一致")
        supplied = research_tags(project_id, member_id, **fields)
        supplied.pop("research.project_id", None)
        supplied.pop("research.member_id", None)
        if supplied:
            mlflow.set_tags(supplied)
        try:
            yield active
        except BaseException as exc:
            record_failure(mlflow, exc)
            raise
        return
    experiment = mlflow.set_experiment(experiment_name(project_id, member_id))
    provenance = git_tags(repository)
    if fields["code_version"] is None:
        fields["code_version"] = provenance.get("mlflow.source.git.commit")
    if fields["environment"] is None:
        fields["environment"] = capture_environment()
    tags = {**provenance, **research_tags(project_id, member_id, **fields)}
    # MLflow may infer a different checkout from the process cwd when the requested repository is unreadable.
    tags["research.git.commit"] = tags.get("mlflow.source.git.commit", "")
    with mlflow.start_run(experiment_id=experiment.experiment_id, run_name=name, tags=tags) as run:
        try:
            yield run
        except BaseException as exc:
            record_failure(mlflow, exc)
            raise


PACKAGES = ("mlflow", "torch", "torchvision", "lightning", "pytorch-lightning", "tensorflow",
            "keras", "transformers", "datasets", "accelerate", "scikit-learn", "xgboost",
            "lightgbm", "numpy", "pandas", "scipy")
DATA_ARGUMENTS = {"data": "input", "dataset": "input", "dataset_name": "input", "data_dir": "input",
                  "dataset_path": "input", "data_path": "input", "manifest": "input",
                  "train_file": "training", "train_data": "training", "train_data_path": "training",
                  "train_csv": "training", "train_manifest": "training", "val_csv": "validation",
                  "validation_file": "validation", "val_file": "validation",
                  "eval_data": "evaluation", "eval_data_path": "evaluation", "test_file": "test"}
NUMERIC_ARGUMENTS = {"seed", "random_seed", "random_state", "epochs", "num_train_epochs",
                     "batch_size", "per_device_train_batch_size", "per_device_eval_batch_size",
                     "lr", "learning_rate", "weight_decay", "max_steps", "warmup_steps",
                     "gradient_accumulation_steps", "max_length", "num_workers", "n_estimators"}


def capture_environment():
    environment = {"python": platform.python_version(), "os": platform.system() + " " + platform.release(),
                   "architecture": platform.machine(), "packages": {}, "gpus": []}
    for package in PACKAGES:
        try:
            environment["packages"][package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            pass
    # Device inventory on the training host. This does not establish which device a batch used.
    try:
        raw = subprocess.check_output(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                                       "--format=csv,noheader,nounits"], stderr=subprocess.DEVNULL,
                                      text=True, timeout=3)
        for row in list(csv.reader(raw.splitlines(), skipinitialspace=True))[:16]:
            if len(row) == 3 and row[2].strip().isdigit():
                environment["gpus"].append({"name": row[0].strip()[:120], "driver": row[1].strip()[:50],
                                            "memory_mib": int(row[2].strip())})
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return environment


def data_reference(value):
    """Keep a dataset locator without URL credentials, access signatures or fragments."""
    if not isinstance(value, str) or not value.strip() or len(value) > 2048 or any(ord(c) < 32 for c in value):
        return None
    if value.lstrip().startswith(("{", "[", "(")):
        return None
    if "://" not in value:
        return value.split("?", 1)[0].split("#", 1)[0][:360] or None
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        if ":" in host:
            host = "[" + host + "]"
        if url.port:
            host += ":" + str(url.port)
        if url.scheme not in {"https", "http", "s3", "gs", "hf", "file", "abfs"}:
            return None
        return urlunsplit((url.scheme, host, url.path, "", ""))[:360]
    except ValueError:
        return None


def declared_input(key, value, origin):
    source = data_reference(value)
    if not source:
        return None
    row = {"name": source.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or source,
           "source": source, "context": DATA_ARGUMENTS[key], "digest": None, "origin": origin}
    # A small manifest digest identifies the manifest itself, not all files it names.
    if "manifest" in key and "://" not in source and (origin == "argument" or Path(source).is_absolute()):
        path = Path(source)
        try:
            if path.is_file() and path.stat().st_size <= 1_048_576:
                with path.open("rb") as stream:
                    content = stream.read(1_048_577)
                if len(content) <= 1_048_576:
                    row["digest"] = "sha256:" + hashlib.sha256(content).hexdigest()
        except OSError:
            pass
    return row


def record_option(params, datasets, key, value, prefix, origin):
    key = key.replace("-", "_")
    if key in NUMERIC_ARGUMENTS and type(value) in (str, int, float) and len(str(value)) <= 40:
        try:
            if math.isfinite(float(value)):
                params[prefix + key] = str(value)
        except ValueError:
            pass
    if key in DATA_ARGUMENTS:
        row = declared_input(key, value, origin)
        if row and row not in datasets:
            datasets.append(row)


def config_inputs(params, datasets, key, value):
    """Store the fingerprint and allowlisted settings of a local training config without uploading it."""
    path = Path(value)
    if "://" in value or path.suffix.lower() not in {".json", ".yaml", ".yml", ".toml"}:
        return
    try:
        if not path.is_file() or path.stat().st_size > 128_000:
            return
        with path.open("rb") as stream:
            raw = stream.read(128_001)
        if len(raw) > 128_000:
            return
        params["launch." + key + ".file"] = path.name
        params["launch." + key + ".sha256"] = hashlib.sha256(raw).hexdigest()
        if path.suffix.lower() == ".json":
            config = json.loads(raw)
        elif path.suffix.lower() == ".toml":
            import tomllib
            config = tomllib.loads(raw.decode("utf-8"))
        else:
            import yaml
            config = yaml.safe_load(raw)
    except Exception:
        # Unavailable optional parser or malformed file: the training program retains its own handling.
        return
    if not isinstance(config, dict):
        return
    groups = [("", config)]
    for name in ("train", "training", "trainer", "data", "dataset", "optimizer"):
        if isinstance(config.get(name), dict):
            groups.append((name + ".", config[name]))
    for group, settings in groups:
        for field, scalar in settings.items():
            if isinstance(field, str):
                record_option(params, datasets, field, scalar, "config." + group, "config")


def launch_inputs(arguments):
    """Read only named data and training options. Never persist argv or environment wholesale."""
    params, datasets = {}, []
    for index, item in enumerate(arguments):
        if not item.startswith("--"):
            continue
        key, sep, value = item[2:].partition("=")
        key = key.replace("-", "_")
        if not sep:
            value = arguments[index + 1] if index + 1 < len(arguments) else ""
        if not value or value.startswith("--"):
            continue
        if key in {"config", "config_file", "config_path"}:
            config_inputs(params, datasets, key, value)
        else:
            record_option(params, datasets, key, value, "launch.", "argument")
    return params, datasets


def run_target(command):
    argv, search_path = sys.argv, sys.path[:]
    try:
        if command[0] == "-m":
            sys.argv = command[1:]
            sys.path[0] = os.getcwd()
            runpy.run_module(command[1], run_name="__main__", alter_sys=True)
        else:
            sys.argv = command[:]
            sys.path[0] = str(Path(command[0]).resolve().parent)
            runpy.run_path(command[0], run_name="__main__")
    finally:
        sys.argv, sys.path[:] = argv, search_path


def enable_training_autolog(mlflow):
    # MLflow 3.18's global switch for models leaves Lightning and TF checkpoints enabled.
    # Use its own post-import hooks so installing both frameworks never loads them into an unrelated job.
    mlflow.autolog(log_models=False, log_input_examples=False, log_model_signatures=False,
                   log_traces=False, log_datasets=True, exclusive=False, exclude_flavors=["pytorch", "tensorflow"])
    from mlflow.utils.import_hooks import register_post_import_hook

    def configure(module):
        flavor = "tensorflow" if module.__name__ == "tensorflow" else "pytorch"
        try:
            getattr(mlflow, flavor).autolog(log_models=False, log_model_signatures=False,
                                            log_datasets=True, checkpoint=False)
        except Exception:
            print("未能启用 " + flavor + " 的自动指标采集，训练将继续。", file=sys.stderr)

    for library in ("tensorflow", "pytorch_lightning", "lightning"):
        register_post_import_hook(configure, library)


def start_capture(project, member, repository, command, metadata=None, private_store=None):
    import mlflow

    if not os.getenv("MLFLOW_TRACKING_URI"):
        raise ValueError("缺少 MLFLOW_TRACKING_URI")
    if private_store is None:
        experiment = mlflow.set_experiment(experiment_name(project, member))
    else:
        # Serialize first-time SQL schema migration and experiment creation in this account.
        import fcntl
        import pwd
        import stat
        user = pwd.getpwuid(os.getuid())
        artifacts = (private_store / "artifacts").as_uri()
        for directory in (private_store, private_store / "artifacts"):
            info = directory.lstat()
            if (directory.resolve() != directory or not stat.S_ISDIR(info.st_mode) or
                    info.st_uid != user.pw_uid or stat.S_IMODE(info.st_mode) != 0o700):
                raise ValueError("私有跟踪目录未通过本账号权限核查。")
        if (os.getenv("MLFLOW_TRACKING_URI") != "sqlite:///" + str(private_store / "tracking.sqlite3") or
                os.getenv("_MLFLOW_SERVER_ARTIFACT_ROOT") != artifacts):
            raise ValueError("私有跟踪库或产物路径配置不一致。")
        fd = os.open(private_store/"init.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd,"rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            experiment = mlflow.get_experiment_by_name("node-private")
            if experiment is None:
                mlflow.create_experiment("node-private",artifact_location=artifacts)
            experiment = mlflow.set_experiment("node-private")
            if experiment.artifact_location != artifacts:
                raise ValueError("现有私有实验使用其他产物路径。")
    is_module = command[0] == "-m"
    entry = command[1] if is_module else Path(command[0]).name
    params, datasets = launch_inputs(command[2:] if is_module else command[1:])
    fields = dict(metadata or {})
    provenance = git_tags(repository)
    if fields.get("code_version") is None:
        fields["code_version"] = provenance.get("mlflow.source.git.commit")
    if fields.get("environment") is None:
        fields["environment"] = capture_environment()
    tags = {**provenance, **research_tags(project, member, **fields),
            "research.capture": "autolog", "research.training.entry": entry}
    if private_store is not None:
        del tags["research.project_id"], tags["research.member_id"]
        tags.update({"research.scope":"node-private","research.linux_account":user.pw_name,
                     "research.linux_uid":str(user.pw_uid),"research.node":os.uname().nodename})
    if os.getenv("LAB_MLFLOW_INTEGRATION") == "lab-mlflow/v1":
        tags["research.integration"] = "lab-mlflow/v1"
    tags["research.git.commit"] = tags.get("mlflow.source.git.commit", "")
    # One declaration per tag keeps independent locators within MLflow's tag size limit.
    for i, row in enumerate(datasets):
        tags[f"research.input.{i}"] = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
    # MLflow creates the server-side run before it checks this optional dependency.
    system_metrics = find_spec("psutil") is not None
    tags["research.system_metrics.enabled"] = str(system_metrics).lower()
    run = mlflow.start_run(experiment_id=experiment.experiment_id, run_name=entry, tags=tags,
                           log_system_metrics=system_metrics)
    try:
        if params:
            mlflow.log_params(params)
        enable_training_autolog(mlflow)
    except Exception:
        # The explicit run still records provenance and any metrics the training code logs itself.
        print("MLflow 自动集成未完全启用，已保留本次运行及启动环境。", file=sys.stderr)
    return mlflow, run.info.run_id


@contextmanager
def initialization_environment():
    # Bound initial network failure; an inherited MLflow run ID must not reopen another job's run.
    defaults = {"MLFLOW_HTTP_REQUEST_TIMEOUT": "8", "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "0"}
    original = {key: os.getenv(key) for key in (*defaults, "MLFLOW_RUN_ID")}
    try:
        for key, value in defaults.items():
            os.environ.setdefault(key, value)
        os.environ.pop("MLFLOW_RUN_ID", None)
        yield
    finally:
        for key, value in original.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main(arguments=None):
    args = list(sys.argv[1:] if arguments is None else arguments)
    parser = argparse.ArgumentParser(description="自动记录 Python 训练。用 -- 隔开原脚本或 -m 模块及其参数。")
    parser.add_argument("--project", default=os.getenv("RESEARCH_PROJECT_ID"))
    parser.add_argument("--member", default=os.getenv("RESEARCH_MEMBER_ID"))
    parser.add_argument("--repository", default=".", help="记录 Git 提交的工作目录")
    parser.add_argument("--private-store", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--account-fallback", type=Path, help=argparse.SUPPRESS)
    for field in STANDARD_TAG_FIELDS:
        if field == "environment":
            continue
        if field == "backfill":
            parser.add_argument("--backfill", action="store_true", default=None)
        else:
            # Optional scientific facts are explicit CLI declarations, never inherited guesses.
            parser.add_argument("--" + field.replace("_", "-"))
    separator = args.index("--") if "--" in args else len(args)
    options = parser.parse_args(args[:separator])
    command = args[separator + 1:]
    if not command or (command[0].startswith("-") and (command[0] != "-m" or len(command) < 2)):
        parser.error("请在 -- 后提供训练脚本路径或 -m 模块名")
    # torchrun/SLURM execute this entry once per process; only the global leader opens a run.
    rank_names = ("RANK", "SLURM_PROCID", "OMPI_COMM_WORLD_RANK", "PMI_RANK")
    rank = next((os.environ[k] for k in rank_names if k in os.environ), None)
    ranks = [rank] if rank is not None else [os.getenv("LOCAL_RANK", "0"), os.getenv("GROUP_RANK", "0"), os.getenv("NODE_RANK", "0")]
    if any(r.isdecimal() and int(r) > 0 for r in ranks):
        return run_target(command)
    if options.private_store is None and not options.project:
        binding = Path(options.repository) / ".research-notebook.json"
        if binding.is_file():
            try:
                if binding.stat().st_size > 2048:
                    raise ValueError()
                options.project = json.loads(binding.read_text(encoding="utf-8"))["project_id"]
            except (OSError, ValueError, TypeError, KeyError):
                parser.error(".research-notebook.json 需要有效的 project_id")
    if options.private_store is None:
        try:
            experiment_name(options.project, options.member)
        except ValueError as exc:
            parser.error(str(exc))
    metadata = {field: getattr(options, field) for field in STANDARD_TAG_FIELDS
                if field != "environment" and getattr(options, field) is not None}
    try:
        with initialization_environment():
            if options.private_store is not None:
                mlflow, run_id = start_capture(None, None, options.repository, command,
                                               metadata=metadata, private_store=options.private_store)
            elif metadata:
                mlflow, run_id = start_capture(options.project, options.member, options.repository, command,
                                               metadata=metadata)
            else:
                # Keep the original four-argument extension point for existing launch wrappers.
                mlflow, run_id = start_capture(options.project, options.member, options.repository, command)
    except Exception as exc:
        # A tracker outage must not retry training or suppress the original program's exit status.
        if options.private_store is None and options.account_fallback and options.account_fallback.is_file():
            print("团队跟踪初始化未获确认（" + type(exc).__name__ + "）；转入本节点账号私有库，尚未执行训练。",
                  file=sys.stderr, flush=True)
            os.execv(sys.executable,[sys.executable,str(options.account_fallback),"run","--store","private",
                                     "--root",str(options.repository),"--",*command])
        print("未连接到实验跟踪服务（" + type(exc).__name__ + "）。原训练将照常执行一次；本次自动运行记录不可用。",
              file=sys.stderr)
        return run_target(command)
    print("实验运行 " + run_id, file=sys.stderr)
    status = "FINISHED"
    failure = None
    owner = os.getpid()
    terminated = False
    original_term = signal.getsignal(signal.SIGTERM)

    def terminate(signum, frame):
        nonlocal terminated
        terminated = True
        raise SystemExit(128 + signum)

    if original_term == signal.SIG_DFL:
        signal.signal(signal.SIGTERM, terminate)
    try:
        return run_target(command)
    except KeyboardInterrupt as exc:
        status, failure = "KILLED", exc
        raise
    except SystemExit as exc:
        status = "FINISHED" if exc.code is None or exc.code == 0 else "FAILED"
        if status != "FINISHED":
            failure = exc
        if terminated:
            status = "KILLED"
        raise
    except BaseException as exc:
        status, failure = "FAILED", exc
        raise
    finally:
        if signal.getsignal(signal.SIGTERM) is terminate:
            signal.signal(signal.SIGTERM, original_term)
        try:
            if os.getpid() == owner and mlflow.active_run() and mlflow.active_run().info.run_id == run_id:
                if failure is not None:
                    record_failure(mlflow, failure)
                mlflow.end_run(status=status)
                if options.private_store is not None and options.account_fallback:
                    try:
                        import pwd
                        account_cli = runpy.run_path(str(options.account_fallback))
                        record = account_cli["private_report"](options.private_store, pwd.getpwuid(os.getuid()), run_id)
                        if record is None:
                            raise ValueError("私有运行尚未读回")
                        path = account_cli["save_private_notebook"](options.private_store, record)
                        print("本节点账号私有实验本 " + path, file=sys.stderr)
                    except Exception as exc:
                        print("私有实验本写入失败（" + type(exc).__name__ + "），可用 verify RUN_ID --store private --save 重建。",
                              file=sys.stderr)
                elif os.getenv("LAB_MLFLOW_INTEGRATION") == "lab-mlflow/v1":
                    try:
                        project_notebook(mlflow,run_id,options.project,options.member,options.repository)
                    except Exception as exc:
                        print("本地实验本写入失败（" + type(exc).__name__ + "），可按 Run ID 从团队实验本取回。",file=sys.stderr)
        except Exception as exc:
            print("MLflow 未确认最终运行状态（" + type(exc).__name__ + "）。请以训练退出状态复核。",
                  file=sys.stderr)
        if terminated:
            signal.raise_signal(signal.SIGTERM)


if __name__ == "__main__":
    main()
