---
name: lab-mlflow
description: 为实验室 101、47 服务器的项目持久接入团队 MLflow 和电子实验记录本。用户说“接入 lab-mlflow skill”“接入 mlflow skill”，或在已绑定项目中新增训练、评估、调参和分布式训练入口时使用。
---

在成员当前使用的训练环境与项目目录工作。公开入口为 `/usr/local/bin/lab-mlflow`，101、47 的配置、项目目录清册和团队追踪地址由维护者提供。

1. 在实际训练项目根目录运行 `lab-mlflow status`。调用 `lab-mlflow bind` 建立项目关联。它按当前服务器、最长匹配目录、实际 Linux 账号及团队成员表核对。若显示多个选项，只核对缺失的项目或成员后用 `--project ID` 或 `--member ID` 重试。在多人共用账号时显式区分实际成员。若项目尚未登记，说明需在管理系统建立项目和成员归属；保留现有训练。已绑定的项目可重复检查。
2. 找到成员日常执行的训练命令（脚本、作业提交文件或包入口），实际接好该入口。在该项目自己的 Python 环境检查 `import mlflow`；缺库时按项目原有依赖管理加入与团队兼容的 `mlflow==3.18.0`。典型接法为 `python /opt/lab-mlflow/scripts/lab_mlflow.py run -- train.py 原有参数`，模块入口可用 `-- -m 包.模块`。从子目录或调度器启动时指定 `--root 项目绝对路径`。torchrun/SLURM 把包装器放在各进程的 Python 入口，保留调度参数，框架仅由全局主进程创建运行。已有原生 MLflow 初始化时合并到同一运行。沿用原有训练解释器、依赖和退出状态。
   如果成员平时直接执行 `python train.py` 或 `python -m 包.训练`，为保留这条命令，在该入口的 `if __name__ == "__main__":` 内、初始化和训练之前调用以下接入钩子。它在同一进程编号下只接入一次，并保留原解释器、模块语义和参数。

   ```python
   import runpy
   runpy.run_path("/opt/lab-mlflow/scripts/lab_mlflow.py")["track_entrypoint"](__file__)
   ```

3. 审查真实训练代码。在原训练循环或框架回调里记录有科学意义的指标、步数、验证集结果，保留已有 autolog。用 `mlflow.log_params` 记录实际超参数，用 `research.data_version`、`research.data_split`、`research.evaluation_protocol` 等标签说明数据和评价条件；如已知，补 `research.hypothesis`、`research.conclusion` 和指标单位/优化方向。以项目许可的聚合图表、模型说明及日志为产物。不要将凭据、患者级样本或大型权重默认上传。分布式自定义指标和产物只在全局主进程写入。没有测到的字段留空。
   对可以描述的真实数据输入，按实际训练框架用 `mlflow.log_input(dataset, context="training")` 登记来源、版本或摘要；验证集与测试集分别注明用途。已有 MLflow 模型或输出记录时沿用其 ID 和关联。只掌握数据清单或版本时记录这些可核对的信息。
4. 在项目已有的 Agent 协作说明（通常是 `AGENTS.md`）中追加本项目的实际启动方式和约定，保留原文。后续新增训练与评估沿用同一接法。使用 Git 的项目将训练入口、依赖声明、`.research-notebook.json` 和协作说明纳入原有代码评审流程，使新检出也能沿用约定。若项目未用 Git 管理实验本，将自动生成的 `.lab-mlflow/notebooks/` 加入项目的忽略规则，以免运行产物干扰代码变更记录。无训练入口时先绑定并保存约定，报告“已绑定，等待首次训练”。
5. 优先用项目已有的短测试或下一次获准的真实训练验证。用 `lab-mlflow verify RUN_ID` 核对项目、成员、指标及实验本；加 `--save` 在项目的 `.lab-mlflow/notebooks/` 中保存该运行的 Jupyter 本，共用检出可指定个人可写的 `--output-dir`。共用 Linux 账号时，在实际作业的启动环境设置对应的 `LAB_MLFLOW_MEMBER`，以便下次仍归档到实际成员。返回 Run ID 与成员实验本链接。连接故障不要重跑长训练；区分已绑定、已记录运行和管理端已生成实验本三种状态。
