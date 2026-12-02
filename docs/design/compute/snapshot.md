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

## 工程依据

- [research-data-center-next/tools/collect_server_resources.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/tools/collect_server_resources.py)
- [research-data-center-next/tools/server_resource_probe.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/tools/server_resource_probe.py)
