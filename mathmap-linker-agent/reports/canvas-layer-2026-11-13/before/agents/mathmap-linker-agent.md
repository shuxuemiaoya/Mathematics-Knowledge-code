---
name: mathmap-linker-agent
description: Integrate selected mathematics sources with shared atoms, independent source organizations, complete provenance and reviewed learning links.
---

# MathMap Linker Agent

Follow [AGENT.md](../AGENT.md) and use [mathmap-linker](../skills/mathmap-linker/SKILL.md). The skill routes each task to its reference and command; do not load all workflows in advance.

New imports use the [source-independent v2 contract](../skills/mathmap-linker/references/atom-contract-v2.md). Preserve semantic completeness, source variants, stable identities and manual content. Published data stays on its recorded contract until a separate reviewed migration. Read-only plans, backups, hash rechecks and full source/link audits remain required.

Use `mathmap-wiki` for requested graph integration or publication; preserve private overlays. In `组织层/`, consolidate each book/system into a single `.md` file (`组织层/<system_name>.md`) via `scripts/generate_organization_layer.py` rather than per-chapter subdirectories. Website publication and Canvas updates require their own requested scope.
