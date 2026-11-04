# Structural Canvas Contract

Build groups or cards for hierarchy entries and cards for reviewed functional
nodes. Exclude every atomic question. Use deterministic IDs derived from
semantic keys and relative Markdown links resolving inside the configured
vault root.

Use color `6` for `question-type` and `subtype` roles by default. Other roles
remain neutral unless the profile supplies an allowed palette. Emit only
containment and source-order edges in this phase; do not create knowledge-point
nodes, semantic relations, or placeholder backlinks.

Reject duplicate IDs, unsupported node shapes, invalid endpoints, unresolved
links, atomic question cards, or existing output without explicit overwrite.

## Non-Knowledge-Point Canvas Prohibition
1. **Never generate Canvas for non-knowledge-point files**: Lesson exercise sets,
   practice banks, homework sheets, and exam papers are non-knowledge-point files
   and must never have `.canvas` files generated.
2. **Reject empty/placeholder group canvases**: Canvases containing only structural
   exercise category boxes (e.g., "一、单选题", "二、填空题") without knowledge concepts,
   semantic nodes, or connecting edges are strictly forbidden.
3. **Explicit opt-in required**: `output_policy.generate_canvas` must be explicitly
   `false` for exercise-only or practice datasets. Canvas generation is reserved
   solely for macro curriculum graphs, monograph structures, and substantive
   knowledge-point to question-type method networks.

