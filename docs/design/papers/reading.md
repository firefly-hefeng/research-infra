# 全文精读、导读与证据页

文献管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/papers/)

## 负责的问题

怎样让解读可反查，并避免同篇论文被反复处理？

## 输入、处理与输出

系统提取 PDF 分页文本。导读引用保留页码与来源；按配置启用的全文精读生成结构化结论、方法、评测与局限，成功后保存供后续阅读。单篇重读与整体入库分开触发。

## 权限与解释边界

来源受限、扫描件 OCR 和图表读取不足时须明确标注。原文更新需核对哈希及旧解读适用范围。模型生成失败时可重试，阅读已有记录。

## 验收方法

抽查一条方法描述与一条关键指标，核对 PDF 页码、实验条件和引文；抽查限制访问论文的原件与衍生内容访问。

## 工程依据

- [paper-library-next/skills/paper-curator/references/insight-contract.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/skills/paper-curator/references/insight-contract.md)
- [paper-library-next/README.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/README.md)
