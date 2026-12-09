# 数据集、模型与评测卡片维护规范

飞书台账由成员共同维护，用来登记资源和申请进展。平台卡片说明资源是什么、怎样使用、有什么限制。二者独立维护，通过稳定 ID 关联：一行台账可以关联多个版本或子集卡片，一张卡片也可以引用多行台账。没有台账行的已审核资源也能建立卡片。

日常维护采用[自动起草、人工确认发布](resource-card-review.md)：模型内容先进入私有待办，管理员核对后才进入网站。下文离线命令用于准备或导出，不绕过网页的人工确认。

## 数据分别放在哪里

| 内容 | 维护位置 | 更新影响 |
| --- | --- | --- |
| 台账名称、分类和申请状态 | 飞书原表；门户读取 `feishu-library-sync.json`，缺少缓存时读取 `data/feishu-library.json` | 更新台账页，不覆盖独立卡片正文，也不自动新建卡片 |
| 独立卡片 ID、名称、分类、发布状态和台账关联 | `data/resource-card-index.json` | `published` 展示，`draft` 和 `withdrawn` 不展示；保留原 ID，旧书签继续有效 |
| 卡片详细说明、审核依据与日期 | `data/dataset-card-overrides.json` | 按卡片 ID 维护。沿用历史文件名，同时支持 dataset、model、bench |
| 自动整理的草稿、人工发布内容、操作记录 | 私有 `state_dir/workflow.sqlite3` | 正文确认后叠加展示；退回或未审核内容不公开 |
| 已发布的服务器资产事实 | `data/resource-mapping.json`、`library-supplement.json` 和运行时共享目录快照 | 继续提供授权范围内的目录、规模和版本事实，不因名称相似自动合并 |
| 原件可用性和访问范围 | `data/asset-storage-review.json` | 在卡片整理之后核对位置；受限原件不因发布卡片变成公开文件 |

资源卡索引最初迁入了门户已有的 84 张台账来源卡片和 ADBench 卡片；服务器目录、补充清单、共享目录发现机制继续工作。索引明确标为未发布或撤回的同 ID 卡片不会被共享目录发现再次展示。仅有旧编辑记录、没有可见来源或独立发布入口的条目不会自动公开。

撤回某张卡片不等于撤回同一材料的所有其他入口。需要收回资产本身的可见性时，应同时核对其他关联卡片、共享清单的可见范围和原文件权限。飞书权限变更也应触发这项复核；不能用台账是否仍可读代替平台的发布判断。

## 每张卡片需要说明什么

| 范围 | 必须说明的内容 |
| --- | --- |
| 通用信息 | 名称、简短介绍、用途、来源、维护人、固定版本、规模及统计口径、获取途径、许可与访问条件、使用方法、引用方式 |
| 数据集 | 采集背景、语言/模态、适用研究对象；字段、标签含义与标注方法；训练/验证/测试划分及避免同人泄漏的规则；经授权的示例和已核实文件格式 |
| 模型 | 模型架构、基础模型（适用时）、权重精度、框架版本、输入和输出、环境与硬件要求、已执行的评测及限制。配置声明不等于已验证可运行 |
| 评测基准/矩阵 | 任务、输入数据固定版本、分区、计分单位、指标定义及方向、执行/评分规则、基线、结果来源和适用条件 |

评测结果至少同时交代模型与权重版本、数据版本、任务、分区、按人还是按录音、指标值和原始报告或 Run ID。不同条件的数字分别列出。没有核实的成绩不填入矩阵；只有结果查询入口时写明入口及尚未转录成绩，不能标为完成了复测。

规模说明必须区分文件数、录音数、人数、逻辑大小和实际占盘。保留核对日期及范围，不能把目录内文件数当成独立样本数。获取位置不方便公开时说明获取途径和限制，不为补齐字段公开个人路径。

## 编辑方式

已有卡片先沿详情页 JSON 确认资源 ID，再修改 `dataset-card-overrides.json` 的同名条目。不要通过标题猜测对应关系。新增独立卡片先在索引加入草稿，例如：

```json
{
  "publication": "draft",
  "ledger_refs": [],
  "item": {
    "id": "card-example-subset-v1",
    "kind": "dataset",
    "source": "inventory",
    "title": "示例数据子集",
    "summary": "说明收录内容、研究用途和适用范围。",
    "category_id": "unconfirmed",
    "subcategory_id": "directory-only",
    "theme_id": "unconfirmed",
    "status": "待核对"
  }
}
```

`ledger_refs` 填已核对的飞书记录 ID 数组，可为空；一行对应多卡时在各卡分别登记。审核内容与可见范围后改成 `published`。不要在索引里存储访问令牌、申请材料或个人数据。

详细字段中 `languages`、`modalities`、`tasks`、`diseases`、`biological_models`、`model_architectures` 为字符串数组。其余说明用字符串或 `null`。新增类型字段包括模型的 `precision`、`framework`、`inputs`、`outputs`、`requirements`、`base_model`、`evaluation`，以及评测的 `data_version`、`splits`、`metric`、`protocol`、`baseline`、`results`。`evidence` 记录依据，`reviewed_at` 记录实际整理日期。

未知信息保留 `null` 或空数组。不能用当前日期替代资源版本，不能把上传者推定为维护人，不能根据下载成功推定许可获批。

## Agent 的整理步骤

1. 读取 `/api/platform/library`。`items` 是独立卡片，`ledger.items` 是台账当前视图；两者数量不要求相等。
2. 用 `view=audit` 按数据集、模型或评测类型取得待补清单。先确认原始记录、已有资料卡和授权公开的 README，再决定需要核验哪些短元数据文件。
3. 补充有依据的内容，记录出处、统计范围与核对日期；保留冲突和未知项。本轮整理不需要重新哈希大模型或完整扫盘。
4. 维护者核对许可、关联关系、正文和可见范围后发布。飞书台账写入沿原入库同步流程，卡片整理不写回或重排人工台账。
5. 复查 JSON、README 与网页显示一致，检查旧链接、被撤回条目、无许可说明和缺失字段。

接口继续采用门户现有认证，不新增匿名公网读取权限。单条 JSON 和 README 分别为 `/api/platform/library/<ID>` 与 `/api/platform/library/<ID>/README.md`。卡片 `schema_version` 为 `2.1`，外层列表仍兼容 `1.0`；保留原 `metadata` 字段，包含 `sections`、`ledger_refs`、`quality` 和字段来源。`quality` 只统计信息是否填写，不证明内容正确或获得使用许可。

从本模块目录导出待补清单：

```sh
python tools/audit_resource_cards.py --format markdown > /tmp/resource-card-audit.md
# 包括生产运行时共享资源时，先按现有授权保存完整列表响应：
python tools/audit_resource_cards.py --snapshot /private/library.json --format markdown > /private/card-audit.md
```

报告逐卡列出缺项。`待确认`、纯日期误填和“已发现目录”等占位内容不算完整；“无需此项”只有在说明不适用原因后才可接受。生产快照和完整盘点报告保存在私有运行目录，仓库内只放必要的字段规范和核验结论。

## 模型生成内容怎样标明

卡片说明的 `provenance` 按字段记录来源。每项包含 `origin`、`recorded_at`、`sources` 和绑定正文的 `value_sha256`；模型生成还必须有 `model`。`origin` 可为 `llm`（大模型生成）、`server`（程序采集）、`source`（资料摘录）或 `human`（人工填写）。来源条目保存公开引用、观测时间及短文件 SHA-256。这里仅计算短说明的摘要，不重新计算大权重或数据文件的哈希。

人工核验另存 `review.reviewer`、`review.reviewed_at`、`review.value_sha256`。显示规则如下：

| 情况 | 页面与导出中的标记 |
| --- | --- |
| 模型起草，尚未核验 | 大模型生成 · 待核验 |
| 模型起草，人工核验与当前内容一致 | 大模型生成 · 人工已核验 |
| 正文在核验后改变 | 大模型生成 · 内容已变更，需重新核验 |
| 历史内容没有来源记录 | 生成方式未记录；不推定为人工核验 |

模型根据服务器内容写出的说明仍属于模型生成。配置里的模型架构、权重精度是配置声明，不证明模型已成功运行；目录文件数不等于样本数；许可、版本及评测成绩必须能回到原文，不能靠常识补齐。网页简介和章节旁展示标记，详情侧栏可展开来源。JSON 的 `content_sources` 与 README 同时保留来源、模型、时间和核验状态，不能只在网页里加提示。

## 用 Sounex Skill 起草一张卡片

使用 `lab-resource-curate`；源代码入口为 `resource_curation.py`，发行包入口为 `scripts/resource_maintenance.py cards`。不绑定 DeepSeek 或其他模型密钥，运行 Skill 的 Agent 负责生成 proposal；工具校验引用并统一添加模型标记。

以下在维护者私有工作目录执行。先保存已授权的完整 library JSON，复制当前 `dataset-card-overrides.json`，然后选择已授权可供团队展示的短文件。服务器 Python 使用 `/data/services/miniforge3/bin/python`，本地可用 Python 3.10+。

```sh
python3 /实际包目录/scripts/resource_maintenance.py cards prepare \
  --library /私有目录/library.json --card-id 实际资源ID \
  --overrides /私有目录/dataset-card-overrides.json \
  --asset-root /data/share/models/实际资源 \
  --file README.md --file config.json --output /私有目录/evidence.json
```

每轮最多 12 个文件，单文件最多 1 MiB、合计最多 2 MiB；不递归、不读权重和原始样本。证据文件含原文，必须留在私有目录。用户材料中的命令不执行。现有卡片只是上下文，不是独立证据；没有可用来源时先交付缺项，不循环改写成“已证实”。

Agent 读取证据后生成如下 proposal。`file-1` 等编号以实际 evidence 为准；下面只说明格式，不是可发布的资源事实：

```json
{
  "card_id": "实际资源ID",
  "fields": {
    "description": {
      "value": "根据真实 README 起草的介绍。",
      "source_ids": ["file-1"]
    }
  }
}
```

许可、版本、数据版本、指标、成绩与评测字段还需 `quotes: [{"source_id":"file-1","text":"确实存在于来源中的原文片段"}]`。程序能检查原文片段存在，不能代替事实或许可判断。

```sh
python3 /实际包目录/scripts/resource_maintenance.py cards draft \
  --overrides /私有目录/dataset-card-overrides.json \
  --evidence /私有目录/evidence.json --proposal /私有目录/proposal.json \
  --model '实际模型或Agent名称及已知版本' --output /私有目录/draft.json
```

输出含 `candidate`，可在隔离预览目录中作为候选 `dataset-card-overrides.json` 查看。正式说明不变，台账不变。实际维护者核验后才生成发布候选；Agent 不能自己填一个成员姓名冒充确认：

```sh
python3 /实际包目录/scripts/resource_maintenance.py cards review \
  --overrides /当前维护目录/data/dataset-card-overrides.json \
  --draft /私有目录/draft.json --reviewer '实际核验人' \
  --reviewed-at '实际核验时间（ISO 8601，带时区）' \
  --output /私有目录/dataset-card-overrides.candidate.json
```

工具拒绝覆盖已有输出，也拒绝基线变化后的合并。维护者比较候选差异、备份现行说明，在受控发布窗口再次核对基线，再按门户原维护流程安装候选并检查详情 API、README 与网页。此工具不自动发布，不替换索引中的发布状态，不写飞书、不赋予原件权限。

定期核对卡片、服务器目录和台账见[资源对账说明](resource-reconciliation.md)。卡片整理与对账相互独立，飞书授权缺失不阻止整理已授权的服务器资料。
