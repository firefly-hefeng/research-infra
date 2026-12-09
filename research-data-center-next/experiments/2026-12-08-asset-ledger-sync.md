# 公库上传同步飞书台账：实现与测试记录

日期：2026-12-08（北京时间）。本地基线：`d4588b83be87b736b1684293c37c46e827b1bbf9`。本次代码保留为未提交工作区变更，没有 commit 或 push。

**结论：同步代码、本地回归和 101 的 Linux 隔离测试已通过；真实飞书记录的创建、更新和回读尚未完成，正式自动回写服务未启用。** 本文不把模拟接口通过解释为真实账号或应用已获授权。

## 已实现的流程

1. 成员按原路径完成公库上传、许可确认和固定版本发布。
2. Sounex Skill 的上传阶段用 `asset_check.py --request-ledger-sync` 检查结构、清单和文件大小，写入绑定版本与短元数据摘要的请求。资料卡核心字段变化后必须重新提交；不重复哈希大型载荷。
3. 内置 worker 将请求与创建幂等键先写入私有 SQLite，再调用飞书；新资源一行，新版本更新原行。同名人工行需管理员绑定原 ID。
4. 仅维护「平台资产ID」「平台入库信息」两列；新行另填主名称列。人工分类、名称修订和意见保留。入库信息是可读的多行说明。
5. 回读一致才置为 `synced`。API 与只读 MCP 按当前资料卡返回状态、版本、原记录 ID 和验证时间。权限失败、网络失败和不确定的创建结果均保留待办，不报告完成。

`asset_ledger.py` 提供 check/run/status。systemd 文件提供一分钟浅层元数据检查，不改变现有大扫盘周期；只计划在 101 启用一个写入者。配置、权限和处理方法见[部署说明](../docs/asset-ledger-sync.md)。

## 本地测试

共 **67 项通过，0 失败、0 错误、0 跳过**。最终 Skill 版本调整为 `2026.12.08.7` 后，14 项打包测试再次通过。

| 测试文件 | 数量 | 核验范围 |
| --- | ---: | --- |
| `tests/test_asset_ledger.py` | 22 | 创建、回读、重复提交、版本更新、人工字段保留、同名原行绑定、身份冲突、权限拒绝、限流、创建返回丢失、崩溃恢复、持久队列、单写入锁、撤回共享、元数据变化、Skill 请求、缺配置时待办保留 |
| `tests/test_shared_assets.py` | 3 | 公库采集、私有或链接入口排除、现有资料卡合并 |
| `tests/test_platform_mcp.py` | 16 | 原只读工具回归及新增回执的保留 |
| `tests/test_agent_access.py` | 5 | 原访问边界回归 |
| `tests/test_dataset_cards.py` | 7 | 资料卡、鉴权、真实本地 HTTP 查询回执、回执损坏时继续返回资料目录 |
| `skills/sounex-skill/tests/test_bundle.py` | 14 | 打包、离线依赖、来源清单、完整性和篡改拒绝 |

接口集成测试启动本地 HTTP 服务模拟飞书，真实走 urllib 请求、Bearer 认证、UUIDv4 client_token、记录查询、创建、更新、富文本回读。两次提交同版和一次更新版本最终只创建一条记录，人工列保留。该测试验证调用与恢复逻辑，不能证明飞书服务实际接收这些请求。

本地运行日志：`/tmp/sounex-ledger-local-tests-20261208.txt`。这是本次运行的临时日志，复现以测试源码为准。

## 101 的 Linux 测试

仅在 `/tmp/sounex-ledger-verify.mvYHeI` 展开本次代码，使用 `/data/services/miniforge3/bin/python` 运行 **22 项专项测试，全部通过**。模拟 HTTP 服务仅监听回环地址，测试结束后关闭。`systemd-analyze verify` 检查 service/timer 文件返回 0。

服务器日志：`/tmp/sounex-ledger-linux-tests-20261208.txt`。生产门户、共享库原件、正式 Skill 发行目录和飞书真实记录未因这次隔离测试改变。服务器现有 Skill 为 `2026.12.08.6`；新版 `2026.12.08.7` 仅在本地构建，没有替换中央发行。

## 真实权限与写入测试的边界

- 101 网站登录应用 `cli_aa6808449c39dc1b` 可以获取 tenant access token。
- 用该应用解析目标知识库节点返回 `99991672`，缺少 wiki 节点读取相关权限。此结果仅证明节点读取被拒，**不能据此断言应用一定没有 Base 记录权限**；当前未取得目标 Base token，尚未对真实记录 API 完成读写核验。
- 用户表示可以使用自己的账号写入。已尝试连接已登录浏览器，但浏览器工具连续超时，未获取可操作会话，未读取或导出个人登录凭据，也未写真实表。
- 用户表示另有专用应用，但配置文件路径尚未提供。也尚未验证目标表的两列机器字段及高级权限。

下一步使用可用的账号会话或管理员提供的应用配置，确认 Base token、目标表和权限。先用明确命名的合成测试资源实际完成：新增一行 → 回读 → 更新同一行 → 回读 → 重复提交 → 确认原记录 ID 与人工列不变。只有这些实测通过，才启用正式 worker 和发布新版 Skill。成员会话的手动写入通过也不能替代无人值守 worker 的应用凭据测试。

## 对应代码摘要

| 文件 | SHA-256 |
| --- | --- |
| `asset_ledger.py` | `dfafcf7c5f1e888dd8f089e9c92aa52829c3cd20aa241dda94445a627f4fcce5` |
| `shared_assets.py` | `1f59d368327a7e7a83ffb574bb9e1ca0c0053cf3656965f68d64bb1af36fd58b` |
| `resource_library.py` | `32e60114879e03160800920cccdb6b80b48f2a8a1bda337580548953791fed2b` |
| `skills/sounex-skill/scripts/asset_check.py`（仓库根路径） | `72736d182378ee16220738ec68334b2273035fa4b46450cf84401ecb25367959` |

复现命令（前五组在 `research-data-center-next/`，打包组在仓库根）：

```sh
python3 -m unittest discover -s tests -p 'test_asset_ledger.py' -v
python3 -m unittest discover -s tests -p 'test_shared_assets.py'
python3 -m unittest discover -s tests -p 'test_platform_mcp.py'
python3 -m unittest discover -s tests -p 'test_agent_access.py'
python3 -m unittest discover -s tests -p 'test_dataset_cards.py'
python3 -m unittest discover -s skills/sounex-skill/tests -p 'test_bundle.py'
```

## 2026-12-09：双机配置查找与真实权限复测

用户要求复测自动回写，并查找服务器上已有的专用应用配置。结论仍是：**同步实现与隔离测试通过，真实台账写入未验收，正式回写服务未启用。** 12 月 9 日的资源卡与磁盘页面部署没有启用该写入能力。

检查了 101、47 的 `/etc`、`/opt`、`/data/rmp`、科研服务状态目录、`/data/services/wuwangwo` 与 rmp/root 的常见 Agent 配置目录，并核对 systemd 引用的环境文件及 root/rmp 进程中的飞书环境变量。按目录深度和单文件 512 KiB 限制读取配置文本，没有扫描数据集、模型载荷、训练产物或读取个人浏览器凭据。101 筛查 17,125 份配置候选，47 筛查 466 份；不据此声称扫描过服务器所有文件。

| 对象 | 实际结果 |
| --- | --- |
| 101 已配置飞书应用 | `/etc/research-platform-auth.json`，应用 `cli_aa6808449c39dc1b`；它用于现有网站登录。配置由 root 控制，密钥未输出或复制到仓库。 |
| 其他专用应用 | 两台机器所查配置及运行环境中未找到。另一个项目的 Artisan Agent 部署脚本引用飞书 CLI，但其指定的配置目录、服务和 CLI 在这两台机器上未部署，不能当作可用凭据。 |
| 实际获取应用 token | 飞书返回 HTTP 200、`code=0`。token 只在验证进程内使用。 |
| 实际读取目标知识库节点 | 返回 HTTP 400、`code=99991672`，要求 `wiki:wiki`、`wiki:wiki:readonly`、`wiki:node:read` 中的任一应用身份权限。最小的节点读取权限为 `wiki:node:read`。 |
| 目标总表写权限 | 未取得 Base `obj_token`，未对目标表执行真实新增、更新和回读；不能把节点权限失败扩大解释为已经核实所有表权限。 |
| 正式 worker | 未安装 `research-asset-ledger.service/timer`，`/etc/research-asset-ledger.json`、`.env` 和正式队列目录均不存在。 |
| 中央 Skill | `/data/share/tools/sounex-skill/current` 仍为 `2026.12.08.6`，尚无 `--request-ledger-sync` 参数；本地 `.7` 未发布。 |
| 当前共享目录声明 | 只读检查 78 个一级资源入口，17 个有声明，0 个带有效台账同步请求。没有把既有目录自动登记进飞书。 |
| 逻辑复测 | 本地与 101 Linux 各运行 22 项专项测试，全部通过。覆盖上传标记、创建、原行更新、人工列保留、回读、重复提交、权限失败和创建结果不确定时的恢复；飞书 HTTP 由隔离测试服务模拟。 |

真实权限报告保存在 101 `/tmp/sounex-feishu-permission-20261209.json`；双机脱敏配置查找报告各自位于 `/tmp/sounex-feishu-config-scan-20261209.json`。Linux 日志为 101 `/tmp/sounex-ledger-recheck-linux-20261209.log`，本地日志为 `/tmp/sounex-ledger-recheck-20261209.log`。这些临时文件不替代仓库中的复现测试。

后续需要应用管理员开通目标节点读取权限，或直接提供已核实的 Base token 配置；同时授予目标总表的记录读取、新增、更新权限并将应用加入协作者。取得有效配置后，仍须核对两列机器字段、部署回写 worker 和新版 Skill，再用明确标记的合成资源完成新增、更新同一行、回读和重复提交验收。本轮飞书写入次数为 0，生产服务保持正常，未提交或推送 Git。
