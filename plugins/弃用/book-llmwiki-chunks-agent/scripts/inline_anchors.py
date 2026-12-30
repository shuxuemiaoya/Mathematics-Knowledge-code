"""Locate reviewed link spans without changing math, code, or existing links."""
from __future__ import annotations
import re
from chunks_core import mask_math_and_code, validate_katex

PROTECTED_SPAN_RE = re.compile(
    r"```[\s\S]*?```"
    r"|(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$"
    r"|(?<![\\$])\$(?!\$)(?!\s*\^?\{?[①②③④⑤⑥⑦⑧⑨]\}?\s*\$)[^$\n]+?(?<!\\)\$"
    r"|`[^`\n]+`"
    r"|!?\[[^\]]*\]\([^)\n]+\)"
    r"|!?\[\[[^\]\n]+\]\]"
)


def find_anchor_span(body, term, scope="prose"):
    """Statement anchors may enclose complete inline math, never partial math."""
    if not term or scope not in {"prose", "statement"}:
        return None
    if scope == "statement" and ("\n" in term or not mask_math_and_code(term).strip() or validate_katex(term)):
        return None
    spans = list(PROTECTED_SPAN_RE.finditer(body))
    start = 0
    while True:
        lo = body.find(term, start)
        if lo < 0:
            return None
        hi = lo + len(term)
        safe = True
        for match in spans:
            if match.start() >= hi or match.end() <= lo:
                continue
            whole_inline_math = (scope == "statement" and match.group().startswith("$")
                                 and not match.group().startswith("$$")
                                 and lo <= match.start() and match.end() <= hi)
            if not whole_inline_math:
                safe = False
                break
        if safe:
            return lo, hi
        start = lo + 1
