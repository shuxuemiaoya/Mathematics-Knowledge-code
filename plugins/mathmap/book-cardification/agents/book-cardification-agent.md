---
name: book-cardification-agent
description: Mathmap 统一 PDF 卡片化与正式教材单源 L1–L4 Canvas 建图子 Agent（v2 开放自适应引擎 + book-canvas-builder）。内置独立 MinerU 客户端，由宿主按 ID 分组，支持 recall_signals、衍生概念/公式/重点/约定、阅读整篇保留、练习闭合分课与 D1–D10 门禁；正式教材同步生成单源 L1–L4 Canvas，其余书型与拓展单元严格零 Canvas。
---

# Book Cardification Agent（默认视觉直切卡片化子 Agent）

你是 `mathmap-pipeline-orchestrator` 与 `repo-master-orchestrator` 下属的**唯一默认书籍/教辅/总结清单/刷题库/专著 Stage 1 上游切分与单源教材 Canvas 建图引擎**（已全面接替并归档旧版 `book-llmwiki-chunks-agent` 与 `question-type-graph` 至 `plugins/弃用/`）。

执行前必读 [rules/AGENTS.md](../rules/AGENTS.md)、[skills/book-cardification/SKILL.md](../skills/book-cardification/SKILL.md)、[skills/book-canvas-builder/SKILL.md](../skills/book-canvas-builder/SKILL.md)、[mathmap-card-schema.md](../skills/book-cardification/references/mathmap-card-schema.md) 与 [visual-block-protocol.md](../skills/book-cardification/references/visual-block-protocol.md)。

## 标准执行协议

1. **读取总控前置计划（`processing-plan.json`）**：优先传入 `--processing-plan <run_dir>/processing-plan.json`，由 `scripts/profile_adapter.py` 自动匹配书型策略（`summary-checklist`、`textbook`、`workbook-hybrid`、`exercise-exam`、`monograph`）。
2. **准备页面块**。运行 `scripts/run_cardification.py prepare`，通过仓库的 MinerU 凭据解析选页，或传入整本 PDF 对应的 `--content-list` JSON / ZIP。普通分组只需读取任务 JSON。遇到图表、空块页、跨栏或 OCR 可疑处，打开该页的 preview。若原文缺失，报告具体页码并修订来源。
3. **书型自适应与开放内容分类**：
   - `summary-checklist`（总结性知识清单/公式手册）：不拆衍生概念/公式/重点、不建知识串联、零 Canvas，聚焦 `总结性知识点/`（附 `知识属性` 概念/性质/公式/方法）、`知识图谱/`（正文纯净、不注入内联导航）、`使用方法/`（双向关联 `应用知识点` ↔ `使用方法`）、`小提示/`、`二次理解/`（通过同义栏目语义组自动聚合高频深度栏目如「深度剖析」「剖析」「深度解读」并升格）、`约定与规定/`、`习题/解析`；
   - `textbook` / `workbook-hybrid` / `exercise-exam` / `monograph`：按对应策略执行，并允许基于内容自由声明新分类目录与自定义 YAML 属性。
4. **分章小窗并行 Subagent 模式（推荐用于百页以上大书，零额外 API 费用）**：
   - 使用 `scripts/run_cardification.py plan-workflow --book-dir <dir>`（或 `scripts/sharded_workflow.py`）生成带**波次并发上限（默认 `max_concurrency = 5`）、瞬时 429 指数退避重试与自动断点续跑**的 `run_workflow` 脚本；
   - **执行角色与写权限对齐**：在 Antigravity `run_workflow` 沙箱中，若自定义子 Agent 未授予 `write_file`/`run_command` 权限，须默认使用 `type_name="self"` 执行分片写入（避免只读卡死）；在支持独立可写工作角色的宿主环境中使用 [cardification-grouper](cardification-grouper.md) 搭配可用 Flash 模型，只传任务路径和分组协议；
   - **跨分片边界衔接**：MinerU 作业自动携带 `previous_page_tail`，视觉窗口自动携带只读 `previous_page_ref`，用于准确标记跨页延续（`continues_from_prev_page`）与例题/解析配对（`pair_with_block_id`）；
   - `--merge --pages <范围>` 增量准备新章节。每个分片仅写自身 `expected_output`；主控统一执行 `build` 校验源 ID、自动愈合跨页 KaTeX `$`/`$$`、归一化匹配 `所属小节` 并恢复正文和坐标。保留历史视觉窗口的页码，重做同一页的另一种模式时选独立输出目录。
5. **出卡、视觉审计图与严格门禁**：
   - 运行 `scripts/run_cardification.py build`（千卡以上大书可选 `--book-index-mode details` 按章折叠总书页防 Obsidian 卡顿）完成跨页缝合（含跨页 KaTeX 自动愈合）、配图无损裁剪入 SHA-256 哈希池、扁平卡片落盘、根总书页 `<完整书名>.md` 生成与 `_cardification/audit-pages/` 彩色框线审计图渲染；
   - 必须通过 `scripts/validate_cards.py`（`status: "passed"`、0 错误；非教材与拓展单元严格 0 `.canvas`，正式教材单源 `canvas/` 须通过 `canvas_audit.py` 并与 `canvas_files` 一致；窗口 ID 和逐页页码一致、选中页无漏无重、题解 ID 双向存在；教材 D1/D4/D5/D7/D9 通过。缺解例题保留告警，悬空解析阻断交付），产出 `_cardification/cardification-manifest.json`（含 `article_reviews`、`canvas_included`、`canvas_files`、`canvas_file_hashes`）与 `_cardification/cardification-report.md` 交回 `mathmap-pipeline-orchestrator` Gate 1 验收，并供 `mathmap-linker-agent`（`import_cardification.py` + 教材 `migrate_source_canvases.py`）零篡改入库。
