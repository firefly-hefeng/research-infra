# 三库入库、旧接收区与 Bench 验收

2026-12-07，北京时间。两台服务器的共享盘是同一 NFS 挂载。101 提供门户和成员可见资产索引，47 复核共享入口。门户按记录计数，同一资源可能同时存在于资料目录和飞书台账。

## 正式库与接口

三个根目录在两个节点均为 `3775 root:ml-readers`。两端的成员组 GID 992 和 19 个组成员一致。两台的普通账号 rmp 分别在各库新建并移除自己的临时目录，读取各自 README。根目录允许该实验室组提交资源，sticky 位保护其他所有者的顶层目录名。旧资源子树保留既有权限。

共享盘短清单采集每五分钟在 101 以 rmp 运行。正式查询 API 为 `/api/platform/library?view=summary`、`?kind=bench&q=ADBench`、`/api/platform/library/<id>`。用普通成员账户通过 MCP SDK 完成初始化，查询 ADBench，按返回 ID 读到 1.6.1、1.6.2、1.6.3 及当前 1.6.3。公开版本信息来自一级版本目录。其 audits、clean、runs、external-research 在两个节点均为 0750，普通账号无法读取。旧 `datasets/adbench` 继续指向正式 Bench。

飞书同步后，门户聚合数据 338 条、模型 51 条、Bench 1 条。来源为原编目 229 条、飞书 84 条、补充清单 20 条和新增共享入口 57 条。共享根快照本身观察到 73 个可发布的入口，其中 16 个与原记录路径相同。未经声明且无法核实归属的文件夹不自动作为新资源发布。

## 按版本移动和核验

| 资料 | 正式目录（相对 `/data/share/datasets/`） | 组织与数量 | 飞书记录 ID |
| --- | --- | --- | --- |
| Dialysis Vascular Sounds | `dialysis-vascular-sounds/releases/v1` | 555 WAV，1 名参与者，3,602,060,827 字节原包 | `reczz28ic3xDG0IV` |
| Heart Regurgitation | `heart-regurgitation/releases/v1` | 400 WAV、1 XLSX，100 个音频覆盖编号，54,663,240 字节原包 | `reczz28ic3xExIb4` |
| IATOS / Buenos Aires Tos COVID-19 | `iatos-tos-covid-19/releases/2021-2022-official-20261201` | 两个 ZIP、两个 CSV，5,796 条 OGG/Opus、556 条 WAV，216,515,014 字节 | `reczz28ic3xFTYxh` |
| SPRSound | `sprsound/releases/bca1e51422a42a042441010081519610ef3845d0` | 整理版 13,147 文件，含 6,567 WAV，1,225,645,557 字节 | `reczz28ic3xFrrnj` |

四项均有交接说明和固定来源，前三项继续引用冷盘已有对象。对照归档/验收清单信息、尺寸、来源和组权限，并核查两个节点的打开文件描述符。保留旧交接入口，移动后逐项验证版本目录的设备号和 inode 不变。在两个节点以普通成员身份读取全部 11 项的 README 和载荷样本字节；本轮没有重算全部语料和权重的摘要。

同批移动到 `/data/share/models/<ID>/releases/<版本>` 的 7 项为 3D-Speaker-ERes2Net-Base-zh-cn-16k-onnx、MERaLiON-SER-v1、Pella-v2、Qwen3-4B-GGUF-Q4_K_M、brouhaha-vad-onnx、silero-vad-v6.2、wav2vec2-large-nonverbalvocalization-classification。原模型说明、修订版本、权重字节数和既有校验凭证随原件保留。两个权重许可未单列的转换包及一个上游门控转换包留在原处核实。

从飞书「已复核_20261026」原 80 条、18 字段中按名称、别名、来源和 DOI 查重后新增四条。新开页面读取 84 条，四项唯一，核对说明、数据量、许可、来源、进度和正式路径。原有 80 条的 18 字段在写前和写后逐值摘要一致。门户只同步五个原有授权展示列。完整迁移回执保存在 101 的 `/var/lib/research-data-center/state/sounex-incoming-20261207.jsonl`。

## 保留内容和旧入口退役

盘点覆盖 incoming 所有一级和二级项（含隐藏项）、混合数据包内 26 个数据集入口、交接包的 10 个模型。次级目录以下按交接、许可、文件指针和已知用途抽查，未逐字节遍历全盘。顶层 59 个目录中 13 空、46 非空。第二层有 532 个文件、177 个目录、39 个链接；其中 7 个是正式库兼容链接，32 个是其他既有依赖。另在模型包第三层保留 7 个新兼容链接。

历史混合包中 20 项在正式库有同名目录。两处版本和授权范围未全部逐件匹配，因此不删除任何副本。其他交接中有项目仍使用的训练清单、受控语料、授权不明的临床特征和下载断点。四种 READY 是项目自定义标记。逐路径复核索引为 101 管理员私有的 `/var/lib/research-data-center/state/sounex-incoming-review-20261207.json`。旧接收任务保持 4 个历史失败、0 个待运行；定时器已停用，原路径继续服务现有项目。

2026-12-07 17:55 核对日常存储文件树从 57 个入口收敛至 56 个，仅移出 incoming；两个节点采集器均使用 rmp，Bench 走独立浅层索引。101 的旧 root 权限维护工具已更新，排除三库、incoming 和工具根，跳过隐藏/私有路径、受限模式、符号链接和有特殊 ACL 的对象。已有权限历史单独保存在运维状态目录；本次不据单次观测恢复历史权限。


## 发布和回归

在 Linux 上运行门户的 340 项 Python 测试，337 项通过、3 项按环境跳过。Node 资料卡与旧队列回归通过，文档检查覆盖 243 页和 1,837 个站内链接。通过普通成员 SSH 隧道打开正式门户，在 Chromium 的 1340×840、390×844 两种视口分别进入 Bench 子页、打开 ADBench 并切到“文件与版本”，均显示三个版本和当前版，未收到页面脚本错误。公网入口另一次浏览器访问到达飞书重新授权页，未代用户授予权限。
