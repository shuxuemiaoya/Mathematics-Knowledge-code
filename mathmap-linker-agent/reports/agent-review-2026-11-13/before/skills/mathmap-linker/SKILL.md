---
name: mathmap-linker
description: Integrate selected textbooks into MathMap's eight-folder atom/organization structure, shared exercise, knowledge and concept/formula identities, motivating problem bank, independent publisher/teacher organization systems, provenance and learning links. Also supports protected legacy MathMap import review.
---

# MathMap Linker

Read [the source-independent atom contract v2](references/atom-contract-v2.md) before imports or atom changes. New imports use it by default. All four atom categories keep sources in the body, not YAML. Knowledge/problem/concept files use content names only; stable IDs stay in properties. Q/A use independent 12-digit IDs with mathematics subject code `070`. Questions require both chapter and question-type classification lists and embed supplied answers directly after the stem. Published legacy sources need a separate reviewed migration.

For the persistent cross-source Wiki and interactive graph, collaborate with
`mathmap-wiki`. This skill owns warehouse ingestion; `mathmap-wiki` owns reviewed
graph identities, synthesis and publication above it. The native importer accepts
`--change-set-out <json>` with `--apply` to hand off a successful import. A graph
integration request does not authorize unrelated source imports or UI redesign.

Use four equally important atom/organization pairs: **习题 / 题型**, **知识点 / 知识串联**, **问题袋 / 问题归类**, **概念或公式 / 公式总结**. Keep atom notes flat, and preserve each publisher/teacher organization independently. `题型` is exercise organization. The fourth atom category is `概念或公式` (`concept_formula`, stable CID): shared definitions/formulas with each source's wording in labeled body sections. Keep only identity/content properties on these atoms, no source fields or generated backlinks/organization navigation. Hidden import records preserve exact many-to-many provenance. `公式总结` imports actual source-provided summaries only, never automatic chapter projections. Without a reviewed summary, create zero pages and no source subdirectory. Keep complete explanations in knowledge points and preserve existing published identities; do not automatically split or migrate them.

Use `组织层/` for book, chapter and topic reading pages that link existing
organization views. Follow the [upper organization workflow](references/six-folder-layout.md#上层组织与阅读顺序)
to preview and review these pages after a source is imported.

## Six-folder workflow

Read [six-folder-layout.md](references/six-folder-layout.md) as the target architecture. Solutions are independent atoms in `习题/解析/`; each of the five atom containers has its own `attachments/` pool. For content hashes, image ownership, Markdown paths and web publishing, read [atom-media.md](references/atom-media.md). For explicitly authorized textbook imports, read [reviewed-book-import.md](references/reviewed-book-import.md) and use `scripts/import_book_graph.py`. Audit current files and review exact semantic boundaries, duplicate identities, source ownership and learning relations before apply. A design discussion does not authorize corpus import. The following legacy prototype uses a different layout.

Identity deduplication applies to shared exercise, knowledge, motivating-problem and concept/formula atoms. Source-specific organization trees remain independent even when titles or children coincide. Keep source variants and record organization, dependency and motivation as different relations.

## Note presentation

For knowledge-point boundary, completeness or numeric-name repair, read
[knowledge-refinement.md](references/knowledge-refinement.md). Use the dedicated
`prepare → plan → apply` workflow rather than overwriting a published source
with a full import. The current Agent reviews learning objectives and source
compositions, then independently audits each complete explanation. Knowledge
filenames in v2 use the content name only; YAML retains the KID,
`knowledge_number` and `learning_objective`, while source-span evidence stays in hidden records. The global
ledger appends without reuse, and approved refinements are replayed on reimport.
Questions, problems and concept cards keep their bodies and identities; only
necessary knowledge references change.

For all four v2 atom categories, put source labels and complete source-specific wording in the body, never source YAML properties. Concept/formula atoms omit generated “引用本原子”“所属组织” and other navigation. Questions and answers omit title properties, generated headings and organization navigation; embed all available independent answers after the question, followed by related knowledge and source attribution. Both question classification dimensions are required properties, including explicit empty lists. Place existing “情境引入与思考” before knowledge explanations; return links remain ordinary links and note-embed cycles are rejected. Source-property presentation is supported only for frozen legacy sources pending reviewed migration.

## Problem organization

Read [problem-organization.md](references/problem-organization.md). Import only the thought, strategy or model organization actually supplied by the source. A source with concrete problems but no such organization imports zero classification pages (`not-in-source`); this is valid and does not require filling the folder. A chapter list is source navigation, not thought classification. Source problem text alone does not prove that a classification exists. Create editorial categories only when the user separately and explicitly requests that work; never require every problem to have a category.

## Legacy multi-source prototype

Read [multi-source.md](references/multi-source.md) only when examining the older prototype's manifest, review rules and commands. Its physical output layout is superseded by the eight-folder design.

1. Freeze each selected source with `scripts/integrate_sources.py prepare`. It accepts native `book-graph.json` and inventories other Markdown sources. Every visible source file must be a node, a resource, or an exclusion with a reason. Unclassified nodes require a decision.
2. Compare source meanings, definitions, conditions, aliases and problem-solving intent against the existing unified catalog. Assign a shared `canonical_id` only when meanings match. Titles, filename similarity and content hashes are candidate signals, never sufficient semantic authority. Preserve differing treatments under labeled source sections; keep homonyms distinct. A compound teaching unit can explain several virtual knowledge nodes without splitting its original content.
3. Preserve every organizer and its child order. Do not merge two organization trees because they contain the same concepts. Connect knowledge points/types back to all applicable organizers.
4. Review links in both directions: prior knowledge; motivating situations/questions; derivation/proof; subsequent knowledge, types, examples and exercises. Carry existing evidence forward and add reviewed cross-source relationships with evidence. Do not infer prerequisites from chapter order. Report absent relationships; record `relation_notes` when a relation is genuinely inapplicable in the selected scope.
5. Mark the source review `passed` only after identity, coverage, structure and relation review. Keep its frozen digest binding. Generate a dry-run report, resolve conflicts/errors and review identity candidates and relationship gaps, then apply within the user's authorized scope.

```bash
python3 scripts/integrate_sources.py prepare <source_root> <stable_source_id> <source_label> --out source-review.json
python3 scripts/integrate_sources.py plan <vault_root> reviewed-import.json --plan-out integration-plan.json
python3 scripts/integrate_sources.py plan <vault_root> reviewed-import.json --apply
```

All content goes under the chosen `output_dir` (default `mathmap`): shared `知识点/` and `题型/`, independent `组织/<source_id>/`, and source content, exercises and resources. The persisted catalog retains many-to-many source membership and directed relation evidence. Adding a source retains previously imported sources and updates affected relationship endpoints.

## Protected legacy imports

Use `scripts/link_to_mathmap.py` for the older question/answer/Tier-2/Tier-3 layout, not as a substitute for four-part integration. Read [operations.md](references/operations.md) for bootstrap, legacy tier rules, unmatched question types and Canvas schemas. Preview with `--dry-run --plan-out`, then use explicit `--apply` after checking the report. Legacy unmatched knowledge points need reviewed mapping; `--allow-create-knowledge-points` requires authorization.

## Data integrity

- Preserve manual edits. Update only files matching their stored baseline; recheck destinations before apply. Conflicts stay in place and receive review proposals. Back up changed files.
- Keep source IDs and node keys stable; display labels are not identities. Source removals and changes to published canonical identities require a separate reviewed migration.
- Do not silently ignore notes, overwrite source-specific interpretations, or treat a pending/stale review as complete.
- Update Canvas only when requested, through the additive updater. Preserve layout; exercise/homework organizers do not become Canvas files.
