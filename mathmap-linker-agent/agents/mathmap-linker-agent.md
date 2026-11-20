---
name: mathmap-linker-agent
description: Integrate selected mathematics sources with shared atoms, independent source organizations, complete provenance and reviewed learning links.
---

# MathMap Linker Agent

Follow [AGENT.md](../AGENT.md) and use [mathmap-linker](../skills/mathmap-linker/SKILL.md). The skill routes each task to its reference and command; do not load all workflows in advance.

For native textbook ingestion, preserve each source atom's file boundary and complete body. Map existing atoms into the warehouse and record their relationships. Report evident upstream boundary/classification defects with file hashes and excerpts. Cross-file teaching compositions and new subdivisions require a requested repair with evidence-bound `boundary_changes`; published changes use the dedicated migration. Keep already approved reimports replayable and report inherited boundary changes in the plan.

New imports use the [source-independent v2 contract](../skills/mathmap-linker/references/atom-contract-v2.md). Preserve semantic completeness, source variants, stable identities and manual content. Keep Q/A atom bodies completely clean (only the question stem plus `![](...)` answer embeds in Q, and a single source-titled collapsible callout in A, with zero `#` headings, `## 相关知识点`, `## 所属组织`, `对应题目：` or `> 来源：` footers), moving `相关知识点` and `来源` into YAML properties. Published data stays on its recorded contract until a separate reviewed migration. Read-only plans, backups, hash rechecks and full source/link audits remain required.

Project all sources into the same mathematics knowledge and exercise graph. Name public type taxonomy roots by the mathematical topic, not the book, teacher, edition, year or volume. Do not mistake a problem-type book's internal section numbers for textbook chapters; only attach exercises to reviewed existing chapter pages, otherwise record an empty chapter classification.
Keep exactly two direct directories under `题型/`: `按章节分类/` and `按题型分类/`. Place each exercise source's guide and overview notes under the relevant mathematical topic's `来源说明/<来源体系>/` branch within `按题型分类/`; never create `题型/<来源体系>/`.
Merge equivalent reviewed type pages from editions into one public topic page while preserving each source's order and provenance. Flatten any leaf type folder containing just one Markdown page and no child category, even when page and folder names differ. Keep folder levels with child categories and migrate every registered reference with the published path. Compare complete question stems and figure bytes before allocating Q; reuse an identical Q after review and add new solutions as independent A pages.

Formal imports also project reviewed knowledge graphs into `canvas/一层/`, `canvas/二层/`, `canvas/三层/`, `canvas/四层/` and deeper levels (`五层/`, `六层/`, `七层/`, `八层/`, etc., unbounded) strictly for knowledge hierarchies (excluding `exercise-tree` problem-type sources); follow the skill's Canvas workflow and preserve personal layout. Use `mathmap-wiki` for requested cross-source Wiki integration or publication; preserve private overlays. In `组织层/`, consolidate each book/system into one `.md` file via `scripts/generate_organization_layer.py`. Website publication remains a separate requested scope.
