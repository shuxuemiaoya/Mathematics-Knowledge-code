#!/usr/bin/env python3
"""Atomic-unit-preserving Dry-Run planner, transactional applier, and rollback tool for /Volumes/Whw."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import archive_journal as journal_io

from whw_guard import (
    GuardError,
    assert_safe_write_target,
    load_contract,
)

_PAN_NAMER_DIR = (
    Path(__file__).resolve().parents[2]
    / "pan-materials-organizer"
    / "skills"
    / "quark-pan-organizer"
    / "scripts"
)
if _PAN_NAMER_DIR.is_dir() and str(_PAN_NAMER_DIR) not in sys.path:
    sys.path.insert(0, str(_PAN_NAMER_DIR))
try:
    import doc_namer as _doc_namer
except ImportError:
    _doc_namer = None  # type: ignore


EDITION_PATTERNS = [
    ("人教A版", ("人教A版", "人教a版", "RJA")),
    ("人教B版", ("人教B版", "人教b版", "RJB")),
    ("人教版", ("人教版", "人教", "PEP", "RJ")),
    ("北师大版", ("北师大版", "北师大", "北师", "BSD")),
    ("苏教版", ("苏教版", "苏教", "SJ")),
    ("沪教版", ("沪教版", "沪教")),
    ("浙教版", ("浙教版", "浙教")),
    ("冀教版", ("冀教版", "冀教")),
    ("湘教版", ("湘教版", "湘教")),
    ("青岛版", ("青岛版", "青岛")),
    ("统编版", ("统编版", "部编版")),
]

ATOMIC_HINT_RE = re.compile(
    r"(义务教育教科书|电子课本|必修|选择性必修|一二三四五六七八九|[1-9]年级|[789][上下]|上册|下册|全套|全一册|导学案|202\d版)"
)
CONTENT_EXTS = frozenset({".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".zip", ".rar", ".mp4"})


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s)")


def _estimate_pdf_pages(path: Path) -> int:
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


def _normalize_unit_name(name: str) -> str:
    """Normalize book/series directory name to match minor edition/volume wording variants."""
    s = name.strip().lower()
    s = re.sub(r"[\(（]\s*\d+\s*[\)）]$", "", s)
    s = s.replace("北师大版", "北师版").replace("北师大", "北师")
    s = s.replace("人教a版", "rja").replace("人教b版", "rjb")
    s = s.replace("上册", "上").replace("下册", "下")
    s = re.sub(r"[\s·•・\-_—–\(\)（）\[\]【】《》<>.,，。:：/\\]+", "", s)
    return s


def _find_matching_existing_dir(target_dir: Path, unit_name: str) -> Path | None:
    """Find an exact or normalized-equivalent existing subdirectory under target_dir."""
    exact = target_dir / unit_name
    if exact.is_dir():
        return exact
    if not target_dir.is_dir():
        return None
    norm = _normalize_unit_name(unit_name)
    if not norm:
        return None
    matches = [d for d in sorted(target_dir.iterdir()) if d.is_dir() and _normalize_unit_name(d.name) == norm]
    return matches[0] if len(matches) == 1 else None


def _dir_file_hashes(root: Path) -> dict[str, tuple[Path, str]]:
    res: dict[str, tuple[Path, str]] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or p.name in ("manifest.json", "materials_manifest.json"):
            continue
        rel = p.relative_to(root).as_posix()
        res[rel] = (p, _sha256_file(p))
    return res


def _compare_conflicting_files(src: Path, dst: Path) -> dict[str, Any]:
    s_bytes = src.stat().st_size
    d_bytes = dst.stat().st_size
    comp: dict[str, Any] = {
        "source_bytes": s_bytes,
        "target_bytes": d_bytes,
    }
    if src.suffix.lower() == ".pdf" and dst.suffix.lower() == ".pdf":
        s_pages = _estimate_pdf_pages(src)
        d_pages = _estimate_pdf_pages(dst)
        comp["source_pages"] = s_pages
        comp["target_pages"] = d_pages
        if s_pages > 0 and d_pages > 0:
            if s_pages == d_pages:
                comp["recommendation"] = (
                    f"两者均为 {s_pages} 页（体积差 {abs(s_bytes - d_bytes) / 1048576:.2f} MB），"
                    "大概率为同书重存差异；遵循每份文件只保留一份，建议保留库内既有版本并清理源副本"
                )
            elif s_pages > d_pages + 20:
                comp["recommendation"] = (
                    f"源版本页数更多（{s_pages} 页 vs 库内 {d_pages} 页），库内可能为试读/残缺版，建议人工确认后替换"
                )
            elif d_pages > s_pages + 20:
                comp["recommendation"] = (
                    f"库内版本页数更多（{d_pages} 页 vs 源 {s_pages} 页），源可能为试读/残缺版，建议保留库内版本并删除源"
                )
            else:
                comp["recommendation"] = f"页数相近（源 {s_pages} 页 vs 库内 {d_pages} 页），请人工二选一仅保留一份"
    return comp


def is_atomic_material_dir(path: Path) -> bool:
    """Detect whether a directory is an indivisible single-book/series atomic unit."""
    if not path.is_dir():
        return False
    children = [c for c in path.iterdir() if not c.name.startswith(".") and c.name != "manifest.json"]
    if not children:
        return False
    sub_dirs = [c for c in children if c.is_dir()]
    files = [c for c in children if c.is_file() and c.suffix.lower() in CONTENT_EXTS]

    # Direct leaf folder containing material files (e.g. a textbook edition set or book with answers)
    if files and not sub_dirs:
        return True
    # Folder named like a concrete book/series with small nested helper dirs (e.g. 答案/课件/视频/images/分年级子目录)
    helper_names = {"答案", "解析", "答案解析", "课件", "视频", "videos", "images", "狂K重点", "正文"}
    grade_sub_re = re.compile(r"^([1-6一二三四五六][上下]|第?\d+册)")
    if ATOMIC_HINT_RE.search(path.name) and all(
        d.name in helper_names or "答案" in d.name or "解析" in d.name or grade_sub_re.search(d.name)
        for d in sub_dirs
    ):
        return True
    return False


def _detect_stage(text: str) -> str:
    cleaned = text.replace("中小学", "")
    if any(k in cleaned for k in ("高中", "高考", "必修", "选择性必修", "选必", "高一", "高二", "高三", "人教A版", "人教B版")):
        return "高中"
    if any(k in cleaned for k in ("初中", "中考", "七年级", "八年级", "九年级", "初一", "初二", "初三", "7上", "7下", "8上", "8下", "9上", "9下")):
        return "初中"
    if any(
        k in cleaned
        for k in (
            "小学", "小升初", "一年级", "二年级", "三年级", "四年级", "五年级", "六年级",
            "1-6年级", "1~6年级", "1—6年级", "AMC8",
            "一上", "一下", "二上", "二下", "三上", "三下", "四上", "四下", "五上", "五下", "六上", "六下",
        )
    ):
        return "小学"
    return ""


def _detect_edition(text: str) -> str:
    for canonical, aliases in EDITION_PATTERNS:
        if any(a in text for a in aliases):
            return canonical
    return ""


def _detect_brand(text: str, brand_aliases: dict[str, str]) -> str:
    for alias, canonical in sorted(brand_aliases.items(), key=lambda kv: len(kv[0]), reverse=True):
        if alias in text:
            return canonical
    return ""


def classify_item(
    item: Path,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Heuristically classify a file or atomic directory into /Volumes/Whw/数学妙呀资料 relative path."""
    cfg = contract or load_contract()
    brand_aliases = cfg["library_taxonomy"]["brand_aliases"]
    context_text = f"{item.parent.name} {item.name}"
    if item.is_dir():
        sample_names = " ".join(c.name for c in list(item.iterdir())[:8])
        context_text = f"{context_text} {sample_names}"

    stage = _detect_stage(context_text)
    edition = _detect_edition(context_text)
    brand = _detect_brand(context_text, brand_aliases)

    if not stage:
        return {
            "stage": "其他",
            "relative_dir": "其他/未分类",
            "confidence": "low",
            "reason": "无法从名称与上下文高置信度判断学段，安全降级至 其他/未分类",
        }

    # 1. Textbooks (课本)
    if any(k in context_text for k in ("义务教育教科书", "电子课本", "课本", "教科书", "电子教材")):
        year_match = re.search(r"(20\d{2})\s*版", context_text)
        if year_match and edition:
            rel_dir = f"{stage}/课本/【{year_match.group(1)}版】【{edition}】"
        elif edition:
            rel_dir = f"{stage}/课本/{edition}"
        else:
            rel_dir = f"{stage}/课本"
        return {
            "stage": stage,
            "relative_dir": rel_dir,
            "confidence": "high",
            "reason": f"识别为{stage}电子课本（版本={edition or '通用'}）",
        }

    # 2. Olympiad / Strong Base (奥数 / 强基)
    if any(k in context_text for k in ("奥数", "竞赛", "AMC8", "AMC10", "AMC12", "小蓝本", "强基")):
        mod = "强基" if (stage == "高中" and "强基" in context_text) else "奥数"
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{mod}",
            "confidence": "high",
            "reason": f"识别为{stage}{mod}竞赛资料",
        }

    # 3. Formula / Papers / Journals
    if any(k in context_text for k in ("公式总结", "二级结论", "公式大全", "知识清单")):
        return {
            "stage": stage,
            "relative_dir": f"{stage}/公式总结",
            "confidence": "high",
            "reason": f"识别为{stage}公式总结/知识清单",
        }
    if any(k in context_text for k in ("论文", "数学教学通讯", "中学数学", "中学生数理化")):
        return {
            "stage": stage,
            "relative_dir": f"{stage}/论文",
            "confidence": "high",
            "reason": f"识别为{stage}教研期刊/论文",
        }

    # 4. General Review vs Classroom Sync
    is_review = any(k in context_text for k in ("总复习", "一轮", "二轮", "三轮", "高考", "中考", "冲刺", "真题"))
    top_mod = "总复习" if is_review else "课堂同步"

    if brand:
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{top_mod}/教辅/{brand}",
            "confidence": "high",
            "reason": f"识别为{stage}{top_mod}教辅（品牌={brand}）",
        }
    if any(k in context_text for k in ("试卷", "单元测试", "月考", "期中", "期末", "真题", "模拟卷", "联考")):
        sub = "真题" if ("真题" in context_text and is_review) else "试卷"
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{top_mod}/{sub}",
            "confidence": "high",
            "reason": f"识别为{stage}{top_mod}{sub}",
        }
    if any(k in context_text for k in ("讲义", "教案", "导学案")):
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{top_mod}/讲义",
            "confidence": "medium",
            "reason": f"识别为{stage}{top_mod}讲义",
        }
    if any(k in context_text for k in ("专题", "专项", "压轴题", "题型")):
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{top_mod}/专题",
            "confidence": "medium",
            "reason": f"识别为{stage}{top_mod}专题资料",
        }
    if any(k in context_text for k in ("题库", "同步练习", "习题")):
        return {
            "stage": stage,
            "relative_dir": f"{stage}/{top_mod}/题库",
            "confidence": "medium",
            "reason": f"识别为{stage}{top_mod}题库",
        }

    return {
        "stage": "其他",
        "relative_dir": "其他/未分类",
        "confidence": "low",
        "reason": f"仅识别出学段({stage})，缺少明确模块/品牌特征，建议人工或 LLM 语义复核后归档",
    }


def collect_candidate_units(source: Path) -> list[Path]:
    """Collect atomic directories and standalone files from source without breaking atomic sets."""
    if source.is_file():
        return [source]
    if is_atomic_material_dir(source):
        return [source]

    units: list[Path] = []
    for entry in sorted(source.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.name in ("manifest.json", "materials_manifest.json"):
            continue
        if entry.is_file():
            units.append(entry)
        elif entry.is_dir():
            if is_atomic_material_dir(entry):
                units.append(entry)
            else:
                units.extend(collect_candidate_units(entry))
    return units


def _suggest_unit_naming(unit: Path) -> dict[str, Any] | None:
    """使用 doc_namer 为本地文件（读前3页）或目录（极简 年份+名字/单名字）生成规范名建议。"""
    if _doc_namer is None:
        return None
    if unit.is_file():
        res = _doc_namer.standardize_local_file(unit, parent_context=unit.parent.name, max_pages=3)
        meta = res["metadata"]
        if res["suggested_name"] and meta.get("title") and meta.get("subject_full"):
            return {
                "original_name": unit.name,
                "suggested_name": res["suggested_name"],
                "needs_rename": res["needs_rename"],
                "needs_ocr_or_qa": res["needs_ocr_or_qa"],
                "extract_method": res["extract_method"],
                "metadata": meta,
            }
        return None
    if unit.is_dir():
        sample_texts: list[str] = []
        for child in sorted(unit.iterdir())[:3]:
            if child.is_file() and child.suffix.lower() in (".pdf", ".docx", ".doc", ".txt"):
                ext_res = _doc_namer.extract_first_pages_text(child, max_pages=3)
                if ext_res.get("text"):
                    sample_texts.append(ext_res["text"])
        res = _doc_namer.standardize_folder_name(unit.name, sample_child_texts=sample_texts)
        if res["suggested_name"]:
            return {
                "original_name": unit.name,
                "suggested_name": res["suggested_name"],
                "needs_rename": res["needs_rename"],
                "metadata": res["metadata"],
            }
    return None


def create_plan(
    source: Path,
    library_root: Path,
    volume_root: Path | None = None,
    mode: str = "move",
    allow_non_mount: bool = False,
    normalize_names: bool = False,
) -> dict[str, Any]:
    """Build a read-only dry-run migration plan without mutating any files."""
    if mode not in ("copy", "move"):
        raise ValueError(f"Unsupported mode: {mode}")
    if not source.exists():
        raise FileNotFoundError(f"源路径不存在: {source}")

    contract = load_contract()
    vol = volume_root if volume_root is not None else library_root.parent
    vol_status = assert_safe_write_target(
        library_root,
        volume_root=vol,
        require_inside_library=True,
        allow_non_mount=allow_non_mount,
        require_writable=False,
        contract=contract,
    )

    units = collect_candidate_units(source.resolve())
    actions: list[dict[str, Any]] = []
    planned_targets: set[str] = set()

    for unit in units:
        if unit.suffix.lower() == ".canvas":
            actions.append(
                {
                    "source": str(unit),
                    "target": "",
                    "unit_type": "file",
                    "status": "blocked",
                    "confidence": "high",
                    "reason": "禁止向资料库写入 .canvas 文件",
                }
            )
            continue

        cls = classify_item(unit, contract=contract)
        target_dir = library_root.resolve() / cls["relative_dir"]
        naming_info = _suggest_unit_naming(unit)
        unit_target_name = (
            naming_info["suggested_name"]
            if normalize_names and naming_info and naming_info.get("suggested_name")
            else unit.name
        )
        target_path = target_dir / unit_target_name
        target_key = str(target_path)

        status = "ready"
        reason = cls["reason"]
        extra: dict[str, Any] = {}
        if naming_info:
            extra["naming_suggestion"] = naming_info

        if cls["confidence"] == "low":
            status = "needs_review"
        elif unit.is_dir():
            matched_dir = _find_matching_existing_dir(target_dir, unit_target_name)
            if matched_dir is not None:
                target_path = matched_dir
                target_key = str(matched_dir)
                src_map = _dir_file_hashes(unit)
                dst_map = _dir_file_hashes(matched_dir)
                dst_hash_to_rel = {h: rel for rel, (_, h) in dst_map.items()}
                dup_rels = [rel for rel, (_, h) in src_map.items() if h in dst_hash_to_rel]
                missing_rels = [rel for rel, (_, h) in src_map.items() if h not in dst_hash_to_rel]
                name_conflicts = [rel for rel in missing_rels if (matched_dir / rel).exists()]
                if not src_map:
                    status = "needs_review"
                    reason = "源目录无有效内容文件"
                elif not missing_rels:
                    status = "duplicate"
                    reason = (
                        f"源目录全部 {len(dup_rels)} 个文件均已存在于库内等价目录（SHA256 一致），"
                        f"遵循每份文件只保留一份原则将清理源重复目录: {matched_dir}"
                    )
                    extra["duplicate_files"] = dup_rels
                elif not name_conflicts:
                    status = "merge_missing"
                    reason = (
                        f"库内等价目录已存在，其中 {len(dup_rels)} 个文件重复、{len(missing_rels)} 个文件缺失；"
                        f"将仅补齐缺失文件并清理重复源副本: {matched_dir}"
                    )
                    extra["merge_missing_files"] = missing_rels
                    extra["duplicate_files"] = dup_rels
                    planned_targets.add(target_key)
                else:
                    status = "conflict"
                    reason = f"库内等价目录存在同名但内容不同文件（{len(name_conflicts)} 项），严禁静默覆盖: {matched_dir}"
                    extra["conflict_files"] = name_conflicts
            elif target_key in planned_targets:
                status = "conflict"
                reason = f"本次计划存在同名目标冲突，严禁静默覆盖或生成副本共存: {target_path}"
            else:
                planned_targets.add(target_key)
        elif target_path.exists():
            if (
                unit.is_file()
                and target_path.is_file()
                and unit.stat().st_size == target_path.stat().st_size
                and _sha256_file(unit) == _sha256_file(target_path)
            ):
                status = "duplicate"
                reason = f"目标已存在同内容文件（SHA256 一致），遵循每份文件只保留一份原则将清理源重复副本: {target_path}"
            else:
                status = "conflict"
                reason = f"目标已存在同名但内容不同项，严禁静默覆盖或生成副本共存: {target_path}"
                if unit.is_file() and target_path.is_file():
                    extra["comparison"] = _compare_conflicting_files(unit, target_path)
        elif target_key in planned_targets:
            status = "conflict"
            reason = f"本次计划存在同名目标冲突，严禁静默覆盖或生成副本共存: {target_path}"
        else:
            planned_targets.add(target_key)

        actions.append(
            {
                "source": str(unit),
                "target": str(target_path),
                "relative_dir": cls["relative_dir"],
                "unit_type": "atomic_dir" if unit.is_dir() else "file",
                "status": status,
                "confidence": cls["confidence"],
                "reason": reason,
                **extra,
            }
        )

    return {
        "schema_version": "1.0",
        "created_at": _now_iso(),
        "dry_run": True,
        "mode": mode,
        "source": str(source.resolve()),
        "volume_root": str(vol.resolve()),
        "library_root": str(library_root.resolve()),
        "volume_writable": bool(vol_status["writable"]) if vol_status else True,
        "summary": {
            "total": len(actions),
            "ready": sum(1 for a in actions if a["status"] == "ready"),
            "duplicate": sum(1 for a in actions if a["status"] == "duplicate"),
            "merge_missing": sum(1 for a in actions if a["status"] == "merge_missing"),
            "needs_review": sum(1 for a in actions if a["status"] == "needs_review"),
            "conflict": sum(1 for a in actions if a["status"] == "conflict"),
            "blocked": sum(1 for a in actions if a["status"] == "blocked"),
        },
        "actions": actions,
    }


def _copy_file_ntfs_safe(src: str | Path, dst: str | Path) -> str:
    """Byte-copy safe for NTFS mounts where macOS BSD chflags() inside copy2() raises EPERM."""
    shutil.copyfile(src, dst)
    try:
        st = os.stat(src)
        os.utime(dst, (st.st_atime, st.st_mtime))
    except OSError:
        pass
    return str(dst)


def _safe_move_unit(src: Path, dst: Path) -> None:
    """Safely move a file or directory without relying on unsafe cross-parent NTFS directory rename().

    Paragon ufsd_NTFS on macOS can fail cross-directory os.rename() on directories with EEXIST
    after unlinking the source dirent, and copy2()'s BSD chflags() can raise EPERM on NTFS flags.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        if src.parent.resolve() == dst.parent.resolve():
            os.rename(src, dst)
            return
        shutil.copytree(src, dst, copy_function=_copy_file_ntfs_safe)
        src_files = sorted(
            (p.relative_to(src).as_posix(), p.stat().st_size)
            for p in src.rglob("*")
            if p.is_file()
        )
        dst_files = sorted(
            (p.relative_to(dst).as_posix(), p.stat().st_size)
            for p in dst.rglob("*")
            if p.is_file()
        )
        if src_files != dst_files:
            raise RuntimeError(f"安全移动复核失败（文件数或大小不一致），保留源目录: {src}")
        shutil.rmtree(src)
    else:
        tmp = dst.with_name(dst.name + ".moving.tmp")
        _copy_file_ntfs_safe(src, tmp)
        if tmp.stat().st_size != src.stat().st_size:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"安全移动复核失败（字节数不一致），保留源文件: {src}")
        os.replace(tmp, dst)
        src.unlink()


def _prepare_action(action, mode, include_unclassified):
    """Freeze exact content and undo destinations before any filesystem mutation."""
    status = action["status"]
    src, dst = Path(action["source"]), Path(action["target"])
    record = {"source": str(src), "target": str(dst), "unit_type": action["unit_type"],
              "mode": mode, "ops": [], "state": "active", "directories": []}

    def skip(reason):
        record.update(state="skipped", skip_reason=reason)
        return record

    if status in {"blocked", "conflict"}:
        return skip(status)
    if status == "needs_review" and not include_unclassified:
        return skip("needs_review_not_approved")
    if not src.exists():
        return skip("source_missing")
    if status in {"duplicate", "merge_missing"} and src.is_dir() and dst.is_dir():
        if status == "duplicate" and mode == "copy":
            return skip("exact_duplicate_in_target")
        source = journal_io.snapshot(src)
        target = journal_io.snapshot(dst)
        by_hash = {digest: dst / rel for rel, digest in target.items() if digest is not None}
        record["mode"] = "dedup_remove_dir" if status == "duplicate" else "merge_missing_dir"
        for rel, digest in source.items():
            if digest is None:
                if mode == "move":
                    record["directories"].append(str(src / rel))
                continue
            if digest in by_hash:
                if mode == "move":
                    record["ops"].append(journal_io.operation(
                        src / rel, by_hash[digest], "dedup", {".": digest}))
            elif status == "duplicate" or os.path.lexists(dst / rel):
                return skip("dir_content_changed_or_conflicting")
            else:
                record["ops"].append(journal_io.operation(src / rel, dst / rel, mode, {".": digest}))
        return record
    if status == "duplicate":
        if mode != "move" or not (src.is_file() and dst.is_file()):
            return skip("exact_duplicate_in_target")
        content = journal_io.snapshot(src)
        if journal_io.snapshot(dst) != content:
            return skip("duplicate_recheck_failed")
        record["mode"] = "dedup_remove"
        record["ops"].append(journal_io.operation(src, dst, "dedup", content))
    elif status == "merge_missing":
        return skip("merge_missing_dir_unavailable")
    elif os.path.lexists(dst):
        return skip("target_exists_at_apply")
    else:
        record["ops"].append(journal_io.operation(src, dst, mode, journal_io.snapshot(src)))
    return record


def _guard_action(action, vol, lib, journal_path, allow_non_mount):
    if action["status"] in {"blocked", "conflict"}:
        return
    src, dst = Path(action["source"]).resolve(), Path(action["target"]).resolve()
    if not dst.is_relative_to(lib) or src.is_relative_to(dst) or dst.is_relative_to(src):
        raise GuardError(f"源与目标重叠或超出归档范围：{src} → {dst}")
    if any(journal_path.is_relative_to(p) for p in (src, dst)):
        raise GuardError("请将归档日志放在本次搬移单元以外")
    for path in (src, dst):
        assert_safe_write_target(path, volume_root=vol, require_inside_library=path == dst,
                                 allow_non_mount=allow_non_mount)


def apply_plan(plan, journal_path, include_unclassified=False, allow_non_mount=False):
    """Start or resume an approved plan with the same journal and options."""
    vol, lib = Path(plan["volume_root"]), Path(plan["library_root"]).resolve()
    journal_path = Path(journal_path).resolve()
    for path in (lib, journal_path):
        assert_safe_write_target(path, volume_root=vol, require_inside_library=path == lib,
                                 allow_non_mount=allow_non_mount)
    signature = hashlib.sha256(json.dumps([plan, include_unclassified], sort_keys=True).encode()).hexdigest()
    for action in plan["actions"]:
        _guard_action(action, vol, lib, journal_path, allow_non_mount)

    with journal_io.journal_lock(lib / ".materials-runs" / "archive"), journal_io.journal_lock(journal_path):
        if journal_path.exists():
            state = json.loads(journal_path.read_text(encoding="utf-8"))
            if state.get("plan_sha256") != signature:
                raise GuardError("日志与计划或选项不匹配，请使用原计划恢复或为新任务指定新日志")
            if state["status"] in {"rolling_back", "rolled_back"}:
                raise GuardError("本次归档已进入回滚，不能继续 apply")
        else:
            state = {"schema_version": "2.0", "plan_sha256": signature, "status": "applying",
                     "volume_root": str(vol), "library_root": str(lib), "mode": plan["mode"],
                     "actions": [{"state": "pending", "source": a["source"], "target": a["target"]}
                                 for a in plan["actions"]],
                     "executed": [], "skipped": [], "executed_count": 0, "skipped_count": 0}
            journal_io.save(journal_path, state)

        def checkpoint():
            journal_io.save(journal_path, state)

        if state["status"] == "completed":
            return state
        for i, action in enumerate(plan["actions"]):
            rec = state["actions"][i]
            if rec["state"] in {"completed", "skipped"}:
                continue
            if rec["state"] == "pending":
                rec = _prepare_action(action, plan["mode"], include_unclassified)
                # On rollback remove only empty target folders created for this action.
                missing_dirs = set()
                if rec["state"] != "skipped":
                    for op in rec["ops"]:
                        parent = Path(op["target"]).parent
                        while parent != lib and not parent.exists():
                            missing_dirs.add(parent)
                            parent = parent.parent
                rec["new_target_dirs"] = [str(p) for p in sorted(
                    missing_dirs, key=lambda p: (-len(p.parts), str(p)))]
                state["actions"][i] = rec
                if rec["state"] == "skipped":
                    state["skipped"].append({**action, "skip_reason": rec["skip_reason"]})
                    state["skipped_count"] += 1
                checkpoint()
            if rec["state"] == "skipped":
                continue
            for op in rec["ops"]:
                journal_io.advance(op, checkpoint)
            for directory in reversed(rec["directories"]):
                p = Path(directory)
                if p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
            rec["state"] = "completed"
            state["executed"].append({k: rec[k] for k in ("source", "target", "mode", "unit_type")})
            state["executed_count"] += 1
            checkpoint()
        state.update(status="completed", applied_at=_now_iso())
        checkpoint()
        return state


def rollback_journal(journal_path: Path, allow_non_mount: bool = False) -> dict[str, Any]:
    journal_path = Path(journal_path).resolve()
    if not journal_path.is_file():
        raise FileNotFoundError(journal_path)
    header = json.loads(journal_path.read_text(encoding="utf-8"))
    vol, lib = Path(header["volume_root"]), Path(header["library_root"])
    assert_safe_write_target(lib, volume_root=vol, allow_non_mount=allow_non_mount)
    with journal_io.journal_lock(lib / ".materials-runs" / "archive"), journal_io.journal_lock(journal_path):
        state = json.loads(journal_path.read_text(encoding="utf-8"))
        if state.get("schema_version") != "2.0":
            return _rollback_legacy(journal_path, allow_non_mount)

        def checkpoint():
            journal_io.save(journal_path, state)

        restored, errors = [], []
        state["status"] = "rolling_back"
        checkpoint()
        for rec in reversed(state["actions"]):
            if rec["state"] not in {"completed", "active"}:
                continue
            try:
                _guard_action({**rec, "status": "ready"}, vol, lib, journal_path, allow_non_mount)
                for op in reversed(rec["ops"]):
                    journal_io.undo(op, checkpoint)
                for directory in rec["new_target_dirs"]:
                    p = Path(directory)
                    if p.is_dir() and not any(p.iterdir()):
                        p.rmdir()
                for directory in rec["directories"]:
                    Path(directory).mkdir(parents=True, exist_ok=True)
                rec["state"] = "undone"
                restored.append({k: rec[k] for k in ("source", "target", "mode")})
                checkpoint()
            except (OSError, GuardError) as exc:
                errors.append(f"回滚失败 {rec['target']}: {exc}")
                break
        if not errors:
            state["status"] = "rolled_back"
            checkpoint()
        return {"journal": str(journal_path), "rolled_back_at": _now_iso(),
                "restored_count": len(restored), "error_count": len(errors),
                "restored": restored, "errors": errors}


def _rollback_legacy(
    journal_path: Path,
    allow_non_mount: bool = False,
) -> dict[str, Any]:
    """Undo all actions recorded in a move-journal.json in reverse order."""
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    vol = Path(journal["volume_root"])
    contract = load_contract()

    restored: list[dict[str, str]] = []
    errors: list[str] = []

    for rec in reversed(journal.get("executed", [])):
        src = Path(rec["source"])
        dst = Path(rec["target"])
        mode = rec["mode"]
        try:
            assert_safe_write_target(
                dst,
                volume_root=vol,
                require_inside_library=True,
                allow_non_mount=allow_non_mount,
                contract=contract,
            )
            if not dst.exists():
                errors.append(f"回滚目标已不存在: {dst}")
                continue
            if mode == "move":
                _safe_move_unit(dst, src)
            elif mode == "dedup_remove":
                src.parent.mkdir(parents=True, exist_ok=True)
                _copy_file_ntfs_safe(dst, src)
            elif mode == "dedup_remove_dir":
                for pair in rec.get("restore_map", []):
                    sp = Path(pair["source"])
                    dp = Path(pair["target"])
                    sp.parent.mkdir(parents=True, exist_ok=True)
                    _copy_file_ntfs_safe(dp, sp)
            elif mode == "merge_missing_dir":
                tmode = rec.get("transfer_mode", "move")
                for pair in rec.get("moved_files", []):
                    sp = Path(pair["source"])
                    dp = Path(pair["target"])
                    if dp.exists():
                        if tmode == "move":
                            _safe_move_unit(dp, sp)
                        else:
                            dp.unlink()
                for pair in rec.get("dedup_files", []):
                    sp = Path(pair["source"])
                    dp = Path(pair["target"])
                    sp.parent.mkdir(parents=True, exist_ok=True)
                    _copy_file_ntfs_safe(dp, sp)
            else:
                if dst.is_dir():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()
            restored.append({"source": str(src), "target": str(dst), "mode": mode})
        except (OSError, GuardError) as exc:
            errors.append(f"回滚失败 {dst}: {exc}")

    return {
        "journal": str(journal_path),
        "rolled_back_at": _now_iso(),
        "restored_count": len(restored),
        "error_count": len(errors),
        "restored": restored,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="/Volumes/Whw 原子防拆分预检、事务归档与回滚工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="只读预检 (--dry-run)，生成归档迁移计划 JSON")
    p_plan.add_argument("--source", "-s", type=Path, required=True)
    p_plan.add_argument("--library", "-l", type=Path, default=Path("/Volumes/Whw/数学妙呀资料"))
    p_plan.add_argument("--volume", type=Path, default=None)
    p_plan.add_argument("--mode", choices=("copy", "move"), default="move")
    p_plan.add_argument("--allow-non-mount", action="store_true")
    p_plan.add_argument("--normalize-names", action="store_true", help="按前3页读取规范文件名，按 年份+名字/单名字 精简文件夹名")
    p_plan.add_argument("--out", "-o", type=Path, required=True)

    p_apply = sub.add_parser("apply", help="事务性执行已审阅的 plan.json 并写入回滚日志")
    p_apply.add_argument("--plan", type=Path, required=True)
    p_apply.add_argument("--journal", type=Path, required=True)
    p_apply.add_argument("--include-unclassified", action="store_true", help="将 needs_review 项落盘至 其他/未分类")
    p_apply.add_argument("--allow-non-mount", action="store_true")

    p_rb = sub.add_parser("rollback", help="根据 move-journal.json 一键回滚")
    p_rb.add_argument("--journal", type=Path, required=True)
    p_rb.add_argument("--allow-non-mount", action="store_true")

    p_status = sub.add_parser("status", help="只读查看每项归档的状态")
    p_status.add_argument("--journal", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "status":
            journal = json.loads(args.journal.read_text(encoding="utf-8"))
            actions = [{k: item[k] for k in ("source", "target", "state")} for item in journal.get("actions", [])]
            print(json.dumps({"status": journal.get("status", "legacy"), "actions": actions,
                              "executed_count": journal["executed_count"], "skipped_count": journal["skipped_count"]},
                             ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "plan":
            plan = create_plan(
                source=args.source,
                library_root=args.library,
                volume_root=args.volume,
                mode=args.mode,
                allow_non_mount=args.allow_non_mount,
                normalize_names=args.normalize_names,
            )
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(plan["summary"], ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "apply":
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
            journal = apply_plan(
                plan=plan,
                journal_path=args.journal,
                include_unclassified=args.include_unclassified,
                allow_non_mount=args.allow_non_mount,
            )
            print(
                json.dumps(
                    {
                        "executed_count": journal["executed_count"],
                        "skipped_count": journal["skipped_count"],
                        "journal": str(args.journal),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.cmd == "rollback":
            res = rollback_journal(args.journal, allow_non_mount=args.allow_non_mount)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["error_count"] == 0 else 1
    except GuardError as exc:
        print(f"GUARD BLOCKED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
