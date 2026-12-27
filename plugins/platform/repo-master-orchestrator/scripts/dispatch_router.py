#!/usr/bin/env python3
"""Top-level task router for repo-master-orchestrator (Orchestrator of Orchestrators)."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
TOPOLOGY_PATH = PLUGIN_ROOT / "contracts" / "repo-topology.json"

ACQUISITION_CUES = re.compile(
    r"(?:下载|采集|爬取|智慧教育|smartedu|百度网盘|夸克网盘|网盘|转存|分享链接|/Volumes/Whw|归档|外盘|盘点|体检|电子课本下载)"
)
MATHMAP_PRODUCTION_CUES = re.compile(
    r"(?:入库|切分|知识图谱|Mathmap|miaomathmap|Canvas|画布|题型图谱|Linker|Curator|Beautifier|排版美化|"
    r"教材帮|必刷题|同步练习|试卷解析|首章试切|全书切分|双向链接|知识点清单|知识清单|总结性知识点)"
)
SCAN_LAYOUT_CUES = re.compile(
    r"(?:扫描件|扫描试卷|无序图片|页面排序|去噪|降噪|LaTeX\s*PDF|印刷版|重排试卷|exam-paper-organizer)",
    re.IGNORECASE,
)
CARDIFICATION_CUES = re.compile(r"(?:视觉卡片化|book-cardification|卡片化|bbox.*裁切|裁图卡片)", re.IGNORECASE)
REPO_ENGINEERING_CUES = re.compile(
    r"(?:修改\s*agent|优化\s*agent|新建\s*agent|更新流程图|创建流程图|流程图|重构|修\s*bug|修复脚本|"
    r"同步修改|全局联动|契约|单测|回归测试|plugins/|scripts/|Mathematics-Knowledge-code)",
    re.IGNORECASE,
)


def load_topology(path: Path = TOPOLOGY_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def route_task(task: str, *, source: str | None = None, changed_files: list[str] | None = None) -> dict[str, Any]:
    text = f"{task}\n{source or ''}".strip()
    changed = list(changed_files or [])

    hit_acq = len(ACQUISITION_CUES.findall(text))
    hit_mm = len(MATHMAP_PRODUCTION_CUES.findall(text))
    hit_scan = len(SCAN_LAYOUT_CUES.findall(text))
    hit_card = len(CARDIFICATION_CUES.findall(text))
    hit_eng = len(REPO_ENGINEERING_CUES.findall(text)) + (2 if changed else 0)

    execution_chain: list[dict[str, Any]] = []
    route_kind = "repo-engineering-and-sync"

    # Explicit scope belongs to the request, never infer a prohibition from a path.
    maintenance_only = hit_eng > 0 and re.search(
        r"(?:不要|禁止|不用|不需(?:要)?|不)\s*(?:再|实际|直接)?\s*"
        r"(?:执行|运行|启动|调度|入库|写库)(?=\s|$|[，。！？、,.;；]|(?:任何|该|此)?(?:agents?|入库|任务|流程|生产))"
        r"|(?:仅|只)\s*(?:修改|优化|检查)\s*agents?",
        task, re.IGNORECASE,
    )
    if maintenance_only or (hit_eng >= max(hit_acq, hit_mm, hit_scan, hit_card) and hit_eng > 0):
        route_kind = "repo-engineering-and-sync"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "repo-master-orchestrator",
                "role": "执行局部代码/规则改造并触发全局联动分析，资料路径仅作只读证据",
                "preserve_gates": ["impact_analyzer", "flow_governor", "unit_tests"],
            }
        )
    elif hit_acq > 0 and hit_mm > 0:
        route_kind = "end-to-end-acquire-and-produce"
        execution_chain.extend(
            [
                {
                    "phase": 1,
                    "agent": "materials-acquisition-orchestrator",
                    "role": "负责资料抓取/网盘转存/外盘归档与三阶段归档验收",
                    "preserve_gates": ["whw_guard", "dry_run_before_apply", "acceptance_gate_1_2_3"],
                },
                {
                    "phase": 2,
                    "agent": "mathmap-pipeline-orchestrator",
                    "role": "接收已验收资料执行 S0–S8 知识生产、人工审核与入库交付",
                    "preserve_gates": ["triage_review", "pilot_full_review", "gate_1_2_3", "user_confirm_beautify_and_github"],
                },
            ]
        )
    elif hit_scan > 0 and hit_scan >= hit_mm and hit_scan >= hit_acq:
        route_kind = "scan-exam-layout"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "exam-paper-organizer-agent",
                "role": "执行扫描页排序、强制 OCR、排版整理与 LaTeX PDF 渲染",
                "preserve_gates": ["order_exam_images_to_pdf", "visual_page_audit"],
            }
        )
    elif hit_card > 0 and hit_card >= hit_mm:
        route_kind = "knowledge-production"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "mathmap-pipeline-orchestrator",
                "role": "默认通过 book-cardification-agent 执行视觉优先 PDF 卡片化（书型自适应 + 开放分类 + 严禁 Canvas），并衔接 Gate 1/Linker/Curator",
                "preserve_gates": ["triage_review", "validate_cards", "zero_canvas", "gate_1_2_3"],
            }
        )
    elif hit_acq > 0 and hit_acq >= hit_mm:
        route_kind = "acquisition-only"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "materials-acquisition-orchestrator",
                "role": "负责公开抓取、网盘整理下载或 /Volumes/Whw 归档体检与三阶段验收",
                "preserve_gates": ["whw_guard", "dry_run_before_apply", "acceptance_gate_1_2_3"],
            }
        )
    elif hit_mm > 0:
        route_kind = "knowledge-production"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "mathmap-pipeline-orchestrator",
                "role": "执行三维分类分流，默认派发 book-cardification-agent（单份试卷派发 exam-paper-parser-agent），衔接 Gate 1 / Linker / Curator 与可选美化/发布",
                "preserve_gates": ["triage_review", "validate_cards", "gate_1_2_3", "user_confirm_beautify_and_github"],
            }
        )
    else:
        route_kind = "clarify-or-repo-triage"
        execution_chain.append(
            {
                "phase": 1,
                "agent": "repo-master-orchestrator",
                "role": "任务意图跨领域或不明确，先明确目标输入与期望产出再派发对应总控",
                "preserve_gates": ["scope_confirmation"],
            }
        )

    post_task_governance = [
        {
            "step": "global_impact_sync",
            "script": "plugins/platform/repo-master-orchestrator/scripts/impact_analyzer.py",
            "when": "当本次任务产生了任何仓库代码/规则/契约修改时必跑",
        },
        {
            "step": "flowchart_governance",
            "script": "plugins/platform/repo-master-orchestrator/scripts/flow_governor.py",
            "when": "检查并同步 docs/agent-flows/ 下的总图与全部受影响分图",
        },
        {
            "step": "post_task_retro_and_optimize",
            "script": "plugins/platform/repo-master-orchestrator/scripts/post_task_retro.py",
            "when": "每次任务结束后必跑：自动落地 Tier-1 优化，产出 Tier-2 提案",
        },
    ]

    return {
        "schema_version": "repo-master-dispatch/v1",
        "task": task,
        "source": source,
        "route_kind": route_kind,
        "signals": {
            "acquisition": hit_acq,
            "mathmap_production": hit_mm,
            "scan_layout": hit_scan,
            "visual_cardification": hit_card,
            "repo_engineering": hit_eng,
        },
        "execution_chain": execution_chain,
        "post_task_governance": post_task_governance,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, help="Natural language task description")
    parser.add_argument("--source", help="Optional input file or directory path")
    parser.add_argument("--changed", nargs="*", default=[], help="Optional locally changed relative paths")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    plan = route_task(args.task, source=args.source, changed_files=args.changed)
    rendered = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
