"""Read MinerU's flat content_list, or obtain it for the selected PDF ranges."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import zipfile
from xml.etree import ElementTree
from pathlib import Path

from common import read_json, write_json


def read_content_list(path: Path) -> list[dict]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if Path(n).name.endswith("content_list.json")]
            if len(names) != 1:
                raise ValueError(f"{path}: expected one flat *content_list.json, found {len(names)}")
            rows = json.loads(archive.read(names[0]))
    else:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{path}: expected flat MinerU content_list.json with page_idx and bbox")
    return rows


def plain_table(body: str) -> str:
    """Render rectangular text tables; complex layout stays a PDF crop."""
    try:
        table = ElementTree.fromstring(body.replace("&nbsp;", " "))
    except ElementTree.ParseError:
        return ""
    if table.tag != "table" or any(el.tag not in {"table", "thead", "tbody", "tr", "td", "th"}
                                   for el in table.iter()):
        return ""
    rows = []
    for tr in table.iter("tr"):
        cells = []
        for cell in tr:
            if cell.tag not in {"th", "td"} or any(cell.get(attr, "1") != "1" for attr in ("rowspan", "colspan")):
                return ""
            cells.append(" ".join("".join(cell.itertext()).split()).replace("|", r"\|"))
        if not cells or (rows and len(cells) != len(rows[0])):
            return ""
        rows.append(cells)
    if not rows:
        return ""
    rows.insert(1, ["---"] * len(rows[0]))
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def page_blocks(rows: list[dict], selected: list[int], start: int, end: int) -> dict[int, list]:
    pages = {page: [] for page in selected}
    for row in rows:
        idx = row.get("page_idx")
        if type(idx) is not int or not 0 <= idx <= end - start:
            raise ValueError(f"MinerU page_idx {idx!r} outside PDF range {start}-{end}")
        page = idx + start
        if page not in pages:
            continue
        bbox = row.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4 or not all(
            type(v) in (int, float) and 0 <= v <= 1000 for v in bbox
        ):
            raise ValueError(f"Missing or invalid normalized MinerU bbox on PDF page {page}")
        x1, y1, x2, y2 = map(round, bbox)
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"Empty MinerU bbox on PDF page {page}: {bbox}")
        kind = row.get("type")
        if not kind:
            raise ValueError(f"Missing MinerU type on PDF page {page}")
        text = row.get("text") or row.get("code_body") or ""
        if kind in {"list", "index"} and row.get("list_items"):
            text = "\n".join(row["list_items"])
        if kind == "equation" and text.strip() and not text.strip().startswith("$"):
            text = "$$\n" + text.strip() + "\n$$"
        block = {"id": f"p{page:04d}-m{len(pages[page]) + 1:03d}", "type": kind,
                 "bbox": [y1, x1, y2, x2], "text": text}
        if row.get("text_level"):
            block["text_level"] = row["text_level"]
        if kind in {"image", "table", "chart"} or not text.strip():
            caption_parts = []
            for suffix in ("caption", "footnote"):
                field = row.get(f"{kind}_{suffix}") or []
                caption_parts.extend([field] if isinstance(field, str) else field)
            table = plain_table(row.get("table_body") or "") if kind == "table" else ""
            if table:
                block["text"] = "\n\n".join([table, *caption_parts])
            else:
                block["crop"] = True
                block["caption"] = " ".join(caption_parts)
        pages[page].append(block)
    return pages


def _ranges(pages, limit):
    start = prev = pages[0]
    for page in pages[1:]:
        if page != prev + 1 or page - start >= limit:
            yield start, prev
            start = page
        prev = page
    yield start, prev


def mineru_client_module():
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import mineru_client
    return mineru_client


def cloud_blocks(pdf: Path, work: Path, pages: list[int], digest: str, env_file: Path | None) -> dict:
    mineru = mineru_client_module()
    args = argparse.Namespace(env_file=env_file, base_url=None, language="ch",
                              poll_interval=10., max_polls=180, request_timeout=120.)
    cache = work / "mineru" / digest
    cache.mkdir(parents=True, exist_ok=True)
    result = {}
    client = None
    total_pages = None
    try:
        total_pages = mineru.pdf_page_count(pdf)
    except Exception:
        total_pages = None
    pending = list(_ranges(pages, mineru.MAX_PAGES))
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        while pending:
            start, end = pending.pop(0)
            key = f"{start}-{end}"
            archive = cache / f"{key}.zip"
            checkpoint = cache / f"{key}-batch.json"
            if not archive.exists():
                if client is None:
                    client = mineru.Client(mineru.load_settings(args, {}))
                part_id = f"{digest[:24]}-{key}"
                if checkpoint.exists():
                    batch = read_json(checkpoint)["batch_id"]
                else:
                    if total_pages is not None and start == 1 and end == total_pages and pdf.stat().st_size <= mineru.MAX_BYTES:
                        piece = pdf
                    else:
                        piece = Path(tmp) / f"{key}.pdf"
                        mineru.write_pdf_range(pdf, piece, start, end)
                    if piece.stat().st_size > mineru.MAX_BYTES:
                        if start == end:
                            raise ValueError(f"PDF page {start} exceeds MinerU upload limit")
                        mid = (start + end) // 2
                        pending[:0] = [(start, mid), (mid + 1, end)]
                        continue
                    part = mineru.PdfPart(piece, 1, 1, start, end, part_id)
                    batch, urls = client.upload_urls([part])
                    client.upload(urls[0], part)
                    write_json(checkpoint, {"batch_id": batch})
                items = client.poll(batch)
                if len(items) != 1 or items[0].get("data_id") != part_id:
                    raise ValueError(f"Unexpected MinerU result for pages {key}")
                item = items[0]
                if item.get("state") != "done":
                    checkpoint.unlink(missing_ok=True)
                    raise ValueError(f"MinerU failed for pages {key}: {item.get('err_msg')}")
                download = Path(tmp) / f"{key}.zip"
                client.download(item["full_zip_url"], download)
                rows = read_content_list(download)
                os.replace(download, archive)
                checkpoint.unlink(missing_ok=True)
            else:
                rows = read_content_list(archive)
            result.update(page_blocks(rows, list(range(start, end + 1)), start, end))
    return result
