# 资料接收与审核发布

数据管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/#data-platform)

## 负责的问题

成员如何把一份新数据或模型交给其他人复用？

## 输入、处理与输出

提交者在 incoming 下建立自己的提交目录，附短 README，登记来源、版本、许可、联系人和完整性信息。授权维护人按入库协议检查，规则任务记录结果，再由管理员决定发布。

## 权限与解释边界

受控原件继续留在约定存储，门户只发布经核验的元数据和交付位置。权限不明、未传完或标注来源不清的提交留在接收状态。

## 验收方法

从接收状态找到当前步骤和待补材料；发布后核对登记 ID 能回到同一资料及其使用条件。

## 成员交付与后台接手

成员将 payload 与短 README 放入自己的 incoming 提交目录。说明包含来源、版本、用途、联系人和限制。传输结束后写明“传输完成”，停止修改并交接具体目录。后台接手人核查完整性后生成协议清单与 READY 标记。

## 审批和可恢复状态

通过接收状态查询区分待核验、规则处理和正式发布。许可不明时由资料负责人确认；处理失败时依据同一提交检查缺项，保留原 README 和清单。正常读取目录无需管理员凭据。

## 交接验收

对一条提交核对上传目录、原始清单和发布后的登记 ID。抽一件原件校验大小及摘要，并用普通成员身份检查目录可见性和原件许可是否吻合。

## 工程依据

- [research-data-center-next/docs/incoming-guide.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/incoming-guide.md)
- [research-data-center-next/docs/agent-protocol.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-data-center-next/docs/agent-protocol.md)
