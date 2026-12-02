# 目录、资料卡与研究分类

数据管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#data-platform)

## 负责的问题

如何找到适合本项目的输入，并辨别它是语料、特征、权重还是评测集？

## 输入、处理与输出

目录汇合共享盘资产和飞书台账。按来源保留原资产 ID 或飞书记录 ID，再按一级标签、研究大类、细分类组织。搜索名称或标签返回资料卡，卡内保留来源、观测时间、用途和使用说明。

## 权限与解释边界

申请状态来自原台账。数据人数、录音条数和文件数使用各自单位；缺失数量留空。引用前同时核对原始目录、版本、许可和统计日期。

## 验收方法

用同一条数据从分类浏览、检索和来源链接进入，核对 ID 与单位；门户展示的是目录元数据，实际访问按源目录授权。

## 目录入口与对象身份

成员或 Agent 从 /api/platform/library 的 items 查找条目，以 kind 区分数据和模型。theme_id、category_id 和 subcategory_id 描述用途和分类。服务器来源保留 asset_id、registry_id，台账来源保留原记录 ID。展示名相同的两项先比较来源、版本和许可，再决定实验中引用哪一项。

## 数量与证据怎样交付

一张可交接的资料卡至少说明输入形态、规模单位、来源日期、版本、限制和回查入口。如记录指向特征矩阵，应注明提取器、输入版本与划分，不能将矩阵行数报告为受试者数。原文或原件未获授权时仍可保留可公开的目录信息。

## 测试一个版本变化

从列表打开详情并沿来源回查。更新简介后，旧 ID 仍应指向同一对象。遇到两个版本并列时，先确认训练实际使用的修订，再把该修订写进实验本；未确认的关系留给维护人补证。

## 工程依据

- [research-data-center-next/docs/data/README.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/data/README.md)
- [research-data-center-next/docs/provenance.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/provenance.md)
