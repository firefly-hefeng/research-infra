---
name: lab-asset-submit
description: 按 Sounex 规范将获准团队共享的数据集、模型或 Bench 上传到对应库，维护资料卡、固定版本与文件清单，并核对发布和索引结果。
---

# 数据与模型上传

数据集或模型先读 [上传规范](../../references/upload-standard.md) 和真实目标库 README；Bench 沿用 [Bench 规范](../../references/intake/bench.md)。按 `asset_catalog` 查已有同版资源，用本人实际权限执行。

## 分工边界

- **大模型只做语义提炼与合规核对**：根据用户提供的来源、用途、版本、负责人（`owner`）、许可依据及可选别名（`aliases`），整理一份干净的 `semantic.json`（含 `title`、`version`、`summary`、`source`、`license`、`quantity`、`usage`，Bench 另补 `task`、`split`、`metric`），并提醒核对许可、格式与成员可读性；不手算 SHA-256、不手工拼 `ledger_sync` 摘要、不索取飞书密钥。
- **确定性入库与即时同步一律由脚本执行**：统一调用 `python3 <包目录>/scripts/asset_publish.py`，把暂存区创建、载荷拷贝、逐文件 `manifest.jsonl`（SHA-256 与字节数）、`README.md` 补齐、`sounex-asset.json` 写出、`asset_check.py` 结构校验、防覆盖原子发布（失败自动清理 `.staging-*`）、`--owner` 记录与 `--sync-ledger-url` 本机回环即时写飞书台账一次跑完。

## 标准命令

```sh
# 1. 先预检计划（零副作用）
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --source-dir <源目录> --meta <semantic.json> \
  --owner <负责人> --dry-run

# 2. 首次原子发布并立即同步飞书台账（101 与 47 统一经 :8772 回环隧道转发至门户代写，成员零接触飞书密钥）
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --source-dir <源目录> --meta <semantic.json> \
  --owner <负责人> --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync \
  --verify-mcp http://127.0.0.1:8772/mcp

# 3. 同资源发布新版本（保留历史 releases/<旧版本>，不覆写旧版）
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --source-dir <新版源目录> --meta <semantic-v2.json> \
  --owner <负责人> --update-version --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync

# 4. 仅更新元数据或负责人（不改动 releases/）
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --owner <新负责人> --update-meta \
  --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync

# 5. 将已发布且停止写入的热盘资源迁至冷盘，保留热盘备份和旧入口
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --owner <负责人> --move-to-cold \
  --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync
```

如需初始化三库根目录规范 `README.md`，可运行 `python3 <包目录>/scripts/asset_publish.py --ensure-root-readme [--share-root <热盘根>] [--cold-root <冷盘根>]`（默认不覆盖已有非空文件）。
如需单独复核已有目录，可直接运行 `python3 <包目录>/scripts/asset_check.py --kind dataset|model|bench --root <实际目录> [--storage-tier hot|cold] [--request-ledger-sync] [--share-root <根目录>]`。

## 冷迁与恢复

先核实两机已挂载热盘与冷盘、原件允许团队读取、写入任务已暂停。受限文件或目录需单独核对权限，不能为迁移直接放开读取。发布、改卡和冷迁在热盘对应库使用同一资源的 `.publishing-<资源ID>` 目录互斥。遇到占用先核对两机任务。进程意外退出留下的空锁目录由维护者确认后处理。

冷迁比对源目录清单与文件属性，回读冷盘载荷并校验 SHA-256。成功后 `files.compatibility_link` 是原热盘入口，指向冷盘实体。后续更新请加 `--storage-tier cold`。原件保留在 `files.source_backup`（热盘 `.migration-backup-*/original`，外层权限 0700），仍占用热盘空间。旧进程可能通过已打开的文件继续写入备份。维护者应核对两机可读性、存量任务、台账和备份差异后再决定是否回收。

切换失败时先检查旧入口。若原路径已被其他任务占用，按错误提示核对 `.migration-backup-*` 与冷盘目录，保留两侧新增文件。已可见的失败副本可能移到冷盘 `.failed-cold-*`，核实后再处理。恢复时先暂停同资源写入，核对备份和冷盘差异，确认旧入口确实指向本次冷迁目标后再由维护者还原热盘目录，并复查台账。

## 汇报口径

输出必须分开说明 **文件（`files`）**、**索引（`index`）**、**台账（`ledger`）** 三个状态：

- 只有本版回执 `ledger.state == "synced"` 且带真实 `record_id` 与 `verified_at`，才可汇报文件与台账均已完成。
- 同步写入飞书时会在 `平台入库信息` 记录负责人，仅在负责人列为空时补填。已有绑定或 `平台资产ID` 优先。若启用了同名认领，人工申请行须唯一、无冲突 ID，且已有路径与本次入库一致。重名、路径或归属冲突交由管理员核对绑定，不自行另造记录。
- 若本机同步服务不可达、权限不足、网络故障或结果不明，脚本诚实返回 `status="partial"`、`files.state="published"`、`ledger.state="sync_failed"` 及安全错误码；严禁假装 `synced`。磁盘落盘或冷迁成功但 HTTP 同步失败时，已核验文件保持不动，按原 `kind`/`slug`/`owner` 补跑 `--update-meta`（冷盘另加 `--storage-tier cold`）带 `--sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync` 即可在原记录上恢复一致。现存路径、受限载荷与他人的产物不移动、不覆盖、不扩权。
