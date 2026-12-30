#!/usr/bin/env python3
"""Prepare LumberChunker sliding-window source packets and validate/seal LLM semantic chunking decisions.

v3 upgrades (LumberChunker + PageIndex + GraphRAG Signal Accounting):
- Bounded sliding pedagogical windows (`windows[]`) with attached deterministic `recall_signals`
  so the LLM never suffers Lost-in-the-Middle or skips transition questions / formulas / definitions.
- Full support for LLM-authored hierarchical `lesson_layouts` (H2/H3/H4 + embed blocks) instead of
  hard-coded Python lesson templates.
- Non-binding `granularity_advisories` (oversized multi-concept KP / micro-stub KP) & pedagogical
  transition signal accounting (`transition_audit`) surfaced for Critic/Lint passes.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / "mathmap"))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    ACTIVITY_HEADING_RAW_RE,
    ANSWER_SWALLOW_RE,
    PROBLEM_SOLUTION_LEAK_RE,
    atomic_write_json,
    load_json,
    normalize_atom_ranges,
    normalize_source_lines,
    seal_artifact,
    sha256_file,
    slice_source_ranges,
    strip_leading_activity_marker,
    validate_clean_title,
    validate_katex,
    validate_v2_body,
    verify_sealed_artifact,
)
from subject_review import prompt_context
from subject_profiles import artifact_subject
from recall_scanner import (
    audit_kp_granularity,
    build_lumber_windows,
    scan_lines_for_signals,
)

from exercise_layouts import validate_exercise_layouts
from teaching_excerpts import validate_knowledge_contexts, validate_teaching_excerpts, knowledge_body
from chunks_core import is_caption_only

PRIMARY_KINDS = {"knowledge", "problem", "question", "answer"}
PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def prepare_chunk_jobs(
    structure_final_path: Path,
    output_dir: Path,
    context_lines: int = 10,
    max_window_lines: int = 180,
) -> dict[str, Any]:
    sf = load_json(structure_final_path)
    if not verify_sealed_artifact(sf) or sf.get("status") != "passed":
        raise ValueError("structure-final.json is invalid or not passed")
    raw_md = Path(sf["paths"]["raw_markdown"])
    lines = normalize_source_lines(raw_md.read_text(encoding="utf-8-sig"))

    skip_lines: set[int] = set(sf.get("heading_lines", []))
    for exc in sf.get("excluded_ranges", []):
        skip_lines.update(range(exc["start"], exc["end"] + 1))

    jobs = []
    for idx, sc in enumerate(sf["scopes"], start=1):
        s, e = sc["range"]
        ctx_s = max(1, s - context_lines)
        ctx_e = min(len(lines), e + context_lines)
        numbered = [{"line": ln, "text": lines[ln - 1]} for ln in range(s, e + 1)]
        windows = build_lumber_windows(
            lines,
            sc,
            max_window_lines=max_window_lines,
            overlap_lines=context_lines,
            skip_lines=skip_lines,
        )
        scope_signals = scan_lines_for_signals(lines, s, e, skip_lines=skip_lines)
        jobs.append(
            {
                "job_id": f"chunk-job-{idx:04d}",
                "scope": sc,
                "context_before": [{"line": ln, "text": lines[ln - 1]} for ln in range(ctx_s, s)],
                "numbered_lines": numbered,
                "context_after": [{"line": ln, "text": lines[ln - 1]} for ln in range(e + 1, ctx_e + 1)],
                "windows": windows,
                "recall_signals": scope_signals,
            }
        )

    bundle = seal_artifact(
        {
            "schema_version": "chunks-jobs/v2",
            **prompt_context(artifact_subject(sf["book"])),
            "prompt_file": str(PROMPTS_DIR / "02_lumber_chunking.md"),
            "structure_final_sha256": sha256_file(structure_final_path),
            "raw_markdown_sha256": sf["raw_markdown_sha256"],
            "job_count": len(jobs),
            "jobs": jobs,
            "instructions": (
                "Follow prompts/02_lumber_chunking.md (LumberChunker sliding-window discourse segmentation). "
                "Inspect each window's numbered_lines & recall_signals, decide exact primary atom ranges "
                "(K/P/Q/A), conventions (R), tips (T), and author hierarchical `lesson_layouts` per lesson."
            ),
        }
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / "chunk-jobs.json", bundle)
    return bundle


def _validate_lesson_layouts(
    lesson_layouts: Any,
    enriched_atoms: list[dict[str, Any]],
    tips: list[dict[str, Any]],
    alias_to_canon: dict[str, str],
    errors: list[dict[str, Any]],
    exposition_views=None, replaced_knowledge_ids=(), consumed_tips=(), continuity_groups=(),
) -> dict[str, list[dict[str, Any]]]:
    """Validate optional LLM-authored hierarchical lesson layouts (`H2`/`H3`/`H4` + `embed`)."""
    if not lesson_layouts:
        if continuity_groups:
            errors.append({"gate": "lesson_continuity", "detail": "continuous_groups_require_explicit_lesson_layouts"})
        return {}
    if not isinstance(lesson_layouts, dict):
        errors.append({"gate": "lesson_layouts", "detail": "lesson_layouts_must_be_dict"})
        return {}

    valid_embed_ids = {
        a["canonical_local_id"]
        for a in enriched_atoms
        if a["kind"] in {"knowledge", "problem", "question"}
    } | {t["local_id"] for t in tips} | {v["local_id"] for v in (exposition_views or [])}

    # Expected non-practice primary atoms per lesson
    expected_by_lesson: dict[str, set[str]] = defaultdict(set)
    for a in enriched_atoms:
        lk = a.get("lesson_key")
        if not lk:
            continue
        if a["kind"] == "knowledge" and a["local_id"] in replaced_knowledge_ids:
            continue
        if a["kind"] in {"knowledge", "problem"} or (
            a["kind"] == "question" and a.get("question_role") != "lesson-practice"
        ):
            expected_by_lesson[lk].add(a["canonical_local_id"])

    for v in exposition_views or []:
        expected_by_lesson[v["lesson_key"]].add(v["local_id"])
    for use in consumed_tips:
        expected_by_lesson[use["lesson_key"]].add(use["tip_local_id"])

    embed_records = {a["canonical_local_id"]: a for a in enriched_atoms}
    embed_records.update({v["local_id"]: v for v in exposition_views or []})
    embed_records.update({t["local_id"]: t for t in tips})
    normalized: dict[str, list[dict[str, Any]]] = {}
    for l_key, blocks in lesson_layouts.items():
        if not isinstance(blocks, list) or not blocks:
            errors.append({"gate": "lesson_layouts", "local_id": l_key, "detail": "empty_or_invalid_layout_blocks"})
            continue
        norm_blocks: list[dict[str, Any]] = []
        embedded_ids: set[str] = set()
        for blk in blocks:
            if not isinstance(blk, dict):
                errors.append({"gate": "lesson_layouts", "local_id": l_key, "detail": "layout_block_must_be_dict"})
                continue
            btype = blk.get("type")
            if btype == "heading":
                level = blk.get("level")
                text = str(blk.get("text") or "").strip()
                if level not in (2, 3, 4) or not text:
                    errors.append(
                        {"gate": "lesson_layouts", "local_id": l_key, "detail": f"invalid_heading_block:{blk}"}
                    )
                    continue
                norm_blocks.append({"type": "heading", "level": level, "text": text})
            elif btype == "embed":
                raw_id = str(blk.get("local_id") or "").strip()
                cid = alias_to_canon.get(raw_id, raw_id)
                if cid not in valid_embed_ids:
                    errors.append(
                        {"gate": "lesson_layouts", "local_id": l_key, "detail": f"unknown_embed_local_id:{raw_id}"}
                    )
                    continue
                if cid in embedded_ids:
                    errors.append({"gate": "lesson_layouts", "local_id": l_key,
                                   "detail": f"duplicate_embed:{cid}"})
                record = embed_records.get(cid, {})
                if record.get("lesson_key") and record["lesson_key"] != l_key:
                    errors.append({"gate": "lesson_layouts", "local_id": l_key,
                                   "detail": f"embed_belongs_to_other_lesson:{cid}"})
                embedded_ids.add(cid)
                norm_blocks.append({"type": "embed", "local_id": cid})
            else:
                errors.append(
                    {"gate": "D4_lesson_layout_block", "local_id": l_key, "detail": f"unsupported_block_type:{btype}"}
                )
        missing = sorted(expected_by_lesson.get(l_key, set()) - embedded_ids)
        if missing:
            errors.append(
                {
                    "gate": "lesson_layouts_coverage",
                    "local_id": l_key,
                    "detail": f"lesson_layout_omits_atoms:{missing}",
                }
            )
        ordered = [embed_records[b["local_id"]] for b in norm_blocks if b["type"] == "embed"
                   and embed_records.get(b["local_id"], {}).get("source_range")]
        if any(a["source_range"][0] > b["source_range"][0] for a, b in zip(ordered, ordered[1:])):
            errors.append({"gate": "lesson_layouts_source_order", "local_id": l_key,
                           "detail": "layout_reorders_reviewed_source_atoms"})
        normalized[l_key] = norm_blocks
    for group in continuity_groups or []:
        if not isinstance(group, dict):
            errors.append({"gate": "lesson_continuity", "detail": "group_must_be_object"})
            continue
        lesson = group.get("lesson_key")
        raw_ids = group.get("local_ids")
        if not isinstance(raw_ids, list) or any(not isinstance(x, str) for x in raw_ids):
            errors.append({"gate": "lesson_continuity", "local_id": lesson, "detail": "local_ids_must_be_string_list"})
            continue
        ids = [alias_to_canon.get(x, x) for x in raw_ids]
        blocks = normalized.get(lesson, [])
        wanted = [{"type": "embed", "local_id": x} for x in ids]
        if (len(ids) < 2 or len(ids) != len(set(ids)) or not group.get("rationale") or
            not any(blocks[i:i + len(wanted)] == wanted for i in range(len(blocks)))):
            errors.append({"gate": "lesson_continuity", "local_id": lesson,
                           "detail": "reviewed_continuous_exposition_is_split_or_missing"})
    return normalized


def finalize_chunks(
    structure_final_path: Path,
    decisions_path: Path,
    output_dir: Path,
    *,
    strict_transitions: bool = False,
) -> dict[str, Any]:
    sf = load_json(structure_final_path)
    dec = load_json(decisions_path)
    if not verify_sealed_artifact(sf) or sf.get("status") != "passed":
        raise ValueError("structure-final.json is invalid or not passed")
    if dec.get("review_method") != "llm":
        raise ValueError("chunk-decisions.json must declare review_method: 'llm'")
    if dec.get("structure_final_sha256") != sha256_file(structure_final_path):
        raise ValueError("chunk-decisions.json structure_final_sha256 mismatch")
    if dec.get("raw_markdown_sha256") != sf["raw_markdown_sha256"]:
        raise ValueError("chunk-decisions.json raw_markdown_sha256 mismatch")

    raw_md = Path(sf["paths"]["raw_markdown"])
    lines = normalize_source_lines(raw_md.read_text(encoding="utf-8-sig"))
    total_lines = len(lines)
    subject_code = sf["book"]["subject_code"]

    atoms = dec.get("atoms", [])
    if not isinstance(atoms, list) or (not atoms and not any(sc.get("presentation") == "whole-source" for sc in sf.get("scopes", []))):
        raise ValueError("chunk-decisions.json must provide non-empty atoms")

    errors: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    covered_by_primary: dict[int, str] = {}
    covered_kind_by_line: dict[int, str] = {}

    excluded_set: set[int] = set(sf.get("heading_lines", []))
    for exc in sf.get("excluded_ranges", []):
        excluded_set.update(range(exc["start"], exc["end"] + 1))
    for scope in sf.get("scopes", []):
        if scope.get("presentation") == "whole-source":
            for ln in range(scope["range"][0], scope["range"][1] + 1):
                if ln not in excluded_set:
                    covered_by_primary[ln] = "unit:" + scope["scope_key"]
                    covered_kind_by_line[ln] = "whole-source"
    inline_headings = set(dec.get("inline_heading_lines", []))
    for ln in inline_headings:
        if not isinstance(ln, int) or not (1 <= ln <= total_lines):
            errors.append({"gate": "inline_heading", "detail": f"out_of_bounds_inline_heading:{ln}"})
        else:
            excluded_set.add(ln)

    strip_heading_lines = set(dec.get("strip_heading_prefix_lines", []))
    for ln in strip_heading_lines:
        if not isinstance(ln, int) or not (1 <= ln <= total_lines):
            errors.append({"gate": "strip_heading_prefix", "detail": f"out_of_bounds_strip_heading_prefix:{ln}"})

    q_ids: set[str] = set()
    k_ids: set[str] = set()
    normalized_atoms: list[dict[str, Any]] = []
    granularity_advisories: list[dict[str, Any]] = []

    contexts = validate_knowledge_contexts(atoms, lines, excluded_set, errors)

    for atom in atoms:
        lid = atom.get("local_id")
        kind = atom.get("kind")
        if not lid or lid in seen_ids:
            errors.append({"gate": "identity", "detail": f"missing_or_duplicate_local_id:{lid}"})
            continue
        seen_ids.add(lid)
        if kind not in PRIMARY_KINDS:
            errors.append({"gate": "kind", "local_id": lid, "detail": f"unsupported_primary_kind:{kind}"})
            continue
        if kind == "question":
            q_ids.add(lid)
        elif kind == "knowledge":
            k_ids.add(lid)

        for bad_field in ("body", "content", "markdown", "text"):
            if bad_field in atom:
                errors.append({"gate": "verbatim_source", "local_id": lid, "detail": f"primary_atom_cannot_supply_{bad_field}"})

        try:
            atom_ranges = normalize_atom_ranges(atom)
        except ValueError as exc:
            errors.append({"gate": "range", "local_id": lid, "detail": str(exc)})
            continue

        range_ok = True
        intra_seen: set[int] = set()
        for seg_s, seg_e in atom_ranges:
            if not (1 <= seg_s <= seg_e <= total_lines):
                errors.append({"gate": "range", "local_id": lid, "detail": f"range_out_of_bounds:{[seg_s, seg_e]}"})
                range_ok = False
                break
            for ln in range(seg_s, seg_e + 1):
                if ln in intra_seen:
                    errors.append({"gate": "range", "local_id": lid, "detail": f"overlapping_intra_atom_segments:{atom_ranges}"})
                    range_ok = False
                    break
                intra_seen.add(ln)
            if not range_ok:
                break
        if not range_ok:
            continue

        atom_effective_lines: set[int] = set()
        for seg_s, seg_e in atom_ranges:
            for ln in range(seg_s, seg_e + 1):
                if ln in excluded_set:
                    continue
                atom_effective_lines.add(ln)
                if lines[ln - 1].strip():
                    if ln in covered_by_primary:
                        errors.append(
                            {
                                "gate": "coverage_overlap",
                                "local_id": lid,
                                "line": ln,
                                "conflicts_with": covered_by_primary[ln],
                            }
                        )
                    else:
                        covered_by_primary[ln] = lid
                        covered_kind_by_line[ln] = kind

        role_spans = atom.get("role_spans", [])
        if not isinstance(role_spans, list) or not role_spans:
            errors.append({"gate": "role_spans", "local_id": lid, "detail": "missing_role_spans"})
        else:
            span_lines: set[int] = set()
            for sp in role_spans:
                sr = sp.get("source_range")
                if (
                    not isinstance(sr, list)
                    or len(sr) != 2
                    or not all(isinstance(x, int) for x in sr)
                    or not any(seg_s <= sr[0] <= sr[1] <= seg_e for seg_s, seg_e in atom_ranges)
                ):
                    errors.append({"gate": "role_spans", "local_id": lid, "detail": f"span_outside_atom:{sr}"})
                    continue
                if kind == "problem" and sp.get("role") == "exposition":
                    errors.append({"gate": "D7_problem_exposition", "local_id": lid, "detail": "problem_cannot_contain_exposition_role"})
                span_lines.update(range(sr[0], sr[1] + 1))
            missing_sp = [ln for ln in sorted(atom_effective_lines) if lines[ln - 1].strip() and ln not in span_lines]
            if missing_sp:
                errors.append({"gate": "role_spans", "local_id": lid, "detail": f"uncovered_lines_in_role_spans:{missing_sp[:5]}"})

        raw_slice = slice_source_ranges(
            lines,
            atom_ranges,
            skip_lines=excluded_set,
            strip_heading_prefix_lines=strip_heading_lines,
        )
        if not raw_slice:
            errors.append({"gate": "empty_atom", "local_id": lid, "detail": "empty_source_slice"})
            continue

        for kx in validate_katex(raw_slice):
            errors.append({"gate": "D8_katex", "local_id": lid, "detail": kx})

        if kind == "knowledge":
            if is_caption_only(raw_slice):
                errors.append({"gate": "D3_pseudo_knowledge", "local_id": lid, "detail": "caption_only_is_not_knowledge"})
            for ti in validate_clean_title(atom.get("title", ""), "knowledge"):
                errors.append({"gate": "D3_title", "local_id": lid, "detail": ti})
            if not atom.get("learning_objective"):
                errors.append({"gate": "D2_objective", "local_id": lid, "detail": "missing_learning_objective"})
            indep = atom.get("independence_review", {})
            if not (isinstance(indep, dict) and indep.get("subject") == "closed" and indep.get("can_study_independently") is True):
                errors.append({"gate": "D2_independence", "local_id": lid, "detail": "incomplete_independence_review"})
            if not any(sp.get("role") == "exposition" for sp in role_spans):
                errors.append({"gate": "D3_pseudo_knowledge", "local_id": lid, "detail": "knowledge_lacks_exposition"})
            granularity_advisories.extend(audit_kp_granularity(lid, atom.get("title", ""), raw_slice))
            clean_kp = strip_leading_activity_marker(raw_slice)
            if any(ACTIVITY_HEADING_RAW_RE.match(ln) for ln in clean_kp.splitlines()):
                errors.append(
                    {
                        "gate": "D5_knowledge_swallowed_activity_heading",
                        "local_id": lid,
                        "detail": "knowledge_body_contains_raw_activity_heading",
                    }
                )

        elif kind == "problem":
            if not atom.get("title"):
                errors.append({"gate": "D3_title", "local_id": lid, "detail": "missing_problem_title"})
            if not atom.get("activity_prefix"):
                errors.append({"gate": "naming_prefix", "local_id": lid, "detail": "missing_activity_prefix"})
            clean_p = strip_leading_activity_marker(raw_slice)
            if PROBLEM_SOLUTION_LEAK_RE.search(clean_p):
                errors.append({"gate": "D7_problem_solution_leak", "local_id": lid, "detail": "problem_slice_contains_solution_markers"})

        elif kind == "answer":
            if not atom.get("tail_boundary_check"):
                errors.append({"gate": "D1_answer_tail_check", "local_id": lid, "detail": "missing_tail_boundary_check_rationale"})
            if ANSWER_SWALLOW_RE.search(raw_slice):
                errors.append({"gate": "D1_answer_swallow_suspect", "local_id": lid, "detail": "answer_slice_contains_exposition_or_next_example_cue"})

        norm_atom = dict(atom)
        if kind == "knowledge":
            norm_atom["context_source_ranges"] = contexts.get(lid, [])
        norm_atom["source_range"] = list(atom_ranges[0])
        norm_atom["source_ranges"] = atom_ranges
        normalized_atoms.append(norm_atom)

    for atom in atoms:
        if atom.get("kind") == "answer":
            qlid = atom.get("question_local_id")
            if qlid not in q_ids:
                errors.append({"gate": "qa_binding", "local_id": atom.get("local_id"), "detail": f"unknown_question_local_id:{qlid}"})

    teaching = validate_teaching_excerpts(
        dec, normalized_atoms, dec.get("tips", []), lines, excluded_set, strip_heading_lines, errors, structure=sf
    )

    for view in teaching["views"]:
        raw_view = slice_source_ranges(lines, view["source_ranges"], skip_lines=excluded_set)
        if len(re.sub(r"\s+", "", raw_view)) < 100:
            granularity_advisories.append({"kind": "micro_stub_teaching_view_advisory",
                "knowledge_local_id": view["knowledge_local_id"], "view_local_id": view["local_id"],
                "source_ranges": view["source_ranges"],
                "advice": "Review whether this short tail/definition belongs with continuous exposition instead of a standalone LX."})

    for atom in normalized_atoms:
        if (atom.get("kind") == "knowledge" and atom.get("context_source_ranges")
                and atom["local_id"] not in teaching["approved_knowledge_ids"]):
            errors.append({"gate": "D5_source_context_presentation", "local_id": atom["local_id"],
                           "detail": "contextual_complete_knowledge_requires_source_only_teaching_views"})

    def _prev_nonempty_line(line_num: int) -> int | None:
        idx = line_num - 1
        while idx >= 1:
            if lines[idx - 1].strip():
                return idx
            idx -= 1
        return None

    for k_atom in normalized_atoms:
        if k_atom.get("kind") != "knowledge":
            continue
        klid = k_atom["local_id"]
        k_segs = k_atom["source_ranges"]
        if klid in teaching["approved_knowledge_ids"]:
            continue  # only exact, source-ordered, fully audited teaching views justify interruption
        for seg_s, seg_e in k_segs:
            prev_ln = _prev_nonempty_line(seg_s)
            if prev_ln is not None and prev_ln in excluded_set and ACTIVITY_HEADING_RAW_RE.match(lines[prev_ln - 1]):
                errors.append(
                    {
                        "gate": "D5_knowledge_swallowed_activity_heading",
                        "local_id": klid,
                        "detail": f"segment_{seg_s}_{seg_e}_preceded_by_excluded_activity_heading_line_{prev_ln}",
                    }
                )
        sorted_segs = sorted(k_segs)
        for (_, prev_e), (next_s, _) in zip(sorted_segs, sorted_segs[1:]):
            if prev_e + 1 >= next_s:
                continue
            crossed_kinds = sorted(
                {
                    covered_kind_by_line[gln]
                    for gln in range(prev_e + 1, next_s)
                    if covered_kind_by_line.get(gln) in {"question", "answer", "problem"}
                }
            )
            if crossed_kinds:
                errors.append(
                    {
                        "gate": "D5_knowledge_cross_example_discontinuity",
                        "local_id": klid,
                        "detail": f"gap_{prev_e}_{next_s}_jumps_over_{'+'.join(crossed_kinds)}",
                    }
                )
            activity_gap = [
                gln for gln in range(prev_e + 1, next_s) if ACTIVITY_HEADING_RAW_RE.match(lines[gln - 1])
            ]
            if activity_gap:
                errors.append(
                    {
                        "gate": "D5_knowledge_swallowed_activity_heading",
                        "local_id": klid,
                        "detail": f"gap_{prev_e}_{next_s}_crosses_activity_heading_lines_{activity_gap[:5]}",
                    }
                )

    for ln, tid in teaching["exclusive_coverage"].items():
        if ln in covered_by_primary:
            errors.append({"gate":"coverage_overlap", "local_id":tid, "line":ln, "detail":"exclusive_tip_already_owned_by_primary"})
        else:
            covered_by_primary[ln]=tid
            covered_kind_by_line[ln]="tip"

    missing_lines = [
        ln for ln in range(1, total_lines + 1)
        if lines[ln - 1].strip() and ln not in covered_by_primary and ln not in excluded_set
    ]
    if missing_lines:
        errors.append({"gate": "coverage_gap", "detail": f"uncovered_nonblank_lines:{missing_lines[:20]}"})

    conventions = dec.get("conventions", [])
    for conv in conventions:
        cid = conv.get("local_id")
        if not cid or cid in seen_ids:
            errors.append({"gate": "identity", "detail": f"missing_or_duplicate_convention_id:{cid}"})
            continue
        seen_ids.add(cid)
        for ti in validate_clean_title(conv.get("title", ""), "convention"):
            errors.append({"gate": "D10_convention_title", "local_id": cid, "detail": ti})
        if not conv.get("category"):
            errors.append({"gate": "D10_convention_category", "local_id": cid, "detail": "missing_category"})
        skids = conv.get("source_knowledge_ids", [])
        if not skids or any(k not in k_ids for k in skids):
            errors.append({"gate": "D10_convention_source_kp", "local_id": cid, "detail": "invalid_source_knowledge_ids"})
        for bi in validate_v2_body("convention", conv.get("body", ""), sf["book"]["source_label"]):
            errors.append({"gate": "D8_D9_convention_body", "local_id": cid, "detail": bi})

    tips = dec.get("tips", [])
    for tip in tips:
        tid = tip.get("local_id")
        if not tid or tid in seen_ids:
            errors.append({"gate": "identity", "detail": f"missing_or_duplicate_tip_id:{tid}"})
            continue
        seen_ids.add(tid)
        for ti in validate_clean_title(tip.get("title", ""), "tip"):
            errors.append({"gate": "D10_tip_title", "local_id": tid, "detail": ti})
        if not tip.get("category"):
            errors.append({"gate": "D10_tip_category", "local_id": tid, "detail": "missing_category"})
        skids = tip.get("source_knowledge_ids", [])
        if not skids or any(k not in k_ids for k in skids):
            errors.append({"gate": "D10_tip_source_kp", "local_id": tid, "detail": "invalid_source_knowledge_ids"})
        for bi in validate_v2_body("tip", tip.get("body", ""), sf["book"]["source_label"]):
            errors.append({"gate": "D8_D9_tip_body", "local_id": tid, "detail": bi})

    # Assign canonical book-local LQ / LA-<2digit> IDs deterministically in source order
    sorted_atoms = sorted(normalized_atoms, key=lambda a: (a["source_range"][0], a["source_range"][1], a["local_id"]))
    q_seq = 0
    q_code_map: dict[str, str] = {}
    a_seq_per_q: dict[str, int] = {}
    enriched_atoms: list[dict[str, Any]] = []
    for atom in sorted_atoms:
        item = dict(atom)
        if item["kind"] == "question":
            q_seq += 1
            item["canonical_local_id"] = f"LQ{subject_code}{q_seq:09d}"
            q_code_map[item["local_id"]] = item["canonical_local_id"]
        enriched_atoms.append(item)
    for item in enriched_atoms:
        if item["kind"] == "answer":
            q_canon = q_code_map.get(item["question_local_id"], "")
            a_seq_per_q[q_canon] = a_seq_per_q.get(q_canon, 0) + 1
            num = a_seq_per_q[q_canon]
            item["canonical_local_id"] = f"LA{q_canon[2:]}-{num:02d}" if q_canon.startswith("LQ") else item["local_id"]
            item["question_canonical_id"] = q_canon
        elif item["kind"] != "question":
            item["canonical_local_id"] = item["local_id"]

    alias_to_canon = {a["local_id"]: a["canonical_local_id"] for a in enriched_atoms}
    for c in conventions:
        alias_to_canon[c["local_id"]] = c["local_id"]
    for t in tips:
        alias_to_canon[t["local_id"]] = t["local_id"]

    exercise_layouts = validate_exercise_layouts(
        dec.get("exercise_layouts"), enriched_atoms, alias_to_canon, sf, lines, errors, excluded_set
    )

    # Validate optional LLM-authored lesson_layouts
    normalized_layouts = _validate_lesson_layouts(
        dec.get("lesson_layouts"),
        enriched_atoms,
        tips,
        alias_to_canon,
        errors,
        exposition_views=teaching["views"],
        continuity_groups=dec.get("continuity_groups", []),
        replaced_knowledge_ids=teaching["approved_knowledge_ids"],
        consumed_tips=teaching["tip_consumptions"],
    )

    if sf["book"].get("layout_contract") == "hierarchical-v1":
        from teaching_hierarchy import validate_teaching_hierarchy
        validate_teaching_hierarchy(normalized_layouts, enriched_atoms, errors)
        for scope in sf["scopes"]:
            if scope.get("scope_role") == "lesson" and scope.get("lesson_key") not in normalized_layouts:
                errors.append({"gate": "teaching_hierarchy", "local_id": scope.get("lesson_key"), "detail": "missing_explicit_lesson_layout"})

    # Audit pedagogical transition signals (questions inside knowledge prose that may be motivating prompts!)
    disposed_transitions = {
        str(d.get("signal_id", "")): str(d.get("reason", ""))
        for d in (dec.get("transition_dispositions") or [])
        if d.get("signal_id") and d.get("reason")
    }
    unaccounted_transitions: list[dict[str, Any]] = []
    for sc in sf["scopes"]:
        if sc.get("presentation") == "whole-source" or sc.get("scope_role") in {"section-exercise-set", "chapter-exercise-set"}:
            continue
        sc_sigs = scan_lines_for_signals(lines, sc["range"][0], sc["range"][1], skip_lines=excluded_set)
        for sig in sc_sigs["pedagogical_transition_signals"]:
            ln = sig["line_range"][0]
            owner_kind = covered_kind_by_line.get(ln)
            owner_id = covered_by_primary.get(ln)
            if owner_kind in {"problem", "question"}:
                continue
            if owner_kind == "knowledge":
                prev_ln = _prev_nonempty_line(ln)
                if prev_ln is not None and ACTIVITY_HEADING_RAW_RE.match(lines[prev_ln - 1]):
                    errors.append(
                        {
                            "gate": "D5_activity_transition_dismissed_in_knowledge",
                            "local_id": owner_id,
                            "detail": f"{sig['signal_id']}_under_activity_heading_line_{prev_ln}",
                        }
                    )
                    continue
            if sig["signal_id"] in disposed_transitions:
                continue
            unaccounted_transitions.append(
                {
                    **sig,
                    "scope_key": sc.get("scope_key"),
                    "currently_inside_kind": owner_kind,
                    "currently_inside_atom": owner_id,
                }
            )
    if strict_transitions and unaccounted_transitions:
        errors.append(
            {
                "gate": "D5_unaccounted_transition_question",
                "detail": f"transition_questions_embedded_in_non_problem:{[u['signal_id'] for u in unaccounted_transitions[:10]]}",
            }
        )

    status = "passed" if not errors else "failed"
    final = seal_artifact(
        {
            "schema_version": "chunks-final/v2",
            "status": status,
            "book": sf["book"],
            "paths": sf["paths"],
            "structure_final_sha256": sha256_file(structure_final_path),
            "decisions_sha256": sha256_file(decisions_path),
            "raw_markdown_sha256": sf["raw_markdown_sha256"],
            "inline_heading_lines": sorted(inline_headings),
            "excluded_lines": sorted(excluded_set),
            "strip_heading_prefix_lines": sorted(strip_heading_lines),
            "atoms": enriched_atoms,
            "conventions": conventions,
            "tips": tips,
            "lesson_layouts": normalized_layouts,
            "continuity_groups": dec.get("continuity_groups", []),
            "exposition_views": teaching["views"],
            "tip_consumptions": teaching["tip_consumptions"],
            "exclusive_tip_coverage": {str(n): tid for n, tid in teaching["exclusive_coverage"].items()},
            "teaching_excerpt_audit": teaching["audit"],
            "exercise_layouts": exercise_layouts,
            "granularity_advisories": granularity_advisories,
            "transition_audit": {
                "unaccounted_count": len(unaccounted_transitions),
                "unaccounted_transitions": unaccounted_transitions,
            },
            "error_count": len(errors),
            "errors": errors,
        }
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / "chunk-final.json", final)
    if errors:
        raise ValueError(f"Chunking validation failed with {len(errors)} errors: {errors[:5]}")
    return final


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("structure_final", type=Path)
    p_prep.add_argument("--output-dir", type=Path, required=True)
    p_prep.add_argument("--max-window-lines", type=int, default=180)
    p_fin = sub.add_parser("finalize")
    p_fin.add_argument("structure_final", type=Path)
    p_fin.add_argument("decisions", type=Path)
    p_fin.add_argument("--output-dir", type=Path, required=True)
    p_fin.add_argument("--strict-transitions", action="store_true")
    args = parser.parse_args(argv)
    res = (
        prepare_chunk_jobs(args.structure_final, args.output_dir, max_window_lines=args.max_window_lines)
        if args.cmd == "prepare"
        else finalize_chunks(
            args.structure_final,
            args.decisions,
            args.output_dir,
            strict_transitions=args.strict_transitions,
        )
    )
    print(json.dumps({"status": res.get("status", "prepared"), "artifact_sha256": res["artifact_sha256"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
