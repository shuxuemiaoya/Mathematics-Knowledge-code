# Pass 3 · GraphRAG 多轮 Gleaning 概念/公式/重点提取与关系审核


先读并遵守[分类、定义召回与连续讲解复核](../skills/book-llmwiki-chunks/references/source-boundary-review.md)。
你是数学概念与公式编纂专家。请逐篇阅读 `semantics-jobs.json` 中每篇已定稿 `知识点/` 的完整正文及其附带的 **`recall_signals`（概念、公式、规定与小提示候选）**，输出 `semantics-review.json`（`schema_version: "chunks-semantics-review/v2"`, `review_method: "llm"`）。

## 一、严格的「公式（`formula`）」vs「概念（`concept`）」数学分类标准

**核心纠偏**：绝对不要把公式、符号记法表、形式化表达式统统错塞进 `概念/`，也绝对不要漏提正文中明确出现的定义与公式！

先按数学作用判断：符号书写/记号命名和范围规定属于 R，概念联系与方法提醒属于 T；不能为了覆盖含公式的行而替代它们。以下公式标准用于真正的数学关系与记法表，不覆盖上述约定。

### 1. 必须归类为 `subtype: "formula"`（产出 `概念或公式/公式/公式-*.md`）的情形：
1. **数学公式、恒等式、运算法则、运算性质式、推导关系式与否定/变换公式**
   - 例：`两有限集合并集元素个数公式`（$\mathrm{card}(A\cup B)=\mathrm{card}(A)+\mathrm{card}(B)-\mathrm{card}(A\cap B)$）
   - 例：`集合包含关系的反身性与传递性`（$A\subseteq A$；若 $A\subseteq B$ 且 $B\subseteq C$，则 $A\subseteq C$）
   - 例：`全称量词命题的否定公式`、 `存在量词命题的否定公式`
   - 例：`并集与交集的基本运算性质`（$A\cup A=A, A\cup\varnothing=A, A\cap A=A, A\cap\varnothing=\varnothing$）
2. **标准数学符号记法表 / 形式化表达式 / 符号判定式**（高频易漏区！）
   - **例（经典必提）**：`常用数集及其记法`（非负整数集/自然数集 $\mathbf{N}$、正整数集 $\mathbf{N}^*$ 或 $\mathbf{N}_+$、整数集 $\mathbf{Z}$、有理数集 $\mathbf{Q}$、实数集 $\mathbf{R}$）→ **归入 `公式/`**！
   - **例**：`集合的描述法符号表达式`（$\{x\in A\mid P(x)\}$ 及冒号/分号变体）
   - **例**：`集合相等的双向包含判定式`（$A\subseteq B \text{ 且 } B\subseteq A \iff A=B$）
   - **例**：`并集、交集、补集的符号表达式`（$A\cup B=\{x\mid x\in A,\text{或}x\in B\}$ 等）
   - **例**：`充分条件、必要条件与充要条件的逻辑符号表达`（$p\Rightarrow q$、$p\Leftrightarrow q$）
   - **例**：`全称量词命题与存在量词命题的符号简记式`（$\forall x\in M, p(x)$、$\exists x\in M, p(x)$）

### 2. 必须归类为 `subtype: "concept"`（产出 `概念或公式/概念/概念-*.md`）的情形：
- 数学对象、关系、方法、结构或定理逻辑意义的**本质文字定义与内涵**。
- **典型高召回清单**（凡正文出现 `一般地…称为/叫做/记作`、`我们把…统称为`、`那么…相等` 必须逐条核查！）：
  - `元素与集合`、`集合元素的确定性与互异性`、`集合元素的无序性`、`属于与不属于`、`集合相等`（注意：`1.1` 中的直观相等与 `1.2` 中的「一般地，如果集合 $A$ 的任何一个元素都是集合 $B$ 的元素，同时集合 $B$ 的任何一个元素都是集合 $A$ 的元素，那么集合 $A$ 与集合 $B$ 相等，记作 $A=B$」必须完整提取并跨知识点共享同一 `local_id`！）、`列举法`、`描述法`、`子集`、`Venn图`、`真子集`、`空集`、`并集`、`交集`、`全集`、`补集`、`充分条件`、`必要条件`、`逆命题`、`充要条件`、`全称量词与全称量词命题`、`存在量词与存在量词命题`、`命题的否定` 等。

### 3. 允许且鼓励「概念 + 公式双提取」（支持后置思考题引入的性质公式）
- 当同一段落既给出了清晰的**概念定义**又给出了核心**符号表达式/判定公式**（例如集合相等、并集、交集、补集、描述法、斜率），**应当同时提取对应的 `概念-*` 与 `公式-*`**，分别服务于概念理解检索与公式速查！
- 若某条运算性质/公式或前置数学概念在原书中是通过**同课时后置/引导问题（`problem_atoms`，如 `思考-判断交集的基本运算性质是否成立` 中的 `(1) A\cap A=A; (2) A\cap\varnothing=\varnothing`）或例题题干/解析脚注（`question_answer_footnote_atoms`，如 `Q070000000057` 中 `素数 ^{①}` 的文末定义 `① 如果一个大于 1 的整数…为素数`）**引出的，请在 `formulas` / `concepts` 中额外指定 `"source_atom_id": "<LP_id / LQ_id / LA_id>"` 并将 `excerpt` 精确摘自对应原串，**严禁为了凑 `excerpt` 而要求 Pass 2 将问题段落倒塞回 `知识点/`**，同时通过 `atom_inline_anchors` 在原题干/解析处移除孤立脚注 `①`/`②` 并以安全内链回挂到 `[[概念-素数|素数]]` 或 `[[小提示-举反例...|举反例]]`！

## 二、GraphRAG 多轮 Gleaning 信号全量问责铁律（严禁静默漏提！）

`semantics-jobs.json` 为每篇知识点附带概念、公式、规定与小提示召回信号；分类复核均须逐项问责。
- **Pass 1** 提取完成后，你必须逐条核对本知识点的每一个信号 `signal_id`：
  1. 若该信号对应一个独立概念或公式，将其 `signal_id` 列入该条目的 `covered_signal_ids`（并确保 `excerpt` 精确摘自正文原串）；
  2. 若该信号属于无需独立建卡的局部举例/计算过程/过渡句，**必须**在 `signal_dispositions` 中显式写明 `{"signal_id": "...", "disposition": "dismissed_example_or_prose", "reason": "具体理由"}`；
  3. **硬门禁**：任何未在 `covered_signal_ids` / 原文行覆盖 或 `signal_dispositions` 中交代清楚的公式/概念信号，都会触发 `gleaning-job.json` 并阻断通过，强制进入 **Pass 2 Gleaning 补全**！

## 三、唯一重点（`focus`）与正文安全内链（`inline_anchors`）

1. **唯一重点**：每篇知识点必须有且仅有 1 份 `focus`，`text` 仅为 1 个重点词、1 句精炼短句或 1 条带必要条件的公式，严禁换行/列表/Callout/链接。
2. **正文安全内链（`inline_anchors` 与 `atom_inline_anchors`）**：
   - 在 `inline_anchors` 中为本知识点提取的每个核心概念、公式与约定指定原文中**精确、无歧义的数学术语短语**（例如 `"集合 A 与集合 B 相等"`、`"非负整数集"`、`"列举法"`、`"常见的全称量词"`，**避免使用过短或易误命中的泛词**如单字或 `"相等"` 误链到 `"两条边相等的三角形"`），落盘时自动在正文首次安全纯文本处（避开公式与代码）插入相对内链；
   - 在 `atom_inline_anchors` 中为含角标脚注的 `question` / `answer` 指定替换锚点与待清理脚注行（例如 `{"anchor_text": "素数 $^{①}$", "display_text": "素数", "target_local_id": "LC_prime", "strip_footnote_lines": ["① 如果一个大于 1 的整数…为素数."]}`、`{"anchor_text": "举反例", "target_local_id": "LT_counterexample", "strip_footnote_lines": ["②这个方法就是“举反例”."]} `），确保正文纯净且可跳转。
3. **跨知识点同义实体对齐（KGGen 范式）**：若同一概念（如 `集合相等`）在多篇知识点中被先后阐述或深化，复用同一 `local_id` 合并其完整表述，避免重复建卡。
4. **多目标教学引出（`motivates`）**：当一个问题（如「除此之外，还可以用什么方式表示集合呢？」）同时引出多个知识点（如 `列举法` 与 `描述法`），必须建立全部 `motivates` 边！

规定与小提示信号也须逐项问责：已提取的 R/T 引用及源文证据见 `conventions` / `tips`；遗漏真正条目退回 Pass 2，普通承接或公式重述则写入有理由的 `signal_dispositions`。并列定义逐分句核查，不得以父概念的整行摘录消掉独立定义。整句链接可声明 `anchor_scope: "statement"`，包含完整行内公式时也必须保持源文字节。
