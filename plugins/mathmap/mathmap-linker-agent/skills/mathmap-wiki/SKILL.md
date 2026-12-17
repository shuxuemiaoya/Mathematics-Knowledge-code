---
name: mathmap-wiki
description: Fuse newly imported Mathmap atoms into a persistent cross-source mathematics Wiki and graph, with reviewed identities, synthesized explanations, evidence-backed relations, incremental web publication and Canvas export. Use with mathmap-linker for source ingestion; use for graph integration, cited exploration and Wiki maintenance, not routine website redesign.
---

# Mathmap Wiki

Maintain one growing mathematics network above Mathmap's eight storage folders. The
web application is a reusable renderer; daily work changes Wiki content and graph
data. Preserve the warehouse's atoms and independent publisher/teacher systems.

## Route the work

- **Raw material:** use the plugin's `mathmap-linker` entrypoint and applicable
  upstream conversion skill first. Read its current eight-folder contract. Do not
  substitute a legacy QID/Tier importer or the older multi-source prototype.
- **Imported atoms or an import change set:** read [fusion.md](references/fusion.md).
  Review identities, full source treatments and typed relationships, then compile.
- **Search or explain a connection:** use `query`, read the returned pages and
  citations, and answer from those sources. Persist a useful synthesis through a
  reviewed page change when requested; an answer alone does not become a fact.
- **Audit, export or publish:** read [operations.md](references/operations.md).
- Read [contracts.md](references/contracts.md) when authoring review JSON or
  connecting another importer or renderer.

The current agent performs semantic review. Scripts validate evidence, coverage,
identity consistency, protected destinations and graph structure; a passing
structural audit does not certify mathematical correctness.

## Integration workflow

From the plugin root (use absolute paths from other working directories):

```bash
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py prepare <vault>/Mathmap --output <vault>/Mathmap-Wiki --report review.json
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py plan <vault>/Mathmap --output <vault>/Mathmap-Wiki --review reviewed.json --report plan.json
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py apply <vault>/Mathmap --output <vault>/Mathmap-Wiki --review reviewed.json --report result.json
python3 skills/mathmap-wiki/scripts/mathmap_wiki.py audit <vault>/Mathmap-Wiki
```

Omit `--review` only to compile existing source content and already reviewed
import relations, or reuse still-valid published decisions. `prepare` produces a
pending draft, never a passed semantic review. Resolve every pending item before
activating a version. Inspect the complete plan before apply; an authorized
integration request does not need another generic confirmation.

## Mathematical and editorial boundaries

Merge meanings only after comparing definitions, domain, conditions and role.
Preserve every original contribution; do not merge different exercise conditions
or independent organization systems. Existing IDs remain stable; a changed
published identity requires explicit redirects and migration review.

Cross-source explanations, comparisons, inferred links and editorial topic
systems are supported when requested, as in the Mathmap Wiki setup task. Mark
them `editorial`, record their evidence and conditions, and preserve conflicting
source claims. Do not fabricate source organization, supplied answers or evidence.
New inferred classifications belong to this Wiki's editorial layer; do not write
them into source-authored warehouse classification as if the textbook supplied them.

Keep prerequisites, motivation, practice, containment, scope and references
distinct. Chapter adjacency and ordinary Markdown links are not prerequisite
evidence. Prerequisite and containment graphs must be acyclic; references and
analogies can be cyclic. Unresolved mathematics stays in `pending` with a reason.

## Application and personal data

The independent app project lives at `/Users/oven/Documents/ovenmathmap-app`.
Use that project's README for setup; website source, deployment configuration and
website reports belong there. Export graph data to its ignored `public/data/`
directory for a local preview. Its local publisher locates this skill's compiler
through `MATHMAP_WIKI_COMPILER`, without relying on a shared directory layout.
Publish immutable artifacts to the configured Supabase project for the website.
First publication and later updates use the same renderer.

Personal graph patches belong to their users. Integration and publication never
read or rewrite personal overlays. User text, private nodes, relationships and
layouts remain separate from the shared base. Cloud publication requires the
configured project; never report real-account isolation or deployment verified
when only local tests ran.
