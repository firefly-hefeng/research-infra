# 本地页面开发

[平台架构与线上边界](../docs/design/README.md) · [服务器运行规范](../docs/guides/run-management.md)。本地开发入口用于联调与演示。

在仓库根目录运行（Windows / Python 3.11）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r research-progress-next/requirements.lock.txt tzdata
powershell -ExecutionPolicy Bypass -File dev/start.ps1
```

[本地工作台](http://127.0.0.1:18081/) 的六个一级入口共用侧栏和浏览器历史。`/progress/` 和 `/papers/` 下的旧书签仍能定位到原页面。只监听本机，无线上飞书登录，也不连接生产数据。模块端口 8765、8766、4186 必须空闲。

启动后可用 `node dev/check_workspace_navigation.cjs` 验证六个一级入口互切、团队进度下的实验记录本、刷新、前进后退、旧书签和草稿保留。该检查读取本地站点，不提交表单。Playwright 可通过 `RESEARCH_PLAYWRIGHT_MODULE` 指定，浏览器可通过 `RESEARCH_BROWSER_EXECUTABLE` 指定。

页面直接读取 `research-data-center-next/static/`、`research-progress-next/web/` 和 `paper-library-next/web/`；HTML/CSS/JS 修改后刷新即可，Python 修改需要重启进程。仓库与线上版本存在差异，本地不是生产服务器的完整镜像。

`.local-dev/` 保存本地数据库、演示成员、报告、论文库和日志，不纳入 Git。论文库初次创建时为空，可在文献页上传 PDF。开发入口以固定的本地成员测试 Star、私人标签和专题。资源和算力页面展示仓库自带的元数据快照。分类精读可按[文献模块说明](../paper-library-next/README.md)接入同机模型，自动调度默认关闭。原有论文整理流程的 PDF 文本提取需要 Poppler。

`windows_locks.py` 仅由本地启动器注入到 Windows 子进程，使用真正的 Windows 文件锁。周报的原子写入显式保留 LF 换行，避免 Windows 转换为 CRLF 后重复提交误报冲突；Linux 行为不变。Linux 共享数据入库及冷备任务不在本地启动。

停止：`powershell -ExecutionPolicy Bypass -File dev/stop.ps1`（会核对进程命令后再停止）。重启先停止再启动。也可以前台运行 `.venv/Scripts/python.exe dev/run.py`，使用 Ctrl+C 统一停止。
