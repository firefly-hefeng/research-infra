# 飞书数据台账与来源映射

数据管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#data-platform)

## 负责的问题

如何更新申请进度，同时保留服务器目录的独立身份？

## 输入、处理与输出

数据台账同步读取公司数据与申请记录，使用飞书原记录 ID 保持稳定关联。服务端校验条目和时间，在门户显示分类、申请进度和原表入口。服务器条目保留独立的资产身份。

## 权限与解释边界

该台账维护数据申请。团队模型能力主表维护项目分类。来源变化分别由两条同步流程处理，修改项目层级不会重命名数据目录。

## 验收方法

核对同一台账记录的名称、研究用途和进度；上游不可读时检查最近成功时间，恢复后再校验记录数。

## 主数据和表间关系

公司数据与申请台账负责名称、研究用途、办理进展及原记录地址；资料目录负责实际可用位置和版本。平台通过来源身份关联两者。团队模型能力主表负责项目层级，属于另一条同步链。

## 一次更新的边界

维护人修改原记录，读取程序按记录 ID 刷新快照。前端将观察时间与内容一同展示。名称相同或主题接近只构成核对线索；合并资产需核实来源、许可与版本。

## 异常与读者验证

当同步授权失效或字段结构改变时，查看最后成功时间和原表。取一条已获批和一条仍在申请的记录比较页面状态，检查原件下载或共享仍按各自许可执行。

## 工程依据

- [research-data-center-next/docs/feishu-library-sync.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/feishu-library-sync.md)
- [research-data-center-next/docs/resource-directory.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/resource-directory.md)
