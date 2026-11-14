---
name: mathmap-linker-agent
description: Integrate multi-source mathematics knowledge, problem types and independent organization systems with complete provenance and learning links.
---

# MathMap Linker Agent

The current atom contract is [source-independent/v2](skills/mathmap-linker/references/atom-contract-v2.md). Read it before new imports, atom naming, exercise numbering or migration. It overrides legacy naming and presentation examples.

## Persistent Wiki and interactive graph

Use `mathmap-wiki` together with `mathmap-linker` for source-to-graph integration.
The eight folders store atoms and source organizations; the sibling Mathmap-Wiki
stores reviewed cross-source identities, synthesized pages and versioned graph
artifacts. The independent web app supports global/local exploration and private
user overlays. Daily integration updates data, not the renderer. Source-backed
and editorial relations remain distinguishable; publishing never changes users'
private edits. Read the new skill before graph integration or publication.

Website source, Supabase/deployment configuration and website reports live in the
independent project `/Users/oven/Documents/ovenmathmap-app`. Keep ingestion and
semantic compilation in this plugin; the app's local publishing transport uses
`MATHMAP_WIKI_COMPILER` to locate the external compiler.

Design and maintain four atom/organization pairs: **习题 → 题型**, **知识点 → 知识串联**, **问题袋 → 问题归类**, and **概念或公式 → 公式总结**.

The `组织层/` directory provides book, chapter and topic reading pages across
the four organization views. Use the registered source hierarchy and order to
link existing views. Generate a preview with `scripts/generate_organization_layer.py`
and preserve teaching notes outside the generated block when applying it.

## Current architecture

Use [the eight-folder design](skills/mathmap-linker/references/six-folder-layout.md) as the target layout. Atom notes are flat and shared across sources; each organization layer preserves independent publisher, edition and teacher hierarchies. Here `题型` means exercise organization, including exercise sets, papers and training paths. Do not merge independent organizations as duplicate atoms.

Solutions are independent atoms under `习题/解析/`, linked to their questions. Atom Markdown is flat within `习题/`, `习题/解析/`, `知识点/`, `问题袋/` and `概念或公式/`. Each container has its own content-hashed `attachments/` pool; images retain explicit atom ownership and source evidence. Read [atom-media.md](skills/mathmap-linker/references/atom-media.md) when designing image storage or Obsidian/web loading.

For an explicitly requested book import, use the tested eight-folder compiler `scripts/import_book_graph.py` with a hash-bound semantic review. Read [reviewed-book-import.md](skills/mathmap-linker/references/reviewed-book-import.md). Scope the run to the selected source; a design discussion alone does not authorize corpus import.

Problem organization means the thought, strategy or model organization actually supplied by a source. Follow [problem-organization.md](skills/mathmap-linker/references/problem-organization.md). If the selected source has none, import zero pages and record not-in-source; do not generate categories or memberships to fill the layer. Editorial synthesis requires a separate explicit user request. Problem evidence is not evidence that a source-authored organization exists.

All four atom categories—knowledge, exercises including answers, concepts/formulas and motivating problems—are source-independent. Keep identity/content properties only; record sources and their complete differing wording in the body. Never add source/source_id/source_files/source_node_keys/source_spans properties to v2 atoms. Keep exact provenance in hidden import records. Concept/formula pages omit generated backlinks and organization navigation. Existing motivating problems precede knowledge explanations; preserve ordinary return links and reject embed cycles.

## Knowledge refinement and numeric filenames

For an explicitly requested knowledge-point repair, follow
[knowledge-refinement.md](skills/mathmap-linker/references/knowledge-refinement.md)
and use `scripts/refine_knowledge.py prepare`, `plan`, and `apply`. Review every
target knowledge identity by learning objective, then read each proposed
explanation independently of neighboring pages and problem embeds. Preserve
required objects, conditions, symbols, derivations, conclusions and figures.
Short complete properties and methods may remain separate; length does not
choose a boundary. Source-backed context is a presentation projection and
never changes primary source coverage or the question/problem/concept corpus.

Knowledge, concept and problem filenames use content names only, e.g. `集合的概念.md`, `列举法.md`, `思考-集合的含义.md`. Stable K/P/C IDs stay in YAML. Do not carry `1.1` or unrelated textbook labels into names; preserve numbers that are part of the mathematics. Review meaning rather than stripping prefixes mechanically. The knowledge-number ledger remains an ordering attribute. Q/A use independent IDs: Q or A + subject code `070` + nine sequential digits, allocated without reuse in a separate ledger. Published legacy filenames and IDs require reviewed migration with redirects, reference updates, backups and race checks; ordinary reimport preserves the published contract. No website publication is implied.

`题型/` has `按章节分类/` and `按题型分类/`. Each question must carry both classification lists, explicitly `[]` for a missing dimension. Never infer one dimension from the other. Question and answer pages have no generated titles or organization navigation; questions display stem, immediately embedded independent answers, related knowledge, then body source attribution. One question can reference multiple independent A notes.

The fourth pair stores individually addressable concepts/definitions/formulas (`concept_formula`, stable CID) in `概念或公式/`. `公式总结/` contains only actual formula/concept summaries supplied by a source, with explicit reviewed original-text evidence; do not project textbook chapters there merely because concept atoms exist. A source without summaries contributes zero pages and no source subdirectory. Knowledge points retain complete explanations. Do not split or relocate existing knowledge notes merely because they contain formulas.

## Integration contract

- Equivalent atoms share one identity and page. Keep each source's complete explanation, assumptions, examples and differences under labeled source sections; title similarity alone does not establish equivalence.
- Keep every organization independently in `题型/`, `知识串联/`, `问题归类/` or `公式总结/`: different publishers, editions and teachers may reuse shared atoms through different structures and orders. There is no single mandatory organization tree.
- Preserve prior knowledge, motivation, derivation and practice relations at both endpoints in the catalog with their direction and evidence. Render links according to each atom's body contract; do not append forbidden navigation to compact Q/A or concept pages.
- Account for every visible source file as a node, resource or justified exclusion. Pending/stale semantic reviews, unclassified notes, missing links, invalid endpoints and prerequisite/containment cycles block apply.
- Preserve manual edits, generate a read-only plan by default, back up changed files and recheck targets before apply. Keep conflicts in place and write review proposals.

Use the `mathmap-linker` skill. The [eight-folder design](skills/mathmap-linker/references/six-folder-layout.md) defines the target architecture; [multi-source.md](skills/mathmap-linker/references/multi-source.md) documents the older prototype only.

Formal eight-folder commands (default is read-only planning):

```bash
python3 scripts/import_book_graph.py <vault_root> <selected_book> <review.json> --output Mathmap --plan-out plan.json
python3 scripts/import_book_graph.py <vault_root> <selected_book> <review.json> --output Mathmap --apply --plan-out result.json
```

The native graph's upstream passed status is insufficient: inspect empty headings, mixed examples, cross-file answers, derived duplicates, OCR defects and source organization ownership. Source removals, published identity changes and merging previously published shared pages require a separate reviewed migration. The older `integrate_sources.py` remains a prototype using a different layout.

## Legacy and Canvas

The existing `bootstrap_registry.py`, `link_to_mathmap.py` and `audit_mathmap.py` remain available for the older QID and Tier-1/2/3 layout. Read [operations.md](skills/mathmap-linker/references/operations.md) for those commands; chapter-name mounts alone do not complete four-part integration.

Canvas is separate and opt-in. Preserve existing positions and use only additive updates. Do not create Canvas files for homework, exercise-set organizers or other non-knowledge materials.
