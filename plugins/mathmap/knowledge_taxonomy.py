"""Canonical KnowledgeGraph / Mathmap directory taxonomy, semantic edge ontology, and Canvas eligibility rules.

Single source of truth shared across:
- book-cardification
- mathmap-linker-agent
- mathmap-curator-agent
- mathmap-pipeline-orchestrator
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DirectorySpec:
    name: str
    layer: str
    id_prefix: str | None = None
    expected_kind: str | None = None
    file_prefix: str | None = None
    aliases: tuple[str, ...] = ()
    canvas_policy: str = "forbidden"  # "allowed-if-relational" | "via-org-only" | "canvas-root" | "forbidden"
    is_anchor: bool = False
    excluded_from_reachability: bool = False


DIRECTORY_SPECS: dict[str, DirectorySpec] = {
    "讲解性知识点": DirectorySpec(
        name="讲解性知识点",
        layer="explanatory-knowledge",
        id_prefix="K",
        expected_kind="knowledge",
        file_prefix="知识点-",
        aliases=("知识点",),
        canvas_policy="via-org-only",
        is_anchor=True,
    ),
    "讲解性知识点/多源讲解": DirectorySpec(
        name="讲解性知识点/多源讲解",
        layer="explanatory-variant",
        id_prefix="E",
        expected_kind="source_explanation",
        file_prefix="讲解-",
        aliases=("知识讲解", "知识点/多源讲解"),
        canvas_policy="forbidden",
        is_anchor=False,
    ),
    "总结性知识点": DirectorySpec(
        name="总结性知识点",
        layer="summary-knowledge",
        id_prefix="S",
        expected_kind="summary_knowledge",
        file_prefix="总结-",
        aliases=("知识总结",),
        canvas_policy="forbidden",
        is_anchor=False,
    ),
    "二次理解": DirectorySpec(
        name="二次理解",
        layer="cognition-method",
        id_prefix="D",
        expected_kind="deep_understanding",
        file_prefix="二次理解-",
        canvas_policy="forbidden",
    ),
    "使用方法": DirectorySpec(
        name="使用方法",
        layer="cognition-method",
        id_prefix="U",
        expected_kind="usage_method",
        file_prefix="使用方法-",
        canvas_policy="forbidden",
    ),
    "知识图谱": DirectorySpec(
        name="知识图谱",
        layer="cognition-method",
        id_prefix="M",
        expected_kind="知识图谱",
        file_prefix="知识图谱-",
        canvas_policy="forbidden",
    ),
    "概念或公式": DirectorySpec(
        name="概念或公式",
        layer="atom",
        id_prefix="C",
        expected_kind="concept_formula",
        canvas_policy="forbidden",
    ),
    "约定与规定": DirectorySpec(
        name="约定与规定",
        layer="atom",
        id_prefix="R",
        expected_kind="convention",
        file_prefix="约定-",
        canvas_policy="forbidden",
    ),
    "小提示": DirectorySpec(
        name="小提示",
        layer="atom",
        id_prefix="T",
        expected_kind="tip",
        file_prefix="小提示-",
        canvas_policy="forbidden",
    ),
    "问题袋": DirectorySpec(
        name="问题袋",
        layer="atom",
        id_prefix="P",
        expected_kind="problem",
        canvas_policy="forbidden",
    ),
    "趣味知识": DirectorySpec(
        name="趣味知识",
        layer="atom",
        id_prefix="F",
        expected_kind="fun_knowledge",
        file_prefix="趣味知识-",
        canvas_policy="forbidden",
    ),
    "习题": DirectorySpec(
        name="习题",
        layer="exercise",
        id_prefix="Q",
        expected_kind="question",
        canvas_policy="forbidden",
    ),
    "习题/解析": DirectorySpec(
        name="习题/解析",
        layer="exercise",
        id_prefix="A",
        expected_kind="answer",
        canvas_policy="forbidden",
    ),
    "知识串联": DirectorySpec(
        name="知识串联",
        layer="org-canvas",
        canvas_policy="allowed-if-relational",
        is_anchor=True,
    ),
    "题型": DirectorySpec(
        name="题型",
        layer="org-canvas",
        canvas_policy="allowed-if-relational",
        is_anchor=False,  # Anchors only when developmental & linked to 知识串联/讲解性知识点
    ),
    "canvas": DirectorySpec(
        name="canvas",
        layer="canvas-root",
        canvas_policy="canvas-root",
        is_anchor=True,
    ),
    "组织层": DirectorySpec(
        name="组织层",
        layer="source-org",
        canvas_policy="forbidden",
        excluded_from_reachability=True,
    ),
    "公式总结": DirectorySpec(
        name="公式总结",
        layer="source-org",
        canvas_policy="forbidden",
    ),
    "问题归类": DirectorySpec(
        name="问题归类",
        layer="source-org",
        canvas_policy="forbidden",
    ),
    "docs": DirectorySpec(
        name="docs",
        layer="catalog",
        canvas_policy="forbidden",
        excluded_from_reachability=True,
    ),
    "清单": DirectorySpec(
        name="清单",
        layer="catalog",
        canvas_policy="forbidden",
        excluded_from_reachability=True,
    ),
    "views": DirectorySpec(
        name="views",
        layer="catalog",
        canvas_policy="forbidden",
        excluded_from_reachability=True,
    ),
    # Subject-specific derived containers (physics/chemistry/etc.)
    "实验": DirectorySpec(
        name="实验",
        layer="subject-ext",
        id_prefix="E",
        expected_kind="experiment",
        canvas_policy="forbidden",
    ),
    "物理模型": DirectorySpec(
        name="物理模型",
        layer="subject-ext",
        id_prefix="M",
        expected_kind="model",
        canvas_policy="forbidden",
    ),
    "化学反应": DirectorySpec(
        name="化学反应",
        layer="subject-ext",
        id_prefix="C",
        expected_kind="reaction",
        canvas_policy="forbidden",
    ),
}

ALIAS_TO_CANONICAL_DIR: dict[str, str] = {}
for _canon, _spec in DIRECTORY_SPECS.items():
    ALIAS_TO_CANONICAL_DIR[_canon] = _canon
    for _alias in _spec.aliases:
        ALIAS_TO_CANONICAL_DIR[_alias] = _canon


# Typed semantic edge ontology (inspired by curriculum KG & ProofWiki models)
SEMANTIC_EDGE_ONTOLOGY: dict[str, dict[str, Any]] = {
    "prerequisite": {
        "from_layers": ("explanatory-knowledge",),
        "to_layers": ("explanatory-knowledge",),
        "acyclic": True,
        "yaml_keys": ("先修知识",),
        "description": "Mathematical/logical prerequisite DAG between canonical explanatory knowledge points.",
    },
    "explains": {
        "from_layers": ("explanatory-variant",),
        "to_layers": ("explanatory-knowledge",),
        "acyclic": False,
        "yaml_keys": ("explains", "讲解知识点", "目标知识点"),
        "reverse_yaml_key": "来源讲解",
        "description": "Multi-source independent explanation belonging to a canonical explanatory K.",
    },
    "summarizes": {
        "from_layers": ("summary-knowledge",),
        "to_layers": ("explanatory-knowledge",),
        "acyclic": False,
        "yaml_keys": ("summarizes", "对应讲解知识点", "来源知识点"),
        "reverse_yaml_key": "来源总结",
        "description": "Summary knowledge card anchored to one or more canonical explanatory Ks.",
    },
    "summarizes_extension": {
        "from_layers": ("summary-knowledge",),
        "to_layers": ("explanatory-knowledge",),
        "acyclic": False,
        "yaml_keys": ("summarizes_extension", "拓展自讲解知识点"),
        "reverse_yaml_key": "来源总结（拓展）",
        "description": "Secondary conclusion or exam extension summary attached under a parent explanatory K.",
    },
    "deepens": {
        "from_layers": ("cognition-method",),
        "to_layers": ("explanatory-knowledge", "summary-knowledge", "explanatory-variant"),
        "acyclic": False,
        "yaml_keys": ("来源知识点", "深化知识点"),
        "reverse_yaml_key": "二次理解",
    },
    "applies_method": {
        "from_layers": ("cognition-method",),
        "to_layers": ("explanatory-knowledge", "summary-knowledge", "org-canvas"),
        "acyclic": False,
        "yaml_keys": ("应用知识点", "所属小节", "来源知识点"),
        "reverse_yaml_key": "使用方法",
    },
    "maps_overview": {
        "from_layers": ("cognition-method",),
        "to_layers": ("explanatory-knowledge", "summary-knowledge", "org-canvas"),
        "acyclic": False,
        "yaml_keys": ("覆盖知识点", "所属小节", "对应知识串联"),
        "reverse_yaml_key": "知识图谱",
    },
    "evolves_to": {
        "from_layers": ("org-canvas",),
        "to_layers": ("org-canvas",),
        "acyclic": True,
        "yaml_keys": ("evolves_to", "后续题型", "进阶题型", "先修题型", "母题", "变式"),
        "description": "Developmental progression edges between problem types (eligible for 题型 Canvas).",
    },
    "motivates": {
        "from_layers": ("atom",),
        "to_layers": ("explanatory-knowledge",),
        "acyclic": False,
        "yaml_keys": ("引出知识点", "相关知识点"),
    },
    "practices": {
        "from_layers": ("exercise", "org-canvas"),
        "to_layers": ("explanatory-knowledge", "summary-knowledge", "cognition-method", "org-canvas"),
        "acyclic": False,
        "yaml_keys": ("相关知识点", "相关使用方法", "相关知识组织", "相关练习组织", "knowledge_points"),
    },
    "has_answer": {
        "from_layers": ("exercise",),
        "to_layers": ("exercise",),
        "acyclic": False,
        "yaml_keys": ("answer_ids", "question_id"),
    },
}

# YAML keys that carry genuine business/semantic links (used by reachability_audit)
SEMANTIC_YAML_LINK_KEYS: frozenset[str] = frozenset(
    {
        "先修知识",
        "explains",
        "讲解知识点",
        "目标知识点",
        "来源讲解",
        "summarizes",
        "summarizes_extension",
        "对应讲解知识点",
        "拓展自讲解知识点",
        "来源总结",
        "来源总结（拓展）",
        "来源知识点",
        "深化知识点",
        "应用知识点",
        "相关知识点",
        "相关使用方法",
        "引出知识点",
        "约定与规定",
        "小提示",
        "二次理解",
        "使用方法",
        "知识图谱",
        "趣味知识",
        "知识点",
        "覆盖知识点",
        "所属小节",
        "对应知识串联",
        "相关知识组织",
        "相关练习组织",
        "evolves_to",
        "后续题型",
        "进阶题型",
        "先修题型",
        "母题",
        "变式",
        "canvas",
        "所属组织",
    }
)

DEVELOPMENTAL_TYPE_EDGE_KEYS: frozenset[str] = frozenset(
    {"evolves_to", "generalizes", "variant_of", "combines", "先修题型", "后续题型", "进阶题型", "母题", "变式"}
)

FORBIDDEN_EXTENSION_CANVAS_TOKENS: tuple[str, ...] = (
    "阅读与思考",
    "探究与发现",
    "小结",
    "文献阅读",
    "信息技术应用",
    "数学建模",
)

FORBIDDEN_EXERCISE_CANVAS_TOKENS: tuple[str, ...] = (
    "同步练习",
    "课后作业",
    "作业",
    "试卷",
    "练习.md",
    "习题",
    "复习参考题",
)

REACHABILITY_EXCLUDED_CATEGORIES: frozenset[str] = frozenset(
    {name for name, spec in DIRECTORY_SPECS.items() if spec.excluded_from_reachability} | {"(root)"}
)

CANVAS_ANCHOR_CATEGORIES: frozenset[str] = frozenset(
    {name for name, spec in DIRECTORY_SPECS.items() if spec.is_anchor} | {"知识点"}
)


def canonical_category(rel_path: str) -> str:
    """Resolve a vault-content-relative path into its canonical taxonomy category."""
    norm = str(rel_path).replace("\\", "/").lstrip("./")
    parts = Path(norm).parts
    if not parts:
        return "(root)"
    if len(parts) == 1:
        return "(root)"
    if len(parts) >= 3:
        two = f"{parts[0]}/{parts[1]}"
        if two in ALIAS_TO_CANONICAL_DIR:
            return ALIAS_TO_CANONICAL_DIR[two]
    top = parts[0]
    if top in ALIAS_TO_CANONICAL_DIR:
        return ALIAS_TO_CANONICAL_DIR[top]
    return top


def is_explanatory_knowledge_path(rel_path: str) -> bool:
    """Return True if path is a canonical explanatory knowledge point (not a variant subfolder)."""
    return canonical_category(rel_path) == "讲解性知识点"


def is_summary_knowledge_path(rel_path: str) -> bool:
    return canonical_category(rel_path) == "总结性知识点"


def is_multi_source_explanation_path(rel_path: str) -> bool:
    return canonical_category(rel_path) == "讲解性知识点/多源讲解"


def is_developmental_problem_type(rel_path: str, frontmatter: dict[str, Any] | None = None) -> bool:
    """Return True when a 题型/ organizational note participates in a developmental problem-type graph."""
    norm = str(rel_path).replace("\\", "/").lstrip("./")
    if not norm.startswith("题型/按题型分类/"):
        return False
    if "来源说明/" in norm or Path(norm).name == "来源与整理说明.md":
        return False
    fm = frontmatter or {}
    if fm.get("developmental_graph") is True or fm.get("canvas_eligible") is True:
        return True
    for k in DEVELOPMENTAL_TYPE_EDGE_KEYS:
        val = fm.get(k)
        if isinstance(val, list) and val:
            return True
        if isinstance(val, str) and val.strip():
            return True
    return False


def is_canvas_eligible(
    rel_path: str,
    frontmatter: dict[str, Any] | None = None,
    *,
    has_relational_edges: bool | None = None,
) -> tuple[bool, str]:
    """Enforce the two-condition first-principles Canvas eligibility rule:
    1. Must belong to an organizational layer (not an atomic, summary, or catalog note).
    2. Must exhibit substantive relational/developmental connectivity (e.g. 知识串联 lesson/chapter
       deduction graph, or developmental 题型/按题型分类/ network).
    """
    norm = str(rel_path).replace("\\", "/").lstrip("./")
    cat = canonical_category(norm)
    fm = frontmatter or {}

    if cat == "知识串联":
        fname = Path(norm).name
        title = str(fm.get("title") or fname)
        if any(tok in fname or tok in title for tok in FORBIDDEN_EXTENSION_CANVAS_TOKENS):
            return False, "extension_or_summary_unit_forbidden_canvas"
        if fm.get("organizer_role") in {"extension-unit", "chapter-summary", "pure-navigation"}:
            return False, "non_lesson_organizer_forbidden_canvas"
        return True, "eligible_knowledge_chain_organization"

    if cat == "题型":
        if norm.startswith("题型/按章节分类/"):
            return False, "chapter_exercise_page_forbidden_canvas"
        if any(tok in norm for tok in FORBIDDEN_EXERCISE_CANVAS_TOKENS):
            return False, "sync_exercise_or_exam_forbidden_canvas"
        if is_developmental_problem_type(norm, fm) or has_relational_edges is True:
            return True, "eligible_developmental_problem_type_network"
        return False, "problem_type_without_developmental_relations"

    return False, f"non_organizational_or_forbidden_category:{cat}"


def id_prefix_for_kind(kind: str, rel_path: str = "") -> str:
    """Return canonical single-letter Mathmap/KnowledgeGraph global ID prefix."""
    k = str(kind or "").strip()
    if k == "knowledge":
        return "K"
    if k in {"source_explanation", "knowledge_explanation", "多源讲解", "知识讲解"}:
        return "E"
    if k in {"summary_knowledge", "总结性知识点", "知识总结"}:
        return "S"
    if k in {"deep_understanding", "二次理解"}:
        return "D"
    if k in {"usage_method", "使用方法"}:
        return "U"
    if k in {"knowledge_map", "知识图谱"}:
        return "M"
    if k in {"problem", "问题袋"}:
        return "P"
    if k in {"tip", "小提示"}:
        return "T"
    if k in {"convention", "约定与规定"}:
        return "R"
    if k in {"fun_knowledge", "趣味知识"}:
        return "F"
    if k in {"concept", "formula", "concept_formula"}:
        return "C"
    if k == "focus":
        return "H"
    if k == "question":
        return "Q"
    if k == "answer":
        return "A"
    if rel_path:
        cat = canonical_category(rel_path)
        spec = DIRECTORY_SPECS.get(cat)
        if spec and spec.id_prefix:
            return spec.id_prefix
    return "U"
