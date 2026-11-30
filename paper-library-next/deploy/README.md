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
   - `PAPER_LENS_BASE_URL=http://127.0.0.1:<port>/v1` 与 `PAPER_LENS_MODEL=<本地 DeepSeek 模型 ID>`（仅限本机回环地址，供双层全文精读与上传自动分类使用；未启动时自动回退至关键词归类并展示既有导读）。
   - 使用 DeepSeek 官方云端导读时，设置 `PAPER_LENS_PROVIDER=deepseek-hosted`、`PAPER_LENS_MODEL`、`PAPER_LENS_API_KEY` 和 `PAPER_LENS_PUBLIC_ABSTRACTS`。密钥通过服务的受保护环境文件注入。`PAPER_LENS_BASE_URL` 可省略，托管模式固定使用 `https://api.deepseek.com/v1`。默认模式为 `loopback`。
   - `PAPER_LENS_PUBLIC_ABSTRACTS` 指向管理员维护的 UTF-8 JSON 文件。以馆内论文的 SHA-256 为键，值为 `{"url":"https://出版方页面","abstract":"已核实可用于云端导读的公开摘要原文"}`。应独立核对论文身份与出版来源。进程启动时装载清单，更新或撤下条目后重启文献服务。云端只接收登记的公开摘要和内置问题。没有登记的论文仍可查看馆内已有导读。
3. **数据库兼容迁移**：
   服务启动初始化 `Community` 时会自动、幂等地将旧版 `core` 分类（`mechanism` / `clinical` / `model` / `dataset` / `review`）迁移到 6 个新版团队研究方向（`psych` / `neuro_speech` / `representation` / `audio_llm` / `intervention` / `data_review`），保留既有收藏、笔记、私人标签、Star 推荐与历史 `paper_insights` 表数据。

## 部署前检查与回滚

部署前保存现行前后端、Nginx 代理配置和一致的 SQLite 备份，核实整理任务是否正在写入。部署完成后依次验证：飞书门禁、`#discover`（推荐混排与 6 个官方方向）、`新建专题`（直接上传 PDF / 文件夹 / ZIP）、`#catalog`（热门主题标签、列表/卡片视图、热度/推荐排序）、阅读详情双层精读以及桌面与手机端显示。静态目录和后端代码版本应匹配；需要回滚时优先还原代码、静态文件和备份的 SQLite。
