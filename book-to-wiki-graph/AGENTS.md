# Book to Wiki Graph Agent Contract

This plugin is independent from `Book to Obsidian Wiki Graph`. Do not import
textbook-, subject-, publisher-, or edition-specific hierarchy rules.

## Goal

Convert any complete book into exactly two Markdown node layers:

- organizers: an open-depth, TOC-centered ownership hierarchy. A nonterminal
  organizer note omits its own duplicated title, then contains
  ordered direct-child embeds; each organizer-child embed is preceded by that
  child's global-depth heading (`#`, then `##`, then `###`, capped at `H6`). A
  terminal organizer linking atoms has no heading. Such leaves are flat,
  clearly named notes in the parent directory rather than one-file folders;
- atoms: source-complete, childless primary knowledge,
  worked-example, exercise, or substantial-scenario notes, plus derived concept
  and formula excerpts. New knowledge filenames use a meaningful name plus a stable book-local number;
  other primary files use `W/E/S/T` and formula files use `F`,
  while definition-only concept cards use their canonical concept names
  (`原子层/概念/<概念名字>.md`), never participate in source coverage, point
  back through `derived_from_key`, and write complete concept attributes in
  YAML frontmatter (`concept_name`, `concept_key`, `concept_kind`,
  `preferred_label`, `aliases`, `definition_summary`, `derived_from`,
  `defined_in_file`, `defined_in_title`, `chapter_title`, `section_title`,
  `prerequisite_concepts`, `related_concepts`, `applied_in_atoms`,
  `is_definition_card: true`). Extracting a concept must never delete or alter
  the original prose of its defining `knowledge` atom: only at the exact
  definition site inside the defining `knowledge` atom is a single
  `[[概念名字]]` wikilink injected (so each concept is linked via `[[概念名字]]`
  at most once across the entire book). All other atoms remain completely
  outgoing-note-link-free.

An organizer may own organizer children, atom children, or both. Preserve the
mixed `children` source order. Usually only the deepest organizers own atoms,
but never invent wrapper organizers merely to force that shape.

Every organizer Markdown note begins with Obsidian properties. Record its
stable key, immediate parent title/key/file (or explicit `null` for the book
root), source filename and digest, global organizer level, root-to-self
hierarchy path, owned heading ranges and source anchor, structural role,
direct child counts, descendant atom count, update date, and review status.
Generated concept/formula index notes under `组织层/` follow the same provenance
contract. Frontmatter does not change the heading or embed rules above.

## Required sequence

```text
freeze source -> PDF to Markdown when needed -> review TOC and ownership
-> demote pedagogical activity labels and create reviewed knowledge topics
-> prepare category-aware atomization jobs -> joint boundary/signature/local-relation pass
-> validate round one -> prepare every-adjacency audit
-> Agent/model round-two keep/merge/resegment review -> finalize
-> require zero unresolved review items -> invoke knowledge-relation-mapper on frozen virtual atoms
-> canonical concept extraction -> hybrid relation decisions -> full graph audit
-> feed merge/split/resegment back to atomization at most twice
-> require both reviews to pass -> materialize ranges and relations together
-> write derived cards/indexes -> (optional) invoke book-markdown-beautifier on materialized atoms
-> build three-level knowledge constellation bundle
-> validate complete Canvas bundle
```

In `llm-category-aware-graph` mode the LLM has exclusive authority over the
number and boundaries of knowledge atoms. Baseline draft spans are only
coverage/context hints; deterministic code validates ranges, ownership,
source coverage, evidence, and links but never chooses a merge or split.
Formal definitions are semantic anchors even without transition words, so
parallel definitions such as 全称量词 and 存在量词 remain separate reusable
topics under a compound section.

MinerU is the default PDF converter. Other PDF tools may supplement it for
diagnosis or repair, but source identity, page order, formulas, tables, images,
and resource links must remain auditable.

Printed or OCR headings such as “observe”, “think”, “try”, “discuss”, and
“explore” describe an activity inside an atom; they are not organizers merely
because they were rendered as Markdown headings. Under a TOC section, place a
section-wide introduction first, reusable knowledge-topic organizers next, and
the terminal formal exercise set last. A short prior-knowledge question is a
direct `section-introduction` when several sibling topics collectively answer
it; do not absorb it into the first topic. Inline practice belongs to the
preceding or explicitly targeted topic, not beside that topic at section level.
Keep adjacent formally defined concepts separate when their dependency and
reuse roles differ. Apply a digest-bound organizer review before atomization so
demoted headings remain traceable in exact source ranges. Category-aware
atomization and materialization stop when this review is missing or stale. No
synthesized topic subtree may cross the next retained printed heading, and a
printed instructional subsection may not be reduced to exercises only. When a
knowledge-topic prompt occurs just before its printed heading, the same printed
organizer may own one reviewed run before the heading and another after it;
model packets split at the retained heading.

## Atomization rules

- **Specific Knowledge Titles & Filenames (`title-stable-number`)**: Every
  `knowledge` atom must have a concrete, specific, self-contained mathematical
  or disciplinary title (e.g., `集合的概念`, `列举法`, `描述法`,
  `正弦函数、余弦函数的周期性`) and materialize under
  `原子层/知识点/<知识点具体标题>--000001.md` (`knowledge_filename_policy:
  "title-stable-number"`). Never use bare code names (`0001-K`), generic
  placeholder suffixes (`·核心概念`, `·知识点`, `·基本概念`), bare numbered list
  prefixes without subject (`1. 周期性`, `(4) 最大值、最小值`), raw question
  sentences, or OCR running-header noise (`• • •`, `人民教育出版社`).
- **Relative Completeness & Knowledge Topic Organizers (`知识串联 / 知识点的组织层`)**:
  - A knowledge atom is a complete, context-closed teaching unit. Keep its
    motivating cases, scaffolding prompt (`思考`/`观察`), formal definition,
    conditions, element/object properties, notation, derivation, and standard
    conventions (such as $\in/\notin$ and common number sets $\mathbf{N},
    \mathbf{N}^*, \mathbf{Z}, \mathbf{Q}, \mathbf{R}$ in `集合的概念`) together.
    Never allow a `#### 思考` / `#### 观察` / `#### 探究` heading to swallow the
    following formal definition (`一般地，我们把...`) into `思考题`
    (`reflection-question`). Blank lines, images, formulas, and boxes are soft
    boundaries only.
  - When a section teaches a core concept followed by a multi-method or
    multi-part sub-theme (for example, `1.1 集合的概念` teaches `集合的概念` and
    then teaches `集合的表示方法` comprising `列举法` and `描述法`), keep
    `集合的概念`, `列举法`, and `描述法` as distinct, complete knowledge atoms,
    and synthesize a **knowledge-topic organizer (`知识串联 / 知识点的组织层`)**
    such as `集合的表示方法` under `1.1 集合的概念` in `organizer-review.json`
    (`create_organizer: true`) so `集合的表示方法.md` links `列举法` and
    `描述法` (along with their motivating prompt, worked examples, and
    reflection questions).
- Test every retained boundary by reading both sides independently. Each note
  must include its subject, conditions, referenced figures and complete task.
  Captions, image groups, calculation labels and detached solutions cannot be
  knowledge atoms; a setup-dependent conclusion stays with its teaching arc.
  Metadata, confidence and sealed `passed` flags never replace this check.
  Recheck final units after feedback/role review and before materialization;
  legacy profiles do not bypass fragment detection.
- Preserve every printed `观察`/`思考`/`尝试`/`交流`/`探究` marker. The LLM must
  explicitly classify each as a scenario, exercise, or `merged-with-knowledge`
  and give a reason; the marker remains a plain source line in the atom.
  Complete prompts are scenarios, while a short prompt may merge with the
  knowledge it elicits only when the teaching arc is inseparable.
- A short `knowledge-motivation` may stand alone when it explicitly connects
  learned content to a distinct next topic. It must support a reviewed incoming
  and outgoing `motivates` chain; otherwise merge it into the knowledge it
  scaffolds.
- Introductions are scope-aware: use `book-introduction` for a preface/reader
  guide, `chapter-introduction` for a chapter opening,
  `section-introduction` for a passage framing several child topics, and
  `knowledge-motivation` for one complete problem/context aimed at one topic.
  A book/chapter/section introduction is exactly one source-complete atom per
  owner and role, including contiguous paragraphs, questions, figures and
  captions. Continuation and image-only fragments are blocking errors.
- A knowledge motivation preserves the whole context, figure/caption and final
  question. Its relationship to the target knowledge is audited together with
  its boundary; paragraph breaks and page layout never split it.
- A complete post-knowledge comparison, synthesis, extension, or open inquiry
  is the exception: keep it independently as `category: scenario` with
  `scenario_role: reflection-question`, store it under
  `原子层/思考题/NNNN-T.md`, and relate it as a motivating inquiry. Do not turn
  it into an exercise merely because it is phrased as a question.
- A topic organizer may own several independently reusable knowledge atoms;
  enumeration and description methods, for example, stay separate under one
  shared representation-method organizer.
- A worked example includes its complete stem, analysis, solution, and nearby
  conclusion. An exercise includes the top-level problem, every subpart,
  figure, table, and supplied material.
- Organizer ownership, exclusions, explicit example starts, and top-level
  exercise starts are hard boundaries.
One knowledge atom teaches one named, independently reusable learning objective.
Its own source body closes the subject, necessary conditions and notation,
figure references, core explanation, reasoning and conclusion. Prerequisite
links extend learning; they never make a fragment complete. New profiles set
`knowledge_unit_policy: objective-and-context-closed` and
`independent_reading_review: required-round2`. In round two every knowledge atom,
even an unsplit one, returns `learning_objective` and `independence_review`:
`subject`, `conditions_notation`, `figures_references`, `reasoning_conclusion`
are `closed`, genuinely `not-needed`, or `missing`; `subject` must be `closed`.
Also return `can_study_independently: true`, a concrete `rationale`, and nonempty
`evidence_ranges` wholly inside that atom. Missing core context blocks finalization.
Fewer than 150 normalized characters or one line recalls review, never chooses a
merge: a complete method, property, definition or theorem may remain independent
with source-grounded reading evidence and confidence at least 0.95. Frozen old
profiles without this policy retain their existing short-form review contract.

New profiles use `markdown_rendering.knowledge_filename_policy: title-stable-number`:
knowledge files are `原子层/知识点/知识点名称--000001.md`, carry
`knowledge_number`, and retain their existing `atom_key`. Each book manifest's
`knowledge_numbering` ledger is `{version: 1, next_number: 2, by_key: {atom_key: 1}}`.
Allocate initially in source order; later additions append, retired numbers stay
reserved, and renaming never changes a number or source key. Resume from the
base/previous output manifest ledger; conflicting ledgers block the run. The
number is book-local display metadata, not the global Mathmap KID. Old profiles
without this field retain `0001-K.md`. Other primary categories keep their
per-folder sequence/category codes; concept and formula rules stay unchanged.


Model decisions contain continuous source ranges and review metadata only.
They never rewrite source prose. Low confidence, stale digests, pass conflicts,
or hard-boundary violations block materialization.

## Optional Markdown Beautification & Theme Contract (`$book-markdown-beautifier`)

After `materialize_book.py` writes the corpus, you may optionally invoke the
plugin's independent `$book-markdown-beautifier` Skill
(`skills/book-markdown-beautifier/scripts/beautify_book_markdown.py`) when
requested by the user or when `markdown_beautification.enabled` is `true` in
`book-profile.json`:

- **Obsidian-native image path preservation**: Always keep images in standard
  Markdown `![alt](图片路径)` syntax (and normalize standalone `<img src="..."/>`
  lines to `![](图片路径)`), keeping captions directly beneath the image with
  clean blank lines around the image block. **Never** wrap images in HTML
  `<div align="center">` or HTML `<table>` containers so Obsidian can
  automatically track and update image paths when notes or attachments move.
- **Three selectable presentation themes (`--theme`)**:
  1. `minimal-clean`（极简纯净主题 — 无 Callout）: Uses bold lead-in labels
     (`**思考·交流**`, `**例 1** 题干`, `**分析：**`, `**解：**`, `**结论：**`) with
     zero Callout blocks (`> [!...]`), while applying full OCR noise cleanup,
     TeX spaced-digit repair, jammed subpart splitting, choice normalization,
     footnote conversion, and Obsidian-native image spacing.
  2. `minimal-callout`（轻量单层主题 — 默认推荐）: Uses single-level Callouts only
     (depth 1 `> [!example]-`, `> [!question]`, `> [!info]`, `> [!summary]`,
     `> [!warning]`), closing `question`/`info` before formal definitions and
     rendering internal `> **分析：** ...` and `> **解：** ...` as bolded lines at
     depth 1 without depth-2 `> >` nesting.
  3. `rich-callout`（经典双层主题）: Uses 2-level nested Callouts (`> [!example]-`
     with depth-2 `> > [!tip]-` and `> > [!success]-`, and `> [!question]` with
     paired depth-2 `> > [!abstract]` / `> > [!summary]`).
- Preserve all prose meaning, YAML frontmatter, formula numbering (`①②③`), link
  destinations, and image paths byte-for-byte. Never add Markdown `#` headings
  or outgoing note links inside `原子层/` atoms, and never modify `组织层/` notes.

## Relation and Canvas contract

Review relations only after atoms have stable materialized keys. Invoke the
plugin's `knowledge-relation-mapper` Skill: pass one extracts source-grounded
canonical concepts and atom roles, pass two disambiguates concepts and judges
hybrid candidates, and pass three audits the complete graph using WCC and DAG
checks. Explicit relations require confidence `0.90`; pedagogical inferences
require `0.95` and evidence from both endpoints. Concept merges require `0.97`.
Backbone relations are acyclic. JSON is authoritative; Neo4j is optional and
read-only with respect to the manifest.

`overview.canvas` contains the book hub and chapters only, with source-order
navigation plus reviewed cross-chapter aggregation. Each chapter opens a
low-noise core constellation containing knowledge/scenario atoms, selective
canonical-concept hubs, and only major-method examples reviewed as `bridge`;
it contains no exercise cards or practice edges. Its direct sections are
click-through star regions. Each section opens a detail Canvas where exercise
atoms are collapsed into exercise-organizer Markdown entries with at most one
primary practice edge. One-to-one concept hubs and duplicate organizer
landmarks are folded away. Every edge declares its side grammar: development
is right-to-left, inspiration right-to-top, and subordinate or parallel
branches bottom-to-top. Knowledge cards use a generous compact-cluster layout:
actual right-side targets never move left of their source and actual bottom-side
targets never move above it; unrelated regions are packed into a stable two-
dimensional field instead of a forced diagonal. Every nested organizer with
visible cards is encoded as a Canvas `group` envelope inside its section region.
The title/header is navigation only and never fans out spokes to every region.
An incomplete relation review permits the atlas but
never an unreviewed semantic chapter or section map.

The builder emits a sibling PNG for every generated `.canvas`. After building,
the Agent must open every listed PNG with the host image viewer (such as
`view_image`) through `canvas_review.py`: knowledge-logic
completeness, relation direction, port correctness, and unexplained islands are
hard gates before aesthetic suggestions. `canvas-review-final.json` binds the
PNG and index digests and must have zero unresolved items before completion.

Work in task-scoped staging and write outputs atomically. Never replace an
existing corpus, manifest, or Canvas without explicit authorization.
