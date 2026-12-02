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

## 账号归属的统计口径

每个观测槽内先按节点和 GPU 去重，再汇总账号占用的卡次数与峰值。active_slots 表示出现该账号的采样槽，gpu_samples 累计观测到的卡数，peak_gpus 和 peak_processes 记录同槽并发峰值。旧采样没有账号信息时保留缺测。

## 怎样核查权重重复加载

先记下节点、采样时间、PID 与 GPU，再核对启动入口、运行 ID、RANK、LOCAL_RANK 和 WORLD_SIZE。多个 rank 各有模型副本是常见并行布局。核实无意重载需额外取得同一进程的初始化计数、阶段和模型修订；显存接近只能作为排查线索。

## 负责人交接时的样例

同一账号占四张卡时，先判断它是一个四卡作业还是四个独立作业。登记实际的启动命令、分布式规模与单卡峰值。卡级利用率只反映设备忙碌程度，无法精确分摊到同卡进程。

## 工程依据

- [research-data-center-next/static/gpu-accounts.js](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/static/gpu-accounts.js)
- [research-data-center-next/compute_history.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/compute_history.py)
