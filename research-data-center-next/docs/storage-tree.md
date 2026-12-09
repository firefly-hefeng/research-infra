# 服务器存储文件树

入口：**服务器资源 → 存储文件树**，或 `/?storage=1#servers`。页面沿用现有主题，选择登记目录后逐层查看实际占用、文件大小、修改时间、数字 UID 和扫描状态；名称筛选只搜索当前层。

## 完整扫描

点击**完整扫描此目录**后，对应服务器自动遍历整个登记范围。**不再因达到 20,000 条或运行 40 秒而结束任务。** 旧限制仅用于兼容原概要采集模式。

1. 页面只读取已发布结果，后台负责扫盘，每十秒显示整体队列进展。
2. 元数据分批写入本机 SQLite，每一千条记录、一千个完成目录或约五秒提交检查点；不把几百万个文件同时放进内存，也不为每个空文件夹反复强制落盘。
3. 中断后恢复最近已提交的检查点，重新处理未提交的少量记录和未完成目录；已保存的完整目录不重扫。采集器重新取得节点锁后，把旧的运行中任务恢复为等待续扫，保留原任务编号和进度。恢复检查点时，只替换本功能的临时记录，不修改原文件。
4. 遍历结束后汇总容量、建立索引，把不可变的只读 SQLite 快照发布到共享目录，再原子切换索引。页面每次只读取当前层的一页，固定 100 条。
5. 每节点串行处理队列，两节点可以分别工作；共享盘统一由 101 扫描。默认约 45 秒后在完整目录边界保存检查点并轮转，让其他根目录也能推进；这是自动续扫的调度周期，不是结束扫描的上限。全部目录处理完才发布最终结果。页面显示已记录条目数、待展开目录数和遍历/汇总/索引/发布阶段，不虚构总文件数或百分比。

权限不足、消失或被替换的路径、跨挂载边界会明确记录，其余目录继续遍历。**只有无读取异常且没有待处理目录才标为完成**；遇到异常显示“有读取异常”。扫描失败仍保留上一份可用快照，最新任务单独说明原因。

## 范围与容量口径

生产范围使用明确的成员白名单：101、47 的 `/data/users/<成员>`，由 101 扫描一次的 `/data/share/public/<成员>`，以及 `/data/share/datasets`、`/data/share/models`。2026-12-07 起旧 incoming 退出深扫，历史快照保留。Bench 通过独立的浅层资源索引管理，评测运行目录及受限明细不进入深扫。不登记 `/`、整个 `/data`、`/home`、系统服务、运维账号 rmp/root、备份管理区或快照区；这些目录不扫也不在文件树展示。成员目录内部的代码、依赖、checkpoint、缓存和备份仍完整计量。两台节点的本地成员目录分别统计，共享目录只登记一次。

旧版本把各项目及其子目录分别登记，现在按成员入口归并，项目 ID 仍从团队进度复用。旧项目扫描结果不等于整个成员目录的大小，不挪用为父目录总量；历史快照、检查点保留，退出范围的等待任务记为 cancelled。成员目录的完整扫描未完成时显示待扫描，不伪造容量。

扫描复用 `research_weekly.project_storage` 的逐级 O_NOFOLLOW 打开、inode 校验和元数据规则。普通文件、依赖、checkpoint、缓存均参与遍历；不读取文件内容，不运行模型，也不做大文件全量 SHA-256。软链接记录目标而不继续跟随，跨挂载目录需单独登记。

目前复用的是团队进度的目录登记、旧概要与采集代码；两个模块尚未共用完整索引，仍有重复遍历。网页浏览读取已发布索引，中断续扫复用本轮检查点；新的每日扫描仍完整遍历登记范围，不是按文件变化增量扫描。

实际占用为 `st_blocks × 512`，文件大小为 `st_size`。遍历后按本次范围内设备号和 inode 去重硬链接，同时保留各文件入口的原始大小。稀疏文件的文件大小可能大于实际占用。mtime_ns 是修改时间，observed_at 是扫描时间，超过 24 小时提示过期；扫描期间文件系统可能变化，不承诺原子时刻的一致性。

未遍历目录的内容大小为 null，不能显示成 0 B。存在读取异常时，已知容量只包含可读部分。子目录单独重扫保留自己的时间；父目录汇总保留父扫描时间，重扫父目录后旧子目录覆盖失效。旧团队概要最多保存五个一级目录，完整扫描结束后替换该范围的概要。

## 接口

| 接口 | 用途 |
| --- | --- |
| `GET /api/platform/storage` | 目录入口、节点状态和整体任务进度。 |
| `GET /api/platform/storage?root=ID&relative=&page=1&sort=size&q=` | 当前层分页，sort 支持 size/name/modified；不触发扫描。 |
| `POST /api/platform/storage/scan` | JSON 为 `{"root":"ID","relative":"已知相对目录"}`，带 `X-Storage-Request: scan` 和 application/json，返回 202 及任务状态。 |

客户端不能指定任意主机、绝对路径或命令。接口继承门户鉴权，线上仍由飞书保护；扫描请求另检查同源及请求头。同目录已有排队/执行任务时合并。现有 MCP 十个只读工具保持原合同。

## 模块和状态

| 位置 | 职责 |
| --- | --- |
| `storage_tree.py` | 登记、旧概要兼容、队列和 API 查询路由。 |
| `storage_tree_full.py` | 完整遍历、本机 SQLite 检查点、汇总、不可变发布、分页读取。 |
| `tools/storage_tree_worker.py` | 执行本节点任务、恢复检查点、维护心跳和进度。 |
| `/var/lib/research-storage-tree/work` | 各节点本机的活跃 SQLite；不可放 NFS。发布成功后清理该任务自己创建的临时索引。 |
| `/data/share/public/rmp/.storage-tree` | 私有共享状态：settings 登记、jobs 最近请求、workers 心跳、heads 快照指针、snapshots 不可变索引及旧快照、events 分节点审计日志。 |

状态仅 rmp 可访问，日志不向普通成员展示。新快照使用独立版本名，网页从不打开正在写入的数据库。历史发布快照保留，另按团队规则归档。

## Linux 配置和任务启动

两个节点分别在 `/etc/research-storage-tree.env` 配置 `RCA_STORAGE_CODE=/path/to/trusted/research-infra-checkout`。门户使用 `--storage-state /data/share/public/rmp/.storage-tree` 或 RCA_STORAGE_STATE 环境变量。私有 settings.json 配置 `enabled: true`、`scan_mode: "full"`。

安装 `deploy/research-storage-tree@.service/.timer`，分别启用 @101、@47。StateDirectory 创建私有本机检查点目录；服务以低优先级和空闲 I/O 运行，最多使用一个 CPU 核心，内存上限为 1 GiB（包括索引文件的系统页缓存），不设置总运行时间上限。Python 不会把全部条目加载到内存；预留页缓存可以减少百万条索引反复读取磁盘。小内存节点可以降低上限，但扫描会更慢。这两个采集定时器在任务结束后约 15 秒检查队列，空队列不扫目录，保留手动请求和自动续扫能力。

**每日完整扫描由 101 上单独的 `research-storage-tree-daily.timer` 发起，北京时间每天 02:00 一次。** 101 统一向共享队列登记两个节点的根目录，再由各节点采集器处理；47 不安装第二份每日调度器。对应 service 使用 `queue-all --if-idle`，在队列锁内检查：任何节点仍有等待或执行中的任务时，整轮跳过并在 journal 留下 `skipped: queue_busy`，保留原任务和检查点，次日再尝试。

`OnCalendar=*-*-* 02:00:00 Asia/Shanghai` 明确时区，`Persistent=false` 避免机器白天恢复后立即补跑错过的夜间任务。启用 timer 不会现在执行一次全扫；首轮按下一个 02:00 运行。任务超过夜间窗口仍会续扫到结束，没有强制在早晨杀进程。若某节点长期离线导致队列不清空，管理员应排查原因，不能通过清空任务掩盖问题。

仅在 101 安装并启用每日调度：

```sh
sudo install -m 0644 research-data-center-next/deploy/research-storage-tree-daily.service /etc/systemd/system/
sudo install -m 0644 research-data-center-next/deploy/research-storage-tree-daily.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now research-storage-tree-daily.timer
systemctl list-timers --all research-storage-tree-daily.timer
# 查看最近一轮实际入队或跳过原因；停用每日调度不会停掉正在进行的扫描。
journalctl -u research-storage-tree-daily.service --no-pager -n 20
```

部署前须先更新 101 的 `tools/storage_tree_worker.py`，确认 `queue-all --help` 包含 `--if-idle`；原采集器与门户无需重启。停用每日调度用 `sudo systemctl disable --now research-storage-tree-daily.timer`，已有快照、手动入口和节点轮询仍保留。

```sh
# 导入已授权、保存在私有位置的项目卡快照。
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree import-projects --input /private/path/project-cards.json

# 负责人显式要求完整扫描所有登记根时使用，不扩展登记范围。
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree queue-all

# 单节点执行示例；--drain 连续处理本节点队列。
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree once --node 101 \
  --progress-code /path/to/research-infra/research-progress-next \
  --work-dir /var/lib/research-storage-tree/work --drain
```

新增项目可重新导入项目关联；采用成员白名单后，import-projects 仅更新项目 ID，不会恢复嵌套扫描入口。新增成员由维护者核对两节点真实目录后更新清册。扫描以原权限读取，不提升权限、不调用周报 Agent、不依赖模型密钥，不扩大原硬件监控 SSH key 的权限。

## 本地测试与恢复

```sh
uv run --python 3.12 python research-data-center-next/tools/storage_tree_demo.py --port 18771
# http://127.0.0.1:18771/?storage=1#servers
```

演示只写被 Git 忽略的 `.local-dev/storage-demo`，随演示进程退出而停止。测试涵盖超过旧 20,000 条限制、目录检查点恢复、中途终止重试、失效路径、稀疏文件/硬链接、异常目录继续处理、完整索引分页和旧结果保留。

升级前核对线上版本并保留原代码，只发布本功能文件。回退时停用节点采集器、恢复门户代码/静态入口及服务配置，保留原始数据和已发布快照。首次上线历史记录 storage-tree-validation-20261204.md 中的限额扫描描述旧版本，不代表本次完整扫描结果。

本轮两节点扫描的最终数量、无法读取的目录、测试与部署版本见 [完整扫描验收记录](storage-tree-full-scan-validation-20261204.md)。

## 更新成员白名单

清册 JSON 按节点列出成员，如 `{"101":["alice"],"47":["alice"]}`。先运行下列命令查看将保留和退出的入口：

```sh
python research-data-center-next/tools/storage_tree_worker.py --state /data/share/public/rmp/.storage-tree configure-scope --inventory /private/members.json
```

应用前保存 settings.json 和任务记录，停两节点采集器及队列定时器，再加 `--apply`。工具同时检查两节点采集锁；有采集器在运行时拒绝修改。之后恢复队列定时器，每日 02:00 的触发规则保持不变。旧快照不删除；配置不再包含的入口，网页和扫描 API 都不可使用。新成员目录按原权限扫描，权限缺口如实记录，不自动放开访问。

## 容量展示与浏览稳定性

磁盘容量直接读取 `/api/platform/servers` 的已有快照，与文件树的汇总时间分别展示。优先展示数据盘，系统盘与冷存储可展开查看。电池填充表示总容量减去可用空间的比例；新探针进一步区分 `used_bytes` 与 `reserved_bytes`，旧快照只标“占用”。对象存储不绘制虚假的无限容量。

只有 NFS 挂载的文件系统类型和来源摘要 `storage_id` 相同，才把两台机器的观测合并为同一张容量卡；旧快照没有该身份时保留各机观测，不相加。磁盘使用情况不能由若干项目目录之和推断。

文件与目录按实际占用全局倒序，大小排序不再把目录固定放在文件前。另可按文件逻辑大小倒序：硬链接入口显示原文件大小，但实际占盘汇总仍去重；稀疏文件的两种大小可能不同。不可读或跨挂载目录的内容大小未知，在两种大小排序中都放到最后，不拿目录自身的元数据块大小参与排名。SQLite 在分页前排序，每页 100 项；新一轮完整扫描建立按父目录和容量排序的索引，历史索引仍可只读查询，不为界面升级重扫原始文件。

页面只有一套轮询：可见时默认 30 秒，当前扫描任务排队或执行中为 4 秒；磁盘容量最多每 60 秒取一次。切换目录取消旧请求，晚到的结果不覆盖新目录。读取超过 12 秒显示超时；同目录已有结果保留并提示，切换后的新目录失败则显示失败状态，不冒充旧目录。切走页面或浏览器进入后台即暂停。

本轮未接入额外全盘扫描服务。若后续需要矩形树图，可评估 [gdu](https://github.com/dundee/gdu) 或 [webdiskstat](https://github.com/rwahyudi/webdiskstat) 的导出与展示方式，优先将已有索引转换为可视化输入，避免双份扫描。正式接入前需验证同一份快照的占盘口径、硬链接/软链接、挂载边界和可见范围。
