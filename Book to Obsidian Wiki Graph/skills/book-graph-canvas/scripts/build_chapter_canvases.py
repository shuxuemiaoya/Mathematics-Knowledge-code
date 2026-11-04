#!/usr/bin/env python3
"""Legacy chapter-subset planner; superseded by the three-level bundle builder."""

from __future__ import annotations

import argparse
import copy
import json
import urllib.parse
from pathlib import Path
from typing import Any

from build_canvas import atomic_write_json, compile_manifest


def concept_key(target: str) -> str:
    return "concept-" + urllib.parse.quote(target, safe="").replace("%", "_")


def chapter_plans(
    profile: dict[str, Any], split: dict[str, Any], concepts: dict[str, Any],
    graph: dict[str, Any], staging: Path,
) -> list[dict[str, Any]]:
    book_root = Path(profile["paths"]["book_root"]).resolve()
    nodes = split["nodes"]
    by_key = {node["key"]: node for node in nodes}
    children: dict[str, list[str]] = {}
    for node in nodes:
        children.setdefault(str(node.get("parent_key")), []).append(node["key"])
    graph_nodes = {node["key"]: node for node in graph["nodes"]}
    chapters = [node for node in nodes if node.get("parent_key") == "book-root"
                and node.get("category") == "knowledge"
                and node.get("organizer_type") == "chapter"]
    if not chapters:
        raise ValueError("no knowledge chapters found in split manifest")
    plans: list[dict[str, Any]] = []
    for chapter in chapters:
        chapter_key = chapter["key"]
        descendants: set[str] = set()
        pending = [chapter_key]
        while pending:
            key = pending.pop()
            descendants.add(key)
            pending.extend(children.get(key, []))
        card_keys = {f"note-{key}" for key in descendants}
        card_keys |= {
            concept_key(concept["target"]) for concept in concepts["concepts"]
            if concept.get("definition_unit") in descendants
        }
        group_key = f"group-{chapter_key}"
        if group_key not in graph_nodes or not card_keys.issubset(graph_nodes):
            raise ValueError(f"whole-book graph misses chapter cards: {chapter_key}")
        included = {group_key, *card_keys}
        group = graph_nodes[group_key]
        offset_x, offset_y = group["x"], group["y"]
        selected_nodes = []
        for item in graph["nodes"]:
            if item["key"] not in included:
                continue
            copied = copy.deepcopy(item)
            copied["x"] -= offset_x
            copied["y"] -= offset_y
            selected_nodes.append(copied)
        selected_edges = [copy.deepcopy(edge) for edge in graph["edges"]
                          if edge["from"] in included and edge["to"] in included]
        if len(selected_nodes) < 2 or not selected_edges:
            raise ValueError(f"chapter Canvas has no substantive relations: {chapter_key}")
        directory = Path(chapter["filename"]).parent
        title = chapter["title"]
        canvas_path = book_root / "知识点" / directory / f"{title}.canvas"
        manifest_path = staging / "chapter-canvases" / f"{chapter_key}.graph-manifest.json"
        chapter_manifest = {
            "version": 1,
            "profile": graph["profile"],
            "source_sha256": graph["source_sha256"],
            "chapter_key": chapter_key,
            "planning_basis": {
                "split_manifest": "source-owned chapter descendants",
                "whole_book_graph": "reviewed semantic graph",
                "concepts": "definition units within this chapter",
            },
            "nodes": selected_nodes,
            "edges": selected_edges,
        }
        plans.append({"chapter_key": chapter_key, "title": title,
                      "manifest_path": manifest_path, "canvas_path": canvas_path,
                      "manifest": chapter_manifest, "note_count": len(descendants),
                      "concept_count": len(card_keys) - len(descendants)})
    if len({p["canvas_path"] for p in plans}) != len(plans):
        raise ValueError("chapter Canvas paths collide")
    return plans


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("concept_manifest", type=Path)
    parser.add_argument("graph_manifest", type=Path)
    parser.add_argument("index", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        parser.error("chapter-only Canvas output is retired; use build_textbook_canvas_bundle.py")
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    concepts = json.loads(args.concept_manifest.read_text(encoding="utf-8"))
    graph = json.loads(args.graph_manifest.read_text(encoding="utf-8"))
    source_sha = profile["source"]["sha256"]
    if any(item.get("source_sha256") != source_sha
           for item in (split, concepts, graph)):
        raise ValueError("chapter Canvas inputs have different source identities")
    staging = Path(profile["paths"]["staging_root"]).resolve()
    vault = Path(profile["paths"]["vault_root"]).resolve()
    plans = chapter_plans(profile, split, concepts, graph, staging)
    node_colors = {None, *profile["canvas"]["node_colors"].values()}
    edge_colors = {None, *profile["canvas"]["edge_colors"].values()}
    index = {"schema_version": 1, "stage": "chapter-canvas-compilation",
             "status": "passed" if args.apply else "dry-run",
             "profile": str(args.profile.resolve()), "source_sha256": source_sha,
             "chapters": []}
    if args.apply and args.index.exists():
        raise FileExistsError(f"chapter Canvas index already exists: {args.index}")
    for plan in plans:
        if args.apply and (plan["canvas_path"].exists() or plan["manifest_path"].exists()):
            raise FileExistsError(f"chapter Canvas would overwrite an existing file: {plan['canvas_path']}")
        canvas, summary = compile_manifest(plan["manifest"], plan["canvas_path"], vault,
                                           node_colors=node_colors,
                                           edge_colors=edge_colors)
        index["chapters"].append({"key": plan["chapter_key"],
                                   "title": plan["title"],
                                   "canvas": str(plan["canvas_path"]),
                                   "manifest": str(plan["manifest_path"]),
                                   "source_notes": plan["note_count"],
                                   "concepts": plan["concept_count"],
                                   **summary})
        if args.apply:
            atomic_write_json(plan["manifest_path"], plan["manifest"])
            atomic_write_json(plan["canvas_path"], canvas)
    if args.apply:
        atomic_write_json(args.index.resolve(), index)
    print(json.dumps(index, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
