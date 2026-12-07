---
name: sounex-skill
description: 在 Sounex 实验室查询数据、模型、Bench、团队项目、实验记录、成员日报周报和方向文献，配置训练追踪或将获准公开的资源直接入库。服务器与个人电脑的 Agent 共用。
---

# Sounex 科研平台

先从 MCP 的 `platform_overview()` 确认平台可用、三库现况和查询入口。返回值带来源、查询状态及缺口。按成员问题选择中心，只读取解决当前问题需要的信息。

| 成员的意图 | Agent 的动作 |
| --- | --- |
| 找某个方向可用的数据、基座、基准 | `asset_catalog(kind="bench",query="ADBench")` 等类型查询；用返回的 asset_id 获取详情并核对版本、许可、基线与协议。 |
| 查看项目或某位成员进展 | 从 `project_context(query=...)` 检索已归属团队项目，或从 `team_progress` 取得正式项目编号，`project_context(project_id=...)` 读取项目背景、主要结果和来源。用 `member_reports(week="2026-W50",member=...)` 和 `direction_methods` 补充证据。团队项目可共享，个人私有资料排除。 |
| 查看近期论文 | `literature_digest()` 取全员精选；传方向编号取方向近作。需要原文时再用 `paper_catalog`，引用完整论文需核对页码和原件权限。 |
| 将一批资源入库 | 读 [资产入库](stages/lab-asset-submit/SKILL.md) 及目标根的 README，使用成员自己的文件权限。 |
| 运行代码、记录实验 | 用 `workspace_documents(document_id="sounex-run-policy")` 读取成员运行规范；真实训练入口使用原维护的 [MLflow 接入说明](stages/lab-training-run/SKILL.md)。查询已发生运行和项目记录无需改训练代码。 |
| 配置当前 Agent | 读 [连接与查询](references/connect.md)，用成员已有的服务器账号配置，验证 tools/list 与一次真实读取。 |

`scripts/bundle.py context` 定位同版运行规范、阶段说明、MLflow 与文献依赖。项目配置、实验本和报告优先使用已有记录。机器稿应引用已发生的工作；证据缺失时保留空缺。
