#!/usr/bin/env python3
"""Emit flat content-adaptive Markdown cards and a single book-order embedded Markdown file."""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
from typing import Any

from common import (
    BLOCK_TYPE_LABELS,
    CONTAINER_DIRS,
    FORBIDDEN_YAML_KEYS,
    SCHEMA_VERSION,
    YAML_KEY_ORDER,
    format_md_path,
    make_local_id,
    make_source_short_label,
    normalize_problem_filename,
    question_fingerprint,
    resolve_container_info,
    sanitize_filename,
    serialize_frontmatter,
    sha256_bytes,
    strip_known_prefix,
    write_json,
)
from profile_adapter import (
    apply_adaptive_classification,
    apply_series_template,
    load_series_template,
    resolve_book_profile,
)
from render_audit_overlays import render_audit_overlays
from semantic_windows import grouping_snapshot
from stitch_and_crop import crop_figures_for_blocks, load_all_raw_blocks, stitch_cross_page_blocks

STRAY_ACTIVITY_LINE_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:思考|探究|观察|问题|做一做|想一想|议一议|试一试|"
    r"观察·思考|思考·交流|尝试·思考|尝试·交流|观察·交流|操作·思考|操作·交流|"
    r"回顾·反思|回顾与思考|数学游戏)\s*$"
)
LEADING_H1_RE = re.compile(r"^\s*#\s+[^\n]+\n+")
PROTECTED_SPAN_RE = re.compile(
    r"```[\s\S]*?```|`[^`\n]+`|\$\$[\s\S]*?\$\$|\$[^$\n]+\$|!?\[[^\]]*\]\([^)]+\)|\[\[[^\]]+\]\]"
)
SECTION_LEADING_NUM_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百\d]+[章节讲]\s*|\d+(?:\.\d+)*[＊*]?\s*)"
)
MAP_TRAILING_SUFFIX_RE = re.compile(
    r"(?:[\s\-—·:：]*(?:知识图谱|知识导图|思维导图|全章导图|知识结构图|知识网络))+$"
)
SECTION_PUNCT_SPACE_RE = re.compile(r"[\s\-—·:：＊*]+")


def _normalize_section_key(text: str) -> str:
    """Normalize section/map titles so `3.2 双曲线` matches `双曲线知识图谱`."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return ""
    # Strip optional leading numbering (e.g. `3.2 `, `7.3＊ `, `第一节 `)
    while True:
        nxt = SECTION_LEADING_NUM_RE.sub("", cleaned).strip()
        if nxt == cleaned:
            break
        cleaned = nxt
    cleaned = MAP_TRAILING_SUFFIX_RE.sub("", cleaned).strip()
    cleaned = SECTION_PUNCT_SPACE_RE.sub("", cleaned)
    return cleaned.lower()


def clean_pure_body(markdown: str, source_label: str) -> str:
    """Enforce v2 pure card body (D2/D3): no leading H1, source shell, or stray activity tags."""
    text = markdown.strip()
    text = LEADING_H1_RE.sub("", text).strip()
    if source_label:
        src_shell = re.compile(rf"^\s*##\s+{re.escape(source_label)}\s*\n+")
        text = src_shell.sub("", text).strip()

    cleaned_lines: list[str] = []
    for line in text.splitlines():
        if STRAY_ACTIVITY_LINE_RE.match(line):
            continue
        cleaned_lines.append(line.rstrip())
    return "\n".join(cleaned_lines).strip()


def wrap_answer_callout(markdown: str, source_label: str, *, textbook_style: bool = False) -> str:
    """Wrap answer body in a foldable `> [!faq]-` callout."""
    text = clean_pure_body(markdown, source_label)
    if text.startswith("> [!faq]-"):
        return text
    header = source_label if textbook_style else f"答案与解析（{source_label}）"
    lines = [f"> [!faq]- {header}"]
    for line in text.splitlines():
        if line.strip():
            lines.append(f"> {line}")
        else:
            lines.append(">")
    return "\n".join(lines)


def insert_safe_inline_link(
    markdown: str,
    anchor: str,
    target_rel_path: str,
    *,
    anchor_scope: str = "prose",
) -> str:
    """Insert a single Markdown link at the first safe occurrence of `anchor`.

    - `anchor_scope="prose"` (default): avoids code, math (`$`/`$$`), and existing links.
    - `anchor_scope="statement"`: allows linking an exact single-line statement that may contain
      balanced inline `$...$` math without altering math bytes (still skips code, `$$...$$`, and links).
    """
    anchor = (anchor or "").strip()
    if not anchor or len(anchor) < 2:
        return markdown

    link_md = f"[{anchor}]({format_md_path(target_rel_path)})"

    if anchor_scope == "statement" and "\n" not in anchor and "$$" not in anchor:
        stmt_protected = re.compile(
            r"```[\s\S]*?```|`[^`\n]+`|\$\$[\s\S]*?\$\$|!?\[[^\]]*\]\([^)]+\)|\[\[[^\]]+\]\]"
        )
        parts: list[str] = []
        last = 0
        replaced = False
        for match in stmt_protected.finditer(markdown):
            plain = markdown[last : match.start()]
            if not replaced and anchor in plain:
                plain = plain.replace(anchor, link_md, 1)
                replaced = True
            parts.append(plain)
            parts.append(match.group(0))
            last = match.end()
        tail = markdown[last:]
        if not replaced and anchor in tail:
            tail = tail.replace(anchor, link_md, 1)
        parts.append(tail)
        return "".join(parts)

    parts = []
    last = 0
    replaced = False
    for match in PROTECTED_SPAN_RE.finditer(markdown):
        plain = markdown[last : match.start()]
        if not replaced and anchor in plain:
            plain = plain.replace(anchor, link_md, 1)
            replaced = True
        parts.append(plain)
        parts.append(match.group(0))
        last = match.end()

    tail = markdown[last:]
    if not replaced and anchor in tail:
        tail = tail.replace(anchor, link_md, 1)
    parts.append(tail)
    return "".join(parts)


def _unique_rel_path(container: str, stem: str, used_paths: set[str]) -> str:
    base = f"{container}/{stem}.md"
    if base not in used_paths:
        used_paths.add(base)
        return base
    idx = 2
    while True:
        cand = f"{container}/{stem}（{idx}）.md"
        if cand not in used_paths:
            used_paths.add(cand)
            return cand
        idx += 1


def _relative_link(from_rel: str, to_rel: str) -> str:
    from_dir = Path(from_rel).parent
    rel = os.path.relpath(to_rel, start=str(from_dir))
    return rel.replace("\\", "/")


def _format_book_entry(rel_path: str, title: str, link_style: str) -> str:
    encoded = format_md_path(rel_path)
    if link_style == "link":
        return f"- [{title}]({encoded})"
    if link_style == "wikilink":
        return f"![[{rel_path}]]"
    return f"![]({encoded})"


def _merge_custom_properties(
    yaml_data: dict[str, Any],
    custom_props: dict[str, Any] | None,
    kind: str,
) -> None:
    """Append open content-defined YAML properties cleanly without clobbering core IDs or forbidden v1 keys."""
    if not custom_props or not isinstance(custom_props, dict):
        return
    forbidden = FORBIDDEN_YAML_KEYS.get(kind, set()) | {"id", "kind", "title"}
    for key, val in custom_props.items():
        k = str(key).strip()
        if not k or k in forbidden or k in yaml_data:
            continue
        if val is None or val == "":
            continue
        yaml_data[k] = val


_EXERCISE_HEADING_RE = re.compile(r"^(?:随堂练习|课后练习|练习\s*\d*|习题\s*\d*|复习参考题\s*\d*|复习题\s*\d*|本章复习题)")
_INLINE_PRACTICE_HEADING_RE = re.compile(r"^(?:随堂练习|课后练习|练习(?:\s*\d+)?(?:[（(][^）)]*[）)])?\s*$)")
_SUMMARY_UNIT_HEADING_RE = re.compile(r"^(?:回顾与思考|小结|本章小结|章末小结)")
_EXTENSION_UNIT_HEADING_RE = re.compile(
    r"^(?:阅读与思考|探究与发现|文献阅读|信息技术应用|数学建模|科学漫步|你知道吗|整理与复习|综合实践|数学好玩|总复习)"
)
_WORKED_EXAMPLE_TITLE_RE = re.compile(r"^(?:【?\s*例\s*\d+|例题\s*\d+)")


def _default_system_name(source_label: str, book_title: str) -> str:
    raw = str(source_label or book_title or "教材").strip()
    raw = re.sub(r"[《》【】\[\]「」『』]", "", raw)
    raw = re.sub(r"\d{4}\s*版", "", raw)
    raw = re.sub(r"[（(](?:第[^)）]*章试切|试切|电子课本|首章试切)[)）]", "", raw)
    raw = raw.replace("版初中数学", "-").replace("版高中数学", "-").replace("版小学数学", "-")
    raw = raw.replace("版数学", "-").replace("电子课本", "").replace("教科书", "")
    raw = raw.replace("·", "-").replace("•", "-")
    raw = re.sub(r"\s+", "-", raw)
    raw = re.sub(r"-{2,}", "-", raw).strip("- ")
    return sanitize_filename(raw or "教材", max_len=48)


def _infer_question_role(
    blk: dict[str, Any],
    *,
    book_type: str,
    has_paired_answer: bool,
    section_heading: str,
    title: str,
) -> str:
    explicit = str(blk.get("question_role") or "").strip().lower()
    if explicit in {"worked-example", "exercise"}:
        return explicit
    if book_type == "textbook" and not has_paired_answer:
        cprops = blk.get("custom_properties") or {}
        src_col = str(blk.get("source_column") or cprops.get("原栏目") or "").strip()
        if _WORKED_EXAMPLE_TITLE_RE.search(title) or _WORKED_EXAMPLE_TITLE_RE.search(src_col):
            return "worked-example"
        probe = f"{src_col} {title} {section_heading}"
        if any(kw in probe for kw in ("随堂练习", "课后练习", "习题", "复习题", "复习参考题")):
            return "exercise"
    return "worked-example"


def emit_book_cards(
    book_dir: Path,
    *,
    book_title: str,
    source_label: str,
    subject_code: str = "070",
    link_style: str = "embed",
    book_index_mode: str = "flat",
    extract_derived: bool | None = None,
    book_type: str | None = None,
    processing_plan_path: Path | None = None,
    series_template_path: Path | None = None,
    system_name: str | None = None,
    render_overlays: bool = True,
    build_canvas: bool | None = None,
    canvas_layout_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full adaptive build: resolve profile -> stitch -> adapt -> crop -> overlays -> cards -> root MD."""
    direct_only = _summary_policy.enabled(book_dir)
    work_dir = book_dir / "_cardification"

    profile, profile_meta = resolve_book_profile(
        book_type=book_type,
        processing_plan_path=processing_plan_path,
        book_title=book_title,
        source_label=source_label,
    )
    series_template = load_series_template(
        series_template_path,
        book_type=profile.book_type,
        book_title=book_title,
        source_label=source_label,
    )
    profile, series_template_meta = apply_series_template(profile, series_template)
    resolved_system_name = sanitize_filename(
        str(system_name or _default_system_name(source_label, book_title)).strip(),
        max_len=48,
    )
    effective_extract_derived = profile.extract_derived if extract_derived is None else bool(extract_derived)

    raw_blocks = load_all_raw_blocks(work_dir)
    grouping_digest = grouping_snapshot(work_dir)
    stitched, alias_map = stitch_cross_page_blocks(raw_blocks)
    stitched, adaptation_report = apply_adaptive_classification(stitched, profile)
    cropped_assets = crop_figures_for_blocks(stitched, book_dir)

    if render_overlays:
        adapted_by_raw_id: dict[str, dict[str, str]] = {}
        for blk in stitched:
            btype = str(blk["block_type"])
            cinfo = resolve_container_info(blk) if btype not in {"heading", "ignore"} else None
            label = BLOCK_TYPE_LABELS.get(btype) or (cinfo["kind"] if cinfo else btype)
            for src_bid in blk.get("source_block_ids", [blk["block_id"]]):
                adapted_by_raw_id[src_bid] = {"block_type": btype, "label": label}
        render_audit_overlays(book_dir, adapted_by_block_id=adapted_by_raw_id)

    used_paths: set[str] = set()
    block_records: dict[str, dict[str, Any]] = {}
    cards_to_write: list[dict[str, Any]] = []
    book_sequence: list[dict[str, Any]] = []

    knowledge_seq = 0
    question_seq = 0
    answer_seq_by_q: Counter[str] = Counter()
    current_chapter_heading = ""
    current_section_heading = ""
    current_subsection_heading = ""

    # Pass 1: Allocate IDs & flat file paths for all physical blocks (built-in + open custom categories)
    for blk in stitched:
        btype = str(blk["block_type"]).strip()
        bid = blk["block_id"]

        if btype == "heading":
            htitle = str(blk.get("title") or blk.get("markdown") or "").strip()
            hlevel = max(2, min(4, int(blk.get("heading_level", 2))))
            if hlevel == 2:
                current_chapter_heading = htitle
                current_section_heading = htitle
                current_subsection_heading = ""
            elif hlevel == 3:
                current_section_heading = htitle
                current_subsection_heading = ""
            elif hlevel == 4:
                current_subsection_heading = htitle
            book_sequence.append(
                {
                    "type": "heading",
                    "block_id": bid,
                    "level": hlevel,
                    "title": htitle,
                    "pages": blk["pages"],
                }
            )
            continue

        if btype == "ignore":
            continue

        cinfo = resolve_container_info(blk)
        container = cinfo["folder"]
        kind = cinfo["kind"]
        file_prefix = cinfo["file_prefix"]
        raw_title = str(blk.get("title") or f"{BLOCK_TYPE_LABELS.get(btype, kind)}-{bid}").strip()

        if btype == "knowledge":
            knowledge_seq += 1
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("知识点-", "知识点：", "讲解-")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else clean_t
            card_id = make_local_id("LK", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec: dict[str, Any] = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "knowledge_number": knowledge_seq,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "summary_knowledge":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("总结-", "总结：", "知识点-", "知识点：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"总结-{clean_t}"
            card_id = make_local_id("LS", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "usage_method":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("使用方法-", "使用方法：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"使用方法-{clean_t}"
            card_id = make_local_id("LU", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "deep_understanding":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("二次理解-", "深度剖析-", "二次理解：", "深度剖析：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"二次理解-{clean_t}"
            card_id = make_local_id("LD", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "knowledge_map":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("知识图谱-", "知识图谱：", "知识点-")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"知识图谱-{clean_t}"
            card_id = make_local_id("LM", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "problem":
            cprops = blk.get("custom_properties") or {}
            src_col = str(blk.get("source_column") or cprops.get("原栏目") or "").strip()
            act_prefix = str(blk.get("activity_prefix") or src_col or "问题").strip()
            stem = normalize_problem_filename(act_prefix, raw_title, source_column=src_col)
            card_id = make_local_id("LP", f"{source_label}:{bid}:{stem}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": stem,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "tip":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("小提示-", "小提示：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"小提示-{clean_t}"
            card_id = make_local_id("LT", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "convention":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("约定-", "约定与规定-", "约定：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"约定-{clean_t}"
            card_id = make_local_id("LR", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "fun_knowledge":
            clean_t = sanitize_filename(strip_known_prefix(raw_title, ("趣味知识-", "趣味知识：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else f"趣味知识-{clean_t}"
            card_id = make_local_id("LF", f"{source_label}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype in {"concept", "formula"}:
            pfx = ("概念-", "概念：") if btype == "concept" else ("公式-", "公式：")
            clean_t = sanitize_filename(strip_known_prefix(raw_title, pfx))
            stem = f"{file_prefix}{clean_t}"
            card_id = make_local_id("LC", f"{source_label}:{bid}:{btype}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": "concept_formula",
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "question":
            question_seq += 1
            qid = f"LQ{subject_code}{question_seq:09d}"
            rel_path = _unique_rel_path(container, qid, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": "question",
                "id": qid,
                "title": raw_title,
                "rel_path": rel_path,
                "answer_recs": [],
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        elif btype == "answer":
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": "answer",
                "id": "",
                "title": raw_title,
                "rel_path": "",
                "section_heading": current_section_heading,
                "is_physical": True,
            }
        else:
            # Open content-defined custom category
            clean_t = sanitize_filename(strip_known_prefix(raw_title, (file_prefix, f"{container}-", f"{container}：")))
            stem = f"{file_prefix}{clean_t}" if file_prefix else clean_t
            card_id = make_local_id("LX", f"{source_label}:{container}:{bid}:{clean_t}")
            rel_path = _unique_rel_path(container, stem, used_paths)
            rec = {
                "block": blk,
                "block_type": btype,
                "kind": kind,
                "id": card_id,
                "title": clean_t,
                "rel_path": rel_path,
                "section_heading": current_section_heading,
                "is_physical": True,
                "is_custom": True,
            }

        rec["chapter_heading"] = current_chapter_heading
        rec["subsection_heading"] = current_subsection_heading
        block_records[bid] = rec
        if btype != "answer":
            book_sequence.append(
                {
                    "type": "card",
                    "block_id": bid,
                    "card_id": rec["id"],
                    "block_type": btype,
                    "kind": rec["kind"],
                    "title": rec["title"],
                    "rel_path": rec["rel_path"],
                    "pages": blk["pages"],
                }
            )

    # Pair answers with questions
    last_question_id: str | None = None
    orphan_answers: list[dict[str, Any]] = []
    for blk in stitched:
        bid = blk["block_id"]
        if blk["block_type"] == "question":
            last_question_id = bid
            continue
        if blk["block_type"] != "answer":
            continue
        arec = block_records[bid]
        target_q_bid = blk.get("pair_with_block_id") or last_question_id
        qrec = block_records.get(target_q_bid) if target_q_bid else None
        if qrec is None or qrec["block_type"] != "question":
            question_seq += 1
            qid = f"LQ{subject_code}{question_seq:09d}"
            aid = f"LA{subject_code}{question_seq:09d}-01"
            arec["id"] = aid
            arec["question_id"] = qid
            arec["rel_path"] = _unique_rel_path(CONTAINER_DIRS["answer"], aid, used_paths)
            orphan_answers.append(
                {
                    "id": aid,
                    "block_id": bid,
                    "title": arec["title"],
                    "rel_path": arec["rel_path"],
                    "pages": blk["pages"],
                    "requested_pair_block_id": blk.get("pair_with_block_id"),
                }
            )
            book_sequence.append(
                {
                    "type": "card",
                    "block_id": bid,
                    "card_id": aid,
                    "block_type": "answer",
                    "kind": "answer",
                    "title": arec["title"],
                    "rel_path": arec["rel_path"],
                    "pages": blk["pages"],
                }
            )
            continue

        qid = qrec["id"]
        answer_seq_by_q[qid] += 1
        num_part = qid[2:]
        aid = f"LA{num_part}-{answer_seq_by_q[qid]:02d}"
        arec["id"] = aid
        arec["question_id"] = qid
        arec["rel_path"] = _unique_rel_path(CONTAINER_DIRS["answer"], aid, used_paths)
        qrec["answer_recs"].append(arec)

    # Pass 1.5: Map each section heading to its knowledge_map card (with chapter-scoped & normalized matching)
    section_map_by_exact_chap: dict[tuple[str, str], dict[str, Any]] = {}
    section_map_by_norm_chap: dict[tuple[str, str], dict[str, Any]] = {}
    section_map_by_exact_all: dict[str, list[dict[str, Any]]] = {}
    section_map_by_norm_all: dict[str, list[dict[str, Any]]] = {}
    chapter_maps: list[dict[str, Any]] = []
    section_maps_ordered: list[dict[str, Any]] = []
    section_k_cards: dict[str, list[dict[str, Any]]] = {}
    section_u_cards: dict[str, list[dict[str, Any]]] = {}

    def _register_section_map(chap: str, raw_key: str, mrec: dict[str, Any]) -> None:
        key = str(raw_key or "").strip()
        if not key:
            return
        section_map_by_exact_chap[(chap, key)] = mrec
        exact_list = section_map_by_exact_all.setdefault(key, [])
        if mrec not in exact_list:
            exact_list.append(mrec)
        norm = _normalize_section_key(key)
        if norm:
            section_map_by_norm_chap[(chap, norm)] = mrec
            norm_list = section_map_by_norm_all.setdefault(norm, [])
            if mrec not in norm_list:
                norm_list.append(mrec)

    for rec in block_records.values():
        btype = rec["block_type"]
        chap = rec.get("chapter_heading") or ""
        sec = rec.get("section_heading") or ""
        if btype == "knowledge_map":
            blk = rec["block"]
            is_chapter = (
                str(blk.get("map_level") or "") == "全章"
                or "全章" in rec["title"]
                or "导图" in rec["title"]
            )
            if is_chapter:
                chapter_maps.append(rec)
            else:
                scope_key = str(blk.get("scope") or "").strip()
                if scope_key:
                    _register_section_map(chap, scope_key, rec)
                if sec:
                    _register_section_map(chap, sec, rec)
                if rec.get("title"):
                    _register_section_map(chap, rec["title"], rec)
                section_maps_ordered.append(rec)
        elif btype in {"knowledge", "summary_knowledge"} and sec:
            section_k_cards.setdefault(sec, []).append(rec)
        elif btype == "usage_method" and sec:
            section_u_cards.setdefault(sec, []).append(rec)

    def _section_link_for(rec: dict[str, Any]) -> str | None:
        chap = rec.get("chapter_heading") or ""
        sec = (rec.get("section_heading") or "").strip()
        if not sec:
            return None
        mrec = section_map_by_exact_chap.get((chap, sec))
        if mrec is None:
            norm = _normalize_section_key(sec)
            if norm:
                mrec = section_map_by_norm_chap.get((chap, norm))
        if mrec is None:
            exact_cands = section_map_by_exact_all.get(sec) or []
            if len(exact_cands) == 1:
                mrec = exact_cands[0]
        if mrec is None:
            norm = _normalize_section_key(sec)
            norm_cands = section_map_by_norm_all.get(norm) or [] if norm else []
            if len(norm_cands) == 1:
                mrec = norm_cands[0]
        if mrec and mrec["id"] != rec["id"]:
            return f"[[{mrec['rel_path']}]]"
        if profile.allow_lesson_chain and not is_textbook_mode:
            bid = rec.get("block", {}).get("block_id")
            if bid and bid in block_lesson_rel:
                return f"[[{block_lesson_rel[bid]}]]"
            return f"[[组织层/{resolved_system_name}.md#{sec}]]"
        return None

    is_textbook_mode = profile.book_type == "textbook"

    # Pass 1.7: Plan formal textbook hierarchy (`知识串联/`, `题型/按章节分类/`, per-chapter `组织层/<章名>.md`)
    # when `profile.allow_lesson_chain` is True.
    block_lesson_rel: dict[str, str] = {}
    lesson_units: list[dict[str, Any]] = []
    exercise_groups: list[dict[str, Any]] = []
    org_entries: list[dict[str, Any]] = []
    chapter_order: list[str] = []
    preface_org_entries: list[dict[str, Any]] = []
    org_file_rel = f"组织层/{resolved_system_name}.md"
    if profile.allow_lesson_chain:
        cur_chap = ""
        cur_sec = ""
        cur_sec_is_exercise = False
        cur_sec_is_summary = False
        cur_sec_is_extension = False
        cur_sec_is_reading = False
        cur_sub = ""
        practice_closed_current_lesson = False
        lesson_seq_after_practice = 0
        lesson_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
        ex_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        last_lesson_in_sec: dict[tuple[str, str], dict[str, Any]] = {}
        cur_instr_sec_key: tuple[str, str] | None = None
        seen_org_keys: set[tuple[str, str, str]] = set()
        used_lesson_paths: set[str] = set()
        used_ex_paths: set[str] = set()

        def _ensure_chapter_slot(chap: str) -> None:
            if chap and chap not in chapter_order:
                chapter_order.append(chap)

        def _append_org_entry(entry: dict[str, Any]) -> None:
            entry_chap = cur_chap
            entry["chapter"] = entry_chap
            if entry_chap:
                _ensure_chapter_slot(entry_chap)
                org_entries.append(entry)
            else:
                preface_org_entries.append(entry)

        def _ensure_org_heading(level: int, title: str) -> None:
            key = (cur_chap, f"h{level}", title)
            if title and key not in seen_org_keys:
                seen_org_keys.add(key)
                _append_org_entry({"type": "heading", "level": level, "title": title})

        for item in book_sequence:
            if item["type"] == "heading":
                hlevel = int(item["level"])
                htitle = item["title"]
                if hlevel == 2:
                    practice_closed_current_lesson = False
                    lesson_seq_after_practice = 0
                    if _EXERCISE_HEADING_RE.match(htitle) or _SUMMARY_UNIT_HEADING_RE.match(htitle) or _EXTENSION_UNIT_HEADING_RE.match(htitle):
                        cur_sec = htitle
                        cur_sec_is_exercise = bool(_EXERCISE_HEADING_RE.match(htitle))
                        cur_sec_is_summary = bool(_SUMMARY_UNIT_HEADING_RE.match(htitle))
                        cur_sec_is_extension = bool(_EXTENSION_UNIT_HEADING_RE.match(htitle))
                        cur_sec_is_reading = htitle.startswith("阅读与思考")
                        if cur_sec_is_summary or cur_sec_is_extension:
                            cur_instr_sec_key = None
                        cur_sub = ""
                        _ensure_org_heading(3, htitle)
                    elif cur_chap and re.match(r"^\d+\s+", htitle):
                        cur_sec = htitle
                        cur_sec_is_exercise = False
                        cur_sec_is_summary = False
                        cur_sec_is_extension = False
                        cur_sec_is_reading = False
                        cur_sub = ""
                        cur_instr_sec_key = (cur_chap, cur_sec)
                        _ensure_org_heading(3, htitle)
                    else:
                        cur_chap = htitle
                        cur_sec = ""
                        cur_sec_is_exercise = False
                        cur_sec_is_summary = False
                        cur_sec_is_extension = False
                        cur_sec_is_reading = False
                        cur_sub = ""
                        cur_instr_sec_key = None
                        _ensure_org_heading(2, htitle)
                elif hlevel == 3:
                    if _EXERCISE_HEADING_RE.match(htitle):
                        # Inline exercise group (e.g. `随堂练习（1.1-第1组）` or `练习`)
                        ex_key = (cur_chap or "未分章", htitle)
                        is_inline_practice = (
                            not (cur_sec_is_summary or cur_sec_is_extension)
                            and (bool(_INLINE_PRACTICE_HEADING_RE.match(htitle)) or htitle.startswith(("随堂练习", "课后练习", "练习")))
                        )
                        if ex_key not in ex_by_key:
                            ex_dir = f"题型/按章节分类/{resolved_system_name}/{sanitize_filename(cur_chap or '未分章', max_len=60)}"
                            ex_stem = sanitize_filename(htitle, max_len=60)
                            ex_rel = f"{ex_dir}/{ex_stem}.md"
                            idx = 2
                            while ex_rel in used_ex_paths:
                                ex_rel = f"{ex_dir}/{ex_stem}（{idx}）.md"
                                idx += 1
                            used_ex_paths.add(ex_rel)
                            ex_obj = {
                                "chapter": cur_chap or "未分章",
                                "section": cur_sec,
                                "title": htitle,
                                "rel_path": ex_rel,
                                "is_lesson_practice": is_inline_practice,
                                "items": [],
                            }
                            ex_by_key[ex_key] = ex_obj
                            exercise_groups.append(ex_obj)
                            if cur_instr_sec_key and cur_instr_sec_key in last_lesson_in_sec:
                                lobj = last_lesson_in_sec[cur_instr_sec_key]
                                target_list = lobj["lesson_practice_rels"] if is_inline_practice else lobj["exercise_rels"]
                                if ex_rel not in target_list:
                                    target_list.append(ex_rel)
                            _append_org_entry({"type": "embed", "title": htitle, "rel_path": ex_rel, "is_lesson_practice": is_inline_practice})
                        if is_inline_practice:
                            practice_closed_current_lesson = True
                        cur_sub = htitle
                        item["_inline_exercise_key"] = ex_key
                    elif _SUMMARY_UNIT_HEADING_RE.match(htitle) or _EXTENSION_UNIT_HEADING_RE.match(htitle):
                        cur_sec = htitle
                        cur_sec_is_exercise = False
                        cur_sec_is_summary = bool(_SUMMARY_UNIT_HEADING_RE.match(htitle))
                        cur_sec_is_extension = bool(_EXTENSION_UNIT_HEADING_RE.match(htitle))
                        cur_sec_is_reading = htitle.startswith("阅读与思考")
                        cur_sub = ""
                        practice_closed_current_lesson = False
                        _ensure_org_heading(3, htitle)
                    elif cur_sec_is_exercise:
                        cur_sub = htitle
                        ex_key = (cur_chap or "未分章", cur_sec)
                        if ex_key in ex_by_key:
                            ex_by_key[ex_key]["items"].append({"type": "subheading", "title": htitle})
                    else:
                        cur_sec = htitle
                        cur_sec_is_exercise = False
                        cur_sec_is_summary = False
                        cur_sec_is_extension = False
                        cur_sec_is_reading = False
                        cur_sub = ""
                        practice_closed_current_lesson = False
                        lesson_seq_after_practice = 0
                        cur_instr_sec_key = (cur_chap or "未分章", cur_sec)
                        _ensure_org_heading(3, htitle)
                elif hlevel == 4:
                    cur_sub = htitle
                    if cur_sec_is_exercise:
                        ex_key = (cur_chap or "未分章", cur_sec)
                        if ex_key in ex_by_key:
                            ex_by_key[ex_key]["items"].append({"type": "subheading", "title": htitle})
                continue

            bid = item["block_id"]
            rec = block_records.get(bid)
            if not rec:
                continue
            btype = rec["block_type"]
            blk = rec["block"]
            chap_name = cur_chap or "未分章"

            if btype == "question":
                q_role = _infer_question_role(
                    blk,
                    book_type=profile.book_type,
                    has_paired_answer=bool(rec.get("answer_recs")),
                    section_heading=cur_sub or cur_sec,
                    title=rec["title"],
                )
                if q_role == "exercise" or cur_sec_is_exercise:
                    ex_title = cur_sub if (not cur_sec_is_exercise and cur_sub and _EXERCISE_HEADING_RE.match(cur_sub)) else (cur_sec or "练习")
                    is_inline_practice = not cur_sec_is_exercise and bool(
                        re.match(r"^(?:随堂练习|课后练习|练习)", ex_title)
                    )
                    ex_key = (chap_name, ex_title)
                    if ex_key not in ex_by_key:
                        ex_dir = f"题型/按章节分类/{resolved_system_name}/{sanitize_filename(chap_name, max_len=60)}"
                        ex_stem = sanitize_filename(ex_title, max_len=60)
                        ex_rel = f"{ex_dir}/{ex_stem}.md"
                        idx = 2
                        while ex_rel in used_ex_paths:
                            ex_rel = f"{ex_dir}/{ex_stem}（{idx}）.md"
                            idx += 1
                        used_ex_paths.add(ex_rel)
                        ex_obj = {
                            "chapter": chap_name,
                            "section": cur_sec,
                            "title": ex_title,
                            "rel_path": ex_rel,
                            "is_lesson_practice": is_inline_practice,
                            "items": [],
                        }
                        ex_by_key[ex_key] = ex_obj
                        exercise_groups.append(ex_obj)
                        if cur_instr_sec_key and cur_instr_sec_key in last_lesson_in_sec:
                            lobj = last_lesson_in_sec[cur_instr_sec_key]
                            target_list = lobj["lesson_practice_rels"] if is_inline_practice else lobj["exercise_rels"]
                            if ex_rel not in target_list:
                                target_list.append(ex_rel)
                        _append_org_entry({"type": "embed", "title": ex_title, "rel_path": ex_rel, "is_lesson_practice": is_inline_practice})
                    ex_by_key[ex_key]["items"].append({"type": "card", "id": rec["id"], "rel_path": rec["rel_path"], "title": rec["title"]})
                    if is_inline_practice:
                        practice_closed_current_lesson = True
                    continue

            # Chapter opener cards (before first H2 instructional/summary section) stay in `组织层/`
            if not cur_sec:
                _append_org_entry({"type": "embed", "title": rec["title"], "rel_path": rec["rel_path"]})
                continue

            # Section-intro (D6) stays at the start of the section in 组织层/ and feeds the first lesson
            is_section_intro = str(blk.get("placement") or "").strip().lower() == "section-intro"

            is_whole_source = (
                cur_sec_is_reading
                or str(blk.get("presentation") or "").strip().lower() == "whole-source"
                or btype == "reading_unit"
            )
            if cur_sec_is_summary or cur_sec_is_extension or is_whole_source:
                l_title = f"{cur_sec}（学习单元）"
                l_dir = f"知识串联/{resolved_system_name}/{sanitize_filename(chap_name, max_len=60)}"
                l_key = (chap_name, cur_sec, l_title)
            else:
                explicit_lesson = str(blk.get("lesson_title") or "").strip()
                if explicit_lesson:
                    l_title = explicit_lesson
                    if practice_closed_current_lesson:
                        prev_l = last_lesson_in_sec.get(cur_instr_sec_key) if cur_instr_sec_key else None
                        if prev_l is None or prev_l["title"] != explicit_lesson:
                            practice_closed_current_lesson = False
                elif practice_closed_current_lesson:
                    lesson_seq_after_practice += 1
                    l_title = f"{cur_sec}（续课{lesson_seq_after_practice}）"
                    practice_closed_current_lesson = False
                else:
                    l_title = cur_sec
                l_dir = (
                    f"知识串联/{resolved_system_name}/"
                    f"{sanitize_filename(chap_name, max_len=60)}/"
                    f"{sanitize_filename(cur_sec, max_len=60)}"
                )
                l_key = (chap_name, cur_sec, l_title)

            if l_key not in lesson_by_key:
                l_stem = sanitize_filename(l_title, max_len=60)
                l_rel = f"{l_dir}/{l_stem}.md"
                idx = 2
                while l_rel in used_lesson_paths:
                    l_rel = f"{l_dir}/{l_stem}（{idx}）.md"
                    idx += 1
                used_lesson_paths.add(l_rel)
                l_obj = {
                    "chapter": chap_name,
                    "section": cur_sec,
                    "title": l_title,
                    "is_summary": cur_sec_is_summary,
                    "is_extension": cur_sec_is_extension or is_whole_source,
                    "is_whole_source": is_whole_source,
                    "whole_source_parts": [],
                    "rel_path": l_rel,
                    "block_ids": [],
                    "card_rels": [],
                    "knowledge_ids": [],
                    "lesson_practice_rels": [],
                    "exercise_rels": [],
                }
                lesson_by_key[l_key] = l_obj
                lesson_units.append(l_obj)
                if cur_instr_sec_key and not (cur_sec_is_summary or cur_sec_is_extension or is_whole_source):
                    last_lesson_in_sec[cur_instr_sec_key] = l_obj
                _append_org_entry({"type": "embed", "title": l_title, "rel_path": l_rel})

            l_obj = lesson_by_key[l_key]
            l_obj["block_ids"].append(bid)
            if is_section_intro and l_obj["card_rels"]:
                l_obj["card_rels"].insert(0, (rec["rel_path"], rec["title"], btype))
            else:
                l_obj["card_rels"].append((rec["rel_path"], rec["title"], btype))
            if is_whole_source and blk.get("markdown"):
                l_obj["whole_source_parts"].append((rec["rel_path"], str(blk["markdown"]).strip()))
            if btype == "knowledge":
                l_obj["knowledge_ids"].append(rec["id"])
            block_lesson_rel[bid] = l_obj["rel_path"]

        # Link section-level exercises (e.g. `习题 1.1` / `习题 1.2`) to lessons in the same section number
        for ex_obj in exercise_groups:
            m_ex = re.match(r"^习题\s*\d+\.(\d+)", ex_obj["title"])
            if not m_ex:
                continue
            sec_num = m_ex.group(1)
            for l_obj in lesson_units:
                if l_obj["chapter"] == ex_obj["chapter"] and re.match(rf"^{re.escape(sec_num)}\s+", l_obj["section"]):
                    if ex_obj["rel_path"] not in l_obj["exercise_rels"]:
                        l_obj["exercise_rels"].append(ex_obj["rel_path"])

    # Auto-infer `引出知识点` for leading pre-knowledge problems in regular textbook lessons
    auto_problem_motivates: dict[str, list[str]] = {}
    if is_textbook_mode:
        rel_to_bid = {r["rel_path"]: b for b, r in block_records.items() if r.get("rel_path")}
        for l_obj in lesson_units:
            if l_obj.get("is_summary") or l_obj.get("is_extension") or l_obj.get("is_whole_source"):
                continue
            first_k_idx = next((i for i, (_, _, bt) in enumerate(l_obj["card_rels"]) if bt == "knowledge"), None)
            if first_k_idx is None:
                continue
            first_k_rel = l_obj["card_rels"][first_k_idx][0]
            for c_rel, _, bt in l_obj["card_rels"][:first_k_idx]:
                if bt == "problem":
                    pb = rel_to_bid.get(c_rel)
                    if pb:
                        auto_problem_motivates.setdefault(pb, []).append(f"[[{first_k_rel}]]")

    # Index cross-links from tips / deep_understanding / usage_method / conventions / fun_knowledge onto knowledge cards
    k_tips: dict[str, list[str]] = {}
    k_deep: dict[str, list[str]] = {}
    k_usage: dict[str, list[str]] = {}
    k_conventions: dict[str, list[str]] = {}
    k_fun: dict[str, list[str]] = {}
    for bid, rec in block_records.items():
        btype = rec["block_type"]
        related = list(rec["block"].get("related_block_ids") or [])
        if btype == "usage_method":
            related.extend(rec["block"].get("applied_knowledge_ids") or [])
        for rbid in related:
            target = block_records.get(rbid)
            if not target or target["block_type"] not in {"knowledge", "summary_knowledge"}:
                continue
            link_val = f"[[{rec['rel_path']}]]"
            if btype == "tip":
                k_tips.setdefault(rbid, []).append(link_val)
            elif btype == "deep_understanding":
                k_deep.setdefault(rbid, []).append(link_val)
            elif btype == "usage_method":
                k_usage.setdefault(rbid, []).append(link_val)
            elif btype == "convention":
                k_conventions.setdefault(rbid, []).append(link_val)
            elif btype == "fun_knowledge":
                k_fun.setdefault(rbid, []).append(link_val)

    def _resolve_k_links(block_ids: list[str] | None) -> tuple[list[str], list[str]]:
        ids: list[str] = []
        links: list[str] = []
        for rbid in block_ids or []:
            target = block_records.get(rbid)
            if target and target["block_type"] in {"knowledge", "summary_knowledge"}:
                if target["id"] not in ids:
                    ids.append(target["id"])
                    links.append(f"[[{target['rel_path']}]]")
        return ids, links

    def _resolve_any_links(block_ids: list[str] | None) -> list[str]:
        links: list[str] = []
        for rbid in block_ids or []:
            target = block_records.get(rbid)
            if target and target.get("rel_path"):
                val = f"[[{target['rel_path']}]]"
                if val not in links:
                    links.append(val)
        return links

    # Pass 2: Build card YAML + bodies (plus optional derived concepts/formulas/focus cards)
    derived_records: list[dict[str, Any]] = []
    derived_cf_by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for blk in stitched:
        bid = blk["block_id"]
        rec = block_records.get(bid)
        if not rec:
            continue
        btype = rec["block_type"]
        kind = rec["kind"]
        body = clean_pure_body(blk.get("markdown", ""), source_label)

        if btype == "knowledge":
            inline_targets: list[tuple[str, str]] = []
            if effective_extract_derived:
                for sub_key, sub_type, prefix in (
                    ("derived_concepts", "concept", "概念-"),
                    ("derived_formulas", "formula", "公式-"),
                ):
                    for item in blk.get(sub_key) or []:
                        ctitle = sanitize_filename(
                            strip_known_prefix(str(item.get("title") or "").strip(), ("概念-", "公式-", "概念：", "公式："))
                        )
                        cbody = clean_pure_body(str(item.get("markdown") or "").strip(), source_label)
                        if not ctitle or not cbody:
                            continue
                        dedup_key = (sub_type, ctitle)
                        if dedup_key not in derived_cf_by_key:
                            cid = make_local_id("LC", f"{source_label}:{sub_type}:{ctitle}")
                            crel = _unique_rel_path(CONTAINER_DIRS[sub_type], f"{prefix}{ctitle}", used_paths)
                            cf_rec = {
                                "id": cid,
                                "kind": "concept_formula",
                                "subtype": sub_type,
                                "title": ctitle,
                                "rel_path": crel,
                                "yaml": {
                                    "id": cid,
                                    "kind": "concept_formula",
                                    "title": ctitle,
                                    "来源": [source_label],
                                },
                                "body": cbody,
                                "source_knowledge_id": rec["id"],
                                "is_physical": False,
                            }
                            derived_cf_by_key[dedup_key] = cf_rec
                            derived_records.append(cf_rec)
                        else:
                            cf_rec = derived_cf_by_key[dedup_key]
                        anchor = str(item.get("inline_anchor") or ctitle).strip()
                        inline_targets.append((anchor, _relative_link(rec["rel_path"], cf_rec["rel_path"])))

                for conv_item in blk.get("derived_conventions") or []:
                    vtitle = sanitize_filename(
                        strip_known_prefix(str(conv_item.get("title") or "").strip(), ("约定-", "约定与规定-", "约定："))
                    )
                    vbody = clean_pure_body(str(conv_item.get("markdown") or "").strip(), source_label)
                    if not vtitle or not vbody:
                        continue
                    vid = make_local_id("LR", f"{rec['id']}:convention:{vtitle}")
                    vrel = _unique_rel_path(CONTAINER_DIRS["convention"], f"约定-{vtitle}", used_paths)
                    v_yaml: dict[str, Any] = {
                        "id": vid,
                        "kind": "convention",
                        "title": vtitle,
                        "类别": str(conv_item.get("category") or "符号与规定").strip(),
                        "来源": [source_label],
                        "来源知识点": [f"[[{rec['rel_path']}]]"],
                    }
                    if not is_textbook_mode:
                        v_sec = _section_link_for(rec)
                        if v_sec:
                            v_yaml["所属小节"] = v_sec
                    if conv_item.get("convention_type"):
                        v_yaml["约定类型"] = str(conv_item["convention_type"]).strip()
                    derived_records.append(
                        {
                            "id": vid,
                            "kind": "convention",
                            "subtype": "convention",
                            "title": vtitle,
                            "rel_path": vrel,
                            "yaml": v_yaml,
                            "body": vbody,
                            "source_knowledge_id": rec["id"],
                            "is_physical": False,
                        }
                    )
                    k_conventions.setdefault(bid, []).append(f"[[{vrel}]]")
                    if conv_item.get("inline_anchor"):
                        inline_targets.append(
                            (str(conv_item["inline_anchor"]).strip(), _relative_link(rec["rel_path"], vrel))
                        )

                if not direct_only:
                    focus_text = clean_pure_body(
                        str(blk.get("focus_summary") or blk.get("learning_objective") or rec["title"]).strip(),
                        source_label,
                    )
                    focus_text = " ".join(line.strip() for line in focus_text.splitlines() if line.strip())
                    hid = make_local_id("LH", f"{rec['id']}:focus")
                    hrel = _unique_rel_path(CONTAINER_DIRS["focus"], f"重点-{rec['title']}", used_paths)
                    derived_records.append(
                        {
                            "id": hid,
                            "kind": "focus",
                            "subtype": "focus",
                            "title": rec["title"],
                            "rel_path": hrel,
                            "yaml": {
                                "id": hid,
                                "kind": "focus",
                                "title": rec["title"],
                                "knowledge_id": rec["id"],
                                "知识点": f"[[{rec['rel_path']}]]",
                            },
                            "body": focus_text,
                            "source_knowledge_id": rec["id"],
                            "is_physical": False,
                        }
                    )

            for anchor, rel_target in inline_targets:
                body = insert_safe_inline_link(body, anchor, rel_target)
            for ia in blk.get("inline_anchors") or []:
                if not isinstance(ia, dict):
                    continue
                t_rec = block_records.get(str(ia.get("target_block_id") or ""))
                if not t_rec or not t_rec.get("rel_path"):
                    continue
                body = insert_safe_inline_link(
                    body,
                    str(ia.get("anchor") or ia.get("anchor_text") or ""),
                    _relative_link(rec["rel_path"], t_rec["rel_path"]),
                    anchor_scope=str(ia.get("anchor_scope") or "prose"),
                )

            yaml_data: dict[str, Any] = {
                "id": rec["id"],
                "kind": "knowledge",
                "title": rec["title"],
                "knowledge_number": rec["knowledge_number"],
                "learning_objective": str(blk.get("learning_objective") or f"掌握{rec['title']}的核心内容与应用。").strip(),
            }
            if not is_textbook_mode:
                yaml_data["knowledge_role"] = "explanatory"
                sec_link = _section_link_for(rec)
                if sec_link:
                    yaml_data["所属小节"] = sec_link
            prereqs = blk.get("prerequisites") or []
            if prereqs:
                yaml_data["先修知识"] = list(prereqs)
            if k_conventions.get(bid):
                yaml_data["约定与规定"] = sorted(set(k_conventions[bid]))
            if k_tips.get(bid):
                yaml_data["小提示"] = sorted(set(k_tips[bid]))
            if k_deep.get(bid):
                yaml_data["二次理解"] = sorted(set(k_deep[bid]))
            if k_usage.get(bid):
                yaml_data["使用方法"] = sorted(set(k_usage[bid]))
            if k_fun.get(bid):
                yaml_data["趣味知识"] = sorted(set(k_fun[bid]))

        elif btype == "summary_knowledge":
            yaml_data = {
                "id": rec["id"],
                "kind": "summary_knowledge",
                "title": rec["title"],
                "learning_objective": str(blk.get("learning_objective") or f"系统梳理并总结{rec['title']}的核心要点。").strip(),
                "来源": [source_label],
            }
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            if blk.get("summarizes"):
                yaml_data["summarizes"] = list(blk["summarizes"])
            if k_conventions.get(bid):
                yaml_data["约定与规定"] = sorted(set(k_conventions[bid]))
            if k_tips.get(bid):
                yaml_data["小提示"] = sorted(set(k_tips[bid]))
            if k_deep.get(bid):
                yaml_data["二次理解"] = sorted(set(k_deep[bid]))
            if k_usage.get(bid):
                yaml_data["使用方法"] = sorted(set(k_usage[bid]))
            if k_fun.get(bid):
                yaml_data["趣味知识"] = sorted(set(k_fun[bid]))

        elif btype == "usage_method":
            k_src_ids = list(blk.get("applied_knowledge_ids") or []) + list(blk.get("related_block_ids") or [])
            _, app_k_links = _resolve_k_links(k_src_ids)
            yaml_data = {
                "id": rec["id"],
                "kind": kind,
                "title": rec["title"],
                "原栏目": str(blk.get("source_column") or "关键能力拓展").strip(),
                "类别": str(blk.get("category") or "解题方法").strip(),
                "应用知识点": app_k_links,
                "来源": [source_label],
            }
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            tags = blk.get("tags") or []
            if tags:
                yaml_data["tags"] = [str(t).strip() for t in tags if str(t).strip()]

        elif btype == "deep_understanding":
            _, src_k_links = _resolve_k_links(blk.get("related_block_ids"))
            all_rel = _resolve_any_links(blk.get("related_block_ids"))
            yaml_data = {
                "id": rec["id"],
                "kind": "deep_understanding",
                "title": rec["title"],
                "原栏目": str(blk.get("source_column") or "深度剖析").strip(),
                "类别": str(blk.get("category") or "二次理解").strip(),
                "来源": [source_label],
                "来源知识点": src_k_links,
            }
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            if all_rel and set(all_rel) != set(src_k_links):
                yaml_data["关联卡片"] = all_rel
            tags = blk.get("tags") or []
            if tags:
                yaml_data["tags"] = [str(t).strip() for t in tags if str(t).strip()]

        elif btype == "knowledge_map":
            _, rel_k_links = _resolve_k_links(blk.get("related_block_ids"))
            is_chapter = rec in chapter_maps
            yaml_data = {
                "id": rec["id"],
                "kind": kind,
                "title": rec["title"],
                "图谱层级": str(blk.get("map_level") or ("全章" if is_chapter else "小节")).strip(),
                "类型": "知识图谱",
                "来源": [source_label],
            }
            scope_val = str(blk.get("scope") or rec.get("section_heading") or "").strip()
            if scope_val:
                yaml_data["覆盖范围"] = scope_val
            if rel_k_links:
                yaml_data["相关知识点"] = rel_k_links
            tags = blk.get("tags") or []
            if tags:
                yaml_data["tags"] = [str(t).strip() for t in tags if str(t).strip()]

        elif btype == "problem":
            _, motiv_links = _resolve_k_links(blk.get("motivates_block_ids"))
            if not motiv_links and is_textbook_mode and auto_problem_motivates.get(bid):
                motiv_links = sorted(set(auto_problem_motivates[bid]))
            _, rel_links = _resolve_k_links(blk.get("related_block_ids"))
            yaml_data = {
                "id": rec["id"],
                "kind": "problem",
                "title": rec["title"],
                "引出知识点": motiv_links,
                "来源": [source_label],
            }
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            if rel_links:
                yaml_data["相关知识点"] = rel_links

        elif btype in {"tip", "convention", "fun_knowledge"}:
            _, src_k_links = _resolve_k_links(blk.get("related_block_ids"))
            all_rel = _resolve_any_links(blk.get("related_block_ids"))
            default_cat = {"tip": "教材点拨", "convention": "符号与规定", "fun_knowledge": "数学应用与拓展"}[btype]
            yaml_data = {
                "id": rec["id"],
                "kind": kind,
                "title": rec["title"],
                "类别": str(blk.get("category") or default_cat).strip(),
                "来源": [source_label],
                "来源知识点": src_k_links,
            }
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            if btype == "tip" and blk.get("source_column"):
                yaml_data["原栏目"] = str(blk["source_column"]).strip()
            if all_rel and set(all_rel) != set(src_k_links):
                yaml_data["关联卡片"] = all_rel
            tags = blk.get("tags") or []
            if tags:
                yaml_data["tags"] = [str(t).strip() for t in tags if str(t).strip()]

        elif btype in {"concept", "formula"}:
            yaml_data = {
                "id": rec["id"],
                "kind": "concept_formula",
                "title": rec["title"],
                "来源": [source_label],
            }

        elif btype == "question":
            rel_bids = list(blk.get("related_block_ids") or [])
            k_ids, k_links = _resolve_k_links(rel_bids)
            u_links: list[str] = []
            for rbid in rel_bids:
                target = block_records.get(rbid)
                if target and target["block_type"] == "usage_method":
                    u_link = f"[[{target['rel_path']}]]"
                    if u_link not in u_links:
                        u_links.append(u_link)
                    u_blk = target["block"]
                    uk_ids, uk_links = _resolve_k_links(
                        list(u_blk.get("applied_knowledge_ids") or []) + list(u_blk.get("related_block_ids") or [])
                    )
                    for kid, klink in zip(uk_ids, uk_links):
                        if kid not in k_ids:
                            k_ids.append(kid)
                            k_links.append(klink)
            ans_recs = rec.get("answer_recs") or []
            ans_ids = [a["id"] for a in ans_recs]
            sol_status = "provided" if ans_ids else "not-in-source"
            q_role = _infer_question_role(
                blk,
                book_type=profile.book_type,
                has_paired_answer=bool(ans_ids),
                section_heading=rec.get("subsection_heading") or rec.get("section_heading") or "",
                title=rec["title"],
            )
            yaml_data = {
                "id": rec["id"],
                "kind": "question",
                "title": rec["title"],
                "subject_code": subject_code,
                "question_role": q_role,
                "answer_ids": ans_ids,
                "solution_status": sol_status,
                "knowledge_points": k_ids,
                "knowledge_point_scopes": [],
                "相关知识点": k_links,
                "chapter_classifications": [],
                "question_type_classifications": [],
                "来源": [source_label],
            }
            _, motiv_k_links = _resolve_k_links(blk.get("motivates_block_ids"))
            if motiv_k_links:
                yaml_data["引出知识点"] = motiv_k_links
            if u_links:
                yaml_data["相关使用方法"] = u_links
            sec_link = _section_link_for(rec)
            if sec_link:
                yaml_data["所属小节"] = sec_link
            for ia in blk.get("inline_anchors") or []:
                if not isinstance(ia, dict):
                    continue
                t_rec = block_records.get(str(ia.get("target_block_id") or ""))
                if not t_rec or not t_rec.get("rel_path"):
                    continue
                body = insert_safe_inline_link(
                    body,
                    str(ia.get("anchor") or ia.get("anchor_text") or ""),
                    _relative_link(rec["rel_path"], t_rec["rel_path"]),
                    anchor_scope=str(ia.get("anchor_scope") or "prose"),
                )
            for arec in ans_recs:
                ans_rel = _relative_link(rec["rel_path"], arec["rel_path"])
                body = (body.rstrip() + "\n" + f"![]({format_md_path(ans_rel)})").strip()

        elif btype == "answer":
            qrec = block_records.get(blk.get("pair_with_block_id") or "")
            if not qrec:
                qrec = next(
                    (r for r in block_records.values() if r["block_type"] == "question" and r["id"] == rec["question_id"]),
                    None,
                )
            ans_title = f"{qrec['title']}·解析" if qrec else rec["title"]
            if is_textbook_mode:
                yaml_data = {
                    "id": rec["id"],
                    "kind": "answer",
                    "subject_code": subject_code,
                    "question_id": rec["question_id"],
                    "来源": [source_label],
                }
            else:
                yaml_data = {
                    "id": rec["id"],
                    "kind": "answer",
                    "title": ans_title,
                    "subject_code": subject_code,
                    "question_id": rec["question_id"],
                    "来源": [source_label],
                }
                if qrec:
                    yaml_data["所属例题"] = f"[[{qrec['rel_path']}]]"
                sec_link = _section_link_for(rec)
                if sec_link:
                    yaml_data["所属小节"] = sec_link
            for ia in blk.get("inline_anchors") or []:
                if not isinstance(ia, dict):
                    continue
                t_rec = block_records.get(str(ia.get("target_block_id") or ""))
                if not t_rec or not t_rec.get("rel_path"):
                    continue
                body = insert_safe_inline_link(
                    body,
                    str(ia.get("anchor") or ia.get("anchor_text") or ""),
                    _relative_link(rec["rel_path"], t_rec["rel_path"]),
                    anchor_scope=str(ia.get("anchor_scope") or "prose"),
                )
            body = wrap_answer_callout(body, source_label, textbook_style=is_textbook_mode)

        else:
            # Open content-defined custom card
            _, rel_k_links = _resolve_k_links(blk.get("related_block_ids"))
            yaml_data = {
                "id": rec["id"],
                "kind": kind,
                "title": rec["title"],
                "来源": [source_label],
            }
            if blk.get("category"):
                yaml_data["类别"] = str(blk["category"]).strip()
            if blk.get("tags"):
                yaml_data["tags"] = [str(t).strip() for t in blk["tags"] if str(t).strip()]
            if rel_k_links:
                yaml_data["相关知识点"] = rel_k_links

        # Merge open content-defined custom_properties onto any card
        _merge_custom_properties(yaml_data, blk.get("custom_properties"), kind)
        if is_textbook_mode and kind == "knowledge":
            for noisy_key in ("知识属性", "来源类型", "knowledge_role"):
                yaml_data.pop(noisy_key, None)

        cards_to_write.append(
            {
                "id": rec["id"],
                "kind": kind,
                "block_type": btype,
                "title": rec["title"],
                "rel_path": rec["rel_path"],
                "yaml": yaml_data,
                "body": body,
                "is_physical": True,
                "pages": blk["pages"],
                "bboxes": blk["bboxes"],
                "source_block_ids": blk["source_block_ids"],
                "figures": blk.get("figures", []),
            }
        )

    for drec in derived_records:
        cards_to_write.append(
            {
                "id": drec["id"],
                "kind": drec["kind"],
                "block_type": drec["subtype"],
                "title": drec["title"],
                "rel_path": drec["rel_path"],
                "yaml": drec["yaml"],
                "body": drec["body"],
                "is_physical": False,
                "source_knowledge_id": drec["source_knowledge_id"],
                "pages": [],
                "bboxes": [],
                "source_block_ids": [],
                "figures": [],
            }
        )

    # Write all flat card files
    for card in cards_to_write:
        dest = book_dir / card["rel_path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        fm = serialize_frontmatter(card["yaml"], YAML_KEY_ORDER.get(card["kind"]))
        content = f"{fm}\n\n{card['body'].strip()}\n"
        dest.write_text(content, encoding="utf-8")

    # Emit single root book-order Markdown file (<book_title>.md)
    book_md_name = f"{sanitize_filename(book_title, max_len=100)}.md"
    book_md_path = book_dir / book_md_name
    if not (profile.allow_lesson_chain and (lesson_units or exercise_groups or org_entries)):
        book_fm = serialize_frontmatter(
            {
                "id": make_local_id("BOOK", f"{source_label}:{book_title}"),
                "kind": "book_index",
                "title": book_title,
                "book_type": profile.book_type,
                "来源": [source_label],
                "source_order_preserved": True,
                "link_style": link_style,
                "book_index_mode": book_index_mode,
                "physical_cards": sum(1 for item in book_sequence if item["type"] == "card"),
                "total_cards": len(cards_to_write),
            }
        )
        book_lines = [book_fm, "", f"# {book_title}", ""]
        if book_index_mode == "details":
            preface_items: list[dict[str, Any]] = []
            chapter_groups: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
            for item in book_sequence:
                if item["type"] == "heading" and item["level"] == 2:
                    chapter_groups.append((item, []))
                elif chapter_groups:
                    chapter_groups[-1][1].append(item)
                else:
                    preface_items.append(item)

            for item in preface_items:
                if item["type"] == "heading":
                    book_lines.append(f"{'#' * item['level']} {item['title']}")
                    book_lines.append("")
                else:
                    book_lines.append(_format_book_entry(item["rel_path"], item["title"], link_style))
                    book_lines.append("")

            for h_item, body_items in chapter_groups:
                book_lines.append(f"## {h_item['title']}")
                book_lines.append("")
                card_cnt = sum(1 for it in body_items if it["type"] == "card")
                if body_items:
                    book_lines.append("<details>")
                    book_lines.append(f"<summary>展开本章内容（{card_cnt} 张卡片）</summary>")
                    book_lines.append("")
                    for item in body_items:
                        if item["type"] == "heading":
                            book_lines.append(f"{'#' * item['level']} {item['title']}")
                            book_lines.append("")
                        else:
                            book_lines.append(_format_book_entry(item["rel_path"], item["title"], link_style))
                            book_lines.append("")
                    book_lines.append("</details>")
                    book_lines.append("")
        else:
            for item in book_sequence:
                if item["type"] == "heading":
                    hashes = "#" * item["level"]
                    book_lines.append(f"{hashes} {item['title']}")
                    book_lines.append("")
                else:
                    book_lines.append(_format_book_entry(item["rel_path"], item["title"], link_style))
                    book_lines.append("")
        book_md_path.write_text("\n".join(book_lines).rstrip() + "\n", encoding="utf-8")

    # Collect Q/A pairing diagnostics (cross-shard boundary gaps)
    worked_examples_without_answer = [
        {
            "id": c["id"],
            "title": c["title"],
            "rel_path": c["rel_path"],
            "pages": c["pages"],
            "source_block_ids": c["source_block_ids"],
        }
        for c in cards_to_write
        if c["kind"] == "question"
        and c["yaml"].get("question_role") == "worked-example"
        and c["yaml"].get("solution_status") == "not-in-source"
    ]
    pairing_audit = {
        "worked_examples_without_answer_count": len(worked_examples_without_answer),
        "worked_examples_without_answer": worked_examples_without_answer,
        "orphan_answers_count": len(orphan_answers),
        "orphan_answers": orphan_answers,
    }

    # Emit textbook structure (`知识串联/`, `题型/按章节分类/`, per-chapter `组织层/<章名>.md`) when allowed
    textbook_structure: dict[str, Any] | None = None
    if profile.allow_lesson_chain and (lesson_units or exercise_groups or org_entries):
        # Index derived conventions attached to physical knowledge blocks so lessons embed them too
        derived_convs_by_kid: dict[str, list[dict[str, Any]]] = {}
        for drec in derived_records:
            if drec.get("subtype") == "convention":
                derived_convs_by_kid.setdefault(drec["source_knowledge_id"], []).append(drec)

        rec_by_rel: dict[str, dict[str, Any]] = {
            r["rel_path"]: r for r in block_records.values() if r.get("rel_path")
        }
        k_obj_by_id: dict[str, str] = {
            c["id"]: str(c["yaml"].get("learning_objective") or "").strip()
            for c in cards_to_write
            if c["kind"] == "knowledge"
        }
        attached_lesson_practice_rels: set[str] = set()
        ex_to_lessons: dict[str, list[str]] = {}
        whole_source_card_rels: list[str] = []

        emitted_lessons: list[str] = []
        eligible_lessons: list[str] = []
        for l_obj in lesson_units:
            l_rel = l_obj["rel_path"]
            l_path = book_dir / l_rel
            l_path.parent.mkdir(parents=True, exist_ok=True)
            is_ext = bool(l_obj.get("is_extension") or l_obj.get("is_summary"))
            is_whole = bool(l_obj.get("is_whole_source"))
            org_role = "summary-unit" if l_obj.get("is_summary") else ("extension-unit" if l_obj.get("is_extension") else "lesson-unit")
            org_anchor = f"[[{org_file_rel}#{l_obj['section']}]]" if l_obj.get("section") else f"[[{org_file_rel}]]"
            l_objs_texts = [k_obj_by_id[kid] for kid in l_obj["knowledge_ids"] if k_obj_by_id.get(kid)]
            if l_objs_texts:
                lesson_lo = " ".join(l_objs_texts[:2])
                if len(l_objs_texts) > 2:
                    lesson_lo = f"{lesson_lo.rstrip('。')}等。"
            else:
                lesson_lo = f"完成「{l_obj['title']}」相关探究、例题与练习。"
            l_yaml: dict[str, Any] = {
                "local_id": make_local_id("lesson", f"{resolved_system_name}:{l_obj['chapter']}:{l_obj['section']}:{l_obj['title']}"),
                "node_type": "organizer",
                "view": "knowledge",
                "organizer_role": org_role,
                "system_name": resolved_system_name,
                "source": source_label,
                "title": l_obj["title"],
                "learning_objective": lesson_lo,
                "knowledge_local_ids": l_obj["knowledge_ids"],
                "所属组织": [org_anchor],
            }
            if is_ext:
                l_yaml["canvas_eligible"] = False
            if is_whole:
                l_yaml["presentation"] = "whole-source"
            if l_obj.get("lesson_practice_rels"):
                l_yaml["相关练习组织"] = [f"[[{er}]]" for er in l_obj["lesson_practice_rels"]]
                for er in l_obj["lesson_practice_rels"]:
                    attached_lesson_practice_rels.add(er)
                    ex_to_lessons.setdefault(er, []).append(f"[[{l_rel}]]")
            if l_obj["exercise_rels"]:
                l_yaml["相关练习组织（范围关联）"] = [f"[[{er}]]" for er in l_obj["exercise_rels"]]
                for er in l_obj["exercise_rels"]:
                    ex_to_lessons.setdefault(er, []).append(f"[[{l_rel}]]")
            lines = [serialize_frontmatter(l_yaml), "", f"# {l_obj['title']}", ""]
            if is_whole and l_obj.get("whole_source_parts"):
                rewritten_parts: list[str] = []
                for src_card_rel, part_md in l_obj["whole_source_parts"]:
                    whole_source_card_rels.append(src_card_rel)
                    src_parent = Path(src_card_rel).parent.as_posix()
                    def _rewrite_ws_img(m: re.Match[str], _sp: str = src_parent) -> str:
                        alt, raw_att = m.group(1), m.group(2)
                        rel_att = _relative_link(l_rel, f"{_sp}/{raw_att}")
                        return f"![{alt}]({format_md_path(rel_att)})"
                    rewritten_parts.append(
                        re.sub(r"!\[([^\]]*)\]\((attachments/[^)]+)\)", _rewrite_ws_img, part_md)
                    )
                lines.append("\n\n".join(rewritten_parts))
                lines.append("")
            else:
                # Partition into leading pre-knowledge problems vs main exposition in original reading order
                first_non_prob = next(
                    (i for i, (_, _, bt) in enumerate(l_obj["card_rels"]) if bt != "problem"),
                    len(l_obj["card_rels"]),
                )
                intro_items = l_obj["card_rels"][:first_non_prob]
                main_items = l_obj["card_rels"][first_non_prob:]
                if intro_items:
                    lines.append("## 情境引入与思考")
                    lines.append("")
                    for c_rel, _, _ in intro_items:
                        rel_to_card = _relative_link(l_rel, c_rel)
                        lines.append(f"![]({format_md_path(rel_to_card)})")
                        lines.append("")
                if main_items:
                    lines.append("## 知识讲解")
                    lines.append("")
                    prev_sub_kind = ""
                    for c_rel, c_title, c_btype in main_items:
                        if c_btype == "knowledge":
                            lines.append(f"### {c_title}")
                            lines.append("")
                            prev_sub_kind = "knowledge"
                        elif c_btype == "problem":
                            if prev_sub_kind != "problem":
                                lines.append("### 后置问题")
                                lines.append("")
                            prev_sub_kind = "problem"
                        elif c_btype == "question":
                            if prev_sub_kind != "question":
                                lines.append("### 例题")
                                lines.append("")
                            prev_sub_kind = "question"
                        else:
                            prev_sub_kind = c_btype
                        rel_to_card = _relative_link(l_rel, c_rel)
                        lines.append(f"![]({format_md_path(rel_to_card)})")
                        lines.append("")
                        if c_btype == "knowledge":
                            rec_match = rec_by_rel.get(c_rel)
                            if rec_match:
                                for conv_rec in derived_convs_by_kid.get(rec_match["id"], []):
                                    conv_rel = _relative_link(l_rel, conv_rec["rel_path"])
                                    lines.append(f"![]({format_md_path(conv_rel)})")
                                    lines.append("")
                if l_obj.get("lesson_practice_rels"):
                    lines.append("## 本节练习")
                    lines.append("")
                    for pr_rel in l_obj["lesson_practice_rels"]:
                        rel_to_pr = _relative_link(l_rel, pr_rel)
                        lines.append(f"![]({format_md_path(rel_to_pr)})")
                        lines.append("")
            l_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            emitted_lessons.append(l_rel)
            if not is_ext:
                eligible_lessons.append(l_rel)

        emitted_exercises: list[str] = []
        for ex_obj in exercise_groups:
            if not ex_obj["items"]:
                continue
            ex_rel = ex_obj["rel_path"]
            ex_path = book_dir / ex_rel
            ex_path.parent.mkdir(parents=True, exist_ok=True)
            member_ids = [
                it.get("id") or (rec_by_rel[it["rel_path"]]["id"] if it["rel_path"] in rec_by_rel else "")
                for it in ex_obj["items"]
                if it["type"] == "card"
            ]
            member_ids = [mid for mid in member_ids if mid]
            ex_yaml: dict[str, Any] = {
                "local_id": make_local_id("exercise", f"{resolved_system_name}:{ex_obj['chapter']}:{ex_obj['title']}"),
                "node_type": "organizer",
                "view": "question",
                "organizer_role": "source-exercise-page",
                "system_name": resolved_system_name,
                "source": source_label,
                "title": ex_obj["title"],
                "source_order_preserved": True,
                "classification_dimension": "source_group",
                "member_atom_ids": member_ids,
                "所属组织": [f"[[{org_file_rel}#{ex_obj['chapter']}]]"],
            }
            rel_k_orgs = sorted(set(ex_to_lessons.get(ex_rel, [])))
            if rel_k_orgs:
                ex_yaml["相关知识组织"] = rel_k_orgs
            lines = [serialize_frontmatter(ex_yaml), ""]
            for it in ex_obj["items"]:
                if it["type"] == "subheading":
                    lines.append(f"## {it['title']}")
                    lines.append("")
                else:
                    rel_to_q = _relative_link(ex_rel, it["rel_path"])
                    lines.append(f"![]({format_md_path(rel_to_q)})")
                    lines.append("")
            ex_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            emitted_exercises.append(ex_rel)

        # Emit single-file organization entry `组织层/<resolved_system_name>.md`
        # AND clean full-book reader at root `<book_title>.md` (skipping inline `随堂练习` duplicates)
        emitted_ex_set = set(emitted_exercises)
        org_path = book_dir / org_file_rel
        org_path.parent.mkdir(parents=True, exist_ok=True)
        org_yaml: dict[str, Any] = {
            "local_id": f"org:{resolved_system_name}",
            "node_type": "organization-layer",
            "system_name": resolved_system_name,
            "source": source_label,
            "title": resolved_system_name,
        }
        org_lines = [serialize_frontmatter(org_yaml), "", f"# {source_label}", ""]
        root_fm = serialize_frontmatter(
            {
                "local_id": f"reader:{resolved_system_name}:book-root",
                "node_type": "book-reader",
                "organizer_role": "full-book-reader",
                "system_name": resolved_system_name,
                "source": source_label,
                "title": book_title,
                "chapter_count": len(chapter_order),
            }
        )
        root_lines = [root_fm, "", f"# {book_title}", ""]
        for ent in preface_org_entries + org_entries:
            if ent["type"] == "heading":
                h_lvl = max(2, min(4, int(ent["level"])))
                org_lines.append(f"{'#' * h_lvl} {ent['title']}")
                org_lines.append("")
                root_lvl = max(1, min(3, h_lvl - 1))
                root_lines.append(f"{'#' * root_lvl} {ent['title']}")
                root_lines.append("")
            else:
                target_rel = ent["rel_path"]
                if target_rel.startswith("题型/") and target_rel not in emitted_ex_set:
                    continue
                if ent.get("is_lesson_practice") and target_rel in attached_lesson_practice_rels:
                    continue
                rel_to_ent = _relative_link(org_file_rel, target_rel)
                org_lines.append(f"![{ent['title']}]({format_md_path(rel_to_ent)})")
                org_lines.append("")
                root_lines.append(f"![{ent['title']}]({format_md_path(target_rel)})")
                root_lines.append("")
        org_path.write_text("\n".join(org_lines).rstrip() + "\n", encoding="utf-8")
        book_md_path.write_text("\n".join(root_lines).rstrip() + "\n", encoding="utf-8")

        # Audit lesson granularity lower bound:
        # every inline practice group must close at least 1 regular lesson (no single lesson swallows >=2 practices);
        # upper bound is unbounded (lessons with 0 practices are explicitly allowed).
        sec_lesson_counts: Counter[tuple[str, str]] = Counter()
        sec_practice_counts: Counter[tuple[str, str]] = Counter()
        multi_practice_lessons: list[dict[str, Any]] = []
        total_regular_lessons = 0
        total_inline_practices = 0
        for l_obj in lesson_units:
            if l_obj.get("is_summary") or l_obj.get("is_extension") or l_obj.get("is_whole_source"):
                continue
            total_regular_lessons += 1
            skey = (l_obj["chapter"], l_obj["section"])
            sec_lesson_counts[skey] += 1
            p_rels = [pr for pr in (l_obj.get("lesson_practice_rels") or []) if pr in emitted_ex_set]
            if len(p_rels) >= 2:
                multi_practice_lessons.append(
                    {
                        "lesson": l_obj["rel_path"],
                        "title": l_obj["title"],
                        "practice_count": len(p_rels),
                        "practices": p_rels,
                    }
                )
        for ex_obj in exercise_groups:
            if not ex_obj.get("is_lesson_practice") or ex_obj["rel_path"] not in emitted_ex_set:
                continue
            if ex_obj["rel_path"] not in attached_lesson_practice_rels:
                continue
            total_inline_practices += 1
            sec_practice_counts[(ex_obj["chapter"], ex_obj["section"])] += 1
        under_split_sections = []
        for skey in sorted(set(sec_lesson_counts) | set(sec_practice_counts)):
            lc = sec_lesson_counts.get(skey, 0)
            pc = sec_practice_counts.get(skey, 0)
            if lc < pc:
                under_split_sections.append(
                    {
                        "chapter": skey[0],
                        "section": skey[1],
                        "lesson_count": lc,
                        "inline_practice_count": pc,
                    }
                )
        granularity_audit = {
            "total_regular_lessons": total_regular_lessons,
            "total_inline_practices": total_inline_practices,
            "multi_practice_lessons": multi_practice_lessons,
            "under_split_sections": under_split_sections,
            "passed": (
                not multi_practice_lessons
                and not under_split_sections
                and total_regular_lessons >= total_inline_practices
            ),
        }

        textbook_structure = {
            "system_name": resolved_system_name,
            "organization_file": org_file_rel,
            "lesson_files": emitted_lessons,
            "eligible_lesson_files": eligible_lessons,
            "exercise_group_files": emitted_exercises,
            "whole_source_card_rels": sorted(set(whole_source_card_rels)),
            "granularity_audit": granularity_audit,
        }

    # Build article_reviews map (used by single-source Canvas builder and Linker)
    article_reviews: dict[str, dict[str, Any]] = {}
    if effective_extract_derived:
        derived_by_kid: dict[str, list[dict[str, Any]]] = {}
        for drec in derived_records:
            derived_by_kid.setdefault(drec["source_knowledge_id"], []).append(drec)
        for c in cards_to_write:
            if c["kind"] != "knowledge":
                continue
            kid = c["id"]
            dlist = derived_by_kid.get(kid, [])
            focus_rec = next((d for d in dlist if d.get("subtype") == "focus"), None)
            concept_recs = [
                {"id": d["id"], "subtype": d.get("subtype"), "title": d["title"], "path": d["rel_path"]}
                for d in dlist
                if d.get("subtype") in {"concept", "formula"}
            ]
            # Also include derived_concepts/formulas that were deduplicated to an earlier card
            orig_rec = next((r for r in block_records.values() if r.get("id") == kid), None)
            if orig_rec:
                for sub_key, sub_type in (("derived_concepts", "concept"), ("derived_formulas", "formula")):
                    for item in orig_rec["block"].get(sub_key) or []:
                        pfx = ("概念-", "概念：") if sub_type == "concept" else ("公式-", "公式：")
                        ctitle = sanitize_filename(strip_known_prefix(str(item.get("title") or "").strip(), pfx))
                        existing_cf = derived_cf_by_key.get((sub_type, ctitle))
                        if existing_cf and not any(cr["path"] == existing_cf["rel_path"] for cr in concept_recs):
                            concept_recs.append(
                                {"id": existing_cf["id"], "subtype": sub_type, "title": existing_cf["title"], "path": existing_cf["rel_path"]}
                            )
            entry: dict[str, Any] = {
                "knowledge_id": kid,
                "title": c["title"],
                "path": c["rel_path"],
                "concepts": concept_recs,
            }
            if focus_rec:
                entry["focus"] = {"id": focus_rec["id"], "title": focus_rec["title"], "path": focus_rec["rel_path"]}
            article_reviews[kid] = entry

    # Build manifest & report
    book_meta_path = work_dir / "book-meta.json"
    source_pdf_sha256: str | None = None
    if book_meta_path.is_file():
        try:
            bm = read_json(book_meta_path)
            pdf_p = Path(str(bm.get("pdf_path") or ""))
            if pdf_p.is_file():
                source_pdf_sha256 = sha256_bytes(pdf_p.read_bytes())
        except Exception:
            source_pdf_sha256 = None

    counts_by_type = Counter(c["block_type"] for c in cards_to_write)
    source_short_label = make_source_short_label(source_label, book_title)
    folder_counts = Counter(Path(c["rel_path"]).parts[0] for c in cards_to_write if Path(c["rel_path"]).parts)
    standard_top_dirs = {
        "讲解性知识点", "知识点", "总结性知识点", "二次理解", "使用方法", "知识图谱",
        "概念或公式", "约定与规定", "小提示", "问题袋", "趣味知识", "习题",
    }
    category_inventory = {
        folder: {"count": cnt, "is_standard": folder in standard_top_dirs}
        for folder, cnt in sorted(folder_counts.items())
    }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "book_title": book_title,
        "source_label": source_label,
        "source_short_label": source_short_label,
        "knowledge_role": profile.knowledge_role,
        "subject_code": subject_code,
        "source_pdf_sha256": source_pdf_sha256,
        "canvas_included": False,
        "canvas_files": [],
        "canvas_file_hashes": {},
        "link_style": link_style,
        "book_index_mode": book_index_mode,
        "book_profile": profile.to_dict(),
        "profile_resolution": profile_meta,
        "series_template": series_template_meta,
        "textbook_structure": textbook_structure,
        "article_reviews": article_reviews,
        "extract_derived": effective_extract_derived,
        "direct_summaries_only": direct_only,
        "adaptation_report": adaptation_report,
        "pairing_audit": pairing_audit,
        "category_inventory": category_inventory,
        "book_index_file": book_md_name,
        "stats": {
            "raw_blocks": len(raw_blocks),
            "stitched_blocks": len(stitched),
            "cross_page_merges": len(raw_blocks) - len(stitched),
            "total_cards": len(cards_to_write),
            "physical_cards_in_book_order": sum(1 for item in book_sequence if item["type"] == "card"),
            "derived_cards": len(derived_records),
            "cropped_figures": len(cropped_assets),
            "counts_by_type": dict(counts_by_type),
        },
        "alias_map": alias_map,
        "book_sequence": book_sequence,
        "cards": [
            {
                "id": c["id"],
                "kind": c["kind"],
                "block_type": c["block_type"],
                "title": c["title"],
                "rel_path": c["rel_path"],
                "is_physical": c["is_physical"],
                "content_sha256": sha256_bytes(c["body"].strip().encode("utf-8")),
                **(
                    {"question_fingerprint": question_fingerprint(c["body"])}
                    if c["kind"] == "question"
                    else {}
                ),
                "pages": c["pages"],
                "bboxes": c["bboxes"],
                "source_block_ids": c["source_block_ids"],
                "figures": c["figures"],
            }
            for c in cards_to_write
        ],
    }
    if grouping_digest:
        manifest["grouping_sha256"] = grouping_digest
    write_json(work_dir / "cardification-manifest.json", manifest)

    # Optionally build single-source L1-L4 Canvas for formal textbooks (book-canvas-builder)
    canvas_summary: dict[str, Any] | None = None
    has_eligible_lessons = bool(textbook_structure and textbook_structure.get("eligible_lesson_files"))
    effective_build_canvas = (
        (profile.allow_canvas and has_eligible_lessons)
        if build_canvas is None
        else (bool(build_canvas) and profile.allow_canvas and has_eligible_lessons)
    )
    if effective_build_canvas:
        import time as _time
        from common import sha256_file
        from canvas_updater import build_full_scope_canvases

        canvas_backup_dir = work_dir / "backups" / f"source-canvas-{_time.time_ns()}"
        canvas_summary = build_full_scope_canvases(
            book_dir,
            resolved_system_name,
            output_dir=".",
            apply=True,
            backup_dir=canvas_backup_dir,
            layout_spec=canvas_layout_spec,
        )
        canvas_root = book_dir / "canvas"
        canvas_files = (
            sorted(p.relative_to(book_dir).as_posix() for p in canvas_root.rglob("*.canvas") if p.is_file())
            if canvas_root.is_dir()
            else []
        )
        canvas_hashes = {rel: sha256_file(book_dir / rel) for rel in canvas_files}
        manifest["canvas_included"] = bool(canvas_files)
        manifest["canvas_files"] = canvas_files
        manifest["canvas_file_hashes"] = canvas_hashes
        write_json(work_dir / "cardification-manifest.json", manifest)

    report_lines = [
        f"# Book Cardification 报告：{book_title}",
        "",
        f"- **来源标签**：{source_label}",
        f"- **书籍策略类别**：`{profile.book_type}`（{profile.display_name}；判定来源：`{profile_meta.get('source')}`）",
        f"- **衍生卡片拆分**：`{'开启' if effective_extract_derived else '关闭（按书型精简）'}`",
        f"- **原书顺序总入口**：`{book_md_name}`（链接模式：`{link_style}`）",
        f"- **原始视觉块数**：{manifest['stats']['raw_blocks']}（跨页自动缝合 {manifest['stats']['cross_page_merges']} 处）",
        f"- **总卡片数**：{manifest['stats']['total_cards']}（原书物理主干卡 {manifest['stats']['physical_cards_in_book_order']} + 衍生伴生卡 {manifest['stats']['derived_cards']}）",
        f"- **高清裁剪配图数**：{manifest['stats']['cropped_figures']}",
        "",
        "## 自适应分类与升格记录",
        "",
        f"- 自动识别并归入 `知识图谱/`：{adaptation_report['knowledge_maps_detected']} 张",
        f"- 自动升格/归入 `二次理解/`：{adaptation_report['deep_understanding_blocks']} 张",
    ]
    for col, info in adaptation_report.get("promoted_columns", {}).items():
        report_lines.append(f"- 高频栏目自动升格：`{col}`（{info['count']} 次）→ `{info['promoted_to_folder']}/`")
    for ccat in adaptation_report.get("custom_categories", []):
        report_lines.append(f"- 内容自定义分类：`{ccat['folder']}/`（`kind: {ccat['kind']}`）")

    report_lines.extend(
        [
            "",
            "## 例题与解析配对体检",
            "",
            f"- 缺失绑定解析的例题（`worked-example` / `not-in-source`）：{pairing_audit['worked_examples_without_answer_count']} 题",
            f"- 未能配对的孤立解析（`orphan_answers`）：{pairing_audit['orphan_answers_count']} 条",
        ]
    )
    for item in worked_examples_without_answer[:20]:
        report_lines.append(f"  - 未配对例题：`{item['id']}` {item['title']}（页码 {item['pages']}）")
    for item in orphan_answers[:20]:
        report_lines.append(f"  - 孤立解析：`{item['id']}` {item['title']}（页码 {item['pages']}）")

    report_lines.extend(
        [
            "",
            "## 各类卡片分布",
            "",
            "| 切分类型 | 数量 |",
            "| :--- | ---: |",
        ]
    )
    for btype, cnt in sorted(counts_by_type.items()):
        report_lines.append(f"| {BLOCK_TYPE_LABELS.get(btype, btype)} (`{btype}`) | {cnt} |")
    if textbook_structure:
        canvas_note = (
            f"已生成单源 L1–L4 Canvas（{len(manifest.get('canvas_files') or [])} 张）"
            if manifest.get("canvas_included")
            else "未生成 Canvas"
        )
        report_lines.extend(
            [
                "",
                f"## 正式教材组织结构（{canvas_note}）",
                "",
                f"- **体系名称**：`{textbook_structure['system_name']}`",
                f"- **组织层入口**：`{textbook_structure['organization_file']}`",
                f"- **知识串联课时数**：{len(textbook_structure['lesson_files'])} 份（可建图正课 {len(textbook_structure.get('eligible_lesson_files') or [])} 份）",
                f"- **课时颗粒度审核**：`{'passed' if (textbook_structure.get('granularity_audit') or {}).get('passed', True) else 'failed'}`（正课 {(textbook_structure.get('granularity_audit') or {}).get('total_regular_lessons', 0)} ≥ 随堂练习 {(textbook_structure.get('granularity_audit') or {}).get('total_inline_practices', 0)}；上限不限）",
                f"- **章节练习/习题归集**：{len(textbook_structure['exercise_group_files'])} 份",
            ]
        )
        if manifest.get("canvas_files"):
            report_lines.append(f"- **单源画布文件**：{len(manifest['canvas_files'])} 张（位于 `canvas/`，索引 `canvas/索引.md`）")
    if series_template_meta:
        report_lines.append(f"- **复用系列模板**：`{series_template_meta.get('template_id')}`（{series_template_meta.get('series_name')}）")
    report_lines.extend(
        [
            "",
            "## 视觉审计图目录",
            "",
            "- `_cardification/audit-pages/`（每页彩色语义框与配图裁剪区叠加图）",
        ]
    )
    (work_dir / "cardification-report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Emit flat adaptive cards and single book-order Markdown.")
    parser.add_argument("--book-dir", required=True, type=Path)
    parser.add_argument("--book-title", required=True)
    parser.add_argument("--source-label", required=True)
    parser.add_argument("--subject-code", default="070")
    parser.add_argument("--book-type", default="auto")
    parser.add_argument("--processing-plan", type=Path, default=None)
    parser.add_argument("--series-template", type=Path, default=None)
    parser.add_argument("--system-name", default=None)
    parser.add_argument("--link-style", choices=["embed", "link", "wikilink"], default="embed")
    parser.add_argument("--book-index-mode", choices=["flat", "details"], default="flat")
    grp = parser.add_mutually_exclusive_group()
    grp.add_argument("--extract-derived", dest="extract_derived", action="store_true", default=None)
    grp.add_argument("--no-extract-derived", dest="extract_derived", action="store_false")
    parser.add_argument("--skip-overlays", action="store_true")
    parser.add_argument("--no-canvas", action="store_true")
    parser.add_argument("--layout-spec", type=Path, default=None)
    args = parser.parse_args()

    layout_spec = json.loads(args.layout_spec.read_text(encoding="utf-8")) if args.layout_spec else None
    manifest = emit_book_cards(
        args.book_dir,
        book_title=args.book_title,
        source_label=args.source_label,
        subject_code=args.subject_code,
        link_style=args.link_style,
        book_index_mode=args.book_index_mode,
        extract_derived=args.extract_derived,
        book_type=args.book_type,
        processing_plan_path=args.processing_plan,
        series_template_path=args.series_template,
        system_name=args.system_name,
        render_overlays=not args.skip_overlays,
        build_canvas=False if args.no_canvas else None,
        canvas_layout_spec=layout_spec,
    )
    print(json.dumps(manifest["stats"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
