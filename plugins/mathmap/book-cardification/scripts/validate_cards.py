#!/usr/bin/env python3
"""Deterministic quality gate validator for Book Cardification outputs (open adaptive schema)."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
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
ALLOWED_CANVAS_LAYERS = {"一层", "二层", "三层", "四层", "五层", "六层"}
SWALLOWED_ACTIVITY_HEADING_RE = re.compile(
    r"^\s*#{1,4}\s*(?:思考|探究|观察|做一做|想一想|议一议)\s*$", re.M
)
ANSWER_SWALLOWED_EXPOSITION_RE = re.compile(
    r"(?m)(?:^\s*#{1,4}\s*(?:思考|探究|观察)\s*$|^\s*>\s*#{1,4}\s*(?:思考|探究|观察)\s*$|^\s*(?:>\s*)?(?:\*\*)?例\s*\d+\s+(?!解))"
)
PROBLEM_SOLUTION_RE = re.compile(
    r"(?m)^\s*(?:>\s*)?(?:\*\*|【)?(?:解|证明|答案)(?:\*\*|】)?\s*[：:]"
)
DANGLING_REF_RE = re.compile(
    r"(?:方程\s*[（(][0-9①②③④⑤]+[）)]|式\s*[（(][0-9①②③④⑤]+[）)]|上式|如图\s*\d|例\s*\d+中|像这样)"
)
WIKI_CANVAS_RE = re.compile(r"^\[\[([^\]|#]+)\]\]$")
WIKI_EMBED_RE = re.compile(r"!\[\[([^\]]+)\]\]")
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$(?!\$)")
STRAY_ACTIVITY_RE = re.compile(
    r"^\s*(?:思考|探究|观察|问题|观察·思考|思考·交流|尝试·思考|尝试·交流|观察·交流|操作·思考|操作·交流|回顾·反思)\s*$",
    re.M,
)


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

    # 1. Profile-governed Canvas boundary & audit
    book_profile = manifest.get("book_profile") or {}
    book_type = str(book_profile.get("book_type") or "").strip()
    allow_canvas = bool(book_profile.get("allow_canvas", False))
    allow_lesson_chain = bool(book_profile.get("allow_lesson_chain", False))
    actual_canvases = sorted(
        p.relative_to(book_dir).as_posix() for p in book_dir.rglob("*.canvas") if p.is_file()
    )
    if not allow_canvas:
        for rel_c in actual_canvases:
            add_err("forbidden_canvas", rel_c, "Canvas files are strictly forbidden for this book profile")
    else:
        for rel_c in actual_canvases:
            parts = Path(rel_c).parts
            if len(parts) < 3 or parts[0] != "canvas" or parts[1] not in ALLOWED_CANVAS_LAYERS:
                add_err("forbidden_canvas", rel_c, "Canvas outside canvas/{一层..六层}/ is forbidden")
        declared_canvases = sorted(str(p) for p in (manifest.get("canvas_files") or []))
        if actual_canvases != declared_canvases:
            add_err(
                "undeclared_or_missing_canvas",
                "canvas/",
                f"Actual canvases {actual_canvases} differ from declared {declared_canvases}",
            )
        if bool(manifest.get("canvas_included", False)) != bool(actual_canvases):
            add_err(
                "canvas_included_mismatch",
                "_cardification/cardification-manifest.json",
                "canvas_included flag disagrees with actual .canvas files",
            )
        if actual_canvases:
            from canvas_audit import run_audit as run_canvas_audit

            cv_res = run_canvas_audit(book_dir, output_dir=".")
            if not cv_res.get("gate_passed", False):
                add_err(
                    "canvas_audit_failed",
                    "canvas/",
                    f"Single-source Canvas audit failed: {cv_res.get('issue_summary')}",
                )

    # 2. Flat type-organized directory compliance (allows textbook `知识串联`/`题型`/`组织层` and optional `canvas`)
    forbidden_dirs = set() if allow_canvas else ({"canvas"} if allow_lesson_chain else FORBIDDEN_TREE_DIRS)
    for item in book_dir.iterdir():
        if not item.is_dir() or item.name.startswith(".") or item.name == "_cardification":
            continue
        if item.name in forbidden_dirs:
            add_err("forbidden_tree_dir", item.name, f"Tree folder `{item.name}/` violates flat cardification layout")
            continue
        if allow_lesson_chain and item.name in {"知识串联", "题型", "组织层"}:
            continue
        if allow_canvas and item.name == "canvas":
            continue
        allowed = SPECIAL_SUBCONTAINERS.get(item.name, {"attachments"})
        for sub in item.iterdir():
            if sub.is_dir() and sub.name not in allowed:
                add_err(
                    "unexpected_subdir",
                    str(sub.relative_to(book_dir)),
                    "Nested chapter folder inside a flat card type container is forbidden",
                )

    # 2.5 Validate formal textbook organizer files when present
    tb_struct = manifest.get("textbook_structure")
    if isinstance(tb_struct, dict) and allow_lesson_chain:
        org_paths = []
        if tb_struct.get("organization_file"):
            org_paths.append(str(tb_struct["organization_file"]))
        org_paths.extend(str(p) for p in (tb_struct.get("lesson_files") or []))
        org_paths.extend(str(p) for p in (tb_struct.get("exercise_group_files") or []))
        for org_rel in org_paths:
            op = book_dir / org_rel
            if not op.is_file():
                add_err("missing_textbook_organizer", org_rel, f"Declared textbook organizer missing: {org_rel}")
                continue
            otxt = op.read_text(encoding="utf-8")
            ofm, _, obody = parse_frontmatter(otxt)
            if not ofm:
                add_err("missing_frontmatter", org_rel, "Textbook organizer YAML frontmatter missing")
            elif "canvas" in ofm:
                org_role = str(ofm.get("organizer_role") or "")
                is_lesson_unit = org_rel.startswith("知识串联/") and org_role == "lesson-unit" and ofm.get("canvas_eligible") is not False and ofm.get("presentation") != "whole-source"
                if not (allow_canvas and is_lesson_unit):
                    add_err("forbidden_yaml_key", org_rel, "Only canvas-eligible lesson-unit organizers may declare `canvas`")
                else:
                    cvals = ofm.get("canvas") if isinstance(ofm.get("canvas"), list) else [ofm.get("canvas")]
                    for cval in cvals:
                        mc = WIKI_CANVAS_RE.match(str(cval).strip())
                        target_c = mc.group(1) if mc else str(cval).strip()
                        c_path = (book_dir / target_c).resolve()
                        if not c_path.is_file() or not c_path.is_relative_to(book_dir.resolve()):
                            add_err("broken_lesson_canvas_link", org_rel, f"Broken lesson canvas link: {cval}")
            # D4: regular lesson-unit pages must not contain stray prose paragraphs
            if (
                book_type == "textbook"
                and org_rel.startswith("知识串联/")
                and ofm.get("organizer_role") == "lesson-unit"
                and ofm.get("presentation") != "whole-source"
            ):
                for ln in obody.splitlines():
                    s = ln.strip()
                    if not s or s.startswith("#"):
                        continue
                    if s.startswith(("![](", "![[")):
                        continue
                    add_err("d4_lesson_stray_prose", org_rel, f"Stray prose line in lesson organizer: {s[:80]}")
                    break
            for _, _, raw_target in MD_LINK_RE.findall(obody):
                target = unquote(raw_target.strip()).split("#", 1)[0]
                if not target or target.startswith(("http://", "https://")):
                    continue
                resolved = (op.parent / target).resolve()
                if not resolved.exists():
                    add_err("broken_organizer_link", org_rel, f"Broken link in organizer: {target}")
                else:
                    try:
                        resolved.relative_to(book_dir.resolve())
                    except ValueError:
                        add_err("outside_organizer_link", org_rel, f"Link escapes book dir: {target}")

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
        if allow_lesson_chain and isinstance(tb_struct, dict) and tb_struct.get("organization_file"):
            org_file_rel = str(tb_struct["organization_file"])
            covered_cards: set[str] = set()
            seen_orgs: set[str] = set()
            queue: list[str] = [book_md_name, org_file_rel]
            while queue:
                cur_rel = queue.pop(0)
                if cur_rel in seen_orgs:
                    continue
                seen_orgs.add(cur_rel)
                cur_p = book_dir / cur_rel
                if not cur_p.is_file():
                    continue
                cur_txt = cur_p.read_text(encoding="utf-8")
                _, _, cur_body = parse_frontmatter(cur_txt)
                for _, _, r_target in MD_LINK_RE.findall(cur_body):
                    tgt = unquote(r_target.strip()).split("#", 1)[0]
                    if not tgt or tgt.startswith(("http://", "https://")):
                        continue
                    res_p = (cur_p.parent / tgt).resolve()
                    if not res_p.is_file():
                        continue
                    try:
                        rel_t = res_p.relative_to(book_dir.resolve()).as_posix()
                    except ValueError:
                        continue
                    if rel_t.startswith(("知识串联/", "题型/", "组织层/")):
                        queue.append(rel_t)
                    elif rel_t.endswith(".md"):
                        covered_cards.add(rel_t)
            for ws_rel in (tb_struct or {}).get("whole_source_card_rels") or []:
                covered_cards.add(str(ws_rel))
            missing_phys = [
                p for p in expected_physical
                if p not in covered_cards and not p.startswith("习题/解析/")
            ]
            if missing_phys:
                add_err("missing_physical_cards_in_book", book_md_name, f"Uncovered cards in org tree: {missing_phys[:5]}")
        elif referenced_cards != expected_physical:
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

        # Formal textbook D1/D5/D7/D9 hygiene gates
        if book_type == "textbook":
            if kind == "answer" and ANSWER_SWALLOWED_EXPOSITION_RE.search(body):
                add_err(
                    "d1_answer_swallowed_exposition",
                    rel_path,
                    "Answer body appears to swallow a subsequent activity heading or worked example",
                )
            if kind == "knowledge" and SWALLOWED_ACTIVITY_HEADING_RE.search(body):
                add_err(
                    "d5_knowledge_swallowed_activity",
                    rel_path,
                    "Knowledge card must not swallow standalone activity headings (`思考`/`探究`/`观察`)",
                )
            if kind == "problem" and PROBLEM_SOLUTION_RE.search(body):
                add_err(
                    "d7_problem_contains_solution",
                    rel_path,
                    "Problem card must remain pure question/context without explicit solution block",
                )
            if kind in ("concept_formula", "focus") and not cinfo.get("is_physical", True):
                if DANGLING_REF_RE.search(body):
                    add_err(
                        "d9_dangling_reference",
                        rel_path,
                        "Derived concept/formula/focus card contains unresolved contextual reference",
                    )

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
    if _summary_policy.enabled(book_dir) and knowledge_ids_with_focus:
        add_err("retired_focus", str(book_dir), "此库不再生成重点卡，请重新切分。")
    elif manifest.get("extract_derived", False) and not (_summary_policy.enabled(book_dir) or manifest.get("direct_summaries_only")):
        missing_focus = knowledge_ids_all - knowledge_ids_with_focus
        for kid in sorted(missing_focus):
            add_err("d9_missing_focus", kid, f"Knowledge card `{kid}` is missing its unique focus card")

    # D11: Formal textbook lesson granularity lower-bound gate (upper bound is unbounded)
    if book_type == "textbook" and allow_lesson_chain and isinstance(tb_struct, dict):
        g_audit = tb_struct.get("granularity_audit")
        if isinstance(g_audit, dict):
            for mp in g_audit.get("multi_practice_lessons") or []:
                add_err(
                    "d11_lesson_granularity_under_split",
                    str(mp.get("lesson") or ""),
                    f"Lesson `{mp.get('title', '')}` absorbs {mp.get('practice_count')} inline practices (must split so each practice closes its own lesson).",
                )
            for us in g_audit.get("under_split_sections") or []:
                add_err(
                    "d11_lesson_granularity_under_split",
                    f"知识串联/{us.get('chapter', '')}/{us.get('section', '')}",
                    f"Section has {us.get('lesson_count')} regular lesson(s) < {us.get('inline_practice_count')} inline practice group(s).",
                )
            if int(g_audit.get("total_regular_lessons") or 0) < int(g_audit.get("total_inline_practices") or 0):
                add_err(
                    "d11_lesson_granularity_under_split",
                    "知识串联/",
                    f"Total regular lessons ({g_audit.get('total_regular_lessons')}) < total inline practices ({g_audit.get('total_inline_practices')}).",
                )
        # Also verify actual emitted lesson files directly (catches manual edits or legacy manifests)
        for l_rel in tb_struct.get("lesson_files") or []:
            lp = book_dir / str(l_rel)
            if not lp.is_file():
                continue
            lfm, _, _ = parse_frontmatter(lp.read_text(encoding="utf-8"))
            if lfm.get("organizer_role") != "lesson-unit" or lfm.get("canvas_eligible") is False or lfm.get("presentation") == "whole-source":
                continue
            raw_pracs = lfm.get("相关练习组织")
            prac_list = raw_pracs if isinstance(raw_pracs, list) else ([raw_pracs] if raw_pracs else [])
            if len(prac_list) >= 2:
                err_msg = f"Lesson `{lfm.get('title', '')}` links {len(prac_list)} inline practice groups in `相关练习组织` (max 1 per lesson)."
                if not any(e["code"] == "d11_lesson_granularity_under_split" and e["path"] == str(l_rel) for e in errors):
                    add_err("d11_lesson_granularity_under_split", str(l_rel), err_msg)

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
