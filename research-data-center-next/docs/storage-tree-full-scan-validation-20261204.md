# 存储文件树完整扫描验证记录

验证日期：2026 年 12 月 4 日，北京时间。本记录对应取消截断后的版本；同目录 `storage-tree-validation-20261204.md` 保留的是首次上线的历史结果。

当日后续已启用每天 02:00 的夜间扫描，见[更新日志](../../docs/更新日志_20261204.md)。本页运维段落记录的是每日调度启用前的验收状态，当前操作以 [storage-tree.md](storage-tree.md) 为准。

## 使用变化

入口为[服务器资源 → 存储文件树](https://rmp.wuwangwo.top/?storage=1#servers)。点击“完整扫描此目录”后，后台会一直处理到登记范围内没有待展开目录，不再扫描到 20,000 条或 40 秒就停止。

大目录分批保存检查点，约每 45 秒在一个目录枚举完成后让其他任务运行，再自动续扫；无需手动重复点击。进程重启后保留同一任务编号和已提交检查点中的完整目录。任务未完成时页面保留旧结果，并显示已记录条目和等待续扫状态；遍历、汇总和索引完成后才切换到新快照。

权限不足、路径失效及不跟随的软链接单独列明，不能算成成功扫描。扫描范围仍是登记的 121 个入口，包括共享 datasets、models 和团队项目；不是整台机器的 `/`。入口存在嵌套，不能把所有容量或文件数直接相加。

## 部署版本

| 项目 | 当前版本或位置 |
| --- | --- |
| 本地开发分支 | `codex/server-storage-tree-20261203` |
| 101 部署分支 | `deploy/server-storage-tree-20261203`，独立检出 `/data/rmp/research-infra-storage-tree-20261203` |
| 门户后端 | `d580e4f`，`/opt/research-data-center/releases/storage-full-d580e4f` |
| 采集器 | `c1e978d`；包含完整扫描、轮转续扫、中断恢复和批量检查点 |
| 前端脚本 | `385885d` |
| 采集服务配置 | `b303b5b`；最多一个 CPU 核心、1 GiB 内存（包含索引页缓存）、低优先级与空闲 I/O |
| 47 采集器目录 | `/data/rmp/storage-tree-worker-d580e4f`，目录名保留首次部署版本，实际代码版本以 `full-deployed-version.json` 为准 |
| 本机扫描检查点 | `/var/lib/research-storage-tree/work`，各节点本地磁盘 |
| 已发布索引、任务和日志 | `/data/share/public/rmp/.storage-tree`，私有共享目录 |
| 101 部署清单 | `/data/rmp/.storage-tree-deploy-20261203/full-deployed-version.json` |
| 升级前备份 | `/data/rmp/.storage-tree-deploy-20261203/full-20261204` |

没有推送 GitHub 或合并 main。门户仍使用原服务端口和飞书鉴权，没有增加公网端口。采集器只读取文件元数据，不运行模型或读取大文件内容，原始数据和权限未改动。活跃 SQLite 在本机写入，完成后发布不可变索引到共享盘，网页分页读取。

## 本轮最终扫描结果

验收时间：2026-12-04 13:15:46（北京时间）。121 个入口均已处理，运行中和等待中的任务均为 0。

| 节点 | 登记入口 | 无读取异常的完整结果 | 遍历结束但有读取异常 | 路径不存在 | 软链接入口 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 101 | 85 | 82 | 2 | 0 | 1 |
| 47 | 36 | 30 | 0 | 6 | 0 |

已发布索引逐一核验：待展开目录为 0，索引记录数与任务结果一致，快照任务编号与本轮任务一致。读取异常不会计入“无异常完成”。

| 重点入口 | 已记录条目（不含根目录） | 文件 | 目录（含根目录） | 软链接 | 读取异常 | 已知实际占用 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `/data/share/datasets` | 2,392,422 | 1,405,851 | 811,637 | 174,935 | 24 | 4,291.1 GiB |
| `/data/share/models` | 178,077 | 162,407 | 14,429 | 1,242 | 4 | 160.1 GiB |

软链接只记录入口和目标，不沿链接重复遍历。上表容量只含可读取范围；存在异常时，不代表目录真实总容量。

### 需要负责人核对的路径

- `/data/share/datasets/TORGO`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UltraSuite-UPX/.rmp-ux-stage-2tp22l8o`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/CirCor-DigiScope/.rmp-publish-f94e932f75174ba791909e9f7a01462f`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Indian-Stroke-Speech/.rmp-publish-23a694f79016440ea24104183603e03d`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Coswara/.coswara-cutover-deb3b67ef7c14a528eca65421010f1e2`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UltraSuite-Cleft/.rmp-ux-stage-n54hhk0p`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UGAkan-ImpairedSpeech/.rmp-publish-b022bddb900049a480ba90404a478058`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Saarbruecken-Voice/.rmp-publish-0b8dca0fd8034e8e834fb37947e36e9b`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/adbench/audits`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/adbench/runs`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/adbench/clean`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/PhysioNet-CinC-2016/.rmp-publish-31d4675d1c8447cd94250cf206ebf198`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/VOICED/.rmp-publish-839608089354495ebc0942c8691fea63`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UltraSuite-UXSSD/.rmp-ux-stage-lu60kt2e`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Spanish-Phonological/.rmp-publish-a4f3d40604924152b9ad2dc57b308f6b`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/COUGHVID/.rmp-publish-3bcff83e32b84dc686ebc0be824af613`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Children-Heart-Sound/.rmp-publish-5cda1388d15e4dd19fc9241ec0e0bb79`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UltraSuite-UX2020/.rmp-ux-stage-hfk1u_i5`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/UK-COVID/openAccessv1.1/.rmp-publish-c93c45f709eb41179b8069216ed5036a`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/Czech-Laryngectomy/noncommercial-originals/.rmp-publish-2524dd5193e7486d823c33a061459df0`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/RAVDESS-Speech/noncommercial-originals/.rmp-publish-fe4ac408b75a445fb291ce0861eb9922`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/HFrEF-ECG-PCG/publisher-originals/.rmp-publish-c2583e21087e4bfb9357ba281fc44e93`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/BMD-HS/noncommercial-originals/.rmp-publish-0cea0e97a3f74a2d882dff2dc1780d83`：无法读取，未计入可读内容的完整容量。
- `/data/share/datasets/adbench/1.6.1/adbench/__pycache__`：无法读取，未计入可读内容的完整容量。
- `/data/share/models/Qwen3-8B-GGUF`：无法读取，未计入可读内容的完整容量。
- `/data/share/models/.rmp-deploy-20261130`：无法读取，未计入可读内容的完整容量。
- `/data/share/models/unconfirmed`：无法读取，未计入可读内容的完整容量。
- `/data/share/models/managed/text-encoder-comparison-20261030/multilingual-e5-base`：无法读取，未计入可读内容的完整容量。

上述 28 个目录已用同一 rmp 账号逐一复查，均返回权限拒绝（PermissionError，errno 13）。其中包括受限的数据目录和管理员发布暂存目录；没有修改它们的权限，也没有将这些缺口算成扫描成功。

47 节点另有 6 个旧登记项目路径已不存在，保留异常状态，没有创建替代目录或修改登记掩盖问题。

`/data/share/public/yanzicheng/MOSS` 是软链接，其实际目标 `/data/share/public/yanzicheng/releases/MOSS-20261124-single-denoise` 已单独登记并完成扫描，因此没有漏掉该项目实际目录。

完整验收清单和异常明细保存在私有 `/data/share/public/rmp/.storage-tree/events/full-scan-validation-20261204.json`，普通网页不公开扫描日志。

## 验证

- 最终门户测试共 320 项：218 项通过，102 项因运行平台或环境条件跳过。存储扫描专项测试 20 项在本地和 101 Linux 均通过；47 Linux 完整扫描基础测试 8 项通过。
- 原团队进度的存储扫描和资源关联测试 7 项通过，现有概要采集接口保留。
- 验证超过 20,000 个文件完整遍历、全部结果分页、已完成目录不重复遍历、中途停止后的目录重试、轮转时保留同一任务、旧运行状态恢复为等待、路径变更、读取失败继续处理，以及稀疏文件和硬链接计量。
- 浏览器检查 1440 像素桌面与 390 像素移动视口，完整扫描任务、目录展开和视图切换可用，无 JavaScript 异常或整页横向溢出。主题与底色沿用现有网站。
- 实际 47 项目索引中的一个目录有 42,879 个直接条目，前两页各读取 100 条，接口响应分别约 0.13 秒和 0.06 秒。页面没有一次载入全部条目。
- 通过 SSH 转发检查生产同一门户：健康、服务器快照、资源库、文档和团队项目卡接口均返回 200；门户、团队进度、MCP 服务保持运行。公网未登录请求仍跳转飞书。
- 生产采集器重启后，datasets 保留原任务编号和超过 100 万条已记录进度；其他目录继续运行。轮转周期不截断扫描任务。
- 批量提交的进程中断测试验证了父子目录未提交记录的一同恢复。101 隔离测试中，扫描 1,000 个空目录从约 1.94 秒降到 0.11 秒，SQLite 提交次数由 2,012 次降到 12 次。这是测试目录的结果，不代表真实共享盘提速比例。

## 运维说明

`research-storage-tree@101.timer` 与 `research-storage-tree@47.timer` 负责检查队列；长任务在 service 中持续运行。定时器不会自行启动下一轮全量扫描。下一轮全量扫描由负责人执行 `queue-all`，单目录刷新由页面发起，操作见 [storage-tree.md](storage-tree.md)。

回退时先停用本次采集器，恢复升级前保存的服务配置和门户静态入口，再重启门户；保留原始数据和已发布快照。`full-20261204` 备份恢复到之前的限额扫描版本，首次上线验证记录里的回退脚本则恢复到存储文件树上线之前，二者用途不同。本次没有执行回退。
