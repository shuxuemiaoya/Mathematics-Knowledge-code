#!/usr/bin/env python3
"""Apply PDF-verified OCR replacements to a formatted textbook draft.

The original PDF and raw MinerU Markdown remain immutable.  The coordinator
must run ``resume`` after application so the changed TOC output invalidates
its old handoff, then complete TOC formatting with the updated report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any


TOP_HEADING = re.compile(r"^#{1,3}\s+.+$")


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent,
        prefix=f".{path.name}.", suffix=".tmp", delete=False,
    )
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(value)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build(
    markdown: Path, plan_path: Path, report_path: Path,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if plan.get("schema_version") != 1 or plan.get("status") != "pdf_verified_candidate":
        raise ValueError("Correction plan must be a PDF-verified candidate")
    if Path(plan.get("formatted_markdown", "")).resolve() != markdown.resolve():
        raise ValueError("Correction plan Markdown path mismatch")
    before_sha = digest(markdown)
    if plan.get("formatted_markdown_sha256") != before_sha:
        raise ValueError("Correction plan Markdown digest mismatch")
    if report.get("status") != "passed" or report.get("candidate_markdown_sha256") != before_sha:
        raise ValueError("TOC report does not bind the current formatted Markdown")
    if Path(report.get("candidate_markdown", "")).resolve() != markdown.resolve():
        raise ValueError("TOC report candidate path mismatch")
    if plan.get("source_sha256") != report.get("source_sha256"):
        raise ValueError("Correction plan source digest differs from TOC report")
    source = Path(plan.get("source_pdf", ""))
    if not source.is_file() or digest(source) != plan["source_sha256"]:
        raise ValueError("Original PDF identity changed")
    original = markdown.read_text(encoding="utf-8")
    lines = original.splitlines()
    replacements = plan.get("replacements")
    if not isinstance(replacements, list) or not replacements:
        raise ValueError("Correction plan needs replacements")
    spans: list[tuple[int, int, list[str]]] = []
    for index, item in enumerate(replacements):
        start, end = item.get("start_line"), item.get("end_line")
        after = item.get("after")
        if not isinstance(start, int) or not isinstance(end, int) or not 1 <= start <= end <= len(lines):
            raise ValueError(f"Invalid correction span {index}")
        if not isinstance(after, list) or not after or not all(
            isinstance(value, str) and "\n" not in value and "\r" not in value
            for value in after
        ):
            raise ValueError(f"Invalid replacement lines {index}")
        if not isinstance(item.get("pdf_pages"), list) or not item["pdf_pages"] or not all(
            isinstance(page, int) and page > 0 for page in item["pdf_pages"]
        ):
            raise ValueError(f"Correction {index} needs PDF page evidence")
        if not str(item.get("reason", "")).strip():
            raise ValueError(f"Correction {index} needs a review reason")
        existing = "\n".join(lines[start - 1:end])
        if hashlib.sha256(existing.encode("utf-8")).hexdigest() != item.get("before_sha256"):
            raise ValueError(f"Correction span {index} changed")
        spans.append((start, end, after))
    ordered = sorted(spans)
    if any(left[1] >= right[0] for left, right in zip(ordered, ordered[1:])):
        raise ValueError("Correction spans overlap")
    corrected = lines[:]
    for start, end, after in reversed(ordered):
        corrected[start - 1:end] = after
    old_toc = [line for line in lines if TOP_HEADING.match(line)]
    new_toc = [line for line in corrected if TOP_HEADING.match(line)]
    if old_toc != new_toc:
        raise ValueError("OCR correction changed the authoritative H1-H3 TOC")
    output = "\n".join(corrected) + ("\n" if original.endswith("\n") else "")
    if output == original:
        raise ValueError("Correction plan made no changes")
    after_sha = hashlib.sha256(output.encode("utf-8")).hexdigest()
    log = {
        "schema_version": 1,
        "stage": "pdf-verified-ocr-correction",
        "status": "passed",
        "source_pdf": str(source.resolve()),
        "source_sha256": plan["source_sha256"],
        "plan": str(plan_path.resolve()),
        "plan_sha256": digest(plan_path),
        "formatted_markdown": str(markdown.resolve()),
        "before_sha256": before_sha,
        "after_sha256": after_sha,
        "corrections": [
            {"start_line": item["start_line"], "end_line": item["end_line"],
             "pdf_pages": item["pdf_pages"], "reason": item["reason"]}
            for item in replacements
        ],
    }
    report["candidate_markdown_sha256"] = after_sha
    report.setdefault("pdf_ocr_correction_logs", []).append(str(plan_path.resolve()))
    return output, report, log


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("formatted_markdown", type=Path)
    parser.add_argument("correction_plan", type=Path)
    parser.add_argument("toc_format_report", type=Path)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    markdown = args.formatted_markdown.resolve()
    plan = args.correction_plan.resolve()
    report = args.toc_format_report.resolve()
    log_path = args.log.resolve()
    if log_path.exists():
        raise FileExistsError(log_path)
    output, revised_report, log = build(markdown, plan, report)
    if args.apply:
        atomic_text(markdown, output)
        atomic_text(report, json.dumps(revised_report, ensure_ascii=False, indent=2) + "\n")
        atomic_text(log_path, json.dumps(log, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "applied" if args.apply else "ready",
                      "corrections": len(log["corrections"]),
                      "after_sha256": log["after_sha256"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
