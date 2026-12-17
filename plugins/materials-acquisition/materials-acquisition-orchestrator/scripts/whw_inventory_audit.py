#!/usr/bin/env python3
"""Read-only inventory and quality auditor for /Volumes/Whw and /Volumes/Whw/数学妙呀资料."""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

from whw_guard import (
    check_volume,
    compute_sha256,
    format_bytes,
    inspect_file_integrity,
    load_contract,
)


DUPLICATE_SUFFIX_RE = re.compile(r"^.+\s*\(\d+\)$")

HIGH_STAGE_MARKERS = ("高中", "高考", "必修第一册", "必修第二册", "选择性必修", "选必", "人教A版", "人教B版", "高一", "高二", "高三")
JUNIOR_STAGE_MARKERS = ("初中", "中考", "七年级", "八年级", "九年级", "初一", "初二", "初三", "7年级", "8年级", "9年级", "7上", "7下", "8上", "8下", "9上", "9下")
PRIMARY_STAGE_MARKERS = ("小学", "小升初", "一年级", "二年级", "三年级", "四年级", "五年级", "六年级", "AMC8")

OTHER_SUBJECT_MARKERS = (
    "物理",
    "物竞",
    "化学",
    "化竞",
    "无机化学",
    "有机化学",
    "生物",
    "语文",
    "英语",
    "历史",
    "地理",
    "道德与法治",
    "思想政治",
    "政治",
)
MATH_MARKERS = ("数学", "奥数", "数理化", "AMC", "微积分", "几何", "代数", "函数", "Math", "Mathematics")


def detect_stage_conflict(current_stage: str, rel_path_str: str, entry_name: str) -> str | None:
    """Detect obvious cross-stage misplacement while exempting valid transition & K12 platform names."""
    text = entry_name.replace("中小学", "")
    if "初升高" in text or "初高衔接" in text:
        return None
    if "小升初" in text and current_stage in ("小学", "初中"):
        return None

    if current_stage == "小学":
        if any(m in text for m in HIGH_STAGE_MARKERS):
            return "小学目录内疑似混入高中资料"
        if any(m in text for m in JUNIOR_STAGE_MARKERS):
            return "小学目录内疑似混入初中资料"
    elif current_stage == "初中":
        if any(m in text for m in HIGH_STAGE_MARKERS) and not any(
            m in text for m in JUNIOR_STAGE_MARKERS
        ):
            return "初中目录内疑似混入高中资料"
        if any(m in text for m in ("小学", "一年级", "二年级", "三年级", "四年级", "五年级", "六年级")):
            return "初中目录内疑似混入小学资料"
    elif current_stage == "高中":
        if any(m in text for m in PRIMARY_STAGE_MARKERS) and not any(
            m in text for m in HIGH_STAGE_MARKERS
        ):
            return "高中目录内疑似混入小学资料"
        if any(m in text for m in JUNIOR_STAGE_MARKERS) and not any(
            m in text for m in HIGH_STAGE_MARKERS
        ):
            return "高中目录内疑似混入初中资料"
    return None


def detect_subject_contamination(entry_name: str) -> str | None:
    """Flag clear single non-math subject packages inside the math library."""
    has_other = [m for m in OTHER_SUBJECT_MARKERS if m in entry_name]
    if not has_other:
        return None
    if any(m in entry_name for m in MATH_MARKERS):
        return None
    return f"数学库内疑似混入非数学学科资料 ({'/'.join(has_other[:2])})"


def audit_library(
    volume_root: Path | None = None,
    scope: Path | None = None,
    check_magic: bool = False,
    find_duplicates: bool = False,
    allow_non_mount: bool = False,
    max_depth: int | None = None,
    max_samples: int = 100,
) -> dict[str, Any]:
    """Perform a structured read-only audit of /Volumes/Whw/数学妙呀资料 or a specific sub-scope."""
    contract = load_contract()
    vol_status = check_volume(volume_root, allow_non_mount=allow_non_mount, contract=contract)
    lib_root = Path(vol_status["library_root"])
    scan_root = Path(scope).resolve() if scope is not None else lib_root.resolve()

    if not scan_root.exists():
        raise FileNotFoundError(f"审计目标目录不存在: {scan_root}")

    tax = contract["library_taxonomy"]
    policy = contract["acceptance_policy"]
    ignored_files = set(policy["ignored_system_files"])
    runs_dir_name = contract["managed_volume"]["runs_dir_name"]
    catalog_dir_name = contract["managed_volume"].get("catalog_dir_name", "文件清单目录")
    dup_aliases: dict[str, str] = tax["duplicate_submodule_aliases"]
    brand_aliases: dict[str, str] = tax["brand_aliases"]
    legacy_top = set(tax["legacy_top_dirs"])
    canonical_stages = set(tax["canonical_stages"]) | {catalog_dir_name}

    total_dirs = 0
    total_files = 0
    total_bytes = 0
    ext_counts: collections.Counter[str] = collections.Counter()

    cross_stage_issues: list[dict[str, str]] = []
    cross_subject_issues: list[dict[str, str]] = []
    legacy_top_issues: list[str] = []
    duplicate_submodule_issues: list[dict[str, str]] = []
    brand_drift_issues: list[dict[str, str]] = []
    duplicate_numbered_dirs: list[str] = []

    zero_byte_files: list[str] = []
    temp_or_split_files: list[dict[str, Any]] = []
    corrupt_files: list[dict[str, Any]] = []
    canvas_files: list[str] = []
    illegal_name_files: list[str] = []

    size_buckets: dict[int, list[Path]] = collections.defaultdict(list)

    # Check library top-level directories when auditing library_root
    if scan_root == lib_root.resolve():
        for entry in sorted(lib_root.iterdir(), key=lambda p: p.name):
            if entry.name == runs_dir_name or entry.name.startswith("."):
                continue
            if entry.is_dir() and entry.name in legacy_top:
                legacy_top_issues.append(entry.name)
            elif entry.is_dir() and entry.name not in canonical_stages:
                legacy_top_issues.append(entry.name)

    for dirpath, dirnames, filenames in os.walk(scan_root):
        cur = Path(dirpath)
        depth = len(cur.relative_to(scan_root).parts)
        # Skip hidden / run-state directories; prune recursion when max_depth is reached
        if max_depth is not None and depth >= max_depth:
            dirnames[:] = []
        else:
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d != runs_dir_name and d != catalog_dir_name and not d.startswith(".")
            )

        rel_cur = cur.relative_to(lib_root.resolve()) if _is_rel(cur, lib_root.resolve()) else cur.relative_to(scan_root)
        parts = rel_cur.parts
        current_stage = parts[0] if parts and parts[0] in ("小学", "初中", "高中") else ""

        for dname in dirnames:
            total_dirs += 1
            dpath = cur / dname
            drel = (rel_cur / dname).as_posix() if parts else dname

            if dname in dup_aliases:
                duplicate_submodule_issues.append(
                    {"path": drel, "current": dname, "canonical": dup_aliases[dname]}
                )

            if cur.name == "教辅" and dname in brand_aliases and brand_aliases[dname] != dname:
                brand_drift_issues.append(
                    {"path": drel, "current": dname, "canonical": brand_aliases[dname]}
                )

            if DUPLICATE_SUFFIX_RE.match(dname):
                duplicate_numbered_dirs.append(drel)

            if current_stage and len(parts) <= 3:
                stage_msg = detect_stage_conflict(current_stage, drel, dname)
                if stage_msg:
                    cross_stage_issues.append({"path": drel, "reason": stage_msg})
                subj_msg = detect_subject_contamination(dname)
                if subj_msg:
                    cross_subject_issues.append({"path": drel, "reason": subj_msg})

        for fname in sorted(filenames):
            if fname in ignored_files or fname.startswith("._"):
                continue
            fpath = cur / fname
            frel = (rel_cur / fname).as_posix() if parts else fname
            total_files += 1
            ext = fpath.suffix.lower() or "(no-ext)"
            ext_counts[ext] += 1

            info = inspect_file_integrity(
                fpath,
                check_magic=check_magic,
                compute_hash=False,
                contract=contract,
            )
            total_bytes += info["size"]

            if "zero_byte_file" in info["errors"]:
                zero_byte_files.append(frel)
            if "forbidden_canvas_file" in info["errors"]:
                canvas_files.append(frel)
            if "incomplete_temp_file" in info["errors"] or "unmerged_split_pdf_part" in info["errors"]:
                temp_or_split_files.append({"path": frel, "errors": info["errors"]})
            if any(e.startswith(("invalid_", "missing_", "read_error")) for e in info["errors"]):
                corrupt_files.append({"path": frel, "errors": info["errors"]})
            if info["warnings"]:
                illegal_name_files.append(frel)

            if find_duplicates and info["size"] > 0:
                size_buckets[info["size"]].append(fpath)

            # Check loose top-level/stage-level files for stage/subject conflicts
            if current_stage and len(parts) <= 2:
                stage_msg = detect_stage_conflict(current_stage, frel, fname)
                if stage_msg:
                    cross_stage_issues.append({"path": frel, "reason": stage_msg})
                subj_msg = detect_subject_contamination(fname)
                if subj_msg:
                    cross_subject_issues.append({"path": frel, "reason": subj_msg})

    duplicate_groups: list[dict[str, Any]] = []
    if find_duplicates:
        for size, candidates in size_buckets.items():
            if len(candidates) < 2:
                continue
            by_hash: dict[str, list[str]] = collections.defaultdict(list)
            for p in candidates:
                try:
                    h = compute_sha256(p)
                except OSError:
                    continue
                rel = (
                    p.relative_to(lib_root.resolve()).as_posix()
                    if _is_rel(p, lib_root.resolve())
                    else p.relative_to(scan_root).as_posix()
                )
                by_hash[h].append(rel)
            for h, paths in by_hash.items():
                if len(paths) >= 2:
                    duplicate_groups.append(
                        {"sha256": h, "size": size, "count": len(paths), "paths": sorted(paths)}
                    )
        duplicate_groups.sort(key=lambda g: g["size"] * (g["count"] - 1), reverse=True)

    return {
        "schema_version": "1.0",
        "audited_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "volume_status": vol_status,
        "scan_root": str(scan_root),
        "options": {"check_magic": check_magic, "find_duplicates": find_duplicates},
        "stats": {
            "total_dirs": total_dirs,
            "total_files": total_files,
            "total_bytes": total_bytes,
            "total_size_human": format_bytes(total_bytes),
            "top_extensions": dict(ext_counts.most_common(12)),
        },
        "counts": {
            "cross_stage_misplacements": len(cross_stage_issues),
            "cross_subject_contaminations": len(cross_subject_issues),
            "legacy_top_dirs": len(legacy_top_issues),
            "duplicate_submodule_aliases": len(duplicate_submodule_issues),
            "brand_spelling_drifts": len(brand_drift_issues),
            "duplicate_numbered_dirs": len(duplicate_numbered_dirs),
            "zero_byte_files": len(zero_byte_files),
            "temp_or_split_files": len(temp_or_split_files),
            "corrupt_files": len(corrupt_files),
            "forbidden_canvas_files": len(canvas_files),
            "illegal_name_files": len(illegal_name_files),
            "exact_duplicate_groups": len(duplicate_groups),
        },
        "findings": {
            "cross_stage_misplacements": cross_stage_issues[:max_samples],
            "cross_subject_contaminations": cross_subject_issues[:max_samples],
            "legacy_top_dirs": legacy_top_issues,
            "duplicate_submodule_aliases": duplicate_submodule_issues[:max_samples],
            "brand_spelling_drifts": brand_drift_issues[:max_samples],
            "duplicate_numbered_dirs": duplicate_numbered_dirs[:max_samples],
            "zero_byte_files": zero_byte_files[:max_samples],
            "temp_or_split_files": temp_or_split_files[:max_samples],
            "corrupt_files": corrupt_files[:max_samples],
            "forbidden_canvas_files": canvas_files[:max_samples],
            "illegal_name_files": illegal_name_files[:max_samples],
            "exact_duplicate_groups": duplicate_groups[:max_samples],
        },
    }


def _is_rel(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def render_markdown(report: dict[str, Any]) -> str:
    stats = report["stats"]
    counts = report["counts"]
    findings = report["findings"]
    lines = [
        "# `/Volumes/Whw` 资料库只读体检报告",
        "",
        f"- **审计时间**: `{report['audited_at']}`",
        f"- **扫描范围**: `{report['scan_root']}`",
        f"- **统计概览**: `{stats['total_dirs']}` 个目录 / `{stats['total_files']}` 个文件 / `{stats['total_size_human']}`",
        "",
        "## 异常计数汇总",
        "",
        "| 检查维度 | 发现数量 |",
        "| :--- | :---: |",
    ]
    labels = [
        ("跨学段错放", "cross_stage_misplacements"),
        ("跨学科污染（非数学混入）", "cross_subject_contaminations"),
        ("历史非标准顶层目录", "legacy_top_dirs"),
        ("重复子目录别名", "duplicate_submodule_aliases"),
        ("教辅品牌拼写漂移", "brand_spelling_drifts"),
        ("重复编号副本目录 (`(1)/(2)`)", "duplicate_numbered_dirs"),
        ("0 字节空文件", "zero_byte_files"),
        ("残留临时文件 / 未合并分卷", "temp_or_split_files"),
        ("损坏 PDF / ZIP 文件", "corrupt_files"),
        ("违规 `.canvas` 文件", "forbidden_canvas_files"),
        ("非法跨平台文件名字符", "illegal_name_files"),
        ("精确重复文件组（同 SHA256）", "exact_duplicate_groups"),
    ]
    for title, key in labels:
        lines.append(f"| {title} | {counts[key]} |")

    def _section(title: str, items: list[Any], fmt) -> None:
        if not items:
            return
        lines.extend(["", f"## {title}", ""])
        for it in items[:25]:
            lines.append(f"- {fmt(it)}")
        if len(items) > 25:
            lines.append(f"- *...其余 {len(items) - 25} 项见 JSON 报告*")

    _section("跨学段错放", findings["cross_stage_misplacements"], lambda x: f"`{x['path']}` — {x['reason']}")
    _section("跨学科污染", findings["cross_subject_contaminations"], lambda x: f"`{x['path']}` — {x['reason']}")
    _section("重复子目录别名", findings["duplicate_submodule_aliases"], lambda x: f"`{x['path']}` → 建议规范为 `{x['canonical']}`")
    _section("品牌拼写漂移", findings["brand_spelling_drifts"], lambda x: f"`{x['path']}` → 建议规范为 `{x['canonical']}`")
    _section("违规 `.canvas` 文件", findings["forbidden_canvas_files"], lambda x: f"`{x}`")
    _section("残留临时文件/未合并分卷", findings["temp_or_split_files"], lambda x: f"`{x['path']}` ({', '.join(x['errors'])})")
    _section("损坏文件", findings["corrupt_files"], lambda x: f"`{x['path']}` ({', '.join(x['errors'])})")
    _section("0 字节空文件", findings["zero_byte_files"], lambda x: f"`{x}`")

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="/Volumes/Whw 只读盘点与质量体检脚本")
    parser.add_argument("--volume", type=Path, default=None, help="卷根目录，默认 /Volumes/Whw")
    parser.add_argument("--scope", type=Path, default=None, help="可选局部扫描子目录")
    parser.add_argument("--check-magic", action="store_true", help="逐一校验 PDF/ZIP 文件魔数（耗时略长）")
    parser.add_argument("--find-duplicates", action="store_true", help="按大小预筛 + SHA256 精确查重")
    parser.add_argument("--max-depth", type=int, default=None, help="限制递归深度（如 4，用于超大外置 NTFS 磁盘快速结构体检）")
    parser.add_argument("--allow-non-mount", action="store_true", help="仅测试环境允许非挂载目录")
    parser.add_argument("--out", type=Path, default=None, help="输出 JSON 路径")
    parser.add_argument("--md", type=Path, default=None, help="输出 Markdown 报告路径")
    args = parser.parse_args(argv)

    report = audit_library(
        volume_root=args.volume,
        scope=args.scope,
        check_magic=args.check_magic,
        find_duplicates=args.find_duplicates,
        allow_non_mount=args.allow_non_mount,
        max_depth=args.max_depth,
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(render_markdown(report), encoding="utf-8")

    print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
