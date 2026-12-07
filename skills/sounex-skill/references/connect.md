# 服务器和远程 Agent 连接

服务器上的 Codex 可执行 `codex mcp add sounex --url http://127.0.0.1:8772/mcp`，其他支持 Streamable HTTP 的客户端使用同一回环 URL。三种资源在 platform_overview 返回标准链接，正式目录的 README 可在已获准的服务器上读取。

个人设备使用已有并验证过主机密钥的 SSH 别名。Codex 可运行 `codex mcp add sounex -- ssh -T -o BatchMode=yes <服务器别名> python3 /data/share/tools/sounex-skill/mcp_stdio.py`。同一个 stdio 命令可交给其他 MCP 客户端。个人设备无需挂载共享盘或保存平台口令。成员可告诉 Agent “使用我的 SSH 别名 lab101，配置 Sounex 科研平台并查询这周的项目进展”。若客户端支持独立回环端口，也可建立本机 SSH 隧道后配置 HTTP URL。

服务器 Skill 发行的安装器位于 `/data/share/tools/sounex-skill/install.py`。远程个人设备从同一目录的 release.json 取得发行 ZIP 相对路径及 SHA-256，按成员自己的 SSH 权限下载，通过完整性核验后将包中的 sounex-skill 放入当前 Agent 的 skills 目录。保留任何现有个人技能和设置。安装完成先做 MCP 初始化、列工具及 platform_overview，按需用 asset_catalog、project_context、member_reports 或 literature_digest 查询。

训练环境仍在训练节点。按 bundle.py context 返回的 lab_mlflow 说明处理训练入口，查验 Run ID 和实验本，避免重复创建记录。

个人设备从受信任主机的上述共享目录下载 configure.py 和 install.py 至同一文件夹，再运行 `python configure.py --host <SSH别名>`，可一并完成个人 Skill 安装和 Codex MCP 配置。其他客户端用 `--client generic` 获取命令参数。

使用既有 SSH 配置文件可加 `--ssh-config <配置路径>`。需要通过已配置的 SSH 凭据窗口登录时可加 `--allow-ssh-prompt`。

多个 OpenSSH 客户端共存时可用 `--ssh-client <可执行文件>` 选用平时能稳定连接实验室的那个。Windows 与 WSL 的身份和网络配置可能不同，验证时应使用实际启动 Agent 的环境。
