# 资源卡审核与夜间起草部署

日期：2026-12-09，北京时间。用户确认采用方案 B，并授权复用服务器现有 DeepSeek、启用夜间起草、部署新版 Skill，以及合并远端后提交推送。

## 已部署的行为

正式入口：[数据管理 → 资源审核](https://rmp.wuwangwo.top/#resource-review)。管理员比较原说明和草稿，展开来源文件，明确确认后发布，或填写意见退回。草稿、来源原文、审核意见和操作记录保存在私有状态目录；普通浏览与只读 MCP 不取得审核权限。发布后的介绍仍保留“大模型生成 · 人工已核验”。

首次真实运行读取了下列 3 个短文件，使用 `deepseek-v4-pro`，于 19:57 生成 3 份待审核草稿。MOSI 和 Qwen3-8B 提交了介绍；ADBench 另提交了版本、许可说明、用法、任务、指标、划分和摘要。版本、许可、评测字段有原文摘录，但结构校验通过不代表每句话已经人工确认。没有发布真实卡片，没有读取音频、权重或个人样本。

| 资源 | 卡片 ID | 本轮读取的文件 |
| --- | --- | --- |
| MOSI | `shared-dataset-8f7b6ad4e4bf406fad5a645c` | `/data/share/datasets/MOSI/sounex-asset.json` |
| Qwen3-8B | `model-f54564863fdd7670` | `/data/share/models/Qwen3-8B/config.json` |
| ADBench | `shared-bench-bdfc77eebd1ea3a5e63f0e7b` | `/data/share/bench/adbench/sounex-asset.json` |

`research-resource-cards.timer` 已 enabled/active：每天 03:30（Asia/Shanghai）检查一次，另有 0–5 分钟随机延迟。启用时显示下一次为 **2026-12-10 03:31:45 CST**。实际首次调用以服务记录为准；未等待到夜间才完成交付。手动运行同一 worker 已成功，第二次得到 `checked=3, unchanged=3, pending=0, failed=0, published=0`，没有再次调用模型。

这张清单目前只覆盖 3 项，不能据此说 395 张卡片已全部补齐。新增资源时，维护者先确认可向模型提供的短说明，再把卡片 ID、资源目录和文件名加入 `/etc/research-resource-cards.json` 的 `targets`。本任务复用已有目录和台账缓存，不发起新的全盘扫描；原 02:00 的完整目录扫描计划未修改。

## 管理员入口与运行位置

先通过工作台现有登录，再进入“资源审核”，输入独立审核令牌。当前审核身份为 `平台维护者 rmp`。维护者在 101 的 SSH 终端读取令牌：

```sh
sudo cat /etc/research-resource-card-review.token
```

令牌文件为 root 所有、`0600`；不要贴入聊天、URL 或 Git。新增审核人应各自生成令牌和摘要，在配置的 `reviewers` 中设置真实身份，再重启门户；不能共用一个人的审核凭据。

| 内容 | 101 上的位置 |
| --- | --- |
| 新门户源码 | `/opt/research-data-center/releases/resource-review-20261209-a9301cf/code` |
| 启动覆盖配置 | `/etc/systemd/system/research-data-center.service.d/99-resource-card-review.conf` |
| 工作流配置 | `/etc/research-resource-cards.json`，rmp 所有、`0600` |
| 模型环境配置 | `/etc/research-resource-cards.env`，root 所有、`0600`；复用现有 DeepSeek 密钥，不写入代码 |
| 草稿和发布记录 | `/var/lib/research-data-center/state/resource-cards/workflow.sqlite3`，`0600`，父目录 `0700` |
| 任务与定时器 | `research-resource-cards.service` / `research-resource-cards.timer` |

手动检查与运行：

```sh
python3 /data/share/tools/sounex-skill/current/scripts/resource_maintenance.py workflow status --config /etc/research-resource-cards.json
sudo systemctl start research-resource-cards.service
systemctl list-timers research-resource-cards.timer
```

`systemctl start` 会按服务配置加载模型环境。直接执行 CLI 进行新生成时，也须安全加载对应环境变量；仅查询状态不需要模型密钥。完整参数和失败重试见[审核说明](../docs/resource-card-review.md)。

## 新版 Skill 与远端合并

先将远端从 `f598460` 拉至 `efbae1e`，保留新增首页助手、MCP 研究查询和成员使用说明，再完成冲突处理。功能提交为 `a9301cf2287e40412c074aed262216cb2f47b7e1`。交付前又合入远端 `ce6208e`，合并提交为 `6f975b3`。首次推送因远端新增提交被拒绝，随后拉取至 `4cf670e`，在 `404dfcc` 合并保留成员取证接口、文档和本次审核功能。没有强制推送或改写远端历史。

首先部署 Sounex Skill **2026.12.09.4**，由干净的 `a9301cf` 构建，含总入口和 12 个阶段，其中新增 `lab-resource-curate`、`lab-resource-reconcile`。安装位置为 `/data/share/tools/sounex-skill/current`，本轮初始发行目录为 `releases/e4d0906aa9c05025c7dc/sounex-skill`。19 个成员账号及新账号模板均建立 Codex、Agents、Claude 入口，每个账号共 39 个链接。

安装包 SHA-256：

```text
e4d0906aa9c05025c7dccebb942495a9d55fcb7777c584b780182fe82dcc5bf3
```

两台机器执行 `scripts/machine.py` 均匹配各自节点，并找到本机 `lab-mlflow`。验收脚本默认解释器改为统一的 `/opt/lab-mlflow/runtime/bin/python`，避免把 101 的历史路径套用到 47。

同一时段的成员取证部署在上述 `.4` 包上合成并发布了 **2026.12.09.5**，保留全部 12 阶段及本次工作流。交付前两机 current 均为 `releases/ee695747e5e635680969/sounex-skill`。实际 `.5` 包 SHA-256 为 `ee695747e5e635680969ff15f50eb436c4964213dfd0478f8b1551a2233aa347`，合成来源为 `691e1ab`。本轮验证卡片维护的 9 个文件与 `.4` 逐字节一致，正式 worker 再次返回 3 项未变化。

从合并后的 `404dfcc` 正常构建 Skill，与服务器实际 `.5` 包比对：共 69 个文件，除记录不同构建来源的 `source-info.json` 外，其余内容全部相同。因此保留服务器已经发布的 `.5`，没有切回 `.4`。前一段 `.4` 摘要只用于追溯初次部署。

## 实际测试结果

| 检查 | 结果 |
| --- | --- |
| 本地功能回归 | 初次 201 项通过；最终合并 `404dfcc` 后 215 项通过，19 项 Linux 专属检查跳过，另有 112 个子测试通过 |
| 101 Linux 回归 | 初次 220 项通过；最终合并后 **234 项全部通过，112 个子测试通过**。包括卡片、草稿、权限、台账适配器、磁盘、门户、小助手、MCP HTTP、成员取证、发行包与 Skill |
| 两台机器的阶段演练 | 101、47 各 12 个阶段通过。只使用隔离合成数据、5 步 CPU 训练和独立 MLflow 数据库，没有提交正式项目报告或启动 GPU 作业 |
| 新增阶段 | 卡片起草保留来源、模型标记及未发布状态；对账识别未登记样例，并在台账不可用时保留待核问题 |
| 真实模型 | 3 份有效 DeepSeek 草稿；重复运行不生成；生产发布记录为 0 |
| 隔离网页全流程 | 登录、字段对比、原文展开、明确确认、合成卡发布、退出审核通过；JSON / README / 详情页的模型标记一致；脚本文本被转义 |
| 正式网页 | 经 SSH 连接正式门户，读取 3 项待审及真实模型草稿，检查手机操作区；无脚本错误，未点击真实卡片发布 |
| 权限 | 无审核身份拒绝；错误令牌、缺少 CSRF、外站来源及错误草稿摘要均拒绝；响应 cookie 含 Secure / HttpOnly / SameSite=Strict |
| 外网登录边界 | 未登录访问首页为 302，审核 API 为 401；本次未重新完成真实成员飞书扫码登录，已登录页面仍需成员按实际账号核对 |
| 既有功能 | 首页助手交互回归通过；门户、登录、网关、团队进度和 MCP 服务保持 active；395 张卡片 ID 和真实资源的原介绍保持一致 |
| 原样保留 | `platform-theme.css`、首页助手脚本、资料卡说明文件和卡片索引与部署前摘要一致 |

47 第一次阶段演练因没有 `pdftotext` 停止，已通过系统包管理器新增 Poppler 工具及依赖，共 18 个包、约 26 MiB，没有升级或卸载已有包；之后完成文献阶段。另一轮发现测试脚本默认训练解释器只适用于 101，使用该机器既有的 MLflow 运行时后通过，并修正测试默认入口。失败记录保留，未记为成功。

测试依赖在隔离目录中运行。101 的依赖在线下载慢，停止了本轮下载进程，改用已有 MCP 1.30.0 运行时和单独的纯 Python 测试依赖；未往生产 Python 环境安装 pytest。

## 回退与证据

当前门户是在正在使用的 `assistant-qus876gy/code` 上叠加本轮模块，只替换 6 个相关静态文件。首页底色、其他中心、正式数据库和资料原件没有整体覆盖。旧源码、启动配置和六个文件的回退副本保留在新发行目录的 `rollback/`；原 `95-sounex-assistant.conf` 仍在。

如需回退，先停用 `research-resource-cards.timer`，恢复备份的静态文件、撤销本轮 `99-resource-card-review.conf`，重新加载 systemd 并重启门户。回到 `assistant-qus876gy`，不要退到更早的旧门户。草稿 SQLite 和配置保留；如已有人发布新内容，先备份状态并确认旧代码不会读取这层发布内容。共享 Skill 的 `.4`、`.3` 发行包均保留；其回退须另外核对成员取证功能，不随门户一起自动降级。

原始证据放在维护账号私有目录，不进入 Git：

- 101：`/data/users/rmp/tmp/plan-b-deployment-20261209/`，含初次 `linux-tests.log`、最终 `linux-final-tests.log`、`draft-status.json`、`no-change-run.json`、`production-verification.json` 和隔离阶段结果。
- 47：同名目录下的阶段运行日志和 `stage-smoke-47-final/results.json`，前两轮失败日志同时保留。
- 本地：工作区外层 `outputs/plan-b-deployment-20261209/`，含安装包、截图和浏览器验证 JSON。

飞书授权继续按用户要求暂缓：自动入库真实写回、实时三库对账及其两个 timer **没有启用**。对账 Skill 的隔离测试不能替代飞书真实读写验收；当前资源审核成功也不代表这两项已完成。
