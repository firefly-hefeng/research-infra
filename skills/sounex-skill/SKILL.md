---
name: sounex-skill
description: 在实验室 101、47 接到普通科研目标时主动使用：先查询轻量研究摘要，按需核对数据、模型、Bench 与既有项目，制定方案；对获准的训练或评估自动跟踪和回查真实电子实验本。也用于成员配置、归档报告、文献查询与资产入库。并为资料维护者整理带来源标记的资源卡和私有对账报告。
---

# Sounex Skill

### 从研究目标开始

已配置的成员只需提出问题，例如“比较两种语音表征能否改善跨语料的情绪识别”。先从问题提取团队可见的短主题，调用一次 `research_brief(query=主题)`。查看各库的 `coverage`、候选依据及不足，只按需要跟随 `detail.tool` 和 `detail.arguments` 到稳定 ID。模型、数据或评测术语不同，可分别给 `model_query`、`dataset_query`、`bench_query` 或 `project_query`。默认每类最多 2 项。来源失败、许可待核或没有合适 Bench 时据实说明。入口暂不可用时按[现有分库查询](references/platform.md)取少量相关候选。无需先问成员要不要查平台，也无需每次重做配置。

成员需要依据、实现、实际版本或多卡对照时，沿 [按 ID 查询证据与成员实读](references/platform.md#从资料卡查到实际代码和协议) 核对所需章节，并在权限内查代码行、协议和版本。已给定 ID 时可以直接取证。

仅咨询或制定计划时返回有依据的方案。成员已要求实际训练或评估时，在原节点静默完成常规归属和追踪检查，沿用同一个 MLflow Run；最后告知实测结果、真实终态及实验本可用状态。需要额外权限、出现数据或记录范围冲突时再说明具体问题。非科研请求继续用本来的工作方式。

### 首次配置

成员请求：

> 配置 data/share/tools/sounex-skill

在成员自己的 101 或 47 会话中执行[服务器接入](references/connect.md)。从个人电脑发起时通过已有的 SSH 在目标服务器执行，配置和凭据均不写入个人电脑。路径是实验室共享盘 `/data/share/tools/sounex-skill`。采用成员已授权的连接，安装并核验 `sounex-skill`，再通过 `platform_overview` 读回实时库藏。

查询资料、进展或论文时，按 [平台查询与资料流程](references/platform.md) 处理。保持现有 MCP 连接和来源权限；这些查询不需要改训练代码。成员询问项目已有工作、可用数据模型、适用评测或下一步实验时，从[项目起步与实验计划](stages/lab-project-init/SKILL.md)进入，按稳定 ID 核实历史、资源和证据缺口。见[项目证据分类与分页](references/platform.md#逐页核实项目证据)。

Codex 配置时将科研指引与共享盘目录规范（含必读 `/data/share/README.md` 及公库与 `/data/share/public` 边界）写入服务器上该成员的全局 `AGENTS.md`，并在选定项目的规则文件维护项目段。新项目会话会继承全局指引。研究起步时使用[新项目与交接](stages/lab-project-init/SKILL.md)；规则范围和安装结果见[成员和项目规则](references/connect.md#成员和项目规则)。起草日报、周报时由成员在提交页点击「自动撰写」，核对草稿后另行提交。查阅已归档报告见[报告流程](stages/lab-progress-report/SKILL.md)。

## 上传数据、模型与检查代码

- 上传公开数据集、模型或评测基准：先读 `/data/share/README.md` 与目标库根目录 `README.md`，使用 [lab-asset-submit](stages/lab-asset-submit/SKILL.md) 并读取 [上传规范](references/upload-standard.md)。公库固定为 `/data/share/datasets`、`/data/share/models`、`/data/share/bench`（冷盘为 `/data/share_cold/{datasets,models,bench}`）；`/data/share/public` 仅用于科研与产品交接，禁止把待入公库的数据、模型或 Bench 放到 `/data/share/public`。核对 Data sheet／资料卡的实际目录、许可与已有版本，准备人读说明和现有平台清单，通过 `scripts/asset_publish.py` 核验后发布到对应公库并同步飞书台账；若对目标库无写权限，停止操作并联系管理员，不绕道写入 `/data/share/public`。
- 训练前、活跃项目每周检查或交接：使用 [lab-project-review](stages/lab-project-review/SKILL.md)，读取 [训练代码规范](references/training-code-standard.md)。`scripts/code_audit.py` 只读扫描小型源码和文件元数据，输出复查线索；不哈希大权重、不执行代码、不删除文件。

## 维护资源卡与核对台账

资料维护者使用 [lab-resource-curate](stages/lab-resource-curate/SKILL.md)，按方案 B 从授权的短元数据自动起草卡片，经管理员在“资源审核”核对后发布；配置见包内 `references/resource-card-review.md`。模型生成内容逐字段标注，人工核验与生成来源分开记录；卡片整理不依赖飞书写权限。管理员使用 [lab-resource-reconcile](stages/lab-resource-reconcile/SKILL.md)，复用已有扫描和三库台账快照生成私有差异报告。飞书未授权时跳过实时对账，不启用调度。

## 自动匹配当前机器

涉及训练、评估、实验记录或训练代码时，在**实际执行节点**运行：

```sh
python3 <本 Skill 目录>/scripts/machine.py --project-root /实际项目目录
```

它核对主机名、本机 `/etc/lab-mlflow.json` 和已安装的训练 Skill，调用只读的 `lab-mlflow status` 确认项目和成员。优先读取返回的 `lab_mlflow.skill`，使用返回的本机入口；不要用包内副本覆盖正在使用的服务。从个人电脑发起时，通过成员已有的 SSH 在目标节点执行。机器未知、配置冲突或归属不清时只补该项信息，不猜节点、成员或 Run ID。

`--project`、`--member` 和 `LAB_MLFLOW_MEMBER` 只提供筛选线索。共用登录、目录名或自填成员 ID 都不能独立确认实名归属；只有当前节点、实际 UID、项目目录权限与已发布的成员归属依据相符，才使用团队归档。

先读服务器 `lab-mlflow status` 的项目归属、记录范围和归档位置，再按训练说明追踪。未确认项目和成员归属的实验一律先按当前节点的 Linux 账号私有记录，仅在确认归属后才可发布到团队范围。已有明确团队归属的实验按其团队入口核对。成员明确要求保存项目选择时才使用 `lab-mlflow bind`。它写入 `.research-notebook.json` 并在当前项目追加 MLflow 实验记录说明。日常科研规则由上面的成员和项目规则工具维护。

## 训练、代码与实验记录

1. 按 `scripts/bundle.py context` 返回的阶段位置读取训练前检查和训练运行说明，核对原解释器、入口、代码版本、输入与 checkpoint 预算。可加 `--entry 相对入口.py` 获取小型入口摘要及 Git 状态；该检查只记录事实，不判断算法正确性。
2. 获准执行训练时，使用匹配到的 lab-mlflow 包装器，保留原解释器、参数、分布式启动方式和退出状态。框架能观察的参数与指标自动归档；自定义指标在实际计算处记录。已有 MLflow 初始化合并到同一个运行。
3. 用户要求持久接入或修改训练代码时，检查真实入口与保存逻辑，按本机 lab-mlflow 的接法修改，保留项目现有 AGENTS、依赖和 Git 评审流程。仅查询状态或追踪一次运行不改造整个项目。
4. 结束后以真实 Run ID 执行本机 `lab-mlflow verify`，核对运行和管理端实验本；需要本地副本时用 `--save`。区分训练完成、运行已记录、管理端实验本已发布。追踪失败不重跑长训练，不补造指标。

其他阶段按 [平台流程](references/platform.md) 与 `bundle.py context` 按需加载。直接调用训练阶段时也先执行机器匹配。项目配置和报告留在项目可写目录；共享 Skill 包由维护者更新。
