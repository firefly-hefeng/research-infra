---
name: lab-mlflow
description: 在实验室 101、47 上按当前成员和项目自动归档 MLflow 训练或评估，查验实验记录本。用于请求跟踪一次训练、核对运行或将项目入口持久接入团队 MLflow。
---

在成员自己的训练环境和实际运行节点操作。通过远端 Agent 工作时，经成员自己的 SSH 会话在目标节点运行以下命令。两机的 `/usr/local/bin/lab-mlflow` 均指向团队 Tracking 服务。

## 先确认实验会记到哪里

在项目目录执行 `lab-mlflow status`，或用 `--root 项目绝对路径`。读取 `project`、`member`、`automatic` 和 `experiment_exists`。程序以节点、规范化目录的最长匹配和进程的 Linux 身份核对已发布的归属。正式项目和已发现的团队项目均可直接跟踪。标为 `auto-…` 的是尚未归并正式卡的项目，`linux-…` 表示可核实账号、尚未匹配姓名。首次运行前实验可能尚未建立。

若目录涉及多个项目或共享账号，根据成员已经确认的真实身份显式传入 `--project ID`、`--member ID`，或在本次作业环境设置 `LAB_MLFLOW_MEMBER`。归属依据不足时转述具体缺口。查询项目或准备建议时保持成员检出原样。

## 跟踪一次运行

成员要求执行训练时，在已获准的训练命令前加包装器，使用同一个解释器与原参数。脚本和模块均支持。

```bash
lab-mlflow run -- train.py --seed 17
lab-mlflow run --root /path/to/project -- -m package.train --seed 17
```

这里的路径、入口和参数换成项目实际值。在原训练环境检查 `import mlflow`。团队当前兼容 `mlflow==3.18.0`。如需修改项目依赖或持久改造训练入口，先确认成员要求了该项接入。目录或成员归属无法确认、SDK 或 Tracking 不可用时，包装器提示原因并让原训练执行一次。报告运行的真实退出状态及记录缺口，避免重跑长任务。

`torchrun` 或 SLURM 保留原调度参数，各进程调用包装器，由全局主进程创建运行。沿用项目已有参数、autolog 和实际产生的指标。数据版本、划分和评价条件按真实来源填写。框架无法观察的自定义指标需要项目本身在计算处记录。聚合图表和许可的日志可作为产物，未观测的值留空。遵守项目对受限数据的权限要求。

## 持久接入与核对

仅当成员明确要求以后照常启动也能记录时，才接入原训练入口。可用 `lab-mlflow bind` 保存项目选择并追加项目协作说明。使用现有代码评审和依赖管理流程。保留已有 MLflow 初始化和实验标签，避免重复创建运行。对于原本直接执行脚本或 Python 模块的入口，可以在现有 `if __name__ == "__main__":` 内、训练开始前调用：

```python
import runpy
runpy.run_path("/opt/lab-mlflow/scripts/lab_mlflow.py")["track_entrypoint"](__file__)
```

运行结束后记录 Run ID，并执行 `lab-mlflow verify RUN_ID` 核对项目、成员、指标以及管理端生成的 Jupyter 实验本。加 `--save` 可存到项目的 `.lab-mlflow/notebooks/`，共用检出可用 `--output-dir 个人可写目录`。若中央归档仍待发布，说明目前已记录的运行和待完成的实验本状态。验证优先用项目现有短测试或下一次已获准的训练。
