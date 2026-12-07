# 2026-12-07 成员指南历史版本

此处保存上一版生产安装页正文供维护追溯。现行成员入口见[配置 sounex-skill](../skill-install.md)。下方含有旧名称和旧命令。归档原文 SHA-256 为 `7040604c629515a68230620088ecb785b0df08d56ef75eec798e8d5ca22d7b96`。

---

# Sonics Skill：安装与使用

Sonics Skill 是团队统一科研入口，技术名称为 `sonics-skill`。查询资源、论文和进展沿用现有平台接口；训练时自动匹配实际机器上的 `lab-mlflow`。

## 服务器上使用

直接对服务器 Agent 说：

> 使用 Sonics Skill，识别当前机器，检查本项目的训练代码并接入实验记录。

补装或修复本人入口，用自己的账号执行：

```sh
python3 /data/share/tools/sonics-skill/install.py
```

完整包位于 `/data/share/tools/sonics-skill/current/`。成员的 `~/.codex/skills`、`~/.agents/skills`、`~/.claude/skills` 各有总入口和十个阶段。无需 sudo 或模型密钥；旧会话未刷新时重新打开会话。同名个人 Skill 不覆盖，旧发行保留。

## 上传数据集与模型

对 Agent 说：“使用 Sonics Skill，把我指定目录中的公开数据集／模型上传到共享库，核对已有版本并补齐资料卡。”它通过 `lab-asset-submit` 执行，数据集放在 `/data/share/datasets/<资源ID>/`，模型放在 `/data/share/models/<资源ID>/`。Data sheet／资料卡记录实际固定版本的路径；已有受限目录保持原权限。

用户提供来源、用途、版本和许可依据，Agent 整理 README、平台短清单与逐文件清单，在隐藏暂存区完成上传和核验，之后发布新版本并回查目录。不能覆盖旧版本，不默认移动原件；许可未知时先补信息。

```sh
python3 /data/share/tools/sonics-skill/current/scripts/asset_check.py \
  --kind dataset --root /实际暂存目录
```

模型将 `dataset` 改为 `model`。此命令只核对元数据、文件集和大小，不能代替许可、完整摘要、模型加载或发布验收。[完整上传规范与模板入口](https://github.com/firefly-hefeng/research-infra/blob/main/skills/sonics-skill/references/upload-standard.md)；服务器上直接读 `current/references/upload-standard.md`。

## 定期检查训练代码

对 Agent 说：“使用 Sonics Skill 检查本项目训练代码，列出重复脚本、备份、过长模块和保存策略问题，先给检查结果。”长训练前、相关变更后、交接和恢复前应检查；活跃项目每周至少复查一次。结论附到已有项目记录，不要求重复填表。

```sh
python3 /data/share/tools/sonics-skill/current/scripts/code_audit.py --root /实际项目目录
```

工具只读 Python／shell 源码和元数据，不执行代码、不读取大权重、不删除文件。默认跳过数据、环境、缓存、私有与输出目录，不跟随软链接；报告包含预算、排除和未读范围。重复代码、长函数及循环内加载均是待复查线索，Agent 需结合原环境测试和真实入口判断。[完整训练代码规范](https://github.com/firefly-hefeng/research-infra/blob/main/skills/sonics-skill/references/training-code-standard.md)；服务器上直接读 `current/references/training-code-standard.md`。

## 自动匹配 machine skill

machine skill 指实际训练节点维护的 lab-mlflow。识别命令只查询状态，不绑定项目、不改代码、不启动训练：

```sh
python3 /data/share/tools/sonics-skill/current/scripts/machine.py --project-root /实际项目目录
```

程序核对主机名、本机 `/etc/lab-mlflow.json` 和系统安装，再调用只读的 `lab-mlflow status`。返回节点、所选 Skill 路径、项目/成员身份与实验本链接。47 保留原有 Tracking 转发。

| 状态 | 含义 |
| --- | --- |
| `matched` | 机器匹配成功，继续核对 project_status |
| `project_status.state=verified` | 项目与成员可核对，不代表训练完成 |
| `needs_information` / `unavailable` | 项目归属或服务查询有缺口 |
| `remote_required` | 当前是个人电脑，须通过自己的 SSH 在训练节点执行 |
| `unknown_machine` / `blocked` | 主机未登记、配置冲突或安装缺失，不能猜节点 |

共用账号的已确认身份可传 `--member 实际成员ID`，项目歧义可传 `--project 实际项目ID`，仍须通过现有权限核验。新增机器由维护者更新包内 `references/machines.json` 后重新发行。

## 实验记录与训练代码

1. 核对实际解释器、启动命令、数据版本和 checkpoint 预算。加 `--entry train.py` 可记录小型代码入口 SHA-256、Git 修订及未提交修改状态；这不代表代码正确，也不哈希大权重。
2. 获准训练时按返回的本机 Skill 使用 lab-mlflow 包装器，保留原参数、分布式语义和退出状态。可观察的参数与指标自动归档，自定义指标在真实计算处记录。
3. 要求以后按原命令启动也能记录时，再持久接入训练入口、依赖和项目 AGENTS，沿用已有 Git 与评审流程。单次查询不改造代码。
4. 结束后以真实 Run ID 执行 `lab-mlflow verify RUN_ID`，核对指标和管理端实验本；需要本地副本可加 `--save`。区分训练完成、运行已记录、实验本已发布。缺失指标不补造，追踪失败不重跑长训练。

安装不启动训练、定时 Agent 或清理任务。项目配置与报告留在项目目录，共享包由维护者更新。十个阶段按当前任务选择，查询和入库遵循当前部署的同版规范及目录 README。

## 个人电脑配置

从已验证服务器的 `/data/share/tools/sonics-skill/` 下载 `configure.py` 和 `install.py` 到同一文件夹：

```sh
python3 configure.py --host 自己已配置的SSH别名
```

其他客户端用 `--client generic` 获取 MCP 参数。使用自己的 SSH 身份和既有主机密钥；机器匹配与训练仍在服务器执行。既有 `sounex` MCP 名称保留兼容。

[源码与维护](https://github.com/firefly-hefeng/research-infra/tree/main/skills) · [成员运行规范](https://rmp.wuwangwo.top/#documents/sounex-run-policy)
