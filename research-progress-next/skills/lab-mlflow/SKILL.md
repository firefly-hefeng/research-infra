---
name: lab-mlflow
description: 在实验室 101、47 上按当前成员和项目自动归档 MLflow 训练或评估，查验实验记录本。用于请求跟踪一次训练、核对运行或将项目入口持久接入团队 MLflow。
---

在成员自己的训练环境和实际运行节点操作。通过远端 Agent 工作时，经成员自己的 SSH 会话在目标节点运行以下命令。两机均使用 `/usr/local/bin/lab-mlflow` 核对团队归属并选择记录位置。

## 先确认实验会记到哪里

在项目目录执行 `lab-mlflow status`，或用 `--root 项目绝对路径`。读取 `project`、`member`、`automatic` 和 `experiment_exists`。程序以节点、规范化目录的最长匹配和进程的 Linux 身份核对已发布的归属。正式项目和已发现的团队项目均可直接跟踪。标为 `auto-…` 的是尚未归并正式卡的项目，`linux-…` 表示可核实账号、尚未匹配姓名。首次运行前实验可能尚未建立。

专属 Linux 登录已有实名项目归属且目录涉及多个项目时，可用 `--project ID`、`--member ID` 选择清册中已核实的对应项。共享登录或仅有 `linux-…` 技术编号的登录自动记入节点账号私有实验本。同一共享登录下的成员可以读取账号内的运行。需要关联到真实成员时，请负责人通过管理员核对身份与已有记录。

包装器在实际节点核对项目根、运行子目录、脚本或模块入口的团队访问权限。项目撤回共享、子目录改为私有或入口受限时，本地已有绑定和显式项目编号也会让位于当前权限。原命令继续执行一次，包装器会说明该次训练没有归入团队实验本。

## 跟踪一次运行

成员要求执行训练时，在已获准的训练命令前加包装器，使用同一个解释器与原参数。脚本和模块均支持。

```bash
lab-mlflow run -- train.py --seed 17
lab-mlflow run --root /path/to/project -- -m package.train --seed 17
```

把示例入口和参数换成实际值。先激活成员原训练环境，用 `python -c 'import sys, mlflow; print(sys.executable, sys.version.split()[0], mlflow.__version__)'` 核对解释器和 SDK。团队版 `mlflow==3.18.0` 要求 Python 3.10 或更高版本。训练子命令使用当前环境的 `python`。若平时用解释器绝对路径启动，直接执行 `/实际训练环境/bin/python /opt/lab-mlflow/scripts/lab_mlflow.py run -- train.py 原参数`。通过远端 Agent 操作时在训练节点完成这项检查。

101 和 47 为新项目和成员选用的短测试提供参考解释器 `/opt/lab-mlflow/runtime/bin/python`（Python 3.13.18、MLflow 3.18.0）。选用该环境后，可用 `/opt/lab-mlflow/runtime/bin/python /opt/lab-mlflow/scripts/lab_mlflow.py run -- train.py` 执行。已有项目继续使用自己的解释器和 SDK；安装统一 Skill 后可直接核对节点配置。

统一包的 `dependencies/lab-mlflow/scripts/` 包含 `lab_mlflow.py`、`tracking.py` 和 `team_access.py`。在已配置的节点可用原训练解释器执行包内的 `lab_mlflow.py`。它读取该节点的 `/etc/lab-mlflow.json` 与项目清册。归属、目录共享权限和成员均匹配时沿用团队跟踪服务；归属未确认、共享授权已撤回或清册暂不可用时，默认使用当前节点、当前 Linux 账号的私有 MLflow。状态的 `scope` 分别为 `team` 或 `private`。Python/SDK 不兼容、跟踪初始化或磁盘失败时，会说明未取得记录，原训练只执行一次并保留原程序退出状态。

**回查账号私有运行。** 运行开始时记下 Run ID 和执行节点。回到同一节点、同一 Linux 账号执行 `lab-mlflow verify RUN_ID`，也可用 `lab-mlflow verify RUN_ID --store private` 明确只查私有库。结果给出实际终态、已记参数、最新指标和产物清单。`lab-mlflow status --store private` 显示 SQLite 位置。管理员在每台节点的数据盘上为账号预置 `/data/services/lab-mlflow-private/<数字UID>/`，账号独占读写（0700），父目录由 root 管理（0711）。同一个共享 Linux 登录的人可以读取该账号下的记录。账号目录尚未预置或权限异常时，包装器提示未记录并继续原训练。成员可以记录获准的聚合产物，原始数据和大权重沿用项目保存规范。

团队服务在训练开始前无法建立记录时，包装器先尝试本节点的账号私有库。程序开始后按原任务的结果结束，记录服务中断时按实际 Run ID 复核。旧训练代码在 `notebook_run(project, member)` 中记录指标时会复用当前私有运行。

训练成功、失败或收到可处理的中断后，包装器按实际终态将实验本写入账号目录中的 `notebooks/RUN_ID.ipynb`。`lab-mlflow verify RUN_ID --store private --save` 可按本地 MLflow 当前记录重新导出并返回完整路径。私有运行没有团队成员和项目编号，中央实验本不会自动收录。后来确认归属后，在已授权工作区核对 `lab-mlflow status`。后续正式运行由团队项目记录，旧私有运行保留原节点、Run ID 和归档位置。需要分享历史结果时，由实际负责人确认来源、归属及可披露的产物范围。

`torchrun` 或 SLURM 保留原调度参数，各进程调用包装器，由全局主进程创建运行。沿用项目已有参数、autolog 和实际产生的指标。数据版本、划分和评价条件按真实来源填写。框架无法观察的自定义指标需要项目本身在计算处记录。聚合图表和许可的日志可作为产物，未观测的值留空。遵守项目对受限数据的权限要求。

**核对训练日志。** 保留原有标准输出、标准错误和退出状态。对自定义循环，在算出数值的同一步调用 `mlflow.log_metric("train_loss", float(loss), step=step)`；已有 MLflow 上下文时复用当前运行。比较训练日志与同一个 Run ID 的指标名、步号、数值。原始控制台日志沿用项目自己的保存和访问范围，上传时仅选已获准的产物。若启动命令使用 `tee`，在 Bash 中先设置 `set -o pipefail`，避免训练失败被误报为记录成功。

## 持久接入与核对

仅当成员明确要求以后照常启动也能记录时，才接入原训练入口。可用 `lab-mlflow bind` 保存项目选择并追加项目协作说明。使用现有代码评审和依赖管理流程。保留已有 MLflow 初始化和实验标签，避免重复创建运行。对于原本直接执行脚本或 Python 模块的入口，可以在现有 `if __name__ == "__main__":` 内、训练开始前调用：

```python
import runpy
runpy.run_path("/opt/lab-mlflow/scripts/lab_mlflow.py")["track_entrypoint"](__file__)
```

运行结束后记录 Run ID，并执行 `lab-mlflow verify RUN_ID` 核对项目、成员、指标以及管理端生成的 Jupyter 实验本。加 `--save` 可存到项目的 `.lab-mlflow/notebooks/`，共用检出可用 `--output-dir 个人可写目录`。若中央归档仍待发布，说明目前已记录的运行和待完成的实验本状态。验证优先用项目现有短测试或下一次已获准的训练。
