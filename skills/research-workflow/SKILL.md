---
name: research-workflow
description: 按团队规范组织科研项目的初始化、资料准备、入库、训练、收尾、周报和代码自查。用于本科研管理平台的成员工作流，按当前阶段加载对应 Skill 并留下可核查回执。
---

# 科研工作流总入口

先运行 `python3 <本 Skill 目录>/scripts/bundle.py context`，读取输出中的 `policy` 和当前阶段文件。源码仓库读取规范原件；独立包读取附带的同版规范。读取 [执行约定](references/execution.md)，需要项目配置时使用 [配置模板](assets/project-config.example.json)。

只处理用户当前任务涉及的阶段。已有项目、授权、输入版本、Run ID 或检查记录能确定的信息直接复用，不重复提问。实际缺失且影响下一步的信息才询问。保留用户已做的变更，不因套用模板重写整个项目。

| 用户当前要做什么 | 读取哪个阶段 |
| --- | --- |
| 新建、加入或交接项目 | [lab-project-init](stages/lab-project-init/SKILL.md) |
| 论文入库、阅读或引用 | [lab-literature](stages/lab-literature/SKILL.md) |
| 选择、更换或准备数据和模型 | [lab-resource-prepare](stages/lab-resource-prepare/SKILL.md) |
| 成员提交共享资料 | [lab-asset-submit](stages/lab-asset-submit/SKILL.md) |
| 管理员接收并发布资料 | [lab-asset-publish](stages/lab-asset-publish/SKILL.md) |
| 开始训练、评估或批量特征任务 | [lab-training-preflight](stages/lab-training-preflight/SKILL.md) |
| 接入、修改或执行真实训练入口 | [lab-training-run](stages/lab-training-run/SKILL.md) |
| 成功、失败、抢占后的收尾或交接 | [lab-training-closeout](stages/lab-training-closeout/SKILL.md) |
| 周报、项目进展或结果交接 | [lab-progress-report](stages/lab-progress-report/SKILL.md) |
| 每周代码与存储检查 | [lab-project-review](stages/lab-project-review/SKILL.md) |

训练执行先核对当次 preflight，结束后进入 closeout；提交新共享产物才进入 asset-submit。阶段顺序服务于真实依赖，不机械要求每项任务先跑全部十个阶段。管理员阶段不因普通成员调用总入口而获得权限。

完成后按 [阶段报告模板](assets/stage-report.md) 留下证据、缺口和下一责任人；需要结构化记录时使用 [回执模板](assets/receipt.example.json)。只声明实际完成的工作。Skill 包中的配置、阶段状态和 receipt 不能充当权限凭证、技术强制拦截或定时任务已启用的证明。
