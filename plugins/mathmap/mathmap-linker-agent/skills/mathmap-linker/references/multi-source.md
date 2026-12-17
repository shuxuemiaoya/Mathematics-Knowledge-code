# Multi-source integration contract

This reference documents the previous executable prototype. The current target is [six-folder-layout.md](six-folder-layout.md); its four atom/organization pairs supersede the physical layout below. The prototype is not ready for a formal eight-folder import.

## Output and identity

`output_dir` is relative to the vault and defaults to `mathmap`. The folder contains:

```text
索引.md
知识点/<label>--<stable-id-hash>.md
题型/<label>--<stable-id-hash>.md
组织/<source_id>/<original-organizer-path>
来源/<source_id>/<original-material-path>
习题/<source_id>/<original-question-or-answer-path>
资源/<source_id>/<original-resource-path>
.mathmap-linker/unified-graph.json
```

Shared pages embed complete source notes under labeled source sections. Original source material is stored once per source, and its formulas, figures, full explanations and source frontmatter survive. Every organization remains independent, retains its headings and child order, and points into shared content or the appropriate source teaching unit. The root index lists all organization systems alongside shared knowledge/types. Do not replace these systems with one authoritative tree.

The existing vault-level provenance registry protects generated files; the unified catalog inside the output folder records sources, nodes, canonical entities, exclusions and relations. Node identity is `<source_id>:<node-key>`; entity identity is `<kind>:<canonical_id>`. A node of kind `knowledge` or `problem_type` must have a reviewed `canonical_id`. Sharing that ID merges entrances, not original prose. Distinct IDs preserve different meanings even when labels match. New concepts may be created through this reviewed workflow; the legacy flag for unmatched chapter names is not required here.

Source content updates retain the identity and paths. A missing old file/node or changed published identity blocks apply and requires a separate migration; no deletion or automatic redirect is attempted. Omitted sources in an incremental request remain in the catalog. Conflicts block all planned content writes; backups are per-file, not a whole-vault transaction.

## Preparing and reviewing

```bash
python3 scripts/integrate_sources.py prepare /books/rja rja-required-1 "人教 A 必修第一册" --out rja-review.json
```

The result is an import manifest with one `sources[]` entry. Combine entries for a batch, or import one reviewed source at a time. Roots may be absolute or relative to the import manifest. Use a stable ASCII source ID; use the label for publisher, edition, teacher and other human-readable distinctions.

`prepare` inventories all visible files, hashes their bytes, and sets review status to `pending`. Hidden build/configuration files are outside this inventory. Native `book-graph.json` adapters preserve nodes, virtual canonical concepts, organizer children, atom/concept roles and reviewed upstream relations. Other Markdown files receive coarse path-based kinds; `unclassified` blocks apply until corrected. JSON/control reports and Canvas views receive explicit draft exclusion reasons to review; other non-node files become resources. An exclusion is a deliberate scope decision, never a missing-file workaround.

The source object contains `id`, `label`, `root`, `files` (relative file → SHA-256), `review`, `nodes`, `relations`, and `exclusions`. Each node has:

```json
{
  "key": "concept-set",
  "title": "集合",
  "kind": "knowledge",
  "canonical_id": "集合",
  "file": "知识点/集合.md",
  "relation_notes": {"prior": "本来源范围的基础起点"}
}
```

Kinds are `knowledge`, `problem_type`, `organizer`, `question`, `answer`, `material`. Only a virtual `knowledge` node may omit `file`; use `definition` plus evidence-backed explanation links to complete source material. Use this to map one unsplit teaching unit to multiple concepts. `canonical_title` optionally selects a shared display title on first creation; later labels preserve published paths. Metadata such as source ranges, aliases, edition and original node properties may be retained under `metadata`.

Review the full definitions, scope, conditions and intent across incoming and existing sources. Match aliases and differing labels as well as exact titles. Do not merge a broader concept with its specialization, two homonyms, conflicting definitions, or problem types with different methods merely because their names resemble each other. Retain source distinctions explicitly; record disagreements rather than synthesizing or dropping them.

After review, set `review.status` to `passed`, add reviewer/rationale metadata if helpful, and preserve `review.input_sha256`. The importer recomputes the digest and rejects stale decisions. `identity_candidates` reports shared labels/aliases assigned different entities; inspect these as candidates, not automatic merge commands. Semantic review also needs differently named equivalents that string matching cannot discover.

## Relationships and provenance

Per-source endpoints use local keys:

```json
{"from": "concept-element", "to": "concept-set", "type": "prerequisite", "evidence": "原文定义以元素为基础"}
```

Top-level `relations` uses qualified endpoints for cross-source edges:

```json
{"from": "teacher-li:exercise-1", "to": "rja-required-1:concept-set", "type": "practices", "evidence": "题干要求判断对象是否构成集合"}
```

An edge needs nonempty evidence: preserve upstream exact ranges/metadata when available; for newly reviewed edges record the supporting source file/range and rationale. Per-source edges are replaced when that source is updated. Omit top-level `relations` to keep existing cross-source edges; include it to replace the complete reviewed cross-source list, not append a partial list.

| Edge | Direction | Knowledge/type page presentation |
| --- | --- | --- |
| `prerequisite` | earlier knowledge → later knowledge | 先修知识 / 后续知识 |
| `motivates` | context/question → knowledge | 引入情境与问题 |
| `introduces`, `explains` | source teaching unit → concept | source-specific complete explanation |
| `derives` | derivation/proof/base → result | 推导与证明 / 推导结果 |
| `has_type` | knowledge → problem type | 后续题型 / 对应知识点 |
| `practices`, `applies` | exercise/example/type → knowledge | 后续习题 / 后续应用与例题 |
| `has_answer` | question → answer | 解析 / 对应题目 |
| `contains` | organizer → ordered child | 组成内容 / 所属组织 |

Also preserve `develops`, `assumes`, `broader`, `part_of`, `contrasts`, `analogous`, `synthesizes`, and `triggered_by`. Each endpoint receives an explicit link. Source-specific ordering stays in organizer Markdown and original node metadata; the catalog retains relation direction and evidence. Prerequisite and containment cycles block apply, including cycles created by collapsing equivalent nodes.

`relationship_gap` warnings identify knowledge nodes without prior/motivation or application links. Investigate existing evidence and fill justified links. If genuinely absent in the selected scope, record `relation_notes.prior` or `.application` with a reason. Do not invent a learning dependency from adjacency or chapter order.

## Preview, apply and acceptance

```bash
python3 scripts/integrate_sources.py plan <vault_root> reviewed-import.json --plan-out integration-plan.json
python3 scripts/integrate_sources.py plan <vault_root> reviewed-import.json --apply
```

Check that every source has zero unaccounted notes; reviews are passed and current; all organization systems are present; duplicate identities and source variants are explained; relationship gaps are resolved or documented; and conflicts/audit errors are zero. The importer handles inline/reference Markdown links and images, link titles, Obsidian wikilinks, aliases, anchors, URL-encoded paths and HTML resource links. Formula, code and frontmatter literals are protected from link rewriting. Ambiguous or unresolved local links block apply.

Apply is explicit, backs up changed files, and rechecks the files observed during planning. Reimporting unchanged inputs produces no content changes. The new integration workflow audits Markdown and wikilinks itself; the legacy `audit_mathmap.py` tier rules apply to the older layout only.
