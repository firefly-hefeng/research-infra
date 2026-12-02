# 收录、题录与全文归档

文献管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/papers/)

## 负责的问题

一份 PDF 如何成为可追溯、可检索的团队文献？

## 输入、处理与输出

从成员上传、待整理区或开放来源接收文献。整理器读取原文，提取题录和证据，经校验写入 SQLite，并关联论文 ID、原件和内容哈希。仅有题录的记录保留该状态。

## 权限与解释边界

原件权限由其入库许可及限阅设置决定。成员专题中的选择、私人标签和团队分类分别保存；导出目录的 JSON 引用原件，不携带 PDF。

## 验收方法

按 DOI 或标题找回一篇归档论文，沿详情核对作者、原件可见性和证据页；重复提交应能识别已有论文。

## 工程依据

- [paper-library-next/README.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/README.md)
- [paper-library-next/skills/paper-curator/SKILL.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/skills/paper-curator/SKILL.md)
