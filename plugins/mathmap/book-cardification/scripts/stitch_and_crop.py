#!/usr/bin/env python3
"""Cross-page block stitching and high-res figure cropping into Mathmap SHA-256 pools."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from PIL import Image

from common import (
    clamp_bbox,
    read_json,
    resolve_container_info,
    sha256_bytes,
)

from semantic_windows import load_window_pages

FIG_PLACEHOLDER_RE = re.compile(r"\{\{FIG:(\d+)\}\}")
FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
DISPLAY_MATH_BLOCK_RE = re.compile(r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$")
DISPLAY_MATH_DELIM_RE = re.compile(r"(?<!\\)\$\$")
SINGLE_DOLLAR_RE = re.compile(r"(?<!\\)\$")


def _count_unclosed_math(text: str) -> tuple[int, int]:
    """Return `(display_delim_count, single_dollar_count)` outside fenced code blocks."""
    stripped = FENCED_CODE_RE.sub("", text)
    dd_count = len(DISPLAY_MATH_DELIM_RE.findall(stripped))
    no_dd = DISPLAY_MATH_BLOCK_RE.sub("", stripped)
    no_dd = DISPLAY_MATH_DELIM_RE.sub("", no_dd)
    single_count = len(SINGLE_DOLLAR_RE.findall(no_dd))
    return dd_count, single_count


def _join_stitched_markdown(parent_md: str, child_md: str) -> str:
    """Join cross-page markdown while auto-healing KaTeX `$` / `$$` split across page breaks."""
    parent = parent_md.rstrip()
    child = child_md.lstrip()
    if not parent:
        return child
    if not child:
        return parent

    p_dd, p_single = _count_unclosed_math(parent)
    c_dd, c_single = _count_unclosed_math(child)

    # Case 1: Display math block `$$ ... $$` split across page boundary
    if p_dd % 2 == 1 and c_dd % 2 == 1:
        return parent + "\n" + child

    # Case 2: Parent ended with an unclosed inline `$`
    if p_single % 2 == 1:
        # Case 2a: Child starts with display math `$$...`
        if child.startswith("$$"):
            if parent.endswith("$") and not parent.endswith("$$") and not parent.endswith(r"\$"):
                return parent[:-1].rstrip() + "\n\n" + child
            return parent + "$\n\n" + child

        # Case 2b: Child starts with single `$` (model re-opened inline math on next page)
        if child.startswith("$") and not child.startswith("$$"):
            if c_single % 2 == 0:
                # Stripping the redundant opening `$` yields a single balanced inline formula
                return parent + " " + child[1:].lstrip()
            return parent + " " + child

        # Case 2c: Child continues inline math directly and closes the odd `$`
        if c_single % 2 == 1:
            return parent + " " + child

        # Fallback: close parent's dangling inline `$` rather than leaving multiline breakage
        if parent.endswith("$") and not parent.endswith("$$") and not parent.endswith(r"\$"):
            return parent[:-1].rstrip() + "\n\n" + child
        return parent + "$\n\n" + child

    return parent + "\n\n" + child


def load_all_raw_blocks(work_dir: Path) -> list[dict[str, Any]]:
    """Load all visual blocks from _cardification/windows/window-*-blocks.json in book order."""
    pages_by_num = load_window_pages(work_dir)

    ordered: list[dict[str, Any]] = []
    for pnum in sorted(pages_by_num.keys()):
        page = pages_by_num[pnum]
        if page.get("page_role") in {"blank"}:
            continue
        blocks = sorted(page.get("blocks", []), key=lambda b: (int(b.get("reading_order", 0)), str(b.get("block_id", ""))))
        for idx, blk in enumerate(blocks, start=1):
            btype = str(blk.get("block_type", "")).strip()
            if not btype or btype == "ignore":
                continue
            item = dict(blk)
            item["page_number"] = pnum
            item["block_id"] = str(item.get("block_id") or f"p{pnum:04d}-b{idx:02d}")
            item["bbox"] = clamp_bbox(item.get("bbox", [0, 0, 1000, 1000]))
            ordered.append(item)
    return ordered


def _shift_fig_placeholders(markdown: str, offset: int) -> str:
    if offset <= 0:
        return markdown
    return FIG_PLACEHOLDER_RE.sub(lambda m: f"{{{{FIG:{int(m.group(1)) + offset}}}}}", markdown)


def stitch_cross_page_blocks(raw_blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Merge blocks marked `continues_from_prev_page` into their parent logical block.

    Returns `(stitched_blocks, alias_map)` where `alias_map` maps any merged child
    `block_id` to its surviving parent `block_id`.
    """
    stitched: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    alias_map: dict[str, str] = {}

    for blk in raw_blocks:
        btype = blk["block_type"]
        bid = blk["block_id"]
        pnum = int(blk["page_number"])
        parent: dict[str, Any] | None = None

        if blk.get("continues_from_prev_page"):
            target_id = blk.get("continues_from_block_id")
            if target_id:
                resolved = alias_map.get(target_id, target_id)
                parent = by_id.get(resolved)
            if parent is None:
                # Fallback: find most recent open block on previous page of same block_type
                for cand in reversed(stitched):
                    if cand["block_type"] == btype and cand["pages"][-1] == pnum - 1 and cand.get("_open_tail"):
                        parent = cand
                        break
            if parent is None:
                # Second fallback: most recent block of same type on previous page
                for cand in reversed(stitched):
                    if cand["block_type"] == btype and cand["pages"][-1] == pnum - 1:
                        parent = cand
                        break

        if parent is not None:
            alias_map[bid] = parent["block_id"]
            parent["source_block_ids"].extend(blk.get("mineru_ids", [bid]))
            if pnum not in parent["pages"]:
                parent["pages"].append(pnum)
            parent["bboxes"].append({"page": pnum, "bbox": blk["bbox"]})

            existing_figs = parent.get("figures", [])
            offset = max((int(f.get("fig_index", 0)) for f in existing_figs), default=0)
            child_md = _shift_fig_placeholders(str(blk.get("markdown", "")).strip(), offset)
            if child_md:
                if parent["markdown"]:
                    parent["markdown"] = _join_stitched_markdown(parent["markdown"], child_md)
                else:
                    parent["markdown"] = child_md

            for fig in blk.get("figures", []) or []:
                fcopy = dict(fig)
                fcopy["fig_index"] = int(fcopy.get("fig_index", 1)) + offset
                fcopy["page_number"] = pnum
                fcopy["bbox"] = clamp_bbox(fcopy.get("bbox", [0, 0, 100, 100]))
                existing_figs.append(fcopy)
            parent["figures"] = existing_figs

            # Merge optional derived items
            for list_field in ("derived_concepts", "derived_formulas", "related_block_ids", "motivates_block_ids", "applied_knowledge_ids", "tags"):
                extra = blk.get(list_field) or []
                if extra:
                    parent.setdefault(list_field, []).extend(extra)

            if not parent.get("focus_summary") and blk.get("focus_summary"):
                parent["focus_summary"] = blk["focus_summary"]
            parent["_open_tail"] = bool(blk.get("continued_on_next_page"))
            continue

        # New logical block
        figs: list[dict[str, Any]] = []
        for idx, fig in enumerate(blk.get("figures", []) or [], start=1):
            fcopy = dict(fig)
            fcopy["fig_index"] = int(fcopy.get("fig_index", idx))
            fcopy["page_number"] = pnum
            fcopy["bbox"] = clamp_bbox(fcopy.get("bbox", [0, 0, 100, 100]))
            figs.append(fcopy)

        entry = dict(blk)
        entry["source_block_ids"] = blk.get("mineru_ids", [bid]).copy()
        entry["pages"] = [pnum]
        entry["bboxes"] = [{"page": pnum, "bbox": blk["bbox"]}]
        entry["markdown"] = str(blk.get("markdown", "")).strip()
        entry["figures"] = figs
        entry["_open_tail"] = bool(blk.get("continued_on_next_page"))
        stitched.append(entry)
        by_id[bid] = entry
        alias_map[bid] = bid

    # Remap cross-references using alias_map
    for entry in stitched:
        entry.pop("_open_tail", None)
        if entry.get("pair_with_block_id"):
            entry["pair_with_block_id"] = alias_map.get(entry["pair_with_block_id"], entry["pair_with_block_id"])
        for ref_field in ("related_block_ids", "motivates_block_ids", "applied_knowledge_ids"):
            if entry.get(ref_field):
                seen: set[str] = set()
                remapped: list[str] = []
                for rid in entry[ref_field]:
                    target = alias_map.get(rid, rid)
                    if target not in seen:
                        seen.add(target)
                        remapped.append(target)
                entry[ref_field] = remapped

    return stitched, alias_map


def crop_figures_for_blocks(
    stitched_blocks: list[dict[str, Any]],
    book_dir: Path,
    *,
    padding_norm: int = 6,
) -> list[dict[str, Any]]:
    """Crop high-res figures from raw-pages PNGs into Mathmap SHA-256 pools and bind links."""
    work_dir = book_dir / "_cardification"
    index = read_json(work_dir / "pages-index.json")
    raw_by_page = {int(p["page_number"]): Path(p["raw_image"]) for p in index["pages"]}

    image_cache: dict[int, Image.Image] = {}
    cropped_assets: list[dict[str, Any]] = []

    def get_page_image(pnum: int) -> Image.Image:
        if pnum not in image_cache:
            path = raw_by_page.get(pnum)
            if not path or not path.exists():
                raise FileNotFoundError(f"Raw page image missing for page {pnum}: {path}")
            image_cache[pnum] = Image.open(path).convert("RGB")
        return image_cache[pnum]

    try:
        for blk in stitched_blocks:
            btype = blk["block_type"]
            if btype in {"heading", "ignore"}:
                continue
            figs = blk.get("figures") or []
            if not figs:
                continue

            cinfo = resolve_container_info(blk)
            pool_root = book_dir / cinfo["attachment_root"]
            rel_prefix = cinfo["attachment_rel_prefix"]
            rendered_by_idx: dict[int, str] = {}

            for fig in figs:
                fidx = int(fig["fig_index"])
                pnum = int(fig["page_number"])
                y1, x1, y2, x2 = clamp_bbox(fig["bbox"])
                y1 = max(0, y1 - padding_norm)
                x1 = max(0, x1 - padding_norm)
                y2 = min(1000, y2 + padding_norm)
                x2 = min(1000, x2 + padding_norm)

                img = get_page_image(pnum)
                w, h = img.size
                px1 = max(0, int(round(x1 * w / 1000.0)))
                py1 = max(0, int(round(y1 * h / 1000.0)))
                px2 = min(w, max(px1 + 1, int(round(x2 * w / 1000.0))))
                py2 = min(h, max(py1 + 1, int(round(y2 * h / 1000.0))))

                cropped = img.crop((px1, py1, px2, py2))
                buf = io.BytesIO()
                cropped.save(buf, format="PNG", optimize=True)
                raw_bytes = buf.getvalue()
                digest = sha256_bytes(raw_bytes)
                bucket = digest[:2]
                dest = pool_root / bucket / f"{digest}.png"
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    dest.write_bytes(raw_bytes)

                caption = str(fig.get("caption") or "").strip()
                alt = caption.replace("[", "（").replace("]", "）")
                rel_link = f"{rel_prefix}/{bucket}/{digest}.png"
                md_img = f"![{alt}]({rel_link})"
                rendered_by_idx[fidx] = md_img
                fig["sha256"] = digest
                fig["saved_path"] = str(dest.relative_to(book_dir))
                cropped_assets.append(
                    {
                        "block_id": blk["block_id"],
                        "page": pnum,
                        "fig_index": fidx,
                        "sha256": digest,
                        "path": str(dest.relative_to(book_dir)),
                    }
                )

            used_indices: set[int] = set()

            def _replace(match: re.Match[str]) -> str:
                idx = int(match.group(1))
                if idx in rendered_by_idx:
                    used_indices.add(idx)
                    return rendered_by_idx[idx]
                return match.group(0)

            md = FIG_PLACEHOLDER_RE.sub(_replace, blk.get("markdown", ""))
            # Append any figures whose placeholder was omitted by VLM
            for fidx in sorted(rendered_by_idx.keys()):
                if fidx not in used_indices:
                    md = (md.rstrip() + "\n\n" + rendered_by_idx[fidx]).strip()
            blk["markdown"] = md
    finally:
        for im in image_cache.values():
            im.close()

    return cropped_assets
