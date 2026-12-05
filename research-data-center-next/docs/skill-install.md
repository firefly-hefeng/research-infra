# 科研工作流 Skill：安装与使用

101、47 采用与 `lab-mlflow` 相同的团队安装方式：完整包统一放在 `/opt/research-workflow`，维护者为成员账号配置 Agent 发现入口。**已配置账号可直接在服务器上的 Agent 会话中说：**

> 使用 research-workflow，检查这个项目是否可以启动训练。

总入口和十个阶段都可以单独调用；若当前会话尚未发现，重新打开会话。安装不会自动启动训练或改变成员权限。

需要补装入口、修复本人发现链接，或尚未加入统一部署时，在 **101 或 47 服务器上，用自己的 Linux 账号**执行：

```sh
python3 /data/share/tools/research-workflow/install.py
```

无需 sudo 或模型密钥。安装器校验团队发行；存在同版中央安装时，只补齐当前账号的 `~/.codex/skills`、`~/.agents/skills`、`~/.claude/skills` 入口，不重复复制包。没有中央安装时使用个人版本目录。实际模型由 Agent 自身配置决定。

只使用一种 Agent 可加 `--client codex`、`--client agents` 或 `--client claude`。其他支持本地 Skill 的 Agent 可直接读取安装结果中 `root/SKILL.md`。

## 安装位置与更新

中央入口 `/opt/research-workflow` 指向 `/opt/research-workflow-releases/<发行摘要>/research-workflow/`。文件由维护者管理，成员可读；各 Agent 目录内是指向中央入口的软链接。维护者更新中央版本后，成员重新加载 Skill 即可使用，旧发行仍保留。

个人离线安装的完整包在 `~/.local/share/research-workflow/releases/<发行摘要>/research-workflow/`。迁入中央部署时保留这些旧版本。已有 `/opt/lab-mlflow` 和各账号的 `lab-mlflow` 入口保持不变。

安装日志若提示中央版本与共享发行不一致，请维护者完成两节点部署，不会悄悄复制另一个版本。新账号如果使用系统 `/etc/skel` 模板创建，会继承入口；通过其他方式创建账号时运行上述命令即可补齐。

已有同名个人 Skill、安装包摘要不匹配或已安装内容被修改时，安装器会停止并说明冲突，不覆盖用户内容。不要编辑发行包；项目配置与报告放在自己的项目下。

个人电脑不挂载共享盘时，用已有 SSH 权限取回发行目录中的 `install.py`、`release.json` 和其中指定的 ZIP，保持相对目录结构，执行 `python3 install.py`。也可指定离线包：`python3 install.py --archive /path/release.zip --sha256 <团队公布的摘要>`。安装器不保存账号密码。

## 首次配置

进入自己的项目，向 Agent 说：

> 使用 research-workflow，核对本项目的登记信息、成员身份和目录，生成项目配置。已有信息从 README 和项目记录读取，缺失项告诉我。

模板在安装包的 `assets/project-config.example.json`。填写实际项目目录、项目 ID、成员 ID、Linux 账号、节点、报告位置和业务服务路径。公共数据为 `/data/share/datasets`，模型为 `/data/share/models`，投递区为 `/data/share/incoming`。不要写入密码或模型密钥；训练前还须声明 checkpoint 保存、数量/容量预算、恢复与保留策略。

团队服务器下文的 `<包目录>` 可直接使用 `/opt/research-workflow`；个人安装则使用安装结果中的 `root`：

```sh
python3 <包目录>/scripts/bundle.py validate
python3 <包目录>/scripts/bundle.py check-config /path/project-config.json
python3 <包目录>/scripts/bundle.py check-config /path/project-config.json --training
```

这些命令检查结构，不代替实际权限、空间、训练和服务验证。

## 每个阶段怎么调用

| 场景 | 对 Agent 说 | 应得到什么 |
| --- | --- | --- |
| 新建或接手项目 | 使用 lab-project-init，核对并配置这个项目 | 真实身份、目录与交接记录 |
| 整理论文 | 使用 lab-literature，整理指定论文并记录原文依据 | 论文状态、阅读范围与页码证据 |
| 找数据和模型 | 使用 lab-resource-prepare，检查公共库可复用版本 | 固定版本、路径、许可和缺口 |
| 提交共享资料 | 使用 lab-asset-submit，准备指定资料的 incoming 交接 | payload、五项 README、待接手状态 |
| 管理员入库 | 使用 lab-asset-publish，核验提交并准备发布计划 | 精确摘要、目标版本、授权和发布回执 |
| 训练前检查 | 使用 lab-training-preflight，检查这条训练命令 | 输入、代码、挂载、空间、保存策略结论 |
| 接入训练记录 | 使用 lab-training-run，为实际入口接入 lab-mlflow | 入口、Run ID、指标和回读证据 |
| 训练结束或失败 | 使用 lab-training-closeout，核对运行和恢复点 | 终态、产物、恢复验证与保留建议 |
| 写周报 | 使用 lab-progress-report，按这些证据整理本周进展 | 报告、证据、阻塞与下周计划 |
| 每周自查 | 使用 lab-project-review，检查我这个项目的代码和大文件 | 问题、建议、负责人和复查日期 |

也可说“使用 research-workflow，做训练前检查”，由总入口选择阶段。成员须在适用阶段实际执行并留回执；每周至少一次项目自查，不能只安装不使用。安装器不会自动创建每周 Agent 定时任务。

## 业务环境与权限

训练复用服务器现有 `lab-mlflow`；文献复用实际文献服务。依赖副本是指令和源码，不代表业务服务已部署。普通成员调用管理员阶段不会获得发布权限。缺环境必须如实报告；MCP 保持只读。

文件树扫描成员工作目录、成员共享目录及 `datasets`、`models`、`incoming`。系统、运维及未登记目录不扫描、不展示；成员目录中的 checkpoint、缓存和备份仍计量。每天北京时间 02:00 一轮；上轮未完成则跳过新一轮。扫描元数据，不对整盘大文件反复计算 SHA-256。

[成员使用规范](https://github.com/firefly-hefeng/research-infra/blob/main/docs/guides/research-workflow.md) · [源码与打包说明](https://github.com/firefly-hefeng/research-infra/tree/main/skills) · [入库指南](incoming-guide.html) · [文件树维护](storage-tree.md)
