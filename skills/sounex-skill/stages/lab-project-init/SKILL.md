---
name: lab-project-init
description: 在新建或交接项目时查询实验室可用资源、同方向成果及固定评测方案，记录可复现的研究起点。
---

1. 从研究问题、目标人群或任务关键词出发。用 `platform_overview()` 查看库藏，再分别用 `asset_catalog(kind="dataset", query=...)`、`kind="model"` 或 `kind="bench"` 搜索。将实际命中的 ID 传给 `asset_catalog(asset_id=...)`，核对来源、许可、版本与原件状态。成员电脑可经已有 SSH 在实际运行节点对选中的文件做最小试读。共享盘路径通常位于服务器。
2. 用 `project_context(query=...)` 找团队方向，再用 `project_context(project_id=...)` 查选中项目的实验、指标和证据。同一方向可有多个独立项目。记录与研究问题相符的前期工作，注明项目 ID、指标定义和来源。已有项目沿用稳定编号；新项目在归属确认前即可查询资源、开展获准分析。
3. 优先检查正式 Bench 资料卡及对应固定版本，核对任务、固定划分、指标方向和评测命令。库只追踪 `/data/share/bench/`。用 `workspace_documents(document_id="sounex-intake-bench")` 查询现行规范，离线可读安装包 `references/intake/bench.md` 与服务器 `/data/share/bench/README.md`。数据相关时按授权和协议控制参与者重叠，比较实验须使用相同的划分与指标。
4. 在项目电子实验记录本记录研究问题、选用的资源 ID 和版本、采用的 Bench 及评测口径、参考结果及来源。后续按[训练前检查](../lab-training-preflight/SKILL.md)核对机器与归属，通过本机 MLflow 获取真实运行证据。
