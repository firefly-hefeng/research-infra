# 服务器回环统一 MCP 设计与清理

日期：2026-11-30
状态：工作区清理、生产替换与实机验收已完成

## 设计合同

现行依据为[服务器回环统一 MCP 设计合同](../docs/mcp-loopback-design.md)和[使用说明](../docs/platform-mcp.md)。统一服务名为 `research-platform`，唯一入口为 `http://127.0.0.1:8772/mcp`，使用 stateless Streamable HTTP 与 JSON response。服务不另设身份层，不得经公网 Nginx、反向 SSH 或非回环绑定开放；个人电脑仅通过授权 SSH 隧道使用。

十个工具均为只读，覆盖团队/成员/方向进展、方向方法、数据存放、算力、原点文档、论文目录、论文图和已有实验记录。上游仅允许门户 `127.0.0.1:8765`、进度 `127.0.0.1:8766`、文献 `127.0.0.1:4186` 三个回环 origin，读取固定 GET 路由，不接受任意 URL、写操作或实验执行。

## 清理与替换范围

- 删除旧 `tools/progress_mcp.py`、`progress_mcp_http.py`、`progress_mcp_oauth.py`、`progress_mcp_source.py` 及其依赖文件、三个旧测试文件和 `deploy/progress-mcp.nginx.inc`。
- 保留并打包新 `tools/platform_mcp.py`、`platform_mcp_progress.py`、`platform_mcp_http.py`、`platform_mcp_source.py` 与 `tools/requirements-platform-mcp.txt`。
- `agent_manifest` 升级为 `1.5`；动态 manifest 与 `docs/agent-contract.json` 的 MCP 字段完全一致，只保留 `url/bind/authentication/transport/tools/read_only/boundary/guide`。
- `deploy/research-progress-mcp.service` 改为启动 `tools/platform_mcp_http.py`，显式配置三个 origin，不再创建授权状态目录或读取 OAuth 数据库。
- 同步 Agent 手册、模块速查、维护说明、建设现状、文档导航、根 README、平台指南和进度 README；旧方案仅从[归档索引](../docs/archive/README.md)追溯。

## 明确不变的范围

不修改归档文档正文和历史实验，不修改前端、飞书认证或业务 API，不修改根 `AGENTS.md` 中已有的用户修改。目录管理员 Bearer、普通已登录浏览器和离线上下文快照继续按原边界使用。

## 本地与预发布验证

- `.venv-mcp/Scripts/python.exe -m unittest discover -s tests -v`：282 项测试通过，101 项既有 Linux/POSIX、权限或符号链接测试因当前 Windows 环境跳过。新 MCP 的 ASGI 与真实 Uvicorn 回环 socket 测试均实际执行，覆盖无凭据 initialize、十工具列表与逐项调用；发行包安装及门户读取回归也通过。
- 服务器干净预发布目录中：门户 285 tests OK（3 项平台条件跳过）、新 MCP 14 tests OK、进度 180 passed、文献 120 passed；文档检查 243 份 HTML、1,845 个内部链接，`errors: []`。
- `python tools/package_release.py`：最终生成 713 个文件成员的发行包；逐文件摘要与成员清单以本次 `release-manifest.json` 为准。
- 另行逐项核对 manifest 哈希和 tar 成员：新 MCP 代码、依赖、服务与现行文档均在包内，旧实现、旧测试、旧 Nginx include 和已删除旧指南均不在包内，tar 与 manifest 完全一致。

## 生产实施与验收

- 备份 `/data/rmp/full-align-backups/loopback-mcp-20261130T074825Z/` 后，先撤公网代理，再安装 `/opt/research-progress-mcp/releases/20261130-loopback`。新服务仅监听 `127.0.0.1:8772`，OAuth 数据库、旧授权程序和公网 include 已清理；普通前端和飞书网关未修改或重启。
- 首次真实联调发现直连上游误带公网 `/progress`、`/papers` 前缀，已修正为 8766/4186 的 `/api/*` 路由并重新通过测试。最终生产官方客户端逐项调用十工具全部成功；`team/member/direction_progress` 因当前汇总处于 running 而按合同返回 `partial`，其余工具为 `ok`。
- 维护者本机经 `ssh -L 18772:127.0.0.1:8772` 隧道再次逐项调用十工具，全部成功，无 OAuth、token 或 stdio。
- 公网 `/mcp`、OAuth authorize 和两个 discovery 均为 404；进度和文献页面继续 302 飞书登录。回环算法页六类卡片、三级复盘、文献目录及门户 manifest `1.5` 均返回 200，普通前端与认证未受影响。
