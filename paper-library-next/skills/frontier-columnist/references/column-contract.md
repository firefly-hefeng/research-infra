# 领域前沿专栏输出契约（Column Contract v1）

后端 Stage 3.5 专栏主编器（`paperlib/frontier_curator.py`）与外部 Agent 均须返回单个合法 JSON 对象（不含 Markdown 代码围栏）。所有引用编号 `F1..Fk`（领域前沿文献）、`R1..Rm`（代表性文献）、`N1..Nn`（领域资讯与开源）必须严格来自输入素材清单。

## JSON 字段规范

```json
{
  "headline": "16-28字简体中文新闻式主标题，直指本期核心变化或核心追问",
  "subheadline": "18-40字副标题，交代覆盖的关键脉络或对照维度",
  "short_label": "6-10字短标题，供首页右侧与切换条显示",
  "summary": "45-85字高密度导语，供首页封面卡片呈现，概括本期跨文献核心结论",
  "tldr": [
    "30秒速览要点 1（含 [F1] 等真实编号，24-55字）",
    "30秒速览要点 2（含 [F2] / [R1] 对照）",
    "30秒速览要点 3（点明工程可用性或局限边界）"
  ],
  "sections": [
    {
      "heading": "小节标题（8-18字，围绕研究问题而非论文名）",
      "body": "120-260字深度综合正文，串联多篇素材讲清因果、方法差异与权衡取舍，使用 [F1] [R1] [N1] 内联引用",
      "cited_ids": ["F1", "F2", "R1"]
    }
  ],
  "comparison_rows": [
    {
      "ref_id": "F1",
      "focus": "研究问题或任务场景（<=28字）",
      "cohort_or_data": "队列/语料规模（严格按原文，未披露写「原文未披露」）",
      "breakthrough": "核心发现或基线定位（<=40字）",
      "open_resource": "期刊原文 / 开源权重 / 站内精读 / 原文未披露"
    }
  ],
  "team_takeaways": [
    "给 Sonic Lab 实验、评测或临床转化的具体可落地建议 1（<=60字）",
    "建议 2（<=60字）"
  ],
  "frontier_notes": {
    "F1": {
      "takeaway": "一句话核心结论（<=45字，禁止复述标题）",
      "team_usage": "团队怎么用（<=40字）",
      "caveat": "边界与局限（<=40字）"
    }
  },
  "representative_notes": {
    "R1": {
      "role_statement": "为何它是本方向必读/必对代表作（<=45字）",
      "contrast_with_frontier": "与本期前沿的关系或演进对比（<=45字）"
    }
  }
}
```

## 后端硬校验门禁

1. **ID 真实性校验**：`cited_ids`、`comparison_rows[].ref_id`、正文与 `tldr` 中出现的 `[F#]`/`[R#]`/`[N#]` 以及 `frontier_notes`/`representative_notes` 键名必须全部存在于本次输入映射；非法 ID 强制剔除。
2. **数字溯源校验**：`headline`、`summary`、`tldr`、`sections[].body`、`comparison_rows` 中的百分比与样本量数字必须能在输入素材原文（标题+摘要+元数据）中溯源；首次违规触发 1 次纠错重试，二次仍违规则降级为确定性结构汇总。
3. **不可变元数据保护**：文献的真实标题、作者、年份、日期、DOI、URL、引用数、入库状态与团队 Star 数均由后端从数据库与权威信源回填，模型输出不得覆盖。
