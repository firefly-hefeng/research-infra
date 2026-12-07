# Sounex 科研平台 Skill 安装

实验室两台服务器的总入口是 `/opt/sounex-skill/SKILL.md`。成员可以直接告诉 Agent “按照 sounex-skill，查出 AD-S20 本周成果、可用 Bench 和已确认的结果”。Agent 从回环 MCP 获取现况，训练和发布使用成员本人的服务器权限。

- 在 101 或 47 上配置 Codex 的只读服务，运行 `codex mcp add sounex --url http://127.0.0.1:8772/mcp`。需要修复技能发现入口时，运行 `python3 /data/share/tools/sounex-skill/install.py`。
- 在个人电脑上，使用已有的 SSH 别名，从服务器共享的 `/data/share/tools/sounex-skill/` 取得 configure.py 与 install.py，保存到同一目录，执行 `python configure.py --host lab101`（以实际别名替换 lab101）。配置器校验发行内容，安装成员 Skill，并将当前账号的 Codex MCP 指向该服务器的只读服务。其他 MCP 客户端可选 `--client generic`，取得启动参数。
- 配置后列出工具并运行 `platform_overview()` 和一次按项目或 bench 的查询。成员私人目录、原件权限与实验运行权分别由业务系统管理。

跨平台程序、正式版本及安装帮助位于 `/data/share/tools/sounex-skill/`。MLflow 在真实训练环境接入；以运行 ID 及电子实验本回读确认。

个人客户端若使用专用 SSH 配置可传 `--ssh-config <路径>`。支持无交互身份时默认使用该方式；使用已有图形凭据提示或登录流程时加 `--allow-ssh-prompt`。

可用 `--ssh-client <可执行文件>` 明确指定已有的 OpenSSH 客户端。

在 MCP 中调用 `workspace_documents(document_id="sounex-run-policy")` 可读取成员运行规范。
