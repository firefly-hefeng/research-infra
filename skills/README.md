# Sounex 科研平台 Skill

`sounex-skill/` 是成员的统一入口，负责查询和意图路由。MCP 运行在服务器上，成员可在 101 或 47 使用 Codex、Claude 或其他支持 MCP 的 Agent。发行包完整收录 lab-mlflow 和 paper-curator 依赖。项目证据、实验本和文献由各中心定期刷新。个人日报、周报由成员在提交页点击自动撰写、核对后提交。

| 位置 | 用途 |
| --- | --- |
| sounex-skill/SKILL.md | 总入口、按需查询工具和阶段，references/connect.md 给出服务器与远程连接示例。 |
| sounex-skill/scripts/bundle.py | 构建和校验带来源清单的 ZIP。 |
| sounex-skill/scripts/asset_check.py | 检查新公库资源；正式发布后用 `--request-ledger-sync` 请求内置 Agent 更新飞书总台账。成员不持有平台应用密钥，完成状态以目录 API／MCP 的 `ledger_sync` 回执为准。 |
| sounex-skill/scripts/resource_maintenance.py | `workflow` 自动起草、网页人工审核发布；`cards` 离线准备证据和带来源的模型草稿；`reconcile` 复用扫描快照生成管理员差异报告。两个新增阶段分别为 lab-resource-curate、lab-resource-reconcile；飞书未授权时实时对账保持关闭。 |
| install.py、deploy-team.py | 当前 Linux 账号或两节点中央发行，保留既有客户端和发行版本。 |
| sounex-skill/scripts/agent_rules.py、sounex-skill/assets/agents-*.md | 在 101 或 47 的成员账号中维护全局及选中项目 `AGENTS.md` 中的 Sounex 段落。脚本按指定目录预检或应用，模板随 Skill 发行。 |
| sounex-skill/references/project-rule-scope.json | 服务器自动配置时可维护的已审核团队项目目录。成员在本人项目容器内显式选中的新建空项目由配置器另行核验。每项记录节点或共享挂载、目录属主 UID、规范化绝对路径的 SHA-256。项目调整时，先核对它是成员实际维护的工作区，再随发行更新。 |
| configure.py、mcp_stdio.py | 核验服务器后配置当前账号。独立 stdio 代理在服务器上转发回环只读 MCP，不需要在个人电脑安装。 |
| sounex-skill/tests/ | 打包、冲突保护、重复安装、服务端隔离演练。 |

成员在已连接到实验室服务器的 Agent 中输入 **配置 data/share/tools/sounex-skill**。共享根目录的 SKILL.md 提供当前客户端的配置步骤。配置完成由实际 MCP 调用、三库查询和包内训练组件校验确认。从个人电脑发起时，使用已有的 SSH 在目标服务器执行，个人电脑无需安装、登记 MCP 或写入规则。

### 复建成员证据接口的正式联合发行

本仓库的常规 `bundle.py build` 保留开发、测试和历史构建用途。当前本地来源版标记为 `2026.12.09.5-dev`。正式的 `2026.12.09.5` 同时保留另一维护线已发布的 12 个阶段、资源卡与对账组件。其来源由两份可核验输入组成：原正式 .4 包和本仓库记录该次发布的固定 Git 提交。此步骤只针对重建这一历史版本，成员日常一句话配置照旧。

在任一节点的共享库读取原包，存放路径为 `/data/share/tools/sounex-skill/packages/e4d0906aa9c05025c7dccebb942495a9d55fcb7777c584b780182fe82dcc5bf3.zip`。以 `python skills/compose_evidence_release.py --base-archive <原包> --revision <发布记录中的40位提交> --output <全新输出.zip>` 复建。工具先核对原包 SHA-256、原提交与文件回执，按共同祖先合并入口文字，保留完整的原阶段和依赖。发行 ZIP 的 `source-info.json.release_inputs` 可回查双方版本，在隔离目录重复构建应字节一致。四个外层脚本仍从该 Git 提交的 `skills/` 取用。复验原安装器同时支持两种阶段数，并重新核实门禁、文书和真实成员读取。未来源码维护线统一后按统一构建发布新版本。

维护者在仓库运行 `python skills/sounex-skill/scripts/bundle.py validate`，然后 `build --output <新发行.zip>`。用经过校验的 ZIP 和同版四个发布脚本在两节点运行 deploy-team.py，先预检再应用；脚本同步共享发行描述、根目录导航、成员发现入口和新账号模板。历史版本可由归档及哈希定位。成员运行规则来自 [统一规范](../docs/guides/research-workflow.md)，三库入库规则来自门户 docs/intake/，随包分发。

发行包包含 MLflow 包装器、训练跟踪器和项目权限检查模块。成员在训练节点调用已安装的 `lab-mlflow`；远端个人 Agent 通过成员 SSH 会话核验项目与运行。
