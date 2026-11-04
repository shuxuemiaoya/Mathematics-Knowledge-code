#!/usr/bin/env python3
"""Cache every original PDF page's text layer with a source digest guard."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from pypdf import PdfReader


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    pdf = Path(profile["source"]["path"]).resolve()
    expected = profile["source"]["sha256"]
    actual = sha256_file(pdf)
    if actual != expected:
        raise ValueError(f"Original PDF digest changed: {pdf}")
    output = args.output.resolve()
    if output.is_file():
        old = json.loads(output.read_text(encoding="utf-8"))
        if old.get("source_sha256") != expected:
            raise ValueError(f"Existing cache has a different source: {output}")
        print(json.dumps({"status": "reused", "pages": len(old["pages"]),
                          "output": str(output)}, ensure_ascii=False))
        return 0
    pages = {str(index): page.extract_text() or ""
             for index, page in enumerate(PdfReader(str(pdf)).pages, 1)}
    payload = {"source_sha256": expected, "pages": pages}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False) + "\n",
                             encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(json.dumps({"status": "passed", "pages": len(pages),
                      "output": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
