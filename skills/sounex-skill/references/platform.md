# 按需求使用科研平台

首次配置时对个人 Agent 说：

> 配置 data/share/tools/sounex-skill

101、47 使用服务器回环 MCP。从个人电脑发起时，由本人已有 SSH 会话在服务器执行查询。配置细节见[连接说明](connect.md)。配置后先检查 `tools/list` 和 `platform_overview()`，日常只读取当前问题需要的中心。新研究从[项目初始化](../stages/lab-project-init/SKILL.md)选资源、查同方向已有结果并确定评测口径。

| 成员的需求 | 查询顺序与依据 |
| --- | --- |
| 找数据、模型或 Bench | 按所需类型设置 `kind`（`dataset`、`model` 或 `bench`）和 `query`，例如 `asset_catalog(kind="bench", query="ADBench")`。需要版本、来源、许可或位置时，把命中项的 `id` 传给 `asset_catalog(asset_id=...)`。同名项按来源和版本区分，Bench 可同时有多个版本。 |
| 列出整库或全部检索结果 | `asset_catalog(kind=...,query=...,limit=50,offset=0)` 返回 `total`、`offset`、`next_offset` 和 `revision`。同一查询沿 `next_offset` 翻至空值，按稳定 ID 去重并核对总数。版本标记变化时从头读取该库。单项详情只传 `asset_id`。 |
| 查可用路径或准备实验 | 只有详情提供了可核实的共享位置，才把它作为候选路径。随后由成员自己的账号检查目标版本、实际可读性和使用许可。目录未提供结构化位置时，给出资料卡 ID 和原记录，标明路径待核实。不要从标题、命名规律、说明中的片段推断路径。 |
| 看项目、某位成员或一个方向的研究基础 | 用 `project_context(query=...)` 定位项目，再以同项实际 ID 读详情、关键结果、来源和缺口。问题涉及周次时查 `member_reports`，涉及跨项目方法、基线或指标时查 `direction_methods`。 |
| 起草本周周报 | 在[提交周报](https://rmp.wuwangwo.top/progress/#upload)选本人和周次，点「自动撰写」。成员可修改有依据的四栏草稿，核对后另点「保存周报」。空周可选择「在线填写」。归档查询和历次报告回读见[报告流程](../stages/lab-progress-report/SKILL.md)。 |
| 找近期文献并阅读 | `literature_digest()` 取团队精选，传方向编号取方向近作。按需用 `paper_catalog(query=...)`、`paper_catalog(paper_id=...)` 查馆藏题录和可读状态。引用全文时查有权访问的原文并核对页码，仅有题录就标明覆盖范围。 |
| 将获准共享的资料入库 | 读[资产入库流程](../stages/lab-asset-submit/SKILL.md)和对应库根 README。查重、核实许可与版本，在本人有写权限的路径发布，最后用稳定 ID 回读。 |
| 运行代码或整理实验记录 | `workspace_documents(document_id="sounex-run-policy")` 取得现行计算规范。获准执行时按[MLflow 接入](../stages/lab-training-run/SKILL.md)核对项目目录、Linux 身份和节点。查既有实验时读 `research_experiments` 或项目上下文。 |

结果为 `partial` 时说明哪个来源失败及观测时间。对于团队可读的目录信息，成员的文件权限、研究用途许可和训练授权仍需各自核实。
