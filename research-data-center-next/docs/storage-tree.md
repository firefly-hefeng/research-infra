# 服务器存储文件树

入口：**服务器资源 → 存储文件树**，也可打开 `/?storage=1#servers`。界面沿用现有主题。左侧选择共享盘或某台服务器的登记目录；右侧点击文件夹逐层展开，查看实际占用、文件大小、修改时间、数字 UID 和扫描状态。名称筛选只搜索当前层已经记录的条目。

## 怎样使用

1. 先查看已有结果。**刷新结果**只重新读取快照，不连接服务器扫描数据。
2. 显示“只有概要”时，容量来自团队进度之前的目录统计；其中最多只有五个一级目录，不能据此判断其他文件不存在。
3. 点击**补扫此目录**，对应节点的采集器在后台读取元数据。页面显示排队、运行和结果；关闭页面不取消已提交任务。默认一次最多记录 20,000 个条目、运行 40 秒，每台节点串行执行。系统服务另有 90 秒硬超时。
4. 遇到“达到扫描上限”或“部分扫描”，可进入已发现的子目录继续补扫。没有明细不代表空目录，只有 `listing_complete=true` 且无条目时才支持本层为空。
5. 相同请求合并，任务完成后有 60 秒冷却期；等待超过五分钟或采集器中断会标注中断，需重新提交。采集器离线时仍能读旧结果，不能提交新扫描。

## 覆盖范围与容量口径

- 复用 `research_weekly.project_storage.measure` 的只读遍历、磁盘块计量、硬链接去重和项目关联。默认项目扫描仍只输出概要；新 worker 用 `tree=True` 保存详细条目，不改变团队进度原有接口和写入位置。
- 首次从团队可见的 `/progress/api/team/project-cards` 导入项目目录及旧概要，另登记 `/data/share/datasets`、`/data/share/models`。同一 `/data/share/...` 路径只保留一份，由 101 扫描，47 共用该结果。此去重基于已经核验两节点使用同一 NFS 的部署前提。
- **登记目录不是整台机器的完整文件系统。** 没有登记的路径不会自动纳入；扫描不会跟随软链接、跨越挂载边界或读取文件内容，不做全量 SHA-256，也不推断某文件可删除。
- 实际占用为 `st_blocks × 512`；文件大小为普通文件的 `st_size`。目录汇总在本次扫描范围内按设备号和 inode 去重硬链接。不同根、嵌套目录不能相加；跨根不提供虚假的总容量。
- `mtime_ns` 是文件系统修改时间，`observed_at` 是扫描时间。超过 24 小时显示过期。扫描期间目录可能变化，快照不具有文件系统事务一致性。
- `partial/limited/unscanned` 的容量只反映已知部分；未知值用 `null`，不是零。子目录补扫更新子树及其行，父目录旧汇总保留原时间；重新扫描父目录后，旧子树覆盖失效。
- 缺失、无权限、扫描失败或进程中断不会替换上一份可用快照；任务状态另报失败。扫描仅以 rmp 身份读取原有权限允许的内容。

## 接口和状态目录

| 接口 | 用途 |
| --- | --- |
| `GET /api/platform/storage` | 登记目录、节点采集器状态与概要；未配置时返回空清单。 |
| `GET /api/platform/storage?root=ID&relative=&page=1&sort=size&q=` | 已知目录当前层，固定每页 100 项；sort 支持 size/name/modified。 |
| `POST /api/platform/storage/scan` | JSON 为 `{"root":"ID","relative":"已知相对目录"}`，必须带 `X-Storage-Request: scan` 和 application/json；返回 202 及任务状态。不能传命令、主机、绝对路径或任意未发现子目录。 |

接口继承门户现有鉴权，线上由飞书入口保护。补扫额外检查同源和请求头；没有启用 CORS。读快照不会触发扫描。现有 MCP 十个只读工具不增加写入能力；需要接入新快照的 MCP 封装可以另行扩展 GET 能力。

私有状态默认放 `/data/share/public/rmp/.storage-tree`，目录权限 0700、文件 0600，不在门户静态文件根目录下。`settings.json` 是负责人维护的登记表；`snapshots/` 是按根及相对目录保存的有界快照；`heads/` 是轻量概要；`jobs/` 每个目录只保留最近请求；`workers/` 存心跳；`events/` 按节点保存管理员审计记录，避免 NFS 多节点同时追加同一日志。日志不通过普通用户接口返回。任务记录和旧快照不自动删除，归档需按团队保留规则获准执行。

## Linux 配置与更新

在完整的可信代码检出目录中运行，两个模块不需要变成同一个网站进程。采集器只导入项目扫描代码，不启动周报 Agent、不调用大模型。原有只允许硬件探针的 SSH key 保持原限制；新采集器直接在各节点执行，不新增 SSH 密码或远程 shell 接口。

```sh
# 从已授权的本机接口保存团队可见概要；文件保存在私有状态目录之外也须限制权限。
umask 077
curl --fail http://127.0.0.1:8766/api/team/project-cards > /private/path/project-cards.json
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree import-projects \
  --input /private/path/project-cards.json

# 每台服务器只执行本节点，例如 101；47 将 --node 改成 47。
python research-data-center-next/tools/storage_tree_worker.py \
  --state /data/share/public/rmp/.storage-tree once --node 101 \
  --progress-code /path/to/research-infra/research-progress-next
```

门户启动参数追加 `--storage-state /data/share/public/rmp/.storage-tree`，也可设置 `RCA_STORAGE_STATE`。systemd 门户服务为该状态目录增加 `ReadWritePaths`，其余限制保留。安装 `deploy/research-storage-tree@.service/.timer`，在 `/etc/research-storage-tree.env` 配置 `RCA_STORAGE_CODE=/path/to/trusted/checkout`，分别启用 `research-storage-tree@101.timer` 和 `research-storage-tree@47.timer`。定时器仅轮询任务队列，**不会定时全盘扫描**。

后续团队新增项目时再次运行 import-projects，更新登记和旧概要。现有详细扫描仍保留；这是显式同步，不隐含实时跟踪所有新增目录。新增其他获准扫描根由负责人修改私有 settings；线上新增根必须使用真实规范绝对路径，不能用符号链接。跨挂载需要单独登记。

部署应从独立 Git 分支构建，先比对生产入口和静态页，备份被改动代码与服务配置，只替换本功能文件。状态和真实数据不加入 Git。回退时停用本次两个采集器定时器，恢复原门户 ExecStart/静态入口和 ReadWritePaths，重启门户；保留原始数据和本次状态供核验。

## 本地演示与验证

仓库根目录执行：

```sh
uv run --python 3.12 python research-data-center-next/tools/storage_tree_demo.py --port 18771
# 打开 http://127.0.0.1:18771/?storage=1#servers
```

演示文件、数据库和状态只写入被 Git 忽略的 `.local-dev/storage-demo`。演示进程每五秒检查自己的队列，Ctrl-C 结束页面服务和演示采集器。它不读取线上目录，也不提交线上任务。

后端用 `tests/test_storage_tree.py` 验证未知/空目录、旧概要复用、NFS 根去重、分页、子树新旧快照、稀疏文件/硬链接、软链接与父目录替换、限额/权限错误、失败保留旧结果、鉴权和路径边界。原项目扫描测试验证旧接口无回归。部署验证还需实际检查两个节点的 systemd、真实目录补扫和网页展开。
