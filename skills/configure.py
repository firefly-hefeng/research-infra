#!/usr/bin/env python3
"""Configure Sounex for the current account on a registered laboratory server."""
import argparse
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
from install import package, require_server, verify_tree

SHARE = "/data/share/tools/sounex-skill"
LOOPBACK = "http://127.0.0.1:8772/mcp"
PRODUCT = "sounex-skill"
SERVER = "sounex"
PREVIOUS_PRODUCTS = ("sonics-skill", "sonics-gunskill", "soincs-skill")
MAX_BYTES = 16 * 1024 * 1024


def release_path(relative):
    parts = PurePosixPath(relative)
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", relative) or parts.is_absolute() or ".." in parts.parts:
        raise ValueError("发行描述包含无效相对路径")
    return relative


def install_skill(contents, expected, location):
    marker_name = ".sounex-install.json"
    location.parent.mkdir(parents=True, exist_ok=True)
    if location.is_symlink() and location.resolve() == (Path(SHARE)/"current").resolve(strict=False):
        verify_tree(location.resolve(strict=True), contents)
        return
    if location.is_symlink():
        raise ValueError(f"已有链接由其他安装器维护，保留 {location}")
    if location.exists():
        marker = location / marker_name
        if marker.is_symlink() or not marker.is_file():
            raise ValueError(f"已有同名个人 Skill，保留 {location}")
        previous = json.loads(marker.read_text(encoding="utf-8"))
        hashes = previous["files"]
        if any(p.is_symlink() for p in location.rglob("*")):
            raise ValueError("现有 Skill 含个人链接，保留现有内容")
        actual = {p.relative_to(location).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in location.rglob("*") if p.is_file() and p != marker and "__pycache__" not in p.parts}
        if actual != hashes:
            raise ValueError("现有 Skill 有个人修改，保留现有内容")
        if previous["sha256"] == expected:
            if actual != {name: hashlib.sha256(raw).hexdigest() for name, raw in contents.items()}:
                raise ValueError("现有 Skill 与已核对的发行包不符，保留现有内容")
            return
    with tempfile.TemporaryDirectory(prefix=".sounex-release-", dir=location.parent) as tmp:
        stage = Path(tmp) / "package"
        for name, raw in contents.items():
            asset = stage.joinpath(*PurePosixPath(name).parts)
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(raw)
        verify_tree(stage, contents)
        hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in contents.items()}
        (stage / marker_name).write_text(json.dumps({"sha256": expected, "files": hashes}), encoding="utf-8")
        old = Path(tmp) / "prior"
        if location.exists():
            location.rename(old)
        try:
            stage.rename(location)
        except OSError:
            if old.exists() and not location.exists():
                old.rename(location)
            raise


def retire_old_skills(directory):
    """Move only intact, personally installed predecessors out of skill discovery."""
    result = {}
    for name in PREVIOUS_PRODUCTS:
        prior = directory/name
        if not os.path.lexists(prior):
            continue
        marker, manifest = prior/".sounex-install.json", prior/"manifest.json"
        if prior.is_symlink() or not prior.is_dir() or marker.is_symlink() or not marker.is_file():
            result[name] = "existing_link_or_personal_skill_preserved"
            continue
        files = [p for p in prior.rglob("*") if "__pycache__" not in p.relative_to(prior).parts]
        if any(p.is_symlink() for p in files) or not manifest.is_file():
            result[name] = "personal_changes_preserved"
            continue
        try:
            receipt = json.loads(marker.read_text(encoding="utf-8"))
            product = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result[name] = "personal_changes_preserved"
            continue
        if (not isinstance(receipt,dict) or not re.fullmatch("[0-9a-f]{64}",str(receipt.get("sha256","")))
                or not isinstance(product,dict) or product.get("name") != name or not isinstance(receipt.get("files"),dict)):
            result[name] = "personal_changes_preserved"
            continue
        paths = {p.relative_to(prior).as_posix():p for p in files if p.is_file() and p != marker}
        hashes = receipt.get("files", {})
        if (paths.keys() != hashes.keys()
                or any(hashlib.sha256(p.read_bytes()).hexdigest() != hashes[k] for k,p in paths.items())):
            result[name] = "personal_changes_preserved"
            continue
        archive = directory.parent/".sounex-prior-skills"
        archive.mkdir(exist_ok=True)
        if archive.is_symlink() or not archive.is_dir():
            raise ValueError("旧版本归档目标不是普通目录，已保留原件")
        keep = Path(tempfile.mkdtemp(prefix=name+"-"+receipt["sha256"][:12]+"-",dir=archive))
        target = keep/name
        prior.rename(target)
        result[name] = str(target)
    return result


@contextmanager
def setup_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory/".sounex-configure.lock").open("a+b") as stream:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield


def http_messages(url):
    parsed = urlsplit(url)
    headers = {"Content-Type":"application/json", "Accept":"application/json, text/event-stream"}
    def send(message):
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=45)
        try:
            connection.request("POST", parsed.path, json.dumps(message).encode(), headers)
            reply = connection.getresponse()
            if reply.status not in (200, 202, 204):
                raise ValueError(f"MCP 返回 HTTP {reply.status}；请核对所选地址和现有授权")
            session = reply.getheader("Mcp-Session-Id")
            if session:
                headers["Mcp-Session-Id"] = session
            raw = reply.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("MCP 响应超过大小限制")
            if not raw.strip():
                return None
            if reply.getheader("Content-Type","").startswith("text/event-stream"):
                for event in raw.decode().replace("\r\n","\n").split("\n\n"):
                    data = "\n".join(line[5:].lstrip() for line in event.splitlines() if line.startswith("data:"))
                    if data:
                        result = json.loads(data)
                        if result.get("id") == message.get("id"):
                            break
                else:
                    raise ValueError("MCP 事件流中缺少请求的响应")
            else:
                result = json.loads(raw)
            if message["method"] == "initialize" and "result" in result:
                headers["MCP-Protocol-Version"] = result["result"]["protocolVersion"]
            return result
        finally:
            connection.close()
    return send


def rpc(send, ident, method, params):
    result = send({"jsonrpc":"2.0", "id":ident, "method":method, "params":params})
    if not isinstance(result, dict) or result.get("id") != ident or "result" not in result:
        raise ValueError(f"无法完成 {method}，请核对客户端和 Sounex 服务")
    return result["result"]


MEMBER_TOOLS = ("platform_overview", "research_brief", "asset_catalog", "evidence_bundle", "project_context", "member_reports", "workspace_documents")


def tool_allowed(client, name):
    allow = client.get("enabled_tools")
    return (client.get("enabled", True) and (allow is None or name in allow)
            and name not in (client.get("disabled_tools") or ()))


def capability_report(names, client, probes, *, registered=True):
    result = {}
    for tool in MEMBER_TOOLS:
        enabled = tool_allowed(client, tool) if isinstance(client,dict) else None
        result[tool] = {"server_advertised": tool in names, "client_allowed": enabled,
                        "service_probe": probes.get(tool, "not_run")}
    healthy = all(v["server_advertised"] and v["client_allowed"] is True for v in result.values())
    checked = all(probes.get(k)=="ok" for k in ("platform_overview","research_brief","evidence_bundle"))
    return {"status": ("client_unverified" if not registered else "ready" if healthy and checked else "degraded"),
            "tools": result, "model_connectivity": "not_tested", "filesystem_access": "per_file_member_check"}


def verify_connection(client_policy=None):
    send = http_messages(LOOPBACK)
    initialized = rpc(send,1,"initialize",{"protocolVersion":"2025-03-26","capabilities":{},
                      "clientInfo":{"name":"sounex-configure","version":"1"}})
    send({"jsonrpc":"2.0","method":"notifications/initialized","params":{}})
    listed = rpc(send,2,"tools/list",{})
    names = {tool["name"] for tool in listed["tools"]}
    if not {"platform_overview", "asset_catalog", "project_context", "member_reports"} <= names:
        raise ValueError("所选地址未提供预期的 Sounex 工具")
    def query(ident,name,args):
        reply=rpc(send,ident,"tools/call",{"name":name,"arguments":args})
        if reply.get("isError"): raise ValueError(f"{name} 未能读取")
        return reply.get("structuredContent") or json.loads(reply["content"][0]["text"])
    value=query(3,"platform_overview",{})
    if value.get("status") != "ok" or not isinstance(value.get("data", {}).get("counts"), dict):
        raise ValueError("平台概览缺少可核验的三库统计")
    probes={"platform_overview":"ok"}
    sample=None
    if "research_brief" in names and tool_allowed(client_policy or {},"research_brief"):
        try:
            brief=query(4,"research_brief",{"query":"语音","limit":1})
            coverage=brief["data"]["coverage"]
            if not {"dataset","model","bench","project"} <= coverage.keys():raise ValueError("coverage")
            probes["research_brief"]="ok" if brief.get("status")=="ok" else "partial"
            sample=next((i["id"] for k in ("dataset","model","bench") for i in coverage[k]["items"]
                         if isinstance(i.get("id"),str)),None)
        except (ValueError,KeyError,TypeError,IndexError,OSError):probes["research_brief"]="failed"
    if "evidence_bundle" in names and tool_allowed(client_policy or {},"evidence_bundle"):
        if sample is None:probes["evidence_bundle"]="no_sample"
        else:
            try:
                batch=query(5,"evidence_bundle",{"kind":"asset","ids":[sample],"sections":["locations"]})
                item=next((i for i in batch["data"]["items"] if i.get("id")==sample),{})
                probes["evidence_bundle"]=("ok" if item.get("status") in ("ok","partial","found") and
                                         isinstance(item.get("sections",{}).get("locations"),dict) else "failed")
            except (ValueError,KeyError,TypeError,IndexError,OSError):probes["evidence_bundle"]="failed"
    return {"protocol":initialized["protocolVersion"], "tools":len(names), "overview":value["data"]["counts"],
            "advertised":sorted(names),"probes":probes}


def trusted_codex(launcher, home, user):
    """Trust executables from this Unix account, including its private primary group."""
    import grp
    import pwd
    uid = user.pw_uid
    try:
        if launcher.lstat().st_uid not in (uid, 0) or not os.access(launcher, os.X_OK):
            return None
        resolved = launcher.resolve(strict=True)
        roots = (home, Path("/data/users") / user.pw_name)
        root = next((base for base in roots if base in resolved.parents), None)
        if root is None or not stat.S_ISREG(resolved.stat().st_mode):
            return None
        parents = (home, *[p for p in launcher.parents if home in p.parents],
                   root, *[p for p in resolved.parents if root in p.parents])
        for path in (resolved, *set(parents)):
            info = path.lstat()
            if (info.st_uid not in (uid, 0) or info.st_mode & 0o002 or
                    (path != resolved and not stat.S_ISDIR(info.st_mode))):
                return None
            if info.st_mode & 0o020:
                group = grp.getgrgid(info.st_gid)
                if (group.gr_name != user.pw_name or info.st_gid != user.pw_gid or
                        set(group.gr_mem) - {user.pw_name} or
                        any(u.pw_gid == info.st_gid and u.pw_uid != uid for u in pwd.getpwall())):
                    return None
        return str(launcher)
    except (OSError, RuntimeError, KeyError):
        return None


def find_codex():
    client = shutil.which("codex")
    if client or not sys.platform.startswith("linux"):
        return client
    import platform
    import pwd
    uid = os.getuid()
    if uid == 0 or uid != os.geteuid():
        return None
    user = pwd.getpwuid(uid)
    home = Path(user.pw_dir)
    local = trusted_codex(home/".local/bin/codex",home,user)
    if local:
        return local
    # VS Code Remote can supply Codex without putting it on the SSH shell's PATH.
    # Inspect only this member's official extension directories, never a workspace or another account.
    arch = {"x86_64": ("x64","x86_64"), "aarch64": ("arm64","aarch64")}.get(platform.machine().lower())
    if arch is None:
        return None
    folder = home/".vscode-server/extensions"
    pattern = re.compile(r"openai\.chatgpt-(\d{1,8}\.\d{1,8}\.\d{1,8})-linux-" + arch[0])
    try:
        choices = []
        for path in folder.iterdir():
            match = pattern.fullmatch(path.name)
            if match:
                choices.append((tuple(map(int,match.group(1).split("."))),path))
    except OSError:
        return None
    for _, extension in sorted(choices,reverse=True):
        binary = extension/"bin"/("linux-"+arch[1])/"codex"
        if not binary.is_symlink():
            candidate = trusted_codex(binary,home,user)
            if candidate:
                return candidate
    return None


def codex_record(client):
    check = subprocess.run([client,"mcp","get",SERVER,"--json"], capture_output=True, encoding="utf-8")
    if check.returncode == 0:
        return json.loads(check.stdout)
    if "No MCP server named" in check.stderr:
        return None
    raise ValueError("无法读取 Codex 中的 sounex 配置，请先核对该客户端是否可用")


def configure_codex(client, old):
    if old is not None:
        return "kept"
    subprocess.run([client, "mcp", "add", SERVER, "--url", LOOPBACK], check=True,
                   stdout=subprocess.DEVNULL)
    return "added"


def check_existing(old, *, required=False):
    if old is None:
        if required:
            raise ValueError("实际 Codex 未读回刚注册的 sounex MCP")
        return
    if not old.get("enabled", True):
        raise ValueError("当前同名 MCP 已由成员禁用，已保留此设置")
    allow = old.get("enabled_tools")
    if ((allow is not None and "platform_overview" not in allow)
            or "platform_overview" in (old.get("disabled_tools") or [])):
        raise ValueError("成员现有工具范围未开放平台概览，已保留现有设置")
    current = old["transport"]
    if current.get("url") != LOOPBACK or current.get("bearer_token_env_var"):
        raise ValueError("已有同名 MCP 使用其他连接。请核对服务器当前账号的配置。")


def configure_rules(location, home, cwd, *, project_root, excluded_roots):
    rules = runpy.run_path(str(location / "scripts" / "agent_rules.py"))
    return rules["after_configuration"](home, cwd, project_root=project_root,
                                        excluded_roots=excluded_roots, local=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", required=True, help="在 101 或 47 上配置回环 MCP")
    parser.add_argument("--release-dir", type=Path, help="服务器上的完整发行目录")
    parser.add_argument("--client", choices=("codex", "generic"), default="codex")
    parser.add_argument("--skills-dir", type=Path, help="服务器当前账号的技能目录")
    parser.add_argument("--project-root", type=Path, help="明确选定的服务器项目绝对路径")
    args = parser.parse_args()
    node = require_server()
    cwd = Path.cwd()
    project_root = args.project_root.expanduser() if args.project_root is not None else None
    if project_root is not None and not project_root.is_absolute():
        parser.error("--project-root 需提供成员工作区的绝对路径")
    client = find_codex() if args.client == "codex" else None
    if args.client == "codex" and not client:
        parser.error("未找到 Codex 命令，可选择 --client generic")
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex") if client else Path.home()/".agents"
    home = home.absolute()
    old = codex_record(client) if client and home.exists() else None
    check_existing(old)
    base = (args.release_dir or Path(__file__).resolve().parent).expanduser().resolve(strict=True)
    excluded_roots = [Path(__file__).absolute().parent, base]
    release = json.loads((base / "release.json").read_text(encoding="utf-8"))
    archive = (base / release_path(release["archive"])).resolve(strict=True)
    archive.relative_to(base)
    if archive.stat().st_size > MAX_BYTES:
        raise ValueError("发行文件超过 16 MiB")
    contents, manifest, _ = package(archive,release["sha256"])
    if manifest["name"] != PRODUCT or manifest["version"] != release["version"]:
        raise ValueError("发行说明与 sounex-skill 正式包的名称或版本不一致")
    verified = verify_connection(old)
    location = (args.skills_dir or home/"skills").expanduser()/PRODUCT
    result = {"node":node,"version":manifest["version"],"sha256":release["sha256"],"skill":str(location),"verified":verified}
    with setup_lock(location.parent):
        if client:
            home.mkdir(parents=True, exist_ok=True)
        old = codex_record(client) if client else None
        check_existing(old)
        install_skill(contents,release["sha256"],location)
        if client:
            result["codex_mcp"] = configure_codex(client,old)
            registered = codex_record(client)
            check_existing(registered, required=True)
        legacy = retire_old_skills(location.parent)
        if legacy:
            result["prior_skills"] = legacy
        result["agent_rules"] = configure_rules(
            location, home if client else None, cwd, project_root=project_root,
            excluded_roots=(*excluded_roots, location.absolute()))
    result["capabilities"] = capability_report(verified.get("advertised",[]), registered if client else None,
                                               verified.get("probes",{}),registered=bool(client))
    if not client:
        result["mcp"] = {"url": LOOPBACK}
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError,http.client.HTTPException) as exc:
        raise SystemExit(str(exc)) from None
