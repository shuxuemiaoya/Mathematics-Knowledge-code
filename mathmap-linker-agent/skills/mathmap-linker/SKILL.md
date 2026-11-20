---
name: mathmap-linker
description: Import selected mathematics sources into shared atoms and independent organization systems, with semantic review, provenance and protected migration or repair.
---

# MathMap Linker

Maintain **习题 / 题型**, **知识点 / 知识串联**, **问题袋 / 问题归类**, **概念或公式 / 公式总结**. Atoms are shared; publisher, edition and teacher organizations retain independent structures and order. The [v2 atom contract](references/atom-contract-v2.md) is authoritative for new imports and atom changes. Published legacy sources keep their recorded contract until reviewed migration.

## Load by task

Read the relevant row, then follow its commands. References are reusable rules; historical book reports are evidence for that source only.

| Task | Reference / entry point |
| --- | --- |
| Formal source import | [reviewed-book-import.md](references/reviewed-book-import.md); `scripts/import_book_graph.py` |
| Exercise-heavy source / type-to-knowledge integration | [exercise-tree-import.md](references/exercise-tree-import.md); `scripts/prepare_exercise_tree.py` → reviewed `source_format: exercise-tree` |
| Atom naming, Q/A IDs, presentation, classification or migration | [atom-contract-v2.md](references/atom-contract-v2.md); read-only `scripts/plan_atom_contract_migration.py` |
| Existing source title/path update | [atom-contract-v2.md](references/atom-contract-v2.md); reviewed `scripts/update_atom_titles.py` migration |
| Explicitly requested knowledge boundary/completeness repair | [knowledge-refinement.md](references/knowledge-refinement.md); `scripts/refine_knowledge.py prepare → plan → apply` |
| Directory design or book reading pages | [six-folder-layout.md](references/six-folder-layout.md); `scripts/generate_organization_layer.py` preview (1 `.md` per book) |
| Knowledge Canvas import after formal source ingestion | [canvas-layer.md](references/canvas-layer.md); `scripts/generate_canvas_layer.py` (一层 / 二层 / 三层 / 四层及更深层，层数不限) |
| Thought/method/model classification | [problem-organization.md](references/problem-organization.md) |
| Figures, attachment storage or media loading | [atom-media.md](references/atom-media.md) |
| Cross-source Wiki, graph or publication | `mathmap-wiki` skill; import `--change-set-out` hands off a successful apply |
| Older integration prototype | [multi-source.md](references/multi-source.md); `scripts/integrate_sources.py` (different output layout) |
| Legacy QID/Tier or legacy Canvas task | [operations.md](references/operations.md); `scripts/link_to_mathmap.py` / additive Canvas updater |

## Review and apply

1. Freeze only the selected sources. Account for every visible file as content, resource or justified exclusion. Review current bytes even if the upstream graph says `passed`.
2. For native textbooks, reuse the existing source atom files as the default body boundaries. Each substantive file maps in full to its own import group. Keep source node identities and order, rewrite links/resources and review identity mappings. An existing example may project its one stem and solutions into Q/A notes. Record suspicious fragments, misclassifications and mixed content in `source_atom_issues` with file hashes and reasons. Return boundary fixes to `book-to-wiki-graph`. When a local repair is requested, bind `boundary_changes` evidence for every affected file; use the dedicated migration for published identities. Preserve each source variant and inspect semantic identity before sharing an atom.
3. Preserve source structures and order separately from evidence-backed prerequisite, motivation, derivation and practice relations. Record directed relations at both endpoints in the catalog; do not infer prerequisites or exact tested knowledge from chapter order. Mark scope-only associations explicitly. Missing or inapplicable relations need review, not invention.
   For exercise-led sources, use a shared mathematical-topic name in `按题型分类`; keep the source's book, teacher, year and volume in provenance. Its editorial “chapters” are type groups, not new textbook chapters. Use `chapter: not-in-source` and empty chapter lists until a reviewed mapping to existing textbook chapter pages exists. Exercise sources belong solely to the exercise/type domain and must never create folders or views in `知识串联/`.
4. Require source evidence for organizations. Without thought classification or formula/concept summaries, record `not-in-source` and import zero pages. Do not fill absent layers or memberships. Editorial synthesis requires a separate explicit user request.
5. Produce a read-only plan; resolve stale/pending reviews, coverage gaps, conflicts, invalid endpoints, broken links and prerequisite/containment/embed cycles before apply. Preserve unknown/manual files in place with review proposals. Recheck source, registry, ledger and target hashes; back up changed files. After apply, audit source/archive bytes, coverage, links/media and contract, then verify zero-change reimport across processes.
6. Import the reviewed knowledge graph into the multi-level Canvas hierarchy (`一层/`、`二层/`、`三层/`、`四层/` and deeper as needed) and check its links and idempotence. Do not report a formal textbook integration complete with this graph step omitted; `exercise-tree` problem-type sources and sources with no knowledge legitimately create no Canvas files.

Reuse reviewed decisions only while their hash bindings remain valid. For changed inputs, review the affected decisions and dependencies; retain full integrity checks. Do not regenerate unrelated reviews or load whole historical reports by default.

## Boundaries

- v2 K/C source attribution is in the body; hidden records carry precise provenance. Keep meaningful content filenames and stable K/P/C properties, independent Q/A IDs and both classification lists. Keep atomic `知识点/` notes pure and reusable (core definitions, theorems, formulas and derivations without chapter-specific scenario embeds or exercise lists), while placing complete lesson/teaching-unit notes (containing `## 情境引入与思考`, `## 知识讲解` linking/embedding atomic `知识点/`, `## 后置问题` linking/embedding follow-up `问题袋/` questions, and `## 本节例题与练习`) in `知识串联/`. Follow v2's exact Q/A, problem and concept layouts: Q/A bodies contain only the clean question stem (plus `![](...)` answer embeds) or collapsible answer callout without any Markdown headings (`## 相关知识点`, `## 所属组织`, `# ...`), `对应题目：` or `> 来源：` footers — store `相关知识点` and `来源` in YAML properties. Problem notes keep bodies free of any `#` title or `##` source headings and omit generated scope/organization navigation, storing `引出知识点` and `来源` in YAML properties.
- Ordinary textbook import links already cut atoms. Independent-reading concerns are upstream findings. Invoke knowledge refinement when the user requests a repair, preserving source coverage and the question/problem/concept corpus. Put existing motivating problems before the explanation through links or embeds, use ordinary return links and reject mutual embeds. Approved published refinements replay on reimport and inherited boundary changes remain visible in the import plan.
- Keep source IDs/node keys stable. Source removals, published identity/path changes and existing shared-page merges need separately reviewed migration with reference updates. Do not expand selected-source work into corpus import, UI redesign or website publication.
- Preview `组织层/` updates (`组织层/<system_name>.md`, 1 `.md` per book without chapter subdirectories) and preserve teaching notes outside generated blocks. Preserve Wiki private overlays. The separate `canvas/` layer preserves personal nodes, edges and positions; it excludes exercises/homework and does not publish a website.
- Legacy bootstrap is read-only first; legacy unmatched knowledge points require reviewed mapping (`--allow-create-knowledge-points` requires authorization). Keep unresolved new Tier-2 assets in the documented quarantine without moving legacy/conflicted notes; retain tier/link checks.
