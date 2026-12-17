"""Read-only Feishu preflight. Write a new local candidate only after all checks pass."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asset_ledger import Feishu, LedgerError, check_table_access, load_config

WIKI = "IOXpw0ITOi8TnOkLsZ3cniWande"
HOST = "wcn5kauqqbj1.feishu.cn"


def resolve_base(client, url=None):
    if url is not None:
        parsed = urlsplit(url.strip())
        direct = re.fullmatch(r"/base/([a-zA-Z0-9]+)/?", parsed.path)
        if parsed.scheme != "https" or parsed.netloc != HOST or not direct:
            raise LedgerError("invalid_direct_base_url")
        base = direct[1]
    else:
        result = client.request("GET", "/wiki/v2/spaces/get_node?token=" + WIKI)
        node = (result.get("data") or {}).get("node") or {}
        if node.get("obj_type") != "bitable" or node.get("node_token") != WIKI:
            raise LedgerError("wiki_target_mismatch")
        base = node.get("obj_token")
    if not isinstance(base, str) or not re.fullmatch("[a-zA-Z0-9]+", base) or base == WIKI:
        raise LedgerError("invalid_base_identifier")
    return base


def prepare(template, output=None, url=None):
    # No application credentials in the template, output file or diagnostics.
    config = json.loads(template.read_text(encoding="utf-8"))
    if (set(config) != {"base_token", "tables", "bindings", "auto_claim_unique_title"}
            or config["base_token"] != "REPLACE_WITH_BASE_OBJ_TOKEN" or config["bindings"]
            or set(config["tables"]) != {"dataset", "model", "bench"}):
        raise LedgerError("unexpected_template")
    client = Feishu(config)
    client.base = config["base_token"] = resolve_base(client, url)
    # First activation must not infer ownership of historical rows by title.
    config["auto_claim_unique_title"] = False
    checks = {}
    for kind, table in config["tables"].items():
        try:
            status, _ = check_table_access(client, kind, table)
            checks[kind] = {"ok": True, "status": status}
        except LedgerError as exc:
            checks[kind] = {"ok": False, "error": exc.code}
    ok = all(row["ok"] for row in checks.values())
    if ok and output is not None:
        # Exclusive creation protects existing record bindings, including symlink targets.
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(config, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            load_config(output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    return {"ok": ok, "tables": checks, "write_verified": False,
            "candidate_written": ok and output is not None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="New private file, never an existing production config")
    parser.add_argument("--base-url-stdin", action="store_true", help="Read the direct Base URL instead of looking up Wiki")
    args = parser.parse_args()
    try:
        result = prepare(ROOT / "deploy" / "asset-ledger.example.json", args.out,
                         sys.stdin.readline(4096) if args.base_url_stdin else None)
    except (OSError, LedgerError, ValueError, TypeError, KeyError) as exc:
        result = {"ok": False, "write_verified": False,
                  "error": exc.code if isinstance(exc, LedgerError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
