"""Read bounded, aggregate training records. Expose only recognised non-sample fields."""
import csv
import io
import json
import math
import re


TEXT_LOG_FILES = {"train.log", "training.log", "trainer.log", "metrics.log"}
HISTORY_FILES = {"history.json", "model.pt.history.json", "history.aggregate.json", "trainer_state.json",
                 "metrics.jsonl", "history.jsonl", "train.jsonl", "training_log.jsonl", "train_log.jsonl",
                 "metrics.csv", "history.csv", "results.csv", "metrics.tsv"}
RESULT_FILES = {"metrics.json", "metrics.aggregate.json", "results.aggregate.json", "summary.aggregate.json",
                "official_metrics.json", "all_results.json", "eval_results.json", "train_results.json",
                "progress.aggregate.json", "progress.json", "status.json", "summary.json", "report.json"}
CONTEXT_FILES = {"run-manifest.json", "run_manifest.json", "training_config.json", "training_args.json",
                 "hparams.json", "config.json", "environment.json", "run_environment.json", "versions.json"}
_METRICS = set("""loss accuracy acc auroc roc_auc auc auprc ap average_precision precision recall f1 f1_score
 balanced_accuracy macro_f1 micro_f1 mcc sensitivity specificity mae mse rmse wer cer bleu rouge perplexity
 reward entropy learning_rate lr grad_norm gradient_norm gradient_norm_mean train_classification train_ctc
 train_total ctc_lambda elapsed_seconds seconds train_runtime samples_per_second steps_per_second throughput
 peak_cuda_allocated_bytes finished total failures completed_records expected failed updates""".split())
_PREFIX = re.compile(r"^(?:train(?:ing)?|val(?:id(?:ation)?)?|eval(?:uation)?|test|dev|macro|micro|weighted)[_./-]")
_CONDITIONS = set("""seed random_seed learning_rate lr batch_size per_device_train_batch_size
 per_device_eval_batch_size gradient_accumulation_steps epochs num_train_epochs max_steps warmup_steps
 warmup_ratio weight_decay optimizer optim scheduler lr_scheduler_type precision dtype fp16 bf16 model
 model_id model_name model_name_or_path model_type method architecture attention context_limit max_new_tokens
 n threshold""".split())
_DATA = set("""dataset dataset_name dataset_id dataset_version data_version split subset data_split
 train_split eval_split split_hash dataset_hash dataset_sha256 split_sha256 manifest_sha256
 manifest_rows_sha256 data_fingerprint cache_index_sha256 data_revision dataset_revision""".split())
_ENV = set("""python python_version torch pytorch torch_version cuda cuda_version cudnn cudnn_version
 transformers transformers_version accelerate_version mlflow_version git_commit commit commit_sha
 git_sha code_sha code_sha256 container_image gpu_model device cuda_visible_devices platform""".split())
_CONTAINERS = {"training", "metrics", "results", "train", "eval", "val", "test", "validation", "config",
               "configuration", "conditions", "args", "environment", "versions", "runtime", "dataset"}
_PRIVATE_ROW = {"patient_id", "subject_id", "participant_id", "recording_id", "sample_id", "case_id",
                "speaker_id", "utterance_id", "filename", "file_name", "audio_path", "transcript",
                "prompt", "response", "prediction", "predictions", "patient_name", "participant_name"}
_SAFE_LABEL = re.compile(r"[\w ./+:@-]{1,150}\Z")
_STATE = {"running":"running", "training":"running", "in_progress":"running", "completed":"finished",
          "complete":"finished", "succeeded":"finished", "finished":"finished", "success":"finished",
          "failed":"failed", "error":"failed", "aborted":"failed", "cancelled":"failed", "canceled":"failed", "stopped":"failed"}
MAX_POINTS = 160


def file_role(name):
    name = name.lower()
    if name in HISTORY_FILES or name in TEXT_LOG_FILES or re.fullmatch(r"metrics-step-(\d+)\.json", name):
        return "history"
    if name in RESULT_FILES:
        return "result"
    if name in CONTEXT_FILES:
        return "context"


def number(value):
    if type(value) not in (int, float, str):
        return None
    try:
        n = float(value)
    except (ValueError, OverflowError):
        return None
    return n if math.isfinite(n) and abs(n) <= 1e100 else None


def metric_name(name):
    if not isinstance(name, str) or len(name) > 64:
        return False
    key = name.strip().lower()
    return key in _METRICS or _PREFIX.sub("", key) in _METRICS


def sample(points, limit=MAX_POINTS):
    if len(points) <= limit:
        return points
    return [points[round(i * (len(points) - 1) / (limit - 1))] for i in range(limit)]


def _simple(value):
    if isinstance(value, bool) or type(value) in (int, float) and number(value) is not None:
        return value
    if isinstance(value, str) and _SAFE_LABEL.fullmatch(value) and not re.search(
        r"(?i)(?:password|api[_-]?key|bearer |token[=:]|https?://|hf_[a-z0-9]{12,}|sk-[a-z0-9]{12,})", value
    ):
        return value


def _row(row, dest, metrics, prefix="", depth=0):
    for raw_key, value in row.items():
        if not isinstance(raw_key, str):
            continue
        key = raw_key.strip().lower()
        if isinstance(value, dict) and depth < 2 and key in _CONTAINERS and not (_PRIVATE_ROW & value.keys()):
            label = key + "/" if key in {"train","eval","val","test","validation"} else prefix
            _row(value, dest, metrics, label, depth + 1)
            continue
        if key in ("state", "status") and isinstance(value, str) and value.lower() in _STATE:
            dest["state"] = _STATE[value.lower()]
            dest["card_state"] = "stopped" if value.lower() in {"cancelled", "canceled", "aborted", "stopped"} else dest["state"]
        if metric_name(key) and number(value) is not None:
            metrics[prefix + key] = number(value)
        v = _simple(value)
        if v is not None:
            for name, fields in (("conditions", _CONDITIONS), ("dataset", _DATA), ("environment", _ENV)):
                if key in fields:
                    dest[name][key] = v


def log_rows(text):
    """Read aggregate key/value log lines without retaining surrounding free text."""
    fields = re.compile(
        r"(?<![\w./-])['\"]?([A-Za-z_][A-Za-z0-9_./-]*)['\"]?\s*[:=]\s*"
        r"(?:['\"]([^'\"\r\n]{0,150})['\"]|([^\s,;}]+))"
    )
    for line in text.splitlines():
        row = {key.lower(): quoted or plain for key, quoted, plain in fields.findall(line)}
        if _PRIVATE_ROW.intersection(row):
            continue
        state = re.fullmatch(r"(?:Training|Run) (completed|finished|failed|cancelled)[.!]?", line.strip(), re.I)
        if state:
            row["status"] = state[1].lower()
        if row:
            yield row


def parse_record(name, data, *, tail=False):
    """Rows with sample identifiers are omitted. File order survives when no step was recorded."""
    name = name.lower()
    role = file_role(name)
    record = {"role":role, "metrics":{}, "history":{}, "conditions":{}, "dataset":{}, "environment":{},
              "state":"unknown", "truncated":tail}
    text = data.decode("utf-8-sig")
    context = {}
    if name in TEXT_LOG_FILES:
        if text and not text.endswith("\n"):
            text = text.rsplit("\n", 1)[0] if "\n" in text else ""
            record["truncated"] = True
        rows = log_rows(text)
    elif name.endswith(".jsonl"):
        lines = text.splitlines()
        rows = []
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                if index != len(lines) - 1:
                    raise
                record["truncated"] = True
    elif name.endswith((".csv", ".tsv")):
        rows = csv.DictReader(io.StringIO(text), delimiter="\t" if name.endswith(".tsv") else ",")
    else:
        value = json.loads(text)
        if isinstance(value, dict):
            context = value
            rows = next((value[key] for key in ("log_history","history","epochs","metrics_history")
                         if isinstance(value.get(key), list)), [])
        else:
            rows = value if isinstance(value, list) else []
    if _PRIVATE_ROW.intersection(str(k).lower() for k in context):
        return None
    if name in {"run-manifest.json", "run_manifest.json"}:
        experiment_id = context.get("experiment_id")
        if isinstance(experiment_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", experiment_id):
            experiment = {"id": experiment_id}
            for key in ("experiment_name", "experiment_type", "run_id", "protocol"):
                label = _simple(context.get(key))
                if isinstance(label, str) and "/" not in label:
                    experiment[key] = label
            record["card_experiment"] = experiment
    _row(context, record, record["metrics"])
    step_file = re.fullmatch(r"metrics-step-(\d+)\.json", name)
    if step_file:
        rows = [dict(context, step=int(step_file[1]))]
    for i, row in enumerate(rows):
        if not isinstance(row,dict) or _PRIVATE_ROW.intersection(str(k).lower() for k in row):
            continue
        metrics = {}
        _row(row, record, metrics)
        axis, position = "index", i
        for key, label in (("global_step","step"), ("step","step"), ("updates","step"), ("epoch","epoch")):
            n = number(row.get(key))
            if n is not None:
                axis, position = label, n
                break
        for key, val in metrics.items():
            record["metrics"][key] = val
            # A partial log's window-relative row number is not a stable training coordinate.
            if not (tail and axis == "index"):
                record["history"].setdefault(key, []).append({"step":position,"value":val,"axis":axis})
    for key, points in record["history"].items():
        if len(points) > MAX_POINTS:
            record["truncated"] = True
        record["history"][key] = sample(points)
    useful = any(record[k] for k in ("metrics","conditions","environment","dataset")) or record["state"] != "unknown"
    return record if useful or record.get("card_experiment") else None
