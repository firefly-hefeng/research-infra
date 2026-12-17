# 公库上传与飞书总台账同步

**2026-12-17 生产状态**　三张台账已通过只读预检，自动回写仍关闭。下文的同步命令仅供获准试写或启用后使用。文件已发布时，请先核对台账回执，避免重复上传。[验收记录](../experiments/2026-12-17-release-review.md)

飞书是人工共同维护的总台账。启用同步并将资源发布到 `datasets`、`models` 或 `bench` 后，平台内置 Agent 将该资源的共享目录、版本、规模、简介、来源和许可回写到对应台账。每个资源目录对应一条记录；增加版本更新原记录，不按文件、分片或样本创建新行。详细资料卡仍由 Skill 独立整理。

## 成员怎样使用

先按[入库规范](incoming-guide.md)完成传输、许可确认、固定版本发布和文件清单检查。推荐使用 Sounex Skill 的 `lab-asset-submit` 调用 `asset_publish.py` 完成发布、负责人登记与即时回写飞书：

```sh
python3 /data/share/tools/sounex-skill/current/scripts/asset_publish.py \
  --kind dataset --slug 实际资源ID --source-dir <本地源目录> --meta <semantic.json> \
  --owner <负责人> --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync
```

迁至冷盘时使用 `--move-to-cold --owner <负责人> --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync`。同一资源的发布、改版和迁移共用一把短时写锁。迁移前先暂停其他写入，确保目录内的文件允许团队读取。程序回读冷盘载荷并核对 SHA-256，切换期间多次复核原目录。原热盘路径改为指向同一冷盘实体的软链接，核对链接后才生成同步标记。

迁移回执的 `files.source_backup` 指向热盘受保护的原件。**备份仍占空间**。待两节点验证读取、原件差异和飞书记录后再由维护者决定回收。出现并发写入或同名新目录时保留现场，按错误中记录的路径检查两侧，不覆盖重新创建的入口。若文件已发布但飞书同步失败，保留冷盘文件，使用下方 `sync-asset` 命令并指定 `--storage-tier cold` 重试。显式重试会重新读取飞书原行，不能凭本地相同摘要判定已同步。

仅复核已有目录时使用下列命令，冷盘资源请采用冷盘实体目录。

```sh
python3 /data/share/tools/sounex-skill/current/scripts/asset_check.py \
  --kind dataset --root /data/share/datasets/实际资源ID [--storage-tier hot|cold] --request-ledger-sync
```

模型改为 `--kind model` 和 `models` 路径。新 Bench 使用相同固定版本布局、额外填写 task/split/metric 后可用 `--kind bench`；历史 Bench 入口不强制重排目录。

标记同时绑定版本、可选别名（`aliases`）、负责人（`owner`）、存储层级（`storage_tier`）和短元数据摘要；只计算不足 32 KiB 的声明，不重复读取大型数据或权重。资料卡核心字段改变后重新检查、提交请求，旧标记不能授权新内容回写。不要手工填写 ready 或自行拼接摘要。

成员不需要飞书密钥。101 本机门户（`:8765`）提供受控的 `POST /internal/asset-ledger/sync`，并由同机回环服务 `platform_mcp_http.py`（`:8772`，原有 17 个 `/mcp` 只读工具保持纯只读不变）在同端口暴露该受控写入转发路由并透传至本机门户，便于 101 与 47（经 `sounex-mcp-link` 复用 `:8772` 隧道）成员统一使用 `http://127.0.0.1:8772/internal/asset-ledger/sync`（亦兼容直接指定本机门户端口）。该路由仅限本机直连回环、严格拒绝任何代理/网关/浏览器来源头、要求 `X-Requested-With: SounexAssetCLI`，服务端亲自校验磁盘签名后的 `sounex-asset.json` 再代写飞书，不信任调用方伪造元数据。同步完成后直接返回真实 `record_id` 与 `verified_at`；若本地服务不可达或写飞书失败，诚实返回 `files=published`、`ledger.state=sync_failed` 及安全错误码。标记 `requested` 表示仅落盘待同步，不能报“整个入库完成”。只有返回本版 `ledger_sync.state=synced`、`record_id` 和 `verified_at` 后，才确认“文件与台账均已更新”。可从已授权的 `GET /api/platform/library?kind=dataset&q=<名称>` 或 MCP `asset_catalog` 读取回执。元数据改变后旧回执不会被当成本版成功。后台定时任务负责热/冷盘双层巡检、对账与兜底同步。

## 飞书需要配置什么

应用授权、表格访问权和实际写入验收分开完成。成员不需要另领令牌。

1. **应用负责人**　在[开发者后台](https://open.feishu.cn/app)选中与 101 服务端应用 ID 相同的自建应用。进入「权限管理 → 开通权限 → 应用身份」，开通 `bitable:app:readonly`，台账还需 `base:record:create` 和 `base:record:update`。按知识库链接解析时再开通 `wiki:node:read`。仅用直接 Base 地址时可省略此项。不需要更改登录流程或开通离线续登。
2. **企业管理员**　在「版本管理与发布」创建版本并申请发布。管理员通过审批后，核对线上生效版本已包含以上权限。[飞书 99991672 处理说明](https://open.feishu.cn/document/faq/trouble-shooting/how-to-fix-the-99991672-error?lang=zh-CN)
3. **表格所有者**　分别打开项目主表和[存放登记台账](https://wcn5kauqqbj1.feishu.cn/wiki/IOXpw0ITOi8TnOkLsZ3cniWande?table=tbl9Ggk0cGF0Zlxz&view=vew5x8yw5H)，从右上角「… → 更多 → 添加文档应用」选择同一应用。项目表 `tblsbLoOmK401eac` 及指定视图仅给阅读权限。台账三表给可阅读、新建和更新目标记录的权限。若开了高级权限，再核对应用角色能访问目标表、行和下列字段。使用知识库节点时同时确认可读节点。[飞书文档应用说明](https://open.feishu.cn/document/server-docs/docs/docs-overview?lang=zh-CN)
4. **后端维护者**　用服务端应用身份复读项目字段及记录，确认项目同步的本次读取成功且采集时间前进。按下方步骤核对三表。不在聊天、命令行或日志中粘贴应用密钥、令牌或记录正文。

目标知识库节点为 `IOXpw0ITOi8TnOkLsZ3cniWande`。API 需要节点指向 Base 的 `obj_token`，不能拿 wiki token 代替；有直接 Base token 时不要求 wiki 读取权限，否则需开通 wiki 节点读取权限才能解析。

每张接入表保留原来的人工列，增加以下两列，类型均为文本：

| 列名 | 用途 |
| --- | --- |
| 平台资产ID | 稳定标识，如 `sounex:dataset:my-resource`，防止重试或版本变更生成重复行 |
| 平台入库信息 | 人能直接阅读的多行简介，列出共享目录（含热/冷盘）、负责人、版本、规模、来源、许可和使用说明 |
| 负责人 / 跟进人 / 申请或提供人（可选） | 可通过表配置 `owner_field` 指定文本列（或自动匹配已有空文本列）；仅新建行或目标单元格当前为空时补填，绝不覆盖人工已填内容 |
| 平台巡检状态（可选） | 可通过表配置 `audit_field` 指定专门巡检文本列，由 `asset_ledger.py audit-report` 仅向已有异常记录写入简明巡检摘要（不建行、不删行、不改其他列）；未配置该列时优雅跳过并返回 `audit_column_not_configured` |

程序不自动改动表结构。新行仅填主名称列及上述两列；更新既有行只修改这两列，保留人工名称、分类、申请进度和意见。这确立了盘上资产声明（`sounex-asset.json` / `README.md`）与飞书台账的字段权威边界：资产 ID、共享目录、固定版本与 `平台入库信息` 以盘上声明为准并单向刷新飞书与门户卡片；人工调整的显示名、审批状态、负责人与备注以飞书人工列为准，机器绝不覆盖；私有 `0600` 对账快照保留全部人工列供管理员核对，门户公开卡片仅按团队可见白名单只读投影非敏感人工列。人工仍负责总台账分类；不能把机器发现的目录直接解释为人工审批通过。

已登记的申请行优先用受控配置 `bindings` 绑定稳定资产 ID 与原 `rec...`。默认开启 `auto_claim_unique_title`，可设为 `false` 仅允许人工指定。自动绑定要求同表仅有一行的规范化主名称与标题或已签名别名精确匹配，未绑定其他资产。更新前重新读取名称和位置，已有地址必须与本次发布目录一致。多行同名、位置不符、地址无法识别或资产 ID 冲突时停止写入，管理员核查后再绑定。普通成员不能在资料卡指定记录 ID。

读取台账时，若人工列仍是同一资产的热盘兼容入口，且机器列中冷盘目录与稳定 ID 一致，目录展示采用冷盘路径。不同资产的人工路径仍进入差异核对。旧版 `/data/share_cold/public/rmp/` 归档行保留实际目录，单独标明的旧入口不挤占主地址。人工原列始终保留。

## 服务器配置与启用

以下是部署方法，**提供这些文件不代表服务器已经启用或权限已验证**。只在 101 启用一个写入 worker；47 访问同一共享盘并提交标记，不再启动第二个写入服务。系统无需新增依赖，使用 Python 标准库和现有 systemd。

1. 将 `asset_ledger.py`、更新后的 `shared_assets.py` 放到 `/opt/sounex/shared-assets/`；由管理员维护代码，不由成员覆盖。
2. 使用发布目录内的 `tools/prepare_asset_ledger.py` 和随包模板，按下文只读预检。核对三张表的文本主列，数据为 `tbl9Ggk0cGF0Zlxz` 的「数据名称」，模型为 `tblrgUauqxBr0Sb5` 的「模型名称」，Bench 为 `tblb9Clct6Rl6eP0` 的「Bench 名称」。保留历史配置和绑定。候选配置关闭按名称自动认领，待人工核对绑定及单项写入后再由管理员安装为 `/etc/research-asset-ledger.json`，root 拥有，组 rmp 可读，建议 0640。
3. 创建 root 拥有、0600 的 `/etc/research-asset-ledger.env`，只包含 `RMP_FEISHU_APP_ID` 和 `RMP_FEISHU_APP_SECRET`。systemd 读取并传给服务进程。不得把密钥写进 Skill、共享目录、Git 或用户 MCP。服务沿用现有 rmp 平台账号，其他成员使用各自 Linux 账号；共享 rmp 登录的人与平台具有相同 OS 身份，无法靠这个服务隔离权限。
4. 建立 `/var/lib/research-data-center/state/asset-ledger`，属主 rmp、权限 0700。其中 SQLite 保存待办与原记录映射，`status.json` 是只读回执；门户同账号读取并按可见资源投影，不向普通成员输出整份内部队列。
   仅在启用 `--reconcile-config` 时，另行建立同级 `resource-reconciliation` 目录，属主和权限相同。未启用时系统服务会忽略该目录缺失。
5. 安装 `deploy/research-shared-assets.service`（已含 `--cold-share /data/share_cold`，确保热/冷双层资产均进入门户目录）、`deploy/research-data-center.service`（已通过可选 `EnvironmentFile=-/etc/research-asset-ledger.env`、`--asset-ledger-config`、`--asset-ledger-state-dir`、`--cold-share-root` 及 `ReadWritePaths` 接通本机 `POST /internal/asset-ledger/sync`，未部署配置时门户仍正常启动并返回 `503 ledger_sync_not_configured`）以及 `deploy/research-asset-ledger.service` 和 `.timer`，先做下面的人工核验，再 `systemctl enable --now research-asset-ledger.timer`。队列中每个任务失败后退避 1–60 分钟；同一资源的后续版本等待前序任务确定，不阻塞其他资源。
6. 现网使用独立发布目录。合并部署时保留正在运行的数据库、状态目录、存储树和资源卡审核配置，先核对 systemd 最终启动参数，不要直接覆盖现网单元。门户、台账任务、成员工具和 MCP 一起核对版本。MCP 需包含 `tools/platform_mcp.py`、`platform_mcp_source.py`、`platform_mcp_progress.py` 和 `platform_mcp_http.py`。启用可选对账前还需安装 `resource_reconcile.py` 及其依赖。

**首次检查**　在完整门户发布目录，由服务账户使用相同的应用环境执行下列命令。不要将候选文件直接放入正式配置路径。仅检查时省略 `--out`。若已取得同租户的真实 `/base/…` 链接，可用 `--base-url-stdin` 从受保护的文件重定向读取一行，跳过知识库解析。

```sh
umask 077
candidate_dir=$(mktemp -d)
python3 tools/prepare_asset_ledger.py --out "$candidate_dir/candidate.json"
```

只有三表字段及读取检查均成功才创建候选文件。文件已存在会拒绝覆盖，输出的 `write_verified` 始终为 `false`。用候选文件和独立状态目录按下文做单项验收。验收前保持台账定时器关闭，门户也不要指向候选文件。首次 `sync-all` 可能处理历史积压，先逐项核对影响范围。

**已安装配置的复查**　通过 systemd 同一环境执行。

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

**预演和日志**　`asset_ledger.py` 仅支持 `audit-report --dry-run` 预览巡检写入。其他子命令带 `--dry-run` 在读取配置前直接拒绝。权限预检用 `check`。不要用 `run`、`sync-all` 或 `sync-asset` 预演，它们会提交真实写入。

`snapshot --out <私有文件>`（也可用 `--output` 或 `--snapshot-out`，只选一项）将全量记录保存到权限受限的文件。标准输出仅显示各表本次读取的状态、记录数和是否保留旧快照。读取失败且保留旧版时，零条表示本次未取到记录，不能据此认为原表为空。不指定输出文件会向标准输出发送完整快照，包含 Base 标识与人工列，只可接入受控的本地处理程序。

## 出错后怎么办

文件系统和飞书之间没有跨系统原子事务。这里的“同时更新”是一个可追踪的完整入库流程：文件先安全发布，任务持久化，台账回写且回读一致后才完成。飞书故障不删除已发布文件，也不伪造完成状态。

| 状态或错误 | 下一步 |
| --- | --- |
| requested / pending | 等 worker 接收并写入；未部署或缺配置时一直待同步 |
| retry / worker_error | 查看安全错误码；恢复应用权限或网络后自动重试，原任务保留 |
| uncertain / creating | 创建可能已被飞书接受；重试时先按 `平台资产ID` 回查（含全表兜底扫描），查到唯一记录即自动恢复绑定并校验 `synced`，绝不盲目重复创建 |
| existing_title_requires_admin_binding | 多行同名、行名有变、现有位置不符或关闭自动认领。管理员核对原行和真实地址后填写 `bindings` |
| existing_title_conflicting_asset_id | 同名行已填有其他 `平台资产ID`，禁止覆盖，需管理员核对 |
| bound_record_deleted | 本地已绑定的飞书记录已在远端被删除（如 `1254043`/`1254004`/HTTP 404）；确认非误操作后执行 `unbind` 解除旧绑定再重跑同步 |
| create_outcome_unknown | 多次回查仍未找到已创建记录，管理员查台账与审计记录；确认未创建后在停服、备份队列的前提下处置该任务。程序不会自行清空身份映射重建 |
| blocked_by_previous | 先解决同一资源前一版本的问题 |
| publication_not_currently_shared | 资源已撤下声明或不再公开，停止新增回写；不自动删除飞书既有记录 |
| synced | 最近一次回写已回读确认；它不证明许可、载荷内容或模型可用性 |

记录映射和 SQLite 队列必须持久化备份。禁止为了清错删除队列、重新生成资产 ID 或擅自删除台账记录。修改目标 Base/表需要新状态目录及迁移核对，程序拒绝套用旧目标的映射。

API 依据：[创建记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/create)、[更新记录](https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/update)。创建使用 UUIDv4 `client_token`；长期去重依赖稳定资产 ID、持久化映射与回读，不能假设远端幂等 token 永久有效。
