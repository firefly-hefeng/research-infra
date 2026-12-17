"""Read a single project/member experiment through MLflow's versioned Tracking REST API."""
import base64
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
import math
import os
import re
from urllib.parse import quote, urlencode, urlsplit

from .tracking import PACKAGES, data_reference, experiment_name


class TrackingUnavailable(Exception):
    pass


class RunNotFound(Exception):
    pass


def tracking_uri(cfg):
    return cfg.get("notebooks", {}).get("tracking_uri") or os.getenv("MLFLOW_TRACKING_URI", "")


def http_url(value, *, base=False):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
        if (url.scheme not in ("http", "https") or not url.hostname or url.username or url.password
                or url.query or (url.fragment and base)):
            return None
    except ValueError:
        return None
    return value.rstrip("/") if base else value


def tracking_public_url(cfg):
    notebooks = cfg.get("notebooks", {})
    return http_url(notebooks.get("tracking_public_url"), base=True) or http_url(tracking_uri(cfg), base=True)


class Reader:
    def __init__(self, cfg, project_id, member_id):
        self.uri = urlsplit(tracking_uri(cfg))
        self.public_url = tracking_public_url(cfg)
        self.name = experiment_name(project_id, member_id)

    def request(self, endpoint, fields, *, post=False, allow_missing=False):
        url = self.uri
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise TrackingUnavailable()
        headers = {"Accept": "application/json"}
        token = os.getenv("MLFLOW_TRACKING_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        elif os.getenv("MLFLOW_TRACKING_USERNAME") and os.getenv("MLFLOW_TRACKING_PASSWORD"):
            credentials = os.environ["MLFLOW_TRACKING_USERNAME"] + ":" + os.environ["MLFLOW_TRACKING_PASSWORD"]
            headers["Authorization"] = "Basic " + base64.b64encode(credentials.encode()).decode()
        path = url.path.rstrip("/") + "/api/2.0/mlflow/" + endpoint
        body = None
        if post:
            body = json.dumps(fields).encode()
            headers["Content-Type"] = "application/json"
        else:
            path += "?" + urlencode(fields)
        conn_cls = HTTPSConnection if url.scheme == "https" else HTTPConnection
        conn = conn_cls(url.hostname, url.port, timeout=5)
        try:
            conn.request("POST" if post else "GET", path, body=body, headers=headers)
            response = conn.getresponse()
            raw = response.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise TrackingUnavailable()
            doc = json.loads(raw)
            if not isinstance(doc, dict):
                raise TrackingUnavailable()
            if response.status != 200:
                if allow_missing and doc.get("error_code") == "RESOURCE_DOES_NOT_EXIST":
                    return None
                raise TrackingUnavailable()
            return doc
        except (OSError, HTTPException, ValueError) as exc:
            raise TrackingUnavailable() from exc
        finally:
            conn.close()

    def experiment_id(self):
        result = self.request("experiments/get-by-name", {"experiment_name": self.name}, allow_missing=True)
        if result is None:
            return None
        experiment = result.get("experiment") or {}
        if experiment.get("name") != self.name or not experiment.get("experiment_id"):
            raise TrackingUnavailable()
        if experiment.get("lifecycle_stage") == "deleted":
            return None
        return str(experiment["experiment_id"])

    def runs(self, page_token="", *, related_readers=()):
        # MLflow orders and paginates the full experiment set with one cursor.
        experiments = list(dict.fromkeys(
            eid for reader in (self, *related_readers) if (eid := reader.experiment_id()) is not None
        ))
        if not experiments:
            return {"tracking_status": "no_experiment", "runs": [], "more_runs": False, "next_page_token": ""}
        args = {"experiment_ids": experiments, "max_results": 50, "order_by": ["attributes.start_time DESC"]}
        if page_token:
            args["page_token"] = page_token
        result = self.request("runs/search", args, post=True)
        runs = [project_run(r, self.public_url) for r in result.get("runs", [])
                if str(r.get("info", {}).get("experiment_id")) in experiments]
        token = result.get("next_page_token") or ""
        return {"tracking_status": "ok", "runs": runs, "more_runs": bool(token), "next_page_token": token}

    def check_run(self, run_id):
        experiment = self.experiment_id()
        if experiment is None:
            raise RunNotFound()
        result = self.request("runs/get", {"run_id": run_id}, allow_missing=True)
        info = ((result or {}).get("run") or {}).get("info", {})
        if info.get("run_id") != run_id or str(info.get("experiment_id")) != experiment or info.get("lifecycle_stage") == "deleted":
            raise RunNotFound()
        return project_run(result["run"], self.public_url)

    def history(self, run_id, metric):
        self.check_run(run_id)
        result = self.request("metrics/get-history", {"run_id": run_id, "metric_key": metric, "max_results": 1000})
        points = [{"step": x.get("step", 0), "timestamp": x.get("timestamp"), "value": x["value"]}
                  for x in result.get("metrics", [])[:1000] if finite(x.get("value"))]
        points.sort(key=lambda x: (x["step"], x["timestamp"] or 0))
        return {"metric": metric, "points": points,
                "truncated": bool(result.get("next_page_token")) or len(result.get("metrics", [])) > 1000}

    def artifacts(self, run_id, path):
        self.check_run(run_id)
        result = self.request("artifacts/list", {"run_id": run_id, "path": path})
        files = result.get("files", [])
        return {"artifacts": [{"path": x["path"], "is_dir": bool(x.get("is_dir")), "size": x.get("file_size")}
                              for x in files[:200] if isinstance(x.get("path"), str)],
                "truncated": bool(result.get("next_page_token")) or len(files) > 200}


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def json_object(value):
    if isinstance(value, str) and len(value) <= 12_000:
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def run_environment(tags):
    raw = json_object(tags.get("research.environment"))
    if not raw:
        return {}
    env = {k: raw[k][:150] for k in ("python", "os", "architecture") if isinstance(raw.get(k), str)}
    env["packages"] = {k: v[:120] for k, v in json_object(raw.get("packages")).items()
                       if k in PACKAGES and isinstance(v, str)}
    env["gpus"] = []
    devices = raw.get("gpus")
    for device in devices[:16] if isinstance(devices, list) else []:
        if isinstance(device, dict) and isinstance(device.get("name"), str):
            env["gpus"].append({"name": device["name"][:120], "driver": str(device.get("driver", ""))[:50],
                                "memory_mib": device.get("memory_mib") if type(device.get("memory_mib")) is int else None})
    return env


def run_datasets(run, tags):
    rows = []
    for key, value in tags.items():
        if not re.fullmatch(r"research\.input\.\d+", key):
            continue
        raw = json_object(value)
        source = data_reference(raw.get("source"))
        if source and raw.get("origin") in ("argument", "config"):
            rows.append({"name": data_reference(raw.get("name")) or source, "source": source,
                         "context": str(raw.get("context") or "input")[:120], "digest": raw.get("digest"),
                         "origin": raw["origin"]})
    for item in (run.get("inputs") or {}).get("dataset_inputs", []):
        dataset = item.get("dataset") or {}
        if not isinstance(dataset.get("name"), str):
            continue
        data_source = json_object(dataset.get("source"))
        source = next((loc for key in ("uri", "path", "url", "dataset_id")
                       if (loc := data_reference(data_source.get(key)))), None)
        context = next((t["value"] for t in item.get("tags", [])
                        if t.get("key") == "mlflow.data.context" and isinstance(t.get("value"), str)), None)
        rows.append({"name": data_reference(dataset["name"]) or "MLflow dataset", "source": source,
                     "context": context, "digest": dataset.get("digest"), "origin": "mlflow"})
    return rows


def metric_metadata(tags):
    result = {}
    for key, value in tags.items():
        match = re.fullmatch(r"research\.metric\.(.+)\.(unit|aggregation|direction)", key)
        if match:
            result.setdefault(match.group(1), {})[match.group(2)] = value
    return result


def entities(raw):
    # MlflowClient Run.to_dictionary uses mappings; Tracking REST uses key/value arrays.
    if isinstance(raw, dict):
        return dict(raw)
    return {item["key"]: item["value"] for item in raw or []}


def project_run(run, public_url=None):
    info = run["info"]
    data = run.get("data") or {}
    tags = entities(data.get("tags"))
    commit = tags.get("research.git.commit", tags.get("mlflow.source.git.commit", ""))
    experiment = str(info.get("experiment_id") or "")
    link = http_url(tags.get("research.mlflow_run_url"))
    base = http_url(public_url, base=True)
    if link is None and base and experiment:
        link = base + "/#/experiments/" + quote(experiment, safe="") + "/runs/" + quote(info["run_id"], safe="")
    return {
        "id": info["run_id"], "name": info.get("run_name") or tags.get("mlflow.runName") or info["run_id"],
        "status": info.get("status"), "start_time": info.get("start_time"), "end_time": info.get("end_time"),
        "params": entities(data.get("params")),
        "metrics": {key: value for key, value in entities(data.get("metrics")).items() if finite(value)},
        "project_id": tags.get("research.project_id"), "member_id": tags.get("research.member_id"),
        **({"tracking_scope": tags["research.scope"]} if tags.get("research.scope") else {}),
        "experiment_id": tags.get("research.experiment_id"), "owner": tags.get("research.owner"),
        "research_direction": tags.get("research.research_direction"), "hypothesis": tags.get("research.hypothesis"),
        "data_version": tags.get("research.data_version"), "data_split": tags.get("research.data_split"),
        "evaluation_protocol": tags.get("research.evaluation_protocol"), "code_version": tags.get("research.code_version"),
        "eln_path": tags.get("research.eln_path"), "conclusion": tags.get("research.conclusion"),
        "backfill": {"true": True, "false": False}.get(tags.get("research.backfill")),
        "mlflow_experiment_id": experiment or None, "mlflow_run_url": link,
        **({"integration": "lab-mlflow/v1"} if tags.get("research.integration") == "lab-mlflow/v1" else {}),
        "metric_metadata": metric_metadata(tags),
        "error": {"type": tags.get("research.error.type"), "summary": tags.get("research.error.summary")}
                 if tags.get("research.error.type") else None,
        "git_commit": commit if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) else None,
        "git_dirty": {"true": True, "false": False}.get(tags.get("research.git.dirty")),
        "capture": "autolog" if tags.get("research.capture") == "autolog" else None,
        "environment": run_environment(tags), "datasets": run_datasets(run, tags),
    }
