#!/usr/bin/env python3
"""Cycle-free, self-healing direct-only bidirectional YAML backlink synchronizer for Mathmap.

Default mode (`layered`, `direct_only=True`):
- ONLY indexes **direct references** actually written in the referring note or Canvas:
  - Direct body embeds (`![](...)`, `![[...]]`) outside external contribution blocks;
  - Direct prose inline links and `主要知识：` links (strictly excluding weak/indirect
    sections such as `## 相关原子`, `关联知识：`, `## 后续知识`, `## 本节相关知识（范围关联）`,
    `## 定义与公式索引`, `## 题型训练...`, and `<!-- BEGIN mathmap-knowledge-contribution -->`);
  - Direct structural YAML links (`先修知识`, `引出知识点`, `来源知识点`, `约定与规定`, `小提示`,
    `所属组织`, `相关练习组织`, `相关知识组织`, `知识点`), strictly excluding `相关练习组织（范围关联）`
    and all `MANAGED_BACKLINK_KEYS`;
  - Direct `.canvas` file/text node links;
  - Excludes implicit `.mathmap-linker/concept-ownership/*.json` edges by default unless
    explicitly opted in via `--include-concept-ownership` (if the Markdown note itself does
    not directly link to the concept, no synthetic backlink is created).
- `被引用`: Incoming direct references from core non-exercise content notes
  (`组织层`, `知识串联`, `知识点`, `概念或公式`, `问题袋`, `约定与规定`, `小提示`, `公式总结`, `问题归类`).
- `被题型引用`: Incoming direct references from `题型/` notes (written only when non-empty).
- `被画布引用`: Incoming `.canvas` references (written only when non-empty; skipped for `知识串联/`
  in legacy layouts unless --canvas-on-lessons is passed. BSBSRJA includes lesson backlinks by default).
- Excludes high-fan-in atomic `习题/` and `习题/解析/` by default (up to 680 QIDs per knowledge note).

Invariants:
- Always builds the full forward reference graph across the entire Mathmap vault (even when
  `--scope` restricts writes) so cross-folder references are never dropped.
- Strictly ignores `MANAGED_BACKLINK_KEYS` during forward-link harvesting to guarantee zero
  false reciprocal loops and automatic pruning when forward links are removed.
- Preserves YAML key ordering, body bytes, and `mathmap-knowledge-contribution` blocks.
- Defaults to read-only `--dry-run`. Writes require `--apply --backup <dir>` and verify Git safety.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curator_core import (
    CONTRIB_BLOCK_RE,
    MANAGED_BACKLINK_KEYS,
    TransactionManager,
    VaultIndex,
    category_of,
    extract_body_links,
    extract_canvas_links,
    extract_yaml_links,
    path_in_scope,
    sort_key_for_rel,
    split_frontmatter,
    update_frontmatter_keys,
)

# Weak / indirect navigation headings and YAML keys excluded in direct-only mode
INDIRECT_BODY_HEADINGS: frozenset[str] = frozenset(
    {
        "相关原子",
        "后续知识",
        "本节相关知识（范围关联）",
        "定义与公式索引",
        "引用本原子",
        "所属组织",
        "先修知识",
    }
)

INDIRECT_YAML_KEYS: frozenset[str] = frozenset(
    {
        "相关练习组织（范围关联）",
    }
)

DEFAULT_TARGET_CATEGORIES: frozenset[str] = frozenset(
    {
        "讲解性知识点",
        "讲解性知识点/多源讲解",
        "知识点",
        "总结性知识点",
        "二次理解",
        "使用方法",
        "知识图谱",
        "趣味知识",
        "知识讲解",
        "概念或公式",
        "实验",
        "物理模型",
        "约定与规定",
        "小提示",
        "问题袋",
        "知识串联",
        "公式总结",
        "问题归类",
        "题型",
    }
)

CORE_SOURCE_CATEGORIES: frozenset[str] = frozenset(
    {
        "组织层",
        "知识串联",
        "讲解性知识点",
        "讲解性知识点/多源讲解",
        "知识点",
        "总结性知识点",
        "二次理解",
        "使用方法",
        "知识图谱",
        "趣味知识",
        "知识讲解",
        "概念或公式",
        "实验",
        "物理模型",
        "问题袋",
        "约定与规定",
        "小提示",
        "公式总结",
        "问题归类",
    }
)

TYPED_KEY_BY_SRC_CAT: dict[str, str] = {
    "知识点": "被知识点引用",
    "讲解性知识点": "被知识点引用",
    "知识串联": "被知识串联引用",
    "概念或公式": "被概念引用",
    "问题袋": "被问题引用",
    "题型": "被题型引用",
    "canvas": "被画布引用",
}


def _is_indirect_body_ref(h2_heading: str, line_text: str, is_embed: bool) -> bool:
    """Return True if a body link belongs to a weak/indirect navigation or related-items block."""
    if is_embed:
        return False
    h = h2_heading.strip()
    if h in INDIRECT_BODY_HEADINGS or h.startswith("题型训练") or h.endswith("索引"):
        return True
    stripped = line_text.lstrip()
    if stripped.startswith(("关联知识：", "关联知识:")):
        return True
    return False


def build_forward_graph(
    index: VaultIndex,
    include_canvas: bool = True,
    include_concept_ownership: bool = False,
    direct_only: bool = True,
) -> tuple[dict[str, dict[str, set[str]]], dict[str, set[str]]]:
    """Scan entire Mathmap vault read-only and return:
    - incoming[dst_rel][src_category] = set of src_rel (excluding MANAGED_BACKLINK_KEYS and self-loops)
    - prereq_reverse[dst_rel] = set of src_rel that declare dst_rel in YAML `先修知识`
    """
    incoming: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    prereq_reverse: dict[str, set[str]] = defaultdict(set)
    excluded_yaml = MANAGED_BACKLINK_KEYS | (INDIRECT_YAML_KEYS if direct_only else frozenset())

    # 1. All Markdown files (excluding managed backlink YAML keys and, when direct_only, indirect refs!)
    for src_rel in sorted(index.md_rels):
        src_cat = category_of(src_rel)
        if src_cat == "(root)":
            continue
        abs_p = index.mathmap_root / src_rel
        text = abs_p.read_text(encoding="utf-8", errors="ignore")
        fm, body = split_frontmatter(text)

        yaml_refs = extract_yaml_links(fm, exclude_keys=excluded_yaml)
        for ref in yaml_refs:
            res = index.resolve_link(abs_p, ref)
            if res.status != "md" or not res.rel_to_mathmap:
                continue
            dst_rel = res.rel_to_mathmap
            if dst_rel == src_rel:
                continue
            incoming[dst_rel][src_cat].add(src_rel)
            if ref.source_zone == "yaml:先修知识":
                prereq_reverse[dst_rel].add(src_rel)

        body_for_scan = CONTRIB_BLOCK_RE.sub("", body) if direct_only else body
        body_refs = extract_body_links(body_for_scan)
        if not body_refs:
            continue

        line_index: list[tuple[int, str, str]] = []
        if direct_only:
            cur_h2 = "(top)"
            pos = 0
            for ln in body_for_scan.splitlines(keepends=True):
                if ln.startswith("## "):
                    cur_h2 = ln[3:].strip()
                line_index.append((pos, cur_h2, ln))
                pos += len(ln)

        li_cursor = 0
        li_len = len(line_index)
        for ref in body_refs:
            if direct_only and li_len > 0:
                while li_cursor + 1 < li_len and line_index[li_cursor + 1][0] <= ref.start:
                    li_cursor += 1
                _, cur_h2, cur_line = line_index[li_cursor]
                if _is_indirect_body_ref(cur_h2, cur_line, ref.is_embed):
                    continue
            res = index.resolve_link(abs_p, ref)
            if res.status != "md" or not res.rel_to_mathmap:
                continue
            dst_rel = res.rel_to_mathmap
            if dst_rel == src_rel:
                continue
            incoming[dst_rel][src_cat].add(src_rel)

    # 2. Optional concept-ownership registry edges (`知识点 -> 概念或公式`, off by default in direct-only mode)
    if include_concept_ownership and index.concept_ownership:
        index.load_atom_ids()
        for kid, concepts in index.concept_ownership.items():
            kp_rel = index.id_to_rel.get(kid)
            if not kp_rel or kp_rel not in index.md_rels:
                continue
            for item in concepts:
                cpath = str(item.get("path", ""))
                crel = cpath.removeprefix(f"{index.output_dir}/")
                if crel in index.md_rels and crel != kp_rel:
                    incoming[crel]["知识点"].add(kp_rel)

    # 3. Canvas files (`canvas -> md`)
    if include_canvas:
        for crel in sorted(index.canvas_rels):
            cabs = index.mathmap_root / crel
            try:
                data = json.loads(cabs.read_text(encoding="utf-8"))
            except Exception:
                continue
            for _, ref in extract_canvas_links(data):
                res = index.resolve_link(cabs, ref)
                if res.status == "md" and res.rel_to_mathmap:
                    incoming[res.rel_to_mathmap]["canvas"].add(crel)

    return incoming, prereq_reverse


def _compute_managed_updates(
    index: VaultIndex,
    dst_rel: str,
    by_src_cat: dict[str, set[str]],
    prereq_children: set[str],
    mode: str,
    canvas_on_lessons: bool,
) -> tuple[dict[str, list[str]], set[str]]:
    """Return (updates_dict, remove_keys_set) for a single target file."""
    dst_cat = category_of(dst_rel)
    updates: dict[str, list[str]] = {}

    def _encode_list(rels: set[str]) -> list[str]:
        ordered = sorted(rels, key=sort_key_for_rel)
        return [index.to_wikilink(r, with_ext=True) for r in ordered]

    if mode == "layered":
        managed_keys = {"被引用", "被题型引用", "被画布引用"}
        core_refs: set[str] = set()
        for sc in CORE_SOURCE_CATEGORIES:
            core_refs.update(by_src_cat.get(sc, ()))
        if core_refs:
            updates["被引用"] = _encode_list(core_refs)

        type_refs = set(by_src_cat.get("题型", ()))
        if type_refs:
            updates["被题型引用"] = _encode_list(type_refs)

        if dst_cat != "知识串联" or canvas_on_lessons:
            canvas_refs = set(by_src_cat.get("canvas", ()))
            if canvas_refs:
                updates["被画布引用"] = _encode_list(canvas_refs)

        remove_keys = managed_keys - set(updates.keys())
        return updates, remove_keys

    if mode == "single":
        managed_keys = {"被引用"}
        all_refs: set[str] = set()
        for sc in CORE_SOURCE_CATEGORIES | {"题型"}:
            all_refs.update(by_src_cat.get(sc, ()))
        if all_refs:
            updates["被引用"] = _encode_list(all_refs)
        remove_keys = managed_keys - set(updates.keys())
        return updates, remove_keys

    if mode == "typed":
        managed_keys = set(TYPED_KEY_BY_SRC_CAT.values()) | {"被引用", "后续知识"}
        other_core: set[str] = set()
        for sc, srcs in by_src_cat.items():
            if sc in ("习题", "习题/解析", "(root)"):
                continue
            if sc == "canvas" and dst_cat == "知识串联" and not canvas_on_lessons:
                continue
            key = TYPED_KEY_BY_SRC_CAT.get(sc)
            if key:
                if srcs:
                    updates[key] = _encode_list(srcs)
            else:
                other_core.update(srcs)
        if other_core:
            updates["被引用"] = _encode_list(other_core)
        if prereq_children:
            updates["后续知识"] = _encode_list(prereq_children)
        remove_keys = managed_keys - set(updates.keys())
        return updates, remove_keys

    raise ValueError(f"Unsupported mode: {mode}")


def run_backlink_sync(
    vault: Path,
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    mode: str = "layered",
    include_canvas: bool = True,
    include_concept_ownership: bool = False,
    direct_only: bool = True,
    canvas_on_lessons: bool = False,
    target_categories: set[str] | None = None,
    apply: bool = False,
    backup_dir: Path | None = None,
    sync_registry: bool = False,
    sample_limit: int = 20,
) -> dict[str, Any]:
    vault = vault.resolve()
    index = VaultIndex(vault, output_dir=output_dir)
    from subject_profiles import uses_lesson_canvas
    output_dir = index.output_dir
    canvas_on_lessons = canvas_on_lessons or uses_lesson_canvas(vault, output_dir)
    incoming, prereq_reverse = build_forward_graph(
        index,
        include_canvas=include_canvas,
        include_concept_ownership=include_concept_ownership,
        direct_only=direct_only,
    )

    allowed_cats = target_categories or set(DEFAULT_TARGET_CATEGORIES)
    tx = TransactionManager(vault, backup_dir, output_dir=output_dir) if (apply and backup_dir) else None

    scanned = 0
    changed_count = 0
    by_category_changed: dict[str, int] = defaultdict(int)
    field_write_counts: dict[str, int] = defaultdict(int)
    max_fanin: dict[str, tuple[int, str]] = {}
    samples: list[dict[str, Any]] = []

    try:
        for rel in sorted(index.md_rels):
            cat = category_of(rel)
            if cat not in allowed_cats:
                continue
            if not path_in_scope(rel, scopes, output_dir):
                continue
            scanned += 1
            abs_p = index.mathmap_root / rel
            old_text = abs_p.read_text(encoding="utf-8")

            updates, remove_keys = _compute_managed_updates(
                index,
                rel,
                incoming.get(rel, {}),
                prereq_reverse.get(rel, set()),
                mode=mode,
                canvas_on_lessons=canvas_on_lessons,
            )
            if not include_canvas:
                remove_keys.discard("被画布引用")
            new_text = update_frontmatter_keys(old_text, updates, remove_keys=remove_keys)

            for k, vals in updates.items():
                field_write_counts[k] += 1
                prev_max, _ = max_fanin.get(k, (0, ""))
                if len(vals) > prev_max:
                    max_fanin[k] = (len(vals), rel)

            if new_text != old_text:
                changed_count += 1
                by_category_changed[cat] += 1
                if len(samples) < sample_limit:
                    samples.append(
                        {
                            "file": rel,
                            "category": cat,
                            "set_fields": {k: len(v) for k, v in updates.items()},
                            "preview": {k: v[:4] for k, v in updates.items()},
                        }
                    )
                if tx is not None:
                    tx.write_text(abs_p, new_text)

        report: dict[str, Any] = {
            "vault": str(vault),
            "mode": mode,
            "scopes": scopes or ["(all)"],
            "dry_run": not apply,
            "files_scanned": scanned,
            "files_to_update": changed_count,
            "changed_by_category": dict(sorted(by_category_changed.items(), key=lambda x: (-x[1], x[0]))),
            "field_coverage": dict(sorted(field_write_counts.items())),
            "max_fanin_by_field": {k: {"count": v[0], "file": v[1]} for k, v in sorted(max_fanin.items())},
            "samples": samples,
        }

        if apply and tx is not None:
            if sync_registry or uses_lesson_canvas(vault, output_dir):
                report["registry_sync"] = tx.sync_registries(sync_contributions=True)
            unexpected = tx.verify_git_safety()
            if unexpected:
                tx.rollback()
                raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
            report["applied"] = True

        return report
    except Exception:
        if tx is not None:
            tx.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bidirectional YAML backlink synchronizer for Mathmap.")
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--scope", action="append", dest="scopes", help="Scope prefix for writes (graph is still full-vault)")
    parser.add_argument("--mode", default="layered", choices=["layered", "single", "typed"])
    parser.add_argument("--no-canvas", action="store_true", help="Exclude .canvas files from backlinks")
    parser.add_argument(
        "--include-indirect",
        action="store_true",
        help="Also include weak/indirect refs (## 相关原子, 关联知识, 范围关联, external contributions)",
    )
    parser.add_argument(
        "--include-concept-ownership",
        action="store_true",
        help="Also synthesize backlinks from .mathmap-linker/concept-ownership/*.json even without direct MD link",
    )
    parser.add_argument("--canvas-on-lessons", action="store_true", help="Also write 被画布引用 onto 知识串联/ lessons")
    parser.add_argument("--dry-run", action="store_true", help="Read-only preview (default behavior when --apply is omitted)")
    parser.add_argument("--apply", action="store_true", help="Write changes transactionally")
    parser.add_argument("--backup", type=Path, help="Backup directory (required with --apply)")
    parser.add_argument("--sync-registry", action="store_true", help="Update matching .mathmap-linker hashes")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    if args.apply and not args.backup:
        parser.error("--backup is required with --apply")

    result = run_backlink_sync(
        args.vault,
        scopes=args.scopes,
        output_dir=args.output,
        mode=args.mode,
        include_canvas=not args.no_canvas,
        include_concept_ownership=args.include_concept_ownership,
        direct_only=not args.include_indirect,
        canvas_on_lessons=args.canvas_on_lessons,
        apply=args.apply,
        backup_dir=args.backup,
        sync_registry=args.sync_registry,
    )

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    summary = {k: v for k, v in result.items() if k != "samples"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
