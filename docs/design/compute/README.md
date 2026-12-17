# 服务器资源模块设计

成员用服务器资源页回答两个问题：现在可以在哪张卡上启动实验，过去一周或一个月哪些账号占用过资源。前一个问题读节点最近一次有效快照，后一个问题读带有采样覆盖信息的历史报告。资源使用人按服务器登录名展示。[打开服务器资源](https://rmp.wuwangwo.top/#servers)

## 研究任务的资源检查

依照[基础设施总设计](../sounex-platform.md)，单纯查询资料无需采集用户目录或申请 GPU。任务进入已授权执行阶段后，Agent 才核对节点、设备、采样时间、显存、输出空间和恢复入口。读取失败或过期的快照不能证明设备空闲。训练日志与 MLflow 从项目入口记录，资源监视只提供独立的运行观测。

## 从机器读数到页面

| 环节 | 输入与输出 | AI 应保留的信息 |
| --- | --- | --- |
| 节点采集 | 中央采集器按配置通过只读 SSH 调用节点探针，采集 CPU、内存、GPU、计算进程和指定挂载点。各节点本轮状态写入数据服务目录下的 `data/server-resources.json`。 | 节点 ID、采集状态、各指标的单位和采样时间。同一次采集中，CPU 可读而 GPU 可能读取失败。 |
| 当前快照 | 门户读取快照，对外提供 `GET /api/platform/servers`。页面在可见时约每分钟刷新，也可手动刷新。 | 刷新读取中央已有的快照。顶部 `generated_at` 是整份快照的生成时间，回答具体节点时使用节点自己的时间。 |
| 周报、月报 | 历史采样器每五分钟检查一次中央快照，将合格的观测按节点和时间槽写入 `compute-history.sqlite3`，再按周期聚合。 | 报告带周期起点、期望时段、观测时段、指标样本数及进程清单覆盖。短期曲线由页面浏览期间取得的新快照绘制，遇到缺测会断开。 |

`servers[].id` 是节点关联键。`attempted_at` 是最近采集尝试，`observed_at` 与公开的 `last_success_at` 指向最近一次成功取得读数的时间。`age_seconds` 与 `stale` 可用于判断该数值能否代表当前状态。节点维护者负责探针、连接和时钟，门户维护者负责快照、历史采样及展示。[节点探针](../../../research-data-center-next/tools/server_resource_probe.py) · [中央采集](../../../research-data-center-next/tools/collect_server_resources.py) · [快照字段](../../../research-data-center-next/platform_data.py)

## 当前占用怎样关联、怎样读

1. **选节点。** 当前账号汇总只采纳状态为 `online` 或 `partial`、`stale=false` 且具有成功采样时间的节点。`partial` 时逐项核实所问指标。默认成功读数超过五分钟即标为过期。`unreachable` 时可以展示上次成功值和时间，但应从当前总数中排除。`not_configured` 表示当前配置未提供可用观测。
2. **选设备。** 按节点 ID 和 `gpus[].uuid` 认卡，缺 UUID 时退回该节点的 `index`。读取 `utilization_percent`、`memory_used_bytes`、`memory_total_bytes`，可用后两项的差计算剩余显存。利用率低时仍可能有进程持有显存。CPU 使用率、逻辑核数、系统负载和内存另按节点读取。同一共享盘在多台机器上各有一行，估算总容量时只计算一次。对象存储挂载没有可比的本地磁盘容量。
3. **找账号和任务。** 展开 `gpus[].processes[]` 的 `user`、`pid`、任务简称及 `used_memory_bytes`。实时视图将相同的登录名跨节点归集，纯数字 UID 和未识别账号按节点分别列出。进程按「节点 ID、PID」去重，设备按「节点 ID、GPU 身份」去重。同一节点同一 PID 用两张卡，算一个进程、两张卡。同一个 PID 数值出现在两台机器，则算两个进程。
4. **交代可见范围。** `processes=null` 表示清单未读到。`[]` 需要结合 `processes_omitted` 检查，只有已读且省略数为零才支持“本次未观测到计算进程”。部分进程显存未知时，汇总以“≥”标出已知下限。当利用率不低于 90%、显存为零，且没有已观测或明确省略的计算进程时，门户标为“状态未知”，保留实测读数供复查。卡级利用率描述整张卡，无法仅依此值分摊给同卡账号。平台登录人、飞书姓名和项目负责人均不能替代这次观测到的服务器登录名。[实时账号汇总](../../../research-data-center-next/static/gpu-accounts.js)

## 历史报告的计算口径

自然周从周一开始，自然月从每月一日开始，按北京时间划分。AI 可用 `GET /api/platform/compute-reports` 先查已有周期，再用 `?kind=week&start=2026-11-09` 这类参数查该周期的报告。在 MCP 中，当前值用 `compute_resources(view="snapshot")`，报告列表用 `compute_resources(view="reports")`，指定报告再传 `kind`、`start`。页面也提供当期 JSON 下载。

| 字段 | 如何解释 |
| --- | --- |
| `expected_slots`、节点的 `observed_slots`、`status` | 期望槽数按实际开始跟踪的时间及本次统计截止点计算。已观测槽包含采集器确定节点失联的那些槽。失联计入状态，但不提供 CPU 或 GPU 的有效值。周期已经结束不等于每个槽都采到了。 |
| `gpu.samples`、`gpu.mean`、`gpu_active_percent` | 每张卡每槽的一次有效利用率各算一个样本。均值只用有效样本，活跃占比的分子是利用率达到 10% 的有效卡样本数。缺测留空，实际读到的 0% 才参与平均。 |
| 节点的 `accounts[]` | `active_slots` 是出现该账号的时段数，`gpu_samples` 是该账号累计占用卡次。`peak_gpus`、`peak_processes` 和 `peak_vram_bytes` 分别为本节点同一采样时刻的对应峰值。连续两次看到两张卡、一张卡，共三卡次，峰值两张。以节点和登录名关联历史记录，跨节点峰值需有同时刻的原始依据。 |
| `account_coverage` | `observed_card_samples` 是取得进程清单的卡次；其中 `complete_card_samples` 明确完整，`partial_card_samples` 明确有遗漏，`unknown_card_samples` 未知完整性。`total_card_samples` 还包括未取得清单的设备卡次。旧样本的遗漏计数未知，不能据部分缺失数为零推定完整。 |

历史入库的新鲜度窗口为 150 秒，区别于页面五分钟的过期提示。采样器校验整份快照及节点尝试时间，同一次采集重放或同节点同槽重复会被去重。失联只写状态，保留的上次成功值不会再次计入均值或账号用量。[历史采样与聚合](../../../research-data-center-next/compute_history.py)

### 按账号汇总的周月报合同

报告新增 `account_summary`，保留旧 `servers[].accounts`。每月选择 `kind=month&start=YYYY-MM-01`；自然周使用相同汇总结构。按登录名归集，数字 UID 的 `identity_key` 包含服务器，不映射飞书姓名或项目负责人。

| 字段 | 含义与边界 |
| --- | --- |
| `group_by`、`identity_note`、`estimation_note` | 分组方式为 `unix_login`，并附账号身份和占用估算口径。 |
| `coverage` | `expected_server_slots`、`observed_server_slots` 为各服务器槽数之和；卡次覆盖采用上表的五个字段。失联槽可被观测到，但不代表取得了进程数据。 |
| `accounts[]` | 每行含 `user`、`identity_key`、`server_ids`。具名登录的键为 `login:<user>`，数字 UID 为 `uid:<server>:<uid>`。 |
| `active_server_slots`、`gpu_samples` | 账号出现的服务器槽数与用卡次数；同槽跨两台服务器分别计入服务器槽。 |
| `peak_gpus`、`peak_processes`、`peak_vram_bytes` | 同一采样槽的跨机并发峰值。`peak_vram_is_lower_bound=true` 表示仅有已知显存下界。 |
| `estimated_gpu_hours`、`paired_intervals` | 仅相邻五分钟槽、实际尝试间隔在 `(0,450]` 秒内，且两端同账号同卡 UUID 均出现时估算。后者是纳入的服务器区间数；单区间多卡仍计一个区间。单点、缺口、未知 UUID 或换卡不补时长，无有效区间时为 `null`。 |
| `estimated_vram_gib_hours`、`vram_paired_intervals` | 两端相关卡的进程清单、进程显存均完整时，以两端显存均值积分。旧记录没有完整性字段时不推定完整，无合格区间时为 `null`。 |
| `servers[]`、`days[]` | 同一账号的逐机和逐日明细，复用统计字段，分别增加 `server_id` 或北京时间 `date`。跨日、跨月区间按所属日期切分。 |
| `cpu_status`、`memory_status` | 均为 `not_collected`；当前仅有整机 CPU 和主机内存读数，不按账号猜测归属。 |

GPU 小时描述采样区间的占用估算，不是精确作业运行时长。共享一张卡的账号分别计占用，因此用户小时不能相加当作物理设备独占时长，也不能用整卡利用率分摊。历史重建先备份 SQLite，只重算原始采样仍完整保留的周期，原始采样不变；旧未知状态保持未知。[维护与重建命令](../../../research-data-center-next/docs/portal-history.md#算力历史与报表)

## 用一组已知读数核对报告

仓库的历史采样测试构造了四个五分钟时段。第一槽的一张卡读到 25%，同一次采集随后又被读取。第二槽记录失联，第三槽缺采样，第四槽读到 0%。由此可核出四个期望槽、三个已观测槽和两个有效 GPU 读数。重复读取不增加槽数。GPU 均值为 12.5%，活跃占比为 50%。同期另一台完全缺读数的机器，均值为空。这组数用于验证计算规则。

使用真实报告时，先指出节点与具体周期，再列出观测槽、有效卡样本、账号清单覆盖，最后报告指标。若用户问的是“谁现在用卡”，回到有时间戳的实时进程清单核对。[周期与缺测测试](../../../research-data-center-next/tests/test_compute_history.py) · [账号视图测试](../../../research-data-center-next/tests/test_gpu_accounts.js)

## 核对磁盘容量时先找挂载点

按节点的 `disks[].mount` 找到作业实际写入的挂载点。节点本地盘分别计算，同一共享盘在多台节点出现时只取一份有效读数。对象存储项若带 `capacity_note=object_storage_capacity_not_applicable`，就说明该接口无法给出可比的本地容量。节点的剩余空间和某个项目目录的文件总量分别取自挂载快照和目录盘点。引用目录盘点要说明扫描时间、涉及目录、未遍历部分与读取错误。例如仓库的 12 月 2 日盘点在 101 节点记录了尚未遍历的目录，判断当天能否开跑仍需重查当前挂载的可用空间。[带日期和覆盖范围的磁盘盘点原始统计](evidence/2026-12-02-storage.json)

## 存储文件树

打开[文件夹与空间占用](https://rmp.wuwangwo.top/?storage=1#servers)，从已登记入口向下查看三层文件夹。第 3 层只显示容量。总量包含直属文件和更深层的内容。受限目录可计入上级，但不能展开。项目卡通过项目 ID 关联登记入口。

101 每天北京时间 02:00 在队列空闲时发起统计。两台机器各自负责本地盘，共享盘和冷盘由 101 统计一次。独立的只读管理员服务只对本机核准的入口递归读取元数据。普通账号按原权限列出目录并发布三层快照，不保存文件名或更深层的目录名。失败时保留上一份快照，重试从登记入口开始。详见[统计口径、接口与维护](../../../research-data-center-next/docs/storage-tree.md)。
