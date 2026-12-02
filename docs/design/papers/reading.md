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

## 证据单位与缓存身份

读取原文时保留分页标记，将解读与论文 ID、PDF 哈希和页码关联。正文、表格、补充材料与 OCR 摘录各有来源。打开缓存时先确认对应版本，必要时按单篇重读。

## 精读报告交付内容

方法描述给出输入、输出、核心假设和复现条件。结果描述写明任务、数据划分、评价指标、基线和限制。引用时保留页码，模型推断与作者原文分别表述。图表读数不足时列出缺项。

## 错误恢复

无文本层、受限原件和模型超时分别处理。核查原件权限与页码，可重试该篇解读。更新后用原文核查两处引文，并确认收藏、笔记、分类及先前可读记录仍可定位。

## 工程依据

- [paper-library-next/skills/paper-curator/references/insight-contract.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/skills/paper-curator/references/insight-contract.md)
- [paper-library-next/README.md](https://github.com/firefly-hefeng/research-infra/blob/main/paper-library-next/README.md)
