# Book to Wiki Graph Agent Contract

Independent from `Book to Obsidian Wiki Graph`. Do not import book-, subject-, publisher-, or edition-specific hierarchy rules.

## Layer & Storage Contract

Convert any book into exactly two Markdown node layers:

- **`组织层/` (Organizers)**: Open-depth, TOC-centered ownership tree (mixed `organizer` + `atom` children in source order allowed; never invent dummy depth wrappers).
  - Nonterminal organizers omit their own duplicated title in the body and write each child organizer's global-depth heading (`#`..`H6`) before its embed; atom embeds take no heading.
  - Leaf organizers (atom children only) have no body headings and flatten directly into parent directory as `<清晰标题>.md` (never `topic-xxx` or one-file folders).
  - Every organizer (including derived indexes under `组织层/`) carries YAML provenance: `organizer_key`, parent title/key/file (`null` at book root), source filename/digest, global level, hierarchy path, owned heading range/anchor, structural role, direct child counts, descendant atom count, `updated_at`, `review_status`.
- **`原子层/` (Atoms)**: Childless notes without Markdown `#` headings or outgoing note links/embeds (local image embeds preserved). Primary categories partition every nonblank non-heading/non-excluded source line with zero overlap:
  - `knowledge` → `原子层/知识点/<具体标题>--NNNNNN.md` (`knowledge_filename_policy: title-stable-number`, book-local ledger `knowledge_numbering`).
  - `worked-example` → `原子层/例题/NNNN-W.md` (complete stem, analysis, solution, nearby conclusion).
  - `exercise` → `原子层/习题/NNNN-E.md` (complete top-level problem with all subparts/media).
  - `scenario` → `原子层/情景引入/<具体情境及引出知识点>--NNNN-S.md`, EXCEPT `scenario_role: reflection-question` → `原子层/问题/<问题标题>.md` (collision-safe stem, **pure question stem without answers/derivations**, while textbook derivations/answers/rules stay in `knowledge`). Scenario titles must name the actual context/question and the knowledge it introduces; chapter numbers, `本册导引`, `章引言`, `章节导语`, `节引言`, `本节导语`, or `引入` alone are not titles. For a broad introduction, name its concrete unifying theme and knowledge trajectory. Never infer a scene absent from the source.
  - Derived `concept` & `formula` cards → `原子层/概念/<名称>.md` (both share canonical content naming with `--<hash6>` only on collision; excluded from coverage; point back via `derived_from_key`; full YAML: `concept_name`, `concept_key`, `concept_kind`, `preferred_label`, `aliases`, `definition_summary`, `derived_from`, `defined_in_file`, `defined_in_title`, `chapter_title`, `section_title`, `prerequisite_concepts`, `related_concepts`, `applied_in_atoms`, `is_definition_card: true`).
  - **Verbatim default (`inject_concept_wikilinks: false`)**: Keep primary `knowledge` prose verbatim with zero `[[...]]` mutation unless opt-in `inject_concept_wikilinks: true` is configured (at most one definition-site `[[概念名字]]` per concept book-wide).

## Atomization & Organization Invariants

- MinerU (`convert_pdf.py`) is the default PDF converter; supplementary tools must keep page order, formulas, tables, images, and resource links auditable.
- Pedagogical activity markers (`观察`, `思考`, `尝试`, `交流`, `探究`, `回顾·反思`, etc.) remain source lines inside atoms—not organizers—with explicit LLM `activity_disposition` (`scenario`, `exercise`, or `merged-with-knowledge`). Do not let an activity label swallow a following formal definition/property into `reflection-question`.
- Under a TOC section: `section-introduction` first (framing questions answered across sibling topics), reviewed knowledge topics / parallel definitions next (grouped under synthesized topic organizers when coherent), terminal formal exercise sets last (inline practice attaches to its target topic).
- Hard boundaries: organizer ownership, reviewed exclusions, explicit worked-example starts, and top-level exercise starts. Blank lines, figures, formulas, and boxes are soft boundaries.
- In `llm-category-aware-graph` mode, the LLM owns knowledge boundaries and titles (no code IDs, generic suffixes like `·核心概念`, bare list prefixes, questions, or OCR header noise). Parallel independently reusable definitions stay separate even without transition cues.
- **Introduction scope**: `book-introduction`, `chapter-introduction`, `section-introduction` must each be one contiguous atom per owner and role (no continuations or media-only fragments). `knowledge-motivation` keeps its full problem/figure/question together; a short motivation stands alone only with an audited `learned → motivates → topic` bridge. A retained printed heading splits model packets but an existing organizer may own reviewed runs on both sides.
- **`knowledge_unit_policy: objective-and-context-closed` + `independent_reading_review: required-round2`**: Every knowledge unit closes subject, conditions/notation, figures/references, and reasoning/conclusion internally (`can_study_independently: true`, nonempty `evidence_ranges`, concrete `rationale`). Atoms `<150` chars trigger re-audit (`>=0.95` confidence with grounded evidence keeps valid short methods/laws). Model decisions return continuous `source_range` and metadata only—never rewritten text.

## Relation, Optional Beautification & Optional Canvas Contracts

- **Relations (`$knowledge-relation-mapper`)**: Run against frozen virtual atoms before materialization. Pass 1 extracts concepts/roles; Pass 2 disambiguates concepts (`merge >= 0.97`) and scores candidates (explicit `>= 0.90`, inferred `>= 0.95` with two-ended evidence); Pass 3 runs WCC/DAG/direction/redundancy audit and may return `merge/split/resegment` feedback at most twice. Both atomization and relation queues must reach zero unresolved items before `materialize_book.py --relation-final`. JSON is authoritative; Neo4j is read-only/optional.
- **Beautification (`$book-markdown-beautifier`, optional — `enabled: false` default)**: Apply only when requested or enabled (`--theme minimal-callout | minimal-clean | rich-callout`). Preserves YAML, formulas/numbers, link targets, and Obsidian-native `![alt](path)` syntax (no HTML wrappers around images; zero atom `#` headings or note links). See `skills/book-markdown-beautifier/SKILL.md`.
- **Canvas (when enabled for textbook knowledge maps; prohibited for non-knowledge/exercise-only sheets)**: Three-level bundle (`overview.canvas` chapters only → chapter core map with `knowledge`/`scenario`/`bridge` examples → section detail map collapsing exercises into highest exercise-organizer entries with <=1 primary practice edge). Hides concepts/formulas/duplicate organizer landmarks; enforces four-side port grammar (`develops` R→L, `motivates` R→T, branches B→T, explicit `归属` B→T for audited islands), compact 2D clusters without overlaps/wrong-way geometry, nested `group` envelopes, and PNG visual-first inspection via `canvas_review.py` before `--canvas-review` validation.

Work in task-scoped staging and write atomically. Never overwrite an existing corpus, manifest, or Canvas without explicit authorization.
