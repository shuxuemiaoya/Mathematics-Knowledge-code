---
name: book-llmwiki-chunks
description: LLM-native textbook chunker and single-source Canvas builder (v3 · Karpathy LLM Wiki + LumberChunker + PageIndex + GraphRAG Multi-Pass Gleaning). Cuts any textbook or mathematics book into Mathmap's 11-directory layout with zero hardcoded semantic rules, mandatory concept/formula/convention/tip recall gates, LLM-authored hierarchical lesson layouts, safe inline concept/formula links, root cover-to-cover book reader, single-source L1-L4 Canvas bundle (via book-canvas-builder), and a structured chunking-report for mathmap-linker-agent.
---

# Book LLMWiki Chunks (v3 · LLM 原生多轮切分与单源建图引擎)

将教材/讲义/数学专著由**大模型主导**精准切分为 **100% 符合 `Mathmap` 十一目录规范** 的高质量单书切分包（零语义硬编码），附带根目录完整通读全书入口 `<完整书名>.md`、单源正式教材 L1–L4 Canvas（配合 `book-canvas-builder` 技能生成于 `<chunk_out>/canvas/`）以及 `chunking-report.json/.md`。

## 四阶段认知提示词（Karpathy Schema-as-Product）

- [Pass 1 · 层级教学目录与课时树建模](../../prompts/01_structure_tree.md)（PageIndex 范式）
- [Pass 2 · LumberChunker 滑动窗口切分与自主 `lesson_layouts`](../../prompts/02_lumber_chunking.md)
- [Pass 3 · GraphRAG 多轮 Gleaning 概念/公式/重点提取与内链锚点](../../prompts/03_semantics_gleaning.md)
- [Pass 4 · Karpathy Critic Lint 语义终审](../../prompts/04_critic_lint.md)

## 参考规范

- [Mathmap 11目录与命名契约](references/mathmap-11dir-contract.md)
- [十类高频缺陷前置门禁](references/ten-defect-gates.md)
- [分类、定义召回与连续讲解复核](references/source-boundary-review.md) — Pass 2/3/4 必须读取；规定/小提示、同一行多定义、图注及短尾片段、连续组与整句链接。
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

## 协同双轨模式（与 `question-type-graph` 合作）与多学科/论文支持

- 处理知识点与题型混合双栏教辅（`--genre workbook-hybrid --cooperative-handoff <qtg-to-chunks-handoff.json>`）时，运行 `scripts/cooperative_ingest.py`（或 `run_chunks_pipeline.py --cooperative-handoff ...`），直接基于 `question-type-graph` 导出的 BBox 分栏复原知识流提取 Mathmap 十一目录知识原子并回填清洗小节主笔记（如 `6_1_平面向量的概念.md`），自动绑定 `例 N-M` QIDs 并**严格禁止生成 `.canvas`**。
- 处理科研论文/理论专著（`--genre paper-monograph`）及物理/化学等其他学科（`--subject <key>`）时，遵守总控 `processing-plan.json` 规划契约。

## 关键能力亮点（解决旧版三大核心痛点）

1. **杜绝公式与符号记法表漏提**：`recall_scanner.py` 自动扫描全部 `$$...$$`、记法表（如 `数学中一些常用的数集及其记法`）、集合/逻辑符号表达式并进入 `strict_gleaning` 问责闭环；若误归类为 `concept` 或漏提，Gleaning 门禁自动阻断并弹出复审清单。
2. **杜绝概念定义漏提**：扫描全部 `一般地…称为/叫做/相等` 等定义信号（如 `集合相等`），强制 100% 问责，并支持跨知识点共享实体对齐与 `知识点/` 正文安全首现内链（`inline_anchors`）。
3. **彻底告别硬编码课时模板**：LLM 通过 `lesson_layouts` 直接编排 H2/H3/H4 嵌套教学树（支持独立分课时或嵌套子专题 `### 集合的表示方法` → `#### 情境引入与思考` → `#### 列举法` → `#### 描述法`），并支持多目标 `motivates` 完整记录同一问题引出的多个知识点；**严禁将小节开头回顾/导入段落误切作 `知识点/`**（如 1.4 回顾命题结构须归为 `问题袋/情境引入-*` 并挂接组织层与首课）。
4. **杜绝后置问题倒灌知识点（D5）与题干/解析脚注漏拆**：Pass 2 严禁借 `inline_heading_lines` 剥离 `## 思考`/`## 探究` 标题或跨越例题将后置问题吞并进 `知识点/`；`question`/`answer`/`knowledge` 内角标脚注（如 `素数 $^{①}$`、`②这个方法就是“举反例”`、`①此时，如果 q 不成立…`、数轴解法提示）及补充用语表均通过 `recall_scanner` 召回，分别提取为独立 `概念-*`/`小提示-*`/`约定-*` 并通过 `inline_anchors`/`atom_inline_anchors` 在原位建链清理脚注；Pass 3 支持从同课时 `problem_atoms` / `question_answer_footnote_atoms` 通过 `source_atom_id` 摘录 `excerpt`，确保问题袋与知识点物理隔离。

## 阅读栏目与源序呈现

`阅读与思考` 必须整篇保留，使用 `presentation: "whole-source"`，不生成讲解片段。处理此栏目时先读 [阅读与思考整篇保留](references/whole-reading-units.md)。

## 原书布局与被活动穿插的讲解

按原文声明 `exercise_layouts` 保留习题分组；根通读入口与章入口按源位置穿插全部学习单元，章前/节前 P 只嵌入一次。原栏目 P 的标签与可选性分别透传。

同一完整数学目标被 P/Q/A 穿插时，使用 LLM 显式 `teaching_excerpts`（LX）恢复课时源序，并在 `lesson_layouts` 原位引用；LX 是父 K 的源讲解视图，不生成新 K/C/H。仅在覆盖、精确摘要及实际布局均通过时允许完整父 K 保留多段源范围，其他情况继续触发最新 D5。必要前提通过严格 `context_source_ranges` 从同课同 scope 的 P 原文精确复制；纯旁注通过 `tip_consumptions` 原位消费。详见审核协议与报告规范。

练习闭合后的新教学目标必须独立建课时：即使无新标题、无情境引入或例号连续，也须通读原文判定；前后练习各归各课，详见[源边界复核规范](references/source-boundary-review.md#练习闭合后的新课时边界)。Python 仅召回候选并要求跨候选合并时的 LLM 同目标理由，绝不自动切分。

## 例题身份与主要教学作用分开判断

- 一道完整的例题（题干、条件、配图、求解/证明任务及其解答）保持 `question` + 独立 `answer`，`question_role: "worked-example"`；不能仅因它承担推导示范、方法讲解或应用建模主线，就把整道例题改名为 `knowledge` 或额外复制一份 K。
- **例题可以引出其他知识点**：确有来源中的后继独立知识讲解时，在其真实位置保留 K，并以带原文范围与具体理由的 `motivates` 关系声明 `Q → K`（可多目标）。Q 的 `相关知识点` 表示它应用/涉及的已有 K，`引出知识点` 表示它实际引出的后继 K，两者不能混淆；没有后继独立知识讲解则不虚造 K，只保留 Q/A。
- **例题可以成为知识串联的主要讲解内容**：正式教材的一个已审定课时可以由若干例题、完整解答和后置思考承担主要教学，`knowledge_local_ids: []` 是合法状态；既不要求伪造情境引入，也不要求为凑数量创造 K/重点。按 `lesson_layouts` 与 `teaching_sequence` 中的 `worked-example` 记录实际主线即可，不另造“主要讲解知识点”身份。
- Q/A 主导的正式 `lesson-unit` 与纯课后习题集/题型树不同：前者保留知识串联和对应 L3 导航/L4 教学详图，后者继续禁止 Canvas。零 K 课时的 L4 可以 Q、后置问题和已有先修入口组织教学拓扑；连线由 LLM 根据原文通过 `lesson_spec` 明确声明，不能添加空 K 作骨架或凭阅读顺序伪造数学推导。
- 终审逐道核对例题身份、题干/解析尾界与教学作用。只将例题真正引出的独立知识内容切为 K，不能把例题内部求解再复制为 K，也不能因零 K 而删掉整个应用课时。


## 教材切分后的用户审核（必须停下）

教材切分和Gate 1自检通过后，先把完整切分包保存到`<vault>/<初中或高中>/课本/<完整书名>/`，包含各类原子、组织层、课时、题目解析、附件、单源Canvas及报告；同级提供`<书名>（切分审核）.md`。不得只给隐藏缓存或一个入口文件。

展示待审目录与入口，明确请求用户审核当前版本，并暂停。LLM语义终审、静态门禁通过或用户先前的泛化“继续／实施计划”不能替代这次审核。只有用户看过切分成果并明确同意后，才能用总控approve登记与当前完整包哈希绑定的批准，再进入Linker。包有改动即重新校验、重新审核；--retry和--force不得跳过。直接调用Linker写入或Canvas迁移同样受门禁约束。入库后保留切分包，不移走、不清空；已有入库旧版不因创建待审副本而删除。

公共实现和配置见共享插件的`MULTI-SUBJECT.md`及`textbook_review.py`。
