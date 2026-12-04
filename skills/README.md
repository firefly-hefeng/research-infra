# 跨平台科研工作流 Skill

`research-workflow/` 是四个平台共用的总入口，内部每个阶段有独立的 `SKILL.md`。阶段按任务选择加载，不要求每次读完或执行全部阶段。已有训练和文献 Skill 的维护位置仍在各自业务模块；构建包时复制原文件并记录摘要，不另外维护一套实现。

成员必须使用的阶段、检查频率与回执要求见[成员科研流程与 Skill 使用规范](../docs/guides/research-workflow.md)。代码位置与执行方式见[总入口](research-workflow/SKILL.md)。

## 使用与配置

在团队 101、47 服务器，用自己的账号运行 `python3 /data/share/tools/research-workflow/install.py` 即可安装。步骤、10 个阶段的调用示例和更新方法见[安装指南](../research-data-center-next/docs/skill-install.md)。安装器为总入口和阶段创建发现入口，保留旧发行及已有 lab-mlflow；与个人同名 Skill 冲突时停止。下一轮对话加载，必要时重新打开 Agent 会话。

在本仓库中，可以直接让 Agent 读取 `skills/research-workflow/SKILL.md`。分发到其他机器时，先用下方构建命令生成 ZIP，再解压并把完整 `research-workflow` 文件夹交给支持本地 Skill 的 Agent；不要只复制源码中的这个子目录，它仍引用仓库内的规范和依赖。

例如：“使用 research-workflow，在这个项目执行训练前检查”。总入口会读取对应阶段文件。子阶段也可以按文件路径单独加载；不同 Agent 是否自动发现嵌套 Skill，以其实际加载能力为准。

将 `assets/project-config.example.json` 复制到项目配置位置，填写实际成员、项目和路径；运行记录不要填示例身份。默认投递区是 `/data/share/incoming`，正式库为 `/data/share/datasets`、`/data/share/models`；可改配置适配其他 Linux 部署，但配置本身不授予目录权限。凭据继续由各服务原有机制提供，不写入配置或 Skill 包。

```sh
# 源码仓库或解压包内均可用；输出本次应读取的规范和依赖位置。
python3 skills/research-workflow/scripts/bundle.py context

# 检查 Skill 布局与配置，不会运行训练、上传文件或扫服务器。
python3 skills/research-workflow/scripts/bundle.py validate
python3 skills/research-workflow/scripts/bundle.py check-config /path/to/project-config.json
# 训练前还要填写 checkpoint 保存、容量与恢复策略。
python3 skills/research-workflow/scripts/bundle.py check-config /path/to/project-config.json --training

# 校验阶段回执的结构；此命令不验证证据真实性，也不是发布/训练授权。
python3 skills/research-workflow/scripts/bundle.py check-receipt /path/to/receipt.json

# 在源码仓库构建自包含 ZIP；既有文件不覆盖。
python3 skills/research-workflow/scripts/bundle.py build --output /path/to/research-workflow-skills.zip
```

解压包的上述脚本位于 `research-workflow/scripts/bundle.py`，按实际目录调整命令。包内包含总入口、10 个阶段、规范、配置与报告模板、既有 Skill 的原样副本及来源清单。业务 CLI 和服务仍需部署：文献命令在真实 `paper_service_root` 运行；训练使用目标服务器已安装的 `lab-mlflow`。缺失时报告阻塞，不把依赖副本当成已安装服务。

## 维护与验证

只在 `docs/guides/research-workflow.md` 修改统一流程规范；原有 incoming、运行和 MCP 专题文档保留。修改规范、阶段或依赖后重新构建，并运行 `python3 -m unittest discover -s skills/research-workflow/tests -v`。测试覆盖依赖原样打包、离开仓库后的路径解析、损坏/缺失检测和回执拒绝条件。

此包不安装系统服务、不替成员启动训练、不自动删除 checkpoint，也不创建定时任务。需要组织级自动强制执行时，在真实训练入口或调度/CI 中接入并单独验收；成员当前必须按规范调用阶段 Skill 并保留证据。

`install.py` 是当前账号安装器。团队发行目录另有维护者生成的 `release.json`，记录相对 ZIP 路径和 SHA-256；成员只读该目录。离线安装可用 `python3 skills/install.py --archive /path/release.zip --sha256 <摘要>`。
