#!/usr/bin/env python3
"""Write a source-bound lesson boundary review from an explicitly reviewed plan.

The plan must list contiguous, source-ordered parts for the full lesson. This
script validates provenance and coverage; it never infers that review happened.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


ROLES = {
    "section-heading", "scenario", "knowledge", "worked-example",
    "practice", "exercise-organizer", "knowledge-subsection",
    "history", "tool", "reading", "method", "toc-inset",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("formatted_markdown", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    markdown = args.formatted_markdown.read_bytes()
    lines = markdown.decode("utf-8-sig").splitlines()
    manifest = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    profile = json.loads(Path(manifest["profile"]).read_text(encoding="utf-8"))
    source = Path(profile["source"]["path"])
    if not source.is_file() or digest(source.read_bytes()) != manifest["source_sha256"]:
        raise ValueError("Original PDF is unavailable or has changed")
    if manifest["input_markdown_sha256"] != digest(markdown):
        raise ValueError("Split manifest does not bind the current Markdown")
    if plan["source_sha256"] != manifest["source_sha256"]:
        raise ValueError("Plan does not bind the source PDF")
    node = next((n for n in manifest["nodes"] if n["key"] == plan["lesson_node_key"]), None)
    if node is None or [node["start_line"], node["end_line"]] != plan["lesson_lines"]:
        raise ValueError("Plan lesson key or range does not match split manifest")
    if plan.get("reviewed_entire_lesson") is not True:
        raise ValueError("Plan requires an explicit complete lesson review")
    parts = plan["ordered_parts"]
    if not parts or parts[0]["lines"][0] != node["start_line"] or parts[-1]["lines"][1] != node["end_line"]:
        raise ValueError("Parts do not cover the complete lesson")
    for part in parts:
        if part["role"] not in ROLES or not part.get("title") or not part.get("reason"):
            raise ValueError(f"Incomplete part: {part}")
    for left, right in zip(parts, parts[1:]):
        if left["lines"][1] + 1 != right["lines"][0]:
            raise ValueError(f"Part gap or overlap: {left['lines']} {right['lines']}")
    images = []
    for page in plan["source_pdf_pages"]:
        image = Path(page["rendered_image"])
        if not image.is_file() or digest(image.read_bytes()) != page["image_sha256"]:
            raise ValueError(f"PDF image missing or changed: {image}")
        images.append(page)
    output = {
        "schema_version": 1,
        "status": "partial_pdf_reviewed",
        "scope": plan["scope"],
        "source_sha256": manifest["source_sha256"],
        "formatted_markdown_sha256": digest(markdown),
        "split_manifest_sha256": digest(args.split_manifest.read_bytes()),
        "lesson_node_key": node["key"],
        "lesson_lines": [node["start_line"], node["end_line"]],
        "lesson_text_sha256": digest("\n".join(lines[node["start_line"] - 1:node["end_line"]]).encode()),
        "reviewed_entire_lesson": True,
        "review_plan_sha256": digest(args.plan.read_bytes()),
        "review_notes": plan.get("review_notes", []),
        "source_pdf_pages": images,
        "ordered_parts": parts,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": output["status"], "parts": len(parts), "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
