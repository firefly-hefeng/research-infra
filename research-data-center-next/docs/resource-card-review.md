# 资源卡自动起草与人工发布

采用方案 B：**检查短元数据变化 → Agent 起草 → 管理员核对 → 确认发布或退回**。适用于数据集、模型和 Bench 的介绍字段。新草稿不会覆盖正在展示的说明，确认后 JSON、README 和详情页使用同一份已发布内容，并继续显示“大模型生成 · 人工已核验”。

本版提供本地实现、审核网页、Skill 入口和 Linux 定时模板。是否已经在某台服务器启用，以部署记录和 systemd 状态为准；代码存在不表示现网已启用。飞书应用权限未通过时，公库上传写回台账、实时三库对账继续停用；本流程只使用已授权的服务器短元数据，不请求飞书授权。

## 管理员怎样用

1. 打开数据管理的“资源审核”（`/#resource-review`）。使用个人的独立审核令牌进入；工作台普通登录和目录访问令牌没有审核权限。
2. 进入“待审核”，逐字段比较当前内容和待发布草稿，展开原文与时间。涉及许可、固定版本、指标或成绩，另核对原文摘录及其适用条件。
3. 确认无误后勾选“我已核对内容与原始依据”，点击“确认发布”。不满足要求时写明意见，点击“退回修改”。退回的内容保留在历史记录，不出现在普通成员接口中。
4. 刷新资源详情，检查新介绍和生成标记。发布会保留审核人、时间、意见及对应草稿；重复点击不会重复发布。网页不提供代替真实成员的审核人输入框。

确认时会重新读取本次授权的短文件，并检查当前卡片是否被其他维护者修改。来源、目标卡片或草稿变化则拦截发布，避免旧稿覆盖新内容。其他资源的正常发布不会阻塞这一张卡片。

## 维护人员怎样配置

以 `deploy/resource-card-workflow.example.json` 为模板，保存到私有配置路径，例如 `/etc/research-resource-cards.json`，文件权限 `0600`。`state_dir` 放本机磁盘，目录 `0700`，不要放 NFS；审核服务与 worker 使用同一账号和同一状态目录。其下 `workflow.sqlite3` 保存任务、证据、发布内容与审计事件，程序不会覆盖仓库中的资料卡文件或数据原件。

| 配置项 | 含义 |
| --- | --- |
| `enabled` | 是否允许 worker 自动生成；默认 false。关闭生成不撤回已发布内容 |
| `data_root`、`platform_state` | 与门户 `--root` 下的 data 和 `--state-dir` 一致；读取同版缓存，不能另外拿一份旧快照审核现网 |
| `targets` | 已确认可交给 Agent 的资源列表，每项指定 `card_id`、`root`、`files`；默认空，未选资源不会自动送模型 |
| `max_jobs`、`max_attempts` | 每轮最多调用模型的任务数、同一来源失败重试次数，默认 5 和 3 |
| `provider` | 模型或外部 Agent 的调用配置；API 密钥只从环境变量读 |
| `reviewers` | 姓名和独立高熵令牌的 `token_sha256`。每人使用不同令牌，不使用登录应用的密钥 |
| `review_origins` | 经过网关的准确 HTTPS 来源，如 `https://rmp.wuwangwo.top`；本地 HTTP 测试设为空数组 |

目标示例（替换为当前可见卡片的实际 ID 和真实目录）：

```json
{"card_id":"实际资源ID","root":"/data/share/models/实际模型","files":["config.json","README.md"]}
```

只选择允许向模型提供的短说明；不是整个公共目录自动获得外传授权。每个资源最多 12 个文件，单文件 1 MiB、合计 2 MiB；不读取权重、个人样本，不递归扫描，不哈希大文件。路径不能越界，目录内部的软链接元数据不读取。来源不可读会在审核页显示缺口，而不是声称内容没变化。新资源需先进入已有资源登记/发布流程，再加入 targets，本功能不扩大任何原件或卡片的可见范围。

在管理终端生成个人令牌和摘要：

```sh
python3 -c 'import secrets,hashlib; t=secrets.token_urlsafe(32); print("个人令牌（私下交付）：",t); print("token_sha256：",hashlib.sha256(t.encode()).hexdigest())'
```

只将摘要填入配置，例如 `{"name":"实际审核人","token_sha256":"生成的64位摘要"}`。原始令牌交给该审核人；不放 URL、仓库或共用日志。会话 1 小时过期，重启门户后失效；移除审核人需修改配置并重启门户。网关 HTTPS 使用 Secure/HttpOnly/SameSite cookie，审核写操作还校验 CSRF。应用允许的来源必须与实际网关一致。

## 调模型或接其他 Agent

API 模式使用现有进度服务的有界 JSON 调用实现，随 Skill 包一同携带，无需运行进度服务。配置 `api_base`（本机 HTTP 或远程 HTTPS）、`model`（实际模型 ID）、`api_key_env` 和 `timeout_seconds`；给远程模型发送已选材料还须将 `allow_remote_cards` 设为 true。`api_key_env` 只填环境变量名。模型返回逐字段 `value`、`source_ids`，敏感事实还需原文 quotes，校验失败不会产生可发布草稿。

使用现有 Agent 时将 provider 改为：

```json
{
  "mode":"command",
  "model":"实际Agent及模型标识",
  "command":["/实际Agent适配器","--prompt","{prompt_file}","--output","{result_file}"],
  "timeout_seconds":120
}
```

适配器读取 UTF-8 JSON messages（system/user）并将 proposal JSON 写到 result_file，格式见[卡片维护规范](resource-card-standard.md)。这里的命令名和参数是适配接口示例，不能原样作为 Codex CLI 命令使用。命令用参数数组执行，不经过 shell；由维护者在私有配置里指定。超时终止该进程组，结果最多 2 MiB，临时文件随后清除。适配器不得调用审核发布接口或持有审核人的个人令牌。

## 运行与定时

仓库入口和独立安装包入口等价：

```sh
python3 resource_workflow.py run --config /私有目录/resource-cards.json
python3 /实际包目录/scripts/resource_maintenance.py workflow run --config /私有目录/resource-cards.json
python3 /实际包目录/scripts/resource_maintenance.py workflow status --config /私有目录/resource-cards.json
```

门户启动时增加 `--card-workflow-config /私有目录/resource-cards.json`。缺少配置时审核入口显示“尚未配置”，普通浏览保持原流程。程序不通过修改根 README、修改台账或覆盖 `dataset-card-overrides.json` 发布内容；已确认字段在运行时叠加到当前可见资源卡上。重启保留状态；回滚代码前需备份私有状态目录，旧版不读取此叠加层。

Linux 模板为 `deploy/research-resource-cards.service` 和 `.timer`，Skill 包中放在 `assets/`。计划北京时间每天 03:30 检查一次，有 0–5 分钟随机延迟；只读取选定短元数据，沿用现有目录缓存，不增加全盘扫描。现有 02:00 扫盘不改变。

维护者先创建私有状态目录，配置实际目标、模型和审核人；在隔离状态目录跑通一次生成和人工审核后，再安装服务文件、重新加载 systemd 并启用 timer。密钥环境配置放 `/etc/research-resource-cards.env`，不上传仓库。服务限制只写 state_dir；如需本机 Agent 的缓存或 HOME，按该适配器实际需求另外配置其工作目录，不能直接放宽整台机器权限。

没有变化时不调用模型；上次确认的正文继续展示。失败最多重试 3 次，并在待办页记录；不要无上限反复生成。失败或冲突可由维护者重试：

```sh
python3 /实际包目录/scripts/resource_maintenance.py workflow retry \
  --config /私有目录/resource-cards.json --job 实际任务ID
```

之后再次 run。退回的草稿不能用 retry 绕过审核意见，补充/修改短元数据后才生成新稿。运行中的 worker 互斥；中断任务在下一轮恢复为失败重试。出现新版来源时旧待审稿标记“已有新版”，不会再允许发布。

## 接口边界与其他机制

`/api/admin/resource-cards/session` 用于独立审核认证；GET 集合和 `/<任务ID>` 返回私有待办及对比，POST `/<任务ID>/decision` 仅接受 publish/reject、审核意见和候选摘要。普通成员无法读取草稿/原文。统一 MCP 继续只读，不提供发布工具，也不保存审核令牌。已发布内容通过原资源 JSON/README 供 Agent 读取。

这个流程整理卡片内容；[服务器与台账对账](resource-reconciliation.md) 独立复用夜间扫描和授权快照，管理员处理未登记、路径不同等差异。对账不会凭同名建立对应关系，台账权限不足时保留缺口。它不因本流程启用而自动获得飞书权限或自动改表。
