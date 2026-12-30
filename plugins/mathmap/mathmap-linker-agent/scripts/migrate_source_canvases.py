#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Publish reviewed textbook L1-L4 Canvases. Mathematics KnowledgeGraph uses
canvas/BSBSRJA/ and projects explanations onto the source's teaching units.
Legacy Mathmap and other subjects retain their own layouts.

Responsibilities (strictly scoped):
1. Copy/migrate `<chunk_out>/canvas/{一层,二层,三层,四层,...}/**/*.canvas` into
   `<vault>/Mathmap/canvas/{一层,二层,三层,四层,...}/...`.
2. Preserve 100% of node IDs, coordinates, dimensions, colors, edges, metadata, and manual edits
   on already-migrated Canvases (refuses to overwrite unrecorded manual edits unless `--force`).
3. Rewrite relative Markdown links, Obsidian wikilinks (`[[...]]` / `![[...]]`), `file`, and
   `mathmap_file` fields so every target resolves cleanly inside `<vault>/Mathmap/` (honoring
   cross-source deduplicated/renamed atom mappings from `.mathmap-linker/sources/<sid>.json`).
4. Sync `<vault>/Mathmap/canvas/索引.md` (preserving `miaomathmap.canvas` & external manual notes)
   and only authoritative source `active_lessons` YAML `canvas:` links and hashes.
5. Update `.mathmap-linker/source-canvas-registry.json` & `.mathmap-linker/import-registry.json`
   atomically with backup/rollback and strict repeat-run idempotence.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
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
from import_book_chunks import _parse_yaml_map, _split_frontmatter
from subject_profiles import MATH_VIEW_MASTER, MATH_VIEW_ROOT, canvas_root_rel, published_canvas, content_directory, linker_state_dir_name, master_canvas_rel

MD_LINK_RE = re.compile(r"(!?\[[^\n]*?\])\(([^)\n]+)\)")
WIKI_LINK_RE = re.compile(r"(!?)\[\[([^\n]+?)\]\]")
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
    # This persisted table also covers renamed lessons, exposition views and
    # assets. It is the authoritative result of the reviewed atom import.
    for src_rel, dst_rel in (source_record.get("local_to_global_paths") or {}).items():
        if isinstance(src_rel, str) and isinstance(dst_rel, str) and src_rel and dst_rel:
            mapping[src_rel.lstrip("./")] = dst_rel if dst_rel.startswith(f"{output_dir}/") else f"{output_dir}/{dst_rel}"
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

    # A Book link can be chunk-root-relative, Canvas-relative, or prefixed with
    # Mathmap/. Resolve every explicit source mapping before consulting existing
    # vault paths: an old same-name placeholder is not an identity authority.
    candidates: list[str] = []
    root_relative = decoded[len(output_dir) + 1:] if decoded.startswith(f"{output_dir}/") else decoded
    for candidate in [root_relative, decoded]:
        if candidate not in candidates:
            candidates.append(candidate)
    resolved_chunk = (chunk_root / Path(src_canvas_rel).parent / root_relative).resolve()
    if resolved_chunk.is_relative_to(chunk_root):
        candidates.append(resolved_chunk.relative_to(chunk_root).as_posix())
    probes = list(dict.fromkeys(probe for candidate in candidates
                                for probe in (candidate, f"{candidate}.md", f"{candidate}.canvas")))
    for probe in probes:
        if probe in canvas_dest_map:
            return canvas_dest_map[probe]
        if probe in path_map:
            return path_map[probe]
    for probe in probes:
        v_probe = probe if probe.startswith(f"{output_dir}/") else f"{output_dir}/{probe}"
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
            else:
                unresolved.append(node["mathmap_file"])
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


def _update_canvas_index(existing_text: str, system_name: str, l1_rel_under_canvas: str,
                         master_rel: str = GLOBAL_MASTER_CANVAS_REL) -> str:
    """Idempotently upsert the global miaomathmap entry and this system's L1 entry in Mathmap/canvas/索引.md."""
    text = existing_text or "# Canvas 知识图谱索引\n"
    filename = Path(master_rel).name
    name = Path(filename).stem
    master_begin = f"<!-- linker-canvas:{name}:begin -->"
    master_end = f"<!-- linker-canvas:{name}:end -->"
    master_block = (
        f"{master_begin}\n"
        f"## 全库融合知识图谱总图\n\n"
        f"- [Mathmap 全局知识点融合总图（{name}）]({filename})\n"
        f"{master_end}"
    )
    if master_rel == MATH_VIEW_MASTER:
        master_block = (f"{master_begin}\n## 知识串联总图\n\n"
                        f"- [BSBSRJA · 知识串联]({master_rel.removeprefix('canvas/')})\n{master_end}")
        # Fusion owns the live counts. Keep its managed block during source replay.
        current = re.search(re.escape(master_begin) + r".*?" + re.escape(master_end), text, flags=re.S)
        if current and f"]({master_rel.removeprefix('canvas/')})" in current[0]:
            master_block = current[0]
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


def _update_lesson_canvas_yaml(raw_text: str, canvas_vault_rel: str | list[str]) -> str:
    paths = [canvas_vault_rel] if isinstance(canvas_vault_rel, str) else canvas_vault_rel
    desired_line = 'canvas: ' + json.dumps([f'[[{path}]]' for path in paths], ensure_ascii=False)
    match = re.match(r"(\ufeff?---[ \t]*\r?\n)(.*?)(^---[ \t]*(?:\r?\n|$))", raw_text, re.S | re.M)
    if not match:
        return raw_text
    newline = "\r\n" if match.group(1).endswith("\r\n") else "\n"
    lines = match.group(2).splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if re.match(r"^canvas:", line)]
    if len(starts) > 1:
        raise ValueError("Duplicate lesson canvas YAML property")
    backlink = re.compile(r"^(?:被[^:]*引用|反向链接|后续知识):")
    if starts:
        start = starts[0]
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(r"^[^\s:#-][^:]*:(?:[ \t].*|\r?\n|$)", lines[i])), len(lines))
        # Preserve comments, remove the complete old value including block and
        # indentless sequences. Every other YAML field and body stays exact.
        comments = [line for line in lines[start + 1:end] if line.lstrip().startswith("#")]
        if re.search(r"\s#", lines[start]):
            raise ValueError("Lesson canvas inline comment requires explicit review")
        if not any(backlink.match(line) for line in lines[:start]):
            lines[start:end] = [desired_line + newline, *comments]
            return match.group(1) + ''.join(lines) + raw_text[match.start(3):]
        lines[start:end] = comments
    insert_at = next((i for i, line in enumerate(lines) if backlink.match(line)), len(lines))
    if insert_at == len(lines):
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
    lines.insert(insert_at, desired_line + newline)
    return match.group(1) + ''.join(lines) + raw_text[match.start(3):]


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
    output_dir = content_directory(vault, output_dir)
    chunk_dir = chunk_dir.expanduser().resolve()
    if apply:
        from textbook_review import require_approved_package
        require_approved_package(chunk_dir, vault=vault, destination=vault / output_dir)
    mm = vault / output_dir
    src_canvas_root = chunk_dir / "canvas"
    input_bytes: dict[str, bytes | None] = {}

    def read_current(vrel: str) -> bytes | None:
        path = (vault / vrel).resolve()
        if not path.is_relative_to(mm.resolve()):
            raise ValueError("Canvas migration target escapes output directory: " + vrel)
        raw = path.read_bytes() if path.is_file() else None
        input_bytes.setdefault(vrel, raw)
        return raw

    if not src_canvas_root.is_dir():
        return {
            "status": "no_source_canvases",
            "applied": False,
            "migrated_count": 0,
            "changes": [],
            "unresolved_links": [],
        }

    # Resolve source_id & system_name from cardification-manifest.json (default) or chunking-report.json (legacy)
    card_manifest_path = chunk_dir / "_cardification" / "cardification-manifest.json"
    chunk_report_path = chunk_dir / "chunking-report.json"
    is_cardification_pkg = card_manifest_path.is_file() and not chunk_report_path.is_file()
    state_dir_name = linker_state_dir_name(vault, output_dir)
    if not (mm / state_dir_name).is_dir() and (mm / ".mathmap-linker").is_dir():
        state_dir_name = ".mathmap-linker"
    if is_cardification_pkg:
        card_manifest = json.loads(card_manifest_path.read_text(encoding="utf-8-sig"))
        tb_meta = card_manifest.get("textbook_structure") or {}
        if card_manifest.get("schema_version") != "book-cardification/v2" or card_manifest.get("canvas_included") is not True:
            raise ValueError("Canvas migration requires a declared book-cardification textbook package with canvas_included=true")
        sys_name = system_name or str(tb_meta.get("system_name") or "")
        sid = source_id or ""
        if not sid:
            sources_dir = mm / state_dir_name / "sources"
            if sources_dir.is_dir():
                for sf in sorted(sources_dir.glob("*.json")):
                    try:
                        smeta = json.loads(sf.read_text(encoding="utf-8"))
                    except Exception:
                        continue
                    if (
                        smeta.get("source_format") == "book-cardification-v2"
                        and smeta.get("book_title") == card_manifest.get("book_title")
                    ):
                        sid = str(smeta.get("source_id") or sf.stem)
                        break
        chunk_report = {}
    else:
        card_manifest = {}
        chunk_report = (
            json.loads(chunk_report_path.read_text(encoding="utf-8-sig"))
            if chunk_report_path.is_file()
            else {}
        )
        book_meta = chunk_report.get("book") or {}
        sid = source_id or str(book_meta.get("source_id") or "")
        sys_name = system_name or str(book_meta.get("system_name") or "")
        if (chunk_report.get("schema_version") != "book-chunks-report/v1"
                or chunk_report.get("canvas_included") is not True
                or not sid or sid != book_meta.get("source_id")):
            raise ValueError("Canvas migration requires a declared book-chunks or book-cardification source package")

    # Load linker source record if registered
    source_record: dict[str, Any] = {}
    source_record_vrel = f"{output_dir}/{state_dir_name}/sources/{sid}.json"
    if sid:
        srec_bytes = read_current(source_record_vrel)
        if srec_bytes is not None:
            source_record = json.loads(srec_bytes)
            if not sys_name:
                sys_name = str(source_record.get("system_name") or "")

    if not sys_name:
        raise ValueError("Unable to determine system_name; pass --system or ensure manifest/report has system_name")
    expected_format = "book-cardification-v2" if is_cardification_pkg else "book-chunks-v2"
    if source_record.get("source_format") != expected_format or source_record.get("source_id") != sid:
        raise ValueError(f"Canvas migration requires the imported matching {expected_format} source record")
    if not is_cardification_pkg and source_record.get("input_inventory") != chunk_report.get("inventory"):
        raise ValueError("Canvas source inventory differs from the imported source record")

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
    if not src_canvases:
        return {"status": "no_source_canvases", "applied": False, "migrated_count": 0,
                "changes": [], "unresolved_links": []}
    actual_canvases = {cp.relative_to(chunk_dir).as_posix(): digest(cp.read_bytes()) for cp in src_canvases}
    if is_cardification_pkg:
        declared = card_manifest.get("canvas_files")
        declared_hashes = card_manifest.get("canvas_file_hashes") or {}
        if (not isinstance(declared, list) or not all(isinstance(rel, str) for rel in declared)
                or len(declared) != len(set(declared))
                or set(declared) != set(actual_canvases)
                or (declared_hashes and any(declared_hashes.get(rel) != h for rel, h in actual_canvases.items()))):
            raise ValueError("Declared Canvas files and hashes must exactly match the book-cardification package")
    else:
        declared = chunk_report.get("canvas_files")
        if (not isinstance(declared, list) or not all(isinstance(rel, str) for rel in declared)
                or len(declared) != len(set(declared))
                or set(declared) != set(actual_canvases)
                or any(chunk_report.get("inventory", {}).get(rel) != h for rel, h in actual_canvases.items())):
            raise ValueError("Declared Canvas files and inventory must exactly match the source package")
    root = canvas_root_rel(vault, output_dir)
    canvas_dest_map: dict[str, str] = {}
    for cp in src_canvases:
        rel_in_chunk = cp.relative_to(chunk_dir).as_posix()
        if _is_forbidden_canvas_rel(rel_in_chunk):
            raise ValueError(f"Forbidden non-knowledge Canvas path in source package: {rel_in_chunk}")
        parts = Path(rel_in_chunk).parts
        if len(parts) < 3 or parts[0] != "canvas" or parts[1] not in ALLOWED_LAYERS:
            raise ValueError(f"Unexpected single-source Canvas hierarchy path: {rel_in_chunk}")
        dst_vault_rel = published_canvas(output_dir, root, rel_in_chunk)
        canvas_dest_map[rel_in_chunk] = dst_vault_rel
        vault_files_by_rel.add(dst_vault_rel)
        vault_files_by_stem.setdefault(cp.stem, []).append(dst_vault_rel)

    path_map = _load_source_path_mapping(source_record, output_dir)


    # Load source-canvas-registry.json for manual-edit protection
    reg_vrel = f"{output_dir}/{state_dir_name}/source-canvas-registry.json"
    reg_bytes = read_current(reg_vrel)
    reg_state = (
        json.loads(reg_bytes)
        if reg_bytes is not None
        else {"version": 1, "sources": {}, "files": {}}
    )
    reg_files: dict[str, str] = reg_state.setdefault("files", {})

    projection = None
    if root == MATH_VIEW_ROOT:
        from lesson_canvas import LessonProjection
        # Historical approved lesson renames changed published basenames only.
        # Require exact node identities in the registered source and layer, never a fuzzy title.
        registered = set(reg_state.get("sources", {}).get(sid, {}).get("maps", []))
        retired = registered - set(canvas_dest_map.values())
        if retired:
            signatures = {}
            for dest in retired:
                raw = read_current(dest)
                if not raw or digest(raw) != reg_files.get(dest):
                    raise ValueError("Unverified historical canvas: " + dest)
                ids = frozenset(n["id"] for n in json.loads(raw)["nodes"])
                signatures.setdefault((Path(dest).parent, ids), []).append(dest)
            for src, dest in list(canvas_dest_map.items()):
                if dest in registered:
                    continue
                ids = frozenset(n["id"] for n in json.loads((chunk_dir / src).read_bytes())["nodes"])
                alternatives = signatures.get((Path(dest).parent, ids), [])
                if ids and len(alternatives) == 1:
                    canvas_dest_map[src] = alternatives[0]
            if not registered.issubset(canvas_dest_map.values()) or len(set(canvas_dest_map.values())) != len(canvas_dest_map):
                raise ValueError("Review required for changed canvas identities: " + sid)
        projection = LessonProjection(mm, source_record, path_map, canvas_dest_map)
        projection.assign_package(chunk_dir, canvas_dest_map)

    staged_writes: dict[str, bytes] = {}
    changes: list[dict[str, Any]] = []
    unresolved_all: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    l1_rel_under_canvas: str | None = None
    l4_by_stem: dict[str, list[str]] = {}
    desired_canvas_hashes: dict[str, str] = {}

    for cp in src_canvases:
        rel_in_chunk = cp.relative_to(chunk_dir).as_posix()
        dst_vault_rel = canvas_dest_map[rel_in_chunk]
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

        if projection and not unresolved:
            projection.project(rewritten_data, dst_vault_rel)
        validate_canvas(rewritten_data, vault, available=vault_files_by_rel)
        new_bytes = (json.dumps(rewritten_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        desired_canvas_hashes[dst_vault_rel] = digest(new_bytes)

        parts = Path(rel_in_chunk).parts
        if parts[1] == "一层":
            l1_rel_under_canvas = dst_vault_rel.removeprefix(f"{output_dir}/canvas/")
        elif parts[1] == "四层":
            l4_by_stem.setdefault(cp.stem, []).append(dst_vault_rel)

        existing_bytes = read_current(dst_vault_rel)
        if existing_bytes is not None:
            if existing_bytes == new_bytes:
                continue
            prev_recorded = reg_files.get(dst_vault_rel)
            if projection and prev_recorded == digest(existing_bytes):
                from lesson_canvas import same_projection
                if same_projection(json.loads(existing_bytes), rewritten_data):
                    desired_canvas_hashes[dst_vault_rel] = prev_recorded
                    continue
            if not force and (prev_recorded is None or digest(existing_bytes) != prev_recorded):
                conflicts.append(
                    {
                        "canvas": dst_vault_rel,
                        "reason": ("destination_unregistered" if prev_recorded is None
                                   else "destination_manually_modified_since_last_migration"),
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
        old_idx_bytes = read_current(idx_vault_rel)
        old_idx = old_idx_bytes.decode("utf-8") if old_idx_bytes is not None else ""
        new_idx = _update_canvas_index(old_idx, sys_name, l1_rel_under_canvas, master_canvas_rel(vault, output_dir))
        if new_idx != old_idx:
            staged_writes[idx_vault_rel] = new_idx.encode("utf-8")
            changes.append({"action": "update" if old_idx else "create", "destination": idx_vault_rel})

    # Only authoritative active lessons may receive the Canvas property. Old
    # retained lessons and source exposition views are never selected by a glob.
    if sync_lesson_props:
        if is_cardification_pkg:
            source_lessons = {
                path_map.get(rel, f"{output_dir}/{rel}"): {"path": rel}
                for rel in ((card_manifest.get("textbook_structure") or {}).get("lesson_files") or [])
            }
        else:
            source_lessons = {path_map.get(entry['path'], f"{output_dir}/{entry['path']}"): entry
                              for entry in chunk_report.get("lessons", [])}
        seen_lessons: set[str] = set()
        for lesson in source_record.get("active_lessons", []):
            l_vrel = lesson["path"]
            if not l_vrel.startswith(f"{output_dir}/"):
                l_vrel = f"{output_dir}/{l_vrel}"
            if not l_vrel.startswith(f"{output_dir}/知识串联/") or l_vrel in seen_lessons:
                raise ValueError("Invalid or duplicate authoritative active lesson: " + l_vrel)
            seen_lessons.add(l_vrel)
            source_lesson = source_lessons.get(l_vrel)
            candidates: list[str] = []
            if source_lesson:
                source_path = (chunk_dir / source_lesson['path']).resolve()
                if not source_path.is_relative_to(chunk_dir) or not source_path.is_file():
                    raise ValueError("Source lesson path is missing or outside the package")
                src_props = _parse_yaml_map(_split_frontmatter(source_path.read_text(encoding='utf-8-sig'))[0])
                links = src_props.get('canvas', [])
                if not isinstance(links, list):
                    raise ValueError("Source lesson canvas property must be a list")
                for link in links:
                    match = re.fullmatch(r'\[\[([^\]|#]+)\]\]', str(link))
                    target = match.group(1) if match else ''
                    if projection and chunk_dir.is_relative_to(vault):
                        target = target.removeprefix(chunk_dir.relative_to(vault).as_posix() + "/")
                    if target not in canvas_dest_map:
                        raise ValueError("Source lesson references an undeclared Canvas: " + str(link))
                    candidates.append(canvas_dest_map[target])
                if len(candidates) != len(set(candidates)):
                    raise ValueError("Duplicate source lesson Canvas target")
            else:
                candidates = l4_by_stem.get(f"canvas-{Path(l_vrel).stem}", [])
            if not candidates:
                continue
            if not source_lesson and len(candidates) != 1:
                conflicts.append({"lesson": l_vrel, "reason": "ambiguous_lesson_canvas", "candidates": candidates})
                continue
            old_bytes = read_current(l_vrel)
            if old_bytes is None:
                raise ValueError("Authoritative active lesson is missing: " + l_vrel)
            if lesson.get("sha256") and digest(old_bytes) != lesson["sha256"]:
                conflicts.append({"lesson": l_vrel, "reason": "active_lesson_hash_drift"})
                continue
            new_text = _update_lesson_canvas_yaml(old_bytes.decode("utf-8"), candidates)
            if new_text.encode("utf-8") != old_bytes:
                staged_writes[l_vrel] = new_text.encode("utf-8")
                lesson["sha256"] = digest(staged_writes[l_vrel])
                changes.append({"action": "update_lesson_canvas_prop", "destination": l_vrel})

    if unresolved_all:
        conflicts.append({"reason": "unresolved_source_canvas_links", "details": unresolved_all})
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

    # Stage every metadata mutation before touching any file so backups and
    # rollback cover Canvas, lessons, source provenance and both registries.
    def stage_metadata(vrel: str, value: dict[str, Any]) -> None:
        current = read_current(vrel)
        if current and json.loads(current) == value:
            return
        payload = encoded(value)
        if payload != current:
            staged_writes[vrel] = payload
            changes.append({"action": "update_metadata", "destination": vrel})

    reg_files.update(desired_canvas_hashes)
    if sid:
        source_meta = reg_state.setdefault("sources", {}).setdefault(sid, {})
        source_meta.update({"system_name": sys_name, "source_dir": str(chunk_dir), "maps": sorted(canvas_dest_map.values())})
    stage_metadata(reg_vrel, reg_state)
    if source_record:
        stage_metadata(source_record_vrel, source_record)
    ireg_vrel = f"{output_dir}/{state_dir_name}/import-registry.json"
    ireg_bytes = read_current(ireg_vrel)
    if ireg_bytes is not None:
        ireg = json.loads(ireg_bytes)
        ifiles = ireg.setdefault("files", {})
        for vrel, payload in staged_writes.items():
            if vrel in ifiles:
                ifiles[vrel] = digest(payload)
        stage_metadata(ireg_vrel, ireg)
    for manifest_name in ("import-provenance.json", "provenance-manifest.json"):
        prov_vrel = f"{output_dir}/{state_dir_name}/{manifest_name}"
        prov_bytes = read_current(prov_vrel)
        if prov_bytes is not None:
            prov_obj = json.loads(prov_bytes)
            pfiles = prov_obj.get("files") or {}
            prov_changed = False
            for vrel, payload in staged_writes.items():
                if vrel in pfiles and isinstance(pfiles[vrel], dict):
                    new_h = digest(payload)
                    if pfiles[vrel].get("sha256") != new_h:
                        pfiles[vrel]["sha256"] = new_h
                        prov_changed = True
            if prov_changed:
                stage_metadata(prov_vrel, prov_obj)

    if apply and staged_writes:
        bdir = (backup_dir or (mm / state_dir_name / "backups" / f"migrate-canvas-{_run_id()}")).expanduser().resolve()
        if bdir.exists() or bdir == vault or any(bdir == (vault / vrel).resolve() or bdir.is_relative_to((vault / vrel).resolve()) for vrel in staged_writes):
            raise ValueError("Backup must be new and independent of migration targets")
        for vrel, original in input_bytes.items():
            path = vault / vrel
            current = path.read_bytes() if path.is_file() else None
            if current != original:
                raise ValueError("Canvas migration input changed after planning: " + vrel)
        originals: dict[Path, bytes | None] = {}
        written: list[Path] = []
        bdir.mkdir(parents=True)
        for vrel, payload in staged_writes.items():
            dst = vault / vrel
            originals[dst] = input_bytes[vrel]
            if originals[dst] is not None:
                b_dst = bdir / vrel
                b_dst.parent.mkdir(parents=True, exist_ok=True)
                b_dst.write_bytes(originals[dst])
        (bdir / "manifest.json").write_bytes(encoded({"source_id": sid, "files": [
            {"path": vrel, "before_sha256": digest(input_bytes[vrel]) if input_bytes[vrel] is not None else None,
             "after_sha256": digest(payload)} for vrel, payload in staged_writes.items()]}))
        try:
            for vrel, payload in staged_writes.items():
                dst = vault / vrel
                written.append(dst)
                _atomic_write_bytes(dst, payload)
        except Exception:
            for abs_p in reversed(written):
                orig = originals[abs_p]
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
        "published_canvases": sorted(canvas_dest_map.values()),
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
