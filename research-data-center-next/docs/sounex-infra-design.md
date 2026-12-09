# Sounex 科研基础设施设计导读

在 101 或 47 的本人账号配置一次后，直接向 Agent 说明研究目的即可。Agent 先查询相关数据、模型、Bench 和团队项目的摘要，需要核对结论时，再按稳定编号读取来源、版本、许可和评测协议。目录里能查到一份材料，并不表示已获准读取、训练或发布。

已接入追踪的训练由实际进程写入 MLflow。只有归属核实后的团队运行才关联项目与成员实验本，可凭 Run ID 回查指标和产物。归属未确认的运行留在服务器账号内。后台持续采集获准证据；成员在日报或周报提交页点击「自动撰写」后才生成可编辑草稿，核对后另行提交。

完整架构、四中心职责、接口边界和文书维护位置见[持续更新的总设计（GitHub 主分支）](https://github.com/firefly-hefeng/research-infra/blob/main/docs/design/sounex-platform.md)，访问遵循仓库权限。配置、入库和实际操作见[实验室成员指南（飞书）](https://wcn5kauqqbj1.feishu.cn/wiki/El84wB0wSij7UbkEUReczai0no0)，沿用知识库权限。
