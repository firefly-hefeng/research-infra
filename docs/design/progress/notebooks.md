# 训练追踪与成员电子实验记录本

进度管理中心 · [中心设计](README.md) · [打开管理平台](https://rmp.wuwangwo.top/progress/#team)

## 负责的问题

同一实验在何处运行、用了什么数据和代码、哪些指标有原始证据？

## 输入、处理与输出

成员在登记目录接入 lab-mlflow，管理端发现运行，归档指标历史、原生数据输入、产物与成员手记。每个项目可按成员展开实验本，并回到原始运行和 Jupyter 记录。

## 权限与解释边界

现网 47 经本机入口转发至 101。双独立追踪站、站外受控接入、多站采集和专用 DeepSeek 解读见目标设计与验收门槛。缺失字段标明未记录。

## 验收方法

从一条关键指标回查项目、成员、运行、代码版本、数据划分和产物。核对训练端短期断开管理端时仍能按当前站点能力保存记录。

## 项目绑定、训练与成册

成员在已登记目录请 Agent 接入 lab-mlflow。绑定记录保存项目身份，实际执行成员决定归档对象。训练沿用项目入口；管理端读取运行元数据、指标历史、数据输入和产物目录，生成可下载的 Jupyter 记录。

## 运行身份与条件

阅读一次运行应能看到来源站点、Run ID、终态、Git 修订、参数、数据划分、环境和实际记录的指标。恢复训练写明父运行或原 Run ID；仅一个来源报告的数据，不补写未记录的模型或划分。

## 服务边界与验收

101 和 47 当前都通过本机团队入口写入 101。两站独立存储及实验本专用模型整理属于目标架构。用普通成员的真实入口核对项目、成员、曲线和原件，再从 Jupyter 记录返回 MLflow。

## 工程依据

- [research-progress-next/docs/eln-design.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/docs/eln-design.md)
- [research-progress-next/experiments/2026-12-02-lab-mlflow.md](https://github.com/firefly-hefeng/research-infra/blob/main/research-progress-next/experiments/2026-12-02-lab-mlflow.md)
