# Sounex 共享资源库目录规范

本目录属于 Sounex 团队共享公库三目录（`/data/share/datasets/`、`/data/share/models/`、`/data/share/bench/`），包含热盘（`/data/share`）与冷盘（`/data/share_cold`）两级存储。总目录说明见 `/data/share/README.md`；**`/data/share/public/` 仅用于科研与产品交接**，个人开发与过程文件放 `/data/users/<本人账号>/`，请勿把准备入公库的数据、模型或 Bench 放到 `/data/share/public/`。成员及本地 Agent 入库、升级版本、维护元数据或冷热迁移时，统一遵循以下约束：

## 1. 目录结构

每个独立共享资源占据一级子目录 `<slug>`（仅允许字母、数字、`.`、`_`、`-`），内部结构如下：

- `sounex-asset.json`：必填短元数据宣言（<= 32 KiB），含 `schema`、`kind`、`visibility`、`title`、`version`、`summary`、`source`、`license`、`quantity`、`usage`（Bench 另含 `task`、`split`、`metric`），可选 `aliases`、`owner`、`storage_tier` 及脚本签发的 `ledger_sync`。
- `README.md`：必填人类可读说明，记录来源、固定版本、负责人、许可限制与使用方式；缺失 `README.md` 将在后台巡检中标记为异常。
- `releases/<version>/payload/`：当前固定版本的不可变载荷文件（禁止软链接与特殊文件）。
- `releases/<version>/manifest.jsonl`：逐文件相对路径、字节数与 SHA-256 清单。

## 2. 写入与同步纪律

- **禁止手工覆写历史版本**：升级同资源请新增 `releases/<新版本>`（使用 `--update-version`），保留已有历史版本目录。
- **确定性入库与即时同步台账**：使用 `asset_publish.py` 完成暂存、校验、防覆盖原子发布与飞书总台账同步；使用 `--sync-ledger-url` 时必须通过 `--owner` 或元数据明确负责人。
- **冷热迁移必须走规范流程**：将不常用资源从热盘迁至冷盘 `/data/share_cold/<库>/<slug>` 时，请使用 `asset_publish.py --move-to-cold`，确保先写冷盘并校验签名、同步更新飞书与目录路径、失败自动回滚，切勿直接手工 `mv` 导致台账脱节。
- **字段归属边界**：盘上 `sounex-asset.json` 与 `README.md` 对路径、版本、负责人与 `平台入库信息` 负责；飞书人工列（申请进度、分类、备注及人工修改的负责人/名称）由团队共同维护，自动化脚本绝不覆盖人工已填列。
- **禁止接触密钥**：成员及本地 Agent 不持有飞书 App Secret，仅通过本机回环受控同步接口提交经磁盘签名的资源标识。
