---
name: book-to-wiki-graph
description: Convert a book PDF or source Markdown into a TOC-centered Wiki graph with category-aware joint atomization, pre-materialization relation feedback, derived concept/formula cards, and optional three-level Obsidian knowledge constellations. Use for book conversion, corpus or relation audits, resumes, atomization repair, and learning-map Canvas rebuilds across subjects; do not use for summaries or prose-only exports.
---

# Book to Wiki Graph

Convert any textbook or monograph cleanly without assuming subject, publisher, edition, chapter count, or depth. Independent from `Book to Obsidian Wiki Graph`.

## Read (Load On-Demand Before Each Stage)

- [references/architecture.md](references/architecture.md) — layer/organizer/atom contracts & filename rules
- [references/organizers.md](references/organizers.md) — TOC refinement & activity-heading demotion
- [references/atomization.md](references/atomization.md) — JSON decision schemas, boundary checks & legacy repair
- [references/relations.md](references/relations.md) — dual-layer concept/atom relations & feedback loop
- [references/manifests.md](references/manifests.md) — `book-profile.json`, `book-graph.json`, frontmatter & ledgers
- [references/pdf-conversion.md](references/pdf-conversion.md) — MinerU PDF extraction
- [references/canvas.md](references/canvas.md) — three-level Canvas geometry, ports & PNG review

## Pipeline

1. **Freeze source**: `scripts/init_book.py` creates `book-profile.json` and records source SHA-256.
2. **PDF → Markdown** (when needed): `scripts/convert_pdf.py` (MinerU default; preserves page order, formulas, tables, images, captions, and auditable paths).
3. **Organizer review**: Extract TOC and run `scripts/refine_organizers.py` with digest-bound `organizer-review.json`.
   - Keep printed chapters/sections and coherent synthesized knowledge-topic organizers (`create_organizer: true`); demote pedagogical column labels (`观察`, `思考`, `尝试`, `交流`, `探究`, `回顾·反思`) into atom source ranges.
   - Section child order: `section-introduction` (if shared by siblings) → knowledge topics / knowledge atoms → terminal formal exercise set (attach inline practice to its target topic).
   - No synthesized topic subtree may cross the next retained heading; printed instructional subsections must not become exercise-only. Category-aware preparation/materialization rejects a missing or stale review.
4. **Category-aware atomization (`prepare` → Round 1 → `validate-round1` → `prepare-audit` → Round 2 → `finalize`)**:
   - The current Agent is default reviewer (`llm-category-aware-graph`: LLM exclusively owns knowledge count, boundaries, and concrete disciplinary titles; draft spans are nonbinding hints; never emit `0001-K`, generic suffixes like `·核心概念`, bare list prefixes, raw questions, or OCR noise).
   - Read the numbered source for framing, reader tasks, and author-supplied answers before choosing a partition. Return provisional ranges, `role_spans` and `activity_dispositions` in round one. Round two collects `knowledge_signatures`, local relation seeds and `derived_card_candidates` for the accepted ranges. A single-topic motivating question stays with its setup as `knowledge-motivation`, including for abstract topics. Keep its answer, derivation and conclusion in the following knowledge unit.
   - Standalone question activities (`尝试·思考`, `尝试·交流`, `思考·交流`, `观察·思考`, `回顾·反思`, etc.) or post-knowledge open inquiries use `category: scenario`, `scenario_role: reflection-question` → `原子层/问题/<问题标题>.md` with **only the question stem (no answers/derivations)**, keeping textbook derivations/rules in `knowledge`.
   - Round 2 independently maps teaching roles in bounded overlapping source windows, then reports each supplied first-round boundary action (`keep/merge/resegment`). Check inside each previous atom for missed transitions, especially the start of the author's answer and an independent question after exposition. Return `learning_objective` and `independence_review` for each knowledge atom. `finalize` requires complete compatible role evidence and zero unresolved queue items.
   - *(Legacy repair only)* For unsealed/fragmented legacy corpora without hand-edits, see [references/atomization.md](references/atomization.md) for `repair_legacy_boundaries.py`, `migrate_scoped_introductions.py`, and `migrate_legacy_organizer_ownership.py`.
5. **Pre-materialization relation closure (`$knowledge-relation-mapper`)**:
   - Run `prepare-concepts --atomization-final` → Pass 1 concepts (bare defined term only; definition-form evidence; exercises map only to existing concepts) → `prepare-relations` → Pass 2 candidates & merges (`0.90` explicit, `0.95` inferred with two-ended evidence, `0.97` concept merge) → `prepare-audit` → Pass 3 WCC/DAG/cycle/redundancy/isolation audit → `finalize`.
   - If graph structure exposes bad atom boundaries, run `atomize_book.py prepare-feedback` / `finalize-feedback` (max 2 automatic cycles) and refresh affected relation artifacts.
6. **Atomic materialization**: Once both finals pass cleanly, run `scripts/materialize_book.py --relation-final`.
   - Leaf organizers flatten directly to clear parent-folder filenames (no `topic-xxx` or one-file folders); knowledge atoms use `<具体名称>--NNNNNN.md` with verbatim prose by default (`inject_concept_wikilinks: false`); both `concept` and `formula` cards write collision-safe `<名称>.md` under `原子层/概念/` with complete YAML properties and chapter indexes.
7. **Validate & optional stages**:
   - Always validate with `scripts/validate_book_graph.py`.
   - *(Optional)* Invoke `$book-markdown-beautifier` (`--theme minimal-callout | minimal-clean | rich-callout`) only when requested or `markdown_beautification.enabled: true` (see `../book-markdown-beautifier/SKILL.md`).
   - *(Optional / when `canvas.enabled: true` and applicable to knowledge map)* Run `build_canvas.py` → `canvas_review.py prepare` → view each new or changed PNG (checking logic/direction/ports before aesthetics) → `seal-decisions` → `finalize` → `validate_book_graph.py --canvas-index ... --canvas-review ...`. Exclude non-knowledge/exercise-only sheets from fake Canvases.

## Core Invariants (Non-Duplicated Quick Reference)

- Every nonblank source line is covered once by primary atoms, organizer headings, or reviewed exclusions (zero overlap). Derived cards duplicate minimal formal definition/formula excerpts inside `knowledge` (or `bridge` examples) and do not count toward coverage.
- Organizer subtrees obey interval order; non-exercise printed organizers cannot hold only exercises.
- `book/chapter/section-introduction`: one contiguous atom per owner and role (never `续 2` or media-only fragments).
- Check every kept atom independently before accepting: subject, conditions/notation, figures/captions, task, and solution/conclusion must stand on their own without needing neighbors.

## Resumable entry point

```bash
python scripts/run_pipeline.py <staging_root> <book_root> --source <pdf-or-markdown>
```

Exit `0` means the selected stages completed. Exit `2` identifies a review
checkpoint and names the needed decision artifact. Resume with the same
command or select stages with `--resume-from` or `--stages`. Organizer and TOC
review files go directly in staging, atomization artifacts in
`staging/atomization/`, relation artifacts in `staging/relations/`, and Canvas
review artifacts in `staging/canvas-review/`. The runner verifies the
bindings before reuse. Use `--overwrite` to regenerate superseded generated
jobs and finals after reviewing upstream changes. The runner leaves existing
book editions intact and requests a new destination for a changed graph.
It never supplies model decisions or visual observations.

## Individual commands

```bash
python scripts/init_book.py <source> <staging_root> <book_root> \
  --output <staging_root>/book-profile.json

python scripts/convert_pdf.py <book.pdf> \
  --output <staging_root>/book.raw.md \
  --env-file <project>/.env \
  --report <staging_root>/conversion-report.json

python scripts/refine_organizers.py \
  <staging_root>/draft-book-graph.json \
  <staging_root>/organizer-review.json \
  --output <staging_root>/refined-draft-book-graph.json \
  --report <staging_root>/organizer-review-report.json

python scripts/atomize_book.py prepare <staging_root>/refined-draft-book-graph.json \
  --output-dir <staging_root>

python scripts/atomize_book.py validate-round1 \
  <staging_root>/atomization-jobs.json \
  <staging_root>/round-1-decisions.json \
  --output <staging_root>/round-1-validation.json

python scripts/atomize_book.py prepare-audit \
  <staging_root>/atomization-jobs.json \
  <staging_root>/round-1-decisions.json \
  --output-dir <staging_root>

python scripts/atomize_book.py finalize \
  <staging_root>/atomization-jobs.json \
  <staging_root>/round-1-decisions.json \
  <staging_root>/round-2-jobs.json \
  <staging_root>/round-2-decisions.json \
  --output-dir <staging_root>

# Legacy repair only, after an Agent has reviewed the complete source span:
python scripts/migrate_scoped_introductions.py \
  <legacy_base_manifest> <legacy_atomization_final> <legacy_relation_final> \
  --output-dir <repair_staging>

python scripts/migrate_legacy_organizer_ownership.py \
  <repaired_base_manifest> <repaired_atomization_final> \
  <repaired_relation_final> <legacy_materialized_manifest> \
  --output-dir <repair_staging_2>

python ../knowledge-relation-mapper/scripts/relate_book.py prepare-concepts \
  <staging_root>/refined-draft-book-graph.json \
  --atomization-final <staging_root>/atomization-final.json \
  --output-dir <relation_staging>

python ../knowledge-relation-mapper/scripts/relate_book.py prepare-relations \
  <relation_staging>/concept-jobs.json \
  <relation_staging>/round-1-concepts.json --output-dir <relation_staging>

python ../knowledge-relation-mapper/scripts/relate_book.py prepare-audit \
  <relation_staging>/relation-jobs.json \
  <relation_staging>/round-2-relations.json --output-dir <relation_staging>

python ../knowledge-relation-mapper/scripts/relate_book.py finalize \
  <relation_staging>/concept-jobs.json \
  <relation_staging>/round-1-concepts.json \
  <relation_staging>/relation-jobs.json \
  <relation_staging>/round-2-relations.json \
  <relation_staging>/graph-audit-jobs.json \
  <relation_staging>/round-3-audit.json --output-dir <relation_staging>

python scripts/atomize_book.py prepare-feedback \
  <staging_root>/atomization-final.json \
  <relation_staging>/relation-final.json --output-dir <staging_root>

python scripts/atomize_book.py finalize-feedback \
  <staging_root>/atomization-final.json \
  <staging_root>/atomization-feedback-jobs.json \
  <staging_root>/atomization-feedback-decisions.json --output-dir <staging_root>

python scripts/materialize_book.py \
  <staging_root>/refined-draft-book-graph.json \
  <staging_root>/atomization-final.json \
  --relation-final <relation_staging>/relation-final.json \
  --book-root <book_root> --output-manifest <book_root>/book-graph.json

# Optional Markdown beautification (--theme: minimal-clean | minimal-callout | rich-callout)
python ../book-markdown-beautifier/scripts/beautify_book_markdown.py \
  <book_root>/book-graph.json \
  --book-root <book_root> \
  --theme minimal-callout \
  --report <staging_root>/markdown-beautification-report.json

python scripts/validate_book_graph.py <book_root>/book-graph.json \
  --book-root <book_root>

# Optional Canvas generation and PNG review:
python scripts/build_canvas.py <book_root>/book-graph.json \
  --book-root <book_root> --output-dir <book_root>/Canvas

python scripts/validate_book_graph.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --canvas-index <book_root>/Canvas/canvas-index.json

python scripts/canvas_review.py prepare <book-root>/Canvas/canvas-index.json \
  --output <staging-root>/canvas-review-jobs.json

python scripts/canvas_review.py seal-decisions \
  <staging-root>/canvas-review-jobs.json \
  <staging-root>/canvas-review-draft.json \
  --output <staging-root>/canvas-review-decisions.json

python scripts/canvas_review.py finalize \
  <staging-root>/canvas-review-jobs.json \
  <staging-root>/canvas-review-decisions.json \
  --output-dir <staging-root>/canvas-review

python scripts/validate_book_graph.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --canvas-index <book_root>/Canvas/canvas-index.json \
  --canvas-review <staging-root>/canvas-review/canvas-review-final.json
```

For optional external model execution (explicit `--model` and user consent required):

```bash
python scripts/run_atomization_model.py <jobs-or-audits.json> \
  --round 1 --model <exact-model-id> --execute --output <decisions.json>

python ../knowledge-relation-mapper/scripts/run_relation_model.py <phase-jobs.json> \
  --phase concepts|relations|audit --model <exact-model-id> --execute --output <relation-decisions.json>
```

Completion requires unchanged source digests, zero unresolved review items, passed graph validation (and Canvas validation when built), plus explicit counts for organizers, atoms, categories, resources, and relations.
