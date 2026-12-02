# GPU 进程与账号归属

计算资源管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#servers)

## 负责的问题

怎样了解某个账号的用卡情况，同时说明指标的局限？

## 输入、处理与输出

在有进程记录的采样点按服务器、账号和卡号汇总，可查看进程显存、用卡观测和并发峰值。同卡多进程、同账号多卡均需保留节点边界。

## 权限与解释边界

设备利用率是卡级观测，无法按共享该卡的账号精确分摊。缺少进程信息的历史样本不能用于反推成员；共享账号也不能直接等同于个人。

## 验收方法

选择一个已知账号和时段，对照节点卡号与进程观测；多账号共享时核对并发口径，缺失身份时保留未知。

## 工程依据

- [research-data-center-next/static/gpu-accounts.js](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/static/gpu-accounts.js)
- [research-data-center-next/compute_history.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/compute_history.py)
