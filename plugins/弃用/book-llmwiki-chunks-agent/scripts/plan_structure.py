#!/usr/bin/env python3
"""Prepare heading inventory and finalize LLM-reviewed textbook chapter/section/lesson structure."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / "mathmap"))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    atomic_write_json,
    load_json,
    normalize_source_lines,
    seal_artifact,
    sha256_file,
    verify_sealed_artifact,
)
from subject_review import prompt_context
from subject_profiles import artifact_subject
from recall_scanner import scan_lines_for_signals, scan_exercise_return_candidates

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def prepare_structure_job(profile_path: Path, output_dir: Path) -> dict[str, Any]:
    profile = load_json(profile_path)
    if not verify_sealed_artifact(profile):
        raise ValueError("chunks-profile.json seal is invalid")
    raw_md_path = Path(profile["paths"]["raw_markdown"])
    if not raw_md_path.is_file():
        raise FileNotFoundError(f"Raw markdown not ready (run convert_pdf.py first): {raw_md_path}")
    raw_text = raw_md_path.read_text(encoding="utf-8-sig")
    lines = normalize_source_lines(raw_text)
    headings = []
    for idx, line in enumerate(lines, start=1):
        m = HEADING_RE.match(line.strip())
        if m:
            headings.append({"line": idx, "level": len(m.group(1)), "text": m.group(2)})

    # Surface pedagogical transition & example signals so LLM can split multi-theme sections cleanly
    raw_signals = scan_lines_for_signals(lines, 1, len(lines))

    job = seal_artifact(
        {
            "schema_version": "chunks-structure-job/v2",
            **prompt_context(artifact_subject(profile["book"])),
            "prompt_file": str(PROMPTS_DIR / "01_structure_tree.md"),
            "profile_sha256": sha256_file(profile_path),
            "raw_markdown": str(raw_md_path),
            "raw_markdown_sha256": sha256_file(raw_md_path),
            "line_count": len(lines),
            "headings": headings,
            "transition_signals_preview": raw_signals["pedagogical_transition_signals"][:120],
            "example_boundary_preview": raw_signals["example_boundary_signals"][:120],
            "exercise_return_candidates": scan_exercise_return_candidates(lines),
            "instructions": (
                "Follow prompts/01_structure_tree.md (PageIndex hierarchical modeling). "
                "Inspect printed TOC, headings, and pedagogical transition signals. "
                "Split multi-theme sections into focused lessons (or plan nested sub-topic layouts in Pass 2). "
                "Review every return to instruction after a practice block, even without a new heading or introduction. "
                "A lesson spanning such a candidate needs an explicit lesson_boundary_reviews judgment. "
                "Produce structure-review.json with review_method='llm'."
            ),
        }
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / "structure-job.json", job)
    return job


def _validate_range(rng: Any, total_lines: int, label: str) -> tuple[int, int]:
    if not isinstance(rng, list) or len(rng) != 2 or not all(isinstance(x, int) for x in rng):
        raise ValueError(f"Invalid line range for {label}: {rng}")
    s, e = rng
    if not (1 <= s <= e <= total_lines):
        raise ValueError(f"Out-of-bounds line range for {label}: [{s}, {e}] / {total_lines}")
    return s, e



def _validate_lesson_boundary_reviews(
    lines: list[str], scopes: list[dict[str, Any]], review: dict[str, Any]
) -> list[dict[str, Any]]:
    """Require an LLM judgment when one declared lesson spans a practice return.

    This validates declared evidence, not mathematical sameness. A source may
    legitimately return to the same objective; the scanner never splits it.
    """
    candidates = scan_exercise_return_candidates(lines)
    verdicts = review.get("lesson_boundary_reviews", [])
    if not isinstance(verdicts, list):
        raise ValueError("lesson_boundary_reviews must be a list")
    by_signal = {}
    known = {signal["signal_id"] for signal in candidates}
    for verdict in verdicts:
        if not isinstance(verdict, dict):
            raise ValueError("Invalid lesson_boundary_reviews entry")
        signal_id = verdict.get("signal_id")
        if signal_id not in known or signal_id in by_signal:
            raise ValueError(f"Unknown or duplicate lesson-boundary signal: {signal_id}")
        by_signal[signal_id] = verdict
    for signal in candidates:
        lo, hi = signal["line_range"]
        spanning = [scope for scope in scopes if scope["scope_role"] == "lesson"
                    and scope["range"][0] <= lo < hi <= scope["range"][1]]
        if not spanning:
            continue  # Separate source scopes already preserve this boundary.
        verdict = by_signal.get(signal["signal_id"], {})
        lesson_key = spanning[0]["lesson_key"]
        if (verdict.get("decision") != "same_learning_objective"
                or verdict.get("lesson_key") != lesson_key
                or not isinstance(verdict.get("learning_objective"), str)
                or not verdict["learning_objective"].strip()
                or not isinstance(verdict.get("rationale"), str)
                or not verdict["rationale"].strip()):
            raise ValueError(
                f"lesson_boundary_review_required: {signal['signal_id']} in {lesson_key}; "
                "split distinct objectives into lessons or explicitly justify the same learning objective"
            )
    return candidates


def finalize_structure(profile_path: Path, review_path: Path, output_dir: Path) -> dict[str, Any]:
    profile = load_json(profile_path)
    review = load_json(review_path)
    raw_md_path = Path(profile["paths"]["raw_markdown"])
    raw_sha = sha256_file(raw_md_path)
    profile_sha = sha256_file(profile_path)
    lines = normalize_source_lines(raw_md_path.read_text(encoding="utf-8-sig"))
    total_lines = len(lines)

    if review.get("review_method") != "llm":
        raise ValueError("structure-review.json must declare review_method: 'llm'")
    if review.get("profile_sha256") != profile_sha:
        raise ValueError("structure-review.json profile_sha256 mismatch")
    if review.get("raw_markdown_sha256") != raw_sha:
        raise ValueError("structure-review.json raw_markdown_sha256 mismatch")

    chapters = review.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("structure-review.json must contain at least one chapter")

    seen_keys: set[str] = set()
    heading_lines: set[int] = set()
    scopes: list[dict[str, Any]] = []

    def _register_key(key: str) -> None:
        if not isinstance(key, str) or not key.strip() or key in seen_keys:
            raise ValueError(f"Missing or duplicate structural key: {key}")
        seen_keys.add(key)

    def _register_headings(hlist: Any, label: str) -> list[int]:
        if hlist is None:
            return []
        if not isinstance(hlist, list) or not all(isinstance(x, int) and 1 <= x <= total_lines for x in hlist):
            raise ValueError(f"Invalid heading_lines for {label}: {hlist}")
        for ln in hlist:
            if ln in heading_lines:
                raise ValueError(f"Duplicate heading line ownership: {ln}")
            heading_lines.add(ln)
        return hlist

    excluded_lines: set[int] = set()
    for exc in review.get("excluded_ranges", []):
        s, e = _validate_range([exc.get("start"), exc.get("end")], total_lines, "excluded_range")
        if not exc.get("reason"):
            raise ValueError("excluded_range requires concrete reason")
        for ln in range(s, e + 1):
            excluded_lines.add(ln)

    for ch in chapters:
        _register_key(ch["key"])
        _register_headings(ch.get("heading_lines", []), ch["key"])
        if ch.get("chapter_intro_range"):
            s, e = _validate_range(ch["chapter_intro_range"], total_lines, f"{ch['key']}:intro")
            scopes.append(
                {
                    "scope_key": ch["key"],
                    "scope_role": "chapter-intro",
                    "chapter_key": ch["key"],
                    "chapter_title": ch["title"],
                    "range": [s, e],
                }
            )
        for sec in ch.get("sections", []):
            _register_key(sec["key"])
            _register_headings(sec.get("heading_lines", []), sec["key"])
            if sec.get("section_intro_range"):
                s, e = _validate_range(sec["section_intro_range"], total_lines, f"{sec['key']}:intro")
                scopes.append(
                    {
                        "scope_key": sec["key"],
                        "scope_role": "section-intro",
                        "chapter_key": ch["key"],
                        "chapter_title": ch["title"],
                        "section_key": sec["key"],
                        "section_title": sec["title"],
                        "range": [s, e],
                    }
                )
            for lesson in sec.get("lessons", []):
                _register_key(lesson["key"])
                _register_headings(lesson.get("heading_lines", []), lesson["key"])
                s, e = _validate_range(lesson["content_range"], total_lines, lesson["key"])
                scopes.append(
                    {
                        "scope_key": sec["key"],
                        "lesson_key": lesson["key"],
                        "scope_role": "lesson",
                        "chapter_key": ch["key"],
                        "chapter_title": ch["title"],
                        "section_key": sec["key"],
                        "section_title": sec["title"],
                        "title": lesson["title"],
                        "range": [s, e],
                    }
                )
            for ex in sec.get("section_exercise_sets", []):
                _register_key(ex["key"])
                _register_headings(ex.get("heading_lines", []), ex["key"])
                s, e = _validate_range(ex["content_range"], total_lines, ex["key"])
                scopes.append(
                    {
                        "scope_key": ex["key"],
                        "scope_role": "section-exercise-set",
                        "chapter_key": ch["key"],
                        "chapter_title": ch["title"],
                        "section_key": sec["key"],
                        "section_title": sec["title"],
                        "title": ex["title"],
                        "range": [s, e],
                    }
                )
        for ext in ch.get("extension_units", []):
            _register_key(ext["key"])
            _register_headings(ext.get("heading_lines", []), ext["key"])
            if ext.get("presentation") == "whole-source" and any(n in excluded_lines for n in range(ext["content_range"][0], ext["content_range"][1] + 1)):
                raise ValueError("Whole-source reading cannot exclude its own content")
            s, e = _validate_range(ext["content_range"], total_lines, ext["key"])
            scopes.append(
                {
                    "scope_key": ext["key"],
                    "lesson_key": ext["key"],
                    "scope_role": "extension-unit",
                    "presentation": ext.get("presentation", "atom-embeds"),
                    "chapter_key": ch["key"],
                    "chapter_title": ch["title"],
                    "title": ext["title"],
                    "range": [s, e],
                }
            )
        for cex in ch.get("chapter_exercise_sets", []):
            _register_key(cex["key"])
            _register_headings(cex.get("heading_lines", []), cex["key"])
            s, e = _validate_range(cex["content_range"], total_lines, cex["key"])
            scopes.append(
                {
                    "scope_key": cex["key"],
                    "scope_role": "chapter-exercise-set",
                    "chapter_key": ch["key"],
                    "chapter_title": ch["title"],
                    "title": cex["title"],
                    "range": [s, e],
                }
            )

    # Check scope intervals are non-overlapping
    sorted_scopes = sorted(scopes, key=lambda x: (x["range"][0], x["range"][1]))
    for prev, curr in zip(sorted_scopes, sorted_scopes[1:]):
        if prev["range"][1] >= curr["range"][0]:
            raise ValueError(
                f"Overlapping structural ranges: {prev['scope_key']} {prev['range']} vs {curr['scope_key']} {curr['range']}"
            )

    # Verify all nonblank lines are accounted for by scopes, headings, or excluded_ranges
    covered = set(heading_lines) | set(excluded_lines)
    for sc in sorted_scopes:
        covered.update(range(sc["range"][0], sc["range"][1] + 1))
    uncovered = [
        idx for idx, line in enumerate(lines, start=1) if line.strip() and idx not in covered
    ]
    if uncovered:
        raise ValueError(f"Structure review leaves nonblank source lines uncovered: {uncovered[:15]}")

    exercise_returns = _validate_lesson_boundary_reviews(lines, sorted_scopes, review)

    final = seal_artifact(
        {
            "schema_version": "chunks-structure-final/v1",
            "status": "passed",
            "book": profile["book"],
            "source": profile["source"],
            "paths": profile["paths"],
            "profile_sha256": profile_sha,
            "raw_markdown_sha256": raw_sha,
            "review_sha256": sha256_file(review_path),
            "line_count": total_lines,
            "heading_lines": sorted(heading_lines),
            "excluded_ranges": review.get("excluded_ranges", []),
            "chapters": chapters,
            "scopes": sorted_scopes,
            "formula_summaries": review.get("formula_summaries", []),
            "problem_taxonomies": review.get("problem_taxonomies", []),
            "exercise_return_candidates": exercise_returns,
            "lesson_boundary_reviews": review.get("lesson_boundary_reviews", []),
        }
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / "structure-final.json", final)
    return final


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("profile", type=Path)
    p_prep.add_argument("--output-dir", type=Path, required=True)
    p_fin = sub.add_parser("finalize")
    p_fin.add_argument("profile", type=Path)
    p_fin.add_argument("review", type=Path)
    p_fin.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    res = (
        prepare_structure_job(args.profile, args.output_dir)
        if args.cmd == "prepare"
        else finalize_structure(args.profile, args.review, args.output_dir)
    )
    print(json.dumps({"status": res.get("status", "prepared"), "artifact_sha256": res["artifact_sha256"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
