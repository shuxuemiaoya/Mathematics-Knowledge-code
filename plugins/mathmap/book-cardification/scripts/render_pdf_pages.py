#!/usr/bin/env python3
"""Render PDF pages to high-res PNGs + 0-1000 coordinate-grid VLM reading copies.

Zero heavy ML dependencies: prefers PyMuPDF if installed, otherwise uses macOS native
`osascript -l JavaScript` (JXA) calling system PDFKit/AppKit directly (zero compilation,
zero pip install).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from common import parse_page_range, write_json

JXA_PDFKIT_SCRIPT = r"""
ObjC.import("Foundation");
ObjC.import("PDFKit");
ObjC.import("AppKit");
ObjC.import("CoreGraphics");
ObjC.import("stdlib");

function collectOutline(node, doc, level, out) {
    var count = node.numberOfChildren;
    for (var i = 0; i < count; i++) {
        var child = node.childAtIndex(i);
        if (!child || child.isNil()) continue;
        var rawLabel = child.label;
        var label = rawLabel && !rawLabel.isNil() ? ObjC.unwrap(rawLabel).trim() : "";
        var pageNum = 0;
        var dest = child.destination;
        if ((!dest || dest.isNil()) && child.action && !child.action.isNil()) {
            if (child.action.isKindOfClass($.PDFActionGoTo)) {
                dest = child.action.destination;
            }
        }
        if (dest && !dest.isNil()) {
            var p = dest.page;
            if (p && !p.isNil()) {
                pageNum = Number(doc.indexForPage(p)) + 1;
            }
        }
        if (label.length > 0) {
            out.push({ title: label, page: pageNum, level: level });
        }
        collectOutline(child, doc, level + 1, out);
    }
}

function run(argv) {
    if (argv.length < 4) {
        throw new Error("Usage: osascript -l JavaScript render.js <pdf> <out_dir> <dpi> <pages_csv_or_all>");
    }
    var pdfPath = argv[0];
    var outDir = argv[1];
    var dpi = parseFloat(argv[2]) || 240.0;
    var pagesSpec = argv[3];

    var pdfURL = $.NSURL.fileURLWithPath(pdfPath);
    var doc = $.PDFDocument.alloc.initWithURL(pdfURL);
    if (!doc || doc.isNil()) {
        throw new Error("Failed to open PDF: " + pdfPath);
    }

    var totalPages = Number(doc.pageCount);
    var targetPages = [];
    if (pagesSpec === "INFO_ONLY") {
        targetPages = [];
    } else if (pagesSpec === "ALL") {
        for (var p = 1; p <= totalPages; p++) targetPages.push(p);
    } else {
        var parts = pagesSpec.split(",");
        for (var i = 0; i < parts.length; i++) {
            var pn = parseInt(parts[i].trim(), 10);
            if (!isNaN(pn) && pn >= 1 && pn <= totalPages) targetPages.push(pn);
        }
    }

    $.NSFileManager.defaultManager.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(
        outDir, true, $(), $()
    );

    var outline = [];
    var root = doc.outlineRoot;
    if (root && !root.isNil()) {
        collectOutline(root, doc, 1, outline);
    }

    var scale = dpi / 72.0;
    var rendered = [];
    for (var idx = 0; idx < targetPages.length; idx++) {
        var pageNum = targetPages[idx];
        var page = doc.pageAtIndex(pageNum - 1);
        if (!page || page.isNil()) continue;

        var bounds = page.boundsForBox($.kPDFDisplayBoxMediaBox);
        var width = Math.max(1, Math.round(bounds.size.width * scale));
        var height = Math.max(1, Math.round(bounds.size.height * scale));

        var rep = $.NSBitmapImageRep.alloc
            .initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
                null, width, height, 8, 4, true, false, $.NSCalibratedRGBColorSpace, 0, 0
            );
        if (!rep || rep.isNil()) continue;

        $.NSGraphicsContext.saveGraphicsState;
        var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
        $.NSGraphicsContext.setCurrentContext(ctx);
        $.NSColor.whiteColor.setFill;
        $.NSRectFill($.NSMakeRect(0, 0, width, height));

        var xform = $.NSAffineTransform.transform;
        xform.scaleBy(scale);
        xform.translateXByYBy(-bounds.origin.x, -bounds.origin.y);
        xform.concat;

        page.drawWithBox($.kPDFDisplayBoxMediaBox);
        $.NSGraphicsContext.restoreGraphicsState;

        var pngData = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}));
        if (pngData && !pngData.isNil()) {
            var pad = ("0000" + pageNum).slice(-4);
            var dest = outDir + "/page-" + pad + ".png";
            pngData.writeToFileAtomically(dest, true);
            rendered.push(pageNum);
        }
    }

    return JSON.stringify({
        total_pages: totalPages,
        rendered_pages: rendered,
        outline: outline
    });
}
"""


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def draw_coordinate_grid(src_png: Path, dst_png: Path, max_dim: int = 1600) -> tuple[int, int]:
    """Create a VLM-friendly copy with subtle 0-1000 coordinate ruler grid."""
    img = Image.open(src_png).convert("RGBA")
    w, h = img.size
    if max(w, h) > max_dim:
        ratio = max_dim / float(max(w, h))
        img = img.resize((max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))), Image.Resampling.LANCZOS)
        w, h = img.size

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _load_font(max(12, int(min(w, h) * 0.014)))

    # Subtle 100-unit grid lines (0..1000)
    for unit in range(100, 1000, 100):
        x = int(round(w * unit / 1000.0))
        y = int(round(h * unit / 1000.0))
        line_color = (40, 100, 220, 48) if unit % 200 != 0 else (40, 100, 220, 75)
        draw.line([(x, 0), (x, h)], fill=line_color, width=1)
        draw.line([(0, y), (w, y)], fill=line_color, width=1)
        # Edge labels (top for X, left for Y)
        label = str(unit)
        draw.rectangle([x + 2, 2, x + 32, 18], fill=(255, 255, 255, 195))
        draw.text((x + 4, 2), label, fill=(20, 70, 180, 230), font=font)
        draw.rectangle([2, y + 2, 32, y + 18], fill=(255, 255, 255, 195))
        draw.text((4, y + 2), label, fill=(20, 70, 180, 230), font=font)

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    dst_png.parent.mkdir(parents=True, exist_ok=True)
    combined.save(dst_png, format="PNG", optimize=True)
    return w, h


def _get_jxa_script() -> Path:
    script_path = Path(tempfile.gettempdir()) / "book_cardification_pdfkit_jxa_v1.js"
    script_path.write_text(JXA_PDFKIT_SCRIPT, encoding="utf-8")
    return script_path


def _render_with_fitz(
    pdf_path: Path, raw_dir: Path, dpi: int, pages_spec: str | None
) -> dict[str, Any]:
    import fitz  # type: ignore

    doc = fitz.open(str(pdf_path))
    total_pages = len(doc)
    pages = parse_page_range(pages_spec, total_pages)
    outline = []
    for level, title, page in doc.get_toc(simple=True):
        outline.append({"title": title.strip(), "page": int(page), "level": int(level)})

    raw_dir.mkdir(parents=True, exist_ok=True)
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    rendered: list[int] = []
    for p in pages:
        page = doc[p - 1]
        pix = page.get_pixmap(matrix=mat, alpha=False)
        out_file = raw_dir / f"page-{p:04d}.png"
        pix.save(str(out_file))
        rendered.append(p)
    doc.close()
    return {"total_pages": total_pages, "rendered_pages": rendered, "outline": outline, "backend": "pymupdf"}


def _render_with_macos_pdfkit(
    pdf_path: Path, raw_dir: Path, dpi: int, pages_spec: str | None
) -> dict[str, Any]:
    script = _get_jxa_script()
    probe = subprocess.run(
        ["osascript", "-l", "JavaScript", str(script), str(pdf_path), str(raw_dir), str(dpi), "INFO_ONLY"],
        check=True,
        capture_output=True,
        text=True,
    )
    meta = json.loads(probe.stdout)
    total_pages = int(meta["total_pages"])
    pages = parse_page_range(pages_spec, total_pages)
    csv_spec = ",".join(str(p) for p in pages)
    run = subprocess.run(
        ["osascript", "-l", "JavaScript", str(script), str(pdf_path), str(raw_dir), str(dpi), csv_spec],
        check=True,
        capture_output=True,
        text=True,
    )
    out = json.loads(run.stdout)
    out["backend"] = "macos-jxa-pdfkit"
    return out


def render_pdf(
    pdf_path: Path,
    work_dir: Path,
    *,
    pages_spec: str | None = None,
    crop_dpi: int = 240,
    vlm_max_dim: int = 1600,
    with_grid: bool = True,
    merge: bool = True,
    save_index: bool = True,
    vlm_max_width: int | None = None,
) -> dict[str, Any]:
    """Render PDF pages to raw PNGs + VLM grid PNGs and save/merge pages-index.json."""
    pdf_path = pdf_path.resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    raw_dir = work_dir / "raw-pages"
    vlm_dir = work_dir / "vlm-pages"
    raw_dir.mkdir(parents=True, exist_ok=True)
    vlm_dir.mkdir(parents=True, exist_ok=True)

    index_path = work_dir / "pages-index.json"
    existing_index: dict[str, Any] = {}
    if merge and index_path.exists():
        from common import read_json
        existing_index = read_json(index_path)

    meta: dict[str, Any]
    try:
        import fitz  # noqa: F401
        meta = _render_with_fitz(pdf_path, raw_dir, crop_dpi, pages_spec)
    except ImportError:
        if shutil.which("osascript"):
            meta = _render_with_macos_pdfkit(pdf_path, raw_dir, crop_dpi, pages_spec)
        else:
            raise RuntimeError(
                "No PDF render backend found. Install PyMuPDF (`pip install pymupdf`) or run on macOS."
            )

    records_by_page: dict[int, dict[str, Any]] = {}
    if merge and existing_index:
        for rec in existing_index.get("pages", []):
            records_by_page[int(rec["page_number"])] = rec

    for p in meta["rendered_pages"]:
        raw_png = raw_dir / f"page-{p:04d}.png"
        with Image.open(raw_png) as im:
            rw, rh = im.size
        vlm_png = vlm_dir / f"page-{p:04d}-grid.png"
        preview_dim = round(max(rw, rh) * vlm_max_width / rw) if vlm_max_width else vlm_max_dim
        if with_grid:
            vw, vh = draw_coordinate_grid(raw_png, vlm_png, max_dim=preview_dim)
        else:
            with Image.open(raw_png) as preview:
                preview.thumbnail((preview_dim, preview_dim), Image.Resampling.LANCZOS)
                preview.save(vlm_png)
                vw, vh = preview.size
        records_by_page[p] = {
            "page_number": p,
            "raw_image": str(raw_png),
            "vlm_image": str(vlm_png),
            "raw_size": [rw, rh],
            "vlm_size": [vw, vh],
        }

    all_pages = [records_by_page[p] for p in sorted(records_by_page.keys())]
    index = {
        "pdf_path": str(pdf_path),
        "backend": meta["backend"],
        "crop_dpi": crop_dpi,
        "total_pages": meta["total_pages"],
        "selected_pages": sorted(records_by_page.keys()),
        "newly_rendered_pages": meta["rendered_pages"],
        "outline": meta.get("outline", []) or existing_index.get("outline", []),
        "pages": all_pages,
    }
    if save_index:
        write_json(index_path, index)
    return index


def main() -> int:
    parser = argparse.ArgumentParser(description="Render PDF pages to PNGs + 0-1000 VLM coordinate grids.")
    parser.add_argument("--pdf", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--pages", default=None, help="1-based page spec like '1-10' or '1,3-5'")
    parser.add_argument("--crop-dpi", type=int, default=240)
    parser.add_argument("--vlm-max-dim", type=int, default=1600)
    parser.add_argument("--no-grid", action="store_true")
    args = parser.parse_args()

    index = render_pdf(
        args.pdf,
        args.work_dir,
        pages_spec=args.pages,
        crop_dpi=args.crop_dpi,
        vlm_max_dim=args.vlm_max_dim,
        with_grid=not args.no_grid,
    )
    print(
        json.dumps(
            {
                "backend": index["backend"],
                "total_pages": index["total_pages"],
                "rendered_count": len(index["pages"]),
                "outline_count": len(index["outline"]),
                "index_path": str(args.work_dir / "pages-index.json"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
