#!/usr/bin/env python3
"""Shared core engine for mathmap-curator-agent.

Zero external dependencies (Python 3 standard library only). Provides:
- Order- and format-preserving YAML frontmatter parsing and updating.
- Math- and code-span-aware Markdown, Wikilink, and Canvas link extraction.
- Vault indexing, link/anchor resolution, and concept-ownership loading.
- KaTeX and v2 atom hygiene checks.
- Transactional backup, atomic write, rollback, .mathmap-linker hash sync,
  knowledge-contributions preservation, and Git delta-delete safety audits.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from subject_profiles import content_directory, MATH_VIEW_MASTER, canvas_parts, linker_state_dir_name
from typing import Any
from urllib.parse import quote, unquote

# Managed YAML keys written by Module 3 (backlink sync).
# Always skipped during forward-link extraction to prevent false reciprocal loops.
MANAGED_BACKLINK_KEYS: frozenset[str] = frozenset(
    {
        "被引用",
        "被题型引用",
        "被画布引用",
        "反向链接",
        "被知识点引用",
        "被知识串联引用",
        "被概念引用",
        "被问题引用",
        "后续知识",
    }
)

CATEGORY_ORDER: dict[str, int] = {
    "组织层": 10,
    "知识串联": 20,
    "讲解性知识点": 28,
    "知识点": 30,
    "讲解性知识点/多源讲解": 31,
    "知识讲解": 32,
    "总结性知识点": 33,
    "二次理解": 35,
    "使用方法": 37,
    "概念或公式": 40,
    "问题袋": 50,
    "约定与规定": 60,
    "小提示": 70,
    "知识图谱": 75,
    "趣味知识": 78,
    "公式总结": 80,
    "问题归类": 90,
    "题型": 100,
    "canvas": 110,
    "习题": 120,
    "习题/解析": 130,
    "清单": 135,
    "(root)": 140,
}

CANVAS_LEVEL_ORDER: dict[str, int] = {
    "一层": 1,
    "二层": 2,
    "三层": 3,
    "四层": 4,
    "五层": 5,
    "六层": 6,
}

CANVAS_FORBIDDEN_TOKENS: tuple[str, ...] = (
    "题型",
    "习题",
    "同步练习",
    "课后作业",
    "作业",
    "试卷",
    "exercise-tree",
    "练习.canvas",
)

ASSET_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".pdf", ".mp4", ".mp3"}
)

PROVENANCE_EXTENSIONS: frozenset[str] = frozenset({".json", ".zip", ".jsonl", ".yaml", ".yml"})

FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---(?:[ \t]*\r?\n|\Z)", re.S)
WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\n]+?)\]\]")
MD_LINK_RE = re.compile(r"(!?)\[((?:\\.|[^\[\]\\\n])*)\]\(([^)\n]+)\)")
CONTRIB_BLOCK_RE = re.compile(
    r"(<!-- BEGIN mathmap-knowledge-contribution:[^\n]+? -->.*?<!-- END mathmap-knowledge-contribution:[^\n]+? -->)",
    re.S,
)

# Content hygiene patterns aligned with Mathmap v2 contract
DANGLING_REF_RE = re.compile(
    r"(?:方程\s*[（(][0-9①②③④⑤]+[）)]"
    r"|式\s*[（(][0-9①②③④⑤]+[）)]"
    r"|上式"
    r"|如图\s*\d"
    r"|例\s*\d+中"
    r"|像这样)"
)
FORBIDDEN_NAV_RE = re.compile(
    r"^## (?:引用本原子|所属组织|相关原子|先修知识|后续知识|定义摘录（来源原文）)\s*$",
    re.M,
)
BARE_ACTIVITY_TAG_RE = re.compile(r"^\s*(?:思考|探究|观察|问题|试一试|议一议|做一做)\s*$", re.M)
ACTIVITY_HEADING_RAW_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:思考|探究|观察|问题|试一试|议一议|做一做|想一想|思考·交流|尝试·思考|观察·思考|回顾·反思|操作·思考|尝试·交流)(?:\s*[：:])?\s*$"
)


# ---------------------------------------------------------------------------
# Hashing & atomic IO
# ---------------------------------------------------------------------------

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".curator-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, payload: Any, indent: int = 2) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"
    atomic_write_text(path, text)


def allocate_stable_id(prefix: str, seed: str, used_ids: set[str]) -> str:
    """Allocate a deterministic unique 15-char atom ID (e.g. K/P/C/R/T + 14 hex)."""
    salt = ""
    while True:
        digest = hashlib.sha256(f"{prefix}:{seed}{salt}".encode("utf-8")).hexdigest()[:14]
        candidate = f"{prefix}{digest}"
        if candidate not in used_ids:
            used_ids.add(candidate)
            return candidate
        salt += "_"


def allocate_canvas_id(used_ids: set[str], seed: str | None = None) -> str:
    """Allocate a unique 16-char lowercase hex Canvas node/edge ID."""
    if seed is not None:
        salt = ""
        while True:
            cid = hashlib.sha256(f"canvas:{seed}{salt}".encode("utf-8")).hexdigest()[:16]
            if cid not in used_ids:
                used_ids.add(cid)
                return cid
            salt += "_"
    while True:
        cid = secrets.token_hex(8)
        if cid not in used_ids:
            used_ids.add(cid)
            return cid


# ---------------------------------------------------------------------------
# Order-preserving YAML Frontmatter engine
# ---------------------------------------------------------------------------

def split_frontmatter(text: str) -> tuple[str | None, str]:
    """Return (frontmatter_inner_text_or_None, body_text)."""
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end():]


def parse_yaml_blocks(fm_text: str) -> list[tuple[str, str]]:
    """Parse frontmatter into ordered (key, raw_block_text) entries.

    Comments or blank lines stay attached to their preceding entry (or key '' if leading).
    """
    blocks: list[tuple[str, list[str]]] = []
    key_re = re.compile(r"^([^\s#:][^:]*?):(.*)$")
    for line in fm_text.splitlines():
        if line and not line[0].isspace() and not line.lstrip().startswith("#"):
            m = key_re.match(line)
            if m:
                blocks.append((m.group(1).strip(), [line]))
                continue
        if blocks:
            blocks[-1][1].append(line)
        else:
            blocks.append(("", [line]))
    return [(k, "\n".join(lines)) for k, lines in blocks]


def _parse_scalar(val: str) -> Any:
    s = val.strip()
    if s == "" or s in ("null", "Null", "NULL", "~"):
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            if s.startswith('"') and s.endswith('"'):
                return s[1:-1]
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    if re.fullmatch(r"-?\d+", s):
        try:
            return int(s)
        except ValueError:
            pass
    return s


def parse_yaml_block_value(raw_block: str) -> Any:
    """Parse a single top-level key YAML block into Python primitives."""
    lines = raw_block.splitlines()
    if not lines:
        return None
    first = lines[0]
    colon_idx = first.find(":")
    if colon_idx < 0:
        return None
    inline = first[colon_idx + 1:].strip()
    rest = [ln for ln in lines[1:] if ln.strip() and not ln.lstrip().startswith("#")]
    if inline:
        # Handle multi-line JSON or inline scalar/list/dict
        if not rest:
            return _parse_scalar(inline)
        joined = inline + "\n" + "\n".join(rest)
        try:
            return json.loads(joined)
        except json.JSONDecodeError:
            return _parse_scalar(inline)
    # Multi-line YAML list (`  - ...`) or map
    if not rest:
        return None
    items: list[Any] = []
    all_list = True
    for ln in rest:
        m = re.match(r"^\s*-\s+(.*)$", ln)
        if m:
            items.append(_parse_scalar(m.group(1)))
        else:
            all_list = False
            break
    if all_list:
        return items
    mapping: dict[str, Any] = {}
    for ln in rest:
        m = re.match(r"^\s*([^:]+?):\s*(.*)$", ln)
        if m:
            mapping[m.group(1).strip()] = _parse_scalar(m.group(2))
    return mapping if mapping else "\n".join(ln.strip() for ln in rest)


def get_yaml_map(text: str) -> dict[str, Any]:
    """Return parsed dict of top-level YAML frontmatter keys."""
    fm, _ = split_frontmatter(text)
    if fm is None:
        return {}
    result: dict[str, Any] = {}
    for key, raw in parse_yaml_blocks(fm):
        if key:
            result[key] = parse_yaml_block_value(raw)
    return result


def format_yaml_entry(key: str, value: Any, style: str = "inline") -> str:
    """Render a top-level YAML key/value pair matching Mathmap conventions."""
    if isinstance(value, list):
        if style == "block":
            if not value:
                return f"{key}: []"
            lines = [f"{key}:"]
            for item in value:
                lines.append(f"  - {json.dumps(item, ensure_ascii=False)}")
            return "\n".join(lines)
        return f"{key}: {json.dumps(value, ensure_ascii=False)}"
    if isinstance(value, dict):
        return f"{key}: {json.dumps(value, ensure_ascii=False)}"
    if isinstance(value, bool):
        return f"{key}: {'true' if value else 'false'}"
    if value is None:
        return f"{key}: null"
    if isinstance(value, int):
        return f"{key}: {value}"
    return f"{key}: {json.dumps(str(value), ensure_ascii=False)}"


def update_frontmatter_keys(
    text: str,
    updates: dict[str, Any],
    remove_keys: set[str] | None = None,
    styles: dict[str, str] | None = None,
) -> str:
    """Minimally update YAML frontmatter keys while preserving key order & body bytes."""
    remove = set(remove_keys or ())
    style_map = styles or {}
    fm, body = split_frontmatter(text)
    if fm is None:
        blocks: list[tuple[str, str]] = []
    else:
        blocks = parse_yaml_blocks(fm)

    new_blocks: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for key, raw in blocks:
        if key in remove:
            continue
        if key in updates:
            val = updates[key]
            seen_keys.add(key)
            if val is None:
                continue
            existing_style = style_map.get(key)
            if existing_style is None and isinstance(val, list):
                existing_style = "block" if "\n" in raw and re.search(r"^\s*-\s+", raw, re.M) else "inline"
            new_blocks.append((key, format_yaml_entry(key, val, style=existing_style or "inline")))
        else:
            new_blocks.append((key, raw))

    for key, val in updates.items():
        if key in seen_keys or key in remove or val is None:
            continue
        new_blocks.append((key, format_yaml_entry(key, val, style=style_map.get(key, "inline"))))

    if not new_blocks:
        return body
    fm_out = "\n".join(raw for _, raw in new_blocks)
    if fm is None:
        sep = "\n" if not body.startswith("\n") else ""
        return f"---\n{fm_out}\n---\n{sep}{body}"
    return f"---\n{fm_out}\n---\n{body}"


# ---------------------------------------------------------------------------
# Math- and code-span-aware link extraction
# ---------------------------------------------------------------------------

def mask_non_link_spans(text: str) -> str:
    """Replace fenced code, inline code, $$...$$, and $...$ spans with spaces of equal length.

    Preserves character offsets so matches in masked text map 1:1 to original text.
    """
    chars = list(text)
    n = len(chars)

    def _blank(start: int, end: int) -> None:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "

    # 1. Fenced code blocks (``` or ~~~)
    for m in re.finditer(r"(?m)^[ \t]*(```+|~~~+)[^\n]*\n.*?\n[ \t]*\1[ \t]*$", text, re.S):
        _blank(m.start(), m.end())

    # 2. Display math $$...$$
    i = 0
    while i < n:
        if chars[i] == "$" and i + 1 < n and chars[i + 1] == "$" and (i == 0 or chars[i - 1] != "\\"):
            j = i + 2
            while j < n - 1:
                if chars[j] == "$" and chars[j + 1] == "$" and chars[j - 1] != "\\":
                    _blank(i, j + 2)
                    i = j + 2
                    break
                j += 1
            else:
                i += 2
        else:
            i += 1

    # 3. Inline code `...`
    i = 0
    while i < n:
        if chars[i] == "`":
            tick_end = i
            while tick_end < n and chars[tick_end] == "`":
                tick_end += 1
            ticks = tick_end - i
            marker = "`" * ticks
            close = "".join(chars).find(marker, tick_end)
            if close != -1:
                _blank(i, close + ticks)
                i = close + ticks
                continue
        i += 1

    # 4. Inline math $...$ (single line, non-empty, not escaped)
    i = 0
    while i < n:
        if chars[i] == "$" and (i == 0 or chars[i - 1] != "\\") and not (i + 1 < n and chars[i + 1] == "$"):
            j = i + 1
            while j < n and chars[j] != "\n":
                if chars[j] == "$" and chars[j - 1] != "\\":
                    if j > i + 1:
                        _blank(i, j + 1)
                    i = j + 1
                    break
                j += 1
            else:
                i += 1
        else:
            i += 1

    return "".join(chars)


@dataclass
class LinkRef:
    raw: str
    target: str
    anchor: str
    alias: str
    is_embed: bool
    is_wiki: bool
    source_zone: str  # "body" | "yaml:<key>" | "canvas:file" | "canvas:text"
    start: int = -1
    end: int = -1


def _parse_wiki_inner(inner: str) -> tuple[str, str, str]:
    target_part, _, alias = inner.partition("|")
    target_path, _, anchor = target_part.partition("#")
    return target_path.strip(), anchor.strip(), alias.strip()


def _parse_md_dest(raw_dest: str) -> tuple[str, str]:
    dest = raw_dest.strip()
    if dest.startswith("<") and ">" in dest:
        dest = dest[1:dest.index(">")].strip()
    else:
        # Strip optional markdown title: (path "title")
        dest = re.split(r'\s+(?=["\'])', dest, maxsplit=1)[0].strip()
    target_path, _, anchor = dest.partition("#")
    return target_path.strip(), anchor.strip()


def extract_body_links(body: str, zone: str = "body") -> list[LinkRef]:
    """Extract Markdown and Wikilink references from prose, skipping math and code spans."""
    masked = mask_non_link_spans(body)
    refs: list[LinkRef] = []

    for m in WIKI_LINK_RE.finditer(masked):
        orig = body[m.start():m.end()]
        om = WIKI_LINK_RE.match(orig)
        if not om:
            continue
        t_path, anchor, alias = _parse_wiki_inner(om.group(2))
        refs.append(
            LinkRef(
                raw=orig,
                target=t_path,
                anchor=anchor,
                alias=alias,
                is_embed=bool(om.group(1)),
                is_wiki=True,
                source_zone=zone,
                start=m.start(),
                end=m.end(),
            )
        )

    for m in MD_LINK_RE.finditer(masked):
        orig = body[m.start():m.end()]
        om = MD_LINK_RE.match(orig)
        if not om:
            continue
        t_path, anchor = _parse_md_dest(om.group(3))
        refs.append(
            LinkRef(
                raw=orig,
                target=t_path,
                anchor=anchor,
                alias=om.group(2),
                is_embed=bool(om.group(1)),
                is_wiki=False,
                source_zone=zone,
                start=m.start(),
                end=m.end(),
            )
        )
    refs.sort(key=lambda r: r.start)
    return refs


def set_yaml_property(text: str, key: str, value: Any, style: str = "block") -> str:
    """Update or insert a single YAML property while preserving all other keys and body verbatim."""
    fm, body = split_frontmatter(text)
    entry = format_yaml_entry(key, value, style=style)
    if fm is None:
        return f"---\n{entry}\n---\n{text}"
    blocks = parse_yaml_blocks(fm)
    replaced = False
    new_blocks: list[tuple[str, str]] = []
    backlinks: list[tuple[str, str]] = []
    for k, raw in blocks:
        if k in MANAGED_BACKLINK_KEYS:
            backlinks.append((k, raw))
            continue
        if k == key:
            new_blocks.append((key, entry))
            replaced = True
        else:
            new_blocks.append((k, raw))
    if not replaced:
        new_blocks.append((key, entry))
    out_fm = "\n".join(raw for _, raw in (new_blocks + backlinks))
    return f"---\n{out_fm}\n---\n{body}"


def extract_yaml_links(
    fm_text: str | None,
    exclude_keys: set[str] | frozenset[str] = MANAGED_BACKLINK_KEYS,
) -> list[LinkRef]:
    """Extract Wikilinks from YAML frontmatter while skipping managed backlink keys."""
    if not fm_text:
        return []
    refs: list[LinkRef] = []
    for key, raw in parse_yaml_blocks(fm_text):
        if not key or key in exclude_keys:
            continue
        for m in WIKI_LINK_RE.finditer(raw):
            t_path, anchor, alias = _parse_wiki_inner(m.group(2))
            refs.append(
                LinkRef(
                    raw=m.group(0),
                    target=t_path,
                    anchor=anchor,
                    alias=alias,
                    is_embed=bool(m.group(1)),
                    is_wiki=True,
                    source_zone=f"yaml:{key}",
                )
            )
    return refs


def extract_canvas_links(canvas_data: dict[str, Any]) -> list[tuple[str, LinkRef]]:
    """Return list of (node_id, LinkRef) from a parsed Obsidian Canvas JSON dict."""
    results: list[tuple[str, LinkRef]] = []
    for node in canvas_data.get("nodes", []):
        nid = str(node.get("id", ""))
        ntype = node.get("type")
        if ntype == "file" and node.get("file"):
            file_val = str(node["file"]).strip()
            t_path, _, anchor = file_val.partition("#")
            results.append(
                (
                    nid,
                    LinkRef(
                        raw=file_val,
                        target=t_path,
                        anchor=anchor,
                        alias="",
                        is_embed=False,
                        is_wiki=True,
                        source_zone="canvas:file",
                    ),
                )
            )
        elif ntype == "text" and node.get("text"):
            for ref in extract_body_links(str(node["text"]), zone="canvas:text"):
                results.append((nid, ref))
    return results


def extract_headings(body: str) -> set[str]:
    """Extract normalized Markdown heading titles for anchor validation."""
    masked = mask_non_link_spans(body)
    headings: set[str] = set()
    for m in re.finditer(r"(?m)^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", masked):
        orig_line = body[m.start():m.end()]
        hm = re.match(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", orig_line)
        if hm:
            h = hm.group(1).strip()
            headings.add(h)
            headings.add(re.sub(r"\s+", " ", h))
    headings.update("^" + m[1] for m in re.finditer(r"(?m)(?:^|[ \t])\^([A-Za-z0-9-]+)[ \t]*$", masked))
    return headings


# ---------------------------------------------------------------------------
# KaTeX & v2 hygiene validators
# ---------------------------------------------------------------------------

def validate_katex(text: str) -> list[str]:
    """Check balanced $ / $$, no inline \\tag{}, and balanced TeX braces."""
    issues: list[str] = []
    # Strip fenced code and inline code first
    cleaned = re.sub(r"(?ms)^[ \t]*(```+|~~~+)[^\n]*\n.*?\n[ \t]*\1[ \t]*$", "", text)
    cleaned = re.sub(r"`[^`\n]+`", "", cleaned)

    # Check display math $$ pairing
    display_positions = [m.start() for m in re.finditer(r"(?<!\\)\$\$", cleaned)]
    if len(display_positions) % 2 != 0:
        issues.append("unbalanced_display_math")
        return issues

    math_segments: list[tuple[bool, str]] = []
    without_display = []
    last = 0
    for idx in range(0, len(display_positions), 2):
        s, e = display_positions[idx], display_positions[idx + 1]
        without_display.append(cleaned[last:s])
        math_segments.append((True, cleaned[s + 2:e]))
        last = e + 2
    without_display.append(cleaned[last:])
    rem = "".join(without_display)

    # Check inline math $ per line
    for line in rem.splitlines():
        positions = [m.start() for m in re.finditer(r"(?<!\\)\$", line)]
        if len(positions) % 2 != 0:
            issues.append("unbalanced_inline_math")
            break
        for idx in range(0, len(positions), 2):
            seg = line[positions[idx] + 1:positions[idx + 1]]
            math_segments.append((False, seg))
            if r"\tag{" in seg:
                issues.append("inline_math_tag_forbidden")

    # Check brace balance inside math segments
    for _, seg in math_segments:
        depth = 0
        i = 0
        while i < len(seg):
            ch = seg[i]
            if ch == "\\" and i + 1 < len(seg):
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    break
            i += 1
        if depth != 0:
            issues.append("unbalanced_tex_braces")
            break

    return sorted(set(issues))


# ---------------------------------------------------------------------------
# Vault Index & Link Resolution
# ---------------------------------------------------------------------------

def category_of(mathmap_rel: str) -> str:
    """Return top-level KnowledgeGraph/Mathmap category for a path relative to content root."""
    parts = Path(mathmap_rel).parts
    if not parts:
        return "(root)"
    if len(parts) >= 2 and parts[0] == "习题" and parts[1] == "解析":
        return "习题/解析"
    if len(parts) >= 2 and parts[0] in {"讲解性知识点", "知识点"} and parts[1] == "多源讲解":
        return "讲解性知识点/多源讲解"
    if len(parts) == 1:
        return "(root)"
    return parts[0]


EXPLANATORY_KP_CATEGORIES: frozenset[str] = frozenset({"知识点", "讲解性知识点"})


def is_explanatory_kp_category(cat: str) -> bool:
    """Return True for canonical explanatory knowledge categories (legacy & KnowledgeGraph)."""
    return cat in EXPLANATORY_KP_CATEGORIES


def resolve_kp_folder(mathmap_root: Path) -> str:
    """Resolve active explanatory knowledge directory name under content root."""
    return "讲解性知识点" if (mathmap_root / "讲解性知识点").is_dir() else "知识点"


def canvas_level_rank(mathmap_rel: str) -> tuple[int, str]:
    if mathmap_rel in (MATH_VIEW_MASTER, "mathmap.canvas", "canvas/miaomathmap.canvas", "canvas/miaophysicsmap.canvas"):
        return (0, mathmap_rel)
    parts = canvas_parts(mathmap_rel)
    if len(parts) >= 2 and parts[0] == "canvas":
        return (CANVAS_LEVEL_ORDER.get(parts[1], 50), mathmap_rel)
    return (99, mathmap_rel)


def sort_key_for_rel(mathmap_rel: str) -> tuple[int, int, str]:
    cat = category_of(mathmap_rel)
    if mathmap_rel.endswith(".canvas"):
        lvl, path = canvas_level_rank(mathmap_rel)
        return (CATEGORY_ORDER.get("canvas", 110), lvl, path)
    return (CATEGORY_ORDER.get(cat, 999), 0, mathmap_rel)


def is_forbidden_canvas_target(mathmap_rel: str) -> bool:
    """Enforce AGENTS.md Canvas Asset Boundary."""
    low = mathmap_rel.lower()
    for tok in CANVAS_FORBIDDEN_TOKENS:
        if tok.lower() in low:
            return True
    return False


@dataclass
class ResolvedTarget:
    status: str  # "md" | "canvas" | "asset" | "provenance" | "external" | "anchor_only" | "broken"
    rel_to_mathmap: str | None = None
    abs_path: Path | None = None
    anchor: str = ""
    raw_target: str = ""


class VaultIndex:
    """In-memory read-only index of a Mathmap vault."""

    def __init__(self, vault: Path, output_dir: str = "Mathmap") -> None:
        self.vault = vault.resolve()
        output_dir = content_directory(self.vault, output_dir)
        self.output_dir = output_dir
        self.mathmap_root = self.vault / output_dir
        self.linker_dir = self.mathmap_root / linker_state_dir_name(self.vault, output_dir)

        self.md_rels: set[str] = set()
        self.canvas_rels: set[str] = set()
        self.md_by_stem: dict[str, list[str]] = {}
        self.canvas_by_stem: dict[str, list[str]] = {}
        self.id_to_rel: dict[str, str] = {}
        self.rel_to_id: dict[str, str] = {}
        self.concept_ownership: dict[str, list[dict[str, Any]]] = {}
        self.focus_ownership: dict[str, dict[str, Any]] = {}
        self.article_reviews: dict[str, dict[str, Any]] = {}
        self._headings_cache: dict[str, set[str]] = {}

        self._scan()

    def _scan(self) -> None:
        if not self.mathmap_root.is_dir():
            return
        for dp, dn, fn in os.walk(self.mathmap_root):
            dn[:] = sorted(d for d in dn if not d.startswith(".") and d != "attachments")
            for f in sorted(fn):
                full = Path(dp) / f
                rel = full.relative_to(self.mathmap_root).as_posix()
                if f.endswith(".md"):
                    self.md_rels.add(rel)
                    self.md_by_stem.setdefault(full.stem, []).append(rel)
                elif f.endswith(".canvas"):
                    self.canvas_rels.add(rel)
                    self.canvas_by_stem.setdefault(full.stem, []).append(rel)

        # Load concept-ownership/*.json if present
        co_dir = self.linker_dir / "concept-ownership"
        if co_dir.is_dir():
            for jf in sorted(co_dir.glob("*.json")):
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    kid = str(data.get("knowledge_id") or jf.stem)
                    concepts = data.get("concepts", [])
                    if isinstance(concepts, list):
                        self.concept_ownership[kid] = concepts
                    focus = data.get("focus")
                    if isinstance(focus, dict) and focus.get("path"):
                        self.focus_ownership[kid] = focus
                except Exception:
                    continue

        # Load article-reviews/*.json (authoritative v2 finalization records take precedence)
        ar_dir = self.linker_dir / "article-reviews"
        if ar_dir.is_dir():
            for jf in sorted(ar_dir.glob("*.json")):
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    kid = str(data.get("knowledge_id") or jf.stem)
                    self.article_reviews[kid] = data
                    focus = data.get("focus")
                    if isinstance(focus, dict) and focus.get("path"):
                        self.focus_ownership[kid] = focus
                    concepts = data.get("concepts")
                    if isinstance(concepts, list) and concepts:
                        self.concept_ownership[kid] = concepts
                except Exception:
                    continue

    def load_atom_ids(self) -> None:
        """Index id <-> rel_to_mathmap across atom and organizer folders."""
        if self.id_to_rel:
            return
        for rel in sorted(self.md_rels):
            p = self.mathmap_root / rel
            try:
                with p.open("r", encoding="utf-8", errors="ignore") as f:
                    first = f.readline()
                    if first.strip() != "---":
                        continue
                    for _ in range(30):
                        line = f.readline()
                        if not line or line.strip() == "---":
                            break
                        if line.startswith("id:"):
                            aid = line[3:].strip().strip('"').strip("'")
                            if aid:
                                self.id_to_rel[aid] = rel
                                self.rel_to_id[rel] = aid
                            break
            except Exception:
                continue

    def get_headings(self, rel_to_mathmap: str) -> set[str]:
        if rel_to_mathmap not in self._headings_cache:
            p = self.mathmap_root / rel_to_mathmap
            try:
                _, body = split_frontmatter(p.read_text(encoding="utf-8"))
                self._headings_cache[rel_to_mathmap] = extract_headings(body)
            except Exception:
                self._headings_cache[rel_to_mathmap] = set()
        return self._headings_cache[rel_to_mathmap]

    def resolve_link(self, src_abs: Path, ref: LinkRef) -> ResolvedTarget:
        raw = ref.target.strip()
        decoded_anchor = unquote(ref.anchor).strip()
        if not raw:
            if decoded_anchor:
                return ResolvedTarget(status="anchor_only", anchor=decoded_anchor, raw_target=ref.raw)
            return ResolvedTarget(status="external", raw_target=ref.raw)
        if raw.startswith(("http://", "https://", "mailto:", "obsidian://", "file://")):
            return ResolvedTarget(status="external", raw_target=raw)

        decoded = unquote(raw).strip()
        if not decoded:
            return ResolvedTarget(status="external", raw_target=raw)

        suffix = Path(decoded).suffix.lower()

        if ref.is_wiki:
            cand = decoded
            if cand.startswith(f"{self.output_dir}/"):
                cand = cand[len(self.output_dir) + 1:]
            cand = cand.lstrip("/")

            # Direct match
            if cand in self.md_rels:
                return ResolvedTarget("md", cand, self.mathmap_root / cand, decoded_anchor, raw)
            if cand in self.canvas_rels:
                return ResolvedTarget("canvas", cand, self.mathmap_root / cand, decoded_anchor, raw)

            # Append .md / .canvas even when filename contains decimal numbers (e.g. `习题2.1`)
            if not cand.endswith((".md", ".canvas")):
                if f"{cand}.md" in self.md_rels:
                    r = f"{cand}.md"
                    return ResolvedTarget("md", r, self.mathmap_root / r, decoded_anchor, raw)
                if f"{cand}.canvas" in self.canvas_rels:
                    r = f"{cand}.canvas"
                    return ResolvedTarget("canvas", r, self.mathmap_root / r, decoded_anchor, raw)

            # Unique stem resolution (Obsidian shortest-path wikilink)
            stem = Path(cand).stem if suffix in (".md", ".canvas") else cand
            if "/" not in cand:
                if suffix == ".canvas":
                    cands = self.canvas_by_stem.get(stem, [])
                    if len(cands) == 1:
                        return ResolvedTarget("canvas", cands[0], self.mathmap_root / cands[0], decoded_anchor, raw)
                else:
                    cands = self.md_by_stem.get(stem, [])
                    if len(cands) == 1:
                        return ResolvedTarget("md", cands[0], self.mathmap_root / cands[0], decoded_anchor, raw)

            # Non-md file inside Mathmap or vault
            for base in (self.mathmap_root, self.vault):
                p = (base / cand).resolve()
                if p.is_file():
                    st = "asset" if p.suffix.lower() in ASSET_EXTENSIONS else "provenance"
                    rel = p.relative_to(self.mathmap_root).as_posix() if p.is_relative_to(self.mathmap_root) else None
                    return ResolvedTarget(st, rel, p, decoded_anchor, raw)

            return ResolvedTarget("broken", cand, None, decoded_anchor, raw)

        # Standard Markdown relative link
        resolved_abs = (src_abs.parent / decoded).resolve()
        if not resolved_abs.exists() and not decoded.endswith((".md", ".canvas")):
            cand_md = Path(str(resolved_abs) + ".md")
            cand_canvas = Path(str(resolved_abs) + ".canvas")
            if cand_md.is_file():
                resolved_abs = cand_md
            elif cand_canvas.is_file():
                resolved_abs = cand_canvas

        if resolved_abs.is_relative_to(self.mathmap_root):
            rel = resolved_abs.relative_to(self.mathmap_root).as_posix()
            if rel in self.md_rels:
                return ResolvedTarget("md", rel, resolved_abs, decoded_anchor, raw)
            if rel in self.canvas_rels:
                return ResolvedTarget("canvas", rel, resolved_abs, decoded_anchor, raw)
            if resolved_abs.is_file():
                if resolved_abs.suffix.lower() in ASSET_EXTENSIONS:
                    return ResolvedTarget("asset", rel, resolved_abs, decoded_anchor, raw)
                if resolved_abs.suffix.lower() in PROVENANCE_EXTENSIONS or ".mathmap-linker/" in rel:
                    return ResolvedTarget("provenance", rel, resolved_abs, decoded_anchor, raw)
                return ResolvedTarget("asset", rel, resolved_abs, decoded_anchor, raw)
            return ResolvedTarget("broken", rel, resolved_abs, decoded_anchor, raw)

        # Relative link resolving inside vault (outside Mathmap/, e.g. source textbooks)
        if resolved_abs.is_relative_to(self.vault):
            if resolved_abs.is_file():
                st = "asset" if resolved_abs.suffix.lower() in ASSET_EXTENSIONS else "provenance"
                return ResolvedTarget(st, None, resolved_abs, decoded_anchor, raw)
            return ResolvedTarget("broken", decoded, resolved_abs, decoded_anchor, raw)

        return ResolvedTarget("broken", decoded, resolved_abs, decoded_anchor, raw)

    def to_wikilink(self, rel_to_mathmap: str, with_ext: bool = True, alias: str | None = None) -> str:
        target = f"{self.output_dir}/{rel_to_mathmap}"
        if not with_ext and target.endswith(".md"):
            target = target[:-3]
        if alias is not None:
            return f"[[{target}|{alias}]]"
        return f"[[{target}]]"

    def to_rel_markdown_href(self, from_abs: Path, to_rel_mathmap: str) -> str:
        to_abs = self.mathmap_root / to_rel_mathmap
        rel = os.path.relpath(to_abs, from_abs.parent).replace(os.sep, "/")
        return quote(rel, safe="/.-_#")


# ---------------------------------------------------------------------------
# Git safety gate & Transactional backup / registry sync
# ---------------------------------------------------------------------------

def git_porcelain_snapshot(repo_root: Path) -> dict[str, str]:
    """Return {path: status_code} from `git status --porcelain`."""
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(repo_root), "status", "--porcelain", "-uall"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return {}
    if proc.returncode != 0:
        return {}
    snap: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        code = line[:2]
        path = line[3:].strip()
        if path.startswith('"') and path.endswith('"'):
            path = path[1:-1]
        snap[path] = code
    return snap


def find_unexpected_deletions(
    before: dict[str, str],
    after: dict[str, str],
    allowed_deletes: set[str] | None = None,
) -> list[str]:
    """Return paths that transitioned into a deleted Git state without authorization."""
    allowed = allowed_deletes or set()
    unexpected: list[str] = []
    for path, code in after.items():
        is_del = "D" in code
        was_del = "D" in before.get(path, "")
        if is_del and not was_del and path not in allowed:
            unexpected.append(path)
    return sorted(unexpected)


@dataclass
class TransactionRecord:
    modified: dict[Path, bytes | None] = field(default_factory=dict)  # None = newly created
    pre_hashes_vault_rel: dict[str, str] = field(default_factory=dict)
    post_hashes_vault_rel: dict[str, str] = field(default_factory=dict)


class TransactionManager:
    """Backup-backed atomic multi-file writer with rollback and .mathmap-linker sync."""

    def __init__(self, vault: Path, backup_dir: Path, output_dir: str = "Mathmap") -> None:
        self.vault = vault.resolve()
        output_dir = content_directory(self.vault, output_dir)
        self.backup_dir = backup_dir.resolve()
        self.output_dir = output_dir
        self.linker_dir = self.vault / output_dir / linker_state_dir_name(self.vault, output_dir)
        self.record = TransactionRecord()
        self._git_before = git_porcelain_snapshot(self.vault)

    def _vault_rel(self, path: Path) -> str:
        return path.resolve().relative_to(self.vault).as_posix()

    def backup_file(self, path: Path) -> None:
        abs_p = path.resolve()
        if abs_p in self.record.modified:
            return
        if abs_p.is_file():
            raw = abs_p.read_bytes()
            self.record.modified[abs_p] = raw
            vrel = self._vault_rel(abs_p)
            self.record.pre_hashes_vault_rel[vrel] = sha256_bytes(raw)
            dst = self.backup_dir / vrel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(abs_p, dst)
        else:
            self.record.modified[abs_p] = None

    def write_text(self, path: Path, content: str) -> None:
        abs_p = path.resolve()
        self.backup_file(abs_p)
        data = content.encode("utf-8")
        atomic_write_bytes(abs_p, data)
        self.record.post_hashes_vault_rel[self._vault_rel(abs_p)] = sha256_bytes(data)

    def delete_file(self, path: Path) -> None:
        abs_p = path.resolve()
        self.backup_file(abs_p)
        if abs_p.is_file():
            abs_p.unlink()

    def rollback(self) -> None:
        for abs_p, orig in reversed(list(self.record.modified.items())):
            if orig is None:
                if abs_p.is_file():
                    abs_p.unlink()
            else:
                atomic_write_bytes(abs_p, orig)

    def sync_registries(self, sync_contributions: bool = True) -> dict[str, int]:
        """Synchronize import-registry.json, canvas-registry.json, and knowledge-contributions.json.

        Only updates hash entries whose pre-write SHA256 matched the registered SHA256
        so external manual edits or unverified drift are never masked.
        """
        counts = {
            "import_registry_updated": 0,
            "canvas_registry_updated": 0,
            "contributions_updated": 0,
            "source_manifest_updated": 0,
        }

        # 1. knowledge-contributions.json (update base/rendered_sha256 before hashing final files)
        contrib_path = self.linker_dir / "knowledge-contributions.json"
        if sync_contributions and contrib_path.is_file():
            cdata = json.loads(contrib_path.read_text(encoding="utf-8"))
            pages = cdata.get("pages", {})
            changed = False
            for vrel, new_hash in list(self.record.post_hashes_vault_rel.items()):
                if vrel not in pages:
                    continue
                entry = pages[vrel]
                pre_hash = self.record.pre_hashes_vault_rel.get(vrel)
                if entry.get("rendered_sha256") != pre_hash:
                    continue
                full_text = (self.vault / vrel).read_text(encoding="utf-8")
                # Re-derive base by stripping managed contribution blocks
                base_text = CONTRIB_BLOCK_RE.sub("", full_text).rstrip() + "\n"
                entry["base"] = base_text
                entry["base_sha256"] = sha256_text(base_text)
                entry["rendered_sha256"] = new_hash
                counts["contributions_updated"] += 1
                changed = True
            if changed:
                self.write_text(contrib_path, json.dumps(cdata, ensure_ascii=False, indent=2) + "\n")

        # 2. canvas-registry.json
        creg_path = self.linker_dir / "canvas-registry.json"
        if creg_path.is_file():
            crdata = json.loads(creg_path.read_text(encoding="utf-8"))
            cfiles = crdata.get("files", {})
            changed = False
            for vrel, new_hash in list(self.record.post_hashes_vault_rel.items()):
                if not vrel.endswith(".canvas") or vrel not in cfiles:
                    continue
                pre_hash = self.record.pre_hashes_vault_rel.get(vrel)
                if cfiles.get(vrel) == pre_hash:
                    cfiles[vrel] = new_hash
                    counts["canvas_registry_updated"] += 1
                    changed = True
            if changed:
                self.write_text(creg_path, json.dumps(crdata, ensure_ascii=False, indent=2) + "\n")

        counts["source_manifest_updated"] += self.sync_cardification_provenance()

        # 3. import-registry.json
        ireg_path = self.linker_dir / "import-registry.json"
        if ireg_path.is_file():
            irdata = json.loads(ireg_path.read_text(encoding="utf-8"))
            ifiles = irdata.get("files", {})
            changed = False
            verified_hashes = {}
            for vrel, new_hash in list(self.record.post_hashes_vault_rel.items()):
                if vrel == self._vault_rel(ireg_path):
                    continue
                if vrel in ifiles:
                    pre_hash = self.record.pre_hashes_vault_rel.get(vrel)
                    if ifiles.get(vrel) == pre_hash:
                        ifiles[vrel] = new_hash
                        verified_hashes[vrel] = (pre_hash, new_hash)
                        counts["import_registry_updated"] += 1
                        changed = True
            if changed:
                counts["source_manifest_updated"] += self._sync_source_manifest_backlink_hashes(verified_hashes, ifiles)
                self.write_text(ireg_path, json.dumps(irdata, ensure_ascii=False, indent=2) + "\n")

        return counts

    def sync_cardification_provenance(self) -> int:
        # Cardification uses a provenance manifest even in vaults without import-registry.json.
        provenance = self.linker_dir / "provenance-manifest.json"
        if provenance.is_file() and self.output_dir == "KnowledgeGraph":
            manifest = json.loads(provenance.read_bytes())
            verified, owners = {}, {}
            for vrel, digest in self.record.post_hashes_vault_rel.items():
                entry = manifest.get("files", {}).get(vrel)
                before = self.record.pre_hashes_vault_rel.get(vrel)
                if (not before or not isinstance(entry, dict) or entry.get("sha256") != before
                        or entry.get("source_format") != "book-cardification-v2"):
                    continue
                verified[vrel] = (before, digest)
                owners[vrel] = entry.get("source_id")
                entry["sha256"] = digest
            if verified:
                count = self._sync_source_manifest_backlink_hashes(verified, {}, owners)
                self.write_text(provenance, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
                return count
        return 0

    def _sync_source_manifest_backlink_hashes(self, verified_hashes: dict[str, tuple[str, str]],
                                             registered: dict[str, str], owners=None) -> int:
        """Refresh Book lesson/view hashes only for verified backlink-only transaction changes."""
        documents: dict[Path, dict[str, Any]] = {}
        changed: set[Path] = set()
        count = 0
        for path, (before_hash, after_hash) in verified_hashes.items():
            if not path.startswith(f"{self.output_dir}/知识串联/") or not path.endswith(".md"):
                continue
            absolute = (self.vault / path).resolve()
            before = self.record.modified.get(absolute)
            after = absolute.read_bytes()
            if before is None or sha256_bytes(before) != before_hash or sha256_bytes(after) != after_hash:
                continue
            before_text, after_text = before.decode("utf-8"), after.decode("utf-8")
            if split_frontmatter(before_text)[1] != split_frontmatter(after_text)[1]:
                continue
            old_meta, new_meta = get_yaml_map(before_text), get_yaml_map(after_text)
            old_static = {k: value for k, value in old_meta.items() if k not in MANAGED_BACKLINK_KEYS}
            new_static = {k: value for k, value in new_meta.items() if k not in MANAGED_BACKLINK_KEYS}
            if old_static != new_static:
                continue
            sid = owners.get(path) if owners is not None else new_meta.get("source_id")
            role = new_meta.get("organizer_role")
            collection = {"lesson-unit": "active_lessons", "source-exposition-view": "exposition_views"}.get(role)
            if not collection or not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
                continue
            record_path = self.linker_dir / "sources" / (sid + ".json")
            if not record_path.is_file() or record_path.is_symlink():
                continue
            record_key = self._vault_rel(record_path)
            if record_key in registered and registered[record_key] != sha256_bytes(record_path.read_bytes()):
                continue
            if record_path not in documents:
                documents[record_path] = json.loads(record_path.read_text(encoding="utf-8"))
            record = documents[record_path]
            expected_format = "book-cardification-v2" if owners is not None else "book-chunks-v2"
            if (record.get("source_id") != sid or record.get("source_format") != expected_format
                    or path not in record.get("local_to_global_paths", {}).values()):
                continue
            entries = [entry for entry in record.get(collection, []) if entry.get("path") == path]
            if len(entries) != 1 or entries[0].get("sha256") != before_hash:
                continue
            entries[0]["sha256"] = after_hash
            changed.add(record_path)
            count += 1

        for path in sorted(changed):
            payload = json.dumps(documents[path], ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            self.write_text(path, payload)
            key = self._vault_rel(path)
            if key in registered:
                registered[key] = sha256_text(payload)
        return count

    def verify_git_safety(self, allowed_deletes: set[str] | None = None) -> list[str]:
        after = git_porcelain_snapshot(self.vault)
        return find_unexpected_deletions(self._git_before, after, allowed_deletes=allowed_deletes)


def registered_whole_source_knowledge_ids(
    index: VaultIndex, rel: str, metadata: dict[str, Any], text: str
) -> list[str] | None:
    """Resolve the retrieval IDs of an intact, registered whole-text reading unit."""
    sid = metadata.get("source_id")
    key = metadata.get("source_organizer_key")
    if (metadata.get("organizer_role") != "lesson-unit"
            or metadata.get("presentation") != "whole-source"
            or not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", sid)
            or not isinstance(key, str) or not key):
        return None

    record_path = index.linker_dir / "sources" / (sid + ".json")
    if not record_path.is_file():
        return None
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if record.get("source_format") != "book-chunks-v2" or record.get("source_id") != sid:
        return None

    target = f"{index.output_dir}/{rel}"
    active = [item for item in record.get("active_lessons", []) if item.get("path") == target]
    if len(active) != 1 or active[0].get("sha256") != sha256_text(text):
        return None
    paths = record.get("local_to_global_paths", {})
    lessons = [
        item for item in record.get("lessons", [])
        if paths.get(item.get("path")) == target and item.get("lesson_key") == key
    ]
    if len(lessons) != 1:
        return None
    lesson = lessons[0]
    if (lesson.get("presentation") != "whole-source" or lesson.get("is_extension") is not True
            or lesson.get("section") is not None or lesson.get("teaching_sequence") != []
            or lesson.get("title") != metadata.get("title")):
        return None
    local_ids = lesson.get("knowledge_local_ids")
    # The common hierarchy contract gives whole readings their own source coverage;
    # they need no fabricated K, and their original column names remain unchanged.
    if (record.get("layout_contract") == "hierarchical-v1" and local_ids == []
            and metadata.get("unit_role") == "reading" and metadata.get("canvas_eligible") is False):
        return []
    if not str(lesson.get("title", "")).startswith("阅读与思考"):
        return None
    if not isinstance(local_ids, list) or not local_ids:
        return None
    units = record.get("units", {})
    global_ids = record.get("local_to_global_ids", {})
    index.load_atom_ids()
    result = []
    for local_id in local_ids:
        if not isinstance(local_id, str):
            return None
        unit = units.get(local_id, {})
        kid = global_ids.get(local_id)
        parent = index.id_to_rel.get(kid)
        if (not kid or kid in result or unit.get("kind") != "knowledge"
                or unit.get("global_id") != kid or not parent
                or not is_explanatory_kp_category(category_of(parent))
                or unit.get("destination") != f"{index.output_dir}/{parent}"):
            return None
        result.append(kid)
    return result


def path_in_scope(mathmap_rel: str, scopes: list[str] | None, output_dir: str = "Mathmap") -> bool:
    """Return True if mathmap_rel falls within any normalized scope prefix."""
    if not scopes:
        return True
    norm_rel = mathmap_rel.strip("/")
    for sc in scopes:
        s = sc.strip().strip("/")
        if s.startswith(f"{output_dir}/"):
            s = s[len(output_dir) + 1:]
        if not s or s == "." or s == output_dir:
            return True
        if norm_rel == s or norm_rel.startswith(s + "/"):
            return True
    return False
