#!/usr/bin/env python3
"""Prepare and finalize a per-Canvas PNG review bound to a bundle index."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def entries(index: dict[str, Any]) -> list[dict[str, Any]]:
    return [index["atlas"], *index["chapter_maps"], *index["section_maps"]]


def checked_jobs(index_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    index_path = index_path.resolve()
    index = json.loads(index_path.read_text(encoding="utf-8"))
    if (index.get("status") != "passed" or
            index.get("layout", {}).get("mode") != "three-level-constellation"):
        raise ValueError("Canvas bundle index is not a passed three-level bundle")
    jobs = []
    for number, entry in enumerate(entries(index)):
        canvas = (index_path.parent / entry["path"]).resolve()
        png = (index_path.parent / entry["png_path"]).resolve()
        if (not canvas.is_relative_to(index_path.parent) or
                not png.is_relative_to(index_path.parent) or
                not canvas.is_file() or not png.is_file() or
                digest(canvas) != entry["sha256"] or
                digest(png) != entry["png_sha256"]):
            raise ValueError(f"Canvas or preview changed: {entry['path']}")
        jobs.append({"role": "overview" if number == 0 else
                     "chapter" if number <= len(index["chapter_maps"]) else "section",
                     "path": entry["path"], "canvas": str(canvas),
                     "png": str(png), "canvas_sha256": entry["sha256"],
                     "png_sha256": entry["png_sha256"],
                     "checks": ["source-grounded labels and relations",
                                "navigation and exercise aggregation",
                                "visible layout, spacing, and edge direction"]})
    return index, jobs


def prepare(index_path: Path, jobs_path: Path) -> dict[str, Any]:
    index, jobs = checked_jobs(index_path)
    payload = {"schema_version": 1, "stage": "textbook-canvas-review-prepare",
               "status": "review_required", "profile": index["profile"],
               "source_sha256": index["source_sha256"],
               "index": {"path": str(index_path.resolve()),
                         "sha256": digest(index_path)},
               "jobs": jobs}
    write_json(jobs_path, payload)
    return payload


def finalize(index_path: Path, decisions_path: Path,
             report_path: Path) -> dict[str, Any]:
    index, jobs = checked_jobs(index_path)
    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
    if decisions.get("index_sha256") != digest(index_path):
        raise ValueError("Canvas review decisions are stale")
    items = decisions.get("decisions")
    if not isinstance(items, list) or len(items) != len(jobs):
        raise ValueError("every Canvas needs one review decision")
    by_path = {item.get("path"): item for item in items if isinstance(item, dict)}
    if len(by_path) != len(jobs) or set(by_path) != {job["path"] for job in jobs}:
        raise ValueError("Canvas review decisions do not match the index")
    blocking = []
    for job in jobs:
        item = by_path[job["path"]]
        note = str(item.get("review_note", "")).strip()
        if item.get("logic") != "passed" or item.get("visual") != "passed" or len(note) < 12:
            blocking.append({"path": job["path"], "reason": "review not passed or note too short"})
    report = {"schema_version": 1, "stage": "textbook-canvas-review",
              "status": "passed" if not blocking else "review_required",
              "profile": index["profile"], "source_sha256": index["source_sha256"],
              "index": {"path": str(index_path.resolve()),
                        "sha256": digest(index_path)},
              "decisions": {"path": str(decisions_path.resolve()),
                            "sha256": digest(decisions_path)},
              "reviewed_maps": len(jobs), "blocking_differences": blocking}
    write_json(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("index", type=Path)
    prepare_parser.add_argument("jobs", type=Path)
    finalize_parser = subparsers.add_parser("finalize")
    finalize_parser.add_argument("index", type=Path)
    finalize_parser.add_argument("decisions", type=Path)
    finalize_parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = (prepare(args.index, args.jobs) if args.command == "prepare" else
              finalize(args.index, args.decisions, args.report))
    print(json.dumps({"status": result["status"],
                      "maps": len(result.get("jobs", [])) or result.get("reviewed_maps", 0)},
                     ensure_ascii=False))
    return 0 if args.command == "prepare" or result["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
