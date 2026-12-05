#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Migrate single-source L1-L4 Canvases produced by book-llmwiki-chunks-agent into Mathmap/canvas/.

Responsibilities (strictly scoped):
1. Copy/migrate `<chunk_out>/canvas/{一层,二层,三层,四层,...}/**/*.canvas` into
   `<vault>/Mathmap/canvas/{一层,二层,三层,四层,...}/...`.
2. Preserve 100% of node IDs, coordinates, dimensions, colors, edges, metadata, and manual edits
   on already-migrated Canvases (refuses to overwrite unrecorded manual edits unless `--force`).
3. Rewrite relative Markdown links, Obsidian wikilinks (`[[...]]` / `![[...]]`), `file`, and
   `mathmap_file` fields so every target resolves cleanly inside `<vault>/Mathmap/` (honoring
   cross-source deduplicated/renamed atom mappings from `.mathmap-linker/sources/<sid>.json`).
4. Sync `<vault>/Mathmap/canvas/索引.md` (preserving `miaomathmap.canvas` & external manual notes)
   and sync `知识串联/` lesson YAML `canvas:` links.
5. Update `.mathmap-linker/source-canvas-registry.json` & `.mathmap-linker/import-registry.json`
   atomically with backup/rollback and strict repeat-run idempotence.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from canvas_migration_utils import (
    CANVAS_INDEX_REL,
    GLOBAL_MASTER_CANVAS_REL,
    SOURCE_STATE,
    digest,
    encoded,
    validate_canvas,
)
from link_to_mathmap import _atomic_write_bytes, _run_id

MD_LINK_RE = re.compile(r"(!?\[[^\n]*?\])\(([^)\n]+)\)")
WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\n]+?)\]\]")
YAML_CANVAS_LINE_RE = re.compile(r"(?m)^canvas:.*$")
ALLOWED_LAYERS = ("一层", "二层", "三层", "四层", "五层", "六层")
FORBIDDEN_TOKENS = ("题型", "习题", "同步练习", "课后作业", "作业", "试卷", "exercise-tree", "练习.canvas")


def _rel_href(from_vault_rel: str, to_vault_rel: str) -> str:
    rel = os.path.relpath(to_vault_rel, str(Path(from_vault_rel).parent)).replace(os.sep, "/")
    return quote(rel, safe="/.-_")


def _is_forbidden_canvas_rel(rel: str) -> bool:
    low = rel.lower()
    return any(tok.lower() in low for tok in FORBIDDEN_TOKENS)


def _load_source_path_mapping(source_record: dict[str, Any], output_dir: str) -> dict[str, str]:
    """Build chunk-relative path -> vault-relative Mathmap path mapping from a book-chunks-v2 source record."""
    mapping: dict[str, str] = {}
    for unit in (source_record.get("units") or {}).values():
        if not isinstance(unit, dict):
            continue
        src_rel = unit.get("source_file") or unit.get("chunk_path") or unit.get("path")
        dst_rel = unit.get("destination") or unit.get("target")
        if isinstance(src_rel, str) and isinstance(dst_rel, str) and src_rel and dst_rel:
            norm_dst = dst_rel if dst_rel.startswith(f"{output_dir}/") else f"{output_dir}/{dst_rel}"
            mapping[src_rel.lstrip("./")] = norm_dst
    for key in ("lessons", "exercise_pages", "source_file_map"):
        block = source_record.get(key)
        if isinstance(block, dict):
            for k, v in block.items():
                if isinstance(k, str) and isinstance(v, str):
                    norm_v = v if v.startswith(f"{output_dir}/") else f"{output_dir}/{v}"
                    mapping[k.lstrip("./")] = norm_v
        elif isinstance(block, list):
            for item in block:
                if isinstance(item, dict):
                    src_rel = item.get("source_file") or item.get("chunk_path") or item.get("path")
                    dst_rel = item.get("destination") or item.get("target")
                    if isinstance(src_rel, str) and isinstance(dst_rel, str):
                        norm_dst = dst_rel if dst_rel.startswith(f"{output_dir}/") else f"{output_dir}/{dst_rel}"
                        mapping[src_rel.lstrip("./")] = norm_dst
    return mapping


def _resolve_chunk_target(
    raw_target: str,
    src_canvas_rel: str,
    chunk_root: Path,
    vault: Path,
    output_dir: str,
    path_map: dict[str, str],
    canvas_dest_map: dict[str, str],
    vault_files_by_rel: set[str],
    vault_files_by_stem: dict[str, list[str]],
) -> str | None:
    """Resolve a raw link target from a single-source chunk Canvas to a vault-relative Mathmap path."""
    decoded = unquote(raw_target).strip()
    if not decoded or decoded.startswith(("http://", "https://", "mailto:", "obsidian://")):
        return None

    # Normalize relative path against src_canvas_rel inside chunk_root
    cand_chunk_rel: str | None = None
    if decoded.startswith(f"{output_dir}/"):
        stripped = decoded[len(output_dir) + 1 :]
        if decoded in vault_files_by_rel:
            return decoded
        if f"{decoded}.md" in vault_files_by_rel:
            return f"{decoded}.md"
        if f"{decoded}.canvas" in vault_files_by_rel:
            return f"{decoded}.canvas"
        cand_chunk_rel = stripped
    else:
        resolved_chunk = (chunk_root / Path(src_canvas_rel).parent / decoded).resolve()
        if resolved_chunk.is_relative_to(chunk_root):
            cand_chunk_rel = resolved_chunk.relative_to(chunk_root).as_posix()
        else:
            cand_chunk_rel = decoded.lstrip("./")

    for probe in (cand_chunk_rel, f"{cand_chunk_rel}.md", f"{cand_chunk_rel}.canvas"):
        if not probe:
            continue
        if probe in canvas_dest_map:
            return canvas_dest_map[probe]
        if probe in path_map:
            return path_map[probe]
        v_probe = f"{output_dir}/{probe}"
        if v_probe in vault_files_by_rel:
            return v_probe

    # Fallback: unique stem match in Mathmap
    stem = Path(decoded).stem if decoded.endswith((".md", ".canvas")) else Path(decoded).name
    cands = vault_files_by_stem.get(stem, [])
    if len(cands) == 1:
        return cands[0]
    return None


def _rewrite_canvas_data(
    data: dict[str, Any],
    src_canvas_rel: str,
    dst_canvas_vault_rel: str,
    chunk_root: Path,
    vault: Path,
    output_dir: str,
    path_map: dict[str, str],
    canvas_dest_map: dict[str, str],
    vault_files_by_rel: set[str],
    vault_files_by_stem: dict[str, list[str]],
) -> tuple[dict[str, Any], list[str]]:
    """Rewrite all links inside a copied single-source Canvas without touching geometry or IDs."""
    rewritten = copy.deepcopy(data)
    unresolved: list[str] = []

    def _resolve(raw_t: str) -> str | None:
        return _resolve_chunk_target(
            raw_t,
            src_canvas_rel,
            chunk_root,
            vault,
            output_dir,
            path_map,
            canvas_dest_map,
            vault_files_by_rel,
            vault_files_by_stem,
        )

    for node in rewritten.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if isinstance(node.get("file"), str) and node["file"].strip():
            resolved = _resolve(node["file"])
            if resolved:
                node["file"] = resolved
            else:
                unresolved.append(node["file"])
        if isinstance(node.get("mathmap_file"), str) and node["mathmap_file"].strip():
            resolved = _resolve(node["mathmap_file"])
            if resolved:
                node["mathmap_file"] = resolved
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            text = node["text"]

            def _sub_wiki(m: re.Match[str]) -> str:
                bang = m.group(1)
                inner = m.group(2)
                alias = ""
                if "|" in inner:
                    target_part, alias = inner.split("|", 1)
                    alias_suffix = f"|{alias}"
                else:
                    target_part = inner
                    alias_suffix = ""
                anchor = ""
                if "#" in target_part:
                    target_part, anchor = target_part.split("#", 1)
                    anchor_suffix = f"#{anchor}"
                else:
                    anchor_suffix = ""
                resolved = _resolve(target_part)
                if not resolved:
                    unresolved.append(target_part)
                    return m.group(0)
                clean_target = resolved[:-3] if resolved.endswith(".md") else resolved
                return f"{bang}[[{clean_target}{anchor_suffix}{alias_suffix}]]"

            text = WIKI_LINK_RE.sub(_sub_wiki, text)

            def _sub_md(m: re.Match[str]) -> str:
                prefix = m.group(1)
                raw_href = m.group(2).strip()
                parts = urlsplit(raw_href)
                if parts.scheme:
                    return m.group(0)
                resolved = _resolve(parts.path)
                if not resolved:
                    unresolved.append(parts.path)
                    return m.group(0)
                new_href = _rel_href(dst_canvas_vault_rel, resolved)
                if parts.fragment:
                    new_href += f"#{parts.fragment}"
                return f"{prefix}({new_href})"

            text = MD_LINK_RE.sub(_sub_md, text)
            node["text"] = text

    return rewritten, unresolved


def _update_canvas_index(existing_text: str, system_name: str, l1_rel_under_canvas: str) -> str:
    """Idempotently upsert the global miaomathmap entry and this system's L1 entry in Mathmap/canvas/索引.md."""
    text = existing_text or "# Canvas 知识图谱索引\n"
    master_begin = "<!-- linker-canvas:miaomathmap:begin -->"
    master_end = "<!-- linker-canvas:miaomathmap:end -->"
    master_block = (
        f"{master_begin}\n"
        f"## 全库融合知识图谱总图\n\n"
        f"- [Mathmap 全局知识点融合总图（miaomathmap）](miaomathmap.canvas)\n"
        f"{master_end}"
    )
    if master_begin in text and master_end in text:
        text = re.sub(
            re.escape(master_begin) + r".*?" + re.escape(master_end),
            master_block,
            text,
            flags=re.S,
        )
    else:
        lines = text.splitlines()
        if lines and lines[0].startswith("# "):
            rest = "\n".join(lines[1:]).lstrip("\n")
            text = f"{lines[0]}\n\n{master_block}\n\n{rest}".rstrip() + "\n"
        else:
            text = f"# Canvas 知识图谱索引\n\n{master_block}\n\n{text.lstrip()}".rstrip() + "\n"

    sys_begin = f"<!-- curator-canvas:{system_name}:begin -->"
    sys_end = f"<!-- curator-canvas:{system_name}:end -->"
    href = quote(l1_rel_under_canvas, safe="/.-_")
    sys_block = (
        f"{sys_begin}\n"
        f"## {system_name}\n\n"
        f"- [{system_name} 一层全书图谱]({href})\n\n"
        f"{sys_end}"
    )
    if sys_begin in text and sys_end in text:
        text = re.sub(
            re.escape(sys_begin) + r".*?" + re.escape(sys_end),
            sys_block,
            text,
            flags=re.S,
        )
    else:
        text = text.rstrip() + "\n\n" + sys_block + "\n"
    return text.rstrip() + "\n"


def _update_lesson_canvas_yaml(raw_text: str, canvas_vault_rel: str) -> str:
    desired_line = f'canvas: ["[[{canvas_vault_rel}]]"]'
    if not raw_text.startswith("---"):
        return raw_text
    end_idx = raw_text.find("\n---", 3)
    if end_idx == -1:
        return raw_text
    fm = raw_text[:end_idx]
    rest = raw_text[end_idx:]
    if YAML_CANVAS_LINE_RE.search(fm):
        new_fm = YAML_CANVAS_LINE_RE.sub(desired_line, fm, count=1)
    else:
        new_fm = fm.rstrip("\n") + "\n" + desired_line
    return new_fm + rest


def migrate_source_canvases(
    vault: Path,
    chunk_dir: Path,
    *,
    source_id: str | None = None,
    system_name: str | None = None,
    output_dir: str = "Mathmap",
    apply: bool = False,
    backup_dir: Path | None = None,
    force: bool = False,
    sync_lesson_props: bool = True,
) -> dict[str, Any]:
    """Plan or apply migration of single-source Canvases from `<chunk_dir>/canvas/` into `<vault>/Mathmap/canvas/`."""
    vault = vault.expanduser().resolve()
    chunk_dir = chunk_dir.expanduser().resolve()
    mm = vault / output_dir
    src_canvas_root = chunk_dir / "canvas"

    if not src_canvas_root.is_dir():
        return {
            "status": "no_source_canvases",
            "applied": False,
            "migrated_count": 0,
            "changes": [],
            "unresolved_links": [],
        }

    # Resolve source_id & system_name from chunking-report.json if omitted
    chunk_report_path = chunk_dir / "chunking-report.json"
    chunk_report = (
        json.loads(chunk_report_path.read_text(encoding="utf-8-sig"))
        if chunk_report_path.is_file()
        else {}
    )
    book_meta = chunk_report.get("book") or {}
    sid = source_id or str(book_meta.get("source_id") or "")
    sys_name = system_name or str(book_meta.get("system_name") or "")

    # Load linker source record if registered
    source_record: dict[str, Any] = {}
    if sid:
        srec_path = mm / f".mathmap-linker/sources/{sid}.json"
        if srec_path.is_file():
            source_record = json.loads(srec_path.read_text(encoding="utf-8"))
            if not sys_name:
                sys_name = str(source_record.get("system_name") or "")

    if not sys_name:
        raise ValueError("Unable to determine system_name; pass --system or ensure chunking-report.json has book.system_name")

    # Index existing files in vault/Mathmap
    vault_files_by_rel: set[str] = set()
    vault_files_by_stem: dict[str, list[str]] = {}
    if mm.is_dir():
        for p in mm.rglob("*"):
            if not p.is_file() or any(part.startswith(".") for part in p.relative_to(mm).parts):
                continue
            vrel = p.relative_to(vault).as_posix()
            vault_files_by_rel.add(vrel)
            if p.suffix in (".md", ".canvas"):
                vault_files_by_stem.setdefault(p.stem, []).append(vrel)

    # Discover all source canvases and compute destination mapping
    src_canvases = sorted(p for p in src_canvas_root.rglob("*.canvas") if p.is_file())
    canvas_dest_map: dict[str, str] = {}
    for cp in src_canvases:
        rel_in_chunk = cp.relative_to(chunk_dir).as_posix()
        if _is_forbidden_canvas_rel(rel_in_chunk):
            raise ValueError(f"Forbidden non-knowledge Canvas path in source package: {rel_in_chunk}")
        parts = Path(rel_in_chunk).parts
        if len(parts) < 3 or parts[0] != "canvas" or parts[1] not in ALLOWED_LAYERS:
            raise ValueError(f"Unexpected single-source Canvas hierarchy path: {rel_in_chunk}")
        dst_vault_rel = f"{output_dir}/{rel_in_chunk}"
        canvas_dest_map[rel_in_chunk] = dst_vault_rel
        vault_files_by_rel.add(dst_vault_rel)
        vault_files_by_stem.setdefault(cp.stem, []).append(dst_vault_rel)

    path_map = _load_source_path_mapping(source_record, output_dir)

    # Load source-canvas-registry.json for manual-edit protection
    reg_path = mm / SOURCE_STATE
    reg_state = (
        json.loads(reg_path.read_text(encoding="utf-8"))
        if reg_path.is_file()
        else {"version": 1, "sources": {}, "files": {}}
    )
    reg_files: dict[str, str] = reg_state.setdefault("files", {})

    staged_writes: dict[str, bytes] = {}
    changes: list[dict[str, Any]] = []
    unresolved_all: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    l1_rel_under_canvas: str | None = None
    l4_by_stem: dict[str, str] = {}

    for cp in src_canvases:
        rel_in_chunk = cp.relative_to(chunk_dir).as_posix()
        dst_vault_rel = canvas_dest_map[rel_in_chunk]
        dst_abs = vault / dst_vault_rel
        raw_data = json.loads(cp.read_text(encoding="utf-8"))

        rewritten_data, unresolved = _rewrite_canvas_data(
            raw_data,
            rel_in_chunk,
            dst_vault_rel,
            chunk_dir,
            vault,
            output_dir,
            path_map,
            canvas_dest_map,
            vault_files_by_rel,
            vault_files_by_stem,
        )
        if unresolved:
            unresolved_all.append({"canvas": dst_vault_rel, "targets": sorted(set(unresolved))})

        validate_canvas(rewritten_data, vault, available=vault_files_by_rel)
        new_bytes = (json.dumps(rewritten_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

        parts = Path(rel_in_chunk).parts
        if parts[1] == "一层":
            l1_rel_under_canvas = Path(*parts[1:]).as_posix()
        elif parts[1] == "四层":
            l4_by_stem[cp.stem] = dst_vault_rel

        if dst_abs.is_file():
            existing_bytes = dst_abs.read_bytes()
            if existing_bytes == new_bytes:
                continue
            prev_recorded = reg_files.get(dst_vault_rel)
            if not force and prev_recorded and digest(existing_bytes) != prev_recorded:
                conflicts.append(
                    {
                        "canvas": dst_vault_rel,
                        "reason": "destination_manually_modified_since_last_migration",
                    }
                )
                continue
            action = "update"
        else:
            action = "create"

        staged_writes[dst_vault_rel] = new_bytes
        changes.append({"action": action, "source": rel_in_chunk, "destination": dst_vault_rel})

    # Sync Mathmap/canvas/索引.md when L1 canvas is present
    if l1_rel_under_canvas:
        idx_vault_rel = f"{output_dir}/{CANVAS_INDEX_REL}"
        idx_abs = vault / idx_vault_rel
        old_idx = idx_abs.read_text(encoding="utf-8") if idx_abs.is_file() else ""
        new_idx = _update_canvas_index(old_idx, sys_name, l1_rel_under_canvas)
        if new_idx != old_idx:
            staged_writes[idx_vault_rel] = new_idx.encode("utf-8")
            changes.append({"action": "update" if old_idx else "create", "destination": idx_vault_rel})

    # Sync 知识串联/<system_name> lesson YAML `canvas:` links for migrated L4 canvases
    if sync_lesson_props and l4_by_stem:
        lesson_root = mm / "知识串联" / sys_name
        if lesson_root.is_dir():
            for lpath in sorted(lesson_root.rglob("*.md")):
                expected_stem = f"canvas-{lpath.stem}"
                l4_vrel = l4_by_stem.get(expected_stem)
                if not l4_vrel:
                    continue
                old_text = lpath.read_text(encoding="utf-8")
                new_text = _update_lesson_canvas_yaml(old_text, l4_vrel)
                if new_text != old_text:
                    l_vrel = lpath.relative_to(vault).as_posix()
                    staged_writes[l_vrel] = new_text.encode("utf-8")
                    changes.append({"action": "update_lesson_canvas_prop", "destination": l_vrel})

    if conflicts:
        return {
            "status": "blocked_conflicts",
            "applied": False,
            "system_name": sys_name,
            "source_id": sid,
            "migrated_count": 0,
            "changes": changes,
            "conflicts": conflicts,
            "unresolved_links": unresolved_all,
        }

    if apply and staged_writes:
        bdir = (backup_dir or (mm / ".mathmap-linker/backups" / f"migrate-canvas-{_run_id()}")).expanduser().resolve()
        originals: dict[Path, bytes | None] = {}
        try:
            for vrel, payload in staged_writes.items():
                dst = vault / vrel
                if dst.is_file():
                    orig = dst.read_bytes()
                    originals[dst] = orig
                    b_dst = bdir / vrel
                    b_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, b_dst)
                else:
                    originals[dst] = None
                _atomic_write_bytes(dst, payload)

            # Update source-canvas-registry.json
            for vrel, payload in staged_writes.items():
                if vrel.endswith(".canvas"):
                    reg_files[vrel] = digest(payload)
            if sid:
                reg_state.setdefault("sources", {})[sid] = {
                    "system_name": sys_name,
                    "source_dir": str(chunk_dir),
                    "maps": sorted(canvas_dest_map.values()),
                }
            if reg_path.is_file():
                originals[reg_path] = reg_path.read_bytes()
            else:
                originals[reg_path] = None
            _atomic_write_bytes(reg_path, encoded(reg_state))

            # Sync import-registry.json for already-registered files that were updated (e.g. lesson YAML)
            ireg_path = mm / ".mathmap-linker/import-registry.json"
            if ireg_path.is_file():
                ireg = json.loads(ireg_path.read_text(encoding="utf-8"))
                ifiles = ireg.setdefault("files", {})
                ireg_changed = False
                for vrel, payload in staged_writes.items():
                    if vrel in ifiles:
                        ifiles[vrel] = digest(payload)
                        ireg_changed = True
                if ireg_changed:
                    originals[ireg_path] = ireg_path.read_bytes()
                    _atomic_write_bytes(ireg_path, encoded(ireg))
        except Exception:
            for abs_p, orig in reversed(list(originals.items())):
                if orig is None:
                    if abs_p.is_file():
                        abs_p.unlink()
                else:
                    _atomic_write_bytes(abs_p, orig)
            raise

    return {
        "status": "applied" if (apply and staged_writes) else ("no_changes" if not staged_writes else "dry_run"),
        "applied": bool(apply and staged_writes),
        "system_name": sys_name,
        "source_id": sid,
        "migrated_count": sum(1 for c in changes if c["destination"].endswith(".canvas")),
        "total_writes": len(staged_writes),
        "changes": changes,
        "conflicts": conflicts,
        "unresolved_links": unresolved_all,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Vault root containing Mathmap/")
    parser.add_argument("--chunk-dir", type=Path, required=True, help="Single-source chunk package directory containing canvas/")
    parser.add_argument("--source-id", default=None)
    parser.add_argument("--system", default=None)
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-sync-lesson-props", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)

    res = migrate_source_canvases(
        args.vault,
        args.chunk_dir,
        source_id=args.source_id,
        system_name=args.system,
        output_dir=args.output,
        apply=args.apply,
        backup_dir=args.backup,
        force=args.force,
        sync_lesson_props=not args.no_sync_lesson_props,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if res.get("conflicts") else 0


if __name__ == "__main__":
    raise SystemExit(main())
