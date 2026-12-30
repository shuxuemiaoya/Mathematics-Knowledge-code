#!/usr/bin/env python3
"""Deterministic pre-review dossier scanner and structured revision-ticket emitter for pilot chapters."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?)\r?\n---(?:[ \t]*\r?\n|\Z)", re.S)
MD_LINK_RE = re.compile(r"(?<!\!)\[[^\]]+\]\([^)]+\)|(?<!\!)\[\[[^\]]+\]\]")
CALLOUT_HEADER_RE = re.compile(r"^>\s*\[![^\]]+\][+-]?\s*(.+?)\s*$", re.M)
MATH_PREMISE_RISK_RE = re.compile(
    r"(?:最值|最小值|最大值|y_\{\\min\}|y_\{\\max\}|否定|子集(?:与真子集)?个数|2\^\{n-m\}|"
    r"正难则反|补集思想|等价于|充要条件|恒成立|有解|存在性)"
)
LOST_ASTERISK_RE = re.compile(r"(?:N与N（|N\s*与\s*N[（(])")

VALID_VERDICTS = ("approve_for_full_book", "revise_pilot_only", "upgrade_rules_and_rebuild_pilot")
VALID_PRIORITIES = ("high", "medium", "low")
VALID_SCOPES = ("pilot_fix", "rule_upgrade")


def _parse_fm(text: str) -> tuple[dict[str, Any], str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    fm_raw = m.group(1)
    body = text[m.end() :]
    out: dict[str, Any] = {}
    cur_list_key: str | None = None
    for line in fm_raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("- ") and cur_list_key is not None:
            val = s[2:].strip()
            try:
                out.setdefault(cur_list_key, []).append(json.loads(val))
            except Exception:
                out.setdefault(cur_list_key, []).append(val.strip("\"'"))
            continue
        cur_list_key = None
        if ":" not in s:
            continue
        k, v = s.split(":", 1)
        k, v = k.strip(), v.strip()
        if not v:
            cur_list_key = k
            continue
        try:
            out[k] = json.loads(v)
        except Exception:
            out[k] = v.strip("\"'")
    return out, body


def scan_pilot_chapter(book_dir: Path) -> dict[str, Any]:
    """Scan a Chapter-1 book-cardification directory and emit a structured review dossier."""
    book_dir = book_dir.expanduser().resolve()
    manifest_path = book_dir / "_cardification" / "cardification-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing cardification-manifest.json under {book_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_label = str(manifest.get("source_label") or "")

    counts_by_folder: Counter[str] = Counter()
    source_columns: Counter[str] = Counter()
    knowledge_attr_dist: Counter[str] = Counter()

    math_premise_candidates: list[dict[str, Any]] = []
    image_only_knowledge_maps: list[str] = []
    knowledge_missing_section: list[str] = []
    questions_missing_title: list[str] = []
    answers_with_book_title_callout: list[str] = []
    filename_or_title_smells: list[dict[str, str]] = []
    unpromoted_frequent_columns: list[dict[str, Any]] = []

    for card in manifest.get("cards") or []:
        rel = str(card.get("rel_path") or "").replace("\\", "/")
        abs_path = book_dir / rel
        folder = Path(rel).parts[0] if Path(rel).parts else "(root)"
        counts_by_folder[folder] += 1
        if not abs_path.is_file():
            continue
        text = abs_path.read_text(encoding="utf-8", errors="ignore")
        fm, body = _parse_fm(text)

        title = str(fm.get("title") or card.get("title") or "")
        kind = str(fm.get("kind") or card.get("kind") or "")
        col = str(fm.get("原栏目") or "").strip()
        if col:
            source_columns[col] += 1

        # 1. Math premise risk recall
        risk_hits = sorted(set(MATH_PREMISE_RISK_RE.findall(f"{title}\n{body}")))
        if risk_hits:
            math_premise_candidates.append(
                {
                    "rel_path": rel,
                    "kind": kind,
                    "title": title,
                    "matched_risk_cues": risk_hits[:8],
                }
            )

        # 2. Knowledge map navigation check (image-only vs clickable links)
        if folder == "知识图谱" or kind in {"知识图谱", "knowledge_map"}:
            if not MD_LINK_RE.search(body):
                image_only_knowledge_maps.append(rel)

        # 3. Knowledge card attribute granularity & section context
        if folder == "知识点" or kind == "knowledge":
            kattr = str(fm.get("知识属性") or "(missing)").strip()
            knowledge_attr_dist[kattr] += 1
            if not fm.get("所属小节"):
                knowledge_missing_section.append(rel)

        # 4. Exercise readability & answer callout label check
        if kind == "question" or (folder == "习题" and not rel.startswith("习题/解析/")):
            if not str(fm.get("title") or "").strip():
                questions_missing_title.append(rel)
        if kind == "answer" or rel.startswith("习题/解析/"):
            m_co = CALLOUT_HEADER_RE.search(body)
            if m_co and source_label and m_co.group(1).strip() == source_label:
                answers_with_book_title_callout.append(rel)

        # 5. Filename / title symbol loss or stray space smells
        if " " in Path(rel).name or "%20" in rel:
            filename_or_title_smells.append({"rel_path": rel, "issue": "space_in_filename"})
        if LOST_ASTERISK_RE.search(rel) or LOST_ASTERISK_RE.search(title):
            filename_or_title_smells.append({"rel_path": rel, "issue": "possible_stripped_asterisk"})

    # Detect frequent tip columns that might merit promotion to a dedicated category
    for col, cnt in source_columns.items():
        if cnt >= 3 and col not in {"温馨提示", "知识补充"}:
            unpromoted_frequent_columns.append({"column": col, "count": cnt})

    audit_dir = book_dir / "_cardification" / "audit-pages"
    audit_images = sorted(p.name for p in audit_dir.glob("*.png")) if audit_dir.is_dir() else []
    disk_canvases = sorted(str(p.relative_to(book_dir)).replace("\\", "/") for p in book_dir.rglob("*.canvas") if p.is_file())
    allow_canvas = bool((manifest.get("book_profile") or {}).get("allow_canvas", False))
    forbidden_canvases = (
        [c for c in disk_canvases if not c.startswith("canvas/")]
        if allow_canvas
        else disk_canvases
    )

    auto_findings: list[dict[str, Any]] = []
    if forbidden_canvases:
        auto_findings.append(
            {
                "priority": "high",
                "dimension": "visual_and_gates",
                "code": "zero_canvas_violation",
                "detail": f"检测到非法 .canvas 文件：{forbidden_canvases[:5]}",
                "suggested_scope": "pilot_fix",
            }
        )
    if image_only_knowledge_maps:
        auto_findings.append(
            {
                "priority": "medium",
                "dimension": "navigation",
                "code": "image_only_knowledge_maps",
                "count": len(image_only_knowledge_maps),
                "paths": image_only_knowledge_maps[:10],
                "detail": f"{len(image_only_knowledge_maps)} 张知识图谱卡仅含图片、缺少可点击文字导航链",
                "suggested_scope": "rule_upgrade",
            }
        )
    if len(knowledge_attr_dist) == 1 and "(missing)" not in knowledge_attr_dist and sum(knowledge_attr_dist.values()) >= 3:
        only_val = next(iter(knowledge_attr_dist))
        auto_findings.append(
            {
                "priority": "medium",
                "dimension": "schema_and_categories",
                "code": "coarse_knowledge_attribute",
                "detail": f"全部 {sum(knowledge_attr_dist.values())} 张知识点卡的 `知识属性` 均为单一值 `{only_val}`，建议细分为 概念/性质/公式/方法",
                "suggested_scope": "rule_upgrade",
            }
        )
    if knowledge_missing_section:
        auto_findings.append(
            {
                "priority": "medium",
                "dimension": "navigation",
                "code": "knowledge_missing_section_link",
                "count": len(knowledge_missing_section),
                "detail": f"{len(knowledge_missing_section)} 张知识点卡缺少 `所属小节` 上下文回链",
                "suggested_scope": "rule_upgrade",
            }
        )
    if questions_missing_title:
        auto_findings.append(
            {
                "priority": "low",
                "dimension": "exercise_usability",
                "code": "questions_missing_readable_title",
                "count": len(questions_missing_title),
                "detail": f"{len(questions_missing_title)} 张习题卡缺少可读 YAML `title`",
                "suggested_scope": "rule_upgrade",
            }
        )
    if answers_with_book_title_callout:
        auto_findings.append(
            {
                "priority": "low",
                "dimension": "exercise_usability",
                "code": "answer_callout_uses_book_title_only",
                "count": len(answers_with_book_title_callout),
                "detail": f"{len(answers_with_book_title_callout)} 张解析卡折叠栏仅显示书名，建议改为更直观的「答案与解析」",
                "suggested_scope": "rule_upgrade",
            }
        )
    if filename_or_title_smells:
        auto_findings.append(
            {
                "priority": "medium",
                "dimension": "visual_and_gates",
                "code": "filename_or_title_smells",
                "items": filename_or_title_smells[:15],
                "detail": f"发现 {len(filename_or_title_smells)} 处文件名空格或疑似数学符号（如 `*`）丢失",
                "suggested_scope": "rule_upgrade",
            }
        )

    return {
        "schema_version": "pilot-review-dossier/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "book_dir": str(book_dir),
        "book_title": manifest.get("book_title"),
        "source_label": source_label,
        "book_profile": manifest.get("book_profile", {}),
        "book_index_file": manifest.get("book_index_file"),
        "counts_by_folder": dict(counts_by_folder),
        "knowledge_attribute_distribution": dict(knowledge_attr_dist),
        "source_column_frequencies": dict(source_columns),
        "frequent_columns_to_review": unpromoted_frequent_columns,
        "audit_overlay_count": len(audit_images),
        "audit_overlay_samples": audit_images[:8],
        "math_premise_review_candidates": math_premise_candidates,
        "auto_findings": auto_findings,
    }


def render_dossier_markdown(dossier: dict[str, Any]) -> str:
    lines = [
        f"# 第一章试切送审底稿 · {dossier.get('book_title')}",
        "",
        f"- **试切目录**：`{dossier['book_dir']}`",
        f"- **书型策略**：`{dossier.get('book_profile', {}).get('book_type', 'unknown')}`",
        f"- **视觉审计图数量**：{dossier['audit_overlay_count']} 页",
        f"- **各类卡片统计**：`{json.dumps(dossier['counts_by_folder'], ensure_ascii=False)}`",
        f"- **知识点 `知识属性` 分布**：`{json.dumps(dossier['knowledge_attribute_distribution'], ensure_ascii=False)}`",
        "",
        "## 自动结构与体验预检发现",
        "",
    ]
    if dossier["auto_findings"]:
        for idx, f in enumerate(dossier["auto_findings"], 1):
            lines.append(f"{idx}. **[{f['priority'].upper()} / {f['suggested_scope']}]** `{f['code']}`：{f['detail']}")
    else:
        lines.append("- 自动预检未发现明显结构或体验缺口。")
    lines.extend(["", "## 需 LLM 重点核查数学前提的候选卡", ""])
    if dossier["math_premise_review_candidates"]:
        for item in dossier["math_premise_review_candidates"]:
            cues = "、".join(item["matched_risk_cues"])
            lines.append(f"- `{item['rel_path']}`（{item['title']}）— 命中：{cues}")
    else:
        lines.append("- 未命中高频数学前提风险词，请按常规抽检首/中/尾卡片。")
    lines.append("")
    return "\n".join(lines)


def emit_feedback_and_ticket(
    dossier: dict[str, Any],
    feedback: dict[str, Any],
    out_dir: Path,
) -> dict[str, Any]:
    """Validate structured LLM/user review feedback and emit report + machine-readable revision ticket."""
    if feedback.get("schema_version") != "pilot-review-feedback/v1":
        raise ValueError(f"Unsupported feedback schema: {feedback.get('schema_version')!r}")
    verdict = feedback.get("verdict")
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"Invalid verdict {verdict!r}; must be one of {VALID_VERDICTS}")
    if feedback.get("reviewer") not in {"llm", "user", "llm+user"}:
        raise ValueError("feedback.reviewer must be 'llm', 'user', or 'llm+user'")

    items = list(feedback.get("items") or [])
    for idx, item in enumerate(items, 1):
        if item.get("priority") not in VALID_PRIORITIES:
            raise ValueError(f"Item #{idx} has invalid priority: {item.get('priority')!r}")
        if item.get("action_scope") not in VALID_SCOPES:
            raise ValueError(f"Item #{idx} has invalid action_scope: {item.get('action_scope')!r}")
        if not str(item.get("problem", "")).strip() or not str(item.get("suggestion", "")).strip():
            raise ValueError(f"Item #{idx} must include non-empty 'problem' and 'suggestion'")

    high_open = [i for i in items if i["priority"] == "high" and not i.get("resolved", False)]
    rule_upgrades = [i for i in items if i["action_scope"] == "rule_upgrade" and not i.get("resolved", False)]
    if verdict == "approve_for_full_book" and (high_open or rule_upgrades):
        raise ValueError(
            "Cannot set verdict='approve_for_full_book' while unresolved high-priority defects or pending rule_upgrade items exist"
        )

    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    ticket = {
        "schema_version": "pilot-revision-ticket/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "book_dir": dossier["book_dir"],
        "book_title": dossier.get("book_title"),
        "reviewer": feedback["reviewer"],
        "verdict": verdict,
        "ready_for_full_book": verdict == "approve_for_full_book",
        "target_agent": (
            "repo-master-orchestrator"
            if verdict == "upgrade_rules_and_rebuild_pilot"
            else ("book-cardification-agent" if verdict == "revise_pilot_only" else None)
        ),
        "summary": feedback.get("summary", ""),
        "counts": {
            "total": len(items),
            "high": sum(1 for i in items if i["priority"] == "high"),
            "medium": sum(1 for i in items if i["priority"] == "medium"),
            "low": sum(1 for i in items if i["priority"] == "low"),
            "pilot_fix": sum(1 for i in items if i["action_scope"] == "pilot_fix"),
            "rule_upgrade": sum(1 for i in items if i["action_scope"] == "rule_upgrade"),
        },
        "pilot_fixes": [i for i in items if i["action_scope"] == "pilot_fix"],
        "rule_upgrades": [i for i in items if i["action_scope"] == "rule_upgrade"],
        "acceptance_criteria": feedback.get("acceptance_criteria")
        or [
            "所有高优先级数学前提与边界缺陷已修订并经原文/数学逻辑复核",
            "规则升级项已同步更新对应插件及流程图并通过单元测试",
            "第一章重建后再次通过 validate_cards.py 与 pilot_review.py 复评",
        ],
    }

    ticket_path = out_dir / "pilot-revision-ticket.json"
    ticket_path.write_text(json.dumps(ticket, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report_lines = [
        f"# 第一章试切评价报告与修改意见 · {dossier.get('book_title')}",
        "",
        f"- **裁决结论**：`{verdict}`（可否放行全书：`{'是' if ticket['ready_for_full_book'] else '否，需先修订复验'}`）",
        f"- **评审角色**：`{feedback['reviewer']}`",
        f"- **问题统计**：共 `{ticket['counts']['total']}` 项（高 `{ticket['counts']['high']}` / 中 `{ticket['counts']['medium']}` / 低 `{ticket['counts']['low']}`；仅修本章 `{ticket['counts']['pilot_fix']}` 项，反哺规则升级 `{ticket['counts']['rule_upgrade']}` 项）",
        "",
    ]
    if ticket["summary"]:
        report_lines.extend(["## 总体评价", "", ticket["summary"], ""])

    report_lines.extend(["## 一、需反哺升级规则并重建第一章的共性改进（`rule_upgrade`）", ""])
    if ticket["rule_upgrades"]:
        report_lines.extend(["| 优先级 | 维度 | 位置 / 范围 | 问题描述 | 修改建议 |", "|---|---|---|---|---|"])
        for it in ticket["rule_upgrades"]:
            report_lines.append(
                f"| `{it['priority']}` | `{it.get('dimension', '-')}` | `{it.get('target', '-')}` | {it['problem']} | {it['suggestion']} |"
            )
    else:
        report_lines.append("- 本轮无待升级的共性规则项。")

    report_lines.extend(["", "## 二、仅需定向修订第一章产物的局部缺陷（`pilot_fix`）", ""])
    if ticket["pilot_fixes"]:
        report_lines.extend(["| 优先级 | 维度 | 卡片路径 | 问题描述 | 修改建议 |", "|---|---|---|---|---|"])
        for it in ticket["pilot_fixes"]:
            report_lines.append(
                f"| `{it['priority']}` | `{it.get('dimension', '-')}` | `{it.get('target', '-')}` | {it['problem']} | {it['suggestion']} |"
            )
    else:
        report_lines.append("- 本轮无局部内容缺陷项。")

    report_lines.extend(["", "## 三、复验放行标准", ""])
    for c in ticket["acceptance_criteria"]:
        report_lines.append(f"- [ ] {c}")
    report_lines.append("")

    report_path = out_dir / "pilot-review-report.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    return {
        "ticket_path": str(ticket_path),
        "report_path": str(report_path),
        "verdict": verdict,
        "ready_for_full_book": ticket["ready_for_full_book"],
        "counts": ticket["counts"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    p_scan = sub.add_parser("scan", help="Scan pilot chapter output and build review dossier")
    p_scan.add_argument("--book-dir", type=Path, required=True)
    p_scan.add_argument("--out", type=Path, required=True)

    p_emit = sub.add_parser("emit-feedback", help="Validate review feedback and emit report + revision ticket")
    p_emit.add_argument("--dossier", type=Path, required=True)
    p_emit.add_argument("--feedback", type=Path, required=True)
    p_emit.add_argument("--out-dir", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.action == "scan":
        dossier = scan_pilot_chapter(args.book_dir)
        out_json = args.out.expanduser().resolve()
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(dossier, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        out_md = out_json.with_suffix(".md")
        out_md.write_text(render_dossier_markdown(dossier), encoding="utf-8")
        print(json.dumps({"dossier_json": str(out_json), "dossier_md": str(out_md), "auto_findings": len(dossier["auto_findings"]), "math_candidates": len(dossier["math_premise_review_candidates"])}, ensure_ascii=False, indent=2))
        return 0

    dossier = json.loads(args.dossier.expanduser().resolve().read_text(encoding="utf-8"))
    feedback = json.loads(args.feedback.expanduser().resolve().read_text(encoding="utf-8"))
    res = emit_feedback_and_ticket(dossier, feedback, args.out_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
