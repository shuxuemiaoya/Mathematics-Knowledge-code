#!/usr/bin/env python3
"""Build a source-only, exception-first review plan for unreviewed lessons.

This is a navigation artifact. Candidate ranges and page estimates never approve
OCR corrections, semantic boundaries, or lesson-flow decisions.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import re
import zipfile
from collections import Counter
from pathlib import Path


HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
EXAMPLE = re.compile(r"^例\s*(\d+)(?!\s*的|的|还)(?:\s|[^\d])")
SUBSECTION = re.compile(r"^\d+\.\d+\.\d+\b")
NUMBERED_TOPIC = re.compile(r"^(\d+)\.\s+\S")
QUESTION = re.compile(r"^\d+[.．、]\s*(?:（|\(|\S)")
SPLIT_DIGITS = re.compile(r"(?<!\d)\d(?:\s+\d)+(?!\d)")
FALSE_HEADING = re.compile(r"^(?:[●•·\s]+|人民教育出版社|普通高中教科书)$")
FUNCTIONAL = {"思考", "探究", "观察", "归纳", "练习", "复习巩固", "综合运用", "拓广探索"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def image_page_lookup(archives: list[Path]) -> dict[str, int]:
    pages_seen = 0
    result = {}
    for archive in archives:
        with zipfile.ZipFile(archive) as zf:
            name = next(name for name in zf.namelist() if name.endswith("_content_list_v2.json"))
            pages = json.loads(zf.read(name))
            for offset, page in enumerate(pages, pages_seen + 1):
                for element in page:
                    source = element.get("content", {}).get("image_source", {})
                    if isinstance(source, dict) and source.get("path"):
                        result[Path(source["path"]).name] = offset
            pages_seen += len(pages)
    return result


def page_estimate(line: int, source_range: list[int], page_window: list[int],
                  image_anchors: list[tuple[int, int]]) -> int:
    """A navigation estimate, not evidence of the actual printed page."""
    first, last = source_range
    page_first, exclusive_end = page_window
    if image_anchors:
        positions = [entry[0] for entry in image_anchors]
        index = bisect.bisect_left(positions, line)
        left = image_anchors[index - 1] if index else (first, page_first)
        right = image_anchors[index] if index < len(image_anchors) else (last, exclusive_end - 1)
        if left[0] == right[0]:
            return left[1]
        fraction = (line - left[0]) / (right[0] - left[0])
        return max(page_first, min(exclusive_end - 1,
                                   round(left[1] + fraction * (right[1] - left[1]))))
    fraction = (line - first) / max(1, last - first + 1)
    return min(exclusive_end - 1, page_first + int(fraction * (exclusive_end - page_first)))


def make_plan(queue: dict, proposal: dict, lines: list[str], image_pages: dict[str, int]) -> dict:
    if queue["input_markdown_sha256"] != proposal["input_markdown_sha256"]:
        raise ValueError("OCR Markdown digest mismatch")
    if queue["split_manifest_sha256"] != proposal["split_manifest_sha256"]:
        raise ValueError("Split manifest digest mismatch")
    pending = []
    for lesson in queue["lessons"]:
        if lesson["reviewed_entire_lesson"]:
            continue
        start, end = lesson["source_lines"]
        window = lesson["pdf_review_window_1_based"]
        if not window:
            raise ValueError(f"No PDF page window for {lesson['title']}")
        anchors = []
        anomalies = []
        numbered_topics: dict[str, list[tuple[int, int]]] = {}
        example_numbers = []
        image_lines = []
        for line_no in range(start, end + 1):
            content = lines[line_no - 1].strip()
            if not content:
                continue
            if "![" in content:
                image_lines.append(line_no)
            heading = HEADING.match(content)
            if heading:
                title = heading.group(2).strip()
                if FALSE_HEADING.fullmatch(title):
                    anomalies.append({"kind": "ocr_false_heading", "line": line_no,
                                      "text": title, "action": "auto_excluded"})
                else:
                    role = ("subsection" if SUBSECTION.match(title) else
                            "functional" if title in FUNCTIONAL else
                            "heading")
                    anchors.append({"line": line_no, "role": role, "text": title})
                    topic = NUMBERED_TOPIC.match(title)
                    if topic and not SUBSECTION.match(title):
                        parent = next((a["text"] for a in reversed(anchors[:-1])
                                       if a["role"] == "subsection"), lesson["number"])
                        numbered_topics.setdefault(parent, []).append((int(topic.group(1)), line_no))
            else:
                example = EXAMPLE.match(content)
                if example:
                    example_numbers.append((int(example.group(1)), line_no))
                    anchors.append({"line": line_no, "role": "worked_example",
                                    "text": content[:150]})
                elif re.match(r"^例\s*\d+\s*(?:的|还)", content):
                    anomalies.append({"kind": "example_continuation_not_new_example",
                                      "line": line_no, "text": content[:130], "action": "auto_classified"})
            if re.match(r"^\d+\.\s+\d+\s*(?:\^|\\|[=<>+*/-])", content):
                anomalies.append({"kind": "possible_split_decimal", "line": line_no,
                                  "text": content[:130], "action": "check_pdf"})
            if SPLIT_DIGITS.search(content) and ("\\" in content or "$" in content):
                anomalies.append({"kind": "math_numeric_spacing", "line": line_no,
                                  "text": content[:130], "action": "check_pdf"})
            if content.count("$") % 2 and "$$" not in content and not content.endswith("\\"):
                anomalies.append({"kind": "possible_unbalanced_math", "line": line_no,
                                  "text": content[:130], "action": "check_pdf"})
        for parent, topics in numbered_topics.items():
            nums = [n for n, _ in topics]
            if nums != list(range(1, len(nums) + 1)):
                anomalies.append({"kind": "numbered_topic_gap", "line": topics[0][1],
                                  "text": f"{parent}: {nums}", "action": "check_pdf"})
        if example_numbers:
            nums = [n for n, _ in example_numbers]
            if nums != list(range(1, len(nums) + 1)):
                anomalies.append({"kind": "worked_example_sequence", "line": example_numbers[0][1],
                                  "text": str(nums), "action": "check_pdf"})
        # Candidate intervals are complete and disjoint; their semantics remain unapproved.
        blocks = []
        for index, anchor in enumerate(anchors):
            block_end = anchors[index + 1]["line"] - 1 if index + 1 < len(anchors) else end
            blocks.append({**anchor, "end_line": block_end})
        if not blocks or blocks[0]["line"] != start or blocks[-1]["end_line"] != end:
            anomalies.append({"kind": "candidate_coverage_gap", "line": start,
                              "text": lesson["title"], "action": "check_source"})
        questions = []
        for block in proposal["blocks"]:
            b_start, b_end = block["source_lines"]
            if start <= b_start and b_end <= end:
                questions.append({"title": block["title"], "source_lines": block["source_lines"],
                                  "questions": [{"number": q["number"], "source_lines":
                                                 [q["start_line"], q["end_line"]]}
                                                for q in block["questions"]]})
        image_anchors = []
        for number in image_lines:
            match = re.search(r"!\[[^]]*\]\(([^)]+)\)", lines[number - 1])
            if match:
                page = image_pages.get(Path(match.group(1)).name)
                if page is not None:
                    image_anchors.append((number, page))
        for anomaly in anomalies:
            anomaly["pdf_page_estimate_1_based"] = page_estimate(anomaly["line"],
                                                                    lesson["source_lines"], window,
                                                                    image_anchors)
        pending.append({"title": lesson["title"], "number": lesson["number"],
                        "source_lines": lesson["source_lines"], "pdf_review_window_1_based": window,
                        "reviewed_entire_lesson": False, "candidate_blocks": blocks,
                        "exercise_question_candidates": questions, "image_reference_lines": image_lines,
                        "anomalies": anomalies})
    return {"schema_version": 1, "status": "candidate_only", "source_basis": "original PDF MinerU OCR",
            "source_sha256": queue["source_sha256"],
            "input_markdown_sha256": queue["input_markdown_sha256"],
            "split_manifest_sha256": queue["split_manifest_sha256"], "lessons": pending}


def render(plan: dict) -> str:
    result = ["# 原 PDF 批量异常复核", "",
              "此文件仅给出 OCR 候选区间和需查原 PDF 的异常，全部保持待审。估计页码仅用于定位；以原 PDF 实页为准。", "",
              f"原 PDF SHA-256：`{plan['source_sha256']}`。", ""]
    for lesson in plan["lessons"]:
        counts = Counter(a["role"] for a in lesson["candidate_blocks"])
        q_count = sum(len(q["questions"]) for q in lesson["exercise_question_candidates"])
        page_checks = sorted({a["pdf_page_estimate_1_based"] for a in lesson["anomalies"]
                              if a["action"] == "check_pdf"})
        result += [f"## {lesson['title']}", "",
                   f"PDF {lesson['pdf_review_window_1_based'][0]}–{lesson['pdf_review_window_1_based'][1]-1} 页；"
                   f"正文 L{lesson['source_lines'][0]}–L{lesson['source_lines'][1]}。",
                   f"候选区间 {len(lesson['candidate_blocks'])}：小节 {counts['subsection']}、"
                   f"功能块 {counts['functional']}、例题 {counts['worked_example']}；"
                   f"习题大题 {q_count}；配图引用 {len(lesson['image_reference_lines'])}。",
                   f"公式与编号异常聚合为约 {len(page_checks)} 个 PDF 页位：{', '.join(map(str, page_checks)) or '无'}。", ""]
        if lesson["anomalies"]:
            result += ["### 定点核对", ""]
            for anomaly in sorted(lesson["anomalies"], key=lambda x: (x["action"] != "check_pdf", x["line"])):
                result.append(f"- {anomaly['action']} · 约 PDF {anomaly['pdf_page_estimate_1_based']} 页"
                              f" · L{anomaly['line']} · {anomaly['kind']} · {anomaly['text']}")
            result.append("")
        result += ["### 源文边界候选", ""]
        for block in lesson["candidate_blocks"]:
            if block["role"] in {"subsection", "worked_example"} or block["text"].startswith("习题"):
                result.append(f"- L{block['line']}–L{block['end_line']} · {block['role']} · {block['text']}")
        result.append("")
    return "\n".join(result)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review-queue", type=Path, required=True)
    parser.add_argument("--question-proposal", type=Path, required=True)
    parser.add_argument("--formatted-markdown", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-pack", type=Path, required=True)
    parser.add_argument("--mineru-zip", type=Path, action="append", required=True)
    args = parser.parse_args()
    queue = json.loads(args.review_queue.read_text(encoding="utf-8"))
    proposal = json.loads(args.question_proposal.read_text(encoding="utf-8"))
    if digest(args.formatted_markdown) != queue["input_markdown_sha256"]:
        raise ValueError("Source OCR Markdown changed")
    lines = args.formatted_markdown.read_text(encoding="utf-8-sig").splitlines()
    plan = make_plan(queue, proposal, lines, image_page_lookup(args.mineru_zip))
    atomic_write(args.output, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    atomic_write(args.review_pack, render(plan))
    print(json.dumps({"pending_lessons": len(plan["lessons"]),
                      "candidate_blocks": sum(len(x["candidate_blocks"]) for x in plan["lessons"]),
                      "question_candidates": sum(sum(len(b["questions"]) for b in x["exercise_question_candidates"])
                                                 for x in plan["lessons"]),
                      "anomalies": Counter(a["kind"] for x in plan["lessons"] for a in x["anomalies"])},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
