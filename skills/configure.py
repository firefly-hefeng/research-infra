#!/usr/bin/env python3
"""Install the verified Sounex skill and connect a personal Agent over the member's SSH identity."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile

from install import package, verify_tree

SHARE = "/data/share/tools/sounex-skill"


def fetch(ssh_client, host, relative, dest, ssh_options):
    parts = PurePosixPath(relative)
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", relative) or parts.is_absolute() or ".." in parts.parts:
        raise ValueError("发行描述包含无效相对路径")
    # Use the same SSH channel as MCP; the server need not provide an SFTP subsystem.
    with dest.open("wb") as stream:
        subprocess.run([ssh_client, "-T", *ssh_options, host, "cat", SHARE + "/" + relative],
                       stdin=subprocess.DEVNULL, stdout=stream, check=True, timeout=90)
    if dest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("发行文件超过 16 MiB")


def install_skill(contents, expected, location):
    marker_name = ".sounex-install.json"
    location.parent.mkdir(parents=True, exist_ok=True)
    if location.is_symlink():
        raise ValueError(f"已有链接由其他安装器维护，保留 {location}")
    if location.exists():
        marker = location / marker_name
        if not marker.is_file():
            raise ValueError(f"已有同名个人 Skill，保留 {location}")
        previous = json.loads(marker.read_text(encoding="utf-8"))
        hashes = previous["files"]
        actual = {p.relative_to(location).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in location.rglob("*") if p.is_file() and p != marker and "__pycache__" not in p.parts}
        if any(p.is_symlink() for p in location.rglob("*")) or actual != hashes:
            raise ValueError("现有 Skill 有个人修改，保留现有内容")
        if previous["sha256"] == expected:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="already trusted SSH alias, optionally user@host")
    parser.add_argument("--client", choices=("codex", "generic"), default="codex")
    parser.add_argument("--ssh-client", default="ssh", help="OpenSSH executable already used by this member")
    parser.add_argument("--ssh-config", type=Path, help="use an existing SSH profile, e.g. a connection with a control socket")
    parser.add_argument("--skills-dir", type=Path, help="personal Agent's skills directory")
    parser.add_argument("--allow-ssh-prompt", action="store_true", help="use your SSH client's interactive or graphical authentication when required")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,180}", args.host):
        parser.error("SSH 别名无效")
    if not shutil.which(args.ssh_client):
        parser.error("找不到指定的 OpenSSH 客户端")
    ssh_options = ["-o", "BatchMode=no" if args.allow_ssh_prompt else "BatchMode=yes", "-o", "StrictHostKeyChecking=yes"]
    if args.ssh_config:
        profile = args.ssh_config.expanduser().resolve(strict=True)
        ssh_options.extend(["-F", str(profile)])
    command = [args.ssh_client, "-T", *ssh_options,
               args.host, "python3", SHARE + "/mcp_stdio.py"]
    client = shutil.which("codex") if args.client == "codex" else None
    if args.client == "codex" and not client:
        parser.error("未找到 Codex 命令，可选择 --client generic")
    existing = False
    if client:
        result = subprocess.run([client, "mcp", "get", "sounex", "--json"], capture_output=True, text=True)
        if result.returncode == 0:
            current = json.loads(result.stdout)["transport"]
            if current.get("command") != command[0] or current.get("args") != command[1:]:
                parser.error("现有同名 MCP 使用不同连接，已保留；请选择原服务器或另行确认更新")
            existing = True
    with tempfile.TemporaryDirectory(prefix="sounex-release-") as temp:
        desc = Path(temp) / "release.json"
        archive = Path(temp) / "release.zip"
        fetch(args.ssh_client, args.host, "release.json", desc, ssh_options)
        release = json.loads(desc.read_text(encoding="utf-8"))
        fetch(args.ssh_client, args.host, release["archive"], archive, ssh_options)
        contents, manifest, _ = package(archive, release["sha256"])
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") if client else Path.home() / ".agents"
        location = (args.skills_dir or home / "skills") / "sounex-skill"
        install_skill(contents, release["sha256"], location)
    if client and not existing:
        subprocess.run([client, "mcp", "add", "sounex", "--", *command], check=True)
    print(json.dumps({"version": manifest["version"], "skill": str(location),
                      "mcp": {"command": command[0], "args": command[1:]}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
