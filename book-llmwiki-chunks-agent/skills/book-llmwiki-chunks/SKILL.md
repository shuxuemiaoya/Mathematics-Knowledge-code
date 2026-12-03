---
name: book-llmwiki-chunks
description: LLM-native textbook chunker (v3 · Karpathy LLM Wiki + LumberChunker + PageIndex + GraphRAG Multi-Pass Gleaning). Cuts any textbook or mathematics book into Mathmap's 11-directory layout with zero hardcoded semantic rules, mandatory formula/concept gleaning recall gates, LLM-authored hierarchical lesson layouts, safe inline concept/formula links, root cover-to-cover book reader, zero Canvas files, and a structured chunking-report for mathmap-linker-agent.
---

# Book LLMWiki Chunks (v3 · LLM 原生多轮切分引擎)

将教材/讲义/数学专著由**大模型主导**精准切分为 **100% 符合 `Mathmap` 十一目录规范** 的高质量单书切分包（零语义硬编码、零 Canvas），附带根目录完整通读全书入口 `<完整书名>.md` 以及 `chunking-report.json/.md`。

## 四阶段认知提示词（Karpathy Schema-as-Product）

- [Pass 1 · 层级教学目录与课时树建模](../../prompts/01_structure_tree.md)（PageIndex 范式）
- [Pass 2 · LumberChunker 滑动窗口切分与自主 `lesson_layouts`](../../prompts/02_lumber_chunking.md)
- [Pass 3 · GraphRAG 多轮 Gleaning 概念/公式/重点提取与内链锚点](../../prompts/03_semantics_gleaning.md)
- [Pass 4 · Karpathy Critic Lint 语义终审](../../prompts/04_critic_lint.md)

## 参考规范

- [Mathmap 11目录与命名契约](references/mathmap-11dir-contract.md)
- [十类高频缺陷前置门禁](references/ten-defect-gates.md)
- [LLM 审核 JSON 协议（v2）](references/llm-review-protocol.md)
- [切分报告 Schema](references/chunking-report-schema.md)

## 标准命令流（支持交互 Agent 模式与独立 API 模式）

```bash
python3 scripts/run_chunks_pipeline.py \
  <staging_root> <parent_output_dir> \
  --use-source-subfolder \
  --source <book.pdf-or-book.md> \
  --source-name "<来源书名目录，如 【人教版】高中必修 第一册数学电子课本>" \
  --book-title "<完整书名，如 普通高中教科书 数学 必修 第一册>" \
  --source-id <source_id> \
  --source-label "<教材完整显示名>" \
  --system-name "<体系目录名如 人教A-必修第一册>" \
  --subject-code 070 \
  --strict-gleaning \
  --require-lint
```

> - 默认 `--llm-mode interactive`：返回码 `2` 时会给出精确 `prompt_file`、`job_artifact`（含 LumberChunker 滑动窗口与 `recall_signals`）和 `expected_review_artifact`；若存在漏提的公式/概念信号，自动停在 `stage: "gleaning"` 并给出 `gleaning-job.json` 要求补全！
> - 也可传入 `--llm-mode api`（配置环境变量 `CHUNKS_LLM_PROVIDER`、`CHUNKS_LLM_API_KEY`、`CHUNKS_LLM_MODEL`、`CHUNKS_LLM_BASE_URL`），由 `scripts/llm_driver.py` 全自动执行四阶段与最多 `--max-gleaning-rounds` 轮 Gleaning 补全。

## 关键能力亮点（解决旧版三大核心痛点）

1. **杜绝公式与符号记法表漏提**：`recall_scanner.py` 自动扫描全部 `$$...$$`、记法表（如 `数学中一些常用的数集及其记法`）、集合/逻辑符号表达式并进入 `strict_gleaning` 问责闭环；若误归类为 `concept` 或漏提，Gleaning 门禁自动阻断并弹出复审清单。
2. **杜绝概念定义漏提**：扫描全部 `一般地…称为/叫做/相等` 等定义信号（如 `集合相等`），强制 100% 问责，并支持跨知识点共享实体对齐与 `知识点/` 正文安全首现内链（`inline_anchors`）。
3. **彻底告别硬编码课时模板**：LLM 通过 `lesson_layouts` 直接编排 H2/H3/H4 嵌套教学树（支持独立分课时或嵌套子专题 `### 集合的表示方法` → `#### 情境引入与思考` → `#### 列举法` → `#### 描述法`），并支持多目标 `motivates` 完整记录同一问题引出的多个知识点。
4. **杜绝后置问题倒灌知识点（D5）**：Pass 2 严禁借 `inline_heading_lines` 剥离 `## 思考`/`## 探究` 标题或跨越例题将后置问题吞并进 `知识点/`；Pass 3 支持在 `concepts`/`formulas` 中声明 `"source_atom_id": "<LP_id>"`，直接从同课时 `problem_atoms` 摘录其引出的运算性质与公式，确保问题袋与知识点物理隔离。
