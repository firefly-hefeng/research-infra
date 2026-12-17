# 每周成果汇总的证据覆盖与失败保护

2026-12-17 · 工程验证 · 独立 Ubuntu 临时目录

## 问题与输入

12 月 14 日的失败回执仅记录 `ValueError`，无法从该回执辨别失败环节。本轮用合成输入验证失败分类、纠正机制及发布保护。测试不读取线上原件，不调用远程模型，不将复现的任一种故障认定为历史故障的唯一原因。

基线为 `4e50353`，叠加 `research_weekly/results_agent.py` 与 `tests/test_results_agent.py` 本轮修订。测试使用现有项目、合成来源和模拟模型响应，复用本轮隔离的 Python 环境。输入、输出与版本指针均位于临时目录。

## 设计与观察

| 测试场景 | 观察结果 |
| --- | --- |
| 3 个在册项目，2 个有来源，另含未登记项目。正文预算为 40 字符 | 2 个有来源的项目各取 20 字符，分别来自 101 和 47。未登记项目不占预算 |
| 同一 ID 指向不同项目，或多个旧目录映射到同一项目 | 冲突来源整条排除。归并后相同的来源只计一次 |
| 合成凭据出现在路径、截断位置之后或总览中 | 可疑来源整条排除。总览仍含受限标记时，模型调用次数为零 |
| 首次引用了被预算截掉的原文，第二次引用可见片段 | 仅纠正一次，第二次通过。纠正请求未带入首次模型回复 |
| 引文两次不符、跨项目引用、模型异常、输入变化 | 失败保留原版本。跨项目引用不重试。模型异常正文、原始引文和文件路径不写入失败回执 |
| 最优说明为空或结构不符合约定 | 仅对明确表示无法判断且有结论和原文依据的项目补充固定的弃判说明。其他情况与缺失结论分别记录错误，最多一次纠正 |
| 编号片段、混合格式和跨项目片段 | 服务端用当轮原文还原引用。保持空格、换行与标点。拒绝越界编号、同时提供编号与改写引文、借用其他项目的编号。新收录的引文不超出实际入选正文 |

服务器实测与上述合成测试分开记录，见[全平台复核记录](../../research-data-center-next/experiments/2026-12-17-release-review.md)。

## 核对回执

`registered_projects` 为审阅基线内的项目数量，`eligible_projects` 统计筛选后有来源的项目，`prompt_projects` 统计实际入选项目。三者均不同于模型更新的项目数 `projects_updated`。字符预算只计入选正文，不包含路径、项目资料和请求结构。

`excluded_sensitive`、`excluded_ambiguous` 和 `excluded_unregistered` 分别记录受限来源、归属冲突及未登记来源的排除量。模式匹配不能保证发现所有敏感内容。发生 `restricted_prompt` 时，应由维护者在授权环境核对源材料和可见范围，不要把原文或凭据复制进聊天和日志。

失败时读取 `stage`、`error_code`、`attempts` 与可选的 `retry_code`。若 `stage` 为 `validate_response`，先排查引文和项目归属。若为 `model`，核对服务可用性和授权。若为 `read_inputs` 或 `parse_inputs`，检查登记文件和压缩快照完整性。若为 `build`，检查审阅基线、图像和发布目录。保留上一版和原始来源，不放宽引文校验。

## 复现

在模块根目录执行以下测试。本轮 **42 项通过**，另有 7 个子检查通过。

```sh
python -m pytest -q --tb=short -p no:cacheprovider \
  tests/test_results_agent.py tests/test_results_deploy.py \
  tests/test_period_reports.py::test_snapshot_source_must_belong_to_its_node \
  tests/test_build_results.py tests/test_results_scan.py tests/test_direction_card_edition.py
```
