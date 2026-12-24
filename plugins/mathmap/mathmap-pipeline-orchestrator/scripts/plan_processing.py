#!/usr/bin/env python3
"""Pre-execution planning gate (Stage -1 / Stage 0) for mathmap-pipeline-orchestrator.

Inspects any PDF / Markdown / DOCX across subjects (math, physics, chemistry, biology,
general_science) and genres (textbook, workbook-hybrid, exercise-only, paper-monograph,
exam-paper), decides independent vs cooperative agent topology, and materializes
`processing-plan.json` and `processing-plan.md` BEFORE upstream extraction runs.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
PLUGINS_DIR = SCRIPTS_DIR.parents[1]
for p in (SCRIPTS_DIR, PLUGINS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from intake_triage import triage_source
from runtime_guard import STAGES, contract
from subject_profiles import subject_profile


CANVAS_CAPABILITIES = {"source-canvas", "canvas-migrate-fuse"}


def validate_task_graph(
    tasks: list[dict[str, Any]],
    *,
    canvas_eligible: bool,
    contract_cfg: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Validate an executable task DAG against agent capabilities, stage order, and canvas policy."""
    cfg = contract_cfg or contract()
    registry = cfg.get("agent_capabilities", {})
    by_id: dict[str, dict[str, Any]] = {}
    for task in tasks:
        tid = task.get("id", "")
        if not isinstance(tid, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", tid):
            raise ValueError(f"无效的任务 ID: {tid!r}")
        if tid in by_id:
            raise ValueError(f"重复的任务 ID: {tid}")
        stage = task.get("stage")
        if stage not in STAGES:
            raise ValueError(f"任务 {tid} 声明了未知阶段: {stage}")
        agent = task.get("agent")
        if agent not in registry:
            raise ValueError(f"任务 {tid} 引用了未登记的 agent: {agent}")
        cap = task.get("capability")
        if cap not in registry[agent].get("capabilities", []):
            raise ValueError(f"agent {agent} 未声明能力 {cap}")
        canvas_requested = bool(task.get("canvas_allowed")) or cap in CANVAS_CAPABILITIES
        if canvas_requested and (not canvas_eligible or not registry[agent].get("canvas_allowed", False)):
            raise ValueError(f"任务 {tid} 违反 Canvas 资产边界红线")
        if not isinstance(task.get("inputs"), list) or not task["inputs"]:
            raise ValueError(f"任务 {tid} 必须声明非空 inputs")
        if not isinstance(task.get("deliverables"), list) or not task["deliverables"]:
            raise ValueError(f"任务 {tid} 必须声明非空 deliverables")
        by_id[tid] = task

    visiting: set[str] = set()
    visited: set[str] = set()

    def _visit(tid: str) -> None:
        if tid in visited:
            return
        if tid in visiting:
            raise ValueError(f"任务依赖存在环: {tid}")
        visiting.add(tid)
        task = by_id[tid]
        cur_stage = STAGES.index(task["stage"])
        for dep in task.get("depends_on", []):
            if dep not in by_id:
                raise ValueError(f"任务 {tid} 依赖未知任务: {dep}")
            if STAGES.index(by_id[dep]["stage"]) > cur_stage:
                raise ValueError(f"任务 {tid} 不能依赖更晚阶段的任务: {dep}")
            _visit(dep)
        visiting.remove(tid)
        visited.add(tid)

    for tid in by_id:
        _visit(tid)
    return tasks


def _build_task_graph(triage: dict[str, Any], subj_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    mode = triage["collaboration_mode"]
    genre = triage["document_genre"]
    canvas_eligible = bool(triage["dispatch_plan"]["canvas_eligible"])
    scope = {
        "source_path": triage["source_path"],
        "subject": triage["subject"],
        "subject_code": subj_cfg["code"],
        "document_genre": genre,
    }
    if mode == "cooperative":
        tasks = [
            {
                "id": "ocr_provenance",
                "stage": STAGES[1],
                "agent": "question-type-graph",
                "capability": "ocr-provenance",
                "source_scope": {**scope, "slice": "shared-source-and-layout"},
                "depends_on": [],
                "inputs": [triage["source_path"]],
                "deliverables": ["raw-ocr-provenance.json", "layout-reflow-handoff.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "book_knowledge_extract",
                "stage": STAGES[1],
                "agent": "book-llmwiki-chunks-agent",
                "capability": "experiment-extract" if subj_cfg.get("derived_atoms") else "knowledge-extract",
                "source_scope": {**scope, "slice": "knowledge-and-subject-atoms"},
                "depends_on": ["ocr_provenance"],
                "inputs": ["layout-reflow-handoff.json"],
                "deliverables": ["knowledge-atoms-bundle.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "qtg_exercise_cut",
                "stage": STAGES[1],
                "agent": "question-type-graph",
                "capability": "exercise-cut",
                "source_scope": {**scope, "slice": "exercises-and-question-types"},
                "depends_on": ["ocr_provenance"],
                "inputs": ["layout-reflow-handoff.json"],
                "deliverables": ["exercise-questions-bundle.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "qtg_answer_matching",
                "stage": STAGES[1],
                "agent": "question-type-graph",
                "capability": "answer-matching",
                "source_scope": {**scope, "slice": "exercise-answer-matching"},
                "depends_on": ["qtg_exercise_cut"],
                "inputs": ["exercise-questions-bundle.json"],
                "deliverables": ["matched-answers-bundle.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "joint_mapping_and_gate1",
                "stage": STAGES[2],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "mapping-review",
                "source_scope": {**scope, "slice": "cross-agent-mapping-and-gate1"},
                "depends_on": ["book_knowledge_extract", "qtg_answer_matching"],
                "inputs": ["knowledge-atoms-bundle.json", "matched-answers-bundle.json"],
                "deliverables": ["type-knowledge-mapping.json", "gate1-report.json"],
                "canvas_allowed": False,
                "requires_approval": True,
                "terminal": False,
            },
            {
                "id": "linker_import",
                "stage": STAGES[3],
                "agent": "mathmap-linker-agent",
                "capability": "source-explanation-import",
                "source_scope": {**scope, "slice": "vault-integration"},
                "depends_on": ["joint_mapping_and_gate1"],
                "inputs": ["type-knowledge-mapping.json", "gate1-report.json"],
                "deliverables": ["linker-report.json"],
                "canvas_allowed": False,
                "requires_approval": True,
                "terminal": False,
            },
            {
                "id": "gate2_linker",
                "stage": STAGES[4],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate2-linker-audit"},
                "depends_on": ["linker_import"],
                "inputs": ["linker-report.json"],
                "deliverables": ["gate2-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "curator_govern",
                "stage": STAGES[5],
                "agent": "mathmap-curator-agent",
                "capability": "backlink-sync",
                "source_scope": {**scope, "slice": "vault-governance"},
                "depends_on": ["gate2_linker"],
                "inputs": ["gate2-report.json"],
                "deliverables": ["curator-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "gate3_final",
                "stage": STAGES[6],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate3-final-audit"},
                "depends_on": ["curator_govern"],
                "inputs": ["curator-report.json"],
                "deliverables": ["gate3-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
        ]
    elif genre == "exam-paper":
        tasks = [
            {
                "id": "exam_paper_parse",
                "stage": STAGES[1],
                "agent": "exam-paper-parser",
                "capability": "exam-paper-parse",
                "source_scope": {**scope, "slice": "standalone-exam-paper"},
                "depends_on": [],
                "inputs": [triage["source_path"]],
                "deliverables": ["exam-paper-manifest.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "exam_paper_audit",
                "stage": STAGES[2],
                "agent": "exam-paper-parser",
                "capability": "exam-paper-audit",
                "source_scope": {**scope, "slice": "standalone-exam-audit"},
                "depends_on": ["exam_paper_parse"],
                "inputs": ["exam-paper-manifest.json"],
                "deliverables": ["final-audit-report.json"],
                "canvas_allowed": False,
                "terminal": True,
            },
        ]
    elif genre in {"textbook", "paper-monograph"}:
        tasks = [
            {
                "id": "book_cut",
                "stage": STAGES[1],
                "agent": "book-llmwiki-chunks-agent",
                "capability": "textbook-cut",
                "source_scope": {**scope, "slice": "full-source-cut"},
                "depends_on": [],
                "inputs": [triage["source_path"]],
                "deliverables": ["chunking-report.json"],
                "canvas_allowed": canvas_eligible,
                "terminal": False,
            },
            {
                "id": "gate1_chunks",
                "stage": STAGES[2],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate1-chunks-audit"},
                "depends_on": ["book_cut"],
                "inputs": ["chunking-report.json"],
                "deliverables": ["gate1-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "linker_import",
                "stage": STAGES[3],
                "agent": "mathmap-linker-agent",
                "capability": "source-import",
                "source_scope": {**scope, "slice": "vault-import"},
                "depends_on": ["gate1_chunks"],
                "inputs": ["chunking-report.json", "gate1-report.json"],
                "deliverables": ["linker-report.json"],
                "canvas_allowed": canvas_eligible,
                "requires_approval": True,
                "terminal": False,
            },
            {
                "id": "gate2_linker",
                "stage": STAGES[4],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate2-linker-audit"},
                "depends_on": ["linker_import"],
                "inputs": ["linker-report.json"],
                "deliverables": ["gate2-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "curator_govern",
                "stage": STAGES[5],
                "agent": "mathmap-curator-agent",
                "capability": "backlink-sync",
                "source_scope": {**scope, "slice": "vault-governance"},
                "depends_on": ["gate2_linker"],
                "inputs": ["gate2-report.json"],
                "deliverables": ["curator-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "gate3_final",
                "stage": STAGES[6],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate3-final-audit"},
                "depends_on": ["curator_govern"],
                "inputs": ["curator-report.json"],
                "deliverables": ["gate3-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
        ]
    else:
        tasks = [
            {
                "id": "qtg_exercise_cut",
                "stage": STAGES[1],
                "agent": "question-type-graph",
                "capability": "exercise-cut",
                "source_scope": {**scope, "slice": "exercise-tree"},
                "depends_on": [],
                "inputs": [triage["source_path"]],
                "deliverables": ["exercise-questions-bundle.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "qtg_answer_matching",
                "stage": STAGES[1],
                "agent": "question-type-graph",
                "capability": "answer-matching",
                "source_scope": {**scope, "slice": "answer-matching"},
                "depends_on": ["qtg_exercise_cut"],
                "inputs": ["exercise-questions-bundle.json"],
                "deliverables": ["matched-answers-bundle.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "mapping_and_gate1",
                "stage": STAGES[2],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "mapping-review",
                "source_scope": {**scope, "slice": "mapping-and-gate1"},
                "depends_on": ["qtg_answer_matching"],
                "inputs": ["matched-answers-bundle.json"],
                "deliverables": ["type-knowledge-mapping.json", "gate1-report.json"],
                "canvas_allowed": False,
                "requires_approval": True,
                "terminal": False,
            },
            {
                "id": "linker_import",
                "stage": STAGES[3],
                "agent": "mathmap-linker-agent",
                "capability": "source-import",
                "source_scope": {**scope, "slice": "vault-import"},
                "depends_on": ["mapping_and_gate1"],
                "inputs": ["type-knowledge-mapping.json", "gate1-report.json"],
                "deliverables": ["linker-report.json"],
                "canvas_allowed": False,
                "requires_approval": True,
                "terminal": False,
            },
            {
                "id": "gate2_linker",
                "stage": STAGES[4],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate2-linker-audit"},
                "depends_on": ["linker_import"],
                "inputs": ["linker-report.json"],
                "deliverables": ["gate2-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "curator_govern",
                "stage": STAGES[5],
                "agent": "mathmap-curator-agent",
                "capability": "backlink-sync",
                "source_scope": {**scope, "slice": "vault-governance"},
                "depends_on": ["gate2_linker"],
                "inputs": ["gate2-report.json"],
                "deliverables": ["curator-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
            {
                "id": "gate3_final",
                "stage": STAGES[6],
                "agent": "mathmap-pipeline-orchestrator",
                "capability": "gate-audit",
                "source_scope": {**scope, "slice": "gate3-final-audit"},
                "depends_on": ["curator_govern"],
                "inputs": ["curator-report.json"],
                "deliverables": ["gate3-report.json"],
                "canvas_allowed": False,
                "terminal": False,
            },
        ]
    return validate_task_graph(tasks, canvas_eligible=canvas_eligible)


DEFAULT_AUXILIARY_ATOM_PLAN = {
    "解题思路": {
        "dir_name": "解题思路",
        "prefix": "T",
        "cues": ["学审题", "两头凑思维模型", "结构化思维解题", "思路点拨", "解题思维", "思路分析", "分析"],
        "role": "独立原子层：记录题干拆解、思维模型与破题入口",
    },
    "总结方法": {
        "dir_name": "总结方法",
        "prefix": "M",
        "cues": ["解题通法", "方法归纳", "归纳总结", "规律总结", "解析比较", "一题多解", "方法帮"],
        "role": "独立原子层：提炼通解通法、多解对比与题型方法模型",
    },
    "反思知识点": {
        "dir_name": "反思知识点",
        "prefix": "R",
        "cues": ["名师点评", "点评", "易错警示", "【易错点】", "【反思】", "【总结】", "特别提醒"],
        "role": "独立原子层：沉淀解后点评、易错警示与前置知识点关联",
    },
    "类似题目": {
        "dir_name": "类似题目",
        "prefix": "S",
        "cues": ["母题探源", "真题探源", "提分探源", "命题探源", "教材改编", "教材链接", "变式"],
        "role": "独立原子层：溯源母题/真题/教材原题并互链同类变式",
    },
}


def scan_pdf_printed_page_gaps(source: Path) -> dict[str, Any]:
    """Quick pre-OCR check on raw PDF page text/footers (falls back cleanly for scanned PDFs)."""
    if source.suffix.lower() != ".pdf" or not source.is_file():
        return {"checked": False, "requires_ocr_provenance": False, "missing_printed_pages": []}
    try:
        import fitz  # type: ignore

        text_pages = 0
        seq: list[tuple[int, int]] = []
        with fitz.open(source) as doc:
            total = len(doc)
            for idx, page in enumerate(doc, 1):
                txt = page.get_text("text").strip()
                if len(txt) >= 20:
                    text_pages += 1
                    tail = txt[-120:]
                    nums = [int(m) for m in re.findall(r"(?<!\d)0*(\d{1,4})(?!\d)", tail) if 1 <= int(m) <= 1500]
                    if not seq and 1 in nums:
                        seq.append((idx, 1))
                    elif seq:
                        prev = seq[-1][1]
                        valid = [n for n in nums if prev < n <= prev + 25]
                        if valid:
                            seq.append((idx, min(valid, key=lambda n: abs(n - (prev + 1)))))
        if text_pages < max(3, total // 10):
            return {
                "checked": True,
                "total_pdf_pages": total,
                "requires_ocr_provenance": True,
                "note": "源 PDF 为纯扫描图片型 PDF（无内嵌文本层），将在 MinerU OCR 后立即执行逐页印刷页码缺页审计。",
                "missing_printed_pages": [],
            }
        missing: list[int] = []
        for i in range(1, len(seq)):
            _, p1 = seq[i - 1]
            _, p2 = seq[i]
            if p2 > p1 + 1:
                missing.extend(range(p1 + 1, p2))
        return {
            "checked": True,
            "total_pdf_pages": total,
            "requires_ocr_provenance": False,
            "missing_printed_pages": missing,
        }
    except Exception:
        return {"checked": False, "requires_ocr_provenance": True, "missing_printed_pages": []}


def _build_execution_steps(triage: dict[str, Any], subject_cfg: dict[str, Any]) -> list[dict[str, str]]:
    mode = triage["collaboration_mode"]
    genre = triage["document_genre"]
    canvas_note = (
        f"生成单源 L1-L4 Canvas（总图 {subject_cfg['master_canvas']}）"
        if triage["dispatch_plan"]["canvas_eligible"]
        else "严格禁止生成任何 .canvas 文件"
    )
    if mode == "cooperative":
        return [
            {
                "step": "1. PDF MinerU 强制 OCR、页码连续性审计与 BBox 留痕",
                "agent": "question-type-graph-agent",
                "action": "按 <=50 页分片转写 PDF，保留 raw/provenance 块级 bbox 坐标，并核验源 PDF 印刷页码连续性与缺页清单。",
            },
            {
                "step": "2. BBox 左右双栏复原与题型/习题切割",
                "agent": "question-type-graph-agent",
                "action": "使用 layout_reflow.py 分离左栏知识流与右栏想一想/典例，保持「图解课标要点→必备知识解读」导图整体、知识点止步于「关键能力构建」、关键能力构建内按「题型」建小组织层并导出 qtg-to-chunks-handoff.json。",
            },
            {
                "step": "3. 协同知识点与四类辅助原子独立切分",
                "agent": "book-llmwiki-chunks-agent",
                "action": f"以 cooperative-hybrid 模式接收去交错知识流，提取 知识导图/知识点 原子，将每道题的 解题思路/总结方法/反思知识点/类似题目 独立成原子并清洗小节组织层（{canvas_note}）。",
            },
            {
                "step": "4. 联合质检与入库前审阅交付",
                "agent": "mathmap-pipeline-orchestrator",
                "action": "验证缺页审计记录、0 错位文本、0 断链、0 Canvas，产出 type-knowledge-mapping 与 knowledge-expansion-review 待人工审核后交 Linker。",
            },
        ]
    if genre == "paper-monograph":
        return [
            {
                "step": "1. 论文/专著全文 OCR 与结构树建模",
                "agent": "book-llmwiki-chunks-agent",
                "action": f"按学术论文/专著章节提取核心概念、定理/公式、证明脉络与引用关系（学科：{subject_cfg['display_name']}）。",
            },
            {
                "step": "2. Gate 1 验收与（可选）结构导图构建",
                "agent": "mathmap-pipeline-orchestrator",
                "action": f"校验概念/公式零漏提与 KaTeX 合规（{canvas_note}）。",
            },
        ]
    if genre == "textbook":
        return [
            {
                "step": "1. 教材四阶段原生语义切分与多轮 Gleaning",
                "agent": "book-llmwiki-chunks-agent",
                "action": f"切分 11 目录原子、课时串联与完整通读入口（学科：{subject_cfg['display_name']}），{canvas_note}。",
            },
            {
                "step": "2. Gate 1–Gate 3 质量门禁与融合入库",
                "agent": "mathmap-pipeline-orchestrator",
                "action": "通过十类缺陷门禁后交由 Linker/Curator 入库。",
            },
        ]
    if genre == "exam-paper":
        return [
            {
                "step": "1. 试卷切分与解答配对",
                "agent": "exam-paper-parser-agent",
                "action": f"切分试卷题干与独立解析，规范难度与标签（{canvas_note}）；在 staging 产出 `exam-paper-manifest.json` 与 `final-audit-report.json`，按 `output-contract.md` 写入试卷原子库（独立产出型，当前不自动转入 Linker/Curator 入库流）。",
            }
        ]
    return [
        {
            "step": "1. 习题与题型图谱切分",
            "agent": "question-type-graph-agent",
            "action": f"完成目录树、题型划分、原子 Q*/A1 匹配与终审审计（{canvas_note}）。",
        }
    ]


def build_processing_plan(
    source: Path,
    *,
    explicit_subject: str | None = None,
    force_route: str | None = None,
    approved: bool = False,
    intake: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify subject, genre, layout, and independent-vs-cooperative plan prior to execution."""
    triage = intake or triage_source(source, force_route=force_route, explicit_subject=explicit_subject)
    subj_key = triage["subject"]
    try:
        subj_cfg = subject_profile(subj_key)
    except Exception:
        subj_cfg = subject_profile("general_science")
        subj_key = triage["subject"]

    steps = _build_execution_steps(triage, subj_cfg)
    task_graph = _build_task_graph(triage, subj_cfg)
    printed_page_scan = scan_pdf_printed_page_gaps(source)
    section_blueprint = (
        [
            {"order": 1, "unit": "图解课标要点→必备知识解读", "role": "section_overview", "dir": ".", "note": "原图内嵌节导航"},
            {"order": 2, "unit": "必备知识解读→关键能力构建(之前)", "role": "knowledge_atoms", "dir": "知识点", "note": "每个知识点一个独立原子层，严格止步于关键能力构建之前"},
            {"order": 3, "unit": "关键能力构建及后续题型", "role": "question_type_suborganizers", "dir": "题型", "note": "每个题型为一个小组织层，不让解题通法等独立成空兄弟目录"},
            {"order": 4, "unit": "小节组织层笔记", "role": "section_organizer", "dir": ".", "note": "节导航按原序引用整份知识总结、方法和考试栏目，不创建知识串联"},
        ]
        if triage["document_genre"] == "workbook-hybrid"
        else []
    )
    return {
        "schema_version": "orchestrator-processing-plan/v2",
        "stage": "pre_execution_plan",
        "approval_status": "approved" if approved else "pending_review",
        "source_path": triage["source_path"],
        "file_kind": triage["file_kind"],
        "page_count": triage.get("page_count"),
        "subject": subj_key,
        "subject_code": subj_cfg["code"],
        "subject_display_name": subj_cfg["display_name"] if subj_key != "unknown" else "待看原图确认",
        "document_genre": triage["document_genre"],
        "collaboration_mode": triage["collaboration_mode"],
        "agents": {
            "primary": triage["dispatch_plan"]["stage1_upstream_agent"],
            "partner": triage["dispatch_plan"].get("stage1_partner_agent"),
            "linker": triage["dispatch_plan"]["stage3_linker_agent"],
            "curator": triage["dispatch_plan"]["stage5_curator_agent"],
        },
        "layout_strategy": {
            "multi_column_detected": triage["layout"]["multi_column_detected"],
            "bbox_column_reflow": triage["layout"]["recommended_bbox_reflow"],
        },
        "printed_page_audit_plan": {
            "enabled": triage["file_kind"] == ".pdf",
            "pre_scan": printed_page_scan,
            "post_ocr_provenance_check": "audit_printed_page_continuity",
        },
        "section_blueprint": section_blueprint,
        "auxiliary_atom_plan": {
            "enabled": triage["document_genre"] in {"workbook-hybrid", "exercise-only"},
            "categories": DEFAULT_AUXILIARY_ATOM_PLAN,
        },
        "canvas_policy": {
            "canvas_eligible": triage["dispatch_plan"]["canvas_eligible"],
            "target_master_canvas": subj_cfg["master_canvas"] if triage["dispatch_plan"]["canvas_eligible"] else None,
        },
        "steps": steps,
        "task_graph_schema": "orchestrator-task-graph/v1",
        "task_graph": task_graph,
        "triage": triage,
    }


def render_processing_plan_markdown(plan: dict[str, Any]) -> str:
    partner = plan["agents"].get("partner")
    collab_desc = (
        f"合作模式（`{plan['agents']['primary']}` + `{partner}`）"
        if plan["collaboration_mode"] == "cooperative" and partner
        else f"独立模式（`{plan['agents']['primary']}`）"
    )
    pre_scan = plan.get("printed_page_audit_plan", {}).get("pre_scan", {})
    if pre_scan.get("missing_printed_pages"):
        page_audit_desc = f"前置预检发现缺失印刷页：`{pre_scan['missing_printed_pages'][:20]}`（并在 MinerU provenance 后二次全量核验）"
    elif pre_scan.get("requires_ocr_provenance"):
        page_audit_desc = "纯扫描 PDF（无文本层），将在 MinerU OCR 后执行 `audit_printed_page_continuity` 全量缺页检测"
    else:
        page_audit_desc = "文本层连续，MinerU 后仍执行 provenance 页码连续性复核"

    lines = [
        f"# 文档前置处理计划 · {Path(plan['source_path']).name}",
        "",
        f"- **审批状态**：`{plan['approval_status']}`",
        f"- **识别学科**：{plan['subject_display_name']}（`{plan['subject']}` / `{plan['subject_code']}`）",
        f"- **文档体裁**：`{plan['document_genre']}`" + (f"（共 {plan['page_count']} 页）" if plan.get("page_count") else ""),
        f"- **Agent 调度模式**：{collab_desc}",
        f"- **双栏 BBox 复原**：`{plan['layout_strategy']['bbox_column_reflow']}`",
        f"- **源 PDF 缺页检测**：{page_audit_desc}",
        f"- **Canvas 策略**：`canvas_eligible={plan['canvas_policy']['canvas_eligible']}`"
        + (f"（总图 `{plan['canvas_policy']['target_master_canvas']}`）" if plan["canvas_policy"]["canvas_eligible"] else "（严禁生成任何 `.canvas`）"),
        "",
    ]
    if plan["document_genre"] in {"textbook", "exercise-only", "workbook-hybrid", "exam-paper"}:
        lines.extend(["先检查系列模板和首章差异，提交首个完整单元。首章获批后切全书，全书获批后归档系列规则。",
                      "数学入库目标为 Mathmap；按已审学科和资料路由选择其他目标。", ""])
    if plan.get("section_blueprint"):
        lines.extend(["## 教辅小节结构规划（按原书顺序）", ""])
        for item in plan["section_blueprint"]:
            lines.append(f"- **{item['order']}. {item['unit']}** → `{item['dir']}/`（{item['note']}）")
        lines.append("")
    aux_plan = plan.get("auxiliary_atom_plan", {})
    if aux_plan.get("enabled"):
        lines.extend(["## 每题教学辅助模块独立原子规划（与解答并列）", ""])
        for cat, spec in aux_plan.get("categories", {}).items():
            cues = "、".join(spec.get("cues", []))
            lines.append(f"- **`{cat}`**（目录 `{spec['dir_name']}/`，前缀 `{spec['prefix']}`）：{cues}")
        lines.append("")
    lines.extend(["## 执行步骤计划", ""])
    for s in plan["steps"]:
        lines.append(f"1. **{s['step']}**（负责：`{s['agent']}`）")
        lines.append(f"   - {s['action']}")
    if plan.get("task_graph"):
        lines.extend(["", "## 可执行任务图（DAG）", "", "| 任务 ID | 阶段 | Agent | 能力 | 依赖任务 | Canvas | 终止交付 |", "|---|---|---|---|---|---|---|"])
        for t in plan["task_graph"]:
            deps = ", ".join(t.get("depends_on") or []) or "-"
            lines.append(
                f"| `{t['id']}` | `{t['stage']}` | `{t['agent']}` | `{t['capability']}` | {deps} | `{t['canvas_allowed']}` | `{bool(t.get('terminal'))}` |"
            )
    lines.append("")
    return "\n".join(lines)


def write_processing_plan(plan: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "processing-plan.json"
    md_path = out_dir / "processing-plan.md"
    json_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_processing_plan_markdown(plan), encoding="utf-8")
    return json_path, md_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--subject", help="Explicit subject key (math, physics, chemistry, biology, general_science)")
    parser.add_argument("--force-route", help="Optional explicit route override")
    parser.add_argument("--approve", action="store_true", help="Mark plan approved immediately")
    args = parser.parse_args(argv)

    plan = build_processing_plan(
        args.source,
        explicit_subject=args.subject,
        force_route=args.force_route,
        approved=bool(args.approve),
    )
    json_path, md_path = write_processing_plan(plan, args.run_dir.expanduser().resolve())
    print(json.dumps({
        "status": plan["approval_status"],
        "subject": plan["subject"],
        "document_genre": plan["document_genre"],
        "collaboration_mode": plan["collaboration_mode"],
        "primary_agent": plan["agents"]["primary"],
        "partner_agent": plan["agents"].get("partner"),
        "canvas_eligible": plan["canvas_policy"]["canvas_eligible"],
        "plan_json": str(json_path),
        "plan_md": str(md_path),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
