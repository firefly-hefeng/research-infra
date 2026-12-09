# 数据与模型共读说明

从平台「数据与模型」找资料，先选研究大类和细分类，再读卡片中的用途、范围与来源。数据目录、模型权重、候选线索和实验整理都沿用各自的角色。原始表与正式资料的使用条件由资料负责人或提供方确认。

飞书的[模型集](https://wcn5kauqqbj1.feishu.cn/wiki/IOXpw0ITOi8TnOkLsZ3cniWande?table=tblrgUauqxBr0Sb5&view=vewY69pJuY)按模型及可单独使用的版本登记，[Bench 集](https://wcn5kauqqbj1.feishu.cn/wiki/IOXpw0ITOi8TnOkLsZ3cniWande?table=tblb9Clct6Rl6eP0&view=vewexmApvU)只登记已放入 `/data/share/bench/` 的评测套件，同一套件的历史版本归入同一条记录。单独存放在 `/data/share/datasets/` 的评测数据在「数据集」中查询。查服务器当前文件、版本和成员可见范围时，使用成员 Agent 的 `asset_catalog` 接口和表中引用的核验依据。

| 要改的内容 | 编辑位置 |
| --- | --- |
| 研究大类、细分类、获取进展 | 飞书「公司数据与申请台账」对应行。按 `library-taxonomy.json` 的中文层级选择，保留行 ID。 |
| 一段自然简介、可安全展示的数量、公开参考资料 | `feishu-library-editorial.json`。先写内容是什么和适合做什么，必要时写清范围。 |
| 原件位置与成员读取核验 | `asset-storage-review.json` 按平台稳定 ID 登记逐卡结论、核验时间和成员实测位置。详情接口、资料卡及导出 README 同步显示。 |
| 服务器登记与证据 | 现有 `resource-mapping.json` 和上游采集资料。平台按登记身份生成阅读视图。 |
| 大类和细分类的定义 | `library-taxonomy.json`。名称可以修订，现有分类 ID 供链接与程序继续引用。 |

Agent 可读 `GET /api/platform/library`。`kind` 选择 `dataset` 或 `model`，`category_id` 和 `subcategory_id` 对应 `categories`。`role` 描述原包、集合、派生特征、模型等资料形态，`status` 记录来源进展。服务器条目沿用 `asset_id` 并提供 `registry_id` 与 `api_url`。飞书条目沿用飞书记录 ID，可用 `source_url` 查原表，用 `reference_url` 查发布者资料。

逐卡存储核验单独保留在 `card.storage_review`。其中 `state` 和 `label` 是本次存储结论，`member_access` 记录实测权限与方法，`locations` 只给可向成员展示的位置。每处的 `scope` 区分热盘、冷盘与节点本地，`material` 指明清单、衍生工件或原件。历史来源进度见 `item.status`。在平台或 MCP 中可按核验标签或状态键检索，如 `source_only`。

数量必须带单位与范围。同一资源可能同时出现在服务器目录和飞书台账，统计独立资源前先核对版本和来源。飞书登记的个人授权、申请材料及私有盘路径留在原表。使用者引用自己可访问的证据和版本。

业务成员可直接更正飞书分类和进展。门户优先读取同步缓存，也可读取随版本提供的快照。维护者可用 `tools/prepare_feishu_library.py` 和最新的四列导出重建快照，参数见 `--help`。脚本用导出时间更新台账读取日期，从现有快照继承同一记录、同一标题和同一数量的来源日期。新增或修改的数量需要另行核对来源日期，缺失时显示「未注明」。

## Dataset Card 独立详情页

列表链接为 `/#datasets/<原资源ID>`，介绍、文件、预览和使用指南都沿用该 ID。`dataset_cards.py` 为现有服务器说明和独立编辑记录生成 `card.metadata`；不根据名字合并资源。卡片与台账的独立发布、字段要求、Agent 整理步骤和缺项检查见[资源卡维护规范](../docs/resource-card-standard.md)。

人工补充写在 `data/dataset-card-overrides.json` 的 `cards.<原资源ID>` 下。可维护字段为：`summary`（简短简介）、`description`（完整介绍）、`maintainer`、`version`、`license`、`languages`、`modalities`、`tasks`、`diseases`、`biological_models`、`model_architectures`、`collection`、`annotations`、`splits`、`limitations`、`citation`、`usage`。其中语言、模态、任务、疾病、生物模型及算法架构为字符串数组，其余为文字或 null。用 `evidence` 说明依据，`reviewed_at` 记录实际审核日期；`related_ids` 只填写已人工确认关联的原资源 ID，不做名称匹配。没有独立发布入口的旧编辑记录不会自动公开。明确在 `resource-card-index.json` 发布的卡片独立维护，不因台账改名或暂时不可读而被覆盖；撤回须调整卡片发布状态并核对其他资源入口。

正文与侧栏从同一份元数据渲染。重要的采集方式、标注、划分、规模、语言、疾病及限制直接进入介绍正文。未知信息保留 null 或空数组，不能用目录日期替代版本。Coswara 提供一条编辑示例，未核验字段仍为空。其余条目继承既有说明，后续逐条补齐研究内容；界面改版不代表完成所有资料的学术核验。

`GET /api/platform/library/<ID>` 返回单条结构化资料，`GET /api/platform/library/<ID>/README.md` 返回含 YAML 元数据的 README，沿用业务 API 认证。此导出借鉴 Hugging Face Card 结构，尚不保证其 task_categories 等自定义中文标签符合 HF 发布词表；不是自动上传或发布到 Hugging Face。

当前文件页只展示已发布的目录位置与版本信息，不扫描文件系统；无逐文件清单时明确显示缺失。预览页不伪造样例、不读取原始受限数据。元数据 JSON 可在详情页下载，普通页面没有后台变更日志。

### 2026-11-30 清单与真实预览

本次按用户提供的 80 条资料清单更新对应资料卡的简介、规模、许可与使用限制。原有 69 条飞书记录保留 ID，新增 11 条清单记录在 `library-supplement.json` 中使用固定 `inventory-*` ID。它们属于用户提供的资料清单，不冒充实时飞书记录。新增记录使用现有分类；源记录重复不自动合并。

同一文件另补 9 个 `inventory-model-*` 模型条目，对应 2026-11-30 已验收的新入库版本：Qwen2.5-Omni-7B、WavLM Large、BEATs Iter3+ AS2M、微软 CLAP 2023、PE-A-Frame Base、emotion2vec+ Large、Qwen3-Omni-30B-A3B-Captioner、pyannote Community-1 和 MOSS-Transcribe-Diarize。复用的 Qwen3-ASR、Qwen3-ForcedAligner、Qwen3-8B 沿用原目录记录，不重复添加。模型摘要、体积、固定修订和 CPU/GPU/双机验收状态来自[共享盘数据整理与音频模型入库验收](../experiments/2026-11-30-incoming-model-rollout.md)，不把目录存在写成模型性能结论。

35 份文件列表及 7 组格式/字段示例来自服务器只读检查。`files` 只保存文件名、字节数和类型，`files_checked_at` 为实际抽查日期；最多读取顶层 100 项。`preview.rows` 为音频参数或文件示例，`preview.schemas` 为真实表头。它们不是全部样本统计，展示编号不对应真实参与者 ID。HFrEF 的标签表无表头，不能将第一条数据误当字段名称。

`data/dataset-previews/coswara-cough.wav` 是从 Coswara 20200413 归档读取的完整咳嗽 WAV，约 7.06 秒。按 CC BY 4.0 保留 Coswara / Indian Institute of Science 署名及官方来源链接；不附带参与者编号、位置、健康记录。摘要在对应 preview 的 `audio_sha256`。通过 `/api/platform/library/<ID>/preview/<允许文件名>` 提供，沿用 API 认证，只接受该卡列出的样例文件；不会打开任意服务器路径。其他受限库没有开放录音试听。

目录文件、归档元数据和 WAV 文件头均为只读检查；没有远端解压落盘、删除、移动、修改权限或运行模型。文件可读不代表许可允许二次发布。MiDasheng 目录仍受限，不生成伪文件清单。冷盘归档仅列目录，不遍历解包大文件。

资料卡 `provenance` 按字段记录大模型/程序/人工来源，与人工核验分开。新生成文字必须使用卡片整理工具，不能把旧 `reviewed_at` 当成人工核验；字段合同与操作见[资源卡维护规范](../docs/resource-card-standard.md)。历史无记录的资料保留未知来源。
