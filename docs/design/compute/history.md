# 长期采样、周报与月报

计算资源管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#servers)

## 负责的问题

如何比较不同时段的使用情况，并把监测缺口放进解释？

## 输入、处理与输出

历史模块以五分钟为采样槽，将合格观测写入 SQLite。按北京时间的自然周和自然月汇总 GPU、CPU、内存、卡级及账号统计，提供可回读的周期报告。

## 权限与解释边界

实现以 GPU 利用率达到 10% 标记活跃，采样阈值与观测完整度应随报告解读。原始采样保留策略为 400 天。缺采时先看覆盖，不能把缺失折成零利用。

## 验收方法

核对一个已结束周期的起止、节点、有效样本、活跃比例与账号峰值；月报应按原采样聚合，回溯时保留统计口径。

## 工程依据

- [research-data-center-next/compute_history.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/compute_history.py)
- [research-data-center-next/deploy/research-compute-history.timer](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/deploy/research-compute-history.timer)
