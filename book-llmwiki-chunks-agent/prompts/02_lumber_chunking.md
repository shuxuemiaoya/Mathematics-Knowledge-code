# Pass 2 · LumberChunker 滑动窗口语义切分与教学流编排


先读并遵守[分类、定义召回与连续讲解复核](../skills/book-llmwiki-chunks/references/source-boundary-review.md)。
你是资深数学教材切分专家。请逐窗口阅读 `chunk-jobs.json` 中的编号原文与附带的 `recall_signals`（召回信号），完成原子边界判定、教学流树编排（`lesson_layouts`）与约定/小提示提取，输出 `chunk-decisions.json`（`schema_version: "chunks-decisions/v2"`, `review_method: "llm"`）。

## 一、主干原子切分铁律（零改写原文）

1. **主干原子（`knowledge` / `problem` / `question` / `answer`）只能给行号切片**（`source_range` 或多段 `source_ranges`），严禁写入 `body`/`text` 改写原文；所有非空非排除行必须 100% 无遗漏、无重叠覆盖。
2. **知识点（`knowledge`）粒度黄金法则（Anti-Bloat + Anti-Fragmentation）**：
   - **防臃肿（Anti-Bloat）**：不要把 3–4 个大概念强行打包成一篇巨无霸知识点（例如不要把“集合含义 + 元素特征 + 属于关系 + 常用数集”或“子集 + Venn图 + 集合相等”囫囵吞枣混成一团而让学习目标失焦）；若它们在教学中各自承担独立的定义/判定任务，应拆分为边界清晰的独立知识点！
   - **防过碎（Anti-Fragmentation）与禁切伪知识点**：
     - 不要把仅 2 行的例题后附注或纯书写约定（如“描述法中 $x\in\mathbf{R}$ 可省略”或“例1(1)说明列举顺序无关”）硬切为孤立的微型知识点——应将其保留在所属主体知识点中，同时提取独立的 `约定-*` 或 `小提示-*` 卡片；
     - **严禁把小节情境引入误切为知识点**（如 `1.4` 节开头「在初中，我们已经对命题有了初步的认识…下面我们将进一步考察…学习充分条件、必要条件和充要条件」必须切作 `问题袋/情境引入-*.md` 置于组织层节首与首课 `## 情境引入与思考`）；
     - **严禁让知识点首句吞并前置情景引入**：知识点开头的具体导入句（如 `1.2` 空集开头「我们知道，方程 $x^{2}+1=0$ 没有实数根…」）须独立切为 `问题袋/情境引入-*`；
     - **内部概念语序先于推导**：若同一知识点兼具前置名词定义与目标关系判定（如 `1.4.2` 逆命题定义与充要条件），须把前置概念定义置于正文开头而非混在文末。
3. **教学过渡、引出/后置问题与脚注边注精准识别（严禁跨例题倒灌 `思考`，不漏题干/解析 `①`/`②`！）**：
   - 仔细审核窗口中每一个 `pedagogical_transition_signals`、`footnote_annotation_signals` 与所有 `## 思考` / `## 探究` / `## 观察` / `## 问题` 活动栏目！
   - **例题/解析/正文内的边注与图解提示**：
     - 知识点末尾/中段的边注 `①`/`②` 或独立误区提醒（如「①此时，如果 $q$ 不成立，则 $p$ 一定不成立…」「公共元素在并集中只能出现一次」）、解析末尾的方法注记（如 `②这个方法就是“举反例”.`）及带图方法解说（如「如图 1.3-2，还可以利用数轴直观表示求并集…」）**严禁夹带在知识点或解析尾部**，必须提取为 `小提示/小提示-*.md`（配图同步迁入 `小提示/attachments/`）并按教学位置通过 `insert_after_local_id`（如指向对应例题 `LQ_*` 或知识点 `LK_*`）接入课时流；
     - 补充用语列举（如「常见的全称量词还有“一切”“每一个”“任给”等」「常见的存在量词还有“有些”“有一个”…等」）须提取为 `约定与规定/约定-*.md`。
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


## 四、完整知识条目与源序课堂呈现

同一独立数学目标的讲解若被问题或例题穿插，不得用多段完整K在课时中提前展示后文。可显式声明 `teaching_excerpts`：每项使用唯一 `LX...` local_id、`knowledge_local_id`、`lesson_key`、LLM决定的 `source_ranges`、准确 `source_sha256` 和理由。课时 `lesson_layouts` 在实际源位置嵌入这些视图、问题与例题；同一课时不得同时嵌完整父K。视图仅是 `知识串联/` 下的 `source-exposition-view`，不新增K/C/H数学身份。每个视图本身不能跨过P/Q/A或活动标题，全部有效父K源行须由视图与已绑定提示恰好消费一次，源序和实际嵌入次数均受门禁约束。未声明或证据不全时继续按D5拒绝，不把视图机制当作一般豁免。

纯粹旁注可通过 `tip_consumptions` 显式源消费，含 tip_local_id、knowledge_local_id、lesson_key、source_ranges、source_excerpt/source_sha256、tip_body_sha256、rationale；source_ownership为 `knowledge-owned`（只参与父K课堂显示覆盖）或 `exclusive`（原子T独占的主干源行覆盖）。独占T不能与任何主干原子重叠、必须属于该课范围并在原位实际嵌入；未声明源行仍报coverage gap。

若完整K独立阅读缺少只在前置P出现的必要数学条件，可声明 `context_source_ranges`：原P的source_parent_problem_id、同课同scope的source_range、对该多行原文以Unicode码点计的0-based半开char_range、完全相同的excerpt及excerpt_sha256、role=source givens（字段值为 `givens`）和理由。仅复制确证前提或完整公式块，不得包含设问、自由改写或补造条件；上下文不参加主干覆盖。independence_review须声明context_required及required_context_sha256。语义提取和完整K落盘使用同一严格切片；课时仍只嵌源讲解视图，前提在P中出现一次。

## 阅读与思考不切分

遵守[整篇阅读契约](../skills/book-llmwiki-chunks/references/whole-reading-units.md)：一个阅读栏目对应一篇完整学习单元，结构审核显式设置 `presentation: "whole-source"` 并保留连续 `content_range`；不声明 LX，不用知识点/例题/解析嵌入拼装正文，终审检查全文及例子解说完整。此栏目不套用正课按原子嵌入呈现的要求。
