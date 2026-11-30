# 共享盘数据整理与音频模型入库验收

执行日期为 2026 年 11 月 30 日（北京时间）。对象为两台服务器共用的 NFS、OSS 冷盘和飞书「已复核_20261026」数据台账。容量与受理范围以对应评估记录为基线。[容量评估](2026-11-30-incoming-model-capacity.md) · [飞书数据台账](https://wcn5kauqqbj1.feishu.cn/wiki/IOXpw0ITOi8TnOkLsZ3cniWande?table=tbl9Ggk0cGF0Zlxz&view=vew5x8yw5H)

## 实体移动和兼容入口

| 数据 | 正式版本入口 | 数据量 | 验证 |
| --- | --- | --- | --- |
| WenetSpeech 冻结批次 | `/data/share/datasets/wenetspeech/releases/frozen-20261120` | 83,504 个文件，315.38 GiB | 同卷重命名，核对清单、总字节和抽样摘要。保留原交接逐文件校验单及既有使用范围。 |
| AMI Meeting Corpus IHM | `/data/share/datasets/ami-meeting-corpus/releases/ihm-20261120` | 51 个 Parquet，14.20 GiB | 49 片的尺寸、修改时间及原验收摘要吻合；另两片重算 SHA-256 对照官方快照。保留训练、验证、测试组织。 |
| Androids Corpus | `/data/share/datasets/androids/releases/20261120-verified` | 1 个 ZIP，3.43 GiB | 原包 SHA-256 匹配；沿用非商业学术、不得再分发的条件和归档权限。 |
| EasyCall | `/data/share/datasets/easycall/releases/20261120-verified` | 1 个 ZIP，约 0.59 GiB | 原包 SHA-256 匹配。归档实测文件和说话者目录数与官网口径有差异，台账保留差异。 |
| Deeply Nonverbal Vocalization | `/data/share/datasets/deeply-nonverbal-vocalization/releases/openslr99-20261120` | 1 个 TGZ，43.75 MiB | 共享入口下的压缩包指向 `/data/share_cold/public/rmp/library-20261130/Deeply-Nonverbal-Vocalization/openslr99/`。两台机器读回 SHA-256 一致，飞书确认保存后清退 NFS 上的过渡副本。 |

五套载荷共 358,238,652,490 字节，约 333.64 GiB。四套 NFS 内移动保留目录及样本 inode；五处旧入口均保留兼容链接。47、101 分别以普通账号打开新旧入口的样本。资料卡和摘要放在各版本目录的 `RMP-DATASET-CARD.md` 与 `RMP-DATASET-MANIFEST.json`。

另对 COUGHVID、Children-Heart-Sound、CirCor-DigiScope、UGAkan-ImpairedSpeech、Spanish-Phonological、VOICED 和 PhysioNet-CinC-2016 的 9 个历史交接包逐包比较源和正式库的 SHA-256、访问权限和文件身份。两台服务器普通账号均能经旧路径读取正式文件后，移除已核验的重复副本，清退 2,545,115,136 字节的分配空间。飞书相应条目沿用已登记的正式库路径。

## 已有 OSS 分块的正式索引

| 数据范围 | 共享位置 | 逻辑归档 |
| --- | --- | --- |
| SUBESCO | `/data/share/datasets/subesco/releases/zenodo-4526477` | 1 个 ZIP，7,000 段已解码音频 |
| EmoV-DB 英语子集 | `/data/share/datasets/emov-db/releases/openslr115-en-20261120` | 18 个 TAR.GZ，6,893 段已解码音频 |
| NonSpeech7k 训练与测试 | `/data/share/datasets/nonspeech7k/releases/train-test-20261120` | 2 个 ZIP，7,014 段已解码音频 |
| LibriTTS 原始开发集 | `/data/share/datasets/libritts/releases/dev-original-20261120` | dev-clean、dev-other 两个 TAR.GZ，10,349 段已解码音频 |

23 件原始归档、约 7.30 GiB 的实体此前已在 OSS。此次建立共享盘索引和资料卡，用既有分块及完整归档摘要提供还原依据。两台服务器普通账号均读回索引及对应对象。各版本的 `oss-index/` 按逻辑归档名称组织，使用前可按索引偏移量组装并核对完整归档 SHA-256。

## 台账验收

保留原「数量说明」的字段标识，将显示名称改为「数据量」。其左侧新增「数据库说明」。对当时 73 条记录逐行核对两列内容，其他字段值全部一致；后续每批补登记时同时填说明、数量、许可和实际入口。重新加载网页后核对 80 条记录、18 个字段，说明和数量无空白，9 条入库记录各存在一次且路径正确。

接收区中部分任务缓存、训练特征、评测结果及冷盘分块控制器仍供项目使用。保留 AMI SDM 的不完整分片和未验收的下载断点。受限的 DAIC-WOZ、UASpeech、E-DAIC 等仍使用原登记的授权范围，其交接副本需逐套核定可访问人员后处理。项目产物与待验收件的分类建议沿用容量评估。

## 模型配置与实测

统一模型根为 `/data/share/models`。复用的 Qwen3-ASR、Qwen3-ForcedAligner、Qwen3-8B 保有既有入口。固定上游修订的新版本目录使用 `releases/<revision>/`。每个已交付版本附有 `RMP-MODEL-CARD.md` 和 `RMP-MODEL-MANIFEST.json`，记录加载方法、输入输出、使用条件、文件和已核对摘要。

| 模型 | `/data/share/models` 下的相对路径 | 校验清单大小 | 本地验证 |
| --- | --- | ---: | --- |
| Qwen2.5-Omni-7B | `Qwen2.5-Omni-7B/releases/ae9e1690543f` | 20.842 GiB | 101 的第 7 号 GPU 从 16 kHz 合成波形离线生成 1 个 token。使用 Transformers 4.52.3 和 SDPA，语音输出关闭。 |
| WavLM Large | `wavlm-large/releases/c1423ed94bb0` | 1.175 GiB | 101 的 CPU 离线输出 1×24×1024，数值均有限。使用 Transformers 5.2.0。 |
| BEATs Iter3+ AS2M | `beats/releases/iter3-plus-as2m` | 0.337 GiB | 101 的 CPU 离线输出 1×48×768，严格加载检查点且数值均有限。官方 OneDrive 当时不可达，权重与多个公开归档的摘要一致。 |
| 微软 CLAP 2023 | `msclap/releases/c47d441165da` | 0.643 GiB | 101 的 CPU 离线文本和音频特征均为 1×1024。已提供测试过的离线加载器，使用 Transformers 4.52.3 和 NumPy 1.26.4。 |
| PE-A-Frame Base | `pe-a-frame-base/releases/0a320953632f` | 2.092 GiB | 101 的 CPU 从 48 kHz 合成波形离线输出 1×25×1024，数值均有限。使用 Transformers 5.2.0。 |
| Qwen3-ASR-1.7B | `Qwen3-ASR-1.7B` | 4.376 GiB | 双机文件和权重索引验收通过。运行入口使用独立环境中的 qwen-asr 0.0.6 及其依赖。 |
| Qwen3-ForcedAligner-0.6B | `Qwen3-ForcedAligner-0.6B` | 1.709 GiB | 双机文件验收通过。运行入口使用独立环境中的 qwen-asr 0.0.6 及其依赖。 |
| emotion2vec+ Large | `emotion2vec_plus_large/releases/6c303ba987b8` | 1.815 GiB | 101 的 CPU 离线加载的权重键全部匹配，从合成波形输出 1024 维句级特征。使用 FunASR 1.4.16。 |
| Qwen3-8B | `Qwen3-8B` | 15.256 GiB | 101 的第 7 号 GPU 完成离线前向及 1 个 token 的生成。使用 Transformers 5.2.0。 |
| Qwen3-Omni-30B-A3B-Captioner | `Qwen3-Omni-30B-A3B-Captioner/releases/a2bd106cbf52` | 59.090 GiB | 101 的第 7 号 GPU 从合成音频离线生成 1 个 token。使用 Transformers 5.2.0、Pillow 11.1.0、torchvision 0.23.0+cu128 和 SDPA。 |
| pyannote Community-1 | `speaker-diarization-community-1/releases/3533c8cf8e36` | 0.031 GiB | 双机文件验收通过。运行入口使用 Python 3.11 或更新版本和 pyannote.audio 4.1.1。 |
| MOSS-Transcribe-Diarize | `MOSS-Transcribe-Diarize/releases/10304d926740` | 1.707 GiB | 双机文件验收通过。项目推理依赖独立 Python 3.12 环境及发布方的 MOSS 工具包。 |

共享盘上的统一使用说明为 `/data/share/models/RMP-AUDIO-MODELS.md`，程序可读取同目录的 `RMP-AUDIO-MODELS.json`。两台主机的普通账号分别读取 12 张卡、12 份清单、每个清单中的文件及分片索引。清单合计 117,116,749,198 字节，约 109.07 GiB。9 个新入库版本占约 87.73 GiB，另有少量加载器和配置。复用的 3 套模型按已校验权重口径计量。

BEATs 权重用 Microsoft 命名的 AS2M 预训练版。官方 OneDrive 下载当时不可达，使用公开归档的同名检查点，多个公开镜像列出的 SHA-256 相同，收到的权重重新计算摘要并验证。加载代码固定为 Microsoft UniLM 的 `31c5b904ca1bf2afb4c234a6675c683a4e5fc7cd`。pyannote 使用发布方在 ModelScope 上提供的同版文件，权重与 Hugging Face 清单的摘要匹配。[微软发布说明](https://github.com/microsoft/unilm/blob/master/beats/README.md) · [实际 BEATs 下载来源](https://huggingface.co/datasets/Bencr/beats-checkpoints/blob/main/BEATs_iter3_plus_AS2M.pt) · [pyannote 发布方的 ModelScope 页面](https://www.modelscope.cn/models/pyannote/speaker-diarization-community-1)

CLAP 2023 的离线加载器位于 `/data/share/models/msclap/runtime/c47d441165da`。加载器从微软 CLAP 检查点读取其中的 GPT-2 参数，逐项断言网络参数均已载入，使用固定版本的 tokenizer 和配置。运行环境及复现命令保存在该目录的 `README.md`，包、配置和脚本摘要见 `RMP-RUNTIME-MANIFEST.json`。

首次验收中，8 个模型在 101 的 Python 3.10、PyTorch 2.8.0+cu128 环境做了短运行检查，输入为合成波形或最短文本。在现有环境中分别试用了 Transformers 4.52.3 与 5.2.0。Captioner 首次加载处理器时发现缺少 Pillow，复核时从同机已有环境临时引入 Pillow 11.1.0 和 torchvision 0.23.0+cu128，随后完成音频到文本的离线生成。另外 4 个模型先完成文件级验收，端到端结果见后续记录。

## 整理后的容量

| 存储 | 20:06–20:07 可用 | `df` 显示占用率 |
| --- | ---: | ---: |
| 47 系统盘 | 557.17 GiB | 41% |
| 47 本地 `/data` | 8.95 GiB | 100% |
| 101 系统盘 | 99.37 GiB | 90% |
| 101 本地 `/data` | 10.21 GiB | 100% |
| 两机共用 `/data/share` | 713.07 GiB | 96% |

共享卷内部的移动主要改变目录与归属，实际释放空间来自已验收的重复归档清退和切换到 OSS 冷盘的 Deeply 归档。OSS 的对象存储挂载报告虚拟容量，记录以实际写入及读回验证为依据。

## 四个语音模型的端到端补验

20:17–20:20 在 101 和 47 逐个运行 Qwen3-ASR、Qwen3-ForcedAligner、pyannote Community-1 与 MOSS。统一运行目录为 `/data/share/models/runtime/audio-e2e-20261130`。三个隔离环境均使用 Python 3.12.12 和 PyTorch 2.8.0 CPU 版，Qwen 两个模型共用 `qwen-asr 0.0.6` 与 `Transformers 4.57.6`。pyannote 使用 `pyannote.audio 4.1.1`、`torchcodec 0.7.0` 及 PyAV 15.1.0 自带的 FFmpeg 7。MOSS 使用官方源码修订 `79c675f0670cc2f824bcbcdd98263704f40f1f7e` 和 `Transformers 5.6.0`。

| 模型 | 101 加载 / 推理 | 47 加载 / 推理 | 各主机的实测结果 |
| --- | ---: | ---: | --- |
| Qwen3-ASR-1.7B | 9.289 / 6.497 秒 | 12.960 / 6.882 秒 | 8.115 秒，自动识别为英语，归一化后 0/18 词错误。 |
| Qwen3-ForcedAligner-0.6B | 7.470 / 1.393 秒 | 9.720 / 1.383 秒 | 8.115 秒，18 个时间区间，首词 The 为 0.16–0.16 秒，末词 rain 为 6.88–7.20 秒。 |
| pyannote Community-1 | 5.508 / 2.362 秒 | 4.993 / 2.424 秒 | 21.925 秒，未传入人数，识别两位说话人，产生 6 段普通及 6 段互斥分段。 |
| MOSS-Transcribe-Diarize | 10.086 / 15.427 秒 | 7.454 / 16.312 秒 | 21.925 秒，5 段带时间戳的转写，识别两位说话人，归一化后 0/53 词错误。 |

两份输入均为 16 kHz 单声道合成英语语音。双人样本按 A、B、A 拼接，参考文本、起止点和文件摘要在 `fixtures/reference.json`。测试核对了语音识别的归一化词错误率、对齐词与时间顺序、自动说话人数和轮次标签。加载耗时包含模块导入，推理耗时来自单次处理，两者分别记录。47 使用普通账号复跑四项；pyannote 补齐 FFmpeg 后在两台机器直接读取原始 WAV 复跑，未指定说话人数。pyannote 仍会对个别很短的内部片段发出标准差计算警告，返回的分段时间通过了有限性与边界检查。

运行目录的 `README.md` 列出逐项复现命令。`results/` 保存两台主机的推理 JSON 和核对摘要。`locks/` 保存依赖锁定版本。四张模型卡及共享模型索引已补入命令、实际输出和文件级结果入口。[Qwen3-ASR 官方说明](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) · [ForcedAligner 官方说明](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) · [pyannote 官方说明](https://huggingface.co/pyannote/speaker-diarization-community-1) · [MOSS 使用的源码版本](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize/tree/79c675f0670cc2f824bcbcdd98263704f40f1f7e)
