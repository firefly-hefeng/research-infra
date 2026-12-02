# 人工主表与项目进度卡

进度管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/progress/#team)

## 负责的问题

从飞书的一个项目如何直接找到同一项目的最新进度？

## 输入、处理与输出

人工维护落地层级、所属板块、阶段、项目名称、归并项目 ID 与主力。平台从指定视图读取已核验的快照，再用稳定 ID 汇合项目盘点工作簿、图表和实验。卡片地址形如 /progress/#team?project=AD-S20。

## 权限与解释边界

截至本次核对，五个落地层级依次为诊断和分析模型、模型基座与能力设计、科研赛事、科研探索、数据基座。所属板块是独立维度。具名项目参与归并，占位行保留为空。

## 验收方法

按归并项目 ID 对照主表与项目卡的层级、板块和标题，核对卡片在打开链接后自动展开。改名仍使用同一 ID；缺 ID、重复 ID 或结构变化需复核。

## 工程依据

- [research-progress-next/docs/project-card-agent.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/docs/project-card-agent.md)
- [research-progress-next/research_weekly/team_framework.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/research_weekly/team_framework.py)
