# 用 MLflow 记录和比较实验

从一次训练找到参数、指标曲线和产物，先确认它记在哪个 Tracking 服务，再用项目和成员编号定位。

## 在哪里看

- [团队电子实验记录本](/progress/#notebooks)按项目展示历史实验。打开项目或成员记录本，可以查该成员登记的 MLflow 运行、服务器输出和手记。选两项实验可并排读参数、指标及其评估条件。
- [公司 MLflow 中文工作台](/mlflow/)使用公司账号登录。在左侧选实验，再点一次运行查看参数、指标历史和产物。公司工作台与团队记录本各有独立的实验库，同名项目也需要分别核对 Run ID。
- 从成果盘点恢复的历史实验保留指标原文和来源。需要比较数字时，先核对数据版本、划分、指标单位和评估协议；已有日志曲线可在成员记录本中按步查看。

## 把新训练记进团队记录本

在 101 或 47 的项目目录中执行 `lab-mlflow status`，可查看这个目录匹配的项目、运行账号对应的成员和实验本链接。正式项目与已经自动发现的团队项目都能通过 `lab-mlflow run -- train.py 原有参数` 记录下一次获准的训练。新项目还未归并正式卡时使用稳定的 `auto-…` 编号。多人共用账号或同一目录对应多个项目时，按实际归属选择。归属无法核对时会提示缺口，原训练继续执行一次。

希望持续保留原启动方式时，告诉自己的 Agent **“请把这个训练入口持久接入 lab-mlflow。”** 它会按项目习惯接入并保留运行说明。可直接读取服务器的 `/opt/lab-mlflow/SKILL.md`。

开始前在实际训练环境用 `python -c 'import sys, mlflow; print(sys.executable, sys.version.split()[0], mlflow.__version__)'` 核对解释器。团队版 MLflow 3.18.0 需要 Python 3.10 或更高版本。原来用指定解释器执行脚本的项目，可用同一解释器执行 `/opt/lab-mlflow/scripts/lab_mlflow.py run --` 并接原脚本及参数。自定义指标在计算处记录；保留原控制台日志和退出码，按相同的 Run ID 核对指标名、步号与数值。

新项目或短测试如需现成环境，101 和 47 均提供 `/opt/lab-mlflow/runtime/bin/python`，内含 Python 3.13.18 和 MLflow 3.18.0。既有项目按原环境运行。

两台机器的团队 Tracking 地址都是 `http://127.0.0.1:5050`。47 的本机端口通过受限连接通往 101。完成接入后照常训练，主进程会打印 Run ID，并写入项目的 `.lab-mlflow/notebooks/`；项目无法写入时使用个人状态目录。管理系统根据真实运行生成完整实验本，并将终态记录回存至该次运行的 `lab-eln/record.ipynb`。用 `lab-mlflow verify RUN_ID --save` 核对归档并取回完整版本。自定义训练循环须在产生数值的位置记录关键指标。

打开自己的成员记录本，进入「接入训练」，可下载 `tracking.py`，并复制已填入项目和成员编号的启动命令。101 服务器上的训练使用下面的地址。训练在其他节点时，将环境变量设为该节点能够访问的团队 Tracking 地址或 SSH 转发地址。

```bash
export MLFLOW_TRACKING_URI=http://127.0.0.1:5050
```

把下载的 `tracking.py` 放在训练脚本旁，在训练环境安装 `mlflow==3.18.0`。需要记录自定义指标时，可以将下面的代码嵌入训练循环。`project_id`、`member_id`、`evaluate()` 等变量和函数来自你的训练程序。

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
