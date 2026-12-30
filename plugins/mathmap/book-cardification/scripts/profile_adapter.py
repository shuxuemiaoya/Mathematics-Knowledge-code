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
    "剖析",
    "深度解读",
    "深度点拨",
    "深化理解",
    "本质剖析",
    "本质探究",
    "核心辨析",
    "重难剖析",
    "深层理解",
    "二次理解",
    "思维深化",
}

CONCEPT_DISTINCTION_COLUMNS = {
    "概念辨析",
    "知识辨析",
    "易混辨析",
    "易错辨析",
    "概念区分",
}

SEMANTIC_COLUMN_GROUPS: dict[str, dict[str, Any]] = {
    "deep_understanding": {
        "display_name": "二次理解",
        "promote_to_block_type": "deep_understanding",
        "promote_to_folder": "二次理解",
        "promote_to_kind": "deep_understanding",
        "canonical_category": "二次理解",
        "aliases": DEEP_UNDERSTANDING_COLUMNS,
    },
    "concept_distinction": {
        "display_name": "概念辨析",
        "promote_to_block_type": None,
        "promote_to_folder": "小提示",
        "promote_to_kind": "tip",
        "canonical_category": "概念辨析",
        "aliases": CONCEPT_DISTINCTION_COLUMNS,
    },
}


def _match_semantic_column_group(col: str) -> str | None:
    cleaned = str(col or "").strip()
    if not cleaned:
        return None
    for group_key, spec in SEMANTIC_COLUMN_GROUPS.items():
        if cleaned in spec["aliases"]:
            return group_key
    return None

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
    knowledge_role: str = "explanatory"  # "explanatory" | "summary" | "none"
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
        knowledge_role="summary",
        default_knowledge_props={"来源类型": "总结"},
        vlm_guidance=(
            "本书属于【总结性知识清单/手册】类别：不生成知识串联，不额外拆分衍生概念/公式/重点卡，严禁生成 Canvas。"
            "主干知识块统一归入 `总结性知识点/`（入库前对齐并链接至 `讲解性知识点/`）；页面上的知识图谱/思维导图直接标为 `knowledge_map`（归入 `知识图谱/`，属性为知识图谱）；"
            "保留 `小提示`（温馨提示/知识补充/易错警示/解题技法等）；若书中大量出现「深度剖析」等深度解读栏目，标为 `deep_understanding`（归入 `二次理解/`）；"
            "鼓励根据本书独特内容自主定义新分类（`folder`/`kind`）及实用属性（`custom_properties`，如星级、原栏目、覆盖范围等）。"
        ),
    ),
    "textbook": BookTypeProfile(
        book_type="textbook",
        display_name="正式教材 / 课本",
        extract_derived=True,
        keep_tips=True,
        allow_lesson_chain=True,
        allow_canvas=True,
        auto_promote_frequent_columns=True,
        min_column_promotion_count=3,
        knowledge_role="explanatory",
        default_knowledge_props={"来源类型": "教材讲解"},
        vlm_guidance=(
            "本书属于【正式教材】类别：按原书页面视觉块切分 `讲解性知识点`、`约定与规定`、`小提示`、`二次理解`（有实质概念辨析/本质解读时）、"
            "`问题袋`（保留原书栏目名如 `观察·思考`/`尝试·思考`/`情境引入`，小节开头引导语标 `placement: section-intro`，禁叠加 `问题-` 双前缀）、"
            "`趣味知识`、`知识图谱`、`习题/解析`（严格区分带解答例题 `question_role: worked-example` 与随堂练习/习题/复习题 `question_role: exercise`；"
            "若例题真正引出后继独立知识讲解，用 `motivates_block_ids` 声明 `引出知识点`，切勿把例题内部求解复制为 K；允许零 K 例题主导课时），"
            "并同步提炼衍生 `概念`/`公式`/`重点` 及明确教材约定的 `derived_conventions`（正文与例题/解析角标脚注可用 `inline_anchors` 安全内链）；"
            "严守 D1（解析尾界不吞并后续思考/新例题）与 D5（`思考`/`探究`/`观察` 活动不倒灌入知识点）；"
            "阅读栏目（如 `阅读与思考`）整篇保留（`presentation: whole-source`），严禁拆成片段拼装；"
            "同时按练习闭合与教学目标为教学块标注 `lesson_title`（练习闭合后新目标必须独立建课时），"
            "以产出 `知识串联/`、`组织层/`、`题型/按章节分类/` 及单源教材 L1–L4 Canvas（`canvas/`，拓展与小结单元禁建三/四层 Canvas）。"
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
        knowledge_role="summary",
        default_knowledge_props={"来源类型": "教辅归纳"},
        vlm_guidance=(
            "本书属于【同步教辅/讲义】类别：默认不强拆衍生概念/公式/重点卡，重点保留 `总结性知识点`、`二次理解`（高频深度剖析/重难突破）、"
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
        knowledge_role="none",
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
        knowledge_role="explanatory",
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


def load_series_template(
    series_template_path: Path | None = None,
    *,
    vault_dir: Path | None = None,
    subject: str = "math",
    book_type: str = "textbook",
    book_title: str = "",
    source_label: str = "",
) -> dict[str, Any] | None:
    """Load a reusable series template JSON explicitly or by matching `.mathmap-series/<subject>/<book_type>/*.json`."""
    if series_template_path is not None:
        tp = Path(series_template_path).expanduser().resolve()
        if not tp.is_file():
            raise FileNotFoundError(f"Series template not found: {tp}")
        data = read_json(tp)
        data["_template_path"] = str(tp)
        return data

    if vault_dir is None:
        return None
    series_dir = Path(vault_dir).expanduser().resolve() / ".mathmap-series" / subject / book_type
    if not series_dir.is_dir():
        return None

    joined = f"{book_title} {source_label}"
    best_match: tuple[int, dict[str, Any]] | None = None
    for cand in sorted(series_dir.glob("*.json")):
        try:
            data = read_json(cand)
        except Exception:
            continue
        keywords = [str(k).strip() for k in (data.get("match_keywords") or []) if str(k).strip()]
        if not keywords:
            continue
        hits = sum(1 for kw in keywords if kw in joined)
        if hits > 0 and (best_match is None or hits > best_match[0]):
            data["_template_path"] = str(cand.resolve())
            best_match = (hits, data)
    return best_match[1] if best_match else None


def apply_series_template(
    profile: BookTypeProfile,
    template: dict[str, Any] | None,
) -> tuple[BookTypeProfile, dict[str, Any] | None]:
    """Overlay reusable series-template guidance onto a BookTypeProfile without mutating global PROFILES."""
    if not template:
        return profile, None
    appendix = str(template.get("vlm_guidance_appendix") or "").strip()
    updated_guidance = f"{profile.vlm_guidance}\n{appendix}".strip() if appendix else profile.vlm_guidance
    updated = BookTypeProfile(
        book_type=profile.book_type,
        display_name=profile.display_name,
        extract_derived=profile.extract_derived,
        keep_tips=profile.keep_tips,
        allow_lesson_chain=profile.allow_lesson_chain,
        allow_canvas=profile.allow_canvas,
        auto_promote_frequent_columns=profile.auto_promote_frequent_columns,
        min_column_promotion_count=profile.min_column_promotion_count,
        knowledge_role=profile.knowledge_role,
        default_knowledge_props=dict(profile.default_knowledge_props),
        vlm_guidance=updated_guidance,
    )
    meta = {
        "template_id": template.get("template_id"),
        "series_name": template.get("series_name"),
        "schema_version": template.get("schema_version"),
        "template_path": template.get("_template_path"),
        "system_name_pattern": template.get("system_name_pattern"),
    }
    return updated, meta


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

    # Count source columns / categories across tip/deep_understanding/custom blocks
    # and aggregate synonymous columns into semantic groups for joint promotion.
    col_counter: Counter[str] = Counter()
    group_counter: Counter[str] = Counter()
    group_members: dict[str, Counter[str]] = {}
    for blk in updated:
        col = str(blk.get("source_column") or blk.get("category") or "").strip()
        if col and blk.get("block_type") in {"tip", "deep_understanding", "custom"}:
            col_counter[col] += 1
            gkey = _match_semantic_column_group(col)
            if gkey:
                group_counter[gkey] += 1
                group_members.setdefault(gkey, Counter())[col] += 1

    promoted_columns: dict[str, dict[str, Any]] = {}
    semantic_group_report: dict[str, dict[str, Any]] = {}
    deep_cols_promoted: set[str] = set()
    for gkey, total_cnt in group_counter.items():
        spec = SEMANTIC_COLUMN_GROUPS[gkey]
        members_dict = dict(group_members.get(gkey, {}))
        promoted = False
        if (
            profile.auto_promote_frequent_columns
            and spec.get("promote_to_block_type") == "deep_understanding"
            and total_cnt >= profile.min_column_promotion_count
        ):
            promoted = True
            for raw_col, raw_cnt in members_dict.items():
                deep_cols_promoted.add(raw_col)
                promoted_columns[raw_col] = {
                    "count": raw_cnt,
                    "semantic_group": gkey,
                    "group_total_count": total_cnt,
                    "promoted_to_block_type": "deep_understanding",
                    "promoted_to_folder": "二次理解",
                    "promoted_to_kind": "deep_understanding",
                    "reason": (
                        f"栏目「{raw_col}」归属同义语义组「{spec['display_name']}」"
                        f"（本组累计 {total_cnt} 次 >= {profile.min_column_promotion_count}），"
                        f"自动升格为独立分类「二次理解」。"
                    ),
                }
        semantic_group_report[gkey] = {
            "display_name": spec["display_name"],
            "total_count": total_cnt,
            "raw_columns": members_dict,
            "promoted": promoted,
            "canonical_category": spec["canonical_category"],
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

        # 2. Frequent deep-understanding column promotion (e.g., 深度剖析/剖析/深度解读 -> 二次理解)
        col = str(blk.get("source_column") or blk.get("category") or "").strip()
        if btype == "deep_understanding" or (btype in {"tip", "custom"} and col in deep_cols_promoted):
            blk["block_type"] = "deep_understanding"
            if col:
                blk["source_column"] = col
            blk["category"] = "二次理解"
            deep_promoted_blocks += 1
            continue

        # 2.2 Normalize non-promoted semantic synonym categories (e.g. 知识辨析/易混辨析 -> 概念辨析)
        if btype == "tip" and col:
            gkey = _match_semantic_column_group(col)
            if gkey and SEMANTIC_COLUMN_GROUPS[gkey].get("promote_to_block_type") is None:
                blk.setdefault("source_column", col)
                blk["category"] = SEMANTIC_COLUMN_GROUPS[gkey]["canonical_category"]

        # 2.5 Usage method blocks: preserve explicit usage_method and track counts
        if btype == "usage_method":
            blk.setdefault("folder", "使用方法")
            blk.setdefault("file_prefix", "使用方法-")
            blk.setdefault("kind", "使用方法")
            continue

        # 3. Default knowledge properties from book profile (e.g., 来源类型: "总结") + fine-grained 知识属性
        #    and split explanatory (`knowledge` -> `讲解性知识点/`) vs summary (`summary_knowledge` -> `总结性知识点/`)
        if btype in {"knowledge", "summary_knowledge"}:
            cprops = dict(blk.get("custom_properties") or {})
            for k, v in profile.default_knowledge_props.items():
                cprops.setdefault(k, v)
            cprops["知识属性"] = _infer_knowledge_nature(blk)
            blk["custom_properties"] = cprops
            explicit_role = str(blk.get("knowledge_role") or "").strip().lower()
            if (btype == "summary_knowledge" or (profile.knowledge_role == "summary" and explicit_role != "explanatory")) and not blk.get("folder"):
                blk["block_type"] = "summary_knowledge"
                btype = "summary_knowledge"

        # 4. Track open custom categories declared directly by VLM
        if btype not in {
            "heading",
            "ignore",
            "knowledge",
            "summary_knowledge",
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
        "semantic_column_groups": semantic_group_report,
        "promoted_columns": promoted_columns,
        "knowledge_maps_detected": knowledge_maps_detected,
        "deep_understanding_blocks": deep_promoted_blocks,
        "custom_categories": list(custom_categories_seen.values()),
    }
    return updated, report
