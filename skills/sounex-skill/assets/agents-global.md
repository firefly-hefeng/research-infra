## Sounex 实验室科研任务

开始实验室研究或数据分析时，主动读取本机安装的 `sounex-skill`。在任何新项目中均可通过成员已配置的 `sounex` MCP 获取研究基础。先用 `platform_overview` 看当前资源，再按研究问题查询。

- 数据、模型和 Bench 用 `asset_catalog(kind=..., query=...)` 搜索，再用 `asset_catalog(asset_id=...)` 读卡。按卡核实固定版本、许可及原件位置，在实际运行节点用成员身份试读。只登记来源的资料须标明尚无可用原件。
- 用 `project_context(query=...)` 查同方向团队项目，选定实际项目 ID 后再读关键结果、指标与证据。新项目可以先复用已有研究基础，待归属核实后再绑定跟踪。
- Bench 只收录 `/data/share/bench/`。用卡片和现行规范（`workspace_documents(document_id="sounex-intake-bench")`）核对任务、固定划分、指标方向、评测命令及版本。训练前按 Skill 检查节点与项目归属，用本机 `lab-mlflow` 保留原启动命令，在项目实验本记录真实 Run ID、输入版本和关键结果。
- 日报、周报由成员在提交页点击「自动撰写」，审阅后提交。已归档报告可用 `member_reports` 查询。
