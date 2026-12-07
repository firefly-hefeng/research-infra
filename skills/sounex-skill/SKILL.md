---
name: sounex-skill
description: 配置成员电脑或服务器上的 Sounex 科研平台连接，查询数据、模型、Bench、团队项目、报告与文献，按规范上传共享资源，并在 101、47 接入训练记录。
---

# Sounex Skill

成员请求：

> 配置 data/share/tools/sounex-skill

在实际启动个人 Agent 的电脑执行[成员接入](references/connect.md)。这里的路径是实验室共享盘 `/data/share/tools/sounex-skill`。采用成员已授权的连接，安装并核验 `sounex-skill`，再通过 `platform_overview` 读回实时库藏。

查询资料、进展或论文时，按 [平台查询与资料流程](references/platform.md) 处理。保持现有 MCP 连接和来源权限；这些查询不需要改训练代码。

Codex 配置时将科研指引写入成员设备的全局 `AGENTS.md`，并在选定项目的规则文件维护项目段。新项目会话会继承全局指引。研究起步时使用[新项目与交接](stages/lab-project-init/SKILL.md)；规则范围和安装结果见[成员和项目规则](references/connect.md#成员和项目规则)。起草日报、周报时由成员在提交页点击「自动撰写」，核对草稿后另行提交。查阅已归档报告见[报告流程](stages/lab-progress-report/SKILL.md)。

## 上传数据、模型与检查代码

- 上传公开数据集或模型：使用 [lab-asset-submit](stages/lab-asset-submit/SKILL.md)，读取 [上传规范](references/upload-standard.md)。核对 Data sheet／资料卡的实际目录、许可与已有版本，准备人读说明和现有平台清单，核验后发布到 datasets 或 models。
- 训练前、活跃项目每周检查或交接：使用 [lab-project-review](stages/lab-project-review/SKILL.md)，读取 [训练代码规范](references/training-code-standard.md)。`scripts/code_audit.py` 只读扫描小型源码和文件元数据，输出复查线索；不哈希大权重、不执行代码、不删除文件。

## 自动匹配当前机器

涉及训练、评估、实验记录或训练代码时，在**实际执行节点**运行：

```sh
python3 <本 Skill 目录>/scripts/machine.py --project-root /实际项目目录
```

它核对主机名、本机 `/etc/lab-mlflow.json` 和已安装的训练 Skill，调用只读的 `lab-mlflow status` 确认项目和成员。优先读取返回的 `lab_mlflow.skill`，使用返回的本机入口；不要用包内副本覆盖正在使用的服务。个人电脑返回 `remote_required` 时，通过成员已有的 SSH 连接在目标节点执行。机器未知、配置冲突或归属不清时只补该项信息，不猜节点、成员或 Run ID。

已确认的共用账号身份可传 `--member 实际成员ID`；多个项目歧义可传 `--project 实际项目ID`。这些参数交给现有 lab-mlflow 核验，不授予访问权限。

本机 `lab-mlflow status` 已自动匹配项目和成员时，可直接按训练说明追踪运行。成员明确要求保存项目选择时才使用 `lab-mlflow bind`。它写入 `.research-notebook.json` 并在当前项目追加 MLflow 实验记录说明。日常科研规则由上面的成员和项目规则工具维护。

## 训练、代码与实验记录

1. 按 `scripts/bundle.py context` 返回的阶段位置读取训练前检查和训练运行说明，核对原解释器、入口、代码版本、输入与 checkpoint 预算。可加 `--entry 相对入口.py` 获取小型入口摘要及 Git 状态；该检查只记录事实，不判断算法正确性。
2. 获准执行训练时，使用匹配到的 lab-mlflow 包装器，保留原解释器、参数、分布式启动方式和退出状态。框架能观察的参数与指标自动归档；自定义指标在实际计算处记录。已有 MLflow 初始化合并到同一个运行。
3. 用户要求持久接入或修改训练代码时，检查真实入口与保存逻辑，按本机 lab-mlflow 的接法修改，保留项目现有 AGENTS、依赖和 Git 评审流程。仅查询状态或追踪一次运行不改造整个项目。
4. 结束后以真实 Run ID 执行本机 `lab-mlflow verify`，核对运行和管理端实验本；需要本地副本时用 `--save`。区分训练完成、运行已记录、管理端实验本已发布。追踪失败不重跑长训练，不补造指标。

其他阶段按 [平台流程](references/platform.md) 与 `bundle.py context` 按需加载。直接调用训练阶段时也先执行机器匹配。项目配置和报告留在项目可写目录；共享 Skill 包由维护者更新。
