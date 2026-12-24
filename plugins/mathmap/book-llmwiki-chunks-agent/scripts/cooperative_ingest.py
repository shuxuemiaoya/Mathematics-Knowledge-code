#!/usr/bin/env python3
"""Cooperative knowledge ingestion for book-llmwiki-chunks-agent collaborating with question-type-graph."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

QTG_LIB = Path(__file__).resolve().parents[2] / "question-type-graph" / "lib"
if str(QTG_LIB) not in sys.path:
    sys.path.insert(0, str(QTG_LIB))

from question_type_graph.auxiliary import extract_auxiliary_atoms
from question_type_graph.knowledge import (
    extract_and_materialize_knowledge,
    rewrite_cooperative_section_hubs,
)


def prepare_cooperative_markdown(handoff_path: Path, markdown_out: Path) -> dict[str, Any]:
    """Assemble clean, de-interleaved knowledge-only Markdown from QTG cooperative handoff."""
    data = json.loads(handoff_path.read_text(encoding="utf-8-sig"))
    if data.get("canvas_allowed", False):
        raise ValueError("Cooperative hybrid workbook mode forbids Canvas generation")

    parts = [f"# {data.get('book_title', '教辅知识流')}（双栏复原知识篇）", ""]
    for sec in data.get("sections", []):
        parts.append(f"## {sec['title']}")
        if sec.get("header_markdown"):
            parts.extend(["", sec["header_markdown"].strip()])
        if sec.get("left_markdown"):
            parts.extend(["", sec["left_markdown"].strip()])
        if sec.get("right_markdown"):
            parts.extend(["", "<!-- cooperative-right-column-problems -->", sec["right_markdown"].strip()])
        if sec.get("question_anchors"):
            anchors = ", ".join(
                f"例{a.get('number')}:{a.get('question_id')}" for a in sec["question_anchors"] if a.get("number")
            )
            if anchors:
                parts.extend(["", f"<!-- qtg-example-anchors: {anchors} -->"])
        parts.append("")

    markdown_out.parent.mkdir(parents=True, exist_ok=True)
    markdown_out.write_text("\n".join(parts).strip() + "\n", encoding="utf-8")
    return {
        "status": "prepared",
        "markdown_out": str(markdown_out),
        "section_count": len(data.get("sections", [])),
        "canvas_allowed": False,
    }


def run_cooperative_ingest(
    handoff_path: Path,
    *,
    knowledge_root: Path | None = None,
    rewrite_hubs: bool = True,
    extract_auxiliary: bool = True,
    prepare_only: bool = False,
) -> dict[str, Any]:
    """Collaborate with QTG: turn BBox-reflowed knowledge streams into Mathmap atoms & clean section hubs."""
    handoff = json.loads(handoff_path.read_text(encoding="utf-8-sig"))
    staging_root = Path(handoff["staging_root"])
    graph_root = Path(handoff["graph_root"])
    profile_path = Path(handoff["profile_path"])
    target_k_root = knowledge_root or (graph_root / "knowledge_atoms")

    clean_md_path = staging_root / "cooperative-knowledge.md"
    prep = prepare_cooperative_markdown(handoff_path, clean_md_path)
    if prepare_only:
        return prep

    if profile_path.is_file():
        from question_type_graph.common import load_json
        from question_type_graph.summary_units import enabled, render
        profile = load_json(profile_path)
        adapter_path = Path(profile.get("format", {}).get("adapter") or staging_root / "format-adapter.json")
        adapter = load_json(adapter_path) if adapter_path.is_file() else {}
        if enabled(profile, adapter):
            manifest = render(profile, adapter)
            result = {"status": "completed", "canvas_generated": False, "counts": manifest["counts"],
                      "knowledge_manifest": str(staging_root / "knowledge-manifest.json"),
                      "example_bindings_count": len(manifest["example_bindings"])}
            from question_type_graph.common import write_json_atomic
            write_json_atomic(staging_root / "cooperative-knowledge-result.json", result, overwrite=True)
            return result

    question_entries: list[dict[str, Any]] = []
    for sec in handoff.get("sections", []):
        sk = sec.get("key")
        for a in sec.get("question_anchors", []):
            question_entries.append({
                "id": a.get("question_id"),
                "number": a.get("number"),
                "question_kind": a.get("question_kind"),
                "source_note_key": sk,
                "output": a.get("output"),
            })

    manifest_out = staging_root / "knowledge-manifest.json"
    manifest = extract_and_materialize_knowledge(
        handoff.get("sections", []),
        book_title=str(handoff.get("book_title") or graph_root.name),
        knowledge_root=target_k_root,
        manifest_output=manifest_out,
        question_entries=question_entries,
        image_anchor_root=graph_root,
        overwrite=True,
    )
    if list(target_k_root.rglob("*.canvas")):
        raise RuntimeError("Canvas boundary violated in cooperative workbook ingestion")

    hub_res = None
    if rewrite_hubs and profile_path.is_file():
        hub_res = rewrite_cooperative_section_hubs(profile_path, knowledge_manifest_path=manifest_out)

    aux_res = None
    if extract_auxiliary and profile_path.is_file():
        aux_res = extract_auxiliary_atoms(profile_path, overwrite=True)

    result = {
        "schema_version": "book-llmwiki-cooperative-result/v1",
        "collaboration_mode": "cooperative",
        "producer": "book-llmwiki-chunks-agent",
        "partner": "question-type-graph-agent",
        "status": "completed",
        "canvas_generated": False,
        "clean_knowledge_markdown": str(clean_md_path),
        "knowledge_root": str(target_k_root),
        "knowledge_manifest": str(manifest_out),
        "counts": manifest.get("counts", {}),
        "example_bindings_count": len(manifest.get("example_bindings", [])),
        "hub_rewrite": hub_res,
        "auxiliary_atoms": aux_res,
    }
    res_path = staging_root / "cooperative-knowledge-result.json"
    res_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handoff_json", type=Path)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--no-rewrite-hubs", action="store_true")
    parser.add_argument("--no-auxiliary", action="store_true")
    args = parser.parse_args(argv)
    res = run_cooperative_ingest(
        args.handoff_json.expanduser().resolve(),
        knowledge_root=args.knowledge_root,
        rewrite_hubs=not args.no_rewrite_hubs,
        extract_auxiliary=not args.no_auxiliary,
        prepare_only=args.prepare_only,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
