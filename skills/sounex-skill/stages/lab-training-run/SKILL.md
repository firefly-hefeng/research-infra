---
name: lab-training-run
description: 将团队规范和现有 lab-mlflow 接到成员真实训练或评估入口，保留框架语义、成员身份和运行证据；用于首次接入、入口变更及获准运行。
---

# 训练接入与运行

按 [执行约定](../../references/execution.md) 定位规范。核对本次 lab-training-preflight；有必需缺口时先处理。通过 context 的 `lab_mlflow` 读取现有 Skill，按其真实接入流程执行，不另写训练追踪框架。

1. 核对目标服务器的 lab-mlflow、实际记录进程使用的 Python 和 MLflow SDK，读取 status 的实际归属。归属未确认时一律按账号私有记录，确认项目和成员归属后方可发布到团队。解压的 Skill 或脚本副本不等于服务器安装完成；未配置时报告缺口，不修改系统安装或假造 Run ID。
2. 找到成员日常实际运行的脚本、模块、torchrun/SLURM 入口；保留原解释器、启动参数、训练语义和退出状态。按现有 Skill 的包装器或 track_entrypoint 钩子接入，已有原生 MLflow 合并同一次运行。
3. 保留训练框架的分布式协议；共享指标/产物由全局主进程记录，必要分片由相应 rank 保存。记录真实超参数、数据修订、划分、评价协议与指标步数。大型权重默认记录清单与位置，不重复上传。
4. 依原 Skill 更新项目实际启动说明、依赖和必要的协作约定；仅修改授权的入口，不覆盖已有 AGENTS。核对当前入口确实使用保存上限与输出策略，不能只把要求写在文档里。
5. 用已有短检查或当前已获准的运行验证；`lab-mlflow verify RUN_ID` 核对成员、项目、指标及实验本，需要时按原约定 --save。连接失败不重跑长训练，区分“已绑定”“已记录运行”“已生成实验本”。

输出：真实代码差异、入口及验证结果、Run ID/追踪站点、已知缺口；运行结束或失败转 lab-training-closeout。报告接入成功必须有实际证据，不能仅凭 import 或 status 推断整个追踪链路已通过。

训练、评估或代码接入阶段先在实际节点执行 `python3 <包目录>/scripts/machine.py --project-root <实际项目目录>`，读取匹配到的本机 lab-mlflow Skill；配置冲突不猜测节点。
