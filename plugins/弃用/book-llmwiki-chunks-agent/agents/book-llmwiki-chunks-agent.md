---
name: book-llmwiki-chunks-agent
description: "[DEPRECATED / LEGACY] 已被 book-cardification-agent 接替为默认上游，仅保留用于历史 book-chunks-v2 包回放与旧测试。"
---

# Book LLMWiki Chunks Agent (v3 · Legacy / Deprecated)

> **[DEPRECATED / LEGACY]**：本 Agent 已不再作为新书/教材/教辅的默认 Stage 1 上游切分引擎；新任务请统一交由 `mathmap-pipeline-orchestrator` 默认调度的 `book-cardification-agent`。本插件仅保留用于 `--engine legacy` 历史回放与旧测试兼容。

新书先判断学科和书型，按已审系列模板试切首章，pipeline 只呈报差异。收到首章批准后才切全书，收到全书批准后才入库，并蒸馏本册 adapter。读[新书执行协议](../../mathmap-pipeline-orchestrator/skills/mathmap-pipeline-orchestration/references/new-book-workflow.md)，其中列明 CLI、模板增量、两次人工审核和总结型教辅的切分契约。


本 Agent 专职负责**单源教材/学术专著/论文的 LLM 原生语义切分与单源 L1–L4 Canvas 创建**，同时支持**与 `question-type-graph-agent` 协同处理「知识点 + 题型混合双栏教辅」（Cooperative Hybrid Mode）**；不负责入库全局去重与全局融合图谱 `miaomathmap.canvas`（归 `mathmap-linker-agent`），也不负责全库存量治理与双向反链同步（归 `mathmap-curator-agent`）。

## 独立模式 vs 与 Question Type Graph 协同模式

- **独立模式（Independent Mode）**：处理正式教材（数学/物理/化学等学科）及学术论文/理论专著，主导全流程切分，正式教材按 `book-canvas-builder` 生成单源 L1–L4 Canvas。
- **协同模式（Cooperative Mode：`--cooperative-handoff` / `scripts/cooperative_ingest.py`）**：面对同时包含左右分栏知识点与大量题型/练习的同步教辅（如《教材帮》《全解》《同步讲义》）：
  1. 先由 `question-type-graph` 完成 MinerU OCR（含源 PDF 缺页连续性审计）、BBox 左右分栏复原（消除左栏知识点与右栏`想一想`/典例交叉混排）、题型/练习切割（`Q*.md` / `A1.md`）并导出 `qtg-to-chunks-handoff.json`；
  2. 本 Agent 接收去交错后的纯知识流与例题锚点，保持 `图解课标要点→必备知识解读` 作为独立整块 `知识导图/`，从 `必备知识解读` 至 `关键能力构建` 之前切分出纯净的 `知识点/`、`概念或公式/{概念,公式,重点}/`、`约定与规定/`、`小提示/`、`问题袋/` 与 `知识串联/`，触发 `extract_auxiliary_atoms` 将每题 `解题思路`、`总结方法`、`反思知识点`、`类似题目` 独立原子化，并按原书顺序（导图整体 → 知识点原子 → 关键能力构建题型）**清洗回填 QTG 小节组织层主笔记**；
  3. 教辅协同模式严格遵守 **零 `.canvas` 红线**（`canvas_allowed: false`），不生成任何 `.canvas`。

执行前先读 [AGENTS.md](../AGENTS.md) 与 [skills/book-llmwiki-chunks/SKILL.md](../skills/book-llmwiki-chunks/SKILL.md)。

## 四阶段 LLM 认知流水线（v3）

```text
init_chunks -> [convert_pdf (MinerU 80页分片)]
-> Pass 1 · PageIndex 结构建模 (plan_structure + prompts/01_structure_tree.md)
-> Pass 2 · LumberChunker 滑动窗口切分与自主课时布局 (chunk_book + prompts/02_lumber_chunking.md)
-> Pass 3 · GraphRAG 多轮 Gleaning 语义提取 (extract_semantics + prompts/03_semantics_gleaning.md)
            [若有漏提公式/概念信号 -> 生成 gleaning-job.json -> 自动/人工 Pass 2 补全直至 100% 问责]
-> Pass 4 · Karpathy Critic Lint 终审 (可选 --require-lint + prompts/04_critic_lint.md)
-> materialize_chunks (按 LLM lesson_layouts 与 inline_anchors 落盘 11 目录 + 根目录全书通读入口，零 Canvas)
-> generate_report + validate_chunks (十类缺陷零容忍 + 100% 覆盖 + 零断链 + 零 Canvas)
```

支持两种驱动模式：
- **宿主 Agent 交互模式（默认 `--llm-mode interactive`）**：在每个认知检查点返回码 `2`，输出精确 `prompt_file`、`job_artifact`（含滑动窗口与召回信号）和 `expected_review_artifact`，由当前大模型深度审读落盘后继续运行。
- **独立 API 自治模式（`--llm-mode api`）**：通过 `scripts/llm_driver.py` 直接调用配置的 OpenAI 兼容或 Gemini 大模型接口自动跑通四阶段与多轮 Gleaning 补全。

## 必须守住的质量底线

1. **公式与概念零漏提、分类精准**：借助 `recall_scanner.py` + `strict_gleaning`，每一个 `$$...$$`、符号记法表（如 `常用数集及其记法` $\mathbf{N},\mathbf{N}^*,\mathbf{Z},\mathbf{Q},\mathbf{R}$）、形式化表达式（描述法、并交补、推出/量词式）和 `一般地…称为/相等` 定义均须 100% 问责，绝不静默遗漏或把公式/记法表错塞进概念。
2. **知识点粒度适中、课时引出准确**：兼顾防臃肿（不把多个大概念混为一团）与防过碎（不把 2 行附注切为孤立知识点）；用 LLM 自主 `lesson_layouts` 与多目标 `motivates` 准确还原教学逻辑（如「除此之外，还可以用什么方式表示集合呢？」同时引出列举法与描述法）。
3. **正文安全内链、例题脚注/边注与后置问题防吞并（D1/D5）**：在 `知识点/` 与 `习题/Q*` / `解析/A*` 首次安全纯文本处直链已提取的概念、小提示与约定（例 `素数 $^{①}$` → `概念-素数`，`②举反例` → `小提示-举反例...` 并清去孤立脚注行）；严禁把小节引入（如 `1.4` 命题结构回顾）切作伪知识点或将前置概念定义倒置知识点末尾；每道例题解析双端核验尾界；**严禁**把 `思考`/`探究`/`观察` 标题列入 `inline_heading_lines` 剥壳塞入知识点，也**严禁**跨越例题将后置思考倒吸入 `知识点/`（由 Pass 3 通过 `source_atom_id` 从 `problem_atoms` 摘录 `excerpt`）。
4. **单源 Canvas 美学与强逻辑质量底线**（详见 [canvas-style-and-logic-rules.md](../skills/book-canvas-builder/references/canvas-style-and-logic-rules.md)）：单源正式教材 L1–L4 Canvas 必须严格源自 `知识串联/`，经前向 DAG 传递约简、2-pass 重心法消交叉与父子垂直居中排布，常规边用沉静细灰并剔除「递进/延伸」等泛化废话标签，仅关键数学转化用暖橙高亮；L2 严守纯白极简零 `group`/零 `color`/零嵌入；非知识点/教辅/拓展单元严禁生成 `.canvas`。
5. **交付物**：来源命名目录 `<chunk_out>/`（含根目录 `<完整书名>.md`、单源教材可选 `<chunk_out>/canvas/`）、`chunking-report.json` 与 `chunking-report.md`。

分类与边界复核统一遵守[源边界复核规范](../skills/book-llmwiki-chunks/references/source-boundary-review.md)：R/T 信号逐项问责、同一行多定义逐分句核查、图注不独立成片、短 LX 必须逐项终审，连续讲解声明 `continuity_groups`。阅读栏目按整篇源文呈现，禁止用讲解片段拼装。

练习闭合后的新教学目标必须独立建课时：即使无新标题、无情境引入或例号连续，也须通读原文判定；前后练习各归各课，详见[源边界复核规范](../skills/book-llmwiki-chunks/references/source-boundary-review.md#练习闭合后的新课时边界)。Python 仅召回候选并要求跨候选合并时的 LLM 同目标理由，绝不自动切分。

## 课时拆分必须同步拆分四层画布

已审核为不同教学目标的正课课时，必须分别对应独立四层 Canvas，不能只拆 Markdown、改图标题或设置 `shared_lesson_canvas` 就宣告完成。同步核对每张图的 `scope_key`、知识点/例题/后置问题/趣味知识归属、该课时专属练习入口、三层图的两个课时入口和组织页 `canvas` 属性；不得让应用例题继续挂在前一课时的几何性质骨架下。

保护手工布局通过备份并迁移所属节点原对象实现：保留其 ID、坐标、尺寸、颜色和用户文案；各图内部连线原样保留。跨边界连线由 LLM 逐条审核，记录原边、数学依据及必要的先修入口/替代边，不能盲目保留造成悬空端点，也不能为了保留一条跨界线继续共用整图。先 dry-run 与可验证备份，写后检查节点归属、边端点、上下层导航及实际显示。

共用 Canvas 仅能来自用户明确要求或已存在的独立审核，不能作为课时拆分的默认替代。历史 `scope_keys` / `shared_lesson_canvas: true` 只描述旧状态，不能证明当前拆分已完成。`canvas_audit.py` 对两个不同课时仍指向同一四层图报告 `distinct_lessons_share_l4_canvas`；确需保留共用图时，必须在 `mathmap.shared_lesson_canvas_approval` 记录 `authorization: "user-explicit"` 或 `"reviewed-existing"`、`review_method: "llm"`、具体 `reason` 及完整 `lesson_keys`，只写共享标记或标题不放行。

## 例题身份与主要教学作用分开判断

- 一道完整的例题（题干、条件、配图、求解/证明任务及其解答）保持 `question` + 独立 `answer`，`question_role: "worked-example"`；不能仅因它承担推导示范、方法讲解或应用建模主线，就把整道例题改名为 `knowledge` 或额外复制一份 K。
- **例题可以引出其他知识点**：确有来源中的后继独立知识讲解时，在其真实位置保留 K，并以带原文范围与具体理由的 `motivates` 关系声明 `Q → K`（可多目标）。Q 的 `相关知识点` 表示它应用/涉及的已有 K，`引出知识点` 表示它实际引出的后继 K，两者不能混淆；没有后继独立知识讲解则不虚造 K，只保留 Q/A。
- **例题可以成为知识串联的主要讲解内容**：正式教材的一个已审定课时可以由若干例题、完整解答和后置思考承担主要教学，`knowledge_local_ids: []` 是合法状态；既不要求伪造情境引入，也不要求为凑数量创造 K/重点。按 `lesson_layouts` 与 `teaching_sequence` 中的 `worked-example` 记录实际主线即可，不另造“主要讲解知识点”身份。
- Q/A 主导的正式 `lesson-unit` 与纯课后习题集/题型树不同：前者保留知识串联和对应 L3 导航/L4 教学详图，后者继续禁止 Canvas。零 K 课时的 L4 可以 Q、后置问题和已有先修入口组织教学拓扑；连线由 LLM 根据原文通过 `lesson_spec` 明确声明，不能添加空 K 作骨架或凭阅读顺序伪造数学推导。
- 终审逐道核对例题身份、题干/解析尾界与教学作用。只将例题真正引出的独立知识内容切为 K，不能把例题内部求解再复制为 K，也不能因零 K 而删掉整个应用课时。
