"""Materialize numbered workbook summaries in the existing, source-ordered hierarchy."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from .common import ConfigurationError, obsidian_embed, write_json_atomic, write_text_atomic


def enabled(profile, adapter):
    mode = adapter.get("knowledge", {}).get("presentation")
    return mode == "numbered-summary" or (mode is None and "教材帮" in str(profile.get("title", "")))


def bind_units(config, hierarchy, content, staging, lines):
    """Rebind clean numbered ranges; reviewed overrides handle split columns and OCR damage."""
    overrides = config.get("summary_units", [])
    if not isinstance(overrides, list):
        raise ConfigurationError("knowledge.summary_units 应为本册的知识点绑定数组")
    by_key = {unit["entry"]: unit for unit in overrides}
    entries = {e["key"]: e for e in hierarchy["entries"]}
    if len(by_key) != len(overrides) or not by_key.keys() <= entries.keys():
        raise ConfigurationError("知识点来源绑定重复或指向不存在的目录项")
    coverage_path = staging / "hierarchy-coverage-manifest.json"
    coverage = json.loads(coverage_path.read_text())["notes"] if coverage_path.is_file() else []
    line_maps = {c["key"]: c.get("source_line_map", []) for c in coverage}
    prov_path = staging / "source-provenance-index.json"
    sources = json.loads(prov_path.read_text())["sources"] if prov_path.is_file() else []
    role = hierarchy.get("source_role", "combined")
    page_map = next((s.get("line_map", {}) for s in sources if s.get("role") == role), {})
    units = []
    for key, entry in entries.items():
        if key in by_key:
            units.append(by_key[key])
            continue
        match = re.match(r"^知识点\s*(\d+)\s*[：:、.．]?\s*(.+)$", entry["title"])
        if not match:
            if entry.get("role") == "knowledge-item":
                raise ConfigurationError(f"{key} 需从原图补充编号")
            continue
        first, last = entry["start_line"], entry["end_line"]
        text = "\n".join(lines[first-1:last])
        printed = re.findall(r"(?:^|<td[^>]*>|\s)例\s*(\d+[-－–—]\d+)(?!\d)", text, re.M)
        expected = [re.sub(r"[-－–—]", "-", n) for n in printed]
        questions = [q for q in content.get("questions", []) if q["source_note_key"] == key]
        if expected != [str(q["number"]) for q in questions]:
            raise ConfigurationError(f"{key} 原文例号与独立题目不符，需核对本条绑定")
        # The first line carries the unit heading. All other source lines must be consumed.
        cursor = first + 1
        blocks = []
        line_map = line_maps.get(key, [])
        for q in questions:
            start, local_end = q.get("source_markdown_line"), q.get("source_end_line")
            end = line_map[local_end-1] if local_end and 1 <= local_end <= len(line_map) else None
            if not start or not end or not cursor <= start <= end <= last:
                raise ConfigurationError(f"{key} 题解跨栏边界不唯一，请在本册覆盖该条 blocks")
            if start > cursor:
                blocks.append({"lines": [cursor, start-1]})
            blocks.append({"example": str(q["number"])})
            cursor = end + 1
        if cursor <= last:
            blocks.append({"lines": [cursor, last]})
        pages = sorted({hit["source_page"] for i in range(first, last+1)
                        for hit in page_map.get(str(i), []) if hit.get("source_page") is not None})
        offset = config.get("printed_page_offset")
        if not pages or type(offset) is not int or not entry.get("parent"):
            raise ConfigurationError(f"{key} 需核对本册印刷页映射及节归属，或提供 summary_units 覆盖")
        units.append({"entry": key, "section": entries[entry["parent"]]["title"], "title": match[2],
                      "number": int(match[1]), "pdf_pages": pages,
                      "printed_pages": [str(p + offset).zfill(3) for p in pages],
                      "examples": expected, "blocks": blocks})
    return units


def render(profile, adapter):
    staging = Path(profile["paths"]["staging_root"])
    graph = Path(profile["paths"]["graph_root"]).resolve()
    vault = Path(profile["paths"]["vault_root"]).resolve()
    hierarchy = json.loads((staging / "hierarchy-manifest.json").read_text())
    entries = {e["key"]: e for e in hierarchy["entries"]}
    content = json.loads((staging / "question-type-manifest.json").read_text())
    questions = content.get("questions", [])
    config = adapter.get("knowledge", {})
    lines = Path(hierarchy["source_markdown"]).read_text(encoding="utf-8-sig").splitlines()
    units = bind_units(config, hierarchy, content, staging, lines)
    if not units:
        raise ConfigurationError("请按原图在 hierarchy 定位知识点，或提供本册 knowledge.summary_units 绑定")
    if (graph / "knowledge_atoms/知识串联").exists():
        raise ConfigurationError("此输出含旧版知识串联，请在新的待审目录试切")
    unit_keys = {unit["entry"] for unit in units}
    missing = {e["key"] for e in entries.values()
               if e.get("role") == "knowledge-item" or re.match(r"^知识点\s*\d+", e["title"])} - unit_keys
    if missing:
        raise ConfigurationError(f"原书知识点缺少正文绑定: {sorted(missing)}")
    seen = set()
    pending = {}
    records = []
    bindings = []
    for unit in units:
        entry = entries[unit["entry"]]
        number = unit["number"]
        key = (unit["section"], number)
        path = (graph / entry["output"]).resolve()
        if type(number) is not int or number <= 0 or key in seen or path in pending or not path.is_relative_to(graph):
            raise ConfigurationError(f"知识点身份、编号或输出冲突: {key}")
        if not unit.get("pdf_pages") or not unit.get("printed_pages"):
            raise ConfigurationError(f"缺少知识点原图页码: {key}")
        parent = entries.get(entry.get("parent"))
        if parent and path.parent != (graph / parent["output"]).resolve().parent:
            raise ConfigurationError(f"{key} 必须直接位于节目录中")
        if any(n.get("source_note_key") == entry["key"] for n in content.get("functional_nodes", [])):
            raise ConfigurationError(f"{key} 内部标签误建为文件，请调整本册栏目作用域")
        if any(e.get("parent") == entry["key"] for e in entries.values()):
            raise ConfigurationError(f"{key} 不应含子知识点目录")
        seen.add(key)
        title = unit.get("title") or entry["title"]
        book = profile["title"]
        kid = "LK" + hashlib.sha256(json.dumps([book, *key], ensure_ascii=False).encode()).hexdigest()[:16]
        owned = [q for q in questions if q["source_note_key"] == entry["key"]]
        expected = list(map(str, unit["examples"]))
        if len(expected) != len(set(expected)) or expected != [str(q["number"]) for q in owned]:
            raise ConfigurationError(f"{key} 原图例号 {expected} 与归属此知识点的题目不符")
        props = {"local_id": kid, "kind": "knowledge", "source_kind": "summary",
                 "知识属性": "总结", "来源类型": "同步教辅", "来源": book, "knowledge_index": number,
                 "title": title, "section": unit["section"], "PDF页": unit["pdf_pages"],
                 "印刷页": unit["printed_pages"], "关联例题": [Path(q["output"]).stem for q in owned]}
        # Spans may cross columns/pages. Their reviewed order preserves marginalia without
        # writing duplicate child atoms. Image paths originate in the book's frozen corpus.
        from .knowledge import _rebase_image_paths
        blocks = []
        embedded = []
        for block in unit["blocks"]:
            if "example" in block:
                n = str(block["example"])
                if n not in expected:
                    raise ConfigurationError(f"未知例号 {n} in {key}")
                question = owned[expected.index(n)]
                blocks.append(obsidian_embed(Path(question["output"]), vault))
                embedded.append(n)
                bindings.append({"question_id": question["id"], "knowledge_local_id": kid,
                                 "question_number": n, "knowledge_path": entry["output"]})
            else:
                first, last = block["lines"]
                if not 1 <= first <= last <= len(lines):
                    raise ConfigurationError(f"无效来源行范围: {first}–{last}")
                text = "\n".join(lines[first - 1:last])
                blocks.append(_rebase_image_paths(text, path, graph))
        if embedded != expected or not any("lines" in b for b in unit["blocks"]):
            raise ConfigurationError(f"请复核正文及例号顺序: {key}")
        metadata = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in props.items())
        pending[path] = f"---\n{metadata}\n---\n\n# 知识点 {number} {title}\n\n" + "\n\n".join(blocks) + "\n"
        records.append({"local_id": kid, "section_key": entry["key"], "section": unit["section"],
                        "title": title, "path": entry["output"], "knowledge_index": number,
                        "source_kind": "summary", "bound_question_ids": [q["id"] for q in owned]})
    for path, text in pending.items():
        write_text_atomic(path, text, overwrite=True)
    manifest = {"schema_version": "qtg-knowledge-manifest/v1", "status": "completed",
                "presentation": "numbered-summary", "book_title": profile["title"],
                "knowledge_root": str(graph), "canvas_generated": False,
                "counts": {"knowledge": len(records), "lesson_chain": 0}, "knowledge_units": records,
                "example_bindings": bindings}
    write_json_atomic(staging / "knowledge-manifest.json", manifest, overwrite=True)
    return manifest
