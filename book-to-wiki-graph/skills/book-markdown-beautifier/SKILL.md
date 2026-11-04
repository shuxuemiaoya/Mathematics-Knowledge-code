---
name: book-markdown-beautifier
description: Standardize and beautify materialized book-to-wiki-graph or Obsidian textbook Markdown notes as an independent workflow stage while preserving all source content, frontmatter, asset paths, formulas, reasoning chains, and graph invariants. Use after materialize_book.py (or standalone on an existing corpus) to apply the 概念提取与Markdown排版美化 rules for paragraph spacing, lists, problem subparts, multiple-choice options, inline/display formulas, 1-to-2-level quoted Callouts, single-image centering, multi-image side-by-side HTML tables, proofs, and footnotes.
---

# Book Markdown Beautifier

Own Markdown presentation standardization and Callout beautification as an
independent stage in `book-to-wiki-graph`. Do not re-split atoms, alter
organizer hierarchy, add Markdown `#` headings to `原子层/` notes, or introduce
outgoing note links inside atoms.

## Read

- Read [references/markdown-standardization.md](references/markdown-standardization.md)
  before running or reviewing Markdown beautification.

## Workflow

1. Run after `materialize_book.py` has produced the materialized book corpus
   (`组织层/`, `原子层/`, `派生索引/`, `book-graph.json`, and `book-profile.json`),
   or run standalone against any materialized `book-graph.json` / `book_root`.
2. Optionally run `prepare` to inspect candidate blocks across the corpus
   (worked examples, activity labels, paired `question -> abstract/summary`
   structures, consecutive multi-image groups, and source-completeness warnings)
   and produce `beautification-jobs.json`.
3. Run `beautify_book_markdown.py` (default `run` or `apply` with optional
   `--decisions` and `--repairs`). It processes every managed atom note in
   source order:
   - preserves YAML frontmatter, prose meaning, formula numbering (`①②③`),
     link destinations, and image paths byte-for-byte;
   - removes OCR ornament lines (`#### ● ●`, `● ● ●`) and running headers
     (`人民教育出版社`, running chapter headers), and repairs MinerU spaced
     digits inside TeX spans (`1 0` -> `10`, `3 . 1 4` -> `3.14`);
   - normalizes blank lines, lists, jammed inline subparts `(1)...(2)...`,
     and multiple-choice options (`A. ... B. ...` or `(A) ... (B) ...`);
   - converts functionally eligible activity markers (`思考`, `观察`, `探究`,
     `观察·思考`, `思考·交流`, `操作·交流`, `问题 N`, `注意`, `归纳`, etc.) and
     worked examples (`例 N`, `例题 N`, or `原子层/例题/` notes) into continuous
     `>` quoted Callout containers;
   - closes `> [!question]` and `> [!info]` Callouts before formal definitions
     (`一般地`, `我们规定`, `叫做`, `称为`) or exposition transitions (`可以发现`,
     `由此可见`, `综上所述`);
   - nests worked-example `分析 / 思路 / 点拨` at depth 2 as `> > [!tip]-` and
     `解 / 证明 / 解析 / 解答` at depth 2 as `> > [!success]-`, and nests paired
     conclusions inside `> [!question]` Callouts at depth 2 (`> > [!abstract]`
     or `> > [!summary]`);
   - compacts excessive blank lines inside reasoning/proof chains while
     preserving every deduction step;
   - prioritizes multi-image side-by-side HTML `<table>` layouts for related
     consecutive figures (`(1)(2)`, `甲/乙`, same figure number) and centers
     standalone single images with `<div align="center">` and `<img src="..." width="55%" />`,
     keeping Callout-owned images and captions inside their Callout at the
     proper `>` / `> >` quote depth;
   - converts genuine text footnotes (`①` paired with bottom `① ...`) into
     `[^1]` and `[^1]: ...` without touching formula numbers.
4. Verify protected invariants (lexical/math token preservation, image/link
   destinations, Callout quote continuity, no swallowed formal definitions, no
   atom `#` headings, and no outgoing atom note links), update `book-graph.json`
   and `book-profile.json` with `markdown_beautification` metadata, and write
   `markdown-beautification-report.json`.
5. If genuine source OCR defects (such as missing text or broken TeX) require
   source-backed text repair, record them in a reviewed JSON recipe and apply
   them with `scripts/apply_reviewed_content_repairs.py --reviewer-confirmed`.
6. Run `validate_book_graph.py` to confirm full graph and Markdown compliance
   before or after Canvas generation.

## Hard Rules

- **Organizer immunity**: `组织层/` and `派生索引/` notes are structural index
  files. Never wrap organizer embeds in Callouts or alter their headings.
- **Category-aware Callout discipline**:
  - `原子层/例题/` (`worked-example`): wrap each worked example in collapsed
    `> [!example]-` with depth-2 `> > [!tip]-` (`分析/思路/点拨`) and
    `> > [!success]-` (`解/证明/解析/解答`).
  - `原子层/知识点/` (`knowledge`), `原子层/情景引入/` (`scenario`), and
    `原子层/思考题/` (`reflection-question`): convert only functionally
    appropriate activity/column blocks and inline examples into Callouts; keep
    unlabeled introductions, formal definitions, and continuous exposition
    outside Callouts. Never synthesize `> [!info] 情景引入` when unlabeled.
  - `原子层/习题/` (`exercise`), `原子层/概念/` (`concept`), and `原子层/公式/`
    (`formula`): standardize spacing, subparts, choices, formulas, images,
    tables, and footnotes, but do not wrap routine exercises, definition cards,
    or formula cards in Callouts.
- **Continuous quote depth**: Every line inside a Callout—including formulas,
  `<div align="center">`, `<img .../>`, HTML tables, captions, and intentional
  blank lines—must carry `>` (depth 1) or `> >` (depth 2). `> >` may only
  appear inside an active top-level `>` Callout.
- **Pragmatic audit gate**: Block on real invariant failures (content/math loss,
  broken asset paths, discontinuous Callouts, swallowed formal definitions, or
  forbidden atom headings/links), while reporting suspicious source-OCR
  anomalies (such as unbalanced parentheses in source definitions) as structured
  `warnings` for optional review rather than brittle false-positive blocks.

## Commands

```bash
# One-shot deterministic beautification on a materialized book graph:
python scripts/beautify_book_markdown.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --report <staging_root>/markdown-beautification-report.json

# Optional two-step prepare + apply with reviewed paired-callout/image decisions:
python scripts/beautify_book_markdown.py prepare <book_root>/book-graph.json \
  --book-root <book_root> \
  --output <staging_root>/beautification-jobs.json

python scripts/beautify_book_markdown.py apply <book_root>/book-graph.json \
  --book-root <book_root> \
  --decisions <staging_root>/beautification-decisions.json \
  --report <staging_root>/markdown-beautification-report.json

# Audit an already-beautified corpus without modifying files:
python scripts/beautify_book_markdown.py audit <book_root>/book-graph.json \
  --book-root <book_root> \
  --report <staging_root>/markdown-beautification-audit.json

# Apply reviewer-confirmed source repairs when needed:
python scripts/apply_reviewed_content_repairs.py <repairs.json> \
  --book-root <book_root> \
  --report <staging_root>/content-repair-report.json \
  --reviewer-confirmed
```
