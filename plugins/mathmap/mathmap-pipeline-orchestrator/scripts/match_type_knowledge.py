#!/usr/bin/env python3
"""Pre-import matcher aligning exercise/question-type inventories with Mathmap/知识点清单.md.

Produces a reviewable mapping (`type-knowledge-mapping.md` + `type-knowledge-mapping.json`)
that MUST be explicitly approved by the user before `mathmap-linker-agent` may write to `Mathmap/`.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

MAPPING_SCHEMA_VERSION = "pre-import-type-knowledge-mapping/v1"
_CN_CH_NUM = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tkmap-tmp-", dir=str(path.parent))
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


def _atomic_write_json(path: Path, data: Any) -> None:
    _atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s_\-—·,，。()（）:：、\[\]《》【】题型一二三四五六七八九十考向\d]+", "", text)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _infer_mathmap_system(hint: str) -> str | None:
    if re.search(r"人教A[-_ ]*选择性必修第一册|选择性必修\s*(?:第?\s*一\s*册|1)", hint):
        return "人教A-选择性必修第一册"
    if re.search(r"人教A[-_ ]*选择性必修第二册|选择性必修\s*(?:第?\s*二\s*册|2)", hint):
        return "人教A-选择性必修第二册"
    if re.search(r"人教A[-_ ]*选择性必修第三册|选择性必修\s*(?:第?\s*三\s*册|3)", hint):
        return "人教A-选择性必修第三册"
    if re.search(r"人教A[-_ ]*必修第二册|(?<!选择性)必修\s*(?:第?\s*二\s*册|2)", hint):
        return "人教A-必修第二册"
    if re.search(r"人教A[-_ ]*必修第一册|(?<!选择性)必修\s*(?:第?\s*一\s*册|1)", hint):
        return "人教A-必修第一册"
    return None


def _clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "｜").strip()


def _split_md_row(line: str) -> list[str]:
    # Split unescaped pipes inside markdown table row
    parts = re.split(r"(?<!\\)\|", line.strip().strip("|"))
    return [p.replace("\\|", "|").strip() for p in parts]


def _extract_unit_kpoints(vault: Path, unit_vault_rel: str) -> list[dict[str, str]]:
    unit_file = vault / unit_vault_rel
    if not unit_file.is_file():
        return []
    txt = unit_file.read_text(encoding="utf-8-sig")
    kpoints: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_dst in re.findall(r"!\[\[([^\]]+)\]\]|!\[[^\]]*\]\(([^)]+)\)", txt):
        dst = unquote(raw_dst[0] or raw_dst[1])
        if "知识点/" not in dst:
            continue
        cand = (vault / dst) if dst.startswith("Mathmap/") else (unit_file.parent / dst)
        try:
            kp_rel = cand.resolve().relative_to(vault.resolve()).as_posix()
        except ValueError:
            continue
        if not (vault / kp_rel).is_file() or kp_rel in seen:
            continue
        seen.add(kp_rel)
        label = Path(kp_rel).stem
        if label.startswith("知识点-"):
            label = label[4:]
        kpoints.append({"vault_path": kp_rel, "label": label})
    return kpoints


def _catalog_path(mm: Path) -> Path:
    return (mm / "docs" if (mm / "docs").is_dir() else mm) / "知识点清单.md"


def parse_knowledge_catalog(vault: Path, output_dir: str = "Mathmap") -> tuple[str | None, list[dict[str, Any]]]:
    """Parse `Mathmap/知识点清单.md` (with disk 知识串联/ fallback) into matchable knowledge units."""
    mm = vault / output_dir
    catalog_path = _catalog_path(mm)
    catalog_sha = _sha256_file(catalog_path) if catalog_path.is_file() else None
    units: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    if catalog_path.is_file():
        section = ""
        for line in catalog_path.read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("## 表 2"):
                section = "table2"
                continue
            if line.startswith("## 表 3"):
                section = "table3"
                continue
            if line.startswith("## 表 "):
                section = "other"
                continue
            if section not in {"table2", "table3"} or not line.startswith("|"):
                continue
            cells = _split_md_row(line)
            if not cells or not re.fullmatch(r"\d+", cells[0]):
                continue
            system = cells[1].strip("` ")
            unit_code = cells[2].strip("` ")
            unit_title = re.sub(r"^\[([^\]]+)\]\([^)]+\)$", r"\1", cells[3]).strip()
            objective = cells[4].strip() if len(cells) > 4 else ""
            wiki_col = cells[5] if len(cells) > 5 else ""
            m_wiki = re.search(r"\[\[([^\]]+)\]\]", wiki_col)
            if not m_wiki:
                continue
            vault_rel = m_wiki.group(1).split("|", 1)[0].strip()
            if vault_rel in seen_paths:
                continue
            seen_paths.add(vault_rel)
            rel_parts = Path(vault_rel).parts
            chap_code = ""
            sec_code = ""
            for p in rel_parts:
                mc = re.match(r"^第([一二三四五六七八九十\d]+)章", p)
                if mc:
                    chap_code = _CN_CH_NUM.get(mc.group(1), mc.group(1))
                ms = re.match(r"^(\d+\.\d+)\b", p)
                if ms:
                    sec_code = ms.group(1)
            units.append(
                {
                    "system": system,
                    "unit_code": unit_code,
                    "role": "lesson" if section == "table2" else "extension-or-summary",
                    "title": unit_title,
                    "objective": objective,
                    "vault_path": vault_rel,
                    "chapter": chap_code,
                    "section": sec_code,
                    "is_summary": "小结" in Path(vault_rel).stem,
                    "kpoints": _extract_unit_kpoints(vault, vault_rel),
                }
            )

    # Fallback / supplement from disk if 知识点清单.md is absent or partial (e.g., sandbox tests)
    series_dir = mm / "知识串联"
    if not units and series_dir.is_dir():
        for p in sorted(series_dir.rglob("*.md")):
            rel_parts = p.relative_to(series_dir).parts
            if "讲解片段" in rel_parts or "attachments" in rel_parts or len(rel_parts) < 2:
                continue
            vault_rel = p.relative_to(vault).as_posix()
            if vault_rel in seen_paths:
                continue
            seen_paths.add(vault_rel)
            system = rel_parts[0]
            txt = p.read_text(encoding="utf-8-sig")
            m_t = re.search(r'(?m)^title:\s*"?(.+?)"?\s*$', txt)
            m_o = re.search(r'(?m)^learning_objective:\s*"?(.*?)"?\s*$', txt)
            chap_code = ""
            sec_code = ""
            for part in rel_parts[1:]:
                mc = re.match(r"^第([一二三四五六七八九十\d]+)章", part)
                if mc:
                    chap_code = _CN_CH_NUM.get(mc.group(1), mc.group(1))
                ms = re.match(r"^(\d+\.\d+)\b", part)
                if ms:
                    sec_code = ms.group(1)
            units.append(
                {
                    "system": system,
                    "unit_code": p.stem,
                    "role": "extension-or-summary" if "小结" in p.stem else "lesson",
                    "title": m_t.group(1).strip() if m_t else p.stem,
                    "objective": m_o.group(1).strip() if m_o else "",
                    "vault_path": vault_rel,
                    "chapter": chap_code,
                    "section": sec_code,
                    "is_summary": "小结" in p.stem,
                    "kpoints": _extract_unit_kpoints(vault, vault_rel),
                }
            )
    return catalog_sha, units


def _parse_section_and_chapter_from_path(vault_rel: str) -> tuple[str, str]:
    chap_code = ""
    sec_code = ""
    for part in Path(vault_rel).parts:
        mc = re.match(r"^(?:\d+_)?第([一二三四五六七八九十\d]+)章", part)
        if mc:
            chap_code = _CN_CH_NUM.get(mc.group(1), mc.group(1))
        ms_dot = re.match(r"^(\d+\.\d+)\b", part)
        if ms_dot:
            sec_code = ms_dot.group(1)
        else:
            ms_digits = re.match(r"^(\d{2,3})_", part)
            if ms_digits and not re.match(r"^\d+_第", part):
                digits = ms_digits.group(1)
                sec_code = f"{digits[0]}.{digits[1]}"
    return chap_code, sec_code


def _extract_source_items_from_inventory(vault: Path, inv_file: Path) -> list[dict[str, Any]]:
    """Extract organizers and typed entries from `<root>/题型清单.md`."""
    txt = inv_file.read_text(encoding="utf-8-sig")
    title = inv_file.parent.name
    m_st = re.search(r'(?m)^source_title:\s*"?(.+?)"?\s*$', txt)
    if m_st:
        title = m_st.group(1).strip()
    m_sys = re.search(r'(?m)^mathmap_system:\s*"?(.+?)"?\s*$', txt)
    sys_hint = m_sys.group(1).strip() if m_sys else title

    items: list[dict[str, Any]] = []
    mode = ""
    has_table3 = "## 表 3" in txt
    for line in txt.splitlines():
        if line.startswith("## 表 2"):
            mode = "leaf" if has_table3 else "qtype"
            continue
        if line.startswith("## 表 3"):
            mode = "qtype"
            continue
        if line.startswith("## 表 "):
            mode = ""
            continue
        if not mode or not line.startswith("|"):
            continue
        cells = _split_md_row(line)
        if not cells or not re.fullmatch(r"\d+", cells[0]):
            continue
        if mode == "qtype":
            # Single-book table 3 has: # | 所属题型 | 来源 | 章节 | 题数 | 所属叶子组织页 | ...
            # Series table 2 has: # | 分册 | 所属题型 | 来源 | 章节 | 题数 | 所属叶子组织页 | ...
            if len(cells) >= 7 and not cells[1].startswith("**"):
                book_label = cells[1].strip()
                qt_name = cells[2].strip("* ")
                prov = cells[3].strip()
                chapter_sec = cells[4].strip()
                q_count = int(cells[5]) if re.fullmatch(r"\d+", cells[5].strip()) else 0
                leaf_col = cells[6]
            else:
                book_label = title
                qt_name = cells[1].strip("* ")
                prov = cells[2].strip()
                chapter_sec = cells[3].strip()
                q_count = int(cells[4]) if re.fullmatch(r"\d+", cells[4].strip()) else 0
                leaf_col = cells[5]
            leaf_links = [
                {"vault_path": m[0].strip(), "label": (m[1] or Path(m[0]).stem).strip()}
                for m in re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", leaf_col)
            ]
            first_path = leaf_links[0]["vault_path"] if leaf_links else ""
            chap_code, sec_code = _parse_section_and_chapter_from_path(first_path)
            items.append(
                {
                    "item_id": f"{book_label}:{qt_name}",
                    "book": book_label,
                    "mathmap_system_hint": _infer_mathmap_system(f"{book_label} {sys_hint} {first_path}"),
                    "question_type": qt_name,
                    "provenance": prov,
                    "chapter_section": chapter_sec,
                    "question_count": q_count,
                    "leaf_links": leaf_links,
                    "chapter_code": chap_code,
                    "section_code": sec_code,
                }
            )
    return items


def _extract_source_items_from_directory(vault: Path, source_dir: Path) -> list[dict[str, Any]]:
    """Fallback for raw exercise/chapter-exercise organizer directories without `题型清单.md`."""
    inv_file = source_dir / "题型清单.md"
    if inv_file.is_file():
        return _extract_source_items_from_inventory(vault, inv_file)
    book_label = source_dir.name
    sys_hint = _infer_mathmap_system(source_dir.as_posix())
    by_qt: dict[str, dict[str, Any]] = {}
    for qf in sorted(source_dir.rglob("*.md")):
        if re.fullmatch(r"Q\d+A\d+", qf.stem) or qf.stem in {"index", "题型清单"}:
            continue
        if not re.fullmatch(r"Q\d+", qf.stem):
            continue
        txt = qf.read_text(encoding="utf-8-sig")
        m_qt = re.search(r'(?m)^所属题型:\s*"?(.+?)"?\s*$', txt)
        parent_org = qf.parent.parent if qf.parent.name == "questions" else qf.parent
        org_md = parent_org / f"{parent_org.name}.md"
        if not org_md.is_file():
            cands = sorted(parent_org.glob("*.md"))
            org_md = cands[0] if cands else qf
        qt_name = m_qt.group(1).strip() if m_qt else parent_org.name
        try:
            org_rel = org_md.resolve().relative_to(vault.resolve()).as_posix()
        except ValueError:
            org_rel = org_md.as_posix()
        chap_code, sec_code = _parse_section_and_chapter_from_path(org_rel)
        b = by_qt.get(qt_name)
        if b is None:
            b = {
                "item_id": f"{book_label}:{qt_name}",
                "book": book_label,
                "mathmap_system_hint": sys_hint,
                "question_type": qt_name,
                "provenance": "原书题型" if m_qt else "组织层目录",
                "chapter_section": parent_org.parent.name,
                "question_count": 0,
                "leaf_links": [{"vault_path": org_rel, "label": parent_org.name}],
                "chapter_code": chap_code,
                "section_code": sec_code,
            }
            by_qt[qt_name] = b
        b["question_count"] += 1
    return list(by_qt.values())


def match_item_to_units(
    item: dict[str, Any],
    units: list[dict[str, Any]],
) -> dict[str, Any]:
    sys_hint = item.get("mathmap_system_hint")
    sys_units = [u for u in units if not sys_hint or u.get("system") == sys_hint]
    if not sys_units:
        sys_units = units

    chap = item.get("chapter_code", "")
    sec = item.get("section_code", "")
    scope = "global"
    pool = sys_units
    if sec:
        sec_pool = [u for u in sys_units if u.get("section") == sec]
        if sec_pool:
            pool = sec_pool
            scope = "section-exact"
    if scope == "global" and chap:
        chap_pool = [u for u in sys_units if u.get("chapter") == chap]
        if chap_pool:
            pool = chap_pool
            scope = "chapter-match"

    q_text = f"{item.get('question_type', '')} {item.get('chapter_section', '')}"
    q_bi = _bigrams(q_text)
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, u in enumerate(pool):
        u_bi = _bigrams(f"{u['title']} {u['objective']} {' '.join(k['label'] for k in u['kpoints'])}")
        overlap = len(q_bi & u_bi)
        bonus = 0.25 if (u["is_summary"] and not sec) else 0.0
        scored.append((overlap + bonus, -idx, u))
    scored.sort(reverse=True)
    top_units = [u for _, _, u in scored[:2]]
    best_overlap = scored[0][0] if scored else 0.0

    kp_pool: list[dict[str, str]] = []
    seen_kp: set[str] = set()
    for u in top_units:
        for kp in u["kpoints"]:
            if kp["vault_path"] not in seen_kp:
                seen_kp.add(kp["vault_path"])
                kp_pool.append(kp)
    kp_scored = sorted(
        ((len(q_bi & _bigrams(kp["label"])), -i, kp) for i, kp in enumerate(kp_pool)),
        reverse=True,
    )
    top_kps = [kp for _, _, kp in kp_scored[:3]]

    if scope == "section-exact" and (best_overlap >= 1.0 or len(pool) <= 2):
        confidence = "high"
    elif scope in {"section-exact", "chapter-match"} and top_units:
        confidence = "medium"
    else:
        confidence = "low"

    reason = (
        f"{scope}（节次/章节直配 + 语义重合度 {best_overlap:.1f}）"
        if top_units
        else "未检索到匹配的 Mathmap 知识串联单元，需人工补充目标"
    )
    return {
        **item,
        "match_scope": scope,
        "confidence": confidence,
        "review_required": confidence != "high" or not top_units,
        "match_reason": reason,
        "matched_units": [
            {
                "unit_code": u["unit_code"],
                "title": u["title"],
                "vault_path": u["vault_path"],
                "system": u["system"],
            }
            for u in top_units
        ],
        "matched_kpoints": top_kps,
    }


def generate_mapping_review(
    vault: Path,
    sources: list[Path],
    *,
    out_dir: Path,
    output_dir: str = "Mathmap",
) -> tuple[dict[str, Any], Path, Path]:
    vault = vault.expanduser().resolve()
    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    catalog_sha, units = parse_knowledge_catalog(vault, output_dir=output_dir)
    all_items: list[dict[str, Any]] = []
    source_records: list[dict[str, str]] = []
    for src in sources:
        src_p = src.expanduser().resolve()
        if src_p.is_file():
            all_items.extend(_extract_source_items_from_inventory(vault, src_p))
            source_records.append({"path": str(src_p), "sha256": _sha256_file(src_p)})
        elif src_p.is_dir():
            all_items.extend(_extract_source_items_from_directory(vault, src_p))
            inv_cand = src_p / "题型清单.md"
            rec: dict[str, str] = {"path": str(src_p)}
            if inv_cand.is_file():
                rec["inventory_sha256"] = _sha256_file(inv_cand)
            source_records.append(rec)
        else:
            raise FileNotFoundError(f"Question-type source not found: {src_p}")

    mappings = [match_item_to_units(item, units) for item in all_items]
    high_cnt = sum(1 for m in mappings if m["confidence"] == "high")
    med_cnt = sum(1 for m in mappings if m["confidence"] == "medium")
    low_cnt = sum(1 for m in mappings if m["confidence"] == "low")
    unmapped = [m["item_id"] for m in mappings if not m["matched_units"]]

    payload: dict[str, Any] = {
        "schema_version": MAPPING_SCHEMA_VERSION,
        "status": "awaiting_user_review",
        "user_approved": False,
        "reviewer_confirmed": False,
        "approved_by": None,
        "approved_at": None,
        "vault_root": str(vault),
        "knowledge_catalog_path": str(_catalog_path(vault / output_dir).resolve()),
        "knowledge_catalog_sha256": catalog_sha,
        "sources": source_records,
        "summary": {
            "total_items": len(mappings),
            "high_confidence": high_cnt,
            "medium_confidence": med_cnt,
            "low_confidence": low_cnt,
            "unmapped_count": len(unmapped),
            "total_questions": sum(m.get("question_count", 0) for m in mappings),
        },
        "unmapped_items": unmapped,
        "mappings": mappings,
    }

    def fmt_wiki(items_list: list[dict[str, str]], pk: str, lk: str) -> str:
        if not items_list:
            return "—"
        return " / ".join(f"[[{x[pk]}\\|{x[lk]}]]" for x in items_list)

    md_lines = [
        "# 入库前预匹配审核表：题型/章节习题清单 ↔ Mathmap 知识点清单",
        "",
        f"> **当前审核状态**：`{payload['status']}`（`user_approved: false`）—— **经用户审核确认前，流水线阻断进入 `mathmap-linker-agent` 写入阶段！**",
        f"> **知识基准清单**：[[{_catalog_path(vault / output_dir).relative_to(vault).as_posix()}|知识点清单]]（共载入 `{len(units)}` 个知识串联单元）",
        "",
        "## 表 1：匹配度与待审核统计",
        "",
        "| 匹配项总数（题型/组织层） | 涉及总题数 | 高置信度 (`high`) | 中置信度（章级综合 `medium`） | 低置信度 (`low`) | 未匹配项 |",
        "| :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| {len(mappings)} | {payload['summary']['total_questions']} | {high_cnt} | {med_cnt} | {low_cnt} | {len(unmapped)} |",
        "",
        "## 表 2：逐项匹配结果对照表（待用户审核）",
        "",
        "| # | 分册/来源 | 所属题型 / 组织项 | 题数 | 置信度 | 匹配到 Mathmap 知识串联单元 | 关联知识点（参考） | 所属叶子组织页 | 匹配依据 |",
        "| :---: | :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- |",
    ]
    for idx, m in enumerate(mappings, 1):
        md_lines.append(
            f"| {idx} | {_clean_cell(m['book'])} | **{_clean_cell(m['question_type'])}** | {m['question_count']} | "
            f"`{m['confidence']}` | {fmt_wiki(m['matched_units'], 'vault_path', 'title')} | "
            f"{fmt_wiki(m['matched_kpoints'], 'vault_path', 'label')} | "
            f"{fmt_wiki(m['leaf_links'], 'vault_path', 'label')} | {_clean_cell(m['match_reason'])} |"
        )

    need_check = [m for m in mappings if m["review_required"]]
    md_lines.extend(["", f"## 表 3：需人工重点复核项（共 {len(need_check)} 项 · 含章末综合/未直接分节项）", ""])
    if not need_check:
        md_lines.append("- 无额外待重点复核项。")
    else:
        md_lines.extend([
            "| # | 分册/来源 | 所属题型 | 所在章节/栏目 | 置信度 | 候选知识串联 | 复核说明 |",
            "| :---: | :---: | :--- | :--- | :---: | :--- | :--- |",
        ])
        for idx, m in enumerate(need_check, 1):
            md_lines.append(
                f"| {idx} | {_clean_cell(m['book'])} | {_clean_cell(m['question_type'])} | {_clean_cell(m['chapter_section'])} | "
                f"`{m['confidence']}` | {fmt_wiki(m['matched_units'], 'vault_path', 'title')} | {_clean_cell(m['match_reason'])} |"
            )

    md_lines.append("")
    json_out = out_dir / "type-knowledge-mapping.json"
    md_out = out_dir / "type-knowledge-mapping.md"
    _atomic_write_json(json_out, payload)
    _atomic_write_text(md_out, "\n".join(md_lines))
    return payload, json_out, md_out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", type=Path, required=True)
    p.add_argument("--source", type=Path, action="append", required=True, help="Path to 题型清单.md or QTG/exercise root dir")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--output-dir", default="Mathmap")
    args = p.parse_args(argv)
    payload, json_out, md_out = generate_mapping_review(
        args.vault, args.source, out_dir=args.out_dir, output_dir=args.output_dir
    )
    print(json.dumps({
        "status": payload["status"],
        "json_out": str(json_out),
        "md_out": str(md_out),
        "summary": payload["summary"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
