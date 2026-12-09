"""Durable, single-writer Feishu receipts for completed shared-library uploads."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

from shared_assets import ID, ROOTS, SCHEMA, collect, validated

API = "https://open.feishu.cn/open-apis"
KEY_FIELD, INFO_FIELD = "平台资产ID", "平台入库信息"
RECORD = re.compile(r"rec[A-Za-z0-9]+\Z")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def plain(value):
    if isinstance(value, list):
        return "".join(part.get("text", "") for part in value if isinstance(part, dict))
    return value if isinstance(value, str) else ""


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


class LedgerError(Exception):
    """Only safe error codes are persisted; remote bodies may contain credentials."""
    def __init__(self, code, *, uncertain=False):
        self.code, self.uncertain = str(code), uncertain
        super().__init__(self.code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'Redirect refused', headers, fp)


class Feishu:
    def __init__(self, config):
        self.base = config["base_token"]
        app_id = os.environ.get("RMP_FEISHU_APP_ID", "")
        secret = os.environ.get("RMP_FEISHU_APP_SECRET", "")
        if not app_id or not secret:
            raise LedgerError("credentials_missing")
        self.token = None
        result = self.request("POST", "/auth/v3/tenant_access_token/internal",
                              {"app_id": app_id, "app_secret": secret})
        self.token = result["tenant_access_token"]

    def request(self, method, path, body=None):
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = Request(API + path, None if body is None else canonical(body).encode(), headers, method=method)
        try:
            with build_opener(NoRedirect()).open(req, timeout=20) as response:
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise LedgerError("response_too_large", uncertain=True)
            data = json.loads(raw)
        except HTTPError as exc:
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
            data = self.request(method, path + "?" + urlencode(query), body)["data"]
            yield from data.get("items", [])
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

    def get(self, table, record):
        return self.request("GET", self.path(table) + "/records/" + record)["data"]["record"]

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
        if not re.fullmatch(r"tbl[A-Za-z0-9]+", table.get("table_id", "")) or not table.get("name_field"):
            raise ValueError("Invalid table configuration")
    bindings = config.get("bindings", {})
    if not isinstance(bindings, dict) or any(not RECORD.fullmatch(value) for value in bindings.values()):
        raise ValueError("Invalid administrator record bindings")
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
        self.db = sqlite3.connect(path)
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
        target = canonical({"base": config["base_token"], "tables": config["tables"]})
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
            asset = "sounex:" + kind + ":" + slug
            payload = canonical(dict(kind=kind, location=row["location"], fields=fields))
            digest = hashlib.sha256(payload.encode()).hexdigest()
            latest = self.db.execute("SELECT digest FROM jobs WHERE asset=? ORDER BY id DESC LIMIT 1", (asset,)).fetchone()
            if latest and latest[0] == digest:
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
        if not RECORD.fullmatch(record):
            raise LedgerError("invalid_record_id")
        try:
            self.db.execute("INSERT INTO bindings VALUES (?,?,?) ON CONFLICT(asset) DO UPDATE SET record_id=excluded.record_id",
                            (asset, table, record))
            self.db.commit()
        except sqlite3.IntegrityError:
            self.db.rollback()
            raise LedgerError("record_already_bound_to_other_asset") from None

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
        found = client.find(table_id, KEY_FIELD, asset)
        if len(found) > 1 or (record_id and found and found[0]["record_id"] != record_id):
            raise LedgerError("multiple_or_conflicting_records")
        if not record_id and found:
            record_id = found[0]["record_id"]
        if record_id:
            record = client.get(table_id, record_id)
            existing_key = plain(record["fields"].get(KEY_FIELD))
            if existing_key and existing_key != asset:
                raise LedgerError("record_owned_by_another_asset")
            self.bind(asset, table_id, record_id)
            if any(plain(record["fields"].get(key)) != value for key, value in owned.items()):
                client.update(table_id, record_id, owned)
        else:
            # A crashed/ambiguous create is reconciled by identity, never blindly replayed.
            if job["state"] in ("creating", "uncertain"):
                raise LedgerError("create_outcome_unknown", uncertain=True)
            if client.find(table_id, table["name_field"], payload["fields"]["title"]):
                raise LedgerError("existing_title_requires_admin_binding")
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
        record = client.get(table_id, record_id)
        if any(plain(record["fields"].get(key)) != value for key, value in owned.items()):
            raise LedgerError("readback_mismatch")
        self.mark(job, "synced", verified=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def run(self, client, limit=50, active_assets=None):
        jobs = self.db.execute("""SELECT * FROM jobs j WHERE state!='synced' AND retry_at<=?
            AND NOT EXISTS (SELECT 1 FROM jobs old WHERE old.asset=j.asset AND old.id<j.id AND old.state!='synced')
            ORDER BY id LIMIT ?""", (time.time(), limit)).fetchall()
        for job in jobs:
            if active_assets is not None and job['asset'] not in active_assets:
                self.mark(job, 'retry', 'publication_not_currently_shared')
                continue
            try:
                self.sync_one(job, client)
            except LedgerError as exc:
                state = "uncertain" if job["state"] in ("creating", "uncertain") else "retry"
                self.mark(job, state, exc.code)
            except (KeyError, TypeError, ValueError):
                # Preserve a possible create outcome when an unexpected response is malformed.
                current = self.db.execute("SELECT state FROM jobs WHERE id=?", (job["id"],)).fetchone()[0]
                self.mark(job, "uncertain" if current == "creating" else "retry", "invalid_response")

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


def write_json(path, data):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "run", "status"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib/research-data-center/state/asset-ledger"))
    parser.add_argument("--share", type=Path, default=Path("/data/share"))
    args = parser.parse_args()
    os.umask(0o077)
    try:
        config = load_config(args.config)
        if args.command == "check":
            print(canonical(check_access(Feishu(config), config)))
            return 0
        with locked(args.state_dir):
            queue = Queue(args.state_dir / "outbox.sqlite3", config)
            try:
                if args.command == "run":
                    snapshot = collect(args.share)
                    queue.enqueue(snapshot)
                    active = {'sounex:' + row['kind'] + ':' + row['location'].rsplit('/', 1)[-1]
                              for row in snapshot['items'] if row.get('ledger_requested')}
                    try:
                        client = Feishu(config)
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
