#!/usr/bin/env python3
"""Format raw textbook Markdown from a reviewed TOC plan and emit draft-book-graph.json."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from materialize_book import safe_filename
from semantic_atomization import ATOM_CATEGORY_NAMES, atomic_json, parse_range
from validate_book_graph import load_json, sha256_file


ATX_HEADING_RE = re.compile(r"^(\s{0,3})(#{1,6})(\s+.*)?$")
WHITESPACE_RE = re.compile(r"\s+")


def _nonws_counter(lines: list[str]) -> Counter[str]:
    return Counter(WHITESPACE_RE.sub("", "\n".join(lines)))


def _apply_layout_repairs(
    raw_lines: list[str],
    toc_plan: dict[str, Any],
    protected_lines: set[int],
) -> tuple[list[tuple[int | None, str]], int, int]:
    """Apply lossless inline splits and two-column block relocations in raw coordinates."""
    raw_line_count = len(raw_lines)
    items: list[tuple[int | None, str]] = [(idx, raw_lines[idx - 1]) for idx in range(1, raw_line_count + 1)]
    baseline_chars = _nonws_counter(raw_lines)

    splits_applied = 0
    for spec in toc_plan.get("line_splits", []):
        target_line = int(spec["line"])
        if target_line < 1 or target_line > raw_line_count:
            raise ValueError(f"line_splits target out of range: {target_line}")
        if target_line in protected_lines:
            raise ValueError(f"Cannot split protected TOC/dropped line {target_line}")
        marker = str(spec["before_substring"])
        if not marker:
            raise ValueError(f"line_splits[{target_line}] requires non-empty before_substring")
        insert_blank = bool(spec.get("insert_blank_line", True))

        matches = [i for i, (orig, _) in enumerate(items) if orig == target_line]
        if len(matches) != 1:
            raise ValueError(f"Expected single line entry for split at raw line {target_line}, got {len(matches)}")
        pos_in_items = matches[0]
        _, text = items[pos_in_items]
        column = spec.get("before_column")
        if column is None:
            cut = text.find(marker)
            if cut >= 0 and text.find(marker, cut + 1) != -1:
                raise ValueError(f"Ambiguous line_splits marker at raw line {target_line}; give before_column")
        elif isinstance(column, int) and not isinstance(column, bool):
            cut = column - 1
        else:
            raise ValueError(f"before_column must be a 1-based character position at raw line {target_line}")
        if cut <= 0 or not text.startswith(marker, cut):
            raise ValueError(f"before_substring {marker!r} not found cleanly inside raw line {target_line}")
        left = text[:cut].rstrip()
        right = text[cut:].lstrip()
        if not left or not right:
            raise ValueError(f"line_splits[{target_line}] produced empty half")
        replacement: list[tuple[int | None, str]] = [(target_line, left)]
        if insert_blank:
            replacement.append((None, ""))
        replacement.append((target_line, right))
        items[pos_in_items : pos_in_items + 1] = replacement
        splits_applied += 1

    relocations_applied = 0
    for op in toc_plan.get("relocate_ranges", []):
        s_line, e_line = parse_range([op["start_line"], op["end_line"]], "relocate_ranges", raw_line_count)
        after_line = int(op["after_line"])
        if after_line < 1 or after_line > raw_line_count:
            raise ValueError(f"relocate_ranges after_line out of range: {after_line}")
        if s_line <= after_line <= e_line:
            raise ValueError(f"relocate_ranges after_line {after_line} inside [{s_line}, {e_line}]")
        moving_set = set(range(s_line, e_line + 1))
        overlap_protected = sorted(moving_set & protected_lines)
        if overlap_protected:
            raise ValueError(f"Cannot relocate protected TOC/dropped lines: {overlap_protected}")

        indices = [i for i, (orig, _) in enumerate(items) if orig in moving_set]
        if not indices or indices != list(range(indices[0], indices[-1] + 1)):
            raise ValueError(f"relocate_ranges [{s_line}, {e_line}] must form a contiguous slice")
        lo, hi = indices[0], indices[-1]
        moving_items = items[lo : hi + 1]
        while moving_items and not moving_items[0][1].strip():
            moving_items.pop(0)
        while moving_items and not moving_items[-1][1].strip():
            moving_items.pop()
        if not moving_items:
            continue
        remaining = items[:lo] + items[hi + 1 :]
        # Collapse extra blank lines left behind at removal seam
        if 0 < lo < len(remaining) and not remaining[lo - 1][1].strip() and not remaining[lo][1].strip():
            remaining.pop(lo)

        after_indices = [i for i, (orig, _) in enumerate(remaining) if orig == after_line]
        if not after_indices:
            raise ValueError(f"relocate_ranges target after_line {after_line} missing after slice removal")
        ins_at = after_indices[-1] + 1
        insert_chunk: list[tuple[int | None, str]] = []
        if ins_at > 0 and remaining[ins_at - 1][1].strip():
            insert_chunk.append((None, ""))
        insert_chunk.extend(moving_items)
        if ins_at < len(remaining) and remaining[ins_at][1].strip():
            insert_chunk.append((None, ""))
        items = remaining[:ins_at] + insert_chunk + remaining[ins_at:]
        relocations_applied += 1

    if _nonws_counter([text for _, text in items]) != baseline_chars:
        raise ValueError("Layout repair invariant failed: non-whitespace character multiset changed")
    return items, splits_applied, relocations_applied


def _subtract_exclusions(
    start: int,
    end: int,
    excluded: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Split [start, end] around sorted excluded intervals, returning kept spans."""
    if start > end:
        return []
    spans = [(start, end)]
    for ex_start, ex_end in excluded:
        next_spans: list[tuple[int, int]] = []
        for cur_start, cur_end in spans:
            if ex_end < cur_start or ex_start > cur_end:
                next_spans.append((cur_start, cur_end))
                continue
            if cur_start < ex_start:
                next_spans.append((cur_start, ex_start - 1))
            if ex_end < cur_end:
                next_spans.append((ex_end + 1, cur_end))
        spans = next_spans
    return spans


def _map_raw_range(
    raw_start: int,
    raw_end: int,
    raw_to_fmt: dict[int, int],
    fmt_line_count: int,
) -> tuple[int, int] | None:
    """Map a 1-based raw line span into formatted Markdown coordinates."""
    mapped = [raw_to_fmt[line] for line in range(raw_start, raw_end + 1) if line in raw_to_fmt]
    if not mapped:
        return None
    return max(1, min(mapped)), min(fmt_line_count, max(mapped))


def _draft_atom_category(entry_category: str) -> str:
    if entry_category in ATOM_CATEGORY_NAMES:
        return entry_category
    if entry_category in {"reading", "introduction", "preface"}:
        return "scenario"
    return "knowledge"


def build_from_toc(
    profile_path: Path,
    raw_markdown_path: Path,
    toc_plan_path: Path,
    output_markdown_path: Path,
    output_report_path: Path,
    output_draft_path: Path,
    overwrite: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply ``toc-plan.json`` to ``book.raw.md`` and produce draft manifest artifacts."""
    profile_resolved = profile_path.expanduser().resolve()
    raw_resolved = raw_markdown_path.expanduser().resolve()
    toc_resolved = toc_plan_path.expanduser().resolve()
    outputs = {path.expanduser().resolve() for path in (output_markdown_path, output_report_path, output_draft_path)}
    if len(outputs) != 3 or outputs.intersection({raw_resolved, toc_resolved, profile_resolved}):
        raise ValueError("TOC outputs must be distinct from one another and from frozen inputs")
    if not overwrite and (existing := sorted(path for path in outputs if path.exists())):
        raise FileExistsError(f"TOC outputs already exist: {existing}")

    profile = load_json(profile_resolved)
    toc_plan = load_json(toc_resolved)
    raw_lines = raw_resolved.read_text(encoding="utf-8-sig").splitlines()
    raw_line_count = len(raw_lines)

    drop_lines: set[int] = set()
    for num in toc_plan.get("drop_lines", []):
        line_no = int(num)
        if 1 <= line_no <= raw_line_count:
            drop_lines.add(line_no)

    entries = list(toc_plan.get("entries", []))
    if not entries:
        raise ValueError("toc-plan.json has no entries")

    match_by_start: dict[int, dict[str, Any]] = {}
    matched_span_lines: set[int] = set()
    insert_before: dict[int, list[dict[str, Any]]] = {}

    for entry in entries:
        level = int(entry.get("level", 1))
        if level < 1 or level > 6:
            raise ValueError(f"TOC entry level must be 1..6: {entry.get('key')}")
        if "match" in entry and entry["match"] is not None:
            s_line, e_line = parse_range(
                [entry["match"]["start_line"], entry["match"]["end_line"]],
                f"toc entry {entry.get('key')}.match",
                raw_line_count,
            )
            for line_no in range(s_line, e_line + 1):
                if line_no in matched_span_lines or line_no in drop_lines:
                    raise ValueError(f"Overlapping or dropped TOC match at raw line {line_no}")
                matched_span_lines.add(line_no)
            match_by_start[s_line] = entry
        elif "insert_before_line" in entry:
            target = int(entry["insert_before_line"])
            if target < 1 or target > raw_line_count + 1:
                raise ValueError(f"Invalid insert_before_line {target} for {entry.get('key')}")
            insert_before.setdefault(target, []).append(entry)
        else:
            raise ValueError(f"TOC entry requires match or insert_before_line: {entry.get('key')}")

    protected_lines = set(drop_lines) | set(matched_span_lines) | {k for k in insert_before if k <= raw_line_count}
    repaired_items, splits_applied, relocations_applied = _apply_layout_repairs(
        raw_lines=raw_lines,
        toc_plan=toc_plan,
        protected_lines=protected_lines,
    )

    fmt_lines: list[str] = []
    raw_to_fmt: dict[int, int] = {}
    entry_fmt_line: dict[str, int] = {}
    report_matched: list[dict[str, Any]] = []
    demoted_count = 0
    composite_count = 0
    inserted_count = 0

    item_pos = 0
    item_count = len(repaired_items)
    while item_pos < item_count:
        orig_line, line = repaired_items[item_pos]
        if orig_line is None:
            fmt_lines.append(line)
            item_pos += 1
            continue

        for ins_entry in insert_before.get(orig_line, []):
            lvl = int(ins_entry["level"])
            heading_line = f"{'#' * lvl} {str(ins_entry['title']).strip()}"
            fmt_lines.append(heading_line)
            fmt_no = len(fmt_lines)
            entry_fmt_line[str(ins_entry["key"])] = fmt_no
            fmt_lines.append("")
            inserted_count += 1
            report_matched.append({
                "key": str(ins_entry["key"]),
                "title": str(ins_entry["title"]).strip(),
                "line": fmt_no,
                "inserted": True,
                "new_level": lvl,
            })

        if orig_line in match_by_start:
            entry = match_by_start[orig_line]
            s_line = int(entry["match"]["start_line"])
            e_line = int(entry["match"]["end_line"])
            lvl = int(entry["level"])
            title = str(entry["title"]).strip()
            old_match = ATX_HEADING_RE.match(raw_lines[s_line - 1])
            old_level = len(old_match.group(2)) if old_match else 0
            fmt_lines.append(f"{'#' * lvl} {title}")
            fmt_no = len(fmt_lines)
            entry_fmt_line[str(entry["key"])] = fmt_no
            for line_no in range(s_line, e_line + 1):
                raw_to_fmt[line_no] = fmt_no
            is_composite = e_line > s_line
            if is_composite:
                composite_count += 1
            report_matched.append({
                "key": str(entry["key"]),
                "title": title,
                "line": fmt_no,
                "source_lines": [s_line, e_line],
                "old_level": old_level,
                "new_level": lvl,
                "composite": is_composite,
            })
            while item_pos < item_count and repaired_items[item_pos][0] in range(s_line, e_line + 1):
                item_pos += 1
            continue

        if orig_line in drop_lines:
            item_pos += 1
            continue

        m = ATX_HEADING_RE.match(line)
        if m and len(m.group(2)) <= 3:
            rest = (m.group(3) or "").strip()
            line = f"#### {rest}" if rest else "####"
            demoted_count += 1
        fmt_lines.append(line)
        raw_to_fmt[orig_line] = len(fmt_lines)
        item_pos += 1

    # trailing insertions at EOF + 1 if any
    for ins_entry in insert_before.get(raw_line_count + 1, []):
        lvl = int(ins_entry["level"])
        fmt_lines.append(f"{'#' * lvl} {str(ins_entry['title']).strip()}")
        fmt_no = len(fmt_lines)
        entry_fmt_line[str(ins_entry["key"])] = fmt_no
        inserted_count += 1

    out_md_resolved = output_markdown_path.expanduser().resolve()
    if out_md_resolved.exists() and not overwrite:
        raise FileExistsError(f"Output markdown already exists: {out_md_resolved}")
    out_md_resolved.parent.mkdir(parents=True, exist_ok=True)
    out_md_resolved.write_text("\n".join(fmt_lines) + "\n", encoding="utf-8")
    fmt_sha256 = sha256_file(out_md_resolved)
    fmt_line_count = len(fmt_lines)

    # Map excluded ranges to formatted coordinates
    mapped_exclusions: list[dict[str, Any]] = []
    excluded_tuples: list[tuple[int, int]] = []
    for item in toc_plan.get("excluded_ranges", []):
        r_start, r_end = parse_range([item["start"], item["end"]], "excluded_ranges", raw_line_count)
        mapped = _map_raw_range(r_start, r_end, raw_to_fmt, fmt_line_count)
        if mapped is None:
            continue
        m_start, m_end = mapped
        mapped_exclusions.append({"start": m_start, "end": m_end, "reason": str(item.get("reason", ""))})
        excluded_tuples.append((m_start, m_end))
    excluded_tuples.sort()

    book_meta = dict(profile.get("book", {}))
    book_title = str(toc_plan.get("book_title") or book_meta.get("title") or "教材").strip()
    source_sha256 = str(profile.get("source", {}).get("sha256") or toc_plan.get("source_sha256") or "")

    nodes: list[dict[str, Any]] = []
    root_node: dict[str, Any] = {
        "key": "book-root",
        "title": book_title,
        "layer": "organizer",
        "parent_key": None,
        "organizer_level": 1,
        "filename": f"组织层/{safe_filename(book_title, 'book-root')}.md",
        "heading_ranges": [],
        "children": [],
    }
    nodes.append(root_node)
    draft_counter = 0

    def next_draft(parent_key: str, title: str, category: str, span: tuple[int, int]) -> dict[str, Any]:
        nonlocal draft_counter
        draft_counter += 1
        key = f"draft-{draft_counter:05d}"
        return {
            "key": key,
            "title": title,
            "layer": "atom",
            "parent_key": parent_key,
            "category": category,
            "filename": f"_draft/atoms/{key}.md",
            "source_range": [span[0], span[1]],
        }

    # Optional front matter runs directly under book-root (e.g., 致同学)
    for fm in toc_plan.get("front_matter_runs", []):
        r_start, r_end = parse_range([fm["start_line"], fm["end_line"]], "front_matter_runs", raw_line_count)
        mapped = _map_raw_range(r_start, r_end, raw_to_fmt, fmt_line_count)
        if mapped is None:
            continue
        for span in _subtract_exclusions(mapped[0], mapped[1], excluded_tuples):
            if any(fmt_lines[i - 1].strip() for i in range(span[0], span[1] + 1)):
                atom = next_draft(
                    "book-root",
                    str(fm.get("title") or "本册导引").strip(),
                    _draft_atom_category(str(fm.get("category", "scenario"))),
                    span,
                )
                root_node["children"].append(atom["key"])
                nodes.append(atom)

    # Order TOC entries by formatted heading line and construct hierarchical organizers
    ordered_entries = sorted(entries, key=lambda item: entry_fmt_line[str(item["key"])])
    stack: list[tuple[int, dict[str, Any], PurePosixPath]] = [
        (0, root_node, PurePosixPath("组织层"))
    ]
    sibling_counts: dict[str, int] = {"book-root": 0}
    org_nodes_by_key: dict[str, dict[str, Any]] = {"book-root": root_node}

    for idx, entry in enumerate(ordered_entries):
        level = int(entry["level"])
        title = str(entry["title"]).strip()
        key = f"node-{entry['key']}"
        fmt_heading_line = entry_fmt_line[str(entry["key"])]
        next_heading_line = (
            entry_fmt_line[str(ordered_entries[idx + 1]["key"])]
            if idx + 1 < len(ordered_entries)
            else fmt_line_count + 1
        )

        while stack and stack[-1][0] >= level:
            stack.pop()
        _, parent_node, parent_dir = stack[-1]
        parent_key = str(parent_node["key"])
        sibling_counts[parent_key] = sibling_counts.get(parent_key, 0) + 1
        prefix = f"{sibling_counts[parent_key]:02d}"
        folder_name = f"{prefix} {safe_filename(title, key)}"
        org_dir = parent_dir / folder_name
        org_filename = str(org_dir / f"{safe_filename(title, key)}.md")

        org_node: dict[str, Any] = {
            "key": key,
            "title": title,
            "layer": "organizer",
            "parent_key": parent_key,
            "organizer_level": level + 1,
            "filename": org_filename,
            "heading_ranges": [[fmt_heading_line, fmt_heading_line]],
            "children": [],
        }
        parent_node["children"].append(key)
        nodes.append(org_node)
        org_nodes_by_key[key] = org_node
        stack.append((level, org_node, org_dir))

        # Assign prose between this heading and the next heading (minus exclusions)
        body_start = fmt_heading_line + 1
        body_end = next_heading_line - 1
        spans = _subtract_exclusions(body_start, body_end, excluded_tuples)
        entry_cat = str(entry.get("category", "knowledge"))
        is_chapter_like = level == 1 and idx + 1 < len(ordered_entries) and int(ordered_entries[idx + 1]["level"]) > level
        for span in spans:
            if not any(fmt_lines[i - 1].strip() for i in range(span[0], span[1] + 1)):
                continue
            if is_chapter_like:
                atom_title = str(entry.get("intro_title") or "章节导语")
                atom_cat = "scenario"
            else:
                atom_title = f"{title} · 待语义切分"
                atom_cat = _draft_atom_category(entry_cat)
            atom = next_draft(key, atom_title, atom_cat, span)
            org_node["children"].append(atom["key"])
            nodes.append(atom)

    report = {
        "schema_version": 1,
        "stage": "book-toc-formatting",
        "status": "passed",
        "profile": str(profile_resolved),
        "toc_manifest": str(toc_resolved),
        "input_markdown": str(raw_resolved),
        "input_markdown_sha256": sha256_file(raw_resolved),
        "toc_plan_sha256": sha256_file(toc_resolved),
        "candidate_markdown": str(out_md_resolved),
        "candidate_markdown_sha256": fmt_sha256,
        "toc_entries": len(entries),
        "matched_toc_headings": len(entries) - inserted_count,
        "composite_toc_headings": composite_count,
        "inserted_toc_headings": inserted_count,
        "demoted_non_toc_headings": demoted_count,
        "dropped_noise_lines": len(drop_lines),
        "line_splits_applied": splits_applied,
        "relocated_ranges_applied": relocations_applied,
        "matched": report_matched,
    }
    draft = {
        "schema_version": 1,
        "profile": str(profile_resolved),
        "source_sha256": source_sha256,
        "source_markdown": str(out_md_resolved),
        "source_markdown_sha256": fmt_sha256,
        "review": {
            "status": "review_required",
            "reviewed_entire_book": False,
            "toc_hierarchy": "passed",
            "source_coverage": "passed",
            "atom_link_free": "passed",
            "method": "Reviewed TOC plan plus heading normalization; organizer refinement and semantic atomization pending",
        },
        "excluded_ranges": mapped_exclusions,
        "nodes": nodes,
    }

    atomic_json(output_report_path.expanduser().resolve(), report, overwrite)
    atomic_json(output_draft_path.expanduser().resolve(), draft, overwrite)
    return report, draft


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path, help="Path to book-profile.json")
    parser.add_argument("raw_markdown", type=Path, help="Path to book.raw.md")
    parser.add_argument("toc_plan", type=Path, help="Path to toc-plan.json")
    parser.add_argument("--output-markdown", type=Path, required=True, help="Output book.toc-formatted.md")
    parser.add_argument("--output-report", type=Path, required=True, help="Output toc-format-report.json")
    parser.add_argument("--output-draft", type=Path, required=True, help="Output draft-book-graph.json")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    report, draft = build_from_toc(
        profile_path=args.profile,
        raw_markdown_path=args.raw_markdown,
        toc_plan_path=args.toc_plan,
        output_markdown_path=args.output_markdown,
        output_report_path=args.output_report,
        output_draft_path=args.output_draft,
        overwrite=args.overwrite,
    )
    print(f"Formatted {report['toc_entries']} TOC headings -> {draft['source_markdown']}")
    print(f"Emitted draft manifest with {len(draft['nodes'])} nodes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
