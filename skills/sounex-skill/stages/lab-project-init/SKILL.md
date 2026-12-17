---
name: lab-project-init
description: 为已有或新建科研项目核对前期证据、选择数据模型和适用的 Bench，并据此制定可复现的实验计划。
---

## 找到项目和可引用的前期依据

普通研究目标先调用一次 `research_brief(query=研究主题)`，查看四类来源的小摘要。只深入与研究问题相关或尚待核准的候选；若摘要已给出合适的项目编号，直接按其详情入口回查。需要更多候选时，从目标任务、研究方向、项目名或成员出发，用 `project_context(query=...,offset=0,limit=20)` 搜索。沿 `next_offset` 读候选；同方向、同成员或同名都可能有多个独立项目。用实际返回的稳定 ID、成员和研究问题选定项目。可用 `member_progress(member=...)` 查成员进展，用 `direction_methods(direction=...)` 查方向方法；当方向查询返回 `match_mode="candidates"` 时，先读 `candidates` 中的稳定 ID 和名称，再按选中 ID 取细节；不要把候选数当作某一个项目的结果。已有实验室项目沿用原编号。

用 `project_context(project_id=...,offset=0,limit=20)` 逐页取该卡，按[各类证据和分页说明](../../references/platform.md#逐页核实项目证据)核对。为关键结论标明项目 ID、证据 ID 或 Run ID、指标定义、协议、观察时间和局限。相邻项目的方法可作参考，结果仍归原项目。若结构化卡片或归档暂无指标，仅报告本次检索的覆盖范围。在本人已获准的**本项目**目录核对 README、实验协议、已有实验本、划分清单或结果表，标出相对路径、版本或观察日期，区分计划、已执行步骤和已有结果；不遍历其他成员目录。

## 选择资源和评测

- 分别用 `asset_catalog(kind="dataset",query=...)`、`kind="model"` 和 `kind="bench"` 搜索，按需要用任务名、数据名、模型家族或模态分别查询。查完整检索结果须翻页。按命中项 ID 读详情，再对照项目协议、资料卡、版本清单与许可。列明哪些是项目确有引用的资源、哪些仅为候选，以及实际核验了哪些原件。路径、许可、划分或权重版本尚不明确时保留缺口。
- 正式 Bench 库范围为 `/data/share/bench/`。用 `workspace_documents(document_id="sounex-intake-bench")` 核对标准，并在所选版本的 README、协议和命令检查任务、样本单位、标签、固定划分、指标方向与使用范围。登记有同领域 Bench 也可能不适用于本题。没有适用的正式 Bench 时，说明理由，沿用经核实的项目或上游评测协议并注明来源；数据包本身不能证明评分流程已部署。
- 对需要独立参与者的任务，核对同一人、同一会话或其切片没有跨集合；按任务选择合适的划分单位、对照和指标。异协议的历史数值只作背景，不直接排名。

## Day-1 实验目录与飞书方向确定性绑定

新建或首次整理实验目录时，优先使用随包脚本 `scripts/exp_init.py` 完成确定性归属绑定，避免目录扫描后落入待归并队列或手写错误的项目编号：

1. 先查询本人有权绑定的飞书权威方向清单：
   `python3 scripts/exp_init.py --list --member <成员ID>`（可按环境显式传 `--mcp-url http://127.0.0.1:8772/mcp`、`--progress-origin http://127.0.0.1:8766` 或 `--framework-file <team-framework.json>`）。
2. 在本人已获准的实验目录执行绑定：
   `python3 scripts/exp_init.py --dir <实验目录> --project-id <飞书归并项目ID> --member <成员ID>`（支持 `--dry-run` 预检、`--mlflow-uri` 指定 Tracking 地址、`--force` 覆盖旧绑定）。
3. 脚本按 fail-closed 核验项目存在性、飞书主力人员归属及路径无符号链接逃逸后，在目录内原子写入 `.sounex-project.json`（`sounex.exp-binding.v1`，零凭据）和 `.env.mlflow`（含 `MLFLOW_TRACKING_URI`、`MLFLOW_EXPERIMENT_NAME`、`SOUNEX_PROJECT_ID`、`SOUNEX_MEMBER_ID`）。训练前按回执提示执行 `source <实验目录>/.env.mlflow`。未授权冒领或填不存在的项目 ID 将被脚本拒绝，扫盘侧也会严格落入 `conflict`。

核对时以飞书主力人员和登记名册为准。先匹配完整姓名，别名只在唯一对应时采用。历史卡片和目录贡献者不提供绑定依据。旧版 MCP 仍可用 `--list` 浏览项目。若缺少主力人员或名册，请用 `--progress-origin`，或将当前框架快照和完整名册分别传给 `--framework-file` 和 `--members-file`。

## 把前期依据写成可执行的实验计划

在原项目约定的电子实验记录本或其指定目录中，保存本次独立、带日期的计划。仅做咨询时返回同样内容的草案。写清研究问题和可检验假设、前期证据和仍待验证之处、所选资源 ID/固定版本、最小基线与对照或消融、如何划分及防泄漏、主指标/方向与比较口径、随机性或不确定性处理、计算预算与停止条件，以及预期保存的产物和判定标准。低样本或无标签时写明哪些结果现阶段不能支持。估计、目标值和待执行步骤保留为计划。

获准实际训练或评估时，转入[训练前检查](../lab-training-preflight/SKILL.md)，再按[训练运行](../lab-training-run/SKILL.md)接入真实跟踪。运行结束以实际 Run ID 和指标把结果、偏差与下一步回填本次记录；平台归档与项目本的核对见[训练收尾](../lab-training-closeout/SKILL.md)。
