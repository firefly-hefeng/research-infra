# RMP-OPS-20261129-FULL-ALIGNMENT

## 范围

目标：统一版本化源码、静态资源、文档、部署文件和经审核公共快照，不用旧源码覆盖生产热修，不把运行数据、密钥或私有配置纳入字节对齐。候选来自本地集成工作区，生产入口为 `101.132.97.146`，47 节点按实际角色核对。

## 三方合并

- 门户补全发行包的 `resource_directory.py`、目录 JSON 与 taxonomy，新增实际 tar 安装和 HTTP 路由测试。恢复 139 节点，保留 incoming 成员 bucket `0o2750`，不覆盖生产持续刷新的 `server-resources.json`。
- 进度实验内核包含 `research_experiment.py`、`research_experiment_audio.py` 和 `direction_context.py`，隔离测试证明不需要相邻门户源码。
- 文献合并生产的热修：缺失 notice/retry DOM 时安全降级、仅 `fulltext_policy=public` 提供本地 PDF、静态资源版本和飞书账号页脚。POSIX 权限写入保持打开文件描述符 `fchmod(...,0600)`，Windows 使用独立兼容分支。
- 47 与 101 的 `/usr/local/sbin/research-workspace-read.py` 均与候选 `tools/repair_member_workspaces.py` 一致；该脚本与 101 独有的 NFS `share_read_permissions.py` 是不同后端，没有互相覆盖。

## 预发布

在 `/data/rmp/release-staging/align-20261129T033841Z` 使用合成/临时数据执行：

- 进度：180 passed。
- 文献：120 passed。
- 门户：286 tests OK，12 项平台条件跳过；实际发行包测试通过。
- MCP/OAuth 合成合同：21 tests OK。
- 文档：243 个 HTML、1,845 个内部链接，errors=[]。
- 飞书当前网关源码的 `verify_sessions.py`：7 tests OK。运行进程最初未加载内部 MCP 路由，随后已单独重启网关，回环 `/internal/mcp/member` 从旧进程 404 变为按无凭据 401。

## 备份与发布

维护窗口暂停相关写入 timer 和 Web，备份 `/data/rmp/full-align-backups/20261129T034918Z/`：916 个文件记录、配置、进度数据副本及 SQLite 一致快照，数据库 `integrity_check` 通过。凭据未进入 Git 或公开记录。

- 进度按清单更新 `/data/rmp/research-progress`，未覆盖配置、四个数据根或 venv。
- 门户新建 `/opt/research-data-center/releases/20261129-full-align`，更新 workspace 和实际单元路径，保留 var/state 与生产动态监控快照。
- 文献更新后端与 skill，五个前端文件同步到 `/data/rmp/paper-library/web` 和 `/data/rmp/unified-platform/site/papers`。
- 四个 MCP 文件安装到 `/opt/research-progress-mcp/current`，复用独立 `mcp==1.30.0` 环境，安装 unit 和 Nginx include。
- 旧文献 Nginx 片段中的匿名阅读/PDF 绕过已按仓库飞书门禁版本关闭。公网 `/papers/` 为 302 登录跳转，`/papers/api/catalog` 为 401。
- 核心 Web、MCP、网关和相关 timer 均已恢复 active。

## 线上核验

- 门户 manifest `1.4` 且包含 MCP；classified-resources 69 项，library、workspace-docs 正常，139 在服务器投影中。
- 进度 health、方向方法和 reviewed/auto 复盘正常。
- 文献 catalog 正常，匿名目录/PDF 路径继续受统一门禁。
- MCP discovery 两个文档公网 200，无 token `/mcp` 401，公网 `/internal/mcp/member` 404。
- 生产与候选的 1,674 个目标映射 SHA-256 全部匹配。

## 尚未完成

首次真实成员 OAuth 流程因授权页超时未完成；随后浏览器扩展的成员会话工具调用也发生扩展侧超时，不能把它当作四工具通过。匿名 discovery、401、内部封锁和合成测试不替代真实成员的动态注册、四工具、refresh 轮换、重放撤销、退出和续验。最终状态文档保持“真实成员 OAuth 验收待完成”，完成后再追加结果。
