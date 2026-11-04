#!/usr/bin/env python3
"""Build source-bound review packs from the current PDF OCR, without approving splits.

The output is a navigation aid. It never changes a split or lesson-flow decision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter
from pathlib import Path


SECTION_RE = re.compile(r"^(\d+\.\d+)\b")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$")
QUESTION_RE = re.compile(r"^(\d{1,2})[.．、]\s*(?:（|\(|\S)")
SPLIT_DECIMAL_RE = re.compile(r"^\d+\.\s+\d+\s*(?:\^|\\|[=<>+*/-])")
EXAMPLE_RE = re.compile(r"^例\s*\d+")
FUNCTION_RE = re.compile(r"^(一般地|我们把|称为|由此可得|可以得到|因此|所以|定义|性质|定理)")
EXERCISE_RE = re.compile(r"^习题\s*\d+(?:\.\d+)+")
PRACTICE_RE = re.compile(r"^练习(?:\s*\d+)?$")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path: Path, value: dict) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def element_text(element: dict) -> str:
    pieces = []
    for value in element.get("content", {}).values():
        if isinstance(value, list):
            pieces.extend(item.get("content", "") for item in value if isinstance(item, dict))
    return " ".join(str(piece) for piece in pieces)


def ocr_pages(archives: list[Path]) -> list[list[dict]]:
    pages = []
    for archive in archives:
        with zipfile.ZipFile(archive) as zf:
            names = [name for name in zf.namelist() if name.endswith("_content_list_v2.json")]
            if len(names) != 1:
                raise ValueError(f"Expected one page list in {archive}")
            part = json.loads(zf.read(names[0]))
            if not isinstance(part, list):
                raise ValueError(f"Invalid page list in {archive}")
            pages.extend(part)
    return pages


def page_for_section(pages: list[list[dict]], number: str) -> list[int]:
    pattern = re.compile(r"^" + re.escape(number) + r"(?:\s|$|\\)")
    return [
        index
        for index, page in enumerate(pages, 1)
        if any(element.get("type") == "title" and pattern.match(element_text(element).strip()) for element in page)
    ]


def page_for_chapter_summary(pages: list[list[dict]]) -> list[int]:
    return [
        index
        for index, page in enumerate(pages, 1)
        if any(element.get("type") == "title" and element_text(element).strip() == "小结"
               for element in page)
    ]


def cues_for_range(lines: list[str], start: int, end: int) -> tuple[list[dict], list[dict]]:
    cues = []
    findings = []
    active_questions: list[int] = []
    active_kind = None
    active_start = None

    def close_question_block() -> None:
        nonlocal active_questions, active_kind, active_start
        if active_questions and active_questions != list(range(1, max(active_questions) + 1)):
            findings.append({
                "kind": "question_sequence",
                "line": active_start,
                "block": active_kind,
                "observed": active_questions,
            })
        active_questions = []
        active_kind = None
        active_start = None

    for line_no in range(start, end + 1):
        content = lines[line_no - 1].strip()
        if not content:
            continue
        heading = HEADING_RE.match(content)
        kind = None
        if heading:
            title = heading.group(1).strip()
            if EXERCISE_RE.match(title) or PRACTICE_RE.match(title):
                close_question_block()
                active_kind = "exercise" if EXERCISE_RE.match(title) else "practice"
                active_start = line_no
            elif active_kind and title not in {"复习巩固", "综合运用", "拓广探索"}:
                close_question_block()
            kind = "heading"
        elif EXAMPLE_RE.match(content):
            kind = "example"
        elif FUNCTION_RE.match(content):
            kind = "definition_or_conclusion"
        elif SPLIT_DECIMAL_RE.match(content):
            findings.append({"kind": "possible_split_decimal", "line": line_no,
                             "text": content[:160]})
        else:
            question = QUESTION_RE.match(content)
            if question and active_kind:
                active_questions.append(int(question.group(1)))
                kind = "question"
        if kind:
            cues.append({"line": line_no, "kind": kind, "text": content[:220]})
        # This is an OCR signal for review, not an automatic formula correction.
        if content.count("$") % 2 and "$$" not in content and not content.endswith("\\"):
            findings.append({"kind": "possible_unbalanced_math", "line": line_no})
    close_question_block()
    return cues, findings


def build_queue(markdown: Path, split_path: Path, flow_path: Path, archives: list[Path]) -> dict:
    split = json.loads(split_path.read_text(encoding="utf-8"))
    flow = json.loads(flow_path.read_text(encoding="utf-8"))
    markdown_sha = sha(markdown)
    if split.get("input_markdown_sha256") != markdown_sha or flow.get("input_markdown_sha256") != markdown_sha:
        raise ValueError("Formatted Markdown identity mismatch")
    if flow.get("split_manifest_sha256") != sha(split_path):
        raise ValueError("Split manifest changed after lesson-flow planning")
    if flow.get("source_sha256") != split.get("source_sha256"):
        raise ValueError("PDF source identity mismatch")

    lines = markdown.read_text(encoding="utf-8-sig").splitlines()
    pages = ocr_pages(archives)
    summary_pages = page_for_chapter_summary(pages)
    lessons = []
    for lesson in flow["lessons"]:
        title = lesson["title"]
        match = SECTION_RE.match(title)
        if not match:
            continue
        number = match.group(1)
        page_hits = page_for_section(pages, number)
        cues, findings = cues_for_range(lines, lesson["start_line"], lesson["end_line"])
        if len(page_hits) != 1:
            findings.insert(0, {"kind": "ambiguous_pdf_start", "pages": page_hits})
        lessons.append({
            "title": title,
            "number": number,
            "node_key": lesson["node_key"],
            "source_lines": [lesson["start_line"], lesson["end_line"]],
            "pdf_start_page_1_based": page_hits[0] if len(page_hits) == 1 else None,
            "reviewed_entire_lesson": lesson.get("reviewed_entire_lesson") is True,
            "cues": cues,
            "findings": findings,
        })
    for index, item in enumerate(lessons):
        start_page = item["pdf_start_page_1_based"]
        following_candidates = [other["pdf_start_page_1_based"] for other in lessons[index + 1:]
                                if other["pdf_start_page_1_based"] is not None]
        if start_page is not None:
            following_candidates.extend(page for page in summary_pages if page > start_page)
        following = min(following_candidates) if following_candidates else None
        item["pdf_review_window_1_based"] = (
            [start_page, following] if start_page and following
            else None
        )
        item["priority"] = len(item["findings"]) + (0 if item["reviewed_entire_lesson"] else 5)

    return {
        "schema_version": 1,
        "purpose": "PDF-only navigation and exception review; no decisions approved",
        "source_sha256": split["source_sha256"],
        "input_markdown_sha256": markdown_sha,
        "split_manifest_sha256": sha(split_path),
        "lesson_flow_manifest_sha256": sha(flow_path),
        "pdf_page_count": len(pages),
        "lessons": lessons,
    }


def render_review_pack(queue: dict) -> str:
    lines = ["# 原 PDF 批量复核导航", "",
             "此文档仅列候选边界和异常；不代表章节已审查或拆分获批。页窗右端为下一节/小结起始页，不属于本节。", "",
             f"原 PDF SHA-256：`{queue['source_sha256']}`；共 {queue['pdf_page_count']} 页。", ""]
    for lesson in queue["lessons"]:
        if lesson["reviewed_entire_lesson"]:
            continue
        window = lesson["pdf_review_window_1_based"]
        pages = f"PDF {window[0]}–{window[1] - 1} 页" if window else "PDF 页码待核对"
        counts = Counter(cue["kind"] for cue in lesson["cues"])
        lines.extend([
            f"## {lesson['title']}", "",
            f"{pages}；Markdown 第 {lesson['source_lines'][0]}–{lesson['source_lines'][1]} 行。",
            f"候选：标题 {counts['heading']}、例题 {counts['example']}、大题 {counts['question']}。", "",
        ])
        for finding in lesson["findings"]:
            lines.append(f"- ⚠ {finding['kind']}：第 {finding.get('line', '?')} 行，{finding.get('text', '')}")
        if lesson["findings"]:
            lines.append("")
        for cue in lesson["cues"]:
            if cue["kind"] in {"heading", "example", "question"}:
                lines.append(f"- L{cue['line']} [{cue['kind']}] {cue['text']}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--formatted-markdown", type=Path, required=True)
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--lesson-flow-manifest", type=Path, required=True)
    parser.add_argument("--mineru-zip", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-pack", type=Path)
    args = parser.parse_args()
    queue = build_queue(args.formatted_markdown, args.split_manifest,
                        args.lesson_flow_manifest, args.mineru_zip)
    atomic_json(args.output, queue)
    if args.review_pack:
        temp = args.review_pack.with_suffix(args.review_pack.suffix + ".tmp")
        temp.write_text(render_review_pack(queue), encoding="utf-8")
        temp.replace(args.review_pack)
    pending = [item for item in queue["lessons"] if not item["reviewed_entire_lesson"]]
    print(json.dumps({"pdf_pages": queue["pdf_page_count"], "lessons": len(queue["lessons"]),
                      "pending_lessons": len(pending), "pending_findings": sum(len(i["findings"]) for i in pending)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
