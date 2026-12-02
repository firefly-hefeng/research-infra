"""Complete run appendix and centrally generated Jupyter artifact for lab-mlflow runs."""
import json
import math
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .mlflow_reader import TrackingUnavailable

SENSITIVE = re.compile(r"(?:^|[._/-])(?:access[_-]?token|api[_-]?key|password|passwd|secret|authorization|credential|private[_-]?key|token)(?:$|[._/-])", re.I)


def clean(value):
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        sensitive_value = SENSITIVE.search(str(value.get("key","")))
        return {k: "[已隐藏凭据]" if SENSITIVE.search(k) or (k=="value" and sensitive_value) else clean(v)
                for k,v in value.items()}
    if isinstance(value, str) and "://" in value:
        value = re.sub(r"(://)[^/\s@]+@", r"\1", value)
        value = re.sub(r"([?&](?:[^&=\s]*(?:token|signature|credential|password|secret|api[_-]?key)[^&=\s]*)=)[^&\s\"']+", r"\1[redacted]", value, flags=re.I)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def pages(reader, endpoint, args, field):
    token, seen = "", set()
    while True:
        result = reader.request(endpoint, {**args, **({"page_token":token} if token else {})})
        yield from result.get(field, [])
        token = result.get("next_page_token")
        if not token:
            return
        if token in seen:
            raise TrackingUnavailable("Repeated MLflow continuation token")
        seen.add(token)


def appendix(reader, rid, keys):
    raw = reader.request("runs/get", {"run_id":rid})["run"]
    if raw["info"]["run_id"] != rid or str(raw["info"]["experiment_id"]) != reader.experiment_id():
        raise TrackingUnavailable("Run attribution changed")
    # The dashboard filters nonfinite final values. An unstable run can still have useful earlier steps.
    metric_keys = dict.fromkeys([*keys, *(row["key"] for row in raw.get("data", {}).get("metrics", []))])
    history = {key: list(pages(reader,"metrics/get-history",{"run_id":rid,"metric_key":key,"max_results":5000},"metrics")) for key in metric_keys}
    folders, visited, files = [""], {""}, []
    while folders:
        folder = folders.pop()
        for row in pages(reader,"artifacts/list",{"run_id":rid,"path":folder},"files"):
            path = row.get("path","")
            if path == "lab-eln" or path.startswith("lab-eln/"):
                continue
            files.append(row)
            if row.get("is_dir") and path not in visited:
                folders.append(path)
                visited.add(path)
    return clean({"run":raw,"metric_history":history,"artifacts":files})


def publish_copy(reader, appendix, document):
    info = appendix["run"]["info"]
    rid, eid = info["run_id"], str(info["experiment_id"])
    uri = urlsplit(info.get("artifact_uri",""))
    expected = "/" + eid + "/" + rid + "/artifacts"
    # Only the run's own default proxied artifact directory may receive this write.
    if not re.fullmatch("[0-9]+",eid) or not re.fullmatch("[0-9a-f]{32}",rid) or uri.scheme!="mlflow-artifacts" or uri.netloc or uri.path!=expected or uri.query or uri.fragment:
        return False
    url = reader.uri.geturl().rstrip("/")+"/api/2.0/mlflow-artifacts/artifacts"+expected+"/lab-eln/record.ipynb"
    blob = (json.dumps(document,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n").encode()
    request = Request(url, data=blob, method="PUT", headers={"Content-Type":"application/octet-stream"})
    with urlopen(request,timeout=45) as response:
        if response.status != 200:
            raise TrackingUnavailable("MLflow notebook publication failed")
    return True
