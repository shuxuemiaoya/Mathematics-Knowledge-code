---
name: question-type-content-segmentation
description: Split immutable hierarchy content into functional nodes and stable-ID atomic question notes without changing source content. Use after reviewed hierarchy coverage passes and before answer matching.
---

# Question Type Content Segmentation

Read `references/content-manifest.md`. Plan from the immutable hierarchy corpus,
then apply the passed manifest with `scripts/segment_content.py`. Map literal
labels only through reviewed adapter roles, keep each top-level question and its
subparts together, preserve source content, and emit standalone direct-child
Obsidian embeds without list prefixes or generated question headings. For synchronized
lecture workbooks, enforce dual-scope isolation via `question_scopes`: bind worked-examples
(`variant-example`) exclusively to question-type sections, bind exercises (`numbered-exercise`)
exclusively to training sections, and strictly exclude theory/knowledge outline sections. Emit
atomic questions and answers directly into the respective leaf organizer subfolder (`{folder}/questions/`,
`{folder}/answers/`). Every generated atomic question MUST carry `所属题型` in its YAML frontmatter (`question_type` in `question-type-manifest.json`): use the normalized source type label when owned by an explicit source question-type subdivision, and require an LLM-judged mathematical question type via `content.reviewed_question_types` for every question inside bands without source type subdivisions (e.g., `能力觉醒`, `素养觉醒`, `强基自招`, `觉醒小卷`). Enforce via `content.require_question_type: true` during final audit.

## Dual-Column Knowledge Atomization

When processing dual-column knowledge + exercise workbooks (`教材帮` / `全解` / `同步讲义`) with `knowledge.enabled: true`, execute `layout_reflow.py` (reflowing MinerU provenance `bbox` blocks into full-width mindmap headers + Left knowledge stream + Right `想一想`/worked-example stream) and `knowledge.py` (`知识点/`, `概念或公式/{概念,公式,重点}/`, `约定与规定/`, `小提示/`, `问题袋/`, `知识串联/`) with automatic `例 N-M` <-> `知识点 N` bindings and strictly ZERO `.canvas` files.
