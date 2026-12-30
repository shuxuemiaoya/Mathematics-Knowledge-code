"""Standardized handoff report generator for mathmap-linker-agent and mathmap-pipeline-orchestrator."""
from __future__ import annotations

from collections import Counter, defaultdict
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .common import load_json, sha256_file, sha256_text, write_json_atomic, write_text_atomic

HANDOFF_SCHEMA_VERSION = "qtg-handoff-report/v1"


_CN_CH_NUM = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9", "十": "10"}


def _infer_mathmap_system(title: str, graph_root: Path) -> str | None:
    hint = f"{title} {graph_root.as_posix()}"
    if "选择性必修" in hint and any(tok in hint for tok in ("1", "一")):
        return "人教A-选择性必修第一册"
    if "选择性必修" in hint and any(tok in hint for tok in ("2", "二")):
        return "人教A-选择性必修第二册"
    if "选择性必修" in hint and any(tok in hint for tok in ("3", "三")):
        return "人教A-选择性必修第三册"
    if "必修" in hint and any(tok in hint for tok in ("2", "二")):
        return "人教A-必修第二册"
    if "必修" in hint and any(tok in hint for tok in ("1", "一")):
        return "人教A-必修第一册"
    return None


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s_\-—·,，。()（）:：、\[\]题型一二三四五六七八九十考向\d]+", "", text)
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _load_mathmap_catalog(vault_root: Path, system_name: str | None) -> dict[str, Any]:
    """Load available Mathmap 知识串联 lessons and their embedded 知识点 atoms for candidate linking."""
    series_root = vault_root / "Mathmap" / "知识串联"
    if not series_root.is_dir() or not system_name:
        return {"system": None, "by_section": {}, "by_chapter": {}, "units": []}
    sys_dir = series_root / system_name
    if not sys_dir.is_dir():
        return {"system": None, "by_section": {}, "by_chapter": {}, "units": []}

    by_section: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_chapter: dict[str, list[dict[str, Any]]] = defaultdict(list)
    units: list[dict[str, Any]] = []
    for unit_path in sorted(sys_dir.rglob("*.md")):
        rel_parts = unit_path.relative_to(sys_dir).parts
        if "讲解片段" in rel_parts or "attachments" in rel_parts:
            continue
        rel_vault = unit_path.relative_to(vault_root).with_suffix(".md").as_posix()
        txt = unit_path.read_text(encoding="utf-8-sig")
        title = unit_path.stem
        m_title = re.search(r'(?m)^title:\s*"?(.+?)"?\s*$', txt)
        if m_title:
            title = m_title.group(1).strip()
        m_obj = re.search(r'(?m)^learning_objective:\s*"?(.*?)"?\s*$', txt)
        objective = m_obj.group(1).strip() if m_obj else ""

        kpoints: list[dict[str, str]] = []
        seen_kp: set[str] = set()
        for raw_dst in re.findall(r"!\[\[([^\]]+)\]\]|!\[[^\]]*\]\(([^)]+)\)", txt):
            dst = raw_dst[0] or raw_dst[1]
            decoded = unquote(dst)
            if "知识点/" not in decoded:
                continue
            cand = (vault_root / decoded) if decoded.startswith("Mathmap/") else (unit_path.parent / decoded)
            try:
                kp_rel = cand.resolve().relative_to(vault_root.resolve()).as_posix()
            except ValueError:
                continue
            if not (vault_root / kp_rel).is_file() or kp_rel in seen_kp:
                continue
            seen_kp.add(kp_rel)
            kp_label = Path(kp_rel).stem
            if kp_label.startswith("知识点-"):
                kp_label = kp_label[4:]
            kpoints.append({"vault_path": kp_rel, "label": kp_label})

        chap_code = ""
        sec_code = ""
        for part in rel_parts:
            mc = re.match(r"^第([一二三四五六七八九十\d]+)章", part)
            if mc:
                chap_code = _CN_CH_NUM.get(mc.group(1), mc.group(1))
            ms = re.match(r"^(\d+\.\d+)\b", part)
            if ms:
                sec_code = ms.group(1)

        rec = {
            "vault_path": rel_vault,
            "title": title,
            "objective": objective,
            "chapter": chap_code,
            "section": sec_code,
            "is_summary": "小结" in unit_path.stem,
            "kpoints": kpoints,
        }
        units.append(rec)
        if sec_code:
            by_section[sec_code].append(rec)
        if chap_code:
            by_chapter[chap_code].append(rec)
    return {
        "system": system_name,
        "by_section": dict(by_section),
        "by_chapter": dict(by_chapter),
        "units": units,
    }


def _qtg_section_and_chapter(rel_dir_parts: tuple[str, ...]) -> tuple[str, str]:
    chap_code = ""
    sec_code = ""
    for part in rel_dir_parts:
        mc = re.match(r"^\d+_第([一二三四五六七八九十\d]+)章", part)
        if mc:
            chap_code = _CN_CH_NUM.get(mc.group(1), mc.group(1))
        ms = re.match(r"^(\d{2,3})_", part)
        if ms and not re.match(r"^\d+_第", part):
            digits = ms.group(1)
            sec_code = f"{digits[0]}.{digits[1]}"
    return chap_code, sec_code


def _match_mathmap_candidates(
    catalog: dict[str, Any],
    chap_code: str,
    sec_code: str,
    query_text: str,
    *,
    max_units: int = 2,
    max_kpoints: int = 3,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if not catalog.get("units"):
        return [], []
    pool = catalog["by_section"].get(sec_code, [])
    if not pool and chap_code:
        pool = catalog["by_chapter"].get(chap_code, [])
    if not pool:
        return [], []

    q_bi = _bigrams(query_text)
    scored_units: list[tuple[float, int, dict[str, Any]]] = []
    for idx, u in enumerate(pool):
        u_bi = _bigrams(f"{u['title']} {u['objective']} {' '.join(k['label'] for k in u['kpoints'])}")
        overlap = len(q_bi & u_bi)
        bonus = 0.25 if (u["is_summary"] and not sec_code) else 0.0
        scored_units.append((overlap + bonus, -idx, u))
    scored_units.sort(reverse=True)
    chosen_units = [u for _, _, u in scored_units[:max_units]]

    kp_pool: list[dict[str, str]] = []
    seen_kp: set[str] = set()
    for u in chosen_units:
        for kp in u["kpoints"]:
            if kp["vault_path"] not in seen_kp:
                seen_kp.add(kp["vault_path"])
                kp_pool.append(kp)
    scored_kps: list[tuple[float, int, dict[str, str]]] = []
    for idx, kp in enumerate(kp_pool):
        overlap = len(q_bi & _bigrams(kp["label"]))
        scored_kps.append((float(overlap), -idx, kp))
    scored_kps.sort(reverse=True)
    return (
        [{"vault_path": u["vault_path"], "title": u["title"]} for u in chosen_units],
        [kp for _, _, kp in scored_kps[:max_kpoints]],
    )


def _format_wikilinks(items: list[dict[str, str]], path_key: str, label_key: str) -> str:
    if not items:
        return "—"
    return " / ".join(f"[[{it[path_key]}\\|{it[label_key]}]]" for it in items)


def _table_safe(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("|", "｜").strip()


def _summary_presentation(profile: dict[str, Any]) -> bool:
    """Detect numbered-summary profiles (总结型同步教辅: atomic knowledge, no 知识串联)."""
    configured = Path(profile.get("format", {}).get("adapter") or "")
    staging = Path(profile["paths"]["staging_root"])
    if not configured.is_file():
        configured = staging / "format-adapter.json"
    if not configured.is_file():
        return False
    adapter = load_json(configured)
    return adapter.get("knowledge", {}).get("presentation") == "numbered-summary"


def build_question_type_inventory(
    profile_path: Path,
    hierarchy_path: Path,
    content_path: Path,
) -> tuple[dict[str, Any], str]:
    """Build a root-level 题型清单.md mapping QTG leaves and 所属题型 to Mathmap 知识串联 & 知识点."""
    profile = load_json(profile_path)
    hierarchy = load_json(hierarchy_path)
    content = load_json(content_path)
    qtm_cand = content_path.parent / "question-type-manifest.json"
    if content_path.name == "content-application-report.json" and qtm_cand.is_file():
        qtm = load_json(qtm_cand)
        if qtm.get("questions"):
            content = qtm

    vault_root = Path(profile["paths"]["vault_root"]).resolve()
    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    title = str(profile.get("title") or graph_root.name)
    system_name = _infer_mathmap_system(title, graph_root)
    summary_mode = _summary_presentation(profile)
    catalog = ({"system": None, "by_section": {}, "by_chapter": {}, "units": []}
               if summary_mode else _load_mathmap_catalog(vault_root, system_name))

    raw_entries = list(hierarchy.get("notes") or hierarchy.get("entries") or [])
    typed_nodes = {}
    blocks = {node["key"]: node for node in content.get("functional_nodes", [])}
    for node in blocks.values():
        if node.get("role") in {"question-type", "question_type"}:
            typed_nodes[node["key"]] = {**node, "parent": node.get("source_note_key"),
                                       "question_type": node.get("title")}
    raw_entries.extend(typed_nodes.values())
    note_by_key: dict[str, dict[str, Any]] = {
        str(item["key"]): item for item in raw_entries if item.get("key")
    }
    questions = content.get("questions", [])

    qs_by_owner: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for q in questions:
        owner_key = str(q.get("source_note_key") or "")
        block = blocks.get(q.get("owner"))
        while block:
            if block["key"] in typed_nodes:
                owner_key = block["key"]
                break
            block = blocks.get(block.get("parent"))
        qs_by_owner[owner_key].append(q)

    # Order leaf organizers cleanly in document order
    leaf_rows: list[dict[str, Any]] = []
    agg_by_qtype: dict[str, dict[str, Any]] = {}

    for entry in raw_entries:
        key = str(entry.get("key") or "")
        if not key or key == "root" or entry.get("structural_only"):
            continue
        owner_qs = qs_by_owner.get(key, [])
        if not owner_qs:
            continue
        note_path = Path(entry.get("path") or entry.get("output") or "")
        try:
            vault_rel = note_path.resolve().relative_to(vault_root).as_posix()
        except ValueError:
            vault_rel = note_path.as_posix()
        try:
            graph_rel = note_path.resolve().relative_to(graph_root).as_posix()
        except ValueError:
            graph_rel = note_path.name

        # Build human breadcrumb from ancestors
        crumbs: list[str] = []
        cur = entry
        seen_anc: set[str] = set()
        while cur and str(cur.get("key")) != "root":
            ckey = str(cur.get("key"))
            if ckey in seen_anc:
                break
            seen_anc.add(ckey)
            crumbs.append(str(cur.get("title") or ckey))
            pkey = cur.get("parent") or cur.get("parent_key")
            cur = note_by_key.get(str(pkey)) if pkey else None
        crumbs.reverse()

        rel_parts = Path(graph_rel).parent.parts
        chap_code, sec_code = _qtg_section_and_chapter(rel_parts)
        is_typed_leaf = bool(entry.get("question_type"))
        leaf_qtypes: list[str] = []
        seen_lqt: set[str] = set()
        for q in owner_qs:
            qt = str(q.get("question_type") or "").strip()
            if qt and qt not in seen_lqt:
                seen_lqt.add(qt)
                leaf_qtypes.append(qt)

        unit_cands, kp_cands = _match_mathmap_candidates(
            catalog,
            chap_code,
            sec_code,
            f"{' '.join(crumbs)} {' '.join(leaf_qtypes)}",
        )
        leaf_row = {
            "key": key,
            "title": str(entry.get("title") or key),
            "breadcrumb": " / ".join(crumbs[:-1]) if len(crumbs) > 1 else "—",
            "leaf_kind": "原书题型" if is_typed_leaf else "综合能力板块",
            "vault_rel": vault_rel,
            "question_count": len(owner_qs),
            "question_types": leaf_qtypes,
            "chapter_code": chap_code,
            "section_code": sec_code,
            "unit_candidates": unit_cands,
            "kpoint_candidates": kp_cands,
        }
        leaf_rows.append(leaf_row)

        for q in owner_qs:
            qt = str(q.get("question_type") or "").strip() or "未命名题型"
            prov = str(q.get("question_type_provenance") or "source") if q.get("question_type") else "unclassified"
            q_out = Path(str(q.get("output") or q.get("question_note") or ""))
            try:
                q_vault_rel = q_out.resolve().relative_to(vault_root).as_posix()
            except ValueError:
                q_vault_rel = q_out.as_posix()
            bucket = agg_by_qtype.get(qt)
            if bucket is None:
                u_c, k_c = _match_mathmap_candidates(
                    catalog,
                    chap_code,
                    sec_code,
                    f"{qt} {' '.join(crumbs)}",
                )
                bucket = {
                    "question_type": qt,
                    "provs": set(),
                    "sections": [],
                    "leaf_links": [],
                    "leaf_seen": set(),
                    "q_links": [],
                    "unit_candidates": u_c,
                    "kpoint_candidates": k_c,
                }
                agg_by_qtype[qt] = bucket
            bucket["provs"].add(prov)
            sec_label = " / ".join(crumbs[:2]) if len(crumbs) >= 2 else (crumbs[0] if crumbs else "—")
            if sec_label not in bucket["sections"]:
                bucket["sections"].append(sec_label)
            if vault_rel not in bucket["leaf_seen"]:
                bucket["leaf_seen"].add(vault_rel)
                bucket["leaf_links"].append({"vault_path": vault_rel, "label": str(entry.get("title") or key)})
            bucket["q_links"].append({"vault_path": q_vault_rel, "label": q_out.stem})

    typed_leaf_count = sum(1 for r in leaf_rows if r["leaf_kind"] == "原书题型")
    band_leaf_count = len(leaf_rows) - typed_leaf_count
    prov_counts = Counter((q.get("question_type_provenance") or "source") if q.get("question_type") else "unclassified" for q in questions)
    unique_type_list = list(agg_by_qtype.values())

    summary_data = {
        "title": title,
        "graph_root": str(graph_root),
        "mathmap_system": system_name,
        "leaf_organizer_count": len(leaf_rows),
        "typed_leaf_count": typed_leaf_count,
        "band_leaf_count": band_leaf_count,
        "question_count": len(questions),
        "unique_question_type_count": len(unique_type_list),
        "provenance_counts": dict(prov_counts),
        "leaf_rows": leaf_rows,
        "question_types": [
            {
                "question_type": b["question_type"],
                "provenances": sorted(b["provs"]),
                "sections": b["sections"],
                "question_count": len(b["q_links"]),
                "leaf_links": b["leaf_links"],
                "q_links": b["q_links"],
                "unit_candidates": b["unit_candidates"],
                "kpoint_candidates": b["kpoint_candidates"],
            }
            for b in unique_type_list
        ],
    }

    has_mathmap_kb = (vault_root / "Mathmap" / "知识点清单.md").is_file() and not summary_mode
    intro = (
        "> 本清单自动汇总本册全部**叶子组织层**（原书具体题型独立成页 + 无具体题型的综合板块单列成页）与全部去重 **`所属题型`**（含原书题型与大模型判题题型）。"
        "本册为**总结型同步教辅**，所有知识点均为**原子层级知识点（知识属性: 总结）**，直接对接 `Mathmap/知识点/` 原子层；"
        "入库时由 `mathmap-linker-agent` 将本册题目与原子知识点逐题对应。"
        if summary_mode else
        "> 本清单自动汇总本册全部**叶子组织层**（原书具体题型独立成页 + 无具体题型的综合板块单列成页）与全部去重 **`所属题型`**（含原书题型与大模型判题题型），并给出 `Mathmap` 中对应教材章节的**知识串联 / 知识点候选双链**，方便在审核及 `mathmap-linker-agent` 入库时直接做双向对应与挂载。"
    )
    lines = [
        "---",
        'inventory_type: "question-type-inventory"',
        f'source_title: "{_table_safe(title)}"',
        f'mathmap_system: "{system_name or ""}"',
        f"leaf_organizer_count: {len(leaf_rows)}",
        f"typed_leaf_count: {typed_leaf_count}",
        f"band_leaf_count: {band_leaf_count}",
        f"unique_question_type_count: {len(unique_type_list)}",
        f"question_count: {len(questions)}",
        "canvas_included: false",
        "---",
        "",
        f"# {_table_safe(title)} · 题型清单",
        "",
        intro,
        "",
        "## 使用说明（对接 `Mathmap` 知识点）" if summary_mode else "## 使用说明（对接 `Mathmap` 知识点 / 知识串联）",
        "",
        f"1. **全书目录总入口**：[[{(graph_root / 'index.md').resolve().relative_to(vault_root).as_posix()}|全书原序目录 index.md]]"
        + (f" · **图谱知识串联清单**：[[Mathmap/知识点清单.md|Mathmap 知识点清单]]（对应体系：`{system_name}`）" if has_mathmap_kb and system_name else ""),
        "2. **按叶子组织层浏览**（表 2）：每条独立 `题型` 或综合能力板块均对应一张叶子组织页，点击即可展开该组全部题目与独立解析。",
        "3. **按 `所属题型` 精确对应知识点**（表 3）：分别记录原书题型及经审核推定的题型，未判定项单列；"
        + ("本册知识点均为原子层级，直接对接 `Mathmap/知识点/` 原子层，入库时由 `mathmap-linker-agent` 结合题干逐题终审确认。"
           if summary_mode else
           "`对应 Mathmap 知识串联 / 知识点候选` 为按章节点自动召回的参考链接，入库时仍需 `mathmap-linker-agent` 结合题干逐题终审确认。"),
        "",
        "## 表 1：本册题型规模总览",
        "",
        "| 来源名称 | 叶子组织层总数 | 原书题型独立叶子层 | 综合板块叶子层 | 去重 `所属题型` 数 | 题目总数 | 原书来源题型题数 | 大模型判型题数 | 对应 Mathmap 体系 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
        f"| {_table_safe(title)} | {len(leaf_rows)} | {typed_leaf_count} | {band_leaf_count} | {len(unique_type_list)} | {len(questions)} | {prov_counts.get('source', 0)} | {prov_counts.get('llm-inferred', 0)} | {system_name or '—'} |",
        "",
        f"## 表 2：叶子组织层目录清单（共 {len(leaf_rows)} 个叶子组织页）",
        "",
        "| # | 章 / 节 / 栏目 | 类型 | 叶子组织页（点击直达） | 题数 | 包含的 `所属题型`（去重） | 对应 Mathmap 原子知识点（入库后回填） |" if summary_mode else
        "| # | 章 / 节 / 栏目 | 类型 | 叶子组织页（点击直达） | 题数 | 包含的 `所属题型`（去重） | 对应 Mathmap 知识串联（参考候选） |",
        "| :---: | :--- | :---: | :--- | :---: | :--- | :--- |",
    ]

    for idx, row in enumerate(leaf_rows, 1):
        qt_str = "、".join(_table_safe(x) for x in row["question_types"])
        unit_str = _format_wikilinks(row["unit_candidates"], "vault_path", "title")
        lines.append(
            f"| {idx} | {_table_safe(row['breadcrumb'])} | {row['leaf_kind']} | "
            f"[[{row['vault_rel']}\\|{_table_safe(row['title'])}]] | {row['question_count']} | {qt_str} | {unit_str} |"
        )

    lines.extend(
        [
            "",
            (f"## 表 3：全量 `所属题型` 归并索引表（共 {len(unique_type_list)} 个题型 · 对齐 Mathmap 原子知识点）" if summary_mode else
             f"## 表 3：全量 `所属题型` 归并索引表（共 {len(unique_type_list)} 个题型 · 对齐 Mathmap 知识点）"),
            "",
            ("| # | 所属题型 | 判定来源 | 所属章节 | 题数 | 所属叶子组织页 | 对应 Mathmap 原子知识点（入库后回填） | 对应 Mathmap 知识点（参考） | 题目入口 |" if summary_mode else
             "| # | 所属题型 | 判定来源 | 所属章节 | 题数 | 所属叶子组织页 | 对应 Mathmap 知识串联（参考） | 对应 Mathmap 知识点（参考） | 题目入口 |"),
            "| :---: | :--- | :---: | :--- | :---: | :--- | :--- | :--- | :--- |",
        ]
    )

    for idx, item in enumerate(unique_type_list, 1):
        provs = item["provs"]
        prov_label = "原书题型" if provs == {"source"} else ("大模型判定" if provs == {"llm-inferred"} else "原书+大模型")
        sec_str = _table_safe("；".join(item["sections"]))
        leaf_str = _format_wikilinks(item["leaf_links"], "vault_path", "label")
        unit_str = _format_wikilinks(item["unit_candidates"], "vault_path", "title")
        kp_str = _format_wikilinks(item["kpoint_candidates"], "vault_path", "label")
        q_links = item["q_links"]
        if len(q_links) <= 4:
            q_str = _format_wikilinks(q_links, "vault_path", "label")
        else:
            q_str = _format_wikilinks(q_links[:3], "vault_path", "label") + f" 等共 {len(q_links)} 题"
        lines.append(
            f"| {idx} | **{_table_safe(item['question_type'])}** | {prov_label} | {sec_str} | "
            f"{len(q_links)} | {leaf_str} | {unit_str} | {kp_str} | {q_str} |"
        )

    lines.append("")
    return summary_data, "\n".join(lines)


def write_question_type_inventory(
    profile_path: Path,
    hierarchy_path: Path,
    content_path: Path,
    out_path: Path | None = None,
) -> tuple[dict[str, Any], Path]:
    profile = load_json(profile_path)
    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    target = out_path or (graph_root / "题型清单.md")
    summary_data, md_text = build_question_type_inventory(profile_path, hierarchy_path, content_path)
    write_text_atomic(target, md_text, overwrite=True)
    return summary_data, target



def build_handoff_report(
    profile_path: Path,
    hierarchy_path: Path,
    content_path: Path,
    answers_path: Path,
    audit_path: Path,
) -> tuple[dict[str, Any], str]:
    profile = load_json(profile_path)
    hierarchy = load_json(hierarchy_path)
    content = load_json(content_path)
    qtm_cand = content_path.parent / "question-type-manifest.json"
    qtm_by_id: dict[str, dict[str, Any]] = {}
    if content_path.name == "content-application-report.json" and qtm_cand.is_file():
        qtm_by_id = {str(q.get("id")): q for q in load_json(qtm_cand).get("questions", []) if q.get("id")}
    answers = load_json(answers_path) if answers_path.is_file() else {}
    audit = load_json(audit_path)

    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    canvas_files = sorted(
        p.relative_to(graph_root).as_posix()
        for p in graph_root.rglob("*.canvas")
        if p.is_file()
    ) if graph_root.is_dir() else []

    questions = content.get("questions", [])
    kind_counts = Counter(
        (qtm_by_id.get(str(q.get("question_id") or q.get("id")), {}).get("question_kind") or q.get("question_kind") or "exercise")
        for q in questions
    )
    answer_status_counts = Counter(q.get("answer_status", "unknown") for q in questions)

    entries = hierarchy.get("entries", [])
    leaves = [
        {
            "key": e.get("key"),
            "title": e.get("title"),
            "level": e.get("level"),
            "parent_key": e.get("parent_key"),
            "output": e.get("output"),
            "structural_only": bool(e.get("structural_only", False)),
        }
        for e in entries
    ]

    question_items = []
    for q in questions:
        q_path = q.get("question_note") or q.get("path")
        a_path = q.get("answer_note")
        question_items.append(
            {
                "question_id": q.get("question_id"),
                "question_kind": q.get("question_kind", "exercise"),
                "context": q.get("context"),
                "number": q.get("number"),
                "source_note_key": q.get("source_note_key"),
                "question_note": q_path,
                "answer_note": a_path,
                "answer_status": q.get("answer_status"),
                "important": q.get("question_kind") == "worked-example",
            }
        )

    inventory: dict[str, str] = {}
    if graph_root.is_dir():
        for f in sorted(graph_root.rglob("*")):
            if f.is_file() and not any(part.startswith(".") for part in f.relative_to(graph_root).parts):
                inventory[f.relative_to(graph_root).as_posix()] = sha256_file(f)

    import json

    inv_sha = sha256_text(json.dumps(inventory, ensure_ascii=False, sort_keys=True, separators=(",", ":")))

    knowledge_manifest_path = Path(profile["paths"]["staging_root"]).resolve() / "knowledge-manifest.json"
    knowledge_summary = None
    if knowledge_manifest_path.is_file():
        km = load_json(knowledge_manifest_path)
        knowledge_summary = {
            "manifest_path": str(knowledge_manifest_path),
            "knowledge_root": km.get("knowledge_root"),
            "canvas_generated": False,
            "counts": km.get("counts", {}),
            "example_bindings_count": len(km.get("example_bindings", [])),
        }

    auxiliary_manifest_path = Path(profile["paths"]["staging_root"]).resolve() / "auxiliary-manifest.json"
    auxiliary_summary = None
    if auxiliary_manifest_path.is_file():
        am = load_json(auxiliary_manifest_path)
        auxiliary_summary = {
            "manifest_path": str(auxiliary_manifest_path),
            "total_atoms": am.get("total_atoms", len(am.get("atoms", []))),
            "counts_by_category": am.get("counts_by_category", {}),
        }

    printed_page_audit = audit.get("printed_page_audit") or {}

    payload: dict[str, Any] = {
        "schema_version": HANDOFF_SCHEMA_VERSION,
        "source_format": "exercise-tree",
        "canvas_included": bool(canvas_files),
        "canvas_policy": "disabled-delegated-to-mathmap-curator-agent",
        "title": profile.get("title"),
        "graph_root": str(graph_root),
        "staging_root": str(Path(profile["paths"]["staging_root"]).resolve()),
        "profile_sha256": sha256_file(profile_path),
        "inventory_sha256": inv_sha,
        "summary": {
            "hierarchy_entries": len(leaves),
            "question_count": len(questions),
            "question_kinds": dict(kind_counts),
            "answer_statuses": dict(answer_status_counts),
            "matched_answers": len(answers.get("matches", [])) if isinstance(answers, dict) else 0,
            "canvas_files_found": len(canvas_files),
            "file_count": len(inventory),
            "knowledge_atoms_summary": knowledge_summary,
            "auxiliary_atoms_summary": auxiliary_summary,
            "missing_printed_pages_count": len(printed_page_audit.get("missing_printed_pages", [])),
        },
        "hierarchy": leaves,
        "questions": question_items,
        "printed_page_audit": printed_page_audit,
        "quality_audit": {
            "status": audit.get("status"),
            "error_count": len(audit.get("errors", [])),
            "warning_count": len(audit.get("warnings", [])),
        },
        "linker_handoff_instructions": {
            "mode": "exercise-tree",
            "canvas_owner": "mathmap-curator-agent",
            "note": (
                "Exercise-tree sources map into Mathmap/题型/按题型分类/ and Mathmap/习题/ (with bound A<qnum>-01 solutions). "
                "Do not create 知识串联/ entries or Canvas files for exercise-tree sources."
            ),
        },
    }
    if knowledge_summary is not None:
        payload["knowledge_summary"] = knowledge_summary
    if auxiliary_summary is not None:
        payload["auxiliary_summary"] = auxiliary_summary

    md_lines = [
        f"# 教辅题型图谱交接报告 · {profile.get('title', '未命名')}",
        "",
        f"- **source_format**: `exercise-tree`",
        f"- **graph_root**: `{graph_root}`",
        f"- **终审状态**: `{audit.get('status')}`（errors={len(audit.get('errors', []))}, warnings={len(audit.get('warnings', []))}）",
        f"- **Canvas 状态**: `canvas_included: {str(bool(canvas_files)).lower()}`（统一收口至 `mathmap-curator-agent`，习题树禁建 Canvas）",
        f"- **库存校验和 (`inventory_sha256`)**: `{inv_sha}`",
        "",
        "## 统计摘要",
        "",
        f"- 层级节点数：{len(leaves)}",
        f"- 原子题目数：{len(questions)}",
        f"- 题型分布：`{dict(kind_counts)}`",
        f"- 答案状态分布：`{dict(answer_status_counts)}`",
        f"- 图谱文件总数：{len(inventory)}",
    ]
    if auxiliary_summary:
        md_lines.append(f"- 辅助原子拆分数：{auxiliary_summary['total_atoms']}（`{auxiliary_summary['counts_by_category']}`）")
    missing_pages = printed_page_audit.get("missing_printed_pages", [])
    if missing_pages:
        md_lines.append(f"- ⚠️ **源 PDF 缺页检测**：发现缺失印刷页 `{len(missing_pages)}` 页（前 20 项：`{missing_pages[:20]}`）")
    return payload, "\n".join(md_lines) + "\n"


def write_handoff_report(
    profile_path: Path,
    hierarchy_path: Path,
    content_path: Path,
    answers_path: Path,
    audit_path: Path,
    json_out: Path,
    md_out: Path,
) -> dict[str, Any]:
    cov_cand = hierarchy_path.parent / "hierarchy-coverage-manifest.json"
    inv_hierarchy = cov_cand if cov_cand.is_file() else hierarchy_path
    _, inv_path = write_question_type_inventory(profile_path, inv_hierarchy, content_path)
    payload, md_text = build_handoff_report(
        profile_path, hierarchy_path, content_path, answers_path, audit_path
    )
    payload["question_type_inventory"] = str(inv_path)
    write_json_atomic(json_out, payload, overwrite=True)
    write_text_atomic(md_out, md_text, overwrite=True)
    return payload
