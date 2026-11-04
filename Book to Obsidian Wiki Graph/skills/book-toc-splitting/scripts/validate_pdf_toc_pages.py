#!/usr/bin/env python3
"""Bind printed TOC start pages to literal original PDF page text."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path


PREFIX = re.compile(r"^(?:阅读与思考|探究与发现|信息技术应用|文献阅读与数学写作)\s*")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize(value: str) -> str:
    return "".join(char.casefold() for char in unicodedata.normalize("NFKC", value)
                   if char.isalnum() or "\u4e00" <= char <= "\u9fff")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toc_page_index", type=Path)
    parser.add_argument("pdf_text_cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    toc = json.loads(args.toc_page_index.read_text(encoding="utf-8"))
    cache = json.loads(args.pdf_text_cache.read_text(encoding="utf-8"))
    if toc["source_sha256"] != cache["source_sha256"]:
        raise ValueError("TOC and original PDF cache refer to different sources")
    results = []
    for entry in toc["entries"]:
        title = entry["title"]
        core = PREFIX.sub("", title)
        title_key = normalize(core)
        page = int(entry["pdf_page"])
        page_text = cache["pages"].get(str(page), "")
        status = "pdf_text_confirmed" if title_key and title_key in normalize(page_text) else "visual_review_required"
        results.append({"toc_key": entry["toc_key"], "title": title,
                        "pdf_page": page, "status": status,
                        "pdf_page_has_text": bool(page_text.strip()),
                        "normalized_title": title_key})
    confirmed = sum(item["status"] == "pdf_text_confirmed" for item in results)
    payload = {"schema_version": 1, "stage": "pdf-toc-page-verification",
               "status": "passed" if confirmed == len(results) else "review_required",
               "source_sha256": toc["source_sha256"],
               "toc_page_index_sha256": digest(args.toc_page_index),
               "pdf_text_cache_sha256": digest(args.pdf_text_cache),
               "entries": len(results), "pdf_text_confirmed": confirmed,
               "visual_review_required": len(results) - confirmed,
               "results": results}
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(json.dumps({key: payload[key] for key in
                      ("status", "entries", "pdf_text_confirmed", "visual_review_required")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
