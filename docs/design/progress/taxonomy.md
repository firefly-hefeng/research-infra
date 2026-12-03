# 进度总览设计

成员在进度总览中可以查到团队有哪些项目、每个项目推进到哪一步，以及哪些实验支持当前判断。负责人在飞书划定项目边界、维护阶段与下一步。盘点 Agent 按这些项目整理服务器材料并生成 Excel，卡片 Agent 从同一版 Excel 选取可读的综述与结果。读者在卡片上就能读完结论、条件和局限。[进度总览](https://rmp.wuwangwo.top/progress/#team) · [飞书项目主表](https://wcn5kauqqbj1.feishu.cn/base/XIVwbtMQ8aooPvsIgoBcVWBoncd?table=tblsbLoOmK401eac&view=vewzQJi3fo)

## 从飞书的一行找到项目

维护者从「模型能力主表 → 首页总览」导出完整视图，安装为进度服务状态目录中的 `team-framework.json`。一次导出记录 `observed_at`。服务校验视图身份、字段和分类选项，按飞书选项的顺序保留分组。2026 年 12 月 2 日安装的快照有 17 个具名项目，分属诊断和分析模型、模型基座与能力设计、科研赛事、科研探索和数据基座。后续核对数量时读取当期快照。

| 飞书字段 | 快照或工作簿中的去向 | 核对方式 |
| --- | --- | --- |
| 归并项目ID、模型 / 能力名称 | `levels[].projects[].id / name`，工作簿 `project_id / name` | 用项目编号连接各来源，例如 `AD-S20`。飞书的 `record_id` 定位原始行，改名或调整分类后仍以归并项目 ID 追踪项目。 |
| 落地层级、所属板块、当前流程阶段 | 快照的 `levels[]`、项目的 `section_id / section / stage`，工作簿的 `level / section / stage` | 每个具名项目落在一个已登记层级。未填板块可为空。分类由总表维护，实验表现不会自动推动阶段。 |
| 一句话用途、已有实测与成熟度 | `purpose / result` | 综述优先用已关联成果目录的项目说明，缺少时用登记用途。最近进展优先用已有实测与成熟度，缺少时取已归并盘点行的进展。 |
| 主力人员、当前产品上线版本名称、硬限制与风险、进入下一步门槛 | `members / version / limit / next` | 按行保留主力、登记版本和下一步门槛。发布日、负责人和主力分别核对，成员名单不能证明某人独立完成了结果。 |

快照的 `project_count` 只计具名项目，`placeholder_count` 记录空白占位行。有内容的行缺少有效编号、编号冲突或引用无法识别的分类时，安装会报错。读接口返回 `state=unavailable` 时，零计数表示本次未读到有效框架，应先核对快照。

## 盘点 Agent 与卡片 Agent 交接什么

1. 盘点程序取已安装的飞书快照，以项目编号建立项目清单，再用已确认的归属关联成果目录、电子实验记录和节点采集材料。采集器从登记目录读取清单、评测表、训练曲线或可共享说明。没有确证归属的目录保留在线索中。目录数、权重文件数和实验数分别计量。
2. 盘点程序生成《科研项目与成果盘点（含来源和负责人）.xlsx》。它把来源、覆盖范围和资料日期随项目保存，所以读者能分清登记进展、测量结果与文件观测。节点没有提供某个目录的资料时，`coverage` 说明实际覆盖，`scan_evidence` 可带已取得的摘录。
3. 卡片 Agent 只消费这版工作簿中的项目与实验事实。默认按规则选取综述与关键结果，启用模型时从已有候选项中选择，并给不熟悉算法的管理者写通俗说明。浏览器读取发布后的卡片，维护者可从页面顶部查看「盘点原表」。

| 工作表 | 行代表什么 | 字段与关联 |
| --- | --- | --- |
| 项目卡片 | 每个正式项目一行 | `project_id` 唯一。`overview / methods / progress / results` 分别是综述、关键方法、最近进展和结果。`limitations / next_steps / as_of / coverage` 记录局限、下一步、资料日期和覆盖范围。 |
| 卡片实验 | 每个项目下的一项实验 | `(project_id, experiment_id)` 唯一。`type / question / method / dataset / protocol / result / limitations` 描述实验，`date / run_refs / source / source_kind` 定位运行和来源。同一实验可含多条运行引用。 |
| 卡片指标 | 一项带口径的测量 | `name / value / unit / scope` 一起读取。`experiment_id` 有值时必须属于本项目，为空时按项目级指标处理。实测的 0 是有效值。 |
| 卡片结果 | 每个项目中已经登记的一条结果，覆盖未被选作代表的条目 | 用 `(project_id, result_id)` 唯一定位。保留 `text / metric / dataset / protocol`、成果 `revision` 与 `source_ids / evidence`。`trace_status=linked` 表示来源编号已连接，`needs_review` 表示缺少来源。 |
| 卡片图表、卡片图像 | 图表定义，以及原图的分块内容 | 用 `(project_id, figure_id)` 连接。图表保留 `kind / title / caption / data` 及可选的实验编号。原图按 `part` 顺序组装，隐藏工作表存放分块，发布时核对内容及摘要。 |

## 成员在卡片上能读到什么

第一行筛选只放落地层级，窄屏允许分类换行。下一行并排放「所属板块」与「当前流程阶段」。目录卡片只呈现简要介绍、结果和近期进展；点击卡片进入独立项目详情页，保留平台侧边栏。详情顶部提供返回目录、负责人、阶段、版本、资料日期和实验记录本入口。

| 位置 | 读者能得到的答案 |
| --- | --- |
| 标题与综述 | 项目编号、名称、板块、阶段，加一小段话说明研究对象和目标。 |
| 结果与进展 | 首屏优先给一项关键结果和适用范围，接着说明当前限制与近期工作。卡脚给出已登记的负责人或主力、版本、资料日期和实验数。 |
| 项目介绍 | 单栏长文，依次说明项目目标、方法与实验设计、当前进展、关键结果、局限与下一步。使用标题、段落和细分隔线，不使用小卡片围框。未登记的内容明确说明缺失。 |
| 实验记录 | 查看全部已归属实验。训练类看数据、模型、训练配置和验证结果，探索类看问题、对照条件、观察与局限。证据不足时保留「类型待核实」。实验按类型分组，每次显示 8 条；初始和继续加载的条目均默认展开，进入子页即可直接阅读，也可按需手动收起。 |
| 结果与图表 | 在独立页签中查看全部已登记结果、带评测条件的指标表和图表。 |
| 项目资源 | 独立页签展示目录占用、数据集、权重与共享引用。 |
| 原始依据 | 按结果核对来源、逐字摘录和资料覆盖范围；通俗说明的原句单独保留。 |
| 图表与磁盘占用 | 有实测序列可用 SVG 折线展示，同口径离散方案可用条形展示，精确比较同时给出原值。有登记原图时展示 PNG 或 JPEG。磁盘占用按项目编号另取节点快照，保留该次观测的时间与覆盖范围。 |

以迁移验证为例，“七条构造输入在迁移前后最大数值差为 0”描述一次输出比对，“核验 72 个权重”描述文件核验。写卡片时应保留这两项各自的对象和单位。对真实录音或临床队列的表现，需要另找相应评测。

详情路由为 `/progress/#project?id=<项目编号>&tab=<页签>`，页签值为 `overview / experiments / results / resources / sources`；未传页签时显示项目介绍。旧 `#team?project=<项目编号>` 链接自动转到详情页。页签可复制分享，刷新及浏览器前进后退保留当前位置；返回目录保留本页筛选。详情继续读取同一个 `GET /api/team/project-cards`，不另生成摘要或更改项目 Schema。切换项目、刷新失败或编号不存在时，清除旧内容并显示说明，避免把上一个项目的数据误认为本次结果。

介绍正文以 `reading` 中经过引用校验的通俗说明作引导，结合 `methods` 与已关联 `experiments` 的问题、数据、评测方式和方法补充具体内容。实验设计按登记顺序先介绍前 4 项，其余可进入完整实验记录；这里的“已登记实验”不等于项目实际进行过的所有实验。结果部分展示通俗结果说明与已关联的实验结果，并按 `experiment_id` 分组列出全部指标，每条同时保留原值、单位和 `scope`。同一实验中完全相同的 `scope` 共用一张两列表，条件写在表题；不同条件另列，不能合并。无论是否有指标表，都保留实验的文字结论和局限，避免丢失数值之外的比较、负面结果或限定。不按不同数据集的数值排序或选出“最好”结果。

完整 `results[]` 中可能含旧方案、不同批次和扫描历史，介绍正文不将这些段落无差别拼接；完整材料继续保留在「结果与图表」和「原始依据」。例如撤回的分档不能重新写成当前能力，构造输入的一致性不能写成临床有效性，录音条数不能改称人数。局限和下一步优先使用通俗说明，并补充未被其引用覆盖的登记条目；不为了增加篇幅编造结果或后续承诺。

## 更新、异常与只读核对

飞书修改经重新导出、安装才进入服务。小时任务或手动 `refresh-project-cards` 读取已安装的输入，盘点与卡片生成共用刷新锁，候选工作簿通过校验后替换发布版。相同输入可以复用上版，必要快照损坏或原图分块不完整时保留有效版。项目是否进入下一阶段由负责人在飞书确认。

可在有权查看团队进度的浏览器中复核一个项目。以下命令在进度页面的控制台执行，两次请求都是只读操作。

```javascript
const get = async path => {
  const response = await fetch("/progress/api/team/" + path)
  if (!response.ok) throw new Error(path + " HTTP " + response.status)
  return response.json()
}
const [framework, cards] = await Promise.all([get("framework"), get("project-cards")])
const projectId = "AD-S20"
const row = framework.levels.flatMap(level => level.projects).find(p => p.id === projectId)
const card = cards.projects.find(p => p.id === projectId)
console.log(framework.state, framework.observed_at, row?.stage, cards.mode, cards.revision)
if (card) console.table(card.metrics.map(({experiment_id, name, value, unit, scope}) =>
  ({experiment_id, name, value, unit, scope})))
```

- 分类未更新时，先看框架的 `state / observed_at` 和项目所在的 `levels[]`，再看卡片内的 `level / stage`。框架 `revision` 对应分类与项目内容，卡片 `revision` 对应整份工作簿的 SHA-256。两个值独立。卡片的 `as_of` 反映资料日期，单次实验日期查实验行。
- 对一个指标，用返回的 `projects[].id` 找工作簿 `project_id`，再用 `experiment_id` 逐项对照实验、数值、单位和范围。同名指标跨数据集或协议时分别呈现。图像链接包含工作簿版次与内容摘要，换版后旧请求可能返回 404，此时从当前卡片重新读取图。
- 旧工作簿可能返回 `mode=legacy`，只展示已明确归并的项目，缺少实验明细不能据此断定项目没做实验。卡片接口 403 时先核对团队共享权限，404 时核对工作簿是否已安装，503 时核对工作簿格式或内容。页面出现「仍显示上次读取的项目卡片」时，按旧版处理。

字段和校验入口见[飞书快照解析](../../../research-progress-next/research_weekly/team_framework.py)、[盘点归并](../../../research-progress-next/research_weekly/project_card_inventory.py)、[工作簿列定义](../../../research-progress-next/research_weekly/project_card_workbook.py)和[卡片读取](../../../research-progress-next/research_weekly/project_cards.py)。

## 给管理者读的说明与结果追溯

卡片首屏用“做到了什么”“最近做了什么”“还差什么”组织信息。例如原文“同批 7 条输入的最大数值差为 0，尚未验证新中心”，可写成“试过的 7 条输入结果都一样，新中心还需验证”。数值、样本和未完成的验证必须保留。首屏避免堆模型缩写，需要核对算法时进入详情的项目介绍与实验记录页签。

模型输入只含同版工作簿事实，每条事实有编号。模型输出 `reading`，包含 `overview / progress / result / limitation / next_step` 中有依据的栏目；每栏输出 `text` 与一到两个 `fact_ids`。程序根据编号取完整原文，生成对外接口的 `evidence[]`（`fact_id / quote`），避免让模型重新抄写来源。旧版 `text / evidence` 响应仍按原引用规则校验。

正文每栏一到两句，最多 220 字、三个必要数值，通常只需一个主要结果。用途写项目正在解决的问题，不能将目标写成已经实现的能力。结果说明要限定本次方案、数据和测试范围；算法缩写与统计指标留在详情页的实验记录、结果与图表中。服务核对事实编号、原句、数字与限制，结果说明只能引用结果事实，下一步只能引用登记的下一步。读者可在「原始依据」页签展开“查看这段说明的原始依据”。语义仍需负责人复核，自动校验通过表示编号、引用和数字满足约束。

每项目通过校验的生成稿按事实、提示词和模型设置缓存。整批通过后才发布；失败保留上一有效版，后续重试可以复用同输入的成功稿。新事实或提示词会使旧缓存失效，缓存本身也须重新校验。

维护者可在服务配置的 `project_cards.review_notes` 中按项目编号记录措辞审阅意见，每项最多 2000 字，例如提醒区分两个实验、保留未参与模型调整的测试数据条件。意见只影响对应项目的缓存，不进入 `facts`，不能用作结果证据；原有数字和引用检查照常执行。审阅后应继续检查生成正文及其依据，不能把机器校验当作语义审核。

盘点时把成果目录里的全部已登记结果写入“卡片结果”，即使它未被选作首屏的代表结果。卡片响应的 `result_evidence[]` 包含 `id / text / metric / dataset / protocol / revision / source_ids / evidence / trace_status`。展开“结果从哪里来”可逐条查看评测条件、来源标题、定位与原文摘录。缺来源的条目显示“这条结果还缺原始记录，需要负责人补充”，保留原条目供查证。只有来源已连接的结果参与新增的模型候选事实。

维护者修订来源后运行 `refresh-project-cards --mode api --force`，重新生成工作簿及说明。候选版出现越界编号、新数字或遗漏原文限制时，本轮发布停止，服务继续读取已有版本。

## 项目资源字段与空间图

卡片接口在工作簿字段之外返回 `resources`，`schema_version=1`。网页可按节点查看项目占用，用条形图比较最大的一级文件夹，展开查看实验登记的数据集、目录中的权重候选和共享模型引用。实验与容量各自保存来源和观测时间。

| 字段 | 含义与核对 |
| --- | --- |
| `nodes[]` | 每项含 `node / disk_bytes / partial / measured_roots / registered_roots`。同节点嵌套目录先去重，部分扫描标“至少”。读不到容量时为 `null`。共享挂载可能出现在多个节点，应分别阅读节点数值。 |
| `datasets[]` | `name / experiment_id / source / basis` 来自已登记实验，保留数据名称和实验出处。 |
| `entries[]` | `kind / name / node / path / target / logical_bytes / parameter_count / basis / observed_at` 描述文件或引用。扫描记录共享数据集、模型的链接目标和最大权重候选，每根最多 80 项。按扩展名识别的文件标 `file_extension`，使用前结合配置核实。参数量缺少记录时为 `null`。 |
| `referenced_by / reuse` | 按同节点、同链接目标或设备与 inode 确认哪些项目引用了同一对象。多项目标 `shared_reference`，单项目标 `single_reference`。同名文件保留独立身份，模型科学效果仍按各实验核对。 |
| `coverage / observed_at / note` | 记录登记目录的采集范围、时间及重叠说明。原 `storage.roots[]` 保留每个根的大小、最大子目录、扫描状态、文件计数与错误计数。 |

网页请求从已发布快照读取这些字段。维护者运行 `project_storage scan` 更新节点记录，再用 `combine` 核对登记版本并发布。采集只读取文件元数据和链接目标，训练文件与权重由项目成员管理。环境和依赖目录（如 `envs`、`.venv`、`site-packages`）计入空间，但其中的 `.bin`、`.pth` 等文件不列为模型资源。原快照也能继续显示已记录容量，资源清单在下一次采集后补齐。
