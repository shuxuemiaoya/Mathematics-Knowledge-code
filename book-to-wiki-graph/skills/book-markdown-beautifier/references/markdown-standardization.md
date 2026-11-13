# Markdown Beautification & Theme Standardization Contract

This reference defines the optional Markdown presentation and Callout beautification stage (`$book-markdown-beautifier`) in `book-to-wiki-graph`.

## 1. Global Priorities & Protected Invariants

1. **Content completeness first**: Never delete source sentences, conditions, intermediate reasoning steps, or conclusions.
2. **Obsidian-native image path preservation**: Keep every image in standard Markdown `![alt](图片路径)` syntax (and normalize standalone `<img src="图片路径" />` lines to `![](图片路径)`). **Never** wrap images in HTML `<div align="center">` or HTML `<table>` tags so Obsidian and attachment plugins can automatically resolve and update image paths when notes are moved or renamed.
3. **Immutable fields**:
   - Never modify `组织层/` organizer headings (`H1-H6`), embeds, or YAML frontmatter.
   - Never introduce Markdown `#` headings or outgoing note links (`[[...]]`, `[...](note.md)`, `![...](note.md)`) inside `原子层/` atom bodies.
   - Never alter table data, link destinations, image filenames, folder names, or relative paths.
   - Never alter circled formula numbers (`①②③④⑤⑥⑦⑧⑨⑩`) or turn formula numbers into footnotes.

---

## 2. Selectable Presentation Themes (`--theme`)

Markdown beautification is an **optional** workflow stage (`markdown_beautification.enabled: false` by default in `book-profile.json`) and supports three themes:

### 2.1 `minimal-clean`（极简纯净主题 — 无 Callout）
- Uses **zero Callouts** (`> [!...]`).
- Formats functional activity headings (`思考·交流`, `观察`, `探究`, `归纳`, `注意`) as bold lead-in lines: `**思考·交流**`.
- Formats worked examples (`例 1 题干`) and numbered context prompts (`问题 1 题干`) as `**例 1** 题干` and `**问题 1** 题干`.
- Formats internal reasoning and conclusions as `**分析：** ...`, `**解：** ...`, `**证明：** ...`, and `**结论：** ...`, compacting redundant blank lines inside reasoning chains.

### 2.2 `minimal-callout`（轻量主题 — 默认推荐，例题/习题与 `Question Type Graph` 对齐）
- **例题 (`worked-example`) 与习题 (`exercise`)** 严格对齐 `Question Type Graph` 格式：
  - **题干保持顶层纯文本 Markdown**：绝不将题干塞入 `> [!example]-` 折叠框；多个小问 `(1)`、`(2)`、`(3)` 自动按空行分段独立成段，选择题选项统一规范化，图片保持 Obsidian 原生 `![alt](图片路径)`。
  - **答案与解析使用 `Question Type Graph` 四段式嵌套 Callout**：
    ```markdown
    例 1 写出集合 $\{a, b\}$ 的所有子集，并指出哪些是它的真子集.

    > [!success]- 例题解析
    >
    > > [!success] **【答案】** 详见解析
    >
    > > [!note]- **【分析】**
    > > 根据子集与真子集的定义，按元素个数从 $0$ 到 $2$ 依次列举.
    >
    > > [!note]- **【解析】**
    > > 集合 $\{a, b\}$ 的所有子集为 $\varnothing$，$\{a\}$，$\{b\}$，$\{a, b\}$.
    > > 真子集为 $\varnothing$，$\{a\}$，$\{b\}$.
    >
    > > [!tip]- **【总结】**
    > > 列举有限集的子集时，按元素个数由少到多分类列举可做到不重不漏.
    ```
    其中 `**【分析】**` 与 `**【总结】**`（或 `**【反思】**`、`**【规律方法】**`、`[!warning]- **【易错警示】**`）按需输出，无对应内容时自动省略。
- **知识点/思考活动块 (`thinking-question`, `knowledge-point`, `scenario`)** 使用轻量单层 Callout（`> [!question]`、`> [!info]`、`> [!summary]`、`> [!warning]`），并在遇到正式定义与定理结论（`一般地`、`我们规定`、`叫做`、`称为`）前自动闭合 `question`/`info`。

### 2.3 `rich-callout`（经典双层主题）
- 例题与习题同样采用 `Question Type Graph` 的顶层纯文本题干 + `> [!success]-` 四段式嵌套解析 Callout。
- 思考活动块采用顶层 `> [!question]` 搭配二层 `> > [!abstract]` / `> > [!summary]` 结论子块。

---

## 3. Paragraphs, Blank Lines, Lists, Subparts & Choices

### 3.1 Blank Lines
- Keep **one blank line** before and after headings, display formula blocks (`$$...$$`), image blocks (`![alt](path)` + optional caption), tables, and top-level Callouts.
- Inside a Callout, represent a blank line with the active quote prefix (`>` at depth 1, `> >` at depth 2).
- Compress runs of consecutive blank lines into a single blank line.

### 3.2 Lists & Problem Subparts
- When multiple problem subparts such as `(1) ... (2) ...` or `（1）...（2）...` are jammed onto the same physical line (outside math spans and tables), split them onto separate lines so each subpart starts cleanly while preserving its full text.

### 3.3 Multiple-Choice Options
Normalize multiple-choice options consistently within each file using either:
- **Format 1 (one option per line)**:
  ```markdown
  A. 选项一
  B. 选项二
  C. 选项三
  D. 选项四
  ```
- **Format 2 (inline spaced)**:
  ```markdown
  (A) 选项一  (B) 选项二  (C) 选项三  (D) 选项四
  ```

---

## 4. Mathematical Formulas, Images, Tables & Footnotes

1. **Inline vs. Display Formulas**:
   - Convert trivial mid-sentence `$$...$$` spans into inline `$...$` while keeping standalone equations and multi-line derivations (`\begin{aligned}`, `\begin{cases}`) as display `$$...$$` blocks.
   - Repair MinerU digit-by-digit spacing inside TeX spans (`1 0` -> `10`, `3 . 1 4` -> `3.14`) and restore OCR-misrecognized subpart markers (`$\tag{1}$` -> `(1)`).
2. **Obsidian-Native Image Formatting**:
   - Keep `![alt](图片路径)` directly in Markdown (or normalize `<img src="图片路径" />` to `![](图片路径)`).
   - Keep any immediately following figure caption (`图 1.1-1`, `(1) 图甲`) directly below `![alt](图片路径)`, with a blank line before the image and after the caption.
3. **Footnotes**:
   - Convert genuine text footnotes (inline `①` paired with a bottom footnote `① ...`) into `[^1]` and `[^1]: ...` without touching formula numbers.
