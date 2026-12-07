# Sounex 平台两节点集成验收

2026-12-07，北京时间。负责人核对范围含 101 的门户、认证、MCP、进度/文献服务；47 的成员工作流与回环接入；个人电脑到服务器的 SSH Agent 接入；生产台账与成员指南。源码以 origin/main 的 a102c692 为基线，采用独立工作区，按组件比对活动服务路径，不覆盖整套生产工作区。

## 设计与确认

[实施前方案及文书清单](../../docs/design/sounex-platform.md)。团队项目详情全实验室可见，私人目录排除。三库根向实验室成员开放，每位成员可创建自己的资产，既有受限目录保持权限。明确可共享且停止写入的内容迁移后在旧处留软链，特殊项留原处。文献采用站内推荐。飞书指南与数据台账位于同一知识库父节点。

## 服务和证据

| 对象 | 现场验证 | 可回查位置 |
| --- | --- | --- |
| 资产 | 两节点同一 NFS 挂载；三库根的组权限、普通成员创建并清理自己测试目录、ADBench 的 4 个受限子目录复核。ADBench 支持枚举 1.6.1、1.6.2、1.6.3，current 为 1.6.3。 | /data/share/{datasets,models,bench}/README.md；门户 /api/platform/library 与详情；每五分钟生成受限浅层清单。 |
| 迁移与台账 | 4 个数据集、7 个公开模型目录移动并保留原入口；两节点普通成员回读。数据原表查无对应 4 行，新增后从独立页面回读 84 行，原 80 行内容保留。三库统计包含多来源记录，同名记录不可当独立数据集。 | 飞书原始记录 ID 为 reczz28ic3xDG0IV、reczz28ic3xExIb4、reczz28ic3xFTYxh、reczz28ic3xFrrnj，按 Dialysis、Heart、IATOS、SPRSound 顺序。 |
| 旧入口 | 盘点 59 个一级目录，13 空、38 项目或待核、8 权限特殊；有些载荷在 OSS 或热盘以外。可确认项已移动，旧回执、兼容链接与特殊原件保留。旧接收定时器关闭。 | 101 管理员只读盘点 /var/lib/research-data-center/state/sounex-incoming-review-20261207.json。 |
| 项目、实验本和报告 | 17 个正式卡、102 个既有实验本目录和 14 个新发现候选共 133 个项目。候选身份在返回中单独标记，14 本候选 Jupyter 本逐本验收。112 个已知团队根分布为 101 的 79 个及 47 的 33 个，两周首次归集在加入新发现后生成 13 份日报和 4 份周报。原稿在有冲突时优先。 | /api/team/project-cards/context-index、/api/team/project-cards/AD-S20/context 与 /api/team/activity。 |
| 成果扫描故障 | 两节点共享断点及运行标记引发相互覆盖，早先 47 快照曾混入 49 条 101 来源；47 重建后 4,391 条来源全部归 47。已发布报告使用的 1 条跨节点记录在 101 有可核查的同 SHA-256 原件。 | 各节点成果扫描服务和进度组件的验收记录。 |
| 账号和个人 Agent | 101、47 各 19 个既有账号，逐账号核对三种客户端、各 11 个发现入口，均指向同一正式发行。两机均能初始化 MCP、列出 15 个工具，查询三库、AD-S20、成员报告、方向论文与 GPU。个人 Windows 电脑在独立临时 Codex 配置中实际执行安装两次、检查内容摘要与配置幂等，通过 SSH stdio 读回 15 个工具与 AD-S20 详情。 | /data/share/tools/sounex-skill/，原目录名为兼容软链；101 原 MCP 入口和 47 私有 SSH 转发均仅绑定回环。 |
| 登录 | 当前生产网关源码上的 7 个隔离用例验证了 30 天持久会话、重启、凭证轮换、临时失联、重新核验、账号变化及退出撤销。新增的姓名表头仅在核验会话的内部回环响应提供。上线后 /healthz 回读成功，Nginx 活动 include 转发续期 Cookie。 | deploy/feishu-session/；原网关文件在 101 /opt/research-platform-auth/.sounex-upgrade-SZXDZRVQ/auth_service.previous。此次无真实成员 OAuth 授权或跨日浏览器登录观察。 |
| GPU | 17:46:39 两机通过 nvidia-smi 实读；同次门户快照取样约 9 秒前，16 张物理 UUID 全部匹配，14 张显存相同，另 2 张在两次采样间开始占用显存。瞬时利用率随运行变化。已将高利用率、零显存、完整空进程清单归入“状态待核”，显示原始读数。 | /api/platform/servers、static/gpu-accounts.js 与 5 个前端专项脚本。本轮未复现持续的驱动异常，未做 GPU 重置或重启。 |
| checkpoint/备份 | 已归属团队根按 inode 去重抽查，101 的 checkpoint 命名文件 4,116 个、122.54 GiB，备份命名文件 18 个、3.80 MiB；47 为 188 个、13.66 GiB 和 27 个、13.77 MiB。数字表示路径与分配空间。 | [现行成员运行与恢复规范](../../docs/guides/run-management.md)。全盘、跨机重复字节或可释放空间未由该抽查确定；没有删除任何成员恢复点。 |
| 飞书 | 同父节点新建并回读五个章节、两张表；父节点与新文档分享面板均显示组织内获得链接者可编辑。门户文档目录也返回该指南。 | [成员指南](https://wcn5kauqqbj1.feishu.cn/wiki/El84wB0wSij7UbkEUReczai0no0)；[本地同版正文](../../docs/guides/sounex-member-guide.md)。 |

## 部署与回退定位

101 的生产 MCP 从 /opt/research-progress-mcp/current 选发行，原版为 releases/team-framework-20261130T121755Z。验收版为 releases/sounex-docs-20261207-oEnAX864。切换前运行 MCP 官方 SDK 的隔离测试，更新后从两节点重新初始化并复核真实上游。前一发行与 GPU 前端旧文件均保留。共享 Skill 旧安装描述及脚本在 /data/rmp/backups/sounex-skill-WgT5wsgw，旧版本 ZIP 保留。门户文档目录变更按活动索引逐条合并，备份为 /data/rmp/backups/sounex-doc-index-6YCfmChW。恢复元数据与服务不应覆盖成员在发布后新增的资产、报告、台账或运行。

个人电脑验收最终使用 Windows 原生客户端、团队已有 SSH 凭据和临时 Agent 配置。早先 WSL 的 SSH 复用连接在第二次传输时中断，未作为个人端上线依据。门户现场使用的 GPU 资源地址是 /gpu-accounts.js。真实个人页面首次登录需要成员完成飞书授权；匿名入口拒绝访问，团队 MCP 不承担个人身份认证。

文献的完整刷新、来源和筛选结果见[方向简报实验记录](../../paper-library-next/experiments/2026-12-07-direction-digest.md)。

## 站内出刊与规则读回

17:58:38 文献服务在无人访问时发起检索，18:01:39 成功提交该版次。四个来源均成功，6 篇全员精选、14 篇最近 30 天论文；近期数按实际发表日期计算。复核中曾发现纯 CT 和步态条目误入语音栏目，修订后专门语音栏目须具备来源标题或摘要的语音证据。总览及全部六个方向均从生产 MCP 回读。

三库实时门户口径为 338 条数据记录、51 条模型记录及 1 条 Bench，包含来自共享目录、飞书和历史登记的多个来源。成员规范与三份入库说明均通过 workspace_documents 真正读取了正文。项目上下文支持按关键字查询目录，按 ID 返回固定来源。当前成员名册 8 人，其中 7 人有可验证的唯一团队项目根；另 1 人保留归属缺口。

[资产、迁移与权限验证](2026-12-07-three-libraries.md) · [进度与报告验证](../../research-progress-next/experiments/2026-12-07-automatic-member-reports.md) · [站内文献验收](../../paper-library-next/experiments/2026-12-07-direction-digest.md)
