# `chunking-report.json` 交接报告规范（`book-chunks-report/v1`）

`chunking-report.json` 位于 `<chunk_out>/chunking-report.json`，是 `book-llmwiki-chunks-agent` 交付给 `mathmap-linker-agent` 与 `mathmap-pipeline-orchestrator` 的**唯一权威结构清单**。

## 顶层字段

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `schema_version` | string | 固定为 `"book-chunks-report/v1"` |
| `contract` | string | 固定为 `"mathmap-chunks/v2"` |
| `canvas_included` | boolean | 固定为 `false`（强制零 Canvas） |
| `body_immutability` | string | 固定为 `"strict-verbatim"`（声明下游 Linker 禁止改写正文） |
| `naming_policy` | string | 固定为 `"prefixed-bound-v2"` |
| `book` | object | `source_id`, `source_label`, `system_name`, `subject_code`, `source_file`, `source_sha256`, `raw_markdown_sha256`, `inventory_sha256` |
| `directory_summary` | object | 全部 11 目录的精确文件数统计 |
| `atoms` | array | 全量原子（K/C/H/P/R/T/Q/A）的 `local_id`, `kind`, `subtype`, `title`, `path`, `file_sha256`, `body_sha256`, `source_range`, 关联 ID 与附件清单 |
| `lessons` | array | 全量 `知识串联/` 课时单元清单（含精确教学流 `teaching_sequence`、`knowledge_local_ids`、`section_intro_id`、`practice_page_path`、`file_sha256`、`body_sha256`） |
| `exercise_pages` | array | 全量 `题型/按章节分类/` 练习页与原习题集清单（含 `role`, `related_lesson_key`, `question_local_ids`, `file_sha256`） |
| `organization_page` | object | `组织层/<体系名>.md` 的路径、摘要与树状章节索引 |
| `concept_ownership` | object | 按 `knowledge_local_id` 索引的 `{focus_local_id, concept_local_ids, article_body_sha256}` |
| `article_reviews` | object | 与 `Mathmap/.mathmap-linker/article-reviews/` 同构的预审记录 |
| `relations` | array | 已审核的 `prerequisite`/`motivates`/`derives`/`continuation`/`uses_convention`/`has_tip`/`practices`/`has_answer` 关系与原文证据 |
| `quality_audit` | object | `validate_chunks.py` 输出的十类缺陷检查、覆盖率、零 Canvas 与零断链结论 |
| `inventory` | object | `<chunk_out>` 内所有产物文件（除报告自身）的相对路径 → `sha256` 映射 |

## 源序呈现与原栏目交接字段

- `exercise_layouts`：LLM 逐页声明的有序 `heading` / `embed` 块；标题包含冻结源 `source_line`，Q 引用使用规范 local ID。所有该页 Q 恰好一次，顺序与原书一致。分组只改变组织页，不改题目正文或数学身份。
- `full_book_reader`：根入口 `root_path`、按章入口 `chapter_paths` 与文件摘要。导引置于第一章之前，扩展学习单元按冻结源位置穿插，已由课时引用的章前/节前 P 不再重复嵌入。
- `exposition_views`：仅为 `知识串联/` 的源讲解呈现视图，不属于 `atoms`，不新增 K/C/H，不参加概念归并。每条含 `local_id`（LX）、`knowledge_local_id`（完整父 K）、`lesson_key`、`path`、`source_ranges`、`source_sha256` / `source_body_sha256`、`source_line_numbers`、`file_sha256`、`body_sha256` 与 `attachments`。下游可显示这些原文视图，但数学归属仍指向父 K。
- `tip_consumptions`：显式记录已绑定 T 消费的源行、原文/卡片摘要、课时及 `source_ownership`。`knowledge-owned` 消费父 K 的课堂显示覆盖；`exclusive` 消费尚未归属其他主干原子的纯提示源行。两种消费都必须在实际课时原位嵌入。
- `teaching_excerpt_audit`：每个受影响 K 的源行数、呈现行数、视图/提示 ID 与实际课时源位置序列。完整父 K 不能再与其视图同时嵌入课堂；每视图恰好一次，覆盖不能有缺口或重复。
- `atoms` 中可包含 K 的 `context_source_ranges`，其来源仅限同课时、同 scope 的明确 P。上下文保存多行 `source_range`、Unicode 字符半开 `char_range`、精确 `excerpt` / `excerpt_sha256` 和必要条件审核；它不参与主干覆盖。完整 K 语义证据与落盘使用同一严格切片。课时显示不带这些复制前提的 LX，避免重复原 P。
- 原栏目 P 透传 `source_activity_label` 和 `source_activity_optional`；`阅读与思考`、`文献阅读与数学写作` 等原栏目身份应保持，不统一改称探究。

Linker 与 Curator 消费 `exposition_views` 时必须作为父 K 的组织呈现内容处理，不得把 LX 升为独立数学知识点，不得从报告重新推断、切分或改写正文。报告仍保持 `canvas_included: false`；Canvas 只由 Curator 负责。
