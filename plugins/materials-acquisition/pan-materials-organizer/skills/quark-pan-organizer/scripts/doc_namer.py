# -*- coding: utf-8 -*-
"""
Document First-3-Pages Extractor & Standard Namer
实现：
1. 读取文件前 3 页内容（.pdf / .docx / .doc / .txt / .md；扫描件自动标记转网盘 qa 或 OCR）
2. 结构化抽取 6 要素：双年份学年(YYYY-YYYY)、干净书名、学段学科、年级/分册、教材版本、配套角色
3. 生成规范文件名：
   例如：2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf
4. 生成极简文件夹名（最多「年份 名字」，也可仅「名字」）：
   例如：2026-2027 教材帮 / 高中数学二级结论
5. 生成夸克网盘 qa 读前 3 页问句与 file-rename 批处理 items（含同目录防碰撞）
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# 按具体程度由长到短排列的教辅/丛书名称词典
KNOWN_TITLES = [
    "5年高考3年模拟",
    "五年高考三年模拟",
    "启东中学作业本",
    "义务教育教科书",
    "普通高中教科书",
    "高中数学二级结论",
    "数学奥林匹克小丛书",
    "数学思维导图",
    "思维导图",
    "289个公式",
    "53高中知识清单",
    "53单元突破卷",
    "53高考基础题",
    "53高考总复习",
    "53全优卷",
    "53天天练",
    "必刷上分卷",
    "天利38套",
    "挑战压轴题",
    "百题大过关",
    "特快专递",
    "教材帮",
    "必刷题",
    "必刷卷",
    "一遍过",
    "金版教程",
    "金版新学案",
    "步步高",
    "优化设计",
    "解题觉醒",
    "衡中学案",
    "知识清单",
    "教材全解",
    "教材解读",
    "小题狂做",
    "金考卷",
    "试题调研",
    "高考帮",
    "一数常规版",
    "一数",
    "万唯",
    "万向思维",
    "勤学早",
    "经纶学霸",
    "举一反三",
    "王朝霞",
    "荣德基",
    "实验班",
    "一本涂书",
    "一本",
    "学霸",
    "核心考点",
    "提分宝典",
    "学海导航",
    "导学精练",
    "红对勾",
    "通关宝典",
    "崇德竞优卷",
    "奥数教程",
    "小蓝本",
]

_TITLE_CANONICAL_MAP = {
    "五年高考三年模拟": "5年高考3年模拟",
    "万维": "万唯",
}

_EDITION_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("人教A版", ("人教A版", "人教a版", "RJ-A", "RJA", "人教A")),
    ("人教B版", ("人教B版", "人教b版", "RJ-B", "RJB", "人教B")),
    ("人教版", ("人教版", "PEP", "RJ")),
    ("北师大版", ("北师大版", "北师版", "BSD")),
    ("苏教版", ("苏教版", "SJ")),
    ("沪教版", ("沪教版", "HJ")),
    ("浙教版", ("浙教版", "ZJ")),
    ("冀教版", ("冀教版", "JJ")),
    ("湘教版", ("湘教版", "XJ")),
    ("鲁科版", ("鲁科版",)),
    ("青岛版", ("青岛版",)),
    ("统编版", ("统编版", "部编版")),
    ("新高考版", ("新高考版", "新高考")),
    ("通用版", ("全国通用版", "全国通用", "通用版")),
]

_VOLUME_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"(?:选择性必修|选必|选修)\s*(?:第[一1]册|[一1])"), "选择性必修第一册"),
    (re.compile(r"(?:选择性必修|选必|选修)\s*(?:第[二2]册|[二2])"), "选择性必修第二册"),
    (re.compile(r"(?:选择性必修|选必|选修)\s*(?:第[三3]册|[三3])"), "选择性必修第三册"),
    (re.compile(r"必修\s*(?:第[一1]册|[一1])"), "必修第一册"),
    (re.compile(r"必修\s*(?:第[二2]册|[二2])"), "必修第二册"),
    (re.compile(r"必修\s*(?:第[三3]册|[三3])"), "必修第三册"),
    (re.compile(r"必修\s*(?:第[四4]册|[四4])"), "必修第四册"),
    (re.compile(r"(?:七年级|初一|7年级)\s*(?:上册|上|第一学期)|7\s*上"), "七年级上册"),
    (re.compile(r"(?:七年级|初一|7年级)\s*(?:下册|下|第二学期)|7\s*下"), "七年级下册"),
    (re.compile(r"(?:八年级|初二|8年级)\s*(?:上册|上|第一学期)|8\s*上"), "八年级上册"),
    (re.compile(r"(?:八年级|初二|8年级)\s*(?:下册|下|第二学期)|8\s*下"), "八年级下册"),
    (re.compile(r"(?:九年级|初三|9年级)\s*(?:上册|上|第一学期)|9\s*上"), "九年级上册"),
    (re.compile(r"(?:九年级|初三|9年级)\s*(?:下册|下|第二学期)|9\s*下"), "九年级下册"),
    (re.compile(r"(?:一年级|1年级)\s*(?:上册|上)|1\s*上"), "一年级上册"),
    (re.compile(r"(?:一年级|1年级)\s*(?:下册|下)|1\s*下"), "一年级下册"),
    (re.compile(r"(?:二年级|2年级)\s*(?:上册|上)|2\s*上"), "二年级上册"),
    (re.compile(r"(?:二年级|2年级)\s*(?:下册|下)|2\s*下"), "二年级下册"),
    (re.compile(r"(?:三年级|3年级)\s*(?:上册|上)|3\s*上"), "三年级上册"),
    (re.compile(r"(?:三年级|3年级)\s*(?:下册|下)|3\s*下"), "三年级下册"),
    (re.compile(r"(?:四年级|4年级)\s*(?:上册|上)|4\s*上"), "四年级上册"),
    (re.compile(r"(?:四年级|4年级)\s*(?:下册|下)|4\s*下"), "四年级下册"),
    (re.compile(r"(?:五年级|5年级)\s*(?:上册|上)|5\s*上"), "五年级上册"),
    (re.compile(r"(?:五年级|5年级)\s*(?:下册|下)|5\s*下"), "五年级下册"),
    (re.compile(r"(?:六年级|6年级)\s*(?:上册|上)|6\s*上"), "六年级上册"),
    (re.compile(r"(?:六年级|6年级)\s*(?:下册|下)|6\s*下"), "六年级下册"),
    (re.compile(r"高一上"), "高一上"),
    (re.compile(r"高一下"), "高一下"),
    (re.compile(r"高二上"), "高二上"),
    (re.compile(r"高二下"), "高二下"),
    (re.compile(r"大?一轮总?复习"), "一轮总复习"),
    (re.compile(r"二轮(?:总?复习|专题)"), "二轮总复习"),
    (re.compile(r"三轮(?:总?复习|冲刺)"), "三轮总复习"),
    (re.compile(r"高考总复习"), "高考总复习"),
    (re.compile(r"中考总复习"), "中考总复习"),
    (re.compile(r"全一册"), "全一册"),
]

_ROLE_RULES: List[Tuple[str, re.Pattern]] = [
    ("答案解析", re.compile(r"(答案解析|全解全析|参考答案|快对答案|解析版|答案册|答案)")),
    ("狂K重点", re.compile(r"狂\s*[kK]\s*重点")),
    ("配套课件", re.compile(r"(配套课件|教学课件)")),
    ("练习册", re.compile(r"(练习册|分层作业|达标检测)")),
]

_NOISE_PATTERNS = [
    r"高清电子版",
    r"电子版",
    r"纯净版",
    r"无水印",
    r"PDF版",
    r"pdf版",
    r"Word版",
    r"word版",
    r"可打印",
    r"含答案",
    r"带答案",
    r"持续更新",
    r"最新修订",
    r"加群.*",
    r"扫码.*",
    r"共\s*\d+\s*页",
]


def extract_first_pages_text(file_path: str | Path, max_pages: int = 3) -> Dict[str, Any]:
    """
    读取本地文档前 max_pages 页文本（默认前 3 页：封面、版权页、目录）。
    支持 .pdf / .docx / .doc / .txt / .md；若 PDF 前 3 页无可提取文本，标记 needs_ocr_or_qa=True。
    """
    p = Path(file_path)
    if not p.is_file():
        return {"ok": False, "text": "", "pages": [], "extract_method": "missing_file", "needs_ocr_or_qa": False}

    ext = p.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(p))
            pages_text: List[str] = []
            for page in reader.pages[:max_pages]:
                txt = (page.extract_text() or "").strip()
                pages_text.append(txt)
            combined = "\n".join(t for t in pages_text if t)
            non_ws = len(re.sub(r"\s+", "", combined))
            return {
                "ok": True,
                "text": combined,
                "pages": pages_text,
                "page_count": len(reader.pages),
                "extract_method": "pypdf" if non_ws >= 20 else "pypdf_empty_needs_ocr_or_qa",
                "needs_ocr_or_qa": non_ws < 20,
            }
        except Exception as exc:
            return {
                "ok": False,
                "text": "",
                "pages": [],
                "extract_method": f"pypdf_error:{exc}",
                "needs_ocr_or_qa": True,
            }

    if ext == ".docx":
        try:
            import docx  # type: ignore

            doc = docx.Document(str(p))
            chunks: List[str] = []
            char_budget = 3000
            for para in doc.paragraphs:
                t = para.text.strip()
                if t:
                    chunks.append(t)
                if sum(len(c) for c in chunks) >= char_budget:
                    break
            if sum(len(c) for c in chunks) < char_budget:
                for tbl in doc.tables[:5]:
                    for row in tbl.rows:
                        row_txt = " ".join(c.text.strip() for c in row.cells if c.text.strip())
                        if row_txt:
                            chunks.append(row_txt)
                    if sum(len(c) for c in chunks) >= char_budget:
                        break
            combined = "\n".join(chunks)[:char_budget]
            return {
                "ok": True,
                "text": combined,
                "pages": [combined],
                "extract_method": "python-docx",
                "needs_ocr_or_qa": len(combined.strip()) < 15,
            }
        except Exception as exc:
            return {"ok": False, "text": "", "pages": [], "extract_method": f"docx_error:{exc}", "needs_ocr_or_qa": True}

    if ext == ".doc":
        try:
            proc = subprocess.run(
                ["/usr/bin/textutil", "-convert", "txt", "-stdout", str(p)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            txt = (proc.stdout or "")[:3000].strip()
            return {
                "ok": proc.returncode == 0 and bool(txt),
                "text": txt,
                "pages": [txt] if txt else [],
                "extract_method": "textutil",
                "needs_ocr_or_qa": len(txt) < 15,
            }
        except Exception as exc:
            return {"ok": False, "text": "", "pages": [], "extract_method": f"textutil_error:{exc}", "needs_ocr_or_qa": True}

    if ext in (".txt", ".md"):
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()[:120]
            txt = "\n".join(lines).strip()
            return {
                "ok": True,
                "text": txt,
                "pages": [txt],
                "extract_method": "plain_text",
                "needs_ocr_or_qa": False,
            }
        except OSError as exc:
            return {"ok": False, "text": "", "pages": [], "extract_method": f"read_error:{exc}", "needs_ocr_or_qa": False}

    return {"ok": False, "text": "", "pages": [], "extract_method": "unsupported_ext", "needs_ocr_or_qa": True}


def normalize_academic_year(text: str) -> Optional[str]:
    """
    从文本中识别学年并统一格式化为双年份区间（如 2026-2027）：
    - 已有区间：2026-2027 / 2026—2027 / 2026~2027 / 2026-27 -> 2026-2027
    - 秋/上学期：2026秋 / 2026上 -> 2026-2027
    - 春/下学期/毕业学年版次：2027春 / 2027版 / 2027届 / 2027高考 -> 2026-2027
    - 版权页印刷年月：2026年7-12月 -> 2026-2027；2026年1-6月 -> 2025-2026
    """
    if not text:
        return None

    m_range = re.search(r"(20\d{2})\s*[-—–~～/至]\s*(20\d{2}|\d{2})(?![0-9])", text)
    if m_range:
        y1 = int(m_range.group(1))
        y2_raw = m_range.group(2)
        y2 = int(y2_raw) if len(y2_raw) == 4 else (y1 // 100) * 100 + int(y2_raw)
        if y2 == y1 + 1:
            return f"{y1}-{y2}"

    # 秋/上学期标明起始年
    m_fall = re.search(r"(?:(20\d{2})|(?<![0-9])(2[4-9]))\s*年?\s*[秋上]", text)
    if m_fall:
        y = int(m_fall.group(1) or ("20" + m_fall.group(2)))
        return f"{y}-{y + 1}"

    # 春/下学期/XX版/XX届/XX高考/中考标明终止年
    m_spring = re.search(r"(?:(20\d{2})|(?<![0-9])(2[4-9]))\s*(?:年\s*[春下]|春|版|届|高考|中考)", text)
    if m_spring:
        y = int(m_spring.group(1) or ("20" + m_spring.group(2)))
        return f"{y - 1}-{y}"

    # 版权页出版/印刷年月兜底
    m_pub = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", text)
    if m_pub:
        y, mo = int(m_pub.group(1)), int(m_pub.group(2))
        if 7 <= mo <= 12:
            return f"{y}-{y + 1}"
        if 1 <= mo <= 6:
            return f"{y - 1}-{y}"

    # 独立四位年份兜底（排除 2024.2.6 更新日期，如 2026《曲一线•53全优卷》 -> 2025-2026）
    m_solo = re.search(r"(?<![0-9.])(20[2-3]\d)(?![0-9.])", text)
    if m_solo:
        y = int(m_solo.group(1))
        return f"{y - 1}-{y}"

    return None


def _extract_subject_full(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    cleaned = text.replace("中小学", "")
    stage = None
    if re.search(r"(高中|高一|高二|高三|高考|选择性必修|选必|必修|人教A版|人教B版)", cleaned):
        stage = "高中"
    elif re.search(r"(初中|中考|七年级|八年级|九年级|初一|初二|初三|7上|7下|8上|8下|9上|9下)", cleaned):
        stage = "初中"
    elif re.search(r"(小学|小升初|[1-6一二三四五六]年级|AMC8)", cleaned):
        stage = "小学"

    subject = None
    if re.search(r"数学", cleaned):
        subject = "数学"
    elif re.search(r"语文", cleaned):
        subject = "语文"
    elif re.search(r"英语|外语", cleaned):
        subject = "英语"
    elif re.search(r"物理", cleaned):
        subject = "物理"
    elif re.search(r"化学", cleaned):
        subject = "化学"
    elif re.search(r"生物|生命科学", cleaned):
        subject = "生物"
    elif re.search(r"思想政治|道德与法治|道法|政治", cleaned):
        subject = "道德与法治" if stage == "初中" else "思想政治"
    elif re.search(r"历史", cleaned):
        subject = "历史"
    elif re.search(r"地理", cleaned):
        subject = "地理"

    subject_full = f"{stage}{subject}" if stage and subject else subject
    return stage, subject, subject_full


def _extract_edition(text: str) -> Optional[str]:
    for canonical, aliases in _EDITION_RULES:
        for alias in aliases:
            if alias in ("RJ", "RJA", "RJB"):
                if re.search(rf"(?<![A-Za-z]){alias}(?![A-Za-z])", text):
                    return canonical
            elif alias.lower() in text.lower():
                return canonical
    return None


def _extract_volume(text: str) -> Optional[str]:
    for pat, label in _VOLUME_RULES:
        if pat.search(text):
            return label
    return None


def _extract_role(text: str) -> Optional[str]:
    for role_label, pat in _ROLE_RULES:
        if pat.search(text):
            return role_label
    return None


def _extract_clean_title(primary_text: str, fallback_name: str = "") -> str:
    cover_titles = set(re.findall(r"《([^《》\n]+)》", primary_text))
    if len(cover_titles) == 1:
        title = cover_titles.pop().strip()
        return _TITLE_CANONICAL_MAP.get(title, title)
    combined = f"{primary_text}\n{fallback_name}"
    title_text = combined.replace("5·3", "53")
    for t in KNOWN_TITLES:
        if t.lower() in title_text.lower():
            return _TITLE_CANONICAL_MAP.get(t, t)
    for alias, canon in _TITLE_CANONICAL_MAP.items():
        if alias in combined:
            return canon

    # 回退：从 fallback_name 剥离年份、学段学科、分册、版本与噪点提取干净名称
    stem = Path(fallback_name).stem if "." in fallback_name else fallback_name
    s = stem.strip()
    s = re.sub(r"20\d{2}\s*[-—–~～]\s*20\d{2}", " ", s)
    s = re.sub(r"(?:20\d{2}|2[4-9])\s*(?:年\s*[春秋上下]?|版|届|春|秋)?", " ", s)
    s = re.sub(r"[《》【】\[\]()（）·•・]", " ", s)
    for pat in _NOISE_PATTERNS:
        s = re.sub(pat, " ", s, flags=re.IGNORECASE)
    for vol_pat, _ in _VOLUME_RULES:
        s = vol_pat.sub(" ", s)
    for _, aliases in _EDITION_RULES:
        for a in aliases:
            s = re.sub(re.escape(a), " ", s, flags=re.IGNORECASE)
    for _, rpat in _ROLE_RULES:
        s = rpat.sub(" ", s)
    s = re.sub(r"(?:高中|初中|小学|数学|语文|英语|物理|化学|生物|思想政治|道德与法治|历史|地理)", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -_—·•")
    return s or stem.strip()


def extract_naming_metadata(
    first_pages_text: str = "",
    fallback_name: str = "",
    parent_context: str = "",
    qa_text: str = "",
) -> Dict[str, Any]:
    """
    综合前 3 页内容（优先）、QA 摘要、原文件名与父目录上下文提取规范命名要素。
    """
    # 前 3 页或 QA 文本的权重高于残缺的原始文件名
    primary_text = f"{first_pages_text}\n{qa_text}".strip()
    full_text = f"{primary_text}\n{fallback_name}\n{parent_context}".strip()

    year = normalize_academic_year(primary_text) or normalize_academic_year(fallback_name) or normalize_academic_year(parent_context)
    title = _extract_clean_title(primary_text, fallback_name=fallback_name)
    stage, subject, subject_full = _extract_subject_full(primary_text)
    if not stage or not subject:
        s2, sub2, sf2 = _extract_subject_full(full_text)
        stage = stage or s2
        subject = subject or sub2
        subject_full = f"{stage}{subject}" if stage and subject else (subject_full or sf2)

    grade_or_volume = _extract_volume(primary_text) or _extract_volume(full_text)
    edition = _extract_edition(primary_text) or _extract_edition(full_text)
    role = _extract_role(fallback_name) or _extract_role(primary_text)

    missing: List[str] = []
    if not year:
        missing.append("academic_year")
    if not title:
        missing.append("title")
    if not subject_full:
        missing.append("subject_full")
    if not grade_or_volume:
        missing.append("grade_or_volume")

    return {
        "academic_year": year,
        "title": title,
        "stage": stage,
        "subject": subject,
        "subject_full": subject_full,
        "grade_or_volume": grade_or_volume,
        "edition": edition,
        "role": role,
        "missing_fields": missing,
    }


def format_standard_filename(meta: Dict[str, Any], ext: str = "") -> str:
    """
    按标准格式生成文件名：
      年份(YYYY-YYYY) + 名字 + 学科 + 年级或分册 + （版本） [+ 角色] + 扩展名
    示例：2026-2027 教材帮 高中数学 选择性必修第一册（人教A版）.pdf
    """
    parts: List[str] = []
    if meta.get("academic_year"):
        parts.append(str(meta["academic_year"]))
    if meta.get("title"):
        parts.append(str(meta["title"]))
    if meta.get("subject_full"):
        parts.append(str(meta["subject_full"]))
    if meta.get("grade_or_volume"):
        parts.append(str(meta["grade_or_volume"]))

    core = " ".join(p.strip() for p in parts if p and p.strip())
    if meta.get("edition"):
        core = f"{core}（{meta['edition']}）" if core else f"（{meta['edition']}）"
    if meta.get("role"):
        core = f"{core} {meta['role']}" if core else str(meta["role"])

    core = core.replace(",", "，").strip()
    if ext and not ext.startswith("."):
        ext = "." + ext
    return f"{core}{ext}"


def format_short_folder_name(meta: Dict[str, Any], include_year: bool = True) -> str:
    """
    生成极简文件夹名：最多「年份 名字」，也可以仅「名字」。
    例如：2026-2027 教材帮 / 高中数学二级结论
    """
    title = str(meta.get("title") or "").replace(",", "，").strip()
    year = str(meta.get("academic_year") or "").strip()
    if include_year and year and title:
        return f"{year} {title}"
    return title or year


def standardize_local_file(
    file_path: str | Path,
    parent_context: str = "",
    qa_text: str = "",
    max_pages: int = 3,
) -> Dict[str, Any]:
    """读取本地文件前 3 页并返回规范化文件名建议与提取详情。"""
    p = Path(file_path)
    extracted = extract_first_pages_text(p, max_pages=max_pages)
    meta = extract_naming_metadata(
        first_pages_text=extracted.get("text") or "",
        fallback_name=p.name,
        parent_context=parent_context or p.parent.name,
        qa_text=qa_text,
    )
    suggested_name = format_standard_filename(meta, ext=p.suffix)
    return {
        "original_name": p.name,
        "suggested_name": suggested_name,
        "needs_rename": bool(suggested_name and suggested_name != p.name),
        "needs_ocr_or_qa": bool(extracted.get("needs_ocr_or_qa")) and bool(meta["missing_fields"]),
        "extract_method": extracted.get("extract_method"),
        "metadata": meta,
    }


def standardize_folder_name(
    folder_name: str,
    sample_child_texts: Optional[List[str]] = None,
    include_year: bool = True,
) -> Dict[str, Any]:
    """将冗长的文件夹名称规范化为极简名（最多 年份+名字，或单名字）。"""
    joined = "\n".join(sample_child_texts or [])
    meta = extract_naming_metadata(first_pages_text=joined, fallback_name=folder_name)
    short_name = format_short_folder_name(meta, include_year=include_year)
    return {
        "original_name": folder_name,
        "suggested_name": short_name,
        "needs_rename": bool(short_name and short_name != folder_name),
        "metadata": meta,
    }


def build_quark_qa_naming_query(file_name: str) -> str:
    """当夸克云端文件 > 50MB 或为扫描件时，生成让网盘 AI 助手读取前 3 页定名的标准问句。"""
    return (
        f"请阅读文件《{file_name}》的封面与前3页（含版权页和目录），准确提取以下信息并按行输出："
        "1) 学年或出版年份（如2026-2027学年或2027版/2026年8月印刷）；"
        "2) 书名/资料主名；3) 学段与学科（如高中数学）；"
        "4) 年级或分册（如选择性必修第一册/七年级上册）；"
        "5) 教材版本（如人教A版/北师大版）；6) 是否为答案解析或狂K重点。"
    )


def build_quark_rename_batch(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    构建符合 quarkclouddrive file-rename.md 规范的批量重命名 JSON：
      {"schema_version": 1, "items": [{"fid", "old_name", "new_name"}]}
    同时检查同目录 (parent_fid, new_name) 冲突；冲突项放入 conflicts 而不写入 items。
    """
    rename_items: List[Dict[str, str]] = []
    conflicts: List[Dict[str, Any]] = []
    skipped_unchanged: List[str] = []
    seen_targets: Dict[Tuple[str, str], str] = {}

    for it in items:
        fid = str(it.get("fid") or "")
        pfid = str(it.get("parent_fid") or "")
        old_name = str(it.get("old_name") or it.get("filename") or "")
        new_name = str(it.get("new_name") or "")
        if not fid or not old_name or not new_name:
            continue
        if new_name == old_name:
            skipped_unchanged.append(old_name)
            continue
        key = (pfid, new_name)
        if pfid and key in seen_targets:
            conflicts.append({
                "fid": fid,
                "parent_fid": pfid,
                "old_name": old_name,
                "new_name": new_name,
                "conflicts_with": seen_targets[key],
            })
            continue
        if pfid:
            seen_targets[key] = old_name
        rename_items.append({
            "fid": fid,
            "old_name": old_name,
            "new_name": new_name,
        })

    return {
        "schema_version": 1,
        "items": rename_items,
        "conflicts": conflicts,
        "skipped_unchanged": skipped_unchanged,
    }
