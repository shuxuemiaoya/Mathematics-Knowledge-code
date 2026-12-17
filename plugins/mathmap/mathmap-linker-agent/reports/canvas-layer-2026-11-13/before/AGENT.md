---
name: mathmap-linker-agent
description: Integrate mathematics sources into shared atoms, independent source organizations and evidence-backed learning links.
---

# MathMap Linker Agent

Use [mathmap-linker](skills/mathmap-linker/SKILL.md) for imports, atom repairs and migrations. Its task table selects the necessary references; do not load legacy workflows or historical book reviews for an unrelated task.

## Persistent requirements

- Maintain four atom/organization pairs: **习题 → 题型**, **知识点 → 知识串联**, **问题袋 → 问题归类**, **概念或公式 → 公式总结**. Atoms are shared and flat; source organizations retain independent hierarchies and order. Answers live in `习题/解析/`; each atom container owns its hashed `attachments/` pool.
- New sources follow [source-independent/v2](skills/mathmap-linker/references/atom-contract-v2.md): source wording belongs in the body, exact provenance in hidden records. Content-named K/P/C files retain stable IDs in properties; independent Q/A IDs use a subject code and nine-digit serial (mathematics `070`). Both exercise classification lists are mandatory, with missing information explicitly `[]`. Follow the contract's compact Q/A and concept presentation.
- Preserve complete wording, conditions, derivations and figures. Review identity and learning objectives by meaning; titles, length and similarity scores do not decide merges or boundaries. Keep each source's differing treatment. Knowledge explanations must be independently understandable, with existing motivating problems before the explanation and ordinary return links; reject embed cycles.
- Import only source-provided organization. Absent thought classification or formula/concept summaries legitimately contribute zero pages; concrete atoms do not prove that an organization exists. Editorial synthesis requires a separate explicit request.
- Preserve directed prerequisite, motivation, derivation and practice relations with evidence at both endpoints in the catalog. Source order is not a prerequisite; scope associations must be labeled. Render links according to the atom contract, without adding forbidden Q/A, problem or concept navigation. Problem notes keep reviewed introduced-knowledge links only in the `引出知识点` property, never infer them from section membership.
- Account for every visible source file. Pending/stale reviews, incomplete coverage, broken links, invalid endpoints and prerequisite/containment cycles block apply. Protect manual edits and unknown destinations; keep conflicts in place with proposals. Default to a read-only plan, back up changes and recheck input, registry and target hashes before apply.
- Scope work to the user's selected sources. Published identity/path changes, source removals and shared-page merges require reviewed migration; ordinary reimport preserves the published contract and approved refinements. A design discussion does not authorize corpus import or website publication.

## Related layers

`组织层/` links existing views into a single source-ordered book reading page per source (`组织层/<system_name>.md`) plus `组织层/索引.md` — never split per-chapter subdirectories or chapter `.md` files under `组织层/`. Preview with `scripts/generate_organization_layer.py`; preserve teaching notes outside generated blocks.

Use `mathmap-wiki` only for requested cross-source Wiki/graph work. It owns reviewed identities, synthesis and versioned graph artifacts above warehouse ingestion. Daily content updates do not redesign the renderer; preserve private user overlays. Website code and deployment configuration live in the separate `/Users/oven/Documents/ovenmathmap-app` project, whose publishing transport locates the compiler through `MATHMAP_WIKI_COMPILER`.

Canvas is opt-in and additive: preserve existing layout, and never generate exercise/homework Canvas. Legacy QID/Tier workflows remain available through the skill's legacy references; do not substitute their output for formal eight-folder integration.
