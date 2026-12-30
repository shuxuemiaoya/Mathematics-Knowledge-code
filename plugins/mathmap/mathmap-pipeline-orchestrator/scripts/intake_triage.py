#!/usr/bin/env python3
"""Stage 0 source intake triage: 3-axis (subject x knowledge x question) classification and layered LLM review."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGINS_DIR = SCRIPTS_DIR.parents[1]
for _p in (SCRIPTS_DIR, PLUGINS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from runtime_guard import contract
from subject_profiles import subject_keys, subject_profile


def _canvas_roles() -> dict[str, Any]:
    return contract()["canvas"]


CONCRETE_ROUTES = (
    "textbook-knowledge",
    "paper-monograph",
    "summary-knowledge",
    "cooperative-hybrid",
    "exercise-question-type",
    "exam-paper",
)

ALL_FORCE_ROUTES = CONCRETE_ROUTES + ("hybrid-review-required", "review-required")

# ---------------------------------------------------------------------------
# Axis 1: Subject detection cues (core exclusive terms vs shared math tools)
# ---------------------------------------------------------------------------
SUBJECT_FILENAME_PATTERNS: dict[str, re.Pattern[str]] = {
    "math": re.compile(r"(?:数学|高数|微积分|线性代数|概率论|\bmath(?:ematics)?\b)", re.IGNORECASE),
    "physics": re.compile(r"(?:物理|力学|电磁学|光学|热学|\bphysics\b)", re.IGNORECASE),
    "chemistry": re.compile(r"(?:化学|有机化学|无机化学|物理化学|\bchemistry\b)", re.IGNORECASE),
    "biology": re.compile(r"(?:生物|生物学|\bbiology\b)", re.IGNORECASE),
}

SUBJECT_CORE_BODY_PATTERNS: dict[str, re.Pattern[str]] = {
    "physics": re.compile(
        r"(?:物理|牛顿|力学|加速度|电磁感应|电场|磁场|电路|热力学|光学|动能|动量|折射率|实验器材|参考系|"
        r"摩擦力|安培力|楞次定律|万有引力|机械能|简谐运动|匀变速|受力分析|静电力|欧姆定律|电阻|电压|电流|惯性|功和功率)"
    ),
    "chemistry": re.compile(
        r"(?:化学|物质的量|摩尔|氧化还原|离子方程式|化学方程式|化学平衡|有机化学|晶体|元素周期|酸碱|反应热|"
        r"焓变|滴定|催化剂|电子排布|电离|水解|原电池|电解池|同分异构|官能团|沉淀溶解|金属钠|氢氧化钠|氯气|电解质|化学键|钠与氧气)"
    ),
    "biology": re.compile(
        r"(?:生物|细胞|遗传|基因|减数分裂|光合作用|呼吸作用|神经调节|生态系统|染色体|DNA|RNA|"
        r"有丝分裂|稳态|激素|免疫|种群|群落|酶的活性|ATP|孟德尔|伴性遗传|转录|翻译|核糖体|叶绿体|线粒体)"
    ),
    "math": re.compile(
        r"(?:数学|复数|数列|等差数列|等比数列|圆锥曲线|椭圆|双曲线|抛物线|立体几何|空间向量|平面向量|"
        r"二项式定理|排列组合|导数的几何意义|充要条件|全称量词|存在量词|集合|子集|真子集|交集|并集|补集|"
        r"不等式|三角恒等变换|解三角形|随机变量|正态分布|直线斜率|倾斜角|圆的方程|指数函数|对数函数|幂函数|奇偶性|单调性)"
    ),
}

MATH_SHARED_TOOL_PATTERN = re.compile(r"(?:函数|向量|导数|三角|概率|统计|几何|方程|命题|斜率|坐标)")
GENERAL_SCIENCE_BODY_PATTERN = re.compile(
    r"(?:\bAbstract\b|\bIntroduction\b|\bMethods?\b|\bExperiments?\b|\bTransformer\b|\bAttention\b|"
    r"\bNeural\b|\bAlgorithm\b|\bDataset\b|\bReferences\b|arXiv:|DOI[:：]|摘要\s*[:：]|关键词\s*[:：]|参考文献)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Axis 2: Knowledge profile cues (summary vs explanatory vs auxiliary tips)
# ---------------------------------------------------------------------------
SUMMARY_STRONG_CUES = re.compile(
    r"(?:必备知识解读|图解课标要点|知识梳理|知识精讲|考点梳理|考点精讲|知识清单|重难点汇总|重难点手册|"
    r"教材知识全解|核心要点归纳|核心知识解读|辨析比较|狂K重点|基础过关·知识清单|知识总结|考点汇总|核心考点)"
)
SUMMARY_BLOCK_HEADINGS = re.compile(
    r"(?m)^\s*(?:#{1,4}\s*)?(?:【)?(?:知识点|考点|要点|核心知识)\s*[一二三四五六七八九十0-9]+"
)
SUMMARY_BRAND_BODY_CUES = re.compile(r"(?:教材帮|王后雄|教材完全解读)")

EXPLANATORY_TEXTBOOK_STRONG_CUES = re.compile(
    r"(?:普通高中教科书|义务教育教科书|教科书|人民教育出版社|章前图|本章小结|复习参考题|"
    r"阅读与思考|探究与发现|文献阅读与数学写作|信息技术应用|科学漫步|思考与讨论|科学视野|资料卡片|学与问)"
)
EXPLANATORY_TEACHING_CUES = re.compile(
    r"(?:情境引入|问题引入|思考与讨论|实验探究|科学探究|思考|探究|观察|一般地|"
    r"我们把.{0,16}(?:叫做|称为)|定义\s*[:：]|定理\s*[0-9一二三四五六七八九十]*|证明\s*[:：]|推论|公理)"
)

PAPER_BODY_CUES = re.compile(
    r"(?:\bAbstract\b|\bIntroduction\b|\bTheorem\b|\bLemma\b|\bCorollary\b|\bProof\b|\bReferences\b|"
    r"arXiv:|DOI[:：]|摘要\s*[:：]|关键词\s*[:：]|引言|参考文献|基金项目)",
    re.IGNORECASE,
)

# Question-level auxiliary modules (T/M/R/S): MUST NOT promote pure exercise banks to hybrid workbooks!
AUXILIARY_TIP_CUES = re.compile(
    r"(?:解题通法|特别提醒|方法点拨|易错警示|思路点拨|名师点评|规律总结|【易错点】|【反思】|【总结】|"
    r"方法帮|学审题|两头凑思维模型|母题探源|真题探源)"
)

# ---------------------------------------------------------------------------
# Axis 3: Question & exercise profile cues (worked examples + organization)
# ---------------------------------------------------------------------------
WORKED_EXAMPLE_CUES = re.compile(
    r"(?:(?<!比)(?<!举)例\s*\d+(?:-\d+)?|典例\s*[一二三四五六七八九十0-9]+|典型例题|学思用·典例详解|例题\s*[一二三四五六七八九十0-9]+)"
)
EXAM_STRUCT_HEADER_CUES = re.compile(
    r"(?:考试时间|考试用时|全卷满分|满分\s*\d+|本试卷共|注意事项|第[ⅠⅡI12]卷|评卷人|得分栏|考生务必|答题卡|绝密★启用前)"
)
EXAM_BIG_SECTION_CUES = re.compile(
    r"(?:[一二三四五]、\s*(?:单项选择|多项选择|单选|多选|选择|填空|解答|非选择|计算|实验)题)"
)
EXAM_BODY_TITLE_CUES = re.compile(
    r"(?:试卷|真题卷|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷|验收卷)"
)
BY_QUESTION_TYPE_CUES = re.compile(
    r"(?:题型\s*[一二三四五六七八九十0-9]+|考向\s*[一二三四五六七八九十0-9]+|命题点\s*[一二三四五六七八九十0-9]+|"
    r"角度\s*[一二三四五六七八九十0-9]+|类型\s*[一二三四五六七八九十0-9]+|突破点\s*[一二三四五六七八九十0-9]+|"
    r"微专题\s*[一二三四五六七八九十0-9]+|题型归纳|题型精讲|常考题型)"
)
BY_CHAPTER_EXERCISE_CUES = re.compile(
    r"(?:习题\s*\d+(?:\.\d+)?|复习参考题|课时作业|同步练习|随堂练习|随堂演练|课后练习|练一练|"
    r"分层训练|达标检测|基础过关|巩固练习|练习帮|刷基础|刷提升|刷易错|刷难关|变式训练|针对训练|"
    r"对点训练|真题演练|【单选题】|【多选题】|【填空题】|【解答题】|【答案】|【解析】|答案解析)"
)

# ---------------------------------------------------------------------------
# Filename-only channel cues (kept strictly separate from body cues)
# ---------------------------------------------------------------------------
TEXTBOOK_FILENAME_STRONG = re.compile(r"(?:电子课本|教科书|课本)")
TEXTBOOK_FILENAME_SOFT = re.compile(r"(?:教材|必修|选择性必修)")
SUMMARY_ONLY_FILENAME_STRONG = re.compile(r"(?:知识清单|狂K重点|基础知识手册|考点速记|必背清单|知识手册|知识汇总)")
HYBRID_FILENAME_STRONG = re.compile(r"(?:教材帮|全解|王后雄|重难点手册|同步讲义|精讲讲义|教学讲义|导学案|讲义)")
SUPPLEMENTARY_EXPLANATORY_FILENAME = re.compile(r"(?:同步讲义|精讲讲义|教学讲义|导学案|讲义)")
EXERCISE_FILENAME_STRONG = re.compile(
    r"(?:必刷题|刷题|题型|五三|53|同步练习|课时练|作业本|练习册|培优|专题|习题集|一遍过|老唐说题|一数)"
)
EXERCISE_PURE_SERIES_FILENAME = re.compile(r"(?:必刷题|刷题|五三|53|同步练习|课时练|作业本|练习册|一遍过|习题集|老唐说题|一数)")
PAPER_FILENAME_STRONG = re.compile(r"(?:论文|preprint|arxiv|thesis|dissertation|monograph|专著)", re.IGNORECASE)
EXAM_FILENAME_STRONG = re.compile(r"(?:试卷|真题卷|真题|月考|期中|期末|模拟卷|联考|高考试题|一模|二模|三模|测试卷|验收卷)")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique_matches(pattern: re.Pattern[str], text: str, limit: int = 12) -> tuple[int, list[str]]:
    matches = [m.group(0).strip() for m in pattern.finditer(text) if m.group(0).strip()]
    seen: list[str] = []
    for item in matches:
        if item not in seen:
            seen.append(item)
            if len(seen) >= limit:
                break
    return len(matches), seen


def _peek_text_slices(text: str, head_limit: int = 12000, mid_limit: int = 10000) -> tuple[str, list[str]]:
    if len(text) <= head_limit + mid_limit:
        return text, ["full"]
    mid_start = max(head_limit, len(text) // 4)
    return f"{text[:head_limit]}\n\n{text[mid_start:mid_start + mid_limit]}", ["head", "middle"]


def _peek_docx_text(path: Path, limit: int = 20000) -> tuple[str, list[str]]:
    try:
        with zipfile.ZipFile(path) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        parts = [t.strip() for t in root.itertext() if t and t.strip()]
        joined = "\n".join(parts)
        return _peek_text_slices(joined, head_limit=limit // 2, mid_limit=limit // 2)
    except Exception:
        return "", []


def _peek_pdf_meta(path: Path, limit: int = 20000) -> tuple[str, int | None, bool, list[str]]:
    def _sample_indices(total: int) -> list[int]:
        front = list(range(min(6, total)))
        if total > 12:
            mid_start = max(6, min(total - 3, int(total * 0.18)))
            mid = list(range(mid_start, min(total, mid_start + 3)))
            return sorted(set(front + mid))
        return front

    try:
        import fitz  # type: ignore

        chunks: list[str] = []
        multi_col = False
        sampled_pages: list[str] = []
        with fitz.open(path) as doc:
            pages = len(doc)
            for idx in _sample_indices(pages):
                page = doc[idx]
                sampled_pages.append(f"pdf:{idx + 1}")
                chunks.append(page.get_text("text"))
                blocks = page.get_text("blocks")
                w = page.rect.width or 1.0
                left_n = sum(1 for b in blocks if b[2] < w * 0.68 and (b[2] - b[0]) < w * 0.62)
                right_n = sum(1 for b in blocks if b[0] > w * 0.55 and (b[2] - b[0]) < w * 0.45)
                if left_n >= 2 and right_n >= 1:
                    multi_col = True
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit], pages, multi_col, sampled_pages
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        with contextlib.redirect_stderr(io.StringIO()):
            reader = PdfReader(str(path), strict=False)
            pages = len(reader.pages)
            chunks = []
            sampled_pages = []
            for idx in _sample_indices(pages):
                sampled_pages.append(f"pdf:{idx + 1}")
                chunks.append(reader.pages[idx].extract_text() or "")
                if sum(len(c) for c in chunks) >= limit:
                    break
        return "\n".join(chunks)[:limit], pages, False, sampled_pages
    except Exception:
        return "", None, False, []


def _sample_source(source: Path) -> dict[str, Any]:
    sample_text = ""
    page_count: int | None = None
    multi_column_detected = False
    sampled_locations: list[str] = []
    file_kind = "directory" if source.is_dir() else source.suffix.lower().lstrip(".")

    if source.is_file():
        suf = source.suffix.lower()
        if suf in {".md", ".txt"}:
            raw = source.read_text(encoding="utf-8-sig", errors="ignore")
            sample_text, sampled_locations = _peek_text_slices(raw)
        elif suf == ".docx":
            sample_text, sampled_locations = _peek_docx_text(source)
        elif suf == ".pdf":
            sample_text, page_count, multi_column_detected, sampled_locations = _peek_pdf_meta(source)
    elif source.is_dir():
        mds = sorted(source.rglob("*.md"))[:5]
        if not mds:
            mds = sorted(source.rglob("*.txt"))[:5]
        sample_text = "\n".join(p.read_text(encoding="utf-8-sig", errors="ignore")[:2500] for p in mds)
        sampled_locations = [str(p.relative_to(source)) for p in mds]

    inspected = bool(sample_text.strip())
    if inspected:
        text_layer_status = "present"
    elif file_kind in {"pdf", "directory"}:
        text_layer_status = "empty_or_scanned"
    else:
        text_layer_status = "empty_or_unreadable"

    return {
        "file_kind": file_kind,
        "sample_text": sample_text,
        "sample_chars": len(sample_text.strip()),
        "sample_inspected": inspected,
        "text_layer_status": text_layer_status,
        "page_count": page_count,
        "multi_column_detected": multi_column_detected,
        "sampled_locations": sampled_locations,
    }


def detect_subject(combined_text: str, explicit_subject: str | None = None) -> tuple[str, dict[str, int]]:
    """Backward-compatible helper for simple subject signal counting."""
    counts = {subj: len(pat.findall(combined_text)) for subj, pat in SUBJECT_CORE_BODY_PATTERNS.items()}
    counts["math"] += len(MATH_SHARED_TOOL_PATTERN.findall(combined_text))
    if explicit_subject:
        return explicit_subject, counts
    best = max(counts.items(), key=lambda item: item[1])
    if best[1] > 0 and list(counts.values()).count(best[1]) == 1:
        return best[0], counts
    return "unknown", counts


def detect_subject_v3(
    name_text: str,
    sample_text: str,
    *,
    sample_inspected: bool,
    explicit_subject: str | None = None,
    paper_body_hits: int = 0,
) -> dict[str, Any]:
    filename_hits: dict[str, list[str]] = {}
    filename_subjects: list[str] = []
    for subj, pat in SUBJECT_FILENAME_PATTERNS.items():
        n, terms = _unique_matches(pat, name_text)
        if n > 0:
            filename_hits[subj] = terms
            filename_subjects.append(subj)

    body_core: dict[str, dict[str, Any]] = {}
    for subj, pat in SUBJECT_CORE_BODY_PATTERNS.items():
        n, terms = _unique_matches(pat, sample_text, limit=20)
        body_core[subj] = {
            "core_hits": n,
            "distinct_terms": terms,
            "distinct_count": len(terms),
        }

    shared_math_hits, shared_math_terms = _unique_matches(MATH_SHARED_TOOL_PATTERN, sample_text, limit=15)
    gen_sci_hits, gen_sci_terms = _unique_matches(GENERAL_SCIENCE_BODY_PATTERN, sample_text, limit=15)

    # Anti-contamination: if physics/chemistry/biology has strong multi-term core evidence,
    # do NOT let shared mathematical tool words ("函数/方程/向量/概率/几何") hijack it into math.
    non_math_strong = any(
        body_core[s]["core_hits"] >= 3 and body_core[s]["distinct_count"] >= 2
        for s in ("physics", "chemistry", "biology")
    )

    body_scores: dict[str, float] = {}
    for subj in ("physics", "chemistry", "biology"):
        info = body_core[subj]
        if info["core_hits"] == 0:
            body_scores[subj] = 0.0
        elif info["distinct_count"] == 1 and subj not in filename_subjects:
            # Guard against a single cross-disciplinary problem repeating one word in another subject's book
            body_scores[subj] = min(1.5, float(info["core_hits"]))
        else:
            body_scores[subj] = float(info["core_hits"] + info["distinct_count"] * 2)

    math_info = body_core["math"]
    if non_math_strong:
        math_shared_bonus = 0.0
    else:
        math_shared_bonus = float(min(shared_math_hits, 8) + len(shared_math_terms))
    if math_info["core_hits"] == 0 and math_shared_bonus == 0:
        body_scores["math"] = 0.0
    elif math_info["core_hits"] > 0 and math_info["distinct_count"] == 1 and "math" not in filename_subjects and non_math_strong:
        body_scores["math"] = min(1.5, float(math_info["core_hits"]))
    else:
        body_scores["math"] = float(math_info["core_hits"] + math_info["distinct_count"] * 2) + math_shared_bonus

    raw_signal_hits = {
        subj: body_core[subj]["core_hits"] + (shared_math_hits if subj == "math" else 0)
        for subj in ("physics", "chemistry", "biology", "math")
    }

    ranked_body = sorted(body_scores.items(), key=lambda kv: kv[1], reverse=True)
    top_subj, top_score = ranked_body[0]
    second_subj, second_score = ranked_body[1]

    conflicts: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for subj, sc in ranked_body:
        if sc > 0 or subj in filename_subjects:
            candidates.append(
                {
                    "subject": subj,
                    "body_score": round(sc, 2),
                    "core_hits": body_core[subj]["core_hits"],
                    "distinct_core_terms": body_core[subj]["distinct_count"],
                    "filename_matched": subj in filename_subjects,
                }
            )
    if paper_body_hits >= 3 or gen_sci_hits >= 3:
        candidates.append(
            {
                "subject": "general_science",
                "body_score": float(max(paper_body_hits, gen_sci_hits) * 2),
                "core_hits": gen_sci_hits,
                "distinct_core_terms": len(gen_sci_terms),
                "filename_matched": False,
            }
        )

    subject = "unknown"
    subject_status = "review_required"
    subject_confidence = "low"

    if explicit_subject:
        if explicit_subject not in set(subject_keys()):
            raise ValueError(f"未知学科配置: {explicit_subject}")
        subject = explicit_subject
        subject_status = "explicit"
        subject_confidence = "high"
    elif not sample_inspected:
        subject = "unknown"
        subject_status = "review_required"
        subject_confidence = "low"
    else:
        if len(filename_subjects) == 1:
            fn_subj = filename_subjects[0]
            fn_body_score = body_scores[fn_subj]
            if top_score == 0:
                if paper_body_hits >= 3:
                    subject = "general_science"
                    subject_status = "auto_dispatched"
                    subject_confidence = "medium"
                else:
                    subject = fn_subj
                    subject_status = "auto_dispatched"
                    subject_confidence = "medium"
            elif top_subj == fn_subj:
                subject = fn_subj
                subject_status = "auto_dispatched"
                subject_confidence = "high"
            elif (
                body_core[top_subj]["distinct_count"] >= 2
                and top_score >= 6.0
                and top_score >= fn_body_score * 2.0
            ):
                subject = "unknown"
                subject_status = "review_required"
                subject_confidence = "low"
                conflicts.append(
                    {
                        "kind": "subject_filename_body_conflict",
                        "filename_subject": fn_subj,
                        "body_subject": top_subj,
                        "body_score": round(top_score, 2),
                        "filename_subject_body_score": round(fn_body_score, 2),
                        "detail": f"文件名指向 {fn_subj}，但正文核心词强烈指向 {top_subj}（{body_core[top_subj]['distinct_terms'][:5]}）",
                    }
                )
            else:
                subject = fn_subj
                subject_status = "auto_dispatched"
                subject_confidence = "high" if fn_body_score > 0 or top_score <= 2.0 else "medium"
        elif len(filename_subjects) > 1:
            if (
                top_score >= 6.0
                and body_core[top_subj]["distinct_count"] >= 2
                and top_score >= second_score * 2.0
            ):
                subject = top_subj
                subject_status = "auto_dispatched"
                subject_confidence = "medium"
            else:
                subject = "unknown"
                subject_status = "review_required"
                subject_confidence = "low"
                conflicts.append(
                    {
                        "kind": "multiple_subjects_in_filename",
                        "filename_subjects": filename_subjects,
                        "detail": f"文件名同时包含多个学科词：{filename_subjects}",
                    }
                )
        else:
            # No subject word in filename: rely strictly on body structure/terms
            if top_score >= 4.0 and top_score >= second_score * 1.5 + 1.0:
                subject = top_subj
                subject_status = "auto_dispatched"
                subject_confidence = "high" if top_score >= 6.0 else "medium"
            elif top_score >= 2.0 and second_score == 0.0:
                subject = top_subj
                subject_status = "auto_dispatched"
                subject_confidence = "medium"
            elif top_score >= 4.0 and second_score >= 3.0:
                subject = "unknown"
                subject_status = "review_required"
                subject_confidence = "low"
                conflicts.append(
                    {
                        "kind": "competing_body_subjects",
                        "candidates": [top_subj, second_subj],
                        "scores": {top_subj: round(top_score, 2), second_subj: round(second_score, 2)},
                        "detail": f"正文同时存在较强的 {top_subj} 与 {second_subj} 核心词，需人工或 LLM 复核",
                    }
                )
            elif paper_body_hits >= 3 or gen_sci_hits >= 3:
                subject = "general_science"
                subject_status = "auto_dispatched"
                subject_confidence = "high" if paper_body_hits >= 3 else "medium"
            else:
                subject = "unknown"
                subject_status = "review_required"
                subject_confidence = "low"

    return {
        "subject": subject,
        "subject_status": subject_status,
        "subject_confidence": subject_confidence,
        "subject_signal_hits": raw_signal_hits,
        "subject_candidates": candidates,
        "subject_conflicts": conflicts,
        "subject_evidence": {
            "filename": filename_hits,
            "body_core": body_core,
            "shared_math_tools": {
                "hits": shared_math_hits,
                "terms": shared_math_terms,
                "discounted_for_non_math_stem": non_math_strong,
            },
            "general_science_cues": {
                "hits": gen_sci_hits,
                "terms": gen_sci_terms,
            },
        },
    }


def _extract_filename_evidence(name_text: str) -> dict[str, Any]:
    tb_strong_n, tb_strong = _unique_matches(TEXTBOOK_FILENAME_STRONG, name_text)
    tb_soft_n, tb_soft = _unique_matches(TEXTBOOK_FILENAME_SOFT, name_text)
    sum_only_n, sum_only = _unique_matches(SUMMARY_ONLY_FILENAME_STRONG, name_text)
    hy_n, hy = _unique_matches(HYBRID_FILENAME_STRONG, name_text)
    sup_exp_n, sup_exp = _unique_matches(SUPPLEMENTARY_EXPLANATORY_FILENAME, name_text)
    ex_n, ex = _unique_matches(EXERCISE_FILENAME_STRONG, name_text)
    ex_pure_n, ex_pure = _unique_matches(EXERCISE_PURE_SERIES_FILENAME, name_text)
    paper_n, paper = _unique_matches(PAPER_FILENAME_STRONG, name_text)
    exam_n, exam = _unique_matches(EXAM_FILENAME_STRONG, name_text)

    hints: list[dict[str, Any]] = []
    if exam_n > 0:
        hints.append({"route": "exam-paper", "cues": exam})
    if sum_only_n > 0:
        hints.append({"route": "summary-knowledge", "cues": sum_only})
    if hy_n > 0:
        hints.append({"route": "cooperative-hybrid", "cues": hy})
    if ex_n > 0:
        hints.append({"route": "exercise-question-type", "cues": ex})
    if paper_n > 0:
        hints.append({"route": "paper-monograph", "cues": paper})
    if tb_strong_n > 0 or (tb_soft_n > 0 and not (exam_n or hy_n or ex_n or sum_only_n)):
        hints.append({"route": "textbook-knowledge", "cues": tb_strong or tb_soft})

    return {
        "strong_textbook": bool(tb_strong_n),
        "soft_textbook": bool(tb_soft_n),
        "strong_summary_only": bool(sum_only_n),
        "strong_hybrid": bool(hy_n),
        "supplementary_explanatory": bool(sup_exp_n),
        "strong_exercise": bool(ex_n),
        "pure_exercise_series": bool(ex_pure_n),
        "strong_paper": bool(paper_n),
        "strong_exam": bool(exam_n),
        "matched": {
            "textbook_strong": tb_strong,
            "textbook_soft": tb_soft,
            "summary_only": sum_only,
            "hybrid": hy,
            "supplementary_explanatory": sup_exp,
            "exercise": ex,
            "pure_exercise_series": ex_pure,
            "paper": paper,
            "exam": exam,
        },
        "route_hints": hints,
    }


def _analyze_knowledge_profile(sample_text: str, fn: dict[str, Any]) -> dict[str, Any]:
    sum_strong_n, sum_strong = _unique_matches(SUMMARY_STRONG_CUES, sample_text)
    sum_head_n, sum_head = _unique_matches(SUMMARY_BLOCK_HEADINGS, sample_text)
    sum_brand_n, sum_brand = _unique_matches(SUMMARY_BRAND_BODY_CUES, sample_text)
    tb_strong_n, tb_strong = _unique_matches(EXPLANATORY_TEXTBOOK_STRONG_CUES, sample_text)
    teach_n, teach = _unique_matches(EXPLANATORY_TEACHING_CUES, sample_text)
    paper_n, paper = _unique_matches(PAPER_BODY_CUES, sample_text)
    aux_n, aux = _unique_matches(AUXILIARY_TIP_CUES, sample_text)

    summary_score = sum_strong_n * 3.0 + sum_head_n * 2.0 + min(sum_brand_n, 2) * 2.0
    explanatory_score = tb_strong_n * 3.0 + teach_n * 1.5
    paper_score = paper_n * 2.0

    # Purely auxiliary tips (解题通法/特别提醒/方法点拨/易错警示) are tracked separately and
    # intentionally excluded from summary_score and explanatory_score.
    if paper_n >= 3 or (fn["strong_paper"] and paper_n >= 2):
        kind = "explanatory"
        presentation = "academic-exposition"
        authority = "academic_publication"
    elif summary_score >= 3.0 and (
        explanatory_score < summary_score * 0.75 or (tb_strong_n == 0 and sum_strong_n >= 2)
    ):
        kind = "summary"
        presentation = "numbered-summary"
        authority = "supplementary"
    elif summary_score >= 3.0 and explanatory_score >= summary_score * 0.75:
        kind = "mixed"
        presentation = "mixed-review-required"
        authority = "unknown"
    elif explanatory_score >= 3.0 or (tb_strong_n >= 1 and teach_n >= 1):
        kind = "explanatory"
        presentation = "teaching-narrative"
        is_supplementary_name = (
            fn["supplementary_explanatory"]
            or fn["strong_hybrid"]
            or fn["strong_summary_only"]
            or fn["pure_exercise_series"]
        )
        if not is_supplementary_name and (
            tb_strong_n >= 1 or fn["strong_textbook"] or (fn["soft_textbook"] and not fn["strong_exam"])
        ):
            authority = "official_textbook"
        elif is_supplementary_name:
            authority = "supplementary"
        else:
            authority = "unknown"
    else:
        kind = "none"
        presentation = "none"
        authority = "unknown"

    return {
        "kind": kind,
        "presentation": presentation,
        "source_authority": authority,
        "scores": {
            "summary": round(summary_score, 2),
            "explanatory": round(explanatory_score, 2),
            "paper": round(paper_score, 2),
        },
        "evidence": {
            "summary_strong_hits": sum_strong_n,
            "summary_strong_terms": sum_strong,
            "summary_heading_hits": sum_head_n,
            "summary_heading_terms": sum_head,
            "summary_brand_hits": sum_brand_n,
            "explanatory_textbook_hits": tb_strong_n,
            "explanatory_textbook_terms": tb_strong,
            "explanatory_teaching_hits": teach_n,
            "explanatory_teaching_terms": teach,
            "paper_hits": paper_n,
            "paper_terms": paper,
            "auxiliary_tip_hits": aux_n,
            "auxiliary_tip_terms": aux,
        },
    }


def _analyze_question_profile(sample_text: str, knowledge_kind: str) -> dict[str, Any]:
    ex_example_n, ex_example = _unique_matches(WORKED_EXAMPLE_CUES, sample_text)
    exam_hdr_n, exam_hdr = _unique_matches(EXAM_STRUCT_HEADER_CUES, sample_text)
    exam_sec_n, exam_sec = _unique_matches(EXAM_BIG_SECTION_CUES, sample_text)
    exam_title_n, exam_title = _unique_matches(EXAM_BODY_TITLE_CUES, sample_text)
    by_type_n, by_type = _unique_matches(BY_QUESTION_TYPE_CUES, sample_text)
    by_chap_n, by_chap = _unique_matches(BY_CHAPTER_EXERCISE_CUES, sample_text)

    strong_exam_structure = (
        (exam_hdr_n >= 1 and exam_sec_n >= 2)
        or (exam_sec_n >= 3)
        or (exam_title_n >= 1 and exam_sec_n >= 2)
        or (exam_hdr_n >= 2 and exam_sec_n >= 1)
    )

    if strong_exam_structure and knowledge_kind == "none" and by_type_n == 0:
        exercise_org = "exam_structure"
        has_exercises = True
    elif by_type_n >= 1:
        exercise_org = "by_question_type"
        has_exercises = True
    elif by_chap_n >= 1:
        exercise_org = "by_chapter"
        has_exercises = True
    else:
        exercise_org = "none"
        has_exercises = False

    return {
        "has_worked_examples": ex_example_n >= 1,
        "worked_example_hits": ex_example_n,
        "worked_example_terms": ex_example,
        "has_exercises": has_exercises,
        "exercise_organization": exercise_org,
        "strong_exam_structure": strong_exam_structure,
        "evidence": {
            "exam_header_hits": exam_hdr_n,
            "exam_header_terms": exam_hdr,
            "exam_big_section_hits": exam_sec_n,
            "exam_big_section_terms": exam_sec,
            "exam_body_title_hits": exam_title_n,
            "exam_body_title_terms": exam_title,
            "by_question_type_hits": by_type_n,
            "by_question_type_terms": by_type,
            "by_chapter_exercise_hits": by_chap_n,
            "by_chapter_exercise_terms": by_chap,
        },
    }


def _route_metadata(route: str, subtype: str | None = None, *, upstream_engine: str = "cardification") -> dict[str, Any]:
    use_cardification = upstream_engine == "cardification"
    if route == "textbook-knowledge":
        return {
            "document_genre": "textbook",
            "document_subtype": subtype or "textbook-explanatory",
            "cardification_profile": "textbook",
            "collaboration_mode": "independent",
            "upstream_agent": "book-cardification-agent" if use_cardification else "book-llmwiki-chunks-agent",
            "partner_agent": None,
            "canvas_eligible": True,
        }
    if route == "paper-monograph":
        return {
            "document_genre": "paper-monograph",
            "document_subtype": subtype or "paper-monograph",
            "cardification_profile": "monograph",
            "collaboration_mode": "independent",
            "upstream_agent": "book-cardification-agent" if use_cardification else "book-llmwiki-chunks-agent",
            "partner_agent": None,
            "canvas_eligible": False if use_cardification else True,
        }
    if route == "summary-knowledge":
        return {
            "document_genre": "summary-knowledge",
            "document_subtype": subtype or "summary-knowledge-only",
            "cardification_profile": "summary-checklist",
            "collaboration_mode": "independent",
            "upstream_agent": "book-cardification-agent" if use_cardification else "book-llmwiki-chunks-agent",
            "partner_agent": None,
            "canvas_eligible": False,
        }
    if route == "cooperative-hybrid":
        return {
            "document_genre": "workbook-hybrid",
            "document_subtype": subtype or "hybrid-summary-by-type",
            "cardification_profile": "workbook-hybrid",
            "collaboration_mode": "independent" if use_cardification else "cooperative",
            "upstream_agent": "book-cardification-agent" if use_cardification else "question-type-graph-agent",
            "partner_agent": None if use_cardification else "book-llmwiki-chunks-agent",
            "canvas_eligible": False,
        }
    if route == "exercise-question-type":
        return {
            "document_genre": "exercise-only",
            "document_subtype": subtype or "exercise-by-question-type",
            "cardification_profile": "exercise-exam",
            "collaboration_mode": "independent",
            "upstream_agent": "book-cardification-agent" if use_cardification else "question-type-graph-agent",
            "partner_agent": None,
            "canvas_eligible": False,
        }
    if route == "exam-paper":
        return {
            "document_genre": "exam-paper",
            "document_subtype": subtype or "exam-paper",
            "cardification_profile": "exercise-exam",
            "collaboration_mode": "independent",
            "upstream_agent": "exam-paper-parser-agent",
            "partner_agent": None,
            "canvas_eligible": False,
        }
    return {
        "document_genre": "unknown",
        "document_subtype": "review-required",
        "cardification_profile": None,
        "collaboration_mode": "review-required",
        "upstream_agent": "review-required",
        "partner_agent": None,
        "canvas_eligible": False,
    }


def load_triage_decision(decision_path: Path, expected_sha256: str | None) -> dict[str, Any]:
    path = Path(decision_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Triage decision file does not exist: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != "orchestrator-triage-decision/v1":
        raise ValueError(f"不支持的 triage decision schema: {data.get('schema_version')!r}")
    selected_route = data.get("selected_route")
    if selected_route not in CONCRETE_ROUTES:
        raise ValueError(f"非法的 selected_route: {selected_route!r}")
    if data.get("review_method") not in {"llm", "user"}:
        raise ValueError("triage decision 的 review_method 必须为 'llm' 或 'user'")
    if not str(data.get("rationale", "")).strip():
        raise ValueError("triage decision 必须包含非空 rationale")
    if expected_sha256 is not None:
        if data.get("source_sha256") != expected_sha256:
            raise ValueError(
                f"triage decision 的 source_sha256 与当前源文件不匹配："
                f"expected={expected_sha256}, actual={data.get('source_sha256')}"
            )
    sel_subj = data.get("selected_subject")
    if sel_subj is not None and sel_subj not in set(subject_keys()):
        raise ValueError(f"triage decision 包含未知学科: {sel_subj!r}")
    return data


def _derive_route_and_subtype(
    *,
    sample_inspected: bool,
    kp: dict[str, Any],
    qp: dict[str, Any],
    fn: dict[str, Any],
) -> dict[str, Any]:
    conflicts: list[dict[str, Any]] = []
    review_reasons: list[str] = []
    overridden_filename_cues: list[str] = []
    candidate_routes: list[dict[str, Any]] = []

    if not sample_inspected:
        review_reasons.append("no_extractable_text")
        for hint in fn["route_hints"]:
            candidate_routes.append({"route": hint["route"], "source": "filename_hint", "cues": hint["cues"]})
        return {
            "route": "review-required",
            "subtype": "review-required",
            "decision_status": "review_required",
            "confidence": "low",
            "review_reasons": review_reasons,
            "conflicts": conflicts,
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": candidate_routes,
        }

    k_kind = kp["kind"]
    authority = kp["source_authority"]
    ex_org = qp["exercise_organization"]
    has_worked = qp["has_worked_examples"]
    sum_score = kp["scores"]["summary"]
    exp_score = kp["scores"]["explanatory"]

    # Case 1: Mixed summary + explanatory knowledge needs LLM inspection
    if k_kind == "mixed":
        review_reasons.append("mixed_knowledge_kinds")
        conflicts.append(
            {
                "kind": "mixed_knowledge_kinds",
                "summary_score": sum_score,
                "explanatory_score": exp_score,
                "detail": "正文同时包含显著的总结性知识点与讲解性知识点结构，需读代表页确定主模式",
            }
        )
        candidate_routes.append({"route": "cooperative-hybrid", "subtype": "hybrid-summary-by-type"})
        candidate_routes.append({"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-type"})
        return {
            "route": "review-required",
            "subtype": "review-required",
            "decision_status": "review_required",
            "confidence": "low",
            "review_reasons": review_reasons,
            "conflicts": conflicts,
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": candidate_routes,
        }

    # Case 2: Exam paper structure in body (overrides single conflicting filename words like "专题")
    if ex_org == "exam_structure" and k_kind == "none":
        if fn["strong_exercise"]:
            overridden_filename_cues.extend(fn["matched"]["exercise"])
        if fn["strong_hybrid"]:
            overridden_filename_cues.extend(fn["matched"]["hybrid"])
        return {
            "route": "exam-paper",
            "subtype": "exam-paper",
            "decision_status": "auto_dispatched",
            "confidence": "high",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": [{"route": "exam-paper", "subtype": "exam-paper", "source": "body_structure"}],
        }

    # Case 3: Summary knowledge present
    if k_kind == "summary":
        if ex_org == "by_question_type":
            subtype = "hybrid-summary-by-type"
            route = "cooperative-hybrid"
        elif ex_org == "by_chapter":
            subtype = "hybrid-summary-by-chapter"
            route = "cooperative-hybrid"
        else:
            subtype = "summary-knowledge-only"
            route = "summary-knowledge"

        # If filename strongly claims a pure exercise series (e.g. 必刷题) without hybrid series cues,
        # and summary body evidence is only borderline, pause for LLM verification.
        if fn["pure_exercise_series"] and not (fn["strong_hybrid"] or fn["strong_summary_only"]) and sum_score < 6.0:
            review_reasons.append("filename_body_conflict")
            conflicts.append(
                {
                    "kind": "filename_body_conflict",
                    "filename_cues": fn["matched"]["pure_exercise_series"],
                    "body_knowledge_kind": k_kind,
                    "body_summary_score": sum_score,
                    "detail": "文件名指向纯刷题系列，但正文命中中等强度总结性知识词，需核对是否为独立知识精讲板块",
                }
            )
            candidate_routes.append({"route": route, "subtype": subtype, "source": "body_structure"})
            candidate_routes.append(
                {
                    "route": "exercise-question-type",
                    "subtype": "exercise-by-question-type" if ex_org == "by_question_type" else "exercise-by-chapter",
                    "source": "filename_hint",
                }
            )
            return {
                "route": "review-required",
                "subtype": "review-required",
                "decision_status": "review_required",
                "confidence": "low",
                "review_reasons": review_reasons,
                "conflicts": conflicts,
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": candidate_routes,
            }

        if fn["strong_exercise"] and route == "cooperative-hybrid":
            # e.g. 《教材帮·高中数学题型全解》: "题型" is expected in hybrid-summary-by-type, record transparently if pure series wasn't matched
            overridden_filename_cues.extend(
                c for c in fn["matched"]["exercise"] if c not in fn["matched"]["hybrid"]
            )
        return {
            "route": route,
            "subtype": subtype,
            "decision_status": "auto_dispatched",
            "confidence": "high" if sum_score >= 5.0 or fn["strong_hybrid"] or fn["strong_summary_only"] else "medium",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": [{"route": route, "subtype": subtype, "source": "body_structure"}],
        }

    # Case 4: Explanatory knowledge present
    if k_kind == "explanatory":
        if authority == "academic_publication":
            return {
                "route": "paper-monograph",
                "subtype": "paper-monograph",
                "decision_status": "auto_dispatched",
                "confidence": "high",
                "review_reasons": [],
                "conflicts": [],
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": [{"route": "paper-monograph", "subtype": "paper-monograph", "source": "body_structure"}],
            }

        if ex_org == "by_question_type":
            return {
                "route": "cooperative-hybrid",
                "subtype": "hybrid-explanatory-by-type",
                "decision_status": "auto_dispatched",
                "confidence": "high",
                "review_reasons": [],
                "conflicts": [],
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": [
                    {"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-type", "source": "body_structure"}
                ],
            }

        if ex_org == "by_chapter":
            if authority == "official_textbook":
                return {
                    "route": "textbook-knowledge",
                    "subtype": "textbook-explanatory",
                    "decision_status": "auto_dispatched",
                    "confidence": "high",
                    "review_reasons": [],
                    "conflicts": [],
                    "overridden_filename_cues": overridden_filename_cues,
                    "candidate_routes": [
                        {"route": "textbook-knowledge", "subtype": "textbook-explanatory", "source": "body_structure"}
                    ],
                }
            if authority == "supplementary":
                return {
                    "route": "cooperative-hybrid",
                    "subtype": "hybrid-explanatory-by-chapter",
                    "decision_status": "auto_dispatched",
                    "confidence": "high",
                    "review_reasons": [],
                    "conflicts": [],
                    "overridden_filename_cues": overridden_filename_cues,
                    "candidate_routes": [
                        {"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-chapter", "source": "body_structure"}
                    ],
                }
            # Explanatory + chapter exercises, but unclear whether official textbook (Canvas allowed)
            # or supplementary guide (Canvas prohibited) -> require LLM verification!
            review_reasons.append("ambiguous_textbook_vs_supplementary")
            conflicts.append(
                {
                    "kind": "ambiguous_textbook_vs_supplementary",
                    "detail": "正文同时包含讲解性知识点与章节习题，但无法高置信度区分正式教材（允许画布）与同步讲解教辅（禁画布）",
                }
            )
            candidate_routes.append({"route": "textbook-knowledge", "subtype": "textbook-explanatory"})
            candidate_routes.append({"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-chapter"})
            return {
                "route": "review-required",
                "subtype": "review-required",
                "decision_status": "review_required",
                "confidence": "low",
                "review_reasons": review_reasons,
                "conflicts": conflicts,
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": candidate_routes,
            }

        # ex_org == "none"
        if authority == "official_textbook":
            return {
                "route": "textbook-knowledge",
                "subtype": "textbook-explanatory",
                "decision_status": "auto_dispatched",
                "confidence": "high",
                "review_reasons": [],
                "conflicts": [],
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": [
                    {"route": "textbook-knowledge", "subtype": "textbook-explanatory", "source": "body_structure"}
                ],
            }
        if authority == "supplementary":
            if has_worked:
                return {
                    "route": "cooperative-hybrid",
                    "subtype": "hybrid-explanatory-by-chapter",
                    "decision_status": "auto_dispatched",
                    "confidence": "medium",
                    "review_reasons": [],
                    "conflicts": [],
                    "overridden_filename_cues": overridden_filename_cues,
                    "candidate_routes": [
                        {"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-chapter", "source": "body_structure"}
                    ],
                }
            review_reasons.append("supplementary_explanatory_without_exercises")
            candidate_routes.append({"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-chapter"})
            candidate_routes.append({"route": "summary-knowledge", "subtype": "summary-knowledge-only"})
            return {
                "route": "review-required",
                "subtype": "review-required",
                "decision_status": "review_required",
                "confidence": "low",
                "review_reasons": review_reasons,
                "conflicts": conflicts,
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": candidate_routes,
            }
        # Explanatory body without strong textbook or supplementary marker:
        # allow textbook-knowledge only if zero exam/exercise filename cues and decent teaching score
        if exp_score >= 3.0 and not (fn["strong_exam"] or fn["strong_exercise"] or fn["strong_hybrid"]):
            return {
                "route": "textbook-knowledge",
                "subtype": "textbook-explanatory",
                "decision_status": "auto_dispatched",
                "confidence": "medium",
                "review_reasons": [],
                "conflicts": [],
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": [
                    {"route": "textbook-knowledge", "subtype": "textbook-explanatory", "source": "body_structure"}
                ],
            }
        review_reasons.append("ambiguous_textbook_vs_supplementary")
        candidate_routes.append({"route": "textbook-knowledge", "subtype": "textbook-explanatory"})
        candidate_routes.append({"route": "cooperative-hybrid", "subtype": "hybrid-explanatory-by-chapter"})
        return {
            "route": "review-required",
            "subtype": "review-required",
            "decision_status": "review_required",
            "confidence": "low",
            "review_reasons": review_reasons,
            "conflicts": conflicts,
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": candidate_routes,
        }

    # Case 5: No systematic knowledge (k_kind == "none")
    if ex_org == "by_question_type":
        # If filename strongly claims exam paper without exercise cues, flag conflict
        if fn["strong_exam"] and not fn["strong_exercise"]:
            review_reasons.append("filename_body_conflict")
            conflicts.append(
                {
                    "kind": "filename_body_conflict",
                    "filename_cues": fn["matched"]["exam"],
                    "body_exercise_organization": ex_org,
                    "detail": "文件名指向试卷，但正文按题型分组，需确认是单份试卷还是按题型汇编",
                }
            )
            candidate_routes.append({"route": "exercise-question-type", "subtype": "exercise-by-question-type"})
            candidate_routes.append({"route": "exam-paper", "subtype": "exam-paper"})
            return {
                "route": "review-required",
                "subtype": "review-required",
                "decision_status": "review_required",
                "confidence": "low",
                "review_reasons": review_reasons,
                "conflicts": conflicts,
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": candidate_routes,
            }
        return {
            "route": "exercise-question-type",
            "subtype": "exercise-by-question-type",
            "decision_status": "auto_dispatched",
            "confidence": "high",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": [
                {"route": "exercise-question-type", "subtype": "exercise-by-question-type", "source": "body_structure"}
            ],
        }

    if ex_org == "by_chapter":
        if fn["strong_exam"] and not fn["strong_exercise"] and qp["evidence"]["exam_big_section_hits"] >= 1:
            review_reasons.append("filename_body_conflict")
            conflicts.append(
                {
                    "kind": "filename_body_conflict",
                    "filename_cues": fn["matched"]["exam"],
                    "body_exercise_organization": ex_org,
                    "detail": "文件名指向试卷，正文含部分试卷大题但缺少完整试卷结构，需复核是否为单份试卷",
                }
            )
            candidate_routes.append({"route": "exam-paper", "subtype": "exam-paper"})
            candidate_routes.append({"route": "exercise-question-type", "subtype": "exercise-by-chapter"})
            return {
                "route": "review-required",
                "subtype": "review-required",
                "decision_status": "review_required",
                "confidence": "low",
                "review_reasons": review_reasons,
                "conflicts": conflicts,
                "overridden_filename_cues": overridden_filename_cues,
                "candidate_routes": candidate_routes,
            }
        return {
            "route": "exercise-question-type",
            "subtype": "exercise-by-chapter",
            "decision_status": "auto_dispatched",
            "confidence": "high",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": overridden_filename_cues,
            "candidate_routes": [
                {"route": "exercise-question-type", "subtype": "exercise-by-chapter", "source": "body_structure"}
            ],
        }

    # Insufficient body evidence
    review_reasons.append("insufficient_body_evidence")
    for hint in fn["route_hints"]:
        candidate_routes.append({"route": hint["route"], "source": "filename_hint", "cues": hint["cues"]})
    return {
        "route": "review-required",
        "subtype": "review-required",
        "decision_status": "review_required",
        "confidence": "low",
        "review_reasons": review_reasons,
        "conflicts": conflicts,
        "overridden_filename_cues": overridden_filename_cues,
        "candidate_routes": candidate_routes,
    }


def _build_llm_review_request(
    *,
    source: Path,
    sample_info: dict[str, Any],
    subj_res: dict[str, Any],
    route_res: dict[str, Any],
    kp: dict[str, Any],
    qp: dict[str, Any],
) -> dict[str, Any]:
    needs_subject = subj_res["subject_status"] == "review_required"
    needs_route = route_res["decision_status"] == "review_required"
    required = needs_subject or needs_route
    reasons = list(route_res["review_reasons"])
    if needs_subject:
        for c in subj_res["subject_conflicts"]:
            if c["kind"] not in reasons:
                reasons.append(c["kind"])
        if not subj_res["subject_conflicts"] and "subject_unknown" not in reasons:
            reasons.append("subject_unknown")

    inspect_targets = ["封面与版权页（确认学科与教材/教辅权威属性）", "完整目录（确认章节层级、知识栏目与习题/题型组织）"]
    if sample_info["file_kind"] == "pdf":
        pages = sample_info.get("page_count")
        if pages and pages > 10:
            mid = max(4, int(pages * 0.2))
            inspect_targets.append(f"中段代表页（如第 {mid}–{min(pages, mid + 3)} 页原图，核对知识点是总结性还是讲解性、习题是按题型还是按章节）")
        else:
            inspect_targets.append("正文首末代表页原图与答案入口")
    else:
        inspect_targets.append("正文代表小节与答案解析入口")

    return {
        "required": required,
        "needs_subject_review": needs_subject,
        "needs_route_review": needs_route,
        "reasons": reasons,
        "inspect_targets": inspect_targets,
        "questions_to_answer": [
            "1. 所属学科是哪一科（math / physics / chemistry / biology / general_science）？",
            "2. 正文知识点属于哪类：explanatory（讲解性）/ summary（总结性）/ none（无系统知识点）？",
            "3. 正文是否含例题（has_worked_examples）？习题组织是 by_question_type（按题型）/ by_chapter（仅按章节）/ exam_structure（整卷）/ none（无习题）？",
        ],
        "decision_schema": "orchestrator-triage-decision/v1",
        "source_path": str(source),
        "observed_snapshot": {
            "knowledge_kind": kp["kind"],
            "has_worked_examples": qp["has_worked_examples"],
            "exercise_organization": qp["exercise_organization"],
            "subject_candidates": subj_res["subject_candidates"],
            "route_candidates": route_res["candidate_routes"],
        },
    }


def triage_source(
    source: Path,
    *,
    force_route: str | None = None,
    explicit_subject: str | None = None,
    triage_decision: Path | dict[str, Any] | None = None,
    upstream_engine: str = "cardification",
) -> dict[str, Any]:
    if upstream_engine not in {"cardification", "legacy"}:
        raise ValueError(f"Unsupported upstream_engine: {upstream_engine!r}")
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Source does not exist: {source}")

    # Prepared v2 checklists may predate the top-level knowledge_role field.
    # Bind the actual manifest as a file, without sampling arbitrary card names.
    manifest_path = source / "_cardification/cardification-manifest.json" if source.is_dir() else source
    prepared = None
    if (upstream_engine == "cardification" and manifest_path.is_file()
            and manifest_path.name == "cardification-manifest.json" and manifest_path.parent.name == "_cardification"):
        data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if (data.get("book_profile") or {}).get("book_type") == "summary-checklist":
            if (data.get("schema_version") != "book-cardification/v2" or not data.get("cards")
                    or data.get("knowledge_role") not in (None, "", "summary") or data.get("canvas_included")):
                raise ValueError("总结清单包版本、知识角色或 Canvas 声明冲突，需复核")
            source = manifest_path.resolve()
            prepared = data

    name_text = source.name
    file_sha = _sha256_file(source) if source.is_file() else None
    sample_info = _sample_source(source)
    sample_text = sample_info["sample_text"]
    sample_inspected = sample_info["sample_inspected"]

    fn = _extract_filename_evidence(name_text)
    kp = _analyze_knowledge_profile(sample_text, fn)
    qp = _analyze_question_profile(sample_text, kp["kind"])

    decision_record: dict[str, Any] | None = None
    if triage_decision is not None:
        if isinstance(triage_decision, dict):
            decision_record = triage_decision
            if decision_record.get("schema_version") != "orchestrator-triage-decision/v1":
                raise ValueError(f"不支持的 triage decision schema: {decision_record.get('schema_version')!r}")
            if file_sha is not None and decision_record.get("source_sha256") != file_sha:
                raise ValueError("triage decision 的 source_sha256 与当前源文件不匹配")
            if decision_record.get("selected_route") not in CONCRETE_ROUTES:
                raise ValueError(f"非法的 selected_route: {decision_record.get('selected_route')!r}")
        else:
            decision_record = load_triage_decision(Path(triage_decision), file_sha)

    if prepared:
        subjects = [k for k in subject_keys() if subject_profile(k)["code"] == prepared.get("subject_code")]
        decision = decision_record or {}
        if (len(subjects) != 1 or any(v and v != subjects[0] for v in (explicit_subject, decision.get("selected_subject")))
                or any(v and v != "summary-knowledge" for v in (force_route, decision.get("selected_route")))
                or decision.get("knowledge_kind", "summary") != "summary"):
            raise ValueError("已切总结清单的学科或书型与任务不一致，需复核")
        explicit_subject = subjects[0]
        force_route = "summary-knowledge"
        kp.update(kind="summary", presentation="numbered-summary")
        qp.update(has_worked_examples=any(c["kind"] == "question" for c in prepared["cards"]),
                  exercise_organization="none")

    effective_explicit_subject = explicit_subject or (
        decision_record.get("selected_subject") if decision_record else None
    )
    subj_res = detect_subject_v3(
        name_text,
        sample_text,
        sample_inspected=sample_inspected,
        explicit_subject=effective_explicit_subject,
        paper_body_hits=kp["evidence"]["paper_hits"],
    )

    if decision_record is not None:
        route = decision_record["selected_route"]
        # Apply optional fine-grained overrides from the reviewed LLM/user decision
        if decision_record.get("knowledge_kind"):
            kp["kind"] = decision_record["knowledge_kind"]
            if kp["kind"] == "summary":
                kp["presentation"] = "numbered-summary"
            elif kp["kind"] == "explanatory":
                kp["presentation"] = "academic-exposition" if route == "paper-monograph" else "teaching-narrative"
            elif kp["kind"] == "none":
                kp["presentation"] = "none"
        if "has_worked_examples" in decision_record:
            qp["has_worked_examples"] = bool(decision_record["has_worked_examples"])
        if decision_record.get("exercise_organization"):
            qp["exercise_organization"] = decision_record["exercise_organization"]
            qp["has_exercises"] = qp["exercise_organization"] != "none"
        route_res = {
            "route": route,
            "subtype": decision_record.get("selected_subtype") or _route_metadata(route)["document_subtype"],
            "decision_status": "llm_reviewed" if decision_record.get("review_method") == "llm" else "user_reviewed",
            "confidence": "high",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": [],
            "candidate_routes": [{"route": route, "source": decision_record.get("review_method", "llm")}],
        }
    elif force_route:
        route = force_route
        route_res = {
            "route": route,
            "subtype": _route_metadata(route)["document_subtype"],
            "decision_status": "forced_override",
            "confidence": "high",
            "review_reasons": [],
            "conflicts": [],
            "overridden_filename_cues": [],
            "candidate_routes": [{"route": route, "source": "force_route"}],
        }
    else:
        route_res = _derive_route_and_subtype(
            sample_inspected=sample_inspected,
            kp=kp,
            qp=qp,
            fn=fn,
        )

    route = route_res["route"]
    meta = _route_metadata(route, route_res.get("subtype"), upstream_engine=upstream_engine)
    subject = subj_res["subject"]
    subject_meta: dict[str, Any] = {}
    if subject != "unknown":
        try:
            sp = subject_profile(subject)
            subject_meta = {
                "code": sp["code"],
                "display_name": sp["display_name"],
                "master_canvas": sp["master_canvas"],
                "default_target": sp.get("default_target", contract()["default_target"]),
                "local_only": bool(sp.get("local_only", False)),
                "derived_atoms": list(sp.get("derived_atoms", {}).keys()),
            }
        except Exception:
            subject_meta = {}

    llm_review_request = _build_llm_review_request(
        source=source,
        sample_info=sample_info,
        subj_res=subj_res,
        route_res=route_res,
        kp=kp,
        qp=qp,
    )

    multi_col = bool(sample_info["multi_column_detected"])
    if sample_info["file_kind"] == "pdf" and meta["document_genre"] == "workbook-hybrid" and "教材帮" in name_text:
        multi_col = True

    return {
        "schema_version": "orchestrator-triage/v3",
        "source_path": str(source),
        "prepared_book_dir": str(source.parent.parent) if prepared else None,
        "file_kind": sample_info["file_kind"],
        "page_count": sample_info["page_count"],
        "source_sha256": file_sha,
        "sample_inspected": sample_inspected,
        "sample_quality": {
            "sample_chars": sample_info["sample_chars"],
            "text_layer_status": sample_info["text_layer_status"],
            "sampled_locations": sample_info["sampled_locations"],
        },
        "subject": subject,
        "subject_status": subj_res["subject_status"],
        "subject_confidence": subj_res["subject_confidence"],
        "subject_profile": subject_meta,
        "subject_signal_hits": subj_res["subject_signal_hits"],
        "subject_candidates": subj_res["subject_candidates"],
        "subject_conflicts": subj_res["subject_conflicts"],
        "subject_evidence": subj_res["subject_evidence"],
        "knowledge_profile": kp,
        "question_profile": qp,
        "document_genre": meta["document_genre"],
        "document_subtype": meta["document_subtype"],
        "collaboration_mode": meta["collaboration_mode"],
        "decision_status": route_res["decision_status"],
        "confidence": route_res["confidence"],
        "review_reasons": route_res["review_reasons"],
        "conflicts": route_res["conflicts"],
        "overridden_filename_cues": route_res["overridden_filename_cues"],
        "candidate_routes": route_res["candidate_routes"],
        "triage_decision_applied": decision_record,
        "llm_review_request": llm_review_request,
        "layout": {
            "multi_column_detected": multi_col,
            "recommended_bbox_reflow": bool(multi_col and sample_info["file_kind"] == "pdf"),
        },
        "evidence": {
            "filename": fn,
            "body_knowledge": kp["evidence"],
            "body_question": qp["evidence"],
            "auxiliary_tips": {
                "hits": kp["evidence"]["auxiliary_tip_hits"],
                "terms": kp["evidence"]["auxiliary_tip_terms"],
            },
        },
        # Backward-compatible flat summary counts
        "signals": {
            "textbook_cue_hits": kp["evidence"]["explanatory_textbook_hits"] + kp["evidence"]["explanatory_teaching_hits"],
            "exercise_cue_hits": qp["evidence"]["by_question_type_hits"] + qp["evidence"]["by_chapter_exercise_hits"],
            "hybrid_knowledge_cue_hits": kp["evidence"]["summary_strong_hits"] + kp["evidence"]["summary_heading_hits"],
            "paper_cue_hits": kp["evidence"]["paper_hits"],
            "exam_paper_cue_hits": qp["evidence"]["exam_header_hits"] + qp["evidence"]["exam_big_section_hits"] + qp["evidence"]["exam_body_title_hits"],
            "auxiliary_tip_hits": kp["evidence"]["auxiliary_tip_hits"],
            "strong_textbook_filename": fn["strong_textbook"],
            "strong_hybrid_filename": fn["strong_hybrid"],
            "strong_exercise_filename": fn["strong_exercise"],
            "strong_paper_filename": fn["strong_paper"],
            "strong_exam_filename": fn["strong_exam"],
        },
        "route": route,
        "dispatch_plan": {
            "upstream_engine": upstream_engine,
            "recommended_cardification_profile": meta.get("cardification_profile"),
            "collaboration_mode": meta["collaboration_mode"],
            "stage1_upstream_agent": meta["upstream_agent"],
            "stage1_partner_agent": meta["partner_agent"],
            "stage3_linker_agent": "mathmap-linker-agent",
            "stage5_curator_agent": "mathmap-curator-agent",
            "stage7_beautifier_agent": "mathmap-beautifier-agent",
            "beautifier_enabled_by_default": False,
            "canvas_eligible": meta["canvas_eligible"],
            "canvas_owner": (
                ("book-llmwiki-chunks-agent" if upstream_engine == "legacy" else _canvas_roles()["source_creator"])
                if meta["canvas_eligible"]
                else "prohibited-non-knowledge"
            ),
            "canvas_migrator": _canvas_roles()["source_migrator"] if meta["canvas_eligible"] else None,
            "master_canvas_owner": _canvas_roles()["master_fuser"] if meta["canvas_eligible"] else None,
            "knowledge_mode": kp["kind"],
            "exercise_organization": qp["exercise_organization"],
            "has_worked_examples": qp["has_worked_examples"],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--subject", help="Override detected subject key (e.g. math, physics, chemistry, biology, general_science)")
    parser.add_argument("--force-route", choices=list(ALL_FORCE_ROUTES))
    parser.add_argument("--triage-decision", type=Path, help="Path to verified orchestrator-triage-decision/v1 JSON")
    parser.add_argument("--engine", choices=["cardification", "legacy"], default="cardification", help="Default upstream engine (book-cardification by default; legacy for historical replay only)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = triage_source(
        args.source,
        force_route=args.force_route,
        explicit_subject=args.subject,
        triage_decision=args.triage_decision,
        upstream_engine=args.engine,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
