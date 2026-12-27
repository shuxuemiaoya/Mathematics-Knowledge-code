#!/usr/bin/env python3
"""Book-type profile adapter & frequent-column auto-promoter for Book Cardification.

Aligns directly with `mathmap-pipeline-orchestrator` (`processing-plan.json` / `document_genre`
/ `knowledge_profile.kind`) so cardification behavior adapts cleanly by book type while
supporting open, content-driven categories and custom YAML properties.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from common import read_json, sanitize_filename

DEEP_UNDERSTANDING_COLUMNS = {
    "深度剖析",
    "深度解读",
    "本质剖析",
    "本质探究",
    "核心辨析",
    "重难剖析",
    "深层理解",
    "二次理解",
    "思维深化",
}

KNOWLEDGE_MAP_TITLE_RE = re.compile(r"(知识图谱|知识导图|思维导图|全章导图|知识结构图|知识网络)")


@dataclass(frozen=True)
class BookTypeProfile:
    book_type: str
    display_name: str
    extract_derived: bool
    keep_tips: bool
    allow_lesson_chain: bool
    allow_canvas: bool
    auto_promote_frequent_columns: bool
    min_column_promotion_count: int
    default_knowledge_props: dict[str, Any] = field(default_factory=dict)
    vlm_guidance: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PROFILES: dict[str, BookTypeProfile] = {
    "summary-checklist": BookTypeProfile(
        book_type="summary-checklist",
        display_name="总结性知识清单 / 公式手册",
        extract_derived=False,
        keep_tips=True,
        allow_lesson_chain=False,
        allow_canvas=False,
        auto_promote_frequent_columns=True,
        min_column_promotion_count=3,
        default_knowledge_props={"来源类型": "总结"},
        vlm_guidance=(
            "本书属于【总结性知识清单/手册】类别：不生成知识串联，不额外拆分衍生概念/公式/重点卡，严禁生成 Canvas。"
            "主干知识块统一归入 `知识点`；页面上的知识图谱/思维导图直接标为 `knowledge_map`（归入 `知识图谱/`，属性为知识图谱）；"
            "保留 `小提示`（温馨提示/知识补充/易错警示/解题技法等）；若书中大量出现「深度剖析」等深度解读栏目，标为 `deep_understanding`（归入 `二次理解/`）；"
            "鼓励根据本书独特内容自主定义新分类（`folder`/`kind`）及实用属性（`custom_properties`，如星级、原栏目、覆盖范围等）。"
        ),
    ),
    "textbook": BookTypeProfile(
        book_type="textbook",
        display_name="正式教材 / 课本",
        extract_derived=True,
        keep_tips=True,
        allow_lesson_chain=False,
        allow_canvas=False,
        auto_promote_frequent_columns=True,
        min_column_promotion_count=3,
        default_knowledge_props={"来源类型": "教材讲解"},
        vlm_guidance=(
            "本书属于【正式教材】类别：按原书页面视觉块切分 `知识点`、`问题袋`（情境引入/思考/探究）、`小提示`、`约定与规定`、`趣味知识`、`知识图谱`、`二次理解`、`习题/解析`，"
            "并同步提炼衍生 `概念`/`公式`/`重点` 卡。允许根据教材特有栏目（如实验探究、信息技术应用）自定义新分类与属性。"
        ),
    ),
    "workbook-hybrid": BookTypeProfile(
        book_type="workbook-hybrid",
        display_name="同步教辅 / 讲义（知识+题型混合）",
        extract_derived=False,
        keep_tips=True,
        allow_lesson_chain=False,
        allow_canvas=False,
        auto_promote_frequent_columns=True,
        min_column_promotion_count=3,
        default_knowledge_props={"来源类型": "教辅归纳"},
        vlm_guidance=(
            "本书属于【同步教辅/讲义】类别：默认不强拆衍生概念/公式/重点卡，重点保留 `知识点`、`二次理解`（高频深度剖析/重难突破）、"
            "`小提示`（方法技巧/易错点拨）、`知识图谱`、`习题/解析`（含例题与变式），并允许为教辅特色栏目自定义新分类与属性。"
        ),
    ),
    "exercise-exam": BookTypeProfile(
        book_type="exercise-exam",
        display_name="刷题库 / 试卷集",
        extract_derived=False,
        keep_tips=True,
        allow_lesson_chain=False,
        allow_canvas=False,
        auto_promote_frequent_columns=False,
        min_column_promotion_count=5,
        default_knowledge_props={},
        vlm_guidance=(
            "本书属于【刷题库/试卷】类别：聚焦 `习题` 与绑定 `解析` 切分，保留少量审题/易错 `小提示`，不拆概念/公式/重点，不建 Canvas。"
        ),
    ),
    "monograph": BookTypeProfile(
        book_type="monograph",
        display_name="数学专著 / 科研论文",
        extract_derived=False,
        keep_tips=True,
        allow_lesson_chain=False,
        allow_canvas=False,
        auto_promote_frequent_columns=True,
        min_column_promotion_count=3,
        default_knowledge_props={"来源类型": "专著论述"},
        vlm_guidance=(
            "本书属于【专著/论文】类别：充分尊重内容本身结构，自由定义适合本书的分类与属性（如定理证明、引理、案例分析、知识图谱、二次理解等）。"
        ),
    ),
}


def resolve_book_profile(
    *,
    book_type: str | None = None,
    processing_plan_path: Path | None = None,
    book_title: str = "",
    source_label: str = "",
) -> tuple[BookTypeProfile, dict[str, Any]]:
    """Resolve BookTypeProfile from orchestrator processing-plan.json, CLI override, or title heuristics."""
    meta: dict[str, Any] = {"source": "default"}

    # 1. Explicit non-auto CLI override wins
    if book_type and book_type.strip().lower() not in {"", "auto"}:
        key = book_type.strip().lower()
        aliases = {
            "summary": "summary-checklist",
            "formula-summary": "summary-checklist",
            "checklist": "summary-checklist",
            "knowledge-checklist": "summary-checklist",
            "paper-monograph": "monograph",
            "exercise-only": "exercise-exam",
            "exam-paper": "exercise-exam",
        }
        key = aliases.get(key, key)
        if key not in PROFILES:
            raise ValueError(f"Unknown book_type `{book_type}`. Valid: {sorted(PROFILES.keys())}")
        meta["source"] = "cli"
        return PROFILES[key], meta

    # 2. Orchestrator `processing-plan.json` (Stage -1/0 triage)
    if processing_plan_path and processing_plan_path.exists():
        plan = read_json(processing_plan_path)
        genre = str(plan.get("document_genre") or "").strip().lower()
        subtype = str(plan.get("document_subtype") or "").strip().lower()
        k_kind = str((plan.get("knowledge_profile") or {}).get("kind") or "").strip().lower()
        ex_org = str((plan.get("question_profile") or {}).get("exercise_organization") or "").strip().lower()
        meta = {
            "source": "orchestrator-processing-plan",
            "processing_plan": str(processing_plan_path),
            "orchestrator_document_genre": genre,
            "orchestrator_document_subtype": subtype,
            "orchestrator_knowledge_kind": k_kind,
            "orchestrator_exercise_organization": ex_org,
        }
        if genre in {"summary-knowledge", "summary-checklist", "formula-summary"}:
            return PROFILES["summary-checklist"], meta
        if genre == "workbook-hybrid":
            if ex_org in {"by_question_type", "by_chapter"} or (not ex_org and k_kind != "summary"):
                return PROFILES["workbook-hybrid"], meta
            if k_kind == "summary":
                return PROFILES["summary-checklist"], meta
            return PROFILES["workbook-hybrid"], meta
        if k_kind == "summary":
            return PROFILES["summary-checklist"], meta
        if genre == "textbook":
            return PROFILES["textbook"], meta
        if genre in {"exercise-only", "exam-paper"}:
            return PROFILES["exercise-exam"], meta
        if genre == "paper-monograph":
            return PROFILES["monograph"], meta

    # 3. Title/source heuristic fallback
    joined = f"{book_title} {source_label}"
    if any(kw in joined for kw in ("知识清单", "公式总结", "公式手册", "基础知识手册", "速记", "必背清单", "考点清单")):
        meta = {"source": "title-heuristic", "matched": "summary-checklist"}
        return PROFILES["summary-checklist"], meta
    if any(kw in joined for kw in ("试卷", "真题", "模拟卷", "同步练习", "必刷题", "小题狂练")):
        meta = {"source": "title-heuristic", "matched": "exercise-exam"}
        return PROFILES["exercise-exam"], meta
    if any(kw in joined for kw in ("教材帮", "步步高", "一遍过", "讲义", "全解", "导学案", "创新设计")):
        meta = {"source": "title-heuristic", "matched": "workbook-hybrid"}
        return PROFILES["workbook-hybrid"], meta
    if any(kw in joined for kw in ("教科书", "电子课本", "课本", "教材")):
        meta = {"source": "title-heuristic", "matched": "textbook"}
        return PROFILES["textbook"], meta

    meta = {"source": "default-fallback"}
    return PROFILES["workbook-hybrid"], meta


def _infer_knowledge_nature(blk: dict[str, Any]) -> str:
    """Infer fine-grained `知识属性` (概念/性质/公式/方法) when not explicitly set by VLM."""
    cprops = blk.get("custom_properties") or {}
    existing = str(cprops.get("知识属性") or "").strip()
    if existing in {"概念", "性质", "公式", "方法"}:
        return existing
    title = str(blk.get("title") or "")
    obj = str(blk.get("learning_objective") or "")
    text = f"{title} {obj}"
    if any(k in text for k in ("公式", "定律", "容斥原理", "个数")):
        return "公式"
    if any(k in text for k in ("方法", "步骤", "求参数", "应用", "判断", "证明", "探求", "问题")):
        return "方法"
    if any(k in text for k in ("性质", "特征", "特性", "关系", "分类")):
        return "性质"
    return "概念"
def _is_knowledge_map_block(blk: dict[str, Any]) -> bool:
    if blk.get("block_type") == "knowledge_map":
        return True
    if blk.get("block_type") != "knowledge":
        return False
    title = str(blk.get("title") or "")
    figs = blk.get("figures") or []
    fig_types = {str(f.get("figure_type") or "").lower() for f in figs}
    if KNOWLEDGE_MAP_TITLE_RE.search(title) and (figs or "mindmap" in fig_types):
        return True
    if "mindmap" in fig_types and len(figs) == 1:
        return True
    return False


def apply_adaptive_classification(
    stitched_blocks: list[dict[str, Any]],
    profile: BookTypeProfile,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Apply book-profile rules: detect knowledge maps & auto-promote frequent feature columns.

    Mutates copies cleanly and returns `(updated_blocks, adaptation_report)`.
    """
    updated = [dict(b) for b in stitched_blocks]

    # Count source columns / categories across tip/custom/deep_understanding blocks
    col_counter: Counter[str] = Counter()
    for blk in updated:
        col = str(blk.get("source_column") or blk.get("category") or "").strip()
        if col and blk.get("block_type") in {"tip", "deep_understanding", "custom"}:
            col_counter[col] += 1

    promoted_columns: dict[str, dict[str, Any]] = {}
    deep_cols_promoted: set[str] = set()
    if profile.auto_promote_frequent_columns:
        for col, cnt in col_counter.items():
            if col in DEEP_UNDERSTANDING_COLUMNS and cnt >= profile.min_column_promotion_count:
                deep_cols_promoted.add(col)
                promoted_columns[col] = {
                    "count": cnt,
                    "promoted_to_block_type": "deep_understanding",
                    "promoted_to_folder": "二次理解",
                    "promoted_to_kind": "deep_understanding",
                    "reason": f"栏目「{col}」在本书高频出现（{cnt} 次 >= {profile.min_column_promotion_count}），自动升格为独立分类「二次理解」。",
                }

    knowledge_maps_detected = 0
    deep_promoted_blocks = 0
    custom_categories_seen: dict[str, dict[str, Any]] = {}

    for blk in updated:
        btype = str(blk.get("block_type") or "")

        # 1. Knowledge map detection -> independent `知识图谱/` category with `kind: "知识图谱"`
        if _is_knowledge_map_block(blk):
            blk["block_type"] = "knowledge_map"
            blk.setdefault("folder", "知识图谱")
            blk.setdefault("file_prefix", "知识图谱-")
            blk.setdefault("kind", "知识图谱")
            cprops = dict(blk.get("custom_properties") or {})
            cprops.setdefault("类型", "知识图谱")
            blk["custom_properties"] = cprops
            knowledge_maps_detected += 1
            continue

        # 2. Frequent deep-understanding column promotion (e.g., 深度剖析 -> 二次理解)
        col = str(blk.get("source_column") or blk.get("category") or "").strip()
        if btype == "deep_understanding" or (btype == "tip" and col in deep_cols_promoted):
            blk["block_type"] = "deep_understanding"
            if col:
                blk["source_column"] = col
            blk["category"] = "二次理解"
            deep_promoted_blocks += 1
            continue

        # 2.5 Usage method blocks: preserve explicit usage_method and track counts
        if btype == "usage_method":
            blk.setdefault("folder", "使用方法")
            blk.setdefault("file_prefix", "使用方法-")
            blk.setdefault("kind", "使用方法")
            continue

        # 3. Default knowledge properties from book profile (e.g., 来源类型: "总结") + fine-grained 知识属性
        if btype == "knowledge":
            cprops = dict(blk.get("custom_properties") or {})
            for k, v in profile.default_knowledge_props.items():
                cprops.setdefault(k, v)
            cprops["知识属性"] = _infer_knowledge_nature(blk)
            blk["custom_properties"] = cprops

        # 4. Track open custom categories declared directly by VLM
        if btype not in {
            "heading",
            "ignore",
            "knowledge",
            "usage_method",
            "deep_understanding",
            "knowledge_map",
            "problem",
            "tip",
            "convention",
            "fun_knowledge",
            "concept",
            "formula",
            "focus",
            "question",
            "answer",
        }:
            folder = sanitize_filename(str(blk.get("folder") or blk.get("kind") or btype), max_len=30)
            kind = str(blk.get("kind") or folder).strip()
            custom_categories_seen[folder] = {"block_type": btype, "folder": folder, "kind": kind}

    report = {
        "book_type": profile.book_type,
        "display_name": profile.display_name,
        "column_frequencies": dict(col_counter),
        "promoted_columns": promoted_columns,
        "knowledge_maps_detected": knowledge_maps_detected,
        "deep_understanding_blocks": deep_promoted_blocks,
        "custom_categories": list(custom_categories_seen.values()),
    }
    return updated, report
