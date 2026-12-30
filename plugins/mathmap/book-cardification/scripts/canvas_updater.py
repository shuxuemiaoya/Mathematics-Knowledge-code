#!/usr/bin/env python3
"""Safe, manual-layout-preserving Canvas updater for Mathmap (v5 minimalist L2 + in-node L3/L4 spec).

Layer contract:
- Top layers (`mathmap.canvas`, `一层`): pure hierarchy/navigation nodes only; zero `.md` atom links/embeds.
- Chapter layer (`二层`): minimalist top-down chapter diagram replicating the textbook `小结`
  knowledge-structure chart — at most 3 top-bar cards (title with lower-level links, return to L1,
  optional `复习参考题`), pure white cards (zero `group` frames, zero decorative `color`, zero
  `![[...]]` embeds), concise short-label core concept cards (`2–8` chars) linked to `三层`
  Canvases and key `知识点/` notes, using clean arrowless hierarchy lines (`toEnd: "none"`) and
  preserving special textbook arrows (e.g. vertical bidirectional `↕`) where specified.
- Bottom two layers (`三层`, `四层`): skeleton nodes come exclusively from `知识串联/` links
  (plus title / return-to-parent / practice headers). No standalone external `概念或公式/` cards;
  instead embed verified `重点` (and at most 1 concise non-redundant `公式`, `<=2` lines and
  `<=140` chars, capped at 2 embeds total) inside the bottom of each `知识点` card.

Modes:
1. `lesson`: Create or incrementally update an L4 lesson Canvas from a `知识串联/` lesson note.
2. `attach-concepts`: Migrate/update L3 or L4 Canvas nodes to embed verified `重点`/concise `公式`
   inside `知识点` cards and remove unlinked standalone `概念或公式/` boxes, preserving manual layout.
3. `batch-attach-concepts`: Run `attach-concepts` transactionally across scoped L3/L4 Canvases.
4. `master-links`: Apply an audited target-link mapping JSON onto a specified Canvas.
5. `full-scope`: Build/update L4 -> L3 -> L2 -> L1 + `canvas/索引.md` for a formal textbook.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
from typing import Any
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canvas_core import (
    CONTRIB_BLOCK_RE,
    TransactionManager,
    VaultIndex,
    allocate_canvas_id,
    category_of,
    extract_body_links,
    extract_canvas_links,
    extract_yaml_links,
    get_yaml_map,
    is_forbidden_canvas_target,
    is_kp_category,
    path_in_scope,
    split_frontmatter,
)


def _vault_rel(output_dir: str, rel: str) -> str:
    return rel if output_dir in ("", ".") else f"{output_dir}/{rel}"

# Canonical Canvas geometry & minimalist spacing invariants (verified against Ch1 manual edits & Ch2 benchmarks)
CANVAS_COL_GAP_DX = 250       # Horizontal gap between connected columns on L3/L4 (fromSide: right -> toSide: left)
CANVAS_SIBLING_DY = 60        # Vertical gap between sibling cards in the same column/branch on L3/L4
CANVAS_THEME_ROW_DY = 180     # Vertical gap separating distinct thematic branches on L4
CANVAS_KP_WIDTH = 330
CANVAS_LEAF_WIDTH = 250
CANVAS_LEAF_HEIGHT = 60
L2_LEAF_GAP_DX = 50           # Horizontal gap between Row 3 core concept chips on L2
L2_SECTION_GAP_DX = 64
L2_DOMAIN_GAP_DX = 96
L2_ROW_STEPS = (170, 154, 130)  # Row1(64)->Row2(dy=106)->Row3(56,dy=90)->Row4(56,dy=74) => 130/300/454/584

# Generic filler labels suppressed on routine tree arrows (v3 style rule aligned with mathmap.canvas)
GENERIC_EDGE_LABELS = frozenset(
    {
        "递进",
        "延伸",
        "推进",
        "专题延伸",
        "学科延伸",
        "衍生",
        "补充",
        "拓展",
        "推广",
        "应用",
        "相关",
        "延续",
    }
)


def _clean_visual_edge_label(raw: Any, *, max_len: int = 8) -> str | None:
    """Suppress generic filler labels and overly long prose on canvas arrows (zero label-soup rule)."""
    s = str(raw or "").strip()
    if not s or s in GENERIC_EDGE_LABELS or len(s) > max_len:
        return None
    return s


def _overlaps(a: dict[str, Any], b: dict[str, Any], pad: int = 12) -> bool:
    if a.get("type") == "group" or b.get("type") == "group":
        return False
    ax1, ay1 = float(a["x"]), float(a["y"])
    ax2, ay2 = ax1 + float(a["width"]), ay1 + float(a["height"])
    bx1, by1 = float(b["x"]), float(b["y"])
    bx2, by2 = bx1 + float(b["width"]), by1 + float(b["height"])
    return not (ax2 + pad <= bx1 or bx2 + pad <= ax1 or ay2 + pad <= by1 or by2 + pad <= ay1)


def _find_non_overlapping_pos(
    desired_x: int,
    desired_y: int,
    width: int,
    height: int,
    existing_nodes: list[dict[str, Any]],
    step_y: int = 74,
    pad: int = 12,
) -> tuple[int, int]:
    """Shift downward in deterministic steps until the candidate box avoids all non-group nodes."""
    x, y = desired_x, desired_y
    for _ in range(80):
        cand = {"type": "text", "x": x, "y": y, "width": width, "height": height}
        if not any(_overlaps(cand, n, pad=pad) for n in existing_nodes):
            return x, y
        y += step_y
    return x, y


def _canvas_node_targets(index: VaultIndex, canvas_abs: Path, data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Map resolved Mathmap-relative path -> list of Canvas nodes referencing it."""
    by_rel: dict[str, list[dict[str, Any]]] = {}
    node_map = {str(n.get("id", "")): n for n in data.get("nodes", [])}
    for nid, ref in extract_canvas_links(data):
        res = index.resolve_link(canvas_abs, ref)
        if res.rel_to_mathmap and nid in node_map:
            by_rel.setdefault(res.rel_to_mathmap, []).append(node_map[nid])
    return by_rel


def _display_name_for_rel(rel: str) -> str:
    stem = Path(rel).stem
    return stem


def _card_wikilink(index: VaultIndex, rel: str) -> str:
    display = _display_name_for_rel(rel)
    target = _vault_rel(index.output_dir, rel)
    if target.endswith(".md"):
        target = target[:-3]
    return f"[[{target}|{display}]]"


def _format_return_link(canvas_abs: Path, parent_canvas_abs: Path) -> str:
    rel = os.path.relpath(parent_canvas_abs, canvas_abs.parent).replace(os.sep, "/")
    return f"[返回上层知识图谱]({quote(rel, safe='/.-_')})"


def _parse_lesson_structure(index: VaultIndex, lesson_abs: Path) -> dict[str, Any]:
    """Extract ordered teaching items (problems, knowledge points, examples) and dedicated practice page."""
    raw_text = lesson_abs.read_text(encoding="utf-8")
    fm, body = split_frontmatter(raw_text)
    ymap = get_yaml_map(raw_text)

    # Strip external contribution blocks so unrelated training types aren't pulled into lesson canvas
    clean_body = CONTRIB_BLOCK_RE.sub("", body)

    # Dedicated practice page: ONLY from `相关练习组织` YAML or `## 本节练习` section (never range-only!)
    practice_rel: str | None = None
    for ref in extract_yaml_links(fm, exclude_keys=set()):
        if ref.source_zone == "yaml:相关练习组织":
            res = index.resolve_link(lesson_abs, ref)
            if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) == "题型":
                practice_rel = res.rel_to_mathmap
                break

    # Split off `## 本节练习` so practice exercises don't appear as teaching examples
    practice_split = re.split(r"(?m)^##\s+本节练习\s*$", clean_body, maxsplit=1)
    teaching_body = practice_split[0]
    if practice_rel is None and len(practice_split) > 1:
        for ref in extract_body_links(practice_split[1]):
            res = index.resolve_link(lesson_abs, ref)
            if res.status == "md" and res.rel_to_mathmap and category_of(res.rel_to_mathmap) == "题型":
                practice_rel = res.rel_to_mathmap
                break

    # Walk teaching links in exact reading order, grouping into (leading_problems, kp, trailing_items, kp_tips, item_tips)
    items: list[tuple[str, str]] = []  # (cat, rel)
    seen: set[str] = set()
    for ref in extract_body_links(teaching_body):
        res = index.resolve_link(lesson_abs, ref)
        if res.status != "md" or not res.rel_to_mathmap:
            continue
        rel = res.rel_to_mathmap
        cat = category_of(rel)
        if cat == "知识串联":
            view_yaml = get_yaml_map((index.mathmap_root / rel).read_text(encoding="utf-8"))
            if view_yaml.get("organizer_role") == "source-exposition-view":
                index.load_atom_ids()
                mapped = getattr(index, "source_exposition_views", {}).get(rel)
                if not mapped:
                    kids = (
                        view_yaml.get("knowledge_id")
                        or view_yaml.get("knowledge_ids")
                        or view_yaml.get("knowledge_local_id")
                        or view_yaml.get("knowledge_local_ids")
                        or []
                    )
                    kids = kids if isinstance(kids, list) else [kids]
                    if len(kids) == 1:
                        mapped = index.id_to_rel.get(kids[0])
                if not mapped or not is_kp_category(category_of(mapped)):
                    raise ValueError("Exposition view lacks a resolvable global knowledge identity: " + rel)
                rel, cat = mapped, "知识点"
        if is_kp_category(cat):
            cat = "知识点"
        if cat not in ("问题袋", "知识点", "习题", "小提示"):
            continue
        if rel in seen:
            continue
        seen.add(rel)
        items.append((cat, rel))

    # Group into teaching rows anchored on each knowledge point
    rows: list[dict[str, Any]] = []
    pending_problems: list[str] = []
    current_row: dict[str, Any] | None = None
    last_example_rel: str | None = None

    for cat, rel in items:
        if cat == "问题袋":
            p_text = (index.mathmap_root / rel).read_text(encoding="utf-8", errors="ignore")
            p_fm, _ = split_frontmatter(p_text)
            motivates = [
                index.resolve_link(index.mathmap_root / rel, r).rel_to_mathmap
                for r in extract_yaml_links(p_fm, exclude_keys=set())
                if r.source_zone == "yaml:引出知识点"
            ]
            if current_row is None or any(m and m != current_row["knowledge"] for m in motivates):
                pending_problems.append(rel)
                last_example_rel = None
            else:
                current_row["right"].append(("问题袋", rel))
                last_example_rel = None
        elif cat == "知识点":
            current_row = {
                "left": pending_problems,
                "knowledge": rel,
                "right": [],
                "tips": [],
                "item_tips": {},
            }
            rows.append(current_row)
            pending_problems = []
            last_example_rel = None
        elif cat == "习题":
            if current_row is None:
                current_row = {
                    "left": pending_problems,
                    "knowledge": None,
                    "right": [("习题", rel)],
                    "tips": [],
                    "item_tips": {},
                }
                rows.append(current_row)
                pending_problems = []
            else:
                current_row["right"].append(("习题", rel))
            last_example_rel = rel
        elif cat == "小提示":
            if current_row is not None:
                if last_example_rel:
                    current_row["item_tips"].setdefault(last_example_rel, []).append(rel)
                else:
                    current_row["tips"].append(rel)

    if pending_problems:
        if rows:
            for p in pending_problems:
                rows[-1]["right"].append(("问题袋", p))
        else:
            rows.append({"left": pending_problems, "knowledge": None, "right": [], "tips": [], "item_tips": {}})

    # Also discover tips directly referenced inside teaching examples (`习题/Q*.md`) or their answers (`解析/A*.md`)
    for row in rows:
        attached_tips: set[str] = set(row["tips"]) | {t for ts in row["item_tips"].values() for t in ts}
        for r_cat, ex_rel in row["right"]:
            if r_cat != "习题":
                continue
            q_abs = index.mathmap_root / ex_rel
            q_text = q_abs.read_text(encoding="utf-8", errors="ignore")
            _, q_body = split_frontmatter(q_text)
            q_targets = [index.resolve_link(q_abs, ref) for ref in extract_body_links(q_body)]
            for res in q_targets:
                if res.status == "md" and res.rel_to_mathmap:
                    if category_of(res.rel_to_mathmap) == "小提示" and res.rel_to_mathmap not in attached_tips:
                        row["item_tips"].setdefault(ex_rel, []).append(res.rel_to_mathmap)
                        attached_tips.add(res.rel_to_mathmap)
                    elif category_of(res.rel_to_mathmap) == "习题/解析":
                        a_abs = index.mathmap_root / res.rel_to_mathmap
                        _, a_body = split_frontmatter(a_abs.read_text(encoding="utf-8", errors="ignore"))
                        for a_ref in extract_body_links(a_body):
                            a_res = index.resolve_link(a_abs, a_ref)
                            if (
                                a_res.status == "md"
                                and a_res.rel_to_mathmap
                                and category_of(a_res.rel_to_mathmap) == "小提示"
                                and a_res.rel_to_mathmap not in attached_tips
                            ):
                                row["item_tips"].setdefault(ex_rel, []).append(a_res.rel_to_mathmap)
                                attached_tips.add(a_res.rel_to_mathmap)

    title = str(ymap.get("title") or lesson_abs.stem)
    source_id = str(ymap.get("source_id") or "")
    scope_key = str(ymap.get("source_organizer_key") or ymap.get("lesson_key") or "")

    return {
        "title": title,
        "source_id": source_id,
        "scope_key": scope_key,
        "practice_rel": practice_rel,
        "rows": rows,
    }


_REL_MATH_OP_RE = re.compile(
    r"(?:=|<=|>=|<|>|\\le|\\ge|\\leqslant|\\geqslant|\\neq|\\iff|\\Leftrightarrow|\\implies|\\Rightarrow|\\subset|\\subseteq|\\in|\\approx|\\equiv)"
)


def _clean_atom_body(path: Path) -> str:
    """Return non-heading body lines of an atom markdown note for concise/redundancy evaluation."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    _, body = split_frontmatter(text)
    lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return "\n".join(lines)


def _normalize_math_expr(expr: str) -> str:
    s = expr
    s = s.replace(r"\iff", "<=>").replace(r"\Leftrightarrow", "<=>")
    s = s.replace(r"\implies", "=>").replace(r"\Rightarrow", "=>")
    s = s.replace(r"\leqslant", r"\le").replace(r"\geqslant", r"\ge")
    s = re.sub(r"\\(?:left|right|,|;|quad|qquad|!|text|mathrm|mathbf|mathbb)\b", "", s)
    s = s.replace("\\ ", "")
    s = re.sub(r"\s+", "", s)
    return re.sub(r"[.,;:!?。，；：]+$", "", s).lower()


def _extract_relational_maths(text: str, *, display_only: bool = False) -> list[str]:
    out: list[str] = []
    pattern = r"\$\$(.*?)\$\$" if display_only else r"\$\$(.*?)\$\$|\$([^$\n]+?)\$"
    for m in re.finditer(pattern, text, flags=re.S):
        seg = m.group(1) if display_only else (m.group(1) if m.group(1) is not None else m.group(2))
        if _REL_MATH_OP_RE.search(seg):
            norm = _normalize_math_expr(seg)
            if norm:
                out.append(norm)
    return out


def _normalize_plain_sig(text: str) -> str:
    s = text.replace(r"\iff", "<=>").replace(r"\Leftrightarrow", "<=>")
    s = s.replace(r"\leqslant", r"\le").replace(r"\geqslant", r"\ge")
    s = re.sub(r"\\(?:left|right|,|;|quad|qquad|!)\b", "", s)
    s = re.sub(r"[\s$￥，。；：、（）()【】\[\]{}<>`*_~—\-–=+·.,:;!?\'\"\\\\]+", "", s)
    return s.lower()


def _has_markdown_table(text: str) -> bool:
    return bool(re.search(r"(?m)^\s*\|.*\|\s*$|\|\s*:?-{2,}\s*\|", text))


def _expr_covered_by_focus(expr: str, focus_blob: str, focus_maths: list[str]) -> bool:
    core = re.sub(r"\([^()]*\)$", "", expr)
    if any(core in fm or fm in core for fm in focus_maths):
        return True
    sub_parts = [p for p in re.split(r"[,，]+", core) if p]
    if sub_parts and all(any(p in fm or fm in p for fm in focus_maths) for p in sub_parts):
        return True
    sides = [s for s in re.split(r"<=>|=>|=", core) if s]
    if len(sides) >= 2:
        if all(s in focus_blob for s in sides):
            return True
        if sides[0] in focus_blob and sides[-1] in focus_blob:
            return True
        if len(sides[-1]) >= 8 and f"={sides[-1]}" in focus_blob:
            return True
    return False


def _is_concise_nondup_formula(formula_body: str, focus_body: str) -> bool:
    """Return True only when a formula note is concise (<=2 lines, <=140 chars) and adds non-redundant math."""
    lines = [ln for ln in formula_body.splitlines() if ln.strip()]
    if not lines or len(lines) > 2 or len(formula_body) > 140 or _has_markdown_table(formula_body):
        return False
    f_maths = _extract_relational_maths(formula_body)
    if not f_maths:
        return False
    if not focus_body.strip():
        return True
    focus_sig = _normalize_plain_sig(focus_body)
    cand_sig = _normalize_plain_sig(formula_body)
    if focus_sig and cand_sig and (cand_sig in focus_sig or focus_sig in cand_sig):
        return False
    focus_maths = _extract_relational_maths(focus_body)
    if not focus_maths:
        return True
    focus_blob = " ; ".join(focus_maths)
    display_maths = _extract_relational_maths(formula_body, display_only=True)
    primary = max(display_maths or f_maths, key=len)
    if _expr_covered_by_focus(primary, focus_blob, focus_maths):
        return False
    if all(_expr_covered_by_focus(cm, focus_blob, focus_maths) for cm in f_maths):
        return False
    return True


def _resolved_rel(index: VaultIndex, raw_path: str) -> str:
    if index.output_dir not in ("", ".") and raw_path.startswith(f"{index.output_dir}/"):
        return raw_path[len(index.output_dir) + 1:]
    return raw_path


def _select_innode_embeds(index: VaultIndex, kid: str) -> list[dict[str, str]]:
    """Select at most 2 clean in-node embeds for a KP: verified 重点 plus optional <=1 concise non-dup 公式."""
    embeds: list[dict[str, str]] = []
    seen: set[str] = set()
    focus_body = ""

    direct = _summary_policy.embeds(index, kid)
    if direct is not None:
        return direct
    focus_item = index.focus_ownership.get(kid)
    if not (isinstance(focus_item, dict) and focus_item.get("path")):
        # Fallback if a 重点-* record only appears inside concept_ownership
        for item in index.concept_ownership.get(kid, []):
            rel = _resolved_rel(index, str(item.get("path", "")))
            if rel.startswith("概念或公式/重点/"):
                focus_item = item
                break

    if isinstance(focus_item, dict) and focus_item.get("path"):
        f_rel = _resolved_rel(index, str(focus_item["path"]))
        if f_rel and f_rel in index.md_rels:
            embeds.append({"rel": f_rel, "id": str(focus_item.get("id", "")), "kind": "focus"})
            seen.add(f_rel)
            focus_body = _clean_atom_body(index.mathmap_root / f_rel)

    for item in index.concept_ownership.get(kid, []):
        crel = _resolved_rel(index, str(item.get("path", "")))
        if not crel or crel in seen or crel not in index.md_rels:
            continue
        is_formula = crel.startswith("概念或公式/公式/") or (
            Path(crel).parent == Path("概念或公式") and "公式" in Path(crel).stem
        )
        if not is_formula:
            continue
        c_body = _clean_atom_body(index.mathmap_root / crel)
        if _is_concise_nondup_formula(c_body, focus_body):
            embeds.append({"rel": crel, "id": str(item.get("id", "")), "kind": "formula"})
            break

    return embeds[:2]


def _embed_wikilink(index: VaultIndex, rel: str) -> str:
    return f"!{_card_wikilink(index, rel)}"


def _kp_default_height(embed_count: int) -> int:
    if embed_count <= 0:
        return 60
    return 200 if embed_count == 1 else 265


def _fit_kp_size(
    kp_node: dict[str, Any],
    target_w: int,
    target_h: int,
    other_nodes: list[dict[str, Any]],
) -> tuple[int, int]:
    """Expand KP card cleanly for in-node embeds without introducing new overlaps against other nodes."""
    x = int(round(float(kp_node.get("x", 0))))
    y = int(round(float(kp_node.get("y", 0))))
    old_w = int(round(float(kp_node.get("width", 260))))
    old_h = int(round(float(kp_node.get("height", 60))))

    already_overlapping = any(
        _overlaps({"type": "text", "x": x, "y": y, "width": old_w, "height": old_h}, other, pad=0)
        for other in other_nodes
    )
    cand_ws = list(dict.fromkeys([max(old_w, target_w), max(old_w, 320), max(old_w, 300), old_w]))
    cand_hs = list(dict.fromkeys([max(old_h, target_h), max(old_h, 190), old_h]))
    if not already_overlapping:
        for ch in cand_hs:
            for cw in cand_ws:
                box = {"type": "text", "x": x, "y": y, "width": cw, "height": ch}
                if not any(_overlaps(box, other, pad=4) for other in other_nodes):
                    return cw, ch
    return max(old_w, target_w), max(old_h, target_h)


def _attach_concepts_to_data(
    index: VaultIndex,
    canvas_abs: Path,
    data: dict[str, Any],
    *,
    protected_geometry_ids: set[str] | None = None,
    require_generated_evidence: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Normalize L3/L4 KPs to embed verified 重点/concise 公式 internally and drop standalone concept boxes.

    High layers (`mathmap.canvas`, `一层`, `二层`) are kept strictly pure (zero concept/formula embeds).
    Existing KP cards that already embed any `概念或公式/` note are left untouched to protect manual curation.
    """
    canvas_rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    parts = Path(canvas_rel).parts
    mm_meta = data.get("mathmap")
    mm_level = str(mm_meta.get("level", "")) if isinstance(mm_meta, dict) else ""
    level = mm_level or (parts[1] if len(parts) >= 2 and parts[0] == "canvas" else ("总图" if canvas_rel == "mathmap.canvas" else ""))
    if level not in ("三层", "四层") or "来源图谱" in parts:
        return data, []

    from canvas_manifest import reviewed_manual_references
    reviewed_references = reviewed_manual_references(index, canvas_abs, data)
    index.load_atom_ids()
    nodes: list[dict[str, Any]] = [dict(n) for n in data.get("nodes", [])]
    edges: list[dict[str, Any]] = [dict(e) for e in data.get("edges", [])]
    changes: list[dict[str, Any]] = []

    edge_endpoints: set[str] = set()
    for e in edges:
        edge_endpoints.add(str(e.get("fromNode", "")))
        edge_endpoints.add(str(e.get("toNode", "")))

    node_by_id = {str(n.get("id", "")): n for n in nodes}
    node_cats: dict[str, set[str]] = {}
    node_rels: dict[str, list[str]] = {}
    for nid, ref in extract_canvas_links(data):
        res = index.resolve_link(canvas_abs, ref)
        if res.status == "md" and res.rel_to_mathmap and nid in node_by_id:
            node_cats.setdefault(nid, set()).add(category_of(res.rel_to_mathmap))
            node_rels.setdefault(nid, []).append(res.rel_to_mathmap)

    # 1. Remove unlinked standalone external `概念或公式/` boxes on L3/L4
    removed_ids: set[str] = set()
    for n in nodes:
        nid = str(n.get("id", ""))
        if nid in reviewed_references:
            continue
        if (require_generated_evidence and n.get("type") in ("text", "file")
                and node_cats.get(nid) == {"概念或公式"} and (nid in edge_endpoints or n.get("type") == "file")):
            changes.append({"kind": "blocked_unproven_manual_concept", "node_id": nid})
            continue
        if n.get("type") == "text" and node_cats.get(nid) == {"概念或公式"} and nid not in edge_endpoints:
            if require_generated_evidence:
                remainder = re.sub(r"!?\[\[[^\]]*\]\]|!?\[[^\]]*\]\([^)]*\)", "", str(n.get("text", ""))).strip()
                allowed_keys = {"id", "type", "text", "x", "y", "width", "height", "mathmap_file", "mathmap_atom_id"}
                targets = set(node_rels.get(nid, []))
                metadata_target = _resolved_rel(index, str(n.get("mathmap_file", "")))
                generated = (len(targets) == 1 and metadata_target in targets
                    and index.rel_to_id.get(metadata_target) == str(n.get("mathmap_atom_id", "")))
                if (remainder or not generated or set(n) - allowed_keys):
                    changes.append({"kind": "blocked_unproven_manual_concept", "node_id": nid})
                    continue
            removed_ids.add(nid)
            changes.append({"kind": "removed_standalone_concept", "node_id": nid, "targets": sorted(set(node_rels.get(nid, [])))})

    kept_nodes = [n for n in nodes if str(n.get("id", "")) not in removed_ids]

    # 2. Ensure each KP node embeds its selected focus / concise formula internally
    for n in kept_nodes:
        nid = str(n.get("id", ""))
        rels = node_rels.get(nid, [])
        kp_rels = [r for r in rels if is_kp_category(category_of(r))]
        if not kp_rels:
            continue
        # Respect L3 pure embedded foundational-KP premise cards (`![[Mathmap/知识点/...]]` without `[[...]]`)
        ntext = str(n.get("text", "")).strip()
        if level == "三层" and ntext.startswith("![[") and not re.search(r"(?<!!)\[\[", ntext):
            continue
        # Respect manual in-node curation whenever a KP node already contains a 概念或公式 link/embed
        direct = _summary_policy.embeds(index, index.rel_to_id.get(kp_rels[0]))
        if direct is not None:
            old_text = str(n.get("text", ""))
            lines = old_text.splitlines()
            if lines:
                prefix = _vault_rel(index.output_dir, "")
                extra = [a for a in lines[1:] if not a.lstrip("!").startswith(
                    tuple("[[" + prefix + b for b in ("概念或公式/", "总结性知识点/", "约定与规定/")))]
                value = "\n".join([lines[0], *[_embed_wikilink(index, a["rel"]) for a in direct], *extra])
                if old_text != value:
                    n["text"] = value
                    changes.append({"change": "direct_summaries", "node_id": nid})
            continue
        if any(category_of(r) == "概念或公式" for r in rels):
            continue
        kp_rel = kp_rels[0]
        kid = index.rel_to_id.get(kp_rel)
        if not kid:
            continue
        embeds = _select_innode_embeds(index, kid)
        if not embeds:
            continue

        base_text = str(n.get("text", "")).rstrip()
        embed_lines = [_embed_wikilink(index, item["rel"]) for item in embeds]
        n["text"] = f"{base_text}\n" + "\n".join(embed_lines)
        other_nodes = [m for m in kept_nodes if m is not n]
        if protected_geometry_ids is None or nid not in protected_geometry_ids:
            new_w, new_h = _fit_kp_size(n, 330, _kp_default_height(len(embeds)), other_nodes)
            n["width"] = new_w
            n["height"] = new_h
        changes.append(
            {
                "kind": "innode_embed",
                "knowledge": kp_rel,
                "embeds": [item["rel"] for item in embeds],
                "node_id": nid,
            }
        )

    updated: dict[str, Any] = dict(data)
    updated["nodes"], updated["edges"] = kept_nodes, edges
    return updated, changes


def _kp_prereq_rels(index: VaultIndex, kp_rel: str) -> list[str]:
    kp_abs = index.mathmap_root / kp_rel
    kp_text = kp_abs.read_text(encoding="utf-8", errors="ignore")
    fm, _ = split_frontmatter(kp_text)
    out: list[str] = []
    for ref in extract_yaml_links(fm, exclude_keys=set()):
        if ref.source_zone != "yaml:先修知识":
            continue
        res = index.resolve_link(kp_abs, ref)
        if res.status == "md" and res.rel_to_mathmap and res.rel_to_mathmap != kp_rel:
            out.append(res.rel_to_mathmap)
    return out


def _transitive_reduce_dag_edges(
    nodes_set: set[str],
    edges: list[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Remove redundant shortcut chords (A->C when A->...->B->...->C exists) while preserving 100% reachability."""
    adj: dict[str, set[str]] = {n: set() for n in nodes_set}
    dedup: list[tuple[str, str]] = []
    for s, d in edges:
        if s in nodes_set and d in nodes_set and s != d and d not in adj[s]:
            adj[s].add(d)
            dedup.append((s, d))

    kept: list[tuple[str, str]] = []
    for s, d in dedup:
        stack = [w for w in adj[s] if w != d]
        seen = set(stack)
        seen.add(s)
        reachable = False
        while stack:
            cur = stack.pop()
            if cur == d:
                reachable = True
                break
            for nxt in adj.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        if not reachable:
            kept.append((s, d))
    return kept


def _resolve_col_y(
    col_items: list[str],
    target_cy: dict[str, float],
    heights: dict[str, int],
    gap: int = CANVAS_SIBLING_DY,
) -> dict[str, float]:
    """Place vertical top-Y positions for ordered items in one column without overlap, staying near targets."""
    if not col_items:
        return {}
    ys: list[float] = []
    for i, k in enumerate(col_items):
        h = heights[k]
        t_top = target_cy[k] - h / 2.0
        if i == 0:
            ys.append(t_top)
        else:
            prev_bot = ys[-1] + heights[col_items[i - 1]] + gap
            ys.append(max(t_top, prev_bot))
    mean_shift = sum((ys[i] + heights[k] / 2.0) - target_cy[k] for i, k in enumerate(col_items)) / len(col_items)
    if mean_shift > 0:
        ys = [y - mean_shift * 0.5 for y in ys]
    return {k: ys[i] for i, k in enumerate(col_items)}


def _topological_kp_layers(
    index: VaultIndex,
    kp_rels: list[str],
    explicit_edges: list[tuple[str, str]] | None = None,
    *,
    transitive_reduce: bool = True,
) -> tuple[list[list[str]], list[tuple[str, str]]]:
    """Group section KPs into crossing-minimized, transitively-reduced topological DAG columns."""
    kp_set = set(kp_rels)
    order_rank = {k: i for i, k in enumerate(kp_rels)}
    edges: list[tuple[str, str]] = []
    seen_e: set[tuple[str, str]] = set()

    if explicit_edges is not None:
        raw_edges = [(s, d) for s, d in explicit_edges if s in kp_set and d in kp_set and s != d]
    else:
        raw_edges = []
        for kr in kp_rels:
            for pre in _kp_prereq_rels(index, kr):
                if pre in kp_set and pre != kr:
                    raw_edges.append((pre, kr))

    adj: dict[str, list[str]] = {k: [] for k in kp_rels}
    def _reaches(src: str, dst: str) -> bool:
        stack, vis = [src], set()
        while stack:
            cur = stack.pop()
            if cur == dst:
                return True
            if cur in vis:
                continue
            vis.add(cur)
            stack.extend(adj.get(cur, []))
        return False

    for s, d in raw_edges:
        if (s, d) in seen_e or _reaches(d, s):
            continue
        seen_e.add((s, d))
        edges.append((s, d))
        adj[s].append(d)

    if transitive_reduce and len(edges) > 1:
        edges = _transitive_reduce_dag_edges(kp_set, edges)

    parents: dict[str, list[str]] = {k: [] for k in kp_rels}
    children: dict[str, list[str]] = {k: [] for k in kp_rels}
    for s, d in edges:
        parents[d].append(s)
        children[s].append(d)

    rank: dict[str, int] = {}
    def _depth(k: str) -> int:
        if k in rank:
            return rank[k]
        ps = parents[k]
        rank[k] = (max(_depth(p) for p in ps) + 1) if ps else 0
        return rank[k]

    for k in kp_rels:
        _depth(k)

    max_col = max(rank.values(), default=0)
    columns: list[list[str]] = [[] for _ in range(max_col + 1)]
    for k in kp_rels:
        columns[rank[k]].append(k)
    columns = [c for c in columns if c]

    # 2-pass Barycenter ordering (Left->Right then Right->Left) to untangle edge crossings
    if len(columns) >= 2:
        for c_idx in range(1, len(columns)):
            prev_pos: dict[str, float] = {}
            for prev_col in columns[:c_idx]:
                n_prev = max(1, len(prev_col))
                for idx, pk in enumerate(prev_col):
                    prev_pos[pk] = (idx + 0.5) / n_prev
            columns[c_idx].sort(
                key=lambda k: (
                    (
                        sum(prev_pos[p] for p in parents.get(k, []) if p in prev_pos)
                        / max(1, sum(1 for p in parents.get(k, []) if p in prev_pos))
                    )
                    if any(p in prev_pos for p in parents.get(k, []))
                    else 0.5 + order_rank[k] * 1e-5,
                    order_rank[k],
                )
            )
        for c_idx in range(len(columns) - 2, -1, -1):
            nxt_pos: dict[str, float] = {}
            for later_col in columns[c_idx + 1 :]:
                n_lat = max(1, len(later_col))
                for idx, ck in enumerate(later_col):
                    nxt_pos[ck] = (idx + 0.5) / n_lat
            columns[c_idx].sort(
                key=lambda k: (
                    (
                        sum(nxt_pos[ch] for ch in children.get(k, []) if ch in nxt_pos)
                        / max(1, sum(1 for ch in children.get(k, []) if ch in nxt_pos))
                    )
                    if any(ch in nxt_pos for ch in children.get(k, []))
                    else 0.5 + order_rank[k] * 1e-5,
                    order_rank[k],
                )
            )

    return columns, edges


def build_lesson_canvas_update(
    index: VaultIndex,
    lesson_abs: Path,
    canvas_abs: Path,
    parent_canvas_abs: Path | None = None,
    preserve_manual_layout: bool = False,
    lesson_spec: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update an L4 lesson Canvas from a lesson Markdown note.

    Standard spacing: `dx = 250px` across columns (`left -> KP -> right1 -> right2 tips`),
    `dy = 60px` vertically between sibling cards, multi-column attachment for example/KP `小提示`,
    and optional LLM `lesson_spec` topological DAG columns & causal edges.
    """
    canvas_rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    if is_forbidden_canvas_target(canvas_rel):
        raise ValueError(f"Forbidden Canvas target per AGENTS.md boundary: {canvas_rel}")

    lesson = _parse_lesson_structure(index, lesson_abs)
    changes: list[dict[str, Any]] = []

    if canvas_abs.is_file():
        data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        nodes: list[dict[str, Any]] = [dict(n) for n in data.get("nodes", [])]
        edges: list[dict[str, Any]] = [dict(e) for e in data.get("edges", [])]
        mm = data.get("mathmap")
    else:
        nodes = []
        edges = []
        mm = {
            "contract": "knowledge-canvas/v1",
            "level": "四层",
            "scope_key": lesson["scope_key"],
            "source_id": lesson["source_id"],
        }

    used_ids = {str(n.get("id", "")) for n in nodes} | {str(e.get("id", "")) for e in edges}
    existing_edges = {(str(e.get("fromNode")), str(e.get("toNode"))) for e in edges}
    protected_ids = {str(n.get("id", "")) for n in nodes} if preserve_manual_layout else None
    data_cur: dict[str, Any] = dict(data) if canvas_abs.is_file() else {}
    data_cur.update({"nodes": nodes, "edges": edges})
    if mm:
        data_cur["mathmap"] = mm

    by_rel = _canvas_node_targets(index, canvas_abs, data_cur)

    # 1. Header: Title card (if missing any `# ` title card)
    has_title = any(n.get("type") == "text" and str(n.get("text", "")).lstrip().startswith("# ") for n in nodes)
    if not has_title:
        tid = allocate_canvas_id(used_ids, seed=f"title:{canvas_rel}")
        tx, ty = _find_non_overlapping_pos(0, -240, 700, 130, nodes)
        nodes.append({"id": tid, "type": "text", "text": f"# {lesson['title']}", "x": tx, "y": ty, "width": 700, "height": 130})
        changes.append({"kind": "title_card", "node_id": tid})

    # 2. Header: Return-to-parent card (if parent provided and missing)
    has_return = any(n.get("type") == "text" and "返回上层" in str(n.get("text", "")) for n in nodes)
    if parent_canvas_abs is not None and not has_return:
        rid = allocate_canvas_id(used_ids, seed=f"return:{canvas_rel}")
        rx, ry = _find_non_overlapping_pos(780, -240, 380, 100, nodes)
        nodes.append(
            {
                "id": rid,
                "type": "text",
                "text": _format_return_link(canvas_abs, parent_canvas_abs),
                "x": rx,
                "y": ry,
                "width": 380,
                "height": 100,
            }
        )
        changes.append({"kind": "return_card", "node_id": rid})

    # 3. Header: Dedicated lesson practice entry card (only if present in lesson)
    practice_rel = lesson["practice_rel"]
    if practice_rel and practice_rel not in by_rel:
        pid = allocate_canvas_id(used_ids, seed=f"practice:{practice_rel}")
        px, py = _find_non_overlapping_pos(1360, -235, 250, 60, nodes)
        pnode = {"id": pid, "type": "text", "text": _card_wikilink(index, practice_rel), "x": px, "y": py, "width": 250, "height": 60}
        nodes.append(pnode)
        by_rel.setdefault(practice_rel, []).append(pnode)
        changes.append({"kind": "practice_card", "target": practice_rel, "node_id": pid})

    # 4. Body flow: standardized dx = 250px horizontally, dy = 60px sibling spacing
    index.load_atom_ids()

    def _kp_reserved_h(kp_rel: str) -> int:
        kid = index.rel_to_id.get(kp_rel)
        if not kid:
            return 200
        embeds = _select_innode_embeds(index, kid)
        return _kp_default_height(len(embeds)) if embeds else 200

    def _ensure_card(rel: str, desired_x: int, desired_y: int) -> dict[str, Any]:
        if rel in by_rel:
            return by_rel[rel][0]
        nid = allocate_canvas_id(used_ids, seed=f"card:{canvas_rel}:{rel}")
        is_kp = is_kp_category(category_of(rel))
        card_w = CANVAS_KP_WIDTH if is_kp else CANVAS_LEAF_WIDTH
        card_h = _kp_reserved_h(rel) if is_kp else CANVAS_LEAF_HEIGHT
        px, py = _find_non_overlapping_pos(desired_x, desired_y, card_w, card_h, nodes)
        node: dict[str, Any] = {
            "id": nid,
            "type": "text",
            "text": _card_wikilink(index, rel),
            "x": px,
            "y": py,
            "width": card_w,
            "height": card_h,
        }
        nodes.append(node)
        by_rel.setdefault(rel, []).append(node)
        changes.append({"kind": "content_card", "target": rel, "node_id": nid})
        return node

    def _ensure_edge(
        src_id: str,
        dst_id: str,
        from_side: str = "right",
        to_side: str = "left",
        label: str | None = None,
        color: str | None = None,
    ) -> None:
        if (src_id, dst_id) in existing_edges or src_id == dst_id:
            return
        eid = allocate_canvas_id(used_ids, seed=f"edge:{src_id}:{dst_id}")
        eobj: dict[str, Any] = {"id": eid, "fromNode": src_id, "fromSide": from_side, "toNode": dst_id, "toSide": to_side}
        clean_lbl = _clean_visual_edge_label(label)
        if clean_lbl:
            eobj["label"] = clean_lbl
        if color and str(color) in ("1", "2", "3", "4", "5", "6"):
            eobj["color"] = str(color)
        edges.append(eobj)
        existing_edges.add((src_id, dst_id))
        changes.append({"kind": "edge", "from": src_id, "to": dst_id, "edge_id": eid})

    def _stack_ys(center_y: float, count: int, item_h: int = CANVAS_LEAF_HEIGHT, dy: int = CANVAS_SIBLING_DY) -> list[int]:
        if count <= 0:
            return []
        total_h = count * item_h + (count - 1) * dy
        top_y = int(round(center_y - total_h / 2.0))
        return [top_y + i * (item_h + dy) for i in range(count)]

    # Support optional LLM-authored multi-hop lesson topology (`columns` + `edges`)
    if isinstance(lesson_spec, dict) and lesson_spec.get("columns"):
        spec_nodes: dict[str, dict[str, Any]] = {}
        cur_x = int(lesson_spec.get("start_x", -50))
        base_cy = float(lesson_spec.get("center_y", 260))
        for col_items in lesson_spec["columns"]:
            rels = [str(r) for r in col_items if r]
            if not rels:
                continue
            is_kp_col = any(is_kp_category(category_of(r)) for r in rels)
            col_w = CANVAS_KP_WIDTH if is_kp_col else CANVAS_LEAF_WIDTH
            item_h = 180 if is_kp_col else CANVAS_LEAF_HEIGHT
            ys = _stack_ys(base_cy, len(rels), item_h=item_h, dy=CANVAS_SIBLING_DY)
            for rel, cy in zip(rels, ys):
                spec_nodes[rel] = _ensure_card(rel, cur_x, cy)
            cur_x += col_w + CANVAS_COL_GAP_DX
        raw_spec_edges = [
            (str(ed.get("from", "")), str(ed.get("to", "")))
            for ed in (lesson_spec.get("edges") or [])
            if str(ed.get("from", "")) in spec_nodes and str(ed.get("to", "")) in spec_nodes
        ]
        reduced_spec_edges = set(_transitive_reduce_dag_edges(set(spec_nodes.keys()), raw_spec_edges))
        for ed in lesson_spec.get("edges") or []:
            s_rel, d_rel = str(ed.get("from", "")), str(ed.get("to", ""))
            if (s_rel, d_rel) in reduced_spec_edges:
                _ensure_edge(
                    str(spec_nodes[s_rel]["id"]),
                    str(spec_nodes[d_rel]["id"]),
                    from_side=str(ed.get("fromSide") or "right"),
                    to_side=str(ed.get("toSide") or "left"),
                    label=ed.get("label"),
                    color=ed.get("color"),
                )
    else:
        left_x = -50
        kp_x = left_x + CANVAS_LEAF_WIDTH + CANVAS_COL_GAP_DX      # 450
        right1_x = kp_x + CANVAS_KP_WIDTH + CANVAS_COL_GAP_DX       # 1030
        right2_x = right1_x + CANVAS_LEAF_WIDTH + CANVAS_COL_GAP_DX # 1530

        row_y = 140
        row_kp_nodes: list[tuple[str, dict[str, Any]]] = []
        for row in lesson["rows"]:
            kp_rel = row["knowledge"]
            kp_node: dict[str, Any] | None = None
            kp_h = 200 if kp_rel else CANVAS_LEAF_HEIGHT
            if kp_rel:
                kp_node = _ensure_card(kp_rel, kp_x, row_y)
                anchor_y = int(round(float(kp_node["y"])))
                kp_h = int(round(float(kp_node.get("height", 200))))
                row_kp_nodes.append((kp_rel, kp_node))
            else:
                anchor_y = row_y

            center_y = anchor_y + kp_h / 2.0

            # Left problems (`dy = 60`, `dx = 250`)
            left_list = row["left"]
            left_ys = _stack_ys(center_y, len(left_list))
            for p_rel, ly in zip(left_list, left_ys):
                p_node = _ensure_card(p_rel, left_x, ly)
                if kp_node:
                    _ensure_edge(str(p_node["id"]), str(kp_node["id"]))

            # Right column 1: examples / follow-ups / KP-level tips (`dx = 250`, `dy = 60`)
            r1_items: list[tuple[str, str]] = list(row["right"]) + [("小提示", tr) for tr in row.get("tips", [])]
            r1_ys = _stack_ys(center_y, len(r1_items))
            max_bottom = anchor_y + kp_h
            for ly in left_ys:
                max_bottom = max(max_bottom, ly + CANVAS_LEAF_HEIGHT)
            for (_, r_rel), ry in zip(r1_items, r1_ys):
                r_node = _ensure_card(r_rel, right1_x, ry)
                r_actual_y = int(round(float(r_node["y"])))
                max_bottom = max(max_bottom, r_actual_y + int(round(float(r_node.get("height", CANVAS_LEAF_HEIGHT)))))
                if kp_node:
                    _ensure_edge(str(kp_node["id"]), str(r_node["id"]))
                # Right column 2: example-linked 小提示 (`dx = 250`)
                attached_tips = row.get("item_tips", {}).get(r_rel, [])
                if attached_tips:
                    r2_center = r_actual_y + float(r_node.get("height", CANVAS_LEAF_HEIGHT)) / 2.0
                    for tr, ty2 in zip(attached_tips, _stack_ys(r2_center, len(attached_tips))):
                        t_node = _ensure_card(tr, right2_x, ty2)
                        max_bottom = max(max_bottom, int(round(float(t_node["y"]))) + CANVAS_LEAF_HEIGHT)
                        _ensure_edge(str(r_node["id"]), str(t_node["id"]))

            row_y = max(row_y + kp_h, max_bottom) + CANVAS_SIBLING_DY

        # Connect intra-lesson KP prerequisite edges cleanly (`bottom->top` if stacked, else `right->left`)
        kp_node_map = dict(row_kp_nodes)
        for kp_rel, kp_node in row_kp_nodes:
            for pre_rel in _kp_prereq_rels(index, kp_rel):
                pre_node = kp_node_map.get(pre_rel)
                if not pre_node:
                    continue
                same_col = abs(float(pre_node["x"]) - float(kp_node["x"])) < 80
                if same_col:
                    _ensure_edge(str(pre_node["id"]), str(kp_node["id"]), from_side="bottom", to_side="top")
                else:
                    _ensure_edge(str(pre_node["id"]), str(kp_node["id"]))

    # 5. Embed verified focus / concise non-dup formula inside each knowledge card (and remove standalone boxes)
    final_data, concept_changes = _attach_concepts_to_data(
        index, canvas_abs, data_cur, protected_geometry_ids=protected_ids,
        require_generated_evidence=preserve_manual_layout,
    )
    changes.extend(concept_changes)
    return final_data, changes


def apply_master_link_mapping(
    canvas_abs: Path,
    mapping: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Replace reviewed old->new link targets inside a Canvas while preserving aliases and geometry."""
    data = json.loads(canvas_abs.read_text(encoding="utf-8"))
    nodes: list[dict[str, Any]] = [dict(n) for n in data.get("nodes", [])]
    changes: list[dict[str, Any]] = []

    for node in nodes:
        nid = str(node.get("id", ""))
        if node.get("type") == "file" and node.get("file"):
            old_f = str(node["file"])
            if old_f in mapping:
                node["file"] = mapping[old_f]
                changes.append({"node_id": nid, "field": "file", "old": old_f, "new": mapping[old_f]})
        elif node.get("type") == "text" and node.get("text"):
            txt = str(node["text"])
            new_txt = txt
            for old_t, new_t in mapping.items():
                if old_t in new_txt:
                    new_txt = new_txt.replace(old_t, new_t)
            if new_txt != txt:
                node["text"] = new_txt
                changes.append({"node_id": nid, "field": "text"})

    out = dict(data)
    out["nodes"] = nodes
    return out, changes


def validate_canvas_payload(index: VaultIndex, canvas_abs: Path, data: dict[str, Any]) -> list[str]:
    """Strict pre-commit validation on generated Canvas JSON."""
    errors: list[str] = []
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    nids: set[str] = set()
    for n in nodes:
        nid = str(n.get("id", ""))
        if not nid or nid in nids:
            errors.append(f"invalid_or_duplicate_node_id:{nid}")
        nids.add(nid)
    eids: set[str] = set()
    for e in edges:
        eid = str(e.get("id", ""))
        if not eid or eid in eids:
            errors.append(f"invalid_or_duplicate_edge_id:{eid}")
        eids.add(eid)
        if str(e.get("fromNode", "")) not in nids or str(e.get("toNode", "")) not in nids:
            errors.append(f"dangling_edge:{eid}")
    for nid, ref in extract_canvas_links(data):
        res = index.resolve_link(canvas_abs, ref)
        if res.status == "broken":
            errors.append(f"broken_link:{nid}:{ref.raw}")
    return errors


def serialize_canvas(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent="\t") + "\n"


def _clean_canvas_label(raw: str) -> str:
    """Strip chapter/section ordinal numbers for canonical `canvas-<内容名称>.canvas` naming."""
    text = re.sub(r"^\s*(?:(?:第[一二三四五六七八九十百\d]+[章节]|[0-9]+(?:\.[0-9]+)+)\s*|[0-9]+\s+)", "", raw.strip())
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", text).strip(". ")
    return text or raw.strip() or "知识图谱"


def _extension_canvas_label(chapter_name: str, ext_stem: str) -> str:
    """Compute collision-safe L3 Canvas label for a chapter-level extension unit (e.g. 阅读与思考 / 小结)."""
    base = re.sub(r"[（(]学习单元[)）]\s*$", "", ext_stem.strip()).strip()
    cleaned = _clean_canvas_label(base)
    if cleaned in ("小结", "本章小结", "章末小结"):
        return f"{_clean_canvas_label(chapter_name)} {cleaned}"
    return cleaned


def _canvas_portal_link(canvas_abs: Path, target_canvas_abs: Path, label: str) -> str:
    rel = os.path.relpath(target_canvas_abs, canvas_abs.parent).replace(os.sep, "/")
    return f"[{label}]({quote(rel, safe='/.-_')})"


def build_section_canvas_update(
    index: VaultIndex,
    section_title: str,
    lesson_abs_list: list[Path],
    canvas_abs: Path,
    *,
    system_name: str,
    parent_canvas_abs: Path | None = None,
    l4_canvas_map: dict[Path, Path] | None = None,
    section_exercise_rel: str | None = None,
    section_intro_rel: str | None = None,
    section_spec: dict[str, Any] | None = None,
    source_id: str = "",
    preserve_manual_layout: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update an L3 section Canvas following references/section-canvas.md.

    - Consolidates `[课时详图：...]` links cleanly inside the `# section` title card.
    - Strips lesson-level worked examples & `小提示` so L3 focuses purely on section premise + KP DAG.
    - Places connected columns at `dx = 250px` horizontal gap and stacks siblings at `dy = 60px`
      vertical gap using either LLM-authored `section_spec` columns/edges or `先修知识` DAG layering.
    """
    canvas_rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    if is_forbidden_canvas_target(canvas_rel):
        raise ValueError(f"Forbidden Canvas target per AGENTS.md boundary: {canvas_rel}")

    index.load_atom_ids()
    changes: list[dict[str, Any]] = []
    if canvas_abs.is_file():
        data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        nodes: list[dict[str, Any]] = [dict(n) for n in data.get("nodes", [])]
        edges: list[dict[str, Any]] = [dict(e) for e in data.get("edges", [])]
        mm = data.get("mathmap")
    else:
        nodes, edges = [], []
        mm = {
            "contract": "knowledge-canvas/v1",
            "level": "三层",
            "scope_key": f"section:{section_title}",
            "source_id": source_id,
        }

    used_ids = {str(n.get("id", "")) for n in nodes} | {str(e.get("id", "")) for e in edges}
    existing_edges = {(str(e.get("fromNode")), str(e.get("toNode"))) for e in edges}
    protected_ids = {str(n.get("id", "")) for n in nodes} if preserve_manual_layout else None
    data_cur: dict[str, Any] = dict(data) if canvas_abs.is_file() else {}
    data_cur.update({"nodes": nodes, "edges": edges})
    if mm:
        data_cur["mathmap"] = mm
    by_rel = _canvas_node_targets(index, canvas_abs, data_cur)

    # 1. Header: Section title card (consolidating L4 `课时详图` portal links directly inside)
    if not any(n.get("type") == "text" and str(n.get("text", "")).lstrip().startswith("# ") for n in nodes):
        tid = allocate_canvas_id(used_ids, seed=f"l3-title:{canvas_rel}")
        header_lines = [f"# {section_title}"]
        if l4_canvas_map:
            for l_abs in lesson_abs_list:
                l4_abs = l4_canvas_map.get(l_abs)
                if l4_abs:
                    header_lines.append(_canvas_portal_link(canvas_abs, l4_abs, f"课时详图：{l_abs.stem}"))
        else:
            header_lines.extend(["", system_name])
        title_h = max(130, min(260, 74 + 26 * max(0, len(header_lines) - 1)))
        tx, ty = _find_non_overlapping_pos(0, -240, 700, title_h, nodes)
        nodes.append({"id": tid, "type": "text", "text": "\n".join(header_lines), "x": tx, "y": ty, "width": 700, "height": title_h})
        changes.append({"kind": "title_card", "node_id": tid})

    # 2. Header: Return to L2 chapter canvas
    if parent_canvas_abs is not None and not any("返回上层" in str(n.get("text", "")) for n in nodes):
        rid = allocate_canvas_id(used_ids, seed=f"l3-return:{canvas_rel}")
        rx, ry = _find_non_overlapping_pos(780, -240, 380, 100, nodes)
        nodes.append({"id": rid, "type": "text", "text": _format_return_link(canvas_abs, parent_canvas_abs), "x": rx, "y": ry, "width": 380, "height": 100})
        changes.append({"kind": "return_card", "node_id": rid})

    # 3. Header: Mandatory section exercise entry (`习题X.Y`)
    if section_exercise_rel and section_exercise_rel not in by_rel:
        eid = allocate_canvas_id(used_ids, seed=f"l3-ex:{section_exercise_rel}")
        ex_x, ex_y = _find_non_overlapping_pos(1220, -235, 330, 60, nodes)
        enode = {"id": eid, "type": "text", "text": _card_wikilink(index, section_exercise_rel), "x": ex_x, "y": ex_y, "width": 330, "height": 60}
        nodes.append(enode)
        by_rel.setdefault(section_exercise_rel, []).append(enode)
        changes.append({"kind": "section_exercise_card", "target": section_exercise_rel, "node_id": eid})

    # Collect unique knowledge points & section-level intro across lessons in reading order
    kp_rels: list[str] = []
    seen_kps: set[str] = set()
    intro_target_kp: str | None = None
    fallback_intro: tuple[str, str | None] | None = None
    for l_abs in lesson_abs_list:
        parsed = _parse_lesson_structure(index, l_abs)
        for row in parsed["rows"]:
            target_kp = row["knowledge"]
            for p in row["left"]:
                if section_intro_rel is None and Path(p).name.startswith(("情境引入-", "情景引入-")):
                    section_intro_rel = p
                    intro_target_kp = target_kp
                elif fallback_intro is None:
                    fallback_intro = (p, target_kp)
        for row in parsed["rows"]:
            kr = row["knowledge"]
            if kr and kr not in seen_kps:
                seen_kps.add(kr)
                kp_rels.append(kr)

    if section_intro_rel is None and fallback_intro is not None:
        section_intro_rel, intro_target_kp = fallback_intro

    def _norm_sec_rel(raw: Any) -> str:
        val = str(raw or "").strip()
        if index.output_dir not in ("", "."):
            prefix = f"{index.output_dir}/"
            if val.startswith(prefix):
                return val[len(prefix):]
        return val

    # Optional LLM section_spec overrides (`opening_premise`, `included_kps`, `columns`, `edges`)
    intro_is_embedded_kp = False
    intro_embed_syntax = "md"
    if isinstance(section_spec, dict):
        if section_spec.get("included_kps"):
            kp_rels = [_norm_sec_rel(r) for r in section_spec["included_kps"] if str(r).strip()]
        op = section_spec.get("opening_premise")
        if op == "none":
            section_intro_rel = None
        elif isinstance(op, str) and op.strip():
            section_intro_rel = _norm_sec_rel(op)
            intro_is_embedded_kp = is_kp_category(category_of(section_intro_rel))
            intro_embed_syntax = "wiki" if intro_is_embedded_kp else "md"
            if intro_is_embedded_kp and section_intro_rel in kp_rels:
                kp_rels = [r for r in kp_rels if r != section_intro_rel]
        elif isinstance(op, dict) and op.get("rel"):
            section_intro_rel = _norm_sec_rel(op["rel"])
            intro_embed_syntax = str(op.get("embed_syntax") or ("wiki" if is_kp_category(category_of(section_intro_rel)) else "md"))
            intro_is_embedded_kp = is_kp_category(category_of(section_intro_rel))
            if intro_is_embedded_kp and section_intro_rel in kp_rels:
                kp_rels = [r for r in kp_rels if r != section_intro_rel]
            if op.get("target_kp"):
                intro_target_kp = _norm_sec_rel(op["target_kp"])

    # Determine topological DAG columns & edges (`dx = 250px`, `dy = 60px`)
    explicit_pairs: list[tuple[str, str]] | None = None
    explicit_edge_meta: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(section_spec, dict) and isinstance(section_spec.get("edges"), list):
        explicit_pairs = []
        for ed in section_spec["edges"]:
            sr, dr = _norm_sec_rel(ed.get("from", "")), _norm_sec_rel(ed.get("to", ""))
            if sr and dr:
                explicit_pairs.append((sr, dr))
                explicit_edge_meta[(sr, dr)] = dict(ed)

    if isinstance(section_spec, dict) and isinstance(section_spec.get("columns"), list) and section_spec["columns"]:
        columns = [[_norm_sec_rel(r) for r in col if _norm_sec_rel(r) in set(kp_rels)] for col in section_spec["columns"]]
        columns = [c for c in columns if c]
        listed = {r for col in columns for r in col}
        remaining = [r for r in kp_rels if r not in listed]
        if remaining:
            columns.append(remaining)
        _, dag_edges = _topological_kp_layers(index, kp_rels, explicit_edges=explicit_pairs)
    else:
        columns, dag_edges = _topological_kp_layers(index, kp_rels, explicit_edges=explicit_pairs)

    def _kp_box_h(kp_rel: str) -> int:
        kid = index.rel_to_id.get(kp_rel)
        if not kid:
            return 160
        embeds = _select_innode_embeds(index, kid)
        return _kp_default_height(len(embeds)) if embeds else 160

    # Compute column X coordinates separated strictly by `dx = 250px`
    kp_start_x = 350 if section_intro_rel else 260
    intro_w = 485 if intro_is_embedded_kp else 320
    intro_h = 240 if intro_is_embedded_kp else 120
    intro_x = kp_start_x - CANVAS_COL_GAP_DX - intro_w

    # Determine vertical centering based on tallest column
    col_heights = [
        sum(_kp_box_h(kr) for kr in col) + CANVAS_SIBLING_DY * max(0, len(col) - 1)
        for col in columns
    ]
    mid_y = max(300.0, 80.0 + (max(col_heights, default=200) / 2.0))

    # 4. Body start: Section-level scenario intro / embedded foundational KP premise
    intro_node: dict[str, Any] | None = None
    if section_intro_rel:
        if section_intro_rel in by_rel:
            intro_node = by_rel[section_intro_rel][0]
        else:
            iid = allocate_canvas_id(used_ids, seed=f"l3-intro:{section_intro_rel}")
            ix, iy = _find_non_overlapping_pos(intro_x, int(round(mid_y - intro_h / 2.0)), intro_w, intro_h, nodes)
            if intro_embed_syntax == "wiki":
                intro_text = _embed_wikilink(index, section_intro_rel)
            else:
                rel_img = os.path.relpath(index.mathmap_root / section_intro_rel, canvas_abs.parent).replace(os.sep, "/")
                intro_text = f"![]({quote(rel_img, safe='/.-_')})"
            intro_node = {"id": iid, "type": "text", "text": intro_text, "x": ix, "y": iy, "width": intro_w, "height": intro_h}
            nodes.append(intro_node)
            by_rel.setdefault(section_intro_rel, []).append(intro_node)
            changes.append({"kind": "section_intro_card", "target": section_intro_rel, "node_id": iid})

    # 5. Body backbone: Tree-center vertically aligned topological columns (`dx = 250px`, `dy >= 60px`)
    kp_heights = {kr: _kp_box_h(kr) for col in columns for kr in col}
    kp_col_idx = {kr: c_idx for c_idx, col in enumerate(columns) for kr in col}
    col_parents_map: dict[str, list[str]] = {kr: [] for kr in kp_heights}
    col_children_map: dict[str, list[str]] = {kr: [] for kr in kp_heights}
    for s_rel, d_rel in dag_edges:
        if s_rel in kp_col_idx and d_rel in kp_col_idx and kp_col_idx[s_rel] < kp_col_idx[d_rel]:
            col_parents_map[d_rel].append(s_rel)
            col_children_map[s_rel].append(d_rel)

    y_top: dict[str, float] = {}
    for col in columns:
        total_h = sum(kp_heights[kr] for kr in col) + CANVAS_SIBLING_DY * max(0, len(col) - 1)
        cy_init = max(0.0, mid_y - total_h / 2.0)
        for kr in col:
            y_top[kr] = cy_init
            cy_init += kp_heights[kr] + CANVAS_SIBLING_DY

    # 2-pass Tree-Center Vertical Alignment (Right->Left parent centering, Left->Right leaf alignment)
    if len(columns) >= 2:
        for c_idx in range(len(columns) - 2, -1, -1):
            col = columns[c_idx]
            targets = {
                kr: (
                    sum(y_top[ch] + kp_heights[ch] / 2.0 for ch in col_children_map[kr]) / len(col_children_map[kr])
                    if col_children_map[kr]
                    else y_top[kr] + kp_heights[kr] / 2.0
                )
                for kr in col
            }
            y_top.update(_resolve_col_y(col, targets, kp_heights, CANVAS_SIBLING_DY))
        for c_idx in range(1, len(columns)):
            col = columns[c_idx]
            targets = {
                kr: (
                    sum(y_top[p] + kp_heights[p] / 2.0 for p in col_parents_map[kr]) / len(col_parents_map[kr])
                    if (col_parents_map[kr] and not col_children_map[kr])
                    else y_top[kr] + kp_heights[kr] / 2.0
                )
                for kr in col
            }
            y_top.update(_resolve_col_y(col, targets, kp_heights, CANVAS_SIBLING_DY))
        min_top = min(y_top.values(), default=60.0)
        if min_top < 40.0:
            shift = 40.0 - min_top
            for kr in y_top:
                y_top[kr] += shift

    kp_nodes: dict[str, dict[str, Any]] = {}
    col_x = kp_start_x
    for col in columns:
        for kp_rel in col:
            kh = kp_heights[kp_rel]
            if kp_rel in by_rel:
                kp_nodes[kp_rel] = by_rel[kp_rel][0]
            else:
                nid = allocate_canvas_id(used_ids, seed=f"l3-kp:{canvas_rel}:{kp_rel}")
                px, py = _find_non_overlapping_pos(col_x, int(round(y_top[kp_rel])), CANVAS_KP_WIDTH, kh, nodes)
                knode = {
                    "id": nid,
                    "type": "text",
                    "text": _card_wikilink(index, kp_rel),
                    "mathmap_file": _vault_rel(index.output_dir, kp_rel),
                    "x": px,
                    "y": py,
                    "width": CANVAS_KP_WIDTH,
                    "height": kh,
                }
                if index.rel_to_id.get(kp_rel):
                    knode["mathmap_atom_id"] = index.rel_to_id[kp_rel]
                nodes.append(knode)
                by_rel.setdefault(kp_rel, []).append(knode)
                kp_nodes[kp_rel] = knode
                changes.append({"kind": "kp_card", "target": kp_rel, "node_id": nid})
        col_x += CANVAS_KP_WIDTH + CANVAS_COL_GAP_DX

    # Connect opening intro/premise -> initial KPs
    intro_targets: list[str] = []
    if isinstance(section_spec, dict) and isinstance(section_spec.get("intro_targets"), list):
        intro_targets = [_norm_sec_rel(r) for r in section_spec["intro_targets"] if _norm_sec_rel(r) in kp_nodes]
    elif intro_node and columns:
        # Connect to first topological layer (or specific intro_target_kp when DAG root unavailable)
        if columns[0]:
            intro_targets = list(columns[0])
        elif intro_target_kp and intro_target_kp in kp_nodes:
            intro_targets = [intro_target_kp]
    if intro_node and intro_targets:
        s_id = str(intro_node["id"])
        for tgt in intro_targets:
            d_id = str(kp_nodes[tgt]["id"])
            if (s_id, d_id) not in existing_edges and s_id != d_id:
                eid = allocate_canvas_id(used_ids, seed=f"l3-edge:{s_id}:{d_id}")
                eobj: dict[str, Any] = {"id": eid, "fromNode": s_id, "fromSide": "right", "toNode": d_id, "toSide": "left"}
                edges.append(eobj)
                existing_edges.add((s_id, d_id))
                changes.append({"kind": "edge", "from": s_id, "to": d_id, "edge_id": eid})

    # Connect forward-only, transitively-reduced KP -> KP edges (calm gray default, restrained non-generic labels)
    for s_rel, d_rel in dag_edges:
        if s_rel not in kp_nodes or d_rel not in kp_nodes:
            continue
        sn, dn = kp_nodes[s_rel], kp_nodes[d_rel]
        s_id, d_id = str(sn["id"]), str(dn["id"])
        if (s_id, d_id) in existing_edges:
            continue
        meta = explicit_edge_meta.get((s_rel, d_rel), {})
        # Guard against backward horizontal loop-back unless explicitly forced by section_spec sides
        if float(sn["x"]) > float(dn["x"]) + 80 and not (meta.get("fromSide") and meta.get("toSide")):
            continue
        same_col = abs(float(sn["x"]) - float(dn["x"])) < 80
        f_side = str(meta.get("fromSide") or ("bottom" if same_col else "right"))
        t_side = str(meta.get("toSide") or ("top" if same_col else "left"))
        eid = allocate_canvas_id(used_ids, seed=f"l3-prereq:{s_id}:{d_id}")
        eobj = {"id": eid, "fromNode": s_id, "fromSide": f_side, "toNode": d_id, "toSide": t_side}
        clean_lbl = _clean_visual_edge_label(meta.get("label"))
        if clean_lbl:
            eobj["label"] = clean_lbl
        if meta.get("color") and str(meta["color"]) in ("1", "2", "3", "4", "5", "6"):
            eobj["color"] = str(meta["color"])
        edges.append(eobj)
        existing_edges.add((s_id, d_id))
        changes.append({"kind": "prereq_edge", "from": s_id, "to": d_id, "edge_id": eid})

    # 6. Attach verified focus & concept cards beneath each KP (preserving L3 opening premise embeds)
    final_data, concept_changes = _attach_concepts_to_data(
        index, canvas_abs, data_cur, protected_geometry_ids=protected_ids,
        require_generated_evidence=preserve_manual_layout,
    )
    changes.extend(concept_changes)
    return final_data, changes


def _clean_kp_display_label(rel: str) -> str:
    stem = Path(rel).stem
    return re.sub(r"^知识点[-—–：:]\s*", "", stem) or stem


def _extract_l3_kp_graph(
    index: VaultIndex,
    l3_abs: Path,
    l3_data: dict[str, Any],
) -> tuple[list[str], list[tuple[str, str, dict[str, Any]]]]:
    """Extract ordered `知识点/` rels and directed KP->KP edges from an L3 section Canvas."""
    node_kp: dict[str, str] = {}
    kp_pos: dict[str, tuple[float, float]] = {}
    for nid, ref in extract_canvas_links(l3_data):
        res = index.resolve_link(l3_abs, ref)
        if res.status == "md" and res.rel_to_mathmap and is_kp_category(category_of(res.rel_to_mathmap)):
            node_kp.setdefault(nid, res.rel_to_mathmap)
    for n in l3_data.get("nodes", []):
        nid = str(n.get("id", ""))
        if nid in node_kp:
            kp_pos[node_kp[nid]] = (float(n.get("x", 0)), float(n.get("y", 0)))

    kp_order = sorted(kp_pos.keys(), key=lambda r: (kp_pos[r][0], kp_pos[r][1], r))
    kp_edges: list[tuple[str, str, dict[str, Any]]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for e in l3_data.get("edges", []):
        s_rel = node_kp.get(str(e.get("fromNode", "")))
        d_rel = node_kp.get(str(e.get("toNode", "")))
        if not s_rel or not d_rel or s_rel == d_rel or (s_rel, d_rel) in seen_pairs:
            continue
        seen_pairs.add((s_rel, d_rel))
        meta: dict[str, Any] = {}
        if e.get("fromEnd") == "arrow":
            meta["fromEnd"] = "arrow"
        if e.get("toEnd") is not None:
            meta["toEnd"] = e.get("toEnd")
        if e.get("label") and str(e.get("label")) != "先修推导":
            meta["label"] = str(e.get("label"))
        kp_edges.append((s_rel, d_rel, meta))
    return kp_order, kp_edges


def _discover_chapter_review_exercise(
    index: VaultIndex,
    system_name: str,
    chapter_name: str,
) -> str | None:
    """Locate chapter-level `复习参考题*.md` under `题型/按章节分类/<system>/<chapter>/`."""
    ex_dir = index.mathmap_root / "题型/按章节分类" / system_name / chapter_name
    if not ex_dir.is_dir():
        return None
    for cand in sorted(ex_dir.glob("*.md")):
        if "复习" in cand.stem:
            return cand.resolve().relative_to(index.mathmap_root).as_posix()
    return None


def _short_kp_alias(rel: str, max_len: int = 8) -> str:
    label = _clean_kp_display_label(rel)
    if len(label) <= max_len:
        return label
    for sep in ("与", "的", "及", "（", "("):
        if sep in label:
            head = label.split(sep, 1)[0].strip()
            if 2 <= len(head) <= max_len:
                return head
    return label[:max_len]


def _estimate_compact_card_width(label: str, min_w: int = 110, max_w: int = 220) -> int:
    longest = max((len(line) for line in label.splitlines()), default=len(label))
    return max(min_w, min(max_w, 48 + longest * 18))


def build_chapter_canvas_update(
    index: VaultIndex,
    *,
    title: str,
    section_entries: list[tuple[str, Path, dict[str, Any] | None]],
    extension_entries: list[tuple[str, Path]],
    canvas_abs: Path,
    parent_canvas_abs: Path | None = None,
    chapter_exercise_rel: str | None = None,
    chapter_themes: list[dict[str, Any]] | None = None,
    chapter_spec: dict[str, Any] | None = None,
    source_id: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update a minimalist top-down L2 chapter Canvas.

    Follows `references/chapter-canvas.md` (textbook `小结` knowledge-structure diagram style):
    - Top bar: at most 3 cards (title + lower links, return to L1, optional `复习参考题`).
    - Pure white cards: zero `group` boxes, zero decorative `color`, zero `![[...]]` embeds.
    - Body: top-down symmetric tree (`Row 1 optional macro themes -> Row 2 section L3 portals ->
      Row 3 concise short-label core 知识点 cards -> optional Row 4 bidirectional/paired cards`)
      with canonical `dx = 50` leaf gap and `dy = 106/90/74` tier spacing.
    - Hierarchy edges default to clean arrowless lines (`fromEnd="none", toEnd="none"`); explicit
      arrow styles (e.g. vertical bidirectional `↕`) are honored from `chapter_spec`.
    - Preserves all existing manual node IDs, coordinates, dimensions, texts, and edges.
    """
    canvas_rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    if is_forbidden_canvas_target(canvas_rel):
        raise ValueError(f"Forbidden Canvas target per AGENTS.md boundary: {canvas_rel}")

    changes: list[dict[str, Any]] = []
    if canvas_abs.is_file():
        data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        nodes: list[dict[str, Any]] = [dict(n) for n in data.get("nodes", [])]
        edges: list[dict[str, Any]] = [dict(e) for e in data.get("edges", [])]
        mm = data.get("mathmap")
    else:
        nodes, edges = [], []
        mm = {
            "contract": "knowledge-canvas/v1",
            "level": "二层",
            "scope_key": f"二层:{title}",
            "source_id": source_id,
        }

    used_ids = {str(n.get("id", "")) for n in nodes} | {str(e.get("id", "")) for e in edges}
    existing_edges = {(str(e.get("fromNode")), str(e.get("toNode"))) for e in edges}
    data_cur: dict[str, Any] = dict(data) if canvas_abs.is_file() else {}
    data_cur.update({"nodes": nodes, "edges": edges})
    if mm:
        data_cur["mathmap"] = mm
    by_rel = _canvas_node_targets(index, canvas_abs, data_cur)
    index.load_atom_ids()

    # 1. Top bar card 1: Chapter title + ordered links to sections (L3 Canvas) and extension/summary units
    title_node = next(
        (n for n in nodes if n.get("type") == "text" and str(n.get("text", "")).lstrip().startswith("# ")),
        None,
    )
    if title_node is None:
        tid = allocate_canvas_id(used_ids, seed=f"l2-title:{canvas_rel}")
        header_lines = [f"# {title}"]
        for sec_label, sec_l3_abs, _ in section_entries:
            header_lines.append(_canvas_portal_link(canvas_abs, sec_l3_abs, sec_label))
        for ext_label, ext_abs in extension_entries:
            header_lines.append(_canvas_portal_link(canvas_abs, ext_abs, ext_label))
        title_h = max(130, min(320, 64 + 24 * len(header_lines)))
        tx, ty = _find_non_overlapping_pos(0, -220, 700, title_h, nodes)
        title_node = {
            "id": tid,
            "type": "text",
            "text": "\n".join(header_lines) + "\n",
            "x": tx,
            "y": ty,
            "width": 700,
            "height": title_h,
        }
        nodes.append(title_node)
        changes.append({"kind": "title_card", "node_id": tid})
    title_id = str(title_node.get("id", ""))

    # 2. Top bar card 2: Return to L1 book atlas
    if parent_canvas_abs is not None and not any("返回上层" in str(n.get("text", "")) for n in nodes):
        rid = allocate_canvas_id(used_ids, seed=f"l2-return:{canvas_rel}")
        rx, ry = _find_non_overlapping_pos(780, -220, 380, 100, nodes)
        nodes.append(
            {
                "id": rid,
                "type": "text",
                "text": _format_return_link(canvas_abs, parent_canvas_abs),
                "x": rx,
                "y": ry,
                "width": 380,
                "height": 100,
            }
        )
        changes.append({"kind": "return_card", "node_id": rid})

    # 3. Top bar card 3 (optional): Chapter review exercise (`复习参考题`)
    if chapter_exercise_rel and chapter_exercise_rel not in by_rel:
        ex_id = allocate_canvas_id(used_ids, seed=f"l2-review:{chapter_exercise_rel}")
        ex_x, ex_y = _find_non_overlapping_pos(1220, -220, 330, 60, nodes)
        ex_node = {
            "id": ex_id,
            "type": "text",
            "text": _card_wikilink(index, chapter_exercise_rel),
            "x": ex_x,
            "y": ex_y,
            "width": 330,
            "height": 60,
        }
        nodes.append(ex_node)
        by_rel.setdefault(chapter_exercise_rel, []).append(ex_node)
        changes.append({"kind": "chapter_review_card", "target": chapter_exercise_rel, "node_id": ex_id})

    # 4. Top-down symmetric tree replicating textbook 小结 knowledge-structure diagram
    spec_themes = (
        chapter_spec.get("themes")
        if isinstance(chapter_spec, dict) and chapter_spec.get("themes") is not None
        else chapter_themes
    )
    section_overrides: dict[str, dict[str, Any]] = (
        dict(chapter_spec.get("sections", {}))
        if isinstance(chapter_spec, dict) and isinstance(chapter_spec.get("sections"), dict)
        else {}
    )
    has_themes = bool(spec_themes)
    title_bottom = int(round(float(title_node["y"]) + float(title_node["height"])))
    body_top = max(130, title_bottom + 70)
    row1_y = body_top
    row2_y = row1_y + L2_ROW_STEPS[0] if has_themes else body_top
    row3_y = row2_y + L2_ROW_STEPS[1]
    row4_y = row3_y + L2_ROW_STEPS[2]
    leaf_gap = L2_LEAF_GAP_DX
    section_gap = 60
    domain_gap = 100

    def _norm_rel(raw: str) -> str:
        text = str(raw or "").strip()
        if index.output_dir not in ("", "."):
            prefix = f"{index.output_dir}/"
            if text.startswith(prefix):
                return text[len(prefix):]
        return text

    def _body_portal_for(rel: str) -> dict[str, Any] | None:
        for cand in by_rel.get(rel, []):
            if str(cand.get("id", "")) != title_id:
                return cand
        return None

    def _add_edge(
        s_node: dict[str, Any],
        d_node: dict[str, Any],
        *,
        from_side: str = "bottom",
        to_side: str = "top",
        label: str | None = None,
        from_end: str = "none",
        to_end: str = "none",
        seed_prefix: str = "l2-edge",
    ) -> None:
        s_id, d_id = str(s_node["id"]), str(d_node["id"])
        if s_id == d_id or (s_id, d_id) in existing_edges:
            return
        eid = allocate_canvas_id(used_ids, seed=f"{seed_prefix}:{s_id}:{d_id}")
        eobj: dict[str, Any] = {
            "id": eid,
            "fromNode": s_id,
            "fromSide": from_side,
            "toNode": d_id,
            "toSide": to_side,
            "fromEnd": from_end,
            "toEnd": to_end,
        }
        if label:
            eobj["label"] = label
        edges.append(eobj)
        existing_edges.add((s_id, d_id))
        changes.append({"kind": "edge", "from": s_id, "to": d_id, "edge_id": eid})

    def _ensure_l2_kp_card(kp_rel: str, short_label: str, x: int, y: int, lw: int, lh: int) -> dict[str, Any]:
        if kp_rel in by_rel:
            return by_rel[kp_rel][0]
        kid = allocate_canvas_id(used_ids, seed=f"l2-kp:{canvas_rel}:{kp_rel}")
        kx, ky = _find_non_overlapping_pos(x, y, lw, lh, nodes)
        target = _vault_rel(index.output_dir, kp_rel[:-3] if kp_rel.endswith('.md') else kp_rel)
        knode: dict[str, Any] = {
            "id": kid,
            "type": "text",
            "text": f"[[{target}|{short_label}]]",
            "mathmap_file": _vault_rel(index.output_dir, kp_rel),
            "x": kx,
            "y": ky,
            "width": lw,
            "height": lh,
        }
        if index.rel_to_id.get(kp_rel):
            knode["mathmap_atom_id"] = index.rel_to_id[kp_rel]
        nodes.append(knode)
        by_rel.setdefault(kp_rel, []).append(knode)
        changes.append({"kind": "kp_card", "target": kp_rel, "node_id": kid})
        return knode

    # Determine domain boundaries for slightly wider gap between top-level themes
    sec_to_theme_idx: dict[str, int] = {}
    if spec_themes:
        for t_i, th in enumerate(spec_themes):
            for s in th.get("sections", []):
                sec_to_theme_idx[str(s)] = t_i

    cur_x = 0
    prev_theme_idx: int | None = None
    sec_nodes_by_label: dict[str, dict[str, Any]] = {}
    sec_x_spans: dict[str, tuple[int, int]] = {}
    title_text_nodes: dict[str, dict[str, Any]] = {}

    for sec_label, sec_l3_abs, staged_l3_data in section_entries:
        t_idx = sec_to_theme_idx.get(sec_label)
        if prev_theme_idx is not None:
            cur_x += domain_gap if (t_idx != prev_theme_idx) else section_gap
        prev_theme_idx = t_idx

        l3_rel = sec_l3_abs.resolve().relative_to(index.mathmap_root).as_posix()
        l3_data = staged_l3_data
        if l3_data is None and sec_l3_abs.is_file():
            try:
                l3_data = json.loads(sec_l3_abs.read_text(encoding="utf-8"))
            except Exception:
                l3_data = None

        sec_ov = section_overrides.get(sec_label, {})
        if not isinstance(sec_ov, dict):
            sec_ov = {}

        # Extract concise core KPs for Row 3 (capped at 4 in automated mode, or exact LLM spec list)
        kp_order: list[str] = []
        if sec_ov.get("core_kps") is not None:
            kp_order = [_norm_rel(k) for k in sec_ov.get("core_kps", []) if str(k).strip()]
            core_kps = kp_order
        else:
            if isinstance(l3_data, dict):
                kp_order, _ = _extract_l3_kp_graph(index, sec_l3_abs, l3_data)
            core_kps = kp_order[:4]

        orientation = str(sec_ov.get("orientation") or "horizontal").strip().lower()
        custom_aliases: dict[str, str] = (
            {_norm_rel(k): str(v) for k, v in sec_ov.get("aliases", {}).items()}
            if isinstance(sec_ov.get("aliases"), dict)
            else {}
        )
        sec_w = max(240, min(280, _estimate_compact_card_width(sec_label, min_w=240, max_w=280)))
        leaf_specs: list[tuple[str, str, int, int]] = []
        for kp_rel in core_kps:
            short_label = custom_aliases.get(kp_rel) or _short_kp_alias(kp_rel)
            if orientation == "vertical":
                lw, lh = 55, max(90, 28 * len(short_label) + 12)
            else:
                lw = _estimate_compact_card_width(short_label, min_w=110, max_w=160)
                lh = 56
            leaf_specs.append((kp_rel, short_label, lw, lh))

        leaves_total_w = (
            sum(w for _, _, w, _ in leaf_specs) + leaf_gap * max(0, len(leaf_specs) - 1)
            if leaf_specs
            else sec_w
        )
        span_w = max(sec_w, leaves_total_w)
        sec_start_x = cur_x
        sec_end_x = cur_x + span_w
        sec_center_x = (sec_start_x + sec_end_x) // 2

        # Row 2: Section portal card centered over its leaves
        sec_node = _body_portal_for(l3_rel)
        if sec_node is None:
            sid = allocate_canvas_id(used_ids, seed=f"l2-sec:{canvas_rel}:{l3_rel}")
            sx, sy = _find_non_overlapping_pos(sec_center_x - sec_w // 2, row2_y, sec_w, 64, nodes)
            sec_node = {
                "id": sid,
                "type": "text",
                "text": _canvas_portal_link(canvas_abs, sec_l3_abs, sec_label),
                "x": sx,
                "y": sy,
                "width": sec_w,
                "height": 64,
            }
            nodes.append(sec_node)
            by_rel.setdefault(l3_rel, []).append(sec_node)
            changes.append({"kind": "section_portal", "target": l3_rel, "node_id": sid})
        sec_nodes_by_label[sec_label] = sec_node
        sec_x_spans[sec_label] = (sec_start_x, sec_end_x)

        # Row 3: Concise short-label core KP cards centered horizontally under section card (`dx = 50`)
        row3_nodes_by_rel: dict[str, dict[str, Any]] = {}
        lx = sec_center_x - leaves_total_w // 2
        for kp_rel, short_label, lw, lh in leaf_specs:
            knode = _ensure_l2_kp_card(kp_rel, short_label, lx, row3_y, lw, lh)
            row3_nodes_by_rel[kp_rel] = knode
            _add_edge(sec_node, knode, from_side="bottom", to_side="top", from_end="none", to_end="none", seed_prefix="l2-sec-kp")
            lx += lw + leaf_gap

        # Optional Row 4: Paired / bidirectional cards (e.g. 列举法↔描述法, 子集↔真子集, 全称↔存在)
        for pair in sec_ov.get("paired_cards", []):
            if not isinstance(pair, dict):
                continue
            p_rel = _norm_rel(pair.get("parent_kp", ""))
            t_rel = _norm_rel(pair.get("target", ""))
            p_node = row3_nodes_by_rel.get(p_rel) or (by_rel[p_rel][0] if p_rel in by_rel else None)
            if not p_node or not t_rel:
                continue
            t_alias = str(pair.get("alias") or "").strip() or _short_kp_alias(t_rel)
            tw = _estimate_compact_card_width(t_alias, min_w=110, max_w=160)
            p_center = int(round(float(p_node["x"]) + float(p_node["width"]) / 2.0))
            r4_node = _ensure_l2_kp_card(t_rel, t_alias, p_center - tw // 2, row4_y, tw, 56)
            bidir = bool(pair.get("bidirectional"))
            directed = bool(pair.get("directed"))
            _add_edge(
                p_node,
                r4_node,
                from_side="bottom",
                to_side="top",
                from_end="arrow" if bidir else "none",
                to_end="arrow" if (bidir or directed) else "none",
                label=str(pair.get("label") or "").strip() or None,
                seed_prefix="l2-row4-pair",
            )

        cur_x = sec_end_x

    # 5. Row 1: Optional top-level macro themes (from 小结知识结构图)
    if spec_themes:
        theme_nodes: list[dict[str, Any]] = []
        for th in spec_themes:
            th_title = str(th.get("title", "")).strip()
            if not th_title:
                continue
            th_text = f"### {th_title}"
            existing_th = next((n for n in nodes if n.get("type") == "text" and str(n.get("text", "")).strip() == th_text), None)
            sec_list = [s for s in th.get("sections", []) if s in sec_nodes_by_label]
            if existing_th is None:
                th_w = _estimate_compact_card_width(th_title, min_w=180, max_w=260)
                if sec_list:
                    x_min = min(sec_x_spans[s][0] for s in sec_list)
                    x_max = max(sec_x_spans[s][1] for s in sec_list)
                    tx_pos = (x_min + x_max - th_w) // 2
                else:
                    tx_pos = 0
                th_id = allocate_canvas_id(used_ids, seed=f"l2-theme:{canvas_rel}:{th_title}")
                tx, ty = _find_non_overlapping_pos(tx_pos, row1_y, th_w, 64, nodes)
                existing_th = {"id": th_id, "type": "text", "text": th_text, "x": tx, "y": ty, "width": th_w, "height": 64}
                nodes.append(existing_th)
                changes.append({"kind": "theme_card", "title": th_title, "node_id": th_id})
            theme_nodes.append(existing_th)
            title_text_nodes[th_title] = existing_th
            for s in sec_list:
                _add_edge(existing_th, sec_nodes_by_label[s], from_side="bottom", to_side="top", from_end="none", to_end="none", seed_prefix="l2-theme-sec")
        for a_th, b_th in zip(theme_nodes, theme_nodes[1:]):
            _add_edge(a_th, b_th, from_side="right", to_side="left", from_end="none", to_end="none", seed_prefix="l2-theme-link")

    # 6. Optional explicit cross-links specified by LLM `chapter_spec.edges`
    if isinstance(chapter_spec, dict):
        def _resolve_spec_node(key: str) -> dict[str, Any] | None:
            norm = _norm_rel(key)
            if norm in by_rel:
                return by_rel[norm][0]
            if key in sec_nodes_by_label:
                return sec_nodes_by_label[key]
            return title_text_nodes.get(key)

        for e_spec in chapter_spec.get("edges", []):
            if not isinstance(e_spec, dict):
                continue
            sn = _resolve_spec_node(str(e_spec.get("from") or ""))
            dn = _resolve_spec_node(str(e_spec.get("to") or ""))
            if sn and dn:
                _add_edge(
                    sn,
                    dn,
                    from_side=str(e_spec.get("from_side") or "bottom"),
                    to_side=str(e_spec.get("to_side") or "top"),
                    from_end=str(e_spec.get("from_end") or "none"),
                    to_end=str(e_spec.get("to_end") or "none"),
                    label=str(e_spec.get("label") or "").strip() or None,
                    seed_prefix="l2-spec-edge",
                )

    return data_cur, changes


def build_hierarchy_canvas_update(
    index: VaultIndex,
    *,
    level_label: str,
    title: str,
    subtitle: str,
    child_entries: list[tuple[str, Path]],
    canvas_abs: Path,
    parent_canvas_abs: Path | None = None,
    source_id: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update an L1 (book) or L2 (chapter) overview Canvas."""
    canvas_rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    if is_forbidden_canvas_target(canvas_rel):
        raise ValueError(f"Forbidden Canvas target per AGENTS.md boundary: {canvas_rel}")
    changes: list[dict[str, Any]] = []
    if canvas_abs.is_file():
        data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        nodes = [dict(n) for n in data.get("nodes", [])]
        edges = [dict(e) for e in data.get("edges", [])]
        mm = data.get("mathmap")
    else:
        nodes, edges = [], []
        mm = {"contract": "knowledge-canvas/v1", "level": level_label, "scope_key": f"{level_label}:{title}", "source_id": source_id}

    used_ids = {str(n.get("id", "")) for n in nodes} | {str(e.get("id", "")) for e in edges}
    data_cur: dict[str, Any] = dict(data) if canvas_abs.is_file() else {}
    data_cur.update({"nodes": nodes, "edges": edges})
    if mm:
        data_cur["mathmap"] = mm
    by_rel = _canvas_node_targets(index, canvas_abs, data_cur)

    if not any(n.get("type") == "text" and str(n.get("text", "")).lstrip().startswith("# ") for n in nodes):
        tid = allocate_canvas_id(used_ids, seed=f"hier-title:{canvas_rel}")
        tx, ty = _find_non_overlapping_pos(0, -220, 700, 120, nodes)
        nodes.append({"id": tid, "type": "text", "text": f"# {title}\n\n{subtitle}", "x": tx, "y": ty, "width": 700, "height": 120})
        changes.append({"kind": "title_card", "node_id": tid})

    if parent_canvas_abs is not None and not any("返回上层" in str(n.get("text", "")) for n in nodes):
        rid = allocate_canvas_id(used_ids, seed=f"hier-return:{canvas_rel}")
        rx, ry = _find_non_overlapping_pos(780, -220, 380, 100, nodes)
        nodes.append({"id": rid, "type": "text", "text": _format_return_link(canvas_abs, parent_canvas_abs), "x": rx, "y": ry, "width": 380, "height": 100})
        changes.append({"kind": "return_card", "node_id": rid})

    cx, cy = 0, 80
    for idx_i, (label, target_abs) in enumerate(child_entries):
        target_rel = target_abs.resolve().relative_to(index.mathmap_root).as_posix()
        if target_rel in by_rel:
            continue
        cid = allocate_canvas_id(used_ids, seed=f"hier-child:{canvas_rel}:{target_rel}")
        px, py = _find_non_overlapping_pos(cx, cy, 340, 84, nodes)
        cnode = {"id": cid, "type": "text", "text": _canvas_portal_link(canvas_abs, target_abs, label), "x": px, "y": py, "width": 340, "height": 84}
        nodes.append(cnode)
        by_rel.setdefault(target_rel, []).append(cnode)
        changes.append({"kind": "child_portal", "target": target_rel, "node_id": cid})
        if (idx_i + 1) % 3 == 0:
            cx = 0
            cy += 140
        else:
            cx += 400
    return data_cur, changes


def _sync_lesson_canvas_property(lesson_abs: Path, canvas_rel_to_vault: str) -> str | None:
    """Ensure lesson YAML has `canvas: ["[[Mathmap/canvas/...]]"]` without altering body or backlinks."""
    from canvas_core import set_yaml_property

    raw = lesson_abs.read_text(encoding="utf-8")
    ymap = get_yaml_map(raw)
    desired = [f"[[{canvas_rel_to_vault}]]"]
    if ymap.get("canvas") == desired:
        return None
    updated = set_yaml_property(raw, "canvas", desired)
    return updated if updated != raw else None


def _nat_sort_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", text)]


def _load_org_rank_maps(
    index: VaultIndex, system_name: str
) -> tuple[dict[str, int], dict[tuple[str, str], int], dict[str, int]]:
    """Read canonical chapter/section/lesson textbook ordering from 组织层/<system_name>.md."""
    from canvas_core import extract_body_links

    org_abs = index.mathmap_root / "组织层" / f"{system_name}.md"
    ch_rank: dict[str, int] = {}
    sec_rank: dict[tuple[str, str], int] = {}
    rel_rank: dict[str, int] = {}
    org_files: list[Path] = []
    if org_abs.is_file():
        org_files.append(org_abs)
    else:
        cm_path = index.mathmap_root / "_cardification/cardification-manifest.json"
        if cm_path.is_file():
            try:
                cm = json.loads(cm_path.read_text(encoding="utf-8"))
                ch_list = ((cm.get("textbook_structure") or {}).get("chapter_organization_files") or [])
                for rel_ch in ch_list:
                    p = index.mathmap_root / str(rel_ch)
                    if p.is_file():
                        org_files.append(p)
            except Exception:
                org_files = []
    if not org_files:
        return ch_rank, sec_rank, rel_rank
    rank = 0
    for cur_org in org_files:
        _, body = split_frontmatter(cur_org.read_text(encoding="utf-8", errors="ignore"))
        for ref in extract_body_links(body):
            res = index.resolve_link(cur_org, ref)
            if res.status != "md" or not res.rel_to_mathmap:
                continue
            parts = Path(res.rel_to_mathmap).parts
            if len(parts) >= 4 and parts[0] == "知识串联" and parts[1] == system_name:
                rel_rank.setdefault(res.rel_to_mathmap, rank)
                ch_rank.setdefault(parts[2], rank)
                if len(parts) >= 5:
                    sec_rank.setdefault((parts[2], parts[3]), rank)
                rank += 1
    return ch_rank, sec_rank, rel_rank


def build_full_scope_canvases(
    vault: Path,
    system_name: str,
    *,
    chapter_filter: str | None = None,
    output_dir: str = "Mathmap",
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
    sync_lesson_props: bool = True,
    preserve_manual_layout: bool = False,
    active_lesson_manifest: dict[str, Any] | None = None,
    layout_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build/update full L4 -> L3 -> L2 -> L1 Canvas hierarchy + canvas/索引.md for a formal textbook."""
    vault = vault.resolve()
    from subject_profiles import uses_lesson_canvas
    if uses_lesson_canvas(vault, output_dir):
        raise ValueError("Build in the source package and publish BSBSRJA via migrate_source_canvases.py")
    if preserve_manual_layout and active_lesson_manifest is None:
        raise ValueError("Safe full-scope requires a source-active lesson manifest")
    index = VaultIndex(vault, output_dir=output_dir)
    index.load_atom_ids()

    ks_root = index.mathmap_root / "知识串联" / system_name
    if not ks_root.is_dir():
        raise FileNotFoundError(f"Textbook 知识串联 directory not found (non-knowledge sources cannot build Canvas): {ks_root}")

    source_report = index.mathmap_root / "chunking-report.json"
    reviewed_report = json.loads(source_report.read_text(encoding="utf-8")) if source_report.is_file() else None
    card_manifest_path = index.mathmap_root / "_cardification/cardification-manifest.json"
    card_manifest = json.loads(card_manifest_path.read_text(encoding="utf-8")) if card_manifest_path.is_file() else None

    def add_reviewed_physics(data: dict[str, Any], changes: list) -> None:
        if reviewed_report is None:
            return
        from subject_canvas_view import add_subject_references
        count = add_subject_references(data, reviewed_report)
        if count:
            changes.append({"kind": "reviewed_subject_references", "count": count})

    from canvas_manifest import validate_active_lesson_manifest
    active_paths, exposition_views = validate_active_lesson_manifest(index, system_name, active_lesson_manifest)
    index.source_exposition_views = exposition_views
    consumed_active_paths: set[Path] = set()

    ch_rank, sec_rank, rel_rank = _load_org_rank_maps(index, system_name)

    def _lesson_sort_key(path: Path) -> tuple[int, list[Any], str]:
        rel = path.resolve().relative_to(index.mathmap_root).as_posix()
        ym = get_yaml_map(path.read_text(encoding="utf-8", errors="ignore"))
        return (rel_rank.get(rel, 10**9), _nat_sort_key(str(ym.get("source_organizer_key") or "")), path.name)

    chapters: dict[str, dict[str, list[Path]]] = {}
    chapter_extensions: dict[str, list[Path]] = {}
    source_id = ""
    ch_dirs = sorted(
        (p for p in ks_root.iterdir() if p.is_dir() and not p.name.startswith(".")),
        key=lambda p: (ch_rank.get(p.name, 10**9), p.name),
    )
    for ch_dir in ch_dirs:
        if chapter_filter and ch_dir.name != chapter_filter:
            continue
        sections_map: dict[str, list[Path]] = {}
        sec_dirs = sorted(
            (p for p in ch_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: (sec_rank.get((ch_dir.name, p.name), 10**9), _nat_sort_key(p.name), p.name),
        )
        ext_units: list[Path] = []
        from canvas_audit import EXTENSION_UNIT_TOKENS
        for sec_dir in sec_dirs:
            raw_lessons = sorted((p for p in sec_dir.glob("*.md") if p.is_file() and (active_paths is None or p.resolve() in active_paths)), key=_lesson_sort_key)
            lessons: list[Path] = []
            for p_md in raw_lessons:
                ym_p = get_yaml_map(p_md.read_text(encoding="utf-8", errors="ignore"))
                role_p = str(ym_p.get("organizer_role") or "")
                if (
                    role_p in ("extension-unit", "summary-unit")
                    or ym_p.get("canvas_eligible") is False
                    or ym_p.get("presentation") == "whole-source"
                    or any(tok in p_md.stem for tok in EXTENSION_UNIT_TOKENS)
                ):
                    ext_units.append(p_md)
                    consumed_active_paths.add(p_md.resolve())
                else:
                    lessons.append(p_md)
            consumed_active_paths.update(p.resolve() for p in lessons)
            if lessons:
                sections_map[sec_dir.name] = lessons
                if not source_id:
                    ymap = get_yaml_map(lessons[0].read_text(encoding="utf-8", errors="ignore"))
                    source_id = str(ymap.get("source_id") or "")
        for ext_md in sorted((p for p in ch_dir.glob("*.md") if p.is_file()), key=_lesson_sort_key):
            ymap = get_yaml_map(ext_md.read_text(encoding="utf-8", errors="ignore"))
            if ymap.get("organizer_role") in ("lesson-unit", "extension-unit", "summary-unit") and (active_paths is None or ext_md.resolve() in active_paths):
                if (
                    ymap.get("organizer_role") in ("extension-unit", "summary-unit")
                    or ymap.get("canvas_eligible") is False
                    or ymap.get("presentation") == "whole-source"
                    or any(tok in ext_md.stem for tok in EXTENSION_UNIT_TOKENS)
                ):
                    ext_units.append(ext_md)
                else:
                    sec_name = ext_md.stem.removesuffix("（学习单元）")
                    orgs = ymap.get("所属组织") or []
                    if isinstance(orgs, str):
                        orgs = [orgs]
                    for org_val in orgs:
                        m = re.search(r"#([^\]|]+)", str(org_val))
                        if m:
                            sec_name = m.group(1).strip()
                            break
                    sections_map.setdefault(sec_name, []).append(ext_md)
                consumed_active_paths.add(ext_md.resolve())
                if not source_id:
                    source_id = str(ymap.get("source_id") or "")
        if sections_map or ext_units:
            ordered_sections = dict(
                sorted(
                    sections_map.items(),
                    key=lambda kv: (sec_rank.get((ch_dir.name, kv[0]), 10**9), _nat_sort_key(kv[0]), kv[0]),
                )
            )
            chapters[ch_dir.name] = ordered_sections
            chapter_extensions[ch_dir.name] = ext_units

    if reviewed_report and reviewed_report.get("hierarchy"):
        records = {l["lesson_key"]: l for l in reviewed_report["lessons"]}
        chapters, chapter_extensions = {}, {}
        for chapter in reviewed_report["hierarchy"]:
            sections_map = {}
            for section in chapter.get("sections", []):
                sections_map[section["title"]] = [index.mathmap_root / records[l["key"]]["path"] for l in section.get("lessons", [])]
            chapters[chapter["title"]] = sections_map
            chapter_extensions[chapter["title"]] = [index.mathmap_root / records[e["key"]]["path"] for e in chapter.get("extension_units", [])]

    if active_paths is not None and consumed_active_paths != active_paths:
        raise ValueError("Active lesson manifest contains undiscovered hierarchy paths: " + str(sorted(str(p) for p in active_paths - consumed_active_paths)))

    if not chapters:
        raise ValueError(f"No lesson units found under {ks_root} (filter={chapter_filter})")

    staged_canvases: dict[Path, str] = {}
    staged_lessons: dict[Path, str] = {}
    summary_items: list[dict[str, Any]] = []
    preservation_conflicts: list[dict[str, Any]] = []

    def record_preservation_conflicts(path, changes):
        blocked = [change for change in changes if change.get("kind") == "blocked_unproven_manual_concept"]
        if blocked:
            preservation_conflicts.append({"canvas": path.relative_to(index.mathmap_root).as_posix(), "manual_nodes": blocked})
    lesson_specs = (
        dict(layout_spec.get("lesson_specs", {}))
        if isinstance(layout_spec, dict) and isinstance(layout_spec.get("lesson_specs"), dict)
        else {}
    )
    section_specs = (
        dict(layout_spec.get("section_specs", {}))
        if isinstance(layout_spec, dict) and isinstance(layout_spec.get("section_specs"), dict)
        else {}
    )
    chapter_specs = (
        dict(layout_spec.get("chapter_specs", {}))
        if isinstance(layout_spec, dict) and isinstance(layout_spec.get("chapter_specs"), dict)
        else {}
    )

    l1_abs = index.mathmap_root / "canvas/一层" / f"canvas-{_clean_canvas_label(system_name)}.canvas"
    l2_entries: list[tuple[str, Path]] = []

    for ch_name, sec_map in chapters.items():
        l2_abs = index.mathmap_root / "canvas/二层" / system_name / f"canvas-{_clean_canvas_label(ch_name)}.canvas"
        l2_entries.append((ch_name, l2_abs))
        l3_section_entries: list[tuple[str, Path, dict[str, Any] | None]] = []
        l3_extension_entries: list[tuple[str, Path]] = []

        for sec_name, lessons in sec_map.items():
            l3_abs = index.mathmap_root / "canvas/三层" / system_name / f"canvas-{_clean_canvas_label(sec_name)}.canvas"
            l4_map: dict[Path, Path] = {}
            sec_ex_rel: str | None = None

            # L4 lessons
            for l_abs in lessons:
                l4_abs = index.mathmap_root / "canvas/四层" / system_name / f"canvas-{_clean_canvas_label(l_abs.stem)}.canvas"
                l4_map[l_abs] = l4_abs
                l_raw = l_abs.read_text(encoding="utf-8", errors="ignore")
                l_ymap = get_yaml_map(l_raw)
                # Discover section exercise set from first lesson's scope-related exercise YAML
                if sec_ex_rel is None:
                    l_fm, _ = split_frontmatter(l_raw)
                    for ref in extract_yaml_links(l_fm, exclude_keys=set()):
                        if ref.source_zone == "yaml:相关练习组织（范围关联）":
                            res = index.resolve_link(l_abs, ref)
                            if res.status == "md" and res.rel_to_mathmap:
                                sec_ex_rel = res.rel_to_mathmap
                                break

                l_title = str(l_ymap.get("title") or l_abs.stem)
                l4_spec = lesson_specs.get(l_abs.stem) or lesson_specs.get(l_title)
                l4_data, l4_changes = build_lesson_canvas_update(
                    index,
                    l_abs,
                    l4_abs,
                    parent_canvas_abs=l3_abs,
                    lesson_spec=l4_spec,
                    preserve_manual_layout=preserve_manual_layout,
                )
                add_reviewed_physics(l4_data, l4_changes)
                record_preservation_conflicts(l4_abs, l4_changes)
                l4_text = serialize_canvas(l4_data)
                old_l4 = l4_abs.read_text(encoding="utf-8") if l4_abs.is_file() else ""
                if l4_changes and l4_text != old_l4:
                    staged_canvases[l4_abs] = l4_text
                    summary_items.append({"level": "四层", "canvas": l4_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l4_changes)})

                if sync_lesson_props:
                    c_vault_rel = _vault_rel(output_dir, l4_abs.relative_to(index.mathmap_root).as_posix())
                    updated_lesson = _sync_lesson_canvas_property(l_abs, c_vault_rel)
                    if updated_lesson is not None:
                        staged_lessons[l_abs] = updated_lesson

            # L3 section
            l3_data, l3_changes = build_section_canvas_update(
                index,
                sec_name,
                lessons,
                l3_abs,
                system_name=system_name,
                parent_canvas_abs=l2_abs,
                l4_canvas_map=l4_map,
                section_exercise_rel=sec_ex_rel,
                section_spec=section_specs.get(sec_name),
                source_id=source_id,
                preserve_manual_layout=preserve_manual_layout,
            )
            add_reviewed_physics(l3_data, l3_changes)
            l3_section_entries.append((sec_name, l3_abs, l3_data))
            record_preservation_conflicts(l3_abs, l3_changes)
            l3_text = serialize_canvas(l3_data)
            old_l3 = l3_abs.read_text(encoding="utf-8") if l3_abs.is_file() else ""
            if l3_changes and l3_text != old_l3:
                staged_canvases[l3_abs] = l3_text
                summary_items.append({"level": "三层", "canvas": l3_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l3_changes)})

        # Chapter-level extension/summary units (e.g. 阅读与思考 / 探究与发现 / 小结):
        # never generate L3 Canvases; link L2 directly to the 知识串联 lesson-unit .md note.
        for ext_abs in chapter_extensions.get(ch_name, []):
            ext_label = _extension_canvas_label(ch_name, ext_abs.stem)
            l3_extension_entries.append((ext_label, ext_abs))

        # L2 chapter (minimalist textbook-summary structure diagram)
        ch_review_rel = _discover_chapter_review_exercise(index, system_name, ch_name)
        l2_data, l2_changes = build_chapter_canvas_update(
            index,
            title=ch_name,
            section_entries=l3_section_entries,
            extension_entries=l3_extension_entries,
            canvas_abs=l2_abs,
            parent_canvas_abs=l1_abs,
            chapter_exercise_rel=ch_review_rel,
            chapter_spec=chapter_specs.get(ch_name),
            source_id=source_id,
        )
        l2_text = serialize_canvas(l2_data)
        old_l2 = l2_abs.read_text(encoding="utf-8") if l2_abs.is_file() else ""
        if l2_changes and l2_text != old_l2:
            staged_canvases[l2_abs] = l2_text
            summary_items.append({"level": "二层", "canvas": l2_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l2_changes)})

    # L1 book atlas
    is_partial_scope = bool(
        (reviewed_report and reviewed_report.get("book", {}).get("source_scope"))
        or (card_manifest and card_manifest.get("is_partial_scope"))
    )
    l1_data, l1_changes = build_hierarchy_canvas_update(
        index,
        level_label="一层",
        title=system_name,
        subtitle="教材节选知识图谱总览" if is_partial_scope else "全书知识图谱总览",
        child_entries=l2_entries,
        canvas_abs=l1_abs,
        parent_canvas_abs=None,
        source_id=source_id,
    )
    l1_text = serialize_canvas(l1_data)
    old_l1 = l1_abs.read_text(encoding="utf-8") if l1_abs.is_file() else ""
    if l1_changes and l1_text != old_l1:
        staged_canvases[l1_abs] = l1_text
        summary_items.append({"level": "一层", "canvas": l1_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l1_changes)})

    # Update canvas/索引.md managed block for this system
    idx_abs = index.mathmap_root / "canvas/索引.md"
    idx_text = idx_abs.read_text(encoding="utf-8") if idx_abs.is_file() else "# Canvas 知识图谱索引\n"
    begin, end = f"<!-- curator-canvas:{system_name}:begin -->", f"<!-- curator-canvas:{system_name}:end -->"
    l1_rel = os.path.relpath(l1_abs, idx_abs.parent).replace(os.sep, "/")
    block = f"{begin}\n## {system_name}\n\n- [{system_name} 一层全书图谱]({quote(l1_rel, safe='/.-_')})\n\n{end}"
    if begin in idx_text:
        new_idx_text = re.sub(re.escape(begin) + r".*?" + re.escape(end), lambda _: block, idx_text, flags=re.S)
    else:
        new_idx_text = idx_text.rstrip() + "\n\n" + block + "\n"
    idx_changed = new_idx_text != idx_text

    # Pre-commit validation across staged canvases (treating newly staged canvases as existing)
    for c_abs in staged_canvases:
        index.canvas_rels.add(c_abs.relative_to(index.mathmap_root).as_posix())
    validation_errors: list[dict[str, Any]] = list(preservation_conflicts)
    for c_abs, c_text in staged_canvases.items():
        errs = validate_canvas_payload(index, c_abs, json.loads(c_text))
        if errs:
            validation_errors.append({"canvas": c_abs.relative_to(index.mathmap_root).as_posix(), "errors": errs})

    report: dict[str, Any] = {
        "mode": "full-scope",
        "system_name": system_name,
        "chapter_filter": chapter_filter,
        "preserve_manual_layout": preserve_manual_layout,
        "active_lesson_count": len(active_paths) if active_paths is not None else None,
        "exposition_view_count": len(exposition_views),
        "reviewed_manual_reference_count": sum(len(v) for v in index.manual_reference_nodes.values()),
        "dry_run": not apply,
        "canvases_to_write": len(staged_canvases),
        "lessons_to_update": len(staged_lessons),
        "index_to_update": idx_changed,
        "validation_errors": validation_errors,
        "items": summary_items,
    }
    if apply:
        if validation_errors:
            raise RuntimeError(f"Blocked full-scope Canvas apply due to validation errors: {validation_errors}")
        if not backup_dir:
            raise ValueError("--backup is required with --apply")
        if staged_canvases or staged_lessons or idx_changed:
            tx = TransactionManager(vault, backup_dir, output_dir=output_dir)
            try:
                for c_abs, c_text in staged_canvases.items():
                    tx.write_text(c_abs, c_text)
                for l_abs, l_text in staged_lessons.items():
                    tx.write_text(l_abs, l_text)
                if idx_changed:
                    tx.write_text(idx_abs, new_idx_text)
                if sync_registry:
                    report["registry_sync"] = tx.sync_registries(sync_contributions=False)
                unexpected = tx.verify_git_safety()
                if unexpected:
                    tx.rollback()
                    raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
            except Exception:
                tx.rollback()
                raise
            report["applied"] = True
        else:
            report["applied"] = False
    return report


def batch_attach_concepts(
    vault: Path,
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
    preserve_manual_layout: bool = False,
    active_lesson_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Migrate/update scoped non-source-mirror L3/L4 canvases to in-node focus/concise formula embeds."""
    vault = vault.resolve()
    if preserve_manual_layout and not scopes:
        raise ValueError("Safe concept migration requires explicit source scopes")
    index = VaultIndex(vault, output_dir=output_dir)
    index.load_atom_ids()
    if active_lesson_manifest is not None:
        from canvas_manifest import validate_active_lesson_manifest
        validate_active_lesson_manifest(index, active_lesson_manifest.get("system_name"), active_lesson_manifest)

    tx = TransactionManager(vault, backup_dir, output_dir=output_dir) if (apply and backup_dir) else None
    scanned = 0
    updated_canvases = 0
    total_embeds_added = 0
    total_removed_standalone = 0
    errors: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []

    try:
        for crel in sorted(index.canvas_rels):
            if scopes and not path_in_scope(crel, scopes, output_dir):
                continue
            parts = Path(crel).parts
            if len(parts) < 3 or parts[0] != "canvas" or parts[1] not in ("三层", "四层"):
                continue
            if "来源图谱" in parts or is_forbidden_canvas_target(crel):
                continue
            canvas_abs = index.mathmap_root / crel
            scanned += 1
            try:
                old_text = canvas_abs.read_text(encoding="utf-8")
                old_data = json.loads(old_text)
            except Exception as exc:
                errors.append({"canvas": crel, "error": str(exc)})
                continue

            new_data, changes = _attach_concepts_to_data(
                index, canvas_abs, old_data,
                protected_geometry_ids={str(n.get("id", "")) for n in old_data.get("nodes", [])} if preserve_manual_layout else None,
                require_generated_evidence=preserve_manual_layout,
            )
            blocked = [change for change in changes if change.get("kind") == "blocked_unproven_manual_concept"]
            if blocked:
                errors.append({"canvas": crel, "manual_preservation_conflicts": blocked})
                continue
            if not changes:
                continue

            pre_errs = set(validate_canvas_payload(index, canvas_abs, old_data))
            new_errs = [e for e in validate_canvas_payload(index, canvas_abs, new_data) if e not in pre_errs]
            if new_errs:
                errors.append({"canvas": crel, "validation_errors": new_errs})
                continue

            new_text = serialize_canvas(new_data)
            if new_text == old_text:
                continue

            updated_canvases += 1
            embeds_added = sum(len(ch.get("embeds", [])) for ch in changes if ch.get("kind") == "innode_embed")
            removed_cnt = sum(1 for ch in changes if ch.get("kind") == "removed_standalone_concept")
            total_embeds_added += embeds_added
            total_removed_standalone += removed_cnt
            details.append({"canvas": crel, "added_embeds": embeds_added, "removed_standalone": removed_cnt})
            if tx is not None:
                tx.write_text(canvas_abs, new_text)

        report: dict[str, Any] = {
            "mode": "batch-attach-concepts",
            "scopes": scopes or ["(all L3/L4)"],
            "dry_run": not apply,
            "canvases_scanned": scanned,
            "canvases_to_update": updated_canvases,
            "total_concept_cards_added": total_embeds_added,
            "innode_embeds_added": total_embeds_added,
            "removed_standalone_concept_cards": total_removed_standalone,
            "error_count": len(errors),
            "errors": errors,
            "details": details,
        }
        if apply and tx is not None:
            if errors:
                tx.rollback()
                raise RuntimeError(f"Blocked batch-attach-concepts due to errors: {errors[:5]}")
            if sync_registry:
                report["registry_sync"] = tx.sync_registries(sync_contributions=False)
            unexpected = tx.verify_git_safety()
            if unexpected:
                tx.rollback()
                raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
            report["applied"] = True
        return report
    except Exception:
        if tx is not None:
            tx.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safe incremental Canvas updater for Mathmap.")
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["lesson", "attach-concepts", "batch-attach-concepts", "master-links", "full-scope"],
    )
    parser.add_argument("--canvas", type=Path, help="Target .canvas path (required unless batch-attach-concepts / full-scope)")
    parser.add_argument("--system", help="Textbook system_name under 知识串联/ (required for --mode full-scope)")
    parser.add_argument("--chapter", help="Optional chapter folder filter for --mode full-scope")
    parser.add_argument("--preserve-manual-layout", action="store_true", help="Preserve existing node geometry and migrate only proven generated concept boxes")
    parser.add_argument("--lesson-manifest", type=Path, help="Hash-bound active lesson/view JSON inventory for full-scope")
    parser.add_argument("--no-sync-lesson-props", action="store_true", help="Skip updating YAML canvas property on lessons")
    parser.add_argument("--scope", action="append", dest="scopes", help="Optional scope filter for batch-attach-concepts")
    parser.add_argument("--lesson", type=Path, help="Lesson .md path (required for --mode lesson)")
    parser.add_argument("--parent-canvas", type=Path, help="Optional parent .canvas for return link")
    parser.add_argument("--mapping", type=Path, help="Reviewed old->new JSON mapping (required for --mode master-links)")
    parser.add_argument("--layout-spec", type=Path, help="Optional LLM layout-spec JSON for --mode full-scope / lesson")
    parser.add_argument("--apply", action="store_true", help="Write changes (default is read-only dry-run)")
    parser.add_argument("--backup", type=Path, help="Backup directory (required with --apply)")
    parser.add_argument("--sync-registry", action="store_true", help="Update matching .mathmap-linker hashes")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    vault = args.vault.resolve()
    from subject_profiles import uses_lesson_canvas
    if args.apply and uses_lesson_canvas(vault, args.output):
        parser.error("Apply to the textbook package, then publish BSBSRJA via Linker")
    layout_spec: dict[str, Any] | None = None
    if args.layout_spec:
        layout_spec = json.loads(args.layout_spec.read_text(encoding="utf-8"))

    if args.mode == "full-scope":
        if not args.system:
            parser.error("--system is required for --mode full-scope")
        if args.apply and not args.backup:
            parser.error("--backup is required with --apply")
        report = build_full_scope_canvases(
            vault,
            args.system,
            chapter_filter=args.chapter,
            output_dir=args.output,
            apply=args.apply,
            backup_dir=args.backup,
            sync_registry=args.sync_registry,
            sync_lesson_props=not args.no_sync_lesson_props,
            preserve_manual_layout=args.preserve_manual_layout,
            active_lesson_manifest=json.loads(args.lesson_manifest.read_text(encoding="utf-8")) if args.lesson_manifest else None,
            layout_spec=layout_spec,
        )
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.mode == "batch-attach-concepts":
        if args.apply and not args.backup:
            parser.error("--backup is required with --apply")
        report = batch_attach_concepts(
            vault,
            scopes=args.scopes,
            output_dir=args.output,
            apply=args.apply,
            backup_dir=args.backup,
            sync_registry=args.sync_registry,
            preserve_manual_layout=args.preserve_manual_layout,
            active_lesson_manifest=json.loads(args.lesson_manifest.read_text(encoding="utf-8")) if args.lesson_manifest else None,
        )
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k != "details"}, ensure_ascii=False, indent=2))
        return 0

    if not args.canvas:
        parser.error("--canvas is required for this mode")
    index = VaultIndex(vault, output_dir=args.output)
    if args.lesson_manifest:
        from canvas_manifest import validate_active_lesson_manifest
        manifest = json.loads(args.lesson_manifest.read_text(encoding="utf-8"))
        validate_active_lesson_manifest(index, manifest.get("system_name"), manifest)

    canvas_abs = args.canvas if args.canvas.is_absolute() else (vault / args.canvas)
    canvas_abs = canvas_abs.resolve()

    if args.mode == "lesson":
        if not args.lesson:
            parser.error("--lesson is required for --mode lesson")
        lesson_abs = args.lesson if args.lesson.is_absolute() else (vault / args.lesson)
        parent_abs = None
        if args.parent_canvas:
            parent_abs = args.parent_canvas if args.parent_canvas.is_absolute() else (vault / args.parent_canvas)
        new_data, changes = build_lesson_canvas_update(
            index,
            lesson_abs.resolve(),
            canvas_abs,
            parent_abs,
            lesson_spec=layout_spec,
            preserve_manual_layout=args.preserve_manual_layout,
        )
    elif args.mode == "attach-concepts":
        if not canvas_abs.is_file():
            raise FileNotFoundError(f"Canvas not found: {canvas_abs}")
        old_data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        new_data, changes = _attach_concepts_to_data(
            index, canvas_abs, old_data,
            protected_geometry_ids={str(n.get("id", "")) for n in old_data.get("nodes", [])} if args.preserve_manual_layout else None,
            require_generated_evidence=args.preserve_manual_layout,
        )
    else:
        if not args.mapping:
            parser.error("--mapping is required for --mode master-links")
        mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
        new_data, changes = apply_master_link_mapping(canvas_abs, mapping)

    pre_existing_errors: set[str] = set()
    if canvas_abs.is_file():
        try:
            old_payload = json.loads(canvas_abs.read_text(encoding="utf-8"))
            pre_existing_errors = set(validate_canvas_payload(index, canvas_abs, old_payload))
        except Exception:
            pass

    validation_errors = validate_canvas_payload(index, canvas_abs, new_data)
    new_validation_errors = [e for e in validation_errors if e not in pre_existing_errors]
    manual_conflicts = [change for change in changes if change.get("kind") == "blocked_unproven_manual_concept"]
    if manual_conflicts:
        new_validation_errors.append("manual_preservation_conflicts:" + str(manual_conflicts))
    new_text = serialize_canvas(new_data)
    old_text = canvas_abs.read_text(encoding="utf-8") if canvas_abs.is_file() else ""
    changed = bool(changes) and (new_text != old_text)

    report: dict[str, Any] = {
        "mode": args.mode,
        "canvas": str(canvas_abs),
        "dry_run": not args.apply,
        "would_change": changed,
        "change_count": len(changes),
        "changes": changes,
        "validation_errors": new_validation_errors,
        "pre_existing_validation_warnings": sorted(pre_existing_errors & set(validation_errors)),
    }

    if args.apply:
        if new_validation_errors:
            raise SystemExit(f"Blocked apply due to new validation errors: {new_validation_errors}")
        if not args.backup:
            parser.error("--backup is required with --apply")
        if changed:
            tx = TransactionManager(vault, args.backup, output_dir=args.output)
            try:
                tx.write_text(canvas_abs, new_text)
                if args.sync_registry:
                    report["registry_sync"] = tx.sync_registries(sync_contributions=False)
                unexpected = tx.verify_git_safety()
                if unexpected:
                    tx.rollback()
                    raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
            except Exception:
                tx.rollback()
                raise
            report["applied"] = True
        else:
            report["applied"] = False

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({k: v for k, v in report.items() if k != "changes"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
