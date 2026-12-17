#!/usr/bin/env python3
"""Shared core utilities and ten-defect hygiene validators for book-llmwiki-chunks-agent.

Zero external dependencies (Python 3.9+ stdlib only).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

CONTRACT_VERSION = "mathmap-chunks/v2"
REPORT_SCHEMA_VERSION = "book-chunks-report/v1"
NAMING_POLICY = "prefixed-bound-v2"

# Eleven official Mathmap content directories (+ optional single-source `canvas/` bundle for formal textbooks)
ELEVEN_DIRS = (
    "知识点",
    "概念或公式",
    "问题袋",
    "约定与规定",
    "小提示",
    "习题",
    "知识串联",
    "题型",
    "公式总结",
    "问题归类",
    "组织层",
)
ALLOWED_TOP_DIRS = ELEVEN_DIRS + ("canvas",)

ATOM_CONTAINERS = {
    "knowledge": "知识点",
    "concept": "概念或公式/概念",
    "formula": "概念或公式/公式",
    "focus": "概念或公式/重点",
    "problem": "问题袋",
    "convention": "约定与规定",
    "tip": "小提示",
    "question": "习题",
    "answer": "习题/解析",
}

INVALID_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?)\r?\n---(?:[ \t]*\r?\n|\Z)", re.S)
# Disallow newlines and unescaped `[` in link text so math half-open intervals like `[0, +\infty)`
# never swallow a subsequent `![](image.jpg)` embed across lines or on the same line.
MD_LINK_RE = re.compile(r"(!?)\[((?:\\.|[^\]\n\[])*)\]\(([^)\n]+)\)")
WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\]\n]+)\]\]")
HTML_IMG_RE = re.compile(r"""<img\b[^>]*?\bsrc=["']([^"']+)["'][^>]*>""", re.I)

_MATH_CODE_SPAN_RE = re.compile(
    r"```[\s\S]*?```"
    r"|(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$"
    r"|(?<![\\$])\$(?!\$)[^$\n]+?(?<!\\)\$"
    r"|`[^`\n]+`"
)


def mask_math_and_code(text: str) -> str:
    """Replace math and code spans with same-length spaces while keeping newlines intact."""
    return _MATH_CODE_SPAN_RE.sub(
        lambda m: "".join("\n" if ch == "\n" else " " for ch in m.group(0)),
        text,
    )

# Ten-defect hygiene regexes (aligned with Mathmap v2 + mathmap-curator-agent)
DANGLING_REF_RE = re.compile(
    r"(?:方程\s*[（(][0-9①②③④⑤]+[）)]"
    r"|式\s*[（(][0-9①②③④⑤]+[）)]"
    r"|上式"
    r"|如图\s*\d"
    r"|例\s*\d+中"
    r"|像这样)"
)
FORBIDDEN_NAV_RE = re.compile(
    r"^## (?:引用本原子|所属组织|相关原子|先修知识|后续知识|定义摘录（来源原文）|本节相关知识（范围关联）|同一章节的其他视图|同一组织的其他视图)\s*$",
    re.M,
)
BARE_ACTIVITY_TAG_RE = re.compile(
    r"^\s*(?:思考|探究|观察|问题|试一试|议一议|做一做|思考·交流|尝试·思考|观察·思考|回顾·反思)\s*$",
    re.M,
)
ACTIVITY_HEADING_RAW_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:思考|探究|观察|问题|试一试|议一议|做一做|想一想|思考·交流|尝试·思考|观察·思考|回顾·反思|操作·思考|尝试·交流)(?:\s*[：:])?\s*$"
)
_TRAILING_SUB_ITEM_RE = re.compile(
    r"^(?:[（(]\s*\d+\s*[）)]|\d+\s*[.、．)]|[①②③④⑤]|[-*+]\s+)"
)
ANSWER_SWALLOW_RE = re.compile(
    r"(?:我们把.{1,30}(?:叫做|称为)|一般地[，,]\s*我们把|下面我们(?:研究|探讨|看)|^\s*(?:思考|探究|观察)\s*$|^\s*例\s*\d+\s+)",
    re.M,
)
PROBLEM_SOLUTION_LEAK_RE = re.compile(
    r"(?:^\s*(?:解|证明|解答)[：:]|综上(?:可知|可得)|由此(?:可知|可得|得出))",
    re.M,
)
CHAPTER_PREFIX_TITLE_RE = re.compile(
    r"^\s*(?:(?:思考|探究|引例|情境|情境引入)[\s·:：-]*)?(?:\d+\.\d+|第[一二三四五六七八九十百\d]+[章节])"
)
GENERIC_SUFFIX_RE = re.compile(r"(?:·核心概念|·知识点|·概念|·讲解)$")

VALID_ACTIVITY_PREFIXES = (
    "阅读与思考",
    "文献阅读与数学写作",
    "情境引入",
    "思考",
    "探究",
    "观察",
    "问题",
    "思考·交流",
    "尝试·思考",
    "观察·思考",
    "回顾·反思",
    "操作·思考",
    "尝试·交流",
    "综合与实践",
    "回顾与思考",
    "想一想",
    "议一议",
    "做一做",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def seal_artifact(payload: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in payload.items() if k != "artifact_sha256"}
    out = dict(body)
    out["artifact_sha256"] = sha256_bytes(canonical_json_bytes(body))
    return out


def verify_sealed_artifact(payload: dict[str, Any]) -> bool:
    recorded = payload.get("artifact_sha256")
    if not isinstance(recorded, str) or not recorded:
        return False
    body = {k: v for k, v in payload.items() if k != "artifact_sha256"}
    return sha256_bytes(canonical_json_bytes(body)) == recorded


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".chunks-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, payload: Any, indent: int = 2) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=indent) + "\n")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def split_frontmatter(text: str) -> tuple[str | None, str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        return None, text
    return match.group(1), text[match.end() :]


def render_frontmatter(props: dict[str, Any]) -> str:
    lines = ["---"]
    for key, val in props.items():
        if val is None:
            continue
        lines.append(f"{key}: {json.dumps(val, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def parse_simple_yaml(fm: str | None) -> dict[str, Any]:
    """Parse JSON-encoded single-line YAML frontmatter emitted by Mathmap tools."""
    if not fm:
        return {}
    result: dict[str, Any] = {}
    for raw_line in fm.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, val_raw = line.split(":", 1)
        key = key.strip()
        val_raw = val_raw.strip()
        if not val_raw:
            continue
        try:
            result[key] = json.loads(val_raw)
        except json.JSONDecodeError:
            result[key] = val_raw.strip("\"'")
    return result


def safe_component(name: str, max_bytes: int = 120) -> str:
    cleaned = INVALID_FILENAME_RE.sub("-", (name or "").strip()).strip(". ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    while len(cleaned.encode("utf-8")) > max_bytes:
        cleaned = cleaned[:-1].rstrip(". -")
    return cleaned or "未命名"


def deterministic_local_id(prefix: str, seed: str, used: set[str] | None = None) -> str:
    salt = ""
    while True:
        digest = sha256_text(f"{prefix}:{seed}{salt}")[:14]
        candidate = f"{prefix}{digest}"
        if used is None or candidate not in used:
            if used is not None:
                used.add(candidate)
            return candidate
        salt += "_"


def validate_clean_title(title: str, kind: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(title, str) or not title.strip():
        return [f"empty_title:{kind}"]
    if "\n" in title or "\r" in title:
        issues.append(f"multiline_title:{title}")
    if INVALID_FILENAME_RE.search(title):
        issues.append(f"invalid_filename_chars:{title}")
    if kind in {"knowledge", "concept", "formula", "convention", "tip"}:
        if CHAPTER_PREFIX_TITLE_RE.match(title):
            issues.append(f"chapter_prefix_in_title:{title}")
        if GENERIC_SUFFIX_RE.search(title):
            issues.append(f"generic_suffix_in_title:{title}")
    if kind == "knowledge" and (title.endswith("？") or title.endswith("?")):
        issues.append(f"question_as_knowledge_title:{title}")
    return issues


def prefixed_atom_filename(
    kind: str,
    title: str,
    *,
    subtype: str | None = None,
    activity_prefix: str | None = None,
    local_id: str | None = None,
) -> str:
    """Compute unified Mathmap v2 prefixed relative path under chunk_out."""
    clean = safe_component(title)
    if kind == "knowledge":
        stem = clean if clean.startswith("知识点-") else f"知识点-{clean}"
        return f"知识点/{stem}.md"
    if kind == "concept_formula":
        sub = subtype or "concept"
        if sub == "formula":
            stem = clean if clean.startswith("公式-") else f"公式-{clean}"
            return f"概念或公式/公式/{stem}.md"
        stem = clean if clean.startswith("概念-") else f"概念-{clean}"
        return f"概念或公式/概念/{stem}.md"
    if kind == "focus":
        base = clean[len("知识点-") :] if clean.startswith("知识点-") else clean
        stem = base if base.startswith("重点-") else f"重点-{base}"
        return f"概念或公式/重点/{stem}.md"
    if kind == "convention":
        stem = clean if clean.startswith("约定-") else f"约定-{clean}"
        return f"约定与规定/{stem}.md"
    if kind == "tip":
        stem = clean if clean.startswith("小提示-") else f"小提示-{clean}"
        return f"小提示/{stem}.md"
    if kind == "problem":
        pfx = (activity_prefix or "问题").strip().rstrip("-:：")
        # Prevent double prefix like 问题-思考-...
        for known in VALID_ACTIVITY_PREFIXES:
            if clean.startswith(f"{known}-"):
                return f"问题袋/{clean}.md"
            if clean.startswith(f"{known}：") or clean.startswith(f"{known}:"):
                rest = clean[len(known) + 1 :].lstrip()
                return f"问题袋/{known}-{rest}.md"
        return f"问题袋/{pfx}-{clean}.md"
    if kind == "question":
        if not local_id:
            raise ValueError("question requires local_id")
        return f"习题/{local_id}.md"
    if kind == "answer":
        if not local_id:
            raise ValueError("answer requires local_id")
        return f"习题/解析/{local_id}.md"
    raise ValueError(f"Unsupported atom kind: {kind}")


def validate_katex(text: str) -> list[str]:
    """Validate balanced display/inline math, TeX braces, and prohibit inline \\tag{}."""
    issues: list[str] = []
    # Strip fenced code blocks before math inspection
    stripped = re.sub(r"```[\s\S]*?```", "", text)
    if len(re.findall(r"(?<!\\)\$\$", stripped)) % 2:
        issues.append("unbalanced_display_math")
    no_dd = re.sub(r"(?<!\\)\$\$.*?(?<!\\)\$\$", "", stripped, flags=re.S)
    if len(re.findall(r"(?<!\\)\$", no_dd)) % 2:
        issues.append("unbalanced_inline_math")
    for match in re.finditer(r"(?<!\\)\$([^$\n]+)(?<!\\)\$", no_dd):
        if r"\tag" in match.group(1):
            issues.append("inline_math_tag")
            break
    for match in re.finditer(r"\$\$(.*?)\$\$|(?<![\\$])\$(?!\$)(.*?)(?<!\\)\$", stripped, re.S):
        tex = match.group(1) if match.group(1) is not None else match.group(2)
        depth = 0
        for brace in re.finditer(r"(?<!\\)[{}]", tex):
            depth += 1 if brace.group(0) == "{" else -1
            if depth < 0:
                break
        if depth != 0:
            issues.append("unbalanced_tex_braces")
            break
    return issues


def detect_trailing_question_block(body: str) -> str | None:
    """Detect an unextracted activity/thinking question block at the end of a knowledge body."""
    txt = re.sub(r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$", "\n[FORMULA]\n", (body or "").strip())
    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", txt)
    txt = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"\[\[([^\]]+)\]\]", r"\1", txt)
    paras = [p.strip() for p in re.split(r"\n\s*\n", txt.strip()) if p.strip()]
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return None
    i = len(lines) - 1
    tail_subs: list[str] = []
    while i >= 0 and (_TRAILING_SUB_ITEM_RE.match(lines[i]) or lines[i] == "[FORMULA]"):
        tail_subs.append(lines[i])
        i -= 1
    if any(_TRAILING_SUB_ITEM_RE.match(x) for x in tail_subs):
        prev = lines[i] if i >= 0 else ""
        if prev.endswith(("？", "?")) or any(
            x.endswith(("？", "?")) and not x.endswith("\\?") for x in tail_subs if x != "[FORMULA]"
        ):
            return "trailing_question_subitems"
    last_ln = lines[-1]
    if last_ln.endswith(("？", "?")) and not last_ln.endswith("\\?"):
        last_para = paras[-1].replace("\n", " ").strip()
        if "。" not in last_para or re.search(
            r"(?:下列.*成立吗|为什么|你能.*吗|请.*)[？?]\s*$", last_para
        ):
            return "trailing_standalone_question"
    return None


def is_caption_only(body: str) -> bool:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    return bool(lines) and all(re.fullmatch(r"图\s*\d+(?:[.．\-－—]\d+)*[.．。]?", line) for line in lines)


def validate_v2_body(kind: str, body: str, source_label: str | None = None) -> list[str]:
    """Check Mathmap v2 pure atom body rules (D1, D7, D8, D9)."""
    issues: list[str] = []
    text = (body or "").strip()
    if not text:
        return ["empty_body"]
    issues.extend(validate_katex(text))
    if kind == "knowledge" and is_caption_only(text):
        issues.append("caption_only_is_not_independent_knowledge")
    if FORBIDDEN_NAV_RE.search(text):
        issues.append("forbidden_navigation_section")
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            issues.append("body_has_h1_heading")
            break
        if source_label and s == f"## {source_label}":
            issues.append("single_source_redundant_h2")
            break
    if kind in {"knowledge", "problem", "concept_formula", "convention", "tip"}:
        if BARE_ACTIVITY_TAG_RE.search(text):
            issues.append("bare_activity_tag_line")
    if kind == "knowledge":
        if any(ACTIVITY_HEADING_RAW_RE.match(ln) for ln in text.splitlines()):
            issues.append("swallowed_activity_heading")
    if kind in {"concept_formula", "focus", "convention", "tip"}:
        if DANGLING_REF_RE.search(text):
            issues.append("dangling_reference")
    if kind == "problem":
        if PROBLEM_SOLUTION_LEAK_RE.search(text):
            issues.append("problem_contains_solution_or_derivation")
    if kind == "answer":
        if not text.startswith("> [!faq]- "):
            issues.append("answer_missing_faq_callout")
        if ANSWER_SWALLOW_RE.search(text):
            issues.append("answer_swallow_suspect")
    if kind == "focus":
        is_formula = bool(re.fullmatch(r"\$\$(?:(?!\$\$)[\s\S])+\$\$", text))
        is_single = "\n" not in text and not re.match(r"(?:#|[-*+]\s|> |\d+\.\s)", text)
        if not (is_formula or is_single):
            issues.append("focus_not_concise_single_line_or_formula")
        if re.search(r"!?\[\[|\]\(", text):
            issues.append("focus_contains_link")
    return list(dict.fromkeys(issues))


def rel_md_link(from_rel_path: str, to_rel_path: str, label: str = "", embed: bool = False) -> str:
    rel = os.path.relpath(to_rel_path, str(Path(from_rel_path).parent)).replace(os.sep, "/")
    encoded = quote(rel, safe="/.-_#")
    escaped_label = label.replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
    return f"{'!' if embed else ''}[{escaped_label}]({encoded})"


def normalize_source_lines(raw_markdown: str) -> list[str]:
    """Return 1-indexed source lines (index 0 unused for clarity when slicing [start, end])."""
    return raw_markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def normalize_atom_ranges(atom: dict[str, Any]) -> list[list[int]]:
    """Return ordered 1-based inclusive line segments from `source_ranges` or legacy `source_range`."""
    raw_ranges = atom.get("source_ranges")
    if raw_ranges is not None:
        if not isinstance(raw_ranges, list) or not raw_ranges:
            raise ValueError(f"Invalid source_ranges: {raw_ranges}")
        out: list[list[int]] = []
        for seg in raw_ranges:
            if not isinstance(seg, list) or len(seg) != 2 or not all(isinstance(x, int) for x in seg):
                raise ValueError(f"Invalid source_ranges segment: {seg}")
            out.append([seg[0], seg[1]])
        return out
    rng = atom.get("source_range")
    if not isinstance(rng, list) or len(rng) != 2 or not all(isinstance(x, int) for x in rng):
        raise ValueError(f"Invalid source_range: {rng}")
    return [[rng[0], rng[1]]]


def slice_source_ranges(
    lines: list[str],
    ranges: list[list[int]],
    *,
    skip_lines: set[int] | None = None,
    strip_heading_prefix_lines: set[int] | None = None,
) -> str:
    """Slice one or more ordered 1-based inclusive ranges while omitting audited excluded/heading lines."""
    if not ranges:
        raise ValueError("ranges must be non-empty")
    skip = skip_lines or set()
    strip_hdr = strip_heading_prefix_lines or set()
    blocks: list[str] = []
    for seg in ranges:
        start, end = seg
        if start < 1 or end < start or end > len(lines):
            raise ValueError(f"Invalid 1-based line range [{start}, {end}] for {len(lines)} lines")
        seg_lines: list[str] = []
        for ln in range(start, end + 1):
            if ln in skip:
                continue
            text = lines[ln - 1]
            if ln in strip_hdr:
                text = re.sub(r"^\s*#{1,6}\s+", "", text)
            seg_lines.append(text)
        block = re.sub(r"\n{3,}", "\n\n", "\n".join(seg_lines)).strip()
        if block:
            blocks.append(block)
    return "\n\n".join(blocks).strip()


def slice_source_lines(
    lines: list[str],
    start: int,
    end: int,
    *,
    skip_lines: set[int] | None = None,
    strip_heading_prefix_lines: set[int] | None = None,
) -> str:
    """Inclusive 1-based line slice (backward-compatible wrapper around `slice_source_ranges`)."""
    return slice_source_ranges(
        lines,
        [[start, end]],
        skip_lines=skip_lines,
        strip_heading_prefix_lines=strip_heading_prefix_lines,
    )


def strip_leading_activity_marker(text: str) -> str:
    """Remove standalone leading bare activity tag line (e.g. '思考') while preserving question prose."""
    lines = text.splitlines()
    while lines and BARE_ACTIVITY_TAG_RE.fullmatch(lines[0].strip()):
        lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
    return "\n".join(lines).strip()


def clean_html_images_to_markdown(text: str) -> str:
    return HTML_IMG_RE.sub(lambda m: f"![]({m.group(1)})", text)


def copy_asset_to_container_pool(
    asset_abs: Path,
    chunk_out: Path,
    container_dir: str,
) -> tuple[str, str]:
    """Store image in `<container_dir>/attachments/<sha256[:2]>/<sha256><ext>` and return (rel_to_chunk_out, sha256)."""
    data = asset_abs.read_bytes()
    digest = sha256_bytes(data)
    ext = asset_abs.suffix.lower() or ".png"
    rel_dest = f"{container_dir}/attachments/{digest[:2]}/{digest}{ext}"
    dest_abs = chunk_out / rel_dest
    if not dest_abs.exists():
        atomic_write_bytes(dest_abs, data)
    return rel_dest, digest


def rewrite_images_into_pool(
    text: str,
    *,
    source_md_dir: Path,
    chunk_out: Path,
    note_rel_path: str,
    container_dir: str,
) -> tuple[str, list[str]]:
    """Copy local image links into the atom container's hash pool and rewrite links cleanly."""
    cleaned = clean_html_images_to_markdown(text)
    copied_rels: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        bang, alt, raw_dest = match.group(1), match.group(2), match.group(3)
        if not bang:
            return match.group(0)
        dest_clean = raw_dest.strip().strip("<>")
        parsed = urlsplit(dest_clean)
        if parsed.scheme or dest_clean.startswith("#"):
            return match.group(0)
        decoded = unquote(parsed.path)
        if decoded.lower().endswith(".md"):
            return match.group(0)
        candidate = (source_md_dir / decoded).resolve()
        if not candidate.is_file():
            # Also try sibling images/ directory
            alt_candidate = (source_md_dir / "images" / Path(decoded).name).resolve()
            if alt_candidate.is_file():
                candidate = alt_candidate
            else:
                return match.group(0)
        pool_rel, _ = copy_asset_to_container_pool(candidate, chunk_out, container_dir)
        if pool_rel not in copied_rels:
            copied_rels.append(pool_rel)
        new_rel = os.path.relpath(pool_rel, str(Path(note_rel_path).parent)).replace(os.sep, "/")
        return f"![{alt}]({quote(new_rel, safe='/.-_')})"

    # Rewrite images only outside protected math/code spans so intervals or LaTeX brackets stay intact
    parts: list[str] = []
    pos = 0
    for span in _MATH_CODE_SPAN_RE.finditer(cleaned):
        if span.start() > pos:
            parts.append(MD_LINK_RE.sub(_replace, cleaned[pos : span.start()]))
        parts.append(span.group(0))
        pos = span.end()
    if pos < len(cleaned):
        parts.append(MD_LINK_RE.sub(_replace, cleaned[pos:]))
    rewritten = "".join(parts)
    return rewritten, copied_rels


def wrap_answer_callout(body: str, source_label: str) -> str:
    """Ensure answer body is wrapped cleanly in `> [!faq]- <source_label>`."""
    text = body.strip()
    if text.startswith("> [!faq]- "):
        return text
    lines = text.splitlines()
    out = [f"> [!faq]- {source_label}"]
    for line in lines:
        if line.strip():
            out.append(f"> {line}")
        else:
            out.append(">")
    return "\n".join(out)
