# 科研管理平台

从[科研工作台](https://rmp.wuwangwo.top/)进入。使用平台请查[现行设计总览和四个中心分册](docs/design/README.md)；运行训练前请读[成员代码运行与计算资源管理规范](docs/design/run-management.md)。查找历史方案、部署资料或维护协议可从[文档索引](docs/README.md)进入。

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
| 核对项目分类、结果和训练记录 | [项目卡维护](research-progress-next/docs/project-card-agent.md)、[模块协作设计](research-progress-next/docs/three-agent-design.md)、[实验本接入](research-progress-next/deploy/knowledge/mlflow.md)。 |
| 管理共享资产和重复权重 | [共享存储工作流](research-data-center-next/docs/storage-catalog-workflow.md)、[运行规范和实测案例](docs/design/run-management.md)。 |
| 查证研究协作与评审职责 | [基础学术委员会](research-data-center-next/docs/research-council.md)、[科研基础设施联合评审](research-data-center-next/docs/research-infrastructure.md)。 |

## 文档怎样跟随系统更新

修改入口、对象 ID、读写边界或恢复流程时，同一变更应更新对应模块 README 和设计分册。项目分类以指定飞书主表为准。代码实现、生产实测和未来设计分别标注；实验和运维证据写入各模块的带日期记录。历史目录 `research-data-center/` 保留一期实现，现行门户代码位于 `research-data-center-next/`。研究原件、生产数据、凭据与完整成员路径留在获准访问的位置。
