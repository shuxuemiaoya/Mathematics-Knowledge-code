# Exam Paper Parser Agent Contract

This directory is the dedicated home for the **Exam Paper Parser Agent**, specialized in processing standardized high-school mathematics exam papers (PDF/Word) into atomic Obsidian question and answer notes for the MathMap vault.

## Orchestrator Integration & Handoff Contract

- **Routing owner**: `mathmap-pipeline-orchestrator` dispatches `exam-paper` sources to this agent (`exam-paper-parser-agent`) via `scripts/intake_triage.py` and records it as a `stage1_upstream_cut` dependency in `contracts/pipeline.json`.
- **Input criteria**: standardized exam-and-solution PDF/Word files (e.g. 高考真题、期中/期末、月考、模拟卷带解析版) that already contain authoritative answers/solutions. Scanned unordered page images without structured exam layout belong to `materials-acquisition/exam-paper-organizer`, not this agent.
- **Outputs**: per-paper vault output follows `[skills/exam-paper-parser/references/output-contract.md](skills/exam-paper-parser/references/output-contract.md)` (`<试卷名>.md`, `questions/Q*.md`, `questions/answers/Q*A1.md`, images); staging holds `exam-paper-manifest.json` and `final-audit-report.json`, and the run must pass `audit_manifest` before completion.
- **Canvas policy**: strictly ZERO `.canvas` files. No synthetic index notes, no directory-tree Canvas.
- **Downstream handoff**: this is a standalone upstream producer; current `mathmap-pipeline-orchestrator` does not auto-import its output into `mathmap-linker-agent` / `mathmap-curator-agent`. Any future vault ingestion must be added explicitly to the pipeline contract and gated.

## Pipeline Sequence

```text
Stage 0: Title Standardization & Anonymous Recovery (PDF Page 1 Text)
  ↓
Stage 1: 6-Attribute Metadata Extraction (年份/学校/地区/年级/学期/考试种类 via LLM & Rules)
  ↓
Stage 2: Cached Forced OCR (MinerU SHA-256 Cache)
  ↓
Stage 3: Noise Cleansing (Strip Draft Paper, Work Areas, and isolate Answer Section Header)
  ↓
Stage 4: Deterministic Section/Question Splitting + Strict Choice/Fill-in Answer Extraction
  ↓
Stage 5: Difficulty Normalization (1~5 scale into Frontmatter, strip from prose)
  ↓
Stage 6: Stable QID Allocation + questions/ and answers/ Vault Output + Strict Audit Gate
```

## Invariants & Rules

1. **Strict Scope & No Canvas**: Do NOT create `.canvas` files. Do NOT create multi-tier category subdirectories.
2. **Topology Consistency**: Strictly follow `questions/` and `questions/answers/` topology, matching master MathMap vaults.
3. **Question Number Integrity**: Preserve original printed question numbers across all sections.
4. **Forbid '详见解析' for Choice and Fill-in**: Choice and fill-in questions MUST have non-empty, authoritative answers and NEVER be "详见解析".
5. **Difficulty Attributes**: Convert `## 难度 | ★★★★★` into numeric Frontmatter attributes (`难度: 1~5`) and remove all difficulty markers from question stems and solutions.
6. **Zero-Noise Content**: Clean all watermark/scrap paper (`草稿纸`) lines and exam-answering directives.
7. **Zero Explanation Swallowing**: Substantive derivation steps, formulas, and explanation text in source answers must NEVER be lost or reduced to "本题未单列解析。" due to regex or marker cleansing.
8. **Conditional Analysis Rendering**: Do NOT output the `【分析】` callout or dummy placeholder lines ("本题未单列分析。") when no substantive analysis exists in the source. Answers must strictly consist of only `【答案】` and `【解析】` in such cases.
9. **Strict Audit**: `audit_manifest` must pass with zero errors before considering any task successful.

