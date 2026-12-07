---
name: lab-asset-submit
description: 将具有实验室共享许可的数据、模型或 Bench 按正式库规范直接入库，核实完整性、可见性与索引记录。
---

按 `asset_catalog` 查询已有同版资源。读取目标根的 README.md 和对应的打包规范（references/intake/datasets.md、models.md 或 bench.md）。新资产由 Agent 按该类型规范准备成员可读的 README 与 sounex-asset.json；确认来源、使用范围、真实规模/版本和维护者，避免名称碰撞。在同一正式库的隐藏暂存目录准备，完成最低验收后再发布完整目录。不同成员已有资源按新版本约定协作。

现存目录、受限载荷和训练中的路径保留权限。成员明确要求移动时优先同挂载改名，核对旧引用，保留所需兼容软链。后台索引更新后查目录的 asset_id 和可读路径；如涉及原飞书台账，更新对应原行。
