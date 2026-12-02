#!/usr/bin/env python3
"""Safe, manual-layout-preserving Canvas updater for Mathmap (v4 in-node embed spec).

Layer contract:
- High layers (`mathmap.canvas`, `一层`, `二层`): pure hierarchy/navigation nodes only; never attach
  or embed `重点`, `概念`, or `公式` cards.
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
from typing import Any
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curator_core import (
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
    path_in_scope,
    split_frontmatter,
)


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
    target = f"{index.output_dir}/{rel}"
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

    # Walk teaching links in exact reading order, grouping into (leading_problems, kp, trailing_items)
    items: list[tuple[str, str]] = []  # (cat, rel)
    seen: set[str] = set()
    for ref in extract_body_links(teaching_body):
        res = index.resolve_link(lesson_abs, ref)
        if res.status != "md" or not res.rel_to_mathmap:
            continue
        rel = res.rel_to_mathmap
        cat = category_of(rel)
        if cat not in ("问题袋", "知识点", "习题"):
            continue
        if rel in seen:
            continue
        seen.add(rel)
        items.append((cat, rel))

    # Group into teaching rows anchored on each knowledge point
    rows: list[dict[str, Any]] = []
    pending_problems: list[str] = []
    current_row: dict[str, Any] | None = None

    for cat, rel in items:
        if cat == "问题袋":
            # Check if problem explicitly motivates a knowledge point coming next vs follow-up
            p_text = (index.mathmap_root / rel).read_text(encoding="utf-8", errors="ignore")
            p_fm, _ = split_frontmatter(p_text)
            motivates = [
                index.resolve_link(index.mathmap_root / rel, r).rel_to_mathmap
                for r in extract_yaml_links(p_fm, exclude_keys=set())
                if r.source_zone == "yaml:引出知识点"
            ]
            if current_row is None or any(m and m != current_row["knowledge"] for m in motivates):
                pending_problems.append(rel)
            else:
                current_row["right"].append(("问题袋", rel))
        elif cat == "知识点":
            current_row = {"left": pending_problems, "knowledge": rel, "right": []}
            rows.append(current_row)
            pending_problems = []
        elif cat == "习题":
            if current_row is None:
                current_row = {"left": pending_problems, "knowledge": None, "right": [("习题", rel)]}
                rows.append(current_row)
                pending_problems = []
            else:
                current_row["right"].append(("习题", rel))

    if pending_problems:
        if rows:
            for p in pending_problems:
                rows[-1]["right"].append(("问题袋", p))
        else:
            rows.append({"left": pending_problems, "knowledge": None, "right": []})

    title = str(ymap.get("title") or lesson_abs.stem)
    source_id = str(ymap.get("source_id") or "")
    scope_key = str(ymap.get("source_organizer_key") or "")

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
    if raw_path.startswith(f"{index.output_dir}/"):
        return raw_path[len(index.output_dir) + 1:]
    return raw_path


def _select_innode_embeds(index: VaultIndex, kid: str) -> list[dict[str, str]]:
    """Select at most 2 clean in-node embeds for a KP: verified 重点 plus optional <=1 concise non-dup 公式."""
    embeds: list[dict[str, str]] = []
    seen: set[str] = set()
    focus_body = ""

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
        if n.get("type") == "text" and node_cats.get(nid) == {"概念或公式"} and nid not in edge_endpoints:
            removed_ids.add(nid)
            changes.append({"kind": "removed_standalone_concept", "node_id": nid, "targets": sorted(set(node_rels.get(nid, [])))})

    kept_nodes = [n for n in nodes if str(n.get("id", "")) not in removed_ids]

    # 2. Ensure each KP node embeds its selected focus / concise formula internally
    for n in kept_nodes:
        nid = str(n.get("id", ""))
        rels = node_rels.get(nid, [])
        kp_rels = [r for r in rels if category_of(r) == "知识点"]
        if not kp_rels:
            continue
        # Respect manual in-node curation whenever a KP node already contains a 概念或公式 link/embed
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

    updated: dict[str, Any] = {"nodes": kept_nodes, "edges": edges}
    if "mathmap" in data:
        updated["mathmap"] = data["mathmap"]
    return updated, changes


def build_lesson_canvas_update(
    index: VaultIndex,
    lesson_abs: Path,
    canvas_abs: Path,
    parent_canvas_abs: Path | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update an L4 lesson Canvas from a lesson Markdown note."""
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
    data_cur: dict[str, Any] = {"nodes": nodes, "edges": edges}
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

    # 4. Body rows: left (problems) -> center (knowledge) -> right (examples / follow-ups)
    def _ensure_card(rel: str, desired_x: int, desired_y: int) -> dict[str, Any]:
        if rel in by_rel:
            return by_rel[rel][0]
        nid = allocate_canvas_id(used_ids, seed=f"card:{canvas_rel}:{rel}")
        is_kp = category_of(rel) == "知识点"
        card_w = 330 if is_kp else 250
        card_h = 200 if is_kp else 60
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

    def _ensure_edge(src_id: str, dst_id: str) -> None:
        if (src_id, dst_id) in existing_edges or src_id == dst_id:
            return
        eid = allocate_canvas_id(used_ids, seed=f"edge:{src_id}:{dst_id}")
        edges.append({"id": eid, "fromNode": src_id, "fromSide": "right", "toNode": dst_id, "toSide": "left"})
        existing_edges.add((src_id, dst_id))
        changes.append({"kind": "edge", "from": src_id, "to": dst_id, "edge_id": eid})

    row_y = 200
    for row in lesson["rows"]:
        kp_rel = row["knowledge"]
        kp_node: dict[str, Any] | None = None
        if kp_rel:
            kp_node = _ensure_card(kp_rel, 450, row_y)
            anchor_y = int(round(float(kp_node["y"])))
        else:
            anchor_y = row_y

        # Left problems
        left_list = row["left"]
        for i, p_rel in enumerate(left_list):
            offset = (i - (len(left_list) - 1) / 2.0) * 90
            p_node = _ensure_card(p_rel, -36, int(round(anchor_y + offset)))
            if kp_node:
                _ensure_edge(str(p_node["id"]), str(kp_node["id"]))

        # Right examples / follow-ups
        right_list = row["right"]
        for i, (_, r_rel) in enumerate(right_list):
            offset = (i - (len(right_list) - 1) / 2.0) * 110
            r_node = _ensure_card(r_rel, 845, int(round(anchor_y + offset)))
            if kp_node:
                _ensure_edge(str(kp_node["id"]), str(r_node["id"]))

        # Advance row_y generously to accommodate tall in-node embedded KP cards (up to 265px)
        row_y = max(row_y + 280, anchor_y + 280)

    # 5. Embed verified focus / concise non-dup formula inside each knowledge card (and remove standalone boxes)
    final_data, concept_changes = _attach_concepts_to_data(index, canvas_abs, data_cur)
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
    text = re.sub(r"^\s*(?:第[一二三四五六七八九十百\d]+[章节]|[0-9]+(?:\.[0-9]+)+)\s*", "", raw.strip())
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
    source_id: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Create or incrementally update an L3 section Canvas following references/section-canvas.md."""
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
            "level": "三层",
            "scope_key": f"section:{section_title}",
            "source_id": source_id,
        }

    used_ids = {str(n.get("id", "")) for n in nodes} | {str(e.get("id", "")) for e in edges}
    existing_edges = {(str(e.get("fromNode")), str(e.get("toNode"))) for e in edges}
    data_cur: dict[str, Any] = {"nodes": nodes, "edges": edges}
    if mm:
        data_cur["mathmap"] = mm
    by_rel = _canvas_node_targets(index, canvas_abs, data_cur)

    # 1. Header: Section title card
    if not any(n.get("type") == "text" and str(n.get("text", "")).lstrip().startswith("# ") for n in nodes):
        tid = allocate_canvas_id(used_ids, seed=f"l3-title:{canvas_rel}")
        tx, ty = _find_non_overlapping_pos(0, -240, 700, 130, nodes)
        nodes.append({"id": tid, "type": "text", "text": f"# {section_title}\n\n{system_name}", "x": tx, "y": ty, "width": 700, "height": 130})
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

    # Collect unique knowledge points across lessons in reading order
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

    # 4. Body start: Section-level scenario intro
    intro_node: dict[str, Any] | None = None
    if section_intro_rel:
        if section_intro_rel in by_rel:
            intro_node = by_rel[section_intro_rel][0]
        else:
            iid = allocate_canvas_id(used_ids, seed=f"l3-intro:{section_intro_rel}")
            ix, iy = _find_non_overlapping_pos(-180, 200, 320, 120, nodes)
            rel_img = os.path.relpath(index.mathmap_root / section_intro_rel, canvas_abs.parent).replace(os.sep, "/")
            intro_node = {"id": iid, "type": "text", "text": f"![]({quote(rel_img, safe='/.-_')})", "x": ix, "y": iy, "width": 320, "height": 120}
            nodes.append(intro_node)
            by_rel.setdefault(section_intro_rel, []).append(intro_node)
            changes.append({"kind": "section_intro_card", "target": section_intro_rel, "node_id": iid})

    # 5. Body backbone: KPs in horizontal columns with prerequisite edges
    kp_nodes: dict[str, dict[str, Any]] = {}
    col_x = 260
    for kp_rel in kp_rels:
        if kp_rel in by_rel:
            kp_nodes[kp_rel] = by_rel[kp_rel][0]
        else:
            nid = allocate_canvas_id(used_ids, seed=f"l3-kp:{canvas_rel}:{kp_rel}")
            px, py = _find_non_overlapping_pos(col_x, 200, 330, 200, nodes)
            knode = {
                "id": nid,
                "type": "text",
                "text": _card_wikilink(index, kp_rel),
                "mathmap_file": f"{index.output_dir}/{kp_rel}",
                "x": px,
                "y": py,
                "width": 330,
                "height": 200,
            }
            index.load_atom_ids()
            if index.rel_to_id.get(kp_rel):
                knode["mathmap_atom_id"] = index.rel_to_id[kp_rel]
            nodes.append(knode)
            by_rel.setdefault(kp_rel, []).append(knode)
            kp_nodes[kp_rel] = knode
            changes.append({"kind": "kp_card", "target": kp_rel, "node_id": nid})
        col_x += 360

    edge_target_kp = intro_target_kp if (intro_target_kp and intro_target_kp in kp_nodes) else (kp_rels[0] if kp_rels else None)
    if intro_node and edge_target_kp and edge_target_kp in kp_nodes:
        s_id, d_id = str(intro_node["id"]), str(kp_nodes[edge_target_kp]["id"])
        has_existing_intro_edge = any(
            str(e.get("fromNode")) == s_id and str(e.get("label", "")) == "引出"
            for e in edges
        )
        if not has_existing_intro_edge and (s_id, d_id) not in existing_edges:
            eid = allocate_canvas_id(used_ids, seed=f"l3-edge:{s_id}:{d_id}")
            from_side, to_side = ("right", "left") if not kp_rels or edge_target_kp == kp_rels[0] else ("bottom", "bottom")
            edges.append({"id": eid, "fromNode": s_id, "fromSide": from_side, "toNode": d_id, "toSide": to_side, "label": "引出"})
            existing_edges.add((s_id, d_id))
            changes.append({"kind": "edge", "from": s_id, "to": d_id, "edge_id": eid})

    # Evidence-backed prerequisite edges from KP YAML `先修知识`
    for kp_rel in kp_rels:
        kp_text = (index.mathmap_root / kp_rel).read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(kp_text)
        for ref in extract_yaml_links(fm, exclude_keys=set()):
            if ref.source_zone != "yaml:先修知识":
                continue
            res = index.resolve_link(index.mathmap_root / kp_rel, ref)
            if res.rel_to_mathmap and res.rel_to_mathmap in kp_nodes and res.rel_to_mathmap != kp_rel:
                s_id = str(kp_nodes[res.rel_to_mathmap]["id"])
                d_id = str(kp_nodes[kp_rel]["id"])
                if (s_id, d_id) not in existing_edges:
                    eid = allocate_canvas_id(used_ids, seed=f"l3-prereq:{s_id}:{d_id}")
                    edges.append({"id": eid, "fromNode": s_id, "fromSide": "right", "toNode": d_id, "toSide": "left", "label": "先修推导"})
                    existing_edges.add((s_id, d_id))
                    changes.append({"kind": "prereq_edge", "from": s_id, "to": d_id, "edge_id": eid})

    # 6. L4 lesson canvas portal cards below top bar
    if l4_canvas_map:
        portal_x = 0
        for l_abs in lesson_abs_list:
            l4_abs = l4_canvas_map.get(l_abs)
            if not l4_abs:
                continue
            l4_rel = l4_abs.resolve().relative_to(index.mathmap_root).as_posix()
            if l4_rel in by_rel:
                continue
            pid = allocate_canvas_id(used_ids, seed=f"l3-portal:{l4_rel}")
            px, py = _find_non_overlapping_pos(portal_x, 20, 320, 64, nodes)
            pnode = {
                "id": pid,
                "type": "text",
                "text": _canvas_portal_link(canvas_abs, l4_abs, f"课时详图：{l_abs.stem}"),
                "x": px,
                "y": py,
                "width": 320,
                "height": 64,
            }
            nodes.append(pnode)
            by_rel.setdefault(l4_rel, []).append(pnode)
            changes.append({"kind": "l4_portal", "target": l4_rel, "node_id": pid})
            portal_x += 360

    # 7. Attach verified focus & concept cards beneath each KP
    final_data, concept_changes = _attach_concepts_to_data(index, canvas_abs, data_cur)
    changes.extend(concept_changes)
    return final_data, changes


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
    data_cur: dict[str, Any] = {"nodes": nodes, "edges": edges}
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
    from curator_core import set_yaml_property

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
    from curator_core import extract_body_links

    org_abs = index.mathmap_root / "组织层" / f"{system_name}.md"
    ch_rank: dict[str, int] = {}
    sec_rank: dict[tuple[str, str], int] = {}
    rel_rank: dict[str, int] = {}
    if not org_abs.is_file():
        return ch_rank, sec_rank, rel_rank
    _, body = split_frontmatter(org_abs.read_text(encoding="utf-8", errors="ignore"))
    rank = 0
    for ref in extract_body_links(body):
        res = index.resolve_link(org_abs, ref)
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
) -> dict[str, Any]:
    """Build/update full L4 -> L3 -> L2 -> L1 Canvas hierarchy + canvas/索引.md for a formal textbook."""
    vault = vault.resolve()
    index = VaultIndex(vault, output_dir=output_dir)
    index.load_atom_ids()

    ks_root = index.mathmap_root / "知识串联" / system_name
    if not ks_root.is_dir():
        raise FileNotFoundError(f"Textbook 知识串联 directory not found (non-knowledge sources cannot build Canvas): {ks_root}")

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
        for sec_dir in sec_dirs:
            lessons = sorted((p for p in sec_dir.glob("*.md") if p.is_file()), key=_lesson_sort_key)
            if lessons:
                sections_map[sec_dir.name] = lessons
                if not source_id:
                    ymap = get_yaml_map(lessons[0].read_text(encoding="utf-8", errors="ignore"))
                    source_id = str(ymap.get("source_id") or "")
        ext_units: list[Path] = []
        for ext_md in sorted((p for p in ch_dir.glob("*.md") if p.is_file()), key=_lesson_sort_key):
            ymap = get_yaml_map(ext_md.read_text(encoding="utf-8", errors="ignore"))
            if ymap.get("organizer_role") == "lesson-unit":
                ext_units.append(ext_md)
                if not source_id:
                    source_id = str(ymap.get("source_id") or "")
        if sections_map or ext_units:
            chapters[ch_dir.name] = sections_map
            chapter_extensions[ch_dir.name] = ext_units

    if not chapters:
        raise ValueError(f"No lesson units found under {ks_root} (filter={chapter_filter})")

    staged_canvases: dict[Path, str] = {}
    staged_lessons: dict[Path, str] = {}
    summary_items: list[dict[str, Any]] = []

    l1_abs = index.mathmap_root / "canvas/一层" / f"canvas-{_clean_canvas_label(system_name)}.canvas"
    l2_entries: list[tuple[str, Path]] = []

    for ch_name, sec_map in chapters.items():
        l2_abs = index.mathmap_root / "canvas/二层" / system_name / f"canvas-{_clean_canvas_label(ch_name)}.canvas"
        l2_entries.append((ch_name, l2_abs))
        l3_entries: list[tuple[str, Path]] = []

        for sec_name, lessons in sec_map.items():
            l3_abs = index.mathmap_root / "canvas/三层" / system_name / f"canvas-{_clean_canvas_label(sec_name)}.canvas"
            l3_entries.append((sec_name, l3_abs))
            l4_map: dict[Path, Path] = {}
            sec_ex_rel: str | None = None

            # L4 lessons
            for l_abs in lessons:
                l4_abs = index.mathmap_root / "canvas/四层" / system_name / f"canvas-{_clean_canvas_label(l_abs.stem)}.canvas"
                l4_map[l_abs] = l4_abs
                # Discover section exercise set from first lesson's scope-related exercise YAML
                if sec_ex_rel is None:
                    l_fm, _ = split_frontmatter(l_abs.read_text(encoding="utf-8", errors="ignore"))
                    for ref in extract_yaml_links(l_fm, exclude_keys=set()):
                        if ref.source_zone == "yaml:相关练习组织（范围关联）":
                            res = index.resolve_link(l_abs, ref)
                            if res.status == "md" and res.rel_to_mathmap:
                                sec_ex_rel = res.rel_to_mathmap
                                break

                l4_data, l4_changes = build_lesson_canvas_update(index, l_abs, l4_abs, parent_canvas_abs=l3_abs)
                l4_text = serialize_canvas(l4_data)
                old_l4 = l4_abs.read_text(encoding="utf-8") if l4_abs.is_file() else ""
                if l4_changes and l4_text != old_l4:
                    staged_canvases[l4_abs] = l4_text
                    summary_items.append({"level": "四层", "canvas": l4_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l4_changes)})

                if sync_lesson_props:
                    c_vault_rel = f"{output_dir}/{l4_abs.relative_to(index.mathmap_root).as_posix()}"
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
                source_id=source_id,
            )
            l3_text = serialize_canvas(l3_data)
            old_l3 = l3_abs.read_text(encoding="utf-8") if l3_abs.is_file() else ""
            if l3_changes and l3_text != old_l3:
                staged_canvases[l3_abs] = l3_text
                summary_items.append({"level": "三层", "canvas": l3_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l3_changes)})

        # Chapter-level extension units (e.g. 阅读与思考 / 探究与发现 / 小结) -> L3 Canvas + YAML sync
        for ext_abs in chapter_extensions.get(ch_name, []):
            ext_label = _extension_canvas_label(ch_name, ext_abs.stem)
            ext_l3_abs = index.mathmap_root / "canvas/三层" / system_name / f"canvas-{ext_label}.canvas"
            l3_entries.append((ext_label, ext_l3_abs))
            ext_data, ext_changes = build_lesson_canvas_update(index, ext_abs, ext_l3_abs, parent_canvas_abs=l2_abs)
            if isinstance(ext_data.get("mathmap"), dict):
                ext_data["mathmap"]["level"] = "三层"
            ext_text = serialize_canvas(ext_data)
            old_ext = ext_l3_abs.read_text(encoding="utf-8") if ext_l3_abs.is_file() else ""
            if ext_changes and ext_text != old_ext:
                staged_canvases[ext_l3_abs] = ext_text
                summary_items.append({"level": "三层", "canvas": ext_l3_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(ext_changes)})

            if sync_lesson_props:
                c_vault_rel = f"{output_dir}/{ext_l3_abs.relative_to(index.mathmap_root).as_posix()}"
                updated_ext = _sync_lesson_canvas_property(ext_abs, c_vault_rel)
                if updated_ext is not None:
                    staged_lessons[ext_abs] = updated_ext

        # L2 chapter
        l2_data, l2_changes = build_hierarchy_canvas_update(
            index,
            level_label="二层",
            title=ch_name,
            subtitle=system_name,
            child_entries=l3_entries,
            canvas_abs=l2_abs,
            parent_canvas_abs=l1_abs,
            source_id=source_id,
        )
        l2_text = serialize_canvas(l2_data)
        old_l2 = l2_abs.read_text(encoding="utf-8") if l2_abs.is_file() else ""
        if l2_changes and l2_text != old_l2:
            staged_canvases[l2_abs] = l2_text
            summary_items.append({"level": "二层", "canvas": l2_abs.relative_to(index.mathmap_root).as_posix(), "changes": len(l2_changes)})

    # L1 book atlas
    l1_data, l1_changes = build_hierarchy_canvas_update(
        index,
        level_label="一层",
        title=system_name,
        subtitle="全书知识图谱总览",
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
    validation_errors: list[dict[str, Any]] = []
    for c_abs, c_text in staged_canvases.items():
        errs = validate_canvas_payload(index, c_abs, json.loads(c_text))
        if errs:
            validation_errors.append({"canvas": c_abs.relative_to(index.mathmap_root).as_posix(), "errors": errs})

    report: dict[str, Any] = {
        "mode": "full-scope",
        "system_name": system_name,
        "chapter_filter": chapter_filter,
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
) -> dict[str, Any]:
    """Migrate/update scoped non-source-mirror L3/L4 canvases to in-node focus/concise formula embeds."""
    vault = vault.resolve()
    index = VaultIndex(vault, output_dir=output_dir)
    index.load_atom_ids()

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

            new_data, changes = _attach_concepts_to_data(index, canvas_abs, old_data)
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
    parser.add_argument("--no-sync-lesson-props", action="store_true", help="Skip updating YAML canvas property on lessons")
    parser.add_argument("--scope", action="append", dest="scopes", help="Optional scope filter for batch-attach-concepts")
    parser.add_argument("--lesson", type=Path, help="Lesson .md path (required for --mode lesson)")
    parser.add_argument("--parent-canvas", type=Path, help="Optional parent .canvas for return link")
    parser.add_argument("--mapping", type=Path, help="Reviewed old->new JSON mapping (required for --mode master-links)")
    parser.add_argument("--apply", action="store_true", help="Write changes (default is read-only dry-run)")
    parser.add_argument("--backup", type=Path, help="Backup directory (required with --apply)")
    parser.add_argument("--sync-registry", action="store_true", help="Update matching .mathmap-linker hashes")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    vault = args.vault.resolve()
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
        )
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in report.items() if k != "details"}, ensure_ascii=False, indent=2))
        return 0

    if not args.canvas:
        parser.error("--canvas is required for this mode")
    index = VaultIndex(vault, output_dir=args.output)

    canvas_abs = args.canvas if args.canvas.is_absolute() else (vault / args.canvas)
    canvas_abs = canvas_abs.resolve()

    if args.mode == "lesson":
        if not args.lesson:
            parser.error("--lesson is required for --mode lesson")
        lesson_abs = args.lesson if args.lesson.is_absolute() else (vault / args.lesson)
        parent_abs = None
        if args.parent_canvas:
            parent_abs = args.parent_canvas if args.parent_canvas.is_absolute() else (vault / args.parent_canvas)
        new_data, changes = build_lesson_canvas_update(index, lesson_abs.resolve(), canvas_abs, parent_abs)
    elif args.mode == "attach-concepts":
        if not canvas_abs.is_file():
            raise FileNotFoundError(f"Canvas not found: {canvas_abs}")
        old_data = json.loads(canvas_abs.read_text(encoding="utf-8"))
        new_data, changes = _attach_concepts_to_data(index, canvas_abs, old_data)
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
