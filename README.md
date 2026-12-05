# 科研管理平台

从[科研工作台](https://rmp.wuwangwo.top/)进入。了解系统请从[平台总体设计与四个模块目录](docs/design/README.md)开始；成员工作须遵循[科研流程与 Skill 使用规范](docs/guides/research-workflow.md)，训练细则见[成员代码运行与计算资源管理规范](docs/guides/run-management.md)。查找历史方案、部署资料或维护协议可从[文档索引](docs/README.md)进入。

## 成员怎样提交数据和模型

1. **先查有没有。** 在数据与模型页面查可用版本、来源许可和实际位置。已有获准使用的版本就复用，避免再次下载。
2. **放到自己的 incoming 目录。** 管理员开通本人目录后，每次使用新的提交名，实际文件放进 `payload/`，旁边放一份 `README.md`：

   ```text
   /data/share/incoming/<用户名>/<提交名>/
   ├── README.md
   └── payload/
       └── 本次的数据或模型文件
   ```

   README 写清**名称、来源、用途、内容、使用限制**五项。来源写下载地址或产生方式，内容写格式和大致规模；模型补基座版本、项目及 Run ID。不清楚的写“未知”。可用已有上传工具、SFTP 或 rsync 传输；没有本人目录或没有权限时联系管理员。
3. **传完再交接。** 等全部传输和写入程序退出，在 README 末尾单独写一行“传输完成”，之后停止修改，将提交路径交给管理员。成员无需自己生成 JSON 清单或 SHA-256；由接收工具按协议生成和复核。
4. **核对入库结果。** 管理员核验说明、许可和文件，取得具体目标的发布授权后入库，再补资料卡并验证普通成员可读。分别核对受理任务、发布回执和资料卡验收状态；“传输完成”不等于入库成功。

新发布的数据集在 `/data/share/datasets/managed/<资源ID>/<版本>/payload/`，模型在 `/data/share/models/managed/<资源ID>/<版本>/payload/`，普通成员不直接写正式库。原有资源继续按资料卡中的真实位置使用；受限原件留在授权位置。完整步骤和示例见[资料增补指南](research-data-center-next/docs/incoming-guide.md)，管理员见[接收与发布协议](research-data-center-next/docs/agent-protocol.md)。

## 各阶段必须使用的 Skill

101、47 的成员账号采用与 `lab-mlflow` 相同的中央部署，完整包在 `/opt/research-workflow`，总入口和 10 个阶段均可直接调用。补装或修复本人入口可执行 `python3 /data/share/tools/research-workflow/install.py`；必要时重新打开 Agent 会话。完整步骤见[Skill 安装与使用](research-data-center-next/docs/skill-install.md)。

成员在对应工作节点使用[科研工作流总 Skill](skills/research-workflow/SKILL.md)，并保留实际检查证据。可以对 Agent 说：“使用 research-workflow，检查这个项目是否可以启动训练。”总入口按任务加载阶段 Skill，无需每次执行所有阶段。

| 工作节点 | 必须使用的阶段 |
| --- | --- |
| 新建、加入或交接项目 | `lab-project-init` |
| 文献整理与引用；准备或更换数据、模型 | `lab-literature`；`lab-resource-prepare` |
| 提交共享资料；管理员核验发布 | `lab-asset-submit`；`lab-asset-publish`（仅管理员） |
| 每次训练/评估前；接入训练入口；运行结束 | `lab-training-preflight`；`lab-training-run`（复用现有 `lab-mlflow`）；`lab-training-closeout` |
| 每周提交进展；每周及长训练前后检查代码和存储 | `lab-progress-report`；`lab-project-review` |

每位成员每周检查自己负责的活动项目，检查代码、checkpoint 保存上限、重复文件、缓存和备份；疑似重复先确认用途和恢复依赖，不能直接删除。报告保留证据、问题、责任人和复查日期。[完整强制使用条件](docs/guides/research-workflow.md) · [Skill 包、配置与校验方法](skills/README.md)。规范要求成员执行这些步骤；是否已在某台机器安装、定时运行或接入训练拦截，以实际部署验收为准。

## 当前系统部署与代码边界

| 成员入口 | 代码与运行职责 | 身份与证据 |
| --- | --- | --- |
| [数据与模型](https://rmp.wuwangwo.top/#data-platform) | [科研资源门户](research-data-center-next/README.md)读取资料目录、资产登记、共享存储观测及飞书台账。 | 资产或台账 ID、固定版本、来源许可与访问位置。 |
| [文献管理](https://rmp.wuwangwo.top/papers/) | [独立文献服务](paper-library-next/README.md)管理题录、原件、专题、初筛和全文精读。 | 论文 ID、原件哈希、引文页码与访问范围。 |
| [团队进度](https://rmp.wuwangwo.top/progress/#team) | [独立进度服务](research-progress-next/README.md)将飞书人工主表、盘点工作簿、成员报告及实验本关联。 | 归并项目 ID、成员、数据与模型版本、源文件和运行 ID。 |
| [计算资源](https://rmp.wuwangwo.top/#servers) | [资源门户与历史采样](docs/design/compute/README.md)提供机器与账号观察、周报和月报。 | 节点、物理 GPU、时间槽、挂载源及覆盖范围。 |

101 提供门户、飞书认证网关、文献和进度服务。101、47 是当前核查的训练节点；47 的团队 MLflow 本机入口转发到 101。双站独立存储属于[实验本目标设计](research-progress-next/docs/eln-design.md)。生产状态随服务变动，带日期的验收记录可用于回查当时的观测。

## 开发、使用和排查

| 工作 | 从这里开始 |
| --- | --- |
| 快速启动本地只读演示数据与三个业务应用 | [本地开发与停止方式](dev/README.md)；服务配置、测试和维护入口在各模块 README。 |
| 阅读全平台接口与授权范围 | [Agent 手册](research-data-center-next/docs/agent-guide.md)、[模块速查](research-data-center-next/docs/agent-modules.md)、[回环 MCP](research-data-center-next/docs/platform-mcp.md)。 |
| 核对项目分类、结果和训练记录 | [团队进度设计](docs/design/progress/README.md)、[进度总览与项目卡](docs/design/progress/taxonomy.md)、[实验本接入](research-progress-next/deploy/knowledge/mlflow.md)。 |
| 管理共享资产和重复权重 | [共享存储工作流](research-data-center-next/docs/storage-catalog-workflow.md)、[运行规范和实测案例](docs/guides/run-management.md)。 |
| 查证研究协作与评审职责 | [基础学术委员会](research-data-center-next/docs/research-council.md)、[科研基础设施联合评审](research-data-center-next/docs/research-infrastructure.md)。 |

## 文档怎样跟随系统更新

修改入口、对象 ID、读写边界或恢复流程时，同一变更应更新对应模块 README 和设计文档。项目分类以指定飞书主表为准。代码实现、生产实测和未来设计分别标注；实验和运维证据写入各模块的带日期记录。历史目录 `research-data-center/` 保留一期实现，现行门户代码位于 `research-data-center-next/`。研究原件、生产数据、凭据与完整成员路径留在获准访问的位置。
