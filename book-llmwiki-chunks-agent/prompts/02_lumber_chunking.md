# Pass 2 · LumberChunker 滑动窗口语义切分与教学流编排

你是资深数学教材切分专家。请逐窗口阅读 `chunk-jobs.json` 中的编号原文与附带的 `recall_signals`（召回信号），完成原子边界判定、教学流树编排（`lesson_layouts`）与约定/小提示提取，输出 `chunk-decisions.json`（`schema_version: "chunks-decisions/v2"`, `review_method: "llm"`）。

## 一、主干原子切分铁律（零改写原文）

1. **主干原子（`knowledge` / `problem` / `question` / `answer`）只能给行号切片**（`source_range` 或多段 `source_ranges`），严禁写入 `body`/`text` 改写原文；所有非空非排除行必须 100% 无遗漏、无重叠覆盖。
2. **知识点（`knowledge`）粒度黄金法则（Anti-Bloat + Anti-Fragmentation）**：
   - **防臃肿（Anti-Bloat）**：不要把 3–4 个大概念强行打包成一篇巨无霸知识点（例如不要把“集合含义 + 元素特征 + 属于关系 + 常用数集”或“子集 + Venn图 + 集合相等”囫囵吞枣混成一团而让学习目标失焦）；若它们在教学中各自承担独立的定义/判定任务，应拆分为边界清晰的独立知识点！
   - **防过碎（Anti-Fragmentation）**：不要把仅 2 行的例题后附注或纯书写约定（如“描述法中 $x\in\mathbf{R}$ 可省略”或“例1(1)说明列举顺序无关”）硬切为孤立的微型知识点——应将其保留在所属主体知识点（如 `集合的列举法表示`、`集合的描述法表示`）中，同时提取独立的 `约定-*` 或 `小提示-*` 卡片！
3. **教学过渡与引出/后置问题精准识别（解决 `pedagogical_transition_signals`，严禁跨例题倒灌 `思考`！）**：
   - 仔细审核窗口中每一个 `pedagogical_transition_signals` 信号与所有 `## 思考` / `## 探究` / `## 观察` / `## 问题` 活动栏目！
   - **核心案例（引出问题）**：`从上面的例子看到，我们可以用自然语言描述一个集合。除此之外，还可以用什么方式表示集合呢？` 这句话是典型的**方法总引出问题**，它同时引出 **列举法** 和 **描述法**（在 Pass 3 的 `relations` 中必须同时建立 `motivates -> 列举法` 与 `motivates -> 描述法`！）。
   - **核心红线（后置 `思考`/`探究` 严禁合并进 `knowledge`！）**：严禁把 `## 思考` / `## 探究` / `## 观察` 放入 `inline_heading_lines` 来剥离标签并将其正文塞入 `knowledge` 原子；也**严禁**让 `knowledge` 的 `source_ranges` 跨越中间的 `例 N` / 练习跳到后面把自检问题（如 `例 4` 后的 `## 思考：下列关系式成立吗？ (1) A∩A=A; (2) A∩∅=∅`）倒吸进知识讲解正文！
   - 即使该后置 `## 思考` 包含可提炼的公式或运算性质，也**必须**按原书位置切分为独立 `problem`（如 `问题袋/思考-...md` 放在对应 `例 N` 之后的 `#### 后置问题`），不可只为给 Pass 3 凑 `excerpt` 而破坏原子边界（Pass 3 已支持从同课时 `problem_atoms` 引用公式/性质原文摘录）。
   - 严禁把任何问题/过渡句错塞进前一个知识点末尾或例题解析末尾；`transition_dispositions` 禁止用来豁免处于 `## 思考`/`## 探究` 下的问题或末尾问句。
4. **例题解析双端边界审核（D1 零容忍）**：
   - 切分每道 `例 N` 时，先通读完整题干，再逐句核对解析尾界：回应题干的收尾留在 `answer` 内，之后出现的任何新性质、新定义、思辨注记、思考题或下一例题必须切出，并在 `tail_boundary_check` 写明具体行号理由。
5. **约定与规定（`R`）与小提示（`T`）同步提取**：
   - 结合 `convention_signals` 与 `tip_analogy_signals`，提取全部数学默认前提/规定/符号约定为 `conventions`，提取全部边注、生活类比、易错提醒与方法提示为 `tips`；两者正文必须语义独立自洽（展开 `上式`/`如图` 等指代）并通过 KaTeX 校验。

## 二、LLM 自主编排课时教学树（`lesson_layouts` —— 彻底告别硬编码模板！）

你可以在 `chunk-decisions.json` 中为每篇课时显式声明 `lesson_layouts[lesson_key]`（有序块列表），系统将**严格按你的教学层级树**渲染 `知识串联/` 课时页，不再由 Python 硬编码决定标题层级：

```json
"lesson_layouts": {
  "lesson-1.1.1": [
    {"type": "heading", "level": 2, "text": "情境引入与思考"},
    {"type": "embed", "local_id": "LP_sec11_intro"},
    {"type": "heading", "level": 2, "text": "知识讲解"},
    {"type": "heading", "level": 3, "text": "集合的含义与元素特征"},
    {"type": "embed", "local_id": "LK_set_meaning"},
    {"type": "embed", "local_id": "LT_vague_not_set"},
    {"type": "heading", "level": 3, "text": "集合的表示方法"},
    {"type": "heading", "level": 4, "text": "情境引入与思考"},
    {"type": "embed", "local_id": "LP_how_to_represent_set"},
    {"type": "heading", "level": 4, "text": "列举法"},
    {"type": "embed", "local_id": "LK_roster"},
    {"type": "heading", "level": 4, "text": "例题"},
    {"type": "embed", "local_id": "LQ_ex1"},
    {"type": "heading", "level": 4, "text": "描述法"},
    {"type": "embed", "local_id": "LK_set_builder"},
    {"type": "heading", "level": 4, "text": "例题"},
    {"type": "embed", "local_id": "LQ_ex2"}
  ]
}
```

- 允许任意合理的 H2/H3/H4 嵌套（对标选必一第二章 `2.2/直线的点斜式与斜截式方程.md` 的 `### 专题` → `#### 情景引入与思考` 结构）；
- 严禁在 `lesson_layouts` 写入散落纯文本（只能是 `heading` 和 `embed`），且必须覆盖该课时全部非随堂练习主干原子与全部锚定 `小提示`；随堂练习页由 `## 本节练习` 自动衔接。
- 对窗口内未成为独立问题原子的 `pedagogical_transition_signals`，在 `transition_dispositions` 写明 `signal_id` 与理由（例如 `"习题题干内设问"`）。
