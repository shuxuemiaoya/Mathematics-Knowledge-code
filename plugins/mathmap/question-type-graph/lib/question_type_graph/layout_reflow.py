"""BBox column-aware layout reflow for MinerU provenance content-list blocks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

NOISE_BLOCK_TYPES = {"header", "footer", "page_number", "aside_text"}
FULL_WIDTH_TEXT_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:第[一二三四五六七八九十\d]+章\b|\d+\.\d+(?:\.\d+)?\s*[:|：]?\s+\S|必备知识解读|图解课标要点|关键能力构建|方法帮|高考帮|练习帮|教材帮)"
)


def _rewrite_image_paths(text: str, image_prefix: str) -> str:
    if not image_prefix:
        return text
    prefix = image_prefix.rstrip("/")
    text = re.sub(
        r'(<img\b[^>]*?\bsrc=["\'])(images/)',
        rf"\1{prefix}/",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"(!\[[^\]]*\]\()(images/)",
        rf"\1{prefix}/",
        text,
    )
    return text


def render_provenance_block(block: dict[str, Any], image_prefix: str = "") -> str:
    """Render a single MinerU content_list block into clean Markdown."""
    btype = str(block.get("type", "text"))
    prefix = image_prefix.rstrip("/")
    if btype == "image":
        raw_path = str(block.get("img_path") or "").strip()
        if not raw_path:
            return ""
        if prefix and raw_path.startswith("images/"):
            rel_path = f"{prefix}/{raw_path[len('images/'):]}"
        else:
            rel_path = raw_path
        caps = [str(c).strip() for c in (block.get("image_caption") or []) if str(c).strip()]
        foots = [str(f).strip() for f in (block.get("image_footnote") or []) if str(f).strip()]
        lines = [f"![]({rel_path})"]
        if caps:
            lines.append("  \n".join(caps))
        if foots:
            lines.append("  \n".join(foots))
        return "\n".join(lines)
    if btype == "table":
        body = _rewrite_image_paths(str(block.get("table_body") or "").strip(), prefix)
        caps = [str(c).strip() for c in (block.get("table_caption") or []) if str(c).strip()]
        foots = [str(f).strip() for f in (block.get("table_footnote") or []) if str(f).strip()]
        parts = []
        if caps:
            parts.append(" ".join(caps))
        if body:
            parts.append(body)
        if foots:
            parts.append(" ".join(foots))
        return "\n".join(parts)
    if btype == "equation":
        return str(block.get("text") or "").strip()

    txt = str(block.get("text") or "").strip()
    if not txt:
        return ""
    level = block.get("text_level")
    if isinstance(level, int) and level >= 1 and not txt.lstrip().startswith("#"):
        hashes = "#" * min(max(level, 1), 4)
        return f"{hashes} {txt}"
    return txt


def _block_text_preview(block: dict[str, Any]) -> str:
    return str(
        block.get("text")
        or block.get("table_body")
        or " ".join(str(x) for x in (block.get("image_caption") or []))
    ).strip()


def _is_mindmap_header_zone(blocks: list[dict[str, Any]]) -> tuple[int, int] | None:
    """Detect section-opener '图解课标要点' -> '必备知识解读' y-span (top or mid-page)."""
    tu_jie_y0: int | None = None
    banner_y1: int | None = None
    mindmap_y1 = 0
    for b in blocks:
        bbox = b.get("bbox") or [0, 0, 0, 0]
        y0, y1 = int(bbox[1]), int(bbox[3])
        txt = _block_text_preview(b)
        if "图解课标要点" in txt and tu_jie_y0 is None:
            tu_jie_y0 = max(0, y0 - 70)
    if tu_jie_y0 is None:
        return None
    for b in blocks:
        bbox = b.get("bbox") or [0, 0, 0, 0]
        x0, y0, x1, y1 = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
        if y0 < tu_jie_y0 or y0 > tu_jie_y0 + 560:
            continue
        txt = _block_text_preview(b)
        if "必备知识解读" in txt or ("教材帮" in txt and y0 > tu_jie_y0 + 40):
            banner_y1 = y1 + 8
            break
        if b.get("type") == "image" and (x1 - x0) >= 380:
            mindmap_y1 = max(mindmap_y1, y1)
    if banner_y1 is not None:
        return (tu_jie_y0, banner_y1)
    if mindmap_y1 > 0:
        return (tu_jie_y0, mindmap_y1 + 25)
    return (tu_jie_y0, tu_jie_y0 + 360)


def detect_column_split(blocks: list[dict[str, Any]], *, min_x: int = 440, max_x: int = 720) -> int | None:
    """Find clean vertical gutter x in [min_x, max_x] separating left and right columns."""
    narrow = []
    for b in blocks:
        bbox = b.get("bbox") or [0, 0, 0, 0]
        x0, _, x1, _ = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
        if x1 - x0 <= 680:
            narrow.append((x0, x1, b))
    if len(narrow) < 3:
        return None

    best_score: tuple[int, int, int] | None = None  # (-crossings, balance_bonus, gap_width)
    best_g: int | None = None
    # Collect contiguous intervals where crossings are minimal
    scores = []
    for g in range(min_x, max_x + 1, 2):
        left_cnt = sum(1 for x0, x1, _ in narrow if x1 <= g + 12)
        right_cnt = sum(1 for x0, x1, _ in narrow if x0 >= g - 12)
        crossings = sum(1 for x0, x1, _ in narrow if x0 < g - 12 and x1 > g + 12)
        if left_cnt >= 2 and right_cnt >= 1:
            scores.append((g, crossings, left_cnt, right_cnt))
    if not scores:
        return None

    min_cross = min(item[1] for item in scores)
    if min_cross > 1:
        return None
    best_candidates = [item for item in scores if item[1] == min_cross]
    # Prefer the midpoint of the widest contiguous zero/min-crossing band near typical gutters
    best_g = best_candidates[len(best_candidates) // 2][0]

    left_blocks = [b for x0, x1, b in narrow if x1 <= best_g + 12]
    right_blocks = [b for x0, x1, b in narrow if x0 >= best_g - 12]
    # Verify genuine right column (center_x separated)
    if not left_blocks or not right_blocks:
        return None
    max_left_x1 = max(int((b.get("bbox") or [0, 0, 0, 0])[2]) for b in left_blocks)
    min_right_x0 = min(int((b.get("bbox") or [0, 0, 0, 0])[0]) for b in right_blocks)
    if min_right_x0 + 18 < max_left_x1:
        return None
    return best_g


def _merge_continuation_annotations(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort blocks top-to-bottom while snapping same-row items left-to-right."""
    # Two blocks whose vertical spans overlap substantially belong on the same visual row.
    ordered = sorted(
        blocks,
        key=lambda b: (int((b.get("bbox") or [0, 0, 0, 0])[1]), int((b.get("bbox") or [0, 0, 0, 0])[0])),
    )
    rows: list[list[dict[str, Any]]] = []
    for blk in ordered:
        y0, y1 = int((blk.get("bbox") or [0, 0, 0, 0])[1]), int((blk.get("bbox") or [0, 0, 0, 0])[3])
        if rows:
            prev_y0 = min(int((x.get("bbox") or [0, 0, 0, 0])[1]) for x in rows[-1])
            prev_y1 = max(int((x.get("bbox") or [0, 0, 0, 0])[3]) for x in rows[-1])
            overlap = min(y1, prev_y1) - max(y0, prev_y0)
            min_h = max(1, min(y1 - y0, prev_y1 - prev_y0))
            if abs(y0 - prev_y0) <= 12 or overlap / min_h >= 0.55:
                rows[-1].append(blk)
                continue
        rows.append([blk])
    flattened: list[dict[str, Any]] = []
    for row in rows:
        row.sort(key=lambda b: (int((b.get("bbox") or [0, 0, 0, 0])[0]), int((b.get("bbox") or [0, 0, 0, 0])[1])))
        flattened.extend(row)
    return flattened


def _is_decorative_badge(block: dict[str, Any]) -> bool:
    if block.get("type") != "image" or block.get("image_caption"):
        return False
    x0, y0, x1, y1 = [int(v) for v in (block.get("bbox") or [0, 0, 0, 0])]
    return (x1 - x0) <= 75 and (y1 - y0) <= 60


def _merge_paired_headings(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine side-by-side badge label + title on the same row (e.g. '知识点' + '向量的实际背景与概念')."""
    merged: list[dict[str, Any]] = []
    i = 0
    while i < len(blocks):
        cur = dict(blocks[i])
        if i + 1 < len(blocks):
            nxt = blocks[i + 1]
            c_txt = str(cur.get("text") or "").strip()
            n_txt = str(nxt.get("text") or "").strip()
            c_bb = cur.get("bbox") or [0, 0, 0, 0]
            n_bb = nxt.get("bbox") or [0, 0, 0, 0]
            same_row = abs(int(c_bb[1]) - int(n_bb[1])) <= 18
            is_badge = c_txt in {"知识点", "辨析比较", "特别提醒", "教材深挖", "解题通法", "易错警示"}
            if cur.get("type") == "text" and nxt.get("type") == "text" and same_row and is_badge and n_txt and not n_txt.startswith(("1 ", "2 ", "3 ", "4 ")):
                cur["text"] = f"{c_txt} {n_txt}"
                cur["text_level"] = cur.get("text_level") or nxt.get("text_level") or 2
                cur["bbox"] = [min(c_bb[0], n_bb[0]), min(c_bb[1], n_bb[1]), max(c_bb[2], n_bb[2]), max(c_bb[3], n_bb[3])]
                merged.append(cur)
                i += 2
                continue
        merged.append(cur)
        i += 1
    return merged


def reflow_page_blocks(
    page_blocks: list[dict[str, Any]],
    *,
    drop_noise: bool = True,
) -> dict[str, Any]:
    """Reflow a single page's MinerU content-list blocks into column-coherent reading order."""
    filtered: list[dict[str, Any]] = []
    for b in page_blocks:
        if not isinstance(b, dict):
            continue
        if drop_noise and str(b.get("type", "")) in NOISE_BLOCK_TYPES:
            continue
        bbox = b.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        filtered.append(dict(b))

    if not filtered:
        return {"header_blocks": [], "left_blocks": [], "right_blocks": [], "ordered_blocks": [], "split_x": None}

    header_span = _is_mindmap_header_zone(filtered)
    header_blocks: list[dict[str, Any]] = []
    body_blocks: list[dict[str, Any]] = []

    for b in filtered:
        bbox = [int(v) for v in b["bbox"]]
        if header_span is not None and header_span[0] <= bbox[1] and bbox[3] <= header_span[1]:
            item = {**b, "_column": "full"}
            header_blocks.append(item)
        else:
            body_blocks.append(b)

    header_blocks = _merge_paired_headings(_merge_continuation_annotations(header_blocks))

    # Split body_blocks vertically into bands at mid-page zone dividers (e.g. 关键能力构建 / 方法帮 / 高考帮 / 练习帮)
    # because workbook pages often transition from 65/35 asymmetrical above to 50/50 symmetrical below.
    dividers = sorted(
        [
            b
            for b in body_blocks
            if re.match(
                r"^\s*(?:#{1,4}\s*)?(?:关键能力构建|必备知识解读|图解课标要点|方法帮|高考帮|练习帮)\b",
                _block_text_preview(b),
            )
            or (
                int((b.get("bbox") or [0, 0, 0, 0])[0]) < 280
                and int((b.get("bbox") or [0, 0, 0, 0])[2]) > 750
                and int((b.get("bbox") or [0, 0, 0, 0])[2]) - int((b.get("bbox") or [0, 0, 0, 0])[0]) > 620
                and FULL_WIDTH_TEXT_RE.match(_block_text_preview(b))
            )
        ],
        key=lambda b: int((b.get("bbox") or [0, 0, 0, 0])[1]),
    )

    divider_ids = {id(d) for d in dividers}
    band_ranges: list[tuple[int, int, dict[str, Any] | None]] = []
    prev_y = -1
    for div in dividers:
        db = [int(v) for v in (div.get("bbox") or [0, 0, 0, 0])]
        band_ranges.append((prev_y, db[1] - 1, None))
        band_ranges.append((db[1], db[3], div))
        prev_y = db[3] + 1
    band_ranges.append((prev_y, 10**9, None))

    all_left: list[dict[str, Any]] = []
    all_right: list[dict[str, Any]] = []
    all_spanning: list[dict[str, Any]] = []
    ordered: list[dict[str, Any]] = [*header_blocks]
    first_split_x: int | None = None

    for y_lo, y_hi, div_blk in band_ranges:
        if div_blk is not None:
            item = {**div_blk, "_column": "full"}
            all_spanning.append(item)
            ordered.append(item)
            continue
        band = [
            b
            for b in body_blocks
            if id(b) not in divider_ids
            and not _is_decorative_badge(b)
            and y_lo <= int((b.get("bbox") or [0, 0, 0, 0])[1]) <= y_hi
        ]
        if not band:
            continue
        band_split = detect_column_split(band)
        if band_split is None:
            ordered_band = [{**b, "_column": "single"} for b in _merge_paired_headings(_merge_continuation_annotations(band))]
            all_left.extend(ordered_band)
            ordered.extend(ordered_band)
            continue
        if first_split_x is None:
            first_split_x = band_split
        b_left: list[dict[str, Any]] = []
        b_right: list[dict[str, Any]] = []
        b_span: list[dict[str, Any]] = []
        for b in band:
            bbox = [int(v) for v in b["bbox"]]
            x0, _, x1, _ = bbox
            txt = _block_text_preview(b)
            if (x0 < 280 and x1 > 750) or (x1 - x0 > 620 and FULL_WIDTH_TEXT_RE.match(txt)):
                b_span.append({**b, "_column": "full"})
            elif (x0 + x1) / 2.0 < band_split:
                b_left.append({**b, "_column": "left"})
            else:
                b_right.append({**b, "_column": "right"})
        b_left = _merge_paired_headings(_merge_continuation_annotations(b_left))
        b_right = _merge_paired_headings(_merge_continuation_annotations(b_right))
        b_span = _merge_paired_headings(_merge_continuation_annotations(b_span))
        all_spanning.extend(b_span)
        all_left.extend(b_left)
        all_right.extend(b_right)
        ordered.extend([*b_span, *b_left, *b_right])

    return {
        "header_blocks": header_blocks,
        "spanning_blocks": all_spanning,
        "left_blocks": all_left,
        "right_blocks": all_right,
        "ordered_blocks": ordered,
        "split_x": first_split_x,
    }


def select_flat_provenance_file(jsons: list[Path]) -> Path:
    """Pick the flat-block provenance JSON by content, not by sort order.

    A part directory can hold two JSON variants (MinerU raw middle format and
    the normalized flat-block format). Sorting by filename makes the choice
    depend on which file the converter wrote first; detect the flat schema
    (list of dicts carrying ``page_idx`` + ``bbox``) instead.
    """
    import json as _json

    for candidate in jsons:
        try:
            data = _json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(data, list)
            and data
            and isinstance(data[0], dict)
            and "page_idx" in data[0]
            and "bbox" in data[0]
            and "type" in data[0]
        ):
            return candidate
    return jsons[0]


def reflow_provenance_file(
    provenance_json: Path,
    *,
    image_prefix: str = "",
    drop_noise: bool = True,
) -> dict[str, Any]:
    """Reflow an entire MinerU part provenance JSON file into ordered markdown + block records."""
    raw = json.loads(provenance_json.read_text(encoding="utf-8-sig"))
    by_page: dict[int, list[dict[str, Any]]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        pidx = int(item.get("page_idx", 0))
        by_page.setdefault(pidx, []).append(item)

    pages_out: list[dict[str, Any]] = []
    md_chunks: list[str] = []
    for pidx in sorted(by_page):
        res = reflow_page_blocks(by_page[pidx], drop_noise=drop_noise)
        rendered_blocks: list[dict[str, Any]] = []
        for blk in res["ordered_blocks"]:
            md = render_provenance_block(blk, image_prefix=image_prefix)
            if md:
                md_chunks.append(md)
                rendered_blocks.append({
                    "page_idx": pidx,
                    "column": blk.get("_column", "single"),
                    "bbox": blk.get("bbox"),
                    "type": blk.get("type"),
                    "markdown": md,
                })
        pages_out.append({
            "page_idx": pidx,
            "split_x": res["split_x"],
            "left_count": len(res["left_blocks"]),
            "right_count": len(res["right_blocks"]),
            "blocks": rendered_blocks,
        })

    return {
        "markdown": "\n\n".join(md_chunks).strip() + ("\n" if md_chunks else ""),
        "pages": pages_out,
    }


def build_section_column_streams(
    pages: list[dict[str, Any]],
    *,
    start_page_idx: int,
    end_page_idx: int,
) -> dict[str, Any]:
    """Stitch continuous Left (knowledge) and Right (questions/worked-examples) streams across pages."""
    header_md: list[str] = []
    left_md: list[str] = []
    right_md: list[str] = []
    page_refs: list[dict[str, Any]] = []
    for p in pages:
        pidx = int(p.get("page_idx", -1))
        if pidx < start_page_idx or pidx > end_page_idx:
            continue
        p_left = []
        p_right = []
        for blk in p.get("blocks", []):
            col = blk.get("column", "single")
            md = str(blk.get("markdown") or "").strip()
            if not md:
                continue
            if col == "full":
                header_md.append(md)
                if re.search(r"(?:关键能力构建|方法帮|高考帮|练习帮|必备知识解读)", md):
                    left_md.append(md)
                    p_left.append({"bbox": blk.get("bbox"), "markdown": md})
            elif col == "right":
                right_md.append(md)
                p_right.append({"bbox": blk.get("bbox"), "markdown": md})
            else:
                left_md.append(md)
                p_left.append({"bbox": blk.get("bbox"), "markdown": md})
        page_refs.append({"page_idx": pidx, "left": p_left, "right": p_right})

    return {
        "header_markdown": "\n\n".join(header_md).strip(),
        "left_markdown": "\n\n".join(left_md).strip(),
        "right_markdown": "\n\n".join(right_md).strip(),
        "pages": page_refs,
    }
