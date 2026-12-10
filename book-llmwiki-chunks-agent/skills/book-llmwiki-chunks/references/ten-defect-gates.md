# 十类高频切分缺陷前置门禁（D1–D10）

对照 [repair-taxonomy.md](../../../mathmap-curator-agent/skills/mathmap-content-repair/references/repair-taxonomy.md) 沉淀的 10 类实战缺陷，本切分器在 `chunk_book.py`、`extract_semantics.py` 与 `validate_chunks.py` 中逐项设置硬性防线：

1. **D1 · 例题解析防吞并**：每条 `answer` 必须绑定对应 `question` 的 `source_range` 并附 `tail_boundary_check` 理由，确认解析末尾仅包含回应题干的解答/作图步骤；`validate_chunks.py` 自动扫描解析尾部是否存在游离新概念定义（如 `我们把...叫做`、`一般地，我们把`、`下面我们研究`、`思考`、`探究`、`例 N`），命中即报错阻断。
2. **D2 · 大知识点学习目标闭合**：每篇 `knowledge` 必须有明确的单一 `learning_objective` 与 `independence_review`（`subject: "closed"`, `can_study_independently: true`）。
3. **D3 · 名实相符与伪知识点拦截**：`knowledge` 标题禁含章节号、`·核心概念` 等泛化后缀及纯问句；正文必须包含实质教学讲解，不能仅是提问或导航。
4. **D4 · 正课课时页零散落正文**：`知识串联/` 课时页除 `#`/`##`/`###` 结构标题与 `![](...)` 嵌入行外，严禁遗留任何散落纯文本段落；边注/方法提示/生活类比必须存为 `小提示/` 后嵌入。
   - `presentation: "whole-source"` 的阅读学习单元经密封报告和正文哈希核验后完整呈现原文，不按散落正文阻断；伪造标记或用笔记嵌入拼装仍阻断。
5. **D5 · 后置问题不吞并、不错置、不跨课复制**：
   - `knowledge` 原子**严禁**把 `## 思考`/`## 探究`/`## 观察` 放入 `inline_heading_lines` 剥离标签后塞入正文，也**严禁**跨越中间的 `例题`/`解析` 倒吸后置自检问题（结构门禁 `D5_knowledge_swallowed_activity_heading`、`D5_knowledge_cross_example_discontinuity` 与 `D5_activity_transition_dismissed_in_knowledge` 强制阻断）；即便后置思考引出了运算性质或公式，也须独立落盘至 `问题袋/`，并在 Pass 3 通过 `source_atom_id` 从同课时 `problem_atoms` 摘录 `excerpt`。
   - 对正课知识点末尾疑似残留的问句块，`chunk_book.py` 通过非阻断 `knowledge_trailing_question_advisory` 与 `transition_audit` 提示 Pass 4 Critic LLM 结合文体审读裁决（避免误杀 `探究与发现`/`阅读与思考` 单元自有的递进引导步骤）。
   - 课时装配严格按主干 `source_range` 排序——首知识点之前的前置问题进入 `## 情境引入与思考`（无前置则省略该标题），知识点/例题之后的思考按原序入 `### 后置问题` 或 `#### 后置问题`；同一问题在整章内不得跨课时机械重复嵌入。
6. **D6 · 小节总引导语归位**：`section-introduction` 统一落盘至 `问题袋/情境引入-<名称>.md`，自动列在 `组织层/<体系名>.md` 对应节标题下首项，并嵌入该节首课 `## 情境引入与思考` 开头，彻底消除纯引导型 `教材说明/*--G*.md`。
7. **D7 · 问题袋纯净无解答**：`problem` 原子 `role_spans` 严禁包含 `exposition`，正文中若检出明确推导结论（如 `解：`、`证明：`、`综上可得`）触发阻断复核。
8. **D8 · 原子正文 v2 纯净与 KaTeX 校验**：单来源原子严禁出现 `# ` 标题、`## <来源>`、`## 定义摘录（来源原文）`、管理导航分节及独立裸活动标签行；所有公式通过 KaTeX 平衡与行内无 `\tag{}` 校验；全部引用图片均真实存在于对应容器 `attachments/`。
9. **D9 · 概念/公式自洽与唯一重点齐全**：每篇 `knowledge` 必须对应唯一 1 份 `概念或公式/重点/重点-<名称>.md`，并完成直接支撑的 `概念-*.md` / `公式-*.md` 提取；所有概念/公式/重点严禁出现 `方程(2)`、`式①`、`上式`、`如图`、`例1中`、`像这样` 等残缺指代，且落盘 `concept_ownership` 与 `article_reviews` 摘要。
10. **D10 · 约定(R)/小提示(T)与课时练习组织齐备**：凡原文含数学默认前提/规定进入 `约定与规定/约定-*.md`（带 `来源知识点`），凡含边注/生活类比/方法提示进入 `小提示/小提示-*.md`（带 `来源知识点` 并在课时页原位嵌入）；每课存在独立随堂练习时自动生成 `题型/按章节分类/<体系名>/<章>/<知识点名称>练习.md` 并与课时页双向绑定。

R/T 信号漏提、并列定义逐项召回、独立图注阻断、短 LX 复核与连续组/源序校验详见[源边界复核规范](source-boundary-review.md)。候选识别不自动决定语义分类。
