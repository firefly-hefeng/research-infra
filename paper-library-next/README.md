# 论文管理 · 固定目录子模块

「研究前沿」在门户使用 `/#papers/frontier`，独立文献页使用 `#frontier`。两个入口共用 `web/frontier.js` 与只读 `/api/literature-digest`（兼容别名 `/api/frontier-edition`，`schema_version: 3`，支持 `?day=YYYY-MM-DD` 回看历史简报）以及多路标准 Atom 1.0 订阅源 `GET /api/frontier/feed.xml`（支持 `?scope=all|columns|daily`、`?direction=`、`?tier=S|A`），**100% 全自动出刊，无前端硬编码**。后台由 `paperlib/frontier_sources.py`（十源异构采集，白名单配置见 `paperlib/frontier_watchlist.json`）、`paperlib/frontier_covers.py`（**好主图 vs 标志性图片**区别化封面解析：严格屏蔽 HF 首页标题截图/模板文字卡与 PDF 首页文字截图；优先前缀流式解析 `arxiv.org/html/<id>` 与 Poppler `pdfimages`/严格 `Figure 1` 裁剪中的彩色架构/流程主图，经纯 Python PNG 像素色彩丰富度与语义质量门禁核验后以独立白底架构图区呈现；若无达标主图或非论文来源，优先采用真实机构博客编辑配图，否则自动回退至 8 张定制方向/类型标志性视觉图 `web/frontier-1..8.webp` 且同页零撞图；Wikimedia Commons 实景图默认关闭、可用 `PAPER_FRONTIER_WIKI_COVERS=1` 按需开启，统一同源缓存于 `.paperlib/frontier_covers/`）、`paperlib/frontier_columns.py`（双源「代表性文献」融合：团队本地高星与已精读库 + 每周近 5 年高被引经典/综述/基准；活跃度选拔 3–4 个焦点领域；遵循仓内 [frontier-columnist skill](skills/frontier-columnist/SKILL.md) 生成「内部科研小公众号」领域专栏并做素材哈希缓存）、`paperlib/frontier_daily.py`（按日归档「每日声学研究简报」：今日脉络、6 方向分布、三档阅读分级、评分排行榜、Paper Spotlight + 原论文插图、开源代码/权重/Demo/临床链接实测探测、亮点/短板一句点透与发布前只读质量门禁）、`paperlib/frontier_push.py`（可选飞书群自定义机器人早报卡片推送，未配 `PAPER_FEISHU_WEBHOOK_URL` 时默认静默跳过）与 `paperlib/frontier_curator.py`（30 天增量缓存 + `deepseek-flash` 快筛 + `deepseek-v4-pro` 精排与撰稿）生成版本化快照 `frontier_editions` 与 `frontier_daily_briefings`，由 `paperlib/frontier_cli.py` 与 `deploy/paper-frontier-{daily,briefs,weekly}.timer` 分层定时刷新。

首页（研究工作区之前）以**新闻头条封面 + 右侧 3–4 领域头条列表 + 底部「每日简报精读速览与领域快讯条」**呈现双轨精华，点击分别直达 `#papers/frontier?issue=<id>`（内部小公众号精排长文）或 `#papers/frontier?tab=daily`（每日声学研究简报，支持往期 30 天日历切换、原图放大查看与多路 RSS 订阅），并保留 `全量文献与代表库` 视图；点入任意单篇详情（`#frontier?item=<id>`）即可查看原论文配图与快捷「打开原文 ↗ / 查看 PDF ↗ / 收录到团队文献库」，并直接复用同一套 `LensReader` / `PaperLens` 精读管线（`GET/POST /api/community/frontier-lens` 与 `POST /api/community/frontier-import`）：若文献已在团队库中则直接共享 `paper_deep_readings` 缓存，否则自动拉取开放 PDF 或 arXiv HTML 由 DeepSeek 通读全文精读并持久化至 `frontier_deep_readings`（无开放全文时诚实基于公开摘要与元数据整理并明确标注）。所有封面均通过同源只读接口 `GET /api/frontier-cover/<canonical_id>` 下发，前端零内联 `style=` 满足严格 CSP（可通过 `PAPER_FRONTIER_REAL_COVERS=0` / `PAPER_FRONTIER_ARXIV_FIGURES=0` / `PAPER_FRONTIER_PDF_FIGURES=0` / `PAPER_FRONTIER_WIKI_COVERS=0` / `PAPER_FRONTIER_PROBE_LINKS=0` 细粒度开关外网抓图与探测）。请用 `frontier_cli status` 查看实际采用的模式、专栏数量、代表作数量、每日简报期号与失败来源；图谱保留旧书签入口。

[文献管理设计](../docs/design/papers/README.md)介绍收录、发现、初筛与精读。本页记录部署和操作步骤。[平台总体设计](../docs/design/README.md)

统一工作台的文献入口是 `/#papers/discover`。原有 `/papers/#…` 书签打开同一文献视图，管理页仍可从 `/papers/manage` 独立进入。

文献管理沿用科研工作台的侧栏和页签。成员可以切换「发现文献」「全部文献」「文献图谱」和「我的收藏」。发现页可搜索、上传、浏览团队推荐和研究专题。在专题区点「新建专题」可填写收录范围、设置精读问题并筛选已有论文。点论文标题或「查看精读」可在当前位置阅读，关闭后继续浏览原列表。已有的专题创建和论文阅读链接仍可打开对应弹窗。

PDF 和题录由现有论文库管理，团队 Star、私人标签和分类关系保存在同一个 SQLite 库中。前端无需构建。PDF 文本提取使用 Poppler 的 `pdftotext`。

工作台通过只读的 `GET /papers/api/home`（独立服务为 `/api/home`）获取最多三篇文献。返回的 `items` 只含在库论文的 `id`、`title`、当前团队推荐数 `stars` 和入库时间 `created`。`mode: "recommended"` 表示有团队 Star 且达到近期推荐分值的论文，按衰减后的热度排序。`mode: "recent"` 表示当前没有这样的推荐，改按实际入库时间展示最近文献。空库返回空数组。此接口只查询本地 SQLite。

论文库独立运行，PDF 和 SQLite 位于该服务的 `PAPER_ROOT`；成员从[平台文献管理](https://rmp.wuwangwo.top/papers/)进入。

`/api/home` 的 `week` 覆盖上海时间本周一零点至请求时刻，`id` 为 ISO 周号。`new_count` 统计当前可见馆藏中 `papers.created` 落在本周的不同论文；可见记录缺少可解析的入库时间时返回 `null`。`recommended_count` 统计至少有一位成员在本周首次点过 Star 且当前仍在推荐的不同论文。多人推荐同一篇只计一篇；撤销后排除，当周再次启用沿用首次 Star 的时间。往周已点过的 Star 本周重新启用，仍归首次推荐所在周。空库两个计数均为 0。

## 启动与使用

需要 Python 3.9+（Linux 建议 3.11+，并安装系统时区数据）和 Poppler。macOS 可 `brew install poppler`；Debian/Ubuntu 可安装 `python3 poppler-utils tzdata`。

在本目录运行：

```sh
python3 manage.py serve
```

访问 http://127.0.0.1:4186 浏览论文，管理入口为 `/manage`（统一平台中为 `/papers/manage`）。统一平台沿用飞书登录，可阅读的原件按导入许可提供。整理、配置和团队笔记使用管理入口。停止服务按 Ctrl+C。所有应用数据位于论文根目录内，代码目录没有隐藏依赖于其他项目的运行状态。

1. 把 PDF 放到 `papers/inbox/`，可以有子目录；大文件先用 `.part` 后缀复制，完成后再改为 `.pdf`。
2. 进入管理页面的“整理工作区”，在“待整理区”点击“扫描新文件”。也可运行 `python3 manage.py scan`。
3. 给你的 agent 指定 [paper-curator skill](skills/paper-curator/SKILL.md)，按 skill 读取原文并生成卡片，通过 `commit` 校验入库。
4. 首页最多展示六篇，可切换近期热度、团队推荐数或随机发现。一个成员对同一篇论文记一个 Star，可附 140 字荐语。Star 的权重在前三天保持为 1，此后每三天减半；入库 48 小时内额外加 0.45 分。荐语以成员身份公开，私人标签仅本人可见。
5. 分类内可按标题、作者、DOI（含完整链接）、内容和标签搜索，管理页面也可搜索团队笔记；可叠加标签和年份筛选，“清除筛选”保留当前分类。分类侧栏可直接切换方向，手机端使用分类下拉框；列表每页 12 条，支持卡片和列表视图。分类、筛选和页码写入 URL hash，支持刷新、分享与浏览器返回。点击论文查看详情、引用和 PDF；点击“研究分类”回到首页。阅读页收藏保存在当前浏览器，管理页使用原有团队收藏和笔记。
6. 管理页面可导出目录 JSON。PDF 通过原件下载，目录 JSON 不包含 PDF 二进制。

平台支持 **Agent 优先并降级 API、仅 Agent、仅 API** 三种整理方式。实际接入状态以页面“整理设置”为准，定时任务默认关闭。浏览器中的卡片来自持久数据库。

### 成员专题与全文深度精读

- **6 个团队官方研究方向与动态热门标签**：系统预设精神心理与情感计算（`psych`）、神经认知与多病种语音（`neuro_speech`）、通用语音表征与副语言生成（`representation`）、音频大模型与记忆推理（`audio_llm`）、临床干预/数字疗法与监管（`intervention`）及语料管道/基准与综述（`data_review`）。成员上传的单篇论文、文件夹或 ZIP 文档都会自动归入匹配的研究方向，不干扰他人的个人专题。页面「热门主题标签」依据当前团队进度中的研究方向与真实文献关键词实时汇总，排除历史旧分类词污染。
- **成员专题默认封闭与建夹即上传**：点击「新建专题」只需填写专题名称、收录范围并选定视角，无需手写精读问题；支持在创建窗口直接拖入或上传多份 PDF、整个文件夹或 `.zip` 压缩包（ZIP 上限 128 MiB、单份 PDF 上限 64 MiB，自动去重，新上传原件默认对已登录团队成员可读，亦可选勾限阅）。仅创建者主动上传或手动从存量库挑选的论文才会进入成员专题，系统绝不会自动塞入他人论文。
- **全文通读深度精读（一文一份持久化缓存）**：点开论文详情后，前端自动查询精读缓存；若此前未生成，则在后端提取完整 PDF（含 `[Page N]` 页码，超长时优先精简末尾参考文献）并交给 DeepSeek 官方 API（默认 `deepseek-v4-pro` 深度推理）通读全文，生成包含核心洞见、开源核查、具体输入/输出样例、评估指标口算、方法本质创新、红旗可信度体检与启发建议的 Markdown + LaTeX（本地 KaTeX 渲染）报告并永久写入 SQLite；同一篇论文首次生成成功后，所有成员打开时都读取这份记录；首次生成遇到临时故障时，可在详情页重试。设置 `PAPER_LENS_PROVIDER=deepseek-hosted` 与 `PAPER_LENS_API_KEY`（或本机回环 `PAPER_LENS_BASE_URL` + `PAPER_LENS_MODEL`）即可启用。
- **发现文献「库内 + 库外」混合推荐（`#discover`）**：「推荐阅读 → 近期推荐」默认呈现 **4 篇团队库内 + 2 篇库外前沿**混排（点击「换一批探索」同步轮换库外候选；「最多人推荐 / 我的标签 / 随机选读」保持纯库内）。后端按 6 个官方团队研究方向与「团队进度」实时词条每 24 小时后台单飞更新一次 OpenAlex / PubMed / arXiv / Europe PMC 外部池并经 DeepSeek 分层 7 维精排写入共享缓存，绝不阻塞首屏且**绝不自动入库**；成员点击库外卡片标题可先预览 7 维拆解与 V4 Pro 中文分析，点「一键入库」或「入库并精读 →」时再实时安全拉取开放 PDF（无开放 PDF 则回退题录）归入匹配研究方向并自动启动 DeepSeek 全文精读，亦可在 `•••` 菜单独立标记「暂不看」。
- **文献初筛 Agent（`#screen`）**：在「文献初筛」标签输入自然语言调研需求，可选**均衡模式 / 临床循证优先 / 前沿追踪优先**权重方案与是否启用引文扩展，Agent 分阶段运行：**① `deepseek-flash` 拆解纳入/排除口径与中英文检索词 → ② 五源并发召回（团队库 + OpenAlex + PubMed + arXiv 相关性/最新日期双路 + Europe PMC 含 bioRxiv/medRxiv 预印本）并按 DOI/标题去重 → ③ `deepseek-flash` 批量初筛与 OpenAlex 1 跳引文滚雪球扩展 → ④ `deepseek-v4-pro` 结合 7 维可解释量表（含缺失维度免罚重归一化、S/A/B/C 分档、逐条 `✔`/`✖`/`？` 准则核对与证据等级标注）输出全景速览、分时长阅读路线、推荐卡片、横向对比矩阵与可折叠 PRISMA 审计日志**。初筛历史按飞书账号隔离存储，外部论文**绝不自动入库**，成员确认后可单篇或批量按需导入开放 PDF / 完整题录并可选一键建专题。

文献初筛在同一纳入等级内按团队 Star 微调阅读顺序。每个有效 Star 为排序加 1 分，最多加 3 分。结果卡仍显示原始七维评分。

统一开发入口使用本机演示成员。单独部署时，成员操作通过 `PAPER_MEMBER_AUTH_PORT` 对接同机平台认证，支持网关可信头 `X-RMP-Member-Name` 或 `PAPER_MEMBER_NAMES` 显示成员姓名，并通过 `PAPER_PROGRESS_API_BASE`（如 `http://127.0.0.1:8766`）同步团队实时研究方向。

## 文献委员会如何维护发现与阅读

### 方向文献简报

神经语音、通用声音表征、音频大模型和语料基准四栏要求原始标题或摘要包含声音、言语或具体声学任务依据，供 Agent 回查 `speech_evidence` 的字段与关键词。题名只讨论步态、胸部 CT 等其他模态时，背景中顺带提及语音不会使其进入这些栏目。

发现页的「文献简报」按当前登录成员在团队项目表的归属，匹配项目名称、板块与用途对应的研究方向。无需订阅。个人栏只收录有明确出版日且位于最近 30 个自然日的论文。全员精选在每个有 A/S 级候选的大方向中选一篇；排序依据是现有文献雷达评分。论文保留来源、出版日期、预印本标记和推荐理由；日期不全、方向未匹配、源不可用或本期尚未刷新时如实展示。

文献进程每分钟检查上次成功刷新的时间，满 24 小时后自动查询。检索规则首次升级时，调度器先显示旧期，再主动执行一次新规则。OpenAlex、PubMed 查询近 30 天，arXiv、Europe PMC 补充前沿和较长时间的代表作。每次成功刷新在同一 SQLite 事务中留存一期和对应检索版本，失败后网页沿用上一期并标记来源缺口。团队共享简报的 HTTP 入口为 `GET /papers/api/literature-digest`，加 `?direction=audio_llm` 可限选方向近作。响应的 `directions` 给出可用 ID，`recent` 和 `team_picks` 分别为近期论文和全员精选。个人入口 `GET /papers/api/community/literature-digest` 沿用本人网关会话，不接受成员名参数。此功能发布在站内。

在[文献图谱](https://rmp.wuwangwo.top/papers/#graph)从方向进入论文，点主题或作者署名查找关联论文。搜索涵盖方向、主题、署名和论文标题。图中按组抽样，旁边的列表可读完全部匹配项。拖动或用方向键旋转，加减键缩放；键盘可沿列表进入每个节点和论文详情。选中节点的地址可直接分享给已登录成员。

Agent 用现有成员会话读取 `GET /papers/api/graph`。返回 `schema_version: 1`、节点 `nodes[{id,kind,label,year?}]` 及关系 `edges[{source,target,fields}]`。节点类型为 `paper`、`direction`、`topic`、`byline`。每条边由方向、主题或原始署名指向一篇论文，`target` 即目录中的 SHA-256。沿 `fields` 到同一篇 `/papers/api/catalog` 记录核对；作者关键词附带的页码与引文在 `insight.author_keywords.evidence`。导读主题、卡片标签和继承题录标签分别标出。分类修订以精读卡为准，与分类相同的继承标签只计入方向。作者栏按原署名匹配，复合署名保留整段，不据同名推断人员身份。星图的位置只有排版意义，引用关系须另有原文记录。

| 评审角色 | 日常工作 | 复核依据 |
| --- | --- | --- |
| 学术与题录 | 核对 DOI、作者关键词、版本、原文页码和引用范围。 | 保留内容哈希、题录来源和许可；摘要或正文缺失时照实显示。 |
| 阅读与发现 | 从方向进入分类，检索 DOI，沿论文详情中的相关阅读寻找下一篇。 | 相关阅读按共同关键词或主题的数量排序，最多展示三篇；每篇列出匹配词。同词仅用于导航。 |
| 图谱与证据 | 抽查高频词及跨方向主题，以论文 ID 追到来源字段。有误时在题录或精读卡修订。 | 核对作者关键词的原文、未分类论文仍可检索、同一论文重复标签只计一次；发布时走一遍手机与键盘阅读路径。 |
| 集成与访问 | 复核目录、管理 API、原件阅读范围和更新前后的草稿。 | 用隔离论文库检查未登录、受限原件、可读原件和管理写入，并在桌面及手机实测。 |

以上为工作角色。新增材料沿用原收件目录、整理任务和逐页证据校验。发现入口直接读取当前题录，主题或卡片更新后随页面刷新生效。[本次合并和验收记录](experiments/2026-11-21-literature-merge.md)

## 目录结构

```text
papers/
├── inbox/                         待整理区
├── library/<主分类>/<年份>/<论文题目>/
│   ├── paper.pdf                  校验后的原件
│   └── card.json                  已校验论文卡片
├── duplicates/<SHA256>/           重复副本，保留不销毁
└── .paperlib/
    ├── catalog.sqlite3            权威目录、个人笔记、收藏、任务日志
    ├── text/<SHA256>.txt           保留换页符的正文缓存
    └── *.lock                     跨进程互斥锁
```

首次兼容根目录已有 PDF 时执行 `python3 manage.py import-root`，它复制到 inbox，保留原文件。普通扫描仅查看 inbox，避免重复扫描整个服务器。内容 SHA-256 唯一，相同内容只创建一张卡片；不同 PDF 版本不会按题名自动合并。入库前验证哈希、证据、复制结果；数据库写入成功后才移走 inbox 副本。已入库卡片再次提交保留原归档位置、收藏和笔记。分类修订以卡片为准，不自动迁移旧目录。

论文独立目录按卡片中的正式题目命名，同一分类、年份下重名时依次为 `论文题目`、`论文题目（1）`、`论文题目（2）`。现存文件、目录、符号链接及数据库保留的路径均算占用，大小写和 Unicode 规范等价的名称也避让。标题中的路径分隔符及不适合文件名的字符替换为空格分隔的短横线，超长目录名截断到 200 个 UTF-8 字节再加编号；卡片保留完整题目。PDF 仍叫 `paper.pdf`，卡片仍叫 `card.json`，内部论文 ID 和去重继续使用 SHA-256。

旧哈希目录可在停止服务和整理进程后运行 `python3 manage.py migrate-titles` 迁移。命令会先校验 PDF、备份 SQLite，并在 `.paperlib/migrations/` 保存旧/新路径映射；然后重命名目录并更新数据库路径，不改动 PDF、卡片、笔记或收藏。普通执行错误会回滚；若被强制中断，按映射和数据库备份核对恢复。重复运行会跳过已迁移的目录。后续修改卡片标题仍保留首次归档位置，不自动再次改名。

## 论文详细解读

详情分别展示原文列出的作者关键词和整理者归纳的主题标签。有独立摘要时，按网页宽度排版并放在中文导读前。中文导读说明研究问题、方法、主要发现及有原文依据的局限。导读注明基于摘要、部分页或全文，并附可定位到 PDF 页的原文依据。历史导入的短说明保留为“索引简介”，不再冒充完整摘要。

已有题录可通过独立导读补全内容，无需重新分类或移动 PDF。导读存入 SQLite 的 `paper_insights` 表，关联 PDF 内容哈希；原卡片、分类、收藏和笔记保持不变。具体字段和证据规则见 [导读契约](skills/paper-curator/references/insight-contract.md)。

```sh
python3 manage.py --root /path/to/papers extract-insight <论文ID>
python3 manage.py --root /path/to/papers commit-insight <论文ID> /path/to/insight.json
python3 manage.py --root /path/to/papers import-insights /path/to/json-folder --check
python3 manage.py --root /path/to/papers import-insights /path/to/json-folder
```

批次目录使用 `<论文ID>.json` 文件名。`--check` 校验证据但不写入导读；正式导入逐项保存，相同内容重复导入不会更新。正文缓存位于 `.paperlib/insights/source/`，批次结果位于 `.paperlib/insights/import-<批次ID>.json`。摘要和引文须与 PDF 指定页匹配；这类校验不能判断总结是否准确、摘要是否完整，提交前仍需阅读核对。没有摘要的补充材料或规范文件须写明原因，不能将正文片段伪装成摘要。

导读提取对缺少文本层的英文扫描件可使用 Poppler 和 Tesseract（含英语数据）进行 OCR，仅在显式执行导读命令时触发，支持最多 30 页；页面会标注文字识别来源。OCR 可能误识别，提交前需对照扫描页核对。原有定时整理流程不会因此自动执行 OCR 或重整已有文献。

详情采用文章式布局，提供阅读目录、研究速览、核心摘要、贡献、背景与问题、方法、实验设计、结果分析与对照表、讨论局限、复现要点和原文资源。只展示卡片中已有的内容；旧卡片继续可读，不因为格式升级而自动生成或重整。

在已归档论文内点击“生成详细解读”（已有解读时为“更新详细解读”），才会按当前通道设置调用 Agent / API。只读取这一篇原文，不扫描待整理区或处理其他论文。页面显示进度并自动刷新，保留笔记草稿。成功后保留原归档位置、收藏和笔记；失败则保留完整旧卡，原因写入任务日志。更新还会检查已有非空解读字段不被遗漏。

可选 `reading` 字段与表格/资源的格式见 [卡片契约](skills/paper-curator/references/card-contract.md)。每个有值的章节都需要对应原文证据；章节下的引用可定位到摘录，再打开对应 PDF 页。链接来自原文，系统不会把它标记为已验证开源或已完成复现。选读长论文仍标记待核对。

## 整理日志在哪里

通过网页“开始整理”或“生成 / 更新详细解读”、每日调度或 `python3 manage.py run` 发起的批次，记录在论文根目录 `.paperlib/catalog.sqlite3` 的 `jobs` 表中。包含任务开始/结束时间、状态、成功/失败篇数，以及逐篇 Agent/API 尝试、切换原因和错误。页面“整理记录”展示最近 40 批，历史记录仍保存在数据库。新任务同时保存独立日志 `.paperlib/jobs/job-<任务ID>.json`，每篇处理后更新进度；失败的卡片及校验诊断保存到 `.paperlib/jobs/job-<任务ID>/<论文ID>-<通道>-<尝试次数>.json`。文件权限 0600，已知 API 密钥会脱敏，不保存请求头或整份请求正文。旧任务的失败卡片无法补回。

手动 `scan`、`extract`、`commit` 的结果输出到命令行，不生成 `jobs` 批次记录。服务自身的 HTTP/运行日志输出到启动终端；systemd 部署时用 `journalctl -u paper-library -f` 查看。Agent 的原始 stdout/stderr 和 API 原始响应不会作为持久日志保存。

## 给 agent 的接口

```sh
python3 manage.py init
python3 manage.py scan
python3 manage.py list
python3 manage.py extract <64位论文ID>
python3 manage.py commit <64位论文ID> /absolute/card.json
```

部署到其他路径时统一设置 `PAPER_ROOT=/srv/papers`，或每个命令都使用 `python3 manage.py --root /srv/papers ...`。skill 是随项目交付的自包含文件夹，可由 agent 显式读取，也可复制到其技能目录；本轮未改用户全局 skill 配置。

卡片的作者、年份和贡献都需要原文依据。校验器核对引用实际存在于指定 PDF 页；这种校验不等于语义正确性审稿。无作者、无年份、版本冲突等情况可保留为“待核对”。OCR 不在当前版本范围，扫描件会明确报错并留在队列。

## Agent 与自定义 API 双通道

`PAPER_AGENT_COMMAND` 是 **JSON 参数数组**，不经 Shell。该命令从 stdin 接收任务 JSON，其中包含 skill、卡片契约、已有标签、论文 ID 和带页码正文；stdout 只能输出单个卡片 JSON；日志输出到 stderr。它是操作者提供的真实 agent 包装命令，不是本项目内置模型。

环境示例见 [.env.example](.env.example)。Agent 命令与调度环境变量修改后需要重启服务：

```sh
export PAPER_AGENT_COMMAND='["/absolute/path/to/your-agent-wrapper"]'
export PAPER_SCHEDULE_ENABLED=1
export PAPER_DAILY_TIME=03:00
export PAPER_TIMEZONE=Asia/Shanghai
python3 manage.py serve
```

也可以在页面的“整理设置”中填写 API Base URL、模型名称和 API Key。接口采用 OpenAI 兼容的 `POST <Base URL>/chat/completions`；例如 Base URL 填 `https://api.example.com/v1`，不要重复填写 `/chat/completions`。支持无密钥的本地服务。API 从服务器直接连接，不继承 Shell 代理，不跟随重定向；浏览器只与论文平台通信。

三种模式：

- `auto`（默认）：逐篇优先使用 Agent。未配置、无法启动、退出异常、超时、JSON 无效或卡片证据校验失败时，尝试已配置的 API。两条通道按顺序执行；Agent 成功就不调用 API。
- `agent`：只调用 Agent，失败后保留论文。
- `api`：直接调用 API，不启动 Agent。

API 和 Agent 都使用同一份 skill、卡片契约、页码正文及已有标签。平台统一校验后归档；磁盘、文件提取或数据库错误不触发模型降级。生成输出或卡片校验失败时，将具体错误和上一版卡片反馈给同一通道，最多修正一次；网络、鉴权、启动错误不作修正重试。API 也失败时保留待整理文件。任务记录包含各通道成功数、切换次数、每篇的尝试顺序及错误原因，校验通过后只提交一次。

API 默认请求 `response_format: {"type":"json_object"}`。若服务或模型不支持，可在页面取消“请求 JSON 模式”；无论是否启用，响应正文都必须是单个合法卡片 JSON，不接受 Markdown 围栏。模型拒绝、输出截断、HTTP 错误和无效卡片都会明确失败。JSON 模式只能帮助保持格式，不能保证卡片语义正确。[接口文档](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

页面配置保存在论文根目录 `.paperlib/providers.json`，文件权限为 `0600`，包含明文密钥；服务器备份应保护这个文件。设置接口只返回“是否已保存密钥”，不会返回密钥本身。密钥输入留空表示保留，勾选清除则删除；不保存到浏览器 localStorage。API 错误不记录服务商原始响应。管理入口的共享密码或平台登录权限只提供给可信使用者，日常阅读使用只读目录。

页面保存的通道配置优先于对应环境变量，对下一批任务生效，当前批次使用启动时的配置。保存不会主动启动整理；之后由“开始整理”、CLI 或已启用的调度触发。首次也可使用以下环境变量配置 API：

```sh
export PAPER_PROVIDER_MODE=auto
export PAPER_API_BASE_URL=https://api.example.com/v1
export PAPER_API_MODEL=your-model-id
# PAPER_API_KEY 通过受保护的环境文件或页面填写，不要写入仓库。
export PAPER_API_TIMEOUT=120
export PAPER_API_JSON_MODE=1
export PAPER_AGENT_TIMEOUT=600
```

无需每天重启服务。后台每 20 秒检查一次调度；当天时间已过而尚未触发时补一次，同一日期记录一次尝试。手动点击“开始整理”或执行 `python3 manage.py run` 也可触发。服务需持续运行，由实际部署的 systemd 单元维护，见[部署说明](deploy/README.md)。不要再同时叠加 cron。单批最多 50 篇，Agent 默认超时 600 秒、API 默认超时 120 秒（均可设为 1–600 秒）；失败项目保留，下一批可重试。中断后再次执行会以文件哈希跳过已成功项。正文按物理 PDF 页拆为带 SOURCE 编号的连续片段，自动输入上限为 160,000 字符（含标记）。长论文优先提供前 12 页、结论/讨论/实验/局限标题所在页及其后页，再按顺序补齐预算；保留原始页码并记录覆盖范围。只要有遗漏就强制标记待核对，可用手动 skill 分段读全文后补齐。模型优先用 source_id 引用片段，由平台填入逐字原文及页码，继续执行严格校验；不使用模糊匹配放行伪造引文。

agent 是服务器管理员选择的外部可执行程序；它拥有其运行账户的权限，本系统的目录校验不是该程序的操作系统沙箱。建议让服务与 agent 使用仅能访问论文库的独立账户。若接入远程模型，论文正文会由 Agent 包装命令或 API 通道发送给配置的模型服务。

## 服务器部署

参见 [部署说明](deploy/README.md)。默认只监听本机。远程监听要求至少 12 位 `PAPER_PASSWORD`，并设置访问地址 `PAPER_PUBLIC_ORIGIN`。管理入口使用共享密码或已有反向代理认证；它不是多人角色权限系统。管理页面中的收藏和笔记仍保存在同一论文库，只读目录不返回这些数据。

阅读接口 `GET /api/catalog` 返回题录、导读和来源限定，不含服务器路径、笔记、团队收藏、任务日志和模型配置。`GET /api/papers/<id>/pdf` 支持已登录成员读取允许的 PDF 和页内 Range。继承 `fulltext_policy: restricted` 的条目只提供题录及允许展示的资料，本地原件接口返回 403。可读性以 `fulltext_available` 为准，缺失原件返回 404。

管理 HTTP API：`GET /api/state`（含 `access.can_manage: true`）、`GET/PATCH /api/settings`（通道配置，密钥只写不读）、`POST /api/scan`、`POST /api/run`、`POST /api/papers/<id>/reading`（仅更新指定归档论文）、`PATCH /api/papers/<id>`（notes/favorite）、`GET /api/export`、`GET /api/skill`。这些接口仍要求管理认证；启用密码后先通过 `POST /api/login` 获取 HttpOnly 会话 Cookie。写入要求 JSON 和 `X-Paper-Library: 1`，并拒绝跨站 Origin。线上所有接口均继承飞书认证。未知文件路径及符号链接不会被开放。

## 备份、边界与测试

停服务并确保无 agent 正在整理，再复制**完整 papers 目录（包括隐藏的 .paperlib）**。恢复后设置 PAPER_ROOT 并启动即可。单独复制 library 下的 card.json 不包含个人笔记和收藏，不能替代完整备份。

扫描跳过符号链接与最近 3 秒仍在写入的文件；单个 PDF 上限 256 MiB，文本缓存上限 8 MiB。仅允许同一根目录运行一个服务。磁盘文件被其他程序删除时，页面提示原件缺失。请不要在任务运行时从外部改写归档目录或数据库。一个管理密码对应共享管理权限；尚不支持每人独立服务端笔记、权限分组、通用多语言 OCR、语义向量检索和远程上传。

```sh
python3 -m unittest discover -s tests -v
node --check web/app.js
node tests/test_bibliography_ui.js
node tests/test_discovery_ui.js
node tests/test_ui_contract.js
```

测试使用临时目录和临时服务端口，不污染真实论文库。涵盖归档哈希、重复副本、错误证据、缺年份、符号链接、路径越界、未完成写入、文件变化、笔记持久化、CLI、agent 成败日志、并发锁、HTTP 登录、跨站校验和 PDF Range。阅读测试覆盖未登录访问受控、历史导入原件按许可拒绝读取、目录敏感字段剔除、管理接口仍需认证，以及原文缺失或符号链接返回 404。双通道测试还覆盖优先级、超时降级、证据校验降级、无效响应、密钥持久化与不回传、重定向拒绝，以及归档异常不重复调用。测试使用本机模拟 API，不会访问真实模型服务。

前端交互测试覆盖首页分类与题录、随机推荐不重复及刷新稳定、换一批、分类链接恢复、搜索与筛选、未保存笔记保留，并验证独立入口和 `/papers/` 子路径。新增测试覆盖 336 条记录与 26 个分类的分页完整性、深链页码、设置加载失败重试、关闭/重开与保存竞态，以及真实 HTML 的节点与类型契约。界面改动不需要重新整理现有论文。
