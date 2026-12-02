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

## 原件、持久库与索引

PDF 到达待整理目录后先扫描登记，再提取题录和分页文本。本地库在 PAPER_ROOT 下保存原件与 SQLite 状态；已归档原件用内容 SHA-256 形成稳定身份。题录来源、作者原文和使用许可随条目保留。

## 重复与版本

字节相同的 PDF 可按内容身份回查。作者手稿与出版社排版即使 DOI 相同也可能有不同哈希和页码；需要保留版本关系。仅有题录的候选不具备全文证据。

## 读写接口与抽查

成员通过 /papers/api/catalog 检索题录，通过详情入口读取可用原件。管理员在整理工作区扫描或处理材料。用一份限阅 PDF 验证题录与原件的访问差别，再检查目录导出是否保持原 ID。

## 工程依据

- [paper-library-next/README.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/README.md)
- [paper-library-next/skills/paper-curator/SKILL.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/skills/paper-curator/SKILL.md)
