#!/usr/bin/env python3
"""Transactional executor for LLM-reviewed Mathmap content & segmentation repair plans.

Requires explicit LLM review metadata (`kind: "mathmap-curator-repair-plan"`,
`review_method: "llm"`, non-empty `repair_id` and `reason`). Never guesses split boundaries.

Supported operations:
- `create_atom`: Create a v2 pure K/P/C/R/T atom (auto-allocates stable ID, continues
  knowledge-number-ledger.json for K, validates KaTeX & v2 purity).
- `update_file`: Update YAML keys and/or replace exact body snippet (or full body) while
  preserving external `mathmap-knowledge-contribution` blocks and checking optional SHA256.
- `embed_in_lesson`: Insert `![](relative_path.md)` into a `知识串联/` lesson note at an
  explicit anchor line and sync `knowledge_ids` when embedding a knowledge atom.
- `rename_atom`: Rename an atom file preserving ID/number, updating `title`/`learning_objective`,
  and rewriting all Markdown, Wikilink, and Canvas references across Mathmap.
- `set_concept_ownership`: Write `.mathmap-linker/concept-ownership/<KID>.json` after verifying
  every target file exists and has `kind: "concept_formula"`.
- `retire_file`: Back up and remove an explicitly reviewed obsolete file (added to allowed_deletes).

Default mode is read-only `--dry-run` (does not consume ledger numbers or touch disk).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curator_core import (
    BARE_ACTIVITY_TAG_RE,
    CONTRIB_BLOCK_RE,
    DANGLING_REF_RE,
    FORBIDDEN_NAV_RE,
    TransactionManager,
    VaultIndex,
    allocate_stable_id,
    category_of,
    format_yaml_entry,
    get_yaml_map,
    is_explanatory_kp_category,
    mask_non_link_spans,
    resolve_kp_folder,
    sha256_file,
    split_frontmatter,
    update_frontmatter_keys,
    validate_katex,
)

ATOM_SPECS: dict[str, tuple[str, str]] = {
    "knowledge": ("K", "知识点"),
    "focus": ("H", "概念或公式/重点"),
    "problem": ("P", "问题袋"),
    "concept_formula": ("C", "概念或公式"),
    "convention": ("R", "约定与规定"),
    "tip": ("T", "小提示"),
}


def _validate_v2_atom_body(kind: str, body: str, sources: list[str] | None) -> list[str]:
    errors: list[str] = []
    stripped = body.strip()
    if not stripped:
        return ["empty_body"]
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    if any(ln.startswith("# ") for ln in lines):
        errors.append("v2_atom_h1_forbidden")
    if sources is not None and len(sources) == 1 and any(ln.startswith("## ") for ln in lines):
        errors.append("v2_single_source_h2_forbidden")
    if FORBIDDEN_NAV_RE.search(stripped):
        errors.append("v2_forbidden_nav_heading")
    if kind in ("knowledge", "problem") and BARE_ACTIVITY_TAG_RE.search(stripped):
        errors.append("v2_bare_activity_tag_forbidden")
    if kind in ("concept_formula", "convention", "tip") and DANGLING_REF_RE.search(mask_non_link_spans(stripped)):
        errors.append("v2_dangling_reference_forbidden")
    errors.extend(validate_katex(stripped))
    return sorted(set(errors))


def _render_new_atom(
    kind: str,
    atom_id: str,
    title: str,
    body: str,
    op: dict[str, Any],
    knowledge_number: int | None = None,
) -> str:
    lines = [
        "---",
        format_yaml_entry("id", atom_id),
        format_yaml_entry("kind", kind),
        format_yaml_entry("title", title),
    ]
    if kind == "knowledge":
        if knowledge_number is not None:
            lines.append(format_yaml_entry("knowledge_number", knowledge_number))
        lo = str(op.get("learning_objective") or f"理解{title}，掌握其对象、条件与推理结论。")
        lines.append(format_yaml_entry("learning_objective", lo))
        for opt_k in ("先修知识", "约定与规定", "小提示"):
            if op.get(opt_k):
                lines.append(format_yaml_entry(opt_k, op[opt_k]))
    elif kind == "focus":
        lines.append(format_yaml_entry("knowledge_id", op["knowledge_id"]))
        lines.append(format_yaml_entry("知识点", op["知识点"]))
    elif kind == "problem":
        lines.append(format_yaml_entry("引出知识点", op.get("引出知识点", [])))
        lines.append(format_yaml_entry("来源", op["来源"]))
    elif kind == "concept_formula":
        lines.append(format_yaml_entry("来源", op["来源"]))
    elif kind in ("convention", "tip"):
        lines.append(format_yaml_entry("类别", op["类别"]))
        if op.get("tags"):
            lines.append(format_yaml_entry("tags", op["tags"]))
        lines.append(format_yaml_entry("来源", op["来源"]))
        lines.append(format_yaml_entry("来源知识点", op["来源知识点"]))
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"


def _rewrite_references_for_rename(
    index: VaultIndex,
    old_rel: str,
    new_rel: str,
    tx: TransactionManager | None,
) -> list[str]:
    """Rewrite all Markdown, Wikilink, and Canvas references from old_rel -> new_rel."""
    old_wiki_full = f"{index.output_dir}/{old_rel}"
    new_wiki_full = f"{index.output_dir}/{new_rel}"
    old_wiki_noext = old_wiki_full[:-3] if old_wiki_full.endswith(".md") else old_wiki_full
    new_wiki_noext = new_wiki_full[:-3] if new_wiki_full.endswith(".md") else new_wiki_full
    old_abs = index.mathmap_root / old_rel
    new_abs = index.mathmap_root / new_rel

    updated_files: list[str] = []

    # 1. All Markdown files
    for rel in sorted(index.md_rels):
        if rel == old_rel:
            continue
        p = index.mathmap_root / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        new_text = text

        # Wikilinks (with and without .md)
        new_text = new_text.replace(old_wiki_full, new_wiki_full)
        new_text = new_text.replace(f"[[{old_wiki_noext}|", f"[[{new_wiki_noext}|")
        new_text = new_text.replace(f"[[{old_wiki_noext}]]", f"[[{new_wiki_noext}]]")
        new_text = new_text.replace(f"[[{old_wiki_noext}#", f"[[{new_wiki_noext}#")

        # Relative Markdown links (both raw and percent-encoded)
        old_rel_href = os.path.relpath(old_abs, p.parent).replace(os.sep, "/")
        new_rel_href = os.path.relpath(new_abs, p.parent).replace(os.sep, "/")
        old_enc = quote(old_rel_href, safe="/.-_")
        new_enc = quote(new_rel_href, safe="/.-_")
        if old_enc in new_text:
            new_text = new_text.replace(old_enc, new_enc)
        if old_rel_href in new_text:
            new_text = new_text.replace(old_rel_href, new_enc)

        if new_text != text:
            updated_files.append(rel)
            if tx is not None:
                tx.write_text(p, new_text)

    # 2. All Canvas files
    for crel in sorted(index.canvas_rels):
        cp = index.mathmap_root / crel
        if not cp.is_file():
            continue
        text = cp.read_text(encoding="utf-8", errors="ignore")
        new_text = text.replace(old_wiki_full, new_wiki_full)
        new_text = new_text.replace(f"[[{old_wiki_noext}|", f"[[{new_wiki_noext}|")
        new_text = new_text.replace(f"[[{old_wiki_noext}]]", f"[[{new_wiki_noext}]]")
        old_rel_href = os.path.relpath(old_abs, cp.parent).replace(os.sep, "/")
        new_rel_href = os.path.relpath(new_abs, cp.parent).replace(os.sep, "/")
        old_enc = quote(old_rel_href, safe="/.-_")
        new_enc = quote(new_rel_href, safe="/.-_")
        new_text = new_text.replace(old_enc, new_enc)
        if new_text != text:
            updated_files.append(crel)
            if tx is not None:
                tx.write_text(cp, new_text)

    return updated_files


def execute_repair_plan(
    vault: Path,
    plan: dict[str, Any],
    output_dir: str = "Mathmap",
    apply: bool = False,
    sync_registry: bool = True,
) -> dict[str, Any]:
    # Strict LLM review envelope validation
    if plan.get("kind") != "mathmap-curator-repair-plan":
        raise ValueError("plan.kind must be 'mathmap-curator-repair-plan'")
    if plan.get("review_method") != "llm":
        raise ValueError("plan.review_method must be 'llm' (automatic heuristic splitting is forbidden)")
    repair_id = str(plan.get("repair_id") or "").strip()
    if not repair_id or not re.fullmatch(r"[A-Za-z0-9._-]+", repair_id):
        raise ValueError("plan.repair_id must be a safe non-empty identifier")
    if not str(plan.get("reason") or "").strip():
        raise ValueError("plan.reason must be non-empty")
    operations = plan.get("operations")
    if not isinstance(operations, list) or not operations:
        raise ValueError("plan.operations must be a non-empty list")

    vault = vault.resolve()
    index = VaultIndex(vault, output_dir=output_dir)
    index.load_atom_ids()
    used_ids = set(index.id_to_rel.keys())

    # Load knowledge-number-ledger (read-only during dry-run)
    ledger_path = index.linker_dir / "knowledge-number-ledger.json"
    if ledger_path.is_file():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    else:
        ledger = {"version": 1, "next_number": 1, "assignments": {}}
    ledger_dirty = False

    repair_dir = index.linker_dir / "repairs" / repair_id
    backup_dir = repair_dir / "backup"
    tx = TransactionManager(vault, backup_dir, output_dir=output_dir) if apply else None

    allowed_deletes: set[str] = set()
    op_results: list[dict[str, Any]] = []
    # Track in-flight created/renamed files for chained operations (e.g. create_atom -> embed_in_lesson)
    virtual_ids: dict[str, str] = {}  # mathmap_rel -> atom_id

    try:
        for idx, op in enumerate(operations):
            action = str(op.get("action") or "")
            if action == "create_atom":
                kind = str(op.get("kind") or "")
                if kind not in ATOM_SPECS:
                    raise ValueError(f"op[{idx}]: unsupported atom kind {kind!r}")
                prefix, folder = ATOM_SPECS[kind]
                if kind == "knowledge":
                    folder = resolve_kp_folder(index.mathmap_root)
                title = str(op.get("title") or "").strip()
                filename = str(op.get("filename") or f"{title}.md").strip()
                if not filename.endswith(".md"):
                    filename += ".md"
                rel = f"{folder}/{filename}"
                target_abs = index.mathmap_root / rel
                if target_abs.exists():
                    raise FileExistsError(f"op[{idx}]: target atom already exists: {rel}")

                body = str(op.get("body") or "")
                sources = op.get("来源")
                if kind == "focus":
                    if not str(op.get("knowledge_id") or "").strip() or not str(op.get("知识点") or "").strip():
                        raise ValueError(f"op[{idx}]: focus requires 'knowledge_id' and '知识点'")
                if kind in ("problem", "concept_formula", "convention", "tip"):
                    if not isinstance(sources, list) or not sources:
                        raise ValueError(f"op[{idx}]: {kind} requires non-empty '来源' list")
                if kind in ("convention", "tip"):
                    if not op.get("类别") or not isinstance(op.get("来源知识点"), list) or not op["来源知识点"]:
                        raise ValueError(f"op[{idx}]: {kind} requires '类别' and non-empty '来源知识点' list")

                v_errs = _validate_v2_atom_body(kind, body, sources if isinstance(sources, list) else None)
                if v_errs:
                    raise ValueError(f"op[{idx}]: v2 validation failed for {rel}: {v_errs}")

                atom_id = str(op.get("id") or allocate_stable_id(prefix, f"{kind}:{title}", used_ids))
                used_ids.add(atom_id)
                knum = None
                if kind == "knowledge":
                    knum = int(ledger["next_number"])
                    ledger["next_number"] = knum + 1
                    ledger.setdefault("assignments", {})[atom_id] = {"number": knum, "status": "active"}
                    ledger_dirty = True

                rendered = _render_new_atom(kind, atom_id, title, body, op, knowledge_number=knum)
                virtual_ids[rel] = atom_id
                index.md_rels.add(rel)
                index.rel_to_id[rel] = atom_id
                index.id_to_rel[atom_id] = rel

                if tx is not None:
                    tx.write_text(target_abs, rendered)
                op_results.append({"index": idx, "action": action, "path": rel, "id": atom_id, "knowledge_number": knum})

            elif action == "update_file":
                rel = str(op["path"]).removeprefix(f"{output_dir}/")
                target_abs = index.mathmap_root / rel
                if not target_abs.is_file():
                    raise FileNotFoundError(f"op[{idx}]: file not found: {rel}")
                if op.get("expected_sha256"):
                    cur_sha = sha256_file(target_abs)
                    if cur_sha != op["expected_sha256"]:
                        raise RuntimeError(f"op[{idx}]: SHA256 mismatch on {rel} (expected {op['expected_sha256']}, got {cur_sha})")
                old_text = target_abs.read_text(encoding="utf-8")
                # Preserve external contribution blocks
                contribs = CONTRIB_BLOCK_RE.findall(old_text)
                new_text = old_text
                if op.get("replace_target") is not None:
                    tgt = str(op["replace_target"])
                    rep = str(op.get("replace_with", ""))
                    if tgt not in new_text:
                        raise ValueError(f"op[{idx}]: replace_target not found in {rel}")
                    new_text = new_text.replace(tgt, rep, 1)
                elif op.get("new_body") is not None:
                    fm, _ = split_frontmatter(old_text)
                    nb = str(op["new_body"]).strip() + "\n"
                    if contribs and not any(c in nb for c in contribs):
                        nb = nb.rstrip() + "\n\n" + "\n\n".join(contribs) + "\n"
                    new_text = f"---\n{fm}\n---\n{nb}" if fm is not None else nb

                if op.get("yaml_updates") or op.get("yaml_remove"):
                    new_text = update_frontmatter_keys(
                        new_text,
                        op.get("yaml_updates") or {},
                        remove_keys=set(op.get("yaml_remove") or ()),
                    )

                # Verify external contribution blocks were not lost
                for cb in contribs:
                    if cb not in new_text:
                        raise RuntimeError(f"op[{idx}]: update would drop protected contribution block in {rel}")

                # Validate KaTeX on updated prose
                _, chk_body = split_frontmatter(new_text)
                kerrs = validate_katex(chk_body)
                if kerrs:
                    raise ValueError(f"op[{idx}]: KaTeX validation failed on {rel}: {kerrs}")

                if tx is not None:
                    tx.write_text(target_abs, new_text)
                op_results.append({"index": idx, "action": action, "path": rel, "changed": new_text != old_text})

            elif action == "embed_in_lesson":
                lesson_rel = str(op["lesson"]).removeprefix(f"{output_dir}/")
                target_rel = str(op["target"]).removeprefix(f"{output_dir}/")
                lesson_abs = index.mathmap_root / lesson_rel
                if not lesson_abs.is_file():
                    raise FileNotFoundError(f"op[{idx}]: lesson not found: {lesson_rel}")
                if target_rel not in index.md_rels:
                    raise FileNotFoundError(f"op[{idx}]: embed target not found in vault or plan: {target_rel}")

                old_text = lesson_abs.read_text(encoding="utf-8")
                href = index.to_rel_markdown_href(lesson_abs, target_rel)
                embed_line = f"![]({href})"
                heading = str(op.get("heading") or "").strip()
                snippet = f"{heading}\n\n{embed_line}" if heading else embed_line

                new_text = old_text
                if embed_line not in old_text:
                    after_anchor = op.get("after_anchor")
                    before_anchor = op.get("before_anchor")
                    if after_anchor:
                        if after_anchor not in new_text:
                            raise ValueError(f"op[{idx}]: after_anchor not found in {lesson_rel}")
                        pos = new_text.index(after_anchor) + len(after_anchor)
                        new_text = new_text[:pos] + "\n\n" + snippet + new_text[pos:]
                    elif before_anchor:
                        if before_anchor not in new_text:
                            raise ValueError(f"op[{idx}]: before_anchor not found in {lesson_rel}")
                        pos = new_text.index(before_anchor)
                        new_text = new_text[:pos] + snippet + "\n\n" + new_text[pos:]
                    else:
                        # Insert before `## 本节练习` or contribution block or EOF
                        m_ex = re.search(r"(?m)^##\s+本节练习\s*$", new_text)
                        m_cb = CONTRIB_BLOCK_RE.search(new_text)
                        insert_at = m_ex.start() if m_ex else (m_cb.start() if m_cb else len(new_text))
                        new_text = new_text[:insert_at].rstrip() + "\n\n" + snippet + "\n\n" + new_text[insert_at:].lstrip()

                # Sync `knowledge_ids` if embedding a 知识点/讲解性知识点 atom
                if is_explanatory_kp_category(category_of(target_rel)):
                    kid = virtual_ids.get(target_rel) or index.rel_to_id.get(target_rel)
                    if kid:
                        ymap = get_yaml_map(new_text)
                        kids = list(ymap.get("knowledge_ids") or [])
                        if not kids and ymap.get("knowledge_id"):
                            kids = [str(ymap["knowledge_id"])]
                        if kid not in kids:
                            kids.append(kid)
                            new_text = update_frontmatter_keys(new_text, {"knowledge_ids": kids})

                if tx is not None:
                    tx.write_text(lesson_abs, new_text)
                op_results.append({"index": idx, "action": action, "lesson": lesson_rel, "target": target_rel, "changed": new_text != old_text})

            elif action == "rename_atom":
                old_rel = str(op["old_path"]).removeprefix(f"{output_dir}/")
                new_rel = str(op["new_path"]).removeprefix(f"{output_dir}/")
                old_abs = index.mathmap_root / old_rel
                new_abs = index.mathmap_root / new_rel
                if not old_abs.is_file():
                    raise FileNotFoundError(f"op[{idx}]: rename source not found: {old_rel}")
                if new_abs.exists():
                    raise FileExistsError(f"op[{idx}]: rename destination exists: {new_rel}")

                text = old_abs.read_text(encoding="utf-8")
                yaml_upd: dict[str, Any] = {}
                if op.get("new_title"):
                    yaml_upd["title"] = str(op["new_title"])
                if op.get("new_learning_objective"):
                    yaml_upd["learning_objective"] = str(op["new_learning_objective"])
                if yaml_upd:
                    text = update_frontmatter_keys(text, yaml_upd)

                rewritten = _rewrite_references_for_rename(index, old_rel, new_rel, tx)
                allowed_deletes.add(f"{output_dir}/{old_rel}")
                if tx is not None:
                    tx.write_text(new_abs, text)
                    tx.delete_file(old_abs)
                index.md_rels.discard(old_rel)
                index.md_rels.add(new_rel)
                op_results.append(
                    {
                        "index": idx,
                        "action": action,
                        "old_path": old_rel,
                        "new_path": new_rel,
                        "rewritten_referrers": len(rewritten),
                    }
                )

            elif action == "set_concept_ownership":
                kid = str(op["knowledge_id"]).strip()
                concepts_in = op.get("concepts")
                if not kid or not isinstance(concepts_in, list):
                    raise ValueError(f"op[{idx}]: invalid set_concept_ownership payload")
                verified: list[dict[str, str]] = []
                for c in concepts_in:
                    cpath = str(c["path"])
                    crel = cpath.removeprefix(f"{output_dir}/")
                    if crel not in index.md_rels or category_of(crel) != "概念或公式":
                        raise ValueError(f"op[{idx}]: concept file missing or not in 概念或公式/: {cpath}")
                    cid = str(c.get("id") or index.rel_to_id.get(crel) or "")
                    ctitle = str(c.get("title") or Path(crel).stem)
                    verified.append({"id": cid, "title": ctitle, "path": f"{output_dir}/{crel}"})
                co_path = index.linker_dir / "concept-ownership" / f"{kid}.json"
                payload: dict[str, Any] = {}
                if co_path.is_file():
                    try:
                        existing_co = json.loads(co_path.read_text(encoding="utf-8"))
                        if isinstance(existing_co, dict):
                            for keep_k in ("knowledge_path", "focus"):
                                if keep_k in existing_co:
                                    payload[keep_k] = existing_co[keep_k]
                    except ValueError:
                        pass
                if op.get("knowledge_path"):
                    payload["knowledge_path"] = str(op["knowledge_path"])
                if op.get("focus") is not None:
                    payload["focus"] = op["focus"]
                payload["knowledge_id"] = kid
                payload["concepts"] = verified
                if tx is not None:
                    tx.write_text(co_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
                op_results.append({"index": idx, "action": action, "knowledge_id": kid, "concept_count": len(verified)})

            elif action == "retire_file":
                rel = str(op["path"]).removeprefix(f"{output_dir}/")
                target_abs = index.mathmap_root / rel
                if not target_abs.is_file():
                    raise FileNotFoundError(f"op[{idx}]: retire target not found: {rel}")
                allowed_deletes.add(f"{output_dir}/{rel}")
                if tx is not None:
                    tx.delete_file(target_abs)
                index.md_rels.discard(rel)
                op_results.append({"index": idx, "action": action, "retired": rel})

            else:
                raise ValueError(f"op[{idx}]: unknown action {action!r}")

        result: dict[str, Any] = {
            "repair_id": repair_id,
            "dry_run": not apply,
            "reason": plan["reason"],
            "operations_count": len(op_results),
            "operations": op_results,
        }

        if apply and tx is not None:
            if ledger_dirty:
                tx.write_text(ledger_path, json.dumps(ledger, ensure_ascii=False, indent=2) + "\n")
            if sync_registry:
                result["registry_sync"] = tx.sync_registries(sync_contributions=True)
            unexpected = tx.verify_git_safety(allowed_deletes=allowed_deletes)
            if unexpected:
                tx.rollback()
                raise RuntimeError(f"Blocked due to unexpected Git deletions: {unexpected}")
            # Archive plan & result under repairs/<repair_id>/
            repair_dir.mkdir(parents=True, exist_ok=True)
            (repair_dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (repair_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            result["archive_dir"] = str(repair_dir)

        return result

    except Exception:
        if tx is not None:
            tx.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Transactional executor for LLM-reviewed Mathmap repair plans.")
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("plan", type=Path, help="Path to LLM-reviewed repair plan JSON")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--apply", action="store_true", help="Apply changes transactionally (default is dry-run)")
    parser.add_argument("--sync-registry", action="store_true", help="Sync matching .mathmap-linker hashes")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    plan_data = json.loads(args.plan.read_text(encoding="utf-8"))
    result = execute_repair_plan(
        args.vault,
        plan_data,
        output_dir=args.output,
        apply=args.apply,
        sync_registry=args.sync_registry,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
