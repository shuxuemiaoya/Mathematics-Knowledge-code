#!/usr/bin/env python3
"""Read-only content and segmentation recall auditor for Mathmap.

Recalls candidate issues for LLM full-context review (never auto-splits content):
1. Swallowed knowledge / questions / next examples inside `习题/解析/A*.md`.
2. `知识点/` purity issues (H1/H2 wrappers, bare activity tags, dangling refs, KaTeX,
   broken images, title-only stubs, missing `concept-ownership/<KID>.json`).
3. `知识串联/` lesson structure issues (loose unextracted prose, missing `情境引入-*` on
   first lesson of a section, unorganized `## 本节练习`, `knowledge_ids` drift vs embeds).
4. `问题袋/` & `教材说明/` issues (misplaced section intros, wrappers, bare tags, KaTeX).
5. `概念或公式/`, `约定与规定/`, `小提示/` contract violations (missing `来源`/`来源知识点`,
   dangling refs, wrappers, KaTeX, broken images).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curator_core import (
    ACTIVITY_HEADING_RAW_RE,
    BARE_ACTIVITY_TAG_RE,
    CONTRIB_BLOCK_RE,
    DANGLING_REF_RE,
    FORBIDDEN_NAV_RE,
    VaultIndex,
    category_of,
    extract_body_links,
    get_yaml_map,
    mask_non_link_spans,
    path_in_scope,
    registered_whole_source_knowledge_ids,
    split_frontmatter,
    validate_katex,
)

SWALLOW_DEF_RE = re.compile(
    r"(?:我们把.{1,40}叫做|下面我们看|一般步骤|基本步骤可以概括为|叫做.{1,20}(?:方程|公式|定理|定义|概念)|简称.{1,15}[（(])"
)
SWALLOW_EXAMPLE_RE = re.compile(r"(?m)^\s*(?:>\s*)?(?:\*\*)?例\s*\d+(?:\*\*)?[\s　：:.]")
SWALLOW_THINK_RE = re.compile(r"(?m)^\s*(?:>\s*)?(?:思考|探究|信息技术应用)\s*$")
ISOLATED_QMARK_RE = re.compile(r"(?m)^\s*(?:>\s*)?[?？]\s*$")
TRAILING_SUB_ITEM_RE = re.compile(
    r"^(?:[（(]\s*\d+\s*[）)]|\d+\s*[.、．)]|[①②③④⑤]|[-*+]\s+)"
)


def _detect_trailing_question_block(body: str) -> str | None:
    """Detect an unextracted activity/thinking question block at the end of a knowledge atom."""
    txt = re.sub(r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$", "\n[FORMULA]\n", (body or "").strip())
    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", txt)
    txt = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"\[\[([^\]]+)\]\]", r"\1", txt)
    paras = [p.strip() for p in re.split(r"\n\s*\n", txt.strip()) if p.strip()]
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return None
    i = len(lines) - 1
    tail_subs: list[str] = []
    while i >= 0 and (TRAILING_SUB_ITEM_RE.match(lines[i]) or lines[i] == "[FORMULA]"):
        tail_subs.append(lines[i])
        i -= 1
    if any(TRAILING_SUB_ITEM_RE.match(x) for x in tail_subs):
        prev = lines[i] if i >= 0 else ""
        if prev.endswith(("？", "?")) or any(
            x.endswith(("？", "?")) and not x.endswith("\\?") for x in tail_subs if x != "[FORMULA]"
        ):
            return "trailing_question_subitems"
    last_ln = lines[-1]
    if last_ln.endswith(("？", "?")) and not last_ln.endswith("\\?"):
        last_para = paras[-1].replace("\n", " ").strip()
        if "。" not in last_para or re.search(
            r"(?:下列.*成立吗|为什么|你能.*吗|请.*)[？?]\s*$", last_para
        ):
            return "trailing_standalone_question"
    return None


SUPERSCRIPT_FOOTNOTE_CUE_RE = re.compile(r"\$\^\{?[①②③④⑤⑥⑦⑧⑨]\}?\$")
FOOTNOTE_EXPLANATION_LINE_RE = re.compile(
    r"(?m)^\s*(?:>\s*)?(?:\$\^?\{?[①②③④⑤⑥⑦⑧⑨]\}?\$|[①②③④⑤⑥⑦⑧⑨])\s*[^\d\s\.\)）]"
)


def _detect_unextracted_footnote_cue(index: VaultIndex, abs_p: Path, body: str) -> str | None:
    """Detect inline superscript footnotes (`$^{①}$`) or unextracted footnote lines needing 概念/小提示 extraction."""
    if FOOTNOTE_EXPLANATION_LINE_RE.search(body):
        return "footnote_explanation_line"
    if SUPERSCRIPT_FOOTNOTE_CUE_RE.search(body):
        linked_cats = {
            category_of(res.rel_to_mathmap)
            for ref in extract_body_links(body)
            for res in [index.resolve_link(abs_p, ref)]
            if res.status == "md" and res.rel_to_mathmap
        }
        if not (linked_cats & {"概念或公式", "小提示", "约定与规定"}):
            return "unlinked_superscript_footnote_term"
    return None


def _collect_target_rels(index: VaultIndex, scopes: list[str] | None, follow_lessons: bool) -> set[str]:
    selected: set[str] = {
        rel for rel in index.md_rels if path_in_scope(rel, scopes, index.output_dir)
    }
    if not scopes or not follow_lessons:
        return selected

    # When scoping to a 知识串联/ chapter or lesson, automatically include all directly
    # embedded/referenced atoms and their answers so the full chapter closure is audited.
    queue = [r for r in selected if category_of(r) == "知识串联"]
    visited: set[str] = set(selected)
    while queue:
        cur = queue.pop()
        abs_p = index.mathmap_root / cur
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        _, body = split_frontmatter(text)
        body = CONTRIB_BLOCK_RE.sub("", body)
        for ref in extract_body_links(body):
            res = index.resolve_link(abs_p, ref)
            if res.status == "md" and res.rel_to_mathmap and res.rel_to_mathmap not in visited:
                cat = category_of(res.rel_to_mathmap)
                if cat in ("知识点", "讲解性知识点", "问题袋", "习题", "习题/解析", "概念或公式", "约定与规定", "小提示"):
                    visited.add(res.rel_to_mathmap)
                    if cat in ("习题", "知识点", "讲解性知识点"):
                        queue.append(res.rel_to_mathmap)
    return visited


def _broken_images(index: VaultIndex, abs_p: Path, body: str) -> list[str]:
    broken: list[str] = []
    for ref in extract_body_links(body):
        if ref.is_embed and not ref.is_wiki:
            res = index.resolve_link(abs_p, ref)
            if res.status == "broken":
                broken.append(ref.target)
    return broken


def _audit_answer(index: VaultIndex, rel: str) -> list[dict[str, Any]]:
    abs_p = index.mathmap_root / rel
    text = abs_p.read_text(encoding="utf-8", errors="ignore")
    _, body = split_frontmatter(text)
    masked = mask_non_link_spans(body)
    signals: list[str] = []
    if SWALLOW_DEF_RE.search(masked):
        signals.append("definition_or_steps_phrase")
    if SWALLOW_EXAMPLE_RE.search(masked):
        signals.append("embedded_next_example")
    if SWALLOW_THINK_RE.search(masked):
        signals.append("embedded_think_or_inquiry_heading")
    if ISOLATED_QMARK_RE.search(masked):
        signals.append("isolated_ocr_question_mark")
    # Check trailing paragraph ending in question mark
    stripped_lines = [ln.lstrip("> ").strip() for ln in masked.splitlines() if ln.lstrip("> ").strip()]
    if stripped_lines and stripped_lines[-1].endswith(("？", "?")) and len(stripped_lines[-1]) >= 6:
        signals.append("trailing_question_sentence")
    katex_err = validate_katex(body)
    if katex_err:
        signals.extend(katex_err)
    bimgs = _broken_images(index, abs_p, body)
    if bimgs:
        signals.append(f"broken_images:{len(bimgs)}")
    if not signals:
        return []
    return [{"file": rel, "signals": signals}]


def _audit_knowledge(index: VaultIndex, rel: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    abs_p = index.mathmap_root / rel
    text = abs_p.read_text(encoding="utf-8", errors="ignore")
    ymap = get_yaml_map(text)
    _, body = split_frontmatter(text)
    stripped = body.strip()
    issues: list[str] = []
    advisories: list[str] = []

    if not stripped:
        issues.append("empty_knowledge_body")
    else:
        lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
        if len(lines) == 1 and lines[0].startswith("# "):
            issues.append("title_only_stub")
        if any(ln.startswith("# ") for ln in lines):
            issues.append("knowledge_has_h1_heading")
        sources = ymap.get("来源")
        # Detect single-source H2 wrapper matching textbook name
        h2_lines = [ln for ln in lines if ln.startswith("## ")]
        if len(h2_lines) == 1 and any(tok in h2_lines[0] for tok in ("人教", "北师大", "高中", "初中", "定义摘录")):
            issues.append("single_source_h2_wrapper")
        if FORBIDDEN_NAV_RE.search(stripped):
            issues.append("forbidden_navigation_heading")
        if BARE_ACTIVITY_TAG_RE.search(stripped):
            issues.append("bare_activity_tag")
        if any(ACTIVITY_HEADING_RAW_RE.match(ln) for ln in lines):
            issues.append("swallowed_activity_heading")
        # Verbatim textbook prose in `知识点/` may legitimately say "像这样..." or end with guided
        # inquiry steps (e.g. `探究与发现`, `阅读与思考`); recall as non-blocking advisories for LLM review.
        if DANGLING_REF_RE.search(mask_non_link_spans(stripped)):
            advisories.append("dangling_reference_candidate")
        trailing_q = _detect_trailing_question_block(stripped)
        if trailing_q:
            advisories.append(f"trailing_unextracted_question:{trailing_q}")
        fn_cue = _detect_unextracted_footnote_cue(index, abs_p, stripped)
        if fn_cue:
            advisories.append(f"unextracted_footnote:{fn_cue}")
        issues.extend(validate_katex(stripped))
        bimgs = _broken_images(index, abs_p, stripped)
        if bimgs:
            issues.append(f"broken_images:{len(bimgs)}")

    kid = str(ymap.get("id") or "")
    if kid and stripped and "title_only_stub" not in issues and kid not in index.concept_ownership:
        issues.append("missing_concept_ownership")

    issue_list = [{"file": rel, "id": kid, "issues": sorted(set(issues))}] if issues else []
    adv_list = [{"file": rel, "id": kid, "advisories": sorted(set(advisories))}] if advisories else []
    return issue_list, adv_list


def _audit_lesson(index: VaultIndex, rel: str) -> list[dict[str, Any]]:
    abs_p = index.mathmap_root / rel
    text = abs_p.read_text(encoding="utf-8", errors="ignore")
    ymap = get_yaml_map(text)
    _, body = split_frontmatter(text)
    clean_body = CONTRIB_BLOCK_RE.sub("", body)
    issues: list[str] = []

    if ymap.get("organizer_role") != "lesson-unit":
        # Check legacy 教材说明/*--G*.md that may be misplaced section intros
        if "教材说明" in Path(rel).parts and "--G" in Path(rel).stem:
            return [{"file": rel, "issues": ["legacy_textbook_note_review_for_section_intro"]}]
        return []

    # 1. Check loose inline prose paragraphs (non-heading, non-embed, non-list-link text)
    loose_lines: list[str] = []
    for raw_ln in clean_body.splitlines():
        ln = raw_ln.strip()
        if not ln or ln.startswith(("#", "<!--", "-->", "---")):
            continue
        if re.fullmatch(r"!\[\[[^\]]+\]\]|!\[[^\]]*\]\([^)]+\)", ln):
            continue
        if re.match(r"^[-*]\s+(?:\[[^\]]+\]\([^)]+\)|\[\[[^\]]+\]\])", ln):
            continue
        if len(ln) >= 20:
            loose_lines.append(ln[:60])
    if loose_lines and registered_whole_source_knowledge_ids(index, rel, ymap, text) is None:
        issues.append(f"loose_inline_prose:{len(loose_lines)}")

    # 2. Check `## 本节练习` is organized into a `题型/` page rather than flat `习题/Q...` embeds
    m_ex = re.search(r"(?m)^##\s+本节练习\s*$", clean_body)
    if m_ex:
        ex_sec = clean_body[m_ex.end():]
        direct_qs = 0
        for ref in extract_body_links(ex_sec):
            res = index.resolve_link(abs_p, ref)
            if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) == "习题":
                direct_qs += 1
        if direct_qs > 0:
            issues.append(f"unorganized_lesson_exercises:{direct_qs}")

    # 3. Check `knowledge_ids` vs actually embedded `知识点/` atoms
    index.load_atom_ids()
    embedded_kids: set[str] = set()
    for ref in extract_body_links(clean_body):
        if ref.is_embed:
            res = index.resolve_link(abs_p, ref)
            if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) in ("知识点", "讲解性知识点"):
                kid = index.rel_to_id.get(res.rel_to_mathmap)
                if kid:
                    embedded_kids.add(kid)
    declared_kids: set[str] = set()
    if isinstance(ymap.get("knowledge_ids"), list):
        declared_kids.update(str(k) for k in ymap["knowledge_ids"] if k)
    elif ymap.get("knowledge_id"):
        declared_kids.add(str(ymap["knowledge_id"]))
    if embedded_kids and not embedded_kids.issubset(declared_kids):
        issues.append(f"embedded_kids_missing_in_yaml:{sorted(embedded_kids - declared_kids)}")

    if ymap.get("unit_role") == "lesson":
        section, level = "", 1
        for line in clean_body.splitlines():
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            if heading:
                new_level = len(heading.group(1))
                if new_level > level + 1:
                    issues.append("teaching_heading_level_jump")
                level = new_level
                if level == 2:
                    section = heading.group(2).strip()
            for ref in extract_body_links(line):
                if not ref.is_embed:
                    continue
                res = index.resolve_link(abs_p, ref)
                if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) in ("知识点", "讲解性知识点"):
                    if section != "知识讲解" or level < 3:
                        issues.append("knowledge_requires_nested_teaching_heading")

    if not issues:
        return []
    return [{"file": rel, "issues": issues, "loose_samples": loose_lines[:3]}]


def _audit_simple_atom(index: VaultIndex, rel: str, cat: str) -> list[dict[str, Any]]:
    abs_p = index.mathmap_root / rel
    text = abs_p.read_text(encoding="utf-8", errors="ignore")
    ymap = get_yaml_map(text)
    _, body = split_frontmatter(text)
    stripped = body.strip()
    issues: list[str] = []

    is_focus = cat == "概念或公式" and (ymap.get("kind") == "focus" or rel.startswith("概念或公式/重点/"))
    sources = ymap.get("来源")
    if is_focus:
        if not ymap.get("knowledge_id"):
            issues.append("focus_missing_knowledge_id")
        if not ymap.get("知识点"):
            issues.append("focus_missing_knowledge_link")
    elif not isinstance(sources, list) or not sources:
        issues.append("missing_sources_list")
    if cat in ("约定与规定", "小提示"):
        sk = ymap.get("来源知识点")
        if not isinstance(sk, list) or not sk:
            issues.append("missing_source_knowledge_links")

    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    if any(ln.startswith("# ") for ln in lines):
        issues.append("atom_has_h1_heading")
    h2_lines = [ln for ln in lines if ln.startswith("## ")]
    # A source activity title on its own problem atom is structured content,
    # unlike a source wrapper or a loose bare activity label. Its typed filename
    # must agree, it must lead substantive content, and no other H2 is exempted.
    activity_title = h2_lines[0][3:].strip() if len(h2_lines) == 1 else ""
    typed_activity_heading = (cat == "问题袋" and ymap.get("kind") == "problem"
        and activity_title in {"思考", "探究", "观察"}
        and Path(rel).stem.startswith(activity_title + "-")
        and bool(lines) and lines.index(h2_lines[0]) < len(lines) - 1)
    if (isinstance(sources, list) and len(sources) == 1 and h2_lines
            and not typed_activity_heading):
        issues.append("single_source_atom_has_h2_heading")
    if FORBIDDEN_NAV_RE.search(stripped):
        issues.append("forbidden_navigation_heading")
    if cat in ("概念或公式", "约定与规定", "小提示") and DANGLING_REF_RE.search(mask_non_link_spans(stripped)):
        issues.append("dangling_reference")
    if cat == "问题袋" and BARE_ACTIVITY_TAG_RE.search(stripped):
        issues.append("problem_has_bare_activity_tag")

    issues.extend(validate_katex(stripped))
    bimgs = _broken_images(index, abs_p, stripped)
    if bimgs:
        issues.append(f"broken_images:{len(bimgs)}")

    if not issues:
        return []
    return [{"file": rel, "category": cat, "issues": sorted(set(issues))}]


def run_content_audit(
    vault: Path,
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    follow_lessons: bool = True,
) -> dict[str, Any]:
    index = VaultIndex(vault, output_dir=output_dir)
    targets = sorted(_collect_target_rels(index, scopes, follow_lessons))

    buckets: dict[str, list[dict[str, Any]]] = {
        "answer_swallowed_candidates": [],
        "knowledge_issues": [],
        "lesson_issues": [],
        "problem_issues": [],
        "concept_issues": [],
        "convention_and_tip_issues": [],
    }
    knowledge_advisories: list[dict[str, Any]] = []
    footnote_advisories: list[dict[str, Any]] = []

    for rel in targets:
        cat = category_of(rel)
        if cat == "习题/解析":
            buckets["answer_swallowed_candidates"].extend(_audit_answer(index, rel))
            abs_p = index.mathmap_root / rel
            _, body = split_frontmatter(abs_p.read_text(encoding="utf-8", errors="ignore"))
            fn_cue = _detect_unextracted_footnote_cue(index, abs_p, body.strip())
            if fn_cue:
                footnote_advisories.append({"file": rel, "category": cat, "cue": fn_cue})
        elif cat == "习题":
            abs_p = index.mathmap_root / rel
            _, body = split_frontmatter(abs_p.read_text(encoding="utf-8", errors="ignore"))
            fn_cue = _detect_unextracted_footnote_cue(index, abs_p, body.strip())
            if fn_cue:
                footnote_advisories.append({"file": rel, "category": cat, "cue": fn_cue})
        elif cat in ("知识点", "讲解性知识点"):
            k_iss, k_adv = _audit_knowledge(index, rel)
            buckets["knowledge_issues"].extend(k_iss)
            knowledge_advisories.extend(k_adv)
            for item in k_adv:
                for adv_code in item.get("advisories", []):
                    if adv_code.startswith("unextracted_footnote:"):
                        footnote_advisories.append({"file": rel, "category": cat, "cue": adv_code.split(":", 1)[1]})
        elif cat == "知识串联":
            buckets["lesson_issues"].extend(_audit_lesson(index, rel))
        elif cat == "问题袋":
            buckets["problem_issues"].extend(_audit_simple_atom(index, rel, cat))
        elif cat == "概念或公式":
            buckets["concept_issues"].extend(_audit_simple_atom(index, rel, cat))
        elif cat in ("约定与规定", "小提示"):
            buckets["convention_and_tip_issues"].extend(_audit_simple_atom(index, rel, cat))

    counts = {k: len(v) for k, v in buckets.items()}
    return {
        "vault": str(vault.resolve()),
        "scopes": scopes or ["(all)"],
        "gate_passed": sum(counts.values()) == 0,
        "follow_lessons": follow_lessons,
        "audited_files": len(targets),
        "summary": counts,
        "advisory_counts": {
            "knowledge_advisories": len(knowledge_advisories),
            "footnote_advisories": len(footnote_advisories),
        },
        "knowledge_advisories": knowledge_advisories,
        "footnote_advisories": footnote_advisories,
        **buckets,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only content & segmentation recall auditor for Mathmap.")
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--scope", action="append", dest="scopes", help="Scope prefix (repeatable)")
    parser.add_argument("--no-follow-lessons", action="store_true", help="Do not follow atoms embedded in scoped lessons")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    result = run_content_audit(
        args.vault,
        scopes=args.scopes,
        output_dir=args.output,
        follow_lessons=not args.no_follow_lessons,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "scopes": result["scopes"],
                "audited_files": result["audited_files"],
                "summary": result["summary"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
