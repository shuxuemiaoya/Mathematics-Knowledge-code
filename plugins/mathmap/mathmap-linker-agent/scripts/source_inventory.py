#!/usr/bin/env python3
"""Freeze a complete source inventory for reviewed, multi-source integration."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from mathmap_registry import sha256_bytes, sha256_text


KINDS = {"knowledge", "problem_type", "organizer", "question", "answer", "material"}
RELATIONS = {
    "contains", "prerequisite", "develops", "derives", "motivates", "introduces",
    "explains", "illustrates", "applies", "practices", "assumes", "has_type",
    "has_answer", "broader", "part_of", "contrasts", "analogous", "synthesizes",
    "triggered_by",
}


def local_path(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError(f"路径必须位于指定目录内: {relative}")
    return path


def inventory_files(root: Path) -> dict[str, str]:
    """Include every visible file; nothing disappears through name classification."""
    return {
        p.relative_to(root).as_posix(): sha256_bytes(p.read_bytes())
        for p in sorted(root.rglob("*"))
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts)
        and local_path(root, p.relative_to(root).as_posix())
    }


def inventory_digest(files: dict[str, str]) -> str:
    return sha256_text(json.dumps(files, sort_keys=True, ensure_ascii=False))


def _classify(relative: str) -> str:
    p = Path(relative)
    parts = set(p.parts[:-1])
    if parts & {"answers", "答案", "解析"}:
        return "answer"
    if parts & {"questions", "习题", "例题", "练习"}:
        return "question"
    if parts & {"组织", "组织层"}:
        return "organizer"
    if parts & {"知识点", "概念", "公式", "公式结论"}:
        return "knowledge"
    if parts & {"题型", "题型整理"} or re.match(r"^(题型|考点|易错点|微专题)", p.stem):
        return "problem_type"
    return "unclassified"


def prepare_source(root: Path, source_id: str, label: str) -> dict[str, Any]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"来源目录不存在: {root}")
    files = inventory_files(root)
    source: dict[str, Any] = {
        "id": source_id, "label": label, "root": str(root),
        "review": {"status": "pending", "input_sha256": inventory_digest(files)},
        "files": files, "nodes": [], "relations": [], "exclusions": {},
    }
    graph_path = root / "book-graph.json"
    by_file: dict[str, dict[str, Any]] = {}
    if graph_path.is_file():
        graph = json.loads(graph_path.read_text(encoding="utf-8-sig"))
        source["upstream_review"] = graph.get("review", {})
        for item in graph.get("nodes", []):
            relative = item["filename"]
            kind = "organizer" if item.get("layer") == "organizer" else (
                "question" if item.get("category") in {"exercise", "worked-example"} else "material"
            )
            node = {"key": item["key"], "title": item["title"], "kind": kind,
                    "file": relative, "metadata": item}
            by_file[relative] = node
            source["nodes"].append(node)
        for item in graph.get("derived_indexes", []):
            relative = item["filename"]
            if relative not in by_file:
                node = {"key": "index:" + relative, "title": item["title"],
                        "kind": "organizer", "file": relative, "metadata": item}
                by_file[relative] = node
                source["nodes"].append(node)
        for item in graph.get("concepts", []):
            source["nodes"].append({
                "key": item["key"], "title": item["preferred_label"], "kind": "knowledge",
                "canonical_id": source_id + ":" + item["key"],
                "definition": item.get("definition", ""), "metadata": item,
            })
        owners: dict[str, list[str]] = defaultdict(list)
        for node in source["nodes"]:
            for child in node.get("metadata", {}).get("children", []):
                owners[child].append(node["key"])
                source["relations"].append({"from": node["key"], "to": child,
                    "type": "contains", "evidence": {"file": node["file"]}})
        for item in graph.get("atom_concept_links", []):
            source["relations"].append({"from": item["atom_key"], "to": item["concept_key"],
                "type": item["role"], "evidence": item})
            # The concept participates in every organization owning its source
            # teaching unit, while the original ordered atom child stays intact.
            if item["role"] in {"introduces", "explains", "derives"}:
                for parent in owners[item["atom_key"]]:
                    source["relations"].append({"from": parent, "to": item["concept_key"],
                        "type": "contains", "evidence": {"organizer": parent,
                            "child": item["atom_key"], "atom_concept_link": item}})
        for field in ("concept_relations", "relations"):
            for item in graph.get(field, []):
                source["relations"].append({"from": item["from_key"], "to": item["to_key"],
                    "type": item["type"], "evidence": item})
    for relative in files:
        if relative in by_file:
            continue
        if relative.lower().endswith(".md"):
            kind = _classify(relative)
            node = {"key": relative, "title": Path(relative).stem, "kind": kind, "file": relative}
            if kind in {"knowledge", "problem_type"}:
                node["canonical_id"] = source_id + ":" + relative
            source["nodes"].append(node)
        elif Path(relative).suffix.lower() in {".json", ".canvas"}:
            source["exclusions"][relative] = "上游清单、审计报告或视图；语义结构由节点和关系清单保留"
    return {"version": 1, "output_dir": "mathmap", "sources": [source]}
