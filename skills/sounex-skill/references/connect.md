# 成员接入

可以直接告诉自己的 Agent：

> 配置 data/share/tools/sounex-skill

这是对 Agent 的请求。Agent 在**成员启动客户端的设备**执行下面适用的一条流程。已有明确 SSH 别名时沿用该别名及成员平时使用的 OpenSSH 程序；若对话里已指定目标节点，也可沿用该节点的既有连接。缺少连接信息时请成员给出实验室 SSH 别名或其已授权的入口。

## 个人电脑经 SSH 接入

1. 用该 SSH 连接从共享盘取 `/data/share/tools/sounex-skill/configure.py` 和 `install.py` 到个人电脑的同一临时目录。服务器不需要 SFTP。通过命令行下载时应按字节保存，Windows PowerShell 可使用下面的 Python 示例。
2. 在个人电脑、当前 Agent 的环境中运行 `python configure.py --host lab101`。示例中的 `lab101` 代表成员已有的别名。原来使用独立 SSH 配置的成员追加 `--ssh-config 配置路径`；使用 Git OpenSSH 的 Windows 成员可追加 `--ssh-client "C:/Program Files/Git/usr/bin/ssh.exe"`。
3. 成员的 SSH 需要已有图形密码助手时追加 `--allow-ssh-prompt`，并从原先可用的客户端环境启动。安装器仅为这条 MCP 连接传入已有的 `SSH_ASKPASS`、`SSH_ASKPASS_REQUIRE`、`DISPLAY`。密码或私钥仍由 SSH 自己处理。密钥、SSH agent 或既有复用连接使用默认的批处理模式。

以下 Python 脚本演示 Agent 怎样在成员设备完成整个流程。只替换已知的别名与 SSH 配置。Python 需为 3.9 或以上。

```python
import os
import subprocess
import sys
import tempfile
from pathlib import Path

host = "lab101"
ssh = "ssh"
profile = []                     # 已有独立配置时设为 ["-F", 配置文件路径]
prompt = bool(os.environ.get("SSH_ASKPASS"))
options = ["-T", "-o", "StrictHostKeyChecking=yes", "-o",
           "BatchMode=no" if prompt else "BatchMode=yes", *profile]
with tempfile.TemporaryDirectory() as folder:
    for filename in ("configure.py", "install.py"):
        with (Path(folder) / filename).open("wb") as output:
            subprocess.run([ssh, *options, host, "cat",
                            "/data/share/tools/sounex-skill/" + filename],
                           stdout=output, stdin=subprocess.DEVNULL, check=True)
    command = [sys.executable, str(Path(folder) / "configure.py"), "--host", host, "--ssh-client", ssh]
    if profile:
        command.extend(["--ssh-config", profile[1]])
    if prompt:
        command.append("--allow-ssh-prompt")
    subprocess.run(command, check=True)
```

## 服务器或已有回环隧道

| 成员在哪启动 Agent | 在同一设备执行 |
| --- | --- |
| 实验室 101、47 | `/data/services/miniforge3/bin/python3 /data/share/tools/sounex-skill/configure.py --local`。两机均使用本机 MCP `http://127.0.0.1:8772/mcp`。 |
| 个人电脑已有 SSH 转发，或已获准的 HTTPS MCP 入口 | 将已取得的完整发行目录提供给配置器，运行 `python configure.py --release-dir <含release.json及包的目录> --url <已授权的MCP地址>`。入口要求环境变量令牌时追加 `--bearer-token-env-var <变量名>`。实验室普通网页使用飞书登录，浏览器会话与 MCP 入口分别核验。 |
| 其他支持 MCP 的客户端 | 在相同命令后追加 `--client generic --skills-dir <该客户端的技能目录>`。读取输出 `mcp` 的 command/args/env 或 url，将它写入当前客户端的 MCP 连接设置，并从该客户端读一次概览。 |

Codex 默认使用当前 `CODEX_HOME` 或个人 `.codex` 下的技能目录，配置的 MCP 名为 `sounex`。若指定其他服务入口时发现同名连接已存在，先向成员核对要使用的连接。已设置的工具访问限制、其他 MCP 和个人修改过的同名技能均应保留。服务器上已有的受管链接只需核对内容。个人电脑上由旧安装器生成且内容完整的历史版本会在新连接验收后移出技能发现目录，归档位置见输出的 `prior_skills`。有个人修改的旧版本继续保留。

## 完成判定

安装器核对发行包 SHA-256 和逐文件清单，实际执行初始化、列工具、读取概览，输出版本、工具数与三库实时条数。再由当前 Agent 调用 `platform_overview`；找某一方向的资源或项目时，接着调用 `asset_catalog`、`project_context`、`member_reports` 或 `literature_digest`。当前客户端尚未刷新技能和 MCP 清单时，在同一台设备新开一次会话后复查。训练任务仍在选定的服务器按其本机 MLflow 说明执行。
