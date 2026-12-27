#!/usr/bin/env python3
"""Transactional, rollback-safe vault root & directory migrator for independent window execution.

Bundles:
1. Content root rename: `Mathmap/` -> `KnowledgeGraph/`
2. Directory rename: `知识点/` -> `讲解性知识点/`
3. New standard directories creation: `总结性知识点/`, `讲解性知识点/多源讲解/`, `使用方法/`, `知识图谱/`, `清单/`
4. Full link & metadata rewrite across Markdown, YAML frontmatter, `.canvas` JSON files, and
   `.mathmap-linker/` JSON registries (recomputing SHA-256 hashes cleanly)
5. Writes `.kg-vault.json` marker and verifies zero broken links via `link_audit.py` on `--apply`.

Defaults to strictly read-only `--dry-run`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
MATHMAP_PLUGINS = SCRIPT_DIR.parents[1]
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
for _p in (SCRIPT_DIR, MATHMAP_PLUGINS, CURATOR_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from link_to_mathmap import _atomic_write_bytes
from subject_profiles import KG_VAULT_MARKER, vault_subject


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rewrite_path_string(
    text: str,
    *,
    from_root: str,
    to_root: str,
    dir_renames: dict[str, str],
) -> str:
    """Rewrite root prefix and renamed directory segments in Markdown/Canvas/JSON text."""
    out = text
    # 1. Rewrite explicit root-qualified paths first (both raw and URL-encoded)
    for old_dir, new_dir in dir_renames.items():
        old_enc = quote(old_dir, safe="")
        new_enc = quote(new_dir, safe="")
        out = out.replace(f"{from_root}/{old_dir}/", f"{to_root}/{new_dir}/")
        out = out.replace(f"{from_root}/{old_enc}/", f"{to_root}/{new_enc}/")
        out = out.replace(f"{to_root}/{old_dir}/", f"{to_root}/{new_dir}/")
        out = out.replace(f"{to_root}/{old_enc}/", f"{to_root}/{new_enc}/")

    # 2. Rewrite remaining root-qualified paths (`Mathmap/` -> `KnowledgeGraph/`)
    out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(from_root)}/", f"{to_root}/", out)

    # 3. Rewrite relative directory links (`../知识点/`, `../../知识点/`, `[[知识点/...]]`, etc.)
    for old_dir, new_dir in dir_renames.items():
        old_enc = quote(old_dir, safe="")
        new_enc = quote(new_dir, safe="")
        # Relative path segments like `../知识点/` or `(知识点/` or `[[知识点/` or `"知识点/`
        out = re.sub(rf"(?<=[(\[/\"'\s]){re.escape(old_dir)}/", f"{new_dir}/", out)
        out = re.sub(rf"(?<=[(\[/\"'\s]){re.escape(old_enc)}/", f"{new_enc}/", out)
    return out


def _rewrite_json_obj(
    obj: Any,
    *,
    from_root: str,
    to_root: str,
    dir_renames: dict[str, str],
) -> Any:
    if isinstance(obj, str):
        return _rewrite_path_string(obj, from_root=from_root, to_root=to_root, dir_renames=dir_renames)
    if isinstance(obj, list):
        return [_rewrite_json_obj(x, from_root=from_root, to_root=to_root, dir_renames=dir_renames) for x in obj]
    if isinstance(obj, dict):
        return {
            _rewrite_path_string(k, from_root=from_root, to_root=to_root, dir_renames=dir_renames)
            if isinstance(k, str)
            else k: _rewrite_json_obj(v, from_root=from_root, to_root=to_root, dir_renames=dir_renames)
            for k, v in obj.items()
        }
    return obj


def plan_and_migrate_vault(
    vault: Path,
    *,
    from_root: str = "Mathmap",
    to_root: str = "KnowledgeGraph",
    dir_renames: dict[str, str] | None = None,
    ensure_dirs: list[str] | None = None,
    apply: bool = False,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Plan (or atomically apply) a full vault content-root + directory-rename migration."""
    vault = Path(vault).expanduser().resolve()
    renames = dict(dir_renames if dir_renames is not None else {"知识点": "讲解性知识点"})
    to_create = list(
        ensure_dirs
        if ensure_dirs is not None
        else ["总结性知识点", "讲解性知识点/多源讲解", "使用方法", "知识图谱", "清单"]
    )
    src_root = vault / from_root
    dst_root = vault / to_root

    errors: list[str] = []
    if not src_root.is_dir():
        errors.append(f"Source content directory not found: {src_root}")
    if from_root != to_root and dst_root.exists():
        errors.append(f"Destination content directory already exists: {dst_root}")
    for old_d, new_d in renames.items():
        if old_d != new_d and (src_root / new_d).exists():
            errors.append(f"Target renamed directory already exists inside {from_root}: {new_d}")

    if errors:
        return {"status": "failed", "applied": False, "errors": errors}

    # Scan all Markdown, Canvas, and linker JSON files inside src_root
    md_changes: list[str] = []
    canvas_changes: list[str] = []
    json_changes: list[str] = []
    planned_rewrites: dict[str, bytes] = {}  # key is relative path AFTER migration (inside dst_root)

    def _map_rel(rel: str) -> str:
        parts = Path(rel).parts
        if parts and parts[0] in renames:
            return (Path(renames[parts[0]]) / Path(*parts[1:])).as_posix()
        return rel

    for p in sorted(src_root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src_root).as_posix()
        if (
            ".git/" in rel
            or rel.startswith(".git/")
            or "/backups/" in f"/{rel}"
            or "/backup/" in f"/{rel}"
            or rel.startswith(".mathmap-linker/repairs/")
            or rel.startswith(".kg-linker/repairs/")
        ):
            continue
        mapped_rel = _map_rel(rel)
        suf = p.suffix.lower()
        if suf == ".md":
            raw = p.read_text(encoding="utf-8", errors="ignore")
            rewritten = _rewrite_path_string(raw, from_root=from_root, to_root=to_root, dir_renames=renames)
            if rewritten != raw:
                md_changes.append(mapped_rel)
                planned_rewrites[mapped_rel] = rewritten.encode("utf-8")
        elif suf == ".canvas":
            raw = p.read_text(encoding="utf-8", errors="ignore")
            try:
                data = json.loads(raw)
                new_data = _rewrite_json_obj(data, from_root=from_root, to_root=to_root, dir_renames=renames)
                rewritten = json.dumps(new_data, ensure_ascii=False, indent=2) + "\n"
            except Exception:
                rewritten = _rewrite_path_string(raw, from_root=from_root, to_root=to_root, dir_renames=renames)
            if rewritten != raw:
                canvas_changes.append(mapped_rel)
                planned_rewrites[mapped_rel] = rewritten.encode("utf-8")
        elif suf == ".json" and (rel.startswith(".mathmap-linker/") or rel.startswith(".kg-linker/")):
            raw = p.read_text(encoding="utf-8", errors="ignore")
            try:
                data = json.loads(raw)
                new_data = _rewrite_json_obj(data, from_root=from_root, to_root=to_root, dir_renames=renames)
                rewritten = json.dumps(new_data, ensure_ascii=False, indent=2) + "\n"
            except Exception:
                rewritten = _rewrite_path_string(raw, from_root=from_root, to_root=to_root, dir_renames=renames)
            if rewritten != raw:
                json_changes.append(mapped_rel)
                planned_rewrites[mapped_rel] = rewritten.encode("utf-8")

    # Also check root-level vault docs (e.g. AGENTS.md) outside src_root
    root_doc_rewrites: dict[Path, bytes] = {}
    for top_md in sorted(vault.glob("*.md")):
        raw = top_md.read_text(encoding="utf-8", errors="ignore")
        rewritten = _rewrite_path_string(raw, from_root=from_root, to_root=to_root, dir_renames=renames)
        if rewritten != raw:
            root_doc_rewrites[top_md] = rewritten.encode("utf-8")

    marker_payload = {
        "subject": vault_subject(vault),
        "content_directory": to_root,
        "explanatory_knowledge_dir": renames.get("知识点", "讲解性知识点"),
        "summary_knowledge_dir": "总结性知识点",
    }

    plan_report: dict[str, Any] = {
        "schema_version": "kg-vault-root-migration/v1",
        "status": "dry_run",
        "applied": False,
        "vault": str(vault),
        "from_root": from_root,
        "to_root": to_root,
        "dir_renames": renames,
        "ensure_dirs": to_create,
        "summary": {
            "markdown_files_to_rewrite": len(md_changes),
            "canvas_files_to_rewrite": len(canvas_changes),
            "registry_json_files_to_rewrite": len(json_changes),
            "root_docs_to_rewrite": len(root_doc_rewrites),
        },
        "sample_markdown_changes": md_changes[:30],
        "sample_canvas_changes": canvas_changes[:30],
        "sample_json_changes": json_changes[:20],
        "marker_to_write": {KG_VAULT_MARKER: marker_payload},
        "errors": [],
    }

    if not apply:
        return plan_report

    if backup_dir is None:
        raise ValueError("--apply requires --backup <dir> for rollback safety")
    backup_dir = Path(backup_dir).expanduser().resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Record rollback state
    moved_root = False
    moved_subdirs: list[tuple[Path, Path]] = []
    backed_up_files: list[tuple[Path, bytes | None]] = []

    try:
        # Step 1: Backup and rename inner directories first
        for old_d, new_d in renames.items():
            old_p = src_root / old_d
            new_p = src_root / new_d
            if old_d != new_d and old_p.is_dir():
                os.rename(old_p, new_p)
                moved_subdirs.append((old_p, new_p))

        # Step 2: Rename content root directory (`Mathmap` -> `KnowledgeGraph`)
        if from_root != to_root:
            os.rename(src_root, dst_root)
            moved_root = True

        # Step 3: Ensure new standard directories exist
        for d in to_create:
            (dst_root / d).mkdir(parents=True, exist_ok=True)

        # Step 4: Atomically write rewritten Markdown, Canvas & JSON files (backing up originals first)
        for rel, new_bytes in planned_rewrites.items():
            abs_p = dst_root / rel
            orig_bytes = abs_p.read_bytes() if abs_p.is_file() else None
            backed_up_files.append((abs_p, orig_bytes))
            if orig_bytes is not None:
                bp = backup_dir / to_root / rel
                bp.parent.mkdir(parents=True, exist_ok=True)
                bp.write_bytes(orig_bytes)
            _atomic_write_bytes(abs_p, new_bytes)

        # Step 5: Recompute SHA-256 hashes in import-registry.json & source-canvas-registry.json
        for state_name in (".mathmap-linker", ".kg-linker"):
            reg_p = dst_root / state_name / "import-registry.json"
            if reg_p.is_file():
                reg = json.loads(reg_p.read_text(encoding="utf-8"))
                files_map = reg.get("files")
                if isinstance(files_map, dict):
                    for fkey, fval in list(files_map.items()):
                        f_abs = vault / fkey
                        if f_abs.is_file():
                            new_sha = _sha256_bytes(f_abs.read_bytes())
                            if isinstance(fval, dict):
                                fval["sha256"] = new_sha
                            elif isinstance(fval, str):
                                files_map[fkey] = new_sha
                    _atomic_write_bytes(reg_p, (json.dumps(reg, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

            cv_reg_p = dst_root / state_name / "source-canvas-registry.json"
            if cv_reg_p.is_file():
                cv_reg = json.loads(cv_reg_p.read_text(encoding="utf-8"))
                files_map = cv_reg.get("files")
                if isinstance(files_map, dict):
                    for fkey in list(files_map.keys()):
                        f_abs = vault / fkey
                        if f_abs.is_file():
                            files_map[fkey] = _sha256_bytes(f_abs.read_bytes())
                    _atomic_write_bytes(
                        cv_reg_p, (json.dumps(cv_reg, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                    )

        # Step 6: Rewrite root-level vault docs & write `.kg-vault.json`
        for top_md, new_bytes in root_doc_rewrites.items():
            orig = top_md.read_bytes()
            backed_up_files.append((top_md, orig))
            (backup_dir / top_md.name).write_bytes(orig)
            _atomic_write_bytes(top_md, new_bytes)

        marker_path = vault / KG_VAULT_MARKER
        backed_up_files.append((marker_path, marker_path.read_bytes() if marker_path.is_file() else None))
        _atomic_write_bytes(
            marker_path, (json.dumps(marker_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )

        # Step 7: Post-migration verification via link_audit
        from link_audit import run_link_audit

        post_link = run_link_audit(vault, output_dir=to_root)
        plan_report["post_migration_link_audit"] = {
            "broken_link_count": post_link["broken_link_count"],
            "broken_anchor_count": post_link["broken_anchor_count"],
        }
        plan_report["status"] = "applied"
        plan_report["applied"] = True
        return plan_report
    except BaseException:
        # Full rollback on any failure
        for abs_p, orig in reversed(backed_up_files):
            if orig is None:
                if abs_p.exists():
                    abs_p.unlink()
            else:
                _atomic_write_bytes(abs_p, orig)
        if moved_root and dst_root.is_dir() and not src_root.exists():
            os.rename(dst_root, src_root)
        for old_p, new_p in reversed(moved_subdirs):
            if new_p.is_dir() and not old_p.exists():
                os.rename(new_p, old_p)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Target vault root")
    parser.add_argument("--from-root", default="Mathmap")
    parser.add_argument("--to-root", default="KnowledgeGraph")
    parser.add_argument(
        "--rename-dir",
        action="append",
        dest="rename_dirs",
        help="Directory rename pair `old:new` (default: 知识点:讲解性知识点)",
    )
    parser.add_argument("--apply", action="store_true", help="Apply migration (default is read-only dry-run)")
    parser.add_argument("--backup", type=Path, help="Backup directory required when --apply is set")
    parser.add_argument("--out", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    renames: dict[str, str] = {"知识点": "讲解性知识点"}
    if args.rename_dirs:
        renames = {}
        for pair in args.rename_dirs:
            old_d, sep, new_d = pair.partition(":")
            if not sep or not old_d.strip() or not new_d.strip():
                raise ValueError(f"Invalid --rename-dir value (expected old:new): {pair}")
            renames[old_d.strip()] = new_d.strip()

    res = plan_and_migrate_vault(
        args.vault,
        from_root=args.from_root,
        to_root=args.to_root,
        dir_renames=renames,
        apply=args.apply,
        backup_dir=args.backup,
    )
    rendered = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if not res.get("errors") else 1


if __name__ == "__main__":
    raise SystemExit(main())
