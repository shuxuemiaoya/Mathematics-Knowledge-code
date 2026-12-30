#!/usr/bin/env python3
"""Initialize and freeze source profile for book-llmwiki-chunks-agent."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2].parent / "mathmap"))
from subject_profiles import artifact_subject, subject_identity, subject_profile

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    CONTRACT_VERSION,
    NAMING_POLICY,
    atomic_write_json,
    safe_component,
    seal_artifact,
    sha256_file,
)


def default_source_folder_name(source: Path) -> str:
    """Derive a clean folder name from the source filename (stripping `.raw` / `.toc-formatted`)."""
    name = source.name
    for suffix in (".raw.md", ".toc-formatted.md", ".md", ".pdf"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return safe_component(name)


def init_chunks_profile(
    source: Path,
    staging_root: Path,
    chunk_out: Path,
    *,
    source_id: str,
    source_label: str,
    system_name: str,
    subject_code: str | None = None,
    subject: str = "math",
    source_scope: dict | None = None,
    book_title: str | None = None,
    source_folder_name: str | None = None,
    layout_contract: str | None = None,
) -> dict:
    source = source.expanduser().resolve()
    staging_root = staging_root.expanduser().resolve()
    chunk_out = chunk_out.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source file not found: {source}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", source_id):
        raise ValueError(f"Invalid source_id (must be lowercase ASCII slug): {source_id}")
    subject_code = subject_code or subject_profile(subject)["code"]
    if not re.fullmatch(r"[0-9]{3}", subject_code):
        raise ValueError(f"Invalid subject_code (must be 3 digits): {subject_code}")
    book_subject = {"subject_code": subject_code}
    if subject != "math":
        book_subject["subject_profile"] = subject_identity(subject)
    artifact_subject(book_subject, expected=subject)
    if layout_contract is not None:
        if layout_contract not in {"legacy", "hierarchical-v1"}:
            raise ValueError("Unknown layout contract")
        book_subject["layout_contract"] = layout_contract
    if source_scope is not None:
        book_subject["source_scope"] = source_scope

    staging_root.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    source_kind = "pdf" if suffix == ".pdf" else "markdown"
    raw_md = staging_root / "book.raw.md"

    if source_kind == "markdown":
        shutil.copy2(source, raw_md)
        # Copy sibling images directory if present
        src_images = source.parent / "images"
        if src_images.is_dir():
            dst_images = staging_root / "images"
            if dst_images.exists():
                shutil.rmtree(dst_images)
            shutil.copytree(src_images, dst_images)

    resolved_folder_name = safe_component(source_folder_name or chunk_out.name or default_source_folder_name(source))
    resolved_book_title = (book_title or source_label).strip()

    profile = seal_artifact(
        {
            "schema_version": "chunks-profile/v1",
            "contract": CONTRACT_VERSION,
            "naming_policy": NAMING_POLICY,
            "canvas_enabled": False,
            "body_immutability": "strict-verbatim",
            "book": {
                "source_id": source_id,
                "source_label": source_label,
                "system_name": system_name,
                **book_subject,
                "book_title": resolved_book_title,
                "source_folder_name": resolved_folder_name,
            },
            "source": {
                "path": str(source),
                "kind": source_kind,
                "sha256": sha256_file(source),
            },
            "paths": {
                "staging_root": str(staging_root),
                "chunk_out": str(chunk_out),
                "raw_markdown": str(raw_md),
            },
            "raw_markdown_sha256": sha256_file(raw_md) if raw_md.is_file() else None,
        }
    )
    atomic_write_json(staging_root / "chunks-profile.json", profile)
    return profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("staging_root", type=Path)
    parser.add_argument("chunk_out", type=Path, help="Output folder (named after source book, or parent dir when --use-source-subfolder is set)")
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--system-name", required=True)
    parser.add_argument("--subject-code")
    parser.add_argument("--book-title", default=None, help="Full textbook title for 组织层/<书名>.md complete reader")
    parser.add_argument("--source-name", default=None, help="Explicit source book folder name when --use-source-subfolder is set")
    parser.add_argument("--use-source-subfolder", action="store_true", help="Place output in <chunk_out>/<source_name> automatically")
    args = parser.parse_args(argv)

    target_out = args.chunk_out
    if args.use_source_subfolder:
        folder = safe_component(args.source_name) if args.source_name else default_source_folder_name(args.source)
        target_out = target_out / folder

    profile = init_chunks_profile(
        args.source,
        args.staging_root,
        target_out,
        source_id=args.source_id,
        source_label=args.source_label,
        system_name=args.system_name,
        subject_code=args.subject_code,
        book_title=args.book_title,
        source_folder_name=args.source_name or target_out.name,
    )
    print(json.dumps(profile, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
