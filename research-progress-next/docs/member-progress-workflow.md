# 成员项目与自动报告

进度总览新增 `#team?view=members&week=2026-W50`。现有项目页面和人工内容保留。按成员是共享研究内容的组织方式，草稿编辑、身份绑定和正式报告写入限本人；共享卡片不属于成员之间的私密通讯。

## 扫盘与飞书对应

飞书人工项目表是正式项目编号及成员的来源，扫描目录、MLflow 运行和历史候选可以多对一归并。读取时以有效根目录和当前权限为准，原始实验数据库、记录本历史不改写。人工盘点工作簿已有明确归并编号的条目，核对人员、主机和目录后可复用；名称相似只列建议。

已发布成果目录及资源登记中的明确关联也会复用：资源登记需匹配当前主机与根目录；成果目录需核对盘点条目、负责人、项目与条目的双向引用，以及落在该根目录内的有效来源。最终还要核对当前飞书项目及成员。来源标记为 `published_registry` 或 `published_storage`，与管理员人工确认分开记录。涉及多个项目、次要项目归属或相互矛盾的声明进入 `conflict`，不会仅凭名称选择一个项目。归并后成员卡片使用正式项目编号，旧编号继续用于查找历史笔记和运行，不重复展示为另一个项目。

`automatic-reports/project-mapping.json` 保存当前对应关系，`project-mapping-history/` 保存历史。`confirmed` 为已确认；`pending` 为待确认；`conflict` 表示声明、归属或来源不一致；`unavailable` 表示当前来源不可核实。取消人工覆盖后重新依据登记关系解析，不删除历史。含物理路径和 UID 的内容仅留在服务端。

`GET /api/team/project-mappings` 返回不含物理路径的对应信息。管理员可通过同源、已登录请求 `POST /api/team/project-mappings`，提交 `root_id`、`project_id`（可为 null）、`expected_revision` 和 `note`；需要 `X-Requested-With: ResearchWeekly`。版本变化返回 409，保存后更新扫描汇总。它不向飞书写入。

每小时 25 分的 `research-member-reports.service` 先通过飞书 API 读取指定表，再对齐扫描证据。凭据仅存服务器 `/etc/research-weekly/feishu-read.env`，字段为 `RMP_FEISHU_APP_ID`、`RMP_FEISHU_APP_SECRET`。启用 `framework_sync.enabled=true`；源地址默认沿用已安装的 `team-framework.json`。应用需要多维表格读取权限和该表访问权。分页不完整、鉴权失败、空列表或 Schema 改变时，旧快照不被清空，失败状态写入 `team-framework-sync.json`。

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
