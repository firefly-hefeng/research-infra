"""Durable, single-writer Feishu receipts and snapshots for shared-library uploads."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import tempfile
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

from shared_assets import ID, ROOTS, SCHEMA, collect, validated, validated_aliases

API = "https://open.feishu.cn/open-apis"
KEY_FIELD, INFO_FIELD = "平台资产ID", "平台入库信息"
RECORD = re.compile(r"rec[A-Za-z0-9]+\Z")
INVISIBLE_CHARS = re.compile(r"[\u200b-\u200d\u2060\ufeff]")
RECORD_NOT_FOUND_CODES = frozenset({"1254043", "1254004", "http_404", "record_not_found"})
PATH_FIELDS = (
    "共享目录", "共享位置", "存放位置或领取入口", "实际存放地址",
    "存储路径", "服务器路径", "本地路径", "目录路径", "路径", "存放位置",
    "path", "location",
)
VERSION_FIELDS = ("固定版本", "版本号", "版本", "version")
NODE_FIELDS = ("服务器节点", "节点", "node")
_PATH_TOKEN = r"[^\s\u3000-\u303f\uff00-\uffef\u4e00-\u9fff;,)\]}\"'<>`\\]+"
_PATH_LEFT = r"(?:^|[\s：:（(\[【,;，；、])"
_SHARE_PATH_RE = re.compile(_PATH_LEFT + r"(?P<path>/data/share(?:/" + _PATH_TOKEN + r")?)")
_NODE_PATH_RE = re.compile(
    _PATH_LEFT
    + r"(?:\[(?P<md_host>[^\]\s]+)\]\(https?://[^)\s]+\)|(?P<raw_host>[A-Za-z0-9._-]+))"
    + r"\s*:\s*(?P<path>/" + _PATH_TOKEN + r")"
)
_SHARE_CONTAINER_ROOTS = frozenset({"/data/share", "/data/share/datasets", "/data/share/models", "/data/share/bench"})
FIELD_OWNERSHIP = {
    "disk_authoritative": [KEY_FIELD, INFO_FIELD, "location", "version"],
    "feishu_human_authoritative": "all_non_machine_columns_including_human_edited_title",
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def plain(value):
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        if "value" in value:
            return plain(value["value"])
        for key in ("text", "link", "name", "en_name"):
            part = value.get(key)
            if isinstance(part, str) and part:
                return plain(part)
        return ""
    if isinstance(value, list):
        if not value:
            return ""
        if any(isinstance(part, dict) and ("text" in part or "link" in part or "type" in part) for part in value):
            chunks = []
            for part in value:
                if isinstance(part, dict):
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        chunks.append(text)
                    elif isinstance(part.get("link"), str) and part.get("link"):
                        chunks.append(part["link"])
                    elif isinstance(part.get("name"), str) and part.get("name"):
                        chunks.append(part["name"])
                elif isinstance(part, str):
                    chunks.append(part)
                elif isinstance(part, (int, float)) and not isinstance(part, bool):
                    chunks.append(str(part))
            return plain("".join(chunks))
        parts = [plain(part) for part in value]
        return ", ".join(part for part in parts if part)
    return ""


def _strip_invisibles(text):
    return INVISIBLE_CHARS.sub("", unicodedata.normalize("NFC", text))


def normalize_title(value):
    return " ".join(_strip_invisibles(plain(value)).split())


def _clean_key(value):
    return _strip_invisibles(plain(value)).strip()


def candidate_titles(payload):
    titles = []
    raw_names = [payload["fields"]["title"], *(payload.get("aliases") or [])]
    for name in raw_names:
        norm = normalize_title(name)
        if norm and norm not in titles:
            titles.append(norm)
    return titles


def entry_info(payload):
    fields = payload['fields']
    labels = {'title': '名称', 'version': '版本', 'quantity': '规模', 'summary': '简介',
              'source': '来源', 'license': '许可', 'usage': '使用说明',
              'task': '评测任务', 'split': '数据划分', 'metric': '指标'}
    lines = ['共享目录：' + payload['location']]
    for key, label in labels.items():
        if key in fields:
            lines.append(label + '：' + fields[key])
    lines.append('完整介绍和固定版本：见共享目录中的 README.md。')
    return '\n'.join(lines)


def parse_entry_info(text):
    path, version = None, None
    for line in plain(text).splitlines():
        stripped = line.strip()
        if path is None:
            for prefix in ("共享目录：", "共享目录:"):
                if stripped.startswith(prefix):
                    value = stripped[len(prefix):].strip()
                    if value:
                        path = value
                    break
        if version is None:
            for prefix in ("版本：", "版本:"):
                if stripped.startswith(prefix):
                    value = stripped[len(prefix):].strip()
                    if value:
                        version = value
                    break
    return {"path": path, "version": version}


def validate_api_base(url):
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Invalid Feishu API base URL")
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Invalid Feishu API base URL")
    if parsed.scheme == "https" and parsed.hostname == "open.feishu.cn" and parsed.path in ("", "/open-apis"):
        return cleaned
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1") and parsed.port:
        return cleaned
    raise ValueError("Unsupported Feishu API base URL")


class LedgerError(Exception):
    """Only safe error codes are persisted; remote bodies may contain credentials."""
    def __init__(self, code, *, uncertain=False):
        self.code, self.uncertain = str(code), uncertain
        super().__init__(self.code)


def _is_record_not_found(exc):
    return isinstance(exc, LedgerError) and exc.code in RECORD_NOT_FOUND_CODES


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'Redirect refused', headers, fp)


class Feishu:
    def __init__(self, config, *, api_base=None):
        self.base = config["base_token"]
        self.api_base = validate_api_base(api_base or config.get("api_base") or API)
        app_id = os.environ.get("RMP_FEISHU_APP_ID", "")
        secret = os.environ.get("RMP_FEISHU_APP_SECRET", "")
        if not app_id or not secret:
            raise LedgerError("credentials_missing")
        self.token = None
        result = self.request("POST", "/auth/v3/tenant_access_token/internal",
                              {"app_id": app_id, "app_secret": secret})
        token = result.get("tenant_access_token")
        if not isinstance(token, str) or not token:
            raise LedgerError("invalid_token_response", uncertain=True)
        self.token = token

    def request(self, method, path, body=None):
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = Request(self.api_base + path, None if body is None else canonical(body).encode(), headers, method=method)
        try:
            with build_opener(NoRedirect()).open(req, timeout=20) as response:
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise LedgerError("response_too_large", uncertain=True)
            data = json.loads(raw)
        except HTTPError as exc:
            err_code = None
            try:
                err_raw = exc.read(65_536)
                err_data = json.loads(err_raw) if err_raw else None
                if isinstance(err_data, dict) and type(err_data.get("code")) is int and err_data["code"] != 0:
                    err_code = err_data["code"]
            except (OSError, ValueError, TypeError):
                pass
            if err_code is not None:
                uncertain = (exc.code >= 500 or exc.code == 408 or err_code in (1255006, 1255040, 1254608)
                             or str(err_code).startswith("1255"))
                raise LedgerError(err_code, uncertain=uncertain) from None
            raise LedgerError("http_" + str(exc.code), uncertain=exc.code >= 500 or exc.code == 408) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise LedgerError("transport_or_response", uncertain=True) from None
        if not isinstance(data, dict) or "code" not in data:
            raise LedgerError("invalid_response", uncertain=True)
        if data["code"] != 0:
            code = data["code"]
            raise LedgerError(code, uncertain=code in (1255006, 1255040, 1254608) or str(code).startswith("1255"))
        return data

    def path(self, table):
        return f"/bitable/v1/apps/{self.base}/tables/{table}"

    def pages(self, method, path, body=None):
        token, seen = None, set()
        for _ in range(200):
            query = {"page_size": 100, **({"page_token": token} if token else {})}
            data = self.request(method, path + "?" + urlencode(query), body).get("data") or {}
            items = data.get("items")
            if items is None:
                items = []
            if not isinstance(items, list):
                raise LedgerError("invalid_response", uncertain=True)
            yield from items
            if not data.get("has_more"):
                return
            token = data.get("page_token")
            if not token or token in seen:
                raise LedgerError("incomplete_pagination")
            seen.add(token)
        raise LedgerError("pagination_limit")

    def fields(self, table):
        return list(self.pages("GET", self.path(table) + "/fields"))

    def find(self, table, field, value):
        body = {"filter": {"conjunction": "and", "conditions": [
            {"field_name": field, "operator": "is", "value": [value]}]}, "automatic_fields": False}
        return list(self.pages("POST", self.path(table) + "/records/search", body))

    def list_records(self, table):
        return list(self.pages("POST", self.path(table) + "/records/search", {"automatic_fields": False}))

    def get(self, table, record):
        data = self.request("GET", self.path(table) + "/records/" + record).get("data") or {}
        row = data.get("record")
        if not isinstance(row, dict):
            raise LedgerError("invalid_response", uncertain=True)
        return row

    def create(self, table, fields, token):
        return self.request("POST", self.path(table) + "/records?" + urlencode({"client_token": token}),
                            {"fields": fields})["data"]["record"]

    def update(self, table, record, fields):
        return self.request("PUT", self.path(table) + "/records/" + record, {"fields": fields})


def load_config(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    if not re.fullmatch(r"[A-Za-z0-9]+", config.get("base_token", "")):
        raise ValueError("Set the Base app token, not the wiki node token")
    tables = config.get("tables", {})
    if not tables or any(kind not in ROOTS for kind in tables):
        raise ValueError("Configure dataset, model and/or bench tables")
    for table in tables.values():
        if not isinstance(table, dict) or not re.fullmatch(r"tbl[A-Za-z0-9]+", table.get("table_id", "")) or not isinstance(table.get("name_field"), str) or not table["name_field"].strip():
            raise ValueError("Invalid table configuration")
        for opt in ("path_field", "version_field", "node_field"):
            if table.get(opt) is not None and (not isinstance(table[opt], str) or not table[opt].strip()):
                raise ValueError("Invalid table configuration: " + opt)
    bindings = config.get("bindings", {})
    if not isinstance(bindings, dict) or any(not isinstance(value, str) or not RECORD.fullmatch(value) for value in bindings.values()):
        raise ValueError("Invalid administrator record bindings")
    if config.get("api_base") is not None:
        config["api_base"] = validate_api_base(config["api_base"])
    if config.get("auto_claim_unique_title") is not None and not isinstance(config["auto_claim_unique_title"], bool):
        raise ValueError("Invalid auto_claim_unique_title flag")
    node_hosts = config.get("node_hosts")
    if node_hosts is not None:
        if not isinstance(node_hosts, dict) or any(
            not isinstance(k, str) or not k.strip() or v not in ("101", "47")
            for k, v in node_hosts.items()
        ):
            raise ValueError("Invalid node_hosts configuration")
    return config


def check_access(client, config):
    """This proves read/schema access only; real writes still require a canary."""
    checks = {}
    for kind, table in config["tables"].items():
        fields = {row["field_name"]: row for row in client.fields(table["table_id"])}
        needed = (table["name_field"], KEY_FIELD, INFO_FIELD)
        missing = [name for name in needed if name not in fields or fields[name].get("type") != 1]
        if missing:
            raise LedgerError("text_columns_missing:" + kind + ":" + ",".join(missing))
        if not fields[table["name_field"]].get("is_primary"):
            raise LedgerError("configured_name_not_primary:" + kind)
        client.find(table["table_id"], KEY_FIELD, "sounex:permission-probe:no-record")
        checks[kind] = "schema_and_read_verified_write_not_yet_verified"
    return checks


@contextmanager
def locked(state):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / "asset-ledger.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LedgerError("worker_already_running") from None
        yield


class Queue:
    def __init__(self, path, config):
        self.config = config
        self.db = sqlite3.connect(path, timeout=15)
        self.db.row_factory = sqlite3.Row
        os.chmod(path, 0o600)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, target TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bindings (asset TEXT PRIMARY KEY, table_id TEXT, record_id TEXT,
                                                UNIQUE(table_id, record_id));
            CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, asset TEXT NOT NULL, digest TEXT NOT NULL,
                payload TEXT NOT NULL, client_token TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0, retry_at REAL NOT NULL DEFAULT 0,
                error TEXT, verified_at TEXT);
        """)
        target_tables = {
            kind: {"table_id": table["table_id"], "name_field": table["name_field"]}
            for kind, table in config["tables"].items()
        }
        target = canonical({"base": config["base_token"], "tables": target_tables})
        saved = self.db.execute("SELECT target FROM settings WHERE id=1").fetchone()
        if saved and saved[0] != target:
            self.db.close()
            raise LedgerError("target_changed_requires_new_state_directory")
        self.db.execute("INSERT OR IGNORE INTO settings VALUES (1,?)", (target,))
        self.db.commit()

    def enqueue(self, snapshot):
        count = 0
        for row in snapshot["items"]:
            if not row.get("declared") or row.get("ledger_requested") is not True:
                continue
            kind = row["kind"]
            if kind not in self.config["tables"]:
                raise LedgerError("table_not_configured:" + kind)
            prefix = "/data/share/" + ROOTS[kind] + "/"
            slug = row["location"].removeprefix(prefix)
            if not row["location"].startswith(prefix) or not ID.fullmatch(slug):
                raise ValueError("Invalid public asset path")
            fields = validated({**row["fields"], "schema": SCHEMA, "kind": kind, "visibility": "lab"}, kind)
            aliases = validated_aliases(row) if row.get("aliases") else []
            asset = "sounex:" + kind + ":" + slug
            payload_data = dict(kind=kind, location=row["location"], fields=fields)
            if aliases:
                payload_data["aliases"] = aliases
            payload = canonical(payload_data)
            digest = hashlib.sha256(payload.encode()).hexdigest()
            latest = self.db.execute(
                "SELECT digest FROM jobs WHERE asset=? ORDER BY id DESC LIMIT 1",
                (asset,),
            ).fetchone()
            if latest and latest["digest"] == digest:
                continue
            result = self.db.execute("INSERT INTO jobs(asset,digest,payload,client_token) VALUES (?,?,?,?)",
                                     (asset, digest, payload, str(uuid.uuid4())))
            count += result.rowcount
        self.db.commit()
        return count

    def mark(self, job, state, error=None, verified=None):
        attempts = job["attempts"] + 1
        delay = min(3600, 60 * 2 ** min(attempts - 1, 6))
        self.db.execute("UPDATE jobs SET state=?,attempts=?,retry_at=?,error=?,verified_at=? WHERE id=?",
                        (state, attempts, time.time() + delay, error, verified, job["id"]))
        self.db.commit()

    def bind(self, asset, table, record):
        if not isinstance(record, str) or not RECORD.fullmatch(record):
            raise LedgerError("invalid_record_id")
        try:
            self.db.execute("INSERT INTO bindings VALUES (?,?,?) ON CONFLICT(asset) DO UPDATE SET record_id=excluded.record_id",
                            (asset, table, record))
            self.db.commit()
        except sqlite3.IntegrityError:
            self.db.rollback()
            raise LedgerError("record_already_bound_to_other_asset") from None

    def unbind(self, asset, *, expected_record_id=None):
        row = self.db.execute("SELECT table_id, record_id FROM bindings WHERE asset=?", (asset,)).fetchone()
        if not row:
            raise LedgerError("binding_not_found")
        if expected_record_id is not None and row["record_id"] != expected_record_id:
            raise LedgerError("binding_record_mismatch")
        self.db.execute("DELETE FROM bindings WHERE asset=?", (asset,))
        self.db.execute(
            "UPDATE jobs SET retry_at=0 WHERE asset=? AND state!='synced' AND error='bound_record_deleted'",
            (asset,),
        )
        latest = self.db.execute(
            "SELECT digest, payload, state FROM jobs WHERE asset=? ORDER BY id DESC LIMIT 1",
            (asset,),
        ).fetchone()
        requeued = False
        if latest and latest["state"] == "synced":
            self.db.execute(
                "INSERT INTO jobs(asset,digest,payload,client_token,state,retry_at) VALUES (?,?,?,?,'pending',0)",
                (asset, latest["digest"], latest["payload"], str(uuid.uuid4())),
            )
            requeued = True
        self.db.commit()
        return dict(asset=asset, table_id=row["table_id"], unbound_record_id=row["record_id"], requeued=requeued)

    def _find_by_asset_id(self, client, table_id, asset, *, fallback_scan=False):
        found = client.find(table_id, KEY_FIELD, asset)
        if not found and fallback_scan and hasattr(client, "list_records"):
            found = [
                row for row in client.list_records(table_id)
                if isinstance(row, dict) and _clean_key((row.get("fields") or {}).get(KEY_FIELD)) == asset
            ]
        deduped = {}
        for row in found:
            if isinstance(row, dict) and isinstance(row.get("record_id"), str):
                deduped[row["record_id"]] = row
        return list(deduped.values())

    def _find_title_matches(self, client, table_id, name_field, titles):
        title_set = set(titles)
        if hasattr(client, "list_records"):
            rows = client.list_records(table_id)
        else:
            rows = []
            for title in titles:
                rows.extend(client.find(table_id, name_field, title))
        matches = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            rec_id = row.get("record_id")
            if not isinstance(rec_id, str):
                continue
            if normalize_title((row.get("fields") or {}).get(name_field)) in title_set:
                matches[rec_id] = row
        return list(matches.values())

    def _get_bound_record(self, client, table_id, record_id):
        try:
            record = client.get(table_id, record_id)
        except LedgerError as exc:
            if _is_record_not_found(exc):
                raise LedgerError("bound_record_deleted") from None
            raise
        if not isinstance(record, dict):
            raise LedgerError("invalid_response", uncertain=True)
        return record

    def sync_one(self, job, client):
        payload = json.loads(job["payload"])
        table = self.config["tables"][payload["kind"]]
        table_id, asset = table["table_id"], job["asset"]
        owned = {KEY_FIELD: asset, INFO_FIELD: entry_info(payload)}
        binding = self.db.execute("SELECT record_id FROM bindings WHERE asset=?", (asset,)).fetchone()
        configured = self.config.get("bindings", {}).get(asset)
        if binding and configured and binding[0] != configured:
            raise LedgerError("binding_change_requires_review")
        record_id = binding[0] if binding else configured
        found = self._find_by_asset_id(client, table_id, asset, fallback_scan=job["state"] in ("creating", "uncertain"))
        if len(found) > 1 or (record_id and found and found[0]["record_id"] != record_id):
            raise LedgerError("multiple_or_conflicting_records")
        if not record_id and found:
            record_id = found[0]["record_id"]
        if not record_id:
            # A crashed/ambiguous create is reconciled by identity, never blindly replayed.
            if job["state"] in ("creating", "uncertain"):
                raise LedgerError("create_outcome_unknown", uncertain=True)
            title_matches = self._find_title_matches(client, table_id, table["name_field"], candidate_titles(payload))
            if len(title_matches) > 1:
                raise LedgerError("existing_title_requires_admin_binding")
            if len(title_matches) == 1:
                if self.config.get("auto_claim_unique_title", True) is False:
                    raise LedgerError("existing_title_requires_admin_binding")
                cand = title_matches[0]
                cand_id = cand.get("record_id")
                if not isinstance(cand_id, str) or not RECORD.fullmatch(cand_id):
                    raise LedgerError("invalid_record_id")
                cand_key = _clean_key((cand.get("fields") or {}).get(KEY_FIELD))
                if cand_key and cand_key != asset:
                    raise LedgerError("existing_title_conflicting_asset_id")
                other = self.db.execute(
                    "SELECT asset FROM bindings WHERE table_id=? AND record_id=?",
                    (table_id, cand_id),
                ).fetchone()
                if other and other["asset"] != asset:
                    raise LedgerError("record_already_bound_to_other_asset")
                record_id = cand_id
        if record_id:
            record = self._get_bound_record(client, table_id, record_id)
            fields = record.get("fields") or {}
            existing_key = _clean_key(fields.get(KEY_FIELD))
            if existing_key and existing_key != asset:
                raise LedgerError("record_owned_by_another_asset")
            self.bind(asset, table_id, record_id)
            if any(plain(fields.get(key)) != value for key, value in owned.items()):
                try:
                    client.update(table_id, record_id, owned)
                except LedgerError as exc:
                    if _is_record_not_found(exc):
                        raise LedgerError("bound_record_deleted") from None
                    raise
        else:
            self.db.execute("UPDATE jobs SET state='creating' WHERE id=?", (job["id"],))
            self.db.commit()
            try:
                record = client.create(table_id, {table["name_field"]: payload["fields"]["title"], **owned}, job["client_token"])
                record_id = record["record_id"]
                self.bind(asset, table_id, record_id)
            except LedgerError as exc:
                if exc.uncertain:
                    self.mark(job, "uncertain", exc.code)
                    return
                raise
            except (KeyError, TypeError):
                self.mark(job, "uncertain", "invalid_create_response")
                return
        record = self._get_bound_record(client, table_id, record_id)
        fields = record.get("fields") or {}
        if any(plain(fields.get(key)) != value for key, value in owned.items()):
            raise LedgerError("readback_mismatch")
        self.mark(job, "synced", verified=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def run(self, client, limit=50, active_assets=None):
        configured_bindings = self.config.get("bindings", {})
        if configured_bindings:
            for asset in configured_bindings:
                self.db.execute(
                    "UPDATE jobs SET retry_at=0 WHERE asset=? AND state!='synced' AND error='existing_title_requires_admin_binding'",
                    (asset,),
                )
            self.db.commit()
        attempted = set()
        for _ in range(limit):
            now_ts = time.time()
            candidates = self.db.execute("""SELECT * FROM jobs j WHERE state!='synced' AND retry_at<=?
                AND NOT EXISTS (SELECT 1 FROM jobs old WHERE old.asset=j.asset AND old.id<j.id AND old.state!='synced')
                ORDER BY id LIMIT ?""", (now_ts, limit)).fetchall()
            job = next((row for row in candidates if row["id"] not in attempted), None)
            if job is None:
                break
            attempted.add(job["id"])
            if active_assets is not None and job['asset'] not in active_assets:
                state = "uncertain" if job["state"] in ("creating", "uncertain") else "retry"
                self.mark(job, state, 'publication_not_currently_shared')
                continue
            try:
                self.sync_one(job, client)
            except LedgerError as exc:
                state = "uncertain" if job["state"] in ("creating", "uncertain") else "retry"
                self.mark(job, state, exc.code)
            except (KeyError, TypeError, ValueError):
                # Preserve a possible create outcome when an unexpected response is malformed.
                current = self.db.execute("SELECT state FROM jobs WHERE id=?", (job["id"],)).fetchone()[0]
                state = "uncertain" if (current in ("creating", "uncertain") or job["state"] in ("creating", "uncertain")) else "retry"
                self.mark(job, state, "invalid_response")

    def receipts(self):
        rows = self.db.execute("""SELECT j.*, b.record_id FROM jobs j LEFT JOIN bindings b ON b.asset=j.asset
            WHERE j.id=(SELECT MAX(id) FROM jobs WHERE asset=j.asset) ORDER BY j.asset""").fetchall()
        items = []
        for row in rows:
            data = json.loads(row["payload"])
            previous = self.db.execute("SELECT error,state FROM jobs WHERE asset=? AND id<? AND state!='synced' ORDER BY id LIMIT 1",
                                       (row["asset"], row["id"])).fetchone()
            items.append(dict(asset=row["asset"], kind=data["kind"], location=data["location"],
                              version=data["fields"]["version"], digest=row["digest"], state="blocked_by_previous" if previous else row["state"],
                              error=previous["error"] if previous else row["error"], record_id=row["record_id"],
                              verified_at=row["verified_at"], attempts=row["attempts"]))
        return {"schema": "sounex.ledger-status.v1", "observed_at": datetime.now(timezone.utc).isoformat(), "items": items}


def _first_field(cleaned, preferred, fallbacks):
    if preferred:
        val = cleaned.get(preferred)
        if val:
            return val
    for name in fallbacks:
        val = cleaned.get(name)
        if val:
            return val
    return None


def _resolve_node_host(host, node_hosts=None):
    if not isinstance(host, str):
        return None
    cleaned = host.strip()
    if cleaned in ("share", "101", "47"):
        return cleaned
    if isinstance(node_hosts, dict) and cleaned in node_hosts and node_hosts[cleaned] in ("101", "47"):
        return node_hosts[cleaned]
    parts = cleaned.split(".")
    if len(parts) == 4 and parts[0] in ("101", "47") and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return parts[0]
    return None


def _clean_extracted_path(candidate):
    if candidate.endswith(".") and not candidate.endswith(".."):
        candidate = candidate.rstrip(".")
    if not candidate.startswith("/") or "\\" in candidate or any(ord(c) < 32 for c in candidate):
        return None
    if ".." in PurePosixPath(candidate).parts:
        return None
    return str(PurePosixPath(candidate))


def _parse_snapshot_path(raw_path, explicit_node=None, *, node_hosts=None):
    text = _strip_invisibles(raw_path).strip() if isinstance(raw_path, str) else ""
    node = _strip_invisibles(explicit_node).strip() if isinstance(explicit_node, str) and explicit_node.strip() else None
    if not text:
        return None, node
    # 1. Exact/single-line absolute path (including traversal check)
    if "\n" not in text and text.startswith("/") and not any(ch.isspace() for ch in text):
        if "\\" not in text and ".." not in PurePosixPath(text).parts and not any(ord(c) < 32 for c in text):
            if not re.search(r"[\u3000-\u303f\uff00-\uffef\u4e00-\u9fff;,)\]}\"'<>`]", text):
                norm = str(PurePosixPath(text))
                if norm == "/data/share" or norm.startswith("/data/share/"):
                    return norm, "share"
                return norm, node
        if ".." in PurePosixPath(text).parts:
            return text, node
    # 2. Embedded /data/share/... path inside multiline or Chinese prose (prefer specific asset over container root)
    share_candidates = []
    for match in _SHARE_PATH_RE.finditer(text):
        raw_cand = match.group("path")
        if ".." in PurePosixPath(raw_cand).parts:
            return text, node
        norm = _clean_extracted_path(raw_cand)
        if norm and (norm == "/data/share" or norm.startswith("/data/share/")):
            share_candidates.append(norm)
    if share_candidates:
        specific = next((p for p in share_candidates if p not in _SHARE_CONTAINER_ROOTS), None)
        return (specific or share_candidates[0]), "share"
    # 3. Node / IP / Markdown-link prefixed paths (share:, 101:, 47:, 101.x.x.x:, 47.x.x.x:, [47.x.x.x](http://...):, or node_hosts)
    for match in _NODE_PATH_RE.finditer(text):
        host = match.group("md_host") or match.group("raw_host")
        resolved = _resolve_node_host(host, node_hosts)
        if not resolved:
            continue
        raw_cand = match.group("path")
        if ".." in PurePosixPath(raw_cand).parts:
            return text, node
        norm = _clean_extracted_path(raw_cand)
        if not norm:
            continue
        if norm == "/data/share" or norm.startswith("/data/share/"):
            return norm, "share"
        if resolved in ("101", "47"):
            if node and node != resolved:
                return text, node
            return norm, resolved
    # 4. Non-standard / external / Chinese prose: preserve verbatim so reconcile flags unmapped_ledger honestly
    return text, node


def extract_snapshot_record(row, table_cfg, *, node_hosts=None):
    if not isinstance(row, dict):
        raise LedgerError("invalid_response", uncertain=True)
    record_id = row.get("record_id")
    if not isinstance(record_id, str) or not RECORD.fullmatch(record_id):
        raise LedgerError("invalid_record_id")
    raw_fields = row.get("fields") or {}
    if not isinstance(raw_fields, dict):
        raise LedgerError("invalid_response", uncertain=True)
    cleaned = {k: plain(v).strip() for k, v in raw_fields.items() if isinstance(k, str)}
    if not any(cleaned.values()):
        return None
    name_field = table_cfg["name_field"]
    title = cleaned.get(name_field) or None
    asset_id = _clean_key(raw_fields.get(KEY_FIELD)) or None
    info_meta = parse_entry_info(raw_fields.get(INFO_FIELD))
    raw_path = _first_field(cleaned, table_cfg.get("path_field"), PATH_FIELDS) or info_meta["path"]
    if isinstance(raw_path, str):
        raw_path = _strip_invisibles(raw_path).strip()
    raw_version = _first_field(cleaned, table_cfg.get("version_field"), VERSION_FIELDS) or info_meta["version"]
    if isinstance(raw_version, str):
        raw_version = _strip_invisibles(raw_version).strip()
    raw_node = _first_field(cleaned, table_cfg.get("node_field"), NODE_FIELDS)
    if isinstance(raw_node, str):
        raw_node = _strip_invisibles(raw_node).strip()
    path, node = _parse_snapshot_path(raw_path, raw_node, node_hosts=node_hosts)
    human_fields = {k: v for k, v in cleaned.items() if k not in (KEY_FIELD, INFO_FIELD) and v}
    record = {"record_id": record_id}
    if title:
        record["title"] = title
    if asset_id:
        record["asset_id"] = asset_id
    if path:
        record["path"] = path
    if node:
        record["node"] = node
    if raw_version:
        record["version"] = raw_version
    if human_fields:
        record["human_fields"] = human_fields
    return record


def fetch_ledger_snapshot(client, config, *, observed_at=None):
    """Pull all configured Feishu ledger tables into a standard sounex.ledger-snapshot.v1 payload."""
    when = observed_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    tables = []
    for kind in ROOTS:
        table_cfg = config["tables"].get(kind)
        if not table_cfg:
            tables.append(dict(kind=kind, table_id=None, observed_at=when, status="unavailable",
                               records=[], error="table_not_configured"))
            continue
        table_id = table_cfg["table_id"]
        try:
            raw_rows = client.list_records(table_id)
            deduped = {}
            node_hosts = config.get("node_hosts")
            for raw in raw_rows:
                rec = extract_snapshot_record(raw, table_cfg, node_hosts=node_hosts)
                if rec is not None:
                    deduped[rec["record_id"]] = rec
            tables.append(dict(kind=kind, table_id=table_id, observed_at=when, status="complete",
                               records=list(deduped.values())))
        except LedgerError as exc:
            tables.append(dict(kind=kind, table_id=table_id, observed_at=when, status="unavailable",
                               records=[], error=exc.code))
    return dict(
        schema="sounex.ledger-snapshot.v1",
        observed_at=when,
        base_token=config["base_token"],
        field_ownership=FIELD_OWNERSHIP,
        tables=tables,
    )


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _healthy_snapshot_complete_count(path, configured_kinds):
    try:
        prev = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return -1
    if not isinstance(prev, dict) or prev.get("schema") != "sounex.ledger-snapshot.v1":
        return -1
    tables = prev.get("tables")
    if not isinstance(tables, list):
        return -1
    return sum(
        1 for t in tables
        if isinstance(t, dict) and t.get("kind") in configured_kinds and t.get("status") == "complete"
    )


def publish_ledger_snapshot(snap, output_path, configured_kinds):
    """Atomically write snapshot_out without degrading a healthier previous snapshot on partial/full outage."""
    complete_count = sum(
        1 for t in snap["tables"] if t["kind"] in configured_kinds and t["status"] == "complete"
    )
    prev_complete = _healthy_snapshot_complete_count(output_path, configured_kinds)
    if complete_count == len(configured_kinds):
        write_json(output_path, snap)
        return dict(written=True, retained_previous=False, complete_tables=complete_count)
    if prev_complete >= max(complete_count, 1):
        return dict(written=False, retained_previous=True, complete_tables=complete_count)
    if complete_count > 0 or not output_path.exists():
        write_json(output_path, snap)
        return dict(written=True, retained_previous=False, complete_tables=complete_count)
    return dict(written=False, retained_previous=False, complete_tables=complete_count)


def sync_all(config, state_dir, share, *, snapshot_out=None, shared_out=None, reconcile_config=None, api_base=None):
    """Deterministic single-lock pipeline: collect -> push Feishu -> pull 3-table snapshot -> optional reconcile."""
    configured = set(config["tables"])
    snap_path = Path(snapshot_out) if snapshot_out is not None else (Path(state_dir) / "snapshot.json")
    with locked(Path(state_dir)):
        queue = Queue(Path(state_dir) / "outbox.sqlite3", config)
        try:
            shared_snap = collect(Path(share))
            if shared_out is not None:
                write_json(Path(shared_out), shared_snap)
            enqueued = queue.enqueue(shared_snap)
            active = {
                "sounex:" + row["kind"] + ":" + row["location"].rsplit("/", 1)[-1]
                for row in shared_snap["items"]
                if row.get("ledger_requested")
            }
            try:
                client = Feishu(config, api_base=api_base)
            except LedgerError as exc:
                status = queue.receipts()
                status["worker_error"] = exc.code
                write_json(Path(state_dir) / "status.json", status)
                raise
            worker_error = None
            try:
                check_access(client, config)
                queue.run(client, active_assets=active)
            except LedgerError as exc:
                worker_error = exc.code
            receipts = queue.receipts()
            if worker_error is not None:
                receipts["worker_error"] = worker_error
            write_json(Path(state_dir) / "status.json", receipts)

            ledger_snap = fetch_ledger_snapshot(client, config)
            snap_pub = publish_ledger_snapshot(ledger_snap, snap_path, configured)
        finally:
            queue.db.close()

    reconcile_result = None
    if reconcile_config is not None:
        import resource_reconcile
        rcfg = resource_reconcile.read(reconcile_config)
        if not isinstance(rcfg, dict):
            raise ValueError("Invalid reconcile configuration")
        reconcile_result = resource_reconcile.run(rcfg)

    items = receipts["items"]
    synced_count = sum(1 for row in items if row["state"] == "synced")
    unsynced_count = len(items) - synced_count
    push_ok = worker_error is None and unsynced_count == 0
    snap_ok = snap_pub["complete_tables"] == len(configured)
    reconcile_ok = reconcile_result is None or reconcile_result.get("status") in ("complete", "disabled")
    all_ok = push_ok and snap_ok and reconcile_ok
    summary = {
        "schema": "sounex.ledger-sync-all.v1",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "ok" if all_ok else "partial",
        "push": {
            "enqueued": enqueued,
            "total_items": len(items),
            "synced_items": synced_count,
            "unsynced_items": unsynced_count,
            "worker_error": worker_error,
        },
        "snapshot": {
            "path": str(snap_path),
            "written": snap_pub["written"],
            "retained_previous": snap_pub["retained_previous"],
            "configured_tables": len(configured),
            "complete_tables": snap_pub["complete_tables"],
            "tables": {t["kind"]: t["status"] for t in ledger_snap["tables"]},
        },
        "reconcile": reconcile_result,
    }
    return summary, (0 if all_ok else 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "run", "status", "snapshot", "unbind", "sync-all"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib/research-data-center/state/asset-ledger"))
    parser.add_argument("--share", type=Path, default=Path("/data/share"))
    parser.add_argument("--out", "--output", dest="out", type=Path)
    parser.add_argument("--snapshot-out", type=Path)
    parser.add_argument("--shared-out", type=Path)
    parser.add_argument("--reconcile-config", type=Path)
    parser.add_argument("--asset")
    parser.add_argument("--record-id")
    parser.add_argument("--api-base")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = load_config(args.config)
        api_base = validate_api_base(args.api_base) if args.api_base else None
        if args.command == "check":
            print(canonical(check_access(Feishu(config, api_base=api_base), config)))
            return 0
        if args.command == "snapshot":
            client = Feishu(config, api_base=api_base)
            snap = fetch_ledger_snapshot(client, config)
            configured = set(config["tables"])
            if args.out is not None:
                snap_pub = publish_ledger_snapshot(snap, args.out, configured)
                complete_count = snap_pub["complete_tables"]
            else:
                complete_count = sum(1 for t in snap["tables"] if t["kind"] in configured and t["status"] == "complete")
            print(canonical(snap))
            return 0 if complete_count == len(configured) else 2
        if args.command == "sync-all":
            summary, code = sync_all(
                config,
                args.state_dir,
                args.share,
                snapshot_out=args.snapshot_out or args.out,
                shared_out=args.shared_out,
                reconcile_config=args.reconcile_config,
                api_base=api_base,
            )
            print(canonical(summary))
            return code
        with locked(args.state_dir):
            queue = Queue(args.state_dir / "outbox.sqlite3", config)
            try:
                if args.command == "unbind":
                    if not args.asset:
                        raise ValueError("Specify --asset to unbind")
                    result = queue.unbind(args.asset, expected_record_id=args.record_id)
                    write_json(args.state_dir / "status.json", queue.receipts())
                    print(canonical(result))
                    return 0
                if args.command == "run":
                    snapshot = collect(args.share)
                    queue.enqueue(snapshot)
                    active = {'sounex:' + row['kind'] + ':' + row['location'].rsplit('/', 1)[-1]
                              for row in snapshot['items'] if row.get('ledger_requested')}
                    try:
                        client = Feishu(config, api_base=api_base)
                        check_access(client, config)
                        queue.run(client, active_assets=active)
                    except LedgerError as exc:
                        status = queue.receipts()
                        status["worker_error"] = exc.code
                        write_json(args.state_dir / "status.json", status)
                        raise
                status = queue.receipts()
                write_json(args.state_dir / "status.json", status)
                print(canonical(status))
                return 0 if all(row["state"] == "synced" for row in status["items"]) else 2
            finally:
                queue.db.close()
    except LedgerError as exc:
        print(canonical({"error": exc.code}))
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print(canonical({"error": "invalid_configuration_or_state"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
