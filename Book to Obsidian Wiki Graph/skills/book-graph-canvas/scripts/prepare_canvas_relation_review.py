#!/usr/bin/env python3
"""List section-level teaching relations that need original-PDF review.

Adjacent atom pairs are navigation cues only. This script never asserts a
mathematical relation or edits the graph manifest.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from build_textbook_canvas_bundle import TextbookBundle


def relation_review_queue(
    profile: dict[str, Any], split: dict[str, Any], graph: dict[str, Any],
) -> dict[str, Any]:
    builder = TextbookBundle(profile, split, graph,
                             Path(profile["paths"]["book_root"]) / "Canvas")
    graph_edges = graph.get("edges", [])
    sections = []
    candidate_count = 0
    for root in builder.roots:
        for section in builder.sections[root["key"]]:
            if section["key"] not in builder.section_paths:
                continue
            atoms = builder.visible_atoms(section)
            if len(atoms) < 2:
                continue
            keys = {node["key"] for node in atoms}
            semantic = [
                edge for edge in graph_edges
                if (edge.get("from", "").startswith("note-") and
                    edge.get("to", "").startswith("note-") and
                    edge["from"][5:] in keys and edge["to"][5:] in keys and
                    not str(edge.get("key", "")).startswith("hierarchy-") and
                    edge.get("label") not in (None, "定义", "书序", "归属"))
            ]
            if semantic:
                continue
            candidates = []
            for left, right in zip(atoms, atoms[1:]):
                candidates.append({
                    "from": left["key"], "to": right["key"],
                    "from_title": left["title"], "to_title": right["title"],
                    "from_source_lines": [left.get("start_line"), left.get("end_line")],
                    "to_source_lines": [right.get("start_line"), right.get("end_line")],
                    "status": "candidate_only",
                })
            candidate_count += len(candidates)
            sections.append({"chapter_key": root["key"],
                             "chapter_title": root["title"],
                             "section_key": section["key"],
                             "section_title": section["title"],
                             "visible_teaching_atoms": len(atoms),
                             "existing_semantic_edges": 0,
                             "candidates": candidates})
    return {
        "schema_version": 1, "stage": "canvas-relation-review-queue",
        "status": "review_required" if sections else "passed",
        "source_sha256": profile["source"]["sha256"],
        "missing_relation_sections": len(sections),
        "source_order_candidate_pairs": candidate_count,
        "sections": sections,
        "instruction": (
            "Inspect the original PDF for each section. Add only mathematical "
            "relations supported by a PDF page and source quote to canvas-plan.json. "
            "An adjacent pair is not itself a semantic relation."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("graph_manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    graph = json.loads(args.graph_manifest.read_text(encoding="utf-8"))
    report = relation_review_queue(profile, split, graph)
    report["profile"] = str(args.profile.resolve())
    report["split_manifest"] = str(args.split_manifest.resolve())
    report["graph_manifest"] = str(args.graph_manifest.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({"status": report["status"],
                      "missing_sections": report["missing_relation_sections"],
                      "candidate_pairs": report["source_order_candidate_pairs"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
