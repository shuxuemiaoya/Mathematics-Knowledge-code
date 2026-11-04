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
RUNNING_PUBLISHER_HEADINGS = {"人民教育出版社"}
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
    r"[（(][1-9a-zA-Z甲乙丙丁][）)]\s*(?:图\s*\d+.*)?|"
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
FORMAL_DEFINITION_CUE_RE = re.compile(
    r"(?:叫做|称为|定义为|称之为|记作|规定[：:]?|"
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
    if compact.startswith(("操作·交流", "操作・交流", "情景引入", "情境引入", "引入", "引导")):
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
        and (
            EXPOSITION_CUE_RE.search(stripped)
            or FORMAL_DEFINITION_CUE_RE.search(stripped)
        )
    )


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

    valid_symbols: list[str] = []
    for symbol in defs:
        positions = [
            m.start()
            for m in re.finditer(re.escape(symbol), body_text)
            if not in_math(m.start())
        ]
        # Require exactly one inline reference in prose, and not preceded by start-of-line (which would be a list item)
        if len(positions) == 1:
            pos = positions[0]
            if pos > 0 and body_text[pos - 1] not in {"\n", "\r", " ", "\t"}:
                valid_symbols.append(symbol)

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
        spans = math_spans(line)
        subpart_matches = list(
            re.finditer(r"(?:^|(?<=[；;。！？!?\s]))([（(][1-9]\d*[）)])(?=\s*\S)", line)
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
    """Apply multi-image side-by-side HTML table layout first, then single-image centering."""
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
            if stripped_unquoted.startswith(("</div>", "</table>")) or "</div>" in stripped_unquoted or "</table>" in stripped_unquoted:
                in_html_block = False
            index += 1
            continue

        img = extract_standalone_image(line)
        if img is None:
            output.append(line)
            index += 1
            continue

        # Collect consecutive standalone images at the same quote prefix
        prefix = img[0]
        prefix_clean = prefix.rstrip()
        q_line = (lambda s: f"{prefix_clean} {s}" if prefix_clean else s)
        q_blank = prefix_clean if prefix_clean else ""

        items: list[tuple[str, str]] = []
        cursor = index
        while cursor < len(lines):
            current_img = extract_standalone_image(lines[cursor])
            if current_img is None or current_img[0].replace(" ", "") != prefix.replace(" ", ""):
                break
            _, alt, src = current_img
            cursor += 1
            caption = ""
            if cursor < len(lines):
                maybe_cap = extract_caption_line(lines[cursor], prefix)
                if maybe_cap is not None:
                    caption = maybe_cap
                    cursor += 1
            if not caption and alt and CAPTION_LINE_RE.match(alt):
                caption = alt
            items.append((src, caption))
            # Skip at most one blank/quoted-blank line between consecutive images
            saved_cursor = cursor
            while cursor < len(lines) and re.sub(r"^(?:>\s*)+", "", lines[cursor]).strip() == "" and (
                lines[cursor].replace(" ", "") == prefix.replace(" ", "")
            ):
                cursor += 1
            if cursor < len(lines):
                next_img = extract_standalone_image(lines[cursor])
                if next_img is None or next_img[0].replace(" ", "") != prefix.replace(" ", ""):
                    cursor = saved_cursor
                    break
            else:
                cursor = saved_cursor
                break

        if output and output[-1] != q_blank:
            output.append(q_blank)

        if len(items) >= 2:
            # Multi-image side-by-side HTML table
            col_width = f"{max(20, 100 // len(items))}%"
            output.append(q_line('<table width="100%">'))
            output.append(q_line("  <tr>"))
            for src, caption in items:
                output.append(q_line(f'    <td align="center" width="{col_width}">'))
                output.append(q_line(f'      <img src="{src}" width="90%" />'))
                if caption:
                    output.append(q_line("      <br />"))
                    output.append(q_line(f"      {caption}"))
                output.append(q_line("    </td>"))
            output.append(q_line("  </tr>"))
            output.append(q_line("</table>"))
            multi_image_groups += 1
        else:
            src, caption = items[0]
            output.append(q_line('<div align="center">'))
            output.append(q_line(f'  <img src="{src}" width="55%" />'))
            if caption:
                output.append(q_line("  <br />"))
                output.append(q_line(f"  {caption}"))
            output.append(q_line("</div>"))
            single_images_centered += 1

        if cursor < len(lines) and lines[cursor] != q_blank:
            output.append(q_blank)
        index = cursor

    return output, multi_image_groups, single_images_centered


def append_quoted_body(
    output: list[str],
    body: list[str],
    *,
    example: bool,
    stem_in_marker: bool = False,
    nest_reasoning: bool = False,
    active_title: str = "",
    paired_conclusion_callout: str | None = None,
) -> None:
    """Append one complete Callout body, preserving every line at quote depth."""
    nested_depth: str | None = None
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
            if output and output[-1] not in {">", "> >"}:
                output.append(">")
            callout = "tip" if tip else "success"
            output.append(f"> > [!{callout}]- {match.group(1)}")
            remainder = match.group(2).strip()
            inline_success = INLINE_SUCCESS_RE.search(remainder) if tip else None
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
                idx += 1
                continue
            if remainder:
                output.append(f"> > {remainder}")
            nested_depth = "> >"
            idx += 1
            continue

        # Check non-example paired conclusion nesting (Section 2.4.4)
        if not example and nest_reasoning:
            paired_cue = PAIRED_CONCLUSION_CUE_RE.match(raw)
            law_title = PAIRED_LAW_TITLE_RE.match(raw) if idx + 1 < len(trimmed_body) else None
            if paired_cue:
                label, remainder = paired_cue.group(1), paired_cue.group(2).strip()
                callout_kind = paired_conclusion_callout or (
                    "success" if label in {"答", "回答"} else "summary"
                )
                collapse = "-" if callout_kind == "success" else ""
                if output and output[-1] not in {">", "> >"}:
                    output.append(">")
                output.append(f"> > [!{callout_kind}]{collapse} {label}")
                if remainder:
                    output.append(f"> > {remainder}")
                nested_depth = "> >"
                idx += 1
                continue
            if law_title:
                title_text = law_title.group(1).strip()
                callout_kind = paired_conclusion_callout or "abstract"
                if output and output[-1] not in {">", "> >"}:
                    output.append(">")
                output.append(f"> > [!{callout_kind}] {title_text}")
                nested_depth = "> >"
                idx += 1
                continue

        inline_success = (
            INLINE_SUCCESS_RE.search(raw)
            if may_nest and nested_depth == "> >"
            else None
        )
        if inline_success:
            prefix_text = raw[: inline_success.start()].rstrip()
            if prefix_text:
                output.append(f"> > {prefix_text}")
            output.append(">")
            output.append(f"> > [!success]- {inline_success.group(1)}")
            solution = raw[inline_success.end() :].strip()
            if solution:
                output.append(f"> > {solution}")
            nested_depth = "> >"
            idx += 1
            continue

        # Compact redundant blank lines inside depth-2 reasoning chains unless around display math or HTML blocks
        if nested_depth == "> >" and not raw.strip():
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


def beautify_markdown_text(
    text: str,
    *,
    category: str = "knowledge",
    node_title: str = "",
    remove_running_headers: bool = True,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
    enable_callouts: bool | None = None,
) -> tuple[str, dict[str, int]]:
    """Apply full Markdown presentation and Callout beautification to a note."""
    frontmatter, body = split_frontmatter(text)

    if enable_callouts is None:
        enable_callouts = category in {
            "knowledge",
            "worked-example",
            "scenario",
            "reflection-question",
        }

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
                and title.strip() in RUNNING_PUBLISHER_HEADINGS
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

    cleaned, split_subparts_count, normalized_choices_count = (
        split_jammed_subparts_and_choices(cleaned)
    )

    output: list[str] = []
    converted_headings = 0
    converted_examples = 0
    demoted_question_headings = 0

    # Special handling if the entire note is a worked-example atom (原子层/例题/)
    nonblank_cleaned = trim_blank_edges(cleaned)
    if (
        enable_callouts
        and category == "worked-example"
        and nonblank_cleaned
        and not TOP_CALLOUT_RE.match(nonblank_cleaned[0])
    ):
        first_line = nonblank_cleaned[0]
        if HEADING_RE.match(first_line):
            first_line = HEADING_RE.match(first_line).group(2).strip()
        ex_match = EXAMPLE_RE.match(first_line)
        if ex_match and not is_example_cross_reference(ex_match.group(2)):
            label, stem = ex_match.groups()
            sep = " " if stem else ""
            marker_label = f"{label}{sep}{stem}".rstrip()
            output.append(f"> [!example]- {marker_label}")
            append_quoted_body(
                output,
                nonblank_cleaned[1:],
                example=True,
                stem_in_marker=bool(stem),
            )
            converted_examples += 1
            cleaned = []
        else:
            label = node_title if EXAMPLE_RE.match(node_title) else "例题"
            output.append(f"> [!example]- {label} {first_line}".rstrip())
            append_quoted_body(
                output,
                nonblank_cleaned[1:],
                example=True,
                stem_in_marker=True,
            )
            converted_examples += 1
            cleaned = []

    index = 0
    while index < len(cleaned):
        line = cleaned[index]
        if not enable_callouts:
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
                end = index + 1
                while end < len(cleaned) and not is_functional_callout_boundary(
                    cleaned[end], marker
                ):
                    end += 1
                body_slice = trim_blank_edges(cleaned[index + 1 : end])
                if body_slice:
                    ensure_blank_before(output)
                    collapse = "-" if marker == "example" else ""
                    output.append(f"> [!{marker}]{collapse} {title}")
                    append_quoted_body(
                        output,
                        body_slice,
                        example=(marker == "example"),
                        nest_reasoning=(marker != "example"),
                        active_title=title,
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
            end = index + 1
            while end < len(cleaned) and not is_functional_callout_boundary(
                cleaned[end], plain_marker
            ):
                end += 1
            body_slice = trim_blank_edges(cleaned[index + 1 : end])
            if body_slice:
                ensure_blank_before(output)
                collapse = "-" if plain_marker == "example" else ""
                title_text = line.strip()
                output.append(f"> [!{plain_marker}]{collapse} {title_text}")
                append_quoted_body(
                    output,
                    body_slice,
                    example=(plain_marker == "example"),
                    nest_reasoning=(plain_marker != "example"),
                    active_title=title_text,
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
            label, stem = example.groups()
            end = index + 1
            while end < len(cleaned) and not is_block_start(cleaned[end]):
                end += 1
            body_slice = cleaned[index + 1 : end]
            ensure_blank_before(output)
            separator = " " if line[len(label) :].startswith((" ", "\t")) and stem else ""
            marker_label = f"{label}{separator}{stem}".rstrip()
            output.append(f"> [!example]- {marker_label}")
            append_quoted_body(
                output,
                body_slice,
                example=True,
                stem_in_marker=bool(stem),
                active_title=label,
            )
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
            end = index + 1
            while end < len(cleaned) and not is_functional_callout_boundary(
                cleaned[end], "info"
            ):
                end += 1
            body_slice = ([stem] if stem else []) + cleaned[index + 1 : end]
            body_slice = trim_blank_edges(body_slice)
            if body_slice:
                ensure_blank_before(output)
                output.append(f"> [!info] {label}")
                append_quoted_body(
                    output,
                    body_slice,
                    example=False,
                    nest_reasoning=True,
                    active_title=label,
                )
                output.append("")
                converted_headings += 1
                index = end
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
        rendered_body, nested_existing_reasoning_blocks = (
            nest_existing_reasoning_blocks(rendered_body)
        )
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
                elif index + 1 >= len(lines) or not lines[index + 1].startswith("> >"):
                    issues.append(f"line {index + 1}: missing body for nested callout")
                continue
            unquoted = re.sub(r"^(?:>\s*)+", "", line).strip()
            if active_type in {"info", "question"} and FORMAL_DEFINITION_CUE_RE.search(unquoted):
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


def normalized_content_tokens(text: str) -> list[str]:
    """Extract ordered lexical and mathematical tokens, ignoring presentation wrappers."""
    _, body = split_frontmatter(text)
    body, _ = repair_spaced_digits_in_math(body)

    cleaned_lines: list[str] = []
    fence: str | None = None
    for raw_line in body.splitlines():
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
        if PLAIN_ORNAMENT_RE.fullmatch(line) or re.fullmatch(r"#{4,6}\s+(?:人民教育出版社|[●•·\s]+)", line):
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
            r"(\1) ",
            line,
        )
        # Normalize footnote references [^1] <-> ①
        for symbol, num in CIRCLED_MAP.items():
            line = line.replace(f"[^{num}]:", symbol).replace(f"[^{num}]", symbol)
        # Normalize choice prefixes (A) / A. / A． / A、
        line = re.sub(r"(?:^|(?<=\s))[（(]([A-D])[）)]\s*", r"\1 ", line)
        line = re.sub(r"(?:^|(?<=\s))([A-D])[\.．、]\s*", r"\1 ", line)
        cleaned_lines.append(line)

    joined = "\n".join(cleaned_lines)
    tokens: list[str] = []
    end = 0

    def tokenize_prose(segment: str) -> list[str]:
        segment = LINK_RE.sub(lambda m: m.group(1), segment)
        segment = segment.replace("**", "")
        segment = re.sub(r"(分析|思路|点拨|解答|解析|证明|解|结论|规律|法则|归纳|总结|答|回答)\s*[：:]", r"\1 ", segment)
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
        has_wikilink = bool(WIKILINK_RE.search(after_body))
        has_html_anchor = bool(HTML_ANCHOR_RE.search(after_body))
        atom_link_free = not (has_md_link or has_wikilink or has_html_anchor)

    links_ok = extract_link_destinations(before) == extract_link_destinations(after)
    images_ok = extract_image_destinations(before) == extract_image_destinations(after)

    before_circled = Counter(FORMULA_NUMBER_RE.findall(before_body))
    after_circled = Counter(FORMULA_NUMBER_RE.findall(after_body))
    for match in FOOTNOTE_REF_RE.finditer(after_body):
        num = int(match.group(1))
        if 1 <= num <= len(CIRCLED_NUMBERS):
            after_circled[CIRCLED_NUMBERS[num - 1]] += 1
    formula_numbering_ok = before_circled == after_circled

    callout_ok, callout_issues = valid_quoted_callouts(after)

    checks = {
        "headings": headings_ok,
        "links": links_ok and atom_link_free,
        "images": images_ok,
        "formula_numbering": formula_numbering_ok,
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


def discover_targets(
    manifest_or_root: Path,
    book_root_override: Path | None = None,
) -> tuple[Path, Path | None, dict[str, Any] | None, list[dict[str, Any]]]:
    """Discover managed atom notes from book-graph.json or a book_root directory."""
    resolved = manifest_or_root.expanduser().resolve()
    if resolved.is_file():
        manifest_path = resolved
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        book_root = (
            book_root_override.expanduser().resolve()
            if book_root_override
            else manifest_path.parent.resolve()
        )
        targets: list[dict[str, Any]] = []
        for node in manifest.get("nodes", []):
            if not isinstance(node, dict) or node.get("layer") != "atom":
                continue
            rel = str(node.get("filename", ""))
            if not rel:
                continue
            cat = str(node.get("category", "knowledge"))
            if cat == "scenario" and node.get("scenario_role") == "reflection-question":
                cat = "reflection-question"
            targets.append(
                {
                    "key": str(node.get("key", rel)),
                    "title": str(node.get("title", "")),
                    "category": cat,
                    "layer": "atom",
                    "relative_path": rel,
                    "path": (book_root / rel).resolve(),
                }
            )
        return book_root, manifest_path, manifest, targets

    book_root = book_root_override.expanduser().resolve() if book_root_override else resolved
    manifest_candidate = book_root / "book-graph.json"
    if manifest_candidate.is_file():
        return discover_targets(manifest_candidate, book_root)

    targets = []
    for md_path in sorted(book_root.rglob("*.md")):
        rel = md_path.relative_to(book_root).as_posix()
        if rel.startswith(("组织层/", "派生索引/", "Canvas/")):
            continue
        cat = "knowledge"
        if "例题" in rel:
            cat = "worked-example"
        elif "习题" in rel:
            cat = "exercise"
        elif "思考题" in rel:
            cat = "reflection-question"
        elif "情景" in rel:
            cat = "scenario"
        elif "概念" in rel:
            cat = "concept"
        elif "公式" in rel:
            cat = "formula"
        targets.append(
            {
                "key": rel,
                "title": md_path.stem,
                "category": cat,
                "layer": "atom",
                "relative_path": rel,
                "path": md_path,
            }
        )
    return book_root, None, None, targets


def prepare_jobs(
    manifest_or_root: Path,
    book_root_override: Path | None,
    output_path: Path,
) -> dict[str, Any]:
    """Scan atom notes and emit beautification-jobs.json for optional Agent inspection."""
    book_root, manifest_path, _, targets = discover_targets(
        manifest_or_root, book_root_override
    )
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
    audit_only: bool = False,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> dict[str, Any]:
    """Execute or audit Markdown beautification across all managed atom notes."""
    book_root, manifest_path, manifest, targets = discover_targets(
        manifest_or_root, book_root_override
    )
    pending_writes: list[tuple[Path, str]] = []
    file_reports: list[dict[str, Any]] = []
    all_warnings: list[dict[str, Any]] = []
    invariant_failures: list[str] = []
    combined_invariants = {
        "headings": True,
        "links": True,
        "images": True,
        "formula_numbering": True,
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
        if not audit_only and before != after:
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

    if not audit_only:
        for path, content in pending_writes:
            atomic_write(path, content)

    report_out = (
        report_path.expanduser().resolve()
        if report_path
        else (book_root.parent / "markdown-beautification-report.json").resolve()
    )
    report_payload = {
        "schema_version": SCHEMA_VERSION,
        "stage": STAGE_NAME,
        "mode": "audit" if audit_only else "beautify",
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
    atomic_write(report_out, json.dumps(report_payload, ensure_ascii=False, indent=2) + "\n")

    if not audit_only and manifest_path is not None and manifest is not None:
        manifest["markdown_beautification"] = {
            "status": "passed",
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
                    "callout_mode": "functional-quoted-2-level",
                    "image_mode": "multi-side-by-side-then-single-center",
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
    parser.add_argument("target", type=Path, help="Path to book-graph.json or book_root")
    parser.add_argument("--book-root", type=Path, help="Override book_root directory")
    parser.add_argument("--report", type=Path, help="Output report JSON path")
    parser.add_argument("--output", type=Path, help="Output path for prepare subcommand")
    parser.add_argument("--decisions", type=Path, help="Optional reviewed decisions JSON")
    parser.add_argument("--no-repair-spaced-digits", action="store_true")
    parser.add_argument("--no-format-images", action="store_true")
    args = parser.parse_args(args_list)

    try:
        if subcommand == "prepare":
            out = args.output or args.report or Path("beautification-jobs.json")
            payload = prepare_jobs(args.target, args.book_root, out)
        else:
            payload = run_beautification(
                args.target,
                args.book_root,
                args.report or args.output,
                audit_only=(subcommand == "audit"),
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
