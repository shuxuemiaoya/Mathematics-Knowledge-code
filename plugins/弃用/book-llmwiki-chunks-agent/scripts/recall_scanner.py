#!/usr/bin/env python3
"""Zero-decision deterministic recall-signal scanner & GraphRAG gleaning auditor.

Design principle (Karpathy LLM Wiki + GraphRAG Gleaning + LumberChunker + Meta-Chunking):
- Python NEVER decides boundaries, atom types, or concept/formula classifications.
- Python ONLY scans raw/finalized text to surface high-recall candidate signals
  (`formula_notation_signal`, `concept_definition_signal`, `convention_signal`,
  `tip_analogy_signal`, `pedagogical_transition_signal`, `example_boundary_signal`,
  and `kp_granularity_advisory`) so the LLM cannot silently skip definitions,
  formulas, notation tables, or motivating transition questions in a single pass.
"""
from __future__ import annotations

import re
from typing import Any

# 1. Formula / Symbolic Notation / Law / Identity signals
DISPLAY_MATH_DELIM_RE = re.compile(r"^\s*\$\$\s*$")
INLINE_MATH_RE = re.compile(r"(?<!\\)\$([^$\n]+)(?<!\\)\$")
SYMBOL_NOTATION_CUE_RE = re.compile(
    r"(?:记作|记为|公式|恒等式|关系式|表达式|运算法则|求导法则|换底公式|诱导公式|容斥|常用.*数集及其记法|"
    r"\\mathbf\s*\{?\s*[NZQR]\s*\}?|\\mathbb\s*\{?\s*[NZQR]\s*\}?|"
    r"\\in\b|\\notin\b|\\subseteq|\\subsetneqq|\\supseteq|\\cup\b|\\cap\b|\\complement|"
    r"\\forall\b|\\exists\b|\\Rightarrow|\\Leftrightarrow|\\neg\b|\\lnot\b|"
    r"\\\{[^}]*(?:\\mid|\||:|;)[^}]*\\\}|"
    r"[∈∉⊆⊂⊇∪∩∁∀∃⇒⇔¬≠≤≥⩽⩾])"
)
# Distinguish pure numeric example/exercise substitution lines from reusable math notation/formula lines
EXAMPLE_LINE_RE = re.compile(r"^\s*(?:例\s*[0-9０-９]+|解[：:]|证明[：:]|答[：:]|\d+\.\s)")

# 2. Concept / Definition signals
CONCEPT_DEF_RE = re.compile(
    r"(?:一般地[，,].{0,45}(?:称为|叫做|称.*为|叫.*做|表示|是)|"
    r"我们把.{1,45}(?:统称为|简称为|称为|叫做)|"
    r"把.{1,45}(?:统称为|简称为|称为|叫做)|"
    r"就(?:称|叫|说).{1,35}(?:为|做|是|属于|不属于|包含|相等)|"
    r"那么.{1,35}(?:相等|互为|称为|叫做|是.{1,15}(?:充分|必要|充要|子集|真子集|并集|交集|补集))|"
    r"(?:统称为|简称为|定义为|叫做|称为).{1,30}(?:[（(][A-Za-z\s]+[）)]|[，,。.;；]|$)|"
    r"这种(?:图|方法|命题|关系|表示).{0,15}(?:称为|叫做))"
)

# 3. Convention / Rule signals
CONVENTION_CUE_RE = re.compile(
    r"(?:我们约定|约定[，,：:]|(?:通常|我们|并)?规定|通常用|习惯上|默认|有时也用|可以省略|简记为|也记作|印刷用|书写用)"
)

# 4. Tip / Analogy / Caution signals
TIP_CUE_RE = re.compile(
    r"(?:注意[：:，,]|也就是说|显然[，,]|类比|不能构成|易错|区别|切记|实质上|由此可见|与实数.*类比|是.{1,20}的推广|(?:概念|表示方法).{0,25}一致)"
)

# 5. Pedagogical Transition / Motivating Question signals
TRANSITION_QUESTION_RE = re.compile(
    r"(?:[？?]\s*$|除此之外|还可以用什么|如何|怎样|能否|是否也有|你能|请你|下面.*(?:研究|探讨|考察|讨论)|"
    r"^\s*(?:#{1,6}\s*)?(?:思考|探究|观察|问题|试一试|议一议|做一做|思考·交流|尝试·思考|观察·思考|回顾·反思)\s*$)"
)

# 6. Example / Exercise Boundary signals
EXAMPLE_BOUNDARY_RE = re.compile(
    r"(?:^\s*(?:#{1,6}\s*)?(?:例\s*[0-9０-９]+|解[：:]|证明[：:]|练习|习题\s*\d|复习参考题)\b)"
)

# 7. Inline Footnote / Marginalia Annotation signals (e.g. Q57 `素数 ①`, A57 `②这个方法就是“举反例”`,
#    KP `①此时，如果 q 不成立…`, or post-solution figure tip `还可以利用…直观表示`)
INLINE_FOOTNOTE_CUE_RE = re.compile(
    r"(?:\$\^\{?[①②③④⑤⑥]\}?\$|"
    r"^\s*(?:>\s*)?[①②③④⑤⑥]\s*\S|"
    r"这个方法就是|"
    r"还可以利用.{1,20}直观表示)"
)


def definition_clauses(text: str) -> list[tuple[int, int]]:
    """Candidate clauses with naming cues; ignore punctuation inside math/code."""
    from chunks_core import mask_math_and_code
    masked = mask_math_and_code(text)
    spans = []
    for match in re.finditer(r"[^，,。；;]+", masked):
        if re.search(r"叫做|称为|称.{0,12}为", match.group()):
            lo, hi = match.span()
            while lo < hi and text[lo].isspace(): lo += 1
            while hi > lo and text[hi - 1].isspace(): hi -= 1
            spans.append((lo, hi))
    return spans if len(spans) > 1 else []


def _clip(text: str, limit: int = 110) -> str:
    s = re.sub(r"\s+", " ", text.strip())
    return s if len(s) <= limit else s[: limit - 3] + "..."


def scan_lines_for_signals(
    lines: list[str],
    start_line: int = 1,
    end_line: int | None = None,
    *,
    skip_lines: set[int] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Scan 1-based inclusive line range for candidate signals without making semantic decisions."""
    if end_line is None:
        end_line = len(lines)
    skip = skip_lines or set()

    signals: dict[str, list[dict[str, Any]]] = {
        "formula_notation_signals": [],
        "concept_definition_signals": [],
        "convention_signals": [],
        "tip_analogy_signals": [],
        "pedagogical_transition_signals": [],
        "example_boundary_signals": [],
        "footnote_annotation_signals": [],
    }

    in_display_math = False
    math_block_start = 0
    math_block_buf: list[str] = []

    for ln in range(max(1, start_line), min(len(lines), end_line) + 1):
        if ln in skip:
            continue
        raw = lines[ln - 1]
        s = raw.strip()
        if not s:
            continue

        # Track display math $$ ... $$ blocks (multi-line or single-line)
        if DISPLAY_MATH_DELIM_RE.match(s):
            if not in_display_math:
                in_display_math = True
                math_block_start = ln
                math_block_buf = []
            else:
                in_display_math = False
                block_text = " ".join(math_block_buf).strip()
                if block_text:
                    signals["formula_notation_signals"].append(
                        {
                            "signal_id": f"SIG-F-{math_block_start}-{ln}",
                            "line_range": [math_block_start, ln],
                            "cue": "display_math_block",
                            "snippet": _clip(block_text),
                        }
                    )
                    # Also check if a MinerU OCR'd display math block actually contains Chinese definition text!
                    if CONCEPT_DEF_RE.search(block_text):
                        signals["concept_definition_signals"].append(
                            {
                                "signal_id": f"SIG-C-{math_block_start}-{ln}",
                                "line_range": [math_block_start, ln],
                                "cue": "definition_inside_display_math",
                                "snippet": _clip(block_text),
                            }
                        )
                math_block_buf = []
            continue

        if in_display_math:
            math_block_buf.append(s)
            continue

        # Single-line $$...$$ display math
        if s.startswith("$$") and s.endswith("$$") and len(s) > 4:
            inner = s[2:-2].strip()
            signals["formula_notation_signals"].append(
                {
                    "signal_id": f"SIG-F-{ln}-{ln}",
                    "line_range": [ln, ln],
                    "cue": "single_line_display_math",
                    "snippet": _clip(inner),
                }
            )
            if CONCEPT_DEF_RE.search(inner):
                signals["concept_definition_signals"].append(
                    {
                        "signal_id": f"SIG-C-{ln}-{ln}",
                        "line_range": [ln, ln],
                        "cue": "definition_inside_display_math",
                        "snippet": _clip(inner),
                    }
                )
            continue

        # Regular prose lines
        if EXAMPLE_BOUNDARY_RE.search(s):
            signals["example_boundary_signals"].append(
                {
                    "signal_id": f"SIG-E-{ln}",
                    "line_range": [ln, ln],
                    "cue": "example_or_exercise_boundary",
                    "snippet": _clip(s),
                }
            )

        if CONCEPT_DEF_RE.search(s):
            signals["concept_definition_signals"].append(
                {
                    "signal_id": f"SIG-C-{ln}",
                    "line_range": [ln, ln],
                    "cue": "concept_definition_cue",
                    "snippet": _clip(s),
                }
            )

        for ordinal, (lo, hi) in enumerate(definition_clauses(raw), 1):
            signals["concept_definition_signals"].append({
                "signal_id": f"SIG-C-{ln}-clause-{ordinal}",
                "line_range": [ln, ln], "char_range": [lo, hi],
                "cue": "parallel_definition_clause", "excerpt": raw[lo:hi],
                "snippet": _clip(raw[lo:hi]),
            })

        if SYMBOL_NOTATION_CUE_RE.search(s) or ("记作" in s) or ("记为" in s):
            signals["formula_notation_signals"].append(
                {
                    "signal_id": f"SIG-F-{ln}",
                    "line_range": [ln, ln],
                    "cue": "symbol_or_formula_cue",
                    "snippet": _clip(s),
                }
            )

        if CONVENTION_CUE_RE.search(s):
            signals["convention_signals"].append(
                {
                    "signal_id": f"SIG-R-{ln}",
                    "line_range": [ln, ln],
                    "cue": "convention_cue",
                    "snippet": _clip(s),
                }
            )

        if TIP_CUE_RE.search(s):
            signals["tip_analogy_signals"].append(
                {
                    "signal_id": f"SIG-T-{ln}",
                    "line_range": [ln, ln],
                    "cue": "tip_or_analogy_cue",
                    "snippet": _clip(s),
                }
            )

        if TRANSITION_QUESTION_RE.search(s) and not EXAMPLE_LINE_RE.match(s):
            signals["pedagogical_transition_signals"].append(
                {
                    "signal_id": f"SIG-Q-{ln}",
                    "line_range": [ln, ln],
                    "cue": "pedagogical_transition_or_question",
                    "snippet": _clip(s),
                }
            )

        if INLINE_FOOTNOTE_CUE_RE.search(s):
            signals["footnote_annotation_signals"].append(
                {
                    "signal_id": f"SIG-FN-{ln}",
                    "line_range": [ln, ln],
                    "cue": "inline_footnote_or_marginal_tip",
                    "snippet": _clip(s),
                }
            )

    return signals


def scan_knowledge_body_signals(
    body_text: str,
    knowledge_local_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """Scan a finalized knowledge atom body (1-based relative body lines) for concept/formula gleaning."""
    body_lines = body_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw = scan_lines_for_signals(body_lines, 1, len(body_lines))
    # Prefix signal_id with knowledge_local_id so each signal has a globally unique ID inside the book
    out: dict[str, list[dict[str, Any]]] = {}
    for bucket, items in raw.items():
        if bucket in ("example_boundary_signals", "pedagogical_transition_signals"):
            continue
        prefixed: list[dict[str, Any]] = []
        for item in items:
            row = dict(item)
            row["signal_id"] = f"{knowledge_local_id}:{item['signal_id']}"
            prefixed.append(row)
        out[bucket] = prefixed
    return out


def scan_atom_footnote_signals(body_text: str, atom_local_id: str) -> list[dict[str, Any]]:
    """Scan a question/answer/problem atom body for superscript footnotes or marginal tips."""
    body_lines = body_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    raw = scan_lines_for_signals(body_lines, 1, len(body_lines))
    out: list[dict[str, Any]] = []
    for item in raw.get("footnote_annotation_signals", []):
        row = dict(item)
        row["signal_id"] = f"{atom_local_id}:{item['signal_id']}"
        out.append(row)
    return out


def audit_kp_granularity(
    kp_local_id: str,
    kp_title: str,
    body_text: str,
) -> list[dict[str, Any]]:
    """Surface non-binding granularity advisories for the LLM Critic (anti-bloat + anti-fragmentation)."""
    advisories: list[dict[str, Any]] = []
    sigs = scan_knowledge_body_signals(body_text, kp_local_id)
    compact_len = len(re.sub(r"\s+", "", body_text))
    concept_hits = sigs["concept_definition_signals"]
    formula_hits = sigs["formula_notation_signals"]
    conv_hits = sigs["convention_signals"]

    # Oversized / multi-concept mashup advisory (e.g. 4 concepts jammed in 1 KP)
    distinct_concept_lines = {s["line_range"][0] for s in concept_hits}
    if len(distinct_concept_lines) >= 4:
        advisories.append(
            {
                "kind": "oversized_multi_concept_kp_advisory",
                "knowledge_local_id": kp_local_id,
                "title": kp_title,
                "concept_signal_count": len(distinct_concept_lines),
                "formula_signal_count": len(formula_hits),
                "advice": (
                    "This knowledge atom contains >=4 distinct definition cues. "
                    "LLM Critic should verify whether it represents ONE coherent learning objective "
                    "or should be split into finer teachable knowledge points."
                ),
            }
        )

    # Micro-stub advisory (e.g. 2-line pure convention/corollary that may belong inside parent KP + 约定/小提示)
    if compact_len < 85 and not concept_hits and (conv_hits or len(body_text.splitlines()) <= 3):
        advisories.append(
            {
                "kind": "micro_stub_kp_advisory",
                "knowledge_local_id": kp_local_id,
                "title": kp_title,
                "compact_chars": compact_len,
                "advice": (
                    "This knowledge atom is very short (<85 chars) and appears to be a convention/remark. "
                    "LLM Critic should verify whether it stands alone as a learning objective or should merge into its parent KP."
                ),
            }
        )

    from chunks_core import detect_trailing_question_block, strip_leading_activity_marker

    trailing_q = detect_trailing_question_block(strip_leading_activity_marker(body_text))
    if trailing_q:
        advisories.append(
            {
                "kind": "knowledge_trailing_question_advisory",
                "knowledge_local_id": kp_local_id,
                "title": kp_title,
                "signal_type": trailing_q,
                "advice": (
                    "Knowledge body ends with a trailing question/subitem prompt. LLM Critic should verify "
                    "whether this belongs to an inquiry/reading extension unit or is an unextracted 思考/探究 "
                    "post-problem belonging in 问题袋/."
                ),
            }
        )
    return advisories


def _ranges_overlap(a: list[int], b: list[int]) -> bool:
    return not (a[1] < b[0] or b[1] < a[0])


def audit_semantics_gleaning(
    kp_local_id: str,
    body_text: str,
    extracted_concepts: list[dict[str, Any]],
    signal_dispositions: list[dict[str, Any]] | None = None,
    *, extracted_annotations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare LLM-extracted concepts/formulas + dispositions against recall signals in a KP body.

    A recall signal (formula_notation_signal or concept_definition_signal) is considered ACCOUNTED FOR if:
    1. An extracted concept/formula explicitly lists `signal_id` in `covered_signal_ids`; OR
    2. An extracted concept/formula has `excerpt` overlapping the signal's text lines in `body_text`; OR
    3. `signal_dispositions` explicitly records `{"signal_id": ..., "disposition": ..., "reason": ...}`.
    """
    sigs = scan_knowledge_body_signals(body_text, kp_local_id)
    body_lines = body_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # Determine which body lines each extracted concept/formula covers via explicit signal IDs or excerpt matching
    explicitly_covered_ids: set[str] = set()
    covered_body_lines_by_subtype: dict[str, set[int]] = {"concept": set(), "formula": set()}

    for item in extracted_concepts:
        sub = str(item.get("subtype") or "concept")
        for sid in item.get("covered_signal_ids") or []:
            explicitly_covered_ids.add(str(sid))
        # Also allow explicit 1-based body line ranges (`body_line_range` or `body_line_ranges`)
        for rkey in ("body_line_range",):
            rng = item.get(rkey)
            if isinstance(rng, list) and len(rng) == 2 and all(isinstance(x, int) for x in rng):
                covered_body_lines_by_subtype.setdefault(sub, set()).update(range(rng[0], rng[1] + 1))
        for rng in item.get("body_line_ranges") or []:
            if isinstance(rng, list) and len(rng) == 2 and all(isinstance(x, int) for x in rng):
                covered_body_lines_by_subtype.setdefault(sub, set()).update(range(rng[0], rng[1] + 1))

        excerpt = (item.get("excerpt") or "").strip()
        if excerpt and excerpt in body_text:
            pos = body_text.find(excerpt)
            start_ln = body_text[:pos].count("\n") + 1
            end_ln = start_ln + excerpt.count("\n")
            covered_body_lines_by_subtype.setdefault(sub, set()).update(range(start_ln, end_ln + 1))

    all_covered_lines = covered_body_lines_by_subtype["concept"] | covered_body_lines_by_subtype["formula"]

    disposed_map: dict[str, dict[str, Any]] = {}
    for disp in signal_dispositions or []:
        sid = str(disp.get("signal_id") or "").strip()
        reason = str(disp.get("reason") or "").strip()
        if sid and reason:
            disposed_map[sid] = disp

    annotation_lines = {"convention": set(), "tip": set()}
    for item in extracted_annotations or []:
        kind = item.get("kind")
        excerpt = (item.get("excerpt") or "").strip()
        if kind not in annotation_lines or not excerpt or excerpt not in body_text:
            continue
        start = body_text[:body_text.index(excerpt)].count("\n") + 1
        annotation_lines[kind].update(range(start, start + excerpt.count("\n") + 1))
    annotation_covered = annotation_lines["convention"] | annotation_lines["tip"]
    unaccounted_annotations = []
    for bucket, kind in [("convention_signals", "convention"), ("tip_analogy_signals", "tip")]:
        for sig in sigs[bucket]:
            if sig["signal_id"] in disposed_map:
                continue
            lo, hi = sig["line_range"]
            if not any(n in annotation_lines[kind] for n in range(lo, hi + 1)):
                unaccounted_annotations.append({**sig, "review_kind": kind})

    unaccounted_concepts: list[dict[str, Any]] = []
    unaccounted_formulas: list[dict[str, Any]] = []

    for sig in sigs["concept_definition_signals"]:
        sid = sig["signal_id"]
        s, e = sig["line_range"]
        if sid in explicitly_covered_ids or sid in disposed_map:
            continue
        if sig.get("cue") == "parallel_definition_clause":
            clause = sig["excerpt"]
            siblings = [other["excerpt"] for other in sigs["concept_definition_signals"]
                        if other.get("cue") == "parallel_definition_clause" and other["line_range"] == sig["line_range"]]
            if any(item.get("subtype") == "concept" and
                   (item.get("excerpt") or "").strip() and item["excerpt"].strip() in clause and
                   sum(item["excerpt"].strip() in sibling for sibling in siblings) == 1
                   for item in extracted_concepts):
                continue
        elif any(ln in all_covered_lines for ln in range(s, e + 1)):
            continue
        unaccounted_concepts.append(sig)

    for sig in sigs["formula_notation_signals"]:
        sid = sig["signal_id"]
        s, e = sig["line_range"]
        if sid in explicitly_covered_ids or sid in disposed_map:
            continue
        # A reviewed notation convention need not become a duplicate formula card.
        if any(ln in annotation_covered for ln in range(s, e + 1)):
            continue
        # Note: a formula_notation_signal can be covered by a formula extraction OR explicitly accounted
        # as a concept/disposition (forcing LLM to confirm whether it belongs in `公式/` vs `概念/`!).
        if any(ln in covered_body_lines_by_subtype["formula"] for ln in range(s, e + 1)):
            continue
        # Check if covered only by a concept — flag specifically for concept-vs-formula classification check!
        if any(ln in covered_body_lines_by_subtype["concept"] for ln in range(s, e + 1)):
            sig_copy = dict(sig)
            sig_copy["subtype_review_needed"] = True
            sig_copy["note"] = (
                "Line contains mathematical formula/notation cues but was only extracted as 'concept'. "
                "Verify in Gleaning pass whether it should be subtype='formula', ALSO extracted as a formula card, "
                "or explicitly disposed with a rationale."
            )
            unaccounted_formulas.append(sig_copy)
        else:
            unaccounted_formulas.append(sig)

    return {
        "knowledge_local_id": kp_local_id,
        "total_concept_signals": len(sigs["concept_definition_signals"]),
        "total_formula_signals": len(sigs["formula_notation_signals"]),
        "unaccounted_concept_signals": unaccounted_concepts,
        "unaccounted_formula_signals": unaccounted_formulas,
        "unaccounted_annotation_signals": unaccounted_annotations,
        "gleaning_complete": not (unaccounted_concepts or unaccounted_formulas or unaccounted_annotations),
    }


def _line_block_safety(lines: list[str]) -> list[bool]:
    """Return 1-based boolean flags (`safe[ln]`) indicating whether a split AFTER `ln` avoids open math/table blocks."""
    safe = [True] * (len(lines) + 1)
    in_math = False
    table_depth = 0
    for ln, raw in enumerate(lines, start=1):
        s = raw.strip()
        if DISPLAY_MATH_DELIM_RE.match(s):
            in_math = not in_math
        elif s.count("$$") % 2 == 1:
            in_math = not in_math
        if "<table" in s.lower():
            table_depth += s.lower().count("<table")
        if "</table>" in s.lower():
            table_depth = max(0, table_depth - s.lower().count("</table>"))
        safe[ln] = (not in_math) and (table_depth == 0)
    return safe


def build_lumber_windows(
    lines: list[str],
    scope: dict[str, Any],
    *,
    max_window_lines: int = 180,
    overlap_lines: int = 12,
    skip_lines: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Split a structural scope into bounded structure-aware sliding windows (Docling/HiChunk/LumberChunker).

    Avoids severing display math (`$$...$$`) and HTML `<table>` blocks, and prefers snapping window ends
    right before a Markdown heading (`##`) or example start (`例 ...`) in the trailing probe zone.
    """
    s, e = scope["range"]
    total = len(lines)
    safe_after = _line_block_safety(lines)
    snap_heading_re = re.compile(r"^(?:#{1,3}\s+\S|例\s*[0-9０-９]*)")
    windows: list[dict[str, Any]] = []
    cur = s
    w_idx = 0
    while cur <= e:
        w_idx += 1
        win_end = min(e, cur + max_window_lines - 1)
        if win_end < e:
            floor = max(cur + 40, win_end - max(25, max_window_lines // 3))
            chosen: int | None = None
            # Priority 1: snap right BEFORE a section/topic heading or worked example
            for probe in range(win_end, floor, -1):
                if probe + 1 <= e and snap_heading_re.match(lines[probe].strip()) and safe_after[probe]:
                    chosen = probe
                    break
            # Priority 2: safe blank line outside display math / tables
            if chosen is None:
                for probe in range(win_end, max(cur + 40, win_end - 25), -1):
                    if not lines[probe - 1].strip() and safe_after[probe]:
                        chosen = probe
                        break
            # Priority 3: any safe non-atomic boundary line
            if chosen is None and not safe_after[win_end]:
                for probe in range(win_end, floor, -1):
                    if safe_after[probe]:
                        chosen = probe
                        break
            if chosen is not None:
                win_end = chosen
        ctx_s = max(1, cur - overlap_lines)
        ctx_e = min(total, win_end + overlap_lines)
        sigs = scan_lines_for_signals(lines, cur, win_end, skip_lines=skip_lines)
        windows.append(
            {
                "window_index": w_idx,
                "range": [cur, win_end],
                "context_before": [{"line": ln, "text": lines[ln - 1]} for ln in range(ctx_s, cur)],
                "numbered_lines": [{"line": ln, "text": lines[ln - 1]} for ln in range(cur, win_end + 1)],
                "context_after": [{"line": ln, "text": lines[ln - 1]} for ln in range(win_end + 1, ctx_e + 1)],
                "recall_signals": sigs,
            }
        )
        cur = win_end + 1
    return windows


def scan_double_column_anomalies(lines: list[str]) -> list[dict[str, Any]]:
    """Zero-token deterministic preflight scan for common double-column OCR layout hazards.

    Surfaces candidate anomalies for LLM normalization review without altering text:
    1. `heading_inside_example_stem`: a `#`/`##` heading interleaved between `例` and `解析/证明`.
    2. `multiple_answers_in_example`: two or more explicit `答案` markers inside one example block.
    3. `duplicate_section_numbering_reset`: sibling `## <N> ...` numbering jumping backward.
    """
    anomalies: list[dict[str, Any]] = []
    ex_start_re = re.compile(r"^(?:#{1,4}\s*)?例(?:\s*\d+(?:[-–—.]\d+)?(?!\d)|(?=\s|[（(]))")
    sol_start_re = re.compile(r"^(?:#{1,4}\s*)?(?:解析|解答|证明|思路点拨)(?=$|[\s▶▷:：(（\[【\$∵])")
    ans_line_re = re.compile(r"(?:^(?:##\s*)?|[。\s$])答案\s*[▶▷:：\s]?\s*\S")
    h2_num_re = re.compile(r"^##\s*(\d+)\s+(\S+)")
    sec_re = re.compile(r"^##\s*(\d+\.\d+(?:\.\d+)?)\s+")

    ex_starts: list[int] = [i for i, raw in enumerate(lines, 1) if ex_start_re.match(raw.strip())]
    for idx, st in enumerate(ex_starts):
        nxt = ex_starts[idx + 1] - 1 if idx + 1 < len(ex_starts) else len(lines)
        sol_line: int | None = None
        h2_before_sol: list[int] = []
        ans_lines: list[int] = []
        for ln in range(st + 1, min(nxt + 1, st + 120)):
            s = lines[ln - 1].strip()
            if sol_line is None and sol_start_re.match(s):
                sol_line = ln
            elif sol_line is None and s.startswith("## ") and not s.startswith("## 答案"):
                h2_before_sol.append(ln)
            if ans_line_re.search(s):
                ans_lines.append(ln)
            if sol_line is not None and s.startswith("## ") and not s.startswith("## 答案"):
                break
        if h2_before_sol and sol_line is not None:
            anomalies.append({
                "kind": "heading_inside_example_stem",
                "example_line": st,
                "heading_lines": h2_before_sol,
                "sol_line": sol_line,
                "snippet": _clip(lines[h2_before_sol[0] - 1]),
            })
        if len(ans_lines) >= 2:
            anomalies.append({
                "kind": "multiple_answers_in_example",
                "example_line": st,
                "answer_lines": ans_lines,
                "snippet": _clip(lines[ans_lines[-1] - 1]),
            })

    prev_num: int | None = None
    in_ext = False
    for ln, raw in enumerate(lines, 1):
        s = raw.strip()
        if sec_re.match(s) or re.match(r"^#\s+", s):
            prev_num = None
            in_ext = False
            continue
        if re.match(r"^##\s*关键能力\s*拓展", s):
            prev_num = None
            in_ext = True
            continue
        m = h2_num_re.match(s)
        if m and not re.match(r"^##\s*\d+\.", s):
            num = int(m.group(1))
            if prev_num is not None and num < prev_num:
                anomalies.append({
                    "kind": "duplicate_section_numbering_reset",
                    "line": ln,
                    "band": "ext" if in_ext else "knowledge",
                    "prev_number": prev_num,
                    "number": num,
                    "snippet": _clip(s),
                })
            prev_num = num
    return anomalies

def scan_exercise_return_candidates(lines: list[str]) -> list[dict[str, Any]]:
    """Recall an exercise label followed by an example; never decide lesson boundaries.

    Labels/numbering are source evidence only. The LLM must read both learning
    objectives and decide whether the returned instruction belongs to a new lesson.
    """
    from chunks_core import mask_math_and_code
    masked = mask_math_and_code("\n".join(lines)).split("\n")
    label_re = re.compile(r"^(?:#{1,6}\s*)?(?:练习|练一练|随堂练习)\s*[：:]?\s*$")
    example_re = re.compile(r"^(?:#{1,6}\s*)?例\s*[0-9０-９一二三四五六七八九十]+")
    pending: int | None = None
    candidates = []
    for ln, line in enumerate(masked, 1):
        text = line.strip()
        if label_re.match(text):
            pending = ln
        elif pending is not None and example_re.match(text):
            candidates.append({
                "signal_id": f"SIG-LB-{pending}-{ln}",
                "exercise_label_line": pending,
                "instruction_line": ln,
                "line_range": [pending, ln],
                "cue": "example_after_exercise_label",
                "snippet": _clip(lines[ln - 1]),
            })
            pending = None
    return candidates
