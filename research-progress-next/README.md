# 科研进度

[独立电子实验记录本](experiments/README.md)

进度总览首屏展示成员署名的报告原文和飞书项目阶段分布。点署名可打开具体日期的日报或对应周次的周报。展开「项目归纳、后续工作与依据」可核对跨报告摘要、下一步和其余出处。点项目名跳到目录卡，查看人工登记的进展、主力成员、限制和下一步。筛选会同时更新近期进展、阶段图和目录。

「报告与复盘」可以直达成员周报、日报、研究全景和项目依据，例如 `/progress/#team?section=weekly`。在「最近实验」中选一次输出，可核对曲线横轴、展示点数和首末读数。图旁保留完整数值表、训练条件、环境及来源。手机按阅读顺序排列这些内容。

总览的摘要须与飞书分类版本相符，且每个引用均有报告原文和可打开的来源。缺少符合条件的报告时，可回看标明来源的登记信息。自动整理按研究对象、条件、读数与比较对象组织中文短句。界面、摘要选择和版式分别由 `web/index.html`、`web/team-hierarchy.js` 与 `web/team-reading.css` 维护。实验阅读视图见 `web/notebooks.js` 和 `web/notebook-reading.css`。

### 人工分类与成员实验本

飞书原视图维护层级、板块、项目顺序和归并项目 ID。工作站打开原视图、加载全部记录后，运行下面两步。导出文件在团队私有目录流转。服务从 `paths.state/team-framework.json` 读取已经验证的快照，在页面标注采集日期。再次导入同一内容保留分类版本。人工表发生变化时重新导入。

```sh
python -m research_weekly.sync_team_framework export --url '<指定飞书视图的完整 URL>' --out team-framework.json
python -m research_weekly.sync_team_framework install --config /path/to/config.json --file team-framework.json
```

`/progress/#notebooks` 按项目、成员展示电子实验本。飞书项目采用「归并项目ID」和「主力人员」。不在报告名册的主力人员会获得独立的实验本编号，今后登记同名报告账号仍可找到原笔记。成员文件夹项目可从带负责人的盘点表导入。同一归并 ID 下保留来源文件夹负责人和飞书主力人员。`import-projects` 也接受将「项目总表」页另存的 UTF-8 CSV，直接读取 XLSX 的管理环境需要 openpyxl。

```sh
python -m research_weekly.cli --config /path/to/config.json import-projects '科研项目与成果盘点（含来源和负责人）.xlsx'
```

实验条目按当前选中的项目与成员归档，可记录问题、方法、结果、下一步并关联一次运行。成员选择沿用团队共写规则。记录与项目成员的稳定编号保存在私有状态目录，备份时同时保留项目清册、人工分类快照、notebook-member-ids.json 和 experiment-notebooks.sqlite3（通过 SQLite 在线备份或在停写时备份）。

记录一项对照实验时，在「研究问题」写待检验的假设与判据，在「方法与配置」记数据版本、训练与评估划分、对照组和随机种子。在「结果与证据」注明样本量、指标单位、重复次数及已观察到的限制，并关联相应运行或产物。在「下一步」写需要复查的异常或可以区分两种解释的实验。更正既有结论时追加带原条目日期和标题的新记录。

### MLflow 与 Git

已在登记目录保存标准训练日志的作业会自动进入实验本。需要同时保留运行时环境、Git、实际框架输入和参数的新 Python 作业可用项目记录本「接入训练」中的启动命令；保留原脚本和参数，例如 `python tracking.py --project <项目ID> --member <成员ID> -- train.py --config experiment.yaml`，也支持 `-- -m 包名`。支持的训练框架使用 MLflow autolog；可观察到的指标取决于训练框架和实际日志。自定义循环仍可使用下面的显式接口。跟踪服务暂时不可达时启动器会提示，原训练照常运行一次。

在独立的跟踪服务或训练环境安装 MLflow。此次集成以 3.18.0 验证。进度 Web 服务使用 MLflow 官方 Tracking REST API，无需载入训练依赖。维护者在进度配置 `notebooks.tracking_uri` 指定服务地址，训练进程以 `MLFLOW_TRACKING_URI` 指向同一地址。回环示例适用于两者位于同一台机器的情况。跨机训练使用实验室授权的内网地址或 SSH 隧道。

```sh
python -m pip install 'mlflow==3.18.0'
mlflow server --host 127.0.0.1 --port 5000 --backend-store-uri sqlite:///tracking.db --artifacts-destination ./artifacts
export MLFLOW_TRACKING_URI=http://127.0.0.1:5000
```

正式站的记录本专用跟踪服务在 101 号机回环地址 `http://127.0.0.1:5050`。在 47 或其他工作站训练时，可使用本人有权登录 101 的账号建立 SSH 隧道，例如 `ssh -N -L 15050:127.0.0.1:5050 <账号>@<101主机>`，并将训练进程的 `MLFLOW_TRACKING_URI` 设为 `http://127.0.0.1:15050`。

正式站服务定义在 [deploy/rmp-notebook-mlflow.service](deploy/rmp-notebook-mlflow.service)。101 使用独立账号 `rmp-notebook`、`/opt/rmp-notebook-mlflow/venv` 下的 Python 环境和 `/var/lib/rmp-notebook-mlflow/` 下的数据库与产物。[备份脚本](deploy/backup-notebook-mlflow.sh)在 101 上安装为 `/opt/rmp-notebook-mlflow/backup.sh`，由管理员在维护窗口运行，短暂停止记录服务并在结束时恢复原有运行状态。脚本依赖已建好的 `/var/backups/rmp-notebook-mlflow/` 和安装环境的 `requirements.lock`。备份完整性与恢复步骤见同机 `/opt/rmp-notebook-mlflow/OPERATIONS.md`。当前首份备份与服务数据同盘。

成员可在实验本的「接入训练」下载 tracking.py，放在训练脚本旁并复制带实际项目与成员 ID 的示例，使用 `from tracking import notebook_run`。已安装本模块时可使用下面的包内导入。辅助模块在运行开始时采集 Git 提交与工作树状态。Git 命令不可用时，记录保留未知状态。

```python
import mlflow
from research_weekly.tracking import notebook_run

with notebook_run(project_id, member_id, repository=checkout, name=run_name,
                  data_version=dataset_version):
    mlflow.log_params(parameters)
    for step, loss in train():
        mlflow.log_metric("loss", loss, step=step)
    mlflow.log_artifact(evaluation_report)
```

在实验本选中运行即可比较参数、按训练步查看指标曲线和浏览产物目录。工作树有未提交修改时，单凭提交号无法还原这次代码，正式结果还需保存对应差异或冻结提交。MLflow 服务故障期间仍可阅读和追加独立条目。跟踪服务接受标准环境变量 `MLFLOW_TRACKING_TOKEN` 或 `MLFLOW_TRACKING_USERNAME` 与 `MLFLOW_TRACKING_PASSWORD`。跟踪数据库与产物存储应分别备份。[MLflow Tracking](https://mlflow.org/docs/latest/tracking/) · [SwanLab 项目与实验界面参考](https://github.com/SwanHubX/SwanLab)

### 双机采集与自动生成的 Notebook

101、47 的 `research-notebook-observe.timer` 在上次扫描结束约五分钟后只读检查登记目录。采集器识别 Hugging Face Trainer 状态、JSON/JSONL 训练历史、指标和运行清单等结构化文件。每份记录保留来源路径、摘要、观测时间及记录范围。曲线横轴使用文件中的步数、轮次或序号；长曲线最多保留 160 个展示点。普通文件上限为 2 MiB，支持的追加式日志可读取尾部。逐样本预测、原始数据与模型权重不收集。目录输出数表示可定位的产物目录，一项研究可能含多个 fold、seed 或 fit。

101 的 `research-notebook-import.timer` 在上次导入完成约一分钟后再次核对两机快照。数据内容变化才写新版本。项目成员本保留人工条目、真实测量和经飞书分类归属核验的本人报告原文。已消失或未完整读取的来源以相应状态呈现，历史运行没有保留的环境或数据版本显示为未记录。

| 组件 | 维护方式 |
| --- | --- |
| 来源及归属 | `python -m research_weekly.notebook_roots --config config.server.json --inventory 项目总表.csv --shared-prefix /data/share --out roots.json` 从带节点完整路径和负责人的盘点表生成私有清单。两机同名的本地目录分别登记；已核验的同一共享挂载去重。可用 `--pinned-aliases aliases.json` 固定已经现场核实的根目录别名。只有经复核的单个根使用 `max_directories` / `max_depth` 调整遍历预算。 |
| 节点采集 | `experiment_collector.py` 遍历指定根，`experiment_formats.py` 提取允许的字段。两机只在私有共享目录交换节点清单和内容变化的压缩记录。服务与计时器保存在 [deploy](deploy/)；正式配置由 `/etc/research-notebook-observe.env` 指定，无须跨机保存登录口令。 |
| 中心索引 | `experiment_observations.py` 将结果和历史版本持久化为 `experiment-observations.sqlite3`。101 配置 `notebooks.capture_state=/var/lib/rmp-experiment-collector/workspace`，未配置时沿用工作区的私有状态目录。Web 服务通过 [存储配置](deploy/research-weekly-web.service.d/notebook-storage.conf) 读写此处。备份观测数据库应使用 SQLite 在线备份，同时保留私有登记清单、节点快照以及原有实验条目库。 |
| 自动实验本 | `auto_notebook.py` 在每轮导入后生成成员索引、每百项的目录页，以及每个输出或 MLflow 运行对应的独立 `.ipynb`。路径为采集状态目录的 `generated-notebooks/`。新部署可运行 `python -m research_weekly.auto_notebook --config config.server.json --drain` 首次全量生成。后续按批更新，打开单条即可即时取得。索引内提供线上下载与相对文件链接，`notebooks.public_base_url` 可配置正式进度站根地址。 |

下载的单次实验本包含条件、输入、可溯源的测量与图表。JupyterLab 可渲染所附 Vega 图，代码单元可用 Matplotlib 重绘。批量文件复制到其他位置时保留对应项目的相对目录结构。已核对的原始条目、历史报告、MLflow 数据库和产物仍使用各自的存储与归档方法。[Hugging Face 模型目录](https://huggingface.co/models) · [Hugging Face Model Cards](https://huggingface.co/docs/hub/model-cards)

| 常用入口 | 使用方式 |
| --- | --- |
| `/progress/api/lab-review` | 成员直接阅读校审稿，按“实验室核心结论 → 研究主题 → 成员证据”三级金字塔导读逐层核对。Agent 在同一飞书会话加 `?format=json`，或加 `?format=json&version=auto` 阅读新材料的自动稿；引文按来源 ID 核对。 |
| `/progress/direction-methods` | 六类算法卡片先显示简述和方向/方法数，展开后看稳定方向 ID 与具体算法；方向总索引默认折叠，带 `q` 搜索时自动展开。方向详情的方法条目先显示状态和名称，展开核对结果、指标、对照、范围与证据。 |
| `/progress/#team` | 首屏按来源查看近期项目进展、阶段分布和目录。用「报告与复盘」跳到原始记录。链接 `#team?week=2026-W42&section=weekly` 可直接分享某周的周报区 |
| `/progress/#notebooks` | 选择项目与成员，追加实验条目、接入训练或比较两次运行。用 `#notebooks?project=AD-S20` 直接打开项目 |
| `/progress/#directions` | 各方向的研究问题、已知进展、下一步及证据范围。点击方向标题后可分享完整文档地址 |
| `/progress/#research` | 进度中心的「成果管理」子页，展示团队课题、指标和依据。成果内容和接口由门户模块维护，旧链接 `/#research` 会跳转到此处。 |
| `/progress/#daily` | 在线填写或上传 Markdown、TXT、CSV、Word、Excel、PowerPoint 或有文本的 PDF，可同时选择多个附件 |
| `/progress/#upload` | 上传周报文件，扩展名不限。可以下载所选成员和周次对应的 Markdown 模板 |

提交用登记姓名归档。报告写实际做了什么、可复核的结果、需要的协助和下一步。涉及某一方向时，写方向名称或链接。团队页每 30 秒读取记录，周报、日报各按个人名单列时间表，点击有记录的周次或日期即可读全文、下载原件与附件。尚无归档的日期淡显，不代表研究未推进。

周报与日报各自选择周次、成员，浏览筛选独立于提交表单的归档成员。页面链接中的 `week`、`member` 用于周报，`daily_week`、`daily_member` 用于日报；原有带 `date` 的日报链接继续可用。查看历史周报不会切走当前日报。

阶段归档保留当时的成员周报摘要与来源校验，可跳回报告正文和原件；全员的当前记录仍从上方个人时间表查阅。

日报和周报正文在演示环境全员可读。正式部署确认统一登录保护 `/progress/` 及接口后，设 `security.team_reports_shared: true`，按同样规则读取新旧日报和已整理周报的正文。尚未整理的周报显示收件状态。附件最多 8 个，上传总量受配置限制且不超过 20 MiB。照片、扫描件可作为附件，原件由个人目录归档。

## 更新研究方向

周会用[四栏写作说明](deploy/knowledge/02-周报怎么写.md)。阶段复盘由实验室核心结论展开到研究主题、成员证据和原件，顶部三级金字塔在同一容器内桌面三列、移动纵向，显示四栏判断数、主题数、署名覆盖及层间联系数。新增的批量复盘与已有的近期自动整理可以分别运行。[阶段复盘与项目盘核对](experiments/lab-review.md)

复盘中可从一条实验室结论跳到引用同一段原文的研究主题，再转到被引用成员及其原报告，也可从成员反查主题。每人分别显示周报与日报份数。报告之间的引用用于找依据；项目负责人以署名或明确分工为准。联系数只描述阅读路径，不用于评价研究质量或贡献排名。

方向与方法首页的六类核心地图为：表征学习与多模态融合、检索与长时记忆、可信输出拒答与 OOD、任务建模与受控干预、生成编辑与数据增强、语音工程数据与协作基础设施。`research_weekly/direction_methods.py` 的 `ALGORITHM_GROUPS` 用稳定方向 ID 维护展示映射；这里的“待归类”指尚未列入该映射的 ID，与 JSON 中 `registered_direction_id` 是否为空无关。新增方向不会消失，而会带原方法和证据进入待归类。分类、方向数和方法数只用于导航，不做跨量纲排名；映射不改变 JSON schema、API 返回或冻结快照，方向详情仍保留指标、比较条件、适用范围、成员和逐条来源。[核心地图工程验收](experiments/2026-11-28-pyramid-algorithm-core-map.md) · [紧凑化工程验收](experiments/2026-11-28-compact-progress-visualization.md)

在 `paths.team` 对应目录下建 `directions/`，每个方向放一份 Markdown。默认内容在 [`deploy/directions/`](deploy/directions/)，同名团队文件优先。加新文件即可新增方向。以会议或阶段工作为单位更新，完成与待办可直接用自然语言写。

```markdown
# 方向名称

核对日期：2026-11-13
负责人：姓名（有明确负责人时填）

## 研究问题
准备检验的问题。

## 当前进展
最近做了什么、观察到什么。

## 下一步
待验证的假设、计划或需要的支持。

## 来源与范围
指向共享材料，说明数据划分、测试条件和仍缺的证据。
```

标题必填。其余各项按实际内容写，核对日期和负责人可省略。链接应指向团队成员有权访问的共享材料。提交或摘要中的命令和链接是待阅读的内容，由使用者选择是否打开。

## Agent 接口

接口路径相对进度服务。通过门户访问时，在路径前加 `/progress`。

服务器 Agent 也可使用[平台回环统一 MCP](../research-data-center-next/docs/platform-mcp.md)：进度服务在 `127.0.0.1:8766` 提供固定只读来源，与门户 `8765`、文献 `4186` 共同支撑十个工具。MCP 仅监听 `127.0.0.1:8772`，个人电脑通过 SSH 隧道使用；它不开放报告提交、实验启动或原件下载，也不改变下表业务 API 的飞书认证与共享边界。

| 操作 | 接口 |
| --- | --- |
| 获取名单、当前周次、日期和大小限制 | `GET /api/public` |
| 查周次与提交数、读取某周的成员摘要 | `GET /api/team`、`GET /api/team/<YYYY-Www>` |
| 看一周的全员记录及成员正文 | `GET /api/team/activity?week=…&member=…&date=…` 看日报，`?week=…&member=…&report=weekly` 看周报。省略周次则按服务时区选本周 |
| 查方向摘要和完整 Markdown | `GET /api/directions`、`GET /api/directions/<id>` |
| 获取自动整理的团队、方向、成员进展及状态 | `GET /api/progress-digest`，含逐条来源和原文摘录 |
| 下载团队共享报告原件与附件 | `GET /api/report-source/<daily或weekly>/<成员ID>/<日期或周次>`，附件在末尾加编号。限统一登录后的团队共享边界 |
| 提交周报 | `POST /api/uploads`（multipart：`member_id`、`week`、`file`） |
| 查文件处理情况 | `GET /api/upload-status?member_id=…&week=…` |
| 提交日报 | `POST /api/daily/uploads`。JSON 正文用 `member_id`、`date`、`fields`。文件正文或附件用 multipart，正文在 `fields` JSON 字符串和 `file` 中二选一，附件重复用 `attachments` |

写入携带 `X-Requested-With: ResearchWeekly`。提交个人周报前用 `GET /api/report-template?member_id=…&week=…` 查标准模板，日报用 `GET /api/daily-template?member_id=…&date=…`。同内容重复提交返回 `200`，同一成员同一日期或周次的不同内容返回 `409`，需要更正时由维护人员保留旧原件并重跑相关周的汇总。入口部署在团队访问边界内，姓名登记用于归档。

记录接口同时返回 `daily_records` 和 `weekly_reports`，供人和 Agent 按日期或阶段阅读，含成员、四栏正文及授权范围内的原件链接。`weekly_timetable` 给出所选周及此前三周的周次与记录入口，历史条目只查索引和原件信息，不批量读取正文。大范围正文超过预算时保留条目，标记 `content_deferred`，可用成员详情链接继续读全文。`daily_week` 等是页面筛选参数，调用接口时仍按各自周次分别请求 `week`。

## 运行与维护

在 Linux 或 WSL 的 `research-progress-next` 目录运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
.venv/bin/python -m research_weekly.cli demo
.venv/bin/python -m research_weekly.cli serve
```

`demo` 使用 `config.demo.json` 与 `var/demo/`，生成可识别的演示报告。已有部署用现有配置直接 `serve`，按需用 `process-uploads --once` 处理原件，或 `summarize --week previous` 生成上一周摘要。`paths.members`、`paths.team`、`paths.knowledge` 和 `paths.state` 分别保存个人文件、团队摘要、共读说明和运行数据。迁移或备份时保留四个目录。原部署细节及兼容接口见 [历史部署说明](deploy/reference/README.previous.md)。

页面按周次提供共享链接，先展示摘要和成员，再展开报告口径和来源。使用清楚的标题与原生输入组件，参照 [GOV.UK Service Manual 的界面写作](https://www.gov.uk/service-manual/design/writing-for-user-interfaces)和 [W3C 的可读内容设计指南](https://www.w3.org/TR/coga-usable/)。

### 本地运行 DeepSeek 汇总

复用 `process-uploads --once` 和 `summarize --week current`。在 `summary` 中设置 `mode: "api"`、`model` 和 `api_base`。本地兼容模型用回环地址，例如 `http://127.0.0.1:8000/v1`。远程 DeepSeek 用 `https://api.deepseek.com`，可配置 `deepseek-flash`，凭据从 `api_key_env` 指定的环境变量读取，例如 `DEEPSEEK_API_KEY`。现有服务通过私有 EnvironmentFile 注入。

正式总结采用 `deepseek-v4-pro`、`thinking: {"type":"enabled"}`、`reasoning_effort: "max"`、`max_tokens: 65536`。团队研究全景可在 `progress_digest` 中覆盖同名模型参数；换模型或总结策略会重建版本。仅保存最终有据摘要，推理过程不返回或归档。

远程方式须按团队授权单独开启 `summary.allow_remote_summary`（标准周报正文）、`summary.allow_remote_intake`（周报原件提取文本）或 `summary.allow_remote_progress`（团队近期进度）。默认关闭。周报图片原件只支持本地模型。[DeepSeek API 文档](https://api-docs.deepseek.com/api/create-chat-completion/)

### 团队进展自动更新

开启 `progress_digest.enabled: true` 后，每分钟收件任务会检查近 28 天共享日报、相交周次的周报、方向文书与人工分类快照。输入或框架版本变化时重新整理。团队、项目和成员可查进展、成果、阻塞、下一步和依据。模型须返回人工框架中的项目 ID，服务端按人工顺序生成分组与标题。缺乏归属依据的工作进入待归类，快照缺失时保留团队与成员记录并提示分类未同步。整理时对连续原文按本次输入编号，模型引用来源和片段编号，服务端从对应原件取出引文。来源或片段不相符时保留上一份成功的摘要。

`research_brief` 另给出研究大局、关键发现、共同瓶颈和验证优先级；建议与报告中已有安排明确区分，均附促成判断的报告来源。D3 记录图将日报按日、周报按周展示，可以回到原件；图中计数仅代表归档报告。

调用远程模型沿用 `summary.allow_remote_progress` 的授权设置。输入采用共享报告正文、方向文书与经审核的项目分类，附件和原始二进制文件保留在原系统。输出写入 `paths.team/progress-digest.json` 和同名 Markdown，旧版留在 `paths.state/progress-digest-history/`。整理失败保留上次成果与更新状态。新框架生效后，历史摘要按旧版保留，当前页面根据快照版本筛选项目结果。维护者可用 `refresh-progress --force` 触发重算。
