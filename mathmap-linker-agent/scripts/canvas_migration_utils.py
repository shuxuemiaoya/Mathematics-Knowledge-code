#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared low-level Canvas serialization, hashing, and structural validation helpers for mathmap-linker-agent.

Note: Single-source L1-L4 Canvas creation belongs exclusively to `book-llmwiki-chunks-agent`.
`mathmap-linker-agent` only migrates single-source Canvases into `Mathmap/canvas/` and fuses
all `Mathmap/知识串联/` knowledge points into `Mathmap/canvas/miaomathmap.canvas`.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from urllib.parse import quote

from source_inventory import local_path

STATE = ".mathmap-linker/canvas-registry.json"
SOURCE_STATE = ".mathmap-linker/source-canvas-registry.json"
FUSION_SPEC_REL = ".mathmap-linker/miaomathmap-fusion-spec.json"
GLOBAL_MASTER_CANVAS_REL = "canvas/miaomathmap.canvas"
CANVAS_INDEX_REL = "canvas/索引.md"


def encoded(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def identifier(*values: str) -> str:
    return digest("\0".join(values).encode("utf-8"))[:16]


def component(value: str) -> str:
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", value).strip(". ") or "知识图谱"
    while len(value.encode("utf-8")) > 110:
        value = value[:-1]
    return value


def link(owner: str | Path, target: str | Path, label: str) -> str:
    label = str(label).replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
    return "[" + label + "](" + quote(os.path.relpath(target, Path(owner).parent), safe="/.-_") + ")"


def validate_canvas(data: dict, vault: Path, available=()) -> None:
    """Validate Canvas JSON structure, node geometry, edge endpoints, and local file references."""
    nodes, edges = data.get("nodes"), data.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise ValueError("Canvas 必须有 nodes 和 edges 列表")
    ids = [n.get("id") for n in nodes]
    if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("Canvas 节点身份无效或重复")
    edge_ids = [e.get("id") for e in edges]
    if any(not isinstance(i, str) or not i for i in edge_ids) or len(edge_ids) != len(set(edge_ids)):
        raise ValueError("Canvas 连线身份无效或重复")
    id_set = set(ids)
    for n in nodes:
        if (
            any(
                not isinstance(n.get(k), (int, float))
                or isinstance(n[k], bool)
                or not math.isfinite(n[k])
                for k in ("x", "y", "width", "height")
            )
            or n["width"] <= 0
            or n["height"] <= 0
        ):
            raise ValueError("Canvas 节点坐标或尺寸无效")
        if n.get("type") not in {"file", "text", "group", "link"}:
            raise ValueError("Canvas 节点类型无效")
        if n.get("type") == "file" or n.get("mathmap_file"):
            reference = n.get("mathmap_file") or n.get("file", "")
            target = local_path(vault, reference)
            if not target.is_file() and reference not in available:
                raise ValueError("Canvas 文件目标不存在: " + reference)
    for e in edges:
        if e.get("fromNode") not in id_set or e.get("toNode") not in id_set:
            raise ValueError("Canvas 连线端点不存在")
        if any(e.get(k, "right") not in {"left", "right", "top", "bottom"} for k in ("fromSide", "toSide")):
            raise ValueError("Canvas 连线端口无效")
