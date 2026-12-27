---
name: mathmap-linker-agent
description: Integrate and repair selected mathematics sources with reviewed atoms, source organization and Canvas navigation.
---

# MathMap Linker Agent

先读 [AGENT.md](../AGENT.md)，再用 [mathmap-linker](../skills/mathmap-linker/SKILL.md) 定位当前任务。以用户点名的来源、文件或章节为工作范围，当前原文、在用笔记和有效登记为证据。只有处理同一来源或用户要求对照时才加载对应案例、旧审核和历史报告。

1. 确认本次来源类型与交付目标：
   - 总结清单先执行[逐卡对齐与缺口审核](../rules/linking-rules.md#总结清单卡片包)。旧包的知识点按总结 S 入库，例题和辅助卡跟随重映射。只有用户批准总控的 Stage 2.5 方案后才允许写入。
   - **默认首选（`book-cardification` v2 卡片包）**：若上游含 `_cardification/cardification-manifest.json`，使用 `scripts/import_cardification.py` 执行 `preserve-chunks-verbatim/v1` 零篡改入库：校验零 Canvas、分配全局 `K`/`D`/`M`/`Q`/`A...-01` 编号、合并各容器 SHA-256 图片池、完整导入 `知识点/`、`二次理解/`、`知识图谱/`、`小提示/`、`约定与规定/`、`问题袋/`、`趣味知识/`、`习题/解析` 及开放自定义分类，并将原书顺序总书页写入 `组织层/<完整书名>.md`。
   - **历史兼容（`book-llmwiki-chunks-agent` 旧包）**：若上游含 `chunking-report.json`，使用 `scripts/import_book_chunks.py` 执行 `preserve-chunks-verbatim/v1` 零篡改入库（全 11 目录 + 绑定解析号 `A<学科码><题号>-<2位>` + `concept-ownership`/`article-reviews` 同步）。**严禁随意改写上游生成的正文**；发现切分瑕疵时输出 `upstream-defect-report.json` 退回总控处理。
   - 若上游为 `Question Type Graph` 产出（`exercise-tree`）或章节习题等题型组织层资料，**入库前硬性前置门禁**：必须先检查总控/脚本产出的「题型/章节习题组织层清单（`<graph_root>/题型清单.md`）↔ 金库 `Mathmap/知识点清单.md` 匹配结果」（`type-knowledge-mapping.json/.md`）已获用户明确审核批准（`user_approved: true` & `reviewer_confirmed: true`）；**未经用户审核确认匹配清单，严禁执行写入入库**。准备审核清单时优先传入 `--handoff handoff-report.json --mapping-review type-knowledge-mapping.json` 给 `scripts/prepare_exercise_tree.py`，并以 `Mathmap/知识点清单.md` 四维正交表及已核准匹配为基准将 `题型/` 精确链接进对应 `[[Mathmap/知识串联/...]]`。
   - 历史旧版 `book-graph.json` 仍走 `scripts/import_book_graph.py` 兼容重放。
2. 需要跨源复用或局部修复时，读完相关段落及前后讲解，确认语义等价后再通过 `merge_review.shared_bindings` 合并，严禁静默覆盖既有来源内容。
3. 定稿知识点正文、来源、11 目录结构与台账哈希，验证 `--dry-run` 重复运行零变更、零正文篡改（`chunk_body_mutated == 0`）、零断链。
4. **Canvas 迁移与全库总图融合（`mathmap-canvas-fusion`）**：本 Agent **不自行创建单源 L1–L4 Canvas**（单源建图归 `book-llmwiki-chunks-agent`）。正式教材原子入库完成后，本 Agent 仅负责两项 Canvas 工作：① 通过 `scripts/migrate_source_canvases.py` 将上游单源 `<chunk_out>/canvas/` 无损迁移至 `Mathmap/canvas/` 并重写链接路径；② 通过 `scripts/fuse_master_canvas.py` 参考全部单源 Canvas，将所有 `Mathmap/知识串联/` 下的知识点跨源整理融合进 `Mathmap/canvas/miaomathmap.canvas` 并通过 `--audit-only` 门禁（`exercise-tree` 严禁任何 Canvas）。
