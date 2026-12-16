# 服务器资源与飞书台账对账

对账由 `lab-resource-reconcile` 执行，只比较已保存的元数据。它不启动新扫盘、不调用大模型、不读大文件，不修改台账或服务器原件。管理员确认后的文件整理仍走原操作流程。

**当前交付状态：代码、Skill 与调度模板已提供；飞书应用授权尚未通过，生产实时对账和新定时器保持关闭。** 离线演练不代表已经读取了最新三张表。公库上传写回台账是另一条流程，不因本功能测试通过而宣称写回已启用。

## 数据从哪里来

| 输入 | 使用范围和限制 |
| --- | --- |
| 夜间存储扫描 `settings.json`、`heads/`、`snapshots/*.sqlite3` | 复用已有只读索引。读取热盘 `/data/share/{datasets,models,bench}` 与冷盘 `/data/share_cold/{datasets,models,bench}` 一级目录、检查共享目录是否存在 `README.md`、提取个人目录中已有 `sounex-asset.json` 的目录线索，以及台账登记的精确路径；不遍历原数据。过期或部分扫描不能证明目录不存在 |
| `shared-assets.json` | 补充热盘与冷盘三库已发布声明、负责人、存储层级、`README.md` 存在性、固定版本与稳定资产 ID。浅层索引会过滤未声明目录，只能证明所见条目存在，不能据此证明其他目录不存在 |
| 授权保存的三表台账快照 | dataset、model、bench 分别标明来源表、时间、完整性和行 ID。无权限、分页失败或过期，跳过该类核对 |
| 授权保存的 library JSON | 提供人工确认的 `ledger_refs` 与卡片路径。允许一行台账关联多个子集、版本卡片，不按标题猜测关系 |

对账报告包含私有路径和管理意见，放在权限 `0700` 的管理员运行目录，文件 `0600`；不接入普通成员的资源 API。个人目录里没有资产清单、没有台账登记的任意文件，目前无法自动识别为数据集或模型，应由成员补充资产说明。报告会明确这一识别范围。

## 台账快照格式

台账读取器应在全部分页完成后原子发布快照；权限失败不能用空 records 覆盖成功结果。当前没有新增飞书抓取器，也不使用个人会话绕过应用权限。权限开通后接入现有授权导出流程，映射成以下合同，再做真实三表测试：

```json
{
  "schema": "sounex.ledger-snapshot.v1",
  "tables": [
    {
      "kind": "dataset",
      "table_id": "实际表ID",
      "observed_at": "2026-12-09T02:00:00+08:00",
      "status": "complete",
      "records": [
        {
          "record_id": "实际记录ID",
          "asset_id": "sounex:dataset:实际slug",
          "path": "/data/share/datasets/实际slug",
          "node": "share",
          "version": "实际固定版本"
        }
      ]
    }
  ]
}
```

`kind` 为 dataset/model/bench，每类一张表；`status` 为 complete/partial/unavailable。示例仅展示一类，另外两类缺失时必须跳过。`record_id` 必填；`asset_id`、`path`、`version` 只有确认时才填，可选保留 `human_fields`（飞书人工列只读快照）。可通过 `asset_ledger.py snapshot --config ... --out ...` 拉取三表并生成该格式快照。路径支持标准绝对路径及 `101:/abs`、`47:/abs`、`share:/abs` 前缀写法；若人工手填了相对路径、中文说明（如“待申请”）或缺少节点的私有路径，对账器不会整表抛错中止，而是将该行优雅归类为 `unmapped_ledger` 或 `path_mismatch` 差异并在 `detail` 中说明原因。不得把展示卡片列表当成完整台账，也不得把多张卡片数量与台账行数直接比较。

## 怎样运行和处理

代码入口 `resource_reconcile.py`；Skill 包入口 `scripts/resource_maintenance.py reconcile`。以仓库 `deploy/resource-reconciliation.example.json`（发行包内 `assets/resource-reconciliation.example.json`）为配置起点，所有输入路径和运行目录均可配置。`enabled` 默认 false；此状态直接退出，不读取来源。**目前保持 false。** 后续在权限和完整快照通过验收后才设 true。

```sh
python3 /实际包目录/scripts/resource_maintenance.py reconcile run \
  --config /私有目录/resource-reconciliation.json
```

默认新鲜度为 36 小时，可配置 `max_age_hours`（最多 168 小时）；时区用 ISO 8601 保存。输出 `latest.json` 和人读 `report.md`。没有差异项但来源未齐，不表示三库与台账一致。

| 问题 | 管理员应核对什么 |
| --- | --- |
| 服务器资源尚未关联台账 | 是否为独立资源、是否该纳入总表；补登记或明确它是已有资源的子集 |
| 台账条目尚未关联服务器位置 | 是否尚未下载、是否受限，还是缺少位置登记 |
| 台账位置在完整快照中未找到 | 原路径是否变化、挂载是否正常；不据此删除任何文件 |
| 类型、路径或固定版本不一致 | 核对资产 ID、具体版本和实际使用范围；仅同名不自动绑定 |
| 同一资产 ID 对应多行台账 | 由维护人确认记录关系；多张卡片对应一行台账本身不是问题 |
| 共享资源目录缺少 README.md 说明文件 | 补齐资源根目录 `README.md`（来源、版本、负责人、许可与用法），再次巡检后自动归档为已解决 |

管理员记录处理意见：

```sh
python3 /实际包目录/scripts/resource_maintenance.py reconcile decide \
  --state /私有运行目录/resource-reconciliation \
  --finding difference-实际问题ID --status accepted_difference \
  --reviewer '实际处理人' --note '核实为独立子集，保留现有组织方式'
```

状态为 open（待处理）、in_progress（处理中）、accepted_difference（确认保留差异）、resolved（已解决）。`decisions.jsonl` 追加记录并绑定当时证据摘要。下次来源时间更新但事实不变，处理意见保留；事实变化重新打开。若本轮确实核对到对应关系已修复，标记差异消失；权限或覆盖不足保留旧问题并标“本轮无法复核”。手工声明已解决但下轮仍发现问题，会重新打开。

这些状态是工作记录，不执行文件清理、台账写入或权限调整。CLI 由具有私有运行目录写权限的管理员使用，不提供面向普通成员的写入接口。

## Linux 定时配置（尚未启用）

提供 `deploy/research-resource-reconcile.service` 和 `.timer`，发行包也附在 `assets/` 中。计划北京时间每天 06:30 复用夜间 02:00 扫描结果；有 0–5 分钟随机延迟。未完成的扫描不会被强行等待或重启，对应条目标记覆盖不足。无需提高扫描频率。

启用前核对：共享 Skill 已升级到包含本功能的版本；三个表的完整授权导出和 library 快照在运行目录持续刷新；配置与报告目录权限正确。然后安装配置至 `/etc/research-resource-reconcile.json`，由维护者创建私有运行目录，校验一次真实 run，再安装并启用 systemd 单元。模板不附带模型或飞书密钥。本轮因授权未通过，不执行这些启用操作。

本对账调度默认只执行差异核对、输出只读报告，不移动或删除任何文件。若飞书表已配置专门的文本巡检列（如 `audit_field: "平台巡检状态"`），管理员可另行运行 `asset_ledger.py audit-report --config ... --reconcile-report latest.json` 仅向存在差异的已有记录写入简明巡检摘要（未配置该列时自动跳过并返回 `audit_column_not_configured`）。卡片另走[自动起草、人工发布流程](resource-card-review.md)，其独立定时器只生成草稿，必须人工确认后发布。
