# 节点采集与资源快照

计算资源管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#servers)

## 负责的问题

怎样区分正在使用、暂时空闲、离线与没有可用观测？

## 输入、处理与输出

采集器从已配置节点读取 GPU、显存、CPU、内存、存储和时间。门户读取已保存的快照。应结合采样时间、节点状态及进程信息决定是否与使用者协调。

## 权限与解释边界

当前监看范围以实际启用节点为准。历史资料中的 139 配置是历史观测。离线、过期与未采集分别表示可观测性问题，无法认定设备空闲。

## 验收方法

按机器对照最新观测时间、GPU 卡号与显存；离线场景应显示缺测或过期。页面查询不得触发抢占、清理或启动训练。

## 观测对象与时效

快照按节点标识和采样时间解释。GPU 序号只在节点内有意义，显存按卡读取；磁盘按挂载源读取。101 与 47 上的同一共享挂载只应在集群容量统计中计算一次。

## 从快照到使用决定

成员先核对时间戳、显存、设备利用率、账号和进程，再与使用者协调。存储判断必须读取训练输出目录实际所在挂载；根分区有空间不能说明输出盘能容纳下一份 checkpoint。

## 异常处置

节点离线、采样过期或账号采集不完整时，分别记录问题。资源页面用于观察；预约、终止任务和清理文件需回到团队授权流程。

## 工程依据

- [research-data-center-next/tools/collect_server_resources.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/tools/collect_server_resources.py)
- [research-data-center-next/tools/server_resource_probe.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/tools/server_resource_probe.py)
