# Markdown Beautification & Callout Standardization Contract

This reference operationalizes the Markdown presentation and Callout beautification rules (derived from `概念提取与Markdown排版美化.md` and `Book to Obsidian Wiki Graph`) as an independent post-materialization stage in `book-to-wiki-graph`.

## 1. Global Priorities & Protected Invariants

1. **Content completeness first**: Never delete source sentences, conditions, intermediate reasoning steps, or conclusions.
2. **Multi-image side-by-side before single-image centering**: Group related consecutive subfigures (`(1)(2)`, `甲/乙`, same figure number, or consecutive numbered figures in one block) into a side-by-side HTML table before centering standalone single images.
3. **Immutable fields**:
   - Never modify `组织层/` organizer headings (`H1-H6`), embeds, or YAML frontmatter.
   - Never introduce Markdown `#` headings or outgoing note links (`[[...]]`, `[...](note.md)`, `![...](note.md)`) inside `原子层/` atom bodies.
   - Never alter table data, link destinations, image filenames, folder names, or relative paths.
   - Never alter circled formula numbers (`①②③④⑤⑥⑦⑧⑨⑩`) or turn formula numbers into footnotes.

---

## 2. Paragraphs, Blank Lines, Lists, Subparts & Choices

### 2.1 Blank Lines
- Keep **one blank line** before and after headings, display formula blocks (`$$...$$`), image blocks (`<div align="center">...</div>` or image tables), tables, and top-level Callouts.
- Inside a Callout, represent a blank line with the active quote prefix (`>` at depth 1, `> >` at depth 2).
- Compress runs of **3 or more consecutive blank lines** into a single blank line.
- Keep a question's stem, images, choices, answer, and analysis/solution adjacent without excessive blank lines.

### 2.2 Lists & Problem Subparts
- Use consistent numbering within the same list level; preserve indentation for nested lists.
- Do not split a continuous list into unrelated paragraphs.
- When multiple problem subparts such as `(1) ... (2) ...` or `（1）...（2）...` are jammed onto the same physical line (outside math spans and tables), split them onto separate lines so each subpart starts cleanly while preserving its full text.

### 2.3 Multiple-Choice Options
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

## 3. Mathematical Formulas & OCR Defect Cleanup

1. **Inline vs. Display Formulas**:
   - Use inline formulas (`$...$`) by default for expressions embedded in prose.
   - Use display formulas (`$$...$$`) for important conclusions, standalone equations, and multi-line derivations (`\begin{aligned}...\end{aligned}` / `\begin{cases}...\end{cases}`).
   - Keep opening and closing `$$` cleanly delimited with blank lines around the display block.
2. **Formula Numbering**:
   - Preserve `①②③④...` formula numbers exactly; never convert them into Markdown footnotes.
   - When OCR misrecognizes a leading problem subpart marker `(1)` as `\tag{1}` outside a real numbered equation, restore `(1)` only when verified or unambiguous.
3. **OCR Artifact & Spaced-Digit Cleanup**:
   - Strip OCR ornament lines/headings (`#### ● ●`, `● ● ●`, `• • •`) and running publisher/chapter headers (`人民教育出版社`, running `第X章 ...` page headers).
   - Repair MinerU digit-by-digit spacing inside TeX spans (`1 0` -> `10`, `3 . 1 4` -> `3.14`) without altering TeX commands or prose.

---

## 4. Callout Recognition, Boundary Closure & 2-Level Nesting

### 4.1 Eligibility & Function-First Selection
Determine Callout type by **pedagogical function**, not by keyword alone. Leave ordinary exposition, ordinary questions, routine exercises (`原子层/习题/`), concept cards (`原子层/概念/`), and formula cards (`原子层/公式/`) as ordinary Markdown. Never synthesize `> [!info] 情景引入` when the source has no explicit label.

| Pedagogical Function | Typical Labels / Cues | Callout |
| :--- | :--- | :--- |
| Observation, thinking, discussion, posing questions | `思考`、`观察`、`讨论`、`交流`、`尝试`、`想一想`、`议一议`、`观察·思考`、`尝试·交流`、`思考·交流`、`回顾·反思` | `> [!question]` |
| Exploration, experiment, discovering patterns | `探究`、`实验`、`做一做`、`观察与猜想`、`操作与思考` | `> [!question]` |
| Explicit source-labeled introduction or activity guidance | `操作·交流`、`情景引入`、`情境引入`、`引入`、`引导`、`问题 1` | `> [!info]` |
| Worked example / demonstration problem | `例`、`例 1`、`例题 1`（或 `原子层/例题/` 主体） | `> [!example]-` |
| Analysis, approach, or hint inside an example | `分析`、`思路`、`点拨` | `> > [!tip]-` |
| Solution, proof, or explanation inside an example | `解`、`证明`、`解析`、`解答` | `> > [!success]-` |
| Pitfall warning, restriction, special note | `注意`、`易错`、`特别注意`、`说明` | `> [!warning]` |
| Background, marginal note, supplementary material | `背景`、`旁注`、`补充材料` | `> [!tip]` |
| Analogy, comparison, auxiliary understanding | `联系`、`区别`、`类比`、`对照` | `> [!note]` |
| Summary, induction, method, rule, core conclusion | `归纳`、`总结`、`小结`、`方法`、`规律`、`结论`、`法则` | `> [!summary]` |
| Unextracted theorem, axiom, property, core knowledge | `定理`、`公理`、`性质` | `> [!summary]` |

### 4.2 Boundary Closure & Deduplication
- **Continuous Quoted Container**: Every line inside a top-level Callout (text, formulas, `<div align="center">`, `<img .../>`, tables, captions, and blank lines) must start with `>`.
- **Automatic Boundary Closure**: Close a `> [!question]` or `> [!info]` Callout immediately before:
  - Formal definition cues (`一般地`, `我们规定`, `叫做`, `称为`, `定义为`, `称之为`, `记作`);
  - Exposition transition cues (`可以发现`, `由此可见`, `综上所述`, `也就是说`, `由上述...可得/得到`);
  - Another functional heading/label, worked example (`例 N`), or exercise heading (`练习`, `习题`).
- **Unlabeled H4-H6 Sentences**: If an H4-H6 line is an unlabeled sentence or question rather than a functional label, remove the `####` heading marker and keep it as an ordinary paragraph.
- **No Label Duplication**: Render the functional label once in the Callout title; remove any duplicate leading label in the body.
- **Cross-Reference Protection**: Never treat prose references such as `例 1 中...` or `问题 1 的结果...` as Callout starts.

### 4.3 Worked Example Callout (`2.4.3`)
Wrap the entire worked example in a collapsed `> [!example]-` Callout. Compact a single-line stem onto the Callout header line (or keep multi-line stems inside `> `), and nest `分析 / 思路 / 点拨` as `> > [!tip]-` and `解 / 证明 / 解析 / 解答` as `> > [!success]-`:

```markdown
> [!example]- 例题 1 题干内容
>
> > [!tip]- 分析
> > 分析内容
>
> > [!success]- 解
> > 解答内容
```

Every line inside a depth-2 Callout—including formulas, images, HTML blocks, tables, and blank lines—must carry the `> >` prefix.

### 4.4 Non-Example 2-Level Callout Nesting (`2.4.4`)
Use a depth-2 Callout inside a non-example Callout **only** when the source forms a genuine paired structure:
- **Leading part**: A task prompt (`问题`、`观察`、`探究`、`尝试`、`思考·交流`) formatted as `> [!question]`.
- **Following part**: A direct conclusion, rule, law, or answer (`> > [!abstract]` or `> > [!summary]` or `> > [!success]-`).

```markdown
> [!question] 思考·交流
> 1. 请你仿照上面的方法说明 $(-2) \times (-5) = 10$。
> 2. 再写一些算式进行计算。你能发现什么规律？与同伴进行交流。
> > [!abstract] 有理数乘法法则
> > 两数相乘，同号得正，异号得负，并把绝对值相乘。
> > 任何数与 $0$ 相乘，积仍为 $0$。
```

---

## 5. Images, Tables & Reasoning Chains

### 5.1 Image Formatting (`2.5`)
- **Path Invariance**: Never modify image filenames, folder names, or relative paths.
- **Multi-Image Side-by-Side (`2.5.2`)**: Prioritized over single-image centering. When consecutive images belong to the same problem, transformation process, concept comparison, or figure number (e.g., `(1)` and `(2)`, `甲` and `乙`, `图 1` and `图 2` in one block), arrange them side-by-side in an HTML `<table>` with unified width and centered alignment.
- **Single-Image Centering (`2.5.3`)**: Format standalone single images as:
  ```markdown
  <div align="center">
    <img src="图片路径" width="55%" />
    <br />
    图号或题注
  </div>
  ```
  (Omit `<br />` and the caption line when the image has no caption.)
- **Captions & Callout Ownership (`2.5.4`)**: Keep captions/figure numbers (`图 1.1-1`, `(1)`, `甲`, `①`) immediately attached to their image. When an image belongs to a Callout, place the entire `<div align="center">...</div>` or `<table>...</table>` inside the Callout with `>` or `> >` prefixes on every line.

### 5.2 Table Formatting (`2.6`)
- Use Markdown tables for simple data tables.
- Use HTML tables for merged cells, embedded images, multi-line formulas, or multi-image side-by-side layouts.
- Prefix every table line with `>` or `> >` when the table belongs to a Callout.

### 5.3 Reasoning, Proofs & Solutions (`2.7`)
- Remove unnecessary blank lines between consecutive steps inside a reasoning/proof/solution chain so the argument reads compactly.
- Preserve every condition, intermediate deduction, reason, and conclusion; never abbreviate a proof.
- Separate `分析`, `解`, `证明`, `解析`, and `结论` clearly (using depth-2 Callouts inside worked examples).

### 5.4 Footnotes (`2.8`)
- Convert genuine text footnotes (e.g., inline `《九章算术》①` paired with a bottom footnote `①《九章算术》...`) into standard Markdown footnotes (`《九章算术》[^1]` and `[^1]: 《九章算术》...`).
- Never convert formula numbering `①②③` or inline enumerated steps `①... ②...` (without bottom footnote definitions) into footnotes.
