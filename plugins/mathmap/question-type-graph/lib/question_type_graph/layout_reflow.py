"""BBox column-aware layout reflow for MinerU provenance content-list blocks."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

NOISE_BLOCK_TYPES = {"header", "footer", "page_number", "aside_text"}
FULL_WIDTH_TEXT_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:第[一二三四五六七八九十\d]+章\b|\d+\.\d+(?:\.\d+)?\s*[:|：]?\s+\S|必备知识解读|必备知识\s*清单|图解课标要点|知识图谱|关键能力构建|关键能力\s*拓展|微专题集锦|方法帮|高考帮|练习帮|教材帮)"
)
SYMMETRIC_SKYLINE_BANNER_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:"
    r"(?:关键能力\s*拓展|必备知识\s*清单|知识图谱|微专题集锦|关键能力构建|必备知识解读|图解课标要点|方法帮|高考帮|练习帮|教材帮)"
    r"|(?:[1-9]\d?\s+(?!\d)(?![.．、)）])[^\s])"
    r"|(?:微专题|专题|拓展|题型|考向|考点|清单)\s*[一二三四五六七八九十\d]"
    r")"
)
SYMMETRIC_SUBITEM_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:"
    r"\d+[.．、)）]|[（(]\d+[)）]|[①②③④⑤⑥⑦⑧⑨⑩]|"
    r"例\s*\d|变式|训练|答案|解析|解答|证明|证法|解法|"
    r"温馨提示|归纳总结|规律方法|规律总结|易错|点拨|指点迷津|"
    r"方法\s*[一二三\d]|方法技巧|解题技法|解题通法|"
    r"深度剖析|知识辨析|易混辨析|轻巧记忆|知识拓展|知识补充|名师点睛|名师点拨|名师点评|"
    r"辨析比较|特别提醒|教材深挖|知识点|【|注[:：]|说明[:：]|思考"
    r")"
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


def _is_short_banner_heading(block: dict[str, Any]) -> bool:
    bbox = block.get("bbox") or [0, 0, 0, 0]
    x0, y0, _, y1 = int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])
    if x0 >= 175 or (y1 - y0) > 48:
        return False
    txt = _block_text_preview(block).replace("\n", " ").strip()
    if not txt or SYMMETRIC_SUBITEM_RE.match(txt):
        return False
    return bool(SYMMETRIC_SKYLINE_BANNER_RE.match(txt) or block.get("text_level") in (1, 2))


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

    def _score_gutter(items: list[tuple[int, int, dict[str, Any]]]) -> tuple[int | None, int]:
        scores = []
        for g in range(min_x, max_x + 1, 2):
            left_cnt = sum(1 for x0, x1, _ in items if x1 <= g + 12)
            right_cnt = sum(1 for x0, x1, _ in items if x0 >= g - 12)
            crossings = sum(1 for x0, x1, _ in items if x0 < g - 12 and x1 > g + 12)
            if left_cnt >= 2 and right_cnt >= 1:
                scores.append((g, crossings, left_cnt, right_cnt))
        if not scores:
            return None, 999
        min_cross = min(item[1] for item in scores)
        best_candidates = [item for item in scores if item[1] == min_cross]
        return best_candidates[len(best_candidates) // 2][0], min_cross

    best_g, min_cross = _score_gutter(narrow)
    working = narrow
    if best_g is None or min_cross > 1:
        # Retry excluding short horizontal banner headings that legally extend past the midpoint
        # on symmetric 50/50 pages (e.g. long numbered green topic bars).
        filtered_narrow = [(x0, x1, b) for x0, x1, b in narrow if not _is_short_banner_heading(b)]
        if len(filtered_narrow) >= 3 and len(filtered_narrow) < len(narrow):
            retry_g, retry_cross = _score_gutter(filtered_narrow)
            if retry_g is not None and retry_cross <= 1 and 460 <= retry_g <= 545:
                best_g, min_cross = retry_g, retry_cross
                working = filtered_narrow
    if best_g is None or min_cross > 1:
        return None

    left_blocks = [b for x0, x1, b in working if x1 <= best_g + 12]
    right_blocks = [b for x0, x1, b in working if x0 >= best_g - 12]
    # Verify genuine right column (center_x separated)
    if not left_blocks or not right_blocks:
        return None
    max_left_x1 = max(int((b.get("bbox") or [0, 0, 0, 0])[2]) for b in left_blocks)
    min_right_x0 = min(int((b.get("bbox") or [0, 0, 0, 0])[0]) for b in right_blocks)
    if min_right_x0 + 18 < max_left_x1:
        return None
    return best_g


def _is_symmetric_two_column(band: list[dict[str, Any]], band_split: int) -> bool:
    """Distinguish symmetric ~50/50 two-column bands from asymmetric 65/35 or 70/30 sidebar layouts."""
    if not (460 <= band_split <= 545):
        return False
    right_blocks = [
        b
        for b in band
        if not (int(b["bbox"][0]) < 280 and int(b["bbox"][2]) > 750)
        and (int(b["bbox"][0]) + int(b["bbox"][2])) / 2.0 >= band_split
    ]
    if not right_blocks:
        return False
    min_rx0 = min(int(b["bbox"][0]) for b in right_blocks)
    max_rw = max(int(b["bbox"][2]) - int(b["bbox"][0]) for b in right_blocks)
    return min_rx0 <= 585 and max_rw >= 260


def _find_skyline_banners(
    band: list[dict[str, Any]],
    band_split: int,
) -> list[tuple[dict[str, Any], int, int]]:
    """Detect full-width graphic horizontal banners on symmetric 50/50 pages via skyline clearance.

    Graphic section bars (e.g. '2 元素与集合的关系' on green full-width bars) often have OCR bboxes
    spanning only the left column. Geometrically, their top heading band has ZERO vertical overlap
    with any right-column block, so the band must be read horizontally band-first:
      [band above: Left -> Right] -> [banner] -> [band below: Left -> Right].
    """
    right_ref = [
        b
        for b in band
        if int(b["bbox"][0]) >= band_split - 12
        and not (int(b["bbox"][0]) < 280 and int(b["bbox"][2]) > 750)
    ]
    if not right_ref:
        return []
    banners: list[tuple[dict[str, Any], int, int]] = []
    for b in band:
        x0, y0, x1, y1 = [int(v) for v in b["bbox"]]
        if x0 >= 175:
            continue
        txt = _block_text_preview(b).replace("\n", " ").strip()
        if not txt or SYMMETRIC_SUBITEM_RE.match(txt):
            continue
        is_banner_text = bool(SYMMETRIC_SKYLINE_BANNER_RE.match(txt))
        if not is_banner_text and b.get("text_level") not in (1, 2):
            continue
        # If OCR merged a banner line with the first paragraph line below it, test clearance
        # against the heading's top bar [y0, y0 + 22] so the banner is still recognized.
        check_y1 = min(y1, y0 + 22) if (y1 - y0 > 26 and is_banner_text) else y1
        has_right_overlap = any(
            int(rb["bbox"][3]) > y0 + 4 and int(rb["bbox"][1]) < check_y1 - 4
            for rb in right_ref
            if rb is not b
        )
        if not has_right_overlap:
            banners.append((b, y0, check_y1))
    banners.sort(key=lambda item: (item[1], int(item[0]["bbox"][0])))
    return banners


def _reflow_symmetric_band(
    band: list[dict[str, Any]],
    band_split: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Reflow a symmetric 50/50 band with skyline-clear horizontal banners band-first (L -> R per band)."""
    banners = _find_skyline_banners(band, band_split)
    if not banners:
        b_left: list[dict[str, Any]] = []
        b_right: list[dict[str, Any]] = []
        b_span: list[dict[str, Any]] = []
        for b in band:
            x0, _, x1, _ = [int(v) for v in b["bbox"]]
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
        return b_span, b_left, b_right, [*b_span, *b_left, *b_right]

    banner_ids = {id(b) for b, _, _ in banners}
    sub_buckets: list[list[dict[str, Any]]] = [[] for _ in range(len(banners) + 1)]
    for b in band:
        if id(b) in banner_ids:
            continue
        y0, y1 = int(b["bbox"][1]), int(b["bbox"][3])
        ymid = (y0 + y1) / 2.0
        placed = False
        for idx, (_, by0, _) in enumerate(banners):
            if y1 <= by0 + 4 or ymid < by0:
                sub_buckets[idx].append(b)
                placed = True
                break
        if not placed:
            sub_buckets[-1].append(b)

    out_span: list[dict[str, Any]] = []
    out_left: list[dict[str, Any]] = []
    out_right: list[dict[str, Any]] = []
    out_ordered: list[dict[str, Any]] = []

    for idx, bucket in enumerate(sub_buckets):
        if bucket:
            s_left: list[dict[str, Any]] = []
            s_right: list[dict[str, Any]] = []
            s_span: list[dict[str, Any]] = []
            for b in bucket:
                x0, _, x1, _ = [int(v) for v in b["bbox"]]
                txt = _block_text_preview(b)
                if (x0 < 280 and x1 > 750) or (x1 - x0 > 620 and FULL_WIDTH_TEXT_RE.match(txt)):
                    s_span.append({**b, "_column": "full"})
                elif (x0 + x1) / 2.0 < band_split:
                    s_left.append({**b, "_column": "left"})
                else:
                    s_right.append({**b, "_column": "right"})
            s_left = _merge_paired_headings(_merge_continuation_annotations(s_left))
            s_right = _merge_paired_headings(_merge_continuation_annotations(s_right))
            s_span = _merge_paired_headings(_merge_continuation_annotations(s_span))
            out_span.extend(s_span)
            out_left.extend(s_left)
            out_right.extend(s_right)
            out_ordered.extend([*s_span, *s_left, *s_right])
        if idx < len(banners):
            banner_blk = {**banners[idx][0], "_column": "full", "_skyline_banner": True}
            out_span.append(banner_blk)
            out_ordered.append(banner_blk)

    return out_span, out_left, out_right, out_ordered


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

    # Split body_blocks vertically into bands at mid-page zone dividers (e.g. 关键能力构建 / 关键能力 拓展 /
    # 必备知识 清单 / 微专题集锦 / 方法帮 / 高考帮 / 练习帮) and full-width section headers,
    # because workbook pages often transition from 65/35 or 70/30 asymmetrical above to 50/50 symmetrical below.
    dividers = sorted(
        [
            b
            for b in body_blocks
            if re.match(
                r"^\s*(?:#{1,4}\s*)?(?:关键能力构建|关键能力\s*拓展|必备知识解读|必备知识\s*清单|图解课标要点|知识图谱|微专题集锦|方法帮|高考帮|练习帮)\b",
                _block_text_preview(b),
            )
            or (
                int((b.get("bbox") or [0, 0, 0, 0])[0]) < 280
                and int((b.get("bbox") or [0, 0, 0, 0])[2]) > 750
                and int((b.get("bbox") or [0, 0, 0, 0])[2]) - int((b.get("bbox") or [0, 0, 0, 0])[0]) > 620
                and FULL_WIDTH_TEXT_RE.match(_block_text_preview(b))
            )
            or (
                int((b.get("bbox") or [0, 0, 0, 0])[0]) < 380
                and b.get("text_level") in (1, 2)
                and re.match(
                    r"^\s*(?:#{1,4}\s*)?(?:第[一二三四五六七八九十\d]+章\b|\d+\.\d+(?:\.\d+)?\s*[:|：]?\s+\S)",
                    _block_text_preview(b),
                )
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
        if _is_symmetric_two_column(band, band_split):
            b_span, b_left, b_right, b_ordered = _reflow_symmetric_band(band, band_split)
            all_spanning.extend(b_span)
            all_left.extend(b_left)
            all_right.extend(b_right)
            ordered.extend(b_ordered)
            continue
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


def _norm_audit_text(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text)
    text = re.sub(r"^\s*#{1,6}\s+", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("**", "").replace("__", "").replace("`", "").replace("$", "")
    return re.sub(r"\s+", "", text).casefold()


def inspect_page_symmetric_banners(
    page_blocks: list[dict[str, Any]],
    *,
    drop_noise: bool = True,
) -> dict[str, Any]:
    """Identify symmetric 50/50 bands and skyline-clear horizontal banners with right-column blocks above."""
    filtered = [
        dict(b)
        for b in page_blocks
        if isinstance(b, dict)
        and (not drop_noise or str(b.get("type", "")) not in NOISE_BLOCK_TYPES)
        and isinstance(b.get("bbox"), list)
        and len(b["bbox"]) == 4
    ]
    if not filtered:
        return {"is_symmetric": False, "split_x": None, "banners": []}

    reflow = reflow_page_blocks(filtered, drop_noise=drop_noise)
    ordered = reflow["ordered_blocks"]
    banners_out: list[dict[str, Any]] = []
    for idx, blk in enumerate(ordered):
        if not blk.get("_skyline_banner"):
            continue
        by0 = int(blk["bbox"][1])
        # Collect right-column blocks placed strictly before this banner by band-first reflow
        # whose vertical span ends above the banner.
        above_right = [
            prev
            for prev in ordered[:idx]
            if prev.get("_column") == "right"
            and int(prev["bbox"][3]) <= by0 + 4
            and _block_text_preview(prev).strip()
        ]
        banners_out.append({
            "bbox": blk["bbox"],
            "text": _block_text_preview(blk).replace("\n", " ").strip(),
            "above_right_count": len(above_right),
            "above_right_previews": [
                _block_text_preview(r).replace("\n", " ").strip()[:80]
                for r in above_right
            ],
        })
    return {
        "is_symmetric": bool(reflow["split_x"] is not None and 460 <= int(reflow["split_x"]) <= 545),
        "split_x": reflow["split_x"],
        "banners": banners_out,
        "banners_with_above_right": sum(1 for item in banners_out if item["above_right_count"] > 0),
    }


def audit_symmetric_banner_order(
    provenance_root: Path,
    markdown_path: Path,
) -> dict[str, Any]:
    """Audit whether a Markdown file preserves band-first reading order across symmetric 50/50 banners.

    Detects the classic MinerU failure mode where a symmetric 2-column page contains a full-width
    horizontal section banner (e.g. '2 元素与集合的关系') and MinerU reads the full left column
    before the full right column, dumping right-column content visually ABOVE the banner AFTER it.
    """
    if not provenance_root.is_dir() or not markdown_path.is_file():
        return {
            "checked": False,
            "symmetric_pages": 0,
            "skyline_banners": 0,
            "banners_with_above_right": 0,
            "scrambled_count": 0,
            "scrambled_banners": [],
        }

    md_lines = markdown_path.read_text(encoding="utf-8-sig").splitlines()
    part_re = re.compile(r"<!--\s*source-part:(?P<part>\d+)\b")
    part_spans: dict[int, tuple[int, int]] = {}
    markers: list[tuple[int, int]] = []
    for i, line in enumerate(md_lines):
        m = part_re.search(line)
        if m:
            markers.append((int(m.group("part")), i))
    for idx, (pnum, start_i) in enumerate(markers):
        end_i = markers[idx + 1][1] if idx + 1 < len(markers) else len(md_lines)
        part_spans[pnum] = (start_i, end_i)

    norm_lines = [_norm_audit_text(line) for line in md_lines]

    def _find_line(snippet: str, lo: int, hi: int, *, prefer_heading: bool = False) -> int | None:
        key = _norm_audit_text(snippet)
        if len(key) < 4:
            return None
        probe = key[:24] if len(key) > 24 else key
        hits: list[int] = []
        for idx in range(lo, hi):
            nl = norm_lines[idx]
            if not nl:
                continue
            if prefer_heading and not md_lines[idx].lstrip().startswith("#"):
                continue
            if probe in nl or (len(nl) >= 8 and nl in key):
                hits.append(idx)
        if hits:
            return hits[0]
        if prefer_heading:
            return _find_line(snippet, lo, hi, prefer_heading=False)
        return None

    part_dirs = sorted(p for p in provenance_root.glob("part-*") if p.is_dir())
    if not part_dirs:
        part_dirs = [provenance_root]

    symmetric_pages = 0
    total_banners = 0
    banners_with_above = 0
    scrambled: list[dict[str, Any]] = []

    for pdir in part_dirs:
        jsons = sorted(pdir.glob("*.json"))
        if not jsons:
            continue
        pfile = select_flat_provenance_file(jsons)
        m_part = re.search(r"part-(\d+)", pdir.name)
        part_num = int(m_part.group(1)) if m_part else 1
        lo, hi = part_spans.get(part_num, (0, len(md_lines)))
        raw = json.loads(pfile.read_text(encoding="utf-8-sig"))
        by_page: dict[int, list[dict[str, Any]]] = {}
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("page_idx"), int):
                by_page.setdefault(int(item["page_idx"]), []).append(item)

        cursor = lo
        for pidx in sorted(by_page):
            info = inspect_page_symmetric_banners(by_page[pidx])
            if info["is_symmetric"]:
                symmetric_pages += 1
            for binfo in info["banners"]:
                total_banners += 1
                if binfo["above_right_count"] <= 0:
                    continue
                banners_with_above += 1
                b_line = _find_line(binfo["text"], cursor, hi, prefer_heading=True)
                if b_line is None:
                    b_line = _find_line(binfo["text"], lo, hi, prefer_heading=True)
                if b_line is None:
                    continue
                cursor = max(cursor, b_line)
                # Search window around the banner for any visually-above right-column block
                win_lo = max(lo, b_line - 120)
                win_hi = min(hi, b_line + 140)
                misplaced: list[dict[str, Any]] = []
                for prev_txt in binfo["above_right_previews"]:
                    if len(_norm_audit_text(prev_txt)) < 6:
                        continue
                    r_line = _find_line(prev_txt, win_lo, win_hi, prefer_heading=False)
                    if r_line is not None and r_line > b_line:
                        misplaced.append({"line": r_line + 1, "preview": prev_txt[:60]})
                if misplaced:
                    scrambled.append({
                        "part": pdir.name,
                        "page_idx": pidx,
                        "banner_line": b_line + 1,
                        "banner": binfo["text"][:80],
                        "misplaced_above_right": misplaced[:4],
                    })

    return {
        "checked": True,
        "symmetric_pages": symmetric_pages,
        "skyline_banners": total_banners,
        "banners_with_above_right": banners_with_above,
        "scrambled_count": len(scrambled),
        "scrambled_banners": scrambled,
    }
