#!/usr/bin/env python3
"""Independent Markdown presentation & Callout beautification engine for book-to-wiki-graph."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
STAGE_NAME = "markdown-beautification"
THEMES = ("minimal-clean", "minimal-callout", "rich-callout")
DEFAULT_THEME = "minimal-callout"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp"}

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
ANY_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}(?:\s+.*)?$")
EXAMPLE_RE = re.compile(r"^(例(?:题)?\s*\d+)\s*(.*)$")
CONTEXT_RE = re.compile(r"^(问题\s*\d+)\s*(.*)$")

NESTED_TIP_RE = re.compile(
    r"^\s*(?:\*\*)?(分析|思路|点拨)(?:\s*[：:]|\s+|$)(?:\*\*)?\s*(.*)$"
)
NESTED_SUCCESS_RE = re.compile(
    r"^\s*(?:\*\*)?(解|证明|解析|解答)(?:\s*[：:]|\s+|$)(?:\*\*)?\s*(.*)$"
)
INLINE_SUCCESS_RE = re.compile(
    r"(?<![\w])(?:\*\*)?(解|证明|解析|解答)\s*[：:](?:\*\*)?\s*"
)
PAIRED_CONCLUSION_CUE_RE = re.compile(
    r"^\s*(?:\*\*)?(结论|规律|法则|归纳|总结|答|回答)(?:\s*[：:])(?:\*\*)?\s*(.*)$"
)
PAIRED_LAW_TITLE_RE = re.compile(
    r"^\s*(?:\*\*)?([^\s。！？!?；;：:,，]{2,20}(?:法则|定律|定理|性质|公式|规律))(?:\*\*)?(?:[（(][A-Za-z\s-]+[）)])?\s*[：:]?\s*$"
)

TOP_CALLOUT_RE = re.compile(r"^> \[!([^\]]+)\][+-]?(?:\s+(.*))?$")
NESTED_CALLOUT_RE = re.compile(r"^> > \[!([^\]]+)\][+-]?(?:\s+(.*))?$")
EXAMPLE_LABEL_ONLY_CALLOUT_RE = re.compile(
    r"^> \[!example\]-?\s+(例(?:题)?\s*\d+)\s*$"
)

ORNAMENT_HEADING_RE = re.compile(r"^[●•·\s]+$")
PLAIN_ORNAMENT_RE = re.compile(r"^(?:[●•·]\s*){2,}$")
QUOTED_ORNAMENT_RE = re.compile(r"^(?:>\s*)+(?:#{4,6}\s+)?[●•·\s]+$")
RUNNING_PUBLISHER_HEADINGS = {"人民教育出版社", "北京师范大学出版社"}
RUNNING_PUBLISHER_RE = re.compile(r"^[\u4e00-\u9fff]{2,18}出版社$")


def _is_running_publisher_heading(title: str) -> bool:
    """Return True for OCR running headers that consist solely of a publisher name."""
    cleaned = title.strip()
    return cleaned in RUNNING_PUBLISHER_HEADINGS or bool(RUNNING_PUBLISHER_RE.fullmatch(cleaned))
PLAIN_RUNNING_CHAPTER_HEADER_RE = re.compile(
    r"^\s*(?:\d{1,3}\s*)?第[〇零一二三四五六七八九十百\d]+章\s+"
    r"[^。！？!?；;：:\[\]()（）]{1,40}\s*$"
)

LINK_RE = re.compile(
    r"(?<!!)\[([^\]\r\n]*)\]\(((?:[^()\r\n]|\([^()\r\n]*\))*)\)"
)
WIKILINK_RE = re.compile(r"!?\[\[[^\]]+\]\]")
HTML_ANCHOR_RE = re.compile(r"<a\b[^>]*\bhref\s*=", re.IGNORECASE)
CHILD_LINK_LINE_RE = re.compile(
    r"^\s*!\[[^\]]+\]\(((?:[^()]|\([^()]*\))*)\)\s*$"
)
MD_IMAGE_LINE_RE = re.compile(
    r"^(\s*(?:>\s*)*)!\[([^\]]*)\]\(((?:[^()]|\([^()]*\))*)\)\s*$"
)
HTML_IMG_LINE_RE = re.compile(
    r"""^(\s*(?:>\s*)*)<img\b[^>]*?\bsrc=["']([^"']+)["'][^>]*?/?>\s*$""",
    re.IGNORECASE,
)
IMAGE_DEST_RE = re.compile(
    r"!\[[^\]]*\]\(((?:[^()]|\([^()]*\))*)\)|<img\b[^>]*?\bsrc=[\"']([^\"']+)",
    re.IGNORECASE,
)

CAPTION_LINE_RE = re.compile(
    r"^(?:图\s*\d+(?:[.\-]\d+)*(?:\s*[（(][1-9a-zA-Z甲乙丙丁①②③④][）)])?(?:\s+\S.*)?|"
    r"[（(][1-9a-zA-Z甲乙丙丁①②③④][）)](?:\s*[^。！？!?；;\n]{0,25})?|"
    r"(?:甲|乙|丙|丁)\s*图?)$"
)

CIRCLED_NUMBERS = "①②③④⑤⑥⑦⑧⑨⑩"
CIRCLED_MAP = {char: idx for idx, char in enumerate(CIRCLED_NUMBERS, start=1)}
FORMULA_NUMBER_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
FOOTNOTE_DEF_LINE_RE = re.compile(r"^\s*([①②③④⑤⑥⑦⑧⑨⑩])\s*(\S.*)$")
FOOTNOTE_REF_RE = re.compile(r"\[\^(\d+)\]")

DISPLAY_MATH_RE = re.compile(r"\$\$.*?\$\$", re.DOTALL)
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$).*?(?<!\$)\$(?!\$)", re.DOTALL)
MATH_OR_CODE_RE = re.compile(
    r"```.*?```|~~~.*?~~~|\$\$.*?\$\$|(?<![\\$])\$(?!\$).*?(?<!\\)\$|`[^`\n]+`",
    re.DOTALL,
)
SPACED_DIGITS_RE = re.compile(r"(?<=\d)[ \t]+(?=\d)")
SPACE_BEFORE_DECIMAL_RE = re.compile(r"(?<=\d)[ \t]+(?=\.[ \t]*\d)")
SPACE_AFTER_DECIMAL_RE = re.compile(r"(?<=\d\.)[ \t]+(?=\d)")
LEADING_TAG_SUBPART_RE = re.compile(
    r"^(\s*(?:>\s*)*)(?:\$\s*\\tag\{([1-9]\d*)\}\s*\$|\\tag\{([1-9]\d*)\})\s*(.+)$"
)
INLINE_DOUBLE_DOLLAR_RE = re.compile(r"\$\$([^\n$]+?)\$\$")

EXPOSITION_CUE_RE = re.compile(
    r"^(?:可以发现|由此可见|综上(?:所述)?|也就是说|一般地[，,：:\s]|"
    r"由上述.{0,40}?(?:可以得到|可得|得到)|我们规定)"
)
ANSWER_AFTER_QUESTION_CUE_RE = re.compile(
    r"^(?:即(?:\s*$|\s*[，,：:$\\（(])|"
    r"因此(?:\s*$|[，,：:\s])|"
    r"所以(?:\s*$|[，,：:\s])|"
    r"于是(?:\s*$|[，,：:\s])|"
    r"从而(?:\s*$|[，,：:\s])|"
    r"由此(?:可得|得到|可知|可见)|"
    r"由上(?:可得|可知|述)|"
    r"事实上(?:\s*$|[，,：:\s])|"
    r"容易(?:发现|知道|得出|验证)|"
    r"(?:由|根据)(?:上述|前述|以上|上面|前面|前文|该|此|这|其|已知|题意|条件)[^？?\n]{0,30}(?:可得|可知|得到|不难看出|有)|"
    r"(?:由|根据)[^，。！？?\n]{1,20}(?:的定义|的意义|性质|定理|法则|公式|规律|公理|推论)[^？?\n]{0,20}(?:可得|可知|得到|不难看出|有))"
)
QUESTION_COMPLETED_END_RE = re.compile(r"(?:[？?]|交流|讨论|反思)[。！？!）)\s]*$")
FORMAL_DEFINITION_CUE_RE = re.compile(
    r"(?:叫做|叫作|称为|定义为|称之为|记作|规定[：:]?|"
    r"(?:我们称|并称)[^，。；]{0,120}为|^为随机变量[^，。；]{0,100}方差)"
)
COMPARISON_CONDITION_RE = re.compile(
    r"(?:[<>]|\\(?:ne|neq|le|leq|ge|geq|lt|gt)\b)"
)
SUBPART_TOKEN_RE = re.compile(
    r"(?:^|[；;：:？?\n]|\$\s+|例\s*\d+\s*)\s*(?:>\s*)*[（(]([1-9]\d*)[）)]",
    re.MULTILINE,
)
PROCEDURAL_ENUMERATION_CUE_RE = re.compile(
    r"(?:三步曲|步骤如下|过程如下|可概括为|(?:可|可以)?按如下步骤|分为.{0,12}(?:步|类))"
)

CHOICE_DOT_LINE_RE = re.compile(
    r"^(\s*(?:>\s*)*)"
    r"A[\.．、]\s*(.+?)\s+"
    r"B[\.．、]\s*(.+?)"
    r"(?:\s+C[\.．、]\s*(.+?))?"
    r"(?:\s+D[\.．、]\s*(.+?))?\s*$"
)
CHOICE_PAREN_LINE_RE = re.compile(
    r"^(\s*(?:>\s*)*)"
    r"[（(]A[）)]\s*(.+?)\s+"
    r"[（(]B[）)]\s*(.+?)"
    r"(?:\s+[（(]C[）)]\s*(.+?))?"
    r"(?:\s+[（(]D[）)]\s*(.+?))?\s*$"
)


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter_with_trailing_newlines, body_text)."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return "", text
    match = re.match(r"\A(---\r?\n.*?\r?\n---(?:\r?\n)+)(.*)\Z", text, re.DOTALL)
    if match:
        return match.group(1), match.group(2)
    match_eof = re.match(r"\A(---\r?\n.*?\r?\n---\r?\n?)\Z", text, re.DOTALL)
    if match_eof:
        return match_eof.group(1), ""
    return "", text


def is_image_href(href: str) -> bool:
    raw = urllib.parse.unquote(href.strip().strip("<>").split("#", 1)[0].split("?", 1)[0])
    return Path(raw).suffix.casefold() in IMAGE_EXTENSIONS


def marker_for(title: str) -> str | None:
    compact = re.sub(r"\s+", "", title)
    if compact.startswith(("情景引入", "情境引入", "引入", "引导")):
        return "info"
    if compact.startswith(
        (
            "思考",
            "问题",
            "观察",
            "讨论",
            "交流",
            "尝试",
            "想一想",
            "议一议",
            "观察·思考",
            "观察・思考",
            "尝试·交流",
            "尝试・交流",
            "思考·交流",
            "思考・交流",
            "操作·思考",
            "操作・思考",
            "操作·交流",
            "操作・交流",
            "回顾·反思",
            "回顾・反思",
            "探究",
            "实验",
            "做一做",
            "观察与猜想",
            "操作与思考",
        )
    ):
        return "question"
    if compact.startswith(("注意", "易错", "特别注意", "说明")):
        return "warning"
    if compact.startswith(("背景", "旁注", "补充材料")):
        return "tip"
    if compact.startswith(("联系", "区别", "类比", "对照")):
        return "note"
    if compact.startswith(
        ("归纳", "总结", "小结", "方法", "规律", "结论", "性质", "定理", "公理", "法则")
    ):
        return "summary"
    if EXAMPLE_RE.match(title):
        return "example"
    return None


def plain_marker_for(line: str) -> str | None:
    title = line.strip()
    if not title or len(title) > 18:
        return None
    if EXAMPLE_RE.match(title) or CONTEXT_RE.match(title):
        return None
    if re.search(r"[。！？!?；;：:,，]", title):
        return None
    return marker_for(title)


def is_example_cross_reference(stem: str) -> bool:
    compact = stem.lstrip()
    return compact.startswith(
        ("中", "的", "是", "和", "与", "及", "给出", "所述", "所得", "证明用到")
    )


def is_context_cross_reference(stem: str) -> bool:
    return stem.lstrip().startswith(
        ("中", "的", "是", "和", "与", "给出", "所述", "所得")
    )


def is_block_start(line: str) -> bool:
    heading = HEADING_RE.match(line)
    if heading:
        return True
    example = EXAMPLE_RE.match(line)
    if example and not is_example_cross_reference(example.group(2)):
        return True
    context = CONTEXT_RE.match(line)
    if context and not is_context_cross_reference(context.group(2)):
        return True
    return plain_marker_for(line) is not None


def is_functional_callout_boundary(line: str, marker: str) -> bool:
    if CHILD_LINK_LINE_RE.match(line):
        target = CHILD_LINK_LINE_RE.match(line).group(1)
        if not is_image_href(target):
            return True
    if is_block_start(line):
        return True
    if marker not in {"info", "question"}:
        return False
    stripped = line.strip()
    return bool(
        stripped
        and not ("?" in stripped or "？" in stripped)
        and (
            EXPOSITION_CUE_RE.search(stripped)
            or FORMAL_DEFINITION_CUE_RE.search(stripped)
        )
    )


def _block_starts_answer_after_question(
    lines: list[str], pos: int, collected: list[str]
) -> bool:
    """Stop a question callout before derivations, answers, or fill-in rule conclusions."""
    nonblank = [item.strip() for item in collected if item.strip()]
    if not nonblank:
        return False
    last_prompt = nonblank[-1]
    has_prompt = any(
        "？" in item or "?" in item or "交流" in item or "讨论" in item
        for item in nonblank
    )
    if not has_prompt or last_prompt.endswith((":", "：")):
        return False
    if not QUESTION_COMPLETED_END_RE.search(last_prompt):
        return False
    stripped = lines[pos].strip()
    if not stripped:
        return False
    if ANSWER_AFTER_QUESTION_CUE_RE.match(stripped) and not ("?" in stripped or "？" in stripped):
        return True
    if re.search(r"_{3,}|\\_{3,}", stripped) and not ("?" in stripped or "？" in stripped):
        return True
    if stripped.startswith("$$"):
        scan = pos
        in_fence = stripped == "$$" or (stripped.count("$$") % 2 == 1)
        block_lines = [stripped]
        if in_fence:
            scan += 1
            while scan < len(lines):
                nxt = lines[scan].strip()
                block_lines.append(nxt)
                if "$$" in nxt:
                    break
                scan += 1
        block_text = "\n".join(block_lines)
        if "?" in block_text or "？" in block_text:
            return False
        next_line_idx = scan + 1
        while next_line_idx < len(lines) and not lines[next_line_idx].strip():
            next_line_idx += 1
        if next_line_idx < len(lines):
            nxt_stripped = lines[next_line_idx].strip()
            if "?" in nxt_stripped or "？" in nxt_stripped:
                return False
        return True
    return False


def find_functional_callout_end(
    lines: list[str], start: int, marker: str, seed_lines: list[str] | None = None
) -> int:
    end = start
    collected = list(seed_lines or [])
    while end < len(lines) and not is_functional_callout_boundary(lines[end], marker):
        if marker == "question" and _block_starts_answer_after_question(lines, end, collected):
            break
        collected.append(lines[end])
        end += 1
    return end


def trim_blank_edges(lines: list[str]) -> list[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def ensure_blank_before(output: list[str]) -> None:
    if output and output[-1] != "":
        output.append("")


def math_spans(text: str) -> list[tuple[int, int]]:
    display = [(m.start(), m.end()) for m in DISPLAY_MATH_RE.finditer(text)]
    masked = list(text)
    for start, end in display:
        masked[start:end] = " " * (end - start)
    inline = [
        (m.start(), m.end())
        for m in INLINE_MATH_RE.finditer("".join(masked))
    ]
    return sorted(display + inline)


def repair_spaced_digits_in_math(text: str) -> tuple[str, int]:
    """Undo MinerU digit-by-digit spacing only inside TeX spans."""
    repaired = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal repaired
        value = match.group(0)
        value, c1 = SPACE_BEFORE_DECIMAL_RE.subn("", value)
        value, c2 = SPACE_AFTER_DECIMAL_RE.subn("", value)
        value, c3 = SPACED_DIGITS_RE.subn("", value)
        repaired += c1 + c2 + c3
        return value

    text = DISPLAY_MATH_RE.sub(replace, text)
    display_spans = [(m.start(), m.end()) for m in DISPLAY_MATH_RE.finditer(text)]
    masked = list(text)
    for start, end in display_spans:
        masked[start:end] = " " * (end - start)
    inline_matches = list(INLINE_MATH_RE.finditer("".join(masked)))
    for match in reversed(inline_matches):
        text = text[: match.start()] + replace(match) + text[match.end() :]
    return text, repaired


def normalize_inline_double_dollar_in_line(line: str) -> tuple[str, int]:
    """Convert mid-sentence trivial $$...$$ into inline $...$ while keeping standalone display blocks."""
    stripped = re.sub(r"^(?:>\s*)+", "", line).strip()
    if not stripped or stripped.startswith("$$") and stripped.endswith("$$") and stripped.count("$$") == 2:
        return line, 0
    if "$$" not in line or line.count("$$") % 2 != 0:
        return line, 0
    converted = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal converted
        inner = match.group(1).strip()
        if not inner or "\\begin" in inner or "\\\\" in inner or len(inner) > 80:
            return match.group(0)
        converted += 1
        return f"${inner}$"

    return INLINE_DOUBLE_DOLLAR_RE.sub(repl, line), converted


def convert_genuine_footnotes(lines: list[str]) -> tuple[list[str], int]:
    """Convert paired inline ① + bottom ① footnote definitions into [^1] and [^1]: ..."""
    if not lines:
        return lines, 0
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    defs: dict[str, tuple[int, str]] = {}
    scan = end - 1
    while scan >= 0:
        line = lines[scan]
        if not line.strip():
            scan -= 1
            continue
        match = FOOTNOTE_DEF_LINE_RE.match(line)
        if not match:
            break
        symbol, definition = match.group(1), match.group(2).strip()
        # Avoid treating an inline enumeration "① ... ② ..." on the same line or pure math as a footnote definition
        if any(other in definition for other in CIRCLED_NUMBERS if other != symbol):
            break
        defs[symbol] = (scan, definition)
        scan -= 1

    if not defs:
        return lines, 0

    body_limit = min(idx for idx, _ in defs.values())
    body_text = "\n".join(lines[:body_limit])
    spans = math_spans(body_text)

    def in_math(pos: int) -> bool:
        return any(s <= pos < e for s, e in spans)

    valid_symbols: dict[str, int] = {}
    for symbol in defs:
        positions = [
            m.start()
            for m in re.finditer(re.escape(symbol), body_text)
            if not in_math(m.start())
            and m.start() > 0
            and body_text[m.start() - 1] not in {"\n", "\r", " ", "\t", "$"}
        ]
        # Require a unique prose-attached inline reference
        if len(positions) == 1:
            valid_symbols[symbol] = positions[0]

    if not valid_symbols:
        return lines, 0

    updated = list(lines)
    converted = 0
    for symbol in valid_symbols:
        num = CIRCLED_MAP[symbol]
        def_idx, definition = defs[symbol]
        for idx in range(body_limit):
            line = updated[idx]
            if symbol not in line:
                continue
            line_spans = math_spans(line)
            new_line = []
            last = 0
            replaced_here = False
            for m in re.finditer(re.escape(symbol), line):
                if any(s <= m.start() < e for s, e in line_spans):
                    continue
                if m.start() == 0 or line[m.start() - 1] in {" ", "\t", "$"}:
                    continue
                new_line.append(line[last : m.start()])
                new_line.append(f"[^{num}]")
                last = m.end()
                replaced_here = True
            if replaced_here:
                new_line.append(line[last:])
                updated[idx] = "".join(new_line)
                updated[def_idx] = f"[^{num}]: {definition}"
                converted += 1
                break
    return updated, converted


def split_jammed_subparts_and_choices(lines: list[str]) -> tuple[list[str], int, int]:
    """Split jammed inline (1)...(2)... subparts and normalize A/B/C/D choices."""
    result: list[str] = []
    subparts_split = 0
    choices_normalized = 0
    fence: str | None = None
    in_display_math = False

    for line in lines:
        stripped = line.lstrip()
        if fence is not None:
            result.append(line)
            if stripped.startswith(fence):
                fence = None
            continue
        if stripped.startswith(("```", "~~~")):
            result.append(line)
            fence = stripped[:3]
            continue
        if "$$" in line:
            if line.count("$$") % 2 == 1:
                in_display_math = not in_display_math
            result.append(line)
            continue
        if in_display_math or "<table" in line or "</table>" in line or "<tr" in line or "<td" in line or line.lstrip().startswith("|"):
            result.append(line)
            continue

        # Check multiple-choice options on a single line
        dot_match = CHOICE_DOT_LINE_RE.match(line)
        if dot_match:
            prefix = dot_match.group(1)
            opts = [dot_match.group(i) for i in range(2, 6) if dot_match.group(i)]
            if len(opts) >= 2:
                labels = ["A", "B", "C", "D"]
                for label, opt in zip(labels, opts):
                    result.append(f"{prefix}{label}. {opt.strip()}")
                choices_normalized += 1
                continue

        paren_match = CHOICE_PAREN_LINE_RE.match(line)
        if paren_match:
            prefix = paren_match.group(1)
            opts = [paren_match.group(i) for i in range(2, 6) if paren_match.group(i)]
            if len(opts) >= 2:
                labels = ["(A)", "(B)", "(C)", "(D)"]
                formatted = "  ".join(f"{label} {opt.strip()}" for label, opt in zip(labels, opts))
                result.append(f"{prefix}{formatted}")
                choices_normalized += 1
                continue

        # Check jammed inline subparts: e.g. "(1) ...； (2) ..." or "（1）... （2）..." outside math
        # Do not split short-answer summary lines (e.g., "> > [!success] **【答案】** (1) ...；(2) ...")
        unquoted_stripped = re.sub(r"^(?:>\s*)+", "", line).strip()
        if (
            unquoted_stripped.startswith("[!")
            or QTG_ANSWER_LINE_RE.match(unquoted_stripped)
        ):
            result.append(line)
            continue
        spans = math_spans(line)
        subpart_matches = list(
            re.finditer(r"(?:^|(?<=[；;：:。！？!?\s]))([（(][1-9]\d*[）)])(?=\s*\S)", line)
        )
        outside_matches = [
            m
            for m in subpart_matches
            if not any(s <= m.start() < e for s, e in spans)
        ]
        if len(outside_matches) >= 2:
            numbers = [
                int(re.sub(r"[（()）]", "", m.group(1)))
                for m in outside_matches
            ]
            if numbers == list(range(numbers[0], numbers[0] + len(numbers))):
                prefix_match = re.match(r"^(\s*(?:>\s*)*)", line)
                quote_prefix = prefix_match.group(1) if prefix_match else ""
                first_start = outside_matches[0].start(1)
                leading_stem = line[len(quote_prefix) : first_start].strip()
                if leading_stem:
                    result.append(f"{quote_prefix}{leading_stem}")
                for idx, m in enumerate(outside_matches):
                    seg_start = m.start(1)
                    seg_end = (
                        outside_matches[idx + 1].start(1)
                        if idx + 1 < len(outside_matches)
                        else len(line)
                    )
                    segment = line[seg_start:seg_end].strip()
                    if segment:
                        result.append(f"{quote_prefix}{segment}")
                subparts_split += 1
                continue

        result.append(line)

    return result, subparts_split, choices_normalized


def extract_standalone_image(line: str) -> tuple[str, str, str] | None:
    """Return (quote_prefix, alt_text, src) if line is a standalone image (not a .md note embed)."""
    md_match = MD_IMAGE_LINE_RE.match(line)
    if md_match:
        prefix, alt, src = md_match.group(1), md_match.group(2).strip(), md_match.group(3).strip()
        if is_image_href(src):
            return prefix, alt, src
        return None
    html_match = HTML_IMG_LINE_RE.match(line)
    if html_match:
        prefix, src = html_match.group(1), html_match.group(2).strip()
        if is_image_href(src):
            return prefix, "", src
    return None


def extract_caption_line(line: str, expected_prefix: str) -> str | None:
    """Return caption text if line is an image caption at the same quote depth."""
    prefix_match = re.match(r"^(\s*(?:>\s*)*)(.*)$", line)
    if not prefix_match:
        return None
    prefix, body = prefix_match.group(1), prefix_match.group(2).strip()
    if prefix.replace(" ", "") != expected_prefix.replace(" ", ""):
        return None
    if not body or len(body) > 60:
        return None
    if CAPTION_LINE_RE.match(body):
        return body
    return None


def format_images_in_lines(lines: list[str]) -> tuple[list[str], int, int]:
    """Keep Obsidian-native ![alt](src) syntax, normalize standalone <img src=.../> to ![](src), and keep captions adjacent with clean blank lines."""
    output: list[str] = []
    multi_image_groups = 0
    single_images_centered = 0
    index = 0
    in_html_block = False

    while index < len(lines):
        line = lines[index]
        stripped_unquoted = re.sub(r"^(?:>\s*)+", "", line).strip()
        if stripped_unquoted.startswith(("<div", "<table")):
            in_html_block = True
        if in_html_block:
            output.append(line)
            if (
                stripped_unquoted.startswith(("</div>", "</table>"))
                or "</div>" in stripped_unquoted
                or "</table>" in stripped_unquoted
            ):
                in_html_block = False
            index += 1
            continue

        img = extract_standalone_image(line)
        if img is None:
            output.append(line)
            index += 1
            continue

        prefix, alt, src = img
        prefix_clean = prefix.rstrip()
        q_line = lambda s: f"{prefix_clean} {s}" if prefix_clean else s
        q_blank = prefix_clean if prefix_clean else ""

        if (
            output
            and output[-1] != q_blank
            and not TOP_CALLOUT_RE.match(output[-1])
            and not NESTED_CALLOUT_RE.match(output[-1])
        ):
            output.append(q_blank)

        output.append(q_line(f"![{alt}]({src})"))
        single_images_centered += 1
        cursor = index + 1

        # Look ahead for an adjacent caption line (allowing at most one blank line between image and caption)
        lookahead = cursor
        while (
            lookahead < len(lines)
            and re.sub(r"^(?:>\s*)+", "", lines[lookahead]).strip() == ""
            and lines[lookahead].replace(" ", "") == prefix.replace(" ", "")
        ):
            lookahead += 1
        if lookahead < len(lines):
            maybe_cap = extract_caption_line(lines[lookahead], prefix)
            if maybe_cap is not None:
                output.append(q_line(maybe_cap))
                cursor = lookahead + 1

        if cursor < len(lines) and lines[cursor].strip() != q_blank:
            output.append(q_blank)
        index = cursor

    return output, multi_image_groups, single_images_centered


def append_clean_body(
    output: list[str],
    body: list[str],
    *,
    active_title: str = "",
    format_reasoning: bool = True,
) -> None:
    """Append a minimal-clean block body without Callouts, using bold labels for reasoning and conclusions."""
    in_display_math = False
    in_reasoning = False
    trimmed_body = trim_blank_edges(body)

    if trimmed_body and active_title:
        first_compact = re.sub(r"\s+", "", trimmed_body[0].strip())
        title_compact = re.sub(r"\s+", "", active_title.strip())
        if first_compact and first_compact == title_compact:
            trimmed_body = trim_blank_edges(trimmed_body[1:])

    idx = 0
    while idx < len(trimmed_body):
        raw = trimmed_body[idx]
        if in_display_math or "$$" in raw:
            output.append(raw)
            if raw.count("$$") % 2:
                in_display_math = not in_display_math
            idx += 1
            continue

        tip = NESTED_TIP_RE.match(raw) if format_reasoning else None
        success = NESTED_SUCCESS_RE.match(raw) if format_reasoning else None
        if tip or success:
            match = tip or success
            assert match is not None
            ensure_blank_before(output)
            label = match.group(1)
            remainder = match.group(2).strip()
            inline_success = INLINE_SUCCESS_RE.search(remainder) if tip else None
            if inline_success:
                analysis = remainder[: inline_success.start()].rstrip()
                output.append(f"**{label}：** {analysis}" if analysis else f"**{label}：**")
                output.append("")
                sol_label = inline_success.group(1)
                solution = remainder[inline_success.end() :].strip()
                output.append(f"**{sol_label}：** {solution}" if solution else f"**{sol_label}：**")
                in_reasoning = True
                idx += 1
                continue
            output.append(f"**{label}：** {remainder}" if remainder else f"**{label}：**")
            in_reasoning = True
            idx += 1
            continue

        if format_reasoning:
            paired_cue = PAIRED_CONCLUSION_CUE_RE.match(raw)
            law_title = PAIRED_LAW_TITLE_RE.match(raw) if idx + 1 < len(trimmed_body) else None
            if paired_cue:
                label, remainder = paired_cue.group(1), paired_cue.group(2).strip()
                ensure_blank_before(output)
                output.append(f"**{label}：** {remainder}" if remainder else f"**{label}：**")
                in_reasoning = True
                idx += 1
                continue
            if law_title:
                title_text = law_title.group(1).strip()
                ensure_blank_before(output)
                output.append(f"**{title_text}**")
                in_reasoning = True
                idx += 1
                continue

        inline_success = (
            INLINE_SUCCESS_RE.search(raw)
            if format_reasoning and in_reasoning
            else None
        )
        if inline_success:
            prefix_text = raw[: inline_success.start()].rstrip()
            if prefix_text:
                output.append(prefix_text)
            ensure_blank_before(output)
            sol_label = inline_success.group(1)
            solution = raw[inline_success.end() :].strip()
            output.append(f"**{sol_label}：** {solution}" if solution else f"**{sol_label}：**")
            in_reasoning = True
            idx += 1
            continue

        if in_reasoning and not raw.strip():
            next_nonblank = ""
            for lookahead in range(idx + 1, len(trimmed_body)):
                if trimmed_body[lookahead].strip():
                    next_nonblank = trimmed_body[lookahead].strip()
                    break
            prev_line = output[-1] if output else ""
            if (
                next_nonblank
                and not next_nonblank.startswith(("$$", "<div", "<table", "![", "<img"))
                and not NESTED_TIP_RE.match(next_nonblank)
                and not NESTED_SUCCESS_RE.match(next_nonblank)
                and not prev_line.endswith(("$$", "</div>", "</table>"))
            ):
                idx += 1
                continue

        output.append(raw)
        idx += 1


def append_quoted_body(
    output: list[str],
    body: list[str],
    *,
    example: bool,
    stem_in_marker: bool = False,
    nest_reasoning: bool = False,
    nested_callouts: bool = True,
    active_title: str = "",
    paired_conclusion_callout: str | None = None,
) -> None:
    """Append one complete Callout body, using either depth-2 Callout nesting (rich-callout) or depth-1 bold labels (minimal-callout)."""
    nested_depth: str | None = None
    in_reasoning = False
    in_display_math = False
    stem_pending = example and not stem_in_marker
    trimmed_body = trim_blank_edges(body)

    # Deduplicate leading functional label if it repeats the Callout title
    if trimmed_body and active_title:
        first_compact = re.sub(r"\s+", "", trimmed_body[0].strip())
        title_compact = re.sub(r"\s+", "", active_title.strip())
        if first_compact and first_compact == title_compact:
            trimmed_body = trim_blank_edges(trimmed_body[1:])

    if stem_in_marker and not trimmed_body:
        output.append(">")
        return

    idx = 0
    while idx < len(trimmed_body):
        raw = trimmed_body[idx]
        if in_display_math or "$$" in raw:
            prefix = nested_depth or ">"
            output.append(prefix if not raw.strip() else f"{prefix} {raw}")
            if raw.count("$$") % 2:
                in_display_math = not in_display_math
            idx += 1
            continue

        if stem_pending and raw.strip():
            output.append(f"> {raw}")
            stem_pending = False
            idx += 1
            continue

        may_nest = example or nest_reasoning
        tip = NESTED_TIP_RE.match(raw) if may_nest else None
        success = NESTED_SUCCESS_RE.match(raw) if may_nest else None

        if tip or success:
            match = tip or success
            assert match is not None
            if output and output[-1] not in {">", "> >"} and not TOP_CALLOUT_RE.match(output[-1]):
                output.append(">")
            label = match.group(1)
            remainder = match.group(2).strip()
            inline_success = INLINE_SUCCESS_RE.search(remainder) if tip else None
            if nested_callouts:
                callout = "tip" if tip else "success"
                output.append(f"> > [!{callout}]- {label}")
                if inline_success:
                    analysis = remainder[: inline_success.start()].rstrip()
                    if analysis:
                        output.append(f"> > {analysis}")
                    output.append(">")
                    output.append(f"> > [!success]- {inline_success.group(1)}")
                    solution = remainder[inline_success.end() :].strip()
                    if solution:
                        output.append(f"> > {solution}")
                    nested_depth = "> >"
                    in_reasoning = True
                    idx += 1
                    continue
                if remainder:
                    output.append(f"> > {remainder}")
                nested_depth = "> >"
                in_reasoning = True
                idx += 1
                continue
            else:
                if inline_success:
                    analysis = remainder[: inline_success.start()].rstrip()
                    output.append(f"> **{label}：** {analysis}" if analysis else f"> **{label}：**")
                    output.append(">")
                    sol_label = inline_success.group(1)
                    solution = remainder[inline_success.end() :].strip()
                    output.append(f"> **{sol_label}：** {solution}" if solution else f"> **{sol_label}：**")
                else:
                    output.append(f"> **{label}：** {remainder}" if remainder else f"> **{label}：**")
                in_reasoning = True
                idx += 1
                continue

        # Check non-example paired conclusion nesting (Section 2.4.4)
        if not example and nest_reasoning:
            paired_cue = PAIRED_CONCLUSION_CUE_RE.match(raw)
            law_title = PAIRED_LAW_TITLE_RE.match(raw) if idx + 1 < len(trimmed_body) else None
            if paired_cue:
                label, remainder = paired_cue.group(1), paired_cue.group(2).strip()
                if output and output[-1] not in {">", "> >"} and not TOP_CALLOUT_RE.match(output[-1]):
                    output.append(">")
                if nested_callouts:
                    callout_kind = paired_conclusion_callout or (
                        "success" if label in {"答", "回答"} else "summary"
                    )
                    collapse = "-" if callout_kind == "success" else ""
                    output.append(f"> > [!{callout_kind}]{collapse} {label}")
                    if remainder:
                        output.append(f"> > {remainder}")
                    nested_depth = "> >"
                else:
                    output.append(f"> **{label}：** {remainder}" if remainder else f"> **{label}：**")
                in_reasoning = True
                idx += 1
                continue
            if law_title:
                title_text = law_title.group(1).strip()
                if output and output[-1] not in {">", "> >"} and not TOP_CALLOUT_RE.match(output[-1]):
                    output.append(">")
                if nested_callouts:
                    callout_kind = paired_conclusion_callout or "abstract"
                    output.append(f"> > [!{callout_kind}] {title_text}")
                    nested_depth = "> >"
                else:
                    output.append(f"> **{title_text}**")
                in_reasoning = True
                idx += 1
                continue

        inline_success = (
            INLINE_SUCCESS_RE.search(raw)
            if may_nest and in_reasoning
            else None
        )
        if inline_success:
            prefix_text = raw[: inline_success.start()].rstrip()
            sol_label = inline_success.group(1)
            solution = raw[inline_success.end() :].strip()
            if nested_callouts:
                if prefix_text:
                    output.append(f"> > {prefix_text}")
                output.append(">")
                output.append(f"> > [!success]- {sol_label}")
                if solution:
                    output.append(f"> > {solution}")
                nested_depth = "> >"
            else:
                if prefix_text:
                    output.append(f"> {prefix_text}")
                output.append(">")
                output.append(f"> **{sol_label}：** {solution}" if solution else f"> **{sol_label}：**")
            in_reasoning = True
            idx += 1
            continue

        # Compact redundant blank lines inside reasoning chains unless around display math or image blocks
        if in_reasoning and not raw.strip():
            next_nonblank = ""
            for lookahead in range(idx + 1, len(trimmed_body)):
                if trimmed_body[lookahead].strip():
                    next_nonblank = trimmed_body[lookahead].strip()
                    break
            prev_line = output[-1] if output else ""
            if (
                next_nonblank
                and not next_nonblank.startswith(("$$", "<div", "<table", "![", "<img"))
                and not NESTED_TIP_RE.match(next_nonblank)
                and not NESTED_SUCCESS_RE.match(next_nonblank)
                and not prev_line.endswith(("$$", "</div>", "</table>"))
            ):
                idx += 1
                continue

        prefix = nested_depth or ">"
        output.append(prefix if not raw.strip() else f"{prefix} {raw}")
        idx += 1


def compact_existing_example_stems(text: str) -> tuple[str, int]:
    """Normalize an already-callout-formatted example to compact single-line stems."""
    lines = text.splitlines()
    compacted = 0
    index = 0
    while index + 1 < len(lines):
        marker = EXAMPLE_LABEL_ONLY_CALLOUT_RE.match(lines[index])
        stem_index = index + 1
        while stem_index < len(lines) and lines[stem_index].strip() == ">":
            stem_index += 1
        stem_line = lines[stem_index] if stem_index < len(lines) else ""
        if (
            marker
            and stem_line.startswith("> ")
            and not stem_line.startswith("> >")
            and not TOP_CALLOUT_RE.match(stem_line)
        ):
            stem = stem_line[2:].strip()
            if stem and not stem.startswith(("<div", "<table", "$$", "![", "<img")):
                lines[index] = f"> [!example]- {marker.group(1)} {stem}"
                del lines[stem_index]
                compacted += 1
                if index + 1 >= len(lines) or not lines[index + 1].startswith(">"):
                    lines.insert(index + 1, ">")
        index += 1
    return "\n".join(lines) + ("\n" if lines else ""), compacted


def nest_existing_reasoning_blocks(text: str) -> tuple[str, int]:
    """Repair flattened reasoning inside an existing top-level Callout."""
    lines = text.splitlines()
    nested = 0
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.startswith("> ") or line.startswith("> >"):
            index += 1
            continue
        body = line[2:]
        tip = NESTED_TIP_RE.match(body)
        success = NESTED_SUCCESS_RE.match(body)
        match = tip or success
        if match is None:
            index += 1
            continue
        callout = "tip" if tip else "success"
        lines[index] = f"> > [!{callout}]- {match.group(1)}"
        remainder = match.group(2).strip()
        if remainder:
            lines.insert(index + 1, f"> > {remainder}")
            index += 1
        nested += 1
        position = index + 1
        while position < len(lines) and lines[position].startswith(">"):
            if lines[position].startswith("> >"):
                position += 1
                continue
            if TOP_CALLOUT_RE.match(lines[position]):
                break
            lines[position] = (
                "> >"
                if lines[position].strip() == ">"
                else f"> > {lines[position][1:].lstrip()}"
            )
            position += 1
        index = position
    return "\n".join(lines) + ("\n" if lines else ""), nested


def detach_owned_child_links(text: str) -> tuple[str, int]:
    """Close an existing Callout before an owned child note embed."""
    lines = text.splitlines()
    detached = 0
    index = 0
    while index < len(lines):
        if not TOP_CALLOUT_RE.match(lines[index]):
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end].startswith(">"):
            body = lines[end][2:] if lines[end].startswith("> ") else ""
            m = CHILD_LINK_LINE_RE.match(body)
            if m and not is_image_href(m.group(1)):
                while end > index + 1 and lines[end - 1].strip() in {">", "> >"}:
                    del lines[end - 1]
                    end -= 1
                if end > index + 1 and lines[end - 1] != "":
                    lines.insert(end, "")
                    end += 1
                while end < len(lines) and lines[end].startswith(">"):
                    current = lines[end]
                    if TOP_CALLOUT_RE.match(current):
                        break
                    lines[end] = (
                        ""
                        if current.strip() in {">", "> >"}
                        else re.sub(r"^(?:>\s*)+", "", current)
                    )
                    end += 1
                detached += 1
                break
            end += 1
        index = max(end, index + 1)
    return "\n".join(lines) + ("\n" if lines else ""), detached


def ensure_block_blank_lines(lines: list[str]) -> list[str]:
    """Ensure blank lines around headings, display math blocks, tables, and HTML image containers."""
    result: list[str] = []
    in_display_math = False
    in_fence: str | None = None

    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        if in_fence is not None:
            result.append(line)
            if stripped.startswith(in_fence):
                in_fence = None
            continue
        if stripped.startswith(("```", "~~~")):
            ensure_blank_before(result)
            result.append(line)
            in_fence = stripped[:3]
            continue

        quote_match = re.match(r"^((?:>\s*)*)(.*)$", line)
        q_prefix = quote_match.group(1).rstrip() if quote_match else ""
        unquoted = quote_match.group(2).strip() if quote_match else line.strip()
        blank_token = q_prefix

        if unquoted.startswith("$$"):
            single_line_block = unquoted.endswith("$$") and len(unquoted) > 2 and unquoted.count("$$") == 2
            if not in_display_math:
                if result and result[-1] != blank_token and not TOP_CALLOUT_RE.match(result[-1]) and not NESTED_CALLOUT_RE.match(result[-1]):
                    result.append(blank_token)
                result.append(line)
                if not single_line_block and unquoted.count("$$") % 2 == 1:
                    in_display_math = True
                elif idx + 1 < len(lines) and lines[idx + 1].strip() != blank_token:
                    result.append(blank_token)
                continue
            else:
                result.append(line)
                if unquoted.count("$$") % 2 == 1:
                    in_display_math = False
                    if idx + 1 < len(lines) and lines[idx + 1].strip() != blank_token:
                        result.append(blank_token)
                continue

        if in_display_math:
            result.append(line)
            continue

        if not q_prefix and HEADING_RE.match(line):
            ensure_blank_before(result)
            result.append(line)
            if idx + 1 < len(lines) and lines[idx + 1].strip() != "":
                result.append("")
            continue

        result.append(line)

    # Compress runs of consecutive blank / quoted-blank tokens
    compacted: list[str] = []
    prev_blank: str | None = None
    for line in result:
        if line in {"", ">", "> >"}:
            if line != prev_blank:
                compacted.append(line)
            prev_blank = line
        else:
            prev_blank = None
            compacted.append(line)
    while compacted and compacted[-1] == "":
        compacted.pop()
    return compacted


INLINE_ANSWER_SUBCALLOUT_RE = re.compile(
    r"^> > \[!success\][+-]?\s+(?:\*\*)?【(?:正确答案|答案)】(?:\*\*)?\s+\S"
)
QTG_OUTER_CALLOUT_RE = re.compile(r"^> \[!(?:success|faq)\][+-]?(?:\s+(.*))?$")
QTG_ANSWER_LINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:正确答案|答案)】|(?:正确答案|答案)\s*[：:])(?:\*\*)?\s*(.*)$"
)
QTG_ANALYSIS_LINE_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:分析|思路导航|思路点拨)】|(?:分析|思路导航|思路点拨|思路|点拨)\s*[：:])(?:\*\*)?\s*(.*)$"
)
QTG_RESOLUTION_BRACKET_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?【(?:答案与解析|答案及解析|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|证明|解)】(?:\*\*)?\s*(.*)$"
)
QTG_RESOLUTION_COLON_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(答案与解析|答案及解析|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|证明|解)\s*[：:](?:\*\*)?\s*(.*)$"
)
QTG_SUBCALLOUT_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:反思|教学反思|题后反思)】|(?:反思|教学反思|题后反思)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【反思】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:总结|规律总结|归纳总结)】|(?:总结|规律总结|归纳总结|归纳|小结)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【总结】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:规律方法|方法技巧|方法总结)】|(?:规律方法|方法技巧|方法总结)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【规律方法】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:名师点睛|点睛|名师点拨)】|(?:名师点睛|点睛|名师点拨)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【名师点睛】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:点悟|敲黑板)】|(?:点悟|敲黑板)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【点悟】",
    ),
    (
        "warning",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:易错警示|避坑|易错点)】|(?:易错警示|避坑|易错点)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【易错警示】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:二级结论|核心结论)】|(?:二级结论|核心结论)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【二级结论】",
    ),
    (
        "tip",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:多种解法|另解|一题多解|其他解法)】|(?:多种解法|另解|一题多解|其他解法)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【多种解法】",
    ),
    (
        "note",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:考点|相关考点)】|(?:考点|相关考点)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【考点】",
    ),
    (
        "note",
        re.compile(
            r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:【(?:链接教材|教材链接)】|(?:链接教材|教材链接)\s*[：:])(?:\*\*)?\s*(.*)$"
        ),
        "【链接教材】",
    ),
]
SOLUTION_LINE_START_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:"
    r"【(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|证明|解)】"
    r"|(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|思路|点拨|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|证明|解)\s*[：:]"
    r")(?:\*\*)?"
)
INLINE_SOLUTION_START_RE = re.compile(
    r"(?<=[。！？!?.＄$）)\s])\s*"
    r"(?=(?:\*\*)?(?:"
    r"【(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|证明|解)】"
    r"|(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|思路|点拨|解析|详解|详细解答|解答|解法\s*\d*|解法[一二三四五]|证法\s*\d*|证法[一二三四五]|解)\s*[：:]"
    r"))"
)
SUBPART_LINE_START_RE = re.compile(r"^\s*[（(][1-9]\d*[）)]\s*\S")


def unwrap_question_note_callouts(lines: list[str]) -> tuple[list[str], str | None]:
    """Unwrap legacy > [!example] or existing Question Type Graph > [!success]- callouts for idempotent formatting."""
    unwrapped: list[str] = []
    callout_title: str | None = None
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        ex_call = re.match(r"^> \[!example\][+-]?(?:\s+(.*))?$", line)
        if ex_call:
            header_stem = (ex_call.group(1) or "").strip()
            if header_stem:
                unwrapped.append(header_stem)
            idx += 1
            pending_cue: str | None = None
            while idx < len(lines) and lines[idx].startswith(">"):
                qline = lines[idx]
                nested_m = re.match(r"^> > \[!(?:tip|success|note)\][+-]?\s*(.+?)\s*$", qline)
                if nested_m:
                    cue = nested_m.group(1).replace("**", "").strip()
                    if not cue.endswith(("：", ":", "】")):
                        cue = f"{cue}："
                    pending_cue = cue
                    idx += 1
                    continue
                body_text = re.sub(r"^(?:>\s*)+", "", qline)
                if pending_cue and body_text.strip():
                    unwrapped.append(f"{pending_cue}{body_text.strip()}")
                    pending_cue = None
                else:
                    unwrapped.append(body_text)
                idx += 1
            continue

        qtg_call = QTG_OUTER_CALLOUT_RE.match(line)
        if qtg_call:
            title_cand = (qtg_call.group(1) or "").strip()
            if title_cand:
                callout_title = title_cand
            idx += 1
            while idx < len(lines) and lines[idx].startswith(">"):
                qline = lines[idx]
                ans_m = re.match(
                    r"^> > \[!success\][+-]?\s*(?:\*\*)?【(正确答案|答案)】(?:\*\*)?\s*(.*)$",
                    qline,
                )
                if ans_m:
                    val = ans_m.group(2).strip()
                    if val and val != "详见解析":
                        unwrapped.append(f"【{ans_m.group(1)}】{val}")
                    idx += 1
                    continue
                sub_m = re.match(
                    r"^> > \[!(?:note|tip|warning)\][+-]?\s*(?:\*\*)?(【[^】]+】)(?:\*\*)?\s*(.*)$",
                    qline,
                )
                if sub_m:
                    tag, rem = sub_m.group(1), sub_m.group(2).strip()
                    unwrapped.append(f"{tag}{rem}" if rem else tag)
                    idx += 1
                    continue
                if qline.strip() == ">":
                    idx += 1
                    continue
                body_text = re.sub(r"^> >\s?|^>\s?", "", qline)
                unwrapped.append(body_text)
                idx += 1
            continue

        unwrapped.append(line)
        idx += 1
    return unwrapped, callout_title


def split_question_and_solution(lines: list[str]) -> tuple[list[str], list[str]]:
    """Split a worked-example or exercise note into (stem_lines, solution_lines)."""
    stem_lines: list[str] = []
    solution_lines: list[str] = []
    in_solution = False
    in_display_math = False
    fence: str | None = None

    for line in lines:
        stripped = line.lstrip()
        if fence is not None:
            (solution_lines if in_solution else stem_lines).append(line)
            if stripped.startswith(fence):
                fence = None
            continue
        if stripped.startswith(("```", "~~~")):
            (solution_lines if in_solution else stem_lines).append(line)
            fence = stripped[:3]
            continue

        if not in_solution and not in_display_math:
            if SOLUTION_LINE_START_RE.match(line):
                in_solution = True
                solution_lines.append(line)
                if line.count("$$") % 2 == 1:
                    in_display_math = not in_display_math
                continue
            spans = math_spans(line)
            inline_m = next(
                (
                    m
                    for m in INLINE_SOLUTION_START_RE.finditer(line)
                    if not any(s <= m.start() < e for s, e in spans)
                    and line[: m.start()].strip()
                ),
                None,
            )
            if inline_m is not None:
                stem_lines.append(line[: inline_m.start()].rstrip())
                solution_lines.append(line[inline_m.end() :].lstrip())
                in_solution = True
                if line.count("$$") % 2 == 1:
                    in_display_math = not in_display_math
                continue

        if line.count("$$") % 2 == 1:
            in_display_math = not in_display_math
        (solution_lines if in_solution else stem_lines).append(line)

    return stem_lines, solution_lines


def _compact_reasoning_paragraph_lines(lines: list[str]) -> list[str]:
    """Preserve blank lines before subparts, display math, and images while compacting mid-sentence blank lines."""
    trimmed = trim_blank_edges(lines)
    result: list[str] = []
    idx = 0
    while idx < len(trimmed):
        raw = trimmed[idx]
        if not raw.strip():
            next_nonblank = ""
            for lookahead in range(idx + 1, len(trimmed)):
                if trimmed[lookahead].strip():
                    next_nonblank = trimmed[lookahead].strip()
                    break
            prev_line = result[-1].strip() if result else ""
            keep_blank = (
                not next_nonblank
                or next_nonblank.startswith(("$$", "<div", "<table", "![", "<img"))
                or bool(SUBPART_LINE_START_RE.match(next_nonblank))
                or prev_line.endswith(("$$", "</div>", "</table>"))
            )
            if keep_blank:
                if result and result[-1] != "":
                    result.append("")
            idx += 1
            continue
        result.append(raw)
        idx += 1
    return trim_blank_edges(result)


def format_qtg_answer_callout(
    solution_lines: list[str],
    *,
    callout_title: str = "答案与解析",
    enable_callouts: bool = True,
) -> list[str]:
    """Format solution lines into Question Type Graph's 4-part Callout structure (or bold clean labels when enable_callouts=False)."""
    trimmed = trim_blank_edges(solution_lines)
    if not trimmed:
        return []

    # Pre-split inline 分析...解... on the same line
    expanded: list[str] = []
    for raw in trimmed:
        ans_m = QTG_ANSWER_LINE_RE.match(raw)
        if ans_m:
            rem = ans_m.group(1).strip()
            inline_tag = re.search(
                r"(?=【(?:分析|思路导航|思路点拨|解析|详解|详细解答|解答|证明|解)】)",
                rem,
            )
            if inline_tag and rem[: inline_tag.start()].strip():
                expanded.append(f"【答案】{rem[: inline_tag.start()].strip()}")
                expanded.append(rem[inline_tag.start() :].strip())
                continue
        ana_m = QTG_ANALYSIS_LINE_RE.match(raw)
        if ana_m:
            rem = ana_m.group(1).strip()
            inline_succ = INLINE_SUCCESS_RE.search(rem)
            if inline_succ:
                ana_part = rem[: inline_succ.start()].rstrip()
                sol_label = inline_succ.group(1)
                sol_part = rem[inline_succ.end() :].strip()
                expanded.append(f"分析：{ana_part}" if ana_part else "【分析】")
                expanded.append(f"{sol_label}：{sol_part}" if sol_part else f"{sol_label}：")
                continue
        expanded.append(raw)

    answer_value: str | None = None
    analysis_lines: list[str] = []
    resolution_lines: list[str] = []
    sub_callouts: list[tuple[str, str, list[str]]] = []
    state = "resolution"
    in_display_math = False

    for raw in expanded:
        if in_display_math:
            if state == "analysis":
                analysis_lines.append(raw)
            elif state == "sub" and sub_callouts:
                sub_callouts[-1][2].append(raw)
            else:
                resolution_lines.append(raw)
            if raw.count("$$") % 2 == 1:
                in_display_math = not in_display_math
            continue

        if raw.count("$$") % 2 == 1:
            in_display_math = not in_display_math

        ans_m = QTG_ANSWER_LINE_RE.match(raw)
        if ans_m and answer_value is None:
            rem = ans_m.group(1).strip()
            if rem:
                answer_value = rem
                state = "resolution"
            else:
                state = "answer"
            continue

        ana_m = QTG_ANALYSIS_LINE_RE.match(raw)
        if ana_m:
            state = "analysis"
            rem = ana_m.group(1).strip()
            if rem:
                analysis_lines.append(rem)
            continue

        matched_sub = False
        for c_type, pat, std_title in QTG_SUBCALLOUT_PATTERNS:
            sub_m = pat.match(raw)
            if sub_m:
                state = "sub"
                rem = sub_m.group(1).strip()
                sub_callouts.append((c_type, std_title, [rem] if rem else []))
                matched_sub = True
                break
        if matched_sub:
            continue

        res_br = QTG_RESOLUTION_BRACKET_RE.match(raw)
        if res_br:
            state = "resolution"
            rem = res_br.group(1).strip()
            if rem:
                resolution_lines.append(rem)
            continue

        res_col = QTG_RESOLUTION_COLON_RE.match(raw)
        if res_col:
            state = "resolution"
            label = res_col.group(1).strip()
            rem = res_col.group(2).strip()
            if label in {"解析", "详解", "详细解答", "解答", "答案与解析", "答案及解析"}:
                if rem:
                    resolution_lines.append(rem)
            else:
                resolution_lines.append(f"{label}：{rem}" if rem else f"{label}：")
            continue

        if state == "answer":
            if raw.strip() and answer_value is None:
                answer_value = raw.strip()
                state = "resolution"
                continue
        elif state == "analysis":
            inline_succ = INLINE_SUCCESS_RE.search(raw)
            if inline_succ:
                prefix_text = raw[: inline_succ.start()].rstrip()
                if prefix_text:
                    analysis_lines.append(prefix_text)
                sol_label = inline_succ.group(1)
                sol_part = raw[inline_succ.end() :].strip()
                state = "resolution"
                resolution_lines.append(
                    f"{sol_label}：{sol_part}" if sol_part else f"{sol_label}："
                )
                continue
            analysis_lines.append(raw)
            continue
        elif state == "sub" and sub_callouts:
            sub_callouts[-1][2].append(raw)
            continue

        resolution_lines.append(raw)

    clean_analysis = _compact_reasoning_paragraph_lines(analysis_lines)
    clean_resolution = _compact_reasoning_paragraph_lines(resolution_lines)

    if not enable_callouts:
        clean_out: list[str] = []
        if answer_value and answer_value != "详见解析":
            clean_out.append(f"**【答案】** {answer_value}")
        if clean_analysis:
            if clean_out:
                clean_out.append("")
            clean_out.append(f"**分析：** {clean_analysis[0]}")
            clean_out.extend(clean_analysis[1:])
        if clean_resolution:
            if clean_out:
                clean_out.append("")
            first_res = clean_resolution[0]
            col_m = QTG_RESOLUTION_COLON_RE.match(first_res)
            if col_m:
                lbl, rem = col_m.group(1).strip(), col_m.group(2).strip()
                clean_out.append(f"**{lbl}：** {rem}" if rem else f"**{lbl}：**")
            else:
                clean_out.append(f"**解析：** {first_res}")
            clean_out.extend(clean_resolution[1:])
        for _c_type, c_title, c_lines in sub_callouts:
            trimmed_sub = _compact_reasoning_paragraph_lines(c_lines)
            if trimmed_sub:
                if clean_out:
                    clean_out.append("")
                clean_out.append(f"**{c_title}** {trimmed_sub[0]}")
                clean_out.extend(trimmed_sub[1:])
        return clean_out

    final_answer = answer_value.strip() if answer_value and answer_value.strip() else "详见解析"
    callout_out = [
        f"> [!success]- {callout_title}",
        ">",
        f"> > [!success] **【答案】** {final_answer}",
    ]
    if clean_analysis:
        callout_out.extend([">", "> > [!note]- **【分析】**"])
        for line in clean_analysis:
            callout_out.append(f"> > {line}" if line.strip() else "> >")
    if clean_resolution or not clean_analysis:
        callout_out.extend([">", "> > [!note]- **【解析】**"])
        for line in (clean_resolution or [final_answer]):
            callout_out.append(f"> > {line}" if line.strip() else "> >")
    for c_type, c_title, c_lines in sub_callouts:
        trimmed_sub = _compact_reasoning_paragraph_lines(c_lines)
        if trimmed_sub:
            callout_out.extend([">", f"> > [!{c_type}]- **{c_title}**"])
            for line in trimmed_sub:
                callout_out.append(f"> > {line}" if line.strip() else "> >")
    return callout_out


def format_question_stem_lines(
    stem_lines: list[str],
    *,
    category: str,
    enable_callouts: bool,
) -> list[str]:
    """Format a worked-example or exercise stem as clean top-level Markdown with separated subparts."""
    trimmed = trim_blank_edges(stem_lines)
    if not trimmed:
        return []
    result: list[str] = []
    for idx, raw in enumerate(trimmed):
        line = raw
        heading = HEADING_RE.match(line)
        if heading:
            line = heading.group(2).strip()
        if line.startswith(">") and not line.startswith("> [!"):
            line = re.sub(r"^>\s*", "", line)
        if idx == 0 and category == "worked-example" and not enable_callouts:
            ex_m = EXAMPLE_RE.match(line.replace("**", ""))
            if ex_m and not is_example_cross_reference(ex_m.group(2)):
                label, stem = ex_m.groups()
                sep = " " if stem else ""
                line = f"**{label}**{sep}{stem}".rstrip()
            elif not line.startswith("**"):
                line = f"**{line}**"
        elif idx == 0 and category == "worked-example" and enable_callouts:
            # Strip legacy bold around 例 N so stem matches Question Type Graph
            line = re.sub(r"^\*\*(例(?:题)?\s*\d+)\*\*", r"\1", line)

        if SUBPART_LINE_START_RE.match(line) and result and result[-1] != "":
            result.append("")
        result.append(line)
    return result


def beautify_markdown_text(
    text: str,
    *,
    category: str = "knowledge",
    node_title: str = "",
    theme: str = DEFAULT_THEME,
    remove_running_headers: bool = True,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
    enable_callouts: bool | None = None,
) -> tuple[str, dict[str, int]]:
    """Apply Markdown presentation and optional Callout beautification to a note."""
    if theme not in THEMES:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of {THEMES}")
    frontmatter, body = split_frontmatter(text)

    supports_structured_blocks = category in {
        "knowledge",
        "worked-example",
        "exercise",
        "scenario",
        "reflection-question",
    }
    if enable_callouts is None:
        enable_callouts = supports_structured_blocks and theme != "minimal-clean"
    nested_callouts = theme == "rich-callout"

    repaired_spaced_digits = 0
    if repair_spaced_digits:
        body, repaired_spaced_digits = repair_spaced_digits_in_math(body)

    raw_lines = body.splitlines()
    raw_lines, converted_footnotes = convert_genuine_footnotes(raw_lines)

    cleaned: list[str] = []
    removed_artifact_headings = 0
    repaired_tag_subparts = 0
    normalized_inline_math = 0
    fence: str | None = None
    in_display_math = False

    for line in raw_lines:
        if fence is not None:
            cleaned.append(line)
            if line.lstrip().startswith(fence):
                fence = None
            continue
        if line.lstrip().startswith(("```", "~~~")):
            cleaned.append(line)
            fence = line.lstrip()[:3]
            continue
        if PLAIN_ORNAMENT_RE.fullmatch(line) or QUOTED_ORNAMENT_RE.fullmatch(line):
            removed_artifact_headings += 1
            continue
        heading = HEADING_RE.match(line)
        if heading and len(heading.group(1)) >= 4:
            title = heading.group(2)
            if ORNAMENT_HEADING_RE.fullmatch(title) or (
                remove_running_headers
                and _is_running_publisher_heading(title)
            ):
                removed_artifact_headings += 1
                continue
        if (
            remove_running_headers
            and PLAIN_RUNNING_CHAPTER_HEADER_RE.fullmatch(line)
        ):
            removed_artifact_headings += 1
            continue

        if not in_display_math:
            tag_sub = LEADING_TAG_SUBPART_RE.match(line)
            if tag_sub:
                q_pre = tag_sub.group(1)
                sub_num = tag_sub.group(2) or tag_sub.group(3)
                rest = tag_sub.group(4)
                line = f"{q_pre}({sub_num}) {rest}"
                repaired_tag_subparts += 1
            line, count_inline = normalize_inline_double_dollar_in_line(line)
            normalized_inline_math += count_inline

        if line.count("$$") % 2 == 1:
            in_display_math = not in_display_math

        cleaned.append(line.rstrip())

    if category in {"worked-example", "exercise"}:
        cleaned, existing_qtg_title = unwrap_question_note_callouts(cleaned)
    else:
        existing_qtg_title = None

    cleaned, split_subparts_count, normalized_choices_count = (
        split_jammed_subparts_and_choices(cleaned)
    )

    output: list[str] = []
    converted_headings = 0
    converted_examples = 0
    demoted_question_headings = 0

    # Question Type Graph alignment for worked-example (原子层/例题/) and exercise (原子层/习题/)
    nonblank_cleaned = trim_blank_edges(cleaned)
    if category in {"worked-example", "exercise"} and nonblank_cleaned:
        stem_lines, solution_lines = split_question_and_solution(nonblank_cleaned)
        formatted_stem = format_question_stem_lines(
            stem_lines,
            category=category,
            enable_callouts=bool(enable_callouts),
        )
        output.extend(formatted_stem)
        default_callout_title = (
            "例题解析" if category == "worked-example" else "答案与解析"
        )
        formatted_solution = format_qtg_answer_callout(
            solution_lines,
            callout_title=existing_qtg_title or default_callout_title,
            enable_callouts=bool(enable_callouts),
        )
        if formatted_solution:
            ensure_blank_before(output)
            output.extend(formatted_solution)
            converted_examples += 1
        elif category == "worked-example":
            converted_examples += 1
        cleaned = []

    index = 0
    while index < len(cleaned):
        line = cleaned[index]
        if not supports_structured_blocks:
            heading = HEADING_RE.match(line)
            if heading and category != "organizer":
                output.append(heading.group(2).strip())
            else:
                output.append(line)
            index += 1
            continue

        heading = HEADING_RE.match(line)
        if heading and len(heading.group(1)) >= 4:
            title = heading.group(2)
            marker = marker_for(title)
            if marker:
                end = find_functional_callout_end(cleaned, index + 1, marker)
                body_slice = trim_blank_edges(cleaned[index + 1 : end])
                if body_slice:
                    ensure_blank_before(output)
                    if marker == "example":
                        ex_lines = [title, *body_slice]
                        s_lines, sol_lines = split_question_and_solution(ex_lines)
                        output.extend(
                            format_question_stem_lines(
                                s_lines,
                                category="worked-example",
                                enable_callouts=bool(enable_callouts),
                            )
                        )
                        sol_out = format_qtg_answer_callout(
                            sol_lines,
                            callout_title="例题解析",
                            enable_callouts=bool(enable_callouts),
                        )
                        if sol_out:
                            ensure_blank_before(output)
                            output.extend(sol_out)
                    elif enable_callouts:
                        output.append(f"> [!{marker}] {title}")
                        append_quoted_body(
                            output,
                            body_slice,
                            example=False,
                            nest_reasoning=True,
                            nested_callouts=nested_callouts,
                            active_title=title,
                        )
                    else:
                        output.append(f"**{title}**")
                        append_clean_body(
                            output,
                            body_slice,
                            active_title=title,
                            format_reasoning=True,
                        )
                    output.append("")
                    converted_headings += 1
                    index = end
                    continue
                output.append(title)
                index += 1
                continue
            # Unlabeled H4-H6 heading inside atom -> demote to ordinary paragraph
            ensure_blank_before(output)
            output.append(title)
            output.append("")
            demoted_question_headings += 1
            index += 1
            continue

        plain_marker = plain_marker_for(line)
        if plain_marker:
            end = find_functional_callout_end(cleaned, index + 1, plain_marker)
            body_slice = trim_blank_edges(cleaned[index + 1 : end])
            if body_slice:
                ensure_blank_before(output)
                title_text = line.strip()
                if enable_callouts:
                    collapse = "-" if plain_marker == "example" else ""
                    output.append(f"> [!{plain_marker}]{collapse} {title_text}")
                    append_quoted_body(
                        output,
                        body_slice,
                        example=(plain_marker == "example"),
                        nest_reasoning=(plain_marker != "example"),
                        nested_callouts=nested_callouts,
                        active_title=title_text,
                    )
                else:
                    output.append(f"**{title_text}**")
                    append_clean_body(
                        output,
                        body_slice,
                        active_title=title_text,
                        format_reasoning=True,
                    )
                output.append("")
                converted_headings += 1
                index = end
                continue

        example = EXAMPLE_RE.match(line)
        if (
            example
            and not line.startswith("#")
            and not is_example_cross_reference(example.group(2))
        ):
            end = index + 1
            while end < len(cleaned) and not is_block_start(cleaned[end]):
                end += 1
            ex_lines = cleaned[index:end]
            ensure_blank_before(output)
            s_lines, sol_lines = split_question_and_solution(ex_lines)
            output.extend(
                format_question_stem_lines(
                    s_lines,
                    category="worked-example",
                    enable_callouts=bool(enable_callouts),
                )
            )
            sol_out = format_qtg_answer_callout(
                sol_lines,
                callout_title="例题解析",
                enable_callouts=bool(enable_callouts),
            )
            if sol_out:
                ensure_blank_before(output)
                output.extend(sol_out)
            output.append("")
            converted_examples += 1
            index = end
            continue

        context = CONTEXT_RE.match(line)
        if (
            context
            and not line.startswith("#")
            and not is_context_cross_reference(context.group(2))
            and not FORMAL_DEFINITION_CUE_RE.search(context.group(2))
        ):
            label, stem = context.groups()
            end = find_functional_callout_end(
                cleaned, index + 1, "info", seed_lines=[stem] if stem else None
            )
            body_slice = ([stem] if stem else []) + cleaned[index + 1 : end]
            body_slice = trim_blank_edges(body_slice)
            if body_slice:
                ensure_blank_before(output)
                if enable_callouts:
                    output.append(f"> [!info] {label}")
                    append_quoted_body(
                        output,
                        body_slice,
                        example=False,
                        nest_reasoning=True,
                        nested_callouts=nested_callouts,
                        active_title=label,
                    )
                else:
                    sep = " " if stem else ""
                    output.append(f"**{label}**{sep}{stem}".rstrip())
                    append_clean_body(
                        output,
                        cleaned[index + 1 : end],
                        active_title=label,
                        format_reasoning=True,
                    )
                output.append("")
                converted_headings += 1
                index = end
                continue

        if not enable_callouts and category != "organizer":
            if heading:
                output.append(heading.group(2).strip())
                index += 1
                continue
            tip = NESTED_TIP_RE.match(line)
            success = NESTED_SUCCESS_RE.match(line)
            if tip or success:
                m = tip or success
                assert m is not None
                ensure_blank_before(output)
                rem = m.group(2).strip()
                output.append(f"**{m.group(1)}：** {rem}" if rem else f"**{m.group(1)}：**")
                index += 1
                continue

        output.append(line)
        index += 1

    multi_image_groups = 0
    single_images_centered = 0
    if format_images and category != "organizer":
        output, multi_image_groups, single_images_centered = format_images_in_lines(
            output
        )

    compacted = ensure_block_blank_lines(output)
    rendered_body = "\n".join(compacted) + ("\n" if compacted else "")
    if enable_callouts:
        rendered_body, compacted_example_stems = compact_existing_example_stems(
            rendered_body
        )
        if nested_callouts and category not in {"worked-example", "exercise"}:
            rendered_body, nested_existing_reasoning_blocks = (
                nest_existing_reasoning_blocks(rendered_body)
            )
        else:
            nested_existing_reasoning_blocks = 0
        rendered_body, detached_owned_child_links = detach_owned_child_links(
            rendered_body
        )
    else:
        compacted_example_stems = 0
        nested_existing_reasoning_blocks = 0
        detached_owned_child_links = 0

    return frontmatter + rendered_body, {
        "converted_headings": converted_headings,
        "converted_examples": converted_examples,
        "demoted_question_headings": demoted_question_headings,
        "removed_artifact_headings": removed_artifact_headings,
        "repaired_spaced_digits": repaired_spaced_digits,
        "repaired_tag_subparts": repaired_tag_subparts,
        "normalized_inline_math": normalized_inline_math,
        "split_subparts": split_subparts_count,
        "normalized_choices": normalized_choices_count,
        "converted_footnotes": converted_footnotes,
        "multi_image_groups": multi_image_groups,
        "single_images_centered": single_images_centered,
        "compacted_example_stems": compacted_example_stems,
        "nested_existing_reasoning_blocks": nested_existing_reasoning_blocks,
        "detached_owned_child_links": detached_owned_child_links,
    }


def valid_quoted_callouts(text: str) -> tuple[bool, list[str]]:
    """Verify Callout continuity, depth-2 parent validity, and semantic scope."""
    _, body = split_frontmatter(text)
    lines = body.splitlines()
    inside_top = False
    active_type: str | None = None
    issues: list[str] = []

    for index, line in enumerate(lines):
        top_match = TOP_CALLOUT_RE.match(line)
        if top_match:
            if index > 0 and lines[index - 1].strip() != "":
                issues.append(f"line {index + 1}: missing blank line before callout")
            inside_top = True
            active_type = top_match.group(1).casefold()
            if index + 1 >= len(lines) or not lines[index + 1].startswith(">"):
                issues.append(f"line {index + 1}: missing quoted body after callout")
            continue
        if line.startswith(">"):
            if not inside_top:
                issues.append(f"line {index + 1}: orphan quoted line outside callout")
                continue
            if line.startswith("> > [!"):
                if not NESTED_CALLOUT_RE.match(line):
                    issues.append(f"line {index + 1}: malformed nested callout")
                elif not INLINE_ANSWER_SUBCALLOUT_RE.match(line) and (
                    index + 1 >= len(lines) or not lines[index + 1].startswith("> >")
                ):
                    issues.append(f"line {index + 1}: missing body for nested callout")
                continue
            unquoted = re.sub(r"^(?:>\s*)+", "", line).strip()
            if (
                active_type in {"info", "question"}
                and not ("?" in unquoted or "？" in unquoted)
                and FORMAL_DEFINITION_CUE_RE.search(unquoted)
            ):
                issues.append(
                    f"line {index + 1}: formal definition swallowed inside {active_type} callout"
                )
            continue
        inside_top = False
        active_type = None

    return len(issues) == 0, issues


def extract_image_destinations(text: str) -> Counter[str]:
    _, body = split_frontmatter(text)
    values: list[str] = []
    for match in IMAGE_DEST_RE.finditer(body):
        href = match.group(1) or match.group(2)
        if href and is_image_href(href):
            values.append(href.strip())
    return Counter(values)


def extract_link_destinations(text: str) -> Counter[str]:
    _, body = split_frontmatter(text)
    spans = math_spans(body)
    values: list[str] = []
    for match in LINK_RE.finditer(body):
        if any(s <= match.start() and match.end() <= e for s, e in spans):
            continue
        values.append(match.group(2).strip())
    return Counter(values)


def extract_wikilinks(text: str) -> list[str]:
    _, body = split_frontmatter(text)
    spans = math_spans(body)
    values: list[str] = []
    for match in WIKILINK_RE.finditer(body):
        if any(s <= match.start() and match.end() <= e for s, e in spans):
            continue
        values.append(match.group(0).strip())
    return values


def normalized_content_tokens(text: str) -> list[str]:
    """Extract ordered lexical and mathematical tokens, ignoring presentation wrappers."""
    _, body = split_frontmatter(text)
    body, _ = repair_spaced_digits_in_math(body)

    raw_body_lines, _ = unwrap_question_note_callouts(body.splitlines())
    cleaned_lines: list[str] = []
    fence: str | None = None
    for raw_line in raw_body_lines:
        if fence is not None:
            cleaned_lines.append(raw_line)
            if raw_line.lstrip().startswith(fence):
                fence = None
            continue
        if raw_line.lstrip().startswith(("```", "~~~")):
            cleaned_lines.append(raw_line)
            fence = raw_line.lstrip()[:3]
            continue

        line = re.sub(r"^(?:>\s*)+", "", raw_line).strip()
        if not line:
            continue
        if (
            PLAIN_ORNAMENT_RE.fullmatch(line)
            or re.fullmatch(r"#{4,6}\s+[●•·\s]+", line)
            or (re.match(r"#{4,6}\s+(.+)", line) and _is_running_publisher_heading(re.sub(r"^#{4,6}\s+", "", line)))
        ):
            continue
        if PLAIN_RUNNING_CHAPTER_HEADER_RE.fullmatch(line):
            continue
        # Strip HTML presentation wrappers (<div...>, </div>, <table...>, <tr>, <td>, <br />, <img.../>)
        if re.fullmatch(r"</?(?:div|table|tr|td|br)\b[^>]*>", line, re.IGNORECASE):
            continue
        if HTML_IMG_LINE_RE.match(line):
            continue
        # Strip Markdown image syntax ![alt](img_src)
        md_img = MD_IMAGE_LINE_RE.match(line)
        if md_img and is_image_href(md_img.group(3)):
            alt = md_img.group(2).strip()
            if alt and CAPTION_LINE_RE.match(alt):
                line = alt
            else:
                continue

        # Strip Callout header syntax
        line = re.sub(r"^\[![^\]]+\][+-]?\s*", "", line)
        line = re.sub(r"^#{1,6}\s+", "", line)
        # Normalize leading \tag{n} subpart repairs
        line = re.sub(
            r"^(?:\$\s*\\tag\{([1-9]\d*)\}\s*\$|\\tag\{([1-9]\d*)\})\s*",
            lambda m: f"({m.group(1) or m.group(2)}) ",
            line,
        )
        # Normalize footnote references [^1] <-> ①
        for symbol, num in CIRCLED_MAP.items():
            line = line.replace(f"[^{num}]:", symbol).replace(f"[^{num}]", symbol)
        # Normalize choice prefixes (A) / A. / A． / A、
        line = re.sub(r"(?:^|(?<=\s))[（(]([A-D])[）)]\s*", r"\1 ", line)
        line = re.sub(r"(?:^|(?<=\s))([A-D])[\.．、]\s*", r"\1 ", line)
        line_unbold = line.replace("**", "").strip()
        if line_unbold in {
            "【答案】详见解析",
            "【正确答案】详见解析",
            "【分析】",
            "【思路导航】",
            "【思路点拨】",
            "【解析】",
            "【详解】",
            "【解答】",
            "【反思】",
            "【总结】",
            "【规律方法】",
            "【名师点睛】",
            "【点悟】",
            "【易错警示】",
            "【二级结论】",
            "【多种解法】",
            "【考点】",
            "【链接教材】",
        }:
            continue
        if (
            cleaned_lines
            and cleaned_lines[-1].replace("**", "").strip() == line_unbold
            and marker_for(line_unbold) is not None
        ):
            continue
        cleaned_lines.append(line)

    joined = "\n".join(cleaned_lines)
    tokens: list[str] = []
    end = 0

    def tokenize_prose(segment: str) -> list[str]:
        segment = LINK_RE.sub(lambda m: m.group(1), segment)
        segment = re.sub(r"\[\[(?:[^\]|]+\|)?([^\]]+)\]\]", r"\1", segment)
        segment = segment.replace("**", "")
        segment = re.sub(
            r"^(例(?:题)?\s*\d+|问题\s*\d+)\s*",
            r"\1 ",
            segment,
            flags=re.MULTILINE,
        )
        # Strip structural solution/analysis/summary cue labels so Question Type Graph Callout headers match raw cues
        segment = re.sub(
            r"【(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|解析|详解|详细解答|解答|反思|教学反思|题后反思|总结|规律总结|归纳总结|规律方法|方法技巧|方法总结|名师点睛|点睛|名师点拨|点悟|敲黑板|易错警示|避坑|易错点|二级结论|核心结论|多种解法|另解|一题多解|其他解法|考点|相关考点|链接教材|教材链接)】\s*",
            " ",
            segment,
        )
        segment = re.sub(
            r"(?:正确答案|答案与解析|答案及解析|答案|分析|思路导航|思路点拨|思路|点拨|解析|详解|详细解答|解答|证明|解|反思|教学反思|题后反思|总结|规律总结|归纳总结|归纳|小结|规律方法|方法技巧|方法总结|名师点睛|点睛|名师点拨|点悟|敲黑板|易错警示|避坑|易错点|二级结论|核心结论|多种解法|另解|一题多解|其他解法|考点|相关考点|链接教材|教材链接|结论|规律|法则|答|回答)\s*[：:]",
            " ",
            segment,
        )
        return re.findall(r"\w+|[^\w\s]", segment)

    for match in MATH_OR_CODE_RE.finditer(joined):
        tokens.extend(tokenize_prose(joined[end : match.start()]))
        math_tok = match.group(0)
        if math_tok.startswith("$$") and math_tok.endswith("$$") and len(math_tok) > 4:
            inner = math_tok[2:-2].strip()
            math_tok = f"${inner}$"
        elif math_tok.startswith("$") and math_tok.endswith("$") and len(math_tok) > 2:
            inner = math_tok[1:-1].strip()
            math_tok = f"${inner}$"
        tokens.append(math_tok)
        end = match.end()
    tokens.extend(tokenize_prose(joined[end:]))

    # Deduplicate consecutive identical functional labels (when a duplicate label line was removed)
    deduped: list[str] = []
    for tok in tokens:
        if deduped and deduped[-1] == tok and marker_for(tok) is not None:
            continue
        deduped.append(tok)
    return deduped


def check_note_invariants(
    before: str,
    after: str,
    *,
    layer: str = "atom",
) -> tuple[dict[str, bool], list[str]]:
    """Verify protected invariants without brittle false-positive blocks."""
    _, before_body = split_frontmatter(before)
    _, after_body = split_frontmatter(after)
    before_lines = before_body.splitlines()
    after_lines = after_body.splitlines()

    if layer == "organizer":
        headings_ok = [
            l for l in before_lines if re.match(r"^#{1,6}(?:\s|$)", l)
        ] == [l for l in after_lines if re.match(r"^#{1,6}(?:\s|$)", l)]
        atom_link_free = True
    else:
        headings_ok = not any(ANY_HEADING_RE.match(l.strip()) for l in after_lines)
        spans = math_spans(after_body)
        has_md_link = any(
            not any(s <= m.start() and m.end() <= e for s, e in spans)
            for m in LINK_RE.finditer(after_body)
        )
        before_wikilinks = extract_wikilinks(before)
        after_wikilinks = extract_wikilinks(after)
        has_embed_wikilink = any(w.startswith("!") for w in after_wikilinks)
        wikilinks_ok = (before_wikilinks == after_wikilinks) and not has_embed_wikilink
        has_html_anchor = bool(HTML_ANCHOR_RE.search(after_body))
        atom_link_free = not (has_md_link or has_html_anchor) and wikilinks_ok

    links_ok = extract_link_destinations(before) == extract_link_destinations(after)
    images_ok = extract_image_destinations(before) == extract_image_destinations(after)

    before_circled = Counter(FORMULA_NUMBER_RE.findall(before_body))
    after_circled = Counter(FORMULA_NUMBER_RE.findall(after_body))
    for match in FOOTNOTE_REF_RE.finditer(after_body):
        num = int(match.group(1))
        if 1 <= num <= len(CIRCLED_NUMBERS):
            after_circled[CIRCLED_NUMBERS[num - 1]] += 1
    formula_numbering_ok = before_circled == after_circled
    source_order_ok = normalized_content_tokens(before) == normalized_content_tokens(after)

    callout_ok, callout_issues = valid_quoted_callouts(after)

    checks = {
        "headings": headings_ok,
        "links": links_ok and atom_link_free,
        "images": images_ok,
        "formula_numbering": formula_numbering_ok,
        "source_order": source_order_ok,
        "quoted_body_callout_continuity": callout_ok,
    }
    return checks, callout_issues


def detect_source_warnings(relative_path: str, text: str) -> list[dict[str, Any]]:
    """Emit non-blocking warnings for suspicious source OCR anomalies."""
    _, body = split_frontmatter(text)
    lines = body.splitlines()
    warnings: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        plain = re.sub(r"^(?:>\s*)+", "", line).strip()
        if FORMAL_DEFINITION_CUE_RE.search(plain):
            for span_start, span_end in math_spans(plain):
                frag = plain[span_start:span_end]
                if COMPARISON_CONDITION_RE.search(frag) and frag.count("(") != frag.count(")"):
                    warnings.append(
                        {
                            "file": relative_path,
                            "line": index + 1,
                            "code": "unbalanced-parentheses-in-formal-definition",
                            "text": plain[:160],
                        }
                    )
    return warnings


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _find_enclosing_manifest(start_path: Path) -> Path | None:
    current = start_path.resolve()
    if current.is_file():
        current = current.parent
    for directory in (current, *current.parents):
        candidate = directory / "book-graph.json"
        if candidate.is_file():
            return candidate
    return None


def _collect_scoped_atom_keys(manifest: dict[str, Any], scope_identifier: str) -> set[str]:
    nodes = [n for n in manifest.get("nodes", []) if isinstance(n, dict) and isinstance(n.get("key"), str)]
    by_key = {str(n["key"]): n for n in nodes}
    scope_clean = scope_identifier.strip().replace("\\", "/")
    matched_keys: list[str] = []
    for n in nodes:
        key = str(n.get("key", ""))
        rel = str(n.get("filename", "")).replace("\\", "/")
        title = str(n.get("title", "")).strip()
        if scope_clean in {key, rel, title} or (rel and scope_clean.endswith("/" + rel)):
            matched_keys.append(key)
    if not matched_keys:
        raise ValueError(f"Scope target {scope_identifier!r} not found in book-graph.json")

    visited: set[str] = set()
    atom_keys: set[str] = set()

    def visit(key: str) -> None:
        if key in visited or key not in by_key:
            return
        visited.add(key)
        node = by_key[key]
        if node.get("layer") == "atom":
            atom_keys.add(key)
        else:
            for child in node.get("children", []):
                visit(str(child))

    for mk in matched_keys:
        visit(mk)

    # Include derived cards (concept/formula) whose source_atom_key is in atom_keys
    for n in nodes:
        if n.get("layer") == "atom" and str(n.get("source_atom_key", "")) in atom_keys:
            atom_keys.add(str(n["key"]))
    return atom_keys


def _infer_category_from_path_or_frontmatter(md_path: Path, rel: str) -> tuple[str, str]:
    cat = "knowledge"
    title = md_path.stem
    try:
        text = md_path.read_text(encoding="utf-8-sig")
        fm, _ = split_frontmatter(text)
        m_title = re.search(r'^title:\s*["\']?(.*?)["\']?\s*$', fm, re.MULTILINE)
        if m_title:
            title = m_title.group(1).strip()
        m_type = re.search(r'^atom_type:\s*["\']?(.*?)["\']?\s*$', fm, re.MULTILINE)
        m_role = re.search(r'^scenario_role:\s*["\']?(.*?)["\']?\s*$', fm, re.MULTILINE)
        if m_type:
            cat = m_type.group(1).strip()
            if cat == "scenario" and m_role and m_role.group(1).strip() == "reflection-question":
                cat = "reflection-question"
            return cat, title
    except Exception:
        pass
    if "例题" in rel:
        cat = "worked-example"
    elif "习题" in rel:
        cat = "exercise"
    elif "思考题" in rel or "原子层/问题/" in rel or rel.startswith("问题/"):
        cat = "reflection-question"
    elif "情景" in rel:
        cat = "scenario"
    elif "概念" in rel:
        cat = "concept"
    elif "公式" in rel:
        cat = "formula"
    return cat, title


def discover_targets(
    manifest_or_root: Path,
    book_root_override: Path | None = None,
    *,
    scope_organizer: str | None = None,
) -> tuple[Path, Path | None, dict[str, Any] | None, list[dict[str, Any]], bool]:
    """Discover managed atom notes from book-graph.json, book_root, or a scoped organizer/atom .md file.

    Returns (book_root, manifest_path, manifest, targets, is_scoped).
    """
    resolved = manifest_or_root.expanduser().resolve()
    implicit_scope: str | None = scope_organizer

    if resolved.is_file() and resolved.suffix.casefold() == ".md":
        enclosing = _find_enclosing_manifest(resolved)
        if enclosing is not None:
            book_root = (
                book_root_override.expanduser().resolve()
                if book_root_override
                else enclosing.parent.resolve()
            )
            try:
                rel_md = resolved.relative_to(book_root).as_posix()
            except ValueError:
                rel_md = resolved.name
            implicit_scope = implicit_scope or rel_md
            resolved = enclosing
        else:
            book_root = (
                book_root_override.expanduser().resolve()
                if book_root_override
                else resolved.parent.resolve()
            )
            rel = resolved.name
            cat, title = _infer_category_from_path_or_frontmatter(resolved, rel)
            return (
                book_root,
                None,
                None,
                [
                    {
                        "key": rel,
                        "title": title,
                        "category": cat,
                        "layer": "atom",
                        "relative_path": rel,
                        "path": resolved,
                    }
                ],
                True,
            )

    if resolved.is_file():
        manifest_path = resolved
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        book_root = (
            book_root_override.expanduser().resolve()
            if book_root_override
            else manifest_path.parent.resolve()
        )
        allowed_keys = (
            _collect_scoped_atom_keys(manifest, implicit_scope)
            if implicit_scope
            else None
        )
        targets: list[dict[str, Any]] = []
        for node in manifest.get("nodes", []):
            if not isinstance(node, dict) or node.get("layer") != "atom":
                continue
            key = str(node.get("key", ""))
            if allowed_keys is not None and key not in allowed_keys:
                continue
            rel = str(node.get("filename", ""))
            if not rel:
                continue
            cat = str(node.get("category", "knowledge"))
            if cat == "scenario" and node.get("scenario_role") == "reflection-question":
                cat = "reflection-question"
            targets.append(
                {
                    "key": key or rel,
                    "title": str(node.get("title", "")),
                    "category": cat,
                    "layer": "atom",
                    "relative_path": rel,
                    "path": (book_root / rel).resolve(),
                }
            )
        return book_root, manifest_path, manifest, targets, bool(implicit_scope)

    book_root = book_root_override.expanduser().resolve() if book_root_override else resolved
    manifest_candidate = book_root / "book-graph.json"
    if manifest_candidate.is_file():
        return discover_targets(
            manifest_candidate, book_root, scope_organizer=implicit_scope
        )

    targets = []
    for md_path in sorted(book_root.rglob("*.md")):
        rel = md_path.relative_to(book_root).as_posix()
        if rel.startswith(("组织层/", "派生索引/", "Canvas/")):
            continue
        cat, title = _infer_category_from_path_or_frontmatter(md_path, rel)
        targets.append(
            {
                "key": rel,
                "title": title,
                "category": cat,
                "layer": "atom",
                "relative_path": rel,
                "path": md_path,
            }
        )
    return book_root, None, None, targets, bool(implicit_scope)


def resolve_configured_theme(
    manifest: dict[str, Any] | None,
    explicit_theme: str | None = None,
) -> str:
    if explicit_theme:
        if explicit_theme not in THEMES:
            raise ValueError(f"Unsupported theme {explicit_theme!r}; expected one of {THEMES}")
        return explicit_theme
    if isinstance(manifest, dict):
        mb = manifest.get("markdown_beautification")
        if isinstance(mb, dict) and mb.get("theme") in THEMES:
            return str(mb["theme"])
        profile_field = manifest.get("profile")
        if isinstance(profile_field, str) and profile_field:
            profile_path = Path(profile_field).expanduser().resolve()
            if profile_path.is_file():
                try:
                    profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
                    pmb = profile.get("markdown_beautification")
                    if isinstance(pmb, dict) and pmb.get("theme") in THEMES:
                        return str(pmb["theme"])
                except Exception:
                    pass
    return DEFAULT_THEME


def prepare_jobs(
    manifest_or_root: Path,
    book_root_override: Path | None,
    output_path: Path,
    *,
    theme: str | None = None,
    scope_organizer: str | None = None,
) -> dict[str, Any]:
    """Scan atom notes and emit beautification-jobs.json for optional Agent inspection."""
    book_root, manifest_path, manifest, targets, is_scoped = discover_targets(
        manifest_or_root, book_root_override, scope_organizer=scope_organizer
    )
    resolved_theme = resolve_configured_theme(manifest, theme)
    jobs: list[dict[str, Any]] = []
    for item in targets:
        path: Path = item["path"]
        if not path.is_file():
            continue
        before = path.read_text(encoding="utf-8-sig")
        after, changes = beautify_markdown_text(
            before,
            category=item["category"],
            node_title=item["title"],
            theme=resolved_theme,
        )
        warnings = detect_source_warnings(item["relative_path"], after)
        if before != after or warnings:
            jobs.append(
                {
                    "key": item["key"],
                    "relative_path": item["relative_path"],
                    "category": item["category"],
                    "input_sha256": sha256_text(before),
                    "proposed_changes": changes,
                    "warnings": warnings,
                }
            )
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "beautification-jobs",
        "theme": resolved_theme,
        "scoped": is_scoped,
        "book_root": str(book_root),
        "manifest": str(manifest_path) if manifest_path else None,
        "total_atoms": len(targets),
        "candidate_count": len(jobs),
        "jobs": jobs,
    }
    output_path = output_path.expanduser().resolve()
    atomic_write(output_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return payload


def run_beautification(
    manifest_or_root: Path,
    book_root_override: Path | None = None,
    report_path: Path | None = None,
    *,
    theme: str | None = None,
    scope_organizer: str | None = None,
    audit_only: bool = False,
    dry_run: bool = False,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> dict[str, Any]:
    """Execute or audit Markdown beautification across all managed atom notes."""
    book_root, manifest_path, manifest, targets, is_scoped = discover_targets(
        manifest_or_root, book_root_override, scope_organizer=scope_organizer
    )
    resolved_theme = resolve_configured_theme(manifest, theme)
    pending_writes: list[tuple[Path, str]] = []
    file_reports: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []
    invariant_failures: list[str] = []
    combined_invariants = {
        "headings": True,
        "links": True,
        "images": True,
        "formula_numbering": True,
        "source_order": True,
        "quoted_body_callout_continuity": True,
    }
    totals: Counter[str] = Counter()

    for item in targets:
        path: Path = item["path"]
        rel = item["relative_path"]
        if not path.is_file():
            invariant_failures.append(f"{rel}:missing-file")
            continue
        before = path.read_text(encoding="utf-8-sig")
        if audit_only:
            after = before
            changes = {}
        else:
            after, changes = beautify_markdown_text(
                before,
                category=item["category"],
                node_title=item["title"],
                theme=resolved_theme,
                repair_spaced_digits=repair_spaced_digits,
                format_images=format_images,
            )
            for k, v in changes.items():
                totals[k] += int(v)

        checks, callout_issues = check_note_invariants(
            before, after, layer=item["layer"]
        )
        for key, passed in checks.items():
            combined_invariants[key] = combined_invariants[key] and passed
            if not passed:
                detail = f" ({'; '.join(callout_issues[:3])})" if callout_issues and key == "quoted_body_callout_continuity" else ""
                invariant_failures.append(f"{rel}:{key}{detail}")

        warnings = detect_source_warnings(rel, after)
        all_warnings.extend(warnings)
        if not audit_only and not dry_run and before != after:
            pending_writes.append((path, after))

        file_reports.append(
            {
                "path": rel,
                "category": item["category"],
                "input_sha256": sha256_text(before),
                "output_sha256": sha256_text(after),
                "changed": before != after,
                **changes,
                "protected_invariants": checks,
                "warnings": warnings,
            }
        )

    if invariant_failures:
        raise ValueError(
            "Markdown beautification invariant failures: "
            + ", ".join(invariant_failures[:20])
        )

    if not audit_only and not dry_run:
        for path, content in pending_writes:
            atomic_write(path, content)

    mode = "audit" if audit_only else ("dry-run" if dry_run else "beautify")
    report_payload = {
        "schema_version": SCHEMA_VERSION,
        "stage": STAGE_NAME,
        "mode": mode,
        "scoped": is_scoped,
        "theme": resolved_theme,
        "image_mode": "obsidian-native-markdown",
        "status": "passed",
        "book_root": str(book_root),
        "manifest": str(manifest_path) if manifest_path else None,
        "protected_invariants": combined_invariants,
        "counts": {
            "processed_atoms": len(file_reports),
            "changed_atoms": sum(1 for r in file_reports if r["changed"]),
            **dict(totals),
        },
        "warnings": all_warnings,
        "files": file_reports,
    }

    report_out: Path | None = None
    if report_path is not None:
        report_out = report_path.expanduser().resolve()
    elif not is_scoped and not dry_run:
        report_out = (book_root.parent / "markdown-beautification-report.json").resolve()

    if report_out is not None and not dry_run:
        atomic_write(report_out, json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n")

    if (
        not audit_only
        and not dry_run
        and not is_scoped
        and manifest_path is not None
        and manifest is not None
        and report_out is not None
    ):
        manifest["markdown_beautification"] = {
            "status": "passed",
            "theme": resolved_theme,
            "image_mode": "obsidian-native-markdown",
            "report": str(report_out),
            "report_sha256": sha256_file(report_out),
            "processed_atoms": len(file_reports),
            "changed_atoms": sum(1 for r in file_reports if r["changed"]),
        }
        atomic_write(
            manifest_path,
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )
        profile_field = manifest.get("profile")
        if isinstance(profile_field, str) and profile_field:
            profile_path = Path(profile_field).expanduser().resolve()
            if profile_path.is_file():
                profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
                profile["markdown_beautification"] = {
                    "enabled": True,
                    "status": "passed",
                    "theme": resolved_theme,
                    "available_themes": list(THEMES),
                    "image_mode": "obsidian-native-markdown",
                }
                atomic_write(
                    profile_path,
                    json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                )

    return report_payload


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    subcommand = "run"
    if args_list and args_list[0] in {"run", "prepare", "apply", "audit"}:
        subcommand = args_list.pop(0)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target",
        type=Path,
        help="Path to book-graph.json, book_root directory, or a specific organizer/atom .md note",
    )
    parser.add_argument("--book-root", type=Path, help="Override book_root directory")
    parser.add_argument("--report", type=Path, help="Output report JSON path")
    parser.add_argument("--output", type=Path, help="Output path for prepare subcommand")
    parser.add_argument("--decisions", type=Path, help="Optional reviewed decisions JSON")
    parser.add_argument(
        "--scope-organizer",
        type=str,
        default=None,
        help="Restrict beautification to a specific organizer key, title, or relative path",
    )
    parser.add_argument(
        "--theme",
        choices=THEMES,
        default=None,
        help="Presentation theme: minimal-clean (no callouts), minimal-callout (single-level callouts, default), or rich-callout (2-level nested callouts)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes and check invariants without modifying files on disk")
    parser.add_argument("--no-repair-spaced-digits", action="store_true")
    parser.add_argument("--no-format-images", action="store_true")
    args = parser.parse_args(args_list)

    try:
        if subcommand == "prepare":
            out = args.output or args.report or Path("beautification-jobs.json")
            payload = prepare_jobs(
                args.target,
                args.book_root,
                out,
                theme=args.theme,
                scope_organizer=args.scope_organizer,
            )
        else:
            payload = run_beautification(
                args.target,
                args.book_root,
                args.report or args.output,
                theme=args.theme,
                scope_organizer=args.scope_organizer,
                audit_only=(subcommand == "audit"),
                dry_run=args.dry_run,
                repair_spaced_digits=not args.no_repair_spaced_digits,
                format_images=not args.no_format_images,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        err = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
