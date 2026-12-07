# 数据集、模型和 Bench 入库
首次配置时对个人 Agent 说「配置 data/share/tools/sounex-skill」。配置后可直接说「把这批已授权的数据放入实验室共享数据集库，核对正式版本和资料卡」。
## 选择正式路径
数据集使用 [/data/share/datasets](intake/datasets.md)，模型使用 [/data/share/models](intake/models.md)，评测基准使用 [/data/share/bench](intake/bench.md)。三个根目录的 README 与上述规范一致。
## 发布与查询
先查现有条目，核实来源、许可和共享范围。在同一库根暂存并核验新版本，写入人读 README 和 sounex-asset.json。新数据及模型还需逐文件清单和版本化载荷目录。发布后按名称查稳定 ID，再按该 ID 核对详情、资料卡和版本位置。已有条目没有可核实的实际位置时，标明缺口并向维护人核实。后台每五分钟刷新已完成的资源说明。
## 历史交接
旧 incoming 保留正在使用的项目路径、获准范围待核的材料、下载断点及兼容链接。新资产直接放入对应的正式库。遇到许可、归属及同名版本疑问，请联系何锋、严梓诚。
