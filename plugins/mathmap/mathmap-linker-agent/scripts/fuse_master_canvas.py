#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build and audit the BSBSRJA lesson overview for mathematics KnowledgeGraph.

Legacy Mathmap layout:

Styled after `/Users/oven/Documents/ovenmathmap/Mathmap/mathmap.canvas`:
1. Organized strictly by Mathematics Disciplines (一级学科 -> 专题模块 -> 子主题) using
   nested transparent Obsidian Canvas `group` frames (`type: "group"`, `color: None`).
2. Strict `知识串联/` provenance: EVERY knowledge point card on `miaomathmap.canvas` MUST come
   directly from `Mathmap/知识串联/**/*.md` (enforced by default & audited by `--audit-only`).
3. Strong mathematical logic DAG:
   - Inside each subtopic group, cards are laid out LEFT -> RIGHT by topological derivation
     depth (`fromSide: "right"` -> `toSide: "left"`, sibling/inverse links `bottom` -> `top`),
     mirroring `mathmap.canvas`'s derivation-tree rhythm.
   - Combines verified single-source Canvas edges, curated intra-topic derivation edges, and
     curated cross-topic/cross-discipline bridges (with concise Chinese mathematical labels),
     guaranteeing ZERO isolated KPs.
   - Semantic card colors: core KPs (`color: "2"` orange), reading/inquiry/modeling extensions
     (`color: "5"` cyan), chapter summaries (`color: "4"` green); lightweight pure wikilinks
     (`[[Mathmap/知识点/...|精炼短名]]`), zero `![[...]]` embeds, zero non-group overlaps.
   - Preserves existing manual coordinates/sizes/colors/edges on incremental runs and is
     strictly idempotent on repeat `--dry-run`.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR.parents[1]))
from subject_profiles import MATH_VIEW_MASTER, linker_state_dir_name, content_directory, master_canvas_rel, vault_subject, subject_profile

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canvas_migration_utils import (
    CANVAS_INDEX_REL,
    FUSION_SPEC_REL,
    GLOBAL_MASTER_CANVAS_REL,
    digest,
    encoded,
    identifier,
    validate_canvas,
)
from link_to_mathmap import _atomic_write_bytes, _run_id
from import_book_chunks import _parse_yaml_map, _split_frontmatter

WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\n]+?)\]\]")
MD_LINK_RE = re.compile(r"(!?)\[((?:\\.|[^\[\]\\\n])*)\]\(([^)\n]+)\)")
EMBED_RE = re.compile(r"!\[\[|!\[[^\]]*\]\(")
YAML_FIELD_RE = re.compile(r"^([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$")

SINGLE_SOURCE_LAYERS = ("一层", "二层", "三层", "四层", "五层", "六层")
EXTENSION_TOKENS = (
    "阅读与思考",
    "探究与发现",
    "信息技术应用",
    "文献阅读",
    "数学建模",
    "数学探究",
    "统计案例",
)
SUMMARY_TOKENS = ("小结", "知识结构", "本章回顾", "全章回顾", "全章小结", "方法回顾")

# Geometry tuned to match ovenmathmap/Mathmap/mathmap.canvas spacious dark-canvas island rhythm
CARD_W = 220
CARD_MIN_W = 128
CARD_MAX_W = 248
CARD_H = 54
CARD_H_TALL = 68
DAG_COL_GAP_X = 148
DAG_ROW_GAP_Y = 38
SUB_PAD_X = 52
SUB_PAD_TOP = 64
SUB_PAD_BOT = 44
SUB_GAP_X = 136
SUB_GAP_Y = 104
TOPIC_PAD_X = 68
TOPIC_PAD_TOP = 76
TOPIC_PAD_BOT = 56
TOPIC_GAP_X = 140
TOPIC_GAP_Y = 180
DISC_PAD_X = 88
DISC_PAD_TOP = 96
DISC_PAD_BOT = 72
DISC_GAP_X = 520
DISC_GAP_Y = 360
MAX_DAG_DEPTH_COLS = 5
MAX_NODES_PER_DAG_COL = 6

# Generic filler labels suppressed on dense internal arrows (matching mathmap.canvas's restraint)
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


def _nat_sort_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", text)]


def _read_yaml_title_and_id(md_path: Path) -> tuple[str, str]:
    title = md_path.stem
    if title.startswith("知识点-"):
        title = title[len("知识点-") :]
    kid = ""
    try:
        with md_path.open("r", encoding="utf-8", errors="ignore") as f:
            first = f.readline()
            if first.strip() != "---":
                return title, kid
            for _ in range(40):
                line = f.readline()
                if not line or line.strip() == "---":
                    break
                m = YAML_FIELD_RE.match(line.strip())
                if not m:
                    continue
                k, v = m.group(1), m.group(2).strip().strip('"').strip("'")
                if k == "id" and v:
                    kid = v
                elif k == "title" and v:
                    title = v
    except Exception:
        pass
    return title, kid


def _boxes_overlap(a: dict[str, Any], b: dict[str, Any], pad: int = 4) -> bool:
    if a.get("type") == "group" or b.get("type") == "group":
        return False
    ax1, ay1 = float(a.get("x", 0)), float(a.get("y", 0))
    ax2, ay2 = ax1 + float(a.get("width", 0)), ay1 + float(a.get("height", 0))
    bx1, by1 = float(b.get("x", 0)), float(b.get("y", 0))
    bx2, by2 = bx1 + float(b.get("width", 0)), by1 + float(b.get("height", 0))
    return not (ax2 + pad <= bx1 or bx2 + pad <= ax1 or ay2 + pad <= by1 or by2 + pad <= ay1)


def _find_free_pos(
    desired_x: int,
    desired_y: int,
    width: int,
    height: int,
    existing: list[dict[str, Any]],
    step_y: int = 86,
    pad: int = 10,
) -> tuple[int, int]:
    x, y = desired_x, desired_y
    for _ in range(150):
        cand = {"type": "text", "x": x, "y": y, "width": width, "height": height}
        if not any(_boxes_overlap(cand, n, pad=pad) for n in existing):
            return x, y
        y += step_y
    return x, y


def _resolve_kp_dir_name(mm: Path) -> str:
    """Resolve active explanatory knowledge folder name (`讲解性知识点` or legacy `知识点`)."""
    return "讲解性知识点" if (mm / "讲解性知识点").is_dir() else "知识点"


def _normalize_fusion_spec_kp_paths(obj: Any, kp_dir_name: str) -> Any:
    """Normalize legacy `知识点/<name>` references inside a fusion spec to the active KP dir."""
    if kp_dir_name != "讲解性知识点":
        return obj
    if isinstance(obj, str):
        if obj.startswith("知识点/"):
            return f"{kp_dir_name}/" + obj[len("知识点/") :]
        return obj
    if isinstance(obj, list):
        return [_normalize_fusion_spec_kp_paths(item, kp_dir_name) for item in obj]
    if isinstance(obj, dict):
        return {k: _normalize_fusion_spec_kp_paths(v, kp_dir_name) for k, v in obj.items()}
    return obj


def _extract_kps_in_text_ordered(
    text: str,
    kp_filenames: set[str],
    kp_stem_to_filename: dict[str, str],
    kp_dir_name: str = "知识点",
) -> list[str]:
    """Return ordered unique `<kp_dir_name>/<filename>` paths referenced in decoded text."""
    decoded = unquote(text)
    found_positions: list[tuple[int, str]] = []
    seen: set[str] = set()

    for m in re.finditer(r"(?:讲解性)?知识点/", decoded):
        start = m.end()
        tail = decoded[start : start + 200]
        matched_fn: str | None = None
        for cand_len in range(min(len(tail), 160), 0, -1):
            piece = tail[:cand_len]
            if piece in kp_filenames:
                matched_fn = piece
                break
            if piece in kp_stem_to_filename:
                nxt = tail[cand_len : cand_len + 1]
                if nxt in ("", "|", "#", "]", ")", "\n", " ", '"', "'"):
                    matched_fn = kp_stem_to_filename[piece]
                    break
        if matched_fn:
            rel = f"{kp_dir_name}/{matched_fn}"
            if rel not in seen:
                seen.add(rel)
                found_positions.append((m.start(), rel))

    found_positions.sort(key=lambda item: item[0])
    return [rel for _, rel in found_positions]


def collect_vault_knowledge_points(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    include_canvas_referenced_kps: bool = False,
) -> dict[str, Any]:
    """Collect all knowledge points strictly from `Mathmap/知识串联/` (default)."""
    mm = vault.expanduser().resolve() / output_dir
    kp_dir_name = _resolve_kp_dir_name(mm)
    kp_dir = mm / kp_dir_name
    kc_dir = mm / "知识串联"

    kp_filenames = {p.name for p in kp_dir.glob("*.md")} if kp_dir.is_dir() else set()
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}
    kp_by_id = {_read_yaml_title_and_id(kp_dir / fn)[1]: f"{kp_dir_name}/" + fn for fn in sorted(kp_filenames)}

    kp_records: dict[str, dict[str, Any]] = {}
    lesson_sequences: list[list[str]] = []
    systems_found: set[str] = set()
    lesson_count = 0

    if kc_dir.is_dir():
        lessons = sorted(kc_dir.rglob("*.md"), key=lambda p: _nat_sort_key(p.relative_to(kc_dir).as_posix()))
        for lpath in lessons:
            raw = lpath.read_text(encoding="utf-8", errors="ignore")
            front, body = _split_frontmatter(raw)
            metadata = _parse_yaml_map(front)
            if metadata.get("organizer_role") == "source-exposition-view":
                continue
            lesson_count += 1
            rel_kc = lpath.relative_to(kc_dir)
            parts = rel_kc.parts
            system = parts[0] if len(parts) >= 1 else "未分类体系"
            chapter = parts[1] if len(parts) >= 2 else "未分章"
            section = parts[2] if len(parts) >= 4 else lpath.stem
            systems_found.add(system)

            ordered_kps = _extract_kps_in_text_ordered(raw, kp_filenames, kp_stem_to_filename, kp_dir_name=kp_dir_name)
            if metadata.get("organizer_role") == "lesson-unit" and isinstance(metadata.get("knowledge_ids"), list):
                declared = metadata["knowledge_ids"]
                if any(kid not in kp_by_id for kid in declared):
                    raise ValueError("Lesson declares an unknown knowledge identity: " + str(lpath))
                # A source-exposition-view presents the same parent K; it is not a
                # separate lesson or a new mathematical/physical identity.
                ordered_kps = list(dict.fromkeys([*(kp_by_id[kid] for kid in declared), *ordered_kps]))
            if len(ordered_kps) >= 2:
                lesson_sequences.append(ordered_kps)
            for idx, kp_rel in enumerate(ordered_kps):
                rec = kp_records.get(kp_rel)
                if rec is None:
                    title, kid = _read_yaml_title_and_id(mm / kp_rel)
                    rec = {
                        "kp_rel": kp_rel,
                        "id": kid,
                        "title": title,
                        "source_kind": "lesson",
                        "occurrences": [],
                        "primary_system": system,
                        "primary_chapter": chapter,
                        "primary_section": section,
                    }
                    kp_records[kp_rel] = rec
                rec["occurrences"].append(
                    {
                        "system": system,
                        "chapter": chapter,
                        "section": section,
                        "lesson_rel": lpath.relative_to(mm).as_posix(),
                        "order": idx,
                    }
                )

    lesson_kp_count = len(kp_records)

    canvas_only_kps: list[str] = []
    if include_canvas_referenced_kps and (mm / "canvas").is_dir():
        for layer in SINGLE_SOURCE_LAYERS:
            ldir = mm / "canvas" / layer
            if not ldir.is_dir():
                continue
            for cf in sorted(ldir.rglob("*.canvas")):
                try:
                    data = json.loads(cf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                cparts = cf.relative_to(mm / "canvas").parts
                system = cparts[1] if len(cparts) >= 3 else "未分类体系"
                section_hint = cf.stem[len("canvas-") :] if cf.stem.startswith("canvas-") else cf.stem
                for node in data.get("nodes", []):
                    combined = str(node.get("text", "")) + " " + str(node.get("file", "")) + " " + str(node.get("mathmap_file", ""))
                    for kp_rel in _extract_kps_in_text_ordered(combined, kp_filenames, kp_stem_to_filename, kp_dir_name=kp_dir_name):
                        if kp_rel not in kp_records:
                            title, kid = _read_yaml_title_and_id(mm / kp_rel)
                            chapter_hint = section_hint
                            for sib_node in data.get("nodes", []):
                                sib_c = str(sib_node.get("text", "")) + " " + str(sib_node.get("file", ""))
                                for sib_kp in _extract_kps_in_text_ordered(sib_c, kp_filenames, kp_stem_to_filename, kp_dir_name=kp_dir_name):
                                    if sib_kp in kp_records:
                                        chapter_hint = kp_records[sib_kp]["primary_chapter"]
                                        section_hint = kp_records[sib_kp]["primary_section"]
                                        break
                                if chapter_hint != section_hint:
                                    break
                            kp_records[kp_rel] = {
                                "kp_rel": kp_rel,
                                "id": kid,
                                "title": title,
                                "source_kind": "canvas_reference",
                                "occurrences": [
                                    {
                                        "system": system,
                                        "chapter": chapter_hint,
                                        "section": section_hint,
                                        "lesson_rel": cf.relative_to(mm).as_posix(),
                                        "order": -1,
                                    }
                                ],
                                "primary_system": system,
                                "primary_chapter": chapter_hint,
                                "primary_section": section_hint,
                            }
                            canvas_only_kps.append(kp_rel)

    return {
        "systems": sorted(systems_found),
        "lesson_count": lesson_count,
        "lesson_kp_count": lesson_kp_count,
        "canvas_only_kps": sorted(canvas_only_kps),
        "lesson_sequences": lesson_sequences,
        "kps": kp_records,
    }


def mine_reference_canvases(
    vault: Path,
    kp_filenames: set[str],
    *,
    output_dir: str = "Mathmap",
) -> dict[str, Any]:
    """Mine verified KP->KP edges, concise L2 short labels, and L1/L2 portals from single-source canvases."""
    mm = vault.expanduser().resolve() / output_dir
    kp_dir_name = _resolve_kp_dir_name(mm)
    canvas_dir = mm / "canvas"
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}

    short_labels: dict[str, str] = {}
    edge_map: dict[tuple[str, str], tuple[int, str]] = {}
    l1_canvases: dict[str, str] = {}
    l2_canvases: list[dict[str, str]] = []
    source_canvas_count = 0

    layer_base_prio = {"三层": 30, "四层": 20, "二层": 10, "五层": 15, "六层": 15, "一层": 5}

    for layer in SINGLE_SOURCE_LAYERS:
        ldir = canvas_dir / layer
        if not ldir.is_dir():
            continue
        for cf in sorted(ldir.rglob("*.canvas")):
            source_canvas_count += 1
            rel_under_mm = cf.relative_to(mm).as_posix()
            cparts = cf.relative_to(canvas_dir).parts
            if layer == "一层":
                sname = cf.stem[len("canvas-") :] if cf.stem.startswith("canvas-") else cf.stem
                l1_canvases[sname] = rel_under_mm
            elif layer == "二层":
                sname = cparts[1] if len(cparts) >= 3 else ""
                cname = cf.stem[len("canvas-") :] if cf.stem.startswith("canvas-") else cf.stem
                l2_canvases.append({"system": sname, "chapter_name": cname, "canvas_rel": rel_under_mm})

            try:
                data = json.loads(cf.read_text(encoding="utf-8"))
            except Exception:
                continue

            node_to_kp: dict[str, str] = {}
            for node in data.get("nodes", []):
                nid = str(node.get("id", ""))
                txt = str(node.get("text", ""))
                fref = str(node.get("file", ""))
                mref = str(node.get("mathmap_file", ""))
                kps = _extract_kps_in_text_ordered(f"{txt} {fref} {mref}", kp_filenames, kp_stem_to_filename, kp_dir_name=kp_dir_name)
                if not kps:
                    continue
                kp_rel = kps[0]
                node_to_kp[nid] = kp_rel

                if layer == "二层" and txt:
                    for wm in WIKI_LINK_RE.finditer(txt):
                        if wm.group(1):
                            continue
                        inner = wm.group(2)
                        if "|" in inner:
                            _, alias = inner.split("|", 1)
                            alias = alias.strip()
                            if (
                                alias
                                and not alias.startswith("知识点-")
                                and 2 <= len(alias) <= 18
                                and kp_rel not in short_labels
                            ):
                                short_labels[kp_rel] = alias

            base_p = layer_base_prio.get(layer, 5)
            for edge in data.get("edges", []):
                u = node_to_kp.get(str(edge.get("fromNode", "")))
                v = node_to_kp.get(str(edge.get("toNode", "")))
                if not u or not v or u == v:
                    continue
                lbl = str(edge.get("label", "")).strip()
                prio = base_p + (5 if lbl else 0)
                prev = edge_map.get((u, v))
                if prev is None or prio > prev[0]:
                    edge_map[(u, v)] = (prio, lbl)

    return {
        "source_canvas_count": source_canvas_count,
        "short_labels": short_labels,
        "kp_edges": [
            {"from_kp": u, "to_kp": v, "label": lbl, "priority": prio}
            for (u, v), (prio, lbl) in sorted(edge_map.items())
        ],
        "l1_canvases": l1_canvases,
        "l2_canvases": l2_canvases,
    }


def _semantic_card_color(rec: dict[str, Any]) -> str:
    """Match ovenmathmap/Mathmap/mathmap.canvas card color grammar."""
    sec = rec["primary_section"]
    title = rec["title"]
    if any(tok in sec or tok in title for tok in SUMMARY_TOKENS):
        return "4"
    if any(tok in sec or tok in rec["primary_chapter"] for tok in EXTENSION_TOKENS):
        return "5"
    return "2"


def _compact_label(kp_rec: dict[str, Any], short_labels: dict[str, str]) -> str:
    kp_rel = kp_rec["kp_rel"]
    if kp_rel in short_labels:
        return short_labels[kp_rel]
    title = kp_rec["title"]
    if title.startswith("知识点-"):
        title = title[len("知识点-") :]
    return title


def _visual_text_len(text: str) -> float:
    total = 0.0
    for ch in text:
        total += 0.56 if ord(ch) < 128 else 1.0
    return total


def _card_size_for_label(label: str) -> tuple[int, int]:
    """Adaptive card dimensions matching ovenmathmap/Mathmap/mathmap.canvas (compact short cards, spacious long cards)."""
    vlen = _visual_text_len(label)
    if vlen <= 13.0:
        raw_w = int(round(vlen * 18.0 + 44))
        w = max(CARD_MIN_W, min(CARD_MAX_W, ((raw_w + 7) // 8) * 8))
        return w, CARD_H
    return CARD_MAX_W, CARD_H_TALL


def _card_height_for_label(label: str) -> int:
    return _card_size_for_label(label)[1]


def _transitive_reduce_edges(
    nodes_set: set[str],
    edges_inside: list[tuple[str, str]],
) -> set[tuple[str, str]]:
    """Return transitively-reduced edge set on a DAG (removes redundant multi-hop chords that cut across cards)."""
    adj: dict[str, set[str]] = defaultdict(set)
    clean_edges: list[tuple[str, str]] = []
    for u, v in edges_inside:
        if u in nodes_set and v in nodes_set and u != v and v not in adj[u]:
            adj[u].add(v)
            clean_edges.append((u, v))

    kept: set[tuple[str, str]] = set()
    for u, v in clean_edges:
        # BFS from u excluding direct edge (u, v); if v is still reachable, (u, v) is a redundant chord
        q = deque(w for w in adj[u] if w != v)
        seen = set(q)
        seen.add(u)
        reachable = False
        while q:
            cur = q.popleft()
            if cur == v:
                reachable = True
                break
            for nxt in adj.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        if not reachable:
            kept.add((u, v))
    return kept


def _resolve_col_y(
    col_items: list[str],
    target_cy: dict[str, float],
    heights: dict[str, int],
    gap: int,
) -> dict[str, float]:
    """Place vertical centers for ordered items in a single column without overlap, staying close to targets."""
    if not col_items:
        return {}
    # Forward sweep enforcing minimum separation
    ys: list[float] = []
    for i, k in enumerate(col_items):
        h = heights[k]
        t_top = target_cy[k] - h / 2.0
        if i == 0:
            ys.append(t_top)
        else:
            prev_bot = ys[-1] + heights[col_items[i - 1]] + gap
            ys.append(max(t_top, prev_bot))
    # Backward gentle re-centering if forward sweep pushed items down unnecessarily
    mean_shift = sum((ys[i] + heights[k] / 2.0) - target_cy[k] for i, k in enumerate(col_items)) / len(col_items)
    if mean_shift > 0:
        # Try pulling the whole packed block up slightly while keeping target fidelity
        ys = [y - mean_shift * 0.5 for y in ys]
    return {k: ys[i] for i, k in enumerate(col_items)}


def _layout_subtopic_tree(
    bucket: list[str],
    raw_inner_edges: list[tuple[str, str]],
    fallback_rank: dict[str, int],
    labels: dict[str, str],
) -> tuple[dict[str, Any], set[tuple[str, str]], dict[str, int]]:
    """Lay out a subtopic as a clean, crossing-minimized, tree-centered left-to-right DAG."""
    bset = set(bucket)
    depths, topo_idx = _compute_dag_layers_with_topo(bucket, raw_inner_edges, fallback_rank)

    # Keep ONLY forward edges (no backward loops cutting back across the tree!)
    forward_edges: list[tuple[str, str]] = []
    for u, v in raw_inner_edges:
        if u not in bset or v not in bset or u == v:
            continue
        if depths[u] < depths[v] or (depths[u] == depths[v] and topo_idx[u] < topo_idx[v]):
            forward_edges.append((u, v))

    # Transitive reduction eliminates redundant multi-column shortcut chords cutting across intermediate cards
    kept_edges = _transitive_reduce_edges(bset, forward_edges)

    parents_of: dict[str, list[str]] = defaultdict(list)
    children_of: dict[str, list[str]] = defaultdict(list)
    for u, v in kept_edges:
        if depths[u] < depths[v]:
            parents_of[v].append(u)
            children_of[u].append(v)

    # Group into depth columns and run 2-pass barycenter ordering to eliminate edge crossings
    by_col: dict[int, list[str]] = defaultdict(list)
    for k in sorted(bucket, key=lambda x: (depths[x], fallback_rank[x])):
        by_col[depths[k]].append(k)

    # Split overly tall columns cleanly into adjacent sub-columns
    final_cols: list[list[str]] = []
    node_col: dict[str, int] = {}
    for c in sorted(by_col):
        col_items = by_col[c]
        if final_cols:
            # Sort by parent barycenter from already-placed columns
            prev_pos: dict[str, float] = {}
            for prev_col in final_cols:
                n_prev = max(1, len(prev_col))
                for idx, pk in enumerate(prev_col):
                    prev_pos[pk] = (idx + 0.5) / n_prev
            col_items.sort(
                key=lambda k: (
                    (
                        sum(prev_pos[p] for p in parents_of.get(k, []) if p in prev_pos)
                        / max(1, sum(1 for p in parents_of.get(k, []) if p in prev_pos))
                    )
                    if any(p in prev_pos for p in parents_of.get(k, []))
                    else 0.5 + fallback_rank[k] * 1e-5,
                    fallback_rank[k],
                )
            )
        for start_i in range(0, len(col_items), MAX_NODES_PER_DAG_COL):
            chunk = col_items[start_i : start_i + MAX_NODES_PER_DAG_COL]
            c_idx = len(final_cols)
            final_cols.append(chunk)
            for k in chunk:
                node_col[k] = c_idx

    # Recompute strictly-forward parent/child maps on final_cols
    col_parents: dict[str, list[str]] = defaultdict(list)
    col_children: dict[str, list[str]] = defaultdict(list)
    for u, v in kept_edges:
        if node_col[u] < node_col[v]:
            col_parents[v].append(u)
            col_children[u].append(v)

    # Second barycenter pass (right -> left) to align roots with their descendant branches
    for c_idx in range(len(final_cols) - 2, -1, -1):
        nxt_pos: dict[str, float] = {}
        for later_col in final_cols[c_idx + 1 :]:
            n_lat = max(1, len(later_col))
            for idx, ck in enumerate(later_col):
                nxt_pos[ck] = (idx + 0.5) / n_lat
        final_cols[c_idx].sort(
            key=lambda k: (
                (
                    sum(nxt_pos[ch] for ch in col_children.get(k, []) if ch in nxt_pos)
                    / max(1, sum(1 for ch in col_children.get(k, []) if ch in nxt_pos))
                )
                if any(ch in nxt_pos for ch in col_children.get(k, []))
                else 0.5 + fallback_rank[k] * 1e-5,
                fallback_rank[k],
            )
        )

    # Adaptive card sizes & adaptive column X positions
    card_w: dict[str, int] = {}
    card_h: dict[str, int] = {}
    for k in bucket:
        w, h = _card_size_for_label(labels[k])
        card_w[k] = w
        card_h[k] = h

    col_x: list[int] = []
    col_max_w: list[int] = []
    cx_cursor = SUB_PAD_X
    for col_items in final_cols:
        mw = max((card_w[k] for k in col_items), default=CARD_MIN_W)
        col_x.append(cx_cursor)
        col_max_w.append(mw)
        cx_cursor += mw + DAG_COL_GAP_X

    # Initial stacked Y positions per column
    y_top: dict[str, float] = {}
    for col_items in final_cols:
        cy = float(SUB_PAD_TOP)
        for k in col_items:
            y_top[k] = cy
            cy += card_h[k] + DAG_ROW_GAP_Y

    # Pass 1 (Right -> Left): vertically center each parent relative to its children (mindmap tree rhythm!)
    for c_idx in range(len(final_cols) - 2, -1, -1):
        col_items = final_cols[c_idx]
        targets: dict[str, float] = {}
        for k in col_items:
            chs = col_children.get(k, [])
            if chs:
                targets[k] = sum(y_top[ch] + card_h[ch] / 2.0 for ch in chs) / len(chs)
            else:
                targets[k] = y_top[k] + card_h[k] / 2.0
        updated = _resolve_col_y(col_items, targets, card_h, DAG_ROW_GAP_Y)
        y_top.update(updated)

    # Pass 2 (Left -> Right): align leaf columns cleanly beside their parents
    for c_idx in range(1, len(final_cols)):
        col_items = final_cols[c_idx]
        targets = {}
        for k in col_items:
            ps = col_parents.get(k, [])
            if ps and not col_children.get(k):
                targets[k] = sum(y_top[p] + card_h[p] / 2.0 for p in ps) / len(ps)
            else:
                targets[k] = y_top[k] + card_h[k] / 2.0
        updated = _resolve_col_y(col_items, targets, card_h, DAG_ROW_GAP_Y)
        y_top.update(updated)

    # Normalize Y so top-most card sits cleanly at SUB_PAD_TOP
    min_y = min(y_top.values(), default=float(SUB_PAD_TOP))
    shift_y = SUB_PAD_TOP - min_y
    rel_cards: list[dict[str, Any]] = []
    max_bot = SUB_PAD_TOP + CARD_H
    for c_idx, col_items in enumerate(final_cols):
        for k in col_items:
            ry = int(round(y_top[k] + shift_y))
            rel_cards.append(
                {
                    "kp_rel": k,
                    "label": labels[k],
                    "rx": col_x[c_idx],
                    "ry": ry,
                    "w": card_w[k],
                    "h": card_h[k],
                }
            )
            max_bot = max(max_bot, ry + card_h[k])

    sw = (cx_cursor - DAG_COL_GAP_X + SUB_PAD_X) if final_cols else (SUB_PAD_X * 2 + CARD_MIN_W)
    sh = max_bot + SUB_PAD_BOT
    return {"w": sw, "h": sh, "cards": rel_cards}, kept_edges, node_col


def _clean_subtopic_label(raw_section: str) -> str:
    # Strip trailing `（学习单元）` and leading section numbers like `1.1 ` when redundant
    s = raw_section.replace("（学习单元）", "").strip()
    return s


def _normalize_disciplines_spec(
    fusion_spec: dict[str, Any],
    kps: dict[str, dict[str, Any]],
    discipline_title: str = "数学知识体系",
) -> list[dict[str, Any]]:
    """Support v2 `disciplines` -> `topics` -> `subtopics` or auto-upgrade legacy `domains` / fallback."""
    if fusion_spec.get("disciplines"):
        return list(fusion_spec["disciplines"])
    if fusion_spec.get("domains"):
        return [
            {
                "id": "discipline-general",
                "title": discipline_title,
                "grid_col": 0,
                "grid_row": 0,
                "topics": [
                    {
                        "id": d["id"],
                        "title": d["title"],
                        "chapter_keywords": d.get("chapter_keywords", []),
                        "section_keywords": d.get("section_keywords", []),
                        "explicit_kps": d.get("explicit_kps", []),
                    }
                    for d in fusion_spec["domains"]
                ],
            }
        ]
    # Auto fallback from chapters
    chapters = sorted({rec["primary_chapter"] for rec in kps.values()}, key=_nat_sort_key)
    return [
        {
            "id": "discipline-auto",
            "title": discipline_title,
            "grid_col": 0,
            "grid_row": 0,
            "topics": [
                {"id": f"topic-{i + 1}", "title": ch, "chapter_keywords": [ch]}
                for i, ch in enumerate(chapters)
            ],
        }
    ]


def _match_topic_for_kp(
    rec: dict[str, Any],
    all_topics: list[tuple[str, dict[str, Any]]],
) -> tuple[str, dict[str, Any]] | None:
    kp_rel = rec["kp_rel"]
    title = rec["title"]
    sec = rec["primary_section"]
    ch = rec["primary_chapter"]
    sys_name = rec["primary_system"]
    hay = f"{sys_name} {ch} {sec}"

    for did, topic in all_topics:
        if kp_rel in (topic.get("explicit_kps") or []) or title in (topic.get("explicit_kps") or []):
            return did, topic
    for did, topic in all_topics:
        for pat in topic.get("section_keywords") or []:
            if pat in sec:
                return did, topic
    for did, topic in all_topics:
        for pat in topic.get("chapter_keywords") or []:
            if pat in hay:
                return did, topic
    return None


def _match_subtopic_name(rec: dict[str, Any], topic: dict[str, Any]) -> str:
    title = rec["title"]
    sec = rec["primary_section"]
    kp_rel = rec["kp_rel"]
    for st in topic.get("subtopics") or []:
        if kp_rel in (st.get("explicit_kps") or []) or title in (st.get("explicit_kps") or []):
            return str(st["title"])
    for st in topic.get("subtopics") or []:
        for pat in st.get("section_keywords") or []:
            if pat in sec:
                return str(st["title"])
    for st in topic.get("subtopics") or []:
        for pat in st.get("title_keywords") or []:
            if pat in title:
                return str(st["title"])
    return _clean_subtopic_label(sec)


def _compute_dag_layers_with_topo(
    kp_list: list[str],
    edges_inside: list[tuple[str, str]],
    fallback_rank: dict[str, int],
) -> tuple[dict[str, int], dict[str, int]]:
    """Compute left-to-right topological column depth (0..MAX_DAG_DEPTH_COLS-1) and topo index."""
    nodes_set = set(kp_list)
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {k: 0 for k in kp_list}

    # Break any cycles deterministically using fallback_rank
    for u, v in edges_inside:
        if u not in nodes_set or v not in nodes_set or u == v:
            continue
        adj[u].append(v)
        indeg[v] += 1

    # Kahn topological sort with cycle-breaking fallback
    q = deque(sorted([k for k in kp_list if indeg[k] == 0], key=lambda x: fallback_rank.get(x, 0)))
    topo: list[str] = []
    visited: set[str] = set()
    rem_indeg = dict(indeg)

    while len(topo) < len(kp_list):
        if not q:
            remaining = [k for k in kp_list if k not in visited]
            remaining.sort(key=lambda x: (rem_indeg.get(x, 0), fallback_rank.get(x, 0)))
            q.append(remaining[0])
        u = q.popleft()
        if u in visited:
            continue
        visited.add(u)
        topo.append(u)
        for v in sorted(adj.get(u, []), key=lambda x: fallback_rank.get(x, 0)):
            if v in visited:
                continue
            rem_indeg[v] -= 1
            if rem_indeg[v] <= 0:
                q.append(v)

    topo_idx = {k: i for i, k in enumerate(topo)}
    depth: dict[str, int] = {k: 0 for k in kp_list}
    for u in topo:
        for v in adj.get(u, []):
            if topo_idx[u] < topo_idx[v]:
                if depth[u] + 1 > depth[v]:
                    depth[v] = depth[u] + 1

    # Compress depth into at most MAX_DAG_DEPTH_COLS columns while preserving monotonic order
    max_d = max(depth.values(), default=0)
    if max_d >= MAX_DAG_DEPTH_COLS:
        for k in depth:
            depth[k] = min(MAX_DAG_DEPTH_COLS - 1, int(depth[k] * (MAX_DAG_DEPTH_COLS - 1) / max_d))
    return depth, topo_idx


def _compute_dag_layers(
    kp_list: list[str],
    edges_inside: list[tuple[str, str]],
    fallback_rank: dict[str, int],
) -> dict[str, int]:
    return _compute_dag_layers_with_topo(kp_list, edges_inside, fallback_rank)[0]


def _sync_index_master_entry(mm: Path, master_rel: str = GLOBAL_MASTER_CANVAS_REL, metadata=None) -> tuple[str, str] | None:
    idx_path = mm / CANVAS_INDEX_REL
    existing = idx_path.read_text(encoding="utf-8") if idx_path.is_file() else "# Canvas 知识图谱索引\n"
    filename = Path(master_rel).name
    name = Path(filename).stem
    begin = f"<!-- linker-canvas:{name}:begin -->"
    end = f"<!-- linker-canvas:{name}:end -->"
    block = (
        f"{begin}\n"
        f"## 全库融合知识图谱总图\n\n"
        f"- [Mathmap 全局知识点融合总图（{name}）]({filename})\n"
        f"{end}"
    )
    if master_rel == MATH_VIEW_MASTER:
        label = f"BSBSRJA · {len(metadata['systems'])} 册教材的 {metadata['lesson_count']} 篇知识串联"
        block = (f"{begin}\n## 知识串联总图\n\n- [{label}]({master_rel.removeprefix('canvas/')})\n{end}")
    if begin in existing and end in existing:
        updated = re.sub(re.escape(begin) + r".*?" + re.escape(end), block, existing, flags=re.S)
    else:
        lines = existing.splitlines()
        if lines and lines[0].startswith("# "):
            rest = "\n".join(lines[1:]).lstrip("\n")
            updated = f"{lines[0]}\n\n{block}\n\n{rest}".rstrip() + "\n"
        else:
            updated = f"# Canvas 知识图谱索引\n\n{block}\n\n{existing.lstrip()}".rstrip() + "\n"
    if updated == existing:
        return None
    return existing, updated


def _publish(vault, output_dir, master_rel, out_data, apply, backup_dir, sync_index):
    mm = vault / output_dir
    master_abs = mm / master_rel
    validate_canvas(out_data, vault)
    new_bytes = (json.dumps(out_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    old_bytes = master_abs.read_bytes() if master_abs.is_file() else b""
    if master_rel == MATH_VIEW_MASTER and old_bytes and json.loads(old_bytes) == out_data:
        new_bytes = old_bytes  # Obsidian may have changed only JSON indentation/key order.
    canvas_changed = new_bytes != old_bytes

    idx_change = _sync_index_master_entry(mm, master_rel, out_data["mathmap"]) if sync_index else None
    any_change = canvas_changed or (idx_change is not None)

    state = mm / linker_state_dir_name(vault, output_dir)
    if apply and any_change:
        bdir = (backup_dir or (state / "backups" / f"fuse-master-{_run_id()}")).expanduser().resolve()
        originals: dict[Path, bytes | None] = {}
        try:
            if canvas_changed:
                if master_abs.is_file():
                    originals[master_abs] = old_bytes
                    bdst = bdir / master_abs.relative_to(vault)
                    bdst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(master_abs, bdst)
                else:
                    originals[master_abs] = None
                _atomic_write_bytes(master_abs, new_bytes)

            if idx_change is not None:
                idx_abs = mm / CANVAS_INDEX_REL
                originals[idx_abs] = idx_abs.read_bytes() if idx_abs.is_file() else None
                if idx_abs.is_file():
                    bdst = bdir / idx_abs.relative_to(vault)
                    bdst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(idx_abs, bdst)
                _atomic_write_bytes(idx_abs, idx_change[1].encode("utf-8"))

            ireg_path = state / "import-registry.json"
            if ireg_path.is_file():
                ireg = json.loads(ireg_path.read_text(encoding="utf-8"))
                ifiles = ireg.setdefault("files", {})
                m_vrel = f"{output_dir}/{master_rel}"
                i_vrel = f"{output_dir}/{CANVAS_INDEX_REL}"
                changed_reg = False
                if canvas_changed and m_vrel in ifiles:
                    ifiles[m_vrel] = digest(new_bytes)
                    changed_reg = True
                if idx_change is not None and i_vrel in ifiles:
                    ifiles[i_vrel] = digest(idx_change[1].encode("utf-8"))
                    changed_reg = True
                if changed_reg:
                    originals[ireg_path] = ireg_path.read_bytes()
                    _atomic_write_bytes(ireg_path, encoded(ireg))
        except Exception:
            for abs_p, orig in reversed(list(originals.items())):
                if orig is None:
                    if abs_p.is_file():
                        abs_p.unlink()
                else:
                    _atomic_write_bytes(abs_p, orig)
            raise

    return {
        "status": "applied" if (apply and any_change) else ("no_changes" if not any_change else "dry_run"),
        "applied": bool(apply and any_change),
        "canvas_path": f"{output_dir}/{master_rel}",
        "canvas_changed": canvas_changed,
        "index_changed": idx_change is not None,
    }


def fuse_master_canvas(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    fusion_spec_path: Path | None = None,
    include_canvas_referenced_kps: bool = False,
    apply: bool = False,
    rebuild: bool = False,
    backup_dir: Path | None = None,
    sync_index: bool = True,
) -> dict[str, Any]:
    """Build or incrementally update `<vault>/Mathmap/canvas/miaomathmap.canvas`."""
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    mm = vault / output_dir
    master_rel = master_canvas_rel(vault, output_dir)
    if master_rel == MATH_VIEW_MASTER:
        import lesson_canvas
        lessons = lesson_canvas.collect(mm)
        path = mm / master_rel
        old = json.loads(path.read_bytes()) if path.is_file() and not rebuild else None
        data = lesson_canvas.render(mm, lessons, old)
        report = lesson_canvas.audit(mm, lessons, data)
        if not report["gate_passed"]:
            raise ValueError(f"Review required before updating the lesson overview: {report['issues'][:5]}")
        return {**report, **_publish(vault, output_dir, master_rel, data, apply, backup_dir, sync_index)}
    subject = vault_subject(vault)
    profile = subject_profile(subject)
    semantic_only = profile.get("semantic_edges_only", False)
    master_abs = mm / master_rel

    collected = collect_vault_knowledge_points(
        vault,
        output_dir=output_dir,
        include_canvas_referenced_kps=include_canvas_referenced_kps,
    )
    kp_dir_name = _resolve_kp_dir_name(mm)
    kps: dict[str, dict[str, Any]] = collected["kps"]
    kp_filenames = {Path(rel).name for rel in kps}
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}
    mined = mine_reference_canvases(vault, kp_filenames, output_dir=output_dir)

    spec_path = fusion_spec_path or (mm / Path(FUSION_SPEC_REL).with_name(Path(master_rel).stem + "-fusion-spec.json"))
    fusion_spec: dict[str, Any] = {}
    if spec_path.is_file():
        fusion_spec = _normalize_fusion_spec_kp_paths(
            json.loads(spec_path.read_text(encoding="utf-8-sig")),
            kp_dir_name,
        )

    if "nested_incremental" in fusion_spec and not isinstance(fusion_spec["nested_incremental"], dict):
        raise ValueError("nested_incremental must be a reviewed policy object")
    disciplines_spec = _normalize_disciplines_spec(fusion_spec, kps, profile.get("discipline_title", "数学知识体系"))

    # Index all topics across disciplines
    disc_meta: dict[str, dict[str, Any]] = {}
    disc_order: list[str] = []
    topic_meta: dict[str, dict[str, Any]] = {}
    disc_topics_order: dict[str, list[str]] = defaultdict(list)
    all_topics_flat: list[tuple[str, dict[str, Any]]] = []

    for disc in disciplines_spec:
        did = str(disc["id"])
        disc_meta[did] = disc
        disc_order.append(did)
        for topic in disc.get("topics") or []:
            tid = str(topic["id"])
            topic_meta[tid] = topic
            disc_topics_order[did].append(tid)
            all_topics_flat.append((did, topic))

    # Map every KP -> (discipline_id, topic_id, subtopic_title)
    kp_placement: dict[str, tuple[str, str, str]] = {}
    subtopic_buckets: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    topic_subtopic_order: dict[tuple[str, str], list[str]] = defaultdict(list)

    # Pre-seed declared subtopic order
    for did in disc_order:
        for tid in disc_topics_order[did]:
            for st in topic_meta[tid].get("subtopics") or []:
                st_title = str(st["title"])
                if st_title not in topic_subtopic_order[(did, tid)]:
                    topic_subtopic_order[(did, tid)].append(st_title)

    def _kp_source_sort_key(kp_rel: str) -> tuple[Any, ...]:
        rec = kps[kp_rel]
        occ = rec["occurrences"][0] if rec["occurrences"] else {}
        return (
            _nat_sort_key(str(occ.get("chapter", ""))),
            _nat_sort_key(str(occ.get("section", ""))),
            _nat_sort_key(str(occ.get("lesson_rel", ""))),
            int(occ.get("order", 0)),
            rec["title"],
        )

    sorted_all_kps = sorted(kps.keys(), key=_kp_source_sort_key)
    fallback_rank = {kp_rel: idx for idx, kp_rel in enumerate(sorted_all_kps)}

    for kp_rel in sorted_all_kps:
        rec = kps[kp_rel]
        matched = _match_topic_for_kp(rec, all_topics_flat)
        if matched is None:
            fb_did = "discipline-other"
            if fb_did not in disc_meta:
                disc_meta[fb_did] = {"id": fb_did, "title": "其他数学专题", "grid_col": 1, "grid_row": 2}
                disc_order.append(fb_did)
            fb_tid = f"auto-{identifier(rec['primary_chapter'])[:8]}"
            if fb_tid not in topic_meta:
                topic_meta[fb_tid] = {"id": fb_tid, "title": rec["primary_chapter"]}
                disc_topics_order[fb_did].append(fb_tid)
            did, tid = fb_did, fb_tid
            st_title = _clean_subtopic_label(rec["primary_section"])
        else:
            did, topic = matched
            tid = str(topic["id"])
            st_title = _match_subtopic_name(rec, topic)

        kp_placement[kp_rel] = (did, tid, st_title)
        subtopic_buckets[(did, tid, st_title)].append(kp_rel)
        if st_title not in topic_subtopic_order[(did, tid)]:
            topic_subtopic_order[(did, tid)].append(st_title)

    # Resolve title/filename -> kp_rel
    title_to_kp = {rec["title"]: kp_rel for kp_rel, rec in kps.items()}
    name_to_kp = {Path(kp_rel).name: kp_rel for kp_rel in kps}

    def _resolve_kp_ref(raw: str) -> str | None:
        s = str(raw or "").strip()
        if s in kps:
            return s
        return name_to_kp.get(s) or title_to_kp.get(s)

    # Build unified strong logical edge catalog BEFORE layout so DAG layering uses ALL intra-subtopic edges!
    # edge_records[(u_kp, v_kp)] = {"label": str, "color": str | None, "kind": str, "prio": int}
    edge_records: dict[tuple[str, str], dict[str, Any]] = {}

    def _register_edge(u_kp: str, v_kp: str, label: str = "", color: str | None = None, kind: str = "mined", prio: int = 10) -> None:
        if ((semantic_only or fusion_spec.get("nested_incremental", {}).get("semantic_edges_only"))
                and kind in {"lesson_chain", "subtopic_closure", "topic_closure", "discipline_closure"}):
            return
        if u_kp == v_kp or u_kp not in kps or v_kp not in kps:
            return
        if (v_kp, u_kp) in edge_records:
            # Avoid bidirectional duplicate edge clutter unless explicit curated overrides
            if prio <= edge_records[(v_kp, u_kp)]["prio"]:
                return
            del edge_records[(v_kp, u_kp)]
        prev = edge_records.get((u_kp, v_kp))
        if prev is None or prio > prev["prio"]:
            edge_records[(u_kp, v_kp)] = {"label": label.strip(), "color": color, "kind": kind, "prio": prio}

    # Layer A: Verified edges mined from single-source L2-L4 canvases
    for me in ([] if semantic_only else mined["kp_edges"]):
        u_kp, v_kp = me["from_kp"], me["to_kp"]
        if u_kp in kps and v_kp in kps:
            same_sub = kp_placement[u_kp] == kp_placement[v_kp]
            _register_edge(
                u_kp,
                v_kp,
                label=me["label"],
                color=None if same_sub else "2",
                kind="mined",
                prio=me["priority"],
            )
    if semantic_only:
        paths_by_id = {rec["id"]: path for path, rec in kps.items()}
        labels = {"prerequisite": "先修", "derives": "推导"}
        for record_path in sorted((mm / ".mathmap-linker/sources").glob("*.json")):
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if record.get("subject_profile", {}).get("key", "math") != subject:
                continue
            for relation in record.get("relations", []):
                label = labels.get(relation["type"])
                if label and relation.get("evidence", {}).get("rationale"):
                    _register_edge(paths_by_id.get(relation["from_id"], ""), paths_by_id.get(relation["to_id"], ""),
                                   label=label, kind="reviewed_semantic_only", prio=90)

    # Layer B: Curated strong intra-topic / derivation logic edges from fusion_spec
    for le in fusion_spec.get("logic_edges") or []:
        if not isinstance(le, dict):
            continue
        u_kp = _resolve_kp_ref(le.get("from_kp", ""))
        v_kp = _resolve_kp_ref(le.get("to_kp", ""))
        if not u_kp or not v_kp:
            continue
        _register_edge(
            u_kp,
            v_kp,
            label=str(le.get("label") or ""),
            color=str(le["color"]) if le.get("color") else None,
            kind="curated_logic",
            prio=80,
        )

    # Layer C: Curated cross-topic & cross-discipline foundational/synthesis bridges
    for ce in fusion_spec.get("cross_domain_edges") or []:
        if not isinstance(ce, dict):
            continue
        u_kp = _resolve_kp_ref(ce.get("from_kp", ""))
        v_kp = _resolve_kp_ref(ce.get("to_kp", ""))
        if not u_kp or not v_kp:
            continue
        _register_edge(
            u_kp,
            v_kp,
            label=str(ce.get("label") or ""),
            color=str(ce.get("color") or "4"),
            kind="cross_discipline",
            prio=90,
        )

    # Layer D: Lesson-order progression closure for any KP still isolated (ensures ZERO disconnected KPs)
    def _degree_map() -> dict[str, int]:
        deg: dict[str, int] = defaultdict(int)
        for u, v in edge_records:
            deg[u] += 1
            deg[v] += 1
        return deg

    deg = _degree_map()
    for seq in collected["lesson_sequences"]:
        for i in range(len(seq) - 1):
            u, v = seq[i], seq[i + 1]
            if kp_placement.get(u, (None, None))[1] == kp_placement.get(v, (None, None))[1]:
                if deg[u] == 0 or deg[v] == 0:
                    _register_edge(u, v, label="递进", color=None, kind="lesson_chain", prio=15)
                    deg[u] += 1
                    deg[v] += 1

    # Final safety closure: any remaining degree-0 KP connects to its nearest sibling in same subtopic or topic
    deg = _degree_map()
    for kp_rel in sorted_all_kps:
        if deg[kp_rel] > 0:
            continue
        did, tid, st = kp_placement[kp_rel]
        sibs = [k for k in subtopic_buckets[(did, tid, st)] if k != kp_rel]
        if sibs:
            anchor = sibs[0]
            _register_edge(anchor, kp_rel, label="延伸", color=None, kind="subtopic_closure", prio=5)
            deg[anchor] += 1
            deg[kp_rel] += 1
        else:
            # Link from first core KP in the same topic, or discipline anchor for a newly-added 1-KP topic
            topic_kps = [k for k in sorted_all_kps if kp_placement[k][:2] == (did, tid) and k != kp_rel]
            if topic_kps:
                anchor = topic_kps[0]
                _register_edge(anchor, kp_rel, label="专题延伸", color="2", kind="topic_closure", prio=5)
                deg[anchor] += 1
                deg[kp_rel] += 1
            else:
                disc_kps = [k for k in sorted_all_kps if kp_placement[k][0] == did and k != kp_rel]
                anchor_pool = disc_kps or [k for k in sorted_all_kps if k != kp_rel]
                if anchor_pool:
                    anchor = anchor_pool[0]
                    _register_edge(anchor, kp_rel, label="学科延伸", color="4", kind="discipline_closure", prio=3)
                    deg[anchor] += 1
                    deg[kp_rel] += 1

    # Load existing master canvas for manual-layout preservation (unless --rebuild)
    existing_data: dict[str, Any] | None = None
    if master_abs.is_file() and not rebuild:
        existing_data = json.loads(master_abs.read_text(encoding="utf-8"))

    nodes: list[dict[str, Any]] = copy.deepcopy(existing_data.get("nodes", [])) if existing_data else []
    edges: list[dict[str, Any]] = copy.deepcopy(existing_data.get("edges", [])) if existing_data else []
    used_node_ids: set[str] = {str(n.get("id", "")) for n in nodes}
    used_edge_ids: set[str] = {str(e.get("id", "")) for e in edges}
    preserved_node_ids = set(used_node_ids)

    existing_kp_node_id: dict[str, str] = {}
    for n in nodes:
        if n.get("type") == "group":
            continue
        nid = str(n.get("id", ""))
        combined = str(n.get("text", "")) + " " + str(n.get("file", "")) + " " + str(n.get("mathmap_file", ""))
        matched = _extract_kps_in_text_ordered(combined, kp_filenames, kp_stem_to_filename, kp_dir_name=kp_dir_name)
        if matched:
            existing_kp_node_id.setdefault(matched[0], nid)

    existing_edge_pairs: set[tuple[str, str]] = {
        (str(e.get("fromNode", "")), str(e.get("toNode", ""))) for e in edges
    }
    added_nodes = 0
    added_edges = 0

    def _alloc_id(seed: str, used: set[str]) -> str:
        cand = identifier(seed)
        salt = 0
        while cand in used:
            salt += 1
            cand = identifier(seed, str(salt))
        used.add(cand)
        return cand

    kp_node_box: dict[str, tuple[int, int, int, int]] = {}
    node_box_by_id: dict[str, tuple[int, int, int, int]] = {}
    for n in nodes:
        nid = str(n.get("id", ""))
        node_box_by_id[nid] = (int(n.get("x", 0)), int(n.get("y", 0)), int(n.get("width", CARD_W)), int(n.get("height", CARD_H)))
    for kp_rel, nid in existing_kp_node_id.items():
        kp_node_box[kp_rel] = node_box_by_id[nid]

    # Precompute compact labels and clean forward-reduced subtopic trees (used for BOTH layout and edge routing)
    kp_labels: dict[str, str] = {
        kp_rel: _compact_label(kps[kp_rel], mined["short_labels"])
        for kp_rel in kps
    }
    sub_layouts: dict[tuple[str, str, str], dict[str, Any]] = {}
    kept_intra_edges: set[tuple[str, str]] = set()
    kp_col_in_sub: dict[str, int] = {}

    for did in disc_order:
        for tid in disc_topics_order[did]:
            for st in topic_subtopic_order[(did, tid)]:
                bucket = subtopic_buckets.get((did, tid, st), [])
                if not bucket:
                    continue
                bset = set(bucket)
                inner_edges = [(u, v) for (u, v) in edge_records if u in bset and v in bset]
                sl_core, kept_sub, ncol = _layout_subtopic_tree(bucket, inner_edges, fallback_rank, kp_labels)
                sl_core["label"] = st
                sub_layouts[(did, tid, st)] = sl_core
                kept_intra_edges.update(kept_sub)
                kp_col_in_sub.update(ncol)

    # Track group IDs for clean Subtopic-Group & Topic-Group macro bridges (matching mathmap.canvas!)
    topic_group_id: dict[str, str] = {}
    sub_group_id: dict[tuple[str, str, str], str] = {}
    if existing_data:
        # Recover group IDs from existing canvas so incremental dry-run stays 100% idempotent
        group_by_id = {str(n.get("id", "")): n for n in nodes if n.get("type") == "group"}
        for did in disc_order:
            for tid in disc_topics_order[did]:
                expected_tid = identifier(f"miaomathmap:v3:topic:{did}:{tid}")
                if expected_tid in group_by_id:
                    topic_group_id[tid] = expected_tid
                else:
                    # Fallback match by label
                    tlabel = topic_meta[tid]["title"]
                    for gid, gn in group_by_id.items():
                        if gn.get("label") == tlabel:
                            topic_group_id[tid] = gid
                            break
                for st in topic_subtopic_order[(did, tid)]:
                    expected_sid = identifier(f"miaomathmap:v3:sub:{did}:{tid}:{st}")
                    if expected_sid in group_by_id:
                        sub_group_id[(did, tid, st)] = expected_sid
                    else:
                        for gid, gn in group_by_id.items():
                            if gn.get("label") == st:
                                sub_group_id[(did, tid, st)] = gid
                                break

    # ---------------- Compute bottom-up nested layout for fresh build or new KPs ----------------
    if not existing_data:
        # 1. Pack subtopics inside each Topic group (generous spacing, clean horizontal flow)
        topic_layouts: dict[tuple[str, str], dict[str, Any]] = {}
        for did in disc_order:
            for tid in disc_topics_order[did]:
                sts = [st for st in topic_subtopic_order[(did, tid)] if (did, tid, st) in sub_layouts]
                if not sts:
                    continue
                tmeta = topic_meta[tid]
                max_row_w = int(tmeta.get("max_row_width") or 3400)
                placed_subs: list[dict[str, Any]] = []
                cur_x = TOPIC_PAD_X
                cur_y = TOPIC_PAD_TOP
                row_h = 0
                max_right = TOPIC_PAD_X

                for st in sts:
                    sl = sub_layouts[(did, tid, st)]
                    if cur_x > TOPIC_PAD_X and cur_x + sl["w"] > max_row_w:
                        cur_x = TOPIC_PAD_X
                        cur_y += row_h + SUB_GAP_Y
                        row_h = 0
                    placed_subs.append({"rx": cur_x, "ry": cur_y, "st": st, "layout": sl})
                    max_right = max(max_right, cur_x + sl["w"])
                    row_h = max(row_h, sl["h"])
                    cur_x += sl["w"] + SUB_GAP_X

                tw = max_right + TOPIC_PAD_X
                th = cur_y + row_h + TOPIC_PAD_BOT
                topic_layouts[(did, tid)] = {
                    "label": tmeta["title"],
                    "w": tw,
                    "h": th,
                    "subs": placed_subs,
                }

        # 2. Stack Topics inside each Discipline group vertically with generous dark air
        disc_layouts: dict[str, dict[str, Any]] = {}
        for did in disc_order:
            tids = [tid for tid in disc_topics_order[did] if (did, tid) in topic_layouts]
            if not tids:
                continue
            dmeta = disc_meta[did]
            placed_topics: list[dict[str, Any]] = []
            cur_y = DISC_PAD_TOP
            max_tw = 0
            for tid in tids:
                tl = topic_layouts[(did, tid)]
                placed_topics.append({"rx": DISC_PAD_X, "ry": cur_y, "tid": tid, "layout": tl})
                max_tw = max(max_tw, tl["w"])
                cur_y += tl["h"] + TOPIC_GAP_Y
            dw = max_tw + DISC_PAD_X * 2
            dh = cur_y - TOPIC_GAP_Y + DISC_PAD_BOT
            disc_layouts[did] = {
                "label": dmeta["title"],
                "color": dmeta.get("color"),
                "grid_col": int(dmeta.get("grid_col", 0)),
                "grid_row": int(dmeta.get("grid_row", 0)),
                "w": dw,
                "h": dh,
                "topics": placed_topics,
            }

        # 3. Arrange Disciplines on 2D macro grid with wide dark corridors (zero cross-canvas spiderwebs!)
        cols_map: dict[int, list[str]] = defaultdict(list)
        for did in disc_order:
            if did in disc_layouts:
                cols_map[disc_layouts[did]["grid_col"]].append(did)
        for c in cols_map:
            cols_map[c].sort(key=lambda d: (disc_layouts[d]["grid_row"], disc_order.index(d)))

        disc_origin: dict[str, tuple[int, int]] = {}
        col_x_cursor = 0
        for c in sorted(cols_map):
            col_dids = cols_map[c]
            col_max_w = max(disc_layouts[d]["w"] for d in col_dids)
            col_y_cursor = 0
            for did in col_dids:
                disc_origin[did] = (col_x_cursor, col_y_cursor)
                col_y_cursor += disc_layouts[did]["h"] + DISC_GAP_Y
            col_x_cursor += col_max_w + DISC_GAP_X

        # 4. Emit concise Banner + Legend neatly above top-left
        l1_links = " · ".join(
            f"[{sname}]({quote(Path(crel).relative_to('canvas').as_posix(), safe='/.-_')})"
            for sname, crel in sorted(mined["l1_canvases"].items())
        )
        banner_id = _alloc_id(f"{Path(master_rel).stem}:v3:banner", used_node_ids)
        banner_text = (
            f"# MiaoMathmap · 数学学科知识图谱总图\n"
            f"**{len(disc_layouts)}** 大数学学科 · 严格取自 `知识串联/` 全量 **{len(kps)}** 个知识点（{', '.join(collected['systems'])}）"
        )
        if semantic_only:
            banner_text = f"# Mathmap · {profile.get('display_name', subject)}知识图谱总图\n已收录 **{len(kps)}** 个知识点"
        if l1_links:
            banner_text += f"\n单源全书入口：{l1_links}"
        nodes.append(
            {
                "id": banner_id,
                "type": "text",
                "text": banner_text,
                "x": 0,
                "y": -240,
                "width": 1120,
                "height": 152,
            }
        )
        added_nodes += 1

        legend_id = _alloc_id("miaomathmap:v3:legend", used_node_ids)
        nodes.append(
            {
                "id": legend_id,
                "type": "text",
                "text": (
                    "**图例**\n连线标注经过审核的先修与推导关系。" if semantic_only else
                    "**图例（对标 `mathmap.canvas`）**\n"
                    "- 卡片：橙=核心正课 · 青=阅读/探究/建模拓展 · 绿=章末总结\n"
                    "- 连线：灰=子主题内推导树 · 橙=子主题/核心转化衔接 · 绿=跨学科基础支撑 · 紫=跨模块综合融合"
                ),
                "x": 1180,
                "y": -240,
                "width": 900,
                "height": 152,
            }
        )
        added_nodes += 1

        # 5. Emit nested groups FIRST (outer -> inner) so cards always render cleanly on top
        group_nodes: list[dict[str, Any]] = []
        card_nodes: list[dict[str, Any]] = []

        for did in disc_order:
            if did not in disc_layouts:
                continue
            dl = disc_layouts[did]
            dx, dy = disc_origin[did]
            dgid = _alloc_id(f"miaomathmap:v3:disc:{did}", used_node_ids)
            dg_node: dict[str, Any] = {
                "id": dgid,
                "type": "group",
                "label": dl["label"],
                "x": dx,
                "y": dy,
                "width": dl["w"],
                "height": dl["h"],
            }
            if dl.get("color"):
                dg_node["color"] = str(dl["color"])
            group_nodes.append(dg_node)
            node_box_by_id[dgid] = (dx, dy, dl["w"], dl["h"])

            for t_item in dl["topics"]:
                tid = t_item["tid"]
                tx = dx + t_item["rx"]
                ty = dy + t_item["ry"]
                tl = t_item["layout"]
                tgid = _alloc_id(f"miaomathmap:v3:topic:{did}:{tid}", used_node_ids)
                topic_group_id[tid] = tgid
                group_nodes.append(
                    {
                        "id": tgid,
                        "type": "group",
                        "label": tl["label"],
                        "x": tx,
                        "y": ty,
                        "width": tl["w"],
                        "height": tl["h"],
                    }
                )
                node_box_by_id[tgid] = (tx, ty, tl["w"], tl["h"])

                for s_item in tl["subs"]:
                    st = s_item["st"]
                    sx = tx + s_item["rx"]
                    sy = ty + s_item["ry"]
                    sl = s_item["layout"]
                    sgid = _alloc_id(f"miaomathmap:v3:sub:{did}:{tid}:{st}", used_node_ids)
                    sub_group_id[(did, tid, st)] = sgid
                    group_nodes.append(
                        {
                            "id": sgid,
                            "type": "group",
                            "label": sl["label"],
                            "x": sx,
                            "y": sy,
                            "width": sl["w"],
                            "height": sl["h"],
                        }
                    )
                    node_box_by_id[sgid] = (sx, sy, sl["w"], sl["h"])

                    for c_item in sl["cards"]:
                        kp_rel = c_item["kp_rel"]
                        rec = kps[kp_rel]
                        cx = sx + c_item["rx"]
                        cy = sy + c_item["ry"]
                        nid = _alloc_id(f"miaomathmap:kp:{kp_rel}", used_node_ids)
                        target_no_ext = f"{output_dir}/{kp_rel[:-3]}"
                        knode: dict[str, Any] = {
                            "id": nid,
                            "type": "text",
                            "text": f"[[{target_no_ext}|{c_item['label']}]]",
                            "mathmap_file": f"{output_dir}/{kp_rel}",
                            "color": _semantic_card_color(rec),
                            "x": cx,
                            "y": cy,
                            "width": c_item["w"],
                            "height": c_item["h"],
                        }
                        if rec.get("id"):
                            knode["mathmap_atom_id"] = rec["id"]
                        card_nodes.append(knode)
                        existing_kp_node_id[kp_rel] = nid
                        kp_node_box[kp_rel] = (cx, cy, c_item["w"], c_item["h"])
                        node_box_by_id[nid] = (cx, cy, c_item["w"], c_item["h"])

        nodes.extend(group_nodes)
        nodes.extend(card_nodes)
        added_nodes += len(group_nodes) + len(card_nodes)
    elif fusion_spec.get("nested_incremental"):
        # Opt-in append-only discipline continuations. Existing groups are never
        # resized: manual layouts may have unrelated cards immediately beside them.
        missing_kps = [k for k in sorted_all_kps if k not in existing_kp_node_id]
        policy = fusion_spec["nested_incremental"]
        if not isinstance(policy, dict):
            raise ValueError("nested_incremental must be a reviewed policy object")
        if missing_kps:
            import hashlib
            baseline = hashlib.sha256(master_abs.read_bytes()).hexdigest()
            allowed = policy.get("knowledge_points")
            if (baseline != policy.get("baseline_sha256") or not isinstance(allowed, list)
                    or len(allowed) != len(set(allowed)) or set(allowed) != set(missing_kps)):
                raise ValueError("Nested incremental baseline or new-knowledge whitelist changed")
            parents = policy.get("discipline_group_ids", {})
            if not isinstance(parents, dict):
                raise ValueError("Nested incremental discipline groups must be reviewed")
            missing_set = set(missing_kps)
            new_topics = {kp_placement[k][:2] for k in missing_kps}
            # Reusing an existing topic frame would make geometry ambiguous.
            for k in sorted_all_kps:
                if k not in missing_set and kp_placement[k][:2] in new_topics:
                    raise ValueError("Nested incremental requires separate mathematical topic frames")
            base_x = int(max(float(n.get("x", 0)) + float(n.get("width", 0)) for n in nodes) + DISC_GAP_X)
            base_y = 0
            new_groups, new_cards = [], []
            for did in disc_order:
                tids = [tid for tid in disc_topics_order[did] if (did, tid) in new_topics]
                if not tids:
                    continue
                parent_id = str(parents.get(did, ""))
                parent = next((n for n in nodes if str(n.get("id")) == parent_id), None)
                if parent is None or parent.get("type") != "group":
                    raise ValueError("Nested incremental discipline parent is missing: " + did)
                if parent.get("label") != disc_meta[did]["title"]:
                    raise ValueError("Nested incremental discipline parent label differs: " + did)
                dy = base_y
                topic_y, disc_w = dy + DISC_PAD_TOP, 0
                discipline_children = []
                for tid in tids:
                    if tid in topic_group_id:
                        raise ValueError("Nested incremental topic already has a group: " + tid)
                    tx, ty = base_x + DISC_PAD_X, topic_y
                    sub_y, topic_w = ty + TOPIC_PAD_TOP, 0
                    topic_children = []
                    for st in topic_subtopic_order[(did, tid)]:
                        key = (did, tid, st)
                        if key not in sub_layouts:
                            continue
                        sl = sub_layouts[key]
                        sx, sy = tx + TOPIC_PAD_X, sub_y
                        sgid = _alloc_id(f"miaomathmap:v3:sub:{did}:{tid}:{st}", used_node_ids)
                        sub_group_id[key] = sgid
                        sn = {"id": sgid, "type": "group", "label": st, "x": sx, "y": sy, "width": sl["w"], "height": sl["h"]}
                        topic_children.append(sn)
                        node_box_by_id[sgid] = (sx, sy, sl["w"], sl["h"])
                        for c in sl["cards"]:
                            kp = c["kp_rel"]
                            if kp not in missing_set:
                                raise ValueError("Nested incremental layout includes existing knowledge")
                            nid = _alloc_id(f"miaomathmap:kp:{kp}", used_node_ids)
                            cx, cy = sx + c["rx"], sy + c["ry"]
                            card = {"id": nid, "type": "text", "text": f"[[{output_dir}/{kp[:-3]}|{c['label']}]]",
                                    "mathmap_file": f"{output_dir}/{kp}", "color": _semantic_card_color(kps[kp]),
                                    "x": cx, "y": cy, "width": c["w"], "height": c["h"]}
                            if kps[kp].get("id"):
                                card["mathmap_atom_id"] = kps[kp]["id"]
                            new_cards.append(card)
                            existing_kp_node_id[kp] = nid
                            kp_node_box[kp] = node_box_by_id[nid] = (cx, cy, c["w"], c["h"])
                        topic_w = max(topic_w, sl["w"] + 2 * TOPIC_PAD_X)
                        sub_y += sl["h"] + SUB_GAP_Y
                    th = sub_y - SUB_GAP_Y - ty + TOPIC_PAD_BOT
                    tgid = _alloc_id(f"miaomathmap:v3:topic:{did}:{tid}", used_node_ids)
                    topic_group_id[tid] = tgid
                    tn = {"id": tgid, "type": "group", "label": topic_meta[tid]["title"], "x": tx, "y": ty, "width": topic_w, "height": th}
                    discipline_children.extend([tn, *topic_children])
                    node_box_by_id[tgid] = (tx, ty, topic_w, th)
                    disc_w = max(disc_w, topic_w + 2 * DISC_PAD_X)
                    topic_y += th + TOPIC_GAP_Y
                dh = topic_y - TOPIC_GAP_Y - dy + DISC_PAD_BOT
                # A distinct pane with the same mathematical discipline identity.
                dgid = _alloc_id(f"miaomathmap:v3:extension:{did}:{policy.get('baseline_sha256')}", used_node_ids)
                dn = {"id": dgid, "type": "group", "label": disc_meta[did]["title"] + " · 延续",
                      "mathmap_extension_of": parent_id, "x": base_x, "y": dy, "width": disc_w, "height": dh}
                new_groups.extend([dn, *discipline_children])
                node_box_by_id[dgid] = (base_x, dy, disc_w, dh)
                base_y += dh + DISC_GAP_Y
            nodes.extend(new_groups)
            nodes.extend(new_cards)
            added_nodes += len(new_groups) + len(new_cards)
    else:
        # Incremental update: 100% preserve existing nodes/groups/positions, place ONLY newly added KPs safely!
        missing_kps = [kp_rel for kp_rel in sorted_all_kps if kp_rel not in existing_kp_node_id]
        if missing_kps:
            max_right = max((float(n.get("x", 0)) + float(n.get("width", 0)) for n in nodes), default=0)
            base_x = int(max_right + DISC_GAP_X)
            cur_y = 0
            for kp_rel in missing_kps:
                rec = kps[kp_rel]
                lbl = kp_labels[kp_rel]
                cw, ch = _card_size_for_label(lbl)
                px, py = _find_free_pos(base_x, cur_y, cw, ch, nodes)
                nid = _alloc_id(f"miaomathmap:kp:{kp_rel}", used_node_ids)
                target_no_ext = f"{output_dir}/{kp_rel[:-3]}"
                knode = {
                    "id": nid,
                    "type": "text",
                    "text": f"[[{target_no_ext}|{lbl}]]",
                    "mathmap_file": f"{output_dir}/{kp_rel}",
                    "color": _semantic_card_color(rec),
                    "x": px,
                    "y": py,
                    "width": cw,
                    "height": ch,
                }
                if rec.get("id"):
                    knode["mathmap_atom_id"] = rec["id"]
                nodes.append(knode)
                existing_kp_node_id[kp_rel] = nid
                kp_node_box[kp_rel] = (px, py, cw, ch)
                node_box_by_id[nid] = (px, py, cw, ch)
                added_nodes += 1
                cur_y = py + ch + DAG_ROW_GAP_Y

    # ---------------- 3-Tier Clean Edge Routing (Zero Cross-Canvas Card Spaghetti!) ----------------
    def _choose_box_sides(u_id: str, v_id: str) -> tuple[str, str]:
        ux, uy, uw, uh = node_box_by_id.get(u_id, (0, 0, CARD_W, CARD_H))
        vx, vy, vw, vh = node_box_by_id.get(v_id, (0, 0, CARD_W, CARD_H))
        # Check non-overlapping directional alignment first (cleanest for group-to-group corridors!)
        if vx >= ux + uw - 12:
            return ("right", "left")
        if ux >= vx + vw - 12:
            return ("left", "right")
        if vy >= uy + uh - 12:
            return ("bottom", "top")
        if uy >= vy + vh - 12:
            return ("top", "bottom")
        ucx, ucy = ux + uw / 2.0, uy + uh / 2.0
        vcx, vcy = vx + vw / 2.0, vy + vh / 2.0
        dx_val, dy_val = vcx - ucx, vcy - ucy
        if abs(dx_val) < min(uw, vw) * 0.55 or abs(dy_val) > abs(dx_val) * 2.0:
            return ("bottom", "top") if dy_val >= 0 else ("top", "bottom")
        return ("right", "left") if dx_val >= 0 else ("left", "right")

    def _emit_edge(
        u_id: str,
        v_id: str,
        *,
        kind: str,
        color: str | None = None,
        label: str = "",
        from_side: str | None = None,
        to_side: str | None = None,
    ) -> bool:
        nonlocal added_edges
        if semantic_only and kind not in {"reviewed_semantic_only", "sub_group_bridge", "topic_group_bridge"}:
            return False
        if not u_id or not v_id or u_id == v_id:
            return False
        if (u_id, v_id) in existing_edge_pairs:
            return False
        if fusion_spec.get("nested_incremental"):
            if u_id in preserved_node_ids and v_id in preserved_node_ids:
                return False
            if (fusion_spec["nested_incremental"].get("semantic_edges_only")
                    and kind in {"sub_rescue", "final_rescue"}):
                raise ValueError("Reviewed semantic edges do not connect the new knowledge layout: " + str([k for k in sorted_all_kps if card_deg[k] == 0]))
        fs, ts = (from_side, to_side) if (from_side and to_side) else _choose_box_sides(u_id, v_id)
        eid = _alloc_id(f"miaomathmap:v3:edge:{kind}:{u_id}:{v_id}", used_edge_ids)
        eobj: dict[str, Any] = {
            "id": eid,
            "fromNode": u_id,
            "fromSide": fs,
            "toNode": v_id,
            "toSide": ts,
        }
        if color:
            eobj["color"] = str(color)
        clean_lbl = label.strip()
        if clean_lbl:
            eobj["label"] = clean_lbl
        edges.append(eobj)
        existing_edge_pairs.add((u_id, v_id))
        added_edges += 1
        return True

    # Track card-level degree across already-existing edges + newly emitted Tier-1 edges
    card_deg: dict[str, int] = defaultdict(int)
    node_id_to_kp = {nid: kp for kp, nid in existing_kp_node_id.items()}
    for e in edges:
        uk = node_id_to_kp.get(str(e.get("fromNode", "")))
        vk = node_id_to_kp.get(str(e.get("toNode", "")))
        if uk:
            card_deg[uk] += 1
        if vk:
            card_deg[vk] += 1

    # Tier 1: Clean, forward-only, transitively-reduced intra-subtopic tree edges (calm gray default, restrained labels!)
    for (u_kp, v_kp), einfo in sorted(edge_records.items(), key=lambda kv: (-kv[1]["prio"], kv[0][0], kv[0][1])):
        if kp_placement[u_kp] != kp_placement[v_kp]:
            continue
        if (u_kp, v_kp) not in kept_intra_edges:
            continue
        u_id = existing_kp_node_id.get(u_kp)
        v_id = existing_kp_node_id.get(v_kp)
        if not u_id or not v_id:
            continue
        raw_lbl = einfo.get("label", "").strip()
        col_gap = kp_col_in_sub.get(v_kp, 0) - kp_col_in_sub.get(u_kp, 0)
        # Keep label ONLY when concise, non-generic, and sitting in a clean adjacent horizontal gap (or mined edge!)
        keep_lbl = ""
        if raw_lbl and raw_lbl not in GENERIC_EDGE_LABELS and len(raw_lbl) <= 5:
            if einfo["kind"] == "mined" or (einfo.get("color") == "2" and col_gap == 1):
                keep_lbl = raw_lbl
        ecolor = einfo.get("color") if einfo.get("color") in ("2", "4", "5", "6") else None
        if _emit_edge(u_id, v_id, kind="intra_tree", color=ecolor, label=keep_lbl):
            card_deg[u_kp] += 1
            card_deg[v_kp] += 1

    # Ensure zero isolated KPs inside multi-KP subtopics (in case a subtopic had disconnected components)
    for kp_rel in sorted_all_kps:
        if card_deg[kp_rel] > 0:
            continue
        did, tid, st = kp_placement[kp_rel]
        sibs = [k for k in subtopic_buckets[(did, tid, st)] if k != kp_rel]
        if sibs:
            anchor = sibs[0]
            if _emit_edge(existing_kp_node_id.get(anchor, ""), existing_kp_node_id.get(kp_rel, ""), kind="sub_rescue", color=None, label=""):
                card_deg[anchor] += 1
                card_deg[kp_rel] += 1

    # Tier 2 & Tier 3: Cross-subtopic & cross-topic logic edges
    # - Solo 1-KP subtopics/topics keep ONE deterministic card edge so isolated_kps == 0 ALWAYS holds (strictly idempotent!)
    # - Multi-KP subtopics/topics roll up into clean Group-to-Group border bridges riding through open dark corridors!
    sub_bridge_candidates: dict[tuple[tuple[str, str, str], tuple[str, str, str]], tuple[int, str]] = {}
    topic_bridge_candidates: dict[tuple[str, str], tuple[int, str, str]] = {}
    solo_kps = {kp_rel for kp_rel in sorted_all_kps if len(subtopic_buckets[kp_placement[kp_rel]]) <= 1}
    solo_connected: set[str] = set()

    for (u_kp, v_kp), einfo in sorted(edge_records.items(), key=lambda kv: (-kv[1]["prio"], kv[0][0], kv[0][1])):
        pu, pv = kp_placement[u_kp], kp_placement[v_kp]
        if pu == pv:
            continue
        need_card_rescue = (u_kp in solo_kps and u_kp not in solo_connected) or (v_kp in solo_kps and v_kp not in solo_connected)
        if need_card_rescue:
            u_id = existing_kp_node_id.get(u_kp, "")
            v_id = existing_kp_node_id.get(v_kp, "")
            raw_lbl = einfo.get("label", "").strip()
            keep_lbl = raw_lbl if (raw_lbl and raw_lbl not in GENERIC_EDGE_LABELS and len(raw_lbl) <= 8) else ""
            if _emit_edge(u_id, v_id, kind="solo_bridge", color=einfo.get("color") or "2", label=keep_lbl):
                card_deg[u_kp] += 1
                card_deg[v_kp] += 1
            if u_kp in solo_kps:
                solo_connected.add(u_kp)
            if v_kp in solo_kps:
                solo_connected.add(v_kp)
            continue

        # Same topic, different subtopics -> roll up to Subtopic-Group -> Subtopic-Group
        if pu[:2] == pv[:2]:
            st_list = topic_subtopic_order[pu[:2]]
            iu = st_list.index(pu[2]) if pu[2] in st_list else 0
            iv = st_list.index(pv[2]) if pv[2] in st_list else 0
            if iu < iv:
                raw_lbl = einfo.get("label", "").strip()
                clean_lbl = raw_lbl if (raw_lbl and raw_lbl not in GENERIC_EDGE_LABELS and len(raw_lbl) <= 6) else ""
                prev = sub_bridge_candidates.get((pu, pv))
                if prev is None or einfo["prio"] > prev[0]:
                    sub_bridge_candidates[(pu, pv)] = (einfo["prio"], clean_lbl)
        else:
            # Different topics -> roll up to Topic-Group -> Topic-Group (only if no explicit topic_bridges in spec)
            if not (fusion_spec.get("topic_bridges")):
                tu, tv = pu[1], pv[1]
                raw_lbl = einfo.get("label", "").strip()
                clean_lbl = raw_lbl if (raw_lbl and raw_lbl not in GENERIC_EDGE_LABELS and len(raw_lbl) <= 10) else ""
                same_disc = pu[0] == pv[0]
                col = einfo.get("color") or ("2" if same_disc else "4")
                prev_t = topic_bridge_candidates.get((tu, tv))
                if prev_t is None or einfo["prio"] > prev_t[0]:
                    topic_bridge_candidates[(tu, tv)] = (einfo["prio"], clean_lbl, col)

    def _seg_intersects_box(ax: float, ay: float, bx: float, by: float, box: tuple[int, int, int, int], pad: float = 8.0) -> bool:
        rx1, ry1 = box[0] - pad, box[1] - pad
        rx2, ry2 = box[0] + box[2] + pad, box[1] + box[3] + pad
        # Sample 12 interior points along segment (fast, exact enough for axis-aligned group boxes)
        for i in range(1, 12):
            t = i / 12.0
            px = ax + (bx - ax) * t
            py = ay + (by - ay) * t
            if rx1 <= px <= rx2 and ry1 <= py <= ry2:
                return True
        return False

    # Emit transitively-reduced Subtopic-Group -> Subtopic-Group edges (clean orange flow, never cutting across another subtopic!)
    for did in disc_order:
        for tid in disc_topics_order[did]:
            sub_nodes = {(did, tid, st) for st in topic_subtopic_order[(did, tid)] if (did, tid, st) in sub_group_id}
            raw_sub_edges = [pair for pair in sub_bridge_candidates if pair[0] in sub_nodes and pair[1] in sub_nodes]
            reduced_sub = _transitive_reduce_edges(sub_nodes, raw_sub_edges)
            for pu, pv in sorted(reduced_sub, key=lambda p: (topic_subtopic_order[(did, tid)].index(p[0][2]), topic_subtopic_order[(did, tid)].index(p[1][2]))):
                uid_g, vid_g = sub_group_id[pu], sub_group_id[pv]
                ub = node_box_by_id.get(uid_g)
                vb = node_box_by_id.get(vid_g)
                if ub and vb:
                    ucx, ucy = ub[0] + ub[2] / 2.0, ub[1] + ub[3] / 2.0
                    vcx, vcy = vb[0] + vb[2] / 2.0, vb[1] + vb[3] / 2.0
                    blocked = any(
                        _seg_intersects_box(ucx, ucy, vcx, vcy, node_box_by_id[sub_group_id[pw]])
                        for pw in sub_nodes
                        if pw != pu and pw != pv and sub_group_id[pw] in node_box_by_id
                    )
                    if blocked:
                        continue
                _, lbl = sub_bridge_candidates[(pu, pv)]
                _emit_edge(
                    uid_g,
                    vid_g,
                    kind="sub_group_bridge",
                    color="2",
                    label=lbl,
                )

    # Emit Topic-Group -> Topic-Group macro bridges (either explicit curated `topic_bridges` or rolled-up bridges)
    if fusion_spec.get("topic_bridges"):
        for tb in fusion_spec["topic_bridges"]:
            if not isinstance(tb, dict):
                continue
            tu_id = topic_group_id.get(str(tb.get("from_topic", "")))
            tv_id = topic_group_id.get(str(tb.get("to_topic", "")))
            if not tu_id or not tv_id:
                continue
            _emit_edge(
                tu_id,
                tv_id,
                kind="topic_group_bridge",
                color=str(tb.get("color") or "4"),
                label=str(tb.get("label") or ""),
                from_side=tb.get("fromSide"),
                to_side=tb.get("toSide"),
            )
    else:
        for (tu, tv), (_, lbl, col) in sorted(topic_bridge_candidates.items()):
            tu_id = topic_group_id.get(tu)
            tv_id = topic_group_id.get(tv)
            if tu_id and tv_id:
                _emit_edge(tu_id, tv_id, kind="topic_group_bridge", color=col, label=lbl)

    # Final safety net: if any KP still has card_deg == 0 (e.g. a brand-new 1-KP topic added incrementally), attach it cleanly
    for kp_rel in sorted_all_kps:
        if card_deg[kp_rel] > 0:
            continue
        did, tid, _ = kp_placement[kp_rel]
        pool = (
            [k for k in sorted_all_kps if kp_placement[k][:2] == (did, tid) and k != kp_rel]
            or [k for k in sorted_all_kps if kp_placement[k][0] == did and k != kp_rel]
            or [k for k in sorted_all_kps if k != kp_rel]
        )
        if pool:
            anchor = pool[0]
            if _emit_edge(existing_kp_node_id.get(anchor, ""), existing_kp_node_id.get(kp_rel, ""), kind="final_rescue", color=None, label=""):
                card_deg[anchor] += 1
                card_deg[kp_rel] += 1

    if semantic_only:
        for (source, target), evidence in sorted(edge_records.items()):
            if evidence["kind"] == "reviewed_semantic_only":
                _emit_edge(existing_kp_node_id[source], existing_kp_node_id[target], kind="reviewed_semantic_only",
                           label=evidence["label"], color="5" if evidence["label"] == "先修" else "2")

    out_data: dict[str, Any] = copy.deepcopy(existing_data) if existing_data else {}
    out_data["nodes"] = nodes
    out_data["edges"] = edges
    out_data["mathmap"] = {
        "schema_version": "miaomathmap-fused/v3",
        "style_reference": "ovenmathmap/Mathmap/mathmap.canvas",
        "level": "全局融合总图",
        "owner": "mathmap-linker-agent",
        "strict_lesson_source": not include_canvas_referenced_kps,
        "systems": collected["systems"],
        "discipline_count": len([d for d in disc_order if any(kp_placement[k][0] == d for k in kps)]),
        "kp_count": len(kps),
    }

    changes = _publish(vault, output_dir, master_rel, out_data, apply, backup_dir, sync_index)
    group_count = sum(1 for n in nodes if n.get("type") == "group")
    return {
        **changes,
        "systems": collected["systems"],
        "discipline_count": out_data["mathmap"]["discipline_count"],
        "group_count": group_count,
        "lesson_count": collected["lesson_count"],
        "lesson_kp_count": collected["lesson_kp_count"],
        "canvas_only_kps": collected["canvas_only_kps"],
        "kp_total": len(kps),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "added_nodes": added_nodes,
        "added_edges": added_edges,
        "reference_canvases_mined": mined["source_canvas_count"],
    }


def audit_master_canvas(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    include_canvas_referenced_kps: bool = False,
    require_no_isolated_kps: bool = True,
) -> dict[str, Any]:
    """Independently audit `Mathmap/canvas/miaomathmap.canvas` for strict 知识串联 provenance, connectivity, links & overlaps."""
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    mm = vault / output_dir
    master_rel = master_canvas_rel(vault, output_dir)
    if master_rel == MATH_VIEW_MASTER:
        import lesson_canvas
        try:
            return lesson_canvas.audit(mm, lesson_canvas.collect(mm), json.loads((mm / master_rel).read_bytes()))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            return {"gate_passed": False, "canvas_path": f"{output_dir}/{master_rel}",
                    "issues": [{"code": "invalid_lesson_overview", "detail": str(error)}]}
    require_no_isolated_kps = require_no_isolated_kps and not subject_profile(vault_subject(vault)).get("semantic_edges_only", False)
    master_abs = mm / master_rel
    issues: list[dict[str, Any]] = []

    collected = collect_vault_knowledge_points(
        vault,
        output_dir=output_dir,
        include_canvas_referenced_kps=include_canvas_referenced_kps,
    )
    expected_kps = set(collected["kps"].keys())
    kp_dir_name = _resolve_kp_dir_name(mm)
    all_vault_kp_fns = {p.name for p in (mm / kp_dir_name).glob("*.md")} if (mm / kp_dir_name).is_dir() else set()
    all_vault_kp_stems = {fn[:-3]: fn for fn in all_vault_kp_fns}

    if not master_abs.is_file():
        return {
            "gate_passed": False,
            "canvas_path": f"{output_dir}/{master_rel}",
            "kp_expected": len(expected_kps),
            "kp_covered": 0,
            "coverage_ratio": 0.0,
            "issues": [{"code": "missing_master_canvas", "detail": str(master_abs)}],
        }

    try:
        data = json.loads(master_abs.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "gate_passed": False,
            "canvas_path": f"{output_dir}/{master_rel}",
            "kp_expected": len(expected_kps),
            "kp_covered": 0,
            "coverage_ratio": 0.0,
            "issues": [{"code": "invalid_json", "detail": str(exc)}],
        }

    nodes = data.get("nodes", [])
    edges = data.get("edges", [])

    node_ids: set[str] = set()
    dup_node_ids: list[str] = []
    for n in nodes:
        nid = str(n.get("id", ""))
        if not nid or nid in node_ids:
            dup_node_ids.append(nid)
        else:
            node_ids.add(nid)
    if dup_node_ids:
        issues.append({"code": "duplicate_or_missing_node_ids", "count": len(dup_node_ids)})

    edge_ids: set[str] = set()
    bad_edges = 0
    node_degree: dict[str, int] = defaultdict(int)
    for e in edges:
        eid = str(e.get("id", ""))
        if not eid or eid in edge_ids:
            bad_edges += 1
        else:
            edge_ids.add(eid)
        fn, tn = str(e.get("fromNode", "")), str(e.get("toNode", ""))
        if fn not in node_ids or tn not in node_ids:
            bad_edges += 1
        else:
            node_degree[fn] += 1
            node_degree[tn] += 1
    if bad_edges:
        issues.append({"code": "invalid_or_dangling_edges", "count": bad_edges})

    kp_counts: dict[str, int] = defaultdict(int)
    kp_to_node_id: dict[str, str] = {}
    non_lesson_kps: list[str] = []
    broken_links: list[dict[str, str]] = []
    embed_nodes: list[str] = []

    for n in nodes:
        if n.get("type") == "group":
            continue
        nid = str(n.get("id", ""))
        txt = str(n.get("text", ""))
        if EMBED_RE.search(txt):
            embed_nodes.append(nid)

        combined = f"{txt} {n.get('file', '')} {n.get('mathmap_file', '')}"
        matched_kps = _extract_kps_in_text_ordered(combined, all_vault_kp_fns, all_vault_kp_stems, kp_dir_name=kp_dir_name)
        if matched_kps:
            kp_rel = matched_kps[0]
            kp_counts[kp_rel] += 1
            kp_to_node_id[kp_rel] = nid
            if kp_rel not in expected_kps:
                non_lesson_kps.append(kp_rel)

        for wm in WIKI_LINK_RE.finditer(txt):
            raw_t = wm.group(2).split("|", 1)[0].split("#", 1)[0].strip()
            if not raw_t:
                continue
            cand = unquote(raw_t)
            if cand.startswith(f"{output_dir}/"):
                cand = cand[len(output_dir) + 1 :]
            if not (
                (mm / cand).is_file()
                or (mm / f"{cand}.md").is_file()
                or (mm / f"{cand}.canvas").is_file()
            ):
                broken_links.append({"node_id": nid, "raw": raw_t})

        for mm_link in MD_LINK_RE.finditer(txt):
            raw_href = mm_link.group(3).strip()
            if raw_href.startswith(("http://", "https://", "mailto:", "obsidian://")):
                continue
            path_part = unquote(raw_href.split("#", 1)[0]).strip()
            if not path_part:
                continue
            resolved = (master_abs.parent / path_part).resolve()
            if not resolved.is_file():
                broken_links.append({"node_id": nid, "raw": raw_href})

    missing_kps = sorted(expected_kps - set(kp_counts.keys()))
    dup_kps = sorted(k for k, c in kp_counts.items() if c > 1)
    isolated_kps = sorted(k for k, nid in kp_to_node_id.items() if node_degree[nid] == 0)

    if missing_kps:
        issues.append({"code": "missing_knowledge_points", "count": len(missing_kps), "samples": missing_kps[:20]})
    if non_lesson_kps:
        issues.append({"code": "non_lesson_kp_forbidden", "count": len(non_lesson_kps), "samples": sorted(set(non_lesson_kps))[:20]})
    if dup_kps:
        issues.append({"code": "duplicate_knowledge_points", "count": len(dup_kps), "samples": dup_kps[:20]})
    if broken_links:
        issues.append({"code": "broken_links", "count": len(broken_links), "samples": broken_links[:20]})
    if embed_nodes:
        issues.append({"code": "forbidden_embeds_on_master_canvas", "count": len(embed_nodes), "node_ids": embed_nodes[:20]})
    if require_no_isolated_kps and len(expected_kps) > 1 and isolated_kps:
        issues.append({"code": "isolated_knowledge_points", "count": len(isolated_kps), "samples": isolated_kps[:20]})

    non_group = [n for n in nodes if n.get("type") != "group"]
    overlaps: list[tuple[str, str]] = []
    for i in range(len(non_group)):
        for j in range(i + 1, len(non_group)):
            if _boxes_overlap(non_group[i], non_group[j], pad=0):
                overlaps.append((str(non_group[i].get("id", "")), str(non_group[j].get("id", ""))))
                if len(overlaps) >= 20:
                    break
        if len(overlaps) >= 20:
            break
    if overlaps:
        issues.append({"code": "node_overlaps", "count": len(overlaps), "pairs": overlaps[:10]})

    covered = len(expected_kps & set(kp_counts.keys()))
    ratio = round(covered / len(expected_kps), 6) if expected_kps else 1.0
    connected_kps = len(kp_to_node_id) - len(isolated_kps)
    return {
        "gate_passed": len(issues) == 0,
        "canvas_path": f"{output_dir}/{master_rel}",
        "systems": collected["systems"],
        "kp_expected": len(expected_kps),
        "kp_covered": covered,
        "coverage_ratio": ratio,
        "connected_kps": connected_kps,
        "isolated_kps": len(isolated_kps),
        "group_count": sum(1 for n in nodes if n.get("type") == "group"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--fusion-spec", type=Path, default=None, help="Optional discipline/relation JSON spec")
    parser.add_argument("--include-canvas-only-kps", action="store_true", help="Also include canvas-only KPs not in 知识串联/ (disabled by default)")
    parser.add_argument("--apply", action="store_true", help="Write changes atomically with backup")
    parser.add_argument("--dry-run", action="store_true", help="Read-only preview (default when --apply is omitted)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild miaomathmap.canvas layout from scratch")
    parser.add_argument("--audit-only", action="store_true", help="Only run independent quality gate audit")
    parser.add_argument("--allow-isolated-kps", action="store_true", help="Disable zero-isolated-KP audit check")
    parser.add_argument("--no-sync-index", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)

    if args.audit_only:
        res = audit_master_canvas(
            args.vault,
            output_dir=args.output,
            include_canvas_referenced_kps=args.include_canvas_only_kps,
            require_no_isolated_kps=not args.allow_isolated_kps,
        )
        exit_code = 0 if res.get("gate_passed") else 1
    else:
        res = fuse_master_canvas(
            args.vault,
            output_dir=args.output,
            fusion_spec_path=args.fusion_spec,
            include_canvas_referenced_kps=args.include_canvas_only_kps,
            apply=args.apply and not args.dry_run,
            rebuild=args.rebuild,
            backup_dir=args.backup,
            sync_index=not args.no_sync_index,
        )
        exit_code = 0

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
