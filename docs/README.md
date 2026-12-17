# 文档索引与版本责任

## Sounex 本期设计与文书

[现行基础设施总设计、实施路线与文书体系](design/sounex-platform.md) · [成员指南](guides/sounex-member-guide.md) · [双节点上线与实测记录](../research-data-center-next/experiments/2026-12-07-sounex-integration.md)

总设计与各中心分册持续更新。下方带日期的验收与变更记录用于还原当时的实现，不能替代现行接口合同。

历史更新：[2026-12-04 存储文件树、夜间扫描与科研工作流更新日志](更新日志_20261204.md)，包含变更范围、提交、部署状态、验证结果与已知限制。

上期部署：[2026-12-05 成员目录扫盘与 Skill 一键安装](更新日志_20261205.md)，包含两节点安装验证、十个阶段的隔离演练、扫描白名单及限制。

## 设计文档

从[科研管理平台总体设计](design/README.md)进入四个模块。数据管理、文献管理和服务器资源各有一篇，团队进度下设进度总览、电子实验记录本和成果管理三篇子页。实验记录本沿用原作者的设计稿。

## 使用与维护

| 要解决的问题 | 现行入口 | 维护约定 |
| --- | --- | --- |
| 如何向 Agent 查询团队资产、跟踪项目或接入训练 | [成员科研流程与 Skill 使用规范](guides/research-workflow.md)、[总 Skill 包](../skills/README.md) | 配置指令为 `配置 data/share/tools/sounex-skill`。平台持续归集团队证据，日报和周报在成员点击「自动撰写」后生成草稿。 |
| 算法项目怎样留下可查证的结果，数据与模型怎样入库复用 | [科研算法管理与数据、模型入库手册](guides/research-asset-workflow.md) | 项目负责人核实实验依据，资料维护人核实资产版本、许可和正式卡，管理员核对指定内容的发布回执。 |
| 成员如何运行与移交代码 | [现行运行与资源管理规范](guides/run-management.md) | 含训练、停止、恢复和 checkpoint／备份保留。历史材料见 [12 月 3 日修订稿](guides/run-management-v2.md)及[当次检查记录](guides/run-management-v2-server-check-20261203.md)。 |
| 哪些文件夹占用空间最多 | [文件夹与空间占用](https://rmp.wuwangwo.top/?storage=1#servers)、[统计范围、接口和维护](../research-data-center-next/docs/storage-tree.md) | 先选存储位置，再按大小降序查看。核对统计时间和是否完整。 |
| 如何启动服务、修改页面、运行检查 | [本地开发](../dev/README.md)、[门户](../research-data-center-next/README.md)、[进度](../research-progress-next/README.md)、[文献](../paper-library-next/README.md) | 模块维护人保留实际命令、配置入口和兼容方式。 |
| 如何核验已登记资料、实验本与报告 | [跨中心接口](../research-data-center-next/docs/agent-modules.md)、[实验本详细设计](../research-progress-next/docs/eln-design.md) | 阅读接口权限与原件权限分别核对；每个测量返回确定的来源。 |
| 哪些变更已在生产核验 | [门户验收记录](../research-data-center-next/experiments/README.md)、[进度实验记录](../research-progress-next/experiments/README.md)、[文献部署](../paper-library-next/deploy/README.md) | 带日期记录保留原始观察，新版用新记录引用或修正。 |

本目录中带 20261029、20261113 或 20261114 的部署说明、讨论稿和配图反映当时的环境。需要解释设计沿革时查阅这些材料。当前运行方式以对应模块的 README、服务配置和有日期的现网记录交叉核实。[平台使用与维护说明](platform-guide.md)保留成员操作入口。

需要回查原分册时，可读[合并前的设计目录](https://github.com/firefly-hefeng/research-infra/tree/33ac8ba514c5f456d53d1846f99ed06ab76f124e/docs/design)。
