"""Reviewed exercise-tree adapter; generated structure never changes source bytes."""
from __future__ import annotations

import json
import re

from mathmap_registry import sha256_bytes


def source_graph(inputs, review):
    if review.get("source_format", "book-graph") == "book-graph":
        return json.loads(inputs["book-graph.json"].decode("utf-8-sig"))
    if review.get("source_format") != "exercise-tree":
        raise ValueError("未知来源格式")
    structure = review.get("source_structure", {})
    if structure.get("status") != "passed" or not structure.get("reason"):
        raise ValueError("习题树目录必须经过来源顺序审核")
    graph = structure.get("graph", {})
    nodes = graph.get("nodes", [])
    by_key = {n["key"]: n for n in nodes}
    if not nodes or len(by_key) != len(nodes):
        raise ValueError("习题树节点身份缺失或重复")
    roots = [n for n in nodes if n["layer"] == "organizer" and n.get("parent_key") is None]
    if len(roots) != 1:
        raise ValueError("习题树必须有唯一来源根节点")
    atomic_files = [n["filename"] for n in nodes if n["layer"] == "atom"]
    if len(atomic_files) != len(set(atomic_files)) or set(atomic_files) != {p for p in inputs if p.endswith(".md")}:
        raise ValueError("习题树必须恰好覆盖每份真实 Markdown")
    parents = {}
    for n in nodes:
        if n["layer"] not in {"atom", "organizer"} or n["filename"] not in inputs:
            raise ValueError("习题树节点缺少真实来源文件")
        if n["layer"] == "organizer":
            evidence = n.get("order_evidence", {})
            if (not evidence.get("reason") or evidence.get("file") not in inputs
                    or evidence.get("sha256") != sha256_bytes(inputs[evidence["file"]])):
                raise ValueError("习题树组织顺序缺少当前来源证据")
            children = n.get("children", [])
            if len(children) != len(set(children)):
                raise ValueError("习题树子项重复")
            for child in children:
                if child not in by_key or by_key[child].get("parent_key") != n["key"] or child in parents:
                    raise ValueError("习题树上下级不一致")
                parents[child] = n["key"]
    if set(parents) != set(by_key) - {roots[0]["key"]}:
        raise ValueError("习题树存在不可达节点")
    reached = set()
    def visit(key):
        if key in reached:
            raise ValueError("习题树包含循环或重复引用")
        reached.add(key)
        for child in by_key[key].get("children", []):
            visit(child)
    visit(roots[0]["key"])
    if reached != set(by_key):
        raise ValueError("习题树存在不可达节点")
    return graph


def archived_graph(record, original):
    """One source-of-truth loader used by import, book navigation and Canvas."""
    return source_graph(original, record["review"])


def navigation_only(text):
    """Only reviewed formatting/navigation may have no standalone output atom."""
    if re.search(r"(?m)^#{1,6}\s*(?:解析|答案|证明|解法)(?=[\s:：\[(])", text):
        return False  # E.g. "## 解析 显然选D" is substantive source text.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"!\[\[[^\]\n]+\]\]", "", text)
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"<table[\s\S]*?</table>", "", text, flags=re.I)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(?m)^\s*(?:错题本|视频讲解|视频微课|拍照批改|扫码批改|扫码查答案|答案\s*[Pp]?\s*\d+|√\s*答案\s*[Pp]?\s*\d+|[\d\sP-]*)\s*$", "", text)
    text = re.sub(r"(?m)^#{1,6}[^\n]*(?:\n|$)", "", text)
    return not text.strip()
