# 科研管理平台

**2026-12-17 更新**　[文件夹与空间占用](https://rmp.wuwangwo.top/?storage=1#servers)已上线，支持按大小排序并逐层查看。飞书项目表和三张台账已恢复读取，自动回写保持关闭。[发布与验收记录](research-data-center-next/experiments/2026-12-17-release-review.md) · [台账同步说明](research-data-center-next/docs/asset-ledger-sync.md)

## 设计与成员指南

科研管理平台是实验室的基础设施。成员在服务器账号配置一次，以后只需告诉自己的 Agent 研究目的。Agent 通过 sounex-skill 取得公开数据、模型、Bench 与项目的摘要，按证据展开；在受支持的训练入口记录运行，并从项目卡回查实验本。

[基础设施总设计、职责边界与实施路线](docs/design/sounex-platform.md)

从[科研工作台](https://rmp.wuwangwo.top/)进入。了解系统请从[平台总体设计与四个模块目录](docs/design/README.md)开始；成员工作须遵循[科研流程与 Skill 使用规范](docs/guides/research-workflow.md)，训练细则见[成员代码运行与计算资源管理规范](docs/guides/run-management.md)。查找历史方案、部署资料或维护协议可从[文档索引](docs/README.md)进入。

## 使用平台

用本人账号登录 101 或 47，在服务器的 Agent 会话中输入下面这句话。个人电脑可以沿用已有的 SSH 连接。

> 配置 data/share/tools/sounex-skill

配置后可直接问「AD-S20 本周有哪些可核实的结果？可用哪些 Bench？」[成员指南](research-data-center-next/docs/skill-install.md)

数据、模型、基准分别放入 `/data/share/datasets/`、`/data/share/models/`、`/data/share/bench/`。各根目录 README 说明直接入库方式，Agent 根据来源、许可、固定版本和可核验的清单准备资产。已迁移的历史入口保留软链，特殊项留在原授权范围。

平台从已授权团队项目与实际运行整理项目上下文和电子实验本。成员在日报或周报页点击「自动撰写」生成可编辑草稿，核对后提交。站内文献按研究方向展示近作与全员精选。成员可查[飞书成员指南](https://wcn5kauqqbj1.feishu.cn/wiki/El84wB0wSij7UbkEUReczai0no0)、[统一 Skill](skills/sounex-skill/SKILL.md)、[成员运行与资源规范](docs/guides/run-management.md)。

## 当前系统部署与代码边界

| 成员入口 | 代码与运行职责 | 身份与证据 |
| --- | --- | --- |
| [数据、模型与 Bench](https://rmp.wuwangwo.top/#data-platform) | [科研资源门户](research-data-center-next/README.md)读取资料目录、资产登记、共享存储观测及飞书台账。 | 资产或台账 ID、固定版本、来源许可与访问位置。 |
| [文献管理](https://rmp.wuwangwo.top/papers/) | [独立文献服务](paper-library-next/README.md)管理题录、原件、专题、初筛和全文精读。 | 论文 ID、原件哈希、引文页码与访问范围。 |
| [团队进度](https://rmp.wuwangwo.top/progress/#team) | [独立进度服务](research-progress-next/README.md)将飞书人工主表、盘点工作簿、成员报告及实验本关联。 | 归并项目 ID、成员、数据与模型版本、源文件和运行 ID。 |
| [计算资源](https://rmp.wuwangwo.top/#servers) | [资源门户与历史采样](docs/design/compute/README.md)提供机器与账号观察、周报和月报。 | 节点、物理 GPU、时间槽、挂载源及覆盖范围。 |
| [文件夹与空间占用](https://rmp.wuwangwo.top/?storage=1#servers) | [存储文件树](research-data-center-next/docs/storage-tree.md)展示 101、47、共享盘和冷盘的三层目录，容量包含更深层文件。 | 核对统计时间和覆盖范围。受限目录只显示总量，冷盘只报对象大小。 |

101 提供门户、飞书认证网关、文献和进度服务。101、47 是当前核查的训练节点；47 的团队 MLflow 本机入口转发到 101。归属待确认的运行保存在执行节点的数据盘 UID 专区，成员可凭 Run ID 在原账号回查。团队实验库的双站独立部署属于[实验本目标设计](research-progress-next/docs/eln-design.md)。生产状态随服务变动，带日期的验收记录可用于回查当时的观测。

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
