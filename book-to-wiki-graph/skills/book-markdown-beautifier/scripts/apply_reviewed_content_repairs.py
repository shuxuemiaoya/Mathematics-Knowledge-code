#!/usr/bin/env python3
"""Apply reviewer-confirmed, exact source-backed Markdown repairs atomically."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from beautify_book_markdown import atomic_write, normalized_content_tokens, sha256_file, sha256_text


def content_sha256(text: str) -> str:
    return hashlib.sha256(
        json.dumps(normalized_content_tokens(text), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def exact_text(text: str, repair: dict[str, Any]) -> str:
    old = repair.get("old")
    new = repair.get("new")
    if not isinstance(old, str) or not old:
        raise ValueError("replace-text repair requires non-empty old")
    if not isinstance(new, str):
        raise ValueError("replace-text repair requires string new")
    count = text.count(old)
    if count != 1:
        raise ValueError(f"replace-text expected exactly one match, found {count}")
    return text.replace(old, new, 1)


def insert_after(text: str, repair: dict[str, Any]) -> str:
    anchor = repair.get("anchor")
    insertion = repair.get("text")
    if not isinstance(anchor, str) or not anchor:
        raise ValueError("insert-after repair requires non-empty anchor")
    if not isinstance(insertion, str) or not insertion:
        raise ValueError("insert-after repair requires non-empty text")
    count = text.count(anchor)
    if count != 1:
        raise ValueError(f"insert-after expected exactly one anchor, found {count}")
    return text.replace(anchor, anchor + insertion, 1)


def replace_line(text: str, repair: dict[str, Any]) -> str:
    contains = repair.get("contains")
    replacement = repair.get("new")
    if not isinstance(contains, str) or not contains:
        raise ValueError("replace-line repair requires non-empty contains")
    if not isinstance(replacement, str):
        raise ValueError("replace-line repair requires string new")
    lines = text.splitlines()
    matches = [index for index, line in enumerate(lines) if contains in line]
    if len(matches) != 1:
        raise ValueError(f"replace-line expected exactly one line, found {len(matches)}")
    lines[matches[0] : matches[0] + 1] = replacement.splitlines()
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


OPERATIONS = {
    "replace-text": exact_text,
    "insert-after": insert_after,
    "replace-line": replace_line,
}


def apply_repairs(
    repairs_path: Path,
    *,
    book_root: Path | None = None,
    profile_path: Path | None = None,
    report_path: Path | None = None,
    reviewer_confirmed: bool = False,
) -> dict[str, Any]:
    if not reviewer_confirmed:
        raise ValueError("--reviewer-confirmed is required")
    repairs_path = repairs_path.expanduser().resolve()
    payload = json.loads(repairs_path.read_text(encoding="utf-8-sig"))
    if payload.get("reviewer_confirmed") is not True:
        raise ValueError("repair artifact is not reviewer-confirmed")

    resolved_profile_path = (
        profile_path.expanduser().resolve()
        if profile_path
        else (Path(payload["profile"]).expanduser().resolve() if payload.get("profile") else None)
    )
    source_sha = payload.get("source_sha256")
    if resolved_profile_path and resolved_profile_path.is_file():
        profile = json.loads(resolved_profile_path.read_text(encoding="utf-8-sig"))
        if payload.get("source_sha256") and payload.get("source_sha256") != profile.get("source", {}).get("sha256"):
            raise ValueError("repair artifact source_sha256 mismatch")
        source_sha = profile.get("source", {}).get("sha256")
        if book_root is None and profile.get("paths", {}).get("book_root"):
            book_root = Path(profile["paths"]["book_root"]).expanduser().resolve()

    if book_root is None:
        if payload.get("book_root"):
            book_root = Path(payload["book_root"]).expanduser().resolve()
        else:
            raise ValueError("book_root must be specified via --book-root, profile, or repairs JSON")
    else:
        book_root = book_root.expanduser().resolve()

    results: list[dict[str, Any]] = []
    pending: dict[Path, str] = {}
    for index, repair in enumerate(payload.get("repairs", []), start=1):
        relative = repair.get("path")
        if not isinstance(relative, str) or not relative:
            raise ValueError(f"repairs[{index}] path is required")
        target = (book_root / relative).resolve()
        try:
            target.relative_to(book_root)
        except ValueError as exc:
            raise ValueError(f"repairs[{index}] escapes book root: {relative}") from exc
        if not target.is_file():
            raise FileNotFoundError(target)
        operation = repair.get("operation")
        handler = OPERATIONS.get(operation)
        if handler is None:
            raise ValueError(f"repairs[{index}] has unsupported operation {operation!r}")
        before = pending.get(target)
        if before is None:
            before = target.read_text(encoding="utf-8")
        before_hash = sha256_text(before)
        if repair.get("before_sha256") and repair.get("before_sha256") != before_hash:
            raise ValueError(f"repairs[{index}] before_sha256 mismatch for {relative}")
        if not repair.get("reason") or not repair.get("evidence"):
            raise ValueError(f"repairs[{index}] reason and evidence are required")
        after = handler(before, repair)
        if after == before:
            raise ValueError(f"repairs[{index}] made no change: {relative}")
        pending[target] = after
        results.append(
            {
                "path": relative,
                "operation": operation,
                "reason": repair["reason"],
                "evidence": repair["evidence"],
                "before_sha256": before_hash,
                "after_sha256": sha256_text(after),
                "before_content_sha256": content_sha256(before),
                "after_content_sha256": content_sha256(after),
            }
        )

    for target, text in pending.items():
        atomic_write(target, text)

    report = {
        "schema_version": 1,
        "stage": "reviewed-markdown-content-repairs",
        "status": "passed",
        "book_root": str(book_root),
        "profile": str(resolved_profile_path) if resolved_profile_path else None,
        "source_sha256": source_sha,
        "repairs": str(repairs_path),
        "repairs_sha256": sha256_file(repairs_path),
        "reviewer_confirmed": True,
        "repair_count": len(results),
        "files": results,
    }
    out_report = (
        report_path.expanduser().resolve()
        if report_path
        else repairs_path.with_name("content-repair-report.json")
    )
    atomic_write(out_report, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repairs", type=Path, help="Path to repairs JSON")
    parser.add_argument("--book-root", type=Path, help="Book root directory")
    parser.add_argument("--profile", type=Path, help="Optional book-profile.json path")
    parser.add_argument("--report", type=Path, help="Output report JSON path")
    parser.add_argument("--reviewer-confirmed", action="store_true")
    args = parser.parse_args()
    try:
        report = apply_repairs(
            args.repairs,
            book_root=args.book_root,
            profile_path=args.profile,
            report_path=args.report,
            reviewer_confirmed=args.reviewer_confirmed,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
