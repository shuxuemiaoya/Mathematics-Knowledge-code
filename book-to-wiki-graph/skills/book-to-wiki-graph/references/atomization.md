# Category-aware Semantic Atomization

Use this contract after the organizer hierarchy and direct-content ownership
have been reviewed. The input is a draft `book-graph.json`: its atom boundaries
may be heuristic, but its organizer tree, heading ranges, exclusions, source
digest, and direct owners must already be trustworthy. In
`llm-category-aware-graph` mode, a missing or stale digest-bound organizer
review blocks both preparation and materialization.

## Hard and soft boundaries

Hard boundaries cannot be crossed or reclassified without human review:

- organizer ownership and selected top-level scope;
- reviewed exclusions and organizer heading ranges;
- explicit worked-example starts;
- top-level exercise starts and their complete subparts.

Blank lines, images, formulas, boxed conclusions, and activity labels are soft
boundary evidence, but activity labels are not disposable: each printed
`观察`/`思考`/`尝试`/`交流`/`探究` marker must be preserved in a source slice
and explicitly dispositioned by the LLM as `scenario`, `exercise`,
`worked-example`, or `merged-with-knowledge`.

## First pass

Run `atomize_book.py prepare`. Each job contains immutable numbered source
lines, the draft atoms, detected hard boundaries, organizer owner, top-level
scope, and a packet digest. `--max-chars` bounds numbered source and reading
context in both rounds. A long draft atom can span multiple cores. Round one
writes only inside its core and consults `context_before`, `context_after`, and
candidate task starts for interpretation.

For every job, create one `round-1-decisions.json` entry:

```json
{
  "job_id": "job-0001-...",
  "packet_sha256": "<packet digest>",
  "activity_dispositions": [
    {"line": 104, "atom_id": "review-local-id", "disposition": "scenario", "rationale": "The prompt sets up the error measure taught next."}
  ],
  "atoms": [
    {
      "atom_id": "review-local-id",
      "owner_key": "organizer-key",
      "source_range": [100, 118],
      "category": "scenario",
      "scenario_role": "knowledge-motivation",
      "title": "Comparing competing forecasts with an error measure",
      "role_spans": [
        {"role": "context", "source_range": [100, 104]},
        {"role": "question", "source_range": [105, 118]}
      ],
      "boundary_reason": "Why both boundaries are valid",
      "cohesion_reason": "Why these lines are one complete unit",
      "confidence": 0.97
    }
  ]
}
```

Seal the document with `artifact_sha256`, calculated from canonical JSON after
omitting that field. Decisions may contain ranges and metadata only. Fields
such as `body`, `content`, `markdown`, or rewritten text are rejected.

### Map teaching functions to the source before partitioning

New category-aware jobs use `teaching_role_policy: source-spans-v1`. In both
rounds and relation feedback, return ordered `role_spans` on every proposed
atom. Each span has only `role` and `source_range`. Spans stay inside their
atom and cover each nonblank source line once. Include figures, captions,
tables, and equations with the role of the text that uses them.

| Role | Source evidence |
| --- | --- |
| `context` | Framing, given conditions, labels, or previously taught facts used as setup. |
| `question` | A task presented to the reader, including a motivating prompt or a follow-up after a conclusion. It may be an instruction or lack a printed label. |
| `exposition` | The author's explanation, definition, derivation, proof, answer, or demonstration. |
| `guided-question` | A rhetorical step answered later in the same explanation. If the answer is on the same line, use `exposition`. |
| `inline-example` | A worked example whose stem and worked result share one source line. |
| `mixed` | One source line containing a boundary between independently usable atoms. Send the source line for review before publishing a line-based partition. |

A question that sets up a single forthcoming concept or method belongs with
its lead-in as `knowledge-motivation`, including when the subject is abstract.
Start the next knowledge atom where the author begins to answer. A reader task
after the conclusion needs its own question or exercise atom. An exercise can
supply tools, givens, or hints as context. A worked example keeps both its task
and the author's solution. A knowledge atom needs affirmative teaching evidence
and may include an inseparable rhetorical step that its exposition answers.
These distinctions apply to numbered and unnumbered text across languages.

Derived concept cards are definition references. Their evidence must remain
inside a knowledge atom and select only the formal definition/property/rule
sentence with immediate conditions or formula; examples, prompts, questions,
and activity scaffolding are never copied into the concept card. If a textbook
places an inline illustration on the same physical line, the materializer
clips that illustrative clause from the derived card while leaving the parent
knowledge atom unchanged.

### Scenario scope before paragraph shape

Choose a scenario role before choosing its boundaries:

- `book-introduction`: preface, reader guide, or whole-book orientation;
- `chapter-introduction`: one chapter-opening discourse;
- `section-introduction`: one framing passage/question answered by several
  sibling topics;
- `knowledge-motivation`: one complete conceptual question, problem, example,
  experiment, or context aimed at one target knowledge topic;
- `reflection-question`: a complete independent inquiry, often after teaching.

A book/chapter/section introduction is exactly one contiguous atom per owner
and role. Keep all paragraphs, questions, figures and captions through the last
introductory line, allowing for the source to start teaching before the next
structural heading. Paragraph breaks, page breaks and image placement are soft
signals. Titles such as `续 2`
or `part 2`, multiple same-role atoms under one owner, and image-only
continuations enter the blocking review queue.

A knowledge motivation keeps the complete context, figure/caption and final
question. It may appear just before the printed heading of the topic it
introduces. The retained heading divides model packets, but the organizer
review may assign reviewed source runs on both sides of that heading to the
same existing printed organizer.

### LLM-exclusive knowledge boundaries

For `llm-category-aware-graph`, the LLM alone decides the number, titles, and
boundaries of knowledge atoms. Draft atoms are provisional coverage/context
hints, never binding partitions. Deterministic validators check only continuous
source ranges, hard ownership boundaries, evidence, and complete coverage.
- **Concrete, specific titles (`title-stable-number`)**: Every `knowledge` atom
  must have a concrete, specific subject title that materializes as
  `原子层/知识点/<知识点具体标题>--000001.md`. Reject code-only titles
  (`0001-K`), generic suffix placeholders (`·核心概念`, `·知识点`), bare
  numbered list prefixes without subject (`1. ...`, `(4) ...`),
  question sentences, and OCR running-header noise (`• • •`, publisher headers).
- **Scenario names from source and destination**: Name every scenario for its actual situation, example, experiment, or motivating question and the knowledge it leads to. A book/chapter/section introduction with several targets gets a concise unifying theme and knowledge path. Reject `本册导引`, chapter/section numbers plus `章引言`/`章节导语`/`节引言`/`本节导语`, and subject names plus `引入` without a source-grounded clue. Do not invent a concrete scene where the source only gives a conceptual question. Materialized general scenarios use `<具体标题>--0001-S.md`.
- **Strict separation of opening scenarios and formal definitions**: Separate
  preliminary examples, real-world context, and motivating prompts (`思考`/`观察`/`尝试`)
  into an independent `scenario` atom (`section-introduction` or `knowledge-motivation`),
  and isolate pure inquiry prompts (`尝试·交流`/`思考·交流`/`回顾·反思` without answers)
  as `reflection-question` (`原子层/问题/<问题标题>.md`). The subsequent `knowledge`
  atom begins cleanly at the formal exposition/definition statement (e.g., `一般地...`)
  or derivation answering that inquiry, resolving its objects, conditions, notation,
  and core properties completely.
- **Parallel definitions and knowledge-topic organizers**: Formal
  definition starts are semantic anchors even without a transition word:
  adjacent independently reusable definitions or methods must be separate
  knowledge atoms. When several distinct methods or sub-concepts form a
  coherent sub-theme within a section, group them under a synthesized
  knowledge-topic organizer in `组织层` (`<主题名称>.md`) while keeping each
  method or definition as its own complete knowledge atom.

Each materialized concept or formula card (`原子层/概念/<名字>.md`) names
exactly one term or rule without editorial wrappers (`X`, not `X的定义`). If a
canonical graph node is useful for reasoning but lacks formal definition-form
source evidence, keep it in JSON only and do not create a Markdown concept card.

## Second pass

Before accepting a boundary, read each resulting note without its neighbors.
Its subject, conditions, notation, referenced figure and task must be present
inside the note. A caption such as “从左面看”, a bare “计算：”, a detached
solution, or a conclusion whose observation/setup was left in another atom
fails this test. Keep the whole local teaching arc or complete problem,
including all figures and captions, together. Resource URL length is never
evidence of substantive content. A high confidence score or a claimed `law`
does not make a figure/caption fragment an independent formal statement.
The length threshold is a review trigger, not a target: merging until a note
reaches 150 characters does not establish completeness. Independently reusable
formal definitions still remain separate.

In `source-spans-v1` audit packets, first-round titles, categories and reasons
are withheld. Map roles from the current bounded source window before consulting the list of
first-round boundaries. Check transitions inside earlier atoms as well as at
their edges. Where the author starts answering and where the author stops
teaching need separate checks. Then return the complete revised partition and
the action for every first-round boundary.

`prepare-audit` includes both sides of every round-one adjacency. For a long
run, overlapping windows may revise boundaries across a provisional seam.
Return a partition for the full numbered window. The finalizer retains each
atom from the window whose core contains its start. If two windows disagree
and leave a gap or overlap, inspect the named windows and revise the decisions.
For an unsplittable block beyond the budget, review the source layout or
prepare new jobs with a larger `--max-chars`. A round-two decision must:

- review every supplied boundary as `keep`, `merge`, or `resegment`;
- give a reason and confidence for each action;
- return the complete final contiguous partition for the audit range;
- preserve all hard boundaries;
- preserve activity markers and explicitly place each in its scenario,
  exercise, worked example, or inseparable guided exposition;
- keep a short prior-knowledge question as a direct
  `scenario_role: section-introduction` when several sibling knowledge topics
  collectively answer it; place it before those topics and never absorb it
  into only the first topic;
- keep a short `knowledge-motivation` separately only when it explicitly
  bridges learned content to a distinct next topic and the relation pass can
  support `learned knowledge → bridge → new knowledge`;
- merge paragraph-, continuation-, or image-level fragments of one
  book/chapter/section introduction into one complete scoped atom;
- verify every `knowledge-motivation` contains the complete problem/context,
  figure or caption, and final question rather than only one fragment;
- retain a complete post-knowledge comparison, synthesis, extension, or open
  inquiry as `category: scenario` with
  `scenario_role: reflection-question`; store it as a thought question rather
  than treating it as an example or routine exercise;
- keep examples and exercises source-complete.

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


## Blocking behavior

`finalize` writes both `atomization-final.json` and
`atomization-review-queue.json`. Materialization is forbidden unless the final
artifact is `passed` and the queue has zero unresolved items. Structural
errors, stale digests, incomplete adjacency review, low confidence, hard
boundary violations, and unjustified short knowledge atoms all block.
For `source-spans-v1`, missing or contradictory role evidence also blocks.
Existing sealed artifacts without the policy retain their earlier review
contract. A new category-aware `prepare` run uses the current policy.

Apply the same integrity checks after relation feedback, after role review,
and immediately before materialization. Revalidate source slices rather than
trusting a sealed `passed` field alone. Legacy profiles without an atomization
configuration still require fragment detection; their old whole-book `passed`
flag is not evidence of semantic independence.

The current Agent is the default reviewer. If the user explicitly chooses an
external model, run `run_atomization_model.py` with an exact `--model` and
`--execute`. The script uses Responses API Structured Outputs, stores only the
decisions and reviewer identity, and resumes only when the input artifact
digest and model match. It never has an implicit model and never records the
API key.

## Focused teaching-role audit

### Unsealed legacy corpus repair

When a materialized legacy corpus has no sealed atomization/relation review,
use `repair_legacy_boundaries.py` only after the Agent has read the complete
source context and explicitly decided each merge or keep. The review binds
the original manifest and source Markdown SHA-256 digests. A merge lists its
consecutive `atom_keys`, `survivor_key`, exact union `source_range`, resulting
`category`, concise `title`, concrete `reason`, and `confidence >= 0.95`;
scenarios also declare `scenario_role`. A single-key merge can reclassify an
otherwise complete unit. `keep` and `blocked` decisions record the existing
`atom_key` and a concrete reason. No source prose is supplied in decisions.
For an old atom containing the end of one task and start of another, an
explicit `resegment` decision lists `atom_keys` and `outputs`. Each output
supplies an existing `survivor_key`, exact `source_range`, category, title,
reason and confidence. Its nonblank source coverage must exactly partition
the input group; no top-level task start may lie inside an output. A split
with semantic endpoints that cannot be mapped unambiguously is rejected.

```bash
python scripts/repair_legacy_boundaries.py <staged-book>/book-graph.json \
  <review.json> --book-root <staged-book> --plan <repair-plan.json>
python scripts/repair_legacy_boundaries.py <staged-book>/book-graph.json \
  <review.json> --book-root <staged-book> --plan <repair-plan.json> \
  --apply --backup <new-backup-directory>
```

The first command is read-only for the corpus. Apply recomputes and compares
the plan and observed file hashes. The tool accepts only one owner, blank-only
gaps and unchanged source-backed note bodies, preserves manual metadata and
definition-site links, updates affected organizer/derived/Canvas references,
and backs up every changed or removed file. Ownership changes and source/OCR
reordering require their own reviewed workflow. Sealed corpora cannot use this
shortcut, and outstanding blocked decisions must never be reported as passed.

After two-pass boundaries pass, run `prepare-role-review`. This final recall
stage finds atoms whose category, boundary, or display title is still
suspicious: chapter-opening exercises, knowledge that looks like an unsolved
task, activity headings without a conclusion, multiple teaching roles, worked
solutions classified as knowledge, and overlong titles.

Every flagged item needs an explicit `keep` or `replace` decision. `keep`
requires a concrete teaching-cohesion reason. `replace` must partition the
original range exactly and may split, reclassify, concisely retitle, or reassign
inside the same top-level scope. It cannot consume adjacent source or rewrite
text. The usual short-knowledge independence rule applies again to replacement
atoms. An overlong title cannot pass unchanged.

Run `validate-role-review`, then `finalize-role-review`. When the profile sets
`teaching_role_audit` to `required-before-materialization`, the materialized
manifest must bind a passed role review with zero unresolved items. Relation
mapping also refuses a corpus whose required role audit is missing or stale.

## Category-aware graph mode

`llm-category-aware-graph` is the default. New profiles use
`round1_metadata: boundaries-and-roles`. This pass returns the provisional
partition, role spans and activity dispositions. The independent audit adds
`knowledge_signatures`, `local_relations` and `derived_card_candidates` to the
audited partition. Earlier frozen jobs retain their original round-one schema.
Knowledge uses complete teaching semantics;
worked examples preserve stem-analysis-solution-conclusion; one top-level
exercise preserves every subpart and resource; a short activity prompt may
merge into the knowledge it elicits only with an explicit disposition and the
marker preserved. A post-knowledge reflection question is the
exception: it remains an independent scenario-semantic atom, because it can
connect learned knowledge to later or extra-text inquiry. Topic grouping does
not erase atomic boundaries: independently reusable methods such as enumeration
and description remain separate knowledge atoms under their shared organizer.
Likewise, adjacent defined concepts with distinct dependency roles remain
separate; a prerequisite concept is not merged into a dependent concept or
operation. Inline practice questions attach to the knowledge topic they
exercise, while only the terminal formal exercise set remains a direct
section-level organizer.

The relation audit may return evidence-bound boundary feedback. Run
`prepare-feedback` and `finalize-feedback`; do not edit ranges in place. At most
two automatic cycles are permitted. Legacy `llm-two-pass` keeps the focused
post-partition role audit described above.
