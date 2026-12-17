# 服务器存储文件树

打开[服务器资源 → 存储文件树](/?storage=1#servers)，选存储位置，再选登记根。根目录可搜路径或项目编号，进入目录后按名称筛选当前层。浏览只读已发布的快照。要刷新磁盘记录，点击**完整扫描此目录**。

## 范围与容量口径

本次清册共 77 个入口。数字指登记根数量，不代表完成扫描的数量。

| 位置 | 登记范围 | 负责扫描 |
| --- | --- | --- |
| 101 和 47 本地 | 两台机器各自的 `/data/users/<成员>` | 各自节点 |
| 共享盘 | `/data/share/public/<成员>`、`/data/share/datasets`、`/data/share/models`。与两台本地盘合计原有 56 个入口 | 101 扫一次 |
| 冷存储 | `/data/share_cold/public/` 下 18 个原有成员目录，另含该处 `rmp/` 下的 `library-20261130`、`storage-relief-20261122-v1`、`storage-relief-20261123-v1`，共 21 个入口 | 101 扫一次 |

冷盘只登记核准的完整路径，不枚举整个挂载点或运维账号。此次冷盘清册不纳入 TFBS 和备份区。系统目录、旧 incoming 不作扫描入口，Bench 走独立浅层资源索引。成员目录内的依赖、缓存、checkpoint 和普通备份仍按原权限计量。项目卡只关联项目 ID，不恢复重复子目录入口。

- 本地和共享盘的实际占用为 `st_blocks × 512`，常规文件逻辑大小为 `st_size`。同次扫描范围内按设备号与 inode 去重硬链接，各文件入口仍显示原大小。软链接只登记目标，不跟随。
- OSS 只报对象逻辑大小，`disk_bytes=null`。不同入口的汇总不可直接相加。磁盘容量来自 `/api/platform/servers`，与目录汇总分别标时。只有观测到相同 NFS 存储身份才合并两机的容量卡。
- `partial` 表示已知下限。未测容量是 `null`，已知的 0 B 与未知值区分显示。补扫子目录更新该项的值和时间，父目录总量仍按原扫描时间显示。重扫父目录后旧子目录覆盖失效。超过 24 小时提示过期。

## 接口

| 请求 | 作用 |
| --- | --- |
| `GET /api/platform/storage` | 根目录、节点心跳、扫描进度、受限统计数量 |
| `GET /api/platform/storage?root=ID&relative=&page=1&sort=size&q=` | 读取当前层。先筛选和合并子目录新结果，再对整层排序，每页 100 项 |
| `POST /api/platform/storage/scan` | 同源请求，带 `X-Storage-Request: scan` 和 `Content-Type: application/json`。提交 `{"root":"ID","relative":"已知相对目录"}`，根目录用空字符串。返回 202 和任务状态 |

接口沿用门户鉴权。只接受登记根和已知相对目录，同目录重复任务会合并。根目录由前端排序，当前层由接口按 `sort` 排序，两处独立选择。

| 排序项 | 降序 | 升序 |
| --- | --- | --- |
| 实际占用 | `size`（默认） | `size_asc` |
| 文件或对象大小 | `file_size` | `file_size_asc` |
| 根目录扫描时间、当前层修改时间 | `modified` | `modified_asc` |
| 名称 | `name_desc` | `name` |

大小排序混排文件和目录，未知容量放最后。单选冷盘时，实际占用切换为同方向的对象大小。全部位置按实际占用排序时，冷盘无占用值。

## 完整扫描

`storage_tree.py` 管理登记、队列与查询，`tools/storage_tree_worker.py` 在各节点串行执行，`storage_tree_full.py` 遍历、汇总、发布并分页读索引。采集器复用 `research_weekly.project_storage` 逐级打开目录并校验 inode。只读元数据，不读文件内容，不更改权限。

1. 开始与结束均检查挂载和目录身份。本地要求 `/data` 已挂载，共享盘须为 `nfs` 或 `nfs4`，冷盘须为 `fuse.ossfs` 或 `fuse.ossfs2`。缺挂载、根被替换或根不可读时保留旧结果。跨设备子目录不展开。
2. 活跃 SQLite 留在节点本机 `/var/lib/research-storage-tree/work`，按每千条记录、每千个完成目录或约五秒提交检查点。默认约 45 秒在目录边界轮转，原任务自动续扫。中断后重试未完成目录。完整扫描不受旧概要模式的条数和时间上限限制。
3. 采集器持有节点锁时每 45 秒独立发送心跳。在线表示进程在运行，可以排队。判断扫描是否推进应同时看任务更新时间和条目数。等待冷盘列目录时，两项都可能暂时不变。进程退出后不再发送心跳，超过 180 秒未刷新将暂停接收补扫。
4. 汇总后将只读索引发布到私有 `/data/share/public/rmp/.storage-tree/snapshots/`，再原子更新 `heads/` 指针。`settings.json` 保存登记，`jobs/`、`workers/`、`events/` 保存任务、心跳和审计。
5. 遇到权限不足、路径变化、跨挂载或其他读取异常，保留可读部分并分项提示。根索引丢失或 SQLite 读取失败会显示“索引不可读”，可从登记根重新扫描，无需打开坏索引。禁止用创建空目录、提升采集器权限或把未知量写成零来消除异常。

OSS 冷盘上的目录在队列等待期间可能更换 inode。只有登记在冷盘且位于已核实的挂载下的目录，才允许在续扫、展开和发布前复核。采集器逐级打开目录，禁止跟随软链接。设备、目录类型、属主和纳秒修改时间须与原观测一致。任一项不同都不能按原目录继续。此规则不适用于本地盘、共享盘或下述受限容量匹配。已发布的异常快照需要从对应根补扫并重新汇总。

## 受限目录的一次性统计

本次清册含共享盘 136 处、冷盘 19 处受限入口（首层 17 处，向下核查另有 2 处）。按入口单独统计，成功数以回执为准。仅涵盖 101 登记的共享数据集、模型和冷热盘成员公开目录下的核准子目录。`rmp`、`root`、`.storage-tree`、TFBS 均不纳入。独立工具不进入日常扫描服务，网页不能发起特权测量。

维护者在私有位置准备已核准的 JSON 数组。每项含 `root`、非空 `relative`、`device`、`inode`、`uid`、`mode`，入口不可重叠。使用有相应授权的身份独立执行第一步，再由普通服务账号预览和导入。以下命令均从仓库根运行，示例私有路径按实际位置替换。

```sh
umask 077
python -B research-data-center-next/tools/storage_tree_totals.py --workers 4 \
  < /private/approved.json > /private/totals.ndjson

python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree import-totals \
  --inventory /private/approved.json --totals /private/totals.ndjson
```

- 统计器校验挂载、目录身份和权限位，逐级拒绝软链接，最多并行 4 个入口。每个入口内部去重硬链接。输出每行只有路径散列 ID、状态、容量和 UTC 时间，不输出目录名、内部文件名或错误原文。失败标 `unavailable`，容量留空。
- `import-totals` 默认预览。核对 `measured`、`unavailable` 和 `roots` 后，仅在导入命令末尾加 `--apply`。回执必须齐全且不重复，成功项须在 7 天内。失败项跳过，全失败时拒绝发布。应用会整批替换私有 `restricted-totals.json`，不改原始索引。
- 只在对应共享快照部分可读、该目录仍不可读且无已列子项、设备号、inode 和 UID 一致时匹配。统计满 7 天自动不展示。标为“受限 · 仅统计总量”的行可按容量排序，不展开，不合入上级容量，也不消除原读取异常。

## Linux 配置和任务启动

两节点 `/etc/research-storage-tree.env` 设置 `RCA_STORAGE_CODE` 指向可信仓库根。门户参数 `--storage-state` 或环境变量 `RCA_STORAGE_STATE` 指向私有共享状态目录，`settings.json` 需配置 `enabled: true` 和 `scan_mode: "full"`。两机分别安装 `deploy/research-storage-tree@.service` 和对应 timer，启用各自的 `@101.timer` 或 `@47.timer`。采集器低优先级运行，空闲时约每 15 秒检查队列，不重复扫盘。

仅在 101 安装每日调度。确认同版采集器和清理工具已就位，先预览清理范围。

```sh
python research-data-center-next/tools/storage_tree_retention.py --state /data/share/public/rmp/.storage-tree
sudo install -m 0644 research-data-center-next/deploy/research-storage-tree-daily.service /etc/systemd/system/
sudo install -m 0644 research-data-center-next/deploy/research-storage-tree-daily.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now research-storage-tree-daily.timer
systemctl list-timers --all research-storage-tree-daily.timer
journalctl -u research-storage-tree-daily.service --no-pager -n 20
```

每日模板在北京时间 02:00 先执行清理工具 `--apply`，再执行 `queue-all --if-idle`。清理报错不阻断入队，需查日志。任一节点仍有等待或执行中的任务时跳过新一轮，原任务继续。停用每日调度用 `sudo systemctl disable --now research-storage-tree-daily.timer`，节点轮询和手动请求仍保留。

### 七天保留与清理

`tools/storage_tree_retention.py` 默认只预览，报告候选数量、容量、引用数及清单 SHA-256。加 `--apply` 才删除。依次非阻塞取得队列锁、101 和 47 采集锁，冲突时返回 `skipped: busy`。仅处理 `snapshots/` 下与命名和 SQLite 元数据匹配、修改时间严格超过 7×24 小时的单链接普通快照。

全部 `heads/*.json` 引用都保留，包括退出清册的根和子目录。排队或运行中的范围保留全部代次。删除前重验引用和身份，遇到异常拒绝继续。不处理原始数据、本地检查点、JSON 概要和复制中的文件。已清理的旧索引不会随代码回退恢复。

## 更新成员白名单

成员清册示例为 `{"101":["alice"],"47":["alice"]}`。冷盘清册是核准的绝对路径 JSON 数组。省略 `--cold-inventory` 保留现有冷盘入口，显式传入空数组将移除全部冷盘登记。先预览新增及退出的根。

```sh
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree configure-scope \
  --inventory /private/members.json --cold-inventory /private/cold-roots.json
```

应用前保存登记和任务记录，停两节点采集器及相关定时器，确认互斥后再加 `--apply`。应用后恢复定时器。退出范围的等待和执行任务标为取消，旧入口不再可访问。`import-projects --input /private/project-cards.json` 可更新项目关联。需要手工启动一轮时使用同一工具的 `queue-all`，保留正在运行的任务。

## 容量展示与浏览稳定性

页面可见时通常每 30 秒读取一次，当前目录排队或运行时约 4 秒一次，容量快照最多每分钟读取一次。切换目录取消旧请求，读取超时 12 秒。临时故障保留同一目录上次结果，权限或目录失效时清空相应视图。

## 本地测试与恢复

在 Linux 项目环境执行。浏览器测试使用 Playwright 和 Chromium，通过本地路由模拟接口，覆盖 1440、820、390、320 像素视口，不向服务器提交任务。

```sh
cd research-data-center-next
python -B -m unittest discover -s tests -p 'test_storage*.py'
node tests/check_storage_sort.cjs
python tools/storage_tree_demo.py --port 18771
```

演示入口为 `http://127.0.0.1:18771/?storage=1#servers`。测试涉及完整遍历和续扫、跨页排序、挂载缺失、索引修复、受限统计及过期清理保护。升级前保留旧代码、静态文件与服务配置。回退时停采集器，恢复原版本和配置，保留现有索引及检查点。[12 月 4 日验收](storage-tree-full-scan-validation-20261204.md)仅记录当时范围。
