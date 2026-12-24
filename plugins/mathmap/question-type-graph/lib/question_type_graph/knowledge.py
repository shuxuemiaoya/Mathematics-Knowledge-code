"""Mathmap-aligned knowledge extraction and question binding for knowledge+question-type workbooks."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from .common import ConfigurationError, safe_name, write_json_atomic, write_text_atomic

KNOWLEDGE_SCHEMA_VERSION = "qtg-knowledge-manifest/v1"

KP_HEAD_RE = re.compile(
    r"^\s*#{1,4}\s*知识点(?:\s*(?P<num>\d+))?(?:\s+(?P<title>.+?))?\s*$"
)
DEEP_HEAD_RE = re.compile(
    r"^\s*#{1,4}\s*(?P<kind>教材深挖|释疑惑(?:\s+重难拓展)?)(?:\s+(?P<title>.+?))?\s*$"
)
KNOWLEDGE_STOP_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:关键能力构建|方法帮|高考帮|练习帮)\b|^\s*#{1,4}\s*(?:题型\s*\d+|考向\s*\d*|专题\s*\d*|解题通法|学思用\s*·\s*典例详解)\b"
)
SUBTOPIC_RE = re.compile(
    r"^\s*(?:#{1,4}\s+)?(?P<num>[1-9]\d?)\s+(?P<title>\S.+?)\s*$"
)
TIP_BOX_RE = re.compile(
    r"^\s*#{1,4}\s*(?P<kind>辨析比较|特别提醒|易错警示|方法归纳|归纳总结)(?:\s+(?P<title>.+?))?\s*$"
)
POINT_TIP_RE = re.compile(r"^\s*提示\s*(?:POINT)?\s*[:：]?\s*(?P<body>.*)$", re.IGNORECASE)
CONVENTION_LINE_RE = re.compile(
    r"^\s*(?:规定|约定)\s*[:：]\s*(?P<body>.+)$"
)
INLINE_TAG_RE = re.compile(
    r"[（(]?\s*【(?P<tag>关键点|抓重点|易错点|对比理解|注意|规律总结)】\s*(?P<body>[^）】\n]+)[）)]?"
)
MARGIN_PAREN_RE = re.compile(
    r"[（(](?P<body>(?:向量|数量|印刷|书写|此处|这里|注意)[^（）()\n]{3,60})[）)]"
)
DEFINITION_SENTENCE_RE = re.compile(
    r"(?:把.+?(?:叫做|称为)\s*([^，。；\n]{2,18})|(?:^|[，。；])([^，。；\n]{2,22}?)(?:叫做|称为)([^，。；\n]{2,24}))"
)
THINK_HEAD_RE = re.compile(
    r"^\s*#{1,4}\s*想一想(?:\s+(?:问题质疑|问题探究|牛刀小试|知识延伸|教材深挖|归纳总结))?(?:\s+(?P<subtitle>.+?))?\s*$"
)
QUESTION_ITEM_RE = re.compile(
    r"^\s*问题\s*(?P<num>\d+)\s*[:：]\s*(?P<body>.+)$"
)
HINT_LINE_RE = re.compile(r"^\s*提示\s*(?:[▶▷:：]|\s+(?=\S))\s*(?P<body>.+)$")
EXAMPLE_LINE_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?例\s*(?P<knum>\d+)[-.–—](?P<qnum>\d+)\b"
)


def _local_id(prefix: str, key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:14]
    return f"{prefix}{digest}"


def _clean_atom_name(raw: str, max_len: int = 30) -> str:
    s = re.sub(r"[\\/:*?\"<>|\n\r\t#\[\]`$]", "_", raw).strip(" ._—-")
    s = re.sub(r"\s+", "", s)
    return safe_name(s, max_len) or "未命名"


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", s).strip()


def _parse_table_rows(html: str) -> list[tuple[str, str]]:
    """Extract (label, cell_html_or_text) rows from simple 2-column OCR HTML tables."""
    rows: list[tuple[str, str]] = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, flags=re.DOTALL | re.IGNORECASE):
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.DOTALL | re.IGNORECASE)
        if len(cells) >= 2:
            rows.append((_strip_html(cells[0]), cells[1].strip()))
        elif len(cells) == 1:
            rows.append(("", cells[0].strip()))
    return rows


def _extract_mindmap_overview(header_md: str, left_md: str = "", section_title: str = "") -> dict[str, Any]:
    """Extract the cohesive '图解课标要点' -> '必备知识解读' overview unit without splitting it."""
    combined_source = header_md if "图解课标要点" in header_md else (left_md if "图解课标要点" in left_md else header_md)
    paras = [p.strip() for p in re.split(r"\n{2,}", combined_source) if p.strip()]
    goals: list[str] = []
    notes: list[str] = []
    images: list[str] = []
    body_blocks: list[str] = []
    in_zone = False
    for para in paras:
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        if not lines:
            continue
        joined = "\n".join(lines)
        if any(tok in joined for tok in ("关键能力构建", "方法帮", "高考帮", "练习帮")) or KP_HEAD_RE.match(lines[0]):
            if in_zone:
                break
            continue
        if "必备知识解读" in joined and in_zone:
            break
        if "图解课标要点" in joined:
            in_zone = True
            cleaned_lines = [
                ln
                for ln in lines
                if ln not in {"图解课标要点", "## 图解课标要点", "# 图解课标要点"}
            ]
            if cleaned_lines:
                body_blocks.append("\n".join(cleaned_lines))
            for ln in cleaned_lines:
                if re.match(r"^\d+\.\s+", ln):
                    goals.append(ln)
                elif ln.startswith("![]("):
                    images.append(ln)
            continue
        if not in_zone:
            continue
        if joined in {"预科视频", "教材帮", "新知课", "教材帮 新知课"} or re.match(r"^#+\s*(?:教材帮|新知课|必备知识解读)\s*$", joined):
            continue
        if section_title and re.sub(r"[\s:：|#]+", "", joined) == re.sub(r"[\s:：|#]+", "", section_title):
            continue
        # Drop small QR-code label adjacent to 预科视频
        if "预科" in joined and len(joined) <= 12:
            continue
        body_blocks.append(joined)
        for ln in lines:
            if ln.startswith("![]("):
                images.append(ln)
            elif re.match(r"^\d+\.\s+", ln):
                goals.append(ln)
            elif "重点与难点" in ln or "注意类比" in ln or "核心素养" in ln or "学习" in ln:
                notes.append(ln)
    return {
        "goals": goals,
        "notes": notes,
        "images": images,
        "body": "\n\n".join(body_blocks).strip(),
    }


def _merge_consecutive_tables(blocks: list[str]) -> list[str]:
    """Merge consecutive HTML tables belonging to a cross-page split (e.g. 概念 continuation)."""
    merged: list[str] = []
    for blk in blocks:
        s = blk.strip()
        if (
            merged
            and merged[-1].endswith("</table>")
            and s.startswith("<table>")
            and "<tr><td>概念</td>" in s
            and "<tr><td>概念</td>" in merged[-1]
        ):
            merged[-1] = merged[-1][:-8] + s[7:]
        else:
            merged.append(s)
    return merged


def _split_knowledge_blocks(left_md: str, section_title: str) -> list[dict[str, Any]]:
    """Segment Left-column markdown into ordered knowledge units and standalone deep-dives."""
    raw_paras = _merge_consecutive_tables([p for p in re.split(r"\n{2,}", left_md) if p.strip()])
    units: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    auto_idx = 0

    def _start_unit(kind: str, kidx: int | None, title: str) -> dict[str, Any]:
        return {
            "kind": kind,
            "knowledge_index": kidx,
            "title": title.strip() or f"{section_title}_{kind}",
            "paragraphs": [],
        }

    i = 0
    # If left_md begins inside the '图解课标要点 -> 必备知识解读' header zone, skip up to 必备知识解读 / first 知识点
    if raw_paras and any("图解课标要点" in p for p in raw_paras[:4]):
        while i < len(raw_paras):
            head_p = raw_paras[i].strip()
            head_ln = head_p.splitlines()[0].strip()
            if KP_HEAD_RE.match(head_ln) or KNOWLEDGE_STOP_RE.match(head_ln):
                break
            if "必备知识解读" in head_p:
                i += 1
                break
            i += 1

    while i < len(raw_paras):
        para = raw_paras[i].strip()
        first_line = para.splitlines()[0].strip()

        if re.match(r"^\s*#{0,4}\s*(?:必备知识解读|教材帮(?:\s*[—\-]*\s*新知课\s*[—\-]*)?|预科视频)\s*$", first_line):
            rest = "\n".join(para.splitlines()[1:]).strip()
            if not rest:
                i += 1
                continue
            para = rest
            first_line = para.splitlines()[0].strip()

        if KNOWLEDGE_STOP_RE.match(first_line):
            break

        m_kp = KP_HEAD_RE.match(first_line)
        if m_kp:
            num_str = m_kp.group("num")
            title_str = (m_kp.group("title") or "").strip()
            # Handle split '## 知识点' + next para '## 向量的实际背景与概念'
            if not title_str and i + 1 < len(raw_paras):
                nxt_line = raw_paras[i + 1].strip().splitlines()[0].strip()
                if nxt_line.startswith("#") and not SUBTOPIC_RE.match(nxt_line) and not TIP_BOX_RE.match(nxt_line):
                    title_str = re.sub(r"^#{1,4}\s*", "", nxt_line).strip()
                    i += 1
            if num_str:
                auto_idx = int(num_str)
            else:
                auto_idx += 1
            if current is not None:
                units.append(current)
            current = _start_unit("knowledge", auto_idx, title_str or f"知识点{auto_idx}")
            rest = "\n".join(para.splitlines()[1:]).strip()
            if rest:
                current["paragraphs"].append(rest)
            i += 1
            continue

        m_deep = DEEP_HEAD_RE.match(first_line)
        if m_deep and current is None:
            dkind = m_deep.group("kind").split()[0]
            dtitle = (m_deep.group("title") or "").strip()
            if (not dtitle or dtitle == "POINT") and i + 1 < len(raw_paras):
                nxt_line = raw_paras[i + 1].strip().splitlines()[0].strip()
                if nxt_line.startswith("#"):
                    dtitle = re.sub(r"^#{1,4}\s*", "", nxt_line).strip()
                    i += 1
            current = _start_unit(dkind, None, dtitle or dkind)
            rest = "\n".join(para.splitlines()[1:]).strip()
            if rest:
                current["paragraphs"].append(rest)
            i += 1
            continue

        if current is None:
            auto_idx += 1
            current = _start_unit("knowledge", auto_idx, section_title)
        current["paragraphs"].append(para)
        i += 1

    if current is not None:
        units.append(current)

    # Upgrade any generic fallback title ("知识点1", "知识点3", "POINT") from inner subheading/prose
    for u in units:
        if re.match(r"^(?:知识点\s*\d*|POINT|教材深挖|解题通法|释疑惑)$", str(u["title"]).strip()):
            inferred = ""
            for p in u.get("paragraphs", []):
                ln = p.splitlines()[0].strip()
                m_sub = SUBTOPIC_RE.match(ln)
                if m_sub:
                    inferred = re.sub(r"\s*[（(].*$", "", m_sub.group("title")).strip()
                    break
                if ln.startswith("#"):
                    cand = re.sub(r"^#{1,4}\s*", "", ln).strip()
                    if cand and cand != "POINT":
                        inferred = cand
                        break
            if not inferred:
                for p in u.get("paragraphs", []):
                    ln = re.sub(r"<[^>]+>|!\[[^\]]*\]\([^)]*\)", "", p.splitlines()[0]).strip()
                    if len(ln) >= 4 and not re.match(r"^(?:[（(]\d+[）)]|[①-⑩]|\$)", ln):
                        inferred = ln[:20].rstrip("，,；;：:。")
                        break
            if inferred:
                u["title"] = inferred
    return units


def _extract_atoms_from_unit(unit: dict[str, Any], section_title: str) -> dict[str, Any]:
    """Extract concepts, formulas, focus, conventions, and tips inside one knowledge unit."""
    ktitle = unit["title"]
    kidx = unit.get("knowledge_index")
    paras = unit.get("paragraphs", [])

    concepts: list[dict[str, Any]] = []
    formulas: list[dict[str, Any]] = []
    conventions: list[dict[str, Any]] = []
    tips: list[dict[str, Any]] = []
    clean_body_paras: list[str] = []

    sub_heading = ""
    i = 0
    while i < len(paras):
        para = paras[i].strip()
        lines = para.splitlines()
        first = lines[0].strip()

        # Check tip box headers (辨析比较 / 特别提醒 / 易错警示)
        m_tip = TIP_BOX_RE.match(first)
        if m_tip:
            kind_lbl = m_tip.group("kind")
            t_title = (m_tip.group("title") or "").strip()
            box_paras: list[str] = []
            rest = "\n".join(lines[1:]).strip()
            if rest:
                box_paras.append(rest)
            j = i + 1
            # Consume subtitle header + content paragraphs belonging to the boxed callout
            if not t_title and j < len(paras) and paras[j].strip().startswith("#") and not SUBTOPIC_RE.match(paras[j].strip()):
                t_title = re.sub(r"^#{1,4}\s*", "", paras[j].strip()).strip()
                j += 1
            while j < len(paras):
                nxt = paras[j].strip()
                nxt_first = nxt.splitlines()[0].strip()
                if TIP_BOX_RE.match(nxt_first) or SUBTOPIC_RE.match(nxt_first) or KP_HEAD_RE.match(nxt_first) or DEEP_HEAD_RE.match(nxt_first):
                    break
                if kind_lbl == "辨析比较" and box_paras and not nxt.startswith("<table"):
                    break
                if kind_lbl == "特别提醒" and nxt.startswith("<table"):
                    break
                box_paras.append(nxt)
                j += 1
            body = "\n\n".join(box_paras).strip()
            if body:
                tips.append({
                    "category": kind_lbl,
                    "title": t_title or f"{ktitle}{kind_lbl}",
                    "body": body,
                })
            i = j
            continue

        # Check 提示 POINT
        m_pt = POINT_TIP_RE.match(first)
        if m_pt:
            pt_body = m_pt.group("body").strip()
            if not pt_body and i + 1 < len(paras):
                pt_body = paras[i + 1].strip()
                i += 1
            else:
                rest = "\n".join(lines[1:]).strip()
                pt_body = "\n".join(x for x in (pt_body, rest) if x).strip()
            if pt_body:
                tips.append({
                    "category": "教材点拨",
                    "title": f"{ktitle}_点拨",
                    "body": pt_body,
                })
            i += 1
            continue

        # Track sub-heading (e.g. "1 数量与向量", "2 向量的二要素", "1 平行向量")
        m_sub = SUBTOPIC_RE.match(first)
        if m_sub:
            sub_heading = re.sub(r"\s*[（(].*$", "", m_sub.group("title")).strip()
            # Also check inline convention/note inside sub-heading line (e.g. 印刷用黑体 0, 书写用 \vec{0})
            for m_in in re.finditer(r"[（(]([^（）()\n]*印刷[^（）()\n]*书写[^（）()\n]*)[）)]", first):
                conventions.append({
                    "title": f"{sub_heading}书写规范",
                    "body": m_in.group(1).strip(),
                })
            clean_body_paras.append(para)
            i += 1
            continue

        # Inline tags (【关键点】【抓重点】【易错点】【对比理解】)
        for m_tag in INLINE_TAG_RE.finditer(para):
            tag = m_tag.group("tag")
            tbody = m_tag.group("body").strip()
            if tag == "关键点" and ("写在" in tbody or "记" in tbody or "表示" in tbody or "规定" in tbody):
                conventions.append({"title": f"{sub_heading or ktitle}_关键约定", "body": f"【{tag}】{tbody}"})
            elif tag in {"易错点", "对比理解", "注意"}:
                tips.append({"category": tag, "title": f"{sub_heading or ktitle}_{tag}", "body": f"【{tag}】{tbody}"})
            elif tag in {"抓重点", "规律总结"}:
                if "黑体" in tbody or "书写" in tbody:
                    conventions.append({"title": f"{sub_heading or ktitle}_记法规范", "body": f"【{tag}】{tbody}"})
                else:
                    tips.append({"category": tag, "title": f"{sub_heading or ktitle}_{tag}", "body": f"【{tag}】{tbody}"})

        # Margin parenthetical notes like "(向量不能比较大小)"
        for m_par in MARGIN_PAREN_RE.finditer(para):
            pbody = m_par.group("body").strip()
            if pbody and not pbody.startswith("【"):
                tips.append({"category": "教材旁注", "title": pbody[:18], "body": pbody})

        # Check explicit 规定 / 约定 lines
        m_conv = CONVENTION_LINE_RE.match(first)
        if m_conv:
            conventions.append({
                "title": f"{sub_heading or ktitle}_规定",
                "body": para,
            })

        # Check display equations / formula tables
        if "$$" in para and (para.startswith("$$") or len(para) <= 320):
            formulas.append({
                "title": sub_heading or f"{ktitle}_公式",
                "body": para,
            })

        # Check HTML tables for 概念/定义/方法/长度/公式
        if "<table" in para:
            rows = _parse_table_rows(para)
            concept_cells = [cell for lbl, cell in rows if lbl in {"概念", "定义", "长度", "三要素"}]
            if concept_cells:
                concepts.append({
                    "title": sub_heading or f"{ktitle}_概念",
                    "body": para,
                })
            formula_cells = [cell for lbl, cell in rows if any(tok in lbl for tok in ("公式", "运算律", "性质", "定理"))]
            if formula_cells:
                formulas.append({
                    "title": sub_heading or f"{ktitle}_公式",
                    "body": para,
                })
        elif DEFINITION_SENTENCE_RE.search(para) or re.match(r"^(?:零向量|单位向量)\s*[:：]", para):
            # Extract clean concept statement
            c_title = sub_heading or ktitle
            if re.match(r"^(零向量|单位向量)\s*[:：]", para):
                c_title = re.match(r"^(零向量|单位向量)", para).group(1)
            concepts.append({
                "title": c_title,
                "body": para,
            })

        clean_body_paras.append(para)
        i += 1

    # Always emit exactly 1 focus summary for each main 知识点
    focus_body = ""
    for m_tag in INLINE_TAG_RE.finditer("\n".join(paras)):
        if m_tag.group("tag") in {"抓重点", "规律总结"}:
            focus_body = m_tag.group("body").strip()
            break
    if not focus_body and clean_body_paras:
        first_prose = next(
            (re.sub(r"\s+", " ", p).strip() for p in clean_body_paras if not p.startswith("#") and not p.startswith("<table") and not p.startswith("!")),
            "",
        )
        focus_body = first_prose[:110] + ("..." if len(first_prose) > 110 else "")
    if not focus_body:
        focus_body = ktitle

    return {
        "kind": unit["kind"],
        "knowledge_index": kidx,
        "title": ktitle,
        "section": section_title,
        "body": "\n\n".join(clean_body_paras).strip(),
        "focus": {"title": ktitle, "body": focus_body},
        "concepts": concepts,
        "formulas": formulas,
        "conventions": conventions,
        "tips": tips,
    }


def _extract_right_column_problems(right_md: str, section_title: str) -> list[dict[str, Any]]:
    """Extract '想一想' Q&A problem atoms (numbered and single-block) from right-column markdown."""
    paras = [p.strip() for p in re.split(r"\n{2,}", right_md) if p.strip()]
    problems: list[dict[str, Any]] = []
    in_think = False
    think_kind = "想一想"
    think_sub = ""
    single_counter = 0
    cur_prob: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal cur_prob
        if cur_prob is not None and (cur_prob.get("question") or "").strip():
            problems.append(cur_prob)
        cur_prob = None

    for para in paras:
        first = para.splitlines()[0].strip()
        m_th = THINK_HEAD_RE.match(first)
        if m_th:
            _flush()
            in_think = True
            think_sub = (m_th.group("subtitle") or "").strip()
            think_kind = "想一想"
            continue
        if (
            EXAMPLE_LINE_RE.match(first)
            or "学思用·典例详解" in first
            or "关键能力构建" in first
            or re.match(r"^\s*#{1,4}\s*(?:知识点|题型|考向|高考帮|方法帮)\b", first)
        ):
            _flush()
            in_think = False
            continue
        if not in_think:
            continue

        m_q = QUESTION_ITEM_RE.match(para)
        if m_q:
            _flush()
            cur_prob = {
                "number": m_q.group("num"),
                "title": f"{section_title}_问题{m_q.group('num')}",
                "question": para,
                "hint": "",
            }
            continue

        m_h = HINT_LINE_RE.match(para)
        if m_h:
            if cur_prob is None:
                # Hint appeared before unnumbered question (rare layout inversion)
                single_counter += 1
                cur_prob = {
                    "number": str(single_counter),
                    "title": think_sub or f"{section_title}_思考{single_counter}",
                    "question": "",
                    "hint": m_h.group("body").strip(),
                }
            else:
                cur_prob["hint"] = (cur_prob["hint"] + "\n" + m_h.group("body").strip()).strip()
            continue

        # Handle unnumbered 想一想 prompt paragraph
        if cur_prob is None:
            single_counter += 1
            cur_prob = {
                "number": str(single_counter),
                "title": think_sub or f"{section_title}_{think_kind}{single_counter}",
                "question": para,
                "hint": "",
            }
        elif not cur_prob["question"]:
            cur_prob["question"] = para
        elif cur_prob["hint"]:
            cur_prob["hint"] += "\n" + para
        else:
            cur_prob["question"] += "\n" + para

    _flush()
    return problems


def _unique_path(base_dir: Path, stem: str) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    cand = base_dir / f"{stem}.md"
    if not cand.exists():
        return cand
    idx = 2
    while True:
        alt = base_dir / f"{stem}_{idx}.md"
        if not alt.exists():
            return alt
        idx += 1


def _rebase_image_paths(body: str, note_path: Path, anchor_root: Path) -> str:
    """Rebase root-relative image references (`images/...`) to note_path's directory."""
    try:
        rel_depth = len(note_path.parent.resolve().relative_to(anchor_root.resolve()).parts)
    except ValueError:
        return body
    up = "../" * rel_depth if rel_depth > 0 else ""
    body = re.sub(r"(!\[[^\]]*\]\()(images/)", rf"\1{up}\2", body)
    body = re.sub(r'(<img\b[^>]*?\bsrc=["\'])(images/)', rf"\1{up}\2", body, flags=re.IGNORECASE)
    return body


def _write_rebased_note(note_path: Path, text: str, anchor_root: Path) -> None:
    write_text_atomic(note_path, _rebase_image_paths(text, note_path, anchor_root), overwrite=True)


def extract_and_materialize_knowledge(
    sections: list[dict[str, Any]],
    *,
    book_title: str,
    knowledge_root: Path,
    manifest_output: Path,
    question_entries: list[dict[str, Any]] | None = None,
    image_anchor_root: Path | None = None,
    overwrite: bool = True,
) -> dict[str, Any]:
    """Extract Mathmap 11-directory knowledge atoms + example bindings with ZERO .canvas files."""
    if knowledge_root.exists():
        if not overwrite:
            raise FileExistsError(f"Knowledge output root already exists: {knowledge_root}")
        shutil.rmtree(knowledge_root)
    knowledge_root.mkdir(parents=True, exist_ok=True)
    anchor_root = image_anchor_root or knowledge_root.parent

    # Index questions by (section_key, knum) for 例 N-M binding
    q_by_sec_kidx: dict[tuple[str, int], list[dict[str, Any]]] = {}
    q_by_sec: dict[str, list[dict[str, Any]]] = {}
    for q in (question_entries or []):
        sk = str(q.get("source_note_key") or "")
        q_by_sec.setdefault(sk, []).append(q)
        num = str(q.get("number") or "")
        m = re.match(r"^(?P<k>\d+)[-.–—]\d+$", num)
        if m:
            q_by_sec_kidx.setdefault((sk, int(m.group("k"))), []).append(q)

    unit_records: list[dict[str, Any]] = []
    section_mindmaps: list[dict[str, Any]] = []
    example_bindings: list[dict[str, Any]] = []
    counts = {
        "mindmap": 0,
        "knowledge": 0,
        "concept": 0,
        "formula": 0,
        "focus": 0,
        "convention": 0,
        "tip": 0,
        "problem": 0,
        "lesson_chain": 0,
    }

    for sec in sections:
        sec_key = str(sec.get("key") or "unknown")
        sec_title = str(sec.get("title") or sec_key)
        header_md = str(sec.get("header_markdown") or "")
        left_md = str(sec.get("left_markdown") or sec.get("markdown") or "")
        right_md = str(sec.get("right_markdown") or "")

        mindmap = _extract_mindmap_overview(header_md, left_md, sec_title)
        mindmap_path: Path | None = None
        mm_body = mindmap.get("body", "").strip()
        if not mm_body and (mindmap["goals"] or mindmap["images"] or mindmap["notes"]):
            mm_parts = []
            if mindmap["goals"]:
                mm_parts.append("\n".join(mindmap["goals"]))
            if mindmap["images"]:
                mm_parts.append("\n\n".join(mindmap["images"]))
            if mindmap["notes"]:
                mm_parts.append("\n".join(mindmap["notes"]))
            mm_body = "\n\n".join(mm_parts).strip()
        if mm_body:
            mm_stem = f"知识导图-{_clean_atom_name(sec_title, 36)}"
            mindmap_path = _unique_path(knowledge_root / "知识导图", mm_stem)
            mm_id = _local_id("LM", f"{sec_key}:{sec_title}")
            mm_md = "\n".join([
                "---",
                f"local_id: {json.dumps(mm_id)}",
                'kind: "section_mindmap"',
                f"title: {json.dumps(sec_title + ' · 图解课标要点', ensure_ascii=False)}",
                f"section: {json.dumps(sec_title, ensure_ascii=False)}",
                f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                'scope: "section-overview"',
                "---",
                "",
                mm_body,
                "",
            ])
            _write_rebased_note(mindmap_path, mm_md, anchor_root)
            counts["mindmap"] += 1
            section_mindmaps.append({
                "local_id": mm_id,
                "section_key": sec_key,
                "section": sec_title,
                "path": mindmap_path.relative_to(knowledge_root).as_posix(),
                "stem": mindmap_path.stem,
            })

        raw_units = _split_knowledge_blocks(left_md, sec_title)
        problems = _extract_right_column_problems(right_md, sec_title)

        sec_knowledge_links: list[str] = []
        sec_problem_links: list[str] = []

        # Materialize problems first so parent 知识点 can link them
        prob_records: list[dict[str, Any]] = []
        for p in problems:
            p_stem = f"想一想-{_clean_atom_name(p['title'])}"
            p_path = _unique_path(knowledge_root / "问题袋", p_stem)
            pid = _local_id("LP", f"{sec_key}:{p['title']}")
            p_rel = p_path.relative_to(knowledge_root).as_posix()
            hint_callout = (
                f"\n\n> [!tip]- 提示\n> " + p["hint"].replace("\n", "\n> ")
                if p.get("hint")
                else ""
            )
            p_md = "\n".join([
                "---",
                f"local_id: {json.dumps(pid)}",
                'kind: "problem"',
                f"source: {json.dumps(book_title, ensure_ascii=False)}",
                f"section: {json.dumps(sec_title, ensure_ascii=False)}",
                "---",
                "",
                p["question"].strip() + hint_callout,
                "",
            ])
            _write_rebased_note(p_path, p_md, anchor_root)
            counts["problem"] += 1
            prob_records.append({"local_id": pid, "path": p_rel, "stem": p_path.stem})
            sec_problem_links.append(f"![[{p_path.stem}]]")

        sec_units_extracted: list[dict[str, Any]] = []
        for u in raw_units:
            parsed = _extract_atoms_from_unit(u, sec_title)
            kidx = parsed.get("knowledge_index")
            k_stem = f"知识点-{_clean_atom_name(parsed['title'])}"
            k_path = _unique_path(knowledge_root / "知识点", k_stem)
            kid = _local_id("LK", f"{sec_key}:{parsed['title']}")
            k_rel = k_path.relative_to(knowledge_root).as_posix()

            child_concepts: list[str] = []
            for c in parsed["concepts"]:
                c_path = _unique_path(knowledge_root / "概念或公式" / "概念", f"概念-{_clean_atom_name(c['title'])}")
                cid = _local_id("LC", f"{kid}:c:{c['title']}")
                c_md = "\n".join([
                    "---",
                    f"local_id: {json.dumps(cid)}",
                    'kind: "concept_formula"',
                    'subtype: "concept"',
                    f"title: {json.dumps(c['title'], ensure_ascii=False)}",
                    f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                    f"所属知识点: {json.dumps(k_path.stem, ensure_ascii=False)}",
                    "---",
                    "",
                    c["body"],
                    "",
                ])
                _write_rebased_note(c_path, c_md, anchor_root)
                counts["concept"] += 1
                child_concepts.append(c_path.stem)

            child_formulas: list[str] = []
            for f in parsed["formulas"]:
                f_path = _unique_path(knowledge_root / "概念或公式" / "公式", f"公式-{_clean_atom_name(f['title'])}")
                fid = _local_id("LC", f"{kid}:f:{f['title']}")
                f_md = "\n".join([
                    "---",
                    f"local_id: {json.dumps(fid)}",
                    'kind: "concept_formula"',
                    'subtype: "formula"',
                    f"title: {json.dumps(f['title'], ensure_ascii=False)}",
                    f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                    f"所属知识点: {json.dumps(k_path.stem, ensure_ascii=False)}",
                    "---",
                    "",
                    f["body"],
                    "",
                ])
                _write_rebased_note(f_path, f_md, anchor_root)
                counts["formula"] += 1
                child_formulas.append(f_path.stem)

            # Unique focus per knowledge unit
            foc = parsed["focus"]
            foc_path = _unique_path(knowledge_root / "概念或公式" / "重点", f"重点-{_clean_atom_name(foc['title'])}")
            foc_id = _local_id("LH", f"{kid}:focus")
            foc_md = "\n".join([
                "---",
                f"local_id: {json.dumps(foc_id)}",
                'kind: "focus"',
                f"title: {json.dumps(foc['title'], ensure_ascii=False)}",
                f"knowledge_local_id: {json.dumps(kid)}",
                f"知识点: {json.dumps(k_path.stem, ensure_ascii=False)}",
                "---",
                "",
                foc["body"],
                "",
            ])
            _write_rebased_note(foc_path, foc_md, anchor_root)
            counts["focus"] += 1

            child_convs: list[str] = []
            for cv in parsed["conventions"]:
                cv_path = _unique_path(knowledge_root / "约定与规定", f"约定-{_clean_atom_name(cv['title'])}")
                cv_id = _local_id("LR", f"{kid}:cv:{cv['title']}")
                cv_md = "\n".join([
                    "---",
                    f"local_id: {json.dumps(cv_id)}",
                    'kind: "convention"',
                    '类别: "规定与记法约定"',
                    f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                    f"来源知识点: {json.dumps(k_path.stem, ensure_ascii=False)}",
                    "---",
                    "",
                    cv["body"],
                    "",
                ])
                _write_rebased_note(cv_path, cv_md, anchor_root)
                counts["convention"] += 1
                child_convs.append(cv_path.stem)

            child_tips: list[str] = []
            for tp in parsed["tips"]:
                tp_path = _unique_path(knowledge_root / "小提示", f"小提示-{_clean_atom_name(tp['title'])}")
                tp_id = _local_id("LT", f"{kid}:tp:{tp['title']}")
                tp_md = "\n".join([
                    "---",
                    f"local_id: {json.dumps(tp_id)}",
                    'kind: "tip"',
                    f"类别: {json.dumps(tp['category'], ensure_ascii=False)}",
                    f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                    f"来源知识点: {json.dumps(k_path.stem, ensure_ascii=False)}",
                    "---",
                    "",
                    tp["body"],
                    "",
                ])
                _write_rebased_note(tp_path, tp_md, anchor_root)
                counts["tip"] += 1
                child_tips.append(tp_path.stem)

            bound_qs = q_by_sec_kidx.get((sec_key, int(kidx)), []) if kidx is not None else []
            bound_q_ids = [str(q.get("id")) for q in bound_qs]
            bound_q_stems = [Path(str(q.get("output"))).stem for q in bound_qs if q.get("output")]
            for q in bound_qs:
                example_bindings.append({
                    "question_id": q.get("id"),
                    "question_number": q.get("number"),
                    "knowledge_local_id": kid,
                    "knowledge_title": parsed["title"],
                    "knowledge_path": k_rel,
                    "binding_rule": f"prefix-index:{kidx}",
                })

            k_md = "\n".join([
                "---",
                f"local_id: {json.dumps(kid)}",
                'kind: "knowledge"',
                f"source_kind: {json.dumps(parsed['kind'])}",
                f"knowledge_index: {kidx if kidx is not None else 'null'}",
                f"title: {json.dumps(parsed['title'], ensure_ascii=False)}",
                f"section: {json.dumps(sec_title, ensure_ascii=False)}",
                f"来源: {json.dumps(book_title, ensure_ascii=False)}",
                f"包含概念: {json.dumps(child_concepts, ensure_ascii=False)}",
                f"包含公式: {json.dumps(child_formulas, ensure_ascii=False)}",
                f"唯一重点: {json.dumps(foc_path.stem, ensure_ascii=False)}",
                f"包含约定: {json.dumps(child_convs, ensure_ascii=False)}",
                f"包含提示: {json.dumps(child_tips, ensure_ascii=False)}",
                f"关联例题: {json.dumps(bound_q_stems, ensure_ascii=False)}",
                "---",
                "",
                parsed["body"],
                "",
            ])
            _write_rebased_note(k_path, k_md, anchor_root)
            counts["knowledge"] += 1
            sec_knowledge_links.append(f"![[{k_path.stem}]]")
            sec_units_extracted.append({
                "local_id": kid,
                "section_key": sec_key,
                "section": sec_title,
                "knowledge_index": kidx,
                "title": parsed["title"],
                "path": k_rel,
                "concepts": child_concepts,
                "formulas": child_formulas,
                "focus": foc_path.stem,
                "conventions": child_convs,
                "tips": child_tips,
                "bound_question_ids": bound_q_ids,
            })

        # Section 知识串联 chain note (ZERO .canvas)
        chain_stem = _clean_atom_name(sec_title, 40)
        chain_path = _unique_path(knowledge_root / "知识串联", chain_stem)
        chain_lines = [
            "---",
            f"section_key: {json.dumps(sec_key)}",
            f"title: {json.dumps(sec_title, ensure_ascii=False)}",
            f"source: {json.dumps(book_title, ensure_ascii=False)}",
            "canvas: []",
            "---",
            "",
            f"# {sec_title}（知识点与题型串联）",
            "",
        ]
        if mindmap_path is not None:
            chain_lines.append("## 图解课标要点")
            chain_lines.append(f"![[{mindmap_path.stem}]]")
            chain_lines.append("")
        elif mindmap["goals"] or mindmap["notes"]:
            chain_lines.append("## 图解课标要点")
            chain_lines.extend(f"- {g}" for g in mindmap["goals"])
            chain_lines.extend(f"> {n}" for n in mindmap["notes"])
            chain_lines.append("")
        if sec_knowledge_links:
            chain_lines.append("## 必备知识讲解")
            chain_lines.extend(sec_knowledge_links)
            chain_lines.append("")
        if sec_problem_links:
            chain_lines.append("## 想一想 · 问题质疑")
            chain_lines.extend(sec_problem_links)
            chain_lines.append("")
        _write_rebased_note(chain_path, "\n".join(chain_lines).strip() + "\n", anchor_root)
        counts["lesson_chain"] += 1

        unit_records.extend(sec_units_extracted)

    # Guardrail: assert ZERO .canvas files generated anywhere under knowledge_root
    stray_canvas = list(knowledge_root.rglob("*.canvas"))
    if stray_canvas:
        raise RuntimeError(f"Canvas boundary violated in knowledge_root: {stray_canvas}")

    manifest = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "status": "completed",
        "book_title": book_title,
        "knowledge_root": str(knowledge_root),
        "canvas_generated": False,
        "counts": counts,
        "section_mindmaps": section_mindmaps,
        "knowledge_units": unit_records,
        "example_bindings": example_bindings,
    }
    write_json_atomic(manifest_output, manifest, overwrite=True)
    return manifest


def _trim_stream_to_section_title(text: str, section_title: str, next_section_title: str | None) -> str:
    """Trim shared-page leading/trailing lines outside the target section."""
    if not text:
        return text
    lines = text.splitlines()
    norm_sec = re.sub(r"[\s:：|]+", "", section_title)
    start_idx = 0
    for idx, ln in enumerate(lines):
        if norm_sec and norm_sec[:6] in re.sub(r"[\s:：|#]+", "", ln):
            start_idx = idx
            break
    end_idx = len(lines)
    if next_section_title:
        norm_nxt = re.sub(r"[\s:：|]+", "", next_section_title)
        for idx in range(start_idx + 1, len(lines)):
            if norm_nxt and norm_nxt[:6] in re.sub(r"[\s:：|#]+", "", lines[idx]):
                end_idx = idx
                break
    return "\n".join(lines[start_idx:end_idx]).strip()


def extract_knowledge_from_profile(
    profile_path: Path,
    *,
    overwrite: bool = True,
    use_provenance_reflow: bool = True,
    knowledge_root: Path | None = None,
) -> dict[str, Any]:
    """Run BBox column-reflow + Mathmap knowledge atomization for a QTG profile."""
    from .common import load_json, load_profile
    from .layout_reflow import build_section_column_streams, reflow_provenance_file, select_flat_provenance_file

    profile = load_profile(profile_path.resolve(), verify_sources=False)
    staging_root = Path(profile["paths"]["staging_root"])
    graph_root = Path(profile["paths"]["graph_root"])
    from .summary_units import enabled, render
    configured = Path(profile.get("format", {}).get("adapter") or staging_root / "format-adapter.json")
    summary_adapter = load_json(configured) if configured.is_file() else {}
    if enabled(profile, summary_adapter):
        return render(profile, summary_adapter)
    hm_path = staging_root / "hierarchy-manifest.json"
    if not hm_path.is_file():
        raise FileNotFoundError(f"Missing hierarchy-manifest.json in {staging_root}")
    hm = load_json(hm_path)
    source_md_path = Path(hm["source_markdown"])
    raw_lines = source_md_path.read_text(encoding="utf-8-sig").splitlines()

    qm_path = staging_root / "question-type-manifest.json"
    question_entries = load_json(qm_path).get("questions", []) if qm_path.is_file() else []

    adapter_path = staging_root / "format-adapter.json"
    adapter = load_json(adapter_path) if adapter_path.is_file() else {}
    exclude_prefixes = tuple(
        (adapter.get("knowledge") or {}).get("exclude_key_prefixes")
        or ("lxb-", "ans-")
    )

    non_struct = [
        e
        for e in hm.get("entries", [])
        if not e.get("structural_only")
        and not any(str(e.get("key", "")).startswith(pref) for pref in exclude_prefixes)
    ]

    # Build source_page -> (part, page_idx) map & reflow cache if provenance exists
    reflowed_by_source_page: dict[int, dict[str, Any]] = {}
    line_to_pages: dict[int, list[int]] = {}
    spi_path = staging_root / "source-provenance-index.json"
    if use_provenance_reflow and spi_path.is_file():
        spi = load_json(spi_path)
        source_role = str(hm.get("source_role") or "combined")
        src_entry = next((s for s in spi.get("sources", []) if s.get("role") == source_role), None)
        if src_entry:
            for ln_str, hits in (src_entry.get("line_map") or {}).items():
                line_to_pages[int(ln_str)] = [int(h["source_page"]) for h in hits if "source_page" in h]
            page_to_part: dict[int, tuple[int, int]] = {}
            for blk in src_entry.get("blocks", []):
                sp = blk.get("source_page")
                if sp is not None and int(sp) not in page_to_part:
                    page_to_part[int(sp)] = (int(blk.get("part", 1)), int(blk.get("part_page_index", 0)))
            prov_root = staging_root / "raw" / "provenance" / source_role
            conv_rep_path = staging_root / f"{source_role}-conversion-report.json"
            part_count = 1
            if conv_rep_path.is_file():
                part_count = int(load_json(conv_rep_path).get("part_count", 1))
            reflow_cache: dict[int, list[dict[str, Any]]] = {}
            for sp, (part_idx, part_pidx) in page_to_part.items():
                if part_idx not in reflow_cache:
                    part_dir = prov_root / f"part-{part_idx:03d}"
                    if part_dir.is_dir():
                        jsons = sorted(part_dir.glob("*.json"))
                        if jsons:
                            img_prefix = f"images/{source_role}" if part_count == 1 else f"images/{source_role}/part-{part_idx:03d}"
                            reflow_cache[part_idx] = reflow_provenance_file(select_flat_provenance_file(jsons), image_prefix=img_prefix)["pages"]
                for pg in reflow_cache.get(part_idx, []):
                    if int(pg["page_idx"]) == part_pidx:
                        reflowed_by_source_page[sp] = pg
                        break

    sections: list[dict[str, Any]] = []
    for idx, entry in enumerate(non_struct):
        s_line = int(entry["start_line"])
        e_line = int(entry["end_line"])
        nxt_title = str(non_struct[idx + 1].get("title")) if idx + 1 < len(non_struct) else None
        raw_slice = "\n".join(raw_lines[s_line - 1 : e_line])

        pages_in_sec = sorted({
            p
            for ln in range(s_line, e_line + 1)
            for p in line_to_pages.get(ln, [])
            if p in reflowed_by_source_page
        })
        if use_provenance_reflow and pages_in_sec:
            fake_pages = [{**reflowed_by_source_page[sp], "page_idx": sp} for sp in pages_in_sec]
            streams = build_section_column_streams(fake_pages, start_page_idx=pages_in_sec[0], end_page_idx=pages_in_sec[-1])
            left_trimmed = _trim_stream_to_section_title(streams["left_markdown"], str(entry.get("title", "")), nxt_title)
            final_left = left_trimmed or raw_slice
            final_right = streams["right_markdown"]
            if len(final_left.strip()) > 500 and final_left.strip() == final_right.strip():
                raise ConfigurationError(
                    f"Provenance column reflow failed silently for section {entry['key']!r} "
                    f"({entry.get('title')!r}): reflow_used=True produced identical left_markdown and "
                    f"right_markdown ({len(final_left.strip())} chars)."
                )
            sections.append({
                "key": entry["key"],
                "title": entry["title"],
                "header_markdown": streams["header_markdown"],
                "left_markdown": final_left,
                "right_markdown": final_right,
                "reflow_used": True,
                "pages": pages_in_sec,
            })
        else:
            sections.append({
                "key": entry["key"],
                "title": entry["title"],
                "header_markdown": "",
                "left_markdown": raw_slice,
                "right_markdown": raw_slice,
                "reflow_used": False,
                "pages": [],
            })

    target_k_root = knowledge_root or (graph_root / "knowledge_atoms")
    manifest_out = staging_root / "knowledge-manifest.json"
    return extract_and_materialize_knowledge(
        sections,
        book_title=str(profile.get("title") or graph_root.name),
        knowledge_root=target_k_root,
        manifest_output=manifest_out,
        question_entries=question_entries,
        image_anchor_root=graph_root,
        overwrite=overwrite,
    )


def _collect_reflowed_sections(profile_path: Path, *, use_provenance_reflow: bool = True) -> dict[str, Any]:
    """Build BBox-reflowed Left/Right section streams and question anchors from a QTG profile."""
    from .common import load_json, load_profile
    from .layout_reflow import build_section_column_streams, reflow_provenance_file, select_flat_provenance_file

    profile = load_profile(profile_path.resolve(), verify_sources=False)
    staging_root = Path(profile["paths"]["staging_root"])
    graph_root = Path(profile["paths"]["graph_root"])
    hm = load_json(staging_root / "hierarchy-manifest.json")
    raw_lines = Path(hm["source_markdown"]).read_text(encoding="utf-8-sig").splitlines()
    qm_path = staging_root / "question-type-manifest.json"
    questions = load_json(qm_path).get("questions", []) if qm_path.is_file() else []
    adapter_path = staging_root / "format-adapter.json"
    adapter = load_json(adapter_path) if adapter_path.is_file() else {}
    exclude_prefixes = tuple((adapter.get("knowledge") or {}).get("exclude_key_prefixes") or ("lxb-", "ans-"))

    non_struct = [
        e for e in hm.get("entries", [])
        if not e.get("structural_only") and not any(str(e.get("key", "")).startswith(pref) for pref in exclude_prefixes)
    ]

    reflowed_by_source_page: dict[int, dict[str, Any]] = {}
    line_to_pages: dict[int, list[int]] = {}
    spi_path = staging_root / "source-provenance-index.json"
    if use_provenance_reflow and spi_path.is_file():
        spi = load_json(spi_path)
        source_role = str(hm.get("source_role") or "combined")
        src_entry = next((s for s in spi.get("sources", []) if s.get("role") == source_role), None)
        if src_entry:
            for ln_str, hits in (src_entry.get("line_map") or {}).items():
                line_to_pages[int(ln_str)] = [int(h["source_page"]) for h in hits if "source_page" in h]
            page_to_part: dict[int, tuple[int, int]] = {}
            for blk in src_entry.get("blocks", []):
                sp = blk.get("source_page")
                if sp is not None and int(sp) not in page_to_part:
                    page_to_part[int(sp)] = (int(blk.get("part", 1)), int(blk.get("part_page_index", 0)))
            prov_root = staging_root / "raw" / "provenance" / source_role
            conv_rep_path = staging_root / f"{source_role}-conversion-report.json"
            part_count = int(load_json(conv_rep_path).get("part_count", 1)) if conv_rep_path.is_file() else 1
            reflow_cache: dict[int, list[dict[str, Any]]] = {}
            for sp, (part_idx, part_pidx) in page_to_part.items():
                if part_idx not in reflow_cache:
                    part_dir = prov_root / f"part-{part_idx:03d}"
                    jsons = sorted(part_dir.glob("*.json")) if part_dir.is_dir() else []
                    if jsons:
                        img_prefix = f"images/{source_role}" if part_count == 1 else f"images/{source_role}/part-{part_idx:03d}"
                        reflow_cache[part_idx] = reflow_provenance_file(select_flat_provenance_file(jsons), image_prefix=img_prefix)["pages"]
                for pg in reflow_cache.get(part_idx, []):
                    if int(pg["page_idx"]) == part_pidx:
                        reflowed_by_source_page[sp] = pg
                        break

    q_by_sec: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        q_by_sec.setdefault(str(q.get("source_note_key") or ""), []).append(q)

    sections: list[dict[str, Any]] = []
    for idx, entry in enumerate(non_struct):
        s_line, e_line = int(entry["start_line"]), int(entry["end_line"])
        nxt_title = str(non_struct[idx + 1].get("title")) if idx + 1 < len(non_struct) else None
        raw_slice = "\n".join(raw_lines[s_line - 1 : e_line])
        pages_in_sec = sorted({p for ln in range(s_line, e_line + 1) for p in line_to_pages.get(ln, []) if p in reflowed_by_source_page})
        if use_provenance_reflow and pages_in_sec:
            fake_pages = [{**reflowed_by_source_page[sp], "page_idx": sp} for sp in pages_in_sec]
            streams = build_section_column_streams(fake_pages, start_page_idx=pages_in_sec[0], end_page_idx=pages_in_sec[-1])
            left_trimmed = _trim_stream_to_section_title(streams["left_markdown"], str(entry.get("title", "")), nxt_title)
            header_md, left_md, right_md = streams["header_markdown"], (left_trimmed or raw_slice), streams["right_markdown"]
            reflow_used = True
            if len(left_md.strip()) > 500 and left_md.strip() == right_md.strip():
                raise ConfigurationError(
                    f"Provenance column reflow failed silently for section {entry['key']!r} "
                    f"({entry.get('title')!r}): reflow_used=True produced identical left_markdown and "
                    f"right_markdown ({len(left_md.strip())} chars)."
                )
        else:
            header_md, left_md, right_md = "", raw_slice, raw_slice
            reflow_used = False

        sec_rel = str(entry.get("output") or "")
        sec_note_path = str((graph_root / sec_rel).resolve()) if sec_rel else ""
        sections.append({
            "key": entry["key"],
            "title": entry["title"],
            "section_note_path": sec_note_path,
            "header_markdown": header_md,
            "left_markdown": left_md,
            "right_markdown": right_md,
            "reflow_used": reflow_used,
            "pages": pages_in_sec,
            "question_anchors": [
                {
                    "question_id": q.get("id"),
                    "number": q.get("number"),
                    "question_kind": q.get("question_kind"),
                    "output": q.get("output"),
                    "answer_output": q.get("answer_output"),
                }
                for q in q_by_sec.get(str(entry["key"]), [])
            ],
        })
    return {"profile": profile, "sections": sections, "questions": questions}


def export_cooperative_handoff(
    profile_path: Path,
    *,
    output: Path | None = None,
    use_provenance_reflow: bool = True,
) -> dict[str, Any]:
    """Export BBox-reflowed knowledge streams + question anchors for book-llmwiki-chunks-agent."""
    collected = _collect_reflowed_sections(profile_path, use_provenance_reflow=use_provenance_reflow)
    profile = collected["profile"]
    staging_root = Path(profile["paths"]["staging_root"])
    out_path = output or (staging_root / "qtg-to-chunks-handoff.json")
    payload = {
        "schema_version": "qtg-cooperative-handoff/v1",
        "collaboration_mode": "cooperative",
        "book_title": str(profile.get("title") or Path(profile["paths"]["graph_root"]).name),
        "profile_path": str(profile_path.resolve()),
        "vault_root": str(Path(profile["paths"]["vault_root"]).resolve()),
        "graph_root": str(Path(profile["paths"]["graph_root"]).resolve()),
        "staging_root": str(staging_root.resolve()),
        "canvas_allowed": False,
        "section_count": len(collected["sections"]),
        "sections": collected["sections"],
    }
    write_json_atomic(out_path, payload, overwrite=True)
    return {"status": "completed", "handoff_path": str(out_path), "section_count": len(collected["sections"])}


def rewrite_cooperative_section_hubs(
    profile_path: Path,
    *,
    knowledge_manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Replace raw interleaved knowledge dumps in QTG section hubs with clean atom embeds."""
    from .common import load_json, resolve_profile_path

    profile = load_json(resolve_profile_path(profile_path))
    staging_root = Path(profile["paths"]["staging_root"])
    vault_root = Path(profile["paths"]["vault_root"]).resolve()
    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    km_path = knowledge_manifest_path or (staging_root / "knowledge-manifest.json")
    if not km_path.is_file():
        return {"status": "skipped", "reason": "missing-knowledge-manifest", "rewritten": 0}
    km = load_json(km_path)
    if km.get("presentation") == "numbered-summary":
        return {"status": "completed", "rewritten": 0, "reason": "summary units already in hierarchy"}
    k_root = Path(str(km.get("knowledge_root") or (graph_root / "knowledge_atoms"))).resolve()
    hm = load_json(staging_root / "hierarchy-manifest.json")

    by_section_title: dict[str, list[dict[str, Any]]] = {}
    for u in km.get("knowledge_units", []):
        by_section_title.setdefault(str(u.get("section") or ""), []).append(u)

    # Index 知识串联 section chain notes and 问题袋 problems by section title
    chains_by_title: dict[str, Path] = {}
    chain_dir = k_root / "知识串联"
    if chain_dir.is_dir():
        for p in chain_dir.glob("*.md"):
            txt = p.read_text(encoding="utf-8-sig")
            m = re.search(r'(?m)^title:\s*"?(.*?)"?\s*$', txt)
            if m:
                chains_by_title[m.group(1).strip()] = p

    mindmaps_by_sec: dict[str, Path] = {}
    for sm in km.get("section_mindmaps", []):
        p = (k_root / str(sm.get("path") or "")).resolve()
        if p.is_file():
            mindmaps_by_sec[str(sm.get("section") or "")] = p
    mm_dir = k_root / "知识导图"
    if mm_dir.is_dir():
        for p in sorted(mm_dir.glob("*.md")):
            txt = p.read_text(encoding="utf-8-sig")
            m = re.search(r'(?m)^section:\s*"?(.*?)"?\s*$', txt)
            if m and m.group(1).strip() not in mindmaps_by_sec:
                mindmaps_by_sec[m.group(1).strip()] = p

    probs_by_sec: dict[str, list[Path]] = {}
    prob_dir = k_root / "问题袋"
    if prob_dir.is_dir():
        for p in sorted(prob_dir.glob("*.md")):
            txt = p.read_text(encoding="utf-8-sig")
            m = re.search(r'(?m)^section:\s*"?(.*?)"?\s*$', txt)
            if m:
                probs_by_sec.setdefault(m.group(1).strip(), []).append(p)

    def _vault_embed(target: Path) -> str:
        rel = target.resolve().relative_to(vault_root).as_posix()
        return f"![[{rel}]]"

    rewritten: list[str] = []
    for entry in hm.get("entries", []):
        if entry.get("structural_only") or any(str(entry.get("key", "")).startswith(p) for p in ("lxb-", "ans-")):
            continue
        sec_rel = str(entry.get("output") or "")
        if not sec_rel:
            continue
        sec_path = (graph_root / sec_rel).resolve()
        if not sec_path.is_file():
            continue
        sec_title = str(entry.get("title") or "")
        units = by_section_title.get(sec_title, [])
        if not units and sec_title not in probs_by_sec and sec_title not in mindmaps_by_sec:
            continue

        orig_lines = sec_path.read_text(encoding="utf-8-sig").splitlines()
        # Preserve ALL QTG-owned child embeds (![[...]]) not pointing to knowledge_atoms/
        qtg_embeds = [
            ln.strip()
            for ln in orig_lines
            if re.match(r"^!\[\[[^\]]+\]\]$", ln.strip()) and "knowledge_atoms/" not in ln
        ]

        new_lines = [f"# {sec_title}", ""]
        mm_file = mindmaps_by_sec.get(sec_title)
        if mm_file and mm_file.is_file():
            new_lines.extend(["## 图解课标要点", _vault_embed(mm_file), ""])
        else:
            chain_file = chains_by_title.get(sec_title)
            if chain_file and chain_file.is_file():
                c_txt = chain_file.read_text(encoding="utf-8-sig")
                m_goals = re.search(r"(?ms)^## 图解课标要点\n(.*?)(?=\n## |\Z)", c_txt)
                if m_goals and m_goals.group(1).strip():
                    new_lines.extend(["## 图解课标要点", m_goals.group(1).strip(), ""])

        if units:
            new_lines.append("## 必备知识讲解")
            for u in units:
                kp_path = (k_root / str(u["path"])).resolve()
                if kp_path.is_file():
                    new_lines.append(_vault_embed(kp_path))
            new_lines.append("")

        sec_probs = probs_by_sec.get(sec_title, [])
        if sec_probs:
            new_lines.append("## 想一想 · 问题质疑")
            for pr in sec_probs:
                new_lines.append(_vault_embed(pr))
            new_lines.append("")

        if qtg_embeds:
            new_lines.append("## 关键能力构建")
            new_lines.extend(qtg_embeds)
            new_lines.append("")

        write_text_atomic(sec_path, "\n".join(new_lines).rstrip() + "\n", overwrite=True)
        rewritten.append(str(sec_path))

    return {"status": "completed", "rewritten": len(rewritten), "paths": rewritten}
