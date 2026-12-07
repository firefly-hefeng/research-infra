# 成员接入

可以直接告诉自己的 Agent：

> 配置 data/share/tools/sounex-skill

这是对 Agent 的请求。Agent 在**成员启动客户端的设备**执行下面适用的一条流程。已有明确 SSH 别名时沿用该别名及成员平时使用的 OpenSSH 程序；若对话里已指定目标节点，也可沿用该节点的既有连接。缺少连接信息时请成员给出实验室 SSH 别名或其已授权的入口。

重复配置前，Codex 可用 `codex mcp get sounex --json` 在本机读取现有连接的目标、SSH 程序、配置路径及认证助手环境，按原设置复用。只报告连接状态和验收结果，成员凭据由已有的 SSH 客户端或系统凭据管理器提供。

## 个人电脑经 SSH 接入

1. 用该 SSH 连接从共享盘取 `/data/share/tools/sounex-skill/configure.py` 和 `install.py` 到个人电脑的同一临时目录。服务器不需要 SFTP。通过命令行下载时应按字节保存，Windows PowerShell 可使用下面的 Python 示例。
2. 在个人电脑、当前 Agent 的环境中运行 `python configure.py --host lab101 --project-root <当前项目的绝对路径>`。示例中的 `lab101` 代表成员已有的别名。原来使用独立 SSH 配置的成员追加 `--ssh-config 配置路径`；使用 Git OpenSSH 的 Windows 成员可追加 `--ssh-client "C:/Program Files/Git/usr/bin/ssh.exe"`。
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
project = Path.cwd().resolve()     # 在成员当前选定的研究项目根执行
prompt = bool(os.environ.get("SSH_ASKPASS"))
options = ["-T", "-o", "StrictHostKeyChecking=yes", "-o",
           "BatchMode=no" if prompt else "BatchMode=yes", *profile]
with tempfile.TemporaryDirectory() as folder:
    for filename in ("configure.py", "install.py"):
        with (Path(folder) / filename).open("wb") as output:
            subprocess.run([ssh, *options, host, "cat",
                            "/data/share/tools/sounex-skill/" + filename],
                           stdout=output, stdin=subprocess.DEVNULL, check=True)
    command = [sys.executable, str(Path(folder) / "configure.py"), "--host", host, "--ssh-client", ssh,
               "--project-root", str(project)]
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

## 成员和项目规则

Codex 配置在实际运行 Agent 的设备上生效。用 `--host`、`--url` 或 `--local` 接入时，配置器在本设备的 `CODEX_HOME`（默认个人 `~/.codex`）维护全局 `AGENTS.md`。以后从同一配置打开新项目，新会话即可按研究方向查资源、进展和 Bench。新目录无需预先创建文件或登记平台项目编号。

一句话配置时，Agent 将成员当前选定的**实际项目根**作为 `--project-root`；在下载目录运行配置器时仍传原项目的绝对路径。若将引导脚本暂存在用户主目录，其中独立选定的研究项目仍可接入。Codex 个人配置目录应位于发行包外。已有项目说明和个人规则保留在原位。个人设备可选择已建立的空项目目录。101、47 核验 Linux 身份、项目归属和服务器目录范围；成员可显式选择本人项目容器内符合条件的新目录。公共数据、模型发行目录、他人的项目及受限目录沿用原授权。各作用域的实际处理结果和原因见输出的 `agent_rules`。遇到优先级更高的 `AGENTS.override.md` 或含义不明的旧标记时，应提示成员该作用域的冲突。其他客户端使用自己的全局规则发现机制；需要本项目的 `AGENTS.md` 时显式提供项目根。

维护者使用发行包内的 `scripts/agent_rules.py`。全局模板为 `assets/agents-global.md`，项目模板为 `assets/agents-project.md`。在相应目标身份下先检查，再对明确授权的目录应用。全局目标是该成员**实际的 Codex 配置目录**（通常为 `~/.codex`），项目目标是该成员有权维护的**团队项目根**。以下命令中的目录需替换成真实绝对路径。

```sh
/data/services/miniforge3/bin/python3 /data/share/tools/sounex-skill/scripts/agent_rules.py --scope global --directory /成员的Codex配置目录 --check
/data/services/miniforge3/bin/python3 /data/share/tools/sounex-skill/scripts/agent_rules.py --scope project --directory /已授权的团队项目根 --check
```

检查结果与预期相符时，把同一条命令的 `--check` 换为 `--apply`，然后再检查一次。工具追加或更新带标记的规则段，保留已有项目说明和成员手写内容。配置器在 `agent_rules` 中逐项列出规则处理结果。目标文件有冲突时，已配置的 Skill 和 MCP 仍可使用，维护者可单独复核该文件。

## 完成判定

安装器核对发行包 SHA-256 和逐文件清单，实际执行初始化、列工具、读取概览，输出版本、工具数与三库实时条数。再由当前 Agent 调用 `platform_overview`；找某一方向的资源或项目时，接着调用 `asset_catalog`、`project_context`、`member_reports` 或 `literature_digest`。当前客户端尚未刷新技能和 MCP 清单时，在同一台设备新开一次会话后复查。训练任务仍在选定的服务器按其本机 MLflow 说明执行。
