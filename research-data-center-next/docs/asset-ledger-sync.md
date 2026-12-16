# 公库上传与飞书总台账同步

飞书是人工共同维护的总台账。文件放入 `datasets`、`models` 或 `bench` 后，平台内置 Agent 将该资源的共享目录、版本、规模、简介、来源和许可回写到对应台账。每个资源目录对应一条记录；增加版本更新原记录，不按文件、分片或样本创建新行。详细资料卡仍由 Skill 独立整理。

## 成员怎样使用

先按[入库规范](incoming-guide.md)完成传输、许可确认、固定版本发布和文件清单检查。推荐使用 Sounex Skill 的 `lab-asset-submit` 调用 `asset_publish.py` 完成发布、负责人登记与即时回写飞书：

```sh
python3 /data/share/tools/sounex-skill/current/scripts/asset_publish.py \
  --kind dataset --slug 实际资源ID --source-dir <本地源目录> --meta <semantic.json> \
  --owner <负责人> --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync
```

如将已发布热盘资源迁至冷盘 `/data/share_cold`，使用 `--move-to-cold --owner <负责人> --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync`，脚本会先在冷盘暂存、重读校验全部载荷 SHA-256 并完成签名，再原子切换热盘备份；磁盘冷迁阶段任何环节失败均自动回滚且保留热盘原件。若磁盘冷迁已成功完成，但随后的飞书 HTTP 同步失败（返回 `status="partial", ledger.state="sync_failed"`），已核验的冷盘文件会保留而不回退删除，只需对冷盘补推 `asset_publish.py --kind <类型> --slug <资源ID> --storage-tier cold --owner <负责人> --update-meta --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync`（或待后台 `sync-all --cold-share /data/share_cold`）即可在原 `record_id` 上恢复一致。如仅复核已有目录，可继续运行：

```sh
python3 /data/share/tools/sounex-skill/current/scripts/asset_check.py \
  --kind dataset --root /data/share/datasets/实际资源ID [--storage-tier hot|cold] --request-ledger-sync
```

模型改为 `--kind model` 和 `models` 路径。新 Bench 使用相同固定版本布局、额外填写 task/split/metric 后可用 `--kind bench`；历史 Bench 入口不强制重排目录。

标记同时绑定版本、可选别名（`aliases`）、负责人（`owner`）、存储层级（`storage_tier`）和短元数据摘要；只计算不足 32 KiB 的声明，不重复读取大型数据或权重。资料卡核心字段改变后重新检查、提交请求，旧标记不能授权新内容回写。不要手工填写 ready 或自行拼接摘要。

成员不需要飞书密钥。101 本机门户（`:8765`）提供受控的 `POST /internal/asset-ledger/sync`，并由同机回环服务 `platform_mcp_http.py`（`:8772`，原有 17 个 `/mcp` 只读工具保持纯只读不变）在同端口暴露该受控写入转发路由并透传至本机门户，便于 101 与 47（经 `sounex-mcp-link` 复用 `:8772` 隧道）成员统一使用 `http://127.0.0.1:8772/internal/asset-ledger/sync`（亦兼容直接指定本机门户端口）。该路由仅限本机直连回环、严格拒绝任何代理/网关/浏览器来源头、要求 `X-Requested-With: SounexAssetCLI`，服务端亲自校验磁盘签名后的 `sounex-asset.json` 再代写飞书，不信任调用方伪造元数据。同步完成后直接返回真实 `record_id` 与 `verified_at`；若本地服务不可达或写飞书失败，诚实返回 `files=published`、`ledger.state=sync_failed` 及安全错误码。标记 `requested` 表示仅落盘待同步，不能报“整个入库完成”。只有返回本版 `ledger_sync.state=synced`、`record_id` 和 `verified_at` 后，才确认“文件与台账均已更新”。可从已授权的 `GET /api/platform/library?kind=dataset&q=<名称>` 或 MCP `asset_catalog` 读取回执。元数据改变后旧回执不会被当成本版成功。后台定时任务负责热/冷盘双层巡检、对账与兜底同步。

## 飞书需要配置什么

管理员为内置 Agent 配置一个自建应用，开通目标多维表格的读取、新增、更新记录权限，并把应用加入该 Base 协作者；有高级权限时也需给该应用目标表和两个机器字段的读写权限。仅有飞书登录权限或能获取应用 token，不能证明可写台账。

目标知识库节点为 `IOXpw0ITOi8TnOkLsZ3cniWande`。API 需要节点指向 Base 的 `obj_token`，不能拿 wiki token 代替；有直接 Base token 时不要求 wiki 读取权限，否则需开通 wiki 节点读取权限才能解析。

每张接入表保留原来的人工列，增加以下两列，类型均为文本：

| 列名 | 用途 |
| --- | --- |
| 平台资产ID | 稳定标识，如 `sounex:dataset:my-resource`，防止重试或版本变更生成重复行 |
| 平台入库信息 | 人能直接阅读的多行简介，列出共享目录（含热/冷盘）、负责人、版本、规模、来源、许可和使用说明 |
| 负责人 / 跟进人 / 申请或提供人（可选） | 可通过表配置 `owner_field` 指定文本列（或自动匹配已有空文本列）；仅新建行或目标单元格当前为空时补填，绝不覆盖人工已填内容 |
| 平台巡检状态（可选） | 可通过表配置 `audit_field` 指定专门巡检文本列，由 `asset_ledger.py audit-report` 仅向已有异常记录写入简明巡检摘要（不建行、不删行、不改其他列）；未配置该列时优雅跳过并返回 `audit_column_not_configured` |

程序不自动改动表结构。新行仅填主名称列及上述两列；更新既有行只修改这两列，保留人工名称、分类、申请进度和意见。这确立了盘上资产声明（`sounex-asset.json` / `README.md`）与飞书台账的字段权威边界：资产 ID、共享目录、固定版本与 `平台入库信息` 以盘上声明为准并单向刷新飞书与门户卡片；人工调整的显示名、审批状态、负责人与备注以飞书人工列为准，机器绝不覆盖；私有 `0600` 对账快照保留全部人工列供管理员核对，门户公开卡片仅按团队可见白名单只读投影非敏感人工列。人工仍负责总台账分类；不能把机器发现的目录直接解释为人工审批通过。

如果已有人工先登记的申请行，管理员既可在受控配置 `bindings` 中显式绑定稳定资产 ID 与原 `rec...`，也支持在默认开启 `auto_claim_unique_title`（默认 `true`，可显式设为 `false` 回退为严格人工绑定）时：当同表存在**唯一一条**主名称列经空白规范化后与 `title` 或可选 `aliases`（纳入 `metadata_sha256` 签名校验）精确匹配、且 `平台资产ID` 为空、且本地未绑定其他资产的记录时，自动认领绑定并仅回填 `平台资产ID` 与 `平台入库信息`，不覆盖人工已填列。若同表存在多条同名行或已有冲突 `平台资产ID`，worker 仍阻断写入并报错（`existing_title_requires_admin_binding` / `existing_title_conflicting_asset_id`），绝不按相似名称猜测。普通成员不能通过上传 metadata 指定任意飞书记录 ID。

## 服务器配置与启用

以下是部署方法，**提供这些文件不代表服务器已经启用或权限已验证**。只在 101 启用一个写入 worker；47 访问同一共享盘并提交标记，不再启动第二个写入服务。系统无需新增依赖，使用 Python 标准库和现有 systemd。

1. 将 `asset_ledger.py`、更新后的 `shared_assets.py` 放到 `/opt/sounex/shared-assets/`；由管理员维护代码，不由成员覆盖。
2. 按 `deploy/asset-ledger.example.json` 创建 `/etc/research-asset-ledger.json`，填写实际 Base token、表 ID、名称主列和显式 bindings。数据表为 `tbl9Ggk0cGF0Zlxz`，模型表为 `tblrgUauqxBr0Sb5`。Bench 可追加 `bench: {table_id: "tblb9Clct6Rl6eP0", name_field: "实际名称主列"}`，先核对字段。配置由 root 拥有、组 rmp 可读，建议 0640；不得由普通成员修改。
3. 创建 root 拥有、0600 的 `/etc/research-asset-ledger.env`，只包含 `RMP_FEISHU_APP_ID` 和 `RMP_FEISHU_APP_SECRET`。systemd 读取并传给服务进程。不得把密钥写进 Skill、共享目录、Git 或用户 MCP。服务沿用现有 rmp 平台账号，其他成员使用各自 Linux 账号；共享 rmp 登录的人与平台具有相同 OS 身份，无法靠这个服务隔离权限。
4. 建立 `/var/lib/research-data-center/state/asset-ledger`，属主 rmp、权限 0700。其中 SQLite 保存待办与原记录映射，`status.json` 是只读回执；门户同账号读取并按可见资源投影，不向普通成员输出整份内部队列。
5. 安装 `deploy/research-shared-assets.service`（已含 `--cold-share /data/share_cold`，确保热/冷双层资产均进入门户目录）、`deploy/research-data-center.service`（已通过可选 `EnvironmentFile=-/etc/research-asset-ledger.env`、`--asset-ledger-config`、`--asset-ledger-state-dir`、`--cold-share-root` 及 `ReadWritePaths` 接通本机 `POST /internal/asset-ledger/sync`，未部署配置时门户仍正常启动并返回 `503 ledger_sync_not_configured`）以及 `deploy/research-asset-ledger.service` 和 `.timer`，先做下面的人工核验，再 `systemctl enable --now research-asset-ledger.timer`。队列中每个任务失败后退避 1–60 分钟；同一资源的后续版本等待前序任务确定，不阻塞其他资源。
6. 部署本次 `resource_library.py`、`server.py` 和 `tools/platform_mcp.py` 改动后，目录 API 与只读 MCP 才能展示回执。部署新的 Skill 包后，成员才能使用新增参数。按维护约定备份并核对正在运行的版本，不能用旧 checkout 全量覆盖现网。

权限检查（通过 systemd 同一环境执行）：

```sh
python3 /opt/sounex/shared-assets/asset_ledger.py check --config /etc/research-asset-ledger.json
python3 /opt/sounex/shared-assets/asset_ledger.py run --config /etc/research-asset-ledger.json --cold-share /data/share_cold
python3 /opt/sounex/shared-assets/asset_ledger.py status --config /etc/research-asset-ledger.json
python3 /opt/sounex/shared-assets/asset_ledger.py sync-asset --config /etc/research-asset-ledger.json --state-dir /var/lib/research-data-center/state/asset-ledger --share /data/share --cold-share /data/share_cold --kind dataset --slug 实际slug --storage-tier hot
python3 /opt/sounex/shared-assets/asset_ledger.py snapshot --config /etc/research-asset-ledger.json --out /var/lib/research-data-center/state/asset-ledger/snapshot.json
python3 /opt/sounex/shared-assets/asset_ledger.py sync-all --config /etc/research-asset-ledger.json --state-dir /var/lib/research-data-center/state/asset-ledger --share /data/share --cold-share /data/share_cold --snapshot-out /var/lib/research-data-center/state/asset-ledger/snapshot.json [--reconcile-config /etc/research-resource-reconcile.json]
python3 /opt/sounex/shared-assets/asset_ledger.py audit-report --config /etc/research-asset-ledger.json --reconcile-report /var/lib/research-data-center/state/resource-reconciliation/latest.json
python3 /opt/sounex/shared-assets/asset_ledger.py unbind --config /etc/research-asset-ledger.json --asset sounex:dataset:实际slug --record-id rec原记录ID
```

`check` 只验证字段和读取权限，**不声称写权限已通过**。启用前须使用明确标记的合成测试资源实际执行创建、回读、更新原行、再次回读和重复提交，确认 `record_id` 不变，人工列不变。检查普通成员只能提交声明并读回执，拿不到服务密钥。命令 `run`/`status`/`sync-all`：全部同步（及可选快照与对账）完成返回 `0`，部分成功或存在可重试缺口返回 `2`（部分表失败时自动保留上次健康快照）；配置、并发锁或凭据失败返回 `1`。

## 出错后怎么办

文件系统和飞书之间没有跨系统原子事务。这里的“同时更新”是一个可追踪的完整入库流程：文件先安全发布，任务持久化，台账回写且回读一致后才完成。飞书故障不删除已发布文件，也不伪造完成状态。

| 状态或错误 | 下一步 |
| --- | --- |
| requested / pending | 等 worker 接收并写入；未部署或缺配置时一直待同步 |
| retry / worker_error | 查看安全错误码；恢复应用权限或网络后自动重试，原任务保留 |
| uncertain / creating | 创建可能已被飞书接受；重试时先按 `平台资产ID` 回查（含全表兜底扫描），查到唯一记录即自动恢复绑定并校验 `synced`，绝不盲目重复创建 |
| existing_title_requires_admin_binding | 同表存在多条同名记录（或配置关闭自动认领），管理员核对已有人工行并填写 `bindings`，下次运行自动立即重放 |
| existing_title_conflicting_asset_id | 同名行已填有其他 `平台资产ID`，禁止覆盖，需管理员核对 |
| bound_record_deleted | 本地已绑定的飞书记录已在远端被删除（如 `1254043`/`1254004`/HTTP 404）；确认非误操作后执行 `unbind` 解除旧绑定再重跑同步 |
| create_outcome_unknown | 多次回查仍未找到已创建记录，管理员查台账与审计记录；确认未创建后在停服、备份队列的前提下处置该任务。程序不会自行清空身份映射重建 |
| blocked_by_previous | 先解决同一资源前一版本的问题 |
| publication_not_currently_shared | 资源已撤下声明或不再公开，停止新增回写；不自动删除飞书既有记录 |
| synced | 最近一次回写已回读确认；它不证明许可、载荷内容或模型可用性 |

记录映射和 SQLite 队列必须持久化备份。禁止为了清错删除队列、重新生成资产 ID 或擅自删除台账记录。修改目标 Base/表需要新状态目录及迁移核对，程序拒绝套用旧目标的映射。

API 依据：[创建记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/create)、[更新记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/update)。创建使用 UUIDv4 `client_token`；长期去重依赖稳定资产 ID、持久化映射与回读，不能假设远端幂等 token 永久有效。
