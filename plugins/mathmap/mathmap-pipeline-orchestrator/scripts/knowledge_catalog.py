#!/usr/bin/env python3
"""Generate Mathmap/知识点清单.md as a 知识串联-only multi-table catalog.

Determines the orthogonal dimensions centered strictly on Mathmap/知识串联/
(1. Textbook/Source System, 2. Unit Functional Role, 3. Unit Semantics & KID
Coverage, 4. Canvas/Exercise Summary Counts) and decomposes them into 4
non-chapter-grouped Markdown tables without listing 题型/ exercise files or
linking to atom-layer notes under 知识点/ or 概念或公式/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from knowledge_taxonomy import (
    canonical_category,
    is_canvas_eligible,
    is_developmental_problem_type,
)
from subject_profiles import canvas_root_rel, content_directory, explanatory_knowledge_dir, linker_state_dir_name
from typing import Any
from urllib.parse import quote, unquote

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


def _series_tables(index, output_dir):
    """Use one set of active lessons and row numbers across the reader indexes."""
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

    return systems, system_sources, lesson_records, other_records


def _docs_links(text: str) -> str:
    """Rebase a root-level catalog into docs, keeping sibling links and anchors."""
    def target(match):
        href = match[1]
        path = unquote(href.split("#")[0])
        if not path or "://" in href or path.startswith("../") or "/" not in path:
            return match[0]
        if path.startswith("清单/"):
            href = href.split("/", 1)[1]
        else:
            href = "../" + href
        return "](" + href + ")"
    return re.sub(r"\]\(([^)\n]+)\)", target, text).replace("[清单/", "[")


def build_knowledge_series_catalog(vault: Path, output_dir: str = "Mathmap") -> tuple[str, dict[str, Any]]:
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    index = VaultIndex(vault, output_dir=output_dir)
    mm = index.mathmap_root
    systems, system_sources, lesson_records, other_records = _series_tables(index, output_dir)
    records = sorted(lesson_records + other_records, key=lambda r: r["seq"])
    k_numbers = _load_knowledge_numbers(mm)
    kid_rows = _collect_kid_rows(records, k_numbers)

    summary_count = sum(1 for r in records if r["group_bucket"] == "summary")
    modeling_ext_count = sum(1 for r in records if r["group_bucket"] == "modeling_ext")
    ext_count = summary_count + modeling_ext_count
    lesson_count = len(lesson_records)
    direct_linked_units = sum(1 for r in records if r["direct_type_links"])
    sys_canvas_dir = mm / canvas_root_rel(vault, output_dir)
    canvas_total = sum(1 for _ in sys_canvas_dir.rglob("*.canvas"))

    lines: list[str] = [
        "# Mathmap 知识点清单（知识串联索引 · 不含题型与原子层）",
        "",
        f"> **定位与四维模型**：本清单**仅列举 `{output_dir}/知识串联/` 中的全部课时、建模、拓展与小结单元**（绝不列举 `题型/` 练一练/习题文件，也绝不列举原子层 `知识点/`、`概念或公式/` 文件）。",
        "> 经维度分析，本清单将核心串联索引正交拆分为下方 **4 张连续二维表格**：**① 教材与来源体系总览**、**② 正课课时串联**、**③ 建模/拓展/章末小结**、**④ 覆盖 KID 与知识串联映射**。",
        "> 为避免按教材章节切碎或单格压缩丢失关系，本清单**不按章节分类**，严格围绕 `知识串联/` 呈现。",
        "",
        "## 使用说明（面向 `题型/` 链接进 `知识串联/`）",
        "",
        f"1. **确定来源体系与挂载覆盖度**：先看「表 1」，了解各体系已有正课（**{lesson_count}**）、建模/拓展（**{modeling_ext_count}**）、小结（**{summary_count}**）及覆盖唯一 KID（**{len(kid_rows)}**）规模。",
        "2. **按教学角色选目标并复制双链**：常规同步/刷题题型优先在「表 2（正课课时总表）」按 `学习目标` 检索并直接复制 `[[Mathmap/知识串联/...]]`；应用建模、背景拓展与全章复习综合题型在「表 3（建模、拓展探究与章末小结单元表）」检索对应角色单元。",
        "3. **同步题型反向引用**：写入 `题型/` YAML 属性 `相关知识组织` 后，由 `backlink_sync.py` 自动同步目标 `知识串联/` 的 `被题型引用`。",
        f"4. **按 KID 反查跨体系串联单元**：若上游审核记录已定位到底层 `KID`（如 `knowledge_bindings` / `article-reviews`），直接在「表 4（覆盖 KID 映射表，共 **{len(kid_rows)}** 项，无截断）」按 `K号`/`KID` 查得可挂载的 `知识串联/` 双链（本表仅放纯编码，绝不链接原子层）。",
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
        sys_canvas_cnt = 0
        if sys_canvas_dir.is_dir():
            if (sys_canvas_dir / "一层" / f"canvas-{sys_name}.canvas").is_file():
                sys_canvas_cnt += 1
            for tier in ("二层", "三层", "四层", "五层", "六层"):
                tier_sys_dir = sys_canvas_dir / tier / sys_name
                if tier_sys_dir.is_dir():
                    sys_canvas_cnt += sum(1 for c in tier_sys_dir.rglob("*.canvas") if c.is_file())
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

    # Table 4: Complete lossless KID -> 知识串联 mapping table (Dimension 3)
    lines.extend(
        [
            f"## 表 4：覆盖 KID 与知识串联映射表（维 3 · 纯编码索引，共 {len(kid_rows)} 项，绝不链接原子层）",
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

    if _summary_policy.enabled(vault):
        from reader_catalogs import navigation
        lines[2:2] = [navigation("知识点清单"), ""]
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
        "canvases_in_vault": canvas_total,
        "table_count": 4,
    }
    return _docs_links(rendered) if (mm / "docs").is_dir() else rendered, summary


def _question_fingerprint(body: str) -> str:
    text = str(body or "").strip()
    text = re.sub(r"^(?:例\s*\d+(?:[-—]\d+)?|变式\s*\d*(?:[-—]\d+)?|\d+[.、．])\s*", "", text)
    text = re.sub(r"!\[\]\([^)]*解析/[^)]+\)", "", text)
    text = re.sub(r"\s+", "", text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def build_full_vault_inventory(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
) -> tuple[dict[str, str], dict[str, Any]]:
    """Build the complete modular comparison catalogs (知识库总清单.md + 清单/*.md)
    and deterministic machine index (<state_dir>/vault-inventory.json).
    """
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    mm = vault / output_dir
    state_dir_name = linker_state_dir_name(vault, output_dir)
    exp_dir_name = explanatory_knowledge_dir(vault, output_dir)
    k_numbers = _load_knowledge_numbers(mm)
    if not k_numbers:
        alt_ledger = mm / state_dir_name / "knowledge-number-ledger.json"
        if alt_ledger.is_file():
            try:
                data = json.loads(alt_ledger.read_text(encoding="utf-8"))
                for kid, entry in (data.get("assignments") or {}).items():
                    if isinstance(entry, dict) and isinstance(entry.get("number"), int):
                        k_numbers[str(kid)] = int(entry["number"])
            except Exception:
                pass

    index = VaultIndex(vault, output_dir=output_dir)

    # Pre-index 知识串联 links to K notes (by KID or rel_path)
    kid_to_series: dict[str, list[str]] = {}
    krel_to_series: dict[str, list[str]] = {}
    series_has_canvas: set[str] = set()
    for rel in sorted(index.md_rels):
        if canonical_category(rel) != "知识串联":
            continue
        p = mm / rel
        raw = p.read_text(encoding="utf-8", errors="ignore")
        fm, body = split_frontmatter(raw)
        ym = get_yaml_map(raw)
        if _as_str_list(ym.get("canvas")):
            series_has_canvas.add(rel)
        kids = _as_str_list(ym.get("knowledge_ids"))
        single_k = str(ym.get("knowledge_id") or "").strip()
        if single_k and single_k not in kids:
            kids.insert(0, single_k)
        for kid in kids:
            kid_to_series.setdefault(kid, [])
            if rel not in kid_to_series[kid]:
                kid_to_series[kid].append(rel)
        for ref in extract_body_links(body):
            res = index.resolve_link(p, ref)
            if res.status == "md" and res.rel_to_mathmap and canonical_category(res.rel_to_mathmap) == "讲解性知识点":
                krel_to_series.setdefault(res.rel_to_mathmap, [])
                if rel not in krel_to_series[res.rel_to_mathmap]:
                    krel_to_series[res.rel_to_mathmap].append(rel)

    items: list[dict[str, Any]] = []
    category_counts: Counter[str] = Counter()
    source_counter: Counter[str] = Counter()
    explanatory_rows: list[dict[str, Any]] = []
    variant_rows: list[dict[str, Any]] = []
    direct_only = _summary_policy.enabled(vault)
    cited_by = {}
    summary_rows: list[dict[str, Any]] = []
    cognition_rows: list[dict[str, Any]] = []
    type_org_rows: list[dict[str, Any]] = []
    exercise_by_source: Counter[str] = Counter()
    multi_solution_questions = 0
    total_questions = 0
    total_answers = 0

    for rel in sorted(index.md_rels):
        cat = canonical_category(rel)
        if cat in {"(root)", "清单", "docs", "views"}:
            continue
        p = mm / rel
        raw = p.read_text(encoding="utf-8", errors="ignore")
        fm, body = split_frontmatter(raw)
        ym = get_yaml_map(raw)
        body_clean = body.strip()
        content_sha = hashlib.sha256(body_clean.encode("utf-8")).hexdigest()
        item_id = str(ym.get("id") or "").strip()
        kind = str(ym.get("kind") or "").strip()
        title = str(ym.get("title") or Path(rel).stem).strip()
        sources = _as_str_list(ym.get("来源")) or _as_str_list(ym.get("source"))
        for s in sources:
            source_counter[s] += 1
        category_counts[cat] += 1

        record: dict[str, Any] = {
            "id": item_id,
            "kind": kind,
            "category": cat,
            "title": title,
            "rel_path": rel,
            "sources": sources,
            "content_sha256": content_sha,
        }
        lo = str(ym.get("learning_objective") or "").strip()
        if lo:
            record["learning_objective"] = lo

        if cat == "讲解性知识点":
            knum = ym.get("knowledge_number")
            if not isinstance(knum, int):
                knum = k_numbers.get(item_id)
            status = str(ym.get("status") or "active").strip()
            linked_series = sorted(set(kid_to_series.get(item_id, []) + krel_to_series.get(rel, [])))
            has_cv = any(sr in series_has_canvas for sr in linked_series) or bool(_as_str_list(ym.get("被画布引用")))
            exp_variants = _as_str_list(ym.get("来源讲解"))
            sum_variants = _as_str_list(ym.get("来源总结")) + ([] if direct_only else _as_str_list(ym.get("来源总结（拓展）")))
            deep_links = _as_str_list(ym.get("二次理解"))
            usage_links = _as_str_list(ym.get("使用方法"))
            map_links = _as_str_list(ym.get("知识图谱"))
            record.update(
                {
                    "knowledge_number": knum,
                    "status": status,
                    "series_links": linked_series,
                    "has_canvas": has_cv,
                    "source_explanations_count": len(exp_variants),
                    "source_summaries_count": len(sum_variants),
                }
            )
            explanatory_rows.append(
                {
                    "knum": knum,
                    "id": item_id,
                    "title": title,
                    "rel": rel,
                    "lo": lo,
                    "status": status,
                    "series_count": len(linked_series),
                    "has_canvas": has_cv,
                    "exp_cnt": len(exp_variants),
                    "sum_cnt": len(sum_variants),
                    "aux_cnt": len(deep_links) + len(usage_links) + len(map_links),
                }
            )
        elif cat == "讲解性知识点/多源讲解":
            targets = _as_str_list(ym.get("explains")) or _as_str_list(ym.get("讲解知识点")) or _as_str_list(ym.get("目标知识点"))
            focus = str(ym.get("focus") or ym.get("侧重") or "").strip()
            record["targets"] = targets
            record["focus"] = focus
            variant_rows.append(
                {
                    "id": item_id,
                    "title": title,
                    "rel": rel,
                    "sources": sources,
                    "focus": focus,
                    "targets": targets,
                }
            )
        elif cat == "总结性知识点":
            sum_targets = _as_str_list(ym.get("summarizes"))
            if direct_only and ym.get("link_status") == "pending" and sum_targets:
                raise ValueError(f"待补总结卡仍含直接关联 {rel}")
            ext_targets = [] if direct_only else _as_str_list(ym.get("summarizes_extension"))
            rel_type = "summarizes" if sum_targets else ("summarizes_extension" if ext_targets else "unlinked")
            all_targets = sum_targets + ext_targets
            record["targets"] = all_targets
            record["relation_type"] = rel_type
            summary_rows.append(
                {
                    "id": item_id,
                    "title": title,
                    "rel": rel,
                    "sources": sources,
                    "targets": all_targets,
                    "relation_type": rel_type,
                }
            )
        elif cat in {"二次理解", "使用方法", "知识图谱", "概念或公式", "约定与规定", "小提示", "问题袋", "趣味知识"}:
            hosts = (
                _as_str_list(ym.get("来源知识点"))
                + _as_str_list(ym.get("应用知识点"))
                + _as_str_list(ym.get("引出知识点"))
                + _as_str_list(ym.get("知识点"))
                + _as_str_list(ym.get("相关知识点"))
            )
            if direct_only and cat == "知识图谱":
                hosts = list(dict.fromkeys(hosts + _as_str_list(ym.get("覆盖知识点"))))
            if direct_only and cat in ("小提示", "问题袋"):
                cited_by[rel] = _as_str_list(ym.get("被引用"))
            record["hosts"] = hosts
            cognition_rows.append(
                {
                    "category": cat,
                    "id": item_id,
                    "title": title,
                    "rel": rel,
                    "sources": sources,
                    "hosts": hosts[:3],
                    "sha8": content_sha[:8],
                }
            )
        elif cat == "题型":
            if "来源说明/" not in rel and Path(rel).name != "来源与整理说明.md":
                dev = is_developmental_problem_type(rel, ym)
                eligible, reason = is_canvas_eligible(rel, ym)
                has_cv = bool(_as_str_list(ym.get("canvas"))) or bool(_as_str_list(ym.get("被画布引用")))
                mounted = _as_str_list(ym.get("相关知识组织"))
                record["developmental"] = dev
                record["canvas_eligible"] = eligible
                type_org_rows.append(
                    {
                        "title": title,
                        "rel": rel,
                        "subcat": "按题型分类" if rel.startswith("题型/按题型分类/") else "按章节分类",
                        "developmental": dev,
                        "canvas_eligible": eligible,
                        "has_canvas": has_cv,
                        "mounted_count": len(mounted),
                    }
                )
        elif cat == "习题":
            total_questions += 1
            qfp = _question_fingerprint(body_clean)
            aids = _as_str_list(ym.get("answer_ids"))
            if len(aids) > 1:
                multi_solution_questions += 1
            record["question_fingerprint"] = qfp
            record["answer_ids"] = aids
            for s in sources or ["未标注来源"]:
                exercise_by_source[s] += 1
        elif cat == "习题/解析":
            total_answers += 1
            record["question_id"] = str(ym.get("question_id") or "").strip()

        items.append(record)

    # Load pending missing explanatory knowledge gaps
    gaps_path = mm / state_dir_name / "pending-knowledge-gaps.json"
    if not gaps_path.is_file():
        gaps_path = mm / ".mathmap-linker" / "pending-knowledge-gaps.json"
    pending_gaps: list[dict[str, Any]] = []
    if gaps_path.is_file():
        try:
            gdata = json.loads(gaps_path.read_text(encoding="utf-8"))
            raw_gaps = gdata.get("gaps") if isinstance(gdata, dict) else gdata
            if isinstance(raw_gaps, list):
                pending_gaps = [g for g in raw_gaps if isinstance(g, dict)]
        except Exception:
            pending_gaps = []

    canvas_total = len(index.canvas_rels)
    explanatory_rows.sort(key=lambda r: (r["knum"] is None, r["knum"] or 0, r["title"], r["rel"]))

    if direct_only:
        from reader_catalogs import render
        _, _, lessons, extensions = _series_tables(index, output_dir)
        unit_count = len(lessons) + len(extensions)
    else:
        unit_count = category_counts.get("知识串联", 0)

    # 1. 知识库总清单.md
    hub_lines = [
        f"# {output_dir} 全库比对总清单",
        "",
        "> **用途**：面向新书入库前盘点、全库精准去重、总结→讲解对齐与孤岛核查的统一入口（由 `knowledge_catalog.py sync` 跨日幂等生成）。",
        "",
        "## 分清单导航",
        "",
        "| 清单名称 | 覆盖范围 | 数量 | 入口 |",
        "| :--- | :--- | :---: | :--- |",
        f"| 知识串联清单 | 教材正课、拓展、小结与 KID 映射（原 `知识点清单.md`） | {unit_count} | {_md_link('知识点清单.md', '知识点清单.md')} |",
        f"| 讲解性知识点清单 | `{exp_dir_name}/` 规范讲解知识点 `K`（入库语义对齐主表） | {len(explanatory_rows)} | {_md_link('清单/讲解性知识点清单.md', '清单/讲解性知识点清单.md')} |",
        f"| 多源讲解清单 | `{exp_dir_name}/多源讲解/` 不同教材/教师独立讲解变体 `E` | {len(variant_rows)} | {_md_link('清单/多源讲解清单.md', '清单/多源讲解清单.md')} |",
        f"| 总结性知识点与缺口清单 | `总结性知识点/` 卡片 `S` 及缺失讲解知识点缺口台账 | {len(summary_rows)} / 缺口 {len(pending_gaps)} | {_md_link('清单/总结性知识点与缺口清单.md', '清单/总结性知识点与缺口清单.md')} |",
        f"| 认知与方法清单 | 二次理解、使用方法、知识图谱、概念/公式、约定、小提示、问题袋、趣味知识 | {len(cognition_rows)} | {_md_link('清单/认知与方法清单.md', '清单/认知与方法清单.md')} |",
        f"| 题型与习题清单 | 发展性题型网络、章节练习组织与习题总量统计 | {len(type_org_rows)} 题型 / {total_questions} 题 | {_md_link('清单/题型与习题清单.md', '清单/题型与习题清单.md')} |",
        "",
        "## 全库目录资产统计",
        "",
        "| 规范目录分类 | 文件数 | Canvas 准入规则 |",
        "| :--- | :---: | :--- |",
    ]
    for cat_name, cnt in sorted(category_counts.items()):
        policy = "允许（组织性+逻辑推导）" if cat_name == "知识串联" else (
            "仅发展性按题型网络允许" if cat_name == "题型" else (
                "经知识串联入图" if cat_name == "讲解性知识点" else "严禁独立建 Canvas"
            )
        )
        hub_lines.append(f"| `{cat_name}` | {cnt} | {policy} |")
    hub_lines.extend(
        [
            f"| `canvas` | {canvas_total} | 画布资产 |",
            "",
            f"- **已收录来源数**：{len(source_counter)}",
            f"- **机器高速比对索引**：`{state_dir_name}/vault-inventory.json`（全库 {len(items)} 条结构化指纹）",
            "",
        ]
    )

    # 2. 清单/讲解性知识点清单.md
    exp_lines = [
        "# 讲解性知识点清单（规范 K 主表）",
        "",
        "> 用于新书（讲解教材或总结手册）入库前与全库规范讲解知识点做语义对齐与缺口判定。",
        "",
        f"共 **{len(explanatory_rows)}** 条规范讲解性知识点。",
        "",
        "| K号 | KID | 讲解性知识点 | 学习目标 | 状态 | 串联数 | Canvas | 多源讲解 | 总结数 | 深化/方法/图谱 |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in explanatory_rows:
        knum_s = f"K#{r['knum']}" if r["knum"] is not None else "—"
        link = _md_link(r["title"], "../" + r["rel"])
        exp_lines.append(
            f"| {knum_s} | `{r['id'] or '—'}` | {link} | {_clean_cell(r['lo'] or '—', 90)} | `{r['status']}` | {r['series_count']} | {'是' if r['has_canvas'] else '否'} | {r['exp_cnt']} | {r['sum_cnt']} | {r['aux_cnt']} |"
        )
    if not explanatory_rows:
        exp_lines.append("| — | — | — | — | — | 0 | 否 | 0 | 0 | 0 |")
    exp_lines.append("")

    # 3. 清单/多源讲解清单.md
    var_lines = [
        "# 多源讲解清单（独立讲解变体 E）",
        "",
        f"共 **{len(variant_rows)}** 篇多来源独立讲解变体。",
        "",
        "| ID | 讲解变体 | 来源 | 教学侧重 | 归属讲解性知识点 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in variant_rows:
        link = _md_link(r["title"], "../" + r["rel"])
        src_s = _clean_cell("、".join(r["sources"]) or "—", 50)
        tgt_s = _clean_cell("；".join(r["targets"]) or "—", 80)
        var_lines.append(f"| `{r['id'] or '—'}` | {link} | {src_s} | {_clean_cell(r['focus'] or '—', 60)} | {tgt_s} |")
    if not variant_rows:
        var_lines.append("| — | — | — | — | — |")
    var_lines.append("")

    # 4. 清单/总结性知识点与缺口清单.md
    sum_lines = [
        "# 总结性知识点与缺失讲解缺口清单",
        "",
        f"## 表 A：已入库总结性知识点（共 {len(summary_rows)} 篇）",
        "",
        "| ID | 总结性知识点 | 来源 | 链接关系 | 目标讲解性知识点 |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ]
    for r in summary_rows:
        link = _md_link(r["title"], "../" + r["rel"])
        src_s = _clean_cell("、".join(r["sources"]) or "—", 50)
        tgt_s = _clean_cell("；".join(r["targets"]) or "（未挂载）", 80)
        sum_lines.append(f"| `{r['id'] or '—'}` | {link} | {src_s} | `{r['relation_type']}` | {tgt_s} |")
    if not summary_rows:
        sum_lines.append("| — | — | — | — | — |")
    sum_lines.extend(
        [
            "",
            f"## 表 B：缺失讲解知识点缺口台账（共 {len(pending_gaps)} 项）",
            "",
            "| 来源书 | 总结卡标题 | 缺失讲解主题 | 处置状态 | 备注 |",
            "| :--- | :--- | :--- | :---: | :--- |",
        ]
    )
    for g in pending_gaps:
        sum_lines.append(
            f"| {_clean_cell(str(g.get('source_label') or g.get('source_id') or '—'), 40)} | {_clean_cell(str(g.get('summary_title') or '—'), 50)} | {_clean_cell(str(g.get('missing_topic') or g.get('summary_title') or '—'), 60)} | `{g.get('disposition', 'DEFER_HOLD_OUT')}` | {_clean_cell(str(g.get('reason') or '—'), 60)} |"
        )
    if not pending_gaps:
        sum_lines.append("| — | — | — | — | — |")
    sum_lines.append("")

    # 5. 清单/认知与方法清单.md
    cog_lines = [
        "# 认知、方法与辅助原子清单",
        "",
        f"共 **{len(cognition_rows)}** 篇（覆盖二次理解、使用方法、知识图谱、概念或公式、约定与规定、小提示、问题袋、趣味知识）。",
        "",
        "| 分类 | ID | 卡片标题 | 来源 | 宿主知识点（前 3） | 内容指纹 |",
        "| :--- | :--- | :--- | :--- | :--- | :---: |",
    ]
    def card_link(title, rel):
        if direct_only:
            title = title.replace("[", "\\[").replace("]", "\\]")
        return _md_link(title, "../" + rel)

    # A checklist import can append rows in book order. Preserve that order on sync.
    summary_sources = {source for r in summary_rows for source in r["sources"]}
    host_links = {}
    if direct_only:
        existing = mm / "清单/认知与方法清单.md"
        if existing.is_file():
            order = {}
            for line in existing.read_text(encoding="utf-8").splitlines():
                cells = line.split(" | ", 2)
                if line.startswith("| `") and len(cells) == 3:
                    order[cells[1].strip("`")] = len(order)
            cognition_rows.sort(key=lambda row: order.get(row["id"], len(order)))
        host_links = {r["rel"]: card_link(r["title"], r["rel"])
                      for group in (summary_rows, explanatory_rows) for r in group}
    for r in cognition_rows:
        from_checklist = direct_only and bool(summary_sources.intersection(r["sources"]))
        link = (card_link(r["title"], r["rel"]) if from_checklist
                else _md_link(r["title"], "../" + r["rel"]))
        src_s = _clean_cell("、".join(r["sources"]) or "—", 40)
        host_s = _clean_cell("；".join(r["hosts"]) or "—", 70)
        if from_checklist and r["hosts"]:
            paths = [h[2:-2].split("|")[0].removeprefix(output_dir + "/") for h in r["hosts"]]
            if all(p in host_links for p in paths):
                host_s = "；".join(host_links[p] for p in paths)
        cog_lines.append(f"| `{r['category']}` | `{r['id'] or '—'}` | {link} | {src_s} | {host_s} | `{r['sha8']}` |")
    if not cognition_rows:
        cog_lines.append("| — | — | — | — | — | — |")
    cog_lines.append("")

    # 6. 清单/题型与习题清单.md
    tx_lines = [
        "# 题型组织与习题资产清单",
        "",
        f"## 表 A：题型组织目录（共 {len(type_org_rows)} 篇）",
        "",
        "| 分类 | 题型/练习页 | 发展性题型网络 | Canvas 准入 | 已有 Canvas | 挂载知识串联数 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for r in type_org_rows:
        link = _md_link(r["title"], "../" + r["rel"])
        tx_lines.append(
            f"| `{r['subcat']}` | {link} | {'是' if r['developmental'] else '否'} | {'允许' if r['canvas_eligible'] else '禁建'} | {'是' if r['has_canvas'] else '否'} | {r['mounted_count']} |"
        )
    if not type_org_rows:
        tx_lines.append("| — | — | 否 | 禁建 | 否 | 0 |")
    tx_lines.extend(
        [
            "",
            f"## 表 B：原子习题与多解法统计（共 {total_questions} 题 / {total_answers} 篇解析 / 多解法复用 {multi_solution_questions} 题）",
            "",
            "| 来源 | 题量 |",
            "| :--- | :---: |",
        ]
    )
    for src, cnt in sorted(exercise_by_source.items(), key=lambda x: (-x[1], x[0])):
        tx_lines.append(f"| {_clean_cell(src, 60)} | {cnt} |")
    if not exercise_by_source:
        tx_lines.append("| — | 0 |")
    tx_lines.append("")

    inventory_json = {
        "schema_version": "kg-vault-inventory/v1",
        "content_directory": output_dir,
        "explanatory_knowledge_dir": exp_dir_name,
        "category_counts": dict(sorted(category_counts.items())),
        "canvas_count": canvas_total,
        "pending_gaps_count": len(pending_gaps),
        "total_items": len(items),
        "items": items,
    }

    outputs: dict[str, str] = {
        "知识库总清单.md": "\n".join(hub_lines),
        "清单/讲解性知识点清单.md": "\n".join(exp_lines),
        "清单/多源讲解清单.md": "\n".join(var_lines),
        "清单/总结性知识点与缺口清单.md": "\n".join(sum_lines),
        "清单/认知与方法清单.md": "\n".join(cog_lines),
        "清单/题型与习题清单.md": "\n".join(tx_lines),
        f"{state_dir_name}/vault-inventory.json": json.dumps(inventory_json, ensure_ascii=False, indent=2) + "\n",
    }
    if direct_only:
        _summary_policy.summary_catalogs(outputs, items, output_dir, _md_link, mm)
        positions = _summary_policy._book_positions({r["rel_path"]: r for r in items}, mm)
        render(outputs, items, output_dir, _md_link, positions, (lessons, extensions), cited_by)
    inv_summary = {
        "total_items": len(items),
        "explanatory_knowledge_count": len(explanatory_rows),
        "multi_source_explanations_count": len(variant_rows),
        "summary_knowledge_count": len(summary_rows),
        "cognition_and_method_count": len(cognition_rows),
        "problem_type_pages_count": len(type_org_rows),
        "questions_count": total_questions,
        "answers_count": total_answers,
        "pending_gaps_count": len(pending_gaps),
        "category_counts": dict(sorted(category_counts.items())),
    }
    if (mm / "docs").is_dir():
        for rel in list(outputs):
            if not rel.endswith(".md"):
                continue
            text = outputs.pop(rel)
            outputs["docs/" + Path(rel).name] = text if rel.startswith("清单/") else _docs_links(text)
    return outputs, inv_summary


def sync_catalog(
    vault: Path,
    *,
    output_dir: str = "Mathmap",
    dry_run: bool = False,
    include_full_inventory: bool = True,
) -> dict[str, Any]:
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    mm = vault / output_dir
    catalog_path = (mm / "docs" if (mm / "docs").is_dir() else mm) / "知识点清单.md"
    rendered, summary = build_knowledge_series_catalog(vault, output_dir=output_dir)
    existing = catalog_path.read_text(encoding="utf-8") if catalog_path.is_file() else ""
    changed = rendered != existing
    updated_files: list[str] = []
    if changed:
        updated_files.append(catalog_path.relative_to(mm).as_posix())
        if not dry_run:
            _atomic_write_text(catalog_path, rendered)

    inv_summary: dict[str, Any] = {}
    if include_full_inventory:
        inv_files, inv_summary = build_full_vault_inventory(vault, output_dir=output_dir)
        for rel, text in inv_files.items():
            dest = mm / rel
            old = dest.read_text(encoding="utf-8") if dest.is_file() else ""
            if text != old:
                changed = True
                updated_files.append(rel)
                if not dry_run:
                    _atomic_write_text(dest, text)

    return {
        "status": "updated" if (changed and not dry_run) else ("dry_run" if dry_run else "up_to_date"),
        "changed": changed,
        "dry_run": dry_run,
        "catalog": str(catalog_path),
        "updated_files": updated_files,
        "summary": summary,
        "inventory_summary": inv_summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync")
    p.add_argument("vault", type=Path)
    p.add_argument("--output", default="Mathmap")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--series-only", action="store_true")

    args = parser.parse_args(argv)
    res = sync_catalog(
        args.vault,
        output_dir=args.output,
        dry_run=args.dry_run,
        include_full_inventory=not args.series_only,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
