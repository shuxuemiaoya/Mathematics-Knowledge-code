#!/usr/bin/env python3
"""Locate source-derived question text on its original PDF TOC page span."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def chinese(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", value)
                   if "\u4e00" <= char <= "\u9fff")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("toc_page_index", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("question_proposal", type=Path)
    parser.add_argument("formatted_markdown", type=Path)
    parser.add_argument("pdf_text_cache", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    toc = json.loads(args.toc_page_index.read_text(encoding="utf-8"))
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    proposal = json.loads(args.question_proposal.read_text(encoding="utf-8"))
    cache = json.loads(args.pdf_text_cache.read_text(encoding="utf-8"))
    source = profile["source"]["sha256"]
    if any(item["source_sha256"] != source for item in (toc, split, proposal, cache)):
        raise ValueError("Inputs refer to different original PDFs")
    markdown_sha = sha256(args.formatted_markdown)
    if (split["input_markdown_sha256"] != markdown_sha or
            proposal["input_markdown_sha256"] != markdown_sha or
            proposal["split_manifest_sha256"] != sha256(args.split_manifest)):
        raise ValueError("Question proposal or split does not bind current source text")
    lines = args.formatted_markdown.read_text(encoding="utf-8-sig").splitlines()
    nodes = {node["key"]: node for node in split["nodes"]}
    entries = {entry["toc_key"]: entry for entry in toc["entries"]}
    ordered = sorted(toc["entries"], key=lambda entry: entry["pdf_page"])
    next_page = {entry["toc_key"]: ordered[index + 1]["pdf_page"]
                 if index + 1 < len(ordered) else len(cache["pages"]) + 1
                 for index, entry in enumerate(ordered)}
    page_texts = {int(key): chinese(text) for key, text in cache["pages"].items()}
    results = []
    for block in proposal["blocks"]:
        owner_key = block["parent_node_key"]
        node = nodes[owner_key]
        if node["title"] != block["title"]:
            raise ValueError(f"Question owner title changed: {owner_key}")
        current = node
        while current.get("toc_key") is None:
            current = nodes[current["parent_key"]]
        toc_key = current["toc_key"]
        first_page = int(entries[toc_key]["pdf_page"])
        last_page = min(len(page_texts), int(next_page[toc_key]))
        candidate_pages = range(first_page, last_page + 1)
        for question in block["questions"]:
            start, end = question["start_line"], question["end_line"]
            if not node["start_line"] <= start <= end <= node["end_line"]:
                raise ValueError(f"Question outside owner: {owner_key} #{question['number']}")
            source_text = "\n".join(lines[start - 1:end])
            prose = re.sub(r"\$[^$]*\$", " ", source_text, flags=re.S)
            runs = sorted({chinese(part) for part in
                           re.split(r"[^\u4e00-\u9fff]+", prose)
                           if len(chinese(part)) >= 6}, key=len, reverse=True)
            evidence = None
            for phrase in runs[:40]:
                matches = [page for page in candidate_pages
                           if phrase in page_texts.get(page, "")]
                if matches:
                    evidence = {"phrase": phrase, "pdf_pages": matches}
                    break
            results.append({"owner_key": owner_key, "owner_title": block["title"],
                            "question_number": question["number"],
                            "source_lines": [start, end],
                            "toc_key": toc_key,
                            "expected_pdf_pages": [first_page, last_page],
                            "status": "pdf_text_corrob" if evidence else "visual_review_required",
                            "pdf_text_evidence": evidence})
    corroborated = sum(item["status"] == "pdf_text_corrob" for item in results)
    report = {"schema_version": 1, "stage": "question-atom-pdf-corroboration",
              "status": "passed" if corroborated == len(results) else "review_required",
              "source_sha256": source,
              "question_proposal_sha256": sha256(args.question_proposal),
              "pdf_text_cache_sha256": sha256(args.pdf_text_cache),
              "questions": len(results), "pdf_text_corrob": corroborated,
              "visual_review_required": len(results) - corroborated,
              "results": results}
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(json.dumps({key: report[key] for key in
                      ("status", "questions", "pdf_text_corrob", "visual_review_required")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
