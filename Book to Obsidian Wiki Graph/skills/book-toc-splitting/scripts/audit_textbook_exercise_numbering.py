#!/usr/bin/env python3
"""Audit top-level textbook exercise numbering against the frozen OCR source.

Compact forms such as ``4.1682年`` need an explicit PDF-page decision because
they are otherwise indistinguishable from a decimal by syntax alone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path


QUESTION = re.compile(r"^(?:#{4,6}\s+)?(?:\\?\*)?(\d{1,2})[.．、](?!\d)\s*\S")
COMPACT_YEAR = re.compile(r"^(\d{1,2})\.(\d{4}年)\S*")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(markdown: Path, split_path: Path, verified_path: Path | None = None) -> dict:
    split = json.loads(split_path.read_text(encoding="utf-8"))
    digest = sha(markdown)
    if split.get("input_markdown_sha256") != digest:
        raise ValueError("Split manifest does not bind formatted Markdown")
    lines = markdown.read_text(encoding="utf-8-sig").splitlines()
    decisions = {}
    if verified_path:
        verification = json.loads(verified_path.read_text(encoding="utf-8"))
        if (verification.get("source_sha256") != split.get("source_sha256")
                or verification.get("formatted_markdown_sha256") != digest):
            raise ValueError("Compact-year PDF review identity mismatch")
        for entry in verification.get("decisions", []):
            key = (entry.get("node_key"), entry.get("line"))
            if key in decisions or not isinstance(entry.get("pdf_page"), int) or entry["pdf_page"] < 1:
                raise ValueError("Invalid or duplicate compact-year PDF decision")
            decisions[key] = entry
    used_decisions = set()
    items = []
    for node in sorted(split["nodes"], key=lambda item: item["start_line"]):
        title = str(node.get("title", ""))
        if node.get("category") != "exercise" or not (
            title.startswith("习题") or "复习参考题" in title
        ):
            continue
        found = []
        unresolved_compact = []
        for number in range(node["start_line"], node["end_line"] + 1):
            content = lines[number - 1].strip()
            match = QUESTION.match(content)
            if match:
                found.append({"number": int(match.group(1)), "line": number})
                continue
            compact = COMPACT_YEAR.match(content)
            if compact:
                key = (node["key"], number)
                entry = decisions.get(key)
                if entry and entry.get("number") == int(compact.group(1)):
                    found.append({"number": int(compact.group(1)), "line": number,
                                  "pdf_page": entry["pdf_page"]})
                    used_decisions.add(key)
                else:
                    unresolved_compact.append({"line": number, "text": content[:140]})
        nums = [item["number"] for item in found]
        passed = bool(nums) and nums == list(range(1, len(nums) + 1)) and not unresolved_compact
        items.append({"node_key": node["key"], "title": title,
                      "start_line": node["start_line"], "end_line": node["end_line"],
                      "numbered_lines": found, "question_count": len(found),
                      "number_sequence_passed": passed,
                      "unresolved_compact_year": unresolved_compact,
                      "observed_numbers": nums})
    if set(decisions) != used_decisions:
        raise ValueError("Compact-year PDF decision does not match a source question")
    if not items:
        raise ValueError("No exercise blocks found")
    return {"schema_version": 1, "stage": "textbook-exercise-numbering",
            "status": "number_sequence_passed" if all(item["number_sequence_passed"] for item in items)
            else "pdf_review_required", "source_sha256": split["source_sha256"],
            "formatted_markdown_sha256": digest,
            "split_manifest_sha256": sha(split_path),
            "verified_compact_year_decisions": str(verified_path.resolve()) if verified_path else None,
            "blocks": len(items), "question_total": sum(item["question_count"] for item in items),
            "items": items}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("formatted_markdown", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verified-compact-year", type=Path)
    args = parser.parse_args()
    payload = audit(args.formatted_markdown.resolve(), args.split_manifest.resolve(),
                    args.verified_compact_year.resolve() if args.verified_compact_year else None)
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(json.dumps({key: payload[key] for key in ("status", "blocks", "question_total")},
                     ensure_ascii=False))
    return 0 if payload["status"] == "number_sequence_passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
