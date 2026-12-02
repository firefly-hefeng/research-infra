# 文档索引与版本责任

## 设计规范

从[平台总体设计](design/README.md)了解四个中心怎样协作。要核对某个页面的字段、数据来源或更新流程，可以直接打开对应分册。

| 中心 | 子模块设计 |
| --- | --- |
| [数据管理](design/data/README.md) | [目录与资料卡](design/data/catalog.md) · [资料接收与发布](design/data/intake.md) · [共享存储与冷盘](design/data/storage.md) · [飞书数据台账](design/data/ledger.md) |
| [文献管理](design/papers/README.md) | [收录与全文归档](design/papers/collection.md) · [发现、专题与收藏](design/papers/discovery.md) · [研究问题与文献初筛](design/papers/screen.md) · [论文阅读与解读](design/papers/reading.md) |
| [进度管理](design/progress/README.md) | [进度总览与项目卡](design/progress/taxonomy.md) · [电子实验记录本原稿](../research-progress-next/docs/eln-design.md) · [成果管理与交付](design/progress/results.md) · [日报、周报与团队复盘](design/progress/reports.md) · [项目盘点与工作簿发布](design/progress/evidence.md) |
| [计算资源管理](design/compute/README.md) | [节点与资源快照](design/compute/snapshot.md) · [GPU 进程与账号](design/compute/accounts.md) · [历史采样与使用报告](design/compute/history.md) |

## 使用与维护

| 要解决的问题 | 现行入口 | 维护约定 |
| --- | --- | --- |
| 算法项目怎样留下可查证的结果，数据与模型怎样入库复用 | [科研算法管理与数据、模型入库手册](design/research-asset-workflow.md) | 项目负责人核实实验依据，资料维护人核实资产版本、许可和正式卡，管理员核对指定内容的发布回执。 |
| 平台如何部署、各中心如何交接 | [架构、责任表与 16 份子模块设计](design/README.md) | 架构维护人核对真实入口、部署边界、身份键和上下游；修订时同步飞书阅读版。 |
| 成员如何运行与移交代码 | [运行与资源管理规范](design/run-management.md) | 规范中的容量与重复核查注明节点、时间和覆盖；另有可回读的匿名数据。 |
| 如何启动服务、修改页面、运行检查 | [本地开发](../dev/README.md)、[门户](../research-data-center-next/README.md)、[进度](../research-progress-next/README.md)、[文献](../paper-library-next/README.md) | 模块维护人保留实际命令、配置入口和兼容方式。 |
| 如何核验已登记资料、实验本与报告 | [跨中心接口](../research-data-center-next/docs/agent-modules.md)、[实验本详细设计](../research-progress-next/docs/eln-design.md) | 阅读接口权限与原件权限分别核对；每个测量返回确定的来源。 |
| 哪些变更已在生产核验 | [门户验收记录](../research-data-center-next/experiments/README.md)、[进度实验记录](../research-progress-next/experiments/README.md)、[文献部署](../paper-library-next/deploy/README.md) | 带日期记录保留原始观察，新版用新记录引用或修正。 |

本目录中带 20261029、20261113 或 20261114 的部署说明、讨论稿和配图反映当时的环境。需要解释设计沿革时查阅这些材料。当前运行方式以对应模块的 README、服务配置和有日期的现网记录交叉核实。[平台使用与维护说明](platform-guide.md)保留成员操作入口。
