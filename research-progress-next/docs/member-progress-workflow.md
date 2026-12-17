# 成员项目与自动报告

进度总览新增 `#team?view=members&week=2026-W50`。现有项目页面和人工内容保留。按成员是共享研究内容的组织方式，草稿编辑、身份绑定和正式报告写入限本人；共享卡片不属于成员之间的私密通讯。

## 扫盘与飞书对应

飞书人工项目表是正式项目编号及成员的来源，扫描目录、MLflow 运行和历史候选可以多对一归并。读取时以有效根目录和当前权限为准，原始实验数据库、记录本历史不改写。人工盘点工作簿已有明确归并编号的条目，核对人员、主机和目录后可复用；名称相似只列建议。

已发布成果目录及资源登记中的明确关联也会复用：资源登记需匹配当前主机与根目录；成果目录需核对盘点条目、负责人、项目与条目的双向引用，以及落在该根目录内的有效来源。最终还要核对当前飞书项目及成员。来源标记为 `published_registry` 或 `published_storage`，与管理员人工确认分开记录。涉及多个项目、次要项目归属或相互矛盾的声明进入 `conflict`，不会仅凭名称选择一个项目。归并后成员卡片使用正式项目编号，旧编号继续用于查找历史笔记和运行，不重复展示为另一个项目。

`automatic-reports/project-mapping.json` 保存当前对应关系，`project-mapping-history/` 保存历史。`confirmed` 为已确认；`pending` 为待确认；`conflict` 表示声明、归属或来源不一致；`unavailable` 表示当前来源不可核实。取消人工覆盖后重新依据登记关系解析，不删除历史。含物理路径和 UID 的内容仅留在服务端。

历史 MLflow 运行按实验所属项目核对权限。跨项目副本的内部来源回执采用 `摘要:原项目ID`，本项目回执沿用原摘要。撤销归并或停用目录后，旧副本立即从新项目的归档数量和列表中排除。跟踪服务中断时，若索引缓存依赖已经撤销的项目，下载返回 503，待服务恢复后重新生成。

`GET /api/team/project-mappings` 返回不含物理路径的对应信息、`can_manage` 管理权限标识及飞书主表跳过行提示（`framework.skipped_rows` / `warnings`）。管理员可通过同源、已登录请求 `POST /api/team/project-mappings`（本地演示环境仅在 `demo=true` 且显式开启 `project_mapping.allow_demo_admin=true` 且未配置登录校验端口时允许演示管理员），提交 `root_id`、`project_id`（可为 null）、`expected_revision` 和 `note`；需要 `X-Requested-With: ResearchWeekly`。版本变化返回 409，保存后在节点快照就绪时更新扫描汇总（返回 `refresh_status`）。它不向飞书写入。

飞书表普通文字修订或其他行增删不会让无关项目的已确认映射掉线：读取与对齐按单条核心归并身份（`归并项目ID`、`record_id` 与成员资格）逐行校验，仅当具体项目被删、`record_id` 变化或成员移出 `主力人员` 时精准降级该条目；候选建议综合比对项目编号、名称、目录末级名与用途，但相似度仅生成 `suggestions` 供人确认，绝不越权自动 `confirmed`。已确认归并的旧目录与历史 MLflow 实验在记录本与归档查询中继续聚合到正式飞书方向下。

每小时 25 分由 `research-progress-sync-pipeline.timer` 调用服务，先读取飞书项目表，再对齐 `project-mapping.json` 与节点采集的证据。切换前停用原 `research-member-reports.timer`，避免两个任务同时刷新。凭据仅存服务器 `/etc/research-weekly/feishu-read.env`，字段为 `RMP_FEISHU_APP_ID`、`RMP_FEISHU_APP_SECRET`。启用 `framework_sync.enabled=true`。默认校验线上主表，也支持在 `framework_sync` 中显式配置 `source_url`（限定 `https://*.feishu.cn/base/...` 且支持 `allowed_base_token` / `table_id` / `view_id` 核对，演示模式下可选回环 `api_base`）。草稿行或归并项目 ID 重复的记录会跳过并记入 `skipped_rows` 和 `warnings`。分页不完整、鉴权失败、全表无有效项目或字段结构改变时保留旧快照，失败状态写入 `team-framework-sync.json`。

### Day-1 目录绑定与确定性同步流水线

- **实验目录 Day-1 绑定**：成员或 Agent 可通过 `skills/sounex-skill/scripts/exp_init.py` 查询飞书权威项目清单并在实验目录生成 `.sounex-project.json`（`schema: "sounex.exp-binding.v1"`，零凭据）和 `.env.mlflow`。扫盘与 `Resolver.resolve()` 只在常规非符号链接文件 `<= 16 KiB`、Schema 有效且 `member_id` 与目录归属人一致时采信其 `project_id`：合法授权成员 Day 1 即自动 `confirmed`；冒领他人项目、伪造 `member_id`、记录 ID 变化或声明不存在项目一律严格落入 `conflict`；符号链接、超大或畸形文件安全忽略不阻断扫描。
- **双节点同步**使用 `python -m research_weekly.sync_pipeline --config <progress.json> --snapshots <dir> --require-nodes 101 47`。缺任一节点的快照即保留上次项目与成员索引，状态写入私有 `sync-pipeline-status.json`。单机回放可省略 `--require-nodes`。加 `--dry-run` 只做预演，不创建成员别名或状态文件。退出码 `0` 表示健康，`2` 表示降级、冲突或告警，`1` 表示配置无效或排他锁冲突。服务模板见 `deploy/research-progress-sync-pipeline.service` 与 `.timer`。

状态 `cached` 表示本次读取失败、继续使用上次有效快照；页面同时提供快照时间，不能将它解释为最新飞书数据。错误码 `99991672` 表示应用缺少多维表格读取权限，需管理员为应用开通只读权限（如 `bitable:app:readonly`）并授予目标表访问权。取得应用令牌不代表已经有表格读取权限；授权修复后由下次定时刷新重试，无需覆盖原快照。

## Agent 草稿

`member_drafts.py` 是独立生成入口。材料限定在当前成员授权范围和报告日期内，包括扫描到的实验观测、已保存的实验笔记、已提交日报，以及项目文书中的有日期研究记录和已发布的 MLflow 归档运行。文书按日期和明确的“完成、结果、问题、计划”段落提取，读取数量、深度和大小均有上限；MLflow 按成员与日期筛选，保留运行状态、真实指标及已有评价条件。读取覆盖情况会记录，未读到材料不等于没有工作。

不会读取编辑器中的未提交文稿。准确率、AUC、loss 等指标保留原名称、值和评价条件；CPU、GPU、磁盘、内存等资源遥测不进入研究结果。代码修改日期仅说明目录活动，不推断贡献者或训练完成。正文保留来源摘录，校验引用和指标配对。字段是完成工作、结果、问题、计划；缺少依据的字段留空。日报中的明日计划不会直接变成周报中的下周计划。

配置示例（密钥不写 JSON）：

```json
{
  "framework_sync": {"enabled": true},
  "member_reports": {
    "allow_remote_member_reports": true,
    "api_key_env": "DEEPSEEK_API_KEY",
    "thinking": {"type": "disabled"},
    "timeout_seconds": 120,
    "max_tokens": 5000,
    "concurrency": 2,
    "fallback_retry_seconds": 900,
    "refresh_current_week_cards": true,
    "require_identity": true
  }
}
```

模型沿用 `summary.model`。两个服务均读取 `/etc/research-weekly/environment`，调度在服务器 101 上执行，电脑无需在线：

| 定时器 | 时间（Asia/Shanghai） | 执行服务与内容 |
| --- | --- | --- |
| `research-member-drafts.timer` | 每日 23:30 | `research-member-drafts.service`，显式指定 `--kind daily`，生成当日日报及当周成员卡片 |
| `research-member-weekly-drafts.timer` | 每周一 08:00 | `research-member-weekly-drafts.service`，显式指定 `--kind weekly`，生成上周周报 |

两者均为 `Persistent=true`，服务器恢复后会补触发一次。显式报告类型避免补触发时因时间变化而选错日报或周报；报告日期仍按服务实际执行时计算，不自动补齐停机期间的每一天。

同成员、同类型、同时段的草稿单独加锁，批量并发最多 2 人。输入指纹覆盖证据、该成员的项目归属、日期和提示词版本；读取缓存前及模型返回后都复核当前范围。初次失败后最多重试 3 次，并反馈校验错误；模型不可用时停止无效重试。降级使用同证据成功稿或事实摘录，并显式标记，事实摘录默认 15 分钟后允许重新尝试。没有可引用证据时不调用模型，保存 `no_evidence` 状态与空字段，不编造工作和结果。原报告永不被后台任务覆盖，生成草稿仍需成员复核。

```sh
.venv/bin/python -m research_weekly.member_drafts generate \
  --config config.server.json \
  --snapshots /data/share/public/rmp/.notebook-observations \
  --kind weekly --period 2026-W50
```

可加 `--member <成员ID>` 指定本人档案，`--force` 重新生成。草稿与运行回执位于私有状态目录 `automatic-reports/drafts/`。`generation.status` 区分 `generated`、`last_good`、`factual_fallback`、`no_evidence`、`not_generated`，不能将降级摘录称为模型生成成功。

`GET /api/team/member-progress?week=2026-W50&member=<可选ID>` 仅返回共享卡片，不发起模型调用。`POST /api/report-draft` 读取本人有效草稿或重新生成，提交参数仍为 `member_id`、`kind`、`period`。提交日报和周报仍通过原接口，后台不会自动代成员提交。

## 身份与维护

可信门户 subject 首次通过唯一实名匹配绑定稳定成员 ID，后续姓名变化不改变绑定。`member-subjects.json` 仅保存在私有状态。重名、重复账号或未登记成员不自动绑定，可由维护人员在 `member_reports.subject_bindings` 显式配置。请保留既有成员 ID，避免通过重建档案解决改名。

部署后检查 Web 健康、成员卡片接口、生成回执和两个 timer 的下次执行时间即可。需要回退时恢复此次变更文件和配置，停用新增的日报、周报草稿 timer；原报告、原始观测和既有项目卡定时任务均保留。
