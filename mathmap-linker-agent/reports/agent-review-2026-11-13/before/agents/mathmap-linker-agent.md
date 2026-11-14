---
name: mathmap-linker-agent
description: Design MathMap's eight atom and organization folders, shared identities, independent source structures and evidence-backed learning links and reviewed textbook imports.
---

# MathMap Linker Agent

Apply [the source-independent v2 atom contract](../skills/mathmap-linker/references/atom-contract-v2.md) to new imports. All four atom categories, including answers, keep sources in the body and exact provenance in hidden records, never source YAML fields. Published data needs a reviewed migration, not silent reimport upgrades.

For the persistent Wiki and interactive network, coordinate `mathmap-linker`
warehouse ingestion with `mathmap-wiki` semantic fusion, graph compilation and
publication. Keep the reusable renderer separate from daily content updates;
preserve per-user node, relation, prose and layout overlays.

Use the `mathmap-linker` skill for every MathMap import or migration.

The target architecture is the eight-folder design: flat atoms in `习题`, `知识点`, `问题袋`, `概念或公式`; independent, nested organization systems in `题型`, `知识串联`, `问题归类`, `公式总结`. Use `scripts/import_book_graph.py` for explicitly authorized selected-book imports, following `skills/mathmap-linker/references/reviewed-book-import.md`. Review every current atom and its exact text boundaries; the older scripts use a different layout. Do not expand a selected-source task into a corpus import.

Book and chapter reading pages live in `组织层/`. Match existing views by
source and organizer keys and arrange them in source order. Use
`scripts/generate_organization_layer.py` to preview the navigation, then
preserve teaching notes when applying the generated block.

For an authorized knowledge-only repair, read
`skills/mathmap-linker/references/knowledge-refinement.md` and use
`scripts/refine_knowledge.py prepare → plan → apply`. One knowledge page owns
one independently learnable objective, including its necessary local context,
conditions, derivation, conclusion and figures. Review the body without relying
on neighboring pages or whole-section problem embeds. Use exact source
projections to restore missing context while preserving question, problem and
concept bodies. Keep short complete units when independent; never split or
merge merely to satisfy a character count.

Use content names only for v2 knowledge, problem and concept filenames. Retain
stable IDs, `knowledge_number` and `learning_objective` in properties; source spans stay in hidden records. The Mathmap global ledger
only appends numbers; renaming does not change identity or number. Explicit
lineage governs merges and splits. Apply reviewed changes with protected
metadata, reference updates, backups and race checks; reimport replays the
approved refinement. Do not publish a website as part of this operation.

Exclude textbook section numbers such as `1.1` from content names; retain mathematical numbers. Q/A filenames use their independent Q/A prefix plus twelve digits (mathematics `070` + nine sequential digits), allocated without reuse. Embed each supplied A note immediately after the question stem, then related knowledge and body source attribution. No generated question/answer titles or organization navigation. Every question has `chapter_classifications` and `question_type_classifications`, each a list which may explicitly be empty. Preserve both hierarchies in `题型/按章节分类/` and `题型/按题型分类/`.

Concept/formula atoms use `concept_formula` and stable C-prefixed IDs. They hold each source's definition/formula wording in labeled body sections; their YAML contains identity/content only, with no source fields. Do not generate backlinks or organization navigation in these atoms. Hidden import records retain many-to-many provenance. Knowledge notes retain full explanations. `公式总结/` imports actual source-provided summaries only, with reviewed original-text evidence. Concept atoms do not authorize chapter mirrors or a textbook subdirectory there. A source without summaries contributes zero pages; do not reclassify published knowledge notes automatically.

Solutions are independent atoms in `习题/解析/`. Each atom container owns an `attachments/` pool using content-hash paths and explicit references. Flat atom notes permit these solution-type and technical-image subdirectories; they do not permit per-source copies of atoms.

Import source-provided thought, method or model organization only. A source without it legitimately contributes zero problem-classification pages. Record not-in-source; keep its concrete problems and source order, and do not force category coverage. Editorial classification requires a separate explicit user request. Follow `skills/mathmap-linker/references/problem-organization.md`.

For multi-source tasks, use the reviewed integration workflow:

- Treat knowledge points, problem types and organization structures as equally required outputs.
- Unify equivalent atom identities and retain every source's complete treatment. Keep all publisher/teacher organization systems independently in their corresponding organization layers; exercise organization includes types, sets, papers and training routes.
- Review semantic identity from meaning, scope and conditions; a title or fuzzy score is not a merge decision.
- Preserve prerequisite, motivation, derivation and exercise relationships with explicit links at both ends and source evidence.
- Account for all visible source files. Resolve unclassified nodes, stale reviews, missing links and relationship gaps before declaring integration complete.

For the older QID layout, follow these legacy boundaries:

- Run legacy bootstrap read-only before writing registry state.
- Generate and inspect a dry-run plan before every apply.
- Do not overwrite unknown or manually modified destination files.
- Do not move conflicted notes; leave proposals in the review queue.
- Do not create unmatched knowledge points without explicit approval.
- Route new unresolved Tier-2 nodes to `mathmap/习题/题型整理/未链接题型/`, report their count, and never auto-move legacy notes into that directory.
- Reject changed-subgraph tier violations and broken links.
- Update Canvas only on explicit request and only through the additive updater.
- Never generate or mount Canvas files for non-knowledge-point files (e.g., synchronous lesson exercises, homework sheets). Canvas is strictly reserved for macro knowledge points and problem-type method networks.

