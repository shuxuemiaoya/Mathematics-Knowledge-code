# Linking and Canvas Rules

Current atom naming, source attribution, Q/A numbering, presentation and dual exercise classification follow [source-independent/v2](../skills/mathmap-linker/references/atom-contract-v2.md). New imports use it; published sources keep their recorded contract until reviewed migration. Mathematics defaults to `070`; other subject codes are explicit review configuration.

1. Use eight target content folders: flat atom notes in `习题`, `知识点`, `问题袋`, `概念或公式`; nested, independent organizations in `题型`, `知识串联`, `问题归类`, `公式总结`. Deduplicate reviewed atoms, retain complete source variants, and preserve each publisher/teacher organization and its ordered children.
2. Preserve typed prior-knowledge, motivation, derivation and exercise relations at both endpoints in the hidden catalog. Render links according to each atom's presentation contract; compact Q/A, problem and concept pages do not gain forbidden navigation. Problems keep only reviewed introduced-knowledge links in the `引出知识点` property; section membership is insufficient. Never infer prerequisites merely from chapter order.
3. Account for every visible source file; pending/stale reviews, unresolved classifications, broken targets, invalid relation endpoints and dependency/containment cycles block apply.
4. Problem organization imports only source-provided thought, strategy or model organization. If absent, record not-in-source and import zero classification pages. Do not force memberships or create editorial categories without a separate explicit user request. Source chapter order remains navigation.
5. Design-stage work does not authorize corpus import. Explicit selected-book import uses `import_book_graph.py` with reviewed hashes and exact coverage; prototype importers are not eight-folder implementations. Split mixed units and join cross-file answers only at reviewed boundaries. Do not create empty atoms or invent absent solutions.
6. Store solution atoms in `习题/解析/`, linked in both directions with their questions; do not create reciprocal embed loops. Images belong to their atom container's `attachments/` pool, use explicit paths and content-hash identities, and preserve source evidence. Website image derivatives are build outputs rather than replacements for source images.

Source attribution belongs in the body for all v2 atoms; precise provenance stays in hidden import records. Organization pages retain source metadata. Render existing motivating problems before knowledge explanations, with ordinary return links and no note-embed cycles. Legacy sources are replayed unchanged until separately migrated.

## Legacy layout and Canvas

1. Preserve `question → answer`, `Tier 2 → question/Tier 2`, and `Tier 3 → Tier 2` embed directionality and reject broken MathMap targets.
2. Mount links append-only inside the correct knowledge-point heading and source group.
3. Treat manually edited notes as conflicts when both source and destination changed.
4. Preserve all existing Canvas nodes and coordinates. Place only new nodes in collision-free columns flowing from knowledge point to problem type to method.
5. Add labeled edges without deleting or globally rerouting existing edges.
6. Store new Tier-2 nodes with unresolved knowledge points under `mathmap/习题/题型整理/未链接题型/`; keep nested paths intact and exclude them from knowledge-point mounts until reviewed.
7. Never create or link Canvas files for non-knowledge-point files (e.g., lesson exercise sets, homework sheets, or practice tests). Canvas is strictly reserved for macro knowledge graphs and structured problem-type method networks.

