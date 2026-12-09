# 资源卡与磁盘页面部署验收

2026-12-09，北京时间。正式门户于 10:33 切换，双机容量探针于 10:35 完成更新和实际采集核验。入口为 <https://rmp.wuwangwo.top/>。

## 合并与发布范围

按要求先 fetch 远端。保存本地未提交内容后，将 `main` 从 `d4588b8` 快进到 `f59846083b6ba79faf70726d639cbc0778526f02`，包含停用 139 节点监控、研究前沿、首页轮播和团队动态两次更新。恢复本地修改时仅 `static/workspace.css` 冲突，保留远端首页样式和本地资源卡缺项提示。未创建提交或推送 Git。

本地备份位于 `/private/tmp/sounex-premerge-20261209-ss5510zq`；另保留 stash `d0d0e8dfa9759b969ffbdf9df733a9123236bdbb`。服务器现行文件逐项比对后，以线上版本为基础叠加本次修改；没有整目录覆盖生产工作区。正式主题文件 SHA-256 保持为 `0b4c49a20d2499ca687c4fd3f502ba4690dc9f922de5314915e7f4ff6f05e39c`。

- 资源卡：独立维护卡片入口与台账关联；类型化模型、数据集和评测正文；资料卡 README 与 JSON 共用字段；逐卡缺项报告。上线前后 395 张卡片的 ID 集合相同，独立台账为 84 条。
- 磁盘：电池容量图、共享挂载去重、两种大小排序、可见时轮询、切换请求取消与失败保留旧结果。两台服务器的固定 SSH 探针补充已用、可用、系统保留及共享存储身份。
- 实际旧快照暴露了一处排序问题：不可读目录在索引中仍有自身元数据块大小，但对外应显示未知。已修正 SQL 排序并补充跨页测试，未知值排在末尾。
- 文档检查器补入远端已实现的 `papers/frontier` 页面路由，避免把该入口误判为缺失锚点。

生产数据库、飞书认证、实时资料与目录快照、其他业务服务保留。公库回写飞书的 worker 未启用；本轮也未重新发布 Skill 包或修改两份待审核的使用规范。

## 实际验证

| 检查 | 结果与范围 |
| --- | --- |
| 合并后的相关回归 | 本地 108 项通过；补入真实快照发现的排序边界后，Linux 109 项通过。涵盖卡片独立性、台账关联、发布撤回、大小跨类型及跨页排序、访问边界和原有回执逻辑。 |
| Linux 模块全量测试 | 388 项，3 项跳过，8 个失败、1 个错误。失败集中在历史 CPFS 迁移基线哈希及共享权限临时目录的 ACL 环境。用未修改的远端 `f598460` 隔离运行对应 19 项，也复现相同 8 个失败、1 个错误。未放宽生产保护条件，不声明全量通过。 |
| 远端首页更新 | 1440、390、320 px 的首页导航、轮播、团队动态及认证状态浏览器回归通过。 |
| 临时服务及正式门户浏览器 | 模型输入输出与精度、评测规则、真实旧快照读取、大小排序切换、CSP 下电池渲染、503 后保留上次结果、1440/390/320 px 布局均通过，无脚本异常。503 用浏览器拦截模拟，未中断生产服务。 |
| 正式资源接口 | 健康、395 张资源卡、84 条台账、缺项报告、模型 README、资源卡规范返回正常；现有团队动态接口返回 8 项，文档目录返回 450 项。计数为当时快照。 |
| 真实文件树 | datasets、models 和一个成员目录，两种排序逐项核对通过。抽查请求约 0.06–0.08 秒，指现有快照分页读取，不代表整盘扫描耗时。原 56 个目录入口保留，52 个完成、4 个已有异常；未触发重扫。 |
| 双机容量采集 | 固定 SSH 探针实际运行，101、47 均 online 且无采集错误。每机 4 个挂载观测；适用磁盘满足总量＝已用＋系统保留＋可用。共享 NFS 身份相同，页面显示 2 张本地数据盘卡和 1 张共享盘卡。OSS 不虚构本地容量。 |
| 公网访问边界 | 首页、进度与文献入口匿名访问跳转原登录页；资源卡、文件树和服务器接口匿名返回 401。未重新执行真实成员的飞书登录流程；业务页面通过 SSH 转发到正式门户做浏览器测试。 |
| 文档与静态检查 | 243 个 HTML、1,834 个内部链接检查通过；卡片路由/转义/预览检查和 `git diff --check` 通过。 |

卡片资料仍需负责人补全：本次缺项报告中维护人缺 395 张、固定版本缺 378 张、许可缺 301 张。这是字段检查，不能视为许可审批或科研结果核验。ADBench 介绍保留已核对的 1.6.4 版本与评分协议，未重跑评测。

## 当前运行位置

101 门户与中央资源采集器使用发行目录：

```text
/opt/research-data-center/releases/sounex-cards-storage-20261209-5c3007ce07f8
```

发布来源指纹 `5c3007ce07f8` 对应远端 `f598460` 加本地源码；实际文件 SHA-256、原版本、覆盖清单见发行目录的 `deployment.json` 和备份中的 `source-manifest.json`。该指纹不是 Git 提交号。

门户内容目录仍为 `/var/lib/research-data-center/workspace`，状态仍为 `/var/lib/research-data-center/state`。只新增 `research-data-center.service.d/90-cards-storage.conf` 和 `research-server-monitor.service.d/90-cards-storage.conf` 来指定代码路径；原服务限制与网关路由不变。

101 文件树模块位于 `/data/rmp/research-infra-storage-tree-20261203/research-data-center-next/storage_tree_full.py`；47 位于 `/data/rmp/storage-tree-worker-d580e4f/research-data-center-next/storage_tree_full.py`。仅替换该模块，原工作区的其他修改保留。双机固定探针仍为 `/var/lib/research-data-center-monitor/probe.py`，SSH 限制不变。

每日扫描仍为北京时间 **02:00**，验证时下一次为 2026-12-10 02:00。工作器的短周期轮询只是领取任务，不代表重复扫盘。本次没有扫描原始数据、重算大文件哈希或修改数据集、模型、训练文件。

## 备份与回退

101 的代码指向、覆盖文件、探针和验证日志保存在：

```text
/var/backups/research-data-center/sounex-cards-storage-20261209-5c3007ce07f8
```

需要回退本次 101 部署时，在 101 执行以下命令。脚本先核对目标仍为本次发布或原版本，再恢复已记录文件；若之后有人修改目标文件，会拒绝覆盖，需人工合并。

```sh
sudo /data/services/miniforge3/bin/python /var/backups/research-data-center/sounex-cards-storage-20261209-5c3007ce07f8/activate.py --rollback
```

47 的原文件树模块保存在 `/home/rmp/.local/state/sounex-deployments/sounex-cards-storage-20261209-5c3007ce07f8/storage_tree_full.py.before`；原固定探针保存在 `/var/backups/research-data-center/sounex-cards-storage-20261209-5c3007ce07f8/files/probe.py.before`。如需一并回退，分别核对该机器部署记录中的 SHA-256 后恢复这两个文件。仅回退 101 门户时，47 新探针兼容旧采集器，可继续运行。

临时验证日志和部署过程还保存在 101 的 `/tmp/sounex-prod-20261209-nkly87um`；临时网页服务在验收结束后关闭。正式服务继续运行。
