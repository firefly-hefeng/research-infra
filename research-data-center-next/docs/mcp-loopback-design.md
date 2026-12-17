# 服务器回环统一 MCP 设计合同

版本：1.0 · 状态：现行 · 日期：2026-11-30

## 1. 目标与边界

统一 MCP 服务名为 `research-platform`，向服务器上的成员和 Agent 提供进度、数据存放、算力、文档、文献和实验记录的只读接口。唯一地址为 `http://127.0.0.1:8772/mcp`，传输为 Streamable HTTP、stateless、JSON response。服务不设置 OAuth、Bearer、Cookie 或 stdio 入口，公网不提供 MCP 路由。

无验证仅指 MCP 不另设身份层。能力仍受以下边界限制：固定回环监听、Unix 服务账户、固定上游、只读工具、请求与响应上限、参数白名单。成员通过已有 SSH 在 101 或 47 调用该节点回环服务。该端口只在服务器回环监听，不经公网 Nginx、反向 SSH 或非回环绑定开放。

普通前端、飞书登录、业务 API 和离线上下文下载独立于本设计，不随 MCP 改变。

## 2. 统一返回合同

所有成功工具返回：

```json
{
  "schema_version": "1.0",
  "mode": "server_loopback",
  "status": "ok",
  "data": {},
  "reads": [{"key": "library", "path": "/api/platform/library", "status": "ok"}],
  "issues": []
}
```

- `schema_version` 只描述 MCP 信封，不覆盖各业务 API 自有版本。
- `status` 为 `ok` 或 `partial`。`partial` 表示至少一个来源失败或当前状态非 ready，详见 `issues[]`；缺失来源不是空数据。
- 参数错误或所有必要来源失败使用 MCP `isError=true`。`found:false` 表示读取成功但没有匹配。
- `reads[]` 保留固定来源路径和读取状态；原业务对象中的稳定 ID、观察时间、版本和原链接继续保留。
- 新工具直接承载上游公开 JSON 对象，不另建易碎的二级字段映射。上游新增公开字段时无需修改信封；新增工具或改变参数语义时同步修改本合同、使用指南、机器合同和测试。

## 3. 工具与参数

十七个工具均标记 `readOnlyHint=True`、`destructiveHint=False`、`idempotentHint=True`、`openWorldHint=False`。

`research_brief` 是从研究主题开始的限量目录摘要。实现位于 `tools/platform_mcp_brief.py`。调用者提供主题词，可分别指定三库和项目的检索词。单次读取公共三库及项目索引，各栏各取 1–3 个候选。返回真实匹配数量、来源、稳定 ID、许可文字、结构化缺项及详情调用。字段协议和分页示例见[成员 MCP 手册](platform-mcp.md)。

| 工具 | 参数 | 固定来源与行为 |
| --- | --- | --- |
| `evidence_bundle` | `kind, ids, sections, limit` | 从公开目录、项目上下文按稳定编号批量读取指定证据。不接受任意路径。 |
| `team_progress` | `limit=2`，1–8，`include_project_members=false` | `/api/team/framework`、`/api/progress-digest`、`/api/lab-review?format=json`。核对实验归属时可选读框架中的主力人员及 `/api/public` 的成员 ID 和姓名。 |
| `member_progress` | `member=""`、`limit=2` | 同上；空值列成员，稳定 ID 或完整姓名查询 |
| `direction_progress` | `direction=""`、`limit=2` | 上述来源及 `/api/directions`；方向基线与近期进展 |
| `direction_methods` | `direction=""` | `/api/direction-methods`；方法、指标、对照、范围和证据 |
| `data_storage` | `registry_id=""` | 空值读 `/api/platform/library`；非空读 `/api/resource-mapping/{合法ID}` |
| `compute_resources` | `view="snapshot"` 或 `reports`、`kind=""`、`start=""` | 快照读 `/api/platform/servers`；报告读 `/api/platform/compute-reports`，`kind/start` 必须成对提供 |
| `workspace_documents` | `document_id=""` | `/api/workspace-docs` 索引或指定条目；平台自有 Markdown 可读正文，飞书条目仅目录、导读与原链接 |
| `paper_catalog` | `paper_id=""`、`query=""`、`limit=10` | `/api/catalog`，按 ID、题名、作者、标签和摘要筛选，保留公开字段 |
| `paper_graph` | `paper_id=""` | `/api/graph`；指定 ID 时仅相关节点/边和原题录 |
| `research_experiments` | `experiment_id=""` | `/api/research-experiments` 列表或 `/{32位小写十六进制ID}` 完整记录，不启动实验 |

参数通用约束：

- 查询字符串最长 180 字，`limit` 仅允许 1–50；进度工具的 `limit` 仍为 1–8。
- `registry_id` 仅接受现有登记 ID，不允许斜线、反斜线、query 或 fragment。
- `kind` 仅 `week|month`，`start` 为 ISO `YYYY-MM-DD`；二者只能同时为空或同时提供。
- `paper_id` 为 64 位小写十六进制，`experiment_id` 为 32 位小写十六进制。
- 文档正文仅允许平台自有、经路径校验的 Markdown/文本。飞书 URL 不从 MCP 抓取。

## 4. 上游读取安全

仅允许三个回环 origin：门户 8765、进度 8766、文献 4186。每个请求必须满足：

- 仅 GET，路径来自固定路由表，参数只经白名单校验后用 `urlencode` 编码。
- 不跟随重定向，不使用环境代理，不转发 Cookie、Authorization 或客户端自定义头。
- 20 秒超时、16 MiB 响应上限，仅接受 JSON object；HTML、数组顶层、超限和错误正文不返回给调用方。
- 401/403/404 表示上游未开放、受限或记录不存在，不提示通过 MCP 绕过认证。

MCP 不读取文献 `state/settings/export/PDF`，不提供数据集、权重、报告附件下载，不执行实验、整理、扫描、报告提交、入库发布或通用 shell。

## 5. 传输安全与运行

服务启动只接受 `--port` 和三个本机来源参数，代码固定 `host=127.0.0.1`，不能配置公网地址。DNS rebinding 防护仅允许回环 Host 和 Origin。

systemd 使用低权限动态账户、`NoNewPrivileges`、`PrivateTmp`、`ProtectSystem=strict`、`ProtectHome=yes`。不再需要 OAuth SQLite、StateDirectory、飞书内部会话接口或授权回调。

公网 Nginx 不包含 MCP/OAuth/discovery 配置，访问这些路径返回 404。普通首页、进度、文献、飞书登录与离线快照保持原状。

## 6. 扩展与版本维护

- 新增上游公开字段：直接随 `data` 返回，不升信封版本；补充对应来源测试。
- 新增工具：同步更新本合同、`platform-mcp.md`、manifest、静态合同和官方客户端工具清单测试。
- 修改参数语义、错误语义或删除工具：形成新设计版本并保留迁移说明，不静默改变既有含义。
- 保留历史文档于 `docs/archive/`，仅作追溯，不得作为现行部署依据。

## 7. 验收合同

- 官方 MCP SDK 在 ASGI 与真实 Uvicorn 回环 socket 上，无凭据 initialize，列出当前发布的只读工具并逐项调用。
- 上游请求全部 GET；参数、ID、日期、重定向、非 JSON、超限、空结果、部分失败和新增字段均有回归。
- 8772 仅监听 `127.0.0.1`，公网 MCP/OAuth/discovery 为 404；维护者 SSH 隧道可完成同样调用。
- 首页、算法地图、三级复盘、文献、飞书登录和快照下载不因 MCP 替换受影响。

2026-12-07 增加三库、单项目与成员报告、站内文献简报和总览。当前工具合同与远端 SSH 接入见[接口手册](platform-mcp.md)。两台机器仅在回环 8772 提供服务。47 的专用服务账号限定来自该节点，只能把流量送到 101 的回环 MCP。

## 两节点运维核对

101 上的 research-progress-mcp.service 监听 127.0.0.1:8772。47 上的 sounex-mcp-link.socket 监听本机同一端口，按连接启动同名模板服务。维护用的专门 SSH 身份只接受 47 的实验室内网来源；101 对其公钥设置来源限制、restrict 和到本机固定 MCP 端口的强制命令，47 单独固定 101 的 SSH 主机密钥。更换节点须由管理员从可信通道核对主机指纹和内网地址，并仅替换这一对服务的配置与公钥。成员通过自己的 SSH 身份在目标节点的 Agent 会话执行配置与查询。技能和 MCP 连接在服务器账号生效，个人电脑无需登记。

发布后在两个节点各执行一次 MCP initialize、tools/list，以及一次 asset_catalog 和 project_context 查询。用 workspace_documents 读回运行规范和三库说明正文，从成员机器核对编目版本与 SSH 接入。只有单个业务来源故障时先回退对应服务；回环服务前一发行通过 /opt/research-progress-mcp/current 的前一目标恢复。47 的转发不参与 GPU 作业和训练状态管理。
