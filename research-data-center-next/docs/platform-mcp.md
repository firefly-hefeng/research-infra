# 服务器回环科研平台 MCP

## Sounex Agent 快速入口

| 查询 | 返回 |
| --- | --- |
| `research_brief(query="研究主题词")` | 分别查看数据、模型、Bench 和团队项目的匹配数、少量候选、缺项与详情入口。 |
| `evidence_bundle(kind="asset",ids=[已选ID],sections=["specification","locations"])` | 批量读已选择的资源或项目，核对研究字段、访问位置、来源和缺失。 |
| `platform_overview()` | 三类资产计数、规范地址及中心工具名。 |
| `asset_catalog(kind="bench", query="ADBench")` | 团队公开资源摘要；用返回的 asset_id 单独查详情。 |
| `asset_catalog(kind="dataset", limit=50, offset=0)` | 查看完整清单时按同一 `revision` 逐页跟随 `next_offset`，到空值结束并与 `total` 对账；版本变化时重读该库。详情只传 `asset_id`。 |
| `project_context(project_id="AD-S20", offset=0, limit=20)` | 读取项目背景、关键结果、证据和已归档团队 MLflow 运行。用 `project_context(query="研究方向或项目名")` 先检索编号。 |
| `member_reports(week="2026-W50")` | 对应周的团队成员日报与周报；可按 member 编号过滤。 |
| `literature_digest(direction="audio_llm")` | 方向近期论文；省略方向取团队精选。 |



统一 MCP 地址为 `http://127.0.0.1:8772/mcp`。服务器上的成员和 Agent 可调用十七个只读工具。完整设计与扩充规则见[回环设计合同](mcp-loopback-design.md)。

## 从定向清单追到原件或运行

调用 `evidence_bundle(kind, ids, sections, limit)`。先从搜索取得稳定编号，然后按同一种类提交 1–8 个 ID。保持输入顺序并去重。资产共享一次公开目录读取；项目逐个查询已发布的项目上下文。默认返回 `overview` 和 `locations`，单节的 `limit` 为 1–10，默认 5。

| 分节 | 资产 | 项目 |
| --- | --- | --- |
| `overview` | 标题、用途、数量、观测时间与版本 | 稳定编号、研究问题、阶段和进展 |
| `specification` | 公开卡实际登记的模态、标签、划分、指标、架构、许可及局限 | 已有方法、结论、局限与下一步 |
| `locations` | 单独标出登记资产根和历史抽查位置，含节点或共享范围、版本、来源、观测时间及是否需成员实读 | 公共项目卡未发布根目录时返回 `not_published`，由本人服务器上的项目绑定核对 |
| `evidence` | 卡片依据、已登记版本、格式及存储抽查状态 | 分别给出实验、结果、指标与观测的来源页和计数 |
| `runs` | 不适用 | 已归档的团队 Run ID、指标与对应实验本链接。没有团队归档索引时标明未知 |

`data.requested/unique/returned` 分别为输入数、去重数与实际找到且能投影的记录数。每项有自己的 `status`、`source`、`sections` 和指向完整记录的 `detail`。项目还有来源提供的修订及下一页。每个分节的紧凑 UTF-8 JSON 上限为 6 KiB。超过上限优先缩短该节的集合或字段，保留 `size_truncated`、原计数及详情入口；整个 MCP 还含外层元数据与 SDK 的双重表示。分节的 `fields` 只返回已有信息，`missing_fields` 与 `clipped_or_withheld_fields` 记录字段缺失或缩短。集合的 `total/truncated` 说明覆盖；原始详情可通过 `detail` 或 `next_page` 读取。 `projection_revision` 校验本次选择并返回的字段，不是文件摘要、代码提交或全库快照。未命中、未发布、读取受限、暂不可用分别报告。当前代码是否等于历史 Run 使用的代码，须按那次实验本登记的提交或文件摘要核对。

`locations.items[].role=asset_root` 是正式三库的单项根目录；`observed_location` 只保留历史抽查中可公开的定位。两者都不能作为可用许可或当前账号可读的证明。缺少结构化根时不会根据名称、项目文字或某个媒体文件反推。用服务器本人账号和适用版本读取公开说明、协议与代码。原件、执行命令与私人项目文件不经过共用查询服务。

## 从研究目标开始

先由成员或 Agent 从目标中选一个短主题词，调用 `research_brief(query, limit=2)`。若要单独寻找某类素材，可覆盖 `dataset_query`、`model_query`、`bench_query` 或 `project_query`。每类显示 1–3 条。平台读取一次公开三库目录和一页团队项目索引，各栏独立检索。

查看 `data.coverage` 的四栏。`status=empty` 表示这次检索词匹配 0 条，`unavailable` 表示来源不可用、总数未知。`truncated=true` 时可执行 `next.tool` 和 `next.arguments` 续查。需要论证方法或引用结果时，执行候选的 `detail.tool` 和 `detail.arguments`，按对应工具的版本及证据规则核查。

资产的 `license.status=recorded` 表示该卡有许可文字，`statement` 保留登记措辞。实际用途和个人授权须按完整许可核对。`missing_fields` 列出卡片缺少的结构化字段，`clipped_fields` 标明摘要中缩短的内容。项目摘要只列目录证据和状态，实验结果与 Run 须读单项目上下文。多个中心同时命中某个词只表示关键词相关，项目使用的模型、数据和 Bench 需有独立依据。

## 成员接入

在 101 或 47 的成员会话中对 Agent 说：

> 配置 data/share/tools/sounex-skill

服务器 Agent 使用回环服务。从个人电脑发起时，沿用成员已有的 SSH 在目标服务器执行配置与查询；个人电脑无需安装或登记连接。接口与部署细节见[回环设计](mcp-loopback-design.md)。

## 从项目进展找到一次训练

项目目录支持 `project_context(query="抑郁", offset=0, limit=20)`。按 `data.count` 核对匹配总数，沿 `next_offset` 翻页到空值，版本 `revision` 改变时重新读取。省略两个分页参数可一次取得完整匹配目录。各行的 `matched_fields` 标明命中名称、成员、摘要、方法或其他已发布字段，`context_url` 指向可复核的团队资料。可用姓名、成员 ID 或已唯一绑定的 Linux 账号检索。成功映射的账号返回 `resolved_member`，同样可用于 `member_progress(member=...)`。

查询抑郁相关主题时，三库、项目和方向工具可识别“忧郁”、depression、depressive、MDD 等写法。命中表示可继续核查的材料，具体诊断标准、数据许可和评测任务须看原卡。用 `direction_progress(direction="抑郁")` 和 `direction_methods(direction="抑郁")` 查询时，各来源的 `candidates` 给出稳定编号。把编号传回同一工具获得该方向现有证据。各中心独立维护编号，不依名称挂接项目、数据集或 Bench。

先按名称或方向检索，再把返回的项目 ID（含自动发现的 `auto-…`）传给 `project_context`。查看 `data.counts.mlflow_runs` 获取该项目当前可见成员的已归档终态运行总数。用 `data.mlflow_runs` 读取本页；按结束时间从近到远排列，并列时按 Run ID 稳定排序。翻下一页时核对 `mlflow_revision`，发生变化从首页重读。若 `mlflow_archive_status` 为 `unavailable` 或 `not_indexed`，当前条数不足以判断是否已有团队运行。

每条记录含 `run_id`、`member_id`、`status`、`start_time`、`end_time`、`metrics`、`notebook_url`。起止时间单位为 Unix 毫秒。指标沿用实验本选取的至多四项，优先验证指标和损失；值为零也是实测值。需要核对单次运行时，打开该条记录自己的 `notebook_url`。原有的 `experiments`、项目级 `metrics` 和 `result_evidence` 仍分别描述科研实验、项目指标和结论依据。

单项目每页可取 1–50 条，默认 20 条。从 `offset=0` 开始，用响应的 `next_offset` 继续请求同一项目，到空值停止。该游标同时服务目录活动等证据，本页运行列表为空时也应遵循 `next_offset`。新完成的作业要等团队实验本归档才出现在这里；节点上的账号私有运行按原权限保留。需要查看仍在运行的任务时使用获准的服务器训练入口。

## 工具速查

| 需求 | 工具与参数 |
| --- | --- |
| 人工分类、团队成果、阻塞和下一步 | `team_progress(limit=2)` |
| 初始化实验前核实归属 | `team_progress(limit=1, include_project_members=true)` 额外返回项目的飞书主力人员、阶段、记录编号及 `data.member_roster` 中的公开成员 ID 和姓名。默认查询不附带名册。 |
| 成员列表或某人进展 | `member_progress(member="", limit=2)` |
| 方向基线与近期推进 | `direction_progress(direction="", limit=2)` |
| 方法、指标、对照与证据 | `direction_methods(direction="")` |
| 数据与模型目录、登记详情 | `data_storage(registry_id="")` |
| 服务器快照与周/月算力报告 | `compute_resources(view="snapshot")`；报告用 `view="reports", kind="week", start="YYYY-MM-DD"` |
| 文档中心索引与可读正文 | `workspace_documents(document_id="")` |
| 论文目录检索 | `paper_catalog(query="", limit=10)` 或 `paper_catalog(paper_id="<64位ID>")` |
| 文献主题与署名关系 | `paper_graph(paper_id="")` |
| 已有实验记录 | `research_experiments(experiment_id="")` |

所有结果使用统一信封：`schema_version`、`mode`、`status`、`data`、`reads`、`issues`。`partial` 表示部分来源失败，先看 `issues` 和已有数据的日期，不能把缺失来源当作空结果。`found:false` 才是成功读取后无匹配。

Agent 整理团队进展时先读 `data.framework`。这份分类由进度服务读取实验室指定飞书视图的已验证快照，保留人工层级、板块及每层项目的顺序。用项目稳定 ID 归并证据，按项目的 `section_id` 找板块名称；空值沿用原表的未指定状态。历史摘要和复盘分别在 `data.digest`、`data.review`。尚无报告时仍可查阅分类；快照未同步时，`issues` 会指出缺失来源，此时保留待归类状态。分类摘要提供快照时间和版本，`limit` 只控制进展证据条数。

## 阅读边界

- 数据、算力、文献和文档均沿现有公开 API 读取，字段可随上游扩充。
- 飞书文档只返回目录、导读和原链接；平台自有 Markdown 可读正文。MCP 不绕过飞书原件权限。
- 不提供 PDF、报告附件、数据集或权重下载，不读取模型配置、密钥、文献 state/settings/export，不启动实验或整理任务。
- 无 MCP 验证不代表逐人 RBAC：服务器上的 Agent 读取同一团队共享视图，实际文件权限由 Unix 服务账户和原许可决定。

## 运维

`research-progress-mcp.service` 仅监听 `127.0.0.1:8772`，读取门户 8765、进度 8766 和文献 4186。升级使用干净版本目录，不保留 OAuth 数据库、stdio 文件或公网代理配置。

验收使用官方 MCP 客户端完成 initialize、十工具列表及逐项调用，并核对公网 MCP/OAuth/discovery 为 404、前端与飞书登录不受影响。归档旧方案见[归档索引](archive/README.md)。

通过 `workspace_documents(document_id="sounex-run-policy")` 读取现行运行规范正文。三库入库规则的 ID 为 `sounex-intake-dataset`、`sounex-intake-model`、`sounex-intake-bench`。
