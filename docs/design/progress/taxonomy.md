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

## 分类的主键和顺序

主表的归并项目 ID 是跨系统关联键，落地层级决定第一层顺序，所属板块用于横向筛选。当前流程阶段和主力人员属于项目属性。重命名保留 ID；空白占位行无需伪造项目或卡片。

## 发布链与故障恢复

从已刷新的指定视图导出完整记录。导入校验记录 ID、项目唯一性和分类选项，再发布框架快照，由项目盘点服务生成同版卡片。多个同视图标签页时指定新鲜的 tab ID，导入前保留最近有效版。

## 从表格检查正式页

阅读项目名上的 /progress/#team?project=<项目ID> 链接，应展开并聚焦同一项目。核对框架和卡片的项目数、顺序、名称、板块与层级。缺编号或链接冲突留待人工核实。

## 工程依据

- [research-progress-next/docs/project-card-agent.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/docs/project-card-agent.md)
- [research-progress-next/research_weekly/team_framework.py](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/research_weekly/team_framework.py)
