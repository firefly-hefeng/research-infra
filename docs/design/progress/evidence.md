# 项目盘点、证据采集与工作簿发布

进度管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/progress/#team)

## 负责的问题

扫描得到的材料怎样进入团队页面，又如何避免把不同项目混为一谈？

## 输入、处理与输出

盘点以项目表 ID 为骨架，从已登记目录、成员记录和观测索引采集材料。可读工作簿保留项目、实验、指标、图表与来源；项目卡读取同一版盘点材料。

## 权限与解释边界

含糊的归属与同路径多项目冲突保留待核实。来源不可用时保留上一份有效盘点。目录命中、训练终态和科学验证分别记录。

## 验收方法

比较源快照修订号、工作簿和页面项目集合；抽取一张图、一条指标和一条缺失项沿来源追溯。

## 盘点工作簿怎样组织证据

项目行按人工稳定 ID 归并；实验、结果指标、图表和材料通过项目或实验编号关联。对扫描来源记录节点与路径；同一路径对应多个项目时保留歧义，交给负责人核实。

## 一次刷新包含哪些检查

发布者先读有效框架及上版工作簿，再核对已登记的训练观测、历史实验和来源材料。核验后的整版工作簿供页面读取。上游缺失应保留原因和旧版，避免空表覆盖有效结果。

## 核验一个修订

检查工作簿中的项目集合与人工主表一致。逐一抽取一个实验、指标、图表，回查原始材料和实验条件。无材料项目可保留项目身份与待办，不能填入推断出来的实测值。

## 工程依据

- [research-progress-next/research_weekly/project_card_inventory.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/research_weekly/project_card_inventory.py)
- [research-progress-next/docs/three-agent-design-details.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/docs/three-agent-design-details.md)
