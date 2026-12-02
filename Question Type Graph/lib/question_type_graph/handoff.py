"""Standardized handoff report generator for mathmap-linker-agent and mathmap-pipeline-orchestrator."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .common import load_json, sha256_file, sha256_text, write_json_atomic, write_text_atomic

HANDOFF_SCHEMA_VERSION = "qtg-handoff-report/v1"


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
    answers = load_json(answers_path) if answers_path.is_file() else {}
    audit = load_json(audit_path)

    graph_root = Path(profile["paths"]["graph_root"]).resolve()
    canvas_files = sorted(
        p.relative_to(graph_root).as_posix()
        for p in graph_root.rglob("*.canvas")
        if p.is_file()
    ) if graph_root.is_dir() else []

    questions = content.get("questions", [])
    kind_counts = Counter(q.get("question_kind", "exercise") for q in questions)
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
        },
        "hierarchy": leaves,
        "questions": question_items,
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
    payload, md_text = build_handoff_report(
        profile_path, hierarchy_path, content_path, answers_path, audit_path
    )
    write_json_atomic(json_out, payload, overwrite=True)
    write_text_atomic(md_out, md_text, overwrite=True)
    return payload
