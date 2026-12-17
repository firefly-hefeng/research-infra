# 服务器存储文件树

打开[服务器资源 → 存储文件树](https://rmp.wuwangwo.top/?storage=1#servers)，选存储位置，再选登记根。根目录可搜路径或项目编号，进入目录后按名称筛选当前层。浏览只读已发布的快照。要刷新磁盘记录，点击**重新统计**。登记入口算第 0 层，第 3 层只显示容量。

## 范围与容量口径

本次清册共 77 个入口。数字指登记根数量，不代表完成扫描的数量。

| 位置 | 登记范围 | 负责扫描 |
| --- | --- | --- |
| 101 和 47 本地 | 两台机器各自的 `/data/users/<成员>` | 各自节点 |
| 共享盘 | `/data/share/public/<成员>`、`/data/share/datasets`、`/data/share/models`。与两台本地盘合计原有 56 个入口 | 101 扫一次 |
| 冷存储 | `/data/share_cold/public/` 下 18 个原有成员目录，另含该处 `rmp/` 下的 `library-20261130`、`storage-relief-20261122-v1`、`storage-relief-20261123-v1`，共 21 个入口 | 101 扫一次 |

冷盘只登记核准的完整路径，不枚举整个挂载点或运维账号。此次冷盘清册不纳入 TFBS 和备份区。系统目录、旧 incoming 不作扫描入口，Bench 走独立浅层资源索引。管理员计量时排除名称含 TFBS（忽略连字符等分隔符）及 `.storage-tree` 的条目。项目卡只关联项目 ID，不恢复重复子目录入口。

- 本地和共享盘的实际占用为 `st_blocks × 512`，常规文件逻辑大小为 `st_size`。同一登记根内按设备号和 inode 去重硬链接，只给首次遇到的位置计量。软链接不跟随、不计量。
- OSS 只报对象逻辑大小，`disk_bytes=null`。不同入口的汇总不可直接相加。磁盘容量来自 `/api/platform/servers`，与目录汇总分别标时。只有观测到相同 NFS 存储身份才合并两机的容量卡。
- `partial` 表示已知下限。未测容量是 `null`，已知的 0 B 与未知值区分显示。父级还包括直属文件和更深层内容，不能只把看到的子文件夹相加。子目录的统计请求会先校验可见性，再合并到所属登记根。超过 24 小时提示过期。

## 接口

| 请求 | 作用 |
| --- | --- |
| `GET /api/platform/storage` | 根目录、节点心跳、扫描进度、受限统计数量 |
| `GET /api/platform/storage?root=ID&relative=&page=1&sort=size&q=` | 读取当前层。先筛选和合并子目录新结果，再对整层排序，每页 100 项 |
| `POST /api/platform/storage/scan` | 同源请求，带 `X-Storage-Request: scan` 和 `Content-Type: application/json`。提交 `{"root":"ID","relative":"已知相对目录"}`，根目录用空字符串。返回 202 和任务状态 |

接口沿用门户鉴权。生产接口 `directory_depth=3`。只接受登记根和已知的第 1、2 层可读目录。第 3 层不提供下钻和独立统计。旧索引也在分页前先筛选文件夹。根目录由前端排序，当前层由接口按 `sort` 排序，两处独立选择。

| 排序项 | 降序 | 升序 |
| --- | --- | --- |
| 实际占用 | `size`（默认） | `size_asc` |
| 文件或对象大小 | `file_size` | `file_size_asc` |
| 根目录扫描时间、当前层修改时间 | `modified` | `modified_asc` |
| 名称 | `name_desc` | `name` |

大小排序按文件夹总量，未知容量放最后。单选冷盘时，实际占用切换为同方向的对象大小。全部位置按实际占用排序时，冷盘无占用值。

## 三层统计如何工作

1. `tools/storage_tree_worker.py` 仍用普通账号处理网页队列、心跳与发布。只发送本机登记入口的 24 位 ID。子目录请求不能指定管理员路径。新任务从登记根开始，采集失败保留旧快照，再次尝试从根重新统计。进程心跳每 45 秒更新，深层目录可能长时间没有新的条目数。
2. `tools/storage_tree_capacity.py` 由本机套接字启动，以只读管理员身份工作。仅接受 `/etc/research-storage-capacity.json` 中精确匹配本机节点和路径摘要的入口。逐级禁止软链接，核对挂载类型、设备、目录身份和挂载边界。深度优先读取目录与文件元数据。只传回前三层的目录校验摘要、容量、异常数和统计进度，不输出文件名、深层目录名或文件内容。
3. `tools/storage_tree_summary.py` 以普通身份独立列出最多三层目录，匹配摘要。受限目录若可测则标记 `restricted_total`、`included_in_parent=true`，不可展开。新快照带 `index_mode=directories`，不会再叠加旧的独立统计。目录下面有测量异常时按已统计下限显示，无法匹配的项标记未知。普通用户看不到受限目录内部的名称。
4. `storage_tree_full.py` 负责快照的原子发布和分页。新索引只有目录行，写入私有 `snapshots/` 后才更新 `heads/`。对账工具不根据目录摘要推断 README、单个文件或深层资源缺失。旧详细扫描仅用于未配置三层模式的兼容环境。

## 旧索引的独立统计

旧版按 155 处核准目录单独计量。旧快照仅在设备、inode、UID 相符且未满七天时显示独立总量，未计入上级。新快照发布后不再需要该入口的一次性回执。保留历史工具 `tools/storage_tree_totals.py` 和 `import-totals`，日常任务无需手动导入。

## Linux 配置和任务启动

两节点 `/etc/research-storage-tree.env` 设置 `RCA_STORAGE_CODE` 指向可信仓库根。门户参数 `--storage-state` 或环境变量 `RCA_STORAGE_STATE` 指向私有共享状态目录，`settings.json` 需配置 `enabled: true` 和 `scan_mode: "full"`。两机分别安装 `deploy/research-storage-tree@.service` 和对应 timer，启用各自的 `@101.timer` 或 `@47.timer`。采集器低优先级运行，空闲时约每 15 秒检查队列，不重复扫盘。

生产另设置 `directory_depth: 3`，`scan_mode` 保持 `full` 以便复用现有调度和保留规则。启用前三项检查如下。

1. 管理员独立核准本机入口。在两机分别安装 root 所有、模式 0600 的 `/etc/research-storage-capacity.json`，结构为 `{"node":"101","roots":{"<24 位 ID>":"/data/users/alice"}}`。ID 是 `节点号:绝对路径` 的 SHA-256 前 24 位十六进制。47 仅允许本地成员根。不要自动信任来自网页或共享盘的新入口。
2. 确保解释器、代码目录和环境文件由 root 控制。安装 `deploy/research-storage-capacity.socket` 和 `deploy/research-storage-capacity@.service`，执行 `systemctl daemon-reload` 与 `systemctl enable --now research-storage-capacity.socket`。服务以 root 身份运行，只保留 `CAP_DAC_READ_SEARCH`，只读文件系统、隔离网络。套接字只对本机 root 和 rmp 组开放，网页账号不获得管理员权限。
3. 用小入口核对版本、三层边界、受限总量及排序后，启用三层配置。更新成员白名单时同步审核并更新本机私有清册。缺少授权入口或套接字时新任务失败，保留旧快照，不退回文件级建库。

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

演示入口为 `http://127.0.0.1:18771/?storage=1#servers`。测试涉及三层边界、管理员计量与普通目录可见性的分离、旧版完整遍历和续扫、跨页排序、挂载缺失、索引修复、受限统计及过期清理保护。升级前保留旧代码、静态文件与服务配置。回退时停采集器，恢复原版本和配置，保留现有索引及检查点。[12 月 4 日验收](storage-tree-full-scan-validation-20261204.md)仅记录当时范围。
