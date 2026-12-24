#!/usr/bin/env python3
"""Stage 0 source intake triage, multi-subject detection, and independent-vs-cooperative routing."""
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
    r"(?:必刷题|刷基础|刷提升|刷题|五三|53|题型[一二三四五六七八九十0-9]|同步练习|课时练|作业本|专题\d+|真题汇编|【单选题】|【解析】|【答案】|老唐说题|一数|培优|典例|练习帮)"
)
HYBRID_KNOWLEDGE_CUES = re.compile(
    r"(?:教材帮|全解|王后雄|重难点手册|图解课标要点|必备知识解读|学思用·典例详解|辨析比较|特别提醒|知识点\s*\d+|考点\s*\d+|解题通法|知识清单)"
)
PAPER_CUES = re.compile(
    r"(?:\bAbstract\b|\bIntroduction\b|\bTheorem\b|\bLemma\b|\bCorollary\b|\bProof\b|\bReferences\b|arXiv:|DOI[:：]|摘要\s*[:：]|关键词\s*[:：]|引言|参考文献|基金项目)",
    re.IGNORECASE,
)
EXAM_PAPER_CUES = re.compile(r"(?:试卷|真题卷|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷|验收卷)")

TEXTBOOK_FILENAME_STRONG = re.compile(r"(?:电子课本|教科书|课本)")
HYBRID_FILENAME_STRONG = re.compile(r"(?:教材帮|全解|王后雄|重难点手册|同步讲义|讲义)")
EXERCISE_FILENAME_STRONG = re.compile(r"(?:必刷题|刷题|题型|五三|53|同步练习|课时练|作业本|培优|专题|习题集|老唐说题|一数)")
PAPER_FILENAME_STRONG = re.compile(r"(?:论文|preprint|arxiv|thesis|dissertation|monograph|专著)", re.IGNORECASE)
EXAM_FILENAME_STRONG = re.compile(r"(?:试卷|真题|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷)")

SUBJECT_CUES = {
    "physics": re.compile(r"(?:物理|牛顿|力学|加速度|电磁感应|电场|磁场|电路|热力学|光学|动能|动量|折射率|实验器材|参考系)"),
    "chemistry": re.compile(r"(?:化学|物质的量|摩尔|氧化还原|离子方程式|化学平衡|有机化学|晶体|元素周期|酸碱|反应热|焓变)"),
    "biology": re.compile(r"(?:生物|细胞|遗传|基因|减数分裂|光合作用|呼吸作用|神经调节|生态系统|染色体|DNA|RNA)"),
    "math": re.compile(r"(?:数学|向量|函数|导数|三角|概率|统计|数列|几何|不等式|复数|集合|方程|命题)"),
}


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


def _peek_pdf_meta(path: Path, limit: int = 12000) -> tuple[str, int | None, bool]:
    try:
        import fitz  # type: ignore

        chunks: list[str] = []
        multi_col = False
        with fitz.open(path) as doc:
            pages = len(doc)
            for page in doc[:6]:
                chunks.append(page.get_text("text"))
                blocks = page.get_text("blocks")
                w = page.rect.width or 1.0
                left_n = sum(1 for b in blocks if b[2] < w * 0.68 and (b[2] - b[0]) < w * 0.62)
                right_n = sum(1 for b in blocks if b[0] > w * 0.55 and (b[2] - b[0]) < w * 0.45)
                if left_n >= 2 and right_n >= 1:
                    multi_col = True
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit], pages, multi_col
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        with contextlib.redirect_stderr(io.StringIO()):
            reader = PdfReader(str(path), strict=False)
            pages = len(reader.pages)
            chunks = []
            for page in reader.pages[:6]:
                chunks.append(page.extract_text() or "")
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit], pages, False
    except Exception:
        return "", None, False


def detect_subject(combined_text: str, explicit_subject: str | None = None) -> tuple[str, dict[str, int]]:
    counts = {subj: len(pat.findall(combined_text)) for subj, pat in SUBJECT_CUES.items()}
    if explicit_subject:
        return explicit_subject, counts
    best = max(counts.items(), key=lambda item: item[1])
    if best[1] > 0 and list(counts.values()).count(best[1]) == 1:
        return best[0], counts
    return "unknown", counts


def triage_source(
    source: Path,
    *,
    force_route: str | None = None,
    explicit_subject: str | None = None,
) -> dict[str, Any]:
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Source does not exist: {source}")

    name_text = source.name
    sample_text = ""
    page_count: int | None = None
    multi_column_detected = False
    file_kind = "directory" if source.is_dir() else source.suffix.lower().lstrip(".")
    file_sha = _sha256_file(source) if source.is_file() else None

    if source.is_file():
        suf = source.suffix.lower()
        if suf in {".md", ".txt"}:
            sample_text = source.read_text(encoding="utf-8-sig", errors="ignore")[:12000]
        elif suf == ".docx":
            sample_text = _peek_docx_text(source)
        elif suf == ".pdf":
            sample_text, page_count, multi_column_detected = _peek_pdf_meta(source)
    elif source.is_dir():
        mds = sorted(source.rglob("*.md"))[:5]
        sample_text = "\n".join(p.read_text(encoding="utf-8-sig", errors="ignore")[:2500] for p in mds)

    combined = f"{name_text}\n{sample_text}"
    tb_hits = len(TEXTBOOK_CUES.findall(combined))
    ex_hits = len(EXERCISE_CUES.findall(combined))
    hy_hits = len(HYBRID_KNOWLEDGE_CUES.findall(combined))
    paper_hits = len(PAPER_CUES.findall(combined))
    exam_hits = len(EXAM_PAPER_CUES.findall(combined))

    strong_exam_name = bool(EXAM_FILENAME_STRONG.search(name_text))
    strong_hy_name = bool(HYBRID_FILENAME_STRONG.search(name_text))
    strong_ex_name = bool(EXERCISE_FILENAME_STRONG.search(name_text))
    strong_tb_name = bool(TEXTBOOK_FILENAME_STRONG.search(name_text))
    strong_paper_name = bool(PAPER_FILENAME_STRONG.search(name_text))

    title_subjects = [key for key, label in (("math", "数学"), ("physics", "物理"), ("chemistry", "化学"),
                                              ("biology", "生物")) if label in name_text]
    title_subject = title_subjects[0] if len(title_subjects) == 1 else None
    subject, subject_hits = detect_subject(combined, explicit_subject=explicit_subject or title_subject)

    if force_route:
        route = force_route
    elif strong_exam_name and not strong_ex_name and not strong_hy_name:
        route = "exam-paper"
    elif strong_hy_name and not strong_ex_name:
        route = "cooperative-hybrid"
    elif strong_ex_name:
        # Pure exercise/question banks (e.g. 必刷题/五三) route independently to QTG
        route = "exercise-question-type"
    elif strong_paper_name or (paper_hits >= 3 and ex_hits <= 1):
        route = "paper-monograph"
    elif exam_hits >= 2 and exam_hits >= ex_hits and not strong_tb_name:
        route = "exam-paper"
    elif hy_hits >= 2 and ex_hits >= 2:
        route = "cooperative-hybrid"
    elif ex_hits >= 3 and ex_hits > tb_hits and hy_hits == 0:
        route = "exercise-question-type"
    elif tb_hits >= 2 and ex_hits >= 4:
        route = "cooperative-hybrid"
    elif strong_tb_name or (tb_hits >= 2 and ex_hits == 0):
        route = "textbook-knowledge"
    elif ex_hits >= 1 and tb_hits == 0 and hy_hits == 0:
        route = "exercise-question-type"
    elif (source.suffix.lower() == ".pdf") and (not sample_text.strip()) and ("教材" in name_text or "必修" in name_text):
        route = "textbook-knowledge"
    else:
        route = "review-required"

    if route == "textbook-knowledge":
        genre = "textbook"
        collaboration_mode = "independent"
        upstream_agent = "book-llmwiki-chunks-agent"
        partner_agent = None
        canvas_eligible = True
    elif route == "paper-monograph":
        genre = "paper-monograph"
        collaboration_mode = "independent"
        upstream_agent = "book-llmwiki-chunks-agent"
        partner_agent = None
        canvas_eligible = True
    elif route == "exercise-question-type":
        genre = "exercise-only"
        collaboration_mode = "independent"
        upstream_agent = "question-type-graph-agent"
        partner_agent = None
        canvas_eligible = False
    elif route == "cooperative-hybrid":
        genre = "workbook-hybrid"
        collaboration_mode = "cooperative"
        upstream_agent = "question-type-graph-agent"
        partner_agent = "book-llmwiki-chunks-agent"
        canvas_eligible = False
        multi_column_detected = multi_column_detected or ("教材帮" in name_text or hy_hits >= 1)
    elif route == "exam-paper":
        genre = "exam-paper"
        collaboration_mode = "independent"
        upstream_agent = "exam-paper-parser-agent"
        partner_agent = None
        canvas_eligible = False
    else:
        genre = "unknown"
        collaboration_mode = "review-required"
        upstream_agent = "review-required"
        partner_agent = None
        canvas_eligible = False

    return {
        "schema_version": "orchestrator-triage/v2",
        "source_path": str(source),
        "file_kind": file_kind,
        "page_count": page_count,
        "source_sha256": file_sha,
        "sample_inspected": bool(sample_text.strip()),
        "subject": subject,
        "subject_signal_hits": subject_hits,
        "document_genre": genre,
        "collaboration_mode": collaboration_mode,
        "layout": {
            "multi_column_detected": multi_column_detected,
            "recommended_bbox_reflow": bool(multi_column_detected and file_kind == "pdf"),
        },
        "signals": {
            "textbook_cue_hits": tb_hits,
            "exercise_cue_hits": ex_hits,
            "hybrid_knowledge_cue_hits": hy_hits,
            "paper_cue_hits": paper_hits,
            "exam_paper_cue_hits": exam_hits,
            "strong_textbook_filename": strong_tb_name,
            "strong_hybrid_filename": strong_hy_name,
            "strong_exercise_filename": strong_ex_name,
            "strong_paper_filename": strong_paper_name,
            "strong_exam_filename": strong_exam_name,
        },
        "route": route,
        "dispatch_plan": {
            "collaboration_mode": collaboration_mode,
            "stage1_upstream_agent": upstream_agent,
            "stage1_partner_agent": partner_agent,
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
    parser.add_argument("--subject", help="Override detected subject key (e.g. math, physics, chemistry)")
    parser.add_argument(
        "--force-route",
        choices=[
            "textbook-knowledge",
            "exercise-question-type",
            "cooperative-hybrid",
            "paper-monograph",
            "exam-paper",
            "hybrid-review-required",
            "review-required",
        ],
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = triage_source(args.source, force_route=args.force_route, explicit_subject=args.subject)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
