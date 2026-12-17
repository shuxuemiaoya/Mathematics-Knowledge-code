#!/usr/bin/env python3
"""Build and sync `/Volumes/Whw/数学妙呀资料/文件清单目录` with live `miaomathmap` conversion status."""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from whw_guard import (
    GuardError,
    assert_safe_write_target,
    format_bytes,
    load_contract,
)


STAGE_ORDER = ("小学", "初中", "高中", "其他")
STATUS_BADGE = {
    "converted": "✅ 已转化",
    "partial": "🟡 部分转化",
    "unconverted": "⬜ 未转化",
}

TEXTBOOK_VOLUME_PATTERNS = [
    ("选择性必修第一册", re.compile(r"选择性必修\s*第?[一1]册|选必\s*[一1]")),
    ("选择性必修第二册", re.compile(r"选择性必修\s*第?[二2]册|选必\s*[二2]")),
    ("选择性必修第三册", re.compile(r"选择性必修\s*第?[三3]册|选必\s*[三3]")),
    ("必修第一册", re.compile(r"(?<!选择性)必修\s*第?[一1]册|必修\s*1(?!\d)")),
    ("必修第二册", re.compile(r"(?<!选择性)必修\s*第?[二2]册|必修\s*2(?!\d)")),
    ("一年级上册", re.compile(r"(一年级|1年级)\s*上册?|1上")),
    ("一年级下册", re.compile(r"(一年级|1年级)\s*下册?|1下")),
    ("二年级上册", re.compile(r"(二年级|2年级)\s*上册?|2上")),
    ("二年级下册", re.compile(r"(二年级|2年级)\s*下册?|2下")),
    ("三年级上册", re.compile(r"(三年级|3年级)\s*上册?|3上")),
    ("三年级下册", re.compile(r"(三年级|3年级)\s*下册?|3下")),
    ("四年级上册", re.compile(r"(四年级|4年级)\s*上册?|4上")),
    ("四年级下册", re.compile(r"(四年级|4年级)\s*下册?|4下")),
    ("五年级上册", re.compile(r"(五年级|5年级)\s*上册?|5上")),
    ("五年级下册", re.compile(r"(五年级|5年级)\s*下册?|5下")),
    ("六年级上册", re.compile(r"(六年级|6年级)\s*上册?|6上")),
    ("六年级下册", re.compile(r"(六年级|6年级)\s*下册?|6下")),
    ("七年级上册", re.compile(r"(七年级|初一|7年级)\s*上册?|7上")),
    ("七年级下册", re.compile(r"(七年级|初一|7年级)\s*下册?|7下")),
    ("八年级上册", re.compile(r"(八年级|初二|8年级)\s*上册?|8上")),
    ("八年级下册", re.compile(r"(八年级|初二|8年级)\s*下册?|8下")),
    ("九年级上册", re.compile(r"(九年级|初三|9年级)\s*上册?|9上")),
    ("九年级下册", re.compile(r"(九年级|初三|9年级)\s*下册?|9下")),
]

EDITION_FAMILY_PATTERNS = [
    ("人教A", ("人教A", "人教a", "RJA", "rja")),
    ("人教B", ("人教B", "人教b", "RJB", "rjb")),
    ("人教", ("人教", "PEP", "RJ")),
    ("北师大", ("北师大", "北师", "BSD")),
    ("苏教", ("苏教", "SJ")),
    ("沪教", ("沪教",)),
    ("浙教", ("浙教",)),
    ("湘教", ("湘教",)),
]


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_title_key(text: str) -> str:
    """Strip punctuation, spaces, brackets, and file extension for fuzzy identity comparison."""
    s = re.sub(r"\.(pdf|docx?|pptx?|zip|rar)$", "", text, flags=re.IGNORECASE)
    s = re.sub(r"[\s·•\-_—《》【】\[\]()（）,.，。:：]+", "", s)
    return s.casefold()


def _extract_volume_key(text: str) -> str:
    for label, pat in TEXTBOOK_VOLUME_PATTERNS:
        if pat.search(text):
            return label
    return ""


def _extract_edition_family(text: str) -> str:
    for fam, markers in EDITION_FAMILY_PATTERNS:
        if any(m in text for m in markers):
            return fam
    return ""


def _edition_compatible(src_ed: str, item_ed: str) -> bool:
    if not src_ed or not item_ed:
        return True
    if src_ed == item_ed:
        return True
    # High school PEP textbooks on disk are often named "【人教版】高中必修..." while Mathmap labels them "人教A"
    if {src_ed, item_ed} == {"人教A", "人教"}:
        return True
    return False


def _dir_stats(path: Path, ignored_files: set[str]) -> tuple[int, int, str]:
    """Return (file_count, total_bytes, latest_mtime_iso) for a file or directory."""
    if path.is_file():
        st = path.stat()
        mtime = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).strftime("%Y-%m-%d")
        return 1, st.st_size, mtime

    file_count = 0
    total_bytes = 0
    latest_ts = 0.0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            if fname in ignored_files or fname.startswith(".") or fname.startswith("._"):
                continue
            fp = Path(root) / fname
            try:
                st = fp.stat()
            except OSError:
                continue
            file_count += 1
            total_bytes += st.st_size
            if st.st_mtime > latest_ts:
                latest_ts = st.st_mtime
    if latest_ts == 0.0:
        try:
            latest_ts = path.stat().st_mtime
        except OSError:
            latest_ts = 0.0
    mtime = (
        dt.datetime.fromtimestamp(latest_ts, dt.timezone.utc).strftime("%Y-%m-%d")
        if latest_ts > 0
        else ""
    )
    return file_count, total_bytes, mtime


def load_miaomathmap_sources(miaomathmap_root: Path) -> list[dict[str, Any]]:
    """Read authoritative converted & staging sources from miaomathmap."""
    vault = miaomathmap_root / "Mathmap"
    linker_sources_dir = vault / ".mathmap-linker" / "sources"
    canvas_l1_dir = vault / "canvas" / "一层"
    sources: list[dict[str, Any]] = []

    # Discover upstream chunk directories (e.g., miaomathmap/高中/课本/【人教版】高中必修 第一册数学电子课本)
    chunk_dirs: list[dict[str, str]] = []
    for st_name in ("小学", "初中", "高中"):
        st_dir = miaomathmap_root / st_name
        if not st_dir.is_dir():
            continue
        for mod_dir in sorted(st_dir.iterdir(), key=lambda p: p.name):
            if not mod_dir.is_dir() or mod_dir.name.startswith("."):
                continue
            for item in sorted(mod_dir.iterdir(), key=lambda p: p.name):
                if item.is_dir() and not item.name.startswith("."):
                    chunk_dirs.append(
                        {
                            "stage": st_name,
                            "module": mod_dir.name,
                            "name": item.name,
                            "rel": item.relative_to(miaomathmap_root).as_posix(),
                        }
                    )

    canvas_l1_names = (
        [p.name for p in canvas_l1_dir.glob("*.canvas")] if canvas_l1_dir.is_dir() else []
    )

    matched_chunk_names: set[str] = set()
    if linker_sources_dir.is_dir():
        for src_file in sorted(linker_sources_dir.glob("*.json")):
            try:
                data = json.loads(src_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue

            source_id = str(data.get("source_id") or src_file.stem)
            system_name = str(data.get("system_name") or "")
            source_title = str(data.get("source") or system_name or source_id)
            source_format = str(data.get("source_format") or "")
            is_textbook = source_format.startswith("book-chunks") or bool(data.get("lessons"))
            lessons = data.get("lessons") or []
            chapters = sorted({l.get("chapter", "") for l in lessons if isinstance(l, dict) and l.get("chapter")})
            exercise_pages = data.get("exercise_pages") or []
            org_page = str(data.get("organization_page") or "")
            has_canvas = bool(data.get("source_canvas_files")) or any(
                system_name and system_name in cname for cname in canvas_l1_names
            )

            vol_key = _extract_volume_key(f"{source_title} {system_name}")
            ed_fam = _extract_edition_family(f"{source_title} {system_name} {source_id}")

            linked_chunks: list[str] = []
            for cd in chunk_dirs:
                if vol_key and _extract_volume_key(cd["name"]) == vol_key and _edition_compatible(
                    ed_fam, _extract_edition_family(cd["name"])
                ):
                    linked_chunks.append(cd["name"])
                    matched_chunk_names.add(cd["name"])

            sources.append(
                {
                    "source_id": source_id,
                    "system_name": system_name,
                    "source_title": source_title,
                    "source_format": source_format,
                    "kind": "textbook" if is_textbook else "exercise",
                    "status": "converted",
                    "edition_family": ed_fam,
                    "volume_key": vol_key,
                    "chapter_count": len(chapters),
                    "chapters": chapters,
                    "lesson_count": len(lessons),
                    "exercise_page_count": len(exercise_pages),
                    "has_canvas": has_canvas,
                    "organization_page": org_page,
                    "chunk_dir_names": linked_chunks,
                }
            )

    # Any upstream chunk dir not yet in .mathmap-linker/sources/ is tracked as "partial"
    for cd in chunk_dirs:
        if cd["name"] in matched_chunk_names:
            continue
        sources.append(
            {
                "source_id": f"staging:{cd['name']}",
                "system_name": cd["name"],
                "source_title": cd["name"],
                "source_format": "staging-chunks",
                "kind": "textbook" if cd["module"] == "课本" else "exercise",
                "status": "partial",
                "edition_family": _extract_edition_family(cd["name"]),
                "volume_key": _extract_volume_key(cd["name"]),
                "chapter_count": 0,
                "chapters": [],
                "lesson_count": 0,
                "exercise_page_count": 0,
                "has_canvas": False,
                "organization_page": cd["rel"],
                "chunk_dir_names": [cd["name"]],
            }
        )

    return sources


def match_miaomathmap_status(
    item: dict[str, Any],
    sources: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Match a library catalog unit against converted miaomathmap sources with strict anti-false-positive rules."""
    rel = item["relative_path"]
    if overrides and rel in overrides:
        ov = overrides[rel]
        st = ov.get("status", "unconverted")
        return {
            "status": st,
            "status_label": STATUS_BADGE.get(st, st),
            "source_id": ov.get("source_id", ""),
            "system_name": ov.get("system_name", ""),
            "detail": ov.get("detail", "手动标记"),
            "match_method": "manual_override",
        }

    is_textbook_item = item["module"] == "课本" or any(
        k in item["name"] for k in ("电子课本", "义务教育教科书", "教科书")
    )
    item_norm = _normalize_title_key(item["name"])
    item_vol = _extract_volume_key(f"{item['name']} {item['brand_or_edition']}")
    item_ed = _extract_edition_family(f"{item['name']} {item['brand_or_edition']} {rel}")

    for src in sources:
        # Never match a textbook source against a non-textbook exercise/exam/paper item
        if src["kind"] == "textbook" and not is_textbook_item:
            continue
        if src["kind"] == "exercise" and is_textbook_item:
            continue

        # 1. Direct stem / chunk dir name match
        for cname in src.get("chunk_dir_names") or []:
            if item_norm == _normalize_title_key(cname):
                return _format_match(src, "exact_chunk_name")

        if item_norm == _normalize_title_key(src["source_title"]) or (
            src["system_name"] and item_norm == _normalize_title_key(src["system_name"])
        ):
            return _format_match(src, "exact_title")

        # 2. Structured textbook identity match (edition family + exact volume + stage consistency)
        if (
            is_textbook_item
            and src["kind"] == "textbook"
            and item_vol
            and src["volume_key"] == item_vol
            and _edition_compatible(src["edition_family"], item_ed)
        ):
            # Guard stage consistency for high-school vs junior/primary
            if item["stage"] in ("小学", "初中") and ("必修" in src["volume_key"]):
                continue
            return _format_match(src, "edition_volume_match")

    return {
        "status": "unconverted",
        "status_label": STATUS_BADGE["unconverted"],
        "source_id": "",
        "system_name": "",
        "detail": "尚未导入 miaomathmap",
        "match_method": "none",
    }


def _format_match(src: dict[str, Any], method: str) -> dict[str, Any]:
    st = src["status"]
    parts = []
    if src["system_name"]:
        parts.append(src["system_name"])
    if src["chapter_count"]:
        parts.append(f"{src['chapter_count']}章")
    if src["lesson_count"]:
        parts.append(f"{src['lesson_count']}课时")
    if src["exercise_page_count"]:
        parts.append(f"{src['exercise_page_count']}习题页")
    if src["has_canvas"]:
        parts.append("含Canvas")
    return {
        "status": st,
        "status_label": STATUS_BADGE.get(st, st),
        "source_id": src["source_id"],
        "system_name": src["system_name"],
        "detail": " / ".join(parts) if parts else src["source_title"],
        "match_method": method,
    }


def discover_catalog_units(
    library_root: Path,
    contract: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Walk /Volumes/Whw/数学妙呀资料 and extract clean semantic material units."""
    cfg = contract or load_contract()
    ignored_files = set(cfg["acceptance_policy"]["ignored_system_files"])
    runs_dir_name = cfg["managed_volume"]["runs_dir_name"]
    catalog_dir_name = cfg["managed_volume"].get("catalog_dir_name", "文件清单目录")
    tax = cfg["library_taxonomy"]

    stage_modules = set(tax["stage_modules"])
    submodules = set(tax["sync_submodules"]) | set(tax["review_submodules"]) | set(
        tax["duplicate_submodule_aliases"].keys()
    )

    units: list[dict[str, Any]] = []
    skip_dirs = {runs_dir_name, catalog_dir_name}

    def _add_unit(
        path: Path,
        stage: str,
        module: str,
        submodule: str,
        brand_or_edition: str,
    ) -> None:
        rel = path.relative_to(library_root).as_posix()
        fcount, total_bytes, mtime = _dir_stats(path, ignored_files)
        units.append(
            {
                "stage": stage,
                "module": module,
                "submodule": submodule,
                "brand_or_edition": brand_or_edition,
                "name": path.name,
                "unit_type": "file" if path.is_file() else "dir",
                "relative_path": rel,
                "file_count": fcount,
                "bytes": total_bytes,
                "size_human": format_bytes(total_bytes),
                "modified_at": mtime,
            }
        )

    def _iter_clean(directory: Path) -> list[Path]:
        res = []
        for p in sorted(directory.iterdir(), key=lambda x: x.name):
            if p.name.startswith(".") or p.name.startswith("._") or p.name in ignored_files:
                continue
            if p.is_dir() and p.name in skip_dirs:
                continue
            res.append(p)
        return res

    def _expand_textbooks(tb_dir: Path, stage: str) -> None:
        for child in _iter_clean(tb_dir):
            if child.is_file():
                ed = _extract_edition_family(child.name)
                _add_unit(child, stage, "课本", "", ed)
            elif child.is_dir():
                sub_children = _iter_clean(child)
                # Expand edition folders containing concrete PDF textbooks so every volume has its own status row
                if sub_children and all(c.is_file() for c in sub_children):
                    for pdf in sub_children:
                        _add_unit(pdf, stage, "课本", "", child.name)
                else:
                    _add_unit(child, stage, "课本", "", child.name)

    def _expand_module(mod_dir: Path, stage: str, module: str) -> None:
        if module == "课本":
            _expand_textbooks(mod_dir, stage)
            return

        children = _iter_clean(mod_dir)
        if not children:
            return

        # Special handling for 论文/ with hundreds of loose standalone PDFs + journal folders
        if module == "论文":
            loose_files = [c for c in children if c.is_file()]
            sub_dirs = [c for c in children if c.is_dir()]
            for d in sub_dirs:
                _add_unit(d, stage, module, "期刊/合辑", "")
            for f in loose_files:
                _add_unit(f, stage, module, "单篇论文", "")
            return

        for child in children:
            if child.is_file():
                _add_unit(child, stage, module, "", "")
                continue

            if module in ("课堂同步", "总复习") and child.name in submodules:
                sub_name = child.name
                for item in _iter_clean(child):
                    if item.is_file():
                        _add_unit(item, stage, module, sub_name, "")
                    elif sub_name == "教辅":
                        # Expand brand directory so each concrete book/series is listed
                        brand_name = item.name
                        brand_items = _iter_clean(item)
                        if not brand_items:
                            _add_unit(item, stage, module, sub_name, brand_name)
                        else:
                            for b_item in brand_items:
                                _add_unit(b_item, stage, module, sub_name, brand_name)
                    else:
                        _add_unit(item, stage, module, sub_name, "")
            else:
                _add_unit(child, stage, module, "", "")

    for top in _iter_clean(library_root):
        if top.is_file():
            _add_unit(top, "其他", "根目录文件", "", "")
            continue

        if top.name in ("小学", "初中", "高中"):
            stage = top.name
            for child in _iter_clean(top):
                if child.is_file():
                    _add_unit(child, stage, "未分模块", "", "")
                elif child.name in stage_modules:
                    _expand_module(child, stage, child.name)
                else:
                    _add_unit(child, stage, "未分模块", "", "")
        elif top.name == "其他":
            for child in _iter_clean(top):
                if child.is_dir():
                    for item in _iter_clean(child):
                        _add_unit(item, "其他", child.name, "", "")
                else:
                    _add_unit(child, "其他", "其他", "", "")
        else:
            # Legacy top-level folders such as 奥数/, book/
            for child in _iter_clean(top):
                _add_unit(child, "其他", top.name, "", "")

    stage_rank = {s: idx for idx, s in enumerate(STAGE_ORDER)}
    units.sort(
        key=lambda u: (
            stage_rank.get(u["stage"], 99),
            0 if u["module"] == "课本" else 1,
            u["module"],
            u["submodule"],
            u["brand_or_edition"],
            u["name"],
        )
    )
    return units


def build_catalog(
    library_root: Path,
    miaomathmap_root: Path,
    overrides_path: Path | None = None,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble full catalog with miaomathmap conversion statuses and summary metrics."""
    cfg = contract or load_contract()
    overrides: dict[str, dict[str, Any]] = {}
    if overrides_path and overrides_path.is_file():
        try:
            overrides = json.loads(overrides_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            overrides = {}

    sources = load_miaomathmap_sources(miaomathmap_root)
    raw_units = discover_catalog_units(library_root, contract=cfg)

    enriched: list[dict[str, Any]] = []
    for idx, unit in enumerate(raw_units, 1):
        match = match_miaomathmap_status(unit, sources, overrides=overrides)
        enriched.append(
            {
                "index": idx,
                **unit,
                "miaomathmap_status": match["status"],
                "miaomathmap_status_label": match["status_label"],
                "miaomathmap_source_id": match["source_id"],
                "miaomathmap_system": match["system_name"],
                "miaomathmap_detail": match["detail"],
                "miaomathmap_match_method": match["match_method"],
            }
        )

    stage_summary: dict[str, dict[str, int]] = {}
    for st in STAGE_ORDER:
        sub = [u for u in enriched if u["stage"] == st]
        stage_summary[st] = {
            "units": len(sub),
            "files": sum(u["file_count"] for u in sub),
            "bytes": sum(u["bytes"] for u in sub),
            "converted": sum(1 for u in sub if u["miaomathmap_status"] == "converted"),
            "partial": sum(1 for u in sub if u["miaomathmap_status"] == "partial"),
            "unconverted": sum(1 for u in sub if u["miaomathmap_status"] == "unconverted"),
        }

    total_bytes = sum(u["bytes"] for u in enriched)
    total_files = sum(u["file_count"] for u in enriched)
    converted_count = sum(1 for u in enriched if u["miaomathmap_status"] == "converted")
    partial_count = sum(1 for u in enriched if u["miaomathmap_status"] == "partial")
    unconverted_count = sum(1 for u in enriched if u["miaomathmap_status"] == "unconverted")

    return {
        "schema_version": "1.0",
        "generated_at": _now_iso(),
        "library_root": str(library_root.resolve()),
        "miaomathmap_root": str(miaomathmap_root.resolve()),
        "summary": {
            "total_units": len(enriched),
            "total_files": total_files,
            "total_bytes": total_bytes,
            "total_size_human": format_bytes(total_bytes),
            "converted_units": converted_count,
            "partial_units": partial_count,
            "unconverted_units": unconverted_count,
            "by_stage": stage_summary,
        },
        "miaomathmap_sources": sources,
        "items": enriched,
    }


def _md_escape(val: str) -> str:
    return val.replace("|", "\\|").replace("\n", " ").strip()


def _render_table(items: list[dict[str, Any]]) -> list[str]:
    lines = [
        "| 序号 | 学段 | 模块 | 子分类/版本品牌 | 资料名称 | 类型 | 文件数 | 大小 | miaomathmap 转化状态 | 对应体系与详情 | 相对路径 |",
        "| :---: | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :--- |",
    ]
    for idx, it in enumerate(items, 1):
        sub_label = " / ".join(x for x in (it["submodule"], it["brand_or_edition"]) if x) or "-"
        kind = "文件" if it["unit_type"] == "file" else "目录"
        lines.append(
            f"| {idx} | {_md_escape(it['stage'])} | {_md_escape(it['module'])} | "
            f"{_md_escape(sub_label)} | {_md_escape(it['name'])} | {kind} | "
            f"{it['file_count']} | {it['size_human']} | {it['miaomathmap_status_label']} | "
            f"{_md_escape(it['miaomathmap_detail'])} | `{_md_escape(it['relative_path'])}` |"
        )
    return lines


def render_readme_md(catalog: dict[str, Any]) -> str:
    s = catalog["summary"]
    converted_items = [it for it in catalog["items"] if it["miaomathmap_status"] != "unconverted"]
    lines = [
        "# 数学妙呀资料 · 文件清单目录（含 miaomathmap 转化状态）",
        "",
        f"- **更新时间**: `{catalog['generated_at']}`",
        f"- **资料库路径**: `{catalog['library_root']}`",
        f"- **对照知识图谱库**: `{catalog['miaomathmap_root']}`",
        f"- **总规模**: `{s['total_units']}` 个资料条目 / `{s['total_files']}` 个文件 / `{s['total_size_human']}`",
        f"- **miaomathmap 转化统计**: ✅ 已转化 `{s['converted_units']}` 项 ｜ 🟡 部分转化 `{s['partial_units']}` 项 ｜ ⬜ 未转化 `{s['unconverted_units']}` 项",
        "",
        "## 目录导航",
        "",
        "- [资料总清单.md](./资料总清单.md) — 全库完整 Markdown 清单表",
        "- [小学清单.md](./小学清单.md) / [初中清单.md](./初中清单.md) / [高中清单.md](./高中清单.md) / [其他清单.md](./其他清单.md) — 按学段分册清单",
        "- [资料总清单.csv](./资料总清单.csv) — Excel / Numbers 可直接筛选的表格（UTF-8 BOM）",
        "- [资料总清单.json](./资料总清单.json) — 供总控 Agent 与 MathMap 流水线读取的结构化数据",
        "",
        "## 一、各学段资料与转化概览",
        "",
        "| 学段 | 资料条目数 | 包含文件数 | 占用体积 | ✅ 已转化 | 🟡 部分转化 | ⬜ 未转化 | 分册清单 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for st in STAGE_ORDER:
        info = s["by_stage"][st]
        lines.append(
            f"| **{st}** | {info['units']} | {info['files']} | {format_bytes(info['bytes'])} | "
            f"{info['converted']} | {info['partial']} | {info['unconverted']} | [{st}清单.md](./{st}清单.md) |"
        )

    lines.extend(["", "## 二、已转化 / 转化中资料一览（对照 `miaomathmap`）", ""])
    if converted_items:
        lines.extend(_render_table(converted_items))
    else:
        lines.append("> 当前暂无匹配到已转化至 `miaomathmap` 的条目。")

    lines.extend(["", "## 三、`miaomathmap` 当前已入库源台账", ""])
    lines.append("| source_id | 体系名称 | 来源标题 | 章节数 | 课时数 | 习题页 | Canvas |")
    lines.append("| :--- | :--- | :--- | :---: | :---: | :---: | :---: |")
    for src in catalog["miaomathmap_sources"]:
        lines.append(
            f"| `{src['source_id']}` | {_md_escape(src['system_name'])} | {_md_escape(src['source_title'])} | "
            f"{src['chapter_count']} | {src['lesson_count']} | {src['exercise_page_count']} | "
            f"{'✅' if src['has_canvas'] else '—'} |"
        )
    return "\n".join(lines) + "\n"


def render_stage_md(title: str, items: list[dict[str, Any]], generated_at: str) -> str:
    conv = sum(1 for i in items if i["miaomathmap_status"] == "converted")
    part = sum(1 for i in items if i["miaomathmap_status"] == "partial")
    unconv = sum(1 for i in items if i["miaomathmap_status"] == "unconverted")
    total_bytes = sum(i["bytes"] for i in items)
    lines = [
        f"# {title}",
        "",
        f"- **更新时间**: `{generated_at}`",
        f"- **条目统计**: 共 `{len(items)}` 项（总体积 `{format_bytes(total_bytes)}`）｜ ✅ 已转化 `{conv}` ｜ 🟡 部分转化 `{part}` ｜ ⬜ 未转化 `{unconv}`",
        "",
    ]
    if items:
        lines.extend(_render_table(items))
    else:
        lines.append("> 暂无资料条目。")
    return "\n".join(lines) + "\n"


def write_catalog_dir(
    catalog: dict[str, Any],
    output_dir: Path,
    volume_root: Path | None = None,
    allow_non_mount: bool = False,
) -> dict[str, Any]:
    """Write the complete 文件清单目录 bundle (README, MD tables, CSV, JSON) with guard protection."""
    contract = load_contract()
    if volume_root is not None:
        assert_safe_write_target(
            output_dir,
            volume_root=volume_root,
            require_inside_library=True,
            allow_non_mount=allow_non_mount,
            require_writable=True,
            contract=contract,
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []

    def _atomic_write(path: Path, text: str, encoding: str = "utf-8") -> None:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding=encoding)
        os.replace(tmp, path)
        written_files.append(str(path))

    # 1. README.md
    _atomic_write(output_dir / "README.md", render_readme_md(catalog))

    # 2. 资料总清单.md
    _atomic_write(
        output_dir / "资料总清单.md",
        render_stage_md("数学妙呀资料 · 全库总清单", catalog["items"], catalog["generated_at"]),
    )

    # 3. Per-stage Markdown catalogs
    for st in STAGE_ORDER:
        stage_items = [it for it in catalog["items"] if it["stage"] == st]
        _atomic_write(
            output_dir / f"{st}清单.md",
            render_stage_md(f"数学妙呀资料 · {st}清单", stage_items, catalog["generated_at"]),
        )

    # 4. 资料总清单.json
    _atomic_write(
        output_dir / "资料总清单.json",
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
    )

    # 5. 资料总清单.csv (UTF-8 with BOM for Excel/Numbers compatibility)
    csv_path = output_dir / "资料总清单.csv"
    csv_tmp = csv_path.with_name(csv_path.name + ".tmp")
    fieldnames = [
        "index",
        "stage",
        "module",
        "submodule",
        "brand_or_edition",
        "name",
        "unit_type",
        "file_count",
        "bytes",
        "size_human",
        "modified_at",
        "miaomathmap_status",
        "miaomathmap_status_label",
        "miaomathmap_source_id",
        "miaomathmap_system",
        "miaomathmap_detail",
        "relative_path",
    ]
    with csv_tmp.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        for row in catalog["items"]:
            writer.writerow({k: row.get(k, "") for k in fieldnames})
    os.replace(csv_tmp, csv_path)
    written_files.append(str(csv_path))

    return {
        "output_dir": str(output_dir.resolve()),
        "files_written": written_files,
        "summary": catalog["summary"],
    }


def main(argv: list[str] | None = None) -> int:
    contract = load_contract()
    vol_cfg = contract["managed_volume"]

    parser = argparse.ArgumentParser(
        description="扫描 /Volumes/Whw/数学妙呀资料 并生成含 miaomathmap 转化状态的《文件清单目录》"
    )
    parser.add_argument(
        "--library",
        type=Path,
        default=Path(vol_cfg["library_root"]),
        help="核心资料库根目录，默认 /Volumes/Whw/数学妙呀资料",
    )
    parser.add_argument(
        "--miaomathmap",
        type=Path,
        default=Path(vol_cfg.get("miaomathmap_root", "/Users/oven/Documents/miaomathmap")),
        help="miaomathmap 仓库根目录，默认 /Users/oven/Documents/miaomathmap",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="清单目录输出路径（默认 <library>/文件清单目录）",
    )
    parser.add_argument("--volume", type=Path, default=Path(vol_cfg["volume_root"]))
    parser.add_argument("--allow-non-mount", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="仅统计预览，不写入文件")
    args = parser.parse_args(argv)

    catalog_dir = args.output or (args.library / vol_cfg.get("catalog_dir_name", "文件清单目录"))
    overrides_file = catalog_dir / "miaomathmap-overrides.json"
    catalog = build_catalog(
        library_root=args.library,
        miaomathmap_root=args.miaomathmap,
        overrides_path=overrides_file,
        contract=contract,
    )

    if args.dry_run:
        print(json.dumps(catalog["summary"], ensure_ascii=False, indent=2))
        return 0

    try:
        res = write_catalog_dir(
            catalog=catalog,
            output_dir=catalog_dir,
            volume_root=args.volume,
            allow_non_mount=args.allow_non_mount,
        )
    except GuardError as exc:
        print(f"GUARD BLOCKED: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
