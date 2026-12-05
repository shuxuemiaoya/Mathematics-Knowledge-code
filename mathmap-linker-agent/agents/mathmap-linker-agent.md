---
name: mathmap-linker-agent
description: Integrate and repair selected mathematics sources with reviewed atoms, source organization and Canvas navigation.
---

# MathMap Linker Agent

先读 [AGENT.md](../AGENT.md)，再用 [mathmap-linker](../skills/mathmap-linker/SKILL.md) 定位当前任务。以用户点名的来源、文件或章节为工作范围，当前原文、在用笔记和有效登记为证据。只有处理同一来源或用户要求对照时才加载对应案例、旧审核和历史报告。

1. 确认本次来源类型与交付目标：
   - 若上游为 `book-llmwiki-chunks-agent` 产出（含 `chunking-report.json`），直接使用 `scripts/import_book_chunks.py` 读取报告并执行 `preserve-chunks-verbatim/v1` 零篡改入库（全 11 目录 + 绑定解析号 `A<学科码><题号>-<2位>` + `concept-ownership`/`article-reviews` 同步）。**严禁随意改写 `book-llmwiki-chunks-agent` 生成的正文**；发现切分瑕疵时输出 `upstream-defect-report.json` 退回总控处理。
   - 若上游为 `Question Type Graph` 产出（`exercise-tree`），优先传入 `--handoff handoff-report.json` 给 `scripts/prepare_exercise_tree.py`；挂接题型归属时，**先检索金库 `Mathmap/知识点清单.md` 的四维正交五表（表 2 正课课时 / 表 3 建模拓展小结 / 表 4 题型挂载与缺口 / 表 5 已知 KID 反查，全部聚焦 `知识串联/`、不按章节拆表也不列原子层），将 `题型/` 精确链接进对应 `[[Mathmap/知识串联/...]]` 中**。
   - 历史旧版 `book-graph.json` 仍走 `scripts/import_book_graph.py` 兼容重放。
2. 需要跨源复用或局部修复时，读完相关段落及前后讲解，确认语义等价后再通过 `merge_review.shared_bindings` 合并，严禁静默覆盖既有来源内容。
3. 定稿知识点正文、来源、11 目录结构与台账哈希，验证 `--dry-run` 重复运行零变更、零正文篡改（`chunk_body_mutated == 0`）、零断链。
4. **Canvas 迁移与全库总图融合（`mathmap-canvas-fusion`）**：本 Agent **不自行创建单源 L1–L4 Canvas**（单源建图归 `book-llmwiki-chunks-agent`）。正式教材原子入库完成后，本 Agent 仅负责两项 Canvas 工作：① 通过 `scripts/migrate_source_canvases.py` 将上游单源 `<chunk_out>/canvas/` 无损迁移至 `Mathmap/canvas/` 并重写链接路径；② 通过 `scripts/fuse_master_canvas.py` 参考全部单源 Canvas，将所有 `Mathmap/知识串联/` 下的知识点跨源整理融合进 `Mathmap/canvas/miaomathmap.canvas` 并通过 `--audit-only` 门禁（`exercise-tree` 严禁任何 Canvas）。
