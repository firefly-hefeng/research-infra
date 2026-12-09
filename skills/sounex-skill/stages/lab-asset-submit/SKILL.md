---
name: lab-asset-submit
description: 按 Sounex 规范将获准团队共享的数据集、模型或 Bench 上传到对应库，维护资料卡、固定版本与文件清单，并核对发布和索引结果。
---

# 数据与模型上传

数据集或模型先读 [上传规范](../../references/upload-standard.md) 和真实目标库 README；Bench 沿用 [Bench 规范](../../references/intake/bench.md)。按 `asset_catalog` 查已有同版资源，用本人实际权限执行。

用户提供来源位置、用途、版本和许可依据。Agent 补齐人读 README、现有 `sounex-asset.json` 与逐文件清单；在同库独立隐藏暂存区完成传输和核验，保留源文件。新数据集进入 datasets，新权重／适配器进入 models。既有资料卡指定路径和权限优先，不新建“data sheet”目录。

运行 `python3 <包目录>/scripts/asset_check.py --kind dataset或model或bench --root <实际暂存目录>`。此命令仅检查结构、清单和文件大小；另核对许可、格式、真实传输完成、样例及成员可读性。新 Bench 使用固定版本布局并提供 task、split、metric；旧资产不为通过检查而搬迁。使用不覆盖目标的发布方式，新版本不覆盖旧版；冲突或未确认权限时停止相关写入。

正式发布并完成上述核验后，再对 `/data/share/datasets|models|bench/<资源ID>` 运行同一命令，增加 `--request-ledger-sync`，请求内置 Agent 更新飞书总台账。它只设置请求标记，不能代表飞书已更新；成员不索取或分发平台应用密钥。

回查目录 asset_id、版本、实际路径及 `ledger_sync`。只有本版回执为 `synced`，并有 `record_id`、`verified_at` 才报告“文件与台账均完成”。已有同名人工行交给管理员绑定原 ID；权限不足、网络故障、结果不明或 worker 尚未部署时，报告“文件已发布、台账待同步”及错误码，不自行另造记录。输出分别说明文件、索引、台账三个状态。现存路径、受限载荷和别人的产物不移动、不扩权。
