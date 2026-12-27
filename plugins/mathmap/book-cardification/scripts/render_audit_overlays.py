#!/usr/bin/env python3
"""Draw color-coded visual bounding-box audit overlays onto rendered PDF pages."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from semantic_windows import load_window_pages
from common import BLOCK_TYPE_COLORS, BLOCK_TYPE_LABELS, clamp_bbox, get_block_color, read_json


def _load_cjk_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_dashed_rect(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    color: tuple[int, int, int, int],
    width: int = 3,
    dash: int = 10,
) -> None:
    x1, y1, x2, y2 = box
    for x in range(x1, x2, dash * 2):
        draw.line([(x, y1), (min(x + dash, x2), y1)], fill=color, width=width)
        draw.line([(x, y2), (min(x + dash, x2), y2)], fill=color, width=width)
    for y in range(y1, y2, dash * 2):
        draw.line([(x1, y), (x1, min(y + dash, y2))], fill=color, width=width)
        draw.line([(x2, y), (x2, min(y + dash, y2))], fill=color, width=width)


def _norm_to_px(bbox: list[int | float], w: int, h: int) -> tuple[int, int, int, int]:
    y1, x1, y2, x2 = clamp_bbox(bbox)
    return (
        int(round(x1 * w / 1000.0)),
        int(round(y1 * h / 1000.0)),
        int(round(x2 * w / 1000.0)),
        int(round(y2 * h / 1000.0)),
    )


def render_audit_overlays(
    book_dir: Path,
    *,
    adapted_by_block_id: dict[str, dict[str, str]] | None = None,
) -> list[Path]:
    work_dir = book_dir / "_cardification"
    index = read_json(work_dir / "pages-index.json")
    pages_by_num = load_window_pages(work_dir)
    out_dir = work_dir / "audit-pages"
    out_dir.mkdir(parents=True, exist_ok=True)

    outputs: list[Path] = []
    for pinfo in index["pages"]:
        pnum = int(pinfo["page_number"])
        raw_path = Path(pinfo["raw_image"])
        if not raw_path.exists():
            continue
        base = Image.open(raw_path).convert("RGBA")
        w, h = base.size

        # Reserve top legend strip
        legend_h = max(44, int(h * 0.032))
        canvas = Image.new("RGBA", (w, h + legend_h), (248, 249, 251, 255))
        canvas.paste(base, (0, legend_h))

        overlay = Image.new("RGBA", (w, h + legend_h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        font = _load_cjk_font(max(15, int(w * 0.0125)))
        small_font = _load_cjk_font(max(13, int(w * 0.0105)))

        # Draw legend bar
        lx = 12
        draw.text((lx, 10), f"Page {pnum:04d} |", fill=(30, 30, 30, 255), font=font)
        lx += int(w * 0.095)
        for btype in (
            "knowledge",
            "knowledge_map",
            "deep_understanding",
            "tip",
            "problem",
            "convention",
            "question",
            "answer",
            "heading",
        ):
            r, g, b = get_block_color(btype)
            label = BLOCK_TYPE_LABELS[btype]
            draw.rectangle([lx, 12, lx + 14, 28], fill=(r, g, b, 220))
            draw.text((lx + 18, 10), label, fill=(30, 30, 30, 255), font=small_font)
            lx += max(66, int(w * 0.062))

        page_data = pages_by_num.get(pnum, {})
        blocks = sorted(page_data.get("blocks", []), key=lambda b: b.get("reading_order", 0))
        for blk in blocks:
            bid = str(blk.get("block_id", f"b{blk.get('reading_order', 0):02d}"))
            adapted = (adapted_by_block_id or {}).get(bid)
            btype = str((adapted or {}).get("block_type") or blk.get("block_type", "knowledge"))
            if btype == "ignore":
                continue
            r, g, b = get_block_color(btype)
            x1, y1, x2, y2 = _norm_to_px(blk.get("bbox", [0, 0, 1000, 1000]), w, h)
            y1 += legend_h
            y2 += legend_h

            # Translucent body fill + crisp border
            draw.rectangle([x1, y1, x2, y2], fill=(r, g, b, 34), outline=(r, g, b, 235), width=3)

            short_title = str(blk.get("title", ""))[:18]
            cont = "[续]" if blk.get("continues_from_prev_page") else ""
            cont += "[待续]" if blk.get("continued_on_next_page") else ""
            label_name = (
                (adapted or {}).get("label")
                or BLOCK_TYPE_LABELS.get(btype)
                or str(blk.get("kind") or blk.get("folder") or btype)
            )
            tag = f"{bid} [{label_name}]{cont} {short_title}".strip()

            tb = draw.textbbox((0, 0), tag, font=small_font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            pill_y1 = max(legend_h, y1 - th - 8)
            pill_y2 = pill_y1 + th + 6
            pill_x2 = min(w - 2, x1 + tw + 12)
            draw.rectangle([x1, pill_y1, pill_x2, pill_y2], fill=(r, g, b, 235))
            draw.text((x1 + 6, pill_y1 + 2), tag, fill=(255, 255, 255, 255), font=small_font)

            # Draw figure crop regions in amber dashed box
            for fig in blk.get("figures", []) or []:
                fx1, fy1, fx2, fy2 = _norm_to_px(fig.get("bbox", [0, 0, 100, 100]), w, h)
                fy1 += legend_h
                fy2 += legend_h
                _draw_dashed_rect(draw, (fx1, fy1, fx2, fy2), (245, 159, 0, 255), width=3, dash=10)
                ftag = f"FIG:{fig.get('fig_index', 1)}"
                draw.rectangle([fx1, fy1, fx1 + 64, fy1 + 22], fill=(245, 159, 0, 235))
                draw.text((fx1 + 4, fy1 + 2), ftag, fill=(20, 20, 20, 255), font=small_font)

        merged = Image.alpha_composite(canvas, overlay).convert("RGB")
        out_path = out_dir / f"page-{pnum:04d}-annotated.png"
        merged.save(out_path, format="PNG", optimize=True)
        outputs.append(out_path)

    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="Render color-coded visual audit overlay images.")
    parser.add_argument("--book-dir", required=True, type=Path)
    args = parser.parse_args()
    files = render_audit_overlays(args.book_dir)
    print(json.dumps({"audit_pages": len(files), "dir": str(args.book_dir / "_cardification" / "audit-pages")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
