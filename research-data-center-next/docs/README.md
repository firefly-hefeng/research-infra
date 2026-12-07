# 科研平台使用指南

[现行平台设计](https://github.com/firefly-hefeng/research-infra/tree/main/docs/design) · [成员代码运行与资源管理规范](https://github.com/firefly-hefeng/research-infra/blob/main/docs/guides/run-management.md)。本页保留业务使用入口。

| 我要做什么 | 入口 |
| --- | --- |
| 让 Agent 读取资料、理解平台及接续工作 | [Agent 使用手册](agent-guide.md) · [接口与任务](agent-modules.md) · [建设现状](agent-status.md) |
| 找数据、特征或模型 | [数据与模型](/#data-platform) · [资料 README](data/README.md) |
| 找论文或看研究依据 | [文献管理](/papers/) |
| 看团队方向、最新结果和成员周报 | [团队进展](/progress/#team) · [进度 README](progress/README.md) |
| 写日报或交周报 | [日报](/progress/#daily) · [周报](/progress/#upload) |
| 查机器、显卡和存储 | [服务器资源](/#servers) |
| 查研究规划、原始周会、数据规格和算法设计 | [文档中心](/#documents) · [核对知识库增页与改名](agent-maintenance.md#知识库增页或改名) |

每个方向留一份短说明，写清研究问题、联系人、最新证据和下一步。资料、实验和文书用链接相连。标准见[基础学术委员会](research-council.md)。

工作台首页汇总近期数据、团队进展、推荐阅读和 GPU 采样；下方三个入口分别通往勿忘我百科、科研中心与 Skill 配置、使用规范。

Agent 从统一手册开始，再读 `/api/agent/manifest`。普通网页和业务 API 使用飞书会话，没有成员自助 token；目录管理员 Bearer 仅适用于单独启用的目录服务。服务器 Agent 使用[回环统一 MCP](platform-mcp.md)的团队只读工具。浏览器不可用时，由已登录成员从首页 Agent 区下载研究上下文，Agent 按文件路径读取快照。旧 MCP 方案只从[归档索引](archive/README.md)追溯。

在 101 或 47 的成员会话中，对服务器上的 Agent 说 `配置 data/share/tools/sounex-skill`。从个人电脑开始时，先用本人已有的 SSH 登录目标服务器。Skill、MCP 和规则均配置在该服务器账号内。[如何配置并按需查询](skill-install.md)
