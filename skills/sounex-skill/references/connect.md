# 在服务器配置 Sounex

在成员本人的 101 或 47 会话中告诉 Agent：

> 配置 data/share/tools/sounex-skill

这句话对应服务器共享盘目录 `/data/share/tools/sounex-skill`。从个人电脑发起时，使用成员已有且已确认服务器身份的 SSH 连接，在服务器端执行下列步骤。若未指定连接且已有多个可用目标，请成员选择 101 或 47。SSH 登录和凭据管理沿用成员现有设置。

## 在目标节点执行

进入成员自己的服务器会话，运行以下命令。已选定实际服务器项目时，可以在末尾附加 `--project-root /服务器上实际项目的绝对路径`。

```sh
/data/services/miniforge3/bin/python3 /data/share/tools/sounex-skill/configure.py --local
```

从个人电脑也可以发送一次远端命令，例如用本人现有的 101 连接别名：

```sh
ssh lab101 /data/services/miniforge3/bin/python3 /data/share/tools/sounex-skill/configure.py --local
```

别名随成员当前连接而定。后续查询、训练和 Agent 会话均在该服务器运行。配置器先核对 Linux 主机名和系统维护的节点登记，再验证发行包清单及本机回环 MCP `http://127.0.0.1:8772/mcp`。它只配置该服务器上当前账号的 Skill、Codex MCP 和适用的规则；当前版本不会在成员电脑注册 MCP、写入 Skill 或 AGENTS.md，也不收集 SSH 密码、私钥或令牌。已存在的个人电脑配置由成员自己管理。成员在另一台实验室服务器运行 Agent 时，核对该节点当前账号的配置。

Codex 命令不在非交互 SSH 的 PATH 时，配置器会检查成员自己的 ~/.local/bin 和 VS Code Remote 已安装的官方 OpenAI 扩展，在架构、属主及权限核对后使用其原生 CLI。配置完成须由该客户端实际读回名为 `sounex` 的同一回环连接。只有 Skill 目录或 AGENTS.md 不代表 MCP 已登记。

Codex 默认使用服务器当前账号的 `CODEX_HOME` 或 `~/.codex`，连接名为 `sounex`。已有同名但目标不同、已禁用或限制了概览工具的连接需成员核对。其他支持 MCP 的**服务器**客户端可追加 `--client generic`，按其需要指定 `--skills-dir`；随后在同一服务器客户端登记输出的回环 URL 并读取一次概览。

## 成员和项目规则

服务器维护成员全局规则的受管段。以后在该节点的新项目会话中可按需查三库、相关团队项目、Bench 和文献。项目规则只在核准的团队工作区，或成员明确选定且符合范围的本人新项目目录维护。含冲突标记、优先级更高的 `AGENTS.override.md` 或无法证实访问范围时，查看输出的 `agent_rules` 状态。个人电脑项目路径不能充当服务器项目根。

维护者在两台服务器对应成员身份下，针对已核准目录分别运行 `scripts/agent_rules.py --scope global|project --directory /已核准的目录 --check`，确认内容和权限后方可用同一范围的 `--apply`，完成后重复预检。已有手写内容、权限和未授权目录继续保留。

已配置成员在**新会话**直接提出研究问题即可。常规科研任务先读 `research_brief` 摘要，必要时取指定详情；已获准的训练自动使用同一次 MLflow 跟踪。无需改启动器或环境变量。旧会话的指引可能仍在上下文中，重新开会话后验证；跨节点和个人维护的副本分别以实际版本为准。

批量升级已有规则时，在已核准目标上以原属主运行 `scripts/agent_rules.py --scope global|project --directory /已核准的目录 --upgrade-existing --check`，核对状态后再用同参数的 `--apply`，最后复查应为 `unchanged`。没有旧受管段的目录会跳过，手改过的受管内容、冲突标记或权限问题留待成员核对。不要把未经登记的目录加入批量迁移，也不需要重配个人电脑。

## 完成判定

配置回执列出已核验节点、发行版本、包摘要、工具数、平台概览和规则处理状态。随后在同一服务器的 Agent 调用 `platform_overview()`，并按实际问题读取一张资产卡或一个项目上下文。客户端需要刷新时在原服务器账号新开会话。未确认归属的实验先按当前节点的 Linux 账号私有记录，确认项目和成员归属后方可发布到团队。训练在实际节点读取 `lab-mlflow status`，完成后按其记录范围及真实 Run ID 执行 `lab-mlflow verify`。

配置回执的 `capabilities` 分开列出服务公布的接口、当前客户端配置允许的接口、以及确实向回环服务发送成功的检查。概览、研究摘要和已命中资产的分章节查询分别验证。其他接口逐项标为未实查。若现有允许或禁用列表缩小了能力，保留成员原设置，标为 `degraded`。通用客户端的实际登记尚未读回会标为 `client_unverified`。看到 `ready` 仍需在新会话验证模型连接，并在本人 UID 下对具体原件核对读取权限。
