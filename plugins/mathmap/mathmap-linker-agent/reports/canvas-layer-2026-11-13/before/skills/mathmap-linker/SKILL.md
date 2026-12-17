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
| Atom naming, Q/A IDs, presentation, classification or migration | [atom-contract-v2.md](references/atom-contract-v2.md); read-only `scripts/plan_atom_contract_migration.py` |
| Knowledge boundary/completeness repair | [knowledge-refinement.md](references/knowledge-refinement.md); `scripts/refine_knowledge.py prepare → plan → apply` |
| Directory design or book reading pages | [six-folder-layout.md](references/six-folder-layout.md); `scripts/generate_organization_layer.py` preview (1 `.md` per book) |
| Thought/method/model classification | [problem-organization.md](references/problem-organization.md) |
| Figures, attachment storage or media loading | [atom-media.md](references/atom-media.md) |
| Cross-source Wiki, graph or publication | `mathmap-wiki` skill; import `--change-set-out` hands off a successful apply |
| Older integration prototype | [multi-source.md](references/multi-source.md); `scripts/integrate_sources.py` (different output layout) |
| Legacy QID/Tier or Canvas task | [operations.md](references/operations.md); `scripts/link_to_mathmap.py` / additive Canvas updater |

## Review and apply

1. Freeze only the selected sources. Account for every visible file as content, resource or justified exclusion. Review current bytes even if the upstream graph says `passed`.
2. Review exact semantic boundaries, identity, complete wording, conditions, symbols, derivations and figures. Similar titles/hashes are candidates, not merge authority. Preserve source variants; keep homonyms and different scopes distinct. An independently learnable short unit need not be merged; length does not choose boundaries.
3. Preserve source structures and order separately from evidence-backed prerequisite, motivation, derivation and practice relations. Record directed relations at both endpoints in the catalog; do not infer prerequisites or exact tested knowledge from chapter order. Mark scope-only associations explicitly. Missing or inapplicable relations need review, not invention.
4. Require source evidence for organizations. Without thought classification or formula/concept summaries, record `not-in-source` and import zero pages. Do not fill absent layers or memberships. Editorial synthesis requires a separate explicit user request.
5. Produce a read-only plan; resolve stale/pending reviews, coverage gaps, conflicts, invalid endpoints, broken links and prerequisite/containment/embed cycles before apply. Preserve unknown/manual files in place with review proposals. Recheck source, registry, ledger and target hashes; back up changed files. After apply, audit source/archive bytes, coverage, links/media and contract, then verify zero-change reimport across processes.

Reuse reviewed decisions only while their hash bindings remain valid. For changed inputs, review the affected decisions and dependencies; retain full integrity checks. Do not regenerate unrelated reviews or load whole historical reports by default.

## Boundaries

- v2 source attribution is in the body; hidden records carry precise provenance. Keep meaningful content filenames and stable K/P/C properties, independent Q/A IDs and both classification lists. Follow v2's exact Q/A, problem and concept layouts. Problem notes put reviewed `引出知识点` links in properties and omit generated scope/organization navigation.
- Knowledge repairs preserve learning objectives, necessary context, source coverage and the question/problem/concept corpus. Put existing motivating problems before the explanation; use ordinary return links and reject mutual embeds. Use the dedicated refinement workflow, whose approved result replays on reimport.
- Keep source IDs/node keys stable. Source removals, published identity/path changes and existing shared-page merges need separately reviewed migration with reference updates. Do not expand selected-source work into corpus import, UI redesign or website publication.
- Preview `组织层/` updates (`组织层/<system_name>.md`, 1 `.md` per book without chapter subdirectories) and preserve teaching notes outside generated blocks. Preserve Wiki private overlays. Canvas is opt-in/additive, preserves positions and excludes exercise/homework materials.
- Legacy bootstrap is read-only first; legacy unmatched knowledge points require reviewed mapping (`--allow-create-knowledge-points` requires authorization). Keep unresolved new Tier-2 assets in the documented quarantine without moving legacy/conflicted notes; retain tier/link checks.
