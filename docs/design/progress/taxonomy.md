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
3. 卡片 Agent 只消费这版工作簿中的项目与实验事实。默认按规则选取综述与关键结果，启用模型时从已有候选项中选择。浏览器读取发布后的卡片，维护者可从页面顶部查看「盘点原表」。

| 工作表 | 行代表什么 | 字段与关联 |
| --- | --- | --- |
| 项目卡片 | 每个正式项目一行 | `project_id` 唯一。`overview / methods / progress / results` 分别是综述、关键方法、最近进展和结果。`limitations / next_steps / as_of / coverage` 记录局限、下一步、资料日期和覆盖范围。 |
| 卡片实验 | 每个项目下的一项实验 | `(project_id, experiment_id)` 唯一。`type / question / method / dataset / protocol / result / limitations` 描述实验，`date / run_refs / source / source_kind` 定位运行和来源。同一实验可含多条运行引用。 |
| 卡片指标 | 一项带口径的测量 | `name / value / unit / scope` 一起读取。`experiment_id` 有值时必须属于本项目，为空时按项目级指标处理。实测的 0 是有效值。 |
| 卡片图表、卡片图像 | 图表定义，以及原图的分块内容 | 用 `(project_id, figure_id)` 连接。图表保留 `kind / title / caption / data` 及可选的实验编号。原图按 `part` 顺序组装，隐藏工作表存放分块，发布时核对内容及摘要。 |

## 成员在卡片上能读到什么

第一行筛选只放落地层级，窄屏允许分类换行。下一行并排放「所属板块」与「当前流程阶段」。卡片按项目展示，保留在本页展开。

| 位置 | 读者能得到的答案 |
| --- | --- |
| 标题与综述 | 项目编号、名称、板块、阶段，加一小段话说明研究对象和目标。 |
| 结果与进展 | 首屏优先给一项关键结果和适用范围，接着说明当前限制与近期工作。卡脚给出已登记的负责人或主力、版本、资料日期和实验数。 |
| 展开详情 | 查看全部已归属实验、方法、其他结果和下一步。训练类看数据、模型、训练配置和验证结果，探索类看问题、对照条件、观察与局限。证据不足时保留「类型待核实」。 |
| 图表与磁盘占用 | 有实测序列可用 SVG 折线展示，同口径离散方案可用条形展示，精确比较同时给出原值。有登记原图时展示 PNG 或 JPEG。磁盘占用按项目编号另取节点快照，保留该次观测的时间与覆盖范围。 |

以迁移验证为例，“七条构造输入在迁移前后最大数值差为 0”描述一次输出比对，“核验 72 个权重”描述文件核验。写卡片时应保留这两项各自的对象和单位。对真实录音或临床队列的表现，需要另找相应评测。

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
