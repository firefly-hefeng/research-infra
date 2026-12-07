# 用 MLflow 记录和比较实验

从一次训练找到参数、指标曲线和产物，先确认它记在哪个 Tracking 服务，再用项目和成员编号定位。

## 在哪里看

- [团队电子实验记录本](/progress/#notebooks)按项目展示历史实验。打开项目或成员记录本，可以查该成员登记的 MLflow 运行、服务器输出和手记。选两项实验可并排读参数、指标及其评估条件。
- [公司 MLflow 中文工作台](/mlflow/)使用公司账号登录。在左侧选实验，再点一次运行查看参数、指标历史和产物。公司工作台与团队记录本各有独立的实验库，同名项目也需要分别核对 Run ID。
- 从成果盘点恢复的历史实验保留指标原文和来源。需要比较数字时，先核对数据版本、划分、指标单位和评估协议；已有日志曲线可在成员记录本中按步查看。

## 把新训练记进团队记录本

在 101 或 47 的项目目录中执行 `lab-mlflow status`，可查看这个目录匹配的项目、运行账号对应的成员和实验本链接。正式项目与已经自动发现的团队项目都能通过 `lab-mlflow run -- train.py 原有参数` 记录下一次获准的训练。新项目还未归并正式卡时使用稳定的 `auto-…` 编号。在多人共用账号或项目归属尚待确认时，先查看 `status` 返回的记录范围。具备 MLflow SDK 的训练进程可以先生成真实 Run ID，并记录参数、指标和产物。账号私有记录保存在本节点的 Linux 账号下；共用同一个 Linux 账号的操作人共享这部分访问权。团队实验本按项目可见性和已核实归属提供查询。

希望持续保留原启动方式时，告诉自己的 Agent **“请把这个训练入口持久接入 lab-mlflow。”** 它会按项目习惯接入并保留运行说明。可直接读取服务器的 `/opt/lab-mlflow/SKILL.md`。

开始前在实际训练环境用 `python -c 'import sys, mlflow; print(sys.executable, sys.version.split()[0], mlflow.__version__)'` 核对解释器。团队版 MLflow 3.18.0 需要 Python 3.10 或更高版本。原来用指定解释器执行脚本的项目，可用同一解释器执行 `/opt/lab-mlflow/scripts/lab_mlflow.py run --` 并接原脚本及参数。自定义指标在计算处记录；保留原控制台日志和退出码，按相同的 Run ID 核对指标名、步号与数值。

新项目或短测试如需现成环境，101 和 47 均提供 `/opt/lab-mlflow/runtime/bin/python`，内含 Python 3.13.18 和 MLflow 3.18.0。既有项目按原环境运行。

归属已核实的团队运行由启动器设置 `MLFLOW_TRACKING_URI`，地址为 `http://127.0.0.1:5050`。47 的本机端口通过受限连接通往 101。完成接入后照常训练，主进程会打印 Run ID，并写入项目的 `.lab-mlflow/notebooks/`；项目无法写入时使用个人状态目录。管理系统根据真实运行生成完整实验本，并将终态记录回存至该次运行的 `lab-eln/record.ipynb`。用 `lab-mlflow verify RUN_ID --save` 核对归档并取回完整版本。自定义训练循环须在产生数值的位置记录关键指标。

## 归属待确认时怎样回查

在启动训练的同一台服务器使用原 Linux 账号，运行 `lab-mlflow verify RUN_ID --store private --save`。返回结果列出参数、最新指标、产物和账号目录内的实验本路径。两台服务器各有独立的私有库，位置为节点数据盘的 `/data/services/lab-mlflow-private/<数字 UID>/`。管理员新增训练账号后，可在该节点用管理员权限运行发布源码中的 `python3 research-progress-next/deploy/install-lab-mlflow.py provision-private`。该命令为新 UID 准备目录并核对已有目录的权限。多人共用一个 Linux 登录名时，共用该账号的人也能读取这些记录。

训练脚本自行写出的结果、控制台日志和 checkpoint 由脚本的输出路径决定。需要账号私有时，将这些输出也定向到同一 UID 专区下的项目子目录。两台服务器会定期开放 `/data/users` 工作区的读取权限。

账号私有库不参与中央索引。后来绑定项目不会补发先前的运行。如需发布历史结果，由成员和项目负责人先核对项目、成员、原始 Run ID 及允许分享的指标和材料，再由管理员按历史实验补录流程登记。补录获得独立的团队 Run ID，应保留与原私有 Run ID 的对应关系。[历史实验补录入口](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/examples/depalign_backfill.py)

## 已确认归属的团队接入

成员训练统一从服务器的 `lab-mlflow run --` 进入，启动器会核对本次记录范围并设置 Tracking 地址。在成员记录本的「接入训练」中可以取得 `tracking.py`。将下面的上下文放入训练循环，便可给启动器创建的同一次运行补充参数、指标和产物。

把下载的 `tracking.py` 放在训练脚本旁，确保训练环境能够导入 MLflow。`project_id`、`member_id`、`evaluate()` 等变量和函数来自你的训练程序。

```python
import mlflow
from tracking import notebook_run

with notebook_run(project_id, member_id, name=run_name,
                  data_version=data_version, data_split=split_name,
                  evaluation_protocol=protocol):
    mlflow.log_params(training_params)
    for step in range(epochs):
        train_one_epoch()
        mlflow.log_metric("validation_loss", evaluate(), step=step)
    mlflow.log_artifact(summary_path)
    print(mlflow.active_run().info.run_id)
```

训练结束后，在原成员记录本刷新。按 Run ID 核对运行、参数、最后一步指标和产物文件名。团队使用 `research/<项目编号>/<成员ID>` 归档。公司工作台的本机服务端口是 5000，团队记录本使用 5050。

## 服务器上的 MLflow skill

服务器安装的 MLflow 3.18.0 随包提供下列 10 个 Assistant skill。在 101 上可用以下命令查看实际清单和每个 skill 的文件位置，再打开对应目录中的 `SKILL.md` 阅读完整用法。

```bash
/opt/rmp-notebook-mlflow/venv/bin/mlflow skills list
/opt/rmp-notebook-mlflow/venv/bin/mlflow skills view mlflow-onboarding
```

- 首次接入训练用 `mlflow-onboarding`。查版本对应的 SDK、接口或集成示例用 `mlflow-docs`。
- 处理 Agent 实验时，`mlflow-agent` 可帮助选择工作流程。添加调用链记录用 `mlflow-trace-instrumentation`，定位具体请求用 `mlflow-trace-retrieval`，分析失败或延迟用 `mlflow-trace-analysis`。
- 汇总调用数、延迟和 token 用量用 `mlflow-trace-metrics`。设计评测用 `mlflow-evaluation`，根据回归样例改进 Agent 用 `mlflow-agent-improvement`。
- 对接 AWS SageMaker 托管的 MLflow 用 `mlflow-sagemaker`。

## 维护与原文

团队的 [Agent 模块手册](/docs/agent-modules.md) 列出训练接入、日志取证和 Jupyter 分册下载的步骤。[统一接入手册](/docs/agent-guide.md) 说明如何访问平台，[维护说明](/docs/agent-maintenance.md) 列出备份责任和核对方式。

101 上的 `/opt/rmp-notebook-mlflow/OPERATIONS.md` 记录团队服务的健康检查、备份和恢复步骤。`/opt/rmp-mlflow/DEPLOYMENT.txt` 记录公司服务的版本、部署布局和本机连接方式。排查时先核对服务，再核对项目、成员与 Run ID。

[MLflow Tracking 官方文档](https://mlflow.org/docs/latest/ml/tracking/) · [SwanLab 实验记录与对比](https://docs.swanlab.cn/guide_cloud/general/what-is-swanlab.html)
