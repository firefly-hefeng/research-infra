# 科研资源门户

工作台顶部「团队动态」按真实事件日期与优先级时间衰减聚合资源发布回执、进度发现与高星团队推荐文献（仅收录 `stars >= 2`，普通文献入库不再刷屏），并新增后端只读聚合接口 `/api/home/team-updates`（联动进度服务 `/api/team-updates`）。「上一条」切换到下一条动态；无近期事件时显示最近的周报汇总或服务状态。「看前沿」打开 `/#papers/frontier`。首页「研究前沿」位于研究工作区之前，全自动消费文献服务 `/papers/api/literature-digest`（v3 快照），融合 **3–4 个聚焦领域的高清新闻头条封面**与**每日声学研究简报速览条**，点击分别直达文献管理 `#papers/frontier?issue=<id>`（内部科研小公众号专栏长文，明确标注「领域前沿文献」与「代表性文献」）或 `#papers/frontier?tab=daily`（每日声学研究简报、三档分级、评分榜单与多路 RSS）。

[数据管理设计](../docs/design/data/README.md) · [服务器资源设计](../docs/design/compute/README.md) · [成员运行规范](../docs/guides/run-management.md)。门户同时承载这两个业务中心，文献和进度使用独立服务。

[使用入口](docs/README.md) · [数据与模型](docs/data/README.md) · [团队方向与进展](docs/progress/README.md) · [基础学术委员会](docs/research-council.md)

该模块提供统一首页、分类资料浏览、服务器状态、研究成果和文书阅读。六个一级入口由门户导航管理，见[工作区地址表](../docs/design/README.md#运行架构与数据责任)。`static/workspace-navigation.js` 在浏览器里同步进度、实验记录本和文献的地址。业务请求分别发往原有服务。

## 首页 Sounex 小助手

成员在首页点击 **Sounex 小助手** 提问或追问。后端从成员可查的资料卡、项目上下文、运行规范、文献推荐、团队动态和算力快照取证，再由 DeepSeek 回答。回答下方列出本次查询的站内来源。带原件权限的飞书条目只使用平台已发布的题录。资料卡的共享路径表示登记位置，成员访问原件仍需源数据方授权。

同源接口为 `POST /api/sounex-assistant`。请求示例为 `{"question":"ADBench 的版本号和核心数据协议编号是什么？","history":[]}`。响应包含 `answer` 和 `sources`（每项含 `title`、`url`）。问题最多 1000 字，可带最近三轮对话。对话保存在当前页面内存中，发送时 DeepSeek 会处理问题、随请求提交的历史和选中的平台资料。请勿粘贴受限原件或凭据。

部署时随门户安装 `sounex_assistant.py`、当前发行版的 `tools/platform_mcp*.py` 和同名的前端 JS、CSS。模型密钥由门户服务端的受保护配置项 `SOUNEX_ASSISTANT_API_KEY` 提供，也支持 `DEEPSEEK_API_KEY`。默认模型是 `deepseek-flash`，可用 `SOUNEX_ASSISTANT_MODEL` 调整。门户沿用外层飞书登录与已有回环访问方式。模型或知识来源不可用时，接口返回可重试的错误提示。

## 本地运行

```sh
python catalog.py import --db var/catalog.sqlite3 --input data/catalog.json
python server.py --db var/catalog.sqlite3 --host 127.0.0.1 --port 8765
python -m unittest discover -s tests -v
python tools/check_docs.py
```

Agent 先读 [统一手册](docs/agent-guide.md)、[建设现状](docs/agent-status.md)，再从 `/api/agent/manifest` 发现接口。普通网页和业务 API 使用飞书登录，无成员自助 Agent token；无法访问浏览器时可在首页 Agent 区下载上下文。服务器 Agent 使用[回环统一 MCP](docs/platform-mcp.md)，个人电脑经 SSH 隧道连接十个只读工具。日常读 `/api/platform/library` 和 `/api/workspace-docs`，需要底层证据时读取 `/api/resource-mapping/{registry_id}`。首页团队进度卡复用 `/progress/api/progress-digest` 中已生成的综述，点击可到团队进度查阅。旧 MCP 方案见[归档索引](docs/archive/README.md)，不作为部署依据。

## 维护入口

- 资料分类和描述见 [data/README.md](data/README.md)。飞书查看权限和增量刷新见[飞书台账刷新](docs/feishu-library-sync.md)。
- 从团队进度进入[团队成果总览](/progress/#research)。研究方向、项目归属、证据及报告由进度模块按版本维护；旧门户清册仍可按原接口查询。资料原件的接收见[现有入库协议](docs/agent-protocol.md)，审阅版构建方式见[进度模块说明](../research-progress-next/README.md)。
- 成员工作区和成员共享区的普通新文件默认可互读。持续维护与实机测试见[新建文献长期互读](experiments/2026-11-23-new-document-readability.md)。
- 服务器资源页在 `/#servers`。实时账号表由 `static/gpu-accounts.js` 从逐卡进程快照汇总；`compute_history.py` 生成按登录账号汇总、可展开服务器和每日明细的周/月报，区分观测卡次、采样区间占用估算和未知覆盖。`--rebuild` 先备份历史库，再从保留的原始采样重算。口径与探针更新见[算力历史与报表](docs/portal-history.md#算力历史与报表)，本次修复见[12 月 8 日记录](experiments/2026-12-08-compute-accounts.md)。
- 运维读取[部署与恢复](deploy/SHARED-MANAGEMENT-OPERATIONS.md)、[监控细节及历史说明](docs/portal-history.md)。活跃 SQLite 在本机磁盘，服务继续绑定回环地址。

数据资料现支持 `/#datasets/<资源ID>` 独立阅读页：上方为真实格式预览，正文采用 README 结构，右侧集中展示元数据。编辑方式、清单来源和音频样例边界见 [Dataset Card 共读说明](data/README.md#dataset-card-独立详情页)。

数据集与模型页沿用平台原有导航和主题配色，资料区采用紧凑列表与独立详情布局，支持研究方向、样例、文件清单和来源筛选，以及名称/更新时间排序、网格/列表切换。资料区样式集中在 `static/dataset-hub.css`，仅对数据资料库生效；底色、文字和强调色复用 `static/platform-theme.css`，不单独设置页面主题；布局和交互分别在 `static/index.html` 与 `static/workspace.js` 中维护。卡片只展示已有规模和记录日期，不填充下载量、点赞等虚构指标。

方案 B 已提供自动草稿工作流 `resource_workflow.py` 和独立管理员审核 `resource_review.py`；网页入口“数据管理 → 资源审核”，运行配置、权限、夜间定时模板与现网启用条件见[自动起草与人工发布](docs/resource-card-review.md)。它不启用飞书写回或扩大只读 MCP 权限。

资源卡与台账独立维护，字段规范、发布入口和 Agent 补齐步骤见[资源卡维护规范](docs/resource-card-standard.md)。`GET /api/platform/library?view=audit` 返回逐卡缺项，可用 `tools/audit_resource_cards.py` 导出报告。卡片整理不写回人工台账。`resource_curation.py` 供内置 `lab-resource-curate` 生成带字段级模型标记的待核验草稿，JSON、README 与详情页保留来源和人工核验状态。

`resource_reconcile.py` 与 `lab-resource-reconcile` 复用已有扫描索引，输出管理员私有差异报告及处理日志；[配置和处理说明](docs/resource-reconciliation.md)。飞书授权尚未通过，生产实时对账和新定时器未启用。

### 存储文件树

服务器资源 → 存储文件树：复用团队进度的目录登记，后台完整遍历并保存可续扫检查点；分页读取磁盘索引，不以条目上限截断目录。配置、状态与本地演示见 [storage-tree.md](docs/storage-tree.md)。扫描只写私有元数据与任务状态，不更改原始文件；现有 MCP 保持只读。

2026-12-07 起，生产深扫按成员工作目录、成员共享目录及 datasets/models 白名单组织。Bench 采用独立浅层资产目录，旧 incoming 退出日常扫描和权限维护。系统和运维目录不扫、不展示；退出范围的旧任务取消，历史快照保留。项目导入仅更新关联，不恢复重复子目录入口。成员一键安装工作流见 [Skill 安装指南](docs/skill-install.md)。

磁盘容量采用电池式展示，支持按实际占用或文件大小从大到小排序。页面仅在可见时读取快照：平时每 30 秒、扫描任务进行中每 4 秒；容量快照最多每分钟读取一次。离开页面取消读取，失败保留同一目录的上次结果，操作不额外触发扫盘。

两节点完整扫描的实际覆盖、权限缺口和验证结果见 [2026-12-04 完整扫描验收记录](docs/storage-tree-full-scan-validation-20261204.md)。

每日扫描由 101 的 `research-storage-tree-daily.timer` 在北京时间 02:00 统一入队，两个节点分别执行；上轮仍有待处理任务时跳过新一轮。网页读取已有索引，手动扫描保留；约 15 秒一次的节点队列检查不等于重新扫盘。[调度与维护](docs/storage-tree.md#linux-配置和任务启动)

## 数据、模型与 Bench 目录

101 上的 `research-shared-assets.service` 与 `research-asset-ledger.service` 启动前均检查两处挂载。用 `findmnt -M /data/share -o FSTYPE` 确认热盘为 NFS 或 NFS4，用 `findmnt -M /data/share_cold -o FSTYPE` 确认冷盘为 `fuse.ossfs`。缺盘或类型不符时，本轮任务不启动，保留已有快照。手动直接运行脚本时也要先核对这两项。

若给 `sync-all` 增加 `--reconcile-config`，将同版 `resource_reconcile.py`、`card_provenance.py` 与 `asset_ledger.py`、`shared_assets.py` 一同安装到 `/opt/sounex/shared-assets/`，提前建立仅维护账号可写的 `/var/lib/research-data-center/state/resource-reconciliation`。台账任务退出码 2 表示仍有缺口，需要检查回执。

数据管理内三个同级入口为 `/#data-platform`、`/#library-models`、`/#library-bench`。三个库的共享根 README 与站点使用同一份[数据集规范](docs/intake/datasets.md)、[模型规范](docs/intake/models.md)、[Bench 规范](docs/intake/bench.md)。`/api/platform/library?view=summary` 给出数量、来源和规范链接；列表接受 `kind=dataset|model|bench` 及 `q`，详情沿用原资源 ID。只读采集器 `shared_assets.py` 在 101 用服务账户每五分钟刷新一次私有状态文件 `shared-assets.json`。门户读取已完成的快照。采集器仅读取一级目录元数据、声明为实验室可见的短清单和已核实的旧入口。历史 incoming 的过渡处置与盘点见[实验记录](experiments/2026-12-07-three-libraries.md)。

公库上传回写飞书总台账的实现与部署见[同步说明](docs/asset-ledger-sync.md)。`asset_ledger.py` 持久化请求、维护原记录映射、支持唯一同名未绑定申请行平滑认领与崩溃回查自愈、热/冷盘（`/data/share` 与 `/data/share_cold`）双层采集、安全负责人空列补填、回写后回读，并提供 `sync-asset`（配合门户本机直连回环受控接口 `POST /internal/asset-ledger/sync` 及 `:8772` `platform_mcp_http.py` 同端口转发路由实现 101/47 成员 Agent 统一经 `http://127.0.0.1:8772/internal/asset-ledger/sync` 即时同步与零密钥接触，17 个 `/mcp` 只读工具保持不变）、`sync-all`、`snapshot`（拉取 `sounex.ledger-snapshot.v1` 衔接 `resource_reconcile.py` 热/冷盘与缺失 `README.md`、`archive_only`、`duplicate_ledger` 巡检）、`audit-report`（可选只写专门巡检列，支持 `--dry-run` 零写预览）及 `unbind` 处理远端删行；`deploy/research-asset-ledger.*` 提供单写入者调度配置，须配置应用权限并通过真实写入测试后启用。成员用 `lab-asset-submit` / `asset_publish.py` 完成发布、冷迁与同步，从返回回执及目录 API／MCP 的 `ledger_sync` 核对结果。已有资源不会因安装 worker 自动新增台账行。
