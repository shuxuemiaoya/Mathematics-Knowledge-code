"""Strict verbatim preservation guard for book-llmwiki-chunks-agent imports.

Ensures mathmap-linker-agent NEVER arbitrarily mutates, rewrites, strips, or re-segments
Markdown body content produced by book-llmwiki-chunks-agent. Only mechanical relative-path
and ID target remapping (outside math/code spans) is allowed.
"""
from __future__ import annotations

import re
from typing import Any

from integrate_sources import HTML_RE, MD_RE, REFERENCE_RE, WIKI_RE, _prose_parts

POLICY = "preserve-chunks-verbatim/v1"


def normalize_links_for_verbatim_check(body: str) -> str:
    """Replace only link/embed target paths with a neutral placeholder outside math/code spans.

    Preserves 100% of prose, math formulas, punctuation, labels, headings, callouts, and whitespace.
    """
    out: list[str] = []
    for protected, part in _prose_parts(body.strip()):
        if protected:
            out.append(part)
            continue
        # Normalize Markdown links/embeds: keep bang & display label, neutralize path
        p = MD_RE.sub(lambda m: f"{m.group(1)}<TARGET>{m.group(3)}", part)
        # Normalize Wikilinks: keep bang & alias if present, neutralize path
        def _norm_wiki(m: re.Match[str]) -> str:
            bang = m.group(1)
            inner = m.group(2)
            _, sep, alias = inner.partition("|")
            return f"{bang}[[<TARGET>|{alias}]]" if sep else f"{bang}[[<TARGET>]]"

        p = WIKI_RE.sub(_norm_wiki, p)
        p = REFERENCE_RE.sub(lambda m: f"{m.group(1)}<TARGET>{m.group(3)}", p)
        p = HTML_RE.sub(lambda m: f"{m.group(1)}<TARGET>{m.group(3)}", p)
        out.append(p)
    return "".join(out)


def verify_verbatim_body(
    source_body: str,
    rendered_body: str,
    *,
    allow_multi_source_section: str | None = None,
    existing_body: str | None = None,
) -> tuple[bool, str | None]:
    """Verify rendered_body preserves source_body verbatim (modulo mechanical path rewrites).

    When merging into a multi-source shared atom (`allow_multi_source_section` set), verifies
    both the incoming section body matches `source_body` verbatim and the pre-existing body is intact.
    """
    src_norm = normalize_links_for_verbatim_check(source_body)
    if allow_multi_source_section is None:
        dst_norm = normalize_links_for_verbatim_check(rendered_body)
        if src_norm != dst_norm:
            return False, "chunk_body_mutated: non-link body content changed during Linker import"
        return True, None

    # Multi-source merge check: ensure `## <source_label>` contains exact source body
    heading = f"## {allow_multi_source_section}"
    parts = re.split(r"(?m)^## ", rendered_body.strip())
    matched_section: str | None = None
    for chunk in parts:
        chunk_s = chunk.strip()
        if not chunk_s:
            continue
        first_line, _, rest = chunk_s.partition("\n")
        if first_line.strip() == allow_multi_source_section:
            matched_section = rest.strip()
            break
    if matched_section is None:
        return False, f"chunk_body_mutated: missing source section '{heading}' in multi-source merge"
    if normalize_links_for_verbatim_check(matched_section) != src_norm:
        return False, f"chunk_body_mutated: section '{heading}' differs from upstream chunk body"
    if existing_body is not None:
        prev_norm = normalize_links_for_verbatim_check(existing_body)
        if prev_norm and prev_norm not in normalize_links_for_verbatim_check(rendered_body):
            return False, "chunk_body_mutated: pre-existing source body was altered during multi-source merge"
    return True, None


def build_upstream_defect_report(
    source_id: str,
    chunk_root: str,
    defects: list[dict[str, Any]],
) -> dict[str, Any]:
    """Structured defect handoff back to orchestrator / book-llmwiki-chunks-agent."""
    return {
        "schema_version": "upstream-defect-report/v1",
        "policy": POLICY,
        "source_id": source_id,
        "chunk_root": chunk_root,
        "action_required": "return_to_book_llmwiki_chunks_agent",
        "defect_count": len(defects),
        "defects": defects,
    }
