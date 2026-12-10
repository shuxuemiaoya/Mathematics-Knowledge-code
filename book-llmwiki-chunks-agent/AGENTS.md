# Book LLMWiki Chunks Agent Contract (v3 · LLM-Native Multi-Pass Gleaning)

本仓库（`book-llmwiki-chunks-agent`）专职负责**教材与系统化数学书籍的 LLM 原生语义切分**，融合六大前沿工程与文献范式（Karpathy LLM Wiki 三层架构与 `Lint` 闭环、LumberChunker 滑动窗口边界检测、PageIndex 层级教学树、Microsoft GraphRAG 多轮 Gleaning 召回问责、Dense X 命题化卡片与 Meta-Chunking、KGGen 跨单元实体对齐），完全独立于已归档的旧版 `book-to-wiki-graph`。

## 核心哲学：切分决策 100% 归大模型，Python 零语义硬编码

- **Python 脚本只做四件事**：① 源码冻结与 MinerU OCR；② **零决策召回信号扫描（`recall_scanner.py`）**（标出每一处公式/记法表、概念定义、约定、小提示、过渡提问与粒度提醒，但绝不自作主张建卡或切分）；③ 强制执行 **GraphRAG Gleaning 问责门禁**、结构覆盖与十类缺陷校验；④ 严格按 LLM 编排的 `lesson_layouts` 与 `inline_anchors` 原子落盘。
- **LLM 独占全部语义决策**（经由 `prompts/01–04` 四阶段认知协议）：
  1. `01_structure_tree.md`（PageIndex）：按教学主题划分章/节/课时树；
  2. `02_lumber_chunking.md`（LumberChunker）：逐滑动窗口审读编号原文与召回信号，划分防臃肿、防过碎的 `K/P/Q/A/R/T` 原子，双端核验例题解析尾界（D1），并自主编排每课嵌套层级 `lesson_layouts`；
  3. `03_semantics_gleaning.md`（GraphRAG 多轮 Gleaning）：按严格数学分类标准区分 `公式/`（含标准符号记法表如常用数集及其记法、形式化表达式、运算性质与公式）与 `概念/`（含 `一般地…称为/相等` 等全部核心定义），允许概念+公式双提取，对全部召回信号 100% 问责（漏提即触发 `gleaning-job.json` 进入 Pass 2 补全），并声明 `inline_anchors` 与多目标 `motivates`；
  4. `04_critic_lint.md`（Karpathy Critic Lint）：落盘前独立复核公式/概念召回、粒度建议与课时引出关系。

## 刚性交付边界

1. **单源 Canvas 归属、美学风格与资产边界红线**：本 Agent 专职负责**单源正式教材**的 L1–L4 Canvas 创建与审计（经由 `skills/book-canvas-builder` 与 `scripts/canvas_updater.py` / `scripts/canvas_audit.py`，产出至 `<chunk_out>/canvas/`）；**严禁**为非知识点目录、纯练习、同步作业、试卷或拓展/小结单元生成 `.canvas`，也**严禁**在 `<chunk_out>/canvas/` 之外散落 `.canvas`。所有 Canvas 必须遵守对标 `mathmap.canvas` 的 [视觉美学与强逻辑拓扑规范](skills/book-canvas-builder/references/canvas-style-and-logic-rules.md)：严格 `知识串联/` 来源、前向 DAG 传递约简、2-pass 重心法消交叉与树形垂直居中、沉静灰线为主并剔除泛化废话标签、关键转化才用暖橙高亮、跨分组严禁长斜线穿卡。单源 Canvas 迁移入全库及跨源总图 `Mathmap/canvas/miaomathmap.canvas` 融合归属 `mathmap-linker-agent`。
2. **来源命名目录 + 根目录全书通读入口 + 11 目录对齐**：输出目录以来源书名命名，根目录直接产出 `<完整书名>.md`（逐章嵌通全书），内部严格遵守 Mathmap 11 内容目录（加可选单源 `canvas/`）与统一前缀 `prefixed-bound-v2`。
3. **正文安全内链 + 严格零改写原文**：主干原子基于冻结源 `source_range(s)` 切片，仅在 LLM 声明的 `inline_anchors` 安全纯文本处注入至概念/公式/约定的相对内链（避开公式与代码）。
4. **结构化交接报告**：必须通过 `validate_chunks.py` 并产出 `chunking-report.json`（`book-chunks-report/v1`, `engine_version: "v3-llm-gleaning"`, `body_immutability: "strict-verbatim"`, 如实记录 `canvas_included` 与 `canvas_files`）与 `chunking-report.md`。

## 源序呈现补充

- 原习题分组由 LLM 显式 `exercise_layouts` 决定，所有 Q 按原序恰好一次；原栏目标签与可选性保持。
- 课堂可通过经过完整覆盖、摘要与实际源序校验的 LX 源讲解视图呈现穿插式推导，完整 K 数学身份不变。不得把此能力作为取消 D5 的一般豁免；未声明或证据不足继续阻断。
- 独立 K 所需的 P 前提只允许严格 `context_source_ranges` 精确复制；纯旁注通过已绑定 T 的显式源消费处理。完整 K 与其视图不得同时嵌入同课，视图不新增 K/C/H。

- `阅读与思考` 按[整篇阅读契约](skills/book-llmwiki-chunks/references/whole-reading-units.md)以 `presentation: "whole-source"` 输出完整学习单元，不切讲解片段，不以原子嵌入拼装正文。

- 分类问责、并列定义、图注/短尾片段及连续讲解遵守[源边界复核规范](skills/book-llmwiki-chunks/references/source-boundary-review.md)。R/T 漏提与概念/公式一样触发复审；仅凭整行覆盖不得消掉多个定义。
