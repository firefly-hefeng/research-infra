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
