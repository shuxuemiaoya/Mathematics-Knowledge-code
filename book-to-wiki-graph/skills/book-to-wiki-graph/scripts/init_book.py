#!/usr/bin/env python3
"""Create a frozen profile for one Book to Wiki Graph run."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


ATOM_CATEGORIES = {
    "knowledge": "原子层/知识点",
    "worked-example": "原子层/例题",
    "exercise": "原子层/习题",
    "scenario": "原子层/情景引入",
    "concept": "原子层/概念",
    "formula": "原子层/概念",
}
ATOM_SUBCATEGORY_PATHS = {"reflection-question": "原子层/问题"}
DEFAULT_ATOMIZATION = {
    "mode": "llm-category-aware-graph",
    "knowledge_granularity": "complete-teaching-unit",
    "knowledge_unit_policy": "objective-and-context-closed",
    "independent_reading_review": "required-round2",
    "scenario_policy": "preserve-and-role-classify-activities",
    "activity_prompt_policy": "preserve-marker-and-explicit-disposition",
    "teaching_role_audit": "integrated",
    "teaching_role_policy": "source-spans-v1",
    "round1_metadata": "boundaries-and-roles",
    "relation_feedback_cycles": 2,
    "confidence_threshold": 0.90,
    "short_atom_confidence_threshold": 0.95,
    "role_correction_confidence_threshold": 0.95,
    "knowledge_boundary_authority": "llm-exclusive",
    "provisional_atom_policy": "coverage-context-only",
    "parallel_definition_policy": "split-when-independently-reusable",
    "scoped_introduction_policy": "one-source-complete-atom-per-owner",
    "knowledge_motivation_policy": "complete-problem-or-context",
}
DEFAULT_ORGANIZATION = {
    "mode": "toc-plus-reviewed-topics",
    "activity_heading_policy": "atom-content",
    "knowledge_topic_policy": "source-supported-reviewed",
}
DEFAULT_MARKDOWN_RENDERING = {
    "atom_heading_policy": "omit",
    "atom_filename_policy": "per-folder-sequence-category-code",
    "scenario_filename_policy": "title-sequence-category-code",
    "knowledge_filename_policy": "title-stable-number",
    "leaf_organizer_policy": "flat-note",
    "organizer_frontmatter_policy": "required",
    "organizer_self_heading_policy": "omit",
    "organizer_child_heading": "relative-depth",
    "organizer_filename_policy": "clear-title",
    "concept_filename_policy": "preferred-label-collision-safe",
    "inject_concept_wikilinks": False,
}
DEFAULT_MARKDOWN_BEAUTIFICATION = {
    "enabled": False,
    "skill": "book-markdown-beautifier",
    "theme": "minimal-callout",
    "available_themes": ["minimal-clean", "minimal-callout", "rich-callout"],
    "image_mode": "obsidian-native-markdown",
    "repair_spaced_digits": True,
}
DEFAULT_RELATION_ANALYSIS = {
    "mode": "llm-three-pass",
    "graph_model": "atom-concept-dual-layer",
    "concept_scope": "book",
    "explicit_confidence_threshold": 0.90,
    "inferred_confidence_threshold": 0.95,
    "concept_merge_threshold": 0.97,
    "cross_chapter": True,
    "candidate_retrieval": {
        "source_window": 2,
        "lexical_top_k": 8,
        "embedding": "optional",
        "embedding_top_k": 8,
        "graph_hops": 2,
        "max_ranked_candidates_per_atom": 12,
    },
    "community_analysis": "wcc-required-leiden-optional",
}
DEFAULT_CANVAS = {
    "enabled": True,
    "mode": "three-level-constellation",
    "theme": "adaptive",
    "overview_granularity": "chapter",
    "chapter_granularity": "core-atom",
    "section_granularity": "atom-and-exercise-entry",
    "concept_nodes": "hidden",
    "formula_nodes": "hidden",
    "isolation_policy": "semantic-or-labelled-membership",
    "png_preview": "required-every-canvas",
    "png_width": 2400,
    "review": {
        "mode": "projection-and-image-review",
        "scope": "every-canvas",
        "required_before_completion": True,
        "max_optimization_cycles": 2,
        "priority": [
            "knowledge-logic-completeness",
            "relation-correctness",
            "direction-and-ports",
            "organization-clarity",
            "aesthetics",
        ],
    },
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_json(path: Path, payload: dict[str, Any], overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output exists; pass --overwrite explicitly: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    )
    temporary = Path(handle.name)
    try:
        with handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def create_profile(
    source: Path,
    staging_root: Path,
    book_root: Path,
    *,
    enable_beautification: bool = False,
    beautification_theme: str = "minimal-callout",
) -> dict[str, Any]:
    source = source.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source does not exist: {source}")
    suffix = source.suffix.casefold()
    if suffix == ".pdf":
        kind = "pdf"
    elif suffix in {".md", ".markdown"}:
        kind = "markdown"
    else:
        raise ValueError("Source must be a PDF or Markdown file")
    beautification_cfg = dict(DEFAULT_MARKDOWN_BEAUTIFICATION)
    beautification_cfg["enabled"] = bool(enable_beautification)
    if beautification_theme in beautification_cfg["available_themes"]:
        beautification_cfg["theme"] = beautification_theme
    return {
        "schema_version": 1,
        "source": {
            "path": str(source),
            "sha256": sha256_file(source),
            "kind": kind,
            "bytes": source.stat().st_size,
        },
        "paths": {
            "staging_root": str(staging_root.expanduser().resolve()),
            "book_root": str(book_root.expanduser().resolve()),
        },
        "organizer_root": "组织层",
        "atom_categories": ATOM_CATEGORIES,
        "atom_subcategory_paths": ATOM_SUBCATEGORY_PATHS,
        "organization": DEFAULT_ORGANIZATION,
        "atomization": DEFAULT_ATOMIZATION,
        "relation_analysis": DEFAULT_RELATION_ANALYSIS,
        "markdown_rendering": DEFAULT_MARKDOWN_RENDERING,
        "markdown_beautification": beautification_cfg,
        "canvas": DEFAULT_CANVAS,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("staging_root", type=Path)
    parser.add_argument("book_root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--enable-beautification", action="store_true")
    parser.add_argument(
        "--beautification-theme",
        choices=["minimal-clean", "minimal-callout", "rich-callout"],
        default="minimal-callout",
    )
    args = parser.parse_args()
    output = (
        args.output.expanduser().resolve()
        if args.output
        else args.staging_root.expanduser().resolve() / "book-profile.json"
    )
    profile = create_profile(
        args.source,
        args.staging_root,
        args.book_root,
        enable_beautification=args.enable_beautification,
        beautification_theme=args.beautification_theme,
    )
    atomic_json(output, profile, args.overwrite)
    print(
        json.dumps(
            {
                "status": "created",
                "profile": str(output),
                "source_sha256": profile["source"]["sha256"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
