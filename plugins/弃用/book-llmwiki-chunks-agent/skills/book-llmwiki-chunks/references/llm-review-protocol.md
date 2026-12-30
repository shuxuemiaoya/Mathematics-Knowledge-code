# LLM 审核 JSON 协议（v2 · `book-llmwiki-chunks v3`）

所有语义边界、课时层级树、概念/公式提取、安全内链与 Critic Lint 决定均由大模型通读编号原文与召回信号后产出 JSON，并绑定上游产物 SHA-256 与 `review_method: "llm"`。

## 1. `structure-review.json`（PageIndex 目录与课时树）

结构保持与 `chunks-structure-review/v1` 兼容；鼓励将包含多个大教学主题的节拆分为清晰课时（或由 Pass 2 的 `lesson_layouts` 做嵌套子专题）。


`structure-job.json.exercise_return_candidates` 提供“练习标签→后续例题”的非语义候选（完整行号，不截断）。若同一已声明 `lesson.content_range` 跨越候选，必须逐项填写以下审核；目标不同则拆分为独立课时，不能填写虚假的同目标理由。没有情境引入不影响新建课时。结构门禁仅校验审核存在、身份与范围，不代替 LLM 决策。

```json
"lesson_boundary_reviews": [
  {"signal_id": "SIG-LB-120-132", "decision": "same_learning_objective",
   "lesson_key": "lesson-1", "learning_objective": "具体且相同的学习目标",
   "rationale": "通读练习前后原文后，说明后续例题为何仍在完成同一目标。"}
]
```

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

## 5. 原习题分组与原栏目元数据

`chunk-decisions.json.exercise_layouts[page_key]` 可为节习题集、章习题集或 `<lesson_key>:practice` 声明有序块。`heading` 必须带 `level`（2/3/4）、与冻结源一致的 `text` 和准确 `source_line`；`embed` 只引用该页 Q 的 local ID。所有题目恰好一次且保持源序；禁止用脚本猜测“复习巩固”等分组边界。

P 可保留 `source_activity_label`（例如原书 `文献阅读与数学写作*`）与 `source_activity_optional`（星号所示可选性）；用于文件名前缀的 `activity_prefix` 不含星号。标题与可选性分别透传至 Markdown、结构报告及下游。

## 6. 完整 K 的独立性与课堂源序

同一数学目标被活动或例题穿插时，完整 K 身份可以保留，但必须在 `teaching_excerpts` 中逐项声明 `LX...`、父 `knowledge_local_id`、`lesson_key`、显式 `source_ranges`、精确 `source_sha256` 及审读理由，并在 `lesson_layouts` 的真实源位置引用。每个视图不能跨 P/Q/A 或活动标题，全部父 K 有效源行由视图及已绑定提示恰好覆盖一次，且完整父 K 不再同时嵌入该课。缺少完整证据继续触发最新 D5。

纯方法旁注可以通过 `tip_consumptions` 声明 `tip_local_id`、`knowledge_local_id`、`lesson_key`、`source_ownership`（`knowledge-owned` / `exclusive`）、`source_ranges`、`source_excerpt` / `source_sha256`、`tip_body_sha256` 及理由。独占 T 只能消费尚无其他主干归属、属于该课范围的纯提示源行；不能作为吞并活动、漏盖正文或提前呈现后文的途径。

若独立 K 缺少只在前置 P 中出现的必要条件，只允许 `context_source_ranges` 从同课同 scope 的明确 P 精确复制既定前提或完整公式块：`source_parent_problem_id`、`source_range`、Unicode 码点 `[start,end)` 的 `char_range`、完全相同的 `excerpt` / `excerpt_sha256`、`role: givens` 和理由。`independence_review.context_required` 与 `required_context_sha256` 同步声明。上下文不得含设问、活动标题、改写或补造条件；不参加主干覆盖。语义提取与完整 K 落盘共用严格切片。课堂用不带复制上下文的源讲解视图，让原 P 前提只出现一次。

## 7. 分类与连续性补充字段

参见[源边界复核规范](source-boundary-review.md)：`chunk-decisions.json.continuity_groups` 声明连续嵌入的 `lesson_key`、`local_ids` 与 `rationale`；`inline_anchors[].anchor_scope` 可为 `prose`（默认）或 `statement`（完整含行内公式的源句）。语义复核对 R/T 候选也逐项问责，遗漏写入 `gleaning-job.json.unaccounted_annotation_count` 与各知识点的 `unaccounted_annotation_signals`；真正 R/T 漏提通过 `upstream_review` 回修切分产物，误报由 LLM 显式解释。

`parallel_definition_clause` 带精确分句 `excerpt` 与相对源行的半开字符范围 `char_range`，不能由其他分句的行覆盖自动核销。`lint-review.json.view_boundary_verdicts` 对短 LX 逐项声明 `view_local_id`、`decision` 与 `rationale`；仅有总体 `passed` 不能放行未复核的短尾页。

## 例题主导课时与引出关系

`lesson_layouts` 可只嵌入 `question_role: worked-example` 的 Q、后置 P 与提示等而没有独立 K。`teaching_sequence` 沿用 `worked-example` 角色，课时 `knowledge_local_ids` 允许 `[]`。示例关系：

```json
{"type":"motivates","from_local_id":"LQ_example","to_local_id":"LK_following","evidence":{"source_range":[120,138],"rationale":"该例题提出并验证方法，后文独立讲解明确抽象为知识目标。"}}
```

此关系只在真实后继 K 存在时填写；例题 `相关知识点` 是应用关联，`引出知识点` 是引出关联。不得为了填写关系将整个例题本身复制或改归为 K。
