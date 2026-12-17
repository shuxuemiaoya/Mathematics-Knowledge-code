#!/usr/bin/env python3
"""Math- and code-aware broken link, anchor, and rename-residue auditor for Mathmap.

Features:
- Skips fenced code blocks, inline code, $$...$$, and $...$ spans to prevent false positives.
- Checks Markdown relative links/embeds, Obsidian Wikilinks/embeds, YAML links, Canvas links,
  heading anchors (`#...`), and local image attachments.
- Suggests high-confidence candidates using unique stem matches and `.mathmap-linker/repairs/`
  lineage/rename records (never guesses ambiguous or split knowledge replacements).
- Optional `--apply-mapping <json> --apply --backup <dir>` to transactionally apply a reviewed
  old->new link replacement table.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curator_core import (
    MANAGED_BACKLINK_KEYS,
    TransactionManager,
    VaultIndex,
    category_of,
    extract_body_links,
    extract_canvas_links,
    extract_yaml_links,
    path_in_scope,
    split_frontmatter,
)


def _load_repair_redirects(index: VaultIndex) -> dict[str, list[str]]:
    """Collect historical old_path -> [new_path, ...] clues from .mathmap-linker/repairs/."""
    clues: dict[str, list[str]] = {}
    repairs_dir = index.linker_dir / "repairs"
    if not repairs_dir.is_dir():
        return clues
    for rfile in sorted(repairs_dir.glob("*/review.json")):
        try:
            data = json.loads(rfile.read_text(encoding="utf-8"))
        except Exception:
            continue
        for op in data.get("operations", []):
            old_p = op.get("old_path") or op.get("from")
            new_p = op.get("new_path") or op.get("to")
            if isinstance(old_p, str) and isinstance(new_p, str):
                o = old_p.removeprefix(f"{index.output_dir}/")
                n = new_p.removeprefix(f"{index.output_dir}/")
                if n in index.md_rels:
                    clues.setdefault(o, [])
                    if n not in clues[o]:
                        clues[o].append(n)
    return clues


def _suggest_candidates(
    index: VaultIndex,
    broken_rel: str | None,
    redirects: dict[str, list[str]],
) -> list[str]:
    if not broken_rel:
        return []
    cands: list[str] = []
    if broken_rel in redirects:
        cands.extend(redirects[broken_rel])
    stem = Path(broken_rel).stem
    for m in index.md_by_stem.get(stem, []):
        if m not in cands:
            cands.append(m)
    for c in index.canvas_by_stem.get(stem, []):
        if c not in cands:
            cands.append(c)
    return cands[:5]


def run_link_audit(
    vault: Path,
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    include_root_docs: bool = False,
) -> dict[str, Any]:
    index = VaultIndex(vault, output_dir=output_dir)
    redirects = _load_repair_redirects(index)

    broken_links: list[dict[str, Any]] = []
    broken_anchors: list[dict[str, Any]] = []
    by_category: dict[str, int] = {}

    # 1. Scan Markdown files
    for rel in sorted(index.md_rels):
        if not path_in_scope(rel, scopes, output_dir):
            continue
        cat = category_of(rel)
        if cat == "(root)" and not include_root_docs:
            continue
        abs_p = index.mathmap_root / rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        fm, body = split_frontmatter(text)

        refs = extract_yaml_links(fm, exclude_keys=MANAGED_BACKLINK_KEYS) + extract_body_links(body)
        for ref in refs:
            res = index.resolve_link(abs_p, ref)
            if res.status == "broken":
                by_category[cat] = by_category.get(cat, 0) + 1
                broken_links.append(
                    {
                        "source": rel,
                        "category": cat,
                        "zone": ref.source_zone,
                        "is_wiki": ref.is_wiki,
                        "is_embed": ref.is_embed,
                        "raw": ref.raw,
                        "resolved_target": res.rel_to_mathmap,
                        "suggestions": _suggest_candidates(index, res.rel_to_mathmap, redirects),
                    }
                )
            elif res.status == "md" and res.rel_to_mathmap and res.anchor:
                headings = index.get_headings(res.rel_to_mathmap)
                if res.anchor not in headings:
                    broken_anchors.append(
                        {
                            "source": rel,
                            "zone": ref.source_zone,
                            "target": res.rel_to_mathmap,
                            "anchor": res.anchor,
                        }
                    )

    # 2. Scan Canvas files
    for crel in sorted(index.canvas_rels):
        if not path_in_scope(crel, scopes, output_dir):
            continue
        abs_p = index.mathmap_root / crel
        try:
            data = json.loads(abs_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for nid, ref in extract_canvas_links(data):
            res = index.resolve_link(abs_p, ref)
            if res.status == "broken":
                by_category["canvas"] = by_category.get("canvas", 0) + 1
                broken_links.append(
                    {
                        "source": crel,
                        "category": "canvas",
                        "zone": f"{ref.source_zone}:{nid}",
                        "is_wiki": ref.is_wiki,
                        "is_embed": ref.is_embed,
                        "raw": ref.raw,
                        "resolved_target": res.rel_to_mathmap,
                        "suggestions": _suggest_candidates(index, res.rel_to_mathmap, redirects),
                    }
                )
            elif res.status == "md" and res.rel_to_mathmap and res.anchor:
                headings = index.get_headings(res.rel_to_mathmap)
                if res.anchor not in headings:
                    broken_anchors.append(
                        {
                            "source": crel,
                            "zone": f"{ref.source_zone}:{nid}",
                            "target": res.rel_to_mathmap,
                            "anchor": res.anchor,
                        }
                    )

    return {
        "vault": str(vault.resolve()),
        "scopes": scopes or ["(all)"],
        "total_md_files": len(index.md_rels),
        "total_canvas_files": len(index.canvas_rels),
        "broken_link_count": len(broken_links),
        "broken_anchor_count": len(broken_anchors),
        "broken_by_category": dict(sorted(by_category.items(), key=lambda x: (-x[1], x[0]))),
        "broken_links": broken_links,
        "broken_anchors": broken_anchors,
    }


def apply_reviewed_link_mapping(
    vault: Path,
    mapping: dict[str, str],
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
) -> dict[str, Any]:
    """Replace reviewed old_rel -> new_rel targets across scoped Markdown and Canvas files."""
    index = VaultIndex(vault, output_dir=output_dir)
    normalized: dict[str, str] = {}
    for k, v in mapping.items():
        old_r = k.removeprefix(f"{output_dir}/")
        new_r = v.removeprefix(f"{output_dir}/")
        if new_r not in index.md_rels and new_r not in index.canvas_rels:
            raise FileNotFoundError(f"Mapping destination does not exist in {output_dir}: {new_r}")
        normalized[old_r] = new_r

    tx = TransactionManager(vault, backup_dir, output_dir=output_dir) if (apply and backup_dir) else None
    changes: list[dict[str, Any]] = []

    # Pre-build fast stem lookup and combined prefilter regex so 99% of untouched files skip in O(1)
    import re as _re

    precomputed: list[tuple[str, str, str, str, str, str, str, str]] = []
    tokens: set[str] = set()
    for old_r, new_r in normalized.items():
        old_wiki = f"{output_dir}/{old_r}"
        new_wiki = f"{output_dir}/{new_r}"
        old_noext = old_wiki[:-3] if old_wiki.endswith(".md") else old_wiki
        new_noext = new_wiki[:-3] if new_wiki.endswith(".md") else new_wiki
        old_name = Path(old_r).stem
        old_name_enc = quote(old_name, safe=".-_")
        precomputed.append((old_r, new_r, old_wiki, new_wiki, old_noext, new_noext, old_name, old_name_enc))
        if old_name:
            tokens.add(old_name)
        if old_name_enc:
            tokens.add(old_name_enc)

    prefilter_re = _re.compile("|".join(_re.escape(t) for t in sorted(tokens, key=len, reverse=True))) if tokens else None

    try:
        all_targets = [(rel, False) for rel in sorted(index.md_rels)] + [(crel, True) for crel in sorted(index.canvas_rels)]
        for rel, _ in all_targets:
            if not path_in_scope(rel, scopes, output_dir):
                continue
            abs_p = index.mathmap_root / rel
            text = abs_p.read_text(encoding="utf-8", errors="ignore")
            if prefilter_re is not None and not prefilter_re.search(text):
                continue
            new_text = text
            hit_pairs: list[tuple[str, str]] = []
            for old_r, new_r, old_wiki, new_wiki, old_noext, new_noext, old_name, old_name_enc in precomputed:
                if (old_name and old_name not in new_text) and (old_name_enc and old_name_enc not in new_text):
                    continue
                before = new_text
                new_text = new_text.replace(old_wiki, new_wiki)
                new_text = new_text.replace(f"[[{old_noext}|", f"[[{new_noext}|")
                new_text = new_text.replace(f"[[{old_noext}]]", f"[[{new_noext}]]")
                new_text = new_text.replace(f"[[{old_noext}#", f"[[{new_noext}#")

                old_rel_href = os.path.relpath(index.mathmap_root / old_r, abs_p.parent).replace(os.sep, "/")
                new_rel_href = os.path.relpath(index.mathmap_root / new_r, abs_p.parent).replace(os.sep, "/")
                old_enc = quote(old_rel_href, safe="/.-_")
                new_enc = quote(new_rel_href, safe="/.-_")
                if old_enc in new_text:
                    new_text = new_text.replace(old_enc, new_enc)
                if old_rel_href in new_text:
                    new_text = new_text.replace(old_rel_href, new_enc)

                if new_text != before:
                    hit_pairs.append((old_r, new_r))

            if new_text != text:
                changes.append({"file": rel, "replacements": hit_pairs})
                if tx is not None:
                    tx.write_text(abs_p, new_text)

        report: dict[str, Any] = {
            "dry_run": not apply,
            "files_changed": len(changes),
            "changes": changes,
        }
        if apply and tx is not None:
            if sync_registry:
                report["registry_sync"] = tx.sync_registries(sync_contributions=True)
            unexpected = tx.verify_git_safety()
            if unexpected:
                tx.rollback()
                raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
        return report
    except Exception:
        if tx is not None:
            tx.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Math-aware broken link & anchor auditor for Mathmap.")
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--scope", action="append", dest="scopes", help="Scope prefix (repeatable)")
    parser.add_argument("--include-root-docs", action="store_true", help="Also audit Mathmap root spec docs")
    parser.add_argument("--apply-mapping", type=Path, help="Optional reviewed old->new JSON mapping file")
    parser.add_argument("--apply", action="store_true", help="Apply mapping writes (default is dry-run)")
    parser.add_argument("--backup", type=Path, help="Backup directory (required with --apply)")
    parser.add_argument("--sync-registry", action="store_true")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    if args.apply_mapping:
        if args.apply and not args.backup:
            parser.error("--backup is required with --apply")
        mapping = json.loads(args.apply_mapping.read_text(encoding="utf-8"))
        result = apply_reviewed_link_mapping(
            args.vault,
            mapping,
            scopes=args.scopes,
            output_dir=args.output,
            apply=args.apply,
            backup_dir=args.backup,
            sync_registry=args.sync_registry,
        )
    else:
        result = run_link_audit(
            args.vault,
            scopes=args.scopes,
            output_dir=args.output,
            include_root_docs=args.include_root_docs,
        )

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {k: v for k, v in result.items() if k not in ("broken_links", "broken_anchors", "changes")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
