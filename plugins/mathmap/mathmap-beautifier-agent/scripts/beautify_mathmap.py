#!/usr/bin/env python3
"""Native Mathmap 11-directory transactional Markdown beautifier (Agent 5, opt-in after Gate 3).

Design invariants:
- Strictly READ-ONLY on `知识串联/`, `题型/`, `组织层/`, `canvas/`, `mathmap.canvas`, `索引.md`,
  `.mathmap-linker/` (except explicit `--sync-registry` hash updates), YAML frontmatter, and
  external contribution blocks (`<!-- BEGIN mathmap-knowledge-contribution:... -->`).
- Preserves Mathmap v2 atom contracts:
  * `概念或公式/重点/重点-*.md`: single-line / single-formula only (never wrapped in Callouts).
  * `习题/Q*.md`: preserves trailing `![](解析/A*.md)` embeds untouched at top level; beautifies stem only.
  * `习题/解析/A*.md`: preserves outer `> [!faq]- <source>` callout wrapper; beautifies inner solution safely.
  * `知识点/`, `问题袋/`, `概念或公式/{概念,公式}/`, `约定与规定/`, `小提示/`: theme-aware typography
    (`minimal-callout`, `minimal-clean`, `rich-callout`) with zero new `#`/`##` headings on single-source notes.
- Default mode is `--dry-run`; writes require `--apply --backup <dir>` with atomic rollback & Git deletion audit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from beautify_core import (
    DEFAULT_THEME,
    INLINE_SUCCESS_RE,
    LEADING_TAG_SUBPART_RE,
    NESTED_SUCCESS_RE,
    NESTED_TIP_RE,
    THEMES,
    atomic_write,
    beautify_markdown_text,
    check_note_invariants,
    convert_genuine_footnotes,
    detect_source_warnings,
    ensure_block_blank_lines,
    extract_image_destinations,
    extract_link_destinations,
    extract_wikilinks,
    format_images_in_lines,
    normalize_inline_double_dollar_in_line,
    normalized_content_tokens,
    repair_spaced_digits_in_math,
    sha256_text,
    split_frontmatter,
    split_jammed_subparts_and_choices,
    valid_quoted_callouts,
)

CONTRIB_BLOCK_RE = re.compile(
    r"(<!--\s*BEGIN\s+mathmap-knowledge-contribution:[^>]+-->[\s\S]*?<!--\s*END\s+mathmap-knowledge-contribution:[^>]+-->)"
)
MD_LINK_RE = re.compile(r"(!?)\[([^\]]*)\]\(([^)\n]+)\)")
WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\]\n]+)\]\]")
ANSWER_EMBED_LINE_RE = re.compile(r"^\s*!\[\]\((?:[^)\n]*/)?解析/[^)\n]+\.md\)\s*$")
FAQ_HEADER_RE = re.compile(r"^> \[!faq\]-\s*(.*)$")
H2_SOURCE_RE = re.compile(r"^## .+$")
H1_OR_H2_RE = re.compile(r"^\s*#{1,2}\s+")

BEAUTIFIABLE_TOP_DIRS = ("知识点", "问题袋", "概念或公式", "约定与规定", "小提示", "习题")
FORBIDDEN_TOP_DIRS = ("知识串联", "题型", "组织层", "canvas", "公式总结", "问题归类")


def validate_katex(text: str) -> list[str]:
    """Validate balanced display/inline math, TeX braces, and prohibit inline \\tag{}."""
    issues: list[str] = []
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


def _classify_mathmap_rel(rel: str) -> str | None:
    if not rel.lower().endswith(".md") or "/attachments/" in f"/{rel}":
        return None
    if rel.startswith("概念或公式/重点/"):
        return "focus"
    if rel.startswith("概念或公式/公式/"):
        return "formula"
    if rel.startswith("概念或公式/"):
        return "concept"
    if rel.startswith("习题/解析/"):
        return "answer"
    if rel.startswith("习题/"):
        return "question"
    if rel.startswith("知识点/"):
        return "knowledge"
    if rel.startswith("问题袋/"):
        return "problem"
    if rel.startswith("约定与规定/"):
        return "convention"
    if rel.startswith("小提示/"):
        return "tip"
    return None


def _is_multi_source_body(body: str) -> bool:
    h2_count = sum(1 for ln in body.splitlines() if H2_SOURCE_RE.match(ln.strip()))
    return h2_count >= 2


def _extract_id_from_frontmatter(fm: str) -> str | None:
    m = re.search(r'^id:\s*["\']?([^"\'\n]+)["\']?\s*$', fm, re.MULTILINE)
    return m.group(1).strip() if m else None


def _extract_title_from_frontmatter(fm: str, fallback: str) -> str:
    m = re.search(r'^title:\s*["\']?(.*?)["\']?\s*$', fm, re.MULTILINE)
    return m.group(1).strip() if m and m.group(1).strip() else fallback


def _resolve_md_target(mathmap_root: Path, note_abs: Path, raw_target: str) -> str | None:
    target = unquote(raw_target.strip().strip("<>")).split("#", 1)[0].split("|", 1)[0].strip()
    if not target or urlsplit(target).scheme:
        return None
    cand: Path | None = None
    if target.startswith("Mathmap/"):
        cand = (mathmap_root.parent / target).resolve()
    elif target.startswith(BEAUTIFIABLE_TOP_DIRS) or target.startswith(("题型/", "知识串联/", "组织层/")):
        cand = (mathmap_root / target).resolve()
    else:
        cand = (note_abs.parent / target).resolve()
    if not cand.is_file() and not target.endswith(".md"):
        cand_md = Path(str(cand) + ".md")
        if cand_md.is_file():
            cand = cand_md
    if cand and cand.is_file() and cand.suffix.lower() == ".md" and cand.is_relative_to(mathmap_root):
        return cand.relative_to(mathmap_root).as_posix()
    return None


def _collect_system_atom_closure(
    vault: Path,
    mathmap_root: Path,
    system_name: str,
    chapter_filter: str | None = None,
) -> set[str]:
    """Collect the exact closure of beautifiable atoms belonging to a textbook system (and optional chapter)."""
    seed_files: list[Path] = []
    ks_dir = mathmap_root / "知识串联" / system_name
    if chapter_filter:
        ks_dir = ks_dir / chapter_filter
    if ks_dir.is_dir():
        seed_files.extend(sorted(ks_dir.rglob("*.md")))

    tx_dir = mathmap_root / "题型/按章节分类" / system_name
    if chapter_filter:
        tx_dir = tx_dir / chapter_filter
    if tx_dir.is_dir():
        seed_files.extend(sorted(tx_dir.rglob("*.md")))

    if not chapter_filter:
        org_md = mathmap_root / "组织层" / f"{system_name}.md"
        if org_md.is_file():
            seed_files.append(org_md)

    queue: list[Path] = list(seed_files)
    visited_paths: set[Path] = set(seed_files)
    atoms: set[str] = set()
    kp_ids: set[str] = set()

    while queue:
        cur = queue.pop()
        text = cur.read_text(encoding="utf-8-sig", errors="ignore")
        fm, body = split_frontmatter(text)
        body_clean = CONTRIB_BLOCK_RE.sub("", body)

        # Scan links in body + non-backlink YAML
        refs: list[str] = [m.group(3) for m in MD_LINK_RE.finditer(body_clean)]
        refs.extend(m.group(2) for m in WIKI_LINK_RE.finditer(body_clean))
        for raw_ln in fm.splitlines():
            if raw_ln.strip().startswith(("被引用:", "被题型引用:", "被画布引用:", "canvas:")):
                continue
            refs.extend(m.group(2) for m in WIKI_LINK_RE.finditer(raw_ln))

        for raw_ref in refs:
            rel = _resolve_md_target(mathmap_root, cur, raw_ref)
            if not rel:
                continue
            cat = _classify_mathmap_rel(rel)
            abs_t = mathmap_root / rel
            if cat is not None:
                atoms.add(rel)
                if cat == "knowledge":
                    kid = _extract_id_from_frontmatter(split_frontmatter(abs_t.read_text(encoding="utf-8-sig"))[0])
                    if kid:
                        kp_ids.add(kid)
                if cat in ("knowledge", "question") and abs_t not in visited_paths:
                    visited_paths.add(abs_t)
                    queue.append(abs_t)
            elif rel.startswith("题型/按章节分类/") and abs_t not in visited_paths:
                visited_paths.add(abs_t)
                queue.append(abs_t)

    # Pull owned concepts/formulas/focuses from .mathmap-linker/concept-ownership/<KID>.json
    co_dir = mathmap_root / ".mathmap-linker/concept-ownership"
    if co_dir.is_dir():
        for kid in kp_ids:
            co_path = co_dir / f"{kid}.json"
            if not co_path.is_file():
                continue
            try:
                co = json.loads(co_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            candidates: list[str] = []
            if isinstance(co.get("focus"), dict) and co["focus"].get("path"):
                candidates.append(str(co["focus"]["path"]))
            for item in co.get("concepts", []):
                if isinstance(item, dict) and item.get("path"):
                    candidates.append(str(item["path"]))
            for raw_p in candidates:
                rel = raw_p[len("Mathmap/") :] if raw_p.startswith("Mathmap/") else raw_p
                if (mathmap_root / rel).is_file() and _classify_mathmap_rel(rel) is not None:
                    atoms.add(rel)

    return atoms


def discover_mathmap_targets(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    system_name: str | None = None,
    chapter_filter: str | None = None,
    scopes: list[str] | None = None,
) -> list[dict[str, Any]]:
    vault = vault.expanduser().resolve()
    mathmap_root = (vault / output_dir).resolve()
    if not mathmap_root.is_dir():
        raise FileNotFoundError(f"Mathmap directory not found: {mathmap_root}")

    if system_name:
        allowed_rels: set[str] | None = _collect_system_atom_closure(
            vault, mathmap_root, system_name, chapter_filter=chapter_filter
        )
    else:
        allowed_rels = None

    normalized_scopes: list[str] = []
    for sc in scopes or []:
        s = sc.strip().replace("\\", "/").rstrip("/")
        if s.startswith(f"{output_dir}/"):
            s = s[len(output_dir) + 1 :]
        if s:
            normalized_scopes.append(s)

    targets: list[dict[str, Any]] = []
    for top in BEAUTIFIABLE_TOP_DIRS:
        top_dir = mathmap_root / top
        if not top_dir.is_dir():
            continue
        for md_path in sorted(top_dir.rglob("*.md")):
            rel = md_path.relative_to(mathmap_root).as_posix()
            if any(part.startswith(".") or part == "attachments" for part in md_path.relative_to(mathmap_root).parts):
                continue
            if allowed_rels is not None and rel not in allowed_rels:
                continue
            if normalized_scopes and not any(rel == s or rel.startswith(s + "/") for s in normalized_scopes):
                continue
            kind = _classify_mathmap_rel(rel)
            if kind is None:
                continue
            targets.append({"rel": rel, "kind": kind, "path": md_path})
    return targets


def _beautify_focus_body(body: str, *, repair_spaced_digits: bool = True) -> tuple[str, dict[str, int]]:
    """Focus cards must remain a single concise line or single display formula (never Callout-wrapped)."""
    stats: dict[str, int] = {"repaired_spaced_digits": 0, "normalized_inline_math": 0}
    text = body.strip()
    if not text:
        return "", stats
    if repair_spaced_digits:
        text, cnt = repair_spaced_digits_in_math(text)
        stats["repaired_spaced_digits"] = cnt
    lines = text.splitlines()
    out_lines: list[str] = []
    for ln in lines:
        ln2, c_in = normalize_inline_double_dollar_in_line(ln)
        stats["normalized_inline_math"] += c_in
        out_lines.append(ln2.rstrip())
    return "\n".join(out_lines).strip() + "\n", stats


def _beautify_question_body(
    body: str,
    *,
    theme: str,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> tuple[str, dict[str, int]]:
    """Beautify Mathmap `习题/Q*.md` stem while keeping trailing `![](解析/A*.md)` embeds untouched at top level."""
    lines = body.strip().splitlines()
    embed_lines: list[str] = []
    stem_lines: list[str] = []
    # Separate trailing answer embeds from stem
    for ln in lines:
        if ANSWER_EMBED_LINE_RE.match(ln):
            embed_lines.append(ln.strip())
        else:
            stem_lines.append(ln)
    while stem_lines and not stem_lines[-1].strip():
        stem_lines.pop()

    stem_text = "\n".join(stem_lines).strip()
    stats: dict[str, int] = {
        "repaired_spaced_digits": 0,
        "repaired_tag_subparts": 0,
        "normalized_inline_math": 0,
        "split_subparts": 0,
        "normalized_choices": 0,
        "formatted_images": 0,
    }
    if not stem_text:
        rebuilt = "\n\n".join(embed_lines)
        return (rebuilt + "\n") if rebuilt else "", stats

    if repair_spaced_digits:
        stem_text, c_sp = repair_spaced_digits_in_math(stem_text)
        stats["repaired_spaced_digits"] = c_sp

    work_lines: list[str] = []
    in_dd = False
    for raw in stem_text.splitlines():
        ln = raw.rstrip()
        if not in_dd:
            tag_m = LEADING_TAG_SUBPART_RE.match(ln)
            if tag_m:
                sub_num = tag_m.group(2) or tag_m.group(3)
                ln = f"{tag_m.group(1)}({sub_num}) {tag_m.group(4)}"
                stats["repaired_tag_subparts"] += 1
            ln, c_in = normalize_inline_double_dollar_in_line(ln)
            stats["normalized_inline_math"] += c_in
        if ln.count("$$") % 2 == 1:
            in_dd = not in_dd
        work_lines.append(ln)

    work_lines, c_sub, c_ch = split_jammed_subparts_and_choices(work_lines)
    stats["split_subparts"] = c_sub
    stats["normalized_choices"] = c_ch

    if format_images:
        work_lines, _, c_img = format_images_in_lines(work_lines)
        stats["formatted_images"] = c_img

    compacted = ensure_block_blank_lines(work_lines)
    rendered_stem = "\n".join(compacted).strip()
    if embed_lines:
        rendered = rendered_stem + "\n\n" + "\n\n".join(embed_lines) + "\n"
    else:
        rendered = rendered_stem + "\n"
    return rendered, stats


def _beautify_answer_body(
    body: str,
    *,
    theme: str,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> tuple[str, dict[str, int]]:
    """Beautify Mathmap `习题/解析/A*.md` while strictly preserving outer `> [!faq]- <source>` wrapper."""
    stats: dict[str, int] = {
        "repaired_spaced_digits": 0,
        "repaired_tag_subparts": 0,
        "normalized_inline_math": 0,
        "split_subparts": 0,
        "converted_footnotes": 0,
        "formatted_images": 0,
        "bolded_reasoning_cues": 0,
    }
    stripped = body.strip()
    if not stripped:
        return "", stats

    raw_lines = stripped.splitlines()
    faq_m = FAQ_HEADER_RE.match(raw_lines[0])
    if not faq_m:
        # Non-standard answer body: only apply safe TeX spaced-digit repair
        out_t = stripped
        if repair_spaced_digits:
            out_t, c_sp = repair_spaced_digits_in_math(out_t)
            stats["repaired_spaced_digits"] = c_sp
        return out_t + "\n", stats

    header_line = raw_lines[0].rstrip()
    inner_lines: list[str] = []
    for ln in raw_lines[1:]:
        if ln.startswith("> "):
            inner_lines.append(ln[2:])
        elif ln == ">":
            inner_lines.append("")
        else:
            inner_lines.append(ln)

    inner_text = "\n".join(inner_lines)
    if repair_spaced_digits:
        inner_text, c_sp = repair_spaced_digits_in_math(inner_text)
        stats["repaired_spaced_digits"] = c_sp

    work_lines = inner_text.splitlines()
    work_lines, c_fn = convert_genuine_footnotes(work_lines)
    stats["converted_footnotes"] = c_fn

    cleaned_lines: list[str] = []
    in_dd = False
    for raw in work_lines:
        ln = raw.rstrip()
        if not in_dd:
            tag_m = LEADING_TAG_SUBPART_RE.match(ln)
            if tag_m:
                sub_num = tag_m.group(2) or tag_m.group(3)
                ln = f"{tag_m.group(1)}({sub_num}) {tag_m.group(4)}"
                stats["repaired_tag_subparts"] += 1
            ln, c_in = normalize_inline_double_dollar_in_line(ln)
            stats["normalized_inline_math"] += c_in
        if ln.count("$$") % 2 == 1:
            in_dd = not in_dd
        cleaned_lines.append(ln)

    # Bold leading reasoning labels (`分析：`, `解：`, `证明：`, `答：`) BEFORE subpart splitting for strict idempotency
    styled_lines: list[str] = []
    in_dd = False
    for ln in cleaned_lines:
        if ln.count("$$") % 2 == 1:
            in_dd = not in_dd
            styled_lines.append(ln)
            continue
        if not in_dd and not ln.lstrip().startswith(("**", ">", "#")):
            m_cue = re.match(r"^(分析|思路|解|证明|解答|答)([：:])(.*)$", ln)
            if m_cue:
                label, colon, rest = m_cue.group(1), m_cue.group(2), m_cue.group(3).lstrip()
                ln = f"**{label}{colon}** {rest}" if rest else f"**{label}{colon}**"
                stats["bolded_reasoning_cues"] += 1
        styled_lines.append(ln)

    styled_lines, c_sub, _ = split_jammed_subparts_and_choices(styled_lines)
    stats["split_subparts"] = c_sub

    if format_images:
        styled_lines, _, c_img = format_images_in_lines(styled_lines)
        stats["formatted_images"] = c_img

    compacted = ensure_block_blank_lines(styled_lines)
    while compacted and not compacted[0].strip():
        compacted.pop(0)
    while compacted and not compacted[-1].strip():
        compacted.pop()

    rebuilt = [header_line]
    for ln in compacted:
        rebuilt.append(f"> {ln}" if ln.strip() else ">")
    return "\n".join(rebuilt) + "\n", stats


def _beautify_prose_atom_body(
    body: str,
    *,
    kind: str,
    title: str,
    theme: str,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> tuple[str, dict[str, int]]:
    """Beautify `知识点/`, `问题袋/`, `概念或公式/{概念,公式}/`, `约定与规定/`, `小提示/` bodies."""
    cat_map = {
        "knowledge": "knowledge",
        "problem": "reflection-question",
        "concept": "concept",
        "formula": "formula",
        "convention": "concept",
        "tip": "concept",
    }
    core_cat = cat_map.get(kind, "knowledge")

    # Preserve multi-source `## <source>` headings intact by beautifying each section independently
    if _is_multi_source_body(body):
        sections: list[tuple[str | None, list[str]]] = []
        cur_hdr: str | None = None
        cur_lines: list[str] = []
        for ln in body.splitlines():
            if H2_SOURCE_RE.match(ln.strip()):
                if cur_hdr is not None or any(x.strip() for x in cur_lines):
                    sections.append((cur_hdr, cur_lines))
                cur_hdr = ln.strip()
                cur_lines = []
            else:
                cur_lines.append(ln)
        if cur_hdr is not None or any(x.strip() for x in cur_lines):
            sections.append((cur_hdr, cur_lines))

        rendered_parts: list[str] = []
        merged_stats: Counter[str] = Counter()
        for hdr, sec_lines in sections:
            sec_text = "\n".join(sec_lines).strip()
            if sec_text:
                out_sec, st = beautify_markdown_text(
                    sec_text + "\n",
                    category=core_cat,
                    node_title=title,
                    theme=theme,
                    repair_spaced_digits=repair_spaced_digits,
                    format_images=format_images,
                )
                merged_stats.update(st)
                sec_clean = out_sec.strip()
            else:
                sec_clean = ""
            if hdr:
                rendered_parts.append(f"{hdr}\n\n{sec_clean}" if sec_clean else hdr)
            elif sec_clean:
                rendered_parts.append(sec_clean)
        return "\n\n".join(rendered_parts).strip() + "\n", dict(merged_stats)

    rendered, stats = beautify_markdown_text(
        body,
        category=core_cat,
        node_title=title,
        theme=theme,
        repair_spaced_digits=repair_spaced_digits,
        format_images=format_images,
    )
    return rendered, stats


def beautify_single_mathmap_note(
    text: str,
    *,
    kind: str,
    rel: str,
    theme: str = DEFAULT_THEME,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> tuple[str, dict[str, int], dict[str, bool], list[str]]:
    """Beautify one Mathmap atom note and verify every protected invariant."""
    fm, full_body = split_frontmatter(text)
    title = _extract_title_from_frontmatter(fm, Path(rel).stem)

    # Detach and protect any external contribution blocks verbatim
    contrib_blocks: list[str] = []
    def _save_contrib(match: re.Match[str]) -> str:
        contrib_blocks.append(match.group(1))
        return ""

    core_body = CONTRIB_BLOCK_RE.sub(_save_contrib, full_body).strip()
    if not core_body:
        return text, {}, {"empty_skip": True}, []

    if kind == "focus":
        new_core, stats = _beautify_focus_body(core_body, repair_spaced_digits=repair_spaced_digits)
    elif kind == "question":
        new_core, stats = _beautify_question_body(
            core_body,
            theme=theme,
            repair_spaced_digits=repair_spaced_digits,
            format_images=format_images,
        )
    elif kind == "answer":
        new_core, stats = _beautify_answer_body(
            core_body,
            theme=theme,
            repair_spaced_digits=repair_spaced_digits,
            format_images=format_images,
        )
    else:
        new_core, stats = _beautify_prose_atom_body(
            core_body,
            kind=kind,
            title=title,
            theme=theme,
            repair_spaced_digits=repair_spaced_digits,
            format_images=format_images,
        )

    # Re-attach preserved external contribution blocks verbatim
    final_body = new_core.rstrip()
    if contrib_blocks:
        final_body = final_body + "\n\n" + "\n\n".join(contrib_blocks)
    after = fm + final_body + "\n"

    # Verify all Mathmap v2 protected invariants
    after_fm, after_body = split_frontmatter(after)
    invariants: dict[str, bool] = {}
    failures: list[str] = []

    invariants["frontmatter_preserved"] = after_fm == fm
    if not invariants["frontmatter_preserved"]:
        failures.append("frontmatter_mutated")

    invariants["contributions_preserved"] = all(blk in after_body for blk in contrib_blocks)
    if not invariants["contributions_preserved"]:
        failures.append("contribution_block_mutated")

    katex_errs = validate_katex(after_body)
    invariants["katex_valid"] = len(katex_errs) == 0
    if katex_errs:
        failures.append(f"katex:{','.join(katex_errs)}")

    invariants["images_preserved"] = extract_image_destinations(text) == extract_image_destinations(after)
    if not invariants["images_preserved"]:
        failures.append("image_destinations_changed")

    invariants["links_preserved"] = (
        extract_link_destinations(text) == extract_link_destinations(after)
        and extract_wikilinks(text) == extract_wikilinks(after)
    )
    if not invariants["links_preserved"]:
        failures.append("link_destinations_changed")

    invariants["tokens_preserved"] = normalized_content_tokens(text) == normalized_content_tokens(after)
    if not invariants["tokens_preserved"]:
        failures.append("content_tokens_changed")

    callout_ok, callout_issues = valid_quoted_callouts(after)
    invariants["callout_valid"] = callout_ok
    if not callout_ok:
        failures.append(f"callout:{'; '.join(callout_issues[:3])}")

    # Kind-specific Mathmap v2 contract invariants
    if kind == "answer" and core_body.startswith("> [!faq]- "):
        ok_faq = after_body.strip().startswith("> [!faq]- ")
        invariants["answer_faq_contract"] = ok_faq
        if not ok_faq:
            failures.append("answer_lost_faq_callout")
    elif kind == "focus":
        body_clean = after_body.strip()
        ok_focus = ("\n" not in body_clean) or bool(re.fullmatch(r"\$\$(?:(?!\$\$)[\s\S])+\$\$", body_clean))
        invariants["focus_concise_contract"] = ok_focus
        if not ok_focus:
            failures.append("focus_contract_broken")
    elif kind in ("knowledge", "problem", "concept", "formula", "convention", "tip"):
        if not _is_multi_source_body(core_body):
            before_h = [ln.strip() for ln in core_body.splitlines() if H1_OR_H2_RE.match(ln)]
            after_h = [ln.strip() for ln in after_body.splitlines() if H1_OR_H2_RE.match(ln)]
            # Never allow beautifier to introduce any NEW # or ## heading (legitimate pre-existing subheadings like `## 3. 相似三角形的性质` are preserved)
            new_h = [h for h in after_h if h not in before_h]
            invariants["no_new_h1_h2"] = len(new_h) == 0
            if new_h:
                failures.append(f"single_source_atom_acquired_h1_or_h2:{new_h[:2]}")

    return after, stats, invariants, failures


def _git_deleted_files(vault: Path) -> set[str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(vault), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return set()
        deleted: set[str] = set()
        for line in proc.stdout.splitlines():
            if len(line) >= 4 and ("D" in line[:2]):
                deleted.add(line[3:].strip())
        return deleted
    except Exception:
        return set()


def _sync_linker_registry(vault: Path, output_dir: str, written_files: dict[Path, tuple[str, str]]) -> int:
    """Update `.mathmap-linker/import-registry.json` SHA256 for modified files whose prior hash matched."""
    reg_path = vault / output_dir / ".mathmap-linker/import-registry.json"
    if not reg_path.is_file():
        return 0
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    files_map = reg.get("files")
    if not isinstance(files_map, dict):
        return 0
    updated = 0
    for abs_p, (old_sha, new_sha) in written_files.items():
        vault_rel = abs_p.relative_to(vault).as_posix()
        entry = files_map.get(vault_rel)
        if isinstance(entry, dict) and entry.get("sha256") == old_sha:
            entry["sha256"] = new_sha
            updated += 1
    if updated > 0:
        atomic_write(reg_path, json.dumps(reg, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return updated


def run_mathmap_beautification(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    theme: str = DEFAULT_THEME,
    system_name: str | None = None,
    chapter_filter: str | None = None,
    scopes: list[str] | None = None,
    audit_only: bool = False,
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
    repair_spaced_digits: bool = True,
    format_images: bool = True,
) -> dict[str, Any]:
    if theme not in THEMES:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of {THEMES}")
    if apply and not audit_only and backup_dir is None:
        raise ValueError("--backup is required with --apply")

    vault = vault.expanduser().resolve()
    targets = discover_mathmap_targets(
        vault,
        output_dir=output_dir,
        system_name=system_name,
        chapter_filter=chapter_filter,
        scopes=scopes,
    )

    pending: list[tuple[Path, str, str, str]] = []  # (path, before, after, rel)
    totals: Counter[str] = Counter()
    changed_by_kind: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    file_entries: list[dict[str, Any]] = []

    for item in targets:
        abs_p: Path = item["path"]
        rel: str = item["rel"]
        kind: str = item["kind"]
        before = abs_p.read_text(encoding="utf-8-sig")

        if audit_only:
            after = before
            stats: dict[str, int] = {}
            invs = {
                "katex_valid": len(validate_katex(split_frontmatter(before)[1])) == 0,
                "callout_valid": valid_quoted_callouts(before)[0],
            }
            item_fails = [k for k, ok in invs.items() if not ok]
        else:
            after, stats, invs, item_fails = beautify_single_mathmap_note(
                before,
                kind=kind,
                rel=rel,
                theme=theme,
                repair_spaced_digits=repair_spaced_digits,
                format_images=format_images,
            )
            # Also verify strict idempotency before staging!
            if not item_fails and after != before:
                after2, _, _, item_fails2 = beautify_single_mathmap_note(
                    after,
                    kind=kind,
                    rel=rel,
                    theme=theme,
                    repair_spaced_digits=repair_spaced_digits,
                    format_images=format_images,
                )
                if item_fails2 or after2 != after:
                    item_fails.append("non_idempotent_transform")

        if item_fails:
            failures.append({"path": rel, "kind": kind, "failures": item_fails})
        warns = detect_source_warnings(rel, after)
        warnings.extend(warns)

        changed = (not audit_only) and (after != before)
        if changed:
            changed_by_kind[kind] += 1
            totals.update(stats)
            pending.append((abs_p, before, after, rel))

        file_entries.append(
            {
                "path": rel,
                "kind": kind,
                "changed": changed,
                "before_sha256": sha256_text(before),
                "after_sha256": sha256_text(after),
                "stats": stats,
                "invariants": invs,
            }
        )

    if failures:
        raise ValueError(f"Beautification invariant check failed on {len(failures)} files: {failures[:5]}")

    applied = False
    registry_updated = 0
    if apply and not audit_only and pending:
        assert backup_dir is not None
        backup_dir = backup_dir.expanduser().resolve()
        backup_dir.mkdir(parents=True, exist_ok=True)
        git_before = _git_deleted_files(vault)
        backed_up: list[tuple[Path, Path]] = []
        written_hashes: dict[Path, tuple[str, str]] = {}
        try:
            for abs_p, before, after, rel in pending:
                bpath = backup_dir / output_dir / rel
                bpath.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(abs_p, bpath)
                backed_up.append((abs_p, bpath))
                atomic_write(abs_p, after)
                written_hashes[abs_p] = (sha256_text(before), sha256_text(after))

            git_after = _git_deleted_files(vault)
            unexpected_deleted = sorted(git_after - git_before)
            if unexpected_deleted:
                raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected_deleted}")

            if sync_registry:
                registry_updated = _sync_linker_registry(vault, output_dir, written_hashes)
            applied = True
        except Exception:
            for abs_p, bpath in reversed(backed_up):
                if bpath.is_file():
                    shutil.copy2(bpath, abs_p)
            raise

    mode = "audit" if audit_only else ("apply" if apply else "dry-run")
    return {
        "schema_version": "mathmap-beautifier-report/v1",
        "mode": mode,
        "status": "passed",
        "applied": applied,
        "theme": theme,
        "vault": str(vault),
        "system_name": system_name,
        "chapter_filter": chapter_filter,
        "scopes": scopes or [],
        "scanned_files": len(targets),
        "changed_files": len(pending),
        "changed_by_kind": dict(changed_by_kind),
        "totals": dict(totals),
        "registry_hashes_updated": registry_updated,
        "warning_count": len(warnings),
        "warnings": warnings[:30],
        "files": file_entries,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--theme", choices=THEMES, default=DEFAULT_THEME)
    parser.add_argument("--system", default=None, help="Restrict beautification to a textbook system under 知识串联/")
    parser.add_argument("--chapter", default=None, help="Optional chapter folder filter under --system")
    parser.add_argument("--scope", action="append", dest="scopes", help="Explicit relative path prefix whitelist")
    parser.add_argument("--audit-only", action="store_true", help="Audit existing notes without transforming")
    parser.add_argument("--apply", action="store_true", help="Write changes atomically (default is read-only dry-run)")
    parser.add_argument("--backup", type=Path, default=None, help="Backup directory (required with --apply)")
    parser.add_argument("--sync-registry", action="store_true", help="Sync `.mathmap-linker/import-registry.json` hashes")
    parser.add_argument("--no-repair-spaced-digits", action="store_true")
    parser.add_argument("--no-format-images", action="store_true")
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args(argv)

    try:
        report = run_mathmap_beautification(
            args.vault,
            output_dir=args.output,
            theme=args.theme,
            system_name=args.system,
            chapter_filter=args.chapter,
            scopes=args.scopes,
            audit_only=args.audit_only,
            apply=args.apply,
            backup_dir=args.backup,
            sync_registry=args.sync_registry,
            repair_spaced_digits=not args.no_repair_spaced_digits,
            format_images=not args.no_format_images,
        )
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    if args.report:
        atomic_write(args.report.expanduser().resolve(), json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    summary = {k: v for k, v in report.items() if k != "files"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
