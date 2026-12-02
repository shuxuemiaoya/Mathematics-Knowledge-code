"""Review native atom reuse without choosing replacement text boundaries."""
from __future__ import annotations

import re
from collections import defaultdict

from mathmap_registry import sha256_text
from integrate_sources import WIKI_RE


POLICY = "preserve-source-atoms/v1"


def model_reviewed(decision):
    """A declared model review is required; hashes alone do not judge a cut."""
    return (decision.get("review_method") == "llm"
            and isinstance(decision.get("reason"), str)
            and len(decision["reason"].strip()) >= 8)


def normalized_excerpt(text):
    def label(match):
        target, separator, alias = match[2].partition("|")
        return alias if separator else target
    return re.sub(r"\s+", "", WIKI_RE.sub(label, text))


def review_source_atoms(nodes, review, texts, inventory, *, require_model_review=True):
    atoms = {n["filename"]: n for n in nodes.values() if n.get("layer") == "atom"}
    changes, issues, errors = [], [], []
    groups = defaultdict(set)
    for filename, node in atoms.items():
        decision = review.get("nodes", {}).get(filename, {})
        parts = decision.get("pieces", [])
        for part in parts:
            groups[part["group"]].add(filename)
        derived = node.get("coverage_role") == "derived" or node.get("category") in {"concept", "formula"}
        if "alias_to" in decision and not derived:
            changes.append({"kind": "primary-atom-aliased", "files": [filename], "group": decision["alias_to"]})
        if len({p["group"] for p in parts}) > 1:
            # A single existing example may project its one stem and supplied
            # solutions into the warehouse's Q/A representation.
            questions = {p["group"] for p in parts if p["kind"] == "question"}
            qa_projection = (
                node.get("category") in {"worked-example", "exercise"}
                and len(questions) == 1
                and all(p["kind"] == "question" or (p["kind"] == "answer" and p.get("question") in questions) for p in parts)
            )
            if not qa_projection:
                changes.append({"kind": "source-atom-split", "files": [filename], "groups": sorted({p["group"] for p in parts})})
    for group, files in sorted(groups.items()):
        if len(files) > 1:
            changes.append({"kind": "source-atoms-merged", "files": sorted(files), "group": group})
    for filename in atoms:
        decision = review.get("nodes", {}).get(filename, {})
        if "alias_to" not in decision:
            continue
        group = decision["alias_to"]
        target_text = "\n".join(
            texts[name][part["start"]:part["end"]]
            for name in sorted(groups[group]) for part in review["nodes"][name]["pieces"] if part["group"] == group
        )
        if normalized_excerpt(texts[filename]) not in normalized_excerpt(target_text):
            changes.append({"kind": "alias-adds-source-content", "files": sorted(groups[group] | {filename}), "group": group})
    for part in review.get("derived_knowledge", []):
        if part["kind"] not in {"question", "answer"}:
            files = sorted(groups.get(part["group"], set()) | {part["file"]})
            changes.append({"kind": "source-content-projected", "files": files, "group": part["group"]})

    approvals = review.get("boundary_changes", {})
    if not isinstance(approvals, dict):
        raise ValueError("boundary_changes 必须按来源原子文件记录")
    reviewed = set()
    for filename, approval in approvals.items():
        if (filename not in atoms or not isinstance(approval, dict) or approval.get("sha256") != inventory[filename]
                or not approval.get("reason") or not isinstance(approval.get("evidence"), list) or not approval["evidence"]):
            raise ValueError(f"切分变更缺少当前来源绑定或依据: {filename}")
        for evidence in approval["evidence"]:
            if not isinstance(evidence, dict):
                raise ValueError(f"切分变更原文证据无效: {filename}")
            start, end = evidence.get("start"), evidence.get("end")
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(texts[filename])
                    or evidence.get("sha256") != sha256_text(texts[filename][start:end])):
                raise ValueError(f"切分变更原文证据已变化: {filename}")
        if not require_model_review or model_reviewed(approval):
            reviewed.add(filename)
    for change in changes:
        change["reviewed"] = set(change["files"]).issubset(reviewed)
        if not change["reviewed"]:
            errors.append({**change, "kind": "source_atom_boundary_change", "change": change["kind"]})

    for issue in review.get("source_atom_issues", []):
        filename = issue.get("file")
        if filename not in atoms or issue.get("sha256") != inventory[filename] or not issue.get("reason"):
            raise ValueError(f"来源原子问题缺少当前文件绑定或说明: {filename}")
        issues.append({**issue, "kind": "upstream_atom_review", "origin": "reviewer"})
    for filename, node in atoms.items():
        text = texts[filename]
        signal = None
        if node.get("category") == "knowledge":
            framing = re.search(r"首先(?:考虑|研究)|下面.{0,12}研究|本节.{0,12}(?:学习|研究)|we (?:will|first)\b", text, re.I)
            teaching = re.search(r"称为|叫做|定义|定理|法则|性质|等于|=|\b(?:definition|theorem|means)\b|is defined", text, re.I)
            if framing and not teaching:
                signal = "knowledge-may-be-introduction"
        elif node.get("category") == "scenario":
            if re.search(r"两边平方|由上述过程可知|先看问题.{0,8}[）)].{0,60}方程|we (?:obtain|conclude)\b", text, re.I):
                signal = "question-may-contain-exposition"
        if signal:
            issues.append({"kind": "upstream_atom_review", "origin": "recall-signal", "issue": signal,
                           "file": filename, "sha256": inventory[filename], "node_key": node["key"],
                           "source_range": node.get("source_range"), "excerpt": text[:180],
                           "recommendation": "对照相邻来源原子复核分类和边界，在上游记录修复建议。"})
    result = {"policy": POLICY, "changes": changes, "issues": issues, "errors": errors}
    if require_model_review:
        result["model_review_required"] = True
    return result
