# 数据管理模块设计

成员从研究方向查找数据集、派生特征和模型权重，了解用途后再核对实际版本、文件位置和使用条件。侧栏提供数据集、模型、Bench、飞书台账和服务器目录入口。一个数据集可能先登记申请，之后才取得文件，最后发布团队资料卡。回答“有没有这份资料”时，要说明现在能看到的是哪一步。[打开数据管理](https://rmp.wuwangwo.top/#data-platform)

## 给研究 Agent 的资产入口

需要比较多项资料、读取原件或解释评分实现时，参见[成员证据接口与接入设计](evidence-access.md)。该分册给出每种证据能支持的结论，以及只有 MCP、没有文件读取通路时的做法。

[基础设施总设计](../sounex-platform.md)规定，数据、模型与 Bench 是三个同级域。成员提出问题后，首次查询返回按域区分的摘要；需要做方案或全量盘点时，Agent 按各域的查询条件、分页和稳定编号展开。资料卡、已取得的本地原件、成员实读和研究许可分别核对。正式 Bench 只收录 `/data/share/bench/` 下的套件。某一方向暂无正式套件时，可引用团队项目协议并明确其身份。

## 一条资料是怎样进到页面的

门户把四类来源汇入同一份目录。本节的 `data/` 路径均相对于数据服务目录 `research-data-center-next/`。访问 `GET /api/platform/library` 得到分类树、`sources[]` 和 `items[]`。先按 `kind` 区分 dataset、model、bench，再用 `theme_id`、`category_id`、`subcategory_id` 对应一级标签、研究大类和细分类。标题、方向和是否提供文件或预览等筛选均作用于这份目录。

| 条目来源 | 系统读取什么 | 怎样找到原记录 |
| --- | --- | --- |
| 共享盘三库 | 每五分钟读取三库根下明确可公开的元数据，有限层级采集，保留固定版本与来源。 | 通过 `asset_catalog` 或 `/api/platform/library?kind=bench` 查公开资产 ID 和详情。成员直投以各根 README 为准。 |
| 服务器资产目录 `catalog` | `data/resource-mapping.json` 保存资产、登记组、科研说明和核验记录。`data/library-taxonomy.json` 定义分类。 | `items[].id` 取资产的 `asset_id`。详情的 `registry_id` 指向登记记录，用 `GET /api/resource-mapping/<registry_id>` 核对位置、版本和来源。 |
| 飞书台账 `feishu` | 《公司数据与申请台账》的数据名称、原行 ID、研究标签和当前进度。完整翻页同步后才替换缓存，随仓库提供的 `data/feishu-library.json` 是带日期的快照。 | `items[].id` 取飞书行 ID。`source_url` 回到原行，可核实申请状态。缺少服务器登记 ID 时仍保留台账条目。 |
| 补充清单 `inventory` | `data/library-supplement.json` 收录已有清单中的数据集或模型。 | 沿用清单自己的条目 ID。维护者依据来源核实关系后，在 `dataset-card-overrides.json` 显式填写 `related_ids`，门户仅展示目录里存在的目标。 |

目录可以有两条同名记录。AI 查到相似标题，应列出来源与 ID，再按明确的关联逐条核实。实验记录本引用实际使用的资料时，还应记录版本和划分。某个任务适合使用某种模型，只能支持用途说明，不能证明该次实验用过该权重。[目录拼装](../../../research-data-center-next/resource_library.py) · [资料卡字段](../../../research-data-center-next/dataset_cards.py)

## 资料卡上每种信息的依据

| 问题 | 应读字段 | 如何核对 |
| --- | --- | --- |
| 适合做什么 | 条目 `summary`、`use_cases`，以及 `card.metadata` 中的任务、语言、模态、采集说明、限制与用法 | 回查 `card.evidence` 和原始资料说明。划分方式和标签单位要有记录。模型另核架构与权重版本。 |
| 有多少、放在哪里 | `card.size`、条目级 `count_observed_at`（记录有值时）、`card.location`、`card.metadata.version` | 保留人数、录音条数、时长等原单位。目录仅发布已登记的共享数据集或模型路径，缺位置时说明“当前未登记可领取路径”。文件规模与版本各自核对。 |
| 文件、样例和许可 | `card.files`、`files_note`、`files_checked_at`、`preview`、`metadata.license` | 清单按注明的核验范围使用。结构化预览按实际列和样例值说明字段。仅 `preview.available` 为真时展示已发布样例，音频限已获准发布的片段。申请进度与资料使用许可分别核对。 |

`sources[].observed_at` 说明某个来源的目录更新到了何时。`card.observed_at` 对应条目来源的观测时间，`card.reviewed_at` 对应人工资料卡的核验日期，`files_checked_at` 对应文件清单的核验日期。AI 遇到“当前版本”或“最新规模”这类提问，应带上相应字段的日期。版本缺失时写“版本待确认”，保留原有证据和空值。

## AI 怎样从条目复核到样例

1. 先取目录，记录匹配条目的 `id`、`source` 和来源时间。再用 `GET /api/platform/library/<id>` 读取详情，或在该地址后加 `/README.md` 取得可下载资料卡。MCP 的 `data_storage()` 提供目录，`data_storage(registry_id=...)` 查询服务器登记详情，两种 ID 取自不同字段。
2. 以仓库随附的 Coswara 条目为例，`GET /api/platform/library/reczz28S4ElbQRQt` 可定位飞书台账资料。核对 `card.preview.rows` 中的 `cough-heavy.wav`，该行记录 311,296 帧、采样率 44,100 Hz，两数相除约为 7.059 秒，与样例时长一致。按这行数据只能描述这条咳嗽录音。参与者总数、全库音频规格和训练划分需要各自的来源。
3. 遇到冲突时，保留问题所涉及的具体 ID、版本、观测时间和字段。例如台账显示已取得，但目录缺领取位置，可同时报告两项，交给维护者核实。数据维护者确认后按原 ID 更新说明和核验日期，页面详情与下载的 Markdown 共用更新后的元数据。[Coswara 等条目的资料卡核验测试](../../../research-data-center-next/tests/test_dataset_cards.py)

## 更新、入库和人工核对

飞书同步缓存 `feishu-library-sync.json` 经校验且观测时间不早于内置快照时才被选中。此时 `sources[].mode` 为 `live`，表示本次目录采用同步缓存。若缓存不可用，门户尝试读取仓库快照，AI 应在引用时查看实际返回的 `mode` 和 `observed_at`。共享盘的目录监测分别保留相邻成功扫描间新增、变更和移除的记录。迁移到冷盘后，维护者先核实目标内容、校验记录和旧入口的可读性，再更新资料位置。

1. 在三库检索既有 ID 和版本。成员 Agent 按目标根 README 核对来源、团队共享许可、数据量或模型或评测协议，整理稳定版本、资料卡和简短清单。
2. 先在同一库内的隐藏临时目录完成写入和核验，再发布新目录或新版本。后台每五分钟读取一次。成员通过 `asset_catalog` 和目录详情核对最终路径、版本及来源。
3. 旧队列的发布回执可从 `/api/ingestion/published` 回查。同一资产仍用原台账行关联兼容路径。正在写入、归属未明和受限资料暂留原处。[三库直投指南](../../../research-data-center-next/docs/incoming-guide.md) · [入库操作手册](../../guides/research-asset-workflow.md)
