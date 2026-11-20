# Book Canvas

A Canvas is a view of the reviewed book graph. The graph and its evidence
remain authoritative. Each Canvas links to existing book notes. The Atlas
uses chapter cards and marks source order separately from reviewed cross-chapter
relationships.

## Choosing what to show

- **Book overview.** `overview.canvas` opens chapter maps or their Markdown
  organizers. When a legacy graph still needs relation review, the Atlas
  uses Markdown links and omits unreviewed semantic edges.
- **Chapter backbone.** Show the endpoints of reviewed cross-section backbone
  relations, a small set of representative knowledge and bridge examples
  for sections without such endpoints, and the strongest linked motivating
  context if present. Click a section portal for the detailed map. Chapter
  review checks the projected relation set and direction.
- **Section detail.** Show knowledge, scenario and question atoms, reviewed
  bridge examples, and aggregated exercise entries. An exercise entry has
  one practice edge when a reviewed `practices` relation supports the anchor.
  Otherwise its `归属` edge points to its organizer. Individual exercise atoms
  remain in Markdown.
- **Markdown-only scope.** A section or chapter without knowledge or a reviewed
  bridge example gets a Markdown destination and no placeholder Canvas.
  A book without teaching content produces no Canvas bundle.

The current schema-v3 layout revision is `compact-v2`. Historical bundles
remain readable with their recorded layout contracts.

## Layout

The builder prefers right-to-left ports for progression, right-to-top for
motivation, and bottom-to-top for branches and explicit ownership. Nested
group frames represent actual organizer ownership. Unrelated groups pack in
two dimensions. When the arrangement of nested groups makes the preferred
ports mutually impossible, the solver releases affected constraints in
priority order. It keeps the edge's endpoints, meaning and arrow direction,
then assigns the facing ports from the actual card positions. The index
records affected edge IDs in `flexible_routes` for inspection.

The validator compares the actual Canvas with the current projection of the
reviewed graph. It checks relation identities, endpoints, labels, arrowheads,
ports and navigation links. It also checks geometry, organizer containment,
and the current hashes of the Canvas and its sibling PNG.

## Generating and reviewing

Build in a task-scoped destination. `--overwrite` updates owned generated
assets after their current bytes are checked against the previous index.
Unchanged Canvas/PNG pairs reuse their preview. Local edits and older assets
without a verifiable generation history can be reviewed side by side with
a new bundle. Superseded paths are reported for review.

```bash
python scripts/build_canvas.py <book-root>/book-graph.json \
  --book-root <book-root> --output-dir <book-root>/Canvas

python scripts/canvas_review.py prepare <book-root>/Canvas/canvas-index.json \
  --output <staging-root>/canvas-review/canvas-review-jobs.json
```

Open the PNG for each job without a reusable decision. Check projected logic
and direction first, including the listed flexible routes. Then check spacing,
label readability and navigation. For a dense or wide map, zoom into a
representative region with Canvas coordinates:

```bash
python scripts/preview_canvas.py <map.canvas> --viewport 0 0 2200 1400 \
  --output <staging-root>/detail.png
```

Write observations tied to actual nodes, edges or regions. The decision
draft identifies the reviewer and includes `canvas_review_jobs_sha256`, copied
from the jobs artifact for the viewed images. Cover every job or pass
`--previous-review <canvas-review-final.json>` to `prepare` to carry forward
passed decisions whose map bytes, preview and evidence have the same digest.
A nonempty logic issue list blocks approval even if a draft says `passed`.

```bash
python scripts/canvas_review.py seal-decisions <jobs.json> <draft.json> \
  --output <decisions.json>
python scripts/canvas_review.py finalize <jobs.json> <decisions.json> \
  --output-dir <staging-root>/canvas-review
python scripts/validate_book_graph.py <book-root>/book-graph.json \
  --book-root <book-root> --canvas-index <book-root>/Canvas/canvas-index.json \
  --canvas-review <staging-root>/canvas-review/canvas-review-final.json
```

A completed PNG audit binds to the current bundle and every reviewed
Canvas/PNG pair. If a semantic issue is found, review the book graph or its
projection before rebuilding. The review queue records any unresolved issues.
