#!/usr/bin/env python3
"""External volume mount guard, protected-zone fence, and file-integrity primitives for /Volumes/Whw."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
CONTRACT_PATH = PLUGIN_ROOT / "contracts" / "workflow.json"
ILLEGAL_FILENAME_RE = re.compile(r'[\\:*?"<>|\x00-\x1f]')
SPLIT_PDF_RE = re.compile(r"^.+\.pdf\.\d+$", re.IGNORECASE)
ZIP_FAMILY_EXTS = frozenset({".zip", ".docx", ".pptx", ".xlsx"})


class GuardError(RuntimeError):
    """Raised when a volume mount or protected-zone boundary check fails."""


def load_contract(contract_path: Path = CONTRACT_PATH) -> dict[str, Any]:
    return json.loads(contract_path.read_text(encoding="utf-8"))


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        while True:
            chunk = fp.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def format_bytes(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def classify_volume_entry(name: str, contract: dict[str, Any] | None = None) -> str:
    cfg = (contract or load_contract())["managed_volume"]
    lib_name = Path(cfg["library_root"]).name
    if name == lib_name:
        return "library"
    if name in set(cfg["system_protected_dirs"]):
        return "system_protected"
    if name in set(cfg["personal_protected_entries"]):
        return "personal_protected"
    if name.startswith("."):
        return "hidden_protected"
    return "unclassified_top_level"


def check_volume(
    volume_root: Path | None = None,
    allow_non_mount: bool = False,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify /Volumes/Whw mount status, writability, library presence, and zone classification."""
    cfg = contract or load_contract()
    vol_cfg = cfg["managed_volume"]
    vol = Path(volume_root) if volume_root is not None else Path(vol_cfg["volume_root"])
    lib_name = Path(vol_cfg["library_root"]).name
    lib_path = vol / lib_name

    exists = vol.exists() and vol.is_dir()
    is_mount = os.path.ismount(vol) if exists else False
    mount_ok = is_mount or (allow_non_mount and exists)
    writable = os.access(vol, os.W_OK) if exists else False
    lib_exists = lib_path.is_dir()

    zones: dict[str, list[str]] = {
        "library": [],
        "personal_protected": [],
        "system_protected": [],
        "hidden_protected": [],
        "unclassified_top_level": [],
    }
    if exists:
        for entry in sorted(vol.iterdir(), key=lambda p: p.name):
            zone = classify_volume_entry(entry.name, cfg)
            zones[zone].append(entry.name)

    errors: list[str] = []
    if not exists:
        errors.append(f"磁盘路径不存在: {vol}（请先挂载外置硬盘，严禁创建幽灵目录）")
    elif not mount_ok:
        errors.append(f"路径 {vol} 不是已挂载卷（防止误写入本地幽灵目录，已阻断）")
    if exists and not writable:
        errors.append(f"磁盘 {vol} 当前不可写（请检查权限或文件系统挂载模式）")
    if exists and not lib_exists:
        errors.append(f"核心教研资料库目录不存在: {lib_path}")

    return {
        "volume_root": str(vol),
        "library_root": str(lib_path),
        "exists": exists,
        "is_mount": is_mount,
        "mount_ok": mount_ok,
        "writable": writable,
        "library_exists": lib_exists,
        "zones": zones,
        "ok": len(errors) == 0,
        "errors": errors,
    }


def is_protected_path(
    target: Path,
    volume_root: Path | None = None,
    allow_personal: bool = False,
    contract: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Return (is_protected, reason) if target lies in a system or personal protected zone."""
    cfg = contract or load_contract()
    vol_cfg = cfg["managed_volume"]
    vol = (Path(volume_root) if volume_root is not None else Path(vol_cfg["volume_root"])).resolve()
    resolved = target.resolve()

    if not _is_under(resolved, vol):
        return False, ""

    rel = resolved.relative_to(vol)
    if not rel.parts:
        return True, "禁止直接对磁盘根目录执行破坏性操作"

    top = rel.parts[0]
    zone = classify_volume_entry(top, cfg)
    if zone in ("system_protected", "hidden_protected"):
        return True, f"路径位于系统永久禁区: {top}"
    if zone == "personal_protected" and not allow_personal:
        return True, f"路径位于默认受保护个人素材区: {top}（需用户显式白名单授权）"
    return False, ""


def assert_safe_write_target(
    target: Path,
    volume_root: Path | None = None,
    require_inside_library: bool = True,
    allow_personal: bool = False,
    allow_non_mount: bool = False,
    require_writable: bool = True,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Hard safety fence before any write/move/delete (or dry-run plan) touching /Volumes/Whw."""
    cfg = contract or load_contract()
    vol_cfg = cfg["managed_volume"]
    vol = Path(volume_root) if volume_root is not None else Path(vol_cfg["volume_root"])

    # Only enforce volume mount checks if target targets the managed volume
    try:
        target.resolve().relative_to(vol.resolve())
        touches_volume = True
    except ValueError:
        touches_volume = str(target).startswith(str(vol))

    if touches_volume:
        status = check_volume(vol, allow_non_mount=allow_non_mount, contract=cfg)
        if not status["mount_ok"]:
            raise GuardError("; ".join(status["errors"]))
        if require_writable and not status["writable"]:
            raise GuardError(
                f"目标卷当前为只读挂载（常见于 macOS 原生 NTFS 只读挂载），拒绝写入: {vol}。"
                "请先通过 NTFS 读写工具重新挂载后再执行 --apply，或继续使用只读体检/plan 预检。"
            )

        protected, reason = is_protected_path(
            target, volume_root=vol, allow_personal=allow_personal, contract=cfg
        )
        if protected:
            raise GuardError(reason)

        if require_inside_library:
            lib = (vol / Path(vol_cfg["library_root"]).name).resolve()
            if not _is_under(target, lib):
                raise GuardError(f"默认写入目标必须位于核心教研库 {lib} 内，拒绝路径: {target}")
        return status
    return None


def inspect_file_integrity(
    path: Path,
    check_magic: bool = True,
    compute_hash: bool = False,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect a single file for size, magic bytes (PDF/ZIP-family), temp/split status & naming."""
    cfg = contract or load_contract()
    policy = cfg["acceptance_policy"]
    temp_suffixes = tuple(policy["temp_suffixes"])

    name = path.name
    suffix = path.suffix.lower()
    errors: list[str] = []
    warnings: list[str] = []

    if not path.is_file():
        return {
            "path": str(path),
            "size": 0,
            "valid": False,
            "errors": ["file_not_found"],
            "warnings": [],
            "sha256": "",
        }

    size = path.stat().st_size
    if size == 0:
        errors.append("zero_byte_file")

    if suffix == ".canvas":
        errors.append("forbidden_canvas_file")

    if any(name.lower().endswith(ts) for ts in temp_suffixes):
        errors.append("incomplete_temp_file")

    if SPLIT_PDF_RE.match(name):
        errors.append("unmerged_split_pdf_part")

    if ILLEGAL_FILENAME_RE.search(name):
        warnings.append("illegal_cross_platform_filename_char")

    if check_magic and size > 0:
        try:
            with path.open("rb") as fp:
                header = fp.read(8)
                if suffix == ".pdf":
                    if not header.startswith(b"%PDF-"):
                        errors.append("invalid_pdf_header")
                    tail_len = min(size, 4096)
                    fp.seek(size - tail_len)
                    tail = fp.read(tail_len)
                    if b"%%EOF" not in tail:
                        errors.append("missing_pdf_eof")
                elif suffix in ZIP_FAMILY_EXTS:
                    if not (header.startswith(b"PK\x03\x04") or header.startswith(b"PK\x05\x06")):
                        errors.append("invalid_zip_office_header")
        except OSError as exc:
            errors.append(f"read_error:{exc}")

    sha256 = compute_sha256(path) if compute_hash else ""
    return {
        "path": str(path),
        "size": size,
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "sha256": sha256,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="/Volumes/Whw 外置磁盘挂载与保护区安全守卫")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="检查 /Volumes/Whw 挂载、可写性与顶层区域划分")
    p_check.add_argument("--volume", type=Path, default=None)
    p_check.add_argument("--allow-non-mount", action="store_true")
    p_check.add_argument("--json", dest="as_json", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "check":
        res = check_volume(args.volume, allow_non_mount=args.allow_non_mount)
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            state = "OK (已挂载且可写)" if res["ok"] else "BLOCKED"
            print(f"卷守卫检查 [{state}]: {res['volume_root']}")
            print(f"  核心教研库: {res['library_root']} (存在={res['library_exists']})")
            for zone, items in res["zones"].items():
                if items:
                    print(f"  {zone}: {', '.join(items)}")
            for err in res["errors"]:
                print(f"  ERROR: {err}", file=sys.stderr)
        return 0 if res["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
