---
name: book-markdown-beautifier
description: Optional Markdown presentation standardization and theme-based Callout beautification stage for materialized book-to-wiki-graph or Obsidian textbook Markdown notes. Preserves all source content, frontmatter, Obsidian-native Markdown image paths, formulas, reasoning chains, and graph invariants while offering three selectable themes (minimal-clean, minimal-callout, and rich-callout).
---

# Book Markdown Beautifier

Own optional Markdown presentation standardization and Callout beautification as
an independent stage in `book-to-wiki-graph`. Do not re-split atoms, alter
organizer hierarchy, add Markdown `#` headings to `原子层/` notes, wrap images
in HTML containers that break Obsidian's automatic path tracking, or introduce
outgoing note links inside atoms.

## Read

- Read [references/markdown-standardization.md](references/markdown-standardization.md)
  before running or reviewing Markdown beautification.

## Themes (`--theme`)

`book-markdown-beautifier` is an **optional** stage (`enabled: false` by default
in `book-profile.json`) and provides three themes:

1. **`minimal-clean`（极简纯净主题 — 无 Callout）**:
   - Uses clean bold lead-in labels (`**思考·交流**`, `**例 1** 题干`, `**问题 1** 题干`,
     `**分析：**`, `**解：**`, `**证明：**`, `**结论：**`) with zero Callout blocks (`> [!...]`).
   - Performs full OCR noise cleanup, TeX spaced-digit repair, `\tag{n}` subpart
     repair, jammed `(1)(2)` subpart line splitting, `A/B/C/D` choice normalization,
     reasoning blank-line compaction, footnote conversion, and Obsidian-native
     `![alt](path)` image spacing.
2. **`minimal-callout`（轻量主题 — 默认推荐，例题/习题与 `Question Type Graph` 对齐）**:
   - **例题 (`worked-example`) 与习题 (`exercise`)**：与 `Question Type Graph` 规范完全一致——题干保持为顶层纯文本 Markdown（不包裹在 `> [!example]-` 中），多小问 `(1)`、`(2)` 空行分段落独立成行；答案与解析放入外层可折叠 `> [!success]- 例题解析` / `> [!success]- 答案与解析` Callout，内含四段式子块：`> > [!success] **【答案】** <短答案或详见解析>`（展开）、`> > [!note]- **【分析】**`（折叠，无则省略）、`> > [!note]- **【解析】**`（折叠，必填）、`> > [!tip]- **【总结】**`（折叠，无则省略）。
   - **知识点/思考活动块 (`thinking-question`, `knowledge-point`, `scenario`)**：使用单层 Callout（`> [!question]`、`> [!info]`、`> [!summary]`、`> [!warning]`），并在正式定义（`一般地`、`我们规定`、`叫做`、`称为`）前自动闭合 `question`/`info`。
3. **`rich-callout`（经典双层主题）**:
   - 例题与习题同样采用 `Question Type Graph` 的顶层纯文本题干 + `> [!success]-` 四段式折叠解析结构；知识点/思考活动块采用 `> [!question]` 搭配二层 `> > [!abstract]` / `> > [!summary]`。

## Image Policy (Obsidian-Native Path Preservation)

- **Always preserve Obsidian-native Markdown image syntax `![alt](图片路径)`**
  (and normalize any standalone OCR `<img src="图片路径" />` line to `![](图片路径)`).
- **Never wrap images in HTML `<div align="center">` or HTML `<table>` tags**, so
  Obsidian and attachment plugins can automatically track and update relative
  image paths when notes or attachments move.
- Keep adjacent figure captions (`图 1.1-1`, `(1) 图甲`) directly beneath their
  `![alt](图片路径)` line, with clean blank lines (or `>` quoted blank lines inside
  a Callout) before the image and after the image/caption unit.

## Workflow

1. Run when the user requests Markdown formatting/beautification or when
   `markdown_beautification.enabled` is `true` in `book-profile.json`, after
   `materialize_book.py` has produced `组织层/`, `原子层/`, `派生索引/`, and
   `book-graph.json`.
2. Select a theme (`--theme minimal-clean`, `--theme minimal-callout`, or
   `--theme rich-callout`; defaults to `minimal-callout` or the theme configured
   in `book-profile.json`).
3. Optionally run `prepare` to inspect candidate changes across the corpus and
   produce `beautification-jobs.json`.
4. Run `beautify_book_markdown.py` to process every managed atom note in source
   order, verify protected invariants (lexical/math token preservation, image/link
   destinations, Callout continuity, no swallowed formal definitions, no atom `#`
   headings, and no outgoing atom note links), and write
   `markdown-beautification-report.json`.
5. If genuine source OCR defects require source-backed text repair, record them
   in a reviewed JSON recipe and apply them with
   `scripts/apply_reviewed_content_repairs.py --reviewer-confirmed`.
6. Run `validate_book_graph.py` to confirm full graph and Markdown compliance.

## Commands

```bash
# Run with the default lightweight single-level Callout theme (minimal-callout):
python scripts/beautify_book_markdown.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --theme minimal-callout \
  --report <staging_root>/markdown-beautification-report.json

# Run with the ultra-clean Callout-free theme (minimal-clean):
python scripts/beautify_book_markdown.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --theme minimal-clean \
  --report <staging_root>/markdown-beautification-report.json

# Run with the classic 2-level nested Callout theme (rich-callout):
python scripts/beautify_book_markdown.py <book_root>/book-graph.json \
  --book-root <book_root> \
  --theme rich-callout \
  --report <staging_root>/markdown-beautification-report.json

# Audit an already-beautified corpus without modifying files:
python scripts/beautify_book_markdown.py audit <book_root>/book-graph.json \
  --book-root <book_root> \
  --report <staging_root>/markdown-beautification-audit.json
```
