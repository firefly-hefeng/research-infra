# 共享盘接收区和模型入库容量评估

2026 年 11 月 30 日（北京时间）。本轮为入库前评估。实机读取磁盘、接收区文件元数据、归档交接回执和既有模型权重摘要，同时读取 11 个 Hugging Face 仓库的文件清单。没有移动数据、修改权限、改动飞书或下载权重。

## 磁盘余量与归档峰值

| 存储 | 总容量 | 18:33 可用 | 占用率 |
| --- | ---: | ---: | ---: |
| 47 系统盘 | 984.0 GiB | 557.3 GiB | 41% |
| 101 系统盘 | 984.0 GiB | 99.4 GiB | 90% |
| 47 本地 `/data` | 9.76 TiB | 8.95 GiB | 100% |
| 101 本地 `/data` | 9.76 TiB | 10.44 GiB | 100% |
| 两机共用 `/data/share` | 15.38 TiB | 826.71 GiB | 95% |

两边的 `/data/share` 指向同一 NFS 卷。18:47 复查可用 827.06 GiB，18:33 有约 642 万个可用 inode。预算以较低的 826.71 GiB 为基准，同一文件系统的可用量只计一次。OSS 冷盘未用于本轮容量计划。

| 场景 | 预计共享盘新增或临时占用 | 预计最低余量 |
| --- | ---: | ---: |
| 新增 9 个模型，只计算正式文件 | 约 88–89 GiB | 约 738 GiB |
| 模型单份分批下载、校验、依赖与失败重试预留 | 110–120 GiB | 约 707–717 GiB |
| 模型部署与一批需复制的数据同时进行 | 模型 110–120 GiB，加数据暂存 25–50 GiB | 约 657–692 GiB |
| 额外复制 WenetSpeech 冻结批次，同时部署模型 | 约 426–436 GiB | 约 391–401 GiB |
| 全量复制接收区后再切换 | 已实测前 18 个目录就超过 844 GiB | 超过当前可用空间 |

预检、生成清单、计算哈希和同卷改名不需要再放一份载荷。确需独立副本时，峰值由原件已经占用的空间、当前批次新增的副本、模型文件和暂存共同决定。解包、数据转码、训练环境与训练检查点另计。部署时把快照、Xet/Hugging Face 缓存和临时文件安排在共享卷受控暂存区，下载完成后原子转成正式版本。

以部署后 10% 作为共享盘目标余量，在模型预算按 100 GiB 计且没有其他增长时，理论最少需再增加约 0.92 TiB，同文件系统扩 1 TiB 可以达到目标。2 TiB 能覆盖更多项目输出增长。仅完成本轮已知模型和同卷整理可以使用当前容量。本地盘几乎没有可供模型下载或大包解压的工作空间。

## 接收区中已识别的重点

接收区的 **56 个一级目录**全部纳入测量，分批汇总为 **1,891.87 GiB（约 1.85 TiB）**。第一阶段逐文件执行 `lstat`，按设备和 inode 对已完成范围去重，覆盖 18 个一级目录、844.95 GiB、593,181 个普通文件和 3,016 个软链接。触及预设超时后，对剩余范围补测，37 个一级目录合计 221.36 GiB，最后一个大目录的 14 个直接子项合计 825.57 GiB。两阶段都没有跟随软链接。补测的 `du` 在各次调用内去重，跨测量批次的硬链接可能重复计入汇总。因此 1.85 TiB 用于迁移规划，无法直接视作可回收容量。

| 大项或候选 | 空间或组织 | 整理依据 |
| --- | --- | --- |
| RMSAQA、H3VR 与同组实验交付 | 项目归属区按 inode 去重约 808.84 GiB，目录中有录音、视频、训练数据、表格、快照和权重 | RMSAQA 的一个版本约 389.47 GiB，H3VR 直接问答包约 271.58 GiB。这两个数字是各子树分项，可能共享硬链接，不相加推断可释放空间。拆出确有来源、范围、读取许可与版本的资料，训练快照归入项目档案。 |
| WenetSpeech 冻结批次 | 83,504 文件，338,634,289,274 字节，315.38 GiB。交接目录实占 315.72 GiB | 交接回执记录逐文件 SHA-256 核对。为当次冻结交付，含音频和官方元数据。发布方有下载许可流程，入库需先固定当前可用的授权范围。[官方发布](https://github.com/wenet-e2e/wenetspeech) |
| 已验收的历史数据申请交接 | 234.20 GiB，26 个具名数据目录 | 包含已有正式库版本的 TORGO、Saarbruecken-Voice、UltraSuite、Coswara 等，也有 E-DAIC、IEMOCAP、APSAA、Oral-Cancer 和 Virufy。先比对清单、摘要和许可，区分同版副本、不同版及受控交付。 |
| 项目复现、评估和运行环境 | 一组 C3 等实验交付共 204.31 GiB，CPE 运行交付约 124.79 GiB | 属项目归档候选，依原项目的版本和读取范围管理。 |
| DAIC-WOZ、UASpeech、UK-COVID | 接收回执分别是 195 个文件约 85.06 GiB、8 个包约 32.49 GiB、6 个文件约 2.04 GiB | 交接时源端保留。逐个比对正式库和旧源的发布范围、摘要及许可。DAIC-WOZ、UASpeech 保留具名使用要求；UK-COVID 维持 6/30 的开放版部分归档。断点单独记录。 |
| AMI IHM、EasyCall、Androids 与副语言小批次 | 第一批副语言交付实占 25.42 GiB，含 AMI IHM；其回执记录 51 个分片。EasyCall 和 Androids 分别有 1 个完整交付 ZIP | 按数据集核对并建行。AMI 保留官方划分与 6 条零帧记录，EasyCall 保留提供方人数与归档实测说话者目录数差异。Androids 按非商业使用与禁止再分发的授权核验访问范围。[AMI 官方背景](https://groups.inf.ed.ac.uk/ami/corpus/) · [EasyCall 官方主页](https://neurolab.unife.it/easycallcorpus/easycall.aspx) |
| E-DAIC 训练包、派生特征与评测输出 | 一个微调目录约 29.23 GiB，其中原料子集约 21.41 GiB | 保留原料许可、特征派生和任务引用。已经登记的任务原料不重建成独立完整数据集。 |
| Novoic Storyteller | 接收目录有衍生特征表、方法文档和原始交付包 | 用现有同名台账行核验版本和正式授权，不重复建行。含参与者级记录，按受控研究资料处理。 |

两台机器在一次 `/proc` 检查中未发现直接打开接收区路径的文件描述符或工作目录。部分文件在 24 小时内更新。实际归档前仍应核对上传完成标志、近期变化、使用方任务与继承权限。保留交付者提供的来源说明，使用既有 `/data/share/datasets/<slug>/releases/<version>/` 和研究大类、细分类、标签。源版本本身已经符合发布条件时在同一卷重命名，依据现有任务引用保留旧入口。

## 模型容量明细

容量是对应上游清单的下载字节数，折算 GiB。官方仓中有多个变体的微软 CLAP 仅选 2023 检索权重及说明。BEATs 按 AS2M 官方预训练版作为本轮估算默认项，官方发布也提供 AS20K。OneDrive 在本环境未返回有效文件尺寸，预留 1 GiB 并在实际下载前复核。

| 模型 | 上游修订前缀 | 体积 | 本次评估 |
| --- | --- | ---: | --- |
| [Qwen2.5-Omni-7B](https://huggingface.co/Qwen/Qwen2.5-Omni-7B/tree/main) | `ae9e1690543f` | 20.842 GiB | 新增，5 片 |
| [WavLM Large](https://huggingface.co/microsoft/wavlm-large/tree/main) | `c1423ed94bb0` | 1.175 GiB | 新增 |
| [BEATs Iter3+ AS2M](https://github.com/microsoft/unilm/blob/master/beats/README.md) | 官方发布链接 | 预留 1 GiB | 新增，特征提取用预训练模型 |
| [微软 CLAP 2023](https://huggingface.co/microsoft/msclap/tree/main) | `c47d441165da` | 0.643 GiB | 新增，选 2023 检索版 |
| [PE-A-Frame Base](https://huggingface.co/facebook/pe-a-frame-base/tree/main) | `0a320953632f` | 2.092 GiB | 新增 |
| [Qwen3-ASR-1.7B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B/tree/main) | `7278e1e70fe2` | 4.380 GiB | 已有，复用 |
| [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/main) | `c7cbfc2048c4` | 1.714 GiB | 已有，复用 |
| [emotion2vec+ Large](https://huggingface.co/emotion2vec/emotion2vec_plus_large/tree/main) | `6c303ba987b8` | 1.815 GiB | 新增 |
| [Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B/tree/main) | `b968826d9c46` | 15.271 GiB | 已有，复用 |
| [Qwen3-Omni-30B-A3B-Captioner](https://huggingface.co/Qwen/Qwen3-Omni-30B-A3B-Captioner/tree/main) | `a2bd106cbf52` | 59.090 GiB | 新增，16 片 |
| [pyannote Community-1](https://huggingface.co/pyannote/speaker-diarization-community-1) | `3533c8cf8e36` | 0.031 GiB | 新增，正式下载需接受访问条件 |
| [MOSS-Transcribe-Diarize](https://huggingface.co/OpenMOSS-Team/MOSS-Transcribe-Diarize/tree/main) | `10304d926740` | 1.707 GiB | 新增，加载前核查固定修订的自定义代码 |

已核准复用的三个模型含 8 个权重文件，均在共享卷逐个 SHA-256 对照官方 LFS 摘要通过，约 21.37 GiB 现已占用。其余 8 个 Hugging Face 模型合计 93,840,489,152 字节，另加 BEATs 的暂估。接收区另见 BEATs Strong TorchScript、pyannote segmentation 3.0 和不完整的 Qwen3-30B-A3B 基础版权重，它们与指定版本不同。模型正式位置遵循当前 `/data/share/models/`，不新开平行目录。每张说明卡记录任务、上游仓库与固定修订、加载方式、输入输出、用途限制、文件数及 SHA-256、双机实测状况。每个模型的库文件数可直接计出，GPU 运行时、显存与训练开销应通过另行验收测量。[共享库与资料卡约定](../docs/storage-catalog-workflow.md)

## 数据台账字段

以最近一次已核实的 71 条、17 字段台账为起点，本轮未通过浏览器重新读取飞书。保留「数量说明」的字段 ID 并改显示名为「数据量」，在它之前添加长文本「数据库说明」。首次清洗时保留旧值的复核记录，按稳定记录 ID 更新。在说明里写来源、形成背景、对象、任务和重要使用边界，在数据量里列实际取得的数量、大小与组织形式。下载入口、许可原文及历史验收依据继续使用现有对应栏。71 条量级的短文本和资料卡占用按 MiB 计，对存储预算可忽略。

以 WenetSpeech 为例，数据库说明可写为“面向普通话语音识别的多领域语料，提供音频和官方元数据；本地为一次冻结交付，适合授权范围内的转写和数据筛选。”数据量写为“83,504 个文件，315.38 GiB。包含音频和官方元数据，保留原目录；对应本地冻结批次。”如果只有上游宣称、交付未验收或部分持有，则用相应状态说明。

发布前检查飞书依赖是否按字段名称读取数量说明。公开索引和数据台账引用同一个正式版本，避免重复计为不同数据集。入库后重新读取飞书并检查列序、数量口径、格式、链接及其他字段值。
