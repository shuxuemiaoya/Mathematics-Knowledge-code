#!/usr/bin/env python3
"""Read-only Canvas auditor for Mathmap.

Checks:
- Forbidden canvases (exercise-tree / 练习 / 作业 / 试卷 / placeholder group-only maps).
- Naming violations (missing `canvas-` prefix, numeric section numbering, stable ID/hash suffixes).
- JSON integrity, duplicate IDs, and dangling edge endpoints.
- Broken file/text links and missing heading anchors inside Canvas nodes.
- Non-group node bounding-box overlaps.
- High-layer purity (`总图`/`一层` keep only navigation nodes with zero `.md` atom links; `二层` follows the minimalist chapter-map contract: zero `group`/`color`/embeds, allowing only L3 Canvas portals, extension/summary `知识串联/`, chapter `复习参考题`, and plain `知识点/` skeleton links from L3).
- Bottom two layers (`三层`/`四层`) skeleton purity (no standalone external `概念或公式/` boxes)
  and in-node focus embed completeness inside `知识点` cards.
- Missing section intro (`情境引入-*`) or whole-section exercise link on L3 canvases.
- Lesson `知识串联/` YAML `canvas` property pointing to missing canvas or shadowed by L3 canvas
  when an L4 canvas exists for the same textbook/title.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canvas_core import (
    VaultIndex,
    category_of,
    extract_body_links,
    extract_canvas_links,
    extract_yaml_links,
    get_yaml_map,
    is_forbidden_canvas_target,
    path_in_scope,
    split_frontmatter,
)

SECTION_NUM_RE = re.compile(r"^canvas-\d+(?:\.\d+)*[\s_-]")
HASH_OR_ID_SUFFIX_RE = re.compile(r"(?:--[A-Za-z0-9]{6,}|--[0-9]{4,}|_[0-9a-f]{8,})$")
SECTION_PRACTICE_SPLIT_RE = re.compile(
    r"(?m)^##\s+(?:本节练习|本节练习与巩固|本课练习|课后练习|练习与巩固|练习)\b"
)
EXTENSION_UNIT_TOKENS = (
    "阅读与思考",
    "科学漫步",
    "小结",
    "回顾与思考",
    "探究与发现",
    "文献阅读",
    "信息技术应用",
    "数学建模",
    "你知道吗",
    "整理与复习",
    "综合实践",
    "数学好玩",
    "总复习",
)


_KP_CATEGORIES: frozenset[str] = frozenset({"知识点", "讲解性知识点"})


def _is_kp_cat(cat: str) -> bool:
    return cat in _KP_CATEGORIES


def _is_extension_organizer_rel(rel: str, index=None) -> bool:
    if category_of(rel) != "知识串联":
        return False
    if index is not None:
        path = index.mathmap_root / rel
        if path.is_file():
            meta = get_yaml_map(path.read_text(encoding="utf-8"))
            if (
                meta.get("canvas_eligible") is False
                or meta.get("presentation") == "whole-source"
                or meta.get("organizer_role") in ("extension-unit", "summary-unit")
            ):
                return True
    return any(tok in Path(rel).stem for tok in EXTENSION_UNIT_TOKENS)


def _is_chapter_review_exercise_rel(rel: str) -> bool:
    return category_of(rel) == "题型" and "复习" in Path(rel).stem


def _is_allowed_l2_md_rel(rel: str, index=None) -> bool:
    return _is_kp_cat(category_of(rel)) or _is_extension_organizer_rel(rel, index) or _is_chapter_review_exercise_rel(rel)


EMBED_SYNTAX_RE = re.compile(r"!\[\[|!\[[^\]]*\]\(")


def _lesson_has_leading_problem(index: VaultIndex, lesson_rel: str) -> bool:
    """Return True if a lesson contains a leading scenario/problem before a KP (not solely post-KP)."""
    lesson_abs = index.mathmap_root / lesson_rel
    text = lesson_abs.read_text(encoding="utf-8", errors="ignore")
    _, body = split_frontmatter(text)
    teaching_body = SECTION_PRACTICE_SPLIT_RE.split(body, maxsplit=1)[0]
    cats: list[str] = []
    for ref in extract_body_links(teaching_body):
        res = index.resolve_link(lesson_abs, ref)
        if res.status == "md" and res.rel_to_mathmap:
            cat = category_of(res.rel_to_mathmap)
            if cat == "知识串联":
                view_yaml = get_yaml_map((index.mathmap_root / res.rel_to_mathmap).read_text(encoding="utf-8", errors="ignore"))
                if view_yaml.get("organizer_role") == "source-exposition-view":
                    cat = "知识点"
            if _is_kp_cat(cat):
                cat = "知识点"
            if cat in ("问题袋", "知识点"):
                cats.append(cat)
    if "问题袋" not in cats:
        return False
    if "知识点" not in cats:
        return True
    first_prob_idx = cats.index("问题袋")
    last_kp_idx = len(cats) - 1 - cats[::-1].index("知识点")
    return first_prob_idx < last_kp_idx


def _build_l4_to_lesson_intro_map(index: VaultIndex) -> dict[str, bool]:
    mapping: dict[str, bool] = {}
    for rel in sorted(index.md_rels):
        if category_of(rel) != "知识串联":
            continue
        abs_p = index.mathmap_root / rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(text)
        has_intro: bool | None = None
        for ref in extract_yaml_links(fm, exclude_keys=set()):
            if ref.source_zone != "yaml:canvas":
                continue
            res = index.resolve_link(abs_p, ref)
            if res.status == "canvas" and res.rel_to_mathmap:
                if has_intro is None:
                    has_intro = _lesson_has_leading_problem(index, rel)
                mapping[res.rel_to_mathmap] = mapping.get(res.rel_to_mathmap, False) or has_intro
    return mapping


def _lesson_has_section_exercise(index: VaultIndex, lesson_rel: str) -> bool:
    """Return True if a lesson links to a section-level 习题/复习 exercise page in YAML."""
    lesson_abs = index.mathmap_root / lesson_rel
    text = lesson_abs.read_text(encoding="utf-8", errors="ignore")
    fm, _ = split_frontmatter(text)
    for ref in extract_yaml_links(fm, exclude_keys=set()):
        if ref.source_zone == "yaml:相关练习组织（范围关联）":
            res = index.resolve_link(lesson_abs, ref)
            if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) == "题型":
                return True
    return False


def _build_l4_to_lesson_exercise_map(index: VaultIndex) -> dict[str, bool]:
    mapping: dict[str, bool] = {}
    for rel in sorted(index.md_rels):
        if category_of(rel) != "知识串联":
            continue
        abs_p = index.mathmap_root / rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(text)
        has_ex: bool | None = None
        for ref in extract_yaml_links(fm, exclude_keys=set()):
            if ref.source_zone != "yaml:canvas":
                continue
            res = index.resolve_link(abs_p, ref)
            if res.status == "canvas" and res.rel_to_mathmap:
                if has_ex is None:
                    has_ex = _lesson_has_section_exercise(index, rel)
                mapping[res.rel_to_mathmap] = mapping.get(res.rel_to_mathmap, False) or has_ex
    return mapping


def _boxes_overlap(a: dict[str, Any], b: dict[str, Any], margin: int = 0) -> bool:
    ax1, ay1 = float(a.get("x", 0)), float(a.get("y", 0))
    ax2, ay2 = ax1 + float(a.get("width", 0)), ay1 + float(a.get("height", 0))
    bx1, by1 = float(b.get("x", 0)), float(b.get("y", 0))
    bx2, by2 = bx1 + float(b.get("width", 0)), by1 + float(b.get("height", 0))
    return not (ax2 + margin <= bx1 or bx2 + margin <= ax1 or ay2 + margin <= by1 or by2 + margin <= ay1)


from subject_profiles import subject_keys, subject_profile, MATH_VIEW_ROOT, MATH_VIEW_MASTER, canvas_parts
GLOBAL_FUSED_CANVAS_RELS = {MATH_VIEW_MASTER} | frozenset("canvas/" + subject_profile(key)["master_canvas"] for key in subject_keys())


def _canvas_level(rel: str, data: dict[str, Any]) -> str:
    if rel in GLOBAL_FUSED_CANVAS_RELS:
        return "全局融合总图"
    mm = data.get("mathmap")
    if isinstance(mm, dict) and mm.get("level"):
        return str(mm["level"])
    parts = canvas_parts(rel)
    if len(parts) >= 2 and parts[0] == "canvas":
        return parts[1]
    if rel == "mathmap.canvas":
        return "总图"
    return "未知"


def audit_single_canvas(
    index: VaultIndex,
    canvas_rel: str,
    l4_intro_map: dict[str, bool] | None = None,
    l4_exercise_map: dict[str, bool] | None = None,
) -> dict[str, Any]:
    abs_p = index.mathmap_root / canvas_rel
    issues: list[dict[str, Any]] = []

    if is_forbidden_canvas_target(canvas_rel):
        issues.append({"code": "forbidden_canvas_path", "detail": canvas_rel})

    stem = Path(canvas_rel).stem
    if canvas_rel not in ("mathmap.canvas", *GLOBAL_FUSED_CANVAS_RELS):
        if not stem.startswith("canvas-"):
            issues.append({"code": "canvas_missing_prefix", "detail": stem})
        if SECTION_NUM_RE.search(stem):
            issues.append({"code": "canvas_name_has_section_number", "detail": stem})
        if HASH_OR_ID_SUFFIX_RE.search(stem):
            issues.append({"code": "canvas_name_has_id_or_hash", "detail": stem})

    try:
        data = json.loads(abs_p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "canvas": canvas_rel,
            "level": "未知",
            "node_count": 0,
            "edge_count": 0,
            "issues": issues + [{"code": "invalid_json", "detail": str(exc)}],
        }

    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    level = _canvas_level(canvas_rel, data)
    lesson_view = canvas_rel.startswith(MATH_VIEW_ROOT + "/")
    is_source_mirror = "来源图谱" in Path(canvas_rel).parts
    from canvas_manifest import reviewed_manual_references
    reviewed_references = reviewed_manual_references(index, abs_p, data)

    # ID uniqueness & endpoint integrity
    node_ids: set[str] = set()
    dup_node_ids: list[str] = []
    for n in nodes:
        nid = str(n.get("id", ""))
        if not nid:
            issues.append({"code": "node_missing_id", "detail": str(n)[:120]})
        elif nid in node_ids:
            dup_node_ids.append(nid)
        else:
            node_ids.add(nid)
    if dup_node_ids:
        issues.append({"code": "duplicate_node_ids", "detail": sorted(set(dup_node_ids))})

    edge_ids: set[str] = set()
    outgoing_edges: dict[str, set[str]] = {}
    for e in edges:
        eid = str(e.get("id", ""))
        if not eid or eid in edge_ids:
            issues.append({"code": "invalid_or_duplicate_edge_id", "detail": eid})
        else:
            edge_ids.add(eid)
        fn, tn = str(e.get("fromNode", "")), str(e.get("toNode", ""))
        if fn not in node_ids or tn not in node_ids:
            issues.append({"code": "dangling_edge_endpoint", "edge_id": eid, "fromNode": fn, "toNode": tn})
        else:
            outgoing_edges.setdefault(fn, set()).add(tn)

    # Detect placeholder group-only canvas (AGENTS.md boundary)
    non_group = [n for n in nodes if n.get("type") != "group"]
    groups = [n for n in nodes if n.get("type") == "group"]
    if groups and not non_group:
        issues.append({"code": "placeholder_group_only_canvas", "detail": len(groups)})

    # Links & semantic inventory
    linked_kps: list[tuple[str, str]] = []  # (node_id, kp_rel)
    node_has_embed_kp: set[str] = set()
    node_has_plain_kp: set[str] = set()
    linked_concepts: set[str] = set()
    node_cats: dict[str, set[str]] = {}
    node_concepts: dict[str, set[str]] = {}
    node_md_rels: dict[str, list[str]] = {}
    linked_l4_canvases: list[str] = []
    has_section_intro = False
    has_section_exercise = False

    for nid, ref in extract_canvas_links(data):
        res = index.resolve_link(abs_p, ref)
        if res.status == "broken":
            issues.append({"code": "broken_canvas_link", "node_id": nid, "raw": ref.raw, "target": res.rel_to_mathmap})
            continue
        if res.status == "canvas" and res.rel_to_mathmap:
            cparts = canvas_parts(res.rel_to_mathmap)
            if len(cparts) >= 3 and cparts[0] == "canvas" and cparts[1] == "四层":
                linked_l4_canvases.append(res.rel_to_mathmap)
            continue
        if res.status == "md" and res.rel_to_mathmap:
            if res.anchor:
                headings = index.get_headings(res.rel_to_mathmap)
                if res.anchor not in headings:
                    issues.append(
                        {
                            "code": "broken_canvas_anchor",
                            "node_id": nid,
                            "target": res.rel_to_mathmap,
                            "anchor": res.anchor,
                        }
                    )
            cat = category_of(res.rel_to_mathmap)
            node_cats.setdefault(nid, set()).add(cat)
            node_md_rels.setdefault(nid, []).append(res.rel_to_mathmap)
            if lesson_view and (_is_kp_cat(cat) or (canvas_rel == MATH_VIEW_MASTER and cat != "知识串联")):
                issues.append({"code": "non_lesson_canvas_target", "node_id": nid, "target": res.rel_to_mathmap})
            if _is_kp_cat(cat):
                linked_kps.append((nid, res.rel_to_mathmap))
                if ref.is_embed:
                    node_has_embed_kp.add(nid)
                else:
                    node_has_plain_kp.add(nid)
            elif cat == "概念或公式":
                linked_concepts.add(res.rel_to_mathmap)
                node_concepts.setdefault(nid, set()).add(res.rel_to_mathmap)
            elif cat == "问题袋":
                has_section_intro = True
            elif cat == "题型" and any(tok in Path(res.rel_to_mathmap).stem for tok in ("习题", "复习", "练一练", "练习", "巩固与应用")):
                has_section_exercise = True

    if lesson_view:
        for nid, cats in node_cats.items():
            if "总结性知识点" in cats and "知识串联" not in cats:
                issues.append({"code": "standalone_summary", "node_id": nid})
        if level == "四层" and not any("知识串联" in cats for cats in node_cats.values()):
            issues.append({"code": "missing_lesson_target"})

    # On L3 section maps, a pure embedded foundational-KP card (`![[Mathmap/知识点/...]]` without `[[...]]`)
    # that connects downstream into the section's KP DAG serves as an explicit premise intro (e.g. 1.5),
    # and does not require repeating an extra in-node 重点 embed.
    l3_embedded_kp_premise_nodes: set[str] = set()
    if level == "三层" and not is_source_mirror:
        kp_node_ids = {nid for nid, _ in linked_kps}
        for nid in node_has_embed_kp - node_has_plain_kp:
            if outgoing_edges.get(nid, set()) & kp_node_ids:
                l3_embedded_kp_premise_nodes.add(nid)
                has_section_intro = True

    # Non-group node overlap check (skip huge master canvas O(N^2) only if > 800 nodes; still fast in Python < 0.3s for <= 800)
    if len(non_group) <= 600:
        overlaps: list[tuple[str, str]] = []
        for i in range(len(non_group)):
            for j in range(i + 1, len(non_group)):
                if _boxes_overlap(non_group[i], non_group[j]):
                    overlaps.append((str(non_group[i].get("id", "")), str(non_group[j].get("id", ""))))
                    if len(overlaps) >= 20:
                        break
            if len(overlaps) >= 20:
                break
        if overlaps:
            issues.append({"code": "node_overlaps", "count": len(overlaps), "pairs": overlaps[:10]})

    # High-layer purity:
    # - 总图/一层: pure navigation nodes only (zero .md atom links/embeds).
    # - 二层 (minimalist chapter map): allows plain 知识点/ skeleton links (from L3), extension/summary
    #   知识串联/ links, and chapter 复习参考题 entry; forbids 概念或公式/重点/问题袋/普通习题, embeds,
    #   group frames, and decorative node colors.
    if level in ("总图", "一层", "二层") and not is_source_mirror:
        forbidden_atoms = [
            {"node_id": nid, "target": rel}
            for nid, rels in sorted(node_md_rels.items())
            for rel in rels
            if not (level == "二层" and (_is_allowed_l2_md_rel(rel, index) or (lesson_view and category_of(rel) == "知识串联")))
        ]
        if forbidden_atoms:
            issues.append(
                {
                    "code": "higher_layer_forbidden_atom_link",
                    "count": len(forbidden_atoms),
                    "items": forbidden_atoms[:15],
                }
            )
        if level == "二层":
            embed_nodes = [
                str(n.get("id", ""))
                for n in nodes
                if n.get("type") == "text" and EMBED_SYNTAX_RE.search(str(n.get("text", "")))
            ]
            if embed_nodes:
                issues.append(
                    {
                        "code": "l2_embed_forbidden",
                        "count": len(embed_nodes),
                        "node_ids": embed_nodes[:15],
                    }
                )
            deco_items = [
                {"node_id": str(n.get("id", "")), "reason": "group" if n.get("type") == "group" else f"color:{n.get('color')}"}
                for n in nodes
                if n.get("type") == "group" or n.get("color")
            ]
            if deco_items:
                issues.append(
                    {
                        "code": "l2_non_minimal_decoration",
                        "count": len(deco_items),
                        "items": deco_items[:15],
                    }
                )

    # Bottom two layers (三层/四层): skeleton-only external nodes + in-node focus embed inside 知识点 nodes
    if level in ("三层", "四层") and not is_source_mirror:
        standalone_concepts = [
            {"node_id": nid, "concept": crel}
            for nid, cats in sorted(node_cats.items())
            if "概念或公式" in cats and not (lesson_view and "知识串联" in cats) and not (_KP_CATEGORIES | {"实验", "物理模型"}).intersection(cats) and nid not in reviewed_references
            for crel in sorted(node_concepts.get(nid, set()))
        ]
        if standalone_concepts:
            issues.append(
                {
                    "code": "standalone_concept_card_forbidden",
                    "count": len(standalone_concepts),
                    "items": standalone_concepts[:15],
                }
            )

        index.load_atom_ids()
        missing_focus: list[dict[str, str]] = []
        for nid, kp_rel in linked_kps:
            if nid in l3_embedded_kp_premise_nodes:
                continue
            kid = index.rel_to_id.get(kp_rel)
            if not kid:
                continue
            direct = _summary_policy.embeds(index, kid)
            if direct is not None:
                text = next(str(n.get("text", "")) for n in nodes if str(n.get("id")) == nid)
                actual = [line.split("|")[0].removeprefix("![[").removesuffix("]]").removesuffix(".md")
                          for line in text.splitlines() if line.startswith("![[") and "/总结性知识点/" in line]
                expected = [index.output_dir + "/" + d["rel"].removesuffix(".md") for d in direct]
                if actual != expected or "/重点/" in text:
                    issues.append({"code": "direct_summary_mismatch", "node_id": nid, "knowledge": kp_rel})
                continue
            innode = node_concepts.get(nid, set())
            focus_item = index.focus_ownership.get(kid)
            focus_rel = ""
            if isinstance(focus_item, dict) and focus_item.get("path"):
                fp = str(focus_item["path"])
                focus_rel = (
                    fp[len(index.output_dir) + 1:]
                    if index.output_dir not in ("", ".") and fp.startswith(f"{index.output_dir}/")
                    else fp
                )
            if focus_rel and focus_rel in index.md_rels:
                if focus_rel not in innode:
                    missing_focus.append(
                        {"knowledge": kp_rel, "knowledge_id": kid, "missing_focus": focus_rel, "node_id": nid}
                    )
                continue
            # Legacy compatibility when no focus_ownership exists: expect a non-概念 formula/focus from concept_ownership
            owned_rels: list[str] = []
            for item in index.concept_ownership.get(kid, []):
                cp = str(item.get("path", ""))
                crel = (
                    cp[len(index.output_dir) + 1:]
                    if index.output_dir not in ("", ".") and cp.startswith(f"{index.output_dir}/")
                    else cp
                )
                if crel and crel in index.md_rels and not crel.startswith("概念或公式/概念/"):
                    owned_rels.append(crel)
            if owned_rels and not (set(owned_rels) & innode):
                missing_focus.append(
                    {"knowledge": kp_rel, "knowledge_id": kid, "missing_focus": owned_rels[0], "node_id": nid}
                )
        if missing_focus:
            issues.append({"code": "missing_innode_focus_embed", "count": len(missing_focus), "items": missing_focus[:15]})

    # Topology & layout checks (Stage 1 additions)
    node_by_id: dict[str, dict[str, Any]] = {str(n.get("id", "")): n for n in nodes if n.get("id")}
    kp_node_ids_all: set[str] = {nid for nid, _ in linked_kps}
    incoming_edges: dict[str, set[str]] = {}
    for e in edges:
        fn, tn = str(e.get("fromNode", "")), str(e.get("toNode", ""))
        if fn in node_ids and tn in node_ids:
            incoming_edges.setdefault(tn, set()).add(fn)

    # 1. L3 backward edge check: KP->KP edges must flow left-to-right
    if level == "三层" and not is_source_mirror:
        backward_l3: list[dict[str, Any]] = []
        for e in edges:
            fn, tn = str(e.get("fromNode", "")), str(e.get("toNode", ""))
            if fn not in kp_node_ids_all or tn not in kp_node_ids_all or fn not in node_by_id or tn not in node_by_id:
                continue
            fx = float(node_by_id[fn].get("x", 0))
            tx = float(node_by_id[tn].get("x", 0))
            fs, ts = str(e.get("fromSide", "")), str(e.get("toSide", ""))
            if fx > tx + 20 or (fs == "left" and ts == "right"):
                backward_l3.append(
                    {"edge_id": str(e.get("id", "")), "fromNode": fn, "toNode": tn, "fromX": fx, "toX": tx, "fromSide": fs, "toSide": ts}
                )
        if backward_l3:
            issues.append({"code": "l3_backward_edge", "count": len(backward_l3), "items": backward_l3[:15]})

    # 2. L4 column violation check: KP->KP backward side edges + KP placed in left/right side columns
    if level == "四层" and not is_source_mirror:
        l4_violations: list[dict[str, Any]] = []
        for e in edges:
            fn, tn = str(e.get("fromNode", "")), str(e.get("toNode", ""))
            if fn in kp_node_ids_all and tn in kp_node_ids_all:
                if str(e.get("fromSide", "")) == "left" and str(e.get("toSide", "")) == "right":
                    l4_violations.append(
                        {"reason": "backward_side_edge", "edge_id": str(e.get("id", "")), "fromNode": fn, "toNode": tn}
                    )
        # Detect vertical 3-column layout from KP backbone mode X
        if len(kp_node_ids_all) >= 2:
            x_buckets: dict[int, int] = {}
            for nid in kp_node_ids_all:
                if nid in node_by_id:
                    bx = int(round(float(node_by_id[nid].get("x", 0)) / 20.0) * 20)
                    x_buckets[bx] = x_buckets.get(bx, 0) + 1
            backbone_x, backbone_count = max(x_buckets.items(), key=lambda kv: (kv[1], -abs(kv[0])))
            if backbone_count >= 2:
                side_xs_left: list[float] = []
                side_xs_right: list[float] = []
                for nid, cats in node_cats.items():
                    if nid in kp_node_ids_all or nid not in node_by_id:
                        continue
                    if cats & {"问题袋", "习题"}:
                        sx = float(node_by_id[nid].get("x", 0))
                        if sx < backbone_x - 200:
                            side_xs_left.append(sx)
                        elif sx > backbone_x + 200 and "习题" in cats:
                            side_xs_right.append(sx)
                for nid in sorted(kp_node_ids_all):
                    if nid not in node_by_id:
                        continue
                    kx = float(node_by_id[nid].get("x", 0))
                    if kx < backbone_x - 200 and any(abs(kx - lx) < 120 for lx in side_xs_left):
                        l4_violations.append({"reason": "kp_in_left_problem_column", "node_id": nid, "x": kx, "backbone_x": backbone_x})
                    elif kx > backbone_x + 200 and any(abs(kx - rx) < 120 for rx in side_xs_right):
                        l4_violations.append({"reason": "kp_in_right_exercise_column", "node_id": nid, "x": kx, "backbone_x": backbone_x})
        if l4_violations:
            issues.append({"code": "l4_column_violation", "count": len(l4_violations), "items": l4_violations[:15]})

    # 3. Master canvas ungrouped KP node check
    if canvas_rel in GLOBAL_FUSED_CANVAS_RELS and groups:
        container_groups = [
            g for g in groups
            if float(g.get("width", 0)) >= 3000 or float(g.get("height", 0)) >= 3000
        ]
        topic_groups = [
            g for g in groups
            if float(g.get("width", 0)) < 3000 and float(g.get("height", 0)) < 3000
        ]
        if topic_groups:
            ungrouped: list[dict[str, Any]] = []
            seen_kp_nids: set[str] = set()
            for nid, kp_rel in linked_kps:
                if nid in seen_kp_nids or nid not in node_by_id:
                    continue
                seen_kp_nids.add(nid)
                nd = node_by_id[nid]
                nx, ny = float(nd.get("x", 0)), float(nd.get("y", 0))
                nw, nh = float(nd.get("width", 0)), float(nd.get("height", 0))
                if container_groups:
                    in_container = any(
                        float(g.get("x", 0)) - 2 <= nx
                        and float(g.get("y", 0)) - 2 <= ny
                        and nx + nw <= float(g.get("x", 0)) + float(g.get("width", 0)) + 2
                        and ny + nh <= float(g.get("y", 0)) + float(g.get("height", 0)) + 2
                        for g in container_groups
                    )
                    if not in_container:
                        continue
                contained = any(
                    float(g.get("x", 0)) - 2 <= nx
                    and float(g.get("y", 0)) - 2 <= ny
                    and nx + nw <= float(g.get("x", 0)) + float(g.get("width", 0)) + 2
                    and ny + nh <= float(g.get("y", 0)) + float(g.get("height", 0)) + 2
                    for g in topic_groups
                )
                if not contained:
                    ungrouped.append({"node_id": nid, "kp": kp_rel, "x": nx, "y": ny})
            if ungrouped:
                issues.append({"code": "master_ungrouped_kp_node", "count": len(ungrouped), "items": ungrouped[:15]})

    # 4. YAML `先修知识` vs canvas incoming KP edge consistency check (L3/L4)
    if level in ("三层", "四层") and not is_source_mirror and linked_kps:
        kp_rel_to_nids: dict[str, set[str]] = {}
        for nid, kp_rel in linked_kps:
            kp_rel_to_nids.setdefault(kp_rel, set()).add(nid)

        def _kp_can_reach(src_nid: str, dst_nid: str) -> bool:
            if src_nid == dst_nid:
                return True
            seen: set[str] = {src_nid}
            stack = [src_nid]
            while stack:
                cur = stack.pop()
                for nxt in outgoing_edges.get(cur, set()):
                    if nxt == dst_nid:
                        return True
                    if nxt in kp_node_ids_all and nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            return False

        prereq_mismatches: list[dict[str, Any]] = []
        checked_pairs: set[tuple[str, str]] = set()
        for b_nid, b_rel in linked_kps:
            if (b_nid, b_rel) in checked_pairs:
                continue
            checked_pairs.add((b_nid, b_rel))
            b_abs = index.mathmap_root / b_rel
            if not b_abs.is_file():
                continue
            b_fm, _ = split_frontmatter(b_abs.read_text(encoding="utf-8", errors="ignore"))
            if not b_fm:
                continue
            on_canvas_prereq_rels: set[str] = set()
            for ref in extract_yaml_links(b_fm, exclude_keys=set()):
                if ref.source_zone != "yaml:先修知识":
                    continue
                res = index.resolve_link(b_abs, ref)
                if res.status == "md" and res.rel_to_mathmap and res.rel_to_mathmap in kp_rel_to_nids:
                    on_canvas_prereq_rels.add(res.rel_to_mathmap)
            if not on_canvas_prereq_rels:
                continue
            prereq_nids = {an for ar in on_canvas_prereq_rels for an in kp_rel_to_nids[ar]} - {b_nid}
            if not prereq_nids:
                continue
            direct_in_kps = {
                fn for fn in incoming_edges.get(b_nid, set())
                if fn in kp_node_ids_all and fn != b_nid and fn not in l3_embedded_kp_premise_nodes
            }
            if not direct_in_kps:
                continue
            # If any declared on-canvas prereq already connects directly to B, no mismatch.
            if direct_in_kps & prereq_nids:
                continue
            prereq_rels_by_nid: dict[str, set[str]] = {}
            for _nid, _rel in linked_kps:
                if _nid in prereq_rels_by_nid:
                    continue
                _abs = index.mathmap_root / _rel
                if not _abs.is_file():
                    prereq_rels_by_nid[_nid] = set()
                    continue
                _fm, _ = split_frontmatter(_abs.read_text(encoding="utf-8", errors="ignore"))
                _rels: set[str] = set()
                if _fm:
                    for _ref in extract_yaml_links(_fm, exclude_keys=set()):
                        if _ref.source_zone != "yaml:先修知识":
                            continue
                        _res = index.resolve_link(_abs, _ref)
                        if _res.status == "md" and _res.rel_to_mathmap and _res.rel_to_mathmap in kp_rel_to_nids:
                            _rels.add(_res.rel_to_mathmap)
                prereq_rels_by_nid[_nid] = _rels

            bad_incoming = [
                cn for cn in sorted(direct_in_kps)
                if cn not in prereq_nids
                and (
                    bool(on_canvas_prereq_rels & prereq_rels_by_nid.get(cn, set()))
                    or (
                        not any(_kp_can_reach(an, cn) for an in prereq_nids)
                        and not any(_kp_can_reach(cn, an) for an in prereq_nids)
                    )
                )
            ]
            if bad_incoming:
                prereq_mismatches.append(
                    {
                        "target": b_rel,
                        "target_node_id": b_nid,
                        "expected_prereqs": sorted(on_canvas_prereq_rels),
                        "actual_incoming": bad_incoming,
                    }
                )
        if prereq_mismatches:
            issues.append({"code": "canvas_prereq_mismatch", "count": len(prereq_mismatches), "items": prereq_mismatches[:15]})

    # L3 section map checks (skip source mirrors and reading/inquiry/case-study/summary units)
    if level == "三层" and not is_source_mirror:
        if not any(tok in stem for tok in (*EXTENSION_UNIT_TOKENS, "数学探究", "统计案例")):
            matched_l4 = [c for c in linked_l4_canvases if l4_intro_map is not None and c in l4_intro_map]
            expects_intro = True if not matched_l4 else any(l4_intro_map[c] for c in matched_l4)
            if linked_kps and expects_intro and not has_section_intro:
                issues.append({"code": "l3_missing_section_intro", "detail": canvas_rel})
            matched_ex_l4 = [c for c in linked_l4_canvases if l4_exercise_map is not None and c in l4_exercise_map]
            expects_exercise = True if not matched_ex_l4 else any(l4_exercise_map[c] for c in matched_ex_l4)
            if linked_kps and expects_exercise and not has_section_exercise:
                issues.append({"code": "l3_missing_section_exercise", "detail": canvas_rel})

    return {
        "canvas": canvas_rel,
        "level": level,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "knowledge_count": len(linked_kps),
        "concept_count": len(linked_concepts),
        "reviewed_manual_reference_notes": [
            {"node_id": nid, "node_sha256": entry["node_sha256"],
             "action": "preserve-reference", "review_method": "llm", "reason": entry["reason"]}
            for nid, entry in sorted(reviewed_references.items())
        ],
        "issues": issues,
    }



def audit_distinct_lesson_canvas_assignments(
    index: VaultIndex, scopes: list[str] | None
) -> list[dict[str, Any]]:
    """Reject unresolved multiple-lesson L4 assignments, including title-only repairs.

    Distinctness comes from declared lesson identities, never from math wording or
    lesson numbering. The auditor does not decide how nodes/edges should split.
    """
    assignments: dict[str, dict[str, str]] = {}
    for rel in sorted(index.md_rels):
        if category_of(rel) != "知识串联" or _is_extension_organizer_rel(rel, index):
            continue
        abs_p = index.mathmap_root / rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        ymap = get_yaml_map(text)
        if ymap.get("organizer_role") != "lesson-unit":
            continue
        lesson_key = str(ymap.get("lesson_key") or ymap.get("source_organizer_key")
                         or ymap.get("local_id") or ymap.get("id") or rel)
        fm, _ = split_frontmatter(text)
        for ref in extract_yaml_links(fm, exclude_keys=set()):
            if ref.source_zone != "yaml:canvas":
                continue
            res = index.resolve_link(abs_p, ref)
            if res.status != "canvas" or not res.rel_to_mathmap:
                continue
            crel = res.rel_to_mathmap
            parts = canvas_parts(crel)
            if len(parts) >= 4 and parts[0] == "canvas" and parts[1] == "四层":
                assignments.setdefault(crel, {})[rel] = lesson_key
    findings = []
    for crel, lessons in sorted(assignments.items()):
        keys = sorted(set(lessons.values()))
        if len(keys) < 2:
            continue
        if scopes and not (path_in_scope(crel, scopes, index.output_dir)
                           or any(path_in_scope(rel, scopes, index.output_dir) for rel in lessons)):
            continue
        try:
            payload = json.loads((index.mathmap_root / crel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # The ordinary canvas integrity gate reports unreadable JSON.
        metadata = payload.get("mathmap", {})
        approval = metadata.get("shared_lesson_canvas_approval", {}) if isinstance(metadata, dict) else {}
        if (isinstance(approval, dict)
                and approval.get("authorization") in ("user-explicit", "reviewed-existing")
                and approval.get("review_method") == "llm"
                and isinstance(approval.get("reason"), str) and approval["reason"].strip()
                and isinstance(approval.get("lesson_keys"), list)
                and sorted(approval["lesson_keys"]) == keys):
            continue
        findings.append({
            "code": "distinct_lessons_share_l4_canvas", "canvas": crel,
            "lessons": sorted(lessons), "lesson_keys": keys,
            "detail": "Split independently reviewed lessons into separate L4 canvases; a shared flag or renamed title is not a repair.",
        })
    return findings


def audit_lesson_canvas_properties(index: VaultIndex, scopes: list[str] | None) -> list[dict[str, Any]]:
    """Verify 知识串联/ YAML `canvas` links exist and aren't shadowed by L3 when L4 exists."""
    findings: list[dict[str, Any]] = []
    # Map (textbook_dir, stem) -> L4 canvas rel
    l4_by_book_stem: dict[tuple[str, str], str] = {}
    for crel in index.canvas_rels:
        parts = canvas_parts(crel)
        if len(parts) >= 4 and parts[0] == "canvas" and parts[1] == "四层":
            l4_by_book_stem[(parts[2], Path(crel).stem)] = crel

    for rel in sorted(index.md_rels):
        if category_of(rel) != "知识串联":
            continue
        if not path_in_scope(rel, scopes, index.output_dir):
            continue
        abs_p = index.mathmap_root / rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(text)
        ymap = get_yaml_map(text)
        if ymap.get("organizer_role") not in ("lesson-unit", None):
            continue
        if ymap.get("canvas_eligible") is False or ymap.get("presentation") == "whole-source":
            continue
        canvas_refs = [r for r in extract_yaml_links(fm, exclude_keys=set()) if r.source_zone == "yaml:canvas"]
        if not canvas_refs:
            if ymap.get("organizer_role") == "lesson-unit" and not _is_extension_organizer_rel(rel, index):
                findings.append({"lesson": rel, "code": "missing_canvas_property"})
            continue
        parts = canvas_parts(rel)
        book_dir = parts[1] if len(parts) >= 2 else ""
        for ref in canvas_refs:
            res = index.resolve_link(abs_p, ref)
            if res.status != "canvas" or not res.rel_to_mathmap:
                findings.append({"lesson": rel, "code": "broken_canvas_property", "raw": ref.raw})
                continue
            cparts = canvas_parts(res.rel_to_mathmap)
            if len(cparts) >= 4 and cparts[0] == "canvas" and cparts[1] == "三层":
                # Check if an exact L4 canvas with same stem exists for this textbook
                expected_stem = f"canvas-{Path(rel).stem}"
                l4_cand = l4_by_book_stem.get((book_dir, expected_stem))
                if l4_cand:
                    findings.append(
                        {
                            "lesson": rel,
                            "code": "lesson_canvas_shadowed_by_l3",
                            "current": res.rel_to_mathmap,
                            "suggested_l4": l4_cand,
                        }
                    )
    return findings


def run_audit(vault: Path, scopes: list[str] | None = None, output_dir: str = "Mathmap",
              active_lesson_manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    index = VaultIndex(vault, output_dir=output_dir)
    output_dir = index.output_dir
    if active_lesson_manifest is not None:
        from canvas_manifest import validate_active_lesson_manifest
        validate_active_lesson_manifest(index, active_lesson_manifest.get("system_name"), active_lesson_manifest)
    l4_intro_map = _build_l4_to_lesson_intro_map(index)
    l4_exercise_map = _build_l4_to_lesson_exercise_map(index)
    canvas_reports: list[dict[str, Any]] = []
    reviewed_reference_notes: list[dict[str, Any]] = []
    issue_counts: dict[str, int] = {}

    for crel in sorted(index.canvas_rels):
        if scopes and not path_in_scope(crel, scopes, output_dir):
            continue
        rep = audit_single_canvas(
            index,
            crel,
            l4_intro_map=l4_intro_map,
            l4_exercise_map=l4_exercise_map,
        )
        if rep.get("reviewed_manual_reference_notes"):
            reviewed_reference_notes.append({"canvas": crel, "nodes": rep["reviewed_manual_reference_notes"]})
        if rep["issues"]:
            canvas_reports.append(rep)
            for iss in rep["issues"]:
                c = iss["code"]
                issue_counts[c] = issue_counts.get(c, 0) + 1

    prop_findings = audit_lesson_canvas_properties(index, scopes)
    prop_findings.extend(audit_distinct_lesson_canvas_assignments(index, scopes))
    for pf in prop_findings:
        c = pf["code"]
        issue_counts[c] = issue_counts.get(c, 0) + 1

    return {
        "vault": str(vault.resolve()),
        "scopes": scopes or ["(all)"],
        "gate_passed": len(canvas_reports) == 0 and len(prop_findings) == 0,
        "total_canvases_in_vault": len(index.canvas_rels),
        "canvases_with_issues": len(canvas_reports),
        "lesson_property_findings_count": len(prop_findings),
        "issue_summary": dict(sorted(issue_counts.items(), key=lambda x: (-x[1], x[0]))),
        "canvas_findings": canvas_reports,
        "reviewed_manual_reference_notes": reviewed_reference_notes,
        "lesson_property_findings": prop_findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Canvas audit for Mathmap.")
    parser.add_argument("vault", type=Path, help="Path to vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap", help="Mathmap directory name (default: Mathmap)")
    parser.add_argument("--scope", action="append", dest="scopes", help="Optional path prefix filter (repeatable)")
    parser.add_argument("--report", type=Path, help="Optional JSON report output path")
    parser.add_argument("--lesson-manifest", type=Path, help="Hash-bound active lessons/views and reviewed manual reference proofs")
    args = parser.parse_args(argv)

    result = run_audit(args.vault, scopes=args.scopes, output_dir=args.output,
        active_lesson_manifest=json.loads(args.lesson_manifest.read_text(encoding="utf-8")) if args.lesson_manifest else None)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {
        "total_canvases_in_vault": result["total_canvases_in_vault"],
        "canvases_with_issues": result["canvases_with_issues"],
        "lesson_property_findings_count": result["lesson_property_findings_count"],
        "issue_summary": result["issue_summary"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
