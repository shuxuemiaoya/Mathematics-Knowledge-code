#!/usr/bin/env python3
"""Deterministic quality gate validator for Book Cardification outputs (open adaptive schema)."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from semantic_windows import grouping_snapshot, load_window_pages
from common import (
    FORBIDDEN_YAML_KEYS,
    YAML_KEY_ORDER,
    YAML_REQUIRED_KEYS,
    parse_frontmatter,
    read_json,
    sha256_file,
    write_json,
)

FORBIDDEN_TREE_DIRS = {"知识串联", "题型", "组织层", "canvas"}
SPECIAL_SUBCONTAINERS: dict[str, set[str]] = {
    "讲解性知识点": {"多源讲解", "attachments"},
    "概念或公式": {"概念", "公式", "重点", "attachments"},
    "习题": {"解析", "attachments"},
}
HTML_MEDIA_RE = re.compile(r"<(?:img|div|table)\b", re.I)
MD_LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(([^)]+)\)")
WIKI_EMBED_RE = re.compile(r"!\[\[([^\]]+)\]\]")
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)")
STRAY_ACTIVITY_RE = re.compile(r"^\s*(?:思考|探究|观察|问题)\s*$", re.M)


def _check_katex(body: str) -> list[str]:
    errors: list[str] = []
    stripped = re.sub(r"```[\s\S]*?```", "", body)
    dd_count = len(re.findall(r"(?<!\\)\$\$", stripped))
    if dd_count % 2 != 0:
        errors.append(f"Unbalanced display math `$$` delimiters (count={dd_count})")
    no_dd = re.sub(r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$", "", stripped)
    for m in INLINE_MATH_RE.finditer(no_dd):
        if r"\tag{" in m.group(1):
            errors.append("Inline math `$...$` contains forbidden `\\tag{...}`")
    single_count = len(re.findall(r"(?<!\\)\$", no_dd))
    if single_count % 2 != 0:
        errors.append(f"Unbalanced inline math `$` delimiters (count={single_count})")
    return errors


def validate_book_dir(book_dir: Path, *, write_report: bool = True) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    def add_err(code: str, path: str, msg: str) -> None:
        errors.append({"code": code, "path": path, "message": msg})

    def add_warn(code: str, path: str, msg: str) -> None:
        warnings.append({"code": code, "path": path, "message": msg})

    work_dir = book_dir / "_cardification"
    manifest_path = work_dir / "cardification-manifest.json"
    if not manifest_path.exists():
        add_err("missing_manifest", str(manifest_path), "cardification-manifest.json not found")
        return {"status": "failed", "errors": errors, "warnings": warnings}

    manifest = read_json(manifest_path)
    try:
        if grouping_snapshot(work_dir) != manifest.get("grouping_sha256"):
            add_err("stale_grouping", str(work_dir), "Grouping jobs or decisions changed. Rebuild the book.")
    except FileNotFoundError as exc:
        add_err("missing_grouping", str(exc.filename), "A prepared window still needs grouping decisions.")

    if (work_dir / "pages-index.json").is_file() or (work_dir / "windows").is_dir():
        try:
            load_window_pages(work_dir)
        except (KeyError, TypeError, OSError, ValueError) as exc:
            add_err("invalid_window_coverage", str(work_dir), str(exc))

    # 1. Strict Zero Canvas rule
    for canvas_file in book_dir.rglob("*.canvas"):
        add_err("forbidden_canvas", str(canvas_file.relative_to(book_dir)), "Canvas files are strictly forbidden")

    # 2. Flat type-organized directory compliance (allows open custom flat folders, forbids chapter trees)
    for item in book_dir.iterdir():
        if not item.is_dir() or item.name.startswith(".") or item.name == "_cardification":
            continue
        if item.name in FORBIDDEN_TREE_DIRS:
            add_err("forbidden_tree_dir", item.name, f"Tree folder `{item.name}/` violates flat cardification layout")
            continue
        allowed = SPECIAL_SUBCONTAINERS.get(item.name, {"attachments"})
        for sub in item.iterdir():
            if sub.is_dir() and sub.name not in allowed:
                add_err(
                    "unexpected_subdir",
                    str(sub.relative_to(book_dir)),
                    "Nested chapter folder inside a flat card type container is forbidden",
                )

    # 3. Validate root book-order Markdown file
    book_md_name = manifest.get("book_index_file", "")
    book_md = book_dir / book_md_name
    if not book_md.exists():
        add_err("missing_book_index", book_md_name, "Root book-order Markdown file missing")
    else:
        book_text = book_md.read_text(encoding="utf-8")
        referenced_cards: list[str] = []
        for _, _, raw_target in MD_LINK_RE.findall(book_text):
            target = unquote(raw_target.strip())
            if target.startswith(("http://", "https://", "#")):
                continue
            resolved = (book_md.parent / target).resolve()
            if not resolved.exists():
                add_err("broken_book_link", book_md_name, f"Broken link in root book file: {target}")
            else:
                try:
                    referenced_cards.append(str(resolved.relative_to(book_dir.resolve())))
                except ValueError:
                    add_err("outside_book_link", book_md_name, f"Link escapes book dir: {target}")
        for raw_wiki in WIKI_EMBED_RE.findall(book_text):
            target = raw_wiki.split("|", 1)[0].strip()
            resolved = (book_dir / target).resolve()
            if not resolved.exists():
                add_err("broken_book_link", book_md_name, f"Broken wikilink in root book file: {target}")
            else:
                referenced_cards.append(str(resolved.relative_to(book_dir.resolve())))

        expected_physical = [
            item["rel_path"] for item in manifest.get("book_sequence", []) if item.get("type") == "card"
        ]
        if referenced_cards != expected_physical:
            missing = set(expected_physical) - set(referenced_cards)
            extra = set(referenced_cards) - set(expected_physical)
            if missing:
                add_err("missing_physical_cards_in_book", book_md_name, f"Missing cards: {sorted(missing)[:5]}")
            if extra:
                add_err("unexpected_cards_in_book", book_md_name, f"Extra cards: {sorted(extra)[:5]}")
            if not missing and not extra:
                add_err("book_order_mismatch", book_md_name, "Card order in root Markdown differs from book_sequence")

    # 4. Validate every card file (supports built-in Mathmap kinds + open content-defined kinds & properties)
    cards = manifest.get("cards", [])
    knowledge_ids_with_focus: set[str] = set()
    knowledge_ids_all: set[str] = set()

    questions = {}
    answers = {}
    seen_ids = set()
    for cinfo in cards:
        rel_path = cinfo["rel_path"]
        card_path = book_dir / rel_path
        if not card_path.exists():
            add_err("missing_card_file", rel_path, "Declared card file does not exist")
            continue

        text = card_path.read_text(encoding="utf-8")
        fm, key_order, body = parse_frontmatter(text)
        if not fm:
            add_err("missing_frontmatter", rel_path, "YAML frontmatter missing")
            continue

        kind = str(fm.get("kind", "")).strip()
        if not kind:
            add_err("missing_yaml_key", rel_path, "Missing required YAML key `kind`")
            continue

        local_id = fm.get("id")
        if (not isinstance(local_id, str) or not local_id or local_id in seen_ids
                or local_id != cinfo.get("id") or kind != cinfo.get("kind")):
            add_err("card_identity_mismatch", rel_path, "Missing, duplicate or inconsistent card ID/kind")
            continue
        seen_ids.add(local_id)
        if kind == "question":
            aids = fm.get("answer_ids")
            if not isinstance(aids, list) or not all(isinstance(a, str) for a in aids) or len(set(aids)) != len(aids):
                add_err("invalid_answer_ids", rel_path, "Expected a list of unique answer IDs")
                aids = []
            questions[local_id] = (rel_path, aids)
            if (fm.get("solution_status") == "provided" and not aids) or (fm.get("solution_status") == "not-in-source" and aids):
                add_err("solution_status_mismatch", rel_path, "solution_status disagrees with answer_ids")
        elif kind == "answer":
            answers[local_id] = (rel_path, str(fm.get("question_id") or ""), cinfo.get("pages", []))

        if kind == "knowledge":
            knowledge_ids_all.add(str(fm.get("id", "")))
        elif kind == "focus":
            knowledge_ids_with_focus.add(str(fm.get("knowledge_id", "")))

        # Built-in kind checks vs open custom kind baseline checks
        if kind in YAML_REQUIRED_KEYS:
            for req in YAML_REQUIRED_KEYS[kind]:
                if req not in fm:
                    add_err("missing_yaml_key", rel_path, f"Missing required YAML key `{req}`")
            for forb in FORBIDDEN_YAML_KEYS.get(kind, set()):
                if forb in fm:
                    add_err("forbidden_yaml_key", rel_path, f"Forbidden YAML key `{forb}` present")
            canonical = YAML_KEY_ORDER.get(kind, [])
            present_canonical = [k for k in key_order if k in canonical]
            expected_order = [k for k in canonical if k in present_canonical]
            if present_canonical != expected_order:
                add_err(
                    "yaml_key_order",
                    rel_path,
                    f"Canonical YAML keys out of order: {present_canonical} != {expected_order}",
                )
        else:
            # Open custom kind: enforce universal baseline integrity without blocking custom properties
            for req in ("id", "kind", "title"):
                if req not in fm:
                    add_err("missing_yaml_key", rel_path, f"Custom card missing baseline key `{req}`")
            if "canvas" in fm:
                add_err("forbidden_yaml_key", rel_path, "Forbidden YAML key `canvas` present")

        # Pure body checks (D2, D3, D7, D8)
        if body.lstrip().startswith("# "):
            add_err("d2_leading_h1", rel_path, "Single-source card body must not start with `# ` heading")
        if STRAY_ACTIVITY_RE.search(body):
            add_err("d3_stray_activity_tag", rel_path, "Stray bare activity label found in body")
        if HTML_MEDIA_RE.search(body):
            add_err("d8_html_media", rel_path, "HTML `<img>`/`<div>`/`<table>` is forbidden")
        if kind == "answer" and not body.lstrip().startswith("> [!faq]-"):
            add_err("answer_missing_callout", rel_path, "Answer card must be wrapped in `> [!faq]-` callout")
        if kind == "focus" and (body.lstrip().startswith("> [!") or "\n\n" in body.strip()):
            add_err("focus_format", rel_path, "Focus card must be a concise single-paragraph statement without callout")

        for kerr in _check_katex(body):
            add_err("d7_katex", rel_path, kerr)

        # Link & SHA-256 attachment verification (ignore math/code spans so `[f(x)](0 <= x <= 8)` is not misread as a link)
        link_scan_body = re.sub(r"```[\s\S]*?```|`[^`\n]+`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$", "", body)
        for is_embed, _, raw_target in MD_LINK_RE.findall(link_scan_body):
            target = unquote(raw_target.strip())
            if target.startswith(("http://", "https://", "#")):
                continue
            resolved = (card_path.parent / target).resolve()
            if not resolved.exists():
                add_err("broken_card_link", rel_path, f"Broken relative link `{target}`")
            elif is_embed == "!" and resolved.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
                actual_sha = sha256_file(resolved)
                if resolved.stem != actual_sha or resolved.parent.name != actual_sha[:2]:
                    add_err(
                        "d8_hash_mismatch",
                        rel_path,
                        f"Attachment `{target}` does not match SHA-256 pool naming ({actual_sha[:12]}...)",
                    )

    # Only require unique focus cards when extract_derived is explicitly active for this book profile
    if manifest.get("extract_derived", False):
        missing_focus = knowledge_ids_all - knowledge_ids_with_focus
        for kid in sorted(missing_focus):
            add_err("d9_missing_focus", kid, f"Knowledge card `{kid}` is missing its unique focus card")

    # Legacy manifests may omit pairing_audit. Check actual endpoints in both directions.
    for qid, (rel, aids) in questions.items():
        for aid in aids:
            if aid not in answers or answers[aid][1] != qid:
                add_err("broken_answer_binding", rel, f"{qid} -> {aid} has no matching reverse binding")
    for aid, (rel, qid, pages) in answers.items():
        if qid not in questions or aid not in questions[qid][1]:
            add_err("broken_question_binding", rel, f"{aid} -> {qid} has no matching question (pages {pages})")

    # Q/A pairing diagnostics (non-blocking warnings for cross-shard/cross-page boundary gaps)
    pairing_audit = manifest.get("pairing_audit") or {}
    for item in pairing_audit.get("worked_examples_without_answer", []):
        add_warn(
            "worked_example_missing_answer",
            str(item.get("rel_path") or item.get("id") or ""),
            f"Worked example `{item.get('title', '')}` (pages {item.get('pages', [])}) has no paired answer (`solution_status: not-in-source`)",
        )
    for item in pairing_audit.get("orphan_answers", []):
        add_warn(
            "orphan_answer",
            str(item.get("rel_path") or item.get("id") or ""),
            f"Orphan answer `{item.get('id', '')}` (pages {item.get('pages', [])}) could not pair with a preceding question",
        )

    # Visual audit overlays check
    audit_dir = work_dir / "audit-pages"
    pages_idx_path = work_dir / "pages-index.json"
    if pages_idx_path.exists():
        pidx = read_json(pages_idx_path)
        for p in pidx.get("pages", []):
            pnum = int(p["page_number"])
            overlay = audit_dir / f"page-{pnum:04d}-annotated.png"
            if not overlay.exists():
                add_warn("missing_audit_overlay", str(overlay.relative_to(book_dir)), "Audit overlay PNG missing")

    result = {
        "status": "passed" if not errors else "failed",
        "book_dir": str(book_dir),
        "book_type": (manifest.get("book_profile") or {}).get("book_type", "unknown"),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    if write_report:
        write_json(work_dir / "validation-report.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Book Cardification output.")
    parser.add_argument("--book-dir", required=True, type=Path)
    args = parser.parse_args()
    result = validate_book_dir(args.book_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
