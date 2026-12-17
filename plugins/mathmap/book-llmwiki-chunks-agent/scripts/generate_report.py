#!/usr/bin/env python3
"""Generate chunking-report.json and chunking-report.md for mathmap-linker-agent and orchestrator."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from init_chunks import artifact_subject, subject_profile
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    CONTRACT_VERSION,
    NAMING_POLICY,
    REPORT_SCHEMA_VERSION,
    atomic_write_json,
    atomic_write_text,
    load_json,
    seal_artifact,
    sha256_bytes,
    sha256_file,
    sha256_text,
)

REPORT_FILES = {"chunking-report.json", "chunking-report.md"}


def build_inventory(chunk_out: Path) -> dict[str, str]:
    inv: dict[str, str] = {}
    for path in sorted(chunk_out.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(chunk_out).as_posix()
        if rel in REPORT_FILES or any(part.startswith(".") for part in path.relative_to(chunk_out).parts):
            continue
        inv[rel] = sha256_file(path)
    return inv


def inventory_digest(inventory: dict[str, str]) -> str:
    payload = json.dumps(inventory, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(payload)


def generate_chunking_report(
    chunk_out: Path,
    staging_root: Path,
    quality_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    chunk_out = chunk_out.expanduser().resolve()
    staging_root = staging_root.expanduser().resolve()
    mat = load_json(staging_root / "materialization-index.json")
    profile = subject_profile(artifact_subject(mat["book"]))
    master_name = profile["master_canvas"]

    inventory = build_inventory(chunk_out)
    inv_sha = inventory_digest(inventory)

    # Compute directory summary across the 11 Mathmap directories
    dir_summary: dict[str, int] = {
        "知识点": 0,
        "概念或公式/概念": 0,
        "概念或公式/公式": 0,
        "概念或公式/重点": 0,
        "问题袋": 0,
        "约定与规定": 0,
        "小提示": 0,
        "习题": 0,
        "习题/解析": 0,
        "知识串联": 0,
        "题型/按章节分类": 0,
        "公式总结": 0,
        "问题归类": 0,
        "组织层": 0,
    }
    for spec in profile.get("derived_atoms", {}).values():
        dir_summary.setdefault(spec["directory"], 0)
    for rel in inventory:
        if not rel.endswith(".md"):
            continue
        if rel.startswith("概念或公式/概念/"):
            dir_summary["概念或公式/概念"] += 1
        elif rel.startswith("概念或公式/公式/"):
            dir_summary["概念或公式/公式"] += 1
        elif rel.startswith("概念或公式/重点/"):
            dir_summary["概念或公式/重点"] += 1
        elif rel.startswith("习题/解析/"):
            dir_summary["习题/解析"] += 1
        elif rel.startswith("习题/"):
            dir_summary["习题"] += 1
        elif rel.startswith("题型/按章节分类/"):
            dir_summary["题型/按章节分类"] += 1
        else:
            top = rel.split("/", 1)[0]
            if top in dir_summary:
                dir_summary[top] += 1

    # Build article_reviews map (pre-ready for Linker -> .mathmap-linker/article-reviews/<KID>.json)
    atoms_by_id = {a["local_id"]: a for a in mat["atoms"]}
    article_reviews: dict[str, Any] = {}
    for kid, co in mat["concept_ownership"].items():
        kp = atoms_by_id[kid]
        focus = atoms_by_id[co["focus_local_id"]]
        concepts_list = []
        for cid in co["concept_local_ids"]:
            c_atom = atoms_by_id[cid]
            concepts_list.append(
                {
                    "local_id": cid,
                    "title": c_atom["title"],
                    "category": "公式" if c_atom["subtype"] == "formula" else "概念",
                    "path": c_atom["path"],
                    "excerpt": c_atom.get("excerpt", ""),
                }
            )
        article_reviews[kid] = {
            "knowledge_local_id": kid,
            "kp_path": kp["path"],
            "article_sha256": kp["body_sha256"],
            "focus": {
                "local_id": focus["local_id"],
                "title": focus["title"],
                "path": focus["path"],
                "excerpt": focus.get("excerpt", ""),
                "body_sha256": focus["body_sha256"],
            },
            "concepts": concepts_list,
        }

    canvas_files = sorted(
        rel for rel in inventory if rel.startswith("canvas/") and rel.endswith(".canvas")
    )
    canvas_included = bool(canvas_files)

    report_payload = seal_artifact(
        {
            "schema_version": REPORT_SCHEMA_VERSION,
            "contract": CONTRACT_VERSION,
            "naming_policy": NAMING_POLICY,
            "canvas_included": canvas_included,
            "canvas_files": canvas_files,
            "body_immutability": "strict-verbatim",
            "book": {
                **mat["book"],
                "source_file": mat["source"]["path"],
                "source_sha256": mat["source"]["sha256"],
                "raw_markdown_sha256": mat["raw_markdown_sha256"],
                "inventory_sha256": inv_sha,
            },
            "directory_summary": dir_summary,
            "atoms": mat["atoms"],
            "lessons": mat["lessons"],
            "hierarchy": mat.get("hierarchy", []),
            "exercise_pages": mat["exercise_pages"],
            "exercise_layouts": mat.get("exercise_layouts") or {},
            "exposition_views": mat.get("exposition_views") or [],
            "tip_consumptions": mat.get("tip_consumptions") or [],
            "teaching_excerpt_audit": mat.get("teaching_excerpt_audit") or [],
            "organization_page": mat["organization_page"],
            "full_book_reader": mat.get("full_book_reader"),
            "concept_ownership": mat["concept_ownership"],
            "article_reviews": article_reviews,
            "relations": mat["relations"],
            **({"subject_review": mat.get("subject_review", mat.get("physics_review"))} if ("subject_review" in mat or "physics_review" in mat) else {}),
            "gleaning_audit": mat.get("gleaning_audit"),
            "granularity_advisories": mat.get("granularity_advisories", []),
            "v3_metrics": mat.get("v3_metrics", {}),
            "engine_version": "v3-llm-gleaning",
            "quality_audit": quality_audit or {"status": "pending"},
            "inventory": inventory,
            "linker_handoff_instructions": {
                "mode": "book-chunks-v2",
                "body_immutability": "strict-verbatim",
                "canvas_owner": "book-llmwiki-chunks-agent",
                "canvas_fusion_owner": "mathmap-linker-agent",
                "note": (
                    "Consume chunking-report.json directly. Allocate global Mathmap IDs and rewrite relative paths "
                    "without altering any Markdown body prose. Migrate any single-source canvas/ bundle into "
                    f"Mathmap/canvas/ and fuse all 知识串联 knowledge points into Mathmap/canvas/{master_name}."
                ),
            },
        }
    )
    atomic_write_json(chunk_out / "chunking-report.json", report_payload)

    # Also generate human- and LLM-readable Markdown summary
    canvas_status_text = (
        f"`canvas_included: true`（包含 {len(canvas_files)} 张单源 L1–L4 Canvas，由 `mathmap-linker-agent` 迁移至 `Mathmap/canvas/` 并融合进 `{master_name}`）"
        if canvas_included
        else "`canvas_included: false`（尚未运行单源 Canvas 生成；可按需调用 `scripts/canvas_updater.py --mode full-scope --output .` 构建单源 L1–L4 Canvas）"
    )
    md_lines = [
        f"# 课本切分结构报告 · {mat['book']['source_label']}",
        "",
        f"- **source_id**: `{mat['book']['source_id']}`",
        f"- **体系名称**: `{mat['book']['system_name']}`",
        f"- **契约版本**: `{CONTRACT_VERSION}` / 命名策略 `{NAMING_POLICY}`",
        f"- **正文零篡改声明**: `strict-verbatim`（`mathmap-linker-agent` 仅允许全局 ID/路径映射，严禁改写切分正文）",
        f"- **Canvas 状态**: {canvas_status_text}",
        f"- **质量门禁状态**: `{(quality_audit or {}).get('status', 'pending')}`",
        f"- **完整通读全书入口**: `{(mat.get('full_book_reader') or {}).get('root_path', '无')}`",
        f"- **库存校验和 (`inventory_sha256`)**: `{inv_sha}`",
        "",
        "## 一、Mathmap 十一目录产物统计",
        "",
        "| 目录 | 文件数 |",
        "| :--- | ---: |",
    ]
    for k, v in dir_summary.items():
        md_lines.append(f"| `{k}` | {v} |")

    md_lines.extend(["", "## 二、课时学习单元与教学流总览", ""])
    for lsn in mat["lessons"]:
        seq_str = " → ".join(f"{x['role']}:{x['local_id']}" for x in lsn.get("teaching_sequence", []))
        md_lines.append(f"### {lsn['title']} (`{lsn['path']}`)")
        md_lines.append(f"- 章节：`{lsn.get('chapter')}` / `{lsn.get('section') or '拓展单元'}`")
        md_lines.append(f"- 知识点数：{len(lsn.get('knowledge_local_ids', []))}（`{', '.join(lsn.get('knowledge_local_ids', []))}`）")
        md_lines.append(f"- 课时专属练习页：`{lsn.get('practice_page_path') or '无'}`")
        md_lines.append(f"- 教学流顺序：{seq_str or '无'}")
        md_lines.append("")

    md_lines.extend(["## 三、习题与解析覆盖", ""])
    q_atoms = [a for a in mat["atoms"] if a["kind"] == "question"]
    a_atoms = [a for a in mat["atoms"] if a["kind"] == "answer"]
    no_sol = [a["local_id"] for a in q_atoms if not a.get("answer_local_ids")]
    md_lines.append(f"- 题目总数：{len(q_atoms)} 道；独立解析数：{len(a_atoms)} 份；无来源解答题目：{len(no_sol)} 道。")
    md_lines.append(f"- 练习与习题组织页数：{len(mat['exercise_pages'])} 份。")
    md_lines.append("")
    md_lines.extend(["## 四、学习关系统计", ""])
    rel_counts = Counter(r["type"] for r in mat["relations"])
    if rel_counts:
        for rt, cnt in sorted(rel_counts.items()):
            md_lines.append(f"- `{rt}`: {cnt} 条")
    else:
        md_lines.append("- 本书未登记跨原子显式关系。")

    atomic_write_text(chunk_out / "chunking-report.md", "\n".join(md_lines) + "\n")
    return report_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chunk_out", type=Path)
    parser.add_argument("--staging-root", type=Path, required=True)
    args = parser.parse_args(argv)
    report = generate_chunking_report(args.chunk_out, args.staging_root)
    print(
        json.dumps(
            {
                "status": "generated",
                "inventory_sha256": report["book"]["inventory_sha256"],
                "directory_summary": report["directory_summary"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
