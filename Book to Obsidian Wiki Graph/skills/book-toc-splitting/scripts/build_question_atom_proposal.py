#!/usr/bin/env python3
"""Propose one source-preserving note range per printed top-level exercise question.

The proposal is bound to the current PDF-derived Markdown and is never an
approval to publish. OCR content and page boundaries still require PDF review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


GROUP_RE = re.compile(r"^#{4,6}\s+(?:复习巩固|综合运用|拓广探索)\s*$")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def question_ranges(item: dict, lines: list[str]) -> list[dict]:
    starts = item["numbered_lines"]
    if not item.get("number_sequence_passed") or len(starts) != item["question_count"]:
        raise ValueError(f"Question numbering has not passed: {item['title']}")
    result = []
    for index, question in enumerate(starts):
        start = question["line"]
        following = starts[index + 1]["line"] if index + 1 < len(starts) else item["end_line"] + 1
        intervening_groups = [line for line in range(start + 1, following)
                              if GROUP_RE.match(lines[line - 1])]
        end = min(intervening_groups + [following]) - 1
        if not item["start_line"] <= start <= end <= item["end_line"]:
            raise ValueError(f"Invalid question range: {item['title']} Q{question['number']}")
        result.append({"number": question["number"], "start_line": start,
                       "end_line": end, "first_line": lines[start - 1][:180]})
    return result


def build(markdown: Path, split_path: Path, audit_path: Path) -> dict:
    split = json.loads(split_path.read_text(encoding="utf-8"))
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    digest = sha(markdown)
    if split.get("input_markdown_sha256") != digest or audit.get("formatted_markdown_sha256") != digest:
        raise ValueError("PDF-derived Markdown identity mismatch")
    if audit.get("status") != "number_sequence_passed":
        raise ValueError("Exercise numbering audit has not passed")
    lines = markdown.read_text(encoding="utf-8-sig").splitlines()
    index = {(node["start_line"], node["end_line"]): node for node in split["nodes"]
             if node.get("category") == "exercise" and node.get("node_type") in {"organizer", "review-required"}}
    blocks = []
    matched_reviewed = 0
    for item in audit["items"]:
        key = (item["start_line"], item["end_line"])
        parent = index.get(key)
        if parent is None:
            raise ValueError(f"No current split container for {item['title']}: {key}")
        proposed = question_ranges(item, lines)
        existing = sorted((node for node in split["nodes"]
                           if node.get("parent_key") == parent["key"]
                           and node.get("node_type") == "section-exercise-question"),
                          key=lambda node: node["start_line"])
        if existing:
            old_ranges = [(node["start_line"], node["end_line"]) for node in existing]
            new_ranges = [(node["start_line"], node["end_line"]) for node in proposed]
            if old_ranges != new_ranges:
                raise ValueError(f"Regression against PDF-reviewed atoms: {item['title']}")
            matched_reviewed += len(existing)
        blocks.append({"title": item["title"], "parent_node_key": parent["key"],
                       "source_lines": list(key), "reviewed_atoms_matched": len(existing),
                       "questions": proposed})
    count = sum(len(block["questions"]) for block in blocks)
    if len(blocks) != audit["blocks"] or count != audit["question_total"]:
        raise ValueError("Exercise block or question count changed")
    return {"schema_version": 1, "status": "pdf_review_required", "source_sha256": split["source_sha256"],
            "input_markdown_sha256": digest, "split_manifest_sha256": sha(split_path),
            "numbering_audit_sha256": sha(audit_path), "exercise_blocks": len(blocks),
            "question_atoms_proposed": count, "existing_pdf_reviewed_atoms_matched": matched_reviewed,
            "blocks": blocks}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--formatted-markdown", type=Path, required=True)
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--numbering-audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build(args.formatted_markdown, args.split_manifest, args.numbering_audit)
    temp = args.output.with_suffix(args.output.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(args.output)
    print(json.dumps({key: payload[key] for key in
                      ("exercise_blocks", "question_atoms_proposed", "existing_pdf_reviewed_atoms_matched")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
