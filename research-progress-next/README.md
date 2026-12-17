# 科研进度

成员通过已有授权团队项目目录和训练输出留下证据。先用 `GET /progress/api/team/project-cards/context-index?q=<项目名称、方向或编号>` 查目录，再用 `GET /progress/api/team/project-cards/<project_id>/context` 取单项目上下文。正式卡返回项目阶段、负责人、进展、方法、主要结果、证据、限制和下一步。仅有实验本的项目标记 `mode=notebook_roots`，按成员及已确认团队根返回目录观测、版本和聚合指标。`offset` 从 0 开始，`limit` 可设 1–50，各栏目分别计数。翻页时核对 `revision`，版本变化后从第一页重新读取。来源缺失时保留未核实状态。个人实验本仍按项目和成员的稳定编号查询。

项目目录的 `q` 可匹配已发布的名称、成员、摘要、方法或关键词，`aliases` 可传用竖线分隔的同义词。使用 `offset`、`limit` 获取 `count`、`next_offset` 和稳定项目编号。当团队已有唯一的账号归属时，`resolved_member` 返回姓名和成员编号。旧调用省略分页参数可取得完整目录。

单项目上下文中的 `mlflow_runs` 列出该页已归档的团队运行，使用 `counts.mlflow_runs` 查看可见总数。每条含 Run ID、成员、终态、起止时间、关键指标和对应实验本链接。归档程序复用团队 MLflow 与实验本发布台账的对应关系，由 `research_weekly/run_archive.py` 保存紧凑索引。既有实验本在正常归档周期内补入。查询时再核对当前项目成员和实验本文件，节点 UID 私有库不进入这个流程。翻阅运行时同步核对 `mlflow_revision`。若 `mlflow_archive_status` 为 `unavailable`，说明本次未能读取索引；`not_indexed` 表示现存台账尚待升级。

在团队页可以阅读已提交的日报、周报和此前归档的机器稿。成员照常在项目目录工作即可。节点任务从已归属团队目录采集代码、配置、研究文档的修改日期和数量，跳过个人、备份、权重、缓存和原始样本目录；源代码和文件名不进入报告。中心按北京时间合并 101、47 的目录变化与带版本的聚合训练指标，标出观察日期、结果来源及采集范围。没有来源的阻塞与下一步留作未说明。目录修改不能证明修改者身份或实验完成。

新项目无需填表。101 在共享盘 `/data/share/public/<已确认账号>/` 识别该账号拥有、对团队可读的独立代码仓或带 README 的 Python 项目。两机在 `/data/users/<已确认账号>/` 只接入自愿提供 `sounex-project.json`（`visibility` 为 `team`）或由 `exp_init.py` 生成的 `.sounex-project.json`（`sounex.exp-binding.v1`）的目录。两种入口均识别账号的直接子目录以及 `projects`、`repos`、`workspaces`、`experiments` 下一级。已有目录归属优先，跳过软链接、私人目录和备份。尚未匹配姓名的成员组账号单独归档。可选标记示例为 `{"visibility":"team","name":"语音质量预测","project_id":"<已有项目编号>"}`。只有编号与成员归属均相符时才自动关联正式项目，冒领或成员不符一律进入 `conflict`，其余使用按来源计算的稳定候选编号。Agent 可从单项目接口读取候选状态及 `notebook_url`，下载带日期、来源与证据边界的 Jupyter 记录本。本地项目撤下标记，或公开盘项目在标记中将 visibility 改为 private 后，下一轮刷新停止展示该候选和当前窗口内仅由它支持的机器稿。

每四小时两个节点采集一次团队目录变化，101 在每小时 25 分读取飞书项目表并刷新项目归属、实验本和账号索引（统一确定性流水线入口为 `python -m research_weekly.sync_pipeline`）。多个目录与训练运行可对应同一飞书项目；已登记编号和成员一致时自动确认，名称相似仅作为候选提示，冲突由管理员复核。每次归并保留飞书记录 ID、来源目录、版本和复核历史，旧项目链接继续可用。飞书同步失败时保留上次成功快照，记录失败原因及快照日期。

生产服务使用 `--require-nodes 101 47`。任一快照缺失时保留上次项目和成员索引，在 `sync-pipeline-status.json` 标明缺失节点，退出码为 2。单机回放可省略该参数。`--dry-run` 仅在内存中解析新成员别名。启用 `research-progress-sync-pipeline.timer` 前先停用旧的 `research-member-reports.timer`，避免重复刷新。

已登记目录的实验绑定由所在节点采集并核对目录与文件属主。中心按节点、路径和账号匹配，飞书姓名有歧义时保留待核实状态。历史 MLflow 记录仅在登记目录仍有效且身份一致时并入新项目，按运行开始时间排序，使用同一个 `next_page_token` 继续翻页。

服务器 Agent 每天北京时间 23:30 生成个人日报草稿和本周成员卡片摘要，每周一 08:00 生成上周周报草稿。模型复用服务器 DeepSeek 配置，只读取本人当前授权的实验观测、实验笔记和已提交日报。周报综合一周证据，日报的“明日计划”不会自动成为“下周计划”。初次失败后最多重试三次；仍失败则保留同来源的成功版本，或提供明确标记的事实摘录，无证据保持空白。卡片读取不调用模型。

进度总览可切换“按项目 / 按成员”，按周和成员查看关联项目、主要结果、后续计划、来源和归并状态。团队可阅读共享的成员卡片；起草和正式提交按飞书身份绑定本人。首次将可信门户身份与唯一实名档案绑定，后续使用稳定 subject，不因姓名变化串号。自动草稿与已提交报告分开保存，成员修改和原报告不会被定时任务覆盖；“自动撰写”会读取有效缓存或按当前来源重新生成。配置、接口与维护命令见 [成员项目与自动报告](docs/member-progress-workflow.md)。

团队报告列表也可按「Linux 账号 …（尚未匹配姓名）」筛选。账号必须属于两个节点确认的实验室成员组，并有本人所有的可读公开项目或含团队标记的本地项目。项目的 `contributors` 返回可查询的成员编号。尚未匹配姓名的账号保留项目和实验本，成员在姓名匹配后可用本人登录起草报告。之后由正式目录映射确认姓名，原账号档案可通过 `linked_member_id` 找到实名成员，实验本历史保留采集时的成员编号和来源账号编号。平台服务账号排除在成员范围之外。

进度服务将账号档案、项目索引和 MLflow 来源绑定写入自己的 `automatic-reports/` 状态目录。包含物理路径和数字 UID 的 `bindings.json` 仅供维护进程读取。成员与 Agent 使用项目上下文、团队报告和项目实验本接口。

两台训练观测器从团队项目根逐层核对实际 Linux 成员组对目录的穿越和读取权限、文件读取权限及项目可见性标记。权限撤回后，下一次节点采集和中心导入会把相应实验的旧版本转入仅管理员可访问的审计表，团队接口随即隐藏，既有自动报告也会检查引用的观测版本。重新开放后，新观测接续版本号。正常实验文件移走后的既有记录可继续追溯。项目卡读取已审文件时同时核验其对照文件，而远端私有挂载上的同名目录不能替代来源节点的文件。

管理员可在 101 的 `/data/rmp/research-progress` 运行以下预检，复核 04:00 项目卡生成前会提供给模型的材料。它使用实际配置、工作簿和本机 MLflow 读接口，在临时目录生成候选版，对照权限复核清单；模型请求在发送前截获，正式工作簿的前后摘要必须一致。以下命令选用 2026 年 12 月 7 日封存的管理员审计资料，后续复核可替换两项审计目录。

```sh
sudo -u rmp .venv/bin/python deploy/check-project-card-inputs.py \
  --config config.server.json \
  --review-dir /data/share/public/rmp/.research-results-agent/.visibility-review-20261207 \
  --history-dir /data/rmp/research-progress/data/.state/research-results-reviewed-history-20261207 \
  --require-all-nodes
```

输出中，`nodes` 列出各节点最新快照的采集时间、权限版本及根状态，`staged` 列出临时项目卡、实验和指标数，`selector_inputs`、`project_inputs` 和 `facts` 统计两个模型入口在发送前可见的材料。审核禁入的标识、路径、摘录片段、旧稿回填和已审固定来源错误均须为零，`provider_calls` 为零，`canonical_workbook_unchanged` 应为 true。

[团队进度设计与三个子页](../docs/design/progress/README.md) · [成员运行与交接规范](../docs/guides/run-management.md)。正式项目分类读取飞书人工主表，实验结论沿运行和源文件核对。

正式项目的分类和阶段沿用团队既有飞书主表。服务器按已归并的项目和目录整理实验材料，写入《科研项目与成果盘点（含来源和负责人）.xlsx》。项目卡片从同一份工作簿取数。目录卡片可读项目综述、当前阶段和最近进展，关键结果旁注明适用限制。点击进入保留侧边栏的独立详情页，按「项目概览、实验记录、结果与图表、项目资源、原始依据」五个页签查阅。维护人员可从「盘点原表」独立浏览和下载 Excel。

项目概览使用同一个阅读容器，依次呈现「项目摘要、主要结果、当前判断与下一步」。摘要从整个项目的研究问题、方法、数据和验证设计出发，近期工程工作只作为阶段进展；主要结果复用评测索引中的代表性指标及同条件对照，完整曲线和其他实验留在结果页。研究判断与下一步合并阅读，保留限制和已有的验证计划。标题区与正文减少多层留白，内部使用段落、指标行、表格和必要的一张对照图，不拆成多个小卡片。`article` 保存带原文依据的正文，目录卡片继续使用论文摘要式的 `abstract`，旧版 `reading` 仅作兼容。

[进度总览](../docs/design/progress/taxonomy.md) · [电子实验记录本](docs/eln-design.md)（[打印版](docs/eln-design.pdf)） · [成果管理](../docs/design/progress/results.md)

维护资料包括[内容生成提示词草案](docs/agent-content-prompts-draft.md)、[旧设计归档](docs/archive/README.md)和[验收记录](experiments/README.md)。

在统一工作台侧栏打开「团队进度」（`/#progress/team`），再从子导航选择「实验记录本」（`/#progress/notebooks`）。下表的原有书签也可在平台中打开，项目 ID、报告参数和下载地址沿用本模块的约定。

进度总览的「项目与研究全景」先展示项目卡片，再展示研究全景。超过六项时首屏选取不同方向的六个项目，可展开完整目录，或筛选、搜索全部项目。「成员周报」与「成员日报」分别使用 `?section=weekly` 和 `?section=daily`。页首可写日报、写周报，也可打开盘点原表和飞书原表。

| 常用入口 | 使用方式 |
| --- | --- |
| `/progress/api/lab-review` | 成员直接阅读校审稿，按“实验室核心结论 → 研究主题 → 成员证据”三级金字塔导读逐层核对。Agent 在同一飞书会话加 `?format=json`，或加 `?format=json&version=auto` 阅读新材料的自动稿；引文按来源 ID 核对。 |
| `/progress/direction-methods` | 六类算法卡片先显示简述和方向/方法数，展开后看稳定方向 ID 与具体算法；方向总索引默认折叠，带 `q` 搜索时自动展开。方向详情的方法条目先显示状态和名称，展开核对结果、指标、对照、范围与证据。 |
| `/progress/#team` | 项目目录上方先列出落地层级，下一行可按所属板块和当前流程阶段筛选。展开「最近实验」可进入记录本。项目卡展示实验介绍、方法和结果。「报告与复盘」可查原始记录，链接 `#team?week=2026-W42&section=weekly` 可直接分享某周的周报区 |
| `/progress/#project?id=<项目编号>&tab=overview` | 项目详情使用五个独立页签。`tab` 可选 `overview / experiments / results / resources / sources`，默认项目概览。可直接分享、刷新和前进后退；返回项目目录保留本页筛选。 |
| `/progress/#notebooks` | 在实验列表筛选、分页、勾选两项对比。详情分为指标、参数、产物、执行信息。打开成员记录本可查看 MLflow 运行、服务器日志曲线和手记。 |
| `/progress/#knowledge?article=mlflow` | [MLflow 使用指南](deploy/knowledge/mlflow.md)集中说明团队训练接入、公司工作台入口、服务器自带的 Assistant skills 和维护文档。 |
| `/progress/#research` | 首屏直接展示各项实验的结论、指标、评测条件与证据。可筛选方向，按项目、指标或负责人搜索。点标题定位到该条结果，点「整体研究情况与方向目录」进入 `#research?section=directions`。 |
| `/progress/api/research-results`、`/progress/api/research-results/report.md`、`/progress/api/research-results/evidence.zip` | 总览标出人工审阅版或 Agent 自动整理版。项目详情和原图按链接中的版次读取，报告与证据包取下载时服务器指向的当前版。压缩包内有全量 JSON 和报告。由进度服务读取，沿用团队报告的共享权限。 |
| `/progress/#daily` | 在线填写或上传 Markdown、TXT、CSV、Word、Excel、PowerPoint 或有文本的 PDF，可同时选择多个附件 |
| `/progress/#upload` | 上传周报文件，扩展名不限。可以下载所选成员和周次对应的 Markdown 模板 |

提交用登记姓名归档。报告写实际做了什么、可复核的结果、需要的协助和下一步。涉及某一方向时，写方向名称或链接。团队页每 30 秒读取记录，周报、日报各按个人名单列时间表，点击有记录的周次或日期即可读全文、下载原件与附件。尚无归档的日期淡显，不代表研究未推进。

周报与日报各自选择周次、成员，浏览筛选独立于提交表单的归档成员。页面链接中的 `week`、`member` 用于周报，`daily_week`、`daily_member` 用于日报；原有带 `date` 的日报链接继续可用。查看历史周报不会切走当前日报。

阶段归档保留当时的成员周报摘要与来源校验，可跳回报告正文和原件；全员的当前记录仍从上方个人时间表查阅。

日报和周报正文在演示环境全员可读。正式部署确认统一登录保护 `/progress/` 及接口后，设 `security.team_reports_shared: true`，按同样规则读取新旧日报和已整理周报的正文。尚未整理的周报显示收件状态。附件最多 8 个，上传总量受配置限制且不超过 20 MiB。照片、扫描件可作为附件，原件由个人目录归档。

## 维护成果总结

当前归属以项目工作簿和人工项目表为起点。每个项目只有一个主要方向，历史目录行保留自己的编号、负责人和归并依据。重复镜像单独标明。研究结论需列出具体来源、比较条件及适用范围。实验日期和文件修改日期分开记录，换数据划分、任务或统计单位须重新判定可比性。

`research_weekly/build_results.py` 接收经审阅的综合稿与现场盘点 JSON，核对主次归属、来源引用及原图内容校验值。`results_report.py` 从同一份数据生成 Markdown。为更新一期，在受控目录运行以下命令，数据和产物均留在团队私有存储。

```bash
python -m research_weekly.build_results synthesis.json physical-evidence.json /path/to/state/research-results --discovery discovery-index.json
```

盘点文件旁的 `figures/` 保存经核验的展示图，文件名使用展示文件的 SHA-256。直接引用的 PNG 与原件字节一致。引用 PDF 原页或 HTML 报告中的图时，另记原件的 SHA-256、宿主文件、页码或图表位置。构建完成后生成独立版本目录，最后切换 `current` 指针。网页和下载共用该版本，旧图链接包含版本号。受试者级预测、录音及完整服务器文件名清单保留在原存储。与正式项目表缺乏明确关系的扫描根目录只出现在核查清单。

说明文字按学术审校方式维护。总览中的指标可经 `overview_source_ids` 定位。项目说明写清科学问题、比较对象、实测结果和验证边界。复读实验原件后，在项目的 `evidence_review` 中记录可支持的结论、局限、已查目录和引用。每张摘录表附列名、原值、单位、读表说明和来源编号。若仅有训练日报，说明最近一次可确认的进展及缺少的验证材料。网页和下载版使用同一套项目记录。

项目的 `best_status` 分为 `comparable_best`（同协议最优）、`single_high`（单次最高）、`reliable`（可靠结果）、`incomparable`（不可直接比较）和 `undetermined`（目前无法可靠判定）；`best_result_ids` 与 `representative_result_ids` 指向项目内稳定的结果 ID。方向和项目的 `evidence_status` 分为受控对照、开发/回顾评测、工程验收和探索阶段，只描述证据形态，不作跨指标排名。`review_status` 区分人工审阅版与 Agent 自动整理版。

从构建版本目录生成内嵌原图的离线 HTML：

```bash
python -m research_weekly.results_offline /path/to/state/research-results/<revision> 团队成果总结.html
```

### 每周成果 Agent

本地 Agent 由节点扫描器和中心 DeepSeek worker 组成，不运行常驻模型服务。`results_scan.py` 只读遍历注册根目录，以 SQLite 保存文件指纹，按根目录保存检查点并流式生成私有 gzip 快照，避免大规模目录元数据全部驻留内存。中断时只续跑未完成的根目录；已完成的根目录在下轮重新检查，因此新实验文件不会被旧检查点遮蔽。`max_metadata_per_root` 和 `max_sources_per_root` 分别限制每个根保存的文件元数据与团队文本来源数，超出部分仍计入遍历及跳过计数，不夸大为全部逐文件审阅。注册示例见 `deploy/results-agent-roots.example.json`；`allowed_prefixes` 是硬边界，软链接、密钥、患者级材料、逐样本预测、录音、权重和缓存不进入团队文本。只有 `audience: "team"` 的聚合指标与必要文本片段可进入模型输入。

```bash
python -m research_weekly.results_scan scan --registry roots.json --node 101 --cache files.sqlite3 --out snapshot.json.gz
python -m research_weekly.cli --config /path/to/config.json refresh-results
```

`results_agent` 配置项及完整示例见 `config.results-agent.example.json`。`seed_synthesis`、`seed_physical` 和可选 `seed_discovery` 是人工审阅基线，`snapshots` 列出双机快照，`output` 指向私有成果版本目录。worker 复用 `summary` 的模型与密钥设置，可用 `results_agent` 覆盖模型参数。远程 DeepSeek 必须显式开启 `summary.allow_remote_results: true`；密钥仍由 `/etc/research-weekly/environment` 注入。

汇总前先排除未登记项目、归属冲突的来源 ID、疑似凭据及排除范围内的材料。完整来源与路径先检查，再截取连续原文。按项目轮流分配正文字符预算，同一项目优先选择本轮入选数较少的节点。发送前再次检查整份请求。项目入选只表示模型读到了片段，不能据此判断项目有新成果。

服务器将入选正文切成最多 360 字符的连续片段，保留空格、换行、数字和标点。模型返回本次请求中的片段编号，服务器按编号取回原文，逐字核对并检查项目归属。旧格式的引文仍须逐字出现在本次实际发送的片段中。来源编号未知、引文不符、项目结论或最优说明不完整时，先复核输入未变，整轮最多重试一次。仅当模型明确标为 `undetermined`、项目结论及证据有效且最优说明留空时，显示“目前无法可靠判定”。

跨项目引用、未知项目、输入变化、非法最优状态、再次校验失败或构建失败均不切换 `current`。保留原方向、归属、数值结果、冲突和图像。自动版标明模型、输入指纹和扫描范围，仍需人工科学复核。

在成果目录旁的 `research-results-agent-status.json` 查看上次结果。先看 `stage` 和 `error_code` 定位失败环节，再看 `attempts` 和 `retry_code` 判断是否重试。用 `prompt_projects / eligible_projects` 检查有可用来源的项目中有多少进入请求，另看 `registered_projects` 核对在册项目总数。详情见[每周成果汇总验证记录](experiments/2026-12-17-results-agent.md)。

`deploy/research-results-scan.service|.timer` 在每周一 08:30 扫描，`research-results-weekly.service|.timer` 在 09:20 汇总，均为带锁的 oneshot，`Persistent=true`。部署时由 `/etc/research-results-agent.env` 提供节点、注册表和快照路径，并核对服务器时区。手动验收可先运行一次 service，再检查回执和 timer；扫描失败或模型失败使本轮 service 非零退出，旧成果版本继续可读。

## 历史实验索引

从已发布的成果版本首次建立实验索引，使用 `python -m research_weekly.cli --config config.server.json sync-eln-registry`。每周已有的 `refresh-results` 在成功发布或确认版本相同时检查同步。默认索引位于状态目录 `eln/registry`，它指向完整生成的版本目录。显式配置的 `notebooks.eln_registry` 和手动维护的目录由各自维护者更新。历史实验以来源结果编号保留已有的 MLflow 对应关系，新登记的训练运行在成员记录本中读取。通过 `eln_backfill --update-mlflow` 补录受管索引时，系统生成完整新目录并切换到新版本。网页按版本缓存已发布的数据，手工目录按文件读取。

## 查阅历史方向文档

周会用[四栏写作说明](deploy/knowledge/02-周报怎么写.md)。阶段复盘由实验室核心结论展开到研究主题、成员证据和原件，顶部三级金字塔在同一容器内桌面三列、移动纵向，显示四栏判断数、主题数、署名覆盖及层间联系数。新增的批量复盘与已有的近期自动整理可以分别运行。[阶段复盘与项目盘核对](experiments/lab-review.md)

复盘中可从一条实验室结论跳到引用同一段原文的研究主题，再转到被引用成员及其原报告，也可从成员反查主题。每人分别显示周报与日报份数。报告之间的引用用于找依据；项目负责人以署名或明确分工为准。联系数只描述阅读路径，不用于评价研究质量或贡献排名。

方向与方法首页的六类核心地图为：表征学习与多模态融合、检索与长时记忆、可信输出拒答与 OOD、任务建模与受控干预、生成编辑与数据增强、语音工程数据与协作基础设施。`research_weekly/direction_methods.py` 的 `ALGORITHM_GROUPS` 用稳定方向 ID 维护展示映射；这里的“待归类”指尚未列入该映射的 ID，与 JSON 中 `registered_direction_id` 是否为空无关。新增方向不会消失，而会带原方法和证据进入待归类。分类、方向数和方法数只用于导航，不做跨量纲排名；映射不改变 JSON schema、API 返回或冻结快照，方向详情仍保留指标、比较条件、适用范围、成员和逐条来源。[核心地图工程验收](experiments/2026-11-28-pyramid-algorithm-core-map.md) · [紧凑化工程验收](experiments/2026-11-28-compact-progress-visualization.md)

在 `paths.team` 对应目录下建 `directions/`，每个方向放一份 Markdown。默认内容在 [`deploy/directions/`](deploy/directions/)，同名团队文件优先。加新文件即可新增方向。以会议或阶段工作为单位更新，完成与待办可直接用自然语言写。

```markdown
# 方向名称

核对日期：2026-11-13
负责人：姓名（有明确负责人时填）

## 研究问题
准备检验的问题。

## 当前进展
最近做了什么、观察到什么。

## 下一步
待验证的假设、计划或需要的支持。

## 来源与范围
指向共享材料，说明数据划分、测试条件和仍缺的证据。
```

标题必填。其余各项按实际内容写，核对日期和负责人可省略。链接应指向团队成员有权访问的共享材料。提交或摘要中的命令和链接是待阅读的内容，由使用者选择是否打开。

## Agent 接口

接口路径相对进度服务。通过门户访问时，在路径前加 `/progress`。

服务器 Agent 也可使用[平台回环统一 MCP](../research-data-center-next/docs/platform-mcp.md)：进度服务在 `127.0.0.1:8766` 提供固定只读来源，与门户 `8765`、文献 `4186` 共同支撑十个工具。MCP 仅监听 `127.0.0.1:8772`，个人电脑通过 SSH 隧道使用；它不开放报告提交、实验启动或原件下载，也不改变下表业务 API 的飞书认证与共享边界。

| 操作 | 接口 |
| --- | --- |
| 获取名单、当前周次、日期和大小限制 | `GET /api/public` |
| 查周次与提交数、读取某周的成员摘要 | `GET /api/team`、`GET /api/team/<YYYY-Www>` |
| 看一周的全员记录及成员正文 | `GET /api/team/activity?week=…&member=…&date=…` 看日报，`?week=…&member=…&report=weekly` 看周报。省略周次则按服务时区选本周 |
| 查方向摘要和完整 Markdown | `GET /api/directions`、`GET /api/directions/<id>` |
| 获取自动整理的团队、方向、成员进展及状态 | `GET /api/progress-digest`，含逐条来源和原文摘录 |
| 下载团队共享报告原件与附件 | `GET /api/report-source/<daily或weekly>/<成员ID>/<日期或周次>`，附件在末尾加编号。限统一登录后的团队共享边界 |
| 点击起草 | `POST /api/report-draft`。使用本人飞书会话，JSON 为 member_id、kind（daily 或 weekly）、period（日期或 ISO 周次）。仅返回草稿四栏与节点采集时间，无依据时 fields 为 null |
| 提交周报 | `POST /api/uploads`（在线四栏 JSON 使用 member_id、week、fields。上传原件使用 multipart：`member_id`、`week`、`file`） |
| 查文件处理情况 | `GET /api/upload-status?member_id=…&week=…` |
| 提交日报 | `POST /api/daily/uploads`。JSON 正文用 `member_id`、`date`、`fields`。文件正文或附件用 multipart，正文在 `fields` JSON 字符串和 `file` 中二选一，附件重复用 `attachments` |

写入携带 `X-Requested-With: ResearchWeekly`。提交个人周报前用 `GET /api/report-template?member_id=…&week=…` 查标准模板，日报用 `GET /api/daily-template?member_id=…&date=…`。同内容重复提交返回 `200`，同一成员同一日期或周次的不同内容返回 `409`，需要更正时由维护人员保留旧原件并重跑相关周的汇总。入口部署在团队访问边界内，姓名登记用于归档。

记录接口同时返回 `daily_records` 和 `weekly_reports`，供人和 Agent 按日期或阶段阅读，含成员、四栏正文及授权范围内的原件链接。`weekly_timetable` 给出所选周及此前三周的周次与记录入口，历史条目只查索引和原件信息，不批量读取正文。大范围正文超过预算时保留条目，标记 `content_deferred`，可用成员详情链接继续读全文。`daily_week` 等是页面筛选参数，调用接口时仍按各自周次分别请求 `week`。

## 运行与维护

在 Linux 或 WSL 的 `research-progress-next` 目录运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m research_weekly.cli demo
.venv/bin/python -m research_weekly.cli serve
```

`demo` 使用 `config.demo.json` 与 `var/demo/`，生成可识别的演示报告。已有部署用现有配置直接 `serve`，按需用 `process-uploads --once` 处理原件，或 `summarize --week previous` 生成上一周摘要。`paths.members`、`paths.team`、`paths.knowledge` 和 `paths.state` 分别保存个人文件、团队摘要、共读说明和运行数据。迁移或备份时保留四个目录。原部署细节及兼容接口见 [历史部署说明](docs/archive/2026-10-31-weekly-workflow.md)。

页面按周次提供共享链接，先展示摘要和成员，再展开报告口径和来源。使用清楚的标题与原生输入组件，参照 [GOV.UK Service Manual 的界面写作](https://www.gov.uk/service-manual/design/writing-for-user-interfaces)和 [W3C 的可读内容设计指南](https://www.w3.org/TR/coga-usable/)。

### 本地运行 DeepSeek 汇总

复用 `process-uploads --once` 和 `summarize --week current`。在 `summary` 中设置 `mode: "api"`、`model` 和 `api_base`。本地兼容模型用回环地址，例如 `http://127.0.0.1:8000/v1`。远程 DeepSeek 用 `https://api.deepseek.com`，可配置 `deepseek-flash`，凭据从 `api_key_env` 指定的环境变量读取，例如 `DEEPSEEK_API_KEY`。现有服务通过私有 EnvironmentFile 注入。

正式总结采用 `deepseek-v4-pro`、`thinking: {"type":"enabled"}`、`reasoning_effort: "max"`、`max_tokens: 65536`。团队研究全景可在 `progress_digest` 中覆盖同名模型参数；换模型或总结策略会重建版本。仅保存最终有据摘要，推理过程不返回或归档。

远程方式须按团队授权单独开启 `summary.allow_remote_summary`（标准周报正文）、`summary.allow_remote_intake`（周报原件提取文本）或 `summary.allow_remote_progress`（团队近期进度）。默认关闭。周报图片原件只支持本地模型。[DeepSeek API 文档](https://api-docs.deepseek.com/api/create-chat-completion/)

### 团队进展自动更新

开启 `progress_digest.enabled: true` 后，每分钟收件任务会检查近 28 天共享日报、相交周次的周报、方向文书与人工分类快照。输入或框架版本变化时重新整理。团队、项目和成员可查进展、成果、阻塞、下一步和依据。模型须返回人工框架中的项目 ID，服务端按人工顺序生成分组与标题。缺乏归属依据的工作进入待归类，快照缺失时保留团队与成员记录并提示分类未同步。整理时对连续原文按本次输入编号，模型引用来源和片段编号，服务端从对应原件取出引文。来源或片段不相符时保留上一份成功的摘要。

`research_brief` 另给出研究大局、关键发现、共同瓶颈和验证优先级；建议与报告中已有安排明确区分，均附促成判断的报告来源。D3 记录图将日报按日、周报按周展示，可以回到原件；图中计数仅代表归档报告。

本次团队授权使用 DeepSeek 整理共享报告正文和方向文书；日报附件、周报原始二进制文件不进入进展模型。输出写入 `paths.team/progress-digest.json` 和同名 Markdown，旧版留在 `paths.state/progress-digest-history/`。首页和团队页在可见时每 30 秒读取。整理失败保留上一版并显示更新状态，默认 5 分钟后重试。可用 `refresh-progress --force` 手动重跑；源记录和成员归属保持不变。

### 项目与成果盘点表

进度总览的工作表预览、搜索和原件下载共用一份 XLSX。将附件按原名称放入 `paths.state/team-inventory/科研项目与成果盘点（含来源和负责人）.xlsx`，在已由门户保护的部署中开启 `security.team_reports_shared`。工作表由 openpyxl 只读解析。替换原件后，下次访问读取新内容。各工作表前两行依次为表名和说明，第 3 行为表头，后续行保留原 Excel 行号。

`GET /progress/api/team-inventory` 返回表名、列、记录数和卡片所用的成果关联。`/progress/api/team-inventory/sheets/<序号>` 按 0 起算的工作表序号读取，支持 `q`、`offset`、`limit`（1–100）和 `row`（原 Excel 行号）。`/progress/api/team-inventory/workbook` 下载原件。

候选记录的「归并后项目 ID」对应正式项目。对于尚待归并的候选，卡片只展示主机与登记目录完全一致、或主机与已核对成果的直接所在目录完全一致的来源线索。来源相互冲突时留在原表查阅。原表中的来源目录负责人和项目主力成员各自按原来源展示。

「关键成果和文件」与正式项目的已核对关系存放在工作簿同目录的 `material-links.json`，连同原工作簿作为私有运行资料维护。文件格式为 `{"version":1,"links":[{"project_id":"<正式项目 ID>","name":"<项目材料或模型成果>","host":"<主机或来源>","path":"<关键文件或目录>"}]}`，三个来源字段均直接复制原单元格内容。替换工作簿时，旧映射只对成果名、来源和路径全部匹配的记录生效；新增材料或路径变更需核对实际归属后更新对应条目。缺文件、冲突、未登记项目及未获确认的材料均可在工作表中查阅。

### 从飞书快照更新项目卡

1. 团队在飞书「模型能力主表」维护项目编号、分类、阶段、版本和主力。刷新指定源视图，待全部行加载后，用 `python -m research_weekly.sync_team_framework export --url <源视图> --out <快照文件>` 导出。同一视图打开多次时，加 `--tab-id <刚刷新的标签页编号>`，避免读取休眠页面中的旧分类。用 `python -m research_weekly.sync_team_framework install --config config.server.json --file <快照文件>` 安装。页面保留主表登记的顺序。
2. 节点采集器按注册目录读取实验清单、测量和可共享的结果说明。中心盘点程序合并已发布的成果目录、电子实验记录本和节点观测库。来源与正式项目的对应关系有歧义时，维护人员先在盘点表核对归属。项目用正式编号关联，实验用项目内的实验编号去重。
3. 在进度服务目录执行下方命令。盘点程序保留原有工作表，生成「项目卡片」「卡片实验」「卡片指标」「卡片图表」，将原图分块保存在隐藏工作表「卡片图像」。卡片程序读取整份候选工作簿，校验项目、实验、数据行和图像后切换版本。两个阶段共用一次刷新锁。输入相同时沿用上次版本，生成失败时继续提供已发布的工作簿。
4. 打开团队进度总览。筛选项目或进入项目详情，按页签浏览实验、图表及条件。维护人员可在独立入口核对同版 Excel。阶段或主力有误时修订飞书，实验或指标有误时修订相应登记或来源文件，再同步并刷新。

飞书项目名称可直接链接到 `/progress/#team?project=<归并项目ID>`。旧链接自动转到 `/progress/#project?id=<归并项目ID>`，显示对应项目详情。项目显示名可以修改，链接沿用稳定 ID。只有具名且已发布卡片的行才添加链接，占位行留空。安装新快照后刷新项目盘点，并逐项比对框架与项目卡的 ID、层级、板块和顺序。框架的修订号按内容计算，可用来跳过未变动的同步。

```sh
python -m research_weekly.cli --config config.server.json refresh-project-cards
```

默认模式 `extractive` 使用表内原文和确定的选取顺序，适合本地和离线维护。使用模型选编时设置 `project_cards.mode` 为 `api`，或在上方命令后追加 `--mode api`。两步默认继承 `summary` 中的 API 配置，可在 `project_cards` 单独覆盖 `api_base`、`model`、`api_key_env`、`timeout_seconds`、`max_tokens`、`thinking` 和 `reasoning_effort`，不影响周报设置。远程调用沿用材料共享设置，另需 `summary.allow_remote_project_cards: true`。

盘点阶段从登记目录的团队摘录中选原句，卡片阶段从同版工作簿中选综述和结果，再生成附带原句依据的项目摘要与介绍。摘要按动机、实验设计、数据、同条件基线比较和量化结果连贯叙述；这些是行文顺序，不新增五个小栏目。程序检查事实编号、逐字引用、数字和限制，阶段、实验与曲线点仍来自原始记录。每个项目首次调用失败后，把具体错误和失败内容反馈给 Agent，立即修改再生成，最多重试三次（共四次调用），网络或截断错误也在此上限内。凭据与配置错误直接停止。原文选择失败时退回已过滤的原句；正文仍失败时，优先保留可由当前事实重新验证的旧卡片，否则用同版工作簿原文展示，其他项目继续发布。不会把降级稿缓存成新模型成功稿，下次运行仍尝试恢复。正文最多三个项目并行，可通过 `project_cards.workers` 调整为 1–3。`--force` 可要求重新选编。DeepSeek 的简短卡片可独立配置 `thinking: {"type":"disabled"}`、`reasoning_effort: "low"`、`max_tokens: 4096`；这些设置不关闭任何证据校验。

`web/project-detail.js` 管理项目详情路由、页签和读取状态，`project-detail.css` 负责详情版式；`team-hierarchy.js` 提供目录卡片和各栏目内容，复用同一数据与图表组件。离开详情或主动刷新时丢弃页面缓存，迟到响应不能覆盖后来打开的项目。

`GET /progress/api/team/project-cards` 返回工作簿的 SHA-256 版本及项目清单。图片地址绑定同版工作簿及图片内容。图表使用 SVG，精确值以表格呈现，PNG/JPEG 原图随工作簿保存。已发布旧版工作簿仍支持读取明确归并的题项，运行刷新后即可获得完整卡片。后台读取和更新由 `project_card_inventory.py`、`project_cards.py` 和 `project_card_edition.py` 负责。

目录卡优先显示 `abstract.text`，说明实验为何开展、使用何种数据与方法、同条件基线和量化结果，并保留局限。卡内同时读取节点资源快照，显示各节点已测容量、扫描日期和缺测范围，不跨节点加总共享盘，也不把历史归档包大小当作当前占用。详情 `article.overview` 写项目研究摘要，`progress` 写当前判断与关键限制，`next_step` 写已有依据的下一步验证，后两项合并呈现。主要结果与完整结果页共用 `evaluation.groups` 的原值，代表评测选择不按历史最高分排序。当前材料未提供的数据明确标记缺失，不能补成 0，工程验收与临床效果分别解释。旧版无摘要时兼容原 `reading`。`state/project-card-reading-choices/` 为每个项目保存一份通过校验的中间结果，指纹绑定提示词、模型设置和输入事实。批次中允许明确记录的项目级降级，但网页始终只读完整发布版；缓存读取也重新校验，`--force` 会跳过缓存。新版 `editor_version=15` 要求新生成稿同时包含 `abstract / article`，并以整个项目的研究内容组织介绍，事实输入纳入完整实验条件与已关联的非空指标；数字允许去除末尾零、千分位逗号、百分号空格、明确计数的中阿拉伯数字互换和按显示精度舍入，重复值不重复占用数字篇幅预算，单位、正负号、指标名称和原文依据分别核对，不能把其他测量值改称准确率或 loss。迁移最大误差遗漏引用时可补齐本项目对应结果依据；模型效果指标的引用由 Agent 修正，避免跨实验借数。旧版工作簿新增结果工作表时使用未占用的组件编号，保留已有表格与手工内容。

`project_research_sources.py` 在摘要选句之外单独收集整个项目的背景与训练评测依据，写入工作簿 `research_context / training_evidence` 两个可追溯字段。背景优先使用人工项目登记和登记根内的项目说明，不把最新迁移记录当作整个研究目的。扫描器优先保留项目 README、aggregate、metrics、protocol，依赖环境和私人单样本输出不占团队来源名额。

可在私有 `state/project-research-sources.json`（`schema_version: 1`）登记已审阅的聚合来源。`sources` 按正式 `project_id` 和 `node` 绑定已有扫描根；`kind: quotes` 使用 `path / sha256 / quotes[{text,group}]`，每次核对文件签名与原句；`kind: json_metrics` 使用 `model_selector`、`bindings[{path,selector,other_selector}]` 和 `measurements[{selector,metric,unit,dataset,split,protocol,scope,higher_is_better}]`。selector 是 JSON 键路径数组；数值每次从文件读取，索引不能提供替代值。模型绑定失败、根目录归属不符或审阅原文变化时跳过该来源，原因写入 `project-research-source-status.json`。本次 S20 聚合记录按模型 SHA 与实际调用包关联，历史模型评测与独立新中心测试分别说明。

索引可设 `include_mlflow: true`，复用既有只读 Tracking 连接，逐项目查询最近最多 100 个完成运行、取最近两个含有效模型指标的运行，不按最高分选。运行名称、阶段或对照组明确标为 preflight、dry-run、sanity-check 等预检的记录不参与代表训练指标选择，正式 linear-probe 训练与 testset 评测仍保留。再次核对 `research.project_id`，保留运行、原指标名、数据划分、阶段、对照组与记录步数；没有规范实验编号的记录可作为带来源的训练依据，不强加到正式实验计数。原始 loss 与 accuracy 单独保留，不混为整体最佳效果。旧工作簿仍可读取。

提示词以整个项目的实际问题、总体方法和实测效果为主线，取消迁移验收示例。服务器 Agent 生成 `article.key_data` 简述主要结果；`project_evaluations.py` 把已核对的测量追加为独立图组，并使用这段生成文字替换旧缺测说明。不同数据集、划分和运行不会自动合并成同条件比较，比例保持原单位，不伪造准确率或 loss。沿用现有 UI 与既有每三天定时刷新。

对新录入的训练或探索实验，在运行目录的 `run-manifest.json` 填写稳定的 `experiment_id`，可补充 `experiment_name`、`experiment_type`（`training` 或 `exploration`）、`run_id` 和 `protocol`。历史记录可通过已有实验登记关联。一个实验多次运行计为一项；只有输出目录时计入扫描范围，实验类型缺乏依据时显示「待核实」。文件修改日期单独用于采集记录。

团队结果摘录标注来源节点和扫描日期。项目的登记目录有一部分不可读时，卡片仍使用已核实的材料，观测范围按节点列出已读、部分可读和未读的目录数。如沿用该目录上次核实的原句，卡片会标为历史摘录并保留当时的日期。快照文件整体丢失、损坏或结构异常时停止本次发布，保留上次工作簿。

服务器启用 `deploy/research-project-cards.service` 和同名 `.timer`，北京时间 **2026-12-05 04:00** 首次执行，此后严格每三天的 04:00 重新生成项目卡片，后续日期为 12 月 8 日、11 日等，跨月不重置。timer 每天 04:00 唤醒，`deploy/refresh-project-cards-scheduled.py` 按固定起点计算到期日；非到期日直接退出。实际执行使用 `refresh-project-cards --mode api --force`，同时绕过整版、正文和原文选择缓存，即使材料未变化也重新调用服务器模型。

整批模型整理共享 40 分钟预算，接近服务限时会停止新请求并逐项目降级，留出发布时间，避免无限重试。每项目诊断分别写入 `state/project-card-source-diagnostics/` 和 `state/project-card-generation-diagnostics/`，最多记录四次失败，不保存模型思考过程或凭据；整批发布回执在 `state/project-card-generation-status.json`，明确列出新生成数及降级项目。工作簿换版后，既有评测索引按同项目原句重新匹配事实编号并逐项目完整校验，数值、单位与条件不改；通过的图表继续展示并标出 `source_revalidated`，失败只隐藏对应项目，原评测文件不覆盖。API 的项目 `generation.status` 区分 `generated / cached / previous / source_only`，保留旧稿不代表本轮重新生成。

调度由服务器 systemd 执行，不依赖个人电脑。允许任务在 04 点内稍晚启动；`Persistent=false`，重启错过后不在白天补跑。可用 `.venv/bin/python deploy/refresh-project-cards-scheduled.py --config config.server.json --status` 只读查询下次实际生成时间。飞书快照仍按上面的导出和安装步骤更新，节点扫盘及快照导入任务保持各自周期。服务读取私有配置和凭据，产物保存在原有进度服务的状态目录。

项目背景先用日常语言说明实际问题与有依据的服务对象，再介绍必要方法；不生成“尚需补充的信息”区块或逐项缺测清单，仅在结果旁保留影响判断的必要限制。线上保留 `abstract/article` 兼容结构，缓存版本为 15；F1 名称中的 1 不计为测量值，实际数值和来源核验仍保留。

项目卡以只读方式查询实验索引。SQLite 使用 WAL 时可能需要在数据库旁创建共享内存文件，服务模板为采集器的 `/var/lib/rmp-experiment-collector/workspace` 预留了写入权限。自定义 `notebooks.capture_state` 的部署应在该服务的 `ReadWritePaths` 中指定实际索引目录。

### 实验记录本的数据来源

101 和 47 上，成员在训练项目内请 Agent「接入 lab-mlflow skill」。[技能入口](skills/lab-mlflow/SKILL.md)解释如何绑定及接入日常命令；[操作指南](deploy/knowledge/mlflow.md)说明训练、管理端归档和本地取回的关系。与项目一起维护的 `.research-notebook.json` 只保存项目编号，实际成员在每次启动时核对。 归属待确认时，服务器按当前 Linux 账号记录真实运行。可在原节点用 `lab-mlflow verify RUN_ID --store private --save` 回查并导出私有实验本。确认归属后，团队新运行按项目归档，历史记录由负责人审核后补录。

维护时用 [部署工具](deploy/install-lab-mlflow.py) 分发技能及同版本的 `tracking.py`。现有导入定时任务通过 `training_directory.py` 从登记目录、项目归并和成员表刷新双机共用的目录文件。47 的传输账户只允许从指定内网地址用固定公钥连接 101 的 5050；47 端监听回环。管理端 `mlflow_record.py` 将已接入运行的原生字段、逐页指标和递归产物目录加入终态实验本，读到的凭据字段作遮盖。新服务器安装顺序及验证见[本次验收记录](experiments/2026-12-02-lab-mlflow.md)。

记录本按项目与成员编号保存。正式项目与仍待归并的盘点项目分别建本，已核实的来源关联可在记录本中查阅。

未接入 MLflow 的项目也可保留连续的文件记录。在已登记的运行目录保存 `training_args.json` 或 `run-manifest.json` 中的训练配置、数据版本，训练程序继续写 JSON、JSONL、CSV，或 `train.log`、`training.log`、`trainer.log`、`metrics.log`。普通日志使用可辨认的字段，例如下面两行。采集器按 step 或 epoch 画曲线，按白名单保存数值、参数和明确写出的状态。缺少坐标时只能按完整文件中的记录顺序绘图，大文件尾部读取会标明覆盖范围。

```text
step=1 loss=0.9 eval_accuracy=0.72 learning_rate=0.0001
step=2 loss=0.6 eval_accuracy=0.76
Training completed.
```

每次扫描按文件签名增量解析，中心按内容摘要判断是否产生新版本。相同快照重复导入沿用现有版次。日志或参数改变后保留上一版，页面在「服务器实验记录 → 复核记录 → 记录变化」中按时间查看指标、参数、数据集和来源文件校验值。完整扫描发现目录消失时保留历史，局部读取失败时保留最近取得的材料并显示采集覆盖。

**目录追踪读取接口**

- `GET /progress/api/notebooks/<project_id>/<member_id>` 返回当前目录观测、MLflow 运行、手记及各自状态。`observations[].id` 定位一个节点登记目录，`revision` 表示该目录内容第几次变更。目录编号与 MLflow Run ID 分别保留，复跑目录时需用 `run-manifest.json` 里的 `experiment_id`、`run_id` 说明实验和运行归属。
- `GET /progress/api/notebooks/<project_id>/<member_id>/observations/<observation_id>/revisions` 按新到旧返回最近 10 版。`versions[]` 含 `revision`、`observed_at`、`updated_at`、`metrics`、`conditions`、`dataset`、`environment`、`sources` 和 `sha256`。`sha256` 校验这一版的结构化记录，`sources[].sha256` 校验实际读取的来源文件或已标明的日志尾部。`observed_at` 是采集时间，`updated_at` 是来源文件修改时间。
- 返回 `next_before` 时，在同一 URL 后加 `?before=<next_before>` 继续。成功返回的空页表示已读完，404 表示该项目成员下没有这个目录编号，403 表示当前工作区未开放团队记录，400 表示无效页码。历史接口沿用已有成员本范围和门户身份。

采集和导入沿用 `research-notebook-observe.service`、`research-notebook-import.service`。发布新解析器后更新两个节点的采集代码，再运行采集与导入服务。独立测试会真的执行一个小型脚本两次，随后走相同采集、入库和页面接口，校验曲线、参数、状态、重复导入、历史保留及成员归属。

```sh
python -m pytest -q tests/test_file_tracking.py tests/test_experiment_observations.py tests/test_notebooks.py
```

本地预览要复现目录采集结果，需要与共享索引配套的项目清册、成员编号和 `experiment-observations.sqlite3`。仅导入项目卡片或手记库不会带入实验目录。使用时间点快照时，在采集库同目录保存 `preview-capture-snapshot.json`，其中 `last_observed_at` 是最后采集时间，`captured_at` 是导出时间，均使用带时区的 ISO 8601 时间。预览页显示采集时间，并提供线上记录本入口。

### 项目卡的目录容量如何刷新

进入项目详情的「项目资源」，展开「主要文件夹与磁盘占用」可见节点、登记根目录、已分配空间、文件逻辑大小和占用最大的五个一级子目录。实验结论沿用原工作簿；容量来自独立带时间的只读快照，以人工项目 ID 关联。网页请求只读快照。缺路径、链接入口、局部不可读、达到预算及尚无核实目录分别展示。

维护人在私有工作目录执行以下步骤。输入是训练清册 directory.json、有效成果版 catalogue.json 和当前项目卡 API 响应 cards.json。补核映射 confirmed.json 是对象数组，每项含 node、path、project_id 和 evidence；没有补核映射可省略该参数。正式站使用状态目录内的 project-storage-confirmed.json 保存本轮补核依据。

```sh
python -m research_weekly.project_storage plan directory.json catalogue.json --cards cards.json --confirmed confirmed.json --output mapping.json
# 将同一份 mapping.json 交给两个节点，分别以普通读取账户运行对应的一行。
ionice -c3 nice -n15 python -m research_weekly.project_storage scan mapping.json 101 --output node101.json
ionice -c3 nice -n15 python -m research_weekly.project_storage scan mapping.json 47 --output node47.json
# 将两份回执交到管理节点。STATE 为进度服务已配置的私有状态目录。
python -m research_weekly.project_storage combine mapping.json node101.json node47.json --output "$STATE/project-storage.json"
```

每个根目录默认至多读取 200 万个条目，使用 Linux 已分配块计量。在单个根内按设备和 inode 合并硬链接，跳过链接目标和其他文件系统。卡片在同一节点去除嵌套目录后统计空间；不同节点可能连接同一共享卷，数值不相加。只将完整返回的两机同版扫描合并；节点失败时保留上一次快照。

每个根目录最多附带 80 项模型文件或共享数据、模型链接的元数据，包括路径、文件大小、采集时间与关联项目。扩展名仅用于标记候选权重；没有已登记参数量时显示“参数量待登记”，不由文件大小推算参数量。复用表示同一节点上有多个项目引用同一文件或链接目标，不代表不同文件内容相同。数据集名称也可来自已关联的实验记录，并保留实验编号。可选的 `--evidence` 向指定私有文件另写出大文件元数据；发布快照只含有界资源清单。完整字段与核对规则见平台设计文档的进度总览部分。

### 项目卡片里的图表

在进度服务的 Python 环境中，从可读取的团队共享盘安装图表，再运行项目卡刷新命令。下列命令在 `research-progress-next` 下执行。

```sh
python -m research_weekly.project_figures --config config.server.json --public-root /data/share/public
```

命令按已核对的项目目录重建当前图表清单，保存在 `paths.state/project-figures/`。目前包括以下材料。

- **S20 认知障碍筛查**。在 `dengjixuan/ad_s20_20261111/` 核对 `manifests/weights_runtime.manifest.json` 的组件体积、文件总数与 `acceptance.json` 中的校验数量，展示不同运行组件的存储需求。
- **空间音频定位与问答**。从 `liusizhe/rms-aqa-spatial-omni-20261025/runs/moss-w_only-s3407-C/metrics-step-*.json` 读取两个固定验证子集的聚合计数，按训练步数绘制 grounded Stage-2 准确率。分母或指标定义改变时，导入会提示重新核对。
- **AD 可解释性总包**。在 `dengjixuan/ad_explainability_20261128_v1/verification/` 核对 JUnit 测试记录与验收汇总，按套件统计通过数量。此图描述软件验收。
- **MOSS 分轨转写**。展示 `yanzicheng/MOSS/assets/Model_Architecture.png` 中 OpenMOSS 发布的基础模型架构，并保留发行包的 Apache-2.0 许可证。换图时须核对新版本及图源。

安装后的材料在下一次盘点时写入工作簿，保留在项目详情「原始依据 → 实验原图与逐条结果」。结果主页优先展示整体效果，架构、组件诊断、验收数量与训练细节不作为项目效果图。

### 独立评审预览

需要先评审再上线的改动在独立分支维护。预览部署使用独立代码目录、数据副本、配置和回环端口，不合并主分支，也不替换正式服务。`deploy/serve-preview.py` 是只读启动器：配置须有 `preview.snapshot_at`；四个 `paths` 目录及 `notebooks.capture_state` 必须位于该预览目录内；`notebooks.tracking_uri` 留空，实验读取复制的归档资料。复制 SQLite 时使用其 backup API，不能直接复制正在写入的数据库文件。

```sh
.venv/bin/python deploy/serve-preview.py \
  --config config.preview.json \
  --prefix /previews/project-abstract-20261203/ --port 18867
```

启动器拒绝写请求，显示快照时间，并将返回数据中的进度链接改写到同一预览前缀。公开访问仍须经过平台飞书登录；反向代理将独立的 `/previews/<名称>/` 转发到该服务，沿用服务器级 `auth_request`，不能添加匿名放行。预览不配置定时更新，不加载正式环境的模型凭据。系统服务将正式进度目录和采集目录设为不可访问，仅允许写入预览副本；页面刷新不会更新快照。评审完成后由维护者停用预览服务、撤下对应代理入口，再决定是否合并和正式发布。

### 项目整体效果与公开参照

`GET api/team/project-cards` 为项目附加 `evaluation`：按同一指标、数据集、划分和协议生成整体效果图。数值来自同版工作簿中的原始事实；`same_protocol` 图内可以比较已核对的本项目和基线，`single_result` 明确尚无同条件对照。准确率、AUC、MAE、召回和时延分别绘图；开发集、校准数据和独立测试不能混排。迁移或接口验收项目显示缺少效果评测，不把通过数量转成准确率。

状态目录的 `project-evaluations.json` 保存 `schema_version=1 / workbook_revision / projects`。读取前校验项目 ID、原文引文、指标数值、比较类型和外部 URL；工作簿换版或文件无效时不展示旧值。脚本数值校验不代替对测试名单、标签和评分脚本的语义复核。公开文献保留方法、数据集、划分、单位、发布时间、核对日期、链接和差异说明，均按 `context_only` 独立显示；未在同一协议复现时不计算“超过 SOTA”或排名。

项目维护者可在私有评测快照中设置 `overview_group_ids`，按顺序引用 1–4 个已有 `groups[].id`。这是一组评测的多个指标，必须共用数据集、测试划分、协议和项目方案；未知 ID、重复指标或不同条件的拼接均拒绝。未指定时，仅当全部评测条件一致才按登记顺序取最多四项，不按数值高低挑选；多任务、多方案或多协议项目保留全部结果，在概览用简要说明引导到结果页分别阅读。接口返回派生的 `overview_group_ids / overview_selection_note`，说明由程序生成，不写回为新的科学事实。维护者使用下方已有验证与安装命令更新选择，原有明确选择在同版快照中保留。

每个项目的 `evaluation` 可附 `key_data: {text, evidence}`，在「主要结果」中简明解释已登记的训练与评测结果。主要结果同时读取同一份 `groups` 中的原始指标，按数据集、划分、协议及项目方案保持分组；不同任务不能拼接成一个总分。没有可核对的效果数据时，用短句说明缺测。文件数量、接口测试数、模型维度、迁移误差和磁盘占用不用于补齐这一栏。

`text` 最多 220 字，`evidence` 使用同版原始工作簿的 `fact_id / quote`，核对数值及指标名称，详细引文放在「原始依据」。`engineering_only / not_reported` 项目只说明训练和评测指标缺测，校验拒绝用工程数量填充；所有项目均拒绝在该字段写入空间占用。未登记的数据不补为零、不借用其他项目的结果。旧版没有 `key_data` 时，使用已选评测及其条件说明；无效果数据则提示尚无可核对的训练与评测指标。容量和资源继续在「项目资源」页查看。

成果方向页整行展示方向路线和全部关联项目。自动“整体方法”优先读取方向 `method_overview` 并由 `method_source_ids` 追溯，旧版兼容 `route`，不再拼接模型版本或前三条实验；项目说明保留目标、路线、整体成果、评测范围和局限。右侧单实验代表图已取消，历史证据仍可读取。人工修订继续独立保存并核对来源版次。

方向进展说明不再重复显示「查看项目成果」链接行；入口集中在下方关联项目卡。`result_refs` 及其来源关系仍保留在数据和修订接口中，项目级说明继续保留原有入口。

成果管理首页的方向卡片展示「各方向的研究成果」，用简短段落概括方向的实际目标、整体成果和少量代表性评测数字，取消首页的「整体方法」「做到哪一步」两栏。服务器 Agent 从该方向的全部关联项目、最新已发布项目正文和有来源的训练评测记录取材；不同数据集的指标分别说明，不平均、不拼接为方向准确率。方向详情和人工修订继续独立保存。

方向正文由 `research_weekly/direction_card_edition.py` 生成，产物为状态目录的 `direction-card-edition.json`。每次 `refresh-project-cards --mode api` 发布项目后接续生成方向卡片，因此沿用服务器每三天 04:00 的任务。仅更新成果首页时可运行 `.venv/bin/python -m research_weekly.cli --config config.server.json refresh-direction-cards`，无需重新生成已认可的项目卡片。每方向失败后反馈具体问题，最多重试三次；按来源版本复用有效旧稿或退回有依据的项目结果，降级在运行报告中记录。


安装评测索引时，先通过 `project_cards.build_cards(workbook_path)` 导出未经过正文编辑的原始项目 JSON，再运行：

```sh
python -m research_weekly.project_evaluations \
  --cards private/raw-project-cards.json \
  --input private/project-evaluations.reviewed.json \
  --output private-state/project-evaluations.json
```

`--output` 必须指向本次目标部署自己的状态目录。网页 GET 只读取索引，不运行评测、不调用模型、不扫描服务器。预览中也必须使用自己的副本。
