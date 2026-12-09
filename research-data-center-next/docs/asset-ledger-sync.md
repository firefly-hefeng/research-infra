# 公库上传与飞书总台账同步

飞书是人工共同维护的总台账。文件放入 `datasets`、`models` 或 `bench` 后，平台内置 Agent 将该资源的共享目录、版本、规模、简介、来源和许可回写到对应台账。每个资源目录对应一条记录；增加版本更新原记录，不按文件、分片或样本创建新行。详细资料卡仍由 Skill 独立整理。

## 成员怎样使用

先按[入库规范](incoming-guide.md)完成传输、许可确认、固定版本发布和文件清单检查。文件上传完成后，使用 Sounex Skill 的 `lab-asset-submit`，让 Agent 执行：

```sh
python3 /data/share/tools/sounex-skill/current/scripts/asset_check.py \
  --kind dataset --root /data/share/datasets/实际资源ID --request-ledger-sync
```

模型改为 `--kind model` 和 `models` 路径。新 Bench 使用相同固定版本布局、额外填写 task/split/metric 后可用 `--kind bench`；历史 Bench 入口不强制重排目录。命令只在通过结构与大小检查后原子更新根 `sounex-asset.json` 的 `ledger_sync` 标记，不搬运文件、不发布暂存区，也不验证许可或重算载荷 SHA-256。先完成这些人工或专项核验，再请求回写。

标记同时绑定版本和短元数据摘要；只计算不足 32 KiB 的声明，不重复读取大型数据或权重。资料卡核心字段改变后重新检查、提交请求，旧标记不能授权新内容回写。不要手工填写 ready 或自行拼接摘要。

成员不需要飞书密钥。标记 `requested` 表示已申请，不能报“整个入库完成”。只有平台目录返回本版 `ledger_sync.state=synced`、`record_id` 和 `verified_at` 后，才确认“文件与台账均已更新”。可从已授权的 `GET /api/platform/library?kind=dataset&q=<名称>` 或 MCP `asset_catalog` 读取回执。元数据改变后旧回执不会被当成本版成功。网页目录目前按五分钟刷新；回写 worker 按一分钟检查一级目录短元数据，不做全盘文件遍历。

## 飞书需要配置什么

管理员为内置 Agent 配置一个自建应用，开通目标多维表格的读取、新增、更新记录权限，并把应用加入该 Base 协作者；有高级权限时也需给该应用目标表和两个机器字段的读写权限。仅有飞书登录权限或能获取应用 token，不能证明可写台账。

目标知识库节点为 `IOXpw0ITOi8TnOkLsZ3cniWande`。API 需要节点指向 Base 的 `obj_token`，不能拿 wiki token 代替；有直接 Base token 时不要求 wiki 读取权限，否则需开通 wiki 节点读取权限才能解析。

每张接入表保留原来的人工列，增加以下两列，类型均为文本：

| 列名 | 用途 |
| --- | --- |
| 平台资产ID | 稳定标识，如 `sounex:dataset:my-resource`，防止重试或版本变更生成重复行 |
| 平台入库信息 | 人能直接阅读的多行简介，列出共享目录、版本、规模、来源、许可和使用说明 |

程序不自动改动表结构。新行仅填主名称列及上述两列；更新既有行只修改这两列，保留人工名称、分类、申请进度和意见。人工仍负责总台账分类；不能把机器发现的目录直接解释为人工审批通过。

如果已有人工记录，管理员在受控配置 `bindings` 中绑定稳定资产 ID 与原 `rec...`。遇到同名行但未绑定时，worker 暂停该资源的写入，要求核对，避免另建一行；不会根据相似名称猜测。写入前检查记录是否属于另一个资产。普通成员不能通过上传 metadata 指定任意飞书记录 ID。

## 服务器配置与启用

以下是部署方法，**提供这些文件不代表服务器已经启用或权限已验证**。只在 101 启用一个写入 worker；47 访问同一共享盘并提交标记，不再启动第二个写入服务。系统无需新增依赖，使用 Python 标准库和现有 systemd。

1. 将 `asset_ledger.py`、更新后的 `shared_assets.py` 放到 `/opt/sounex/shared-assets/`；由管理员维护代码，不由成员覆盖。
2. 按 `deploy/asset-ledger.example.json` 创建 `/etc/research-asset-ledger.json`，填写实际 Base token、表 ID、名称主列和显式 bindings。数据表为 `tbl9Ggk0cGF0Zlxz`，模型表为 `tblrgUauqxBr0Sb5`。Bench 可追加 `bench: {table_id: "tblb9Clct6Rl6eP0", name_field: "实际名称主列"}`，先核对字段。配置由 root 拥有、组 rmp 可读，建议 0640；不得由普通成员修改。
3. 创建 root 拥有、0600 的 `/etc/research-asset-ledger.env`，只包含 `RMP_FEISHU_APP_ID` 和 `RMP_FEISHU_APP_SECRET`。systemd 读取并传给服务进程。不得把密钥写进 Skill、共享目录、Git 或用户 MCP。服务沿用现有 rmp 平台账号，其他成员使用各自 Linux 账号；共享 rmp 登录的人与平台具有相同 OS 身份，无法靠这个服务隔离权限。
4. 建立 `/var/lib/research-data-center/state/asset-ledger`，属主 rmp、权限 0700。其中 SQLite 保存待办与原记录映射，`status.json` 是只读回执；门户同账号读取并按可见资源投影，不向普通成员输出整份内部队列。
5. 安装 `deploy/research-asset-ledger.service` 和 `.timer`，先做下面的人工核验，再 `systemctl enable --now research-asset-ledger.timer`。队列中每个任务失败后退避 1–60 分钟；同一资源的后续版本等待前序任务确定，不阻塞其他资源。
6. 部署本次 `resource_library.py`、`server.py` 和 `tools/platform_mcp.py` 改动后，目录 API 与只读 MCP 才能展示回执。部署新的 Skill 包后，成员才能使用新增参数。按维护约定备份并核对正在运行的版本，不能用旧 checkout 全量覆盖现网。

权限检查（通过 systemd 同一环境执行）：

```sh
python3 /opt/sounex/shared-assets/asset_ledger.py check --config /etc/research-asset-ledger.json
python3 /opt/sounex/shared-assets/asset_ledger.py run --config /etc/research-asset-ledger.json
python3 /opt/sounex/shared-assets/asset_ledger.py status --config /etc/research-asset-ledger.json
```

`check` 只验证字段和读取权限，**不声称写权限已通过**。启用前须使用明确标记的合成测试资源实际执行创建、回读、更新原行、再次回读和重复提交，确认 `record_id` 不变，人工列不变。检查普通成员只能提交声明并读回执，拿不到服务密钥。命令 run/status：全部同步完成返回 0，有未完成任务返回 2；配置、权限或网络探测失败返回 1。

## 出错后怎么办

文件系统和飞书之间没有跨系统原子事务。这里的“同时更新”是一个可追踪的完整入库流程：文件先安全发布，任务持久化，台账回写且回读一致后才完成。飞书故障不删除已发布文件，也不伪造完成状态。

| 状态或错误 | 下一步 |
| --- | --- |
| requested / pending | 等 worker 接收并写入；未部署或缺配置时一直待同步 |
| retry / worker_error | 查看安全错误码；恢复应用权限或网络后自动重试，原任务保留 |
| uncertain / creating | 创建可能已被飞书接受；先按平台资产 ID 查回原行，不盲目再次创建 |
| existing_title_requires_admin_binding | 管理员核对已有人工行并填写 bindings，随后自动重试 |
| create_outcome_unknown | 多次读取仍不能确认创建结果，管理员查台账与审计记录；确认未创建后在停服、备份队列的前提下处置该任务。程序不会自行清空身份映射重建 |
| blocked_by_previous | 先解决同一资源前一版本的问题 |
| publication_not_currently_shared | 资源已撤下声明或不再公开，停止新增回写；不自动删除飞书既有记录 |
| synced | 最近一次回写已回读确认；它不证明许可、载荷内容或模型可用性 |

记录映射和 SQLite 队列必须持久化备份。禁止为了清错删除队列、重新生成资产 ID 或擅自删除台账记录。修改目标 Base/表需要新状态目录及迁移核对，程序拒绝套用旧目标的映射。

API 依据：[创建记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/create)、[更新记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/update)。创建使用 UUIDv4 `client_token`；长期去重依赖稳定资产 ID、持久化映射与回读，不能假设远端幂等 token 永久有效。
