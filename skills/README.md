# Sounex 科研平台 Skill

`sounex-skill/` 是成员的统一入口，负责查询和意图路由。MCP 运行在服务器上，成员可选择 Codex、Claude 或其他支持 MCP 的 Agent。实验与论文接入分别复用已有 lab-mlflow 和 paper-curator。实验本、报告及文献刷新由各中心的后台任务负责。

| 位置 | 用途 |
| --- | --- |
| sounex-skill/SKILL.md | 总入口、按需查询工具和阶段，references/connect.md 给出服务器与远程连接示例。 |
| sounex-skill/scripts/bundle.py | 构建和校验带来源清单的 ZIP。 |
| install.py、deploy-team.py | 当前 Linux 账号或两节点中央发行，保留既有客户端和发行版本。 |
| configure.py、mcp_stdio.py | 个人设备配置与 SSH stdio 接入，仅向平台回环只读 MCP 转发。 |
| sounex-skill/tests/ | 打包、冲突保护、重复安装、服务端隔离演练。 |

服务器上的成员可以直接告诉 Agent “按 sounex-skill 查我的项目进度”。新建环境可执行 `python3 /data/share/tools/sounex-skill/install.py`。个人设备用已有 SSH 身份连接，见 [连接说明](sounex-skill/references/connect.md)。

维护者在仓库运行 `python skills/sounex-skill/scripts/bundle.py validate`，然后 `build --output <新发行.zip>`。通过 Linux 测试并在两节点核对中央链接后发布同版发行描述。成员运行规则来自 [统一规范](../docs/guides/research-workflow.md)，三库入库规则来自门户 docs/intake/，随包分发。

发行包中的 MLflow 包装器随附两节点使用的同版项目权限检查模块。成员在训练节点调用已安装的 `lab-mlflow`；远端个人 Agent 通过成员 SSH 会话核验项目与运行。
