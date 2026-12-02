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
