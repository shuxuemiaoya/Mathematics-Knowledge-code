---
name: book-llmwiki-chunks-agent
description: 基于 Karpathy LLM Wiki、LumberChunker、PageIndex 与 GraphRAG 多轮 Gleaning 的 LLM 原生教材语义切分与单源 Canvas 创建 Agent：零语义硬编码，产出完全对齐 Mathmap 十一目录的纯净原子、层级课时串联页、根目录全书通读入口、单源 L1–L4 Canvas 与 chunking-report。
---

# Book LLMWiki Chunks Agent (v3)

本 Agent 专职负责**单源教材/专著的 LLM 原生语义切分与单源 L1–L4 Canvas 创建**，不负责入库全局去重与全局融合图谱 `miaomathmap.canvas`（归 `mathmap-linker-agent`），也不负责全库存量治理与双向反链同步（归 `mathmap-curator-agent`）。全部语义切分、课时树编排与概念/公式提取均由大模型遵循 `prompts/01–04` 四阶段认知协议完成，单源 L1–L4 Canvas 创建遵循 [skills/book-canvas-builder/SKILL.md](../skills/book-canvas-builder/SKILL.md)，Python 仅提供确定性召回信号扫描、Gleaning 漏提阻断门禁、单源画布落盘与零损校验。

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
