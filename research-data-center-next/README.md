# 科研资源门户

[使用入口](docs/README.md) · [数据与模型](docs/data/README.md) · [团队方向与进展](docs/progress/README.md) · [基础学术委员会](docs/research-council.md)

该模块提供统一首页、分类资料浏览、服务器状态、研究成果和文书阅读。文献与科研进度是独立应用，分别从 `/papers/` 和 `/progress/` 进入。按模块更新可以沿用原资料 ID 和页面链接。

## 本地运行

```sh
python catalog.py import --db var/catalog.sqlite3 --input data/catalog.json
python server.py --db var/catalog.sqlite3 --host 127.0.0.1 --port 8765
python -m unittest discover -s tests -v
python tools/check_docs.py
```

Agent 先读 [统一手册](docs/agent-guide.md)、[建设现状](docs/agent-status.md)，再从 `/api/agent/manifest` 发现接口。普通网页和业务 API 使用飞书登录，无成员自助 Agent token；无法访问浏览器时可在首页 Agent 区下载上下文。服务器 Agent 使用[回环统一 MCP](docs/platform-mcp.md)，个人电脑经 SSH 隧道连接十个只读工具。日常读 `/api/platform/library` 和 `/api/workspace-docs`，需要底层证据时读取 `/api/resource-mapping/{registry_id}`。首页复用 `/progress/api/progress-digest` 展示近期团队与全员动态进展，展开后回查来源。旧 MCP 方案见[归档索引](docs/archive/README.md)，不作为部署依据。

## 维护入口

- 资料分类和描述见 [data/README.md](data/README.md)。飞书查看权限和增量刷新见[飞书台账刷新](docs/feishu-library-sync.md)。
- 研究成果在[进度中心的成果管理子页](/progress/#research)展示。成果模板与渲染由本模块的 `static/research-portfolio.html`、`static/research-portfolio.js` 维护，数据沿用 `/api/platform/research` 及现有 JSON 清册。资料原件的接收见[现有入库协议](docs/agent-protocol.md)。
- 成员工作区和成员共享区的普通新文件默认可互读。持续维护与实机测试见[新建文献长期互读](experiments/2026-11-23-new-document-readability.md)。
- 服务器资源页在 `/#servers`。实时账号表由 `static/gpu-accounts.js` 从逐卡进程快照汇总，`compute_history.py` 生成按服务器和账号统计的周报与月报。采样口径见[算力历史与报表](docs/portal-history.md#算力历史与报表)。
- 运维读取[部署与恢复](deploy/SHARED-MANAGEMENT-OPERATIONS.md)、[监控细节及历史说明](docs/portal-history.md)。活跃 SQLite 在本机磁盘，服务继续绑定回环地址。
