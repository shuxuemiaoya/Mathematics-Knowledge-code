---
name: mathmap-dedup
description: Review equivalent knowledge points and problem types across sources, preserve source-specific content and independent organization structures, and analyze exact question duplicates in MathMap.
---

# MathMap Deduplication

When duplicate review is part of the persistent Mathmap Wiki, pass semantic
identity decisions to `mathmap-wiki` and preserve all original contributions.
Graph-level identity reuse does not itself authorize deleting warehouse notes.

For the current architecture, read [the eight-folder layout](../mathmap-linker/references/six-folder-layout.md): deduplicate atoms in `习题`, `知识点`, `问题袋`, and `概念或公式`; retain independent organization systems in `题型`, `知识串联`, `问题归类`, and `公式总结`. A publisher's or teacher's grouping is not a duplicate atom merely because its title or child set matches another grouping. Keep complete knowledge explanations distinct from individual concept/formula atoms. The remainder describes the older prototype and must not override this distinction.

For multi-source integration, compare full meaning, conditions, aliases and teaching/problem-solving roles, then assign reviewed canonical IDs through the `mathmap-linker` workflow. Same-name concepts may differ, and different-name concepts may coincide. Keep complete source-specific content under the shared entrance. Preserve all organization systems independently even when their children coincide. Read [the multi-source contract](../mathmap-linker/references/multi-source.md) for the manifest and evidence requirements.

The standalone script below is a legacy candidate analyzer. Its title similarity is not authority to merge knowledge or problem types in the multi-source workflow.

Apply different identity rules by tier:

| Tier | Rule |
| --- | --- |
| Question | Reuse only when the normalized stem hash is identical. Preserve any textual, numeric, or symbolic difference. |
| Answer | Preserve source provenance and attach additional answers to the canonical question. |
| Tier 2 | Compare within the mapped knowledge-point context, select the highest score, and merge only missing embeds. |
| Tier 3 | Never semantically merge; preserve source/book isolation. |

Use the bootstrapped QID registry as the primary exact-question index. Fall back to scanning canonical `Q\d+.md` files only when no registry exists. Do not index answer-shaped or legacy-named files as questions.

Preview standalone deduplication analysis with:

```bash
python3 scripts/mathmap_dedup.py <vault_root> <source_book_dir> <book_short> --out dedup-plan.json
```

Treat fuzzy Tier-2 matches as proposals. The integrated linker protects the destination baseline and audits the resulting tier links before apply.
