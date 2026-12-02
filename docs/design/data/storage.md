# 共享存储、变更观测与冷盘台账

数据管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#data-platform)

## 负责的问题

如何判断共享目录最近发生了什么变化，迁移后还能否定位原件？

## 输入、处理与输出

扫描器观察 datasets 和 models，记录目录增删改、大小、修改时间和小型 README 哈希。事件追加写入后再推进快照；资源更新日志分别供成员与程序阅读。冷盘台账保存迁移来源和目标。

## 权限与解释边界

目录缺失、遍历失败或越过上限时保留旧快照。扫描不跟随软链接。大小与修改时间只能提示变化，核验文件内容需独立校验。

## 验收方法

抽取一项增补和一次迁移，从更新日志回到目录或台账，检查前后位置、观察时间和挂载可用性。

## 盘符、路径和文件身份

先用 findmnt -T 路径核对挂载源，再区分本机工作盘、共享热盘和冷盘。一次扫描内按设备号和 inode 合并硬链接；跨主机先辨认同一 NFS 导出。不同路径仍可能指向同一份数据。

## 来源变化怎样入账

目录观测产出最近有效快照、追加事件及按资料类型区分的更新日志。它记录文件大小和修改时间，只对受限大小的 README 求哈希。发布模型前另存完整 SHA-256、版本与许可证。

## 迁移与恢复演练

维护人记录源路径、目标挂载、字节数量、校验值及引用资产 ID。先校验目标并让消费任务试读，再评估旧位置如何退役。目录权限错误、遍历中断或来源缺失时沿用上一有效快照。

## 工程依据

- [research-data-center-next/docs/storage-catalog-workflow.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/storage-catalog-workflow.md)
- [research-data-center-next/docs/cpfs-team-guide.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/cpfs-team-guide.md)
