---
name: lab-mlflow
description: 在实验室 101、47 上按当前成员和项目自动归档 MLflow 训练或评估，查验实验记录本。用于请求跟踪一次训练、核对运行或将项目入口持久接入团队 MLflow。
---

在成员自己的训练环境和实际运行节点操作。通过远端 Agent 工作时，经成员自己的 SSH 会话在目标节点运行以下命令。两机的 `/usr/local/bin/lab-mlflow` 均指向团队 Tracking 服务。

## 先确认实验会记到哪里

在项目目录执行 `lab-mlflow status`，或用 `--root 项目绝对路径`。读取 `project`、`member`、`automatic` 和 `experiment_exists`。程序以节点、规范化目录的最长匹配和进程的 Linux 身份核对已发布的归属。正式项目和已发现的团队项目均可直接跟踪。标为 `auto-…` 的是尚未归并正式卡的项目，`linux-…` 表示可核实账号、尚未匹配姓名。首次运行前实验可能尚未建立。

若目录涉及多个项目或共享账号，根据成员已经确认的真实身份显式传入 `--project ID`、`--member ID`，或在本次作业环境设置 `LAB_MLFLOW_MEMBER`。归属依据不足时转述具体缺口。查询项目或准备建议时保持成员检出原样。

包装器在实际节点核对项目根、运行子目录、脚本或模块入口的团队访问权限。项目撤回共享、子目录改为私有或入口受限时，本地已有绑定和显式项目编号也会让位于当前权限。原命令继续执行一次，包装器会说明该次训练没有归入团队实验本。

## 跟踪一次运行

成员要求执行训练时，在已获准的训练命令前加包装器，使用同一个解释器与原参数。脚本和模块均支持。

```bash
lab-mlflow run -- train.py --seed 17
lab-mlflow run --root /path/to/project -- -m package.train --seed 17
```

把示例入口和参数换成实际值。先激活成员原训练环境，用 `python -c 'import sys, mlflow; print(sys.executable, sys.version.split()[0], mlflow.__version__)'` 核对解释器和 SDK。团队版 `mlflow==3.18.0` 要求 Python 3.10 或更高版本。训练子命令使用当前环境的 `python`。若平时用解释器绝对路径启动，直接执行 `/实际训练环境/bin/python /opt/lab-mlflow/scripts/lab_mlflow.py run -- train.py 原参数`。通过远端 Agent 操作时在训练节点完成这项检查。

101 和 47 为新项目和成员选用的短测试提供参考解释器 `/opt/lab-mlflow/runtime/bin/python`（Python 3.13.18、MLflow 3.18.0）。选用该环境后，可用 `/opt/lab-mlflow/runtime/bin/python /opt/lab-mlflow/scripts/lab_mlflow.py run -- train.py` 执行。已有项目继续使用自己的解释器和 SDK；安装统一 Skill 后可直接核对节点配置。

统一包的 `dependencies/lab-mlflow/scripts/` 包含 `lab_mlflow.py`、`tracking.py` 和 `team_access.py`。在已配置过的节点可以用原训练解释器执行包内的 `lab_mlflow.py`。它读取该节点的 `/etc/lab-mlflow.json`、项目清册和本机 Tracking 连接。归属无法确认、SDK 或跟踪服务不可用时，原命令将执行一次，并打印本次记录的缺口。报告原程序的退出码。成员要求接入时才改项目依赖或持久改造入口。

`torchrun` 或 SLURM 保留原调度参数，各进程调用包装器，由全局主进程创建运行。沿用项目已有参数、autolog 和实际产生的指标。数据版本、划分和评价条件按真实来源填写。框架无法观察的自定义指标需要项目本身在计算处记录。聚合图表和许可的日志可作为产物，未观测的值留空。遵守项目对受限数据的权限要求。

**核对训练日志。** 保留原有标准输出、标准错误和退出状态。对自定义循环，在算出数值的同一步调用 `mlflow.log_metric("train_loss", float(loss), step=step)`；已有 MLflow 上下文时复用当前运行。比较训练日志与同一个 Run ID 的指标名、步号、数值。原始控制台日志沿用项目自己的保存和访问范围，上传时仅选已获准的产物。若启动命令使用 `tee`，在 Bash 中先设置 `set -o pipefail`，避免训练失败被误报为记录成功。

## 持久接入与核对

仅当成员明确要求以后照常启动也能记录时，才接入原训练入口。可用 `lab-mlflow bind` 保存项目选择并追加项目协作说明。使用现有代码评审和依赖管理流程。保留已有 MLflow 初始化和实验标签，避免重复创建运行。对于原本直接执行脚本或 Python 模块的入口，可以在现有 `if __name__ == "__main__":` 内、训练开始前调用：

```python
import runpy
runpy.run_path("/opt/lab-mlflow/scripts/lab_mlflow.py")["track_entrypoint"](__file__)
```

运行结束后记录 Run ID，并执行 `lab-mlflow verify RUN_ID` 核对项目、成员、指标以及管理端生成的 Jupyter 实验本。加 `--save` 可存到项目的 `.lab-mlflow/notebooks/`，共用检出可用 `--output-dir 个人可写目录`。若中央归档仍待发布，说明目前已记录的运行和待完成的实验本状态。验证优先用项目现有短测试或下一次已获准的训练。
