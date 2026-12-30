#!/usr/bin/env python3
"""Read-only schema & filename auditor for Mathmap (Module 4: mathmap-schema-normalizer).

Audits:
1. Exercise & solution filenames and Q<->A linkage (`Q<3><9>.md` <-> `A<3><9>-<2>.md`),
   flagging duplicate/typo answer files (e.g. stem != yaml id) and orphans.
2. Six atom/canvas naming prefixes:
   - `知识点/` -> `知识点-<name>.md`
   - `小提示/` -> `小提示-<name>.md`
   - `约定与规定/` -> `约定-<name>.md` (accepts existing `约定-` or `约定与规定-`)
   - `概念或公式/` -> `概念-<name>.md` / `公式-<name>.md` / `重点-<name>.md`
   - `问题袋/` -> `<source_activity_prefix>-<name>.md` (source-driven; colon->hyphen normalization; never double-prefixes)
   - `canvas/` -> `canvas-<name>.canvas` (root `mathmap.canvas` preserved)
   - Explicitly protects `题型/` and `知识串联/` tree naming.
3. Static YAML frontmatter hygiene (strictly orthogonal to Module 3's managed backlinks:
   `被引用`, `被题型引用`, `被画布引用` are never altered or removed).
4. Destination collision detection before any write.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import curator_core as cc
from subject_profiles import master_canvas_rel

QUESTION_STEM_RE = re.compile(r"^Q(\d{3})(\d{9})$")
ANSWER_V2_STEM_RE = re.compile(r"^A(\d{3})(\d{9})-(\d{2})$")
ANSWER_LEGACY_STEM_RE = re.compile(r"^A(\d{3})(\d{9})$")

# Longest-first source activity labels for `问题袋/`
PROBLEM_SOURCE_PREFIXES: tuple[str, ...] = (
    "阅读与思考",
    "文献阅读与数学写作",
    "综合与实践",
    "回顾与思考",
    "思考·交流",
    "尝试·思考",
    "尝试·交流",
    "观察·思考",
    "操作·思考",
    "观察·交流",
    "操作·交流",
    "回顾·反思",
    "观察·发现",
    "观察·探索",
    "情境引入",
    "情景引入",
    "情境探究",
    "问题探究",
    "实验探究",
    "探究导入",
    "尝试探索",
    "归纳探索",
    "回顾反思",
    "学习印记",
    "动手操作",
    "合作交流",
    "阅读·思考",
    "想一想",
    "做一做",
    "议一议",
    "试一试",
    "读一读",
    "猜一猜",
    "思考",
    "探究",
    "观察",
    "问题",
)

_PFX_ALT = "|".join(re.escape(p) for p in PROBLEM_SOURCE_PREFIXES)
PROBLEM_VALID_HYPHEN_RE = re.compile(rf"^({_PFX_ALT})(?:（\d+）)?-(.+)$")
PROBLEM_COLON_RE = re.compile(rf"^({_PFX_ALT}(?:（\d+）)?)[：:]\s*(.+)$")
PROBLEM_CALLOUT_RE = re.compile(r"^>\s*\[!question\]\s*(.+?)\s*$", re.M)
PROBLEM_FIRSTLINE_TAG_RE = re.compile(
    rf"^(?:>\s*)?({_PFX_ALT})(?:[0-9０-９]*)(?:\s*$|[：:\s]+)"
)

# High-confidence formula indicators for `概念或公式/`
FORMULA_STRONG_RE = re.compile(
    r"(?:公式|恒等式|展开式|关系式|表达式|求导法则|运算法则|换底公式|诱导公式|倍角公式|半角公式|和差化积|积化和差|通项|前n项和)"
)
CONCEPT_STRONG_RE = re.compile(
    r"(?:概念|定义|含义|意义|分类|坐标系|表示法|基本要素|区间|集合|空集|子集|交集|并集|补集|命题|量词|充要条件|充分条件|必要条件|函数|单调性|奇偶性|周期性|零点|象限|弧度|向量|数列|样本|事件|概率|方差|标准差|中位数|众数|平均数|对称性|截距|倾斜角|斜率|渐近线|离心率|焦点|准线|顶点|轴|圆心|半径|弦|弧|角|三角形|四边形|多边形|平行四边形|矩形|菱形|正方形|梯形|圆|棱柱|棱锥|棱台|圆柱|圆锥|圆台|球)"
)
BORDERLINE_CF_RE = re.compile(
    r"(?:定理|性质|判定|法则|规律|原则|步骤|方法|条件|方程|不等式|关系|换算|结论)"
)

# Static YAML schemas per container (strictly excluding Module 3 MANAGED_BACKLINK_KEYS)
STATIC_SCHEMAS: dict[str, dict[str, Any]] = {
    "知识点": {
        "expected_kind": "knowledge",
        "required": ["id", "kind", "title", "knowledge_number", "learning_objective"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "knowledge_number",
            "knowledge_role",
            "status",
            "learning_objective",
            "先修知识",
            "来源讲解",
            "来源总结",
            "来源总结（拓展）",
            "约定与规定",
            "小提示",
            "二次理解",
            "使用方法",
            "知识图谱",
            "实验",
            "物理模型",
            "知识属性",
            "knowledge_refinement",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "所属组织", "来源"},
    },
    "讲解性知识点": {
        "expected_kind": "knowledge",
        "required": ["id", "kind", "title", "knowledge_number", "learning_objective"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "knowledge_number",
            "knowledge_role",
            "status",
            "learning_objective",
            "先修知识",
            "来源讲解",
            "来源总结",
            "来源总结（拓展）",
            "约定与规定",
            "小提示",
            "二次理解",
            "使用方法",
            "知识图谱",
            "实验",
            "物理模型",
            "知识属性",
            "knowledge_refinement",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "所属组织", "来源"},
    },
    "讲解性知识点/多源讲解": {
        "expected_kind": "source_explanation",
        "required": ["id", "kind", "title", "explains", "来源"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "explains",
            "focus",
            "来源",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source_files", "source_node_keys", "canvas"},
    },
    "总结性知识点": {
        "expected_kind": "summary_knowledge",
        "required": ["id", "kind", "title", "来源"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "所属小节",
            "知识属性",
            "来源类型",
            "learning_objective",
            "summarizes",
            "summarizes_extension",
            "约定与规定",
            "小提示",
            "二次理解",
            "使用方法",
            "趣味知识",
            "来源",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "所属组织", "canvas"},
    },
    "使用方法": {
        "expected_kind": "使用方法",
        "required": ["id", "kind", "title", "来源"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "所属小节",
            "原栏目",
            "类别",
            "应用知识点",
            "tags",
            "来源",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "canvas"},
    },
    "二次理解": {
        "expected_kind": "deep_understanding",
        "required": ["id", "kind", "title"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "原栏目",
            "类别",
            "tags",
            "来源",
            "来源知识点",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys"},
    },
    "知识图谱": {
        "expected_kind": "知识图谱",
        "required": ["id", "kind", "title"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "类型",
            "覆盖范围",
            "tags",
            "来源",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys"},
    },
    "概念或公式": {
        "expected_kind": "concept_formula",
        "required": ["id", "kind", "title", "来源"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "来源",
            "小提示",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "所属组织"},
    },
    "概念或公式/重点": {
        "expected_kind": "focus",
        "required": ["id", "kind", "title", "knowledge_id", "知识点"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "knowledge_id",
            "知识点",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys", "所属组织"},
    },
    "小提示": {
        "expected_kind": "tip",
        "required": ["id", "kind", "title", "类别", "来源", "来源知识点"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "类别",
            "tags",
            "来源",
            "来源知识点",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys"},
    },
    "约定与规定": {
        "expected_kind": "convention",
        "required": ["id", "kind", "title", "类别", "来源", "来源知识点"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "类别",
            "tags",
            "来源",
            "来源知识点",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {"source_id", "source", "source_files", "source_node_keys"},
    },
    "问题袋": {
        "expected_kind": "problem",
        "required": ["id", "kind", "title", "引出知识点", "来源"],
        "standard_order": [
            "id",
            "kind",
            "title",
            "引出知识点",
            "来源",
            "相关知识点",
            "相关概念",
            "公式",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": {
            "source_id",
            "source",
            "source_files",
            "source_node_keys",
            "所属组织",
            "相关知识组织",
            "canvas",
        },
    },
    "习题": {
        "expected_kind": "question",
        "required": [
            "id",
            "kind",
            "subject_code",
            "chapter_classifications",
            "question_type_classifications",
            "answer_ids",
            "knowledge_points",
            "knowledge_point_scopes",
            "相关知识点",
            "来源",
            "solution_status",
        ],
        "standard_order": [
            "id",
            "kind",
            "subject_code",
            "chapter_classifications",
            "question_type_classifications",
            "answer_ids",
            "knowledge_points",
            "knowledge_point_scopes",
            "相关知识点",
            "来源",
            "solution_status",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": set(),
    },
    "习题/解析": {
        "expected_kind": "answer",
        "required": ["id", "kind", "subject_code", "question_id", "来源"],
        "standard_order": [
            "id",
            "kind",
            "subject_code",
            "question_id",
            "来源",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": set(),
    },
    "知识串联/lesson-unit": {
        "expected_kind": None,
        "required": ["id", "knowledge_id", "knowledge_ids", "title"],
        "standard_order": [
            "id",
            "node_type",
            "view",
            "organizer_role",
            "system_id",
            "source_id",
            "source",
            "source_file",
            "source_organizer_key",
            "parent_source_key",
            "knowledge_id",
            "knowledge_ids",
            "title",
            "learning_objective",
            "source_order_preserved",
            "教材原序",
            "先修知识",
            "所属组织",
            "相关练习组织",
            "相关练习组织（范围关联）",
            "canvas",
            "verified_corrections",
            "原文校核记录",
        ],
        "forbidden_legacy": set(),
    },
}


@dataclass
class RenamePlanItem:
    category: str
    old_rel: str
    new_rel: str
    reason: str
    needs_llm_review: bool = False
    old_id: str | None = None
    new_id: str | None = None
    question_id: str | None = None
    answer_index: int | None = None
    detected_prefix: str | None = None


@dataclass
class PropertyPlanItem:
    rel: str
    schema_key: str
    remove_keys: list[str] = field(default_factory=list)
    add_or_update: dict[str, Any] = field(default_factory=dict)
    reorder_needed: bool = False
    reasons: list[str] = field(default_factory=list)


def _sanitize_override_target(old_rel: str, override_val: str) -> str:
    """Resolve an override entry (`前缀-` or full filename or relative path) into a new Mathmap rel path."""
    old_p = Path(old_rel)
    val = override_val.strip()
    if "/" in val:
        rel = val.lstrip("/")
        if rel.startswith("Mathmap/"):
            rel = rel[len("Mathmap/"):]
        return rel
    if val.endswith(old_p.suffix):
        return (old_p.parent / val).as_posix()
    # Treat as prefix (ensure trailing '-')
    pfx = val if val.endswith("-") else f"{val}-"
    # If stem already begins with known colon prefix, strip before prepending override
    m_col = PROBLEM_COLON_RE.match(old_p.stem)
    base_stem = m_col.group(2).strip() if m_col else old_p.stem
    m_hy = PROBLEM_VALID_HYPHEN_RE.match(base_stem)
    if m_hy:
        base_stem = m_hy.group(2).strip()
    for known_atom in (
        "知识点-",
        "讲解-",
        "总结-",
        "二次理解-",
        "使用方法-",
        "知识图谱-",
        "小提示-",
        "约定与规定-",
        "约定-",
        "概念-",
        "公式-",
        "重点-",
    ):
        if base_stem.startswith(known_atom):
            base_stem = base_stem[len(known_atom):]
            break
    return (old_p.parent / f"{pfx}{base_stem}{old_p.suffix}").as_posix()


def classify_concept_formula_prefix(
    rel: str,
    stem: str,
    ym: dict[str, Any],
    body: str,
) -> tuple[str, str, bool]:
    """Return (prefix_with_hyphen, reason, needs_llm_review) for an unprefixed `概念或公式/` file."""
    parts = Path(rel).parts
    kind = str(ym.get("kind") or "")
    if len(parts) >= 3:
        sub = parts[1]
        if sub == "重点" or kind == "focus":
            return "重点-", "subdir_focus", False
        if sub == "公式":
            return "公式-", "subdir_formula", False
        if sub == "概念":
            return "概念-", "subdir_concept", False

    if kind == "focus":
        return "重点-", "kind_focus", False

    if FORMULA_STRONG_RE.search(stem):
        # Formulas with clear formula suffix/keyword
        return "公式-", "stem_formula_keyword", False

    has_borderline = bool(BORDERLINE_CF_RE.search(stem))
    has_concept = bool(CONCEPT_STRONG_RE.search(stem))
    has_def_prose = bool(re.search(r"(?:叫做|叫作|称为|定义为|是指)", body))

    if has_borderline:
        # Theorems, properties, criteria, equations, rules -> default `概念-` matching vault convention,
        # but explicitly flag for LLM verification.
        if re.search(r"(?:公式|法则|方程|不等式)", stem) and re.search(r"\$\$|\\frac|\\sqrt|=", body):
            return "公式-", "borderline_formula_like", True
        return "概念-", "borderline_theorem_or_rule", True

    if has_concept or has_def_prose:
        return "概念-", "stem_or_body_concept", False

    # Has display equation but no clear concept wording
    if "$$" in body and "=" in body:
        return "公式-", "body_display_equation", True

    return "概念-", "default_concept_fallback", True


def classify_problem_prefix(
    stem: str,
    body: str,
    source_label: str | None = None,
) -> tuple[str | None, str | None, str, bool]:
    """Classify a `问题袋/` filename against source activity labels.

    Returns (new_stem_or_None_if_compliant, detected_prefix, reason, needs_llm_review).
    """
    # A reviewed source column is authoritative, including labels from new disciplines.
    label = str(source_label or "").strip().rstrip("*＊").rstrip("：:")
    if label and len(label) <= 32 and not re.search(r'[\\/:*?"<>|\n\r]', label):
        if stem.startswith(label + "-"):
            return None, label + "-", "reviewed_source_activity", False
        if stem.startswith((label + "：", label + ":")):
            return label + "-" + stem[len(label) + 1:].lstrip(), label + "-", "normalize_colon_separator", False
    # 1. Already compliant `<source_activity>-<rest>`
    m_valid = PROBLEM_VALID_HYPHEN_RE.match(stem)
    if m_valid:
        return None, f"{m_valid.group(1)}-", "already_compliant", False

    # 2. Already carries source activity prefix with Chinese/ASCII colon (`思考·交流：...`)
    m_colon = PROBLEM_COLON_RE.match(stem)
    if m_colon:
        pfx = m_colon.group(1).strip()
        rest = m_colon.group(2).strip()
        return f"{pfx}-{rest}", f"{pfx}-", "normalize_colon_separator", False

    # 3. Body Obsidian callout `> [!question] <label>`
    m_call = PROBLEM_CALLOUT_RE.search(body)
    if m_call:
        raw_lbl = m_call.group(1).strip().rstrip("：:").strip()
        if raw_lbl and len(raw_lbl) <= 12 and "/" not in raw_lbl:
            if stem.startswith(f"{raw_lbl}-"):
                return None, f"{raw_lbl}-", "already_compliant_callout", False
            if stem.startswith((f"{raw_lbl}：", f"{raw_lbl}:")):
                rest = stem[len(raw_lbl) + 1:].strip()
                return f"{raw_lbl}-{rest}", f"{raw_lbl}-", "callout_colon_normalized", False
            return f"{raw_lbl}-{stem}", f"{raw_lbl}-", "body_question_callout", False

    # 4. First non-empty line carries source activity label (e.g. `思考`, `探究`, `观察`, `问题`, `想一想`)
    first_line = ""
    for ln in body.splitlines():
        s = ln.strip()
        if s:
            first_line = s
            break
    if first_line:
        m_fl = PROBLEM_FIRSTLINE_TAG_RE.match(first_line)
        if m_fl:
            lbl = m_fl.group(1).strip()
            if not stem.startswith(f"{lbl}-"):
                return f"{lbl}-{stem}", f"{lbl}-", "body_first_line_tag", False

    # 5. Structural cues in filename (require LLM confirmation before live apply)
    if stem.endswith("回顾与思考") and len(stem) > len("回顾与思考"):
        base = stem[: -len("回顾与思考")].strip(" -：:")
        return f"回顾与思考-{base}", "回顾与思考-", "inferred_suffix_回顾与思考", True
    if "学习印记" in stem:
        return f"学习印记-{stem}", "学习印记-", "inferred_keyword_学习印记", True
    if "引出" in stem or stem.startswith("从"):
        return f"情境引入-{stem}", "情境引入-", "inferred_intro_pattern", True
    if stem.endswith("探究"):
        return f"探究-{stem}", "探究-", "inferred_suffix_探究", True
    if stem.endswith("观察"):
        return f"观察-{stem}", "观察-", "inferred_suffix_观察", True
    if stem.endswith("思考"):
        return f"思考-{stem}", "思考-", "inferred_suffix_思考", True

    return f"问题-{stem}", "问题-", "fallback_problem_prefix", True


def plan_answer_renames(
    idx: cc.VaultIndex,
    scopes: list[str] | None = None,
) -> tuple[list[RenamePlanItem], list[dict[str, Any]], dict[str, Any]]:
    """Plan `习题/解析/A<subject><qnum>-<2digit>.md` renames and audit Q<->A consistency."""
    renames: list[RenamePlanItem] = []
    anomalies: list[dict[str, Any]] = []
    stats = {
        "questions_scanned": 0,
        "questions_compliant": 0,
        "answers_scanned": 0,
        "answers_already_v2": 0,
        "answers_to_rename": 0,
        "duplicate_or_typo_answers": 0,
        "orphan_answers": 0,
        "question_sync_issues": 0,
    }

    # Index all Q files (full index needed even if scoped, so Q<->A resolution stays accurate)
    q_meta: dict[str, dict[str, Any]] = {}
    for rel in sorted(idx.md_rels):
        if cc.category_of(rel) != "习题":
            continue
        p = idx.mathmap_root / rel
        stem = p.stem
        txt = p.read_text(encoding="utf-8", errors="ignore")
        ym = cc.get_yaml_map(txt)
        qid = str(ym.get("id") or "")
        in_scope = cc.path_in_scope(rel, scopes, idx.output_dir)
        if in_scope:
            stats["questions_scanned"] += 1
            if QUESTION_STEM_RE.match(stem) and qid == stem:
                stats["questions_compliant"] += 1
            else:
                anomalies.append(
                    {
                        "type": "question_filename_or_id_mismatch",
                        "rel": rel,
                        "stem": stem,
                        "yaml_id": qid,
                    }
                )
        q_meta[qid or stem] = {
            "rel": rel,
            "stem": stem,
            "ym": ym,
            "in_scope": in_scope,
        }

    # Index all A files
    a_by_qid: dict[str, list[dict[str, Any]]] = {}
    a_by_stem: dict[str, dict[str, Any]] = {}
    for rel in sorted(idx.md_rels):
        if cc.category_of(rel) != "习题/解析":
            continue
        p = idx.mathmap_root / rel
        stem = p.stem
        txt = p.read_text(encoding="utf-8", errors="ignore")
        ym = cc.get_yaml_map(txt)
        aid = str(ym.get("id") or "")
        qid = str(ym.get("question_id") or "")
        in_scope = cc.path_in_scope(rel, scopes, idx.output_dir)
        if in_scope:
            stats["answers_scanned"] += 1

        # Critical check: duplicate / typo answer file (e.g. A07000000136.md vs yaml id A070000000136)
        if aid and stem != aid:
            if in_scope:
                stats["duplicate_or_typo_answers"] += 1
                anomalies.append(
                    {
                        "type": "duplicate_or_typo_answer",
                        "rel": rel,
                        "stem": stem,
                        "yaml_id": aid,
                        "question_id": qid,
                        "duplicate_exists": f"习题/解析/{aid}.md" in idx.md_rels,
                        "action": "manual_review_required_never_auto_overwrite",
                    }
                )
            continue

        if not qid or qid not in q_meta or not QUESTION_STEM_RE.match(qid):
            if in_scope:
                stats["orphan_answers"] += 1
                anomalies.append(
                    {
                        "type": "orphan_answer",
                        "rel": rel,
                        "yaml_id": aid,
                        "question_id": qid,
                    }
                )
            continue

        rec = {
            "rel": rel,
            "stem": stem,
            "id": aid or stem,
            "question_id": qid,
            "in_scope": in_scope,
        }
        a_by_stem[stem] = rec
        a_by_qid.setdefault(qid, []).append(rec)

    # For each Q that owns answers, determine canonical sequence order from Q.answer_ids
    for qid, qinfo in sorted(q_meta.items()):
        ym = qinfo["ym"]
        raw_aids = ym.get("answer_ids")
        declared_aids = [str(x) for x in raw_aids] if isinstance(raw_aids, list) else []
        sol_status = str(ym.get("solution_status") or "")

        owned = a_by_qid.get(qid, [])
        owned_by_id = {r["id"]: r for r in owned}

        # Check missing answer files referenced in Q.answer_ids
        if qinfo["in_scope"]:
            for daid in declared_aids:
                if daid not in owned_by_id:
                    stats["question_sync_issues"] += 1
                    anomalies.append(
                        {
                            "type": "question_missing_answer_file",
                            "rel": qinfo["rel"],
                            "question_id": qid,
                            "missing_answer_id": daid,
                        }
                    )
            if declared_aids and sol_status == "pending":
                stats["question_sync_issues"] += 1
                anomalies.append(
                    {
                        "type": "question_solution_status_mismatch",
                        "rel": qinfo["rel"],
                        "answer_ids": declared_aids,
                        "solution_status": sol_status,
                    }
                )

        if not owned:
            continue

        # Canonical ordering: declared order in Q.answer_ids first, then any extra answers sorted by stem
        ordered: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for daid in declared_aids:
            if daid in owned_by_id and daid not in seen_ids:
                ordered.append(owned_by_id[daid])
                seen_ids.add(daid)
        for rec in sorted(owned, key=lambda r: r["stem"]):
            if rec["id"] not in seen_ids:
                ordered.append(rec)
                seen_ids.add(rec["id"])

        qm = QUESTION_STEM_RE.match(qid)
        if not qm:
            continue
        subj, qnum = qm.group(1), qm.group(2)

        for idx_num, rec in enumerate(ordered, start=1):
            if not rec["in_scope"] and not qinfo["in_scope"]:
                continue
            target_id = f"A{subj}{qnum}-{idx_num:02d}"
            target_rel = f"习题/解析/{target_id}.md"
            if rec["rel"] == target_rel and rec["id"] == target_id:
                stats["answers_already_v2"] += 1
                continue
            stats["answers_to_rename"] += 1
            renames.append(
                RenamePlanItem(
                    category="习题/解析",
                    old_rel=rec["rel"],
                    new_rel=target_rel,
                    reason="answer_bound_to_question_id",
                    needs_llm_review=False,
                    old_id=rec["id"],
                    new_id=target_id,
                    question_id=qid,
                    answer_index=idx_num,
                )
            )

    return renames, anomalies, stats


def plan_atom_renames(
    idx: cc.VaultIndex,
    scopes: list[str] | None = None,
    prefix_overrides: dict[str, str] | None = None,
) -> tuple[list[RenamePlanItem], list[dict[str, Any]], dict[str, Any]]:
    """Plan `类型-名称` renames for 知识点, 小提示, 约定与规定, 概念或公式, 问题袋, canvas."""
    overrides = prefix_overrides or {}
    renames: list[RenamePlanItem] = []
    anomalies: list[dict[str, Any]] = []
    stats: dict[str, Any] = {
        "by_category": {
            "知识点": {"total": 0, "compliant": 0, "to_rename": 0},
            "讲解性知识点": {"total": 0, "compliant": 0, "to_rename": 0},
            "讲解性知识点/多源讲解": {"total": 0, "compliant": 0, "to_rename": 0},
            "总结性知识点": {"total": 0, "compliant": 0, "to_rename": 0},
            "二次理解": {"total": 0, "compliant": 0, "to_rename": 0},
            "使用方法": {"total": 0, "compliant": 0, "to_rename": 0},
            "知识图谱": {"total": 0, "compliant": 0, "to_rename": 0},
            "小提示": {"total": 0, "compliant": 0, "to_rename": 0},
            "约定与规定": {"total": 0, "compliant": 0, "to_rename": 0},
            "概念或公式": {"total": 0, "compliant": 0, "to_rename": 0, "needs_llm_review": 0},
            "问题袋": {
                "total": 0,
                "compliant": 0,
                "to_rename": 0,
                "colon_normalized": 0,
                "from_body_source": 0,
                "needs_llm_review": 0,
            },
            "canvas": {"total": 0, "compliant": 0, "to_rename": 0},
        },
        "protected_tree_containers": {"题型": 0, "知识串联": 0},
    }

    for rel in sorted(idx.md_rels):
        cat = cc.category_of(rel)
        if cat in ("题型", "知识串联"):
            stats["protected_tree_containers"][cat] += 1
            continue
        if cat not in (
            "知识点",
            "讲解性知识点",
            "讲解性知识点/多源讲解",
            "总结性知识点",
            "二次理解",
            "使用方法",
            "知识图谱",
            "小提示",
            "约定与规定",
            "概念或公式",
            "问题袋",
        ):
            continue
        if not cc.path_in_scope(rel, scopes, idx.output_dir):
            continue

        cstats = stats["by_category"][cat]
        cstats["total"] += 1
        p = idx.mathmap_root / rel
        stem = p.stem

        # Explicit override takes highest precedence
        if rel in overrides:
            target_rel = _sanitize_override_target(rel, overrides[rel])
            if target_rel == rel:
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="explicit_prefix_override",
                        needs_llm_review=False,
                        detected_prefix=overrides[rel],
                    )
                )
            continue

        if cat in ("知识点", "讲解性知识点"):
            if stem.startswith("知识点-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"知识点-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_knowledge_prefix",
                        needs_llm_review=False,
                        detected_prefix="知识点-",
                    )
                )

        elif cat == "讲解性知识点/多源讲解":
            if stem.startswith("讲解-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"讲解-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_explanation_variant_prefix",
                        needs_llm_review=False,
                        detected_prefix="讲解-",
                    )
                )

        elif cat == "总结性知识点":
            if stem.startswith("总结-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"总结-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_summary_knowledge_prefix",
                        needs_llm_review=False,
                        detected_prefix="总结-",
                    )
                )

        elif cat == "使用方法":
            if stem.startswith("使用方法-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"使用方法-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_usage_method_prefix",
                        needs_llm_review=False,
                        detected_prefix="使用方法-",
                    )
                )

        elif cat == "二次理解":
            if stem.startswith("二次理解-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"二次理解-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_deep_understanding_prefix",
                        needs_llm_review=False,
                        detected_prefix="二次理解-",
                    )
                )

        elif cat == "知识图谱":
            if stem.startswith("知识图谱-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"知识图谱-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_knowledge_map_prefix",
                        needs_llm_review=False,
                        detected_prefix="知识图谱-",
                    )
                )

        elif cat == "小提示":
            if stem.startswith("小提示-"):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"小提示-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_tip_prefix",
                        needs_llm_review=False,
                        detected_prefix="小提示-",
                    )
                )

        elif cat == "约定与规定":
            if stem.startswith(("约定-", "约定与规定-")):
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                target_rel = (Path(rel).parent / f"约定-{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason="missing_convention_prefix",
                        needs_llm_review=False,
                        detected_prefix="约定-",
                    )
                )

        elif cat == "概念或公式":
            txt = p.read_text(encoding="utf-8", errors="ignore")
            ym = cc.get_yaml_map(txt)
            _, body = cc.split_frontmatter(txt)
            kind = str(ym.get("kind") or "")
            if kind not in ("concept_formula", "focus"):
                anomalies.append(
                    {
                        "type": "concept_folder_kind_mismatch",
                        "rel": rel,
                        "id": ym.get("id"),
                        "kind": kind,
                        "action": "manual_or_llm_review_required",
                    }
                )
            if stem.startswith(("概念-", "公式-", "重点-")):
                cstats["compliant"] += 1
            else:
                pfx, reason, needs_review = classify_concept_formula_prefix(rel, stem, ym, body)
                cstats["to_rename"] += 1
                if needs_review:
                    cstats["needs_llm_review"] += 1
                target_rel = (Path(rel).parent / f"{pfx}{stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason=reason,
                        needs_llm_review=needs_review,
                        detected_prefix=pfx,
                    )
                )

        elif cat == "问题袋":
            txt = p.read_text(encoding="utf-8", errors="ignore")
            _, body = cc.split_frontmatter(txt)
            source_label = cc.get_yaml_map(txt).get("source_activity_label")
            new_stem, pfx, reason, needs_review = classify_problem_prefix(stem, body, source_label)
            if new_stem is None:
                cstats["compliant"] += 1
            else:
                cstats["to_rename"] += 1
                if reason == "normalize_colon_separator":
                    cstats["colon_normalized"] += 1
                elif reason in ("body_question_callout", "body_first_line_tag", "callout_colon_normalized"):
                    cstats["from_body_source"] += 1
                if needs_review:
                    cstats["needs_llm_review"] += 1
                target_rel = (Path(rel).parent / f"{new_stem}.md").as_posix()
                renames.append(
                    RenamePlanItem(
                        category=cat,
                        old_rel=rel,
                        new_rel=target_rel,
                        reason=reason,
                        needs_llm_review=needs_review,
                        detected_prefix=pfx,
                    )
                )

    # Audit Canvas naming (`Mathmap/canvas/**/*.canvas` must start with `canvas-`;
    # canonical global master canvases `mathmap.canvas` and `canvas/miaomathmap.canvas` preserved)
    for rel in sorted(idx.canvas_rels):
        if rel in ("mathmap.canvas", master_canvas_rel(idx.vault, idx.output_dir)):
            continue
        if not rel.startswith("canvas/"):
            continue
        if not cc.path_in_scope(rel, scopes, idx.output_dir):
            continue
        cstats = stats["by_category"]["canvas"]
        cstats["total"] += 1
        p = Path(rel)
        if p.stem.startswith("canvas-"):
            cstats["compliant"] += 1
        else:
            cstats["to_rename"] += 1
            target_rel = (p.parent / f"canvas-{p.stem}.canvas").as_posix()
            renames.append(
                RenamePlanItem(
                    category="canvas",
                    old_rel=rel,
                    new_rel=target_rel,
                    reason="missing_canvas_prefix",
                    needs_llm_review=False,
                    detected_prefix="canvas-",
                )
            )

    return renames, anomalies, stats


def detect_rename_collisions(
    idx: cc.VaultIndex,
    renames: list[RenamePlanItem],
) -> list[dict[str, Any]]:
    """Detect destination collisions among planned renames and against untouched existing files."""
    collisions: list[dict[str, Any]] = []
    sources = {r.old_rel for r in renames}
    by_dst: dict[str, list[str]] = {}
    existing_all = idx.md_rels | idx.canvas_rels

    for r in renames:
        by_dst.setdefault(r.new_rel, []).append(r.old_rel)

    for dst, srcs in sorted(by_dst.items()):
        if len(srcs) > 1:
            collisions.append(
                {
                    "type": "multiple_sources_same_destination",
                    "destination": dst,
                    "sources": sorted(srcs),
                }
            )
        elif dst in existing_all and dst not in sources:
            collisions.append(
                {
                    "type": "destination_already_exists",
                    "destination": dst,
                    "sources": srcs,
                }
            )
    return collisions


def _schema_key_for_file(rel: str, ym: dict[str, Any]) -> str | None:
    cat = cc.category_of(rel)
    if cat == "概念或公式":
        parts = Path(rel).parts
        if (len(parts) >= 3 and parts[1] == "重点") or ym.get("kind") == "focus":
            return "概念或公式/重点"
        return "概念或公式"
    if cat in (
        "知识点",
        "讲解性知识点",
        "讲解性知识点/多源讲解",
        "总结性知识点",
        "二次理解",
        "使用方法",
        "知识图谱",
        "小提示",
        "约定与规定",
        "问题袋",
        "习题",
        "习题/解析",
    ):
        return cat
    if cat == "知识串联" and ym.get("organizer_role") == "lesson-unit":
        return "知识串联/lesson-unit"
    return None


def _needs_key_reorder(existing_keys: list[str], standard_order: list[str]) -> bool:
    """Check if static keys violate standard order or if managed backlink keys appear before static keys."""
    seen_backlink = False
    static_keys: list[str] = []
    for k in existing_keys:
        if k in cc.MANAGED_BACKLINK_KEYS:
            seen_backlink = True
        else:
            if seen_backlink:
                return True
            static_keys.append(k)
    order_pos = {k: i for i, k in enumerate(standard_order)}
    last_rank = -1
    seen_custom = False
    for k in static_keys:
        if k in order_pos:
            if seen_custom:
                return True
            rank = order_pos[k]
            if rank < last_rank:
                return True
            last_rank = rank
        else:
            seen_custom = True
    return False


def _derive_lesson_knowledge_ids(
    idx: cc.VaultIndex,
    lesson_rel: str,
    ym: dict[str, Any],
    body: str,
) -> list[str]:
    """Derive ordered unique `knowledge_ids` from embedded `知识点/` links in a lesson-unit."""
    ids: list[str] = []
    lesson_abs = idx.mathmap_root / lesson_rel
    for ref in cc.extract_body_links(body):
        if not ref.is_embed:
            continue
        res = idx.resolve_link(lesson_abs, ref)
        if res.status != "md" or not res.rel_to_mathmap:
            continue
        target_rel = res.rel_to_mathmap
        if cc.category_of(target_rel) == "知识点":
            kid = idx.rel_to_id.get(target_rel)
        elif cc.category_of(target_rel) == "知识串联":
            view = cc.get_yaml_map((idx.mathmap_root / target_rel).read_text(encoding="utf-8"))
            if view.get("organizer_role") != "source-exposition-view":
                continue
            kid = str(view.get("knowledge_id") or "")
            parent = idx.id_to_rel.get(kid)
            if (not ym.get("source_id") or view.get("source_id") != ym.get("source_id")
                    or view.get("knowledge_ids") != [kid] or not parent
                    or cc.category_of(parent) != "知识点"):
                raise ValueError("Invalid source exposition parent binding: " + target_rel)
        else:
            continue
        if kid and kid not in ids:
            ids.append(kid)
    primary = str(ym.get("knowledge_id") or "").strip()
    if primary and primary not in ids:
        ids.insert(0, primary)
    return ids


def _authoritative_empty_lesson(idx: cc.VaultIndex, rel: str, ym: dict[str, Any], text: str) -> bool:
    """Only a hash-bound declared Book intro without mathematical K may omit a primary K."""
    sid = str(ym.get("source_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or ym.get("knowledge_ids") != []:
        return False
    source_path = idx.linker_dir / "sources" / (sid + ".json")
    if not source_path.is_file():
        return False
    data = json.loads(source_path.read_text(encoding="utf-8"))
    vrel = idx.output_dir + "/" + rel
    if data.get("source_format") != "book-chunks-v2" or data.get("source_id") != sid:
        return False
    if not any(e.get("path") == vrel and e.get("sha256") == cc.sha256_text(text)
               for e in data.get("active_lessons", [])):
        return False
    return any(e.get("knowledge_local_ids") == []
               and data.get("local_to_global_paths", {}).get(e.get("path")) == vrel
               and e.get("lesson_key") == ym.get("source_organizer_key")
               for e in data.get("lessons", []))


def _peek_next_knowledge_number(idx: cc.VaultIndex) -> tuple[int, dict[str, int]]:
    ledger_path = idx.linker_dir / "knowledge-number-ledger.json"
    if not ledger_path.is_file():
        return 1, {}
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
        nxt = int(data.get("next_number", 1))
        assigned = {
            kid: int(ent["number"])
            for kid, ent in data.get("assignments", {}).items()
            if isinstance(ent, dict) and "number" in ent
        }
        return nxt, assigned
    except Exception:
        return 1, {}


def plan_property_updates(
    idx: cc.VaultIndex,
    scopes: list[str] | None = None,
    check_key_order: bool = True,
) -> tuple[list[PropertyPlanItem], list[dict[str, Any]], dict[str, Any]]:
    """Audit & plan static YAML frontmatter updates without touching Module 3 backlink keys."""
    idx.load_atom_ids()
    plans: list[PropertyPlanItem] = []
    anomalies: list[dict[str, Any]] = []
    next_knum, existing_knums = _peek_next_knowledge_number(idx)
    allocated_preview = next_knum

    stats: dict[str, Any] = {
        "files_scanned": 0,
        "files_to_update": 0,
        "by_schema": {},
        "legacy_keys_to_remove": {},
        "missing_fields_to_backfill": {},
        "reorder_only_files": 0,
    }

    for rel in sorted(idx.md_rels):
        if not cc.path_in_scope(rel, scopes, idx.output_dir):
            continue
        cat = cc.category_of(rel)
        if cat not in (
            "知识点",
            "讲解性知识点",
            "讲解性知识点/多源讲解",
            "总结性知识点",
            "二次理解",
            "使用方法",
            "知识图谱",
            "概念或公式",
            "小提示",
            "约定与规定",
            "问题袋",
            "习题",
            "习题/解析",
            "知识串联",
        ):
            continue

        p = idx.mathmap_root / rel
        txt = p.read_text(encoding="utf-8", errors="ignore")
        fm, body = cc.split_frontmatter(txt)
        if fm is None:
            continue
        blocks = cc.parse_yaml_blocks(fm)
        existing_keys = [k for k, _ in blocks if k]
        ym = {k: cc.parse_yaml_block_value(raw) for k, raw in blocks if k}

        skey = _schema_key_for_file(rel, ym)
        if skey is None:
            continue

        stats["files_scanned"] += 1
        schema = STATIC_SCHEMAS[skey]
        exp_kind = schema["expected_kind"]

        # Skip destructive property edits on kind-mismatched files (flag as anomaly instead)
        if exp_kind is not None and ym.get("kind") != exp_kind:
            anomalies.append(
                {
                    "type": "yaml_kind_mismatch",
                    "rel": rel,
                    "schema_key": skey,
                    "expected_kind": exp_kind,
                    "actual_kind": ym.get("kind"),
                }
            )
            continue

        remove_keys: list[str] = []
        add_or_update: dict[str, Any] = {}
        reasons: list[str] = []

        # 1. Forbidden legacy keys (NEVER touches MANAGED_BACKLINK_KEYS)
        for fk in sorted(schema["forbidden_legacy"]):
            if fk in ym and fk not in cc.MANAGED_BACKLINK_KEYS:
                remove_keys.append(fk)
                stats["legacy_keys_to_remove"][fk] = stats["legacy_keys_to_remove"].get(fk, 0) + 1
        if remove_keys:
            reasons.append(f"remove_legacy_keys:{','.join(remove_keys)}")

        # 2. Missing required fields that have safe deterministic backfills
        if skey == "知识点" and ("knowledge_number" not in ym or ym.get("knowledge_number") in (None, "")):
            kid = str(ym.get("id") or "")
            if kid in existing_knums:
                knum = existing_knums[kid]
            else:
                knum = allocated_preview
                allocated_preview += 1
            add_or_update["knowledge_number"] = knum
            stats["missing_fields_to_backfill"]["knowledge_number"] = (
                stats["missing_fields_to_backfill"].get("knowledge_number", 0) + 1
            )
            reasons.append("backfill_knowledge_number")

        if skey == "问题袋" and "引出知识点" not in ym:
            add_or_update["引出知识点"] = []
            stats["missing_fields_to_backfill"]["引出知识点"] = (
                stats["missing_fields_to_backfill"].get("引出知识点", 0) + 1
            )
            reasons.append("backfill_引出知识点")

        if skey == "知识串联/lesson-unit":
            try:
                if ym.get("presentation") == "whole-source":
                    expected_kids = cc.registered_whole_source_knowledge_ids(idx, rel, ym, txt)
                    if expected_kids is None:
                        anomalies.append({"type": "invalid_whole_source_lesson_binding", "rel": rel})
                        continue
                else:
                    expected_kids = _derive_lesson_knowledge_ids(idx, rel, ym, body)
            except ValueError as exc:
                anomalies.append({"type": "invalid_source_exposition_view_binding", "rel": rel, "detail": str(exc)})
                continue
            current_kids = ym.get("knowledge_ids")
            if expected_kids and (not isinstance(current_kids, list) or current_kids != expected_kids):
                add_or_update["knowledge_ids"] = expected_kids
                stats["missing_fields_to_backfill"]["knowledge_ids"] = (
                    stats["missing_fields_to_backfill"].get("knowledge_ids", 0) + 1
                )
                reasons.append("sync_lesson_knowledge_ids")

        # Check remaining required keys without safe auto-backfill -> report as anomaly
        for req in schema["required"]:
            if (req == "knowledge_id" and skey == "知识串联/lesson-unit"
                    and not expected_kids and _authoritative_empty_lesson(idx, rel, ym, txt)):
                continue
            if req in ym or req in add_or_update:
                continue
            anomalies.append(
                {
                    "type": "missing_required_field",
                    "rel": rel,
                    "schema_key": skey,
                    "field": req,
                }
            )

        # 3. Check static key order (ignoring Module 3 managed backlink keys, keeping them at bottom)
        post_keys = [k for k in existing_keys if k not in set(remove_keys)]
        for nk in add_or_update:
            if nk not in post_keys:
                post_keys.append(nk)
        reorder_needed = check_key_order and _needs_key_reorder(post_keys, schema["standard_order"])
        if reorder_needed and not reasons:
            reasons.append("normalize_key_order")
            stats["reorder_only_files"] += 1

        if remove_keys or add_or_update or reorder_needed:
            stats["files_to_update"] += 1
            stats["by_schema"][skey] = stats["by_schema"].get(skey, 0) + 1
            plans.append(
                PropertyPlanItem(
                    rel=rel,
                    schema_key=skey,
                    remove_keys=remove_keys,
                    add_or_update=add_or_update,
                    reorder_needed=reorder_needed,
                    reasons=reasons,
                )
            )

    return plans, anomalies, stats


def audit_vault_schema(
    vault: Path,
    output_dir: str = "Mathmap",
    scopes: list[str] | None = None,
    prefix_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run full read-only naming & static YAML schema audit."""
    idx = cc.VaultIndex(vault, output_dir=output_dir)

    ans_renames, ans_anomalies, ans_stats = plan_answer_renames(idx, scopes=scopes)
    atom_renames, atom_anomalies, atom_stats = plan_atom_renames(
        idx, scopes=scopes, prefix_overrides=prefix_overrides
    )
    all_renames = ans_renames + atom_renames
    collisions = detect_rename_collisions(idx, all_renames)
    prop_plans, prop_anomalies, prop_stats = plan_property_updates(idx, scopes=scopes)

    needs_review_items = [asdict(r) for r in atom_renames if r.needs_llm_review]
    problem_prefix_dist: dict[str, int] = {}
    for r in atom_renames:
        if r.category == "问题袋" and r.detected_prefix:
            problem_prefix_dist[r.detected_prefix] = problem_prefix_dist.get(r.detected_prefix, 0) + 1

    cf_prefix_dist: dict[str, int] = {}
    for r in atom_renames:
        if r.category == "概念或公式" and r.detected_prefix:
            cf_prefix_dist[r.detected_prefix] = cf_prefix_dist.get(r.detected_prefix, 0) + 1

    return {
        "vault": str(idx.vault),
        "output_dir": output_dir,
        "scopes": scopes or [],
        "summary": {
            "total_renames_planned": len(all_renames),
            "answer_renames": len(ans_renames),
            "atom_and_canvas_renames": len(atom_renames),
            "needs_llm_review_count": len(needs_review_items),
            "collision_count": len(collisions),
            "property_files_to_update": len(prop_plans),
            "anomaly_count": len(ans_anomalies) + len(atom_anomalies) + len(prop_anomalies),
        },
        "answer_stats": ans_stats,
        "atom_stats": atom_stats,
        "problem_prefix_distribution": dict(sorted(problem_prefix_dist.items(), key=lambda x: (-x[1], x[0]))),
        "concept_formula_prefix_distribution": dict(sorted(cf_prefix_dist.items(), key=lambda x: (-x[1], x[0]))),
        "property_stats": prop_stats,
        "collisions": collisions,
        "anomalies": {
            "answers": ans_anomalies,
            "atoms": atom_anomalies,
            "properties": prop_anomalies,
        },
        "needs_llm_review_sample": needs_review_items[:100],
        "planned_renames": [asdict(r) for r in all_renames],
        "planned_property_updates": [asdict(p) for p in prop_plans],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only filename & static YAML schema auditor for Mathmap.")
    ap.add_argument("vault", help="Vault root containing Mathmap/")
    ap.add_argument("--output-dir", default="Mathmap")
    ap.add_argument("--scope", action="append", help="Restrict audit to scope path(s) relative to Mathmap/")
    ap.add_argument("--prefix-overrides", help="Optional JSON file mapping Mathmap rel path -> prefix or target name")
    ap.add_argument("--report", help="Write full JSON audit report to path")
    args = ap.parse_args(argv)

    overrides: dict[str, str] = {}
    if args.prefix_overrides:
        overrides = json.loads(Path(args.prefix_overrides).read_text(encoding="utf-8"))

    report = audit_vault_schema(
        Path(args.vault),
        output_dir=args.output_dir,
        scopes=args.scope,
        prefix_overrides=overrides,
    )

    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Compact CLI summary
    compact = {
        "summary": report["summary"],
        "answer_stats": report["answer_stats"],
        "atom_stats": report["atom_stats"],
        "problem_prefix_distribution": report["problem_prefix_distribution"],
        "concept_formula_prefix_distribution": report["concept_formula_prefix_distribution"],
        "property_stats": report["property_stats"],
        "collisions": report["collisions"][:20],
        "anomalies_counts": {k: len(v) for k, v in report["anomalies"].items()},
        "anomalies_sample": {k: v[:10] for k, v in report["anomalies"].items()},
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
