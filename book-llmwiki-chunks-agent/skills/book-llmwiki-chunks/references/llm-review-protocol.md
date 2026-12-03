# LLM 审核 JSON 协议（v2 · `book-llmwiki-chunks v3`）

所有语义边界、课时层级树、概念/公式提取、安全内链与 Critic Lint 决定均由大模型通读编号原文与召回信号后产出 JSON，并绑定上游产物 SHA-256 与 `review_method: "llm"`。

## 1. `structure-review.json`（PageIndex 目录与课时树）

结构保持与 `chunks-structure-review/v1` 兼容；鼓励将包含多个大教学主题的节拆分为清晰课时（或由 Pass 2 的 `lesson_layouts` 做嵌套子专题）。

## 2. `chunk-decisions.json`（LumberChunker 切分 + LLM 自主 `lesson_layouts`）

在 v1 字段基础上，v2 新增三项可选但推荐的核心能力：

```json
{
  "schema_version": "chunks-decisions/v2",
  "structure_final_sha256": "<sha256 of structure-final.json>",
  "raw_markdown_sha256": "<sha256>",
  "review_method": "llm",
  "inline_heading_lines": [255, 293, 375],  // 仅限小节过渡短标题；严禁填入 ## 思考/探究/观察/问题 活动标题行！
  "atoms": ["... K / P / Q / A 仅声明 source_range 或 source_ranges，零改写正文 ..."],
  "conventions": ["... R 约定与规定 ..."],
  "tips": ["... T 小提示 ..."],
  "lesson_layouts": {
    "lesson-1.1.1": [
      {"type": "heading", "level": 2, "text": "情境引入与思考"},
      {"type": "embed", "local_id": "LP_sec11_intro"},
      {"type": "heading", "level": 2, "text": "知识讲解"},
      {"type": "heading", "level": 3, "text": "集合的表示方法"},
      {"type": "heading", "level": 4, "text": "情境引入与思考"},
      {"type": "embed", "local_id": "LP_how_to_represent_set"},
      {"type": "heading", "level": 4, "text": "列举法"},
      {"type": "embed", "local_id": "LK_roster"},
      {"type": "heading", "level": 4, "text": "描述法"},
      {"type": "embed", "local_id": "LK_set_builder"}
    ]
  },
  "transition_dispositions": [
    {"signal_id": "SIG-Q-213", "reason": "已归入前置思考原子 LP_think_1"}
  ]
}
```

## 3. `semantics-review.json`（GraphRAG 多轮 Gleaning 语义提取 + `inline_anchors`）

使用 `schema_version: "chunks-semantics-review/v2"` 时，自动开启 **GraphRAG 严格 Gleaning 问责门禁**：`semantics-jobs.json` 报告的每一个 `formula_notation_signal` 与 `concept_definition_signal` 都必须在 `covered_signal_ids`（或原文行覆盖）或 `signal_dispositions` 中显式交代，否则自动产出 `gleaning-job.json` 阻断并触发 Pass 2 Gleaning 补全。

```json
{
  "schema_version": "chunks-semantics-review/v2",
  "chunk_final_sha256": "<sha256 of chunk-final.json>",
  "review_method": "llm",
  "knowledge_semantics": [
    {
      "knowledge_local_id": "LK_set_meaning",
      "focus": {
        "text": "元素具有确定性、互异性与无序性，常用数集记作 $\\mathbf{N},\\mathbf{N}^*,\\mathbf{Z},\\mathbf{Q},\\mathbf{R}$。",
        "excerpt": "把研究对象统称为元素"
      },
      "concepts": [
        {
          "local_id": "LC_element_set",
          "subtype": "concept",
          "title": "元素与集合",
          "excerpt": "一般地，我们把研究对象统称为元素（element），把一些元素组成的总体叫做集合（set）",
          "covered_signal_ids": ["LK_set_meaning:SIG-C-1"],
          "definition": "一般地，把研究对象统称为元素，把一些元素组成的总体叫做集合（简称为集）。"
        },
        {
          "local_id": "LC_common_number_sets",
          "subtype": "formula",
          "title": "常用数集及其记法",
          "excerpt": "全体非负整数组成的集合称为非负整数集",
          "source_atom_id": "LK_set_meaning",
          "covered_signal_ids": ["LK_set_meaning:SIG-F-10-12"],
          "definition": "非负整数集（自然数集）：$\\mathbf{N}$；正整数集：$\\mathbf{N}^*$ 或 $\\mathbf{N}_+$；整数集：$\\mathbf{Z}$；有理数集：$\\mathbf{Q}$；实数集：$\\mathbf{R}$。"
        }
      ],
      "// 说明": "若某公式/运算性质由同课时的后置问题或引导问题（problem_atoms）引出，可将 source_atom_id 设为对应 LP_* ID 并从该 problem 正文摘录 excerpt，严禁把问题段倒吸进知识点。",
      "inline_anchors": [
        {"anchor_text": "非负整数集", "target_local_id": "LC_common_number_sets"}
      ],
      "signal_dispositions": [
        {"signal_id": "LK_set_meaning:SIG-F-7", "disposition": "example_only", "reason": "仅具体例子 $4\\in A$，非通用公式"}
      ]
    }
  ],
  "relations": [
    {
      "type": "motivates",
      "from_local_id": "LP_how_to_represent_set",
      "to_local_id": "LK_roster",
      "evidence": {"source_range": [253, 259], "rationale": "共同引出集合表示方法之一：列举法"}
    },
    {
      "type": "motivates",
      "from_local_id": "LP_how_to_represent_set",
      "to_local_id": "LK_set_builder",
      "evidence": {"source_range": [253, 315], "rationale": "共同引出集合表示方法之二：描述法"}
    }
  ]
}
```

## 4. `lint-review.json`（Pass 4 · Karpathy Critic Lint，启用 `--require-lint` 时必填）

```json
{
  "schema_version": "chunks-lint-review/v1",
  "chunk_final_sha256": "<sha256>",
  "semantics_final_sha256": "<sha256>",
  "review_method": "llm",
  "status": "passed",
  "granularity_verdicts": [],
  "gleaning_verdict": "全部公式与概念召回信号均已 100% 问责且分类准确。",
  "pedagogical_flow_verdict": "已核对 transition_audit 与 knowledge_trailing_question_advisory，多目标引出关系完整且无后置思考倒灌进知识点。"
}
```
