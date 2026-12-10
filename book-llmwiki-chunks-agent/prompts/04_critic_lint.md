# Pass 4 · Karpathy LLM Wiki 语义 Lint 终审（Critic-Refiner）


先读并遵守[分类、定义召回与连续讲解复核](../skills/book-llmwiki-chunks/references/source-boundary-review.md)。
在正式落盘（`materialize_chunks.py`）之前，你作为独立的 Critic 审查员，通读 `chunk-final.json`、`semantics-final.json` 及其附带的 `granularity_advisories` 和 `gleaning_audit`，完成四项语义终审并产出 `lint-review.json`（`review_method: "llm"`）：

## 终审四项检查清单

1. **公式与概念召回完备性检查**：
   - 核查所有 `formula_notation_signals` 与 `concept_definition_signals` 是否已 100% 问责；
   - 特别复核 `dismissed` 的信号是否存在“把标准记法表（如常用数集记法）、符号表达式（如描述法/并交补/推出/量词式）或 `一般地…称为/相等` 明确定义误判跳过”的情况；
   - 核查 `概念/` 与 `公式/` 的分类是否准确（符号记法表与形式化表达式应归入 `公式/`）。
2. **知识点切分粒度复核（核对 `granularity_advisories`）**：
   - 逐条审阅 `oversized_multi_concept_kp_advisory`（是否把多个独立核心概念塞成一团？）与 `micro_stub_kp_advisory`（是否把 2 行附注/纯约定过度切碎成孤立知识点？），确认保留理由或要求返工。
3. **课时教学流与引出关系复核**：
   - 核对承上启下的引出问题（如「除此之外，还可以用什么方式表示集合呢？」）是否：
     - 处在合理的教学组织层级（独立课时 `## 情境引入与思考` 或嵌套子专题 `#### 情境引入与思考`）；
     - `引出知识点` 完整覆盖其所引出的**全部**方法/知识点（如同时指向 `列举法` 与 `描述法`）。
   - 核对每道例题解析尾界（D1）与问题袋纯洁性（D7），**重点复核 `granularity_advisories` 中的 `knowledge_trailing_question_advisory` 与 `transition_audit`**：区分「`探究与发现`/`阅读与思考` 单元自身探究步骤」与「正课 `知识点/` 末尾残留 `下列关系式成立吗？ (1)...` 或跨 `例题` 吞并后置 `## 思考`/`## 探究` 的边界错置（后者必须打回 Pass 2 拆为 `问题袋/` 并置回 `例题` 后方）**。
4. **独立自洽、脚注剥离与内链复核**：
   - 核对每张 `概念-*`、`公式-*`、`重点-*`、`约定-*`、`小提示-*` 是否彻底消除悬空指代并通过 KaTeX 校验；
   - 核对是否存在被误切作 `知识点/` 的**小节级情境引入**（如 1.4 回顾命题）、或开篇首句夹带情景导入却未拆出（如 1.2 空集引入）；
   - 核对例题/解析/知识点内是否遗留未抽离的 `①`/`②` 脚注定义或边注提醒（如 `素数 ①`、`②这个方法就是“举反例”`、补充用语清单、带图数轴技巧），确认均已提取入库并配置 `inline_anchors` / `atom_inline_anchors`；
   - 核对每篇 `知识点/` 内部若同时出现前置基础名词定义与派生判定，前置定义已放在正当先序位置而非倒置文末。

若发现任何缺陷，返回 `status: "rework_required"` 并列出精确修改项回到 Pass 2 / Pass 3 修正；全部达标时输出 `status: "passed"`。

## 源序呈现复核

若声明 `teaching_excerpts`，逐项核对完整 K 仍是一个独立数学目标，全部有效源行由 LX 与绑定 T 恰好呈现一次，实际课时中 P/Q/A 与后续讲解保持原序，且不再嵌入完整父 K。LX 不能跨活动标题或题目，也不能新增 K/C/H。上下文只从同课同 scope 的 P 精确复制必要前提/公式块，不含设问；源语义证据与落盘正文必须相同。纯提示的独占源消费不能遗失数学正文。原习题分组、原栏目标签/可选性、章前 P 去重、导引及扩展单元的源位置都要对照真实落盘预览确认。

## 阅读与思考不切分

遵守[整篇阅读契约](../skills/book-llmwiki-chunks/references/whole-reading-units.md)：一个阅读栏目对应一篇完整学习单元，结构审核显式设置 `presentation: "whole-source"` 并保留连续 `content_range`；不声明 LX，不用知识点/例题/解析嵌入拼装正文，终审检查全文及例子解说完整。此栏目不套用正课按原子嵌入呈现的要求。

对每个 `micro_stub_teaching_view_advisory`，在 `view_boundary_verdicts` 写明 `view_local_id`、`decision: "keep"` 与源边界/上下文的具体 `rationale` 才可保留；需要合并或重分类则打回 Pass 2。总评 `passed` 不能代替逐项复核。核对 `continuity_groups` 在实际布局中连续且符合源序。
