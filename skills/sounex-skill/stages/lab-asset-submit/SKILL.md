---
name: lab-asset-submit
description: 按 Sounex 规范将获准团队共享的数据集、模型或 Bench 上传到对应库，维护资料卡、固定版本与文件清单，并核对发布和索引结果。
---

# 数据与模型上传

数据集或模型先读 [上传规范](../../references/upload-standard.md) 和真实目标库 README；Bench 沿用 [Bench 规范](../../references/intake/bench.md)。按 `asset_catalog` 查已有同版资源，用本人实际权限执行。

用户提供来源位置、用途、版本和许可依据。Agent 补齐人读 README、现有 `sounex-asset.json` 与逐文件清单；在同库独立隐藏暂存区完成传输和核验，保留源文件。新数据集进入 datasets，新权重／适配器进入 models。既有资料卡指定路径和权限优先，不新建“data sheet”目录。

运行 `python3 <包目录>/scripts/asset_check.py --kind dataset或model --root <实际暂存目录>`。此命令仅检查结构、清单和文件大小；另核对许可、格式、真实传输完成、样例及成员可读性。使用不覆盖目标的发布方式，新版本不覆盖旧版；冲突或未确认权限时停止相关写入。

回查目录 asset_id、版本和实际路径；已有 Data sheet／飞书原记录保留其 ID，按已有写权限更新或交接待更新内容。输出分别说明文件发布、索引可查、台账更新的状态和缺口，不把扫描器或只读 API 当上传／发布接口。现存路径、受限载荷和别人的产物不移动、不扩权。
