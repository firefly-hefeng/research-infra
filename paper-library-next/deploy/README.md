# 文献模块部署

线上网页、目录、PDF、管理页和写入接口共用平台的飞书验证。保留已有 `/papers/api/` 代理和 `/papers/` 静态目录，后端仅监听本机（默认 `127.0.0.1:4186`）。旧名 [public-reading.nginx.inc](public-reading.nginx.inc) 补充了管理页的静态路由，所有路径继承已有网关。更新前检查现网的精确匹配位置，避免旧配置另行开放 PDF 或目录。

## 入口与访问控制

阅读入口为 `/papers/`，整理入口为 `/papers/manage`。目录读取 `GET /papers/api/catalog`，按需读取允许的原件。导入标为 `restricted` 的资料保留题录和来源，下载接口返回 403；成员通过网页上传的新 PDF 默认标记为 `public`（团队登录成员可读），勾选限阅选项时保存为 `restricted`。管理接口继续使用原有平台认证和服务端验证，分享目录链接不会附带登录信息。

## 云端上线必须核对的 Nginx 与环境变量配置

1. **Nginx 上传体大小与超时覆盖**：
   平台全局通常限制 `client_max_body_size 2m`。为支持网页单篇 PDF（≤ 64 MiB）与 ZIP 压缩包（≤ 128 MiB）批量导入以及本机 DeepSeek 精读接口，请参照 [public-reading.nginx.inc](public-reading.nginx.inc) 注释中的示例，在 Nginx 中为 `/papers/api/community/upload` 继承与 `/papers/api/` 相同的 `auth_request` / `proxy_set_header` 配置并设置：
   - `client_max_body_size 130m;`
   - `proxy_read_timeout 300s;`
   - `proxy_send_timeout 300s;`
   并为 `/papers/api/community/` 设置 `proxy_read_timeout 180s;`。
2. **推荐环境变量（systemd / 进程环境）**：
   - `PAPER_ROOT=/data/rmp/papers`（指向线上论文根目录）
   - `PAPER_PUBLIC_ORIGIN=https://rmp.wuwangwo.top`
   - `PAPER_MEMBER_AUTH_PORT=<平台内网成员校验端口>`，可选 `PAPER_MEMBER_NAMES=<JSON 映射>`；若网关注入可信响应头 `X-RMP-Member-Name`（URL 编码），服务会自动解码成员显示名。
   - `PAPER_PROGRESS_API_BASE=http://127.0.0.1:8766`（仅本机回环；用于实时同步「团队进度」中的研究方向词条，生成动态热门主题标签；不可达时自动降级为官方研究方向关键词）。
   - 使用 **DeepSeek 官方 API 全文深度精读**时，设置：
     - `PAPER_LENS_PROVIDER=deepseek-hosted`
     - `PAPER_LENS_API_KEY=<DeepSeek API Key>`（通过服务受保护环境文件注入）
     - `PAPER_LENS_MODEL=deepseek-v4-pro`（省略时默认即 `deepseek-v4-pro`，`PAPER_LENS_BASE_URL` 固定路由至 `https://api.deepseek.com/v1`）
     - 可选参数：`PAPER_LENS_REASONING_EFFORT`（默认 `high`，支持 `low`/`medium`/`high`/`max`/`off`）、`PAPER_LENS_MAX_TOKENS`（思考模式默认 `32768`）、`PAPER_LENS_TIMEOUT`（默认 `360` 秒）。
     - 打开论文详情若尚未命中 `paper_deep_readings` 缓存，会自动提取库内 PDF 完整正文（含 `[Page N]` 页标；超长时优先省略参考文献）送交 DeepSeek 全文通读并持久化存库，此后再次打开直接读取缓存。
   - **文献初筛 Agent（`#screen`）**与**发现文献外部前沿（`#discover`）**：复用上述 DeepSeek 密钥，默认采用分层模型与 7 维可解释量化量表（初筛支持均衡模式 / 临床循证优先 / 前沿追踪优先预设）——阶段 1/3a 使用 `PAPER_SCREEN_FAST_MODEL`（默认 `deepseek-flash`），阶段 3b/4 使用 `PAPER_SCREEN_MODEL`（默认复用 `PAPER_LENS_MODEL` / `deepseek-v4-pro`；推理档位可通过 `PAPER_SCREEN_REASONING_EFFORT` 配置）。外部学术检索并发连接公网 HTTPS 接口 `api.openalex.org`（初筛支持 1 跳引文滚雪球扩展）、`eutils.ncbi.nlm.nih.gov`、`export.arxiv.org`（相关性 + 最新投稿日期双路）与 `www.ebi.ac.uk/europepmc/webservices/rest`（覆盖最新 bioRxiv / medRxiv 预印本，单源超时自动降级；可选 `PAPER_SCREEN_CONTACT_EMAIL` 用于请求头 `mailto:`）。「发现文献」的 4 库内 + 2 库外混排默认启用 24 小时共享 SQLite 缓存后台自动刷新（可设 `PAPER_EXTERNAL_DISCOVERY_ENABLED=0` 关闭），围绕 6 个官方方向与 `PAPER_PROGRESS_API_BASE` 同步词条抓新去重。成员手动导入外部论文时，开放 PDF 经严格公网 IP / 非重定向内网防 SSRF 校验后落盘，无开放 PDF 则导入题录与来源链接。
   - 若使用内网/本机 OpenAI 兼容模型服务（`PAPER_LENS_PROVIDER=loopback`，默认），设置 `PAPER_LENS_BASE_URL=http://127.0.0.1:<port>/v1` 与 `PAPER_LENS_MODEL=<本地模型 ID>`（仅限本机回环地址；同时也支持 `community.py` 的本地专题相关性初筛）。
   - **KaTeX 与静态资源**：前端已内置离线 `web/vendor/katex/`（`katex.min.js`、`katex.min.css` 与 20 个 `.woff2` 字体文件），后端已配置 `style-src 'self' 'unsafe-inline'; font-src 'self'` CSP；部署时请确保 Nginx 对 `/papers/` 静态目录（含 `/papers/vendor/katex/fonts/*.woff2`）与后端一致，且 `/papers/api/community/` 不做代理缓存（保留后端 `Cache-Control: private, no-store` 与 `Vary: Cookie`）。
3. **数据库兼容迁移**：
   服务启动初始化 `Community` 时会自动、幂等地将旧版 `core` 分类（`mechanism` / `clinical` / `model` / `dataset` / `review`）迁移到 6 个新版团队研究方向（`psych` / `neuro_speech` / `representation` / `audio_llm` / `intervention` / `data_review`），保留既有收藏、笔记、私人标签、Star 推荐与历史 `paper_insights` 表数据。

## 部署前检查与回滚

方向简报复用现有 `paper-library.service`，并新增全自动「研究前沿与领域快讯」分层调度器（统一复用上述 DeepSeek 官方 API 环境变量，无需本地常驻模型服务）：
- `paper-frontier-daily.service` / `.timer`：每日 `07:15 Asia/Shanghai` 执行 `python -m paperlib.frontier_cli --root /data/rmp/papers refresh --scope daily`，并发采集 10 个外部源，经 30 天增量评估缓存、`deepseek-flash` + `deepseek-v4-pro` 精排，融合本地高星/已精读库与跨年代表作构建双源「代表性文献」池，按活跃度挑出 3–4 个焦点领域生成「内部科研小公众号」领域专栏，并同步生成当日带期号归档的「每日声学研究简报」（含三档分级、评分排行榜、Paper Spotlight + 原论文插图、开源链接实测探测与发布前只读质量门禁；站内多路 Atom RSS 位于 `/papers/api/frontier/feed.xml`）。封面由 `paperlib/frontier_covers.py` 按「**达标原论文主图**（arXiv HTML / Poppler `pdfimages` / 严格 `Figure 1` 裁剪，经 PNG 像素色彩丰富度与非表格门禁核验，彻底屏蔽论文首页标题截图与 HF 文字卡片）→ 真实研究博客编辑配图 → **8 张定制方向/类型标志性视觉图** `web/frontier-1..8.webp`（同页零撞图）」区别化呈现并缓存于 `.paperlib/frontier_covers/`（版本号 `COVER_PIPELINE_VERSION=2` 自动淘汰旧版标题截图缓存）；单篇详情页直接复用 `LensReader` / `PaperLens`（`/api/community/frontier-lens` 与 `/api/community/frontier-import`）提供全文精读与按需入库。如需在未来开启飞书群早报推送，配置 `PAPER_FEISHU_WEBHOOK_URL`（可选 `PAPER_FEISHU_WEBHOOK_SECRET`）并执行 `frontier_cli push --channel feishu`（或给 `refresh` 加 `--push-feishu`）；未配置时默认静默跳过。
- `paper-frontier-briefs.service` / `.timer`：每日 `13:30` 与 `19:30 Asia/Shanghai` 执行 `--scope briefs`，仅增量抓取 HF/GitHub/榜单快源更新领域快讯。
- `paper-frontier-weekly.service` / `.timer`：每周一 `06:30 Asia/Shanghai` 执行 `--scope weekly`，联动进度服务在研项目刷新动态英文检索词表与全员精选池。
- 运维试跑与回滚：`python -m paperlib.frontier_cli --root /data/rmp/papers refresh --scope daily --dry-run`、`status`、`rollback --edition-id <id>`。停用外部刷新可设置 `PAPER_EXTERNAL_DISCOVERY_ENABLED=0` 并停用 timer，已发布快照继续可读。个性化通过已验证的网关成员名和进度服务的 `/api/team/framework` 匹配已有项目。在已有网关的 101 单机部署中，个人方向查询默认读取回环 8766；其他部署用 `PAPER_PROGRESS_API_BASE` 指定进度服务的回环地址。升级时同步服务 web 目录与 Nginx 对外静态目录的页面、CSS、JS，先核对两处版本，再复核公开简报与个人入口的鉴权。

升级后的首次后台检查会识别旧期的检索版本，按常规单飞流程主动检索并出刊一次。查看 `journalctl -u paper-library` 中的 `Literature discovery scheduler: started retrieval` 和 `Literature edition committed` 两条记录，随后从 `/api/literature-digest` 核对 `edition_at`、`retrieval_version` 与 `failed_sources`。重启后从同一个数据库识别已成功出刊的版本。

部署前保存现行前后端、Nginx 代理配置和一致的 SQLite 备份，核实整理任务是否正在写入。部署完成后依次验证：飞书门禁、`#discover`（推荐混排与 6 个官方方向）、`新建专题`（直接上传 PDF / 文件夹 / ZIP）、`#catalog`（热门主题标签、列表/卡片视图、热度/推荐排序）、阅读详情 DeepSeek 全文精读（含 KaTeX 公式与永久缓存命中）以及桌面与手机端显示。静态目录和后端代码版本应匹配；需要回滚时优先还原代码、静态文件和备份的 SQLite。
