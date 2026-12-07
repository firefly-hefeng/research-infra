#!/usr/bin/env python3
"""Install the verified Sounex skill and check the member's selected MCP connection."""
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
import subprocess
import sys
import tempfile
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlsplit

from install import package, verify_tree

SHARE = "/data/share/tools/sounex-skill"
LOOPBACK = "http://127.0.0.1:8772/mcp"
PRODUCT = "sounex-skill"
SERVER = "sounex"
ASKPASS = ("SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "DISPLAY")
PREVIOUS_PRODUCTS = ("sonics-skill", "sonics-gunskill", "soincs-skill")
MAX_BYTES = 16 * 1024 * 1024


def release_path(relative):
    parts = PurePosixPath(relative)
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", relative) or parts.is_absolute() or ".." in parts.parts:
        raise ValueError("发行描述包含无效相对路径")
    return relative


def fetch(ssh_client, host, relative, dest, ssh_options):
    release_path(relative)
    # Use the same SSH channel as MCP; the server need not provide an SFTP subsystem.
    with dest.open("wb") as stream:
        subprocess.run([ssh_client, "-T", *ssh_options, host, "cat", SHARE + "/" + relative],
                       stdin=subprocess.DEVNULL, stdout=stream, check=True, timeout=90)
    if dest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("发行文件超过 16 MiB")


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
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        yield


class JsonLines:
    """One bounded stdio connection for MCP or Codex's app-server."""
    def __init__(self, command, env=None):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=None, text=True, encoding="utf-8", env=env)
        self.responses = Queue()
        def receive():
            for line in self.proc.stdout:
                self.responses.put(line)
            self.responses.put(None)
        Thread(target=receive, daemon=True).start()

    def send(self, message):
        self.proc.stdin.write(json.dumps(message, ensure_ascii=True) + "\n")
        self.proc.stdin.flush()
        if "id" not in message:
            return None
        while True:
            try:
                line = self.responses.get(timeout=45)
            except Empty:
                raise ValueError("客户端连接超时，请核对所选服务器的登录方式") from None
            if not line:
                raise ValueError("客户端连接意外结束")
            result = json.loads(line)
            if result.get("id") == message["id"] and ("result" in result or "error" in result):
                return result

    def close(self):
        if self.proc.stdin:
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=10)


def http_target(url):
    parsed = urlsplit(url)
    loopback = parsed.hostname in {"127.0.0.1", "::1", "localhost"}
    if ((parsed.scheme != "https" and not (parsed.scheme == "http" and loopback))
            or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not parsed.path or " " in url or any(ord(ch) < 32 for ch in url)):
        raise ValueError("请提供已授权的 HTTPS MCP 地址或本机回环 MCP 地址，不要在 URL 中附加凭据")
    return parsed


def http_messages(url, token_name=None):
    parsed = http_target(url)
    headers = {"Content-Type":"application/json", "Accept":"application/json, text/event-stream"}
    if token_name:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token_name):
            raise ValueError("令牌环境变量名称无效")
        value = os.environ.get(token_name)
        if not value:
            raise ValueError("当前客户端环境中没有指定的令牌变量")
        headers["Authorization"] = "Bearer " + value

    def send(message):
        connection = (http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection)(
            parsed.hostname, parsed.port, timeout=45)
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


def verify_connection(command=None, url=None, token_name=None, ssh_env=None):
    process = JsonLines(command, {**os.environ, **(ssh_env or {})}) if command else None
    try:
        send = process.send if process else http_messages(url, token_name)
        initialized = rpc(send,1,"initialize",{"protocolVersion":"2025-03-26","capabilities":{},
                          "clientInfo":{"name":"sounex-configure","version":"1"}})
        send({"jsonrpc":"2.0","method":"notifications/initialized","params":{}})
        listed = rpc(send,2,"tools/list",{})
        names = {tool["name"] for tool in listed["tools"]}
        if not {"platform_overview", "asset_catalog", "project_context", "member_reports"} <= names:
            raise ValueError("所选地址未提供预期的 Sounex 工具")
        overview = rpc(send,3,"tools/call",{"name":"platform_overview","arguments":{}})
        if overview.get("isError"):
            raise ValueError("平台概览未能读取")
        value = overview.get("structuredContent") or json.loads(overview["content"][0]["text"])
        if value.get("status") != "ok" or not isinstance(value.get("data", {}).get("counts"), dict):
            raise ValueError("平台概览缺少可核验的三库统计")
        return {"protocol":initialized["protocolVersion"], "tools":len(names), "overview":value["data"]["counts"]}
    finally:
        if process:
            process.close()


def auth_options(allow_prompt):
    if not allow_prompt or not os.environ.get("SSH_ASKPASS"):
        return {}
    return {key:os.environ[key] for key in ASKPASS if os.environ.get(key)}


def codex_record(client):
    check = subprocess.run([client,"mcp","get",SERVER,"--json"], capture_output=True, encoding="utf-8")
    if check.returncode == 0:
        return json.loads(check.stdout)
    if "No MCP server named" in check.stderr:
        return None
    raise ValueError("无法读取 Codex 中的 sounex 配置，请先核对该客户端是否可用")


def configure_codex(client, old, command, url, token_name, ssh_env):
    if old is None:
        if command:
            env_opts = [arg for key,value in ssh_env.items() for arg in ("--env", key+"="+value)]
            args = [*env_opts, "--", *command]
        else:
            args = ["--url", url] + (["--bearer-token-env-var", token_name] if token_name else [])
        subprocess.run([client,"mcp","add",SERVER,*args],check=True,stdout=subprocess.DEVNULL)
        return "added"
    # Codex mcp add replaces this server's timeout and tool restrictions. Patch
    # only the three connection-environment fields of the verified same transport.
    transport = old["transport"]
    missing = {key:value for key,value in ssh_env.items()
               if (transport.get("env") or {}).get(key) != value and key not in (transport.get("env_vars") or [])}
    if not missing:
        return "kept"
    process = JsonLines([client,"app-server"])
    try:
        rpc(process.send,1,"initialize",{"clientInfo":{"name":"sounex-configure","version":"1"},"capabilities":{}})
        process.send({"method":"initialized","params":{}})
        edits = [{"keyPath":"mcp_servers."+SERVER+".env."+key,"mergeStrategy":"replace","value":value}
                 for key,value in missing.items()]
        rpc(process.send,2,"config/batchWrite",{"edits":edits})
    finally:
        process.close()
    return "updated_auth_environment"


def check_existing(old, command, url, token_name):
    if old is None:
        return
    if not old.get("enabled", True):
        raise ValueError("当前同名 MCP 已由成员禁用，已保留此设置")
    allow = old.get("enabled_tools")
    if ((allow is not None and "platform_overview" not in allow)
            or "platform_overview" in (old.get("disabled_tools") or [])):
        raise ValueError("成员现有工具范围未开放平台概览，已保留现有设置")
    current = old["transport"]
    if command:
        previous = list(current.get("args") or [])
        if previous and previous[-1] in {"/data/share/tools/"+n+"/mcp_stdio.py" for n in PREVIOUS_PRODUCTS}:
            previous[-1] = SHARE+"/mcp_stdio.py"
        former = current.get("command", "")
        compatible = former == command[0] or (
            bool(shutil.which(former)) and os.path.normcase(shutil.which(former)) == os.path.normcase(command[0]))
        same = compatible and previous == command[1:]
    else:
        same = current.get("url") == url and current.get("bearer_token_env_var") == token_name
    if not same:
        raise ValueError("已有同名 MCP 使用另一连接，已保留；请指定原连接或由成员选择调整")


def configure_rules(location, home, cwd, *, project_root, excluded_roots, local):
    """Apply the installed release's rules using the workspace of the invoking client."""
    helper = location / "scripts" / "agent_rules.py"
    unavailable = {"state": "rules_unsupported_by_release", "targets": []}
    if not helper.is_file():
        return unavailable
    try:
        rules = runpy.run_path(str(helper))
    except ModuleNotFoundError as exc:
        # The first server-only releases imported these POSIX modules unconditionally.
        if os.name == "nt" and exc.name in {"fcntl", "grp", "pwd"}:
            return unavailable
        raise
    if "after_configuration" in rules:
        return rules["after_configuration"](home, cwd, project_root=project_root,
                                            excluded_roots=excluded_roots, local=local)
    if local and sys.platform.startswith("linux") and os.geteuid() != 0 and project_root is None:
        return rules["after_local_configuration"](home, cwd)
    return unavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--host", help="成员已授权的 SSH 别名或 user@host")
    mode.add_argument("--local", action="store_true", help="在实验室服务器连接本机 MCP")
    mode.add_argument("--url", help="成员已有权限的联机 MCP 或本机可信隧道地址")
    parser.add_argument("--release-dir", type=Path, help="含 release.json 的可信发行目录；指定时从该目录验证包")
    parser.add_argument("--client", choices=("codex", "generic"), default="codex")
    parser.add_argument("--ssh-client", default="ssh", help="成员自己使用的 OpenSSH 客户端")
    parser.add_argument("--ssh-config", type=Path, help="成员已有的 SSH 配置文件")
    parser.add_argument("--skills-dir", type=Path, help="当前 Agent 的个人技能目录")
    parser.add_argument("--project-root", type=Path, help="成员选择的本机项目根绝对路径")
    parser.add_argument("--allow-ssh-prompt", action="store_true", help="使用成员已配置的图形 SSH 认证")
    parser.add_argument("--bearer-token-env-var", help="已有 HTTPS 服务的令牌变量名")
    args = parser.parse_args()
    cwd = Path.cwd()
    project_root = args.project_root.expanduser() if args.project_root is not None else None
    if project_root is not None and not project_root.is_absolute():
        parser.error("--project-root 需提供成员工作区的绝对路径")
    url = None if args.host else (args.url or LOOPBACK)
    if args.bearer_token_env_var and not args.url:
        parser.error("仅显式的 --url 接受令牌变量")
    if not args.host and (args.ssh_config or args.allow_ssh_prompt):
        parser.error("SSH 选项只适用于 --host")
    ssh_env, command = {}, None
    if args.host:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,180}", args.host):
            parser.error("SSH 别名无效")
        binary = shutil.which(args.ssh_client)
        if not binary:
            parser.error("找不到指定的 OpenSSH 客户端")
        options = ["-o","BatchMode=no" if args.allow_ssh_prompt else "BatchMode=yes","-o","StrictHostKeyChecking=yes"]
        if args.ssh_config:
            options += ["-F",str(args.ssh_config.expanduser().resolve(strict=True))]
        command = [binary,"-T",*options,args.host,"python3",SHARE+"/mcp_stdio.py"]
        ssh_env = auth_options(args.allow_ssh_prompt)
    else:
        http_target(url)
    client = (shutil.which("codex.exe") or shutil.which("codex")) if args.client == "codex" else None
    if args.client == "codex" and not client:
        parser.error("未找到 Codex 命令，可选择 --client generic")
    home = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex") if client else Path.home()/".agents"
    home = home.absolute()
    old = codex_record(client) if client and home.exists() else None
    check_existing(old,command,url,args.bearer_token_env_var)
    with tempfile.TemporaryDirectory(prefix="sounex-release-") as temp:
        excluded_roots = [Path(__file__).absolute().parent, Path(temp)]
        if args.host and not args.release_dir:
            desc, archive = Path(temp)/"release.json", Path(temp)/"release.zip"
            fetch(binary,args.host,"release.json",desc,options)
            release = json.loads(desc.read_text(encoding="utf-8"))
            fetch(binary,args.host,release["archive"],archive,options)
        else:
            base = (args.release_dir or Path(__file__).resolve().parent).expanduser().resolve(strict=True)
            excluded_roots.append(base)
            release = json.loads((base/"release.json").read_text(encoding="utf-8"))
            archive = (base/release_path(release["archive"])).resolve(strict=True)
            archive.relative_to(base)
        if archive.stat().st_size > MAX_BYTES:
            raise ValueError("发行文件超过 16 MiB")
        contents, manifest, _ = package(archive,release["sha256"])
        if manifest["name"] != PRODUCT or manifest["version"] != release["version"]:
            raise ValueError("发行说明与 sounex-skill 正式包的名称或版本不一致")
        verified = verify_connection(command,url,args.bearer_token_env_var,ssh_env)
        location = (args.skills_dir or home/"skills").expanduser()/PRODUCT
        result = {"version":manifest["version"],"sha256":release["sha256"],"skill":str(location),"verified":verified}
        with setup_lock(location.parent):
            if client:
                home.mkdir(parents=True, exist_ok=True)
            old = codex_record(client) if client else None
            check_existing(old,command,url,args.bearer_token_env_var)
            for key,value in ssh_env.items():
                existing = ((old or {}).get("transport", {}).get("env") or {}).get(key)
                if existing and existing != value:
                    raise ValueError(f"已有连接的 {key} 与本次指定的 SSH 环境不同，已保留现有设置")
            install_skill(contents,release["sha256"],location)
            if client:
                result["codex_mcp"] = configure_codex(client,old,command,url,args.bearer_token_env_var,ssh_env)
                check_existing(codex_record(client),command,url,args.bearer_token_env_var)
            legacy = retire_old_skills(location.parent)
            if legacy:
                result["prior_skills"] = legacy
            result["agent_rules"] = configure_rules(
                location, home if client else None, cwd, project_root=project_root,
                excluded_roots=(*excluded_roots, location.absolute()), local=args.local)
    if not client and command:
        result["mcp"] = {"command":command[0],"args":command[1:],"env":ssh_env}
    elif not client:
        result["mcp"] = {"url":url, **({"bearer_token_env_var":args.bearer_token_env_var} if args.bearer_token_env_var else {})}
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError,http.client.HTTPException) as exc:
        raise SystemExit(str(exc)) from None
