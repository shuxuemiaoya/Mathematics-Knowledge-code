#!/usr/bin/env python3
"""Generate Mathmap/知识点清单.md as a 4D-decomposed multi-table 知识串联 catalog.

Determines the 4 orthogonal data dimensions of Mathmap's series & mounting data
(1. Textbook/Source System, 2. Unit Functional Role, 3. Unit Semantics & KID
Coverage, 4. Exercise/Canvas Mount Relationships) and decomposes them into 5
non-chapter-grouped Markdown tables strictly centered on Mathmap/知识串联/
(never linking to atom-layer notes under 知识点/ or 概念或公式/).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

CURATOR_SCRIPTS = Path(__file__).resolve().parents[2] / "mathmap-curator-agent/scripts"
if str(CURATOR_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CURATOR_SCRIPTS))

from curator_core import (  # noqa: E402
    VaultIndex,
    category_of,
    extract_body_links,
    extract_yaml_links,
    get_yaml_map,
    split_frontmatter,
    validate_katex,
)

ROLE_ORDER: dict[str, int] = {
    "章末小结": 1,
    "数学建模": 2,
    "探究与发现": 3,
    "阅读与思考": 4,
    "信息技术应用": 5,
    "文献阅读与数学写作": 6,
    "拓展单元": 7,
}

MOUNT_STATUS_PRIORITY: dict[str, int] = {
    "未挂载": 0,
    "按题型专题": 1,
    "仅范围关联": 2,
    "已直连": 3,
}


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".catalog-tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _nat_sort_key(text: str) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", text)]


def _md_link(label: str, rel_to_mathmap: str) -> str:
    safe = label.replace("|", "\\|").replace("\n", " ").strip()
    return f"[{safe}]({quote(rel_to_mathmap, safe='/.-_')})"


def _clean_cell(text: str, max_len: int = 120) -> str:
    t = " ".join(text.replace("\r", " ").split()).replace("|", " \\| ").replace("$$", "$")
    if len(t) > max_len:
        cut = t[:max_len].rstrip()
        if cut.count("$") % 2 == 1:
            idx = cut.rfind("$")
            if idx > 10:
                cut = cut[:idx].rstrip()
            else:
                cut = cut.replace("$", "")
        t = cut + "…"
    if validate_katex(t):
        t = t.replace("$", "")
    return t


def _classify_unit_role(rel: str, ym: dict[str, Any]) -> tuple[str, str]:
    """Return (group_bucket, subrole_label) strictly by functional teaching role."""
    org_key = str(ym.get("source_organizer_key") or "")
    title = str(ym.get("title") or Path(rel).stem)
    fname = Path(rel).name

    is_ext_hint = (
        "（学习单元）" in fname
        or org_key.startswith("ext-")
        or any(tok in title for tok in ("阅读与思考", "探究与发现", "信息技术应用", "文献阅读", "小结"))
    )

    if (org_key.startswith("ext-") and org_key.endswith("-summary")) or (
        "小结" in title and is_ext_hint
    ):
        return ("summary", "章末小结")
    if org_key.startswith("lesson-modeling-") or "数学建模" in title:
        return ("modeling_ext", "数学建模")
    if is_ext_hint:
        if "探究与发现" in title:
            return ("modeling_ext", "探究与发现")
        if "阅读与思考" in title:
            return ("modeling_ext", "阅读与思考")
        if "信息技术应用" in title:
            return ("modeling_ext", "信息技术应用")
        if "文献阅读" in title:
            return ("modeling_ext", "文献阅读与数学写作")
        return ("modeling_ext", "拓展单元")
    return ("lesson", "正课课时")


def _collect_system_lessons(index: VaultIndex, system_name: str) -> list[str]:
    """Return ordered list of 知识串联/<system>/*.md relatives respecting 组织层 order."""
    mm = index.mathmap_root
    sys_dir = mm / "知识串联" / system_name
    if not sys_dir.is_dir():
        return []

    org_path = mm / "组织层" / f"{system_name}.md"
    ordered: list[str] = []
    seen_rels: set[str] = set()

    if org_path.is_file():
        _, org_body = split_frontmatter(org_path.read_text(encoding="utf-8", errors="ignore"))
        for line in org_body.splitlines():
            s = line.strip()
            if "](" in s or "[[" in s:
                for ref in extract_body_links(s):
                    res = index.resolve_link(org_path, ref)
                    if (
                        res.status == "md"
                        and res.rel_to_mathmap
                        and res.rel_to_mathmap.startswith(f"知识串联/{system_name}/")
                        and res.rel_to_mathmap not in seen_rels
                    ):
                        seen_rels.add(res.rel_to_mathmap)
                        ordered.append(res.rel_to_mathmap)

    remaining: list[tuple[list[Any], str]] = []
    for p in sorted(sys_dir.rglob("*.md")):
        rel = p.relative_to(mm).as_posix()
        if rel in seen_rels:
            continue
        ym = get_yaml_map(p.read_text(encoding="utf-8", errors="ignore"))
        key = _nat_sort_key(str(ym.get("source_organizer_key") or rel))
        remaining.append((key, rel))
    remaining.sort(key=lambda x: (x[0], x[1]))
    for _, rel in remaining:
        ordered.append(rel)

    return ordered


def _load_knowledge_numbers(mm: Path) -> dict[str, int]:
    """Read immutable K-number ledger mappings without touching atom markdown files."""
    ledger_path = mm / ".mathmap-linker" / "knowledge-number-ledger.json"
    if not ledger_path.is_file():
        return {}
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    assignments = data.get("assignments")
    if not isinstance(assignments, dict):
        return {}
    result: dict[str, int] = {}
    for kid, entry in assignments.items():
        if isinstance(entry, dict) and isinstance(entry.get("number"), int):
            result[str(kid)] = int(entry["number"])
    return result


def _categorize_exercise_path(rel_to_mathmap: str) -> str:
    stem = Path(rel_to_mathmap).stem
    if rel_to_mathmap.startswith("题型/按题型分类/"):
        return "按题型分类专题"
    if rel_to_mathmap.startswith("题型/按章节分类/"):
        if "复习参考题" in stem:
            return "章节综合·复习参考题"
        if "习题" in stem:
            return "节综合·原书习题"
        if "练习" in stem:
            return "课时同步·配套练习"
        return "章节分类·其他"
    return "其他题型组织"


def _exercise_source_label(rel_to_mathmap: str, ym: dict[str, Any]) -> str:
    parts = Path(rel_to_mathmap).parts
    if len(parts) >= 3 and parts[1] == "按章节分类":
        return parts[2]
    return str(ym.get("system_id") or ym.get("source") or (parts[2] if len(parts) >= 3 else "—"))


def _collect_exercise_pages(
    index: VaultIndex,
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Collect every mountable 题型/ page and its M:N relationship to 知识串联/ units."""
    mm = index.mathmap_root
    tx_root = mm / "题型"
    if not tx_root.is_dir():
        return []

    units_by_rel = {r["rel"]: r for r in records}
    direct_by_tx: dict[str, list[dict[str, Any]]] = {}
    scope_by_tx: dict[str, list[dict[str, Any]]] = {}

    def _add_unique(bucket: dict[str, list[dict[str, Any]]], tx_rel: str, unit: dict[str, Any]) -> None:
        arr = bucket.setdefault(tx_rel, [])
        if all(u["rel"] != unit["rel"] for u in arr):
            arr.append(unit)

    for rec in records:
        for tx_rel in rec["direct_type_links"]:
            _add_unique(direct_by_tx, tx_rel, rec)
        for tx_rel in rec["scope_type_links"]:
            _add_unique(scope_by_tx, tx_rel, rec)

    pages: list[dict[str, Any]] = []
    for p in sorted(tx_root.rglob("*.md")):
        rel = p.relative_to(mm).as_posix()
        parts = Path(rel).parts
        if "来源说明" in parts or p.name == "来源与整理说明.md":
            continue
        raw = p.read_text(encoding="utf-8", errors="ignore")
        fm, _ = split_frontmatter(raw)
        ym = get_yaml_map(raw)
        if ym.get("organizer_role") in ("pure-navigation", "source-overview"):
            continue

        # Also inspect outbound links defined directly on the 题型/ page
        for ref in extract_yaml_links(fm, exclude_keys={"被引用", "被画布引用", "被题型引用"}):
            res = index.resolve_link(p, ref)
            if (
                res.status == "md"
                and res.rel_to_mathmap
                and res.rel_to_mathmap in units_by_rel
            ):
                _add_unique(direct_by_tx, rel, units_by_rel[res.rel_to_mathmap])

        tx_cat = _categorize_exercise_path(rel)
        direct_units = direct_by_tx.get(rel, [])
        scope_units = scope_by_tx.get(rel, [])
        direct_rels = {u["rel"] for u in direct_units}
        extra_scope_units = [u for u in scope_units if u["rel"] not in direct_rels]

        if direct_units:
            mount_type = "直接挂接"
            mount_status = "按题型专题" if rel.startswith("题型/按题型分类/") else "已直连"
            linked_units = direct_units + extra_scope_units
        elif scope_units:
            mount_type = "范围关联"
            mount_status = "仅范围关联"
            linked_units = scope_units
        else:
            mount_type = "待建立关联"
            mount_status = "未挂载"
            linked_units = []

        pages.append(
            {
                "rel": rel,
                "title": str(ym.get("title") or p.stem),
                "system": _exercise_source_label(rel, ym),
                "tx_category": tx_cat,
                "mount_type": mount_type,
                "mount_status": mount_status,
                "direct_units": direct_units,
                "extra_scope_units": extra_scope_units,
                "linked_units": linked_units,
            }
        )

    pages.sort(
        key=lambda x: (
            MOUNT_STATUS_PRIORITY.get(x["mount_status"], 99),
            x["tx_category"],
            x["system"],
            _nat_sort_key(x["title"]),
            _nat_sort_key(x["rel"]),
        )
    )
    for i, item in enumerate(pages, start=1):
        item["seq"] = i
    return pages


def _collect_kid_rows(
    records: list[dict[str, Any]], k_numbers: dict[str, int]
) -> list[dict[str, Any]]:
    """Map every unique KID string across 知识串联/ units with zero truncation and zero atom links."""
    kid_to_units: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        for kid in rec["kids"]:
            arr = kid_to_units.setdefault(kid, [])
            if all(u["rel"] != rec["rel"] for u in arr):
                arr.append(rec)

    rows: list[dict[str, Any]] = []
    for kid in sorted(kid_to_units.keys(), key=lambda k: (k_numbers.get(k, 10**9), k)):
        units = kid_to_units[kid]
        rows.append(
            {
                "kid": kid,
                "k_number": k_numbers.get(kid),
                "units": units,
            }
        )
    return rows


def build_knowledge_series_catalog(vault: Path, output_dir: str = "Mathmap") -> tuple[str, dict[str, Any]]:
    vault = vault.expanduser().resolve()
    index = VaultIndex(vault, output_dir=output_dir)
    mm = index.mathmap_root
    ks_root = mm / "知识串联"
    # New imports explicitly publish their active lesson set. Historical notes
    # retained for references are preserved on disk, but are not extra courses.
    active_by_source: dict[str, set[str]] = {}
    for source_file in sorted((mm / ".mathmap-linker/sources").glob("*.json")):
        source_record = json.loads(source_file.read_text(encoding="utf-8"))
        if source_record.get("source_format") != "book-chunks-v2" or "active_lessons" not in source_record:
            continue
        source_id = source_record.get("source_id")
        entries = source_record["active_lessons"]
        if not isinstance(source_id, str) or not isinstance(entries, list):
            raise ValueError(f"Invalid active lesson record: {source_file}")
        active: set[str] = set()
        for entry in entries:
            value = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(value, str):
                raise ValueError(f"Active lesson has no path: {source_file}")
            rel = value[len(output_dir) + 1:] if value.startswith(output_dir + "/") else value
            if not rel.startswith("知识串联/") or ".." in Path(rel).parts:
                raise ValueError(f"Active lesson escapes knowledge series: {value}")
            active.add(rel)
        active_by_source[source_id] = active

    systems: list[str] = []
    if ks_root.is_dir():
        systems = sorted(p.name for p in ks_root.iterdir() if p.is_dir() and not p.name.startswith("."))

    records: list[dict[str, Any]] = []
    system_sources: dict[str, str] = {}
    seq = 0
    for sys_name in systems:
        for rel in _collect_system_lessons(index, sys_name):
            abs_p = mm / rel
            raw = abs_p.read_text(encoding="utf-8", errors="ignore")
            fm, _ = split_frontmatter(raw)
            ym = get_yaml_map(raw)
            if ym.get("organizer_role") in ("pure-navigation", "source-exposition-view"):
                continue
            source_id = str(ym.get("source_id") or "")
            if source_id in active_by_source and rel not in active_by_source[source_id]:
                continue
            seq += 1
            unit_id = str(ym.get("id") or "")
            org_key = str(ym.get("source_organizer_key") or "")
            title = str(ym.get("title") or abs_p.stem)
            source_label = str(ym.get("source") or sys_name)
            system_sources.setdefault(sys_name, source_label)
            lo = str(ym.get("learning_objective") or "")
            group_bucket, subrole_label = _classify_unit_role(rel, ym)

            kids: list[str] = []
            raw_kids = ym.get("knowledge_ids")
            if isinstance(raw_kids, list):
                for k in raw_kids:
                    ks = str(k).strip()
                    if ks and ks not in kids:
                        kids.append(ks)
            primary_k = str(ym.get("knowledge_id") or "").strip()
            if primary_k and primary_k not in kids:
                kids.insert(0, primary_k)

            direct_type_links: list[str] = []
            direct_seen: set[str] = set()
            scope_type_links: list[str] = []
            scope_seen: set[str] = set()
            canvas_rel: str | None = None

            for ref in extract_yaml_links(fm, exclude_keys=set()):
                res = index.resolve_link(abs_p, ref)
                if ref.source_zone == "yaml:canvas" and res.status == "canvas" and res.rel_to_mathmap:
                    canvas_rel = res.rel_to_mathmap
                elif (
                    ref.source_zone in ("yaml:相关练习组织", "yaml:被题型引用")
                    and res.status == "md"
                    and res.rel_to_mathmap
                    and category_of(res.rel_to_mathmap) == "题型"
                    and res.rel_to_mathmap not in direct_seen
                ):
                    direct_seen.add(res.rel_to_mathmap)
                    direct_type_links.append(res.rel_to_mathmap)
                elif (
                    ref.source_zone == "yaml:相关练习组织（范围关联）"
                    and res.status == "md"
                    and res.rel_to_mathmap
                    and category_of(res.rel_to_mathmap) == "题型"
                    and res.rel_to_mathmap not in scope_seen
                ):
                    scope_seen.add(res.rel_to_mathmap)
                    scope_type_links.append(res.rel_to_mathmap)

            all_type_links = list(dict.fromkeys(direct_type_links + scope_type_links))
            records.append(
                {
                    "seq": seq,
                    "system": sys_name,
                    "source": source_label,
                    "title": title,
                    "rel": rel,
                    "wikilink": f"[[{output_dir}/{rel}]]",
                    "id": unit_id,
                    "org_key": org_key,
                    "group_bucket": group_bucket,
                    "subrole": subrole_label,
                    "is_extension": group_bucket != "lesson",
                    "learning_objective": lo,
                    "kids": kids,
                    "direct_type_links": direct_type_links,
                    "scope_type_links": scope_type_links,
                    "type_links": all_type_links,
                    "canvas_rel": canvas_rel,
                }
            )

    lesson_records = [r for r in records if r["group_bucket"] == "lesson"]
    other_records = [r for r in records if r["group_bucket"] != "lesson"]
    other_records.sort(
        key=lambda r: (r["system"], ROLE_ORDER.get(r["subrole"], 99), r["seq"])
    )

    tx_pages = _collect_exercise_pages(index, records)
    k_numbers = _load_knowledge_numbers(mm)
    kid_rows = _collect_kid_rows(records, k_numbers)

    summary_count = sum(1 for r in records if r["group_bucket"] == "summary")
    modeling_ext_count = sum(1 for r in records if r["group_bucket"] == "modeling_ext")
    ext_count = summary_count + modeling_ext_count
    lesson_count = len(lesson_records)
    direct_linked_units = sum(1 for r in records if r["direct_type_links"])
    unmounted_tx = sum(1 for p in tx_pages if p["mount_status"] == "未挂载")
    canvas_total = sum(1 for _ in (mm / "canvas").rglob("*.canvas")) if (mm / "canvas").is_dir() else 0
    date_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")

    lines: list[str] = [
        "# Mathmap 知识点清单（四维正交多表 · 知识串联与题型挂载索引）",
        "",
        f"> **定位与四维模型（{date_str}）**：本清单列举的是 **`{output_dir}/知识串联/` 中的全部课时、建模、拓展与小结单元（绝不列举原子层 `知识点/`、`概念或公式/` 文件）**。",
        "> 经维度分析，本清单的数据实质包含 **4 个独立正交维度**：**① 教材与来源体系**、**② 单元教学功能角色**（正课课时 / 章末小结 / 数学建模与拓展探究）、**③ 单元语义与 1:N / M:N 覆盖 KID**、**④ 题型与画布挂载关系**（直连 / 范围关联 / 按题型专题 / 未挂载）。",
        "> 为避免按教材章节切碎或单格压缩丢失关系，本清单**不按章节分类**，而是将四维数据正交拆分为下方 **5 张连续二维表格**。",
        "",
        "## 使用说明（面向 `题型/` 链接进 `知识串联/`）",
        "",
        f"1. **确定来源体系与挂载覆盖度**：先看「表 1」，了解各体系已有正课（**{lesson_count}**）、建模/拓展（**{modeling_ext_count}**）、小结（**{summary_count}**）及覆盖唯一 KID（**{len(kid_rows)}**）规模。",
        "2. **按教学角色选目标并复制双链**：常规同步/刷题题型优先在「表 2（正课课时总表）」按 `学习目标` 检索并直接复制 `[[Mathmap/知识串联/...]]`；应用建模、背景拓展与全章复习综合题型在「表 3（建模、拓展探究与章末小结单元表）」检索对应角色单元。",
        f"3. **核对挂载状态与补全缺口**：在「表 4（题型挂载关系表，共 **{len(tx_pages)}** 份 `题型/`）」中查看现有 `按题型分类`、`节习题` 范围关联与 `未挂载` 项（当前 **{unmounted_tx}** 份待建挂载）；写入 `题型/` YAML 属性 `相关知识组织` 后，由 `backlink_sync.py` 自动同步目标 `知识串联/` 的 `被题型引用`。",
        f"4. **按 KID 反查跨体系串联单元**：若上游审核记录已定位到底层 `KID`（如 `knowledge_bindings` / `article-reviews`），直接在「表 5（覆盖 KID 映射表，共 **{len(kid_rows)}** 项，无截断）」按 `K号`/`KID` 查得可挂载的 `知识串联/` 双链（本表仅放纯编码，绝不链接原子层）。",
        "",
        f"## 表 1：教材与来源体系总览表（维 1 · 共 {len(systems)} 个体系 / {len(records)} 篇知识串联）",
        "",
        "| 体系代码 | 来源教材 | 组织层总入口 | 正课课时 | 建模与拓展 | 章末小结 | 已直连题型单元 | 覆盖唯一 KID | 对应 Canvas |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for sys_name in systems:
        sys_recs = [r for r in records if r["system"] == sys_name]
        sys_lessons = sum(1 for r in sys_recs if r["group_bucket"] == "lesson")
        sys_mod_ext = sum(1 for r in sys_recs if r["group_bucket"] == "modeling_ext")
        sys_summary = sum(1 for r in sys_recs if r["group_bucket"] == "summary")
        sys_direct = sum(1 for r in sys_recs if r["direct_type_links"])
        sys_kids = len({k for r in sys_recs for k in r["kids"]})
        sys_canvas_dir = mm / "canvas"
        sys_canvas_cnt = (
            sum(
                1
                for tier in ("一层", "二层", "三层", "四层")
                if (sys_canvas_dir / tier).is_dir()
                for c in (sys_canvas_dir / tier).rglob("*.canvas")
                if sys_name in c.as_posix()
            )
            if sys_canvas_dir.is_dir()
            else 0
        )
        org_rel = f"组织层/{sys_name}.md"
        org_cell = _md_link("组织层目录", org_rel) if (mm / org_rel).is_file() else "—"
        lines.append(
            f"| `{sys_name}` | {_clean_cell(system_sources.get(sys_name, sys_name), 48)} | {org_cell} | {sys_lessons} | {sys_mod_ext} | {sys_summary} | {sys_direct} | {sys_kids} | {sys_canvas_cnt} |"
        )
    if not systems:
        lines.append("| — | — | — | 0 | 0 | 0 | 0 | 0 | 0 |")
    lines.append("")

    # Table 2: Core lessons (non-modeling lesson units) as ONE unbroken table
    lines.extend(
        [
            f"## 表 2：正课课时知识串联与标准双链表（维 2+3 · 共 {len(lesson_records)} 篇，无章节拆分）",
            "",
            "| # | 体系 | 单元代码 | 知识串联单元 | 学习目标（题型语义匹配依据） | 标准双链路径（复制到 `相关知识组织`） | 直连 / 范围题型 | Canvas |",
            "| :---: | :--- | :--- | :--- | :--- | :--- | :---: | :--- |",
        ]
    )
    for idx, rec in enumerate(lesson_records, start=1):
        unit_cell = _md_link(rec["title"], rec["rel"])
        key_cell = f"`{rec['org_key']}`" if rec["org_key"] else f"`{rec['id']}`"
        lo_cell = _clean_cell(rec["learning_objective"] or "—", max_len=110)
        mount_ratio = f"{len(rec['direct_type_links'])} / {len(rec['scope_type_links'])}"
        if rec["canvas_rel"]:
            tier_lbl = "四层" if "/四层/" in rec["canvas_rel"] else ("三层" if "/三层/" in rec["canvas_rel"] else "画布")
            canvas_cell = _md_link(tier_lbl, rec["canvas_rel"])
        else:
            canvas_cell = "—"
        lines.append(
            f"| {idx} | `{rec['system']}` | {key_cell} | {unit_cell} | {lo_cell} | `{rec['wikilink']}` | {mount_ratio} | {canvas_cell} |"
        )
    if not lesson_records:
        lines.append("| — | — | — | — | — | — | 0 / 0 | — |")
    lines.append("")

    # Table 3: Modeling, Extension & Chapter Summary units grouped/sorted by functional role
    lines.extend(
        [
            f"## 表 3：数学建模、拓展探究与章末小结单元表（维 2 · 共 {len(other_records)} 篇，按功能角色排序）",
            "",
            "| # | 体系 | 功能分类 | 单元代码 | 知识串联单元 | 核心主题 / 学习目标 | 标准双链路径（复制到 `相关知识组织`） | 已挂接题型 | Canvas |",
            "| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |",
        ]
    )
    for idx, rec in enumerate(other_records, start=1):
        unit_cell = _md_link(rec["title"], rec["rel"])
        key_cell = f"`{rec['org_key']}`" if rec["org_key"] else f"`{rec['id']}`"
        lo_cell = _clean_cell(rec["learning_objective"] or "—", max_len=105)
        tx_cnt = len(rec["type_links"])
        if rec["canvas_rel"]:
            tier_lbl = "三层" if "/三层/" in rec["canvas_rel"] else ("四层" if "/四层/" in rec["canvas_rel"] else "画布")
            canvas_cell = _md_link(tier_lbl, rec["canvas_rel"])
        else:
            canvas_cell = "—"
        lines.append(
            f"| {idx} | `{rec['system']}` | {rec['subrole']} | {key_cell} | {unit_cell} | {lo_cell} | `{rec['wikilink']}` | {tx_cnt} | {canvas_cell} |"
        )
    if not other_records:
        lines.append("| — | — | — | — | — | — | — | 0 | — |")
    lines.append("")

    # Table 4: Exercise/Topic mount relationship table (Dimension 4)
    lines.extend(
        [
            f"## 表 4：题型组织与知识串联挂载关系表（维 4 · 共 {len(tx_pages)} 份 `题型/` 页，按挂载状态优先排序）",
            "",
            "| # | 来源/体系 | 题型组织页 | 题型类别 | 挂载关系类型 | 挂载状态 | 关联的知识串联单元（可直达） | 目标单元代码 |",
            "| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for page in tx_pages:
        tx_cell = _md_link(page["title"], page["rel"])
        if page["direct_units"]:
            unit_parts = [_md_link(u["title"], u["rel"]) for u in page["direct_units"]]
            if page["extra_scope_units"]:
                unit_parts.extend(f"范围:{_md_link(u['title'], u['rel'])}" for u in page["extra_scope_units"])
            units_cell = "；".join(unit_parts)
            codes = [u["org_key"] or u["id"] for u in page["direct_units"] + page["extra_scope_units"]]
            codes_cell = ", ".join(f"`{c}`" for c in codes)
        elif page["linked_units"]:
            units_cell = "；".join(_md_link(u["title"], u["rel"]) for u in page["linked_units"])
            codes_cell = ", ".join(f"`{u['org_key'] or u['id']}`" for u in page["linked_units"])
        else:
            units_cell = "—（建议经审核后在 `题型/` YAML 写入 `相关知识组织` 挂载进对应 `知识串联/`）"
            codes_cell = "—"
        lines.append(
            f"| {page['seq']} | `{_clean_cell(page['system'], 36)}` | {tx_cell} | {page['tx_category']} | {page['mount_type']} | {page['mount_status']} | {units_cell} | {codes_cell} |"
        )
    if not tx_pages:
        lines.append("| — | — | — | — | — | — | — | — |")
    lines.append("")

    # Table 5: Complete lossless KID -> 知识串联 mapping table (Dimension 3)
    lines.extend(
        [
            f"## 表 5：覆盖 KID 与知识串联映射表（维 3 · 纯编码索引，共 {len(kid_rows)} 项，绝不链接原子层）",
            "",
            "| K号 | 覆盖 KID 编码（仅标识符，不链原子层） | 所属体系 | 单元角色 | 对应知识串联单元（可直达） | 标准双链路径（`[[Mathmap/知识串联/...]]`） |",
            "| :---: | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for row in kid_rows:
        k_num_cell = f"K#{row['k_number']}" if row["k_number"] is not None else "—"
        units = row["units"]
        sys_cell = " / ".join(dict.fromkeys(f"`{u['system']}`" for u in units))
        role_cell = " / ".join(dict.fromkeys(u["subrole"] for u in units))
        unit_cell = "；".join(_md_link(u["title"], u["rel"]) for u in units)
        wiki_cell = "；".join(f"`{u['wikilink']}`" for u in units)
        lines.append(
            f"| {k_num_cell} | `{row['kid']}` | {sys_cell} | {role_cell} | {unit_cell} | {wiki_cell} |"
        )
    if not kid_rows:
        lines.append("| — | — | — | — | — | — |")
    lines.append("")

    rendered = "\n".join(lines)
    katex_errs = validate_katex(rendered)
    if katex_errs:
        raise RuntimeError(f"KaTeX validation failed in generated 知识点清单.md: {katex_errs}")

    summary = {
        "total_units": len(records),
        "lesson_units": lesson_count,
        "extension_units": ext_count,
        "modeling_and_ext_units": modeling_ext_count,
        "summary_units": summary_count,
        "direct_linked_units": direct_linked_units,
        "unique_kids": len(kid_rows),
        "systems": systems,
        "type_pages_in_vault": len(tx_pages),
        "unmounted_type_pages": unmounted_tx,
        "canvases_in_vault": canvas_total,
        "table_count": 5,
    }
    return rendered, summary


def sync_catalog(vault: Path, *, output_dir: str = "Mathmap", dry_run: bool = False) -> dict[str, Any]:
    vault = vault.expanduser().resolve()
    catalog_path = vault / output_dir / "知识点清单.md"
    rendered, summary = build_knowledge_series_catalog(vault, output_dir=output_dir)
    existing = catalog_path.read_text(encoding="utf-8") if catalog_path.is_file() else ""
    changed = rendered != existing
    if changed and not dry_run:
        _atomic_write_text(catalog_path, rendered)
    return {
        "status": "updated" if (changed and not dry_run) else ("dry_run" if dry_run else "up_to_date"),
        "changed": changed,
        "dry_run": dry_run,
        "catalog": str(catalog_path),
        "summary": summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync")
    p.add_argument("vault", type=Path)
    p.add_argument("--output", default="Mathmap")
    p.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    res = sync_catalog(args.vault, output_dir=args.output, dry_run=args.dry_run)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
