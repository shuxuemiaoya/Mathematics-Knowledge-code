#!/usr/bin/env python3
"""Independent 3-Gate Acceptance QA engine (Gate 1 Acquisition, Gate 2 Archive, Gate 3 Final)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

from whw_guard import (
    compute_sha256,
    format_bytes,
    inspect_file_integrity,
    load_contract,
)
from whw_inventory_audit import audit_library


_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")
_FULL_BOOK_HINT_RE = re.compile(
    r"(教材帮|必刷题|一遍过|知识清单|教材解读|教材全解|电子课本|义务教育教科书|导学案|金版教程|优化设计|步步高|解题觉醒|53|5·3)"
)
_SMALL_DOC_EXEMPT_RE = re.compile(
    r"(试卷|活页|单元测试|月考|期中|期末|真题|模拟卷|联考|练习帮|答案|解析|狂K|目录|试读|样章|单章|课时)"
)
_PREVIEW_MIN_BYTES = 1 * 1024 * 1024
_FULL_BOOK_MIN_PAGES = 80


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def estimate_pdf_pages(path: Path) -> int:
    """Fast dependency-free streaming estimate of PDF page count."""
    count = 0
    tail = b""
    try:
        with path.open("rb") as fp:
            while True:
                chunk = fp.read(4 * 1024 * 1024)
                if not chunk:
                    break
                data = tail + chunk
                count += len(_PDF_PAGE_RE.findall(data))
                tail = data[-32:]
    except OSError:
        return 0
    return count


def gate1_acquisition(staging_dir: Path) -> dict[str, Any]:
    """Gate 1: Verify acquired raw files in staging before touching /Volumes/Whw."""
    contract = load_contract()
    ignored = set(contract["acceptance_policy"]["ignored_system_files"])
    root = staging_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"暂存目录不存在: {root}")

    blocking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    pdf_page_estimates: dict[str, int] = {}
    files_checked = 0
    total_bytes = 0

    manifest_map: dict[str, dict[str, Any]] = {}
    for mf_name in ("manifest.json", "materials_manifest.json"):
        mf = root / mf_name
        if mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                for row in data.get("books", []) or data.get("items", []):
                    rel = row.get("relative_path")
                    if rel:
                        manifest_map[rel] = row
            except (json.JSONDecodeError, OSError) as exc:
                warnings.append({"code": "manifest_parse_error", "path": mf_name, "detail": str(exc)})

    seen_rel: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        cur = Path(dirpath)
        for fname in sorted(filenames):
            if fname in ignored or fname.startswith("._") or fname in ("manifest.json", "materials_manifest.json"):
                continue
            fpath = cur / fname
            rel = fpath.relative_to(root).as_posix()
            seen_rel.add(rel)
            files_checked += 1

            info = inspect_file_integrity(
                fpath,
                check_magic=True,
                compute_hash=(rel in manifest_map and bool(manifest_map[rel].get("sha256"))),
                contract=contract,
            )
            total_bytes += info["size"]
            for err in info["errors"]:
                blocking.append({"code": err, "path": rel})
            for warn in info["warnings"]:
                warnings.append({"code": warn, "path": rel})

            if fpath.suffix.lower() == ".pdf" and not info["errors"]:
                est_pages = estimate_pdf_pages(fpath)
                pdf_page_estimates[rel] = est_pages
                if (
                    info["size"] >= _PREVIEW_MIN_BYTES
                    and 0 < est_pages < _FULL_BOOK_MIN_PAGES
                    and _FULL_BOOK_HINT_RE.search(fname)
                    and not _SMALL_DOC_EXEMPT_RE.search(fname)
                ):
                    blocking.append(
                        {
                            "code": "suspected_preview_sample_pdf",
                            "path": rel,
                            "detail": f"疑似试读/样章版 PDF（估算仅 {est_pages} 页 < {_FULL_BOOK_MIN_PAGES} 页），禁止作为完整版整书入库",
                        }
                    )

            if rel in manifest_map:
                meta = manifest_map[rel]
                exp_bytes = meta.get("bytes")
                if exp_bytes and info["size"] != int(exp_bytes):
                    blocking.append(
                        {
                            "code": "manifest_size_mismatch",
                            "path": rel,
                            "detail": f"{info['size']} != {exp_bytes}",
                        }
                    )
                exp_sha = meta.get("sha256")
                if exp_sha and info["sha256"].lower() != str(exp_sha).lower():
                    blocking.append(
                        {
                            "code": "manifest_sha256_mismatch",
                            "path": rel,
                            "detail": f"{info['sha256'][:12]} != {str(exp_sha)[:12]}",
                        }
                    )

    for rel, meta in manifest_map.items():
        if meta.get("status") in ("downloaded", "skipped") and rel not in seen_rel:
            blocking.append({"code": "manifest_missing_file", "path": rel})

    if files_checked == 0:
        blocking.append({"code": "empty_delivery", "path": str(root)})

    passed = len(blocking) == 0
    return {
        "gate": "gate1_acquisition",
        "evaluated_at": _now_iso(),
        "target": str(root),
        "status": "passed" if passed else "failed",
        "passed": passed,
        "stats": {
            "files_checked": files_checked,
            "total_bytes": total_bytes,
            "total_size_human": format_bytes(total_bytes),
            "manifest_entries": len(manifest_map),
            "pdf_page_estimates": pdf_page_estimates,
        },
        "blocking_count": len(blocking),
        "warning_count": len(warnings),
        "blocking": blocking,
        "warnings": warnings,
    }


def gate2_archive(
    target_scope: Path,
    volume_root: Path | None = None,
    allow_non_mount: bool = False,
) -> dict[str, Any]:
    """Gate 2: Independent taxonomy, placement, duplicate & zero-canvas audit on target scope."""
    audit = audit_library(
        volume_root=volume_root,
        scope=target_scope,
        check_magic=True,
        find_duplicates=True,
        allow_non_mount=allow_non_mount,
    )
    c = audit["counts"]
    blocking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if audit["stats"]["total_files"] == 0:
        blocking.append({"code": "empty_target_scope", "count": 1})
    if c["forbidden_canvas_files"] > 0:
        blocking.append({"code": "forbidden_canvas_files", "count": c["forbidden_canvas_files"]})
    if c["corrupt_files"] > 0:
        blocking.append({"code": "corrupt_files", "count": c["corrupt_files"]})
    if c["zero_byte_files"] > 0:
        blocking.append({"code": "zero_byte_files", "count": c["zero_byte_files"]})
    if c["temp_or_split_files"] > 0:
        blocking.append({"code": "temp_or_split_files", "count": c["temp_or_split_files"]})
    if c["cross_stage_misplacements"] > 0:
        blocking.append({"code": "cross_stage_misplacements", "count": c["cross_stage_misplacements"]})

    for warn_key in (
        "cross_subject_contaminations",
        "duplicate_submodule_aliases",
        "brand_spelling_drifts",
        "duplicate_numbered_dirs",
        "illegal_name_files",
        "exact_duplicate_groups",
    ):
        if c[warn_key] > 0:
            warnings.append({"code": warn_key, "count": c[warn_key]})

    passed = len(blocking) == 0
    return {
        "gate": "gate2_archive",
        "evaluated_at": _now_iso(),
        "target": str(target_scope.resolve()),
        "status": "passed" if passed else "failed",
        "passed": passed,
        "stats": audit["stats"],
        "counts": c,
        "blocking_count": len(blocking),
        "warning_count": len(warnings),
        "blocking": blocking,
        "warnings": warnings,
        "findings": audit["findings"],
    }


def gate3_final(
    target_scope: Path,
    volume_root: Path | None = None,
    allow_non_mount: bool = False,
) -> dict[str, Any]:
    """Gate 3: 100-point final acceptance scorecard and delivery verdict."""
    contract = load_contract()
    threshold = int(contract["acceptance_policy"]["pass_score_threshold"])
    g2 = gate2_archive(target_scope, volume_root=volume_root, allow_non_mount=allow_non_mount)
    c = g2["counts"]

    # Dimension 1: File Integrity (35 pts)
    s_integrity = max(
        0,
        35
        - 10 * (c["corrupt_files"] + c["zero_byte_files"])
        - 8 * c["temp_or_split_files"],
    )
    if g2["stats"]["total_files"] == 0:
        s_integrity = 0

    # Dimension 2: Taxonomy & Placement (30 pts)
    s_taxonomy = max(
        0,
        30
        - 8 * c["cross_stage_misplacements"]
        - 4 * c["cross_subject_contaminations"]
        - 2 * (c["duplicate_submodule_aliases"] + c["brand_spelling_drifts"]),
    )

    # Dimension 3: Atomic Unit & Dedup Hygiene (20 pts)
    s_hygiene = max(
        0,
        20
        - 2 * c["exact_duplicate_groups"]
        - 1 * c["duplicate_numbered_dirs"]
        - 3 * c["illegal_name_files"],
    )

    # Dimension 4: Boundary & Zero-Canvas Safety (15 pts)
    s_safety = 0 if c["forbidden_canvas_files"] > 0 else 15

    total_score = s_integrity + s_taxonomy + s_hygiene + s_safety
    passed = (total_score >= threshold) and (g2["blocking_count"] == 0)

    return {
        "gate": "gate3_final",
        "evaluated_at": _now_iso(),
        "target": g2["target"],
        "status": "passed" if passed else "failed",
        "passed": passed,
        "score": total_score,
        "threshold": threshold,
        "scorecard": {
            "file_integrity": {"score": s_integrity, "max": 35},
            "taxonomy_placement": {"score": s_taxonomy, "max": 30},
            "hygiene_dedup": {"score": s_hygiene, "max": 20},
            "boundary_zero_canvas": {"score": s_safety, "max": 15},
        },
        "stats": g2["stats"],
        "counts": c,
        "blocking_count": g2["blocking_count"],
        "blocking": g2["blocking"],
        "warnings": g2["warnings"],
        "findings": g2["findings"],
    }


def render_final_markdown(report: dict[str, Any]) -> str:
    sc = report["scorecard"]
    verdict = "PASS（验收通过）" if report["passed"] else "FAIL（未通过，需打回或整改）"
    lines = [
        "# 资料获取与整理终审验收报告 (Gate 3)",
        "",
        f"- **验收结论**: **{verdict}**",
        f"- **总分**: **{report['score']} / 100**（及格线 ≥ {report['threshold']} 且阻塞项为 0）",
        f"- **验收目标**: `{report['target']}`",
        f"- **统计规模**: `{report['stats']['total_files']}` 个文件 / `{report['stats']['total_size_human']}`",
        f"- **验收时间**: `{report['evaluated_at']}`",
        "",
        "## 量化评分卡",
        "",
        "| 维度 | 得分 | 满分 |",
        "| :--- | :---: | :---: |",
        f"| 1. 文件完整性（魔数/非空/无残留分卷） | {sc['file_integrity']['score']} | {sc['file_integrity']['max']} |",
        f"| 2. 目录分类合规（无跨学段/跨学科/品牌漂移） | {sc['taxonomy_placement']['score']} | {sc['taxonomy_placement']['max']} |",
        f"| 3. 原子单元与去重卫生（重复/非法字符） | {sc['hygiene_dedup']['score']} | {sc['hygiene_dedup']['max']} |",
        f"| 4. 安全边界与零 Canvas 红线 | {sc['boundary_zero_canvas']['score']} | {sc['boundary_zero_canvas']['max']} |",
        f"| **总计** | **{report['score']}** | **100** |",
    ]
    if report["blocking"]:
        lines.extend(["", "## 阻塞缺陷（必须清零）", ""])
        for b in report["blocking"]:
            lines.append(f"- `{b['code']}`: {b.get('count', b.get('path', ''))}")
    if report["warnings"]:
        lines.extend(["", "## 改进建议（非阻塞告警）", ""])
        for w in report["warnings"]:
            lines.append(f"- `{w['code']}`: {w.get('count', w.get('path', ''))}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="资料获取与整理三阶段独立验收门禁")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("acquisition", help="Gate 1: 获取暂存目录完整性验收")
    p1.add_argument("staging_dir", type=Path)
    p1.add_argument("--out", type=Path, default=None)

    p2 = sub.add_parser("archive", help="Gate 2: /Volumes/Whw 目标作用域分类与卫生验收")
    p2.add_argument("target_scope", type=Path)
    p2.add_argument("--volume", type=Path, default=None)
    p2.add_argument("--allow-non-mount", action="store_true")
    p2.add_argument("--out", type=Path, default=None)

    p3 = sub.add_parser("final", help="Gate 3: 100 分终审验收与交付报告")
    p3.add_argument("target_scope", type=Path)
    p3.add_argument("--volume", type=Path, default=None)
    p3.add_argument("--allow-non-mount", action="store_true")
    p3.add_argument("--out", type=Path, default=None)
    p3.add_argument("--md", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.cmd == "acquisition":
        report = gate1_acquisition(args.staging_dir)
    elif args.cmd == "archive":
        report = gate2_archive(args.target_scope, volume_root=args.volume, allow_non_mount=args.allow_non_mount)
    elif args.cmd == "final":
        report = gate3_final(args.target_scope, volume_root=args.volume, allow_non_mount=args.allow_non_mount)
    else:
        return 1

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.cmd == "final":
        md_text = render_final_markdown(report)
        if args.md:
            args.md.parent.mkdir(parents=True, exist_ok=True)
            args.md.write_text(md_text, encoding="utf-8")
        print(md_text)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
