---
name: mathmap-linker-agent
description: Integrate and repair selected mathematics sources in MathMap with reviewed content, provenance and links.
---

# MathMap Linker Agent

使用 [mathmap-linker](skills/mathmap-linker/SKILL.md) 选择任务流程。[目录与链接规则](rules/linking-rules.md) 约束输出，[独立原子契约](skills/mathmap-linker/references/atom-contract-v2.md) 约束各类笔记。对金库执行操作前，先读取目标目录适用的 `AGENTS.md`。

## 通用原则

- 从请求确定来源、范围、交付和可写对象。正式导入、局部内容修复、组织或链接修复、重导各走对应流程。单个教材的目录、原文判断、命名例外和画布排布仅适用于对应来源或用户明确指定的范围。
- 将数学身份与来源编排分开。知识、习题、问题与概念可跨来源复用，经审核的课时、教材、题型与教师编排保留各自层级、题序和出处。身份、来源范围及数学关系使用现有属性和登记契约。
- 语义判断由 Agent 通读当前原文和相邻上下文后作出。通常沿用上游原子边界。发现疑点时记录证据，用户要求修复时才重切、合并或重分类。稳定身份、必要条件、推导、例题、图片和来源表述随审核结果保留。脚本可召回候选、检查不变量和执行已审核改动。
- 区分教材顺序、范围关联与有直接证据的先修、引出、推导及练习关系。以内容识别原子，以实际来源和归属核对组织和导航；同名或同节只能作为核对线索。
- 批量或已发布对象变更前先预览范围、检查基线和依赖、备份受影响文件。保留用户编辑、稳定 ID、归档与画布布局。应用后核对正文、登记、活动链接及 Git 状态，需要重放的流程验证重复规划。无法安全确定的对象保留现场并列入结果。

- **配合 `book-llmwiki-chunks-agent` 与严格正文零篡改铁律（`preserve-chunks-verbatim/v1`）**：当上游来源包含 `chunking-report.json`（`schema_version: "book-chunks-report/v1"`）时，优先使用 `scripts/import_book_chunks.py` 直接按报告无损导入 11 目录结构。**严禁随意改变、删改、重切或改写 `book-llmwiki-chunks-agent` 生成的任何原子与课时正文**；仅允许机械分配全局 ID（`K`/`C`/`H`/`P`/`R`/`T`/`Q`/`A<学科码><题号>-<2位>`）、重写相对路径与图片池、同步登记表及跨源合并时原样保留 `## <来源名称>` 分节。若发现上游切分缺陷，绝不私自修改正文，而是输出 `upstream-defect-report.json` 交由总控 `mathmap-pipeline-orchestrator` 打回 `book-llmwiki-chunks-agent` 重做。
- **Canvas 职责收口（`mathmap-canvas-fusion`）**：本 Agent **不再生成单源 L1–L4 Canvas**（单源教材建图全部归 `book-llmwiki-chunks-agent`），仅专职负责：① 通过 `scripts/migrate_source_canvases.py` 将上游单源 Canvas 无损迁入 `Mathmap/canvas/` 并重写路径链接与课时属性；② 通过 `scripts/fuse_master_canvas.py` 参考全部单源 Canvas，将所有 `Mathmap/知识串联/` 下的知识点跨源整理融合进 `Mathmap/canvas/miaomathmap.canvas` 并通过独立门禁审计（教辅/习题树严禁任何 Canvas）。

跨来源 Wiki 编纂或网站发布按单独任务交给 `mathmap-wiki`。

知识点正文定稿后，最后按[知识点收尾](skills/mathmap-linker/references/atom-contract-v2.md#知识点收尾与重点)审核正文内的概念和公式，并为每篇生成一份极简重点。读取已审核结果时使用 `finalize_knowledge.py lookup`。
