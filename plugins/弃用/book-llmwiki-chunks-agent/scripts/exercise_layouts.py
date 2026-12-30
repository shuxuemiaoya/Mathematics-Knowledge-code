"""Validate and render LLM-reviewed source exercise grouping without changing Q bodies."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from chunks_core import rel_md_link


def validate_exercise_layouts(layouts, atoms, aliases, structure, lines, errors, excluded_lines=()):
    if layouts is None:
        return {}
    if not isinstance(layouts, dict):
        errors.append({"gate": "exercise_layouts", "detail": "layouts_must_be_dict"})
        return {}
    pages = {}
    for chapter in structure["chapters"]:
        for section in chapter.get("sections", []):
            for ex in section.get("section_exercise_sets", []):
                pages[ex["key"]] = (ex, [a for a in atoms if a["kind"] == "question" and a.get("scope_key") == ex["key"]])
            for lesson in section.get("lessons", []):
                key = lesson["key"] + ":practice"
                pages[key] = (lesson, [a for a in atoms if a["kind"] == "question" and a.get("lesson_key") == lesson["key"] and a.get("question_role") == "lesson-practice"])
        for ex in chapter.get("chapter_exercise_sets", []):
            pages[ex["key"]] = (ex, [a for a in atoms if a["kind"] == "question" and a.get("scope_key") == ex["key"]])
    result = {}
    for key, blocks in layouts.items():
        def error(detail):
            errors.append({"gate": "exercise_layouts", "local_id": key, "detail": detail})
        if key not in pages:
            error("unknown_exercise_page")
            continue
        page, questions = pages[key]
        if not isinstance(blocks, list) or not blocks:
            error("empty_or_invalid_blocks")
            continue
        expected = sorted(questions, key=lambda a: (a["source_range"][0], a["source_range"][1]))
        by_id = {a["canonical_local_id"]: a for a in expected}
        expected_ids = [a["canonical_local_id"] for a in expected]
        bounds = page.get("content_range")
        actual_ids, normalized = [], []
        heading_lines = []
        excluded = set(excluded_lines)
        for block in blocks:
            if not isinstance(block, dict):
                error("block_must_be_dict")
                continue
            if block.get("type") == "embed":
                lid = aliases.get(block.get("local_id"), block.get("local_id"))
                if lid not in by_id:
                    error("foreign_or_unknown_question:" + str(lid))
                    continue
                actual_ids.append(lid)
                normalized.append({"type": "embed", "local_id": lid})
            elif block.get("type") == "heading":
                ln, level, title = block.get("source_line"), block.get("level"), block.get("text")
                if (type(ln) is not int or not 1 <= ln <= len(lines)
                        or level not in (2, 3, 4) or not isinstance(title, str) or not title.strip()):
                    error("invalid_source_heading")
                    continue
                original = re.sub(r"^#{1,6}\s+", "", lines[ln - 1]).strip()
                if original != title.strip():
                    error("heading_does_not_match_frozen_source:" + str(ln))
                if bounds and not bounds[0] <= ln <= bounds[1]:
                    error("heading_outside_exercise_page:" + str(ln))
                if (ln not in excluded and not re.match(r"^#{1,6}\s+", lines[ln - 1])
                        and any(any(a <= ln <= b for a, b in q.get("source_ranges", [q["source_range"]])) for q in expected)):
                    error("heading_overlaps_question:" + str(ln))
                heading_lines.append(ln)
                normalized.append({"type": "heading", "level": level, "text": title.strip(), "source_line": ln})
            else:
                error("unsupported_block_type:" + str(block.get("type")))
        if Counter(actual_ids) != Counter(expected_ids):
            error("question_coverage_must_be_exactly_once")
        if actual_ids != expected_ids or heading_lines != sorted(heading_lines):
            error("layout_changes_original_source_order")
        # A question may own a figure printed before its group label, or carry
        # disjoint figure ranges. Validate the LLM group placement against each
        # question's source envelope without treating image order as a semantic
        # group decision. Excluded headings never become part of the Q body.
        for i, block in enumerate(normalized):
            if block["type"] != "heading":
                continue
            previous = [b["local_id"] for b in normalized[:i] if b["type"] == "embed"]
            following = [b["local_id"] for b in normalized[i+1:] if b["type"] == "embed"]
            ln = block["source_line"]
            if previous and ln < min(a for a, b in by_id[previous[-1]].get("source_ranges", [by_id[previous[-1]]["source_range"]])):
                error("heading_moved_before_previous_question")
            if following and ln > max(b for a, b in by_id[following[0]].get("source_ranges", [by_id[following[0]]["source_range"]])):
                error("heading_moved_after_following_question")
        result[key] = normalized
    return result


def render_exercise_body(page_rel, question_ids, paths, layout=None):
    if not layout:
        return "\n\n".join(rel_md_link(page_rel, paths[qid], "", embed=True) for qid in question_ids)
    blocks = []
    for block in layout:
        if block["type"] == "heading":
            blocks.append("#" * block["level"] + " " + block["text"])
        else:
            blocks.append(rel_md_link(page_rel, paths[block["local_id"]], "", embed=True))
    return "\n\n".join(blocks)
