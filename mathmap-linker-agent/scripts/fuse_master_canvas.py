#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build, incrementally fuse, and audit Mathmap/canvas/miaomathmap.canvas.

Fuses ALL knowledge points from `Mathmap/知识串联/` (across all imported textbooks/systems)
into a single cross-source global knowledge graph canvas at `Mathmap/canvas/miaomathmap.canvas`,
referencing all existing single-source L1-L4 Canvases under `Mathmap/canvas/` for verified
intra-book pedagogical edges and concise short labels, while breaking single-book boundaries
into cross-source mathematical subject domains with curated cross-chapter/cross-book dependencies.

Design guarantees:
- 100% coverage of all knowledge points referenced in `Mathmap/知识串联/` (plus optional
  single-source canvas-referenced foundational KPs such as `知识点-量词的概念与作用.md`).
- Pure lightweight link cards (`[[Mathmap/知识点/知识点-xxx|短名]]`), zero `![[...]]` embeds.
- Zero duplicate KP nodes, zero broken links, zero dangling edge endpoints, zero node overlaps.
- Preserves existing manual node IDs, positions, sizes, colors, labels, and manual edges on
  incremental runs; repeat `--dry-run` produces zero changes (strictly idempotent).
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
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

WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\n]+?)\]\]")
MD_LINK_RE = re.compile(r"(!?)\[((?:\\.|[^\[\]\\\n])*)\]\(([^)\n]+)\)")
EMBED_RE = re.compile(r"!\[\[|!\[[^\]]*\]\(")
YAML_FIELD_RE = re.compile(r"^([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$")

SINGLE_SOURCE_LAYERS = ("一层", "二层", "三层", "四层", "五层", "六层")

# Default layout geometry for clean Obsidian Canvas browsing of 300-600+ lightweight nodes
CARD_W = 264
CARD_H = 58
SUBTOPIC_H = 48
DOMAIN_HEADER_H = 128
COL_GAP_X = 66
ROW_GAP_Y = 26
DOMAIN_GAP_X = 200
MAX_ROWS_PER_COL = 16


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
    step_y: int = 84,
    pad: int = 10,
) -> tuple[int, int]:
    x, y = desired_x, desired_y
    for _ in range(120):
        cand = {"type": "text", "x": x, "y": y, "width": width, "height": height}
        if not any(_boxes_overlap(cand, n, pad=pad) for n in existing):
            return x, y
        y += step_y
    return x, y


def _extract_kps_in_text_ordered(
    text: str,
    kp_filenames: set[str],
    kp_stem_to_filename: dict[str, str],
) -> list[str]:
    """Return ordered unique `知识点/<filename>` paths referenced in decoded text (handles parens/brackets safely)."""
    decoded = unquote(text)
    found_positions: list[tuple[int, str]] = []
    seen: set[str] = set()

    # Exact substring scan over known filenames/stems inside `知识点/...` to handle `(ωx+φ)` / `[0,2π]` safely
    for m in re.finditer(r"知识点/", decoded):
        start = m.end()
        tail = decoded[start : start + 200]
        matched_fn: str | None = None
        # Check longest matching known filename or stem at this offset
        for cand_len in range(min(len(tail), 160), 0, -1):
            piece = tail[:cand_len]
            if piece in kp_filenames:
                matched_fn = piece
                break
            if piece in kp_stem_to_filename:
                # Ensure boundary char after stem (end, `|`, `#`, `]`, `)`, `.md`)
                nxt = tail[cand_len : cand_len + 1]
                if nxt in ("", "|", "#", "]", ")", "\n", " ", '"', "'"):
                    matched_fn = kp_stem_to_filename[piece]
                    break
        if matched_fn:
            rel = f"知识点/{matched_fn}"
            if rel not in seen:
                seen.add(rel)
                found_positions.append((m.start(), rel))

    found_positions.sort(key=lambda item: item[0])
    return [rel for _, rel in found_positions]


def collect_vault_knowledge_points(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    include_canvas_referenced_kps: bool = True,
) -> dict[str, Any]:
    """Collect all knowledge points from `Mathmap/知识串联/` (and optional single-source canvases)."""
    mm = vault.expanduser().resolve() / output_dir
    kp_dir = mm / "知识点"
    kc_dir = mm / "知识串联"

    kp_filenames = {p.name for p in kp_dir.glob("*.md")} if kp_dir.is_dir() else set()
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}

    kp_records: dict[str, dict[str, Any]] = {}
    systems_found: set[str] = set()
    lesson_count = 0

    if kc_dir.is_dir():
        lessons = sorted(kc_dir.rglob("*.md"), key=lambda p: _nat_sort_key(p.relative_to(kc_dir).as_posix()))
        for lpath in lessons:
            lesson_count += 1
            rel_kc = lpath.relative_to(kc_dir)
            parts = rel_kc.parts
            system = parts[0] if len(parts) >= 1 else "未分类体系"
            chapter = parts[1] if len(parts) >= 3 else (parts[1] if len(parts) == 2 else "未分章")
            section = parts[2] if len(parts) >= 4 else lpath.stem
            systems_found.add(system)

            raw = lpath.read_text(encoding="utf-8", errors="ignore")
            ordered_kps = _extract_kps_in_text_ordered(raw, kp_filenames, kp_stem_to_filename)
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

    # Optionally include foundational KPs referenced on single-source canvases (e.g. L3 embedded premise KP)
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
                    for kp_rel in _extract_kps_in_text_ordered(combined, kp_filenames, kp_stem_to_filename):
                        if kp_rel not in kp_records:
                            title, kid = _read_yaml_title_and_id(mm / kp_rel)
                            # Try to match a chapter from sibling KPs on the same canvas
                            chapter_hint = section_hint
                            for sib_node in data.get("nodes", []):
                                sib_c = str(sib_node.get("text", "")) + " " + str(sib_node.get("file", ""))
                                for sib_kp in _extract_kps_in_text_ordered(sib_c, kp_filenames, kp_stem_to_filename):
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
    canvas_dir = mm / "canvas"
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}

    short_labels: dict[str, str] = {}
    # (u_kp, v_kp) -> (priority, label)  (higher priority wins: L3 labeled > L4 labeled > L2 labeled > unlabeled)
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
                kps = _extract_kps_in_text_ordered(f"{txt} {fref} {mref}", kp_filenames, kp_stem_to_filename)
                if not kps:
                    continue
                kp_rel = kps[0]
                node_to_kp[nid] = kp_rel

                # Extract concise short display alias from L2 chapter canvases
                if layer == "二层" and txt:
                    for wm in WIKI_LINK_RE.finditer(txt):
                        if wm.group(1):
                            continue
                        inner = wm.group(2)
                        if "|" in inner:
                            tpart, alias = inner.split("|", 1)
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


def _match_domain_for_kp(kp_rec: dict[str, Any], domains_spec: list[dict[str, Any]]) -> dict[str, Any] | None:
    kp_rel = kp_rec["kp_rel"]
    title = kp_rec["title"]
    chapter = kp_rec["primary_chapter"]
    section = kp_rec["primary_section"]
    system = kp_rec["primary_system"]
    haystack_ch = f"{system} {chapter} {section}"

    for dom in domains_spec:
        if kp_rel in (dom.get("explicit_kps") or []) or title in (dom.get("explicit_kps") or []):
            return dom
    for dom in domains_spec:
        for pat in dom.get("section_keywords") or []:
            if pat in section:
                return dom
    for dom in domains_spec:
        for pat in dom.get("chapter_keywords") or []:
            if pat in haystack_ch:
                return dom
    return None


def _default_domains_from_kps(kps: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Fallback domain builder when no explicit fusion_spec is provided."""
    chapters: dict[str, list[str]] = defaultdict(list)
    for rec in kps.values():
        key = f"{rec['primary_system']} · {rec['primary_chapter']}"
        chapters[key].append(rec["kp_rel"])
    out: list[dict[str, Any]] = []
    for idx, ch_key in enumerate(sorted(chapters, key=_nat_sort_key)):
        out.append(
            {
                "id": f"auto-domain-{idx + 1}",
                "title": ch_key,
                "subtitle": "自动按章节归集（可在 .mathmap-linker/miaomathmap-fusion-spec.json 定制跨源主题域）",
                "chapter_keywords": [ch_key.split(" · ", 1)[-1]],
            }
        )
    return out


def _compact_label(kp_rec: dict[str, Any], short_labels: dict[str, str]) -> str:
    kp_rel = kp_rec["kp_rel"]
    if kp_rel in short_labels:
        return short_labels[kp_rel]
    title = kp_rec["title"]
    if title.startswith("知识点-"):
        title = title[len("知识点-") :]
    return title


def _sync_index_master_entry(mm: Path) -> tuple[str, str] | None:
    idx_path = mm / CANVAS_INDEX_REL
    existing = idx_path.read_text(encoding="utf-8") if idx_path.is_file() else "# Canvas 知识图谱索引\n"
    begin = "<!-- linker-canvas:miaomathmap:begin -->"
    end = "<!-- linker-canvas:miaomathmap:end -->"
    block = (
        f"{begin}\n"
        f"## 全库融合知识图谱总图\n\n"
        f"- [Mathmap 全局知识点融合总图（miaomathmap）](miaomathmap.canvas)\n"
        f"{end}"
    )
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


def fuse_master_canvas(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    fusion_spec_path: Path | None = None,
    include_canvas_referenced_kps: bool = True,
    apply: bool = False,
    rebuild: bool = False,
    backup_dir: Path | None = None,
    sync_index: bool = True,
) -> dict[str, Any]:
    """Build or incrementally update `<vault>/Mathmap/canvas/miaomathmap.canvas`."""
    vault = vault.expanduser().resolve()
    mm = vault / output_dir
    master_abs = mm / GLOBAL_MASTER_CANVAS_REL

    collected = collect_vault_knowledge_points(
        vault,
        output_dir=output_dir,
        include_canvas_referenced_kps=include_canvas_referenced_kps,
    )
    kps: dict[str, dict[str, Any]] = collected["kps"]
    kp_filenames = {Path(rel).name for rel in kps}
    mined = mine_reference_canvases(vault, kp_filenames, output_dir=output_dir)

    # Load fusion spec if available
    spec_path = fusion_spec_path or (mm / FUSION_SPEC_REL)
    fusion_spec: dict[str, Any] = {}
    if spec_path.is_file():
        fusion_spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))

    domains_spec: list[dict[str, Any]] = list(fusion_spec.get("domains") or [])
    if not domains_spec:
        domains_spec = _default_domains_from_kps(kps)

    # Assign every KP to a domain (100% coverage guaranteed with automatic fallback domain)
    domain_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    domain_meta: dict[str, dict[str, Any]] = {d["id"]: d for d in domains_spec}
    domain_order: list[str] = [d["id"] for d in domains_spec]

    for kp_rel in sorted(kps):
        rec = kps[kp_rel]
        dom = _match_domain_for_kp(rec, domains_spec)
        if dom is None:
            fb_id = f"auto-{identifier(rec['primary_system'], rec['primary_chapter'])[:8]}"
            if fb_id not in domain_meta:
                domain_meta[fb_id] = {
                    "id": fb_id,
                    "title": f"{rec['primary_system']} · {rec['primary_chapter']}",
                    "subtitle": "自动归集的新增教材章节",
                }
                domain_order.append(fb_id)
            domain_buckets[fb_id].append(rec)
        else:
            domain_buckets[dom["id"]].append(rec)

    # Keep only non-empty domains
    active_domains = [did for did in domain_order if domain_buckets.get(did)]

    # Load existing master canvas for manual-layout preservation (unless --rebuild)
    existing_data: dict[str, Any] | None = None
    if master_abs.is_file() and not rebuild:
        existing_data = json.loads(master_abs.read_text(encoding="utf-8"))

    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}
    nodes: list[dict[str, Any]] = copy.deepcopy(existing_data.get("nodes", [])) if existing_data else []
    edges: list[dict[str, Any]] = copy.deepcopy(existing_data.get("edges", [])) if existing_data else []
    used_node_ids: set[str] = {str(n.get("id", "")) for n in nodes}
    used_edge_ids: set[str] = {str(e.get("id", "")) for e in edges}

    existing_kp_node_id: dict[str, str] = {}
    for n in nodes:
        nid = str(n.get("id", ""))
        combined = str(n.get("text", "")) + " " + str(n.get("file", "")) + " " + str(n.get("mathmap_file", ""))
        matched = _extract_kps_in_text_ordered(combined, kp_filenames, kp_stem_to_filename)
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

    # Build top banner on fresh build / rebuild (preserved untouched on incremental updates)
    banner_title_id = identifier("miaomathmap:banner:title")
    if banner_title_id not in used_node_ids and not existing_data:
        l1_links = " · ".join(
            f"[{sname}]({quote(Path(crel).relative_to('canvas').as_posix(), safe='/.-_')})"
            for sname, crel in sorted(mined["l1_canvases"].items())
        )
        banner_text = (
            f"# MiaoMathmap · 全库知识图谱融合总图\n"
            f"覆盖 **{len(collected['systems'])}** 套教材体系 · **{len(active_domains)}** 大学科主题域 · "
            f"**{len(kps)}** 个独立知识点（全量整合自 `知识串联/` 并参考 {mined['source_canvas_count']} 张单源 Canvas）"
        )
        if l1_links:
            banner_text += f"\n单源全书入口：{l1_links}"
        nodes.append(
            {
                "id": banner_title_id,
                "type": "text",
                "text": banner_text,
                "x": 0,
                "y": -290,
                "width": 1060,
                "height": 175,
            }
        )
        used_node_ids.add(banner_title_id)
        added_nodes += 1

        legend_id = identifier("miaomathmap:banner:legend")
        nodes.append(
            {
                "id": legend_id,
                "type": "text",
                "text": (
                    "**图谱阅读指南**\n"
                    "- 自左向右按数学学科逻辑划分为 7 大跨教材主题域（打破单册边界）\n"
                    "- 灰色有向边：参考单源 L2–L4 Canvas 提取的域内知识点推导与教学关系\n"
                    "- 绿色带标签边：经审定的跨章 / 跨册核心先修与方法依赖\n"
                    "- 卡片采用轻量纯链接（无嵌套重点），点击即可直达 `Mathmap/知识点/` 正文"
                ),
                "x": 1120,
                "y": -290,
                "width": 700,
                "height": 175,
            }
        )
        used_node_ids.add(legend_id)
        added_nodes += 1

    # Lay out each domain horizontally left-to-right; within each domain, group by subtopic (section)
    cursor_x = 0
    if existing_data and nodes:
        # Place any newly added domain to the right of existing content
        max_right = max(float(n.get("x", 0)) + float(n.get("width", 0)) for n in nodes)
        cursor_x = int(max_right + DOMAIN_GAP_X)

    kp_node_pos: dict[str, tuple[int, int]] = {
        kp_rel: (
            int(next(n["x"] for n in nodes if n["id"] == nid)),
            int(next(n["y"] for n in nodes if n["id"] == nid)),
        )
        for kp_rel, nid in existing_kp_node_id.items()
    }

    for dom_idx, did in enumerate(active_domains):
        dmeta = domain_meta[did]
        dom_kps = domain_buckets[did]
        # Order KPs cleanly by (section natural order, first occurrence order, title)
        def _kp_sort_key(r: dict[str, Any]) -> tuple[Any, ...]:
            occ = r["occurrences"][0] if r["occurrences"] else {}
            return (
                _nat_sort_key(str(occ.get("chapter", ""))),
                _nat_sort_key(str(occ.get("section", ""))),
                _nat_sort_key(str(occ.get("lesson_rel", ""))),
                int(occ.get("order", 0)),
                r["title"],
            )

        dom_kps.sort(key=_kp_sort_key)

        # Group into subtopics by section name (preserving natural order)
        subtopic_order: list[str] = []
        subtopics: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in dom_kps:
            sec = r["primary_section"]
            if sec not in subtopics:
                subtopic_order.append(sec)
            subtopics[sec].append(r)

        # Pack subtopics into neat vertical columns (each column holds <= MAX_ROWS_PER_COL cards)
        columns: list[list[tuple[str, Any]]] = []
        cur_col: list[tuple[str, Any]] = []
        cur_rows = 0
        for sec in subtopic_order:
            items = subtopics[sec]
            block_cost = 1 + len(items)
            if cur_col and cur_rows + block_cost > MAX_ROWS_PER_COL:
                columns.append(cur_col)
                cur_col = []
                cur_rows = 0
            cur_col.append(("subtopic", sec))
            cur_rows += 1
            for r in items:
                if cur_rows >= MAX_ROWS_PER_COL + 2:
                    columns.append(cur_col)
                    cur_col = [("subtopic", f"{sec}（续）")]
                    cur_rows = 1
                cur_col.append(("kp", r))
                cur_rows += 1
        if cur_col:
            columns.append(cur_col)

        num_cols = max(1, len(columns))
        dom_width = num_cols * CARD_W + (num_cols - 1) * COL_GAP_X

        # Only create domain header if this domain is not yet present on the canvas
        dom_header_id = identifier("miaomathmap:domain", did)
        dom_has_any_new = any(r["kp_rel"] not in existing_kp_node_id for r in dom_kps)
        if dom_header_id not in used_node_ids and dom_has_any_new:
            # Find related L2 chapter canvases for quick portal links
            ch_keywords = dmeta.get("chapter_keywords") or []
            l2_links: list[str] = []
            for l2 in mined["l2_canvases"]:
                if any(kw in l2["chapter_name"] or kw in f"{l2['system']} {l2['chapter_name']}" for kw in ch_keywords):
                    rel_href = quote(Path(l2["canvas_rel"]).relative_to("canvas").as_posix(), safe="/.-_")
                    l2_links.append(f"[{l2['chapter_name']}]({rel_href})")
            sub_line = str(dmeta.get("subtitle") or "").strip()
            hdr_lines = [f"## {dom_idx + 1}. {dmeta['title']}（{len(dom_kps)}）"]
            if sub_line:
                hdr_lines.append(sub_line)
            if l2_links:
                hdr_lines.append("参考章图：" + " · ".join(l2_links))
            hx, hy = _find_free_pos(cursor_x, 0, max(dom_width, CARD_W), DOMAIN_HEADER_H, nodes)
            hnode: dict[str, Any] = {
                "id": dom_header_id,
                "type": "text",
                "text": "\n".join(hdr_lines),
                "x": hx,
                "y": hy,
                "width": max(dom_width, CARD_W),
                "height": DOMAIN_HEADER_H,
            }
            if dmeta.get("color"):
                hnode["color"] = str(dmeta["color"])
            nodes.append(hnode)
            used_node_ids.add(dom_header_id)
            added_nodes += 1

        # Lay out subtopic headers & KP cards
        for c_idx, col_entries in enumerate(columns):
            col_x = cursor_x + c_idx * (CARD_W + COL_GAP_X)
            cur_y = DOMAIN_HEADER_H + 36
            for kind, payload in col_entries:
                if kind == "subtopic":
                    if existing_data and not dom_has_any_new:
                        cur_y += SUBTOPIC_H + ROW_GAP_Y
                        continue
                    sub_id = identifier("miaomathmap:subtopic", did, str(c_idx), str(payload))
                    if sub_id not in used_node_ids:
                        sx, sy = _find_free_pos(col_x, cur_y, CARD_W, SUBTOPIC_H, nodes)
                        nodes.append(
                            {
                                "id": sub_id,
                                "type": "text",
                                "text": f"### {payload}",
                                "x": sx,
                                "y": sy,
                                "width": CARD_W,
                                "height": SUBTOPIC_H,
                            }
                        )
                        used_node_ids.add(sub_id)
                        added_nodes += 1
                        cur_y = sy + SUBTOPIC_H + ROW_GAP_Y
                    else:
                        cur_y += SUBTOPIC_H + ROW_GAP_Y
                else:
                    rec = payload
                    kp_rel = rec["kp_rel"]
                    if kp_rel in existing_kp_node_id:
                        continue
                    nid = _alloc_id(f"miaomathmap:kp:{kp_rel}", used_node_ids)
                    px, py = _find_free_pos(col_x, cur_y, CARD_W, CARD_H, nodes)
                    short = _compact_label(rec, mined["short_labels"])
                    target_no_ext = f"{output_dir}/{kp_rel[:-3]}"
                    knode: dict[str, Any] = {
                        "id": nid,
                        "type": "text",
                        "text": f"[[{target_no_ext}|{short}]]",
                        "mathmap_file": f"{output_dir}/{kp_rel}",
                        "x": px,
                        "y": py,
                        "width": CARD_W,
                        "height": CARD_H,
                    }
                    if rec.get("id"):
                        knode["mathmap_atom_id"] = rec["id"]
                    nodes.append(knode)
                    existing_kp_node_id[kp_rel] = nid
                    kp_node_pos[kp_rel] = (px, py)
                    added_nodes += 1
                    cur_y = py + CARD_H + ROW_GAP_Y

        if dom_has_any_new or not existing_data:
            cursor_x += max(dom_width, CARD_W) + DOMAIN_GAP_X

    def _choose_sides(u_kp: str, v_kp: str) -> tuple[str, str]:
        ux, uy = kp_node_pos.get(u_kp, (0, 0))
        vx, vy = kp_node_pos.get(v_kp, (0, 0))
        if abs(vx - ux) < CARD_W // 2:
            return ("bottom", "top") if vy >= uy else ("top", "bottom")
        return ("right", "left") if vx >= ux else ("left", "right")

    # 1. Add verified intra-domain KP->KP edges mined from single-source Canvases
    # Pre-populate out_deg from existing edges so capping is strictly idempotent across runs
    out_deg: dict[str, int] = defaultdict(int)
    for ex_e in edges:
        out_deg[str(ex_e.get("fromNode", ""))] += 1
    for e in sorted(mined["kp_edges"], key=lambda x: (-x["priority"], x["from_kp"], x["to_kp"])):
        u_kp, v_kp = e["from_kp"], e["to_kp"]
        u_id, v_id = existing_kp_node_id.get(u_kp), existing_kp_node_id.get(v_kp)
        if not u_id or not v_id or u_id == v_id:
            continue
        if (u_id, v_id) in existing_edge_pairs or (v_id, u_id) in existing_edge_pairs:
            continue
        if out_deg[u_id] >= 3 and not e["label"]:
            continue
        fs, ts = _choose_sides(u_kp, v_kp)
        eid = _alloc_id(f"miaomathmap:mined:{u_id}:{v_id}", used_edge_ids)
        eobj: dict[str, Any] = {
            "id": eid,
            "fromNode": u_id,
            "fromSide": fs,
            "toNode": v_id,
            "toSide": ts,
        }
        if e["label"]:
            eobj["label"] = e["label"]
        edges.append(eobj)
        existing_edge_pairs.add((u_id, v_id))
        out_deg[u_id] += 1
        added_edges += 1

    # 2. Add curated cross-domain / cross-book dependency edges from fusion_spec (green color "4")
    title_to_kp = {rec["title"]: kp_rel for kp_rel, rec in kps.items()}
    name_to_kp = {Path(kp_rel).name: kp_rel for kp_rel in kps}
    for ce in fusion_spec.get("cross_domain_edges") or []:
        if not isinstance(ce, dict):
            continue
        raw_u = str(ce.get("from_kp", "")).strip()
        raw_v = str(ce.get("to_kp", "")).strip()
        u_kp = raw_u if raw_u in kps else (name_to_kp.get(raw_u) or title_to_kp.get(raw_u))
        v_kp = raw_v if raw_v in kps else (name_to_kp.get(raw_v) or title_to_kp.get(raw_v))
        if not u_kp or not v_kp or u_kp == v_kp:
            continue
        u_id, v_id = existing_kp_node_id.get(u_kp), existing_kp_node_id.get(v_kp)
        if not u_id or not v_id or (u_id, v_id) in existing_edge_pairs:
            continue
        fs, ts = _choose_sides(u_kp, v_kp)
        eid = _alloc_id(f"miaomathmap:cross:{u_id}:{v_id}", used_edge_ids)
        eobj = {
            "id": eid,
            "fromNode": u_id,
            "fromSide": fs,
            "toNode": v_id,
            "toSide": ts,
            "color": str(ce.get("color") or "4"),
        }
        if ce.get("label"):
            eobj["label"] = str(ce["label"]).strip()
        edges.append(eobj)
        existing_edge_pairs.add((u_id, v_id))
        added_edges += 1

    out_data: dict[str, Any] = copy.deepcopy(existing_data) if existing_data else {}
    out_data["nodes"] = nodes
    out_data["edges"] = edges
    out_data["mathmap"] = {
        "schema_version": "miaomathmap-fused/v1",
        "level": "全局融合总图",
        "owner": "mathmap-linker-agent",
        "systems": collected["systems"],
        "domain_count": len(active_domains),
        "kp_count": len(kps),
    }

    validate_canvas(out_data, vault)
    new_bytes = (json.dumps(out_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    old_bytes = master_abs.read_bytes() if master_abs.is_file() else b""
    canvas_changed = new_bytes != old_bytes

    idx_change = _sync_index_master_entry(mm) if sync_index else None
    any_change = canvas_changed or (idx_change is not None)

    if apply and any_change:
        bdir = (backup_dir or (mm / ".mathmap-linker/backups" / f"fuse-master-{_run_id()}")).expanduser().resolve()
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

            # Sync hash in import-registry.json if tracked
            ireg_path = mm / ".mathmap-linker/import-registry.json"
            if ireg_path.is_file():
                ireg = json.loads(ireg_path.read_text(encoding="utf-8"))
                ifiles = ireg.setdefault("files", {})
                m_vrel = f"{output_dir}/{GLOBAL_MASTER_CANVAS_REL}"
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
        "canvas_path": f"{output_dir}/{GLOBAL_MASTER_CANVAS_REL}",
        "canvas_changed": canvas_changed,
        "index_changed": idx_change is not None,
        "systems": collected["systems"],
        "domain_count": len(active_domains),
        "lesson_count": collected["lesson_count"],
        "lesson_kp_count": collected["lesson_kp_count"],
        "canvas_only_kps": collected["canvas_only_kps"],
        "kp_total": len(kps),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "added_nodes": added_nodes,
        "added_edges": added_edges,
        "reference_canvases_mined": mined["source_canvas_count"],
        "mined_kp_edges_available": len(mined["kp_edges"]),
    }


def audit_master_canvas(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    include_canvas_referenced_kps: bool = True,
) -> dict[str, Any]:
    """Independently audit `Mathmap/canvas/miaomathmap.canvas` for coverage, links, overlaps, and purity."""
    vault = vault.expanduser().resolve()
    mm = vault / output_dir
    master_abs = mm / GLOBAL_MASTER_CANVAS_REL
    issues: list[dict[str, Any]] = []

    collected = collect_vault_knowledge_points(
        vault,
        output_dir=output_dir,
        include_canvas_referenced_kps=include_canvas_referenced_kps,
    )
    expected_kps = set(collected["kps"].keys())
    kp_filenames = {Path(rel).name for rel in expected_kps}
    kp_stem_to_filename = {fn[:-3]: fn for fn in kp_filenames}

    if not master_abs.is_file():
        return {
            "gate_passed": False,
            "canvas_path": f"{output_dir}/{GLOBAL_MASTER_CANVAS_REL}",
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
            "canvas_path": f"{output_dir}/{GLOBAL_MASTER_CANVAS_REL}",
            "kp_expected": len(expected_kps),
            "kp_covered": 0,
            "coverage_ratio": 0.0,
            "issues": [{"code": "invalid_json", "detail": str(exc)}],
        }

    nodes = data.get("nodes", [])
    edges = data.get("edges", [])

    # 1. Unique IDs & valid endpoints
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
    for e in edges:
        eid = str(e.get("id", ""))
        if not eid or eid in edge_ids:
            bad_edges += 1
        else:
            edge_ids.add(eid)
        if str(e.get("fromNode", "")) not in node_ids or str(e.get("toNode", "")) not in node_ids:
            bad_edges += 1
    if bad_edges:
        issues.append({"code": "invalid_or_dangling_edges", "count": bad_edges})

    # 2. Coverage, duplicate KP cards, broken links, forbidden embeds
    kp_counts: dict[str, int] = defaultdict(int)
    broken_links: list[dict[str, str]] = []
    embed_nodes: list[str] = []

    for n in nodes:
        nid = str(n.get("id", ""))
        txt = str(n.get("text", ""))
        if EMBED_RE.search(txt):
            embed_nodes.append(nid)

        combined = f"{txt} {n.get('file', '')} {n.get('mathmap_file', '')}"
        matched_kps = _extract_kps_in_text_ordered(combined, kp_filenames, kp_stem_to_filename)
        if matched_kps:
            kp_counts[matched_kps[0]] += 1

        # Verify wikilink targets exist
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

        # Verify relative markdown links exist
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
    if missing_kps:
        issues.append({"code": "missing_knowledge_points", "count": len(missing_kps), "samples": missing_kps[:20]})
    if dup_kps:
        issues.append({"code": "duplicate_knowledge_points", "count": len(dup_kps), "samples": dup_kps[:20]})
    if broken_links:
        issues.append({"code": "broken_links", "count": len(broken_links), "samples": broken_links[:20]})
    if embed_nodes:
        issues.append({"code": "forbidden_embeds_on_master_canvas", "count": len(embed_nodes), "node_ids": embed_nodes[:20]})

    # 3. Bounding-box overlap check across all non-group nodes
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
    return {
        "gate_passed": len(issues) == 0,
        "canvas_path": f"{output_dir}/{GLOBAL_MASTER_CANVAS_REL}",
        "systems": collected["systems"],
        "kp_expected": len(expected_kps),
        "kp_covered": covered,
        "coverage_ratio": ratio,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "issues": issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--fusion-spec", type=Path, default=None, help="Optional cross-source domain/relation JSON spec")
    parser.add_argument("--exclude-canvas-only-kps", action="store_true", help="Only include KPs directly linked in 知识串联/")
    parser.add_argument("--apply", action="store_true", help="Write changes atomically with backup")
    parser.add_argument("--dry-run", action="store_true", help="Read-only preview (default when --apply is omitted)")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild miaomathmap.canvas layout from scratch")
    parser.add_argument("--audit-only", action="store_true", help="Only run independent quality gate audit")
    parser.add_argument("--no-sync-index", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)

    include_canvas_kps = not args.exclude_canvas_only_kps
    if args.audit_only:
        res = audit_master_canvas(
            args.vault,
            output_dir=args.output,
            include_canvas_referenced_kps=include_canvas_kps,
        )
        exit_code = 0 if res.get("gate_passed") else 1
    else:
        res = fuse_master_canvas(
            args.vault,
            output_dir=args.output,
            fusion_spec_path=args.fusion_spec,
            include_canvas_referenced_kps=include_canvas_kps,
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
