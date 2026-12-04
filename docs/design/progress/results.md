# 成果管理设计

成果地图将每条已登记结果展示为一张卡。同一项目可能产出多条结果，例如一组评测指标和一项工程验收。成员按研究方向筛选，或搜索项目、负责人、结果和指标。打开卡片可进入项目查看该结果的评价条件、基线及原始依据。[打开成果地图](https://rmp.wuwangwo.top/progress/#research)

## 成果目录从哪里来

成果 Agent 有两类输入。一类是经审阅的成果底稿，登记方向、项目、历史盘点记录、结果、判断和来源。另一类是节点对登记根目录的采集快照，提供观测时间、覆盖范围、文件线索、可共享摘录和图。构建程序把两类材料归并成一版成果目录。项目总览可以引用其中的项目综述或代表结果。成果卡直接读取成果目录中的结果行。

| 对象 | 如何关联 | 能核对什么 |
| --- | --- | --- |
| 方向与项目 | `projects[].direction_id → directions[].id`，与反向清单 `directions[].project_ids` 保持一致。`secondary_direction_ids` 保存其他关联方向。 | 按主方向列项目。一个项目涉及多个方向时，方向汇总按主归属计数。 |
| 历史登记记录 | `records[].project_id → projects[].id`，项目反向保留 `record_ids`。 | 一条正式记录归属一个项目，同项目可以归并多条历史记录。用编号核对归并，名称和负责人可辅助查找。 |
| 项目内结果 | `projects[].results[]` 内有编号的结果在本项目唯一。`best_result_ids`、`representative_result_ids` 只能引用本项目已有结果。 | 用项目编号加结果编号定位。代表结果是编辑选出的展示项，成为最优还需同协议比较。少数旧记录只有标题，此时卡片链接只定位到项目。 |
| 结果的依据 | `results[].source_ids[] → sources[].id`。项目结论也保留自己的 `source_ids`。根据来源现有字段读取 `host / path / locator / quoted_text` 和来源日期。 | 从指标追至原表行、日志或原文段落。核对一条具体结果时优先沿该条自己的来源，避免把项目其他材料当作证明。 |
| 服务器文件与原图 | 扫描条目的编号先按历史记录找到其归并项目，再尝试精确匹配正式项目编号。未匹配材料进入 `unassigned_inventory`。 | 路径存在只说明观测到了文件。需要看测量、版本或验收结果时，再读对应来源。相似文件名不能单独决定科学归属。 |

## 卡片怎么读，什么结果能比较

| 位置 | 页面和底稿字段 |
| --- | --- |
| 成果地图 | 研究方向、该结果的 `evidence_type`、标题、`metric`、`claim`、`dataset`。评测条件优先取 `protocol`，空缺时显示 `split`。保留所属项目和「原始证据」入口。 |
| 项目及结果详情 | 项目研究问题、技术路线、负责人、当前结论及待补验证。展开具体结果可看 `model / dataset / split / protocol / metric / baseline / delta / date`。原表有多行对照时一并保留列名、各行数值和来源。 |
| 成果材料 | 展示已登记的模型、报告、工具等产物，以及已采集的图、来源文件和检查状态。图像保留标题、来源和登记的评测条件。没有原图或某节点无法读取时，按已覆盖材料说明。 |

读者要区分三种判断。

- **项目哪个结果最值得引用**看 `best_status`。`comparable_best` 表示同协议最优，`single_high` 表示单次最高，`reliable` 表示已有可靠结果，`incomparable` 表示不可直接比较，`undetermined` 表示目前无法可靠判定。复核时对照数据集与版本、测试划分、评价协议、指标单位及基线。比如两个测试集各有一个准确率，可以分别报告，不能仅按百分比大小确定最优。
- **结论依赖什么样的证据**看项目或方向的 `evidence_status`。`controlled` 对应受控对照，`development` 对应开发或回顾评测，`engineering` 对应工程验收，`exploratory` 对应探索阶段。工程验收可以说明某版本在给定环境能运行，研究性能仍需对应测量。
- **这一版由谁整理**看目录级 `review_status`。`human_reviewed` 表示人工审阅版，`automatic` 表示 Agent 自动整理版。页面记录的 `as_of` 是本版资料日期。单次测量日期应读结果的 `date` 并核对来源日期类型。

## 整理、发布与人工核对

1. 维护者准备成果底稿和节点材料，核对正式项目、历史编号归并以及来源编号。部署的示例定时任务按服务器时间每周一 08:30 采集、09:20 整理，实际发布版次以服务返回值为准。
2. Agent 可基于已允许的来源提出总览、项目结论或最优判断。每个新判断须附允许的 `source_id` 和一段可在来源摘录中连续找到的原文。程序检查引用存在、属于允许范围并校验原文。引文匹配通过后，复核者仍要判断样本范围、对照与结论是否相符。实验数值、原图和评价条件沿用底稿及观测材料。
3. 构建程序检查编号归属、引用、对照表行列宽度，并核验原图字节、文件签名和 SHA-256。成果内容和负责构建、导出的代码共同参与计算 `revision`。候选版通过后切换 `current` 指针。相同输入可复用，异常时继续提供上一有效版。
4. 接收方准备复用成果时，逐项核对产物版本、关联结果、运行环境和适用范围。成果记录能证明材料已登记。接收方签收、自动更新为「已交付」属于后续设计。

## 接口、下载与版本

| 在哪里取 | 返回什么 | 引用时怎样保存 |
| --- | --- | --- |
| `GET /progress/api/research-results` | 当前 `catalogue.json`，含 `revision / review_status / as_of / directions / projects / sources`。成果指标与科学结论随 `projects[].results[]` 返回。 | 先记下版次、项目编号、结果编号和来源编号。同一轮检索在这份目录中完成。 |
| 项目的 `detail_url` 和原图链接 | 当项目至少一组磁盘材料含来源清单时，才生成带版次的 `projects/<项目编号>.json`。里面的 `physical` 是按需加载的文件证据。原图链接也含成果版次，文件名是图像摘要加 PNG 或 JPEG 扩展名。 | 沿返回的链接核对文件和图片。项目可以已有科学结果，同时没有文件证据分片。需要重读旧版宜保存当时的目录或证据包。 |
| `GET /progress/api/research-results/report.md`、`GET /progress/api/research-results/evidence.zip` | 两个下载入口都取**下载时**的当前版。ZIP 内有 `summary.json` 与 `report.md`，原始权重和图片通过登记的材料入口另取。 | 核对 `summary.json.revision` 是否与页面记录的一致。跨版时分别记录，不把一版的结论与另一版的来源拼在一起。 |

## 用一条结果演练核对

在有权访问成果地图的进度页面运行以下只读示例。从当前目录选一条带来源的结果，打印关联的原始材料。查指定项目时，将 `edition.projects.find(…)` 中的条件替换为 `p.id === "项目编号"`。

```javascript
const response = await fetch("/progress/api/research-results")
if (!response.ok) throw new Error("成果目录 HTTP " + response.status)
const edition = await response.json()
const project = edition.projects.find(p => p.results?.some(r => r.source_ids?.length))
const result = project?.results?.find(r => r.source_ids?.length)
if (result) {
  const ids = new Set(result.source_ids)
  console.log(edition.revision, project.id, result.id, result.title, result.metric,
              result.dataset, result.protocol, result.split, result.baseline)
  console.table(edition.sources.filter(source => ids.has(source.id)).map(
    ({id, title, locator, path}) => ({id, title, locator, path})))
} else {
  console.log(edition.revision, project?.id, "本次查询未找到带来源编号的结果")
}
```

再打开对应材料，确认模型版本、样本范围和指标定义。若两条结果划分不同或来源没有给出基线，保留原值并注明比较条件缺失。若快照显示 `PermissionError` 或未找到目录，记录本次可见范围。若接口返回 403，先核对团队共享状态。带版本资源返回 404 时核对版次和资源名，再决定是否改引当前版。

字段约束与版本产物见[成果构建](../../../research-progress-next/research_weekly/build_results.py)、[Agent 引文校验](../../../research-progress-next/research_weekly/results_agent.py)、[读取和下载接口](../../../research-progress-next/research_weekly/research_results.py)和[成果地图展示](../../../research-progress-next/web/research-results.js)。


## 方向算法总结与人工修订接口

方向详情先说明整个方向解决的问题、整体技术路线和当前证据。自动说明中的 `algorithm` 优先读取方向 `method_overview`，旧版本兼容 `route`，页面称为“整体方法”；不得把若干检查点或细粒度实验方法拼成方向代表方法。按所有关联项目汇总结论与限制，每个项目至少保留其可追溯代表结果的入口，不能用前三项代替整个方向，更不能遗漏负结果和新队列验证失败。项目级算法说明仍可写具体方法。人工修订保持优先及旧版待复核规则。

方向详情和项目详情的进展说明占用完整阅读宽度。标题栏固定提供「修改说明」和「上传修订」两个操作：前者打开文字编辑区，后者优先显示 JSON 文件上传区。编辑区有独立标题和「返回说明」，返回后在本页保留未保存文字；离开或刷新页面前可下载 JSON 备份。管理者可直接填写短句，也可下载当前模板，修改后上传检查并保存。只读成员会看到授权账号登录提示，按钮是否可用仍以接口的 `can_manage` 为准。原始成果目录与人工修订分别保存。定时 Agent 重建成果目录后，页面先显示新目录的自动摘录，将旧人工说明放在「查看上一版人工说明」中等待复核。管理者核对后保存到新来源版号。每次保存追加一个修订版本，记录核验身份、时间与来源版号。

### 读取与提交

接口为 `/progress/api/research-results/management`。GET 返回 `schema_version=1`、`catalogue_revision`、当前成员的 `can_manage` 和 `items[]`。每个条目有 `target_type`、`target_id`、名称、`automatic`、可空的 `manual`。人工内容另带 `version`、`author`、`updated_at`、`catalogue_revision`、`needs_review`。普通成员可以阅读已发布说明，保存由登记管理者执行。

POST 接收 UTF-8 JSON，正文上限 60 KB，需 `Content-Type: application/json`、`X-Requested-With: ResearchWeekly` 与已有同源飞书会话。下面是说明字段含义的请求形状。实际编号、版本和正文从 GET 返回或页面下载的模板取得。

```json
{
  "target_type": "project",
  "target_id": "项目编号",
  "catalogue_revision": "GET 返回的当前成果版号",
  "expected_version": 0,
  "content": {
    "algorithm": "使用的模型或算法名称",
    "summary": "这个项目要解决什么问题",
    "progress": "目前完成了哪一步",
    "result": "",
    "limits": "目前还缺哪些验证",
    "next_step": "接下来具体做什么",
    "source_ids": [],
    "result_refs": []
  }
}
```

`target_type` 可为 `direction` 或 `project`。六个文字字段每项至多 4000 字，简介必填。`source_ids` 必须属于当前方向或项目，结果说明非空时必须给出来源。`result_refs` 的元素为 `{"project_id":"项目编号","result_id":"结果编号"}`，它所引用结果的全部来源也应在 `source_ids` 中。人工填写的解释由管理者负责复核，服务校验项目、版本和来源归属。

方向说明内不渲染由 `result_refs` 生成的重复项目链接行，用户从下方关联项目卡进入详情。此项只调整呈现：引用关系、来源校验、接口与导出保持不变；项目级说明仍可显示原有结果入口。

首次保存 `expected_version=0`，修改时传当前人工版本。成功返回 `status=saved`、新 `version` 和来源版号。HTTP 400 表示字段或引用无效，401 表示登录待核验，403 表示没有修改权限或请求来源不符，404 表示当前版本无该目标，409 表示成果目录或人工修订已更新，413 表示内容过大。遇到 409，先下载当前编辑作备份，重读新版本并核对后提交。

### 身份与自动整理规则

进度服务通过回环地址 `/internal/mcp/member` 向已有登录网关核验会话 Cookie，从响应取得成员身份。浏览器自行提交的姓名和身份头不参与授权。部署以 `RESULTS_MEMBER_AUTH_PORT` 指定已有网关端口，`RESULTS_PUBLIC_ORIGIN` 指定站点，网关返回可信姓名时，`RESULTS_MANAGER_NAMES` 可配置获准维护者的飞书姓名；网关仅返回稳定身份时，使用 `RESULTS_MANAGER_SUBJECTS`（逗号分隔的 SHA-256 身份）或 `results_management.manager_subjects` 授权。部署前核对网关实际响应，不能依赖客户端填写姓名。管理者修订保存在状态目录 `result-revisions.sqlite3`，与服务状态一起备份。

Agent 按项目和来源编号组织结果，用短句说明完成情况、测试条件、关键数值和仍需验证的部分。每条新结论保留逐字引文。数值和原图沿用可核对的输入，找不到依据的结论记录为待核对。自动整理写入有版号的成果目录，人工说明由管理者通过上述接口确认。新增能力的接口和失败场景见[成果修订测试](../../../research-progress-next/tests/test_results_management.py)。

现有完整总结和证据 ZIP 仍导出该版原始成果目录；管理者可下载 JSON 模板保留人工说明，报告引用人工说明时应同时保留修订号和来源版号。前端编辑、上传下载、移动端布局和旧修订保留的检查见[成果修订页面测试](../../../research-progress-next/tests/check_results_management.cjs)。

方向简介统一使用完整宽度，取消右侧单项实验代表图。关联项目直接展示研究问题、整体做法、当前结论、带数据集与协议的指标及限制；更细的实验原图进入原件页面。进展说明和编辑表单放在介绍区之后，不嵌入介绍区左栏。代表算法、当前进展和结果使用完整正文宽度；限制与下一步放在结果下方，宽屏并列、窄屏顺序排列，避免长结果旁留出大片空白。表单在窄屏使用单列。


## 整体视角的自动整理标准

方向说明回答“这条方向有哪些能力、有哪些项目共同推进、整体证据到了哪一步”。技术路线按能力链条描述，避免堆积模型版本、参数或单个检查点。关联项目应讲清目标、主要方法、整体结果、验证范围和未解决问题，有实际指标时保留其分母、数据集和对照；没有指标时写明缺少的验证。

项目结果页优先展示项目核心终点的可视化，采用进度总览文档定义的 `evaluation`。整体准确率、AUC、F1 或评分误差可用于能力判断；架构图、文件体积、组件调试、单次静音联调不替代这些终点。应覆盖会改变项目结论的失败和新数据复测，而非只选择最好的一次。相同协议的基线可以同图，跨数据集或划分的公开论文成绩仅作独立参考，核对前不标为当前绝对 SOTA、不计算提升。Agent 提示词已加入这些原则；引文校验通过后仍需复核科学含义。


方向底稿可补充 `method_overview` 与 `method_source_ids`。前者用一段话说明整个方向的方法体系，后者须属于该方向关联项目已有的来源；构建时核验归属。`route` 继续描述验证路线，不能仅把评价指标名称或如何划分数据当作技术方法。缺乏新字段的旧版仍可阅读。方法来源随新的成果版次、报告和证据包一起保存，不覆盖旧版材料。
