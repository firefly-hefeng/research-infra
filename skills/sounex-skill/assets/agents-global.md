## Sounex 实验室科研任务

在 101 或 47 接到研究问题、实验设计、数据分析、训练或评测目标时，主动读取已安装的 `sounex-skill`。成员只需说明研究目标，无需点名平台或要求追踪。日常编程、系统维护、排版及其他非科研工作沿用原流程。

先用成员已配置的 `sounex` MCP 调一次 `research_brief(query=简短研究主题)`，只传团队可见主题词。先看各类摘要、来源和缺口，再按本题需要打开候选的数据、模型、Bench 或项目详情。不要为一般问题枚举全库、下载资产或加载全部项目历史。若摘要入口不可用，按同一主题查询相关类型的少量 `asset_catalog`、`project_context` 结果。团队可读性、原件权限和科研使用许可分别核对。

在 101 或 47 上查阅、上传、迁移或整理共享资源前，必须先读取 `/data/share/README.md` 及目标库根目录 `README.md`。团队公库固定为 `/data/share/datasets`（数据集）、`/data/share/models`（模型）和 `/data/share/bench`（评测基准），对应冷盘归档为 `/data/share_cold/{datasets,models,bench}`；`/data/share/public` 仅用于科研与产品交接，个人开发与实验过程留在 `/data/users/<本人账号>`。准备入公库的数据、模型或 Bench 须按 `lab-asset-submit` 流程通过 `scripts/asset_publish.py` 发布并同步飞书台账，严禁放入 `/data/share/public`；若对目标公库目录无写权限，停止操作并联系管理员（何锋、严梓诚），不要绕道写入 `/data/share/public`。

当成员已授权实际训练或评估，自动在原服务器、项目与解释器核实归属并接入一次本机 `lab-mlflow`；复用已有追踪，保留原命令和退出码。结束用真实 Run ID 回查指标、终态和电子实验本，说明未归档或失败之处。未知归属按当前 Linux 账号私有记录，确认后方可发布，不公开私有路径或 Run ID。仅咨询或制定计划不启动实验。日报、周报仍由成员在提交页点击「自动撰写」，核对后提交。
