#!/usr/bin/env python3
"""Stage 0 source intake triage and route classification for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from runtime_guard import contract


def _canvas_roles():
    return contract()["canvas"]

TEXTBOOK_CUES = re.compile(r"(?:教科书|电子课本|教材|必修|选择性必修|人教|北师大|苏教|湘教|沪教|思考|探究|观察|一般地)")
EXERCISE_CUES = re.compile(
    r"(?:必刷题|刷基础|刷提升|刷题|五三|53|题型[一二三四五六七八九十0-9]|同步讲义|同步练习|课时练|作业本|专题\d+|真题汇编|【单选题】|【解析】|【答案】|老唐说题|一数|培优|典例)"
)
EXAM_PAPER_CUES = re.compile(r"(?:试卷|真题卷|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷|验收卷)")

TEXTBOOK_FILENAME_STRONG = re.compile(r"(?:电子课本|教科书|教材)")
EXERCISE_FILENAME_STRONG = re.compile(r"(?:必刷题|刷题|题型|五三|53|同步练习|同步讲义|课时练|作业本|培优|专题|习题集|老唐说题|一数|讲义)")
EXAM_FILENAME_STRONG = re.compile(r"(?:试卷|真题|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷)")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _peek_docx_text(path: Path, limit: int = 12000) -> str:
    try:
        with zipfile.ZipFile(path) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        parts = [t.strip() for t in root.itertext() if t and t.strip()]
        return "\n".join(parts)[:limit]
    except Exception:
        return ""


def _peek_pdf_text(path: Path, limit: int = 12000) -> str:
    # Optional lightweight inspection using whichever PDF library is available locally.
    try:
        import fitz  # type: ignore

        chunks: list[str] = []
        with fitz.open(path) as doc:
            for page in doc[:6]:
                chunks.append(page.get_text("text"))
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit]
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        with contextlib.redirect_stderr(io.StringIO()):
            reader = PdfReader(str(path), strict=False)
            chunks = []
            for page in reader.pages[:6]:
                chunks.append(page.extract_text() or "")
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit]
    except Exception:
        return ""


def triage_source(source: Path, *, force_route: str | None = None) -> dict[str, Any]:
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Source does not exist: {source}")

    name_text = source.name
    sample_text = ""
    file_kind = "directory" if source.is_dir() else source.suffix.lower().lstrip(".")
    file_sha = _sha256_file(source) if source.is_file() else None

    if source.is_file():
        suf = source.suffix.lower()
        if suf in {".md", ".txt"}:
            sample_text = source.read_text(encoding="utf-8-sig", errors="ignore")[:12000]
        elif suf == ".docx":
            sample_text = _peek_docx_text(source)
        elif suf == ".pdf":
            sample_text = _peek_pdf_text(source)
    elif source.is_dir():
        mds = sorted(source.rglob("*.md"))[:5]
        sample_text = "\n".join(p.read_text(encoding="utf-8-sig", errors="ignore")[:2500] for p in mds)

    combined = f"{name_text}\n{sample_text}"
    tb_hits = len(TEXTBOOK_CUES.findall(combined))
    ex_hits = len(EXERCISE_CUES.findall(combined))
    exam_hits = len(EXAM_PAPER_CUES.findall(combined))

    strong_exam_name = bool(EXAM_FILENAME_STRONG.search(name_text))
    strong_ex_name = bool(EXERCISE_FILENAME_STRONG.search(name_text))
    strong_tb_name = bool(TEXTBOOK_FILENAME_STRONG.search(name_text))

    if force_route:
        route = force_route
    elif strong_exam_name and not strong_ex_name:
        route = "exam-paper"
    elif strong_ex_name:
        # Exercise/supplementary book filenames take strict precedence over publisher/grade tokens like "必修"/"人教"
        route = "exercise-question-type"
    elif exam_hits >= 2 and exam_hits >= ex_hits and not strong_tb_name:
        route = "exam-paper"
    elif ex_hits >= 3 and ex_hits > tb_hits:
        route = "exercise-question-type"
    elif tb_hits >= 2 and ex_hits >= 4:
        route = "hybrid-review-required"
    elif strong_tb_name or (tb_hits >= 2 and ex_hits == 0):
        route = "textbook-knowledge"
    elif ex_hits >= 1 and tb_hits == 0:
        route = "exercise-question-type"
    else:
        # Never blindly default ambiguous/opaque sources to textbook-knowledge (protects Canvas red line)
        route = "review-required"

    if route == "textbook-knowledge":
        upstream_agent = "book-llmwiki-chunks-agent"
        canvas_eligible = True
    elif route == "exercise-question-type":
        upstream_agent = "question-type-graph-agent"
        canvas_eligible = False
    elif route == "exam-paper":
        upstream_agent = "exam-paper-parser-agent"
        canvas_eligible = False
    else:
        upstream_agent = "review-required"
        canvas_eligible = False

    return {
        "schema_version": "orchestrator-triage/v1",
        "source_path": str(source),
        "file_kind": file_kind,
        "source_sha256": file_sha,
        "sample_inspected": bool(sample_text.strip()),
        "signals": {
            "textbook_cue_hits": tb_hits,
            "exercise_cue_hits": ex_hits,
            "exam_paper_cue_hits": exam_hits,
            "strong_textbook_filename": strong_tb_name,
            "strong_exercise_filename": strong_ex_name,
            "strong_exam_filename": strong_exam_name,
        },
        "route": route,
        "dispatch_plan": {
            "stage1_upstream_agent": upstream_agent,
            "stage3_linker_agent": "mathmap-linker-agent",
            "stage5_curator_agent": "mathmap-curator-agent",
            "stage7_beautifier_agent": "mathmap-beautifier-agent",
            "beautifier_enabled_by_default": False,
            "canvas_eligible": canvas_eligible,
            "canvas_owner": _canvas_roles()["source_creator"] if canvas_eligible else "prohibited-non-knowledge",
            "canvas_migrator": _canvas_roles()["source_migrator"] if canvas_eligible else None,
            "master_canvas_owner": _canvas_roles()["master_fuser"] if canvas_eligible else None,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--force-route",
        choices=["textbook-knowledge", "exercise-question-type", "exam-paper", "hybrid-review-required", "review-required"],
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = triage_source(args.source, force_route=args.force_route)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
