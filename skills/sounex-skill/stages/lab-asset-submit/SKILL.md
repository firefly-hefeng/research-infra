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

# 5. 将已发布热盘资源安全迁至冷盘（/data/share_cold），校验 SHA-256、更新元数据与 README 并即时同步台账（磁盘迁移阶段失败自动回滚）
python3 <包目录>/scripts/asset_publish.py \
  --kind dataset --slug <资源ID> --owner <负责人> --move-to-cold \
  --sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync
```

如需初始化三库根目录规范 `README.md`，可运行 `python3 <包目录>/scripts/asset_publish.py --ensure-root-readme [--share-root <热盘根>] [--cold-root <冷盘根>]`（默认不覆盖已有非空文件）。
如需单独复核已有目录，可直接运行 `python3 <包目录>/scripts/asset_check.py --kind dataset|model|bench --root <实际目录> [--storage-tier hot|cold] [--request-ledger-sync] [--share-root <根目录>]`。

## 汇报口径

输出必须分开说明 **文件（`files`）**、**索引（`index`）**、**台账（`ledger`）** 三个状态：

- 只有本版回执 `ledger.state == "synced"` 且带真实 `record_id` 与 `verified_at`，才可汇报文件与台账均已完成。
- 同步写入飞书时会自动记录负责人（写进 `平台入库信息`，且仅在飞书目标负责人列当前为空时安全补填，绝不覆盖人工已填列）；同表若存在唯一规范化同名且 `平台资产ID` 为空的人工申请行，会自动认领并保留人工列；若存在多条重名行或冲突 ID，则阻断交由管理员核对绑定，不自行另造记录。
- 若本机同步服务不可达、权限不足、网络故障或结果不明，脚本诚实返回 `status="partial"`、`files.state="published"`、`ledger.state="sync_failed"` 及安全错误码；严禁假装 `synced`。磁盘落盘或冷迁成功但 HTTP 同步失败时，已核验文件保持不动，按原 `kind`/`slug`/`owner` 补跑 `--update-meta`（冷盘另加 `--storage-tier cold`）带 `--sync-ledger-url http://127.0.0.1:8772/internal/asset-ledger/sync` 即可在原记录上恢复一致。现存路径、受限载荷与他人的产物不移动、不覆盖、不扩权。
