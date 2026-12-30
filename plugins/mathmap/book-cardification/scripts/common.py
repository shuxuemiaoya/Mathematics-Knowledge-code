#!/usr/bin/env python3
"""Shared constants, open category resolver, YAML serialization, ID generation, and path helpers."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import quote

SCHEMA_VERSION = "book-cardification/v2"

# Built-in flat card container directories (openly extensible via block-level `folder`/`kind`)
CONTAINER_DIRS: dict[str, str] = {
    "knowledge": "讲解性知识点",
    "summary_knowledge": "总结性知识点",
    "usage_method": "使用方法",
    "deep_understanding": "二次理解",
    "knowledge_map": "知识图谱",
    "problem": "问题袋",
    "tip": "小提示",
    "convention": "约定与规定",
    "fun_knowledge": "趣味知识",
    "concept": "概念或公式/概念",
    "formula": "概念或公式/公式",
    "focus": "概念或公式/重点",
    "question": "习题",
    "answer": "习题/解析",
}

# Built-in image pool roots per KnowledgeGraph 图片存放规范
ATTACHMENT_ROOTS: dict[str, str] = {
    "knowledge": "讲解性知识点/attachments",
    "summary_knowledge": "总结性知识点/attachments",
    "usage_method": "使用方法/attachments",
    "deep_understanding": "二次理解/attachments",
    "knowledge_map": "知识图谱/attachments",
    "problem": "问题袋/attachments",
    "tip": "小提示/attachments",
    "convention": "约定与规定/attachments",
    "fun_knowledge": "趣味知识/attachments",
    "concept": "概念或公式/attachments",
    "formula": "概念或公式/attachments",
    "focus": "概念或公式/attachments",
    "question": "习题/attachments",
    "answer": "习题/解析/attachments",
}

ATTACHMENT_REL_PREFIX: dict[str, str] = {
    "knowledge": "attachments",
    "summary_knowledge": "attachments",
    "usage_method": "attachments",
    "deep_understanding": "attachments",
    "knowledge_map": "attachments",
    "problem": "attachments",
    "tip": "attachments",
    "convention": "attachments",
    "fun_knowledge": "attachments",
    "concept": "../attachments",
    "formula": "../attachments",
    "focus": "../attachments",
    "question": "attachments",
    "answer": "attachments",
}

# Canonical Mathmap static YAML key orders (open content-defined properties append cleanly after)
YAML_KEY_ORDER: dict[str, list[str]] = {
    "knowledge": [
        "id",
        "kind",
        "title",
        "knowledge_number",
        "knowledge_role",
        "所属小节",
        "知识属性",
        "来源类型",
        "learning_objective",
        "先修知识",
        "约定与规定",
        "小提示",
        "二次理解",
        "使用方法",
        "趣味知识",
        "knowledge_refinement",
        "verified_corrections",
        "原文校核记录",
    ],
    "summary_knowledge": [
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
    "使用方法": [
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
    "deep_understanding": [
        "id",
        "kind",
        "title",
        "所属小节",
        "原栏目",
        "类别",
        "tags",
        "来源",
        "来源知识点",
        "关联卡片",
        "verified_corrections",
        "原文校核记录",
    ],
    "知识图谱": [
        "id",
        "kind",
        "title",
        "图谱层级",
        "类型",
        "覆盖范围",
        "tags",
        "来源",
        "相关知识点",
    ],
    "concept_formula": [
        "id",
        "kind",
        "title",
        "来源",
        "小提示",
        "verified_corrections",
        "原文校核记录",
    ],
    "focus": [
        "id",
        "kind",
        "title",
        "knowledge_id",
        "知识点",
        "verified_corrections",
        "原文校核记录",
    ],
    "convention": [
        "id",
        "kind",
        "title",
        "所属小节",
        "约定类型",
        "类别",
        "tags",
        "来源",
        "来源知识点",
        "涉及概念",
        "verified_corrections",
        "原文校核记录",
    ],
    "tip": [
        "id",
        "kind",
        "title",
        "所属小节",
        "原栏目",
        "类别",
        "tags",
        "来源",
        "来源知识点",
        "关联卡片",
        "verified_corrections",
        "原文校核记录",
    ],
    "fun_knowledge": [
        "id",
        "kind",
        "title",
        "所属小节",
        "类别",
        "tags",
        "来源",
        "来源知识点",
    ],
    "problem": [
        "id",
        "kind",
        "title",
        "所属小节",
        "引出知识点",
        "来源",
        "相关知识点",
        "相关概念",
        "公式",
        "verified_corrections",
        "原文校核记录",
    ],
    "question": [
        "id",
        "kind",
        "title",
        "所属小节",
        "subject_code",
        "question_role",
        "题目形式",
        "考查方法",
        "answer_ids",
        "solution_status",
        "knowledge_points",
        "knowledge_point_scopes",
        "相关知识点",
        "引出知识点",
        "相关使用方法",
        "chapter_classifications",
        "question_type_classifications",
        "来源",
    ],
    "answer": [
        "id",
        "kind",
        "title",
        "所属小节",
        "subject_code",
        "question_id",
        "所属例题",
        "解法",
        "来源",
    ],
}

YAML_REQUIRED_KEYS: dict[str, list[str]] = {
    "knowledge": ["id", "kind", "title", "knowledge_number", "learning_objective"],
    "summary_knowledge": ["id", "kind", "title", "learning_objective", "来源"],
    "使用方法": ["id", "kind", "title", "应用知识点", "来源"],
    "deep_understanding": ["id", "kind", "title", "类别", "来源", "来源知识点"],
    "知识图谱": ["id", "kind", "title", "来源"],
    "concept_formula": ["id", "kind", "title", "来源"],
    "focus": ["id", "kind", "title", "knowledge_id", "知识点"],
    "convention": ["id", "kind", "title", "类别", "来源", "来源知识点"],
    "tip": ["id", "kind", "title", "类别", "来源", "来源知识点"],
    "fun_knowledge": ["id", "kind", "title", "类别", "来源", "来源知识点"],
    "problem": ["id", "kind", "title", "引出知识点", "来源"],
    "question": ["id", "kind", "subject_code", "answer_ids", "solution_status", "来源"],
    "answer": ["id", "kind", "subject_code", "question_id", "来源"],
}

FORBIDDEN_YAML_KEYS: dict[str, set[str]] = {
    "knowledge": {"source_id", "source", "source_files", "source_node_keys", "所属组织", "来源"},
    "summary_knowledge": {"source_id", "source", "source_files", "source_node_keys", "所属组织", "canvas"},
    "使用方法": {"source_id", "source", "source_files", "source_node_keys", "canvas"},
    "deep_understanding": {"source_id", "source", "source_files", "source_node_keys"},
    "知识图谱": {"source_id", "source", "source_files", "source_node_keys", "canvas"},
    "concept_formula": {"source_id", "source", "source_files", "source_node_keys", "所属组织"},
    "focus": {"source_id", "source", "source_files", "source_node_keys", "所属组织"},
    "convention": {"source_id", "source", "source_files", "source_node_keys"},
    "tip": {"source_id", "source", "source_files", "source_node_keys"},
    "fun_knowledge": {"source_id", "source", "source_files", "source_node_keys"},
    "problem": {
        "source_id",
        "source",
        "source_files",
        "source_node_keys",
        "所属组织",
        "相关知识组织",
        "canvas",
    },
    "question": {"canvas"},
    "answer": {"canvas"},
}

BLOCK_TYPE_TO_KIND: dict[str, str] = {
    "knowledge": "knowledge",
    "summary_knowledge": "summary_knowledge",
    "usage_method": "使用方法",
    "deep_understanding": "deep_understanding",
    "knowledge_map": "知识图谱",
    "problem": "problem",
    "tip": "tip",
    "convention": "convention",
    "fun_knowledge": "fun_knowledge",
    "concept": "concept_formula",
    "formula": "concept_formula",
    "focus": "focus",
    "question": "question",
    "answer": "answer",
}

BLOCK_TYPE_LABELS: dict[str, str] = {
    "heading": "章节标题",
    "knowledge": "讲解性知识点",
    "summary_knowledge": "总结性知识点",
    "usage_method": "使用方法",
    "deep_understanding": "二次理解",
    "knowledge_map": "知识图谱",
    "problem": "问题袋",
    "tip": "小提示",
    "convention": "约定与规定",
    "fun_knowledge": "趣味知识",
    "concept": "概念",
    "formula": "公式",
    "question": "习题",
    "answer": "解析",
    "ignore": "忽略",
}

BLOCK_TYPE_COLORS: dict[str, tuple[int, int, int]] = {
    "heading": (95, 108, 123),
    "knowledge": (29, 114, 216),
    "summary_knowledge": (16, 132, 199),
    "usage_method": (217, 119, 6),
    "deep_understanding": (92, 61, 184),
    "knowledge_map": (0, 148, 184),
    "problem": (235, 122, 24),
    "tip": (34, 158, 84),
    "convention": (156, 54, 181),
    "fun_knowledge": (14, 154, 167),
    "concept": (59, 91, 219),
    "formula": (166, 30, 77),
    "question": (214, 48, 49),
    "answer": (232, 67, 147),
    "ignore": (160, 160, 160),
}

FILENAME_INVALID_RE = re.compile(r'[\\/:*?"<>|\r\n\t]+')
MULTISPACE_RE = re.compile(r"\s+")


def get_block_color(block_type: str) -> tuple[int, int, int]:
    if block_type in BLOCK_TYPE_COLORS:
        return BLOCK_TYPE_COLORS[block_type]
    digest = hashlib.sha256(block_type.encode("utf-8")).digest()
    return (60 + digest[0] % 150, 60 + digest[1] % 140, 60 + digest[2] % 150)


def resolve_container_info(block: dict[str, Any]) -> dict[str, str]:
    """Resolve flat folder, attachment pool, relative attachment prefix, kind, and file prefix for any block.

    Supports both built-in Mathmap categories and open content-defined custom categories.
    """
    btype = str(block.get("block_type") or "").strip()
    if btype in CONTAINER_DIRS and not block.get("folder"):
        folder = CONTAINER_DIRS[btype]
        att_root = ATTACHMENT_ROOTS[btype]
        att_rel = ATTACHMENT_REL_PREFIX[btype]
        kind = str(block.get("kind") or BLOCK_TYPE_TO_KIND.get(btype, btype)).strip()
        prefix_map = {
            "knowledge": "知识点-",
            "summary_knowledge": "总结-",
            "usage_method": "使用方法-",
            "deep_understanding": "二次理解-",
            "knowledge_map": "知识图谱-",
            "tip": "小提示-",
            "convention": "约定-",
            "fun_knowledge": "趣味知识-",
            "concept": "概念-",
            "formula": "公式-",
            "focus": "重点-",
        }
        file_prefix = str(block.get("file_prefix") or prefix_map.get(btype, "")).strip()
        return {
            "folder": folder,
            "attachment_root": att_root,
            "attachment_rel_prefix": att_rel,
            "kind": kind,
            "file_prefix": file_prefix,
        }

    # Open content-defined category
    raw_folder = str(block.get("folder") or block.get("kind") or btype or "未分类").strip()
    folder = sanitize_filename(raw_folder, max_len=36)
    kind = str(block.get("kind") or folder).strip()
    raw_prefix = block.get("file_prefix")
    file_prefix = str(raw_prefix).strip() if raw_prefix is not None else f"{folder}-"
    return {
        "folder": folder,
        "attachment_root": f"{folder}/attachments",
        "attachment_rel_prefix": "attachments",
        "kind": kind,
        "file_prefix": file_prefix,
    }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_local_id(prefix: str, seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:14]
    return f"{prefix}{digest}"


def make_source_short_label(source_label: str, book_title: str = "") -> str:
    """Derive a clean, concise source label for multi-source file disambiguation suffixes."""
    raw = str(source_label or book_title or "来源").strip()
    cleaned = re.sub(r"[《》【】\[\]「」『』]", "", raw)
    cleaned = re.sub(r"版\s*", "", cleaned)
    cleaned = re.sub(r"\s+", "", cleaned)
    cleaned = sanitize_filename(cleaned, max_len=28)
    return cleaned or "来源"


def question_fingerprint(body: str) -> str:
    """Compute a normalized content fingerprint for exact question deduplication."""
    text = str(body or "").strip()
    # Strip leading question label like `例 1`, `变式 2-1`, `1.`, `（2）`
    text = re.sub(r"^(?:例\s*\d+(?:[-—]\d+)?|变式\s*\d*(?:[-—]\d+)?|\d+[.、．])\s*", "", text)
    # Remove trailing answer embeds
    text = re.sub(r"!\[\]\([^)]*解析/[^)]+\)", "", text)
    # Normalize whitespace and fullwidth punctuation while preserving LaTeX and image SHA filenames
    text = re.sub(r"\s+", "", text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sanitize_filename(name: str, max_len: int = 80) -> str:
    # Preserve semantic math asterisk (e.g. N* -> N＊) instead of stripping it silently
    text = str(name or "").strip().replace("*", "＊")
    cleaned = FILENAME_INVALID_RE.sub(" ", text)
    cleaned = cleaned.replace("：", "-").replace(":", "-")
    cleaned = MULTISPACE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+([（(）)])", r"\1", cleaned).strip(" .-_")
    if not cleaned:
        cleaned = "未命名"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .-_")
    return cleaned


def strip_known_prefix(title: str, prefixes: tuple[str, ...]) -> str:
    text = str(title or "").strip()
    for p in prefixes:
        if p and text.startswith(p):
            text = text[len(p) :].lstrip(" -：:")
            break
    return text or str(title or "").strip()


RECOGNIZED_PROBLEM_ACTIVITIES: tuple[str, ...] = (
    "阅读与思考",
    "探究与发现",
    "回顾与思考",
    "观察·思考",
    "观察思考",
    "思考·交流",
    "思考交流",
    "尝试·思考",
    "尝试思考",
    "尝试·交流",
    "尝试交流",
    "观察·交流",
    "观察交流",
    "操作·思考",
    "操作思考",
    "操作·交流",
    "操作交流",
    "操作活动",
    "回顾·反思",
    "回顾反思",
    "情境引入",
    "做一做",
    "想一想",
    "议一议",
    "试一试",
    "思考",
    "探究",
    "观察",
    "讨论",
    "问题",
)

_CANONICAL_ACTIVITY_MAP: dict[str, str] = {
    "观察思考": "观察·思考",
    "思考交流": "思考·交流",
    "尝试思考": "尝试·思考",
    "尝试交流": "尝试·交流",
    "观察交流": "观察·交流",
    "操作思考": "操作·思考",
    "操作交流": "操作·交流",
    "回顾反思": "回顾·反思",
}


def normalize_problem_filename(
    activity_prefix: str,
    title: str,
    *,
    source_column: str = "",
) -> str:
    """Normalize problem-bag filename without double-prefixing (e.g. avoid `问题-观察思考-...`)."""
    raw_title = str(title or "").strip()
    raw_prefix = str(activity_prefix or "").strip()
    raw_col = str(source_column or "").strip()

    chosen_prefix = raw_prefix
    if raw_col and (not chosen_prefix or chosen_prefix == "问题"):
        chosen_prefix = raw_col

    stripped_generic = re.sub(r"^问题[\s\-：:]+", "", raw_title).strip()
    if stripped_generic != raw_title and any(
        stripped_generic.startswith(act + "-") or stripped_generic.startswith(act + "：") or stripped_generic.startswith(act + ":")
        for act in RECOGNIZED_PROBLEM_ACTIVITIES
        if act != "问题"
    ):
        raw_title = stripped_generic

    detected_act = ""
    rest_title = raw_title
    for act in RECOGNIZED_PROBLEM_ACTIVITIES:
        m = re.match(rf"^{re.escape(act)}(?:[\s\-：:]+(.*))?$", raw_title)
        if m:
            detected_act = act
            rest_title = (m.group(1) or "").strip()
            break

    if detected_act:
        canonical_act = _CANONICAL_ACTIVITY_MAP.get(detected_act, detected_act)
        if raw_col and detected_act in _CANONICAL_ACTIVITY_MAP and _CANONICAL_ACTIVITY_MAP[detected_act] == raw_col:
            canonical_act = raw_col
        elif chosen_prefix and chosen_prefix != "问题" and _CANONICAL_ACTIVITY_MAP.get(detected_act) == chosen_prefix:
            canonical_act = chosen_prefix
        prefix = sanitize_filename(canonical_act, max_len=20).rstrip("-：:")
        clean_rest = sanitize_filename(rest_title, max_len=70) if rest_title else ""
        return f"{prefix}-{clean_rest}" if clean_rest else prefix

    prefix = sanitize_filename(chosen_prefix or "问题", max_len=20).rstrip("-：:")
    clean_title = sanitize_filename(raw_title, max_len=70)
    if clean_title.startswith(f"{prefix}-"):
        return clean_title
    if clean_title == prefix:
        return prefix
    clean_title = re.sub(rf"^{re.escape(prefix)}[\s\-：:]+", "", clean_title).strip()
    return f"{prefix}-{clean_title or '未命名'}"


def format_md_path(rel_path: str) -> str:
    """Format a relative path for Markdown links: keep CJK readable, escape spaces/parens."""
    rel = rel_path.replace("\\", "/")
    parts = rel.split("/")
    encoded: list[str] = []
    for part in parts:
        out = []
        for ch in part:
            if ch in " ()[]#%":
                out.append(quote(ch, safe=""))
            else:
                out.append(ch)
        encoded.append("".join(out))
    return "/".join(encoded)


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    return json.dumps(text, ensure_ascii=False)


def serialize_frontmatter(data: dict[str, Any], key_order: list[str] | None = None) -> str:
    """Serialize a flat Mathmap YAML frontmatter block cleanly without PyYAML dependency."""
    keys: list[str] = []
    if key_order:
        for k in key_order:
            if k in data:
                keys.append(k)
        for k in data:
            if k not in keys:
                keys.append(k)
    else:
        keys = list(data.keys())

    lines = ["---"]
    for key in keys:
        val = data[key]
        if val is None:
            continue
        if isinstance(val, list):
            items = ", ".join(_yaml_scalar(v) for v in val)
            lines.append(f"{key}: [{items}]")
        else:
            lines.append(f"{key}: {_yaml_scalar(val)}")
    lines.append("---")
    return "\n".join(lines)


def parse_frontmatter(text: str) -> tuple[dict[str, Any], list[str], str]:
    """Parse simple flat Mathmap YAML frontmatter into (dict, key_order, body)."""
    if not text.startswith("---\n"):
        return {}, [], text
    end = text.find("\n---", 4)
    if end == -1:
        return {}, [], text
    raw_yaml = text[4:end]
    rest = text[end + 4 :]
    if rest.startswith("\n"):
        rest = rest[1:]
    if rest.startswith("\n"):
        rest = rest[1:]

    result: dict[str, Any] = {}
    keys: list[str] = []
    current_list_key: str | None = None
    for line in raw_yaml.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if current_list_key is not None and re.match(r"^\s+-\s+", line):
            item_raw = re.sub(r"^\s+-\s+", "", line).strip()
            result[current_list_key].append(_parse_yaml_value(item_raw))
            continue
        if ":" not in line:
            current_list_key = None
            continue
        k, raw_v = line.split(":", 1)
        k = k.strip()
        raw_v = raw_v.strip()
        keys.append(k)
        if raw_v == "":
            result[k] = []
            current_list_key = k
        else:
            result[k] = _parse_yaml_value(raw_v)
            current_list_key = None
    return result, keys, rest


def _parse_yaml_value(raw: str) -> Any:
    if raw == "[]":
        return []
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw.startswith("[") and raw.endswith("]"):
        try:
            return json.loads(raw)
        except Exception:
            inner = raw[1:-1].strip()
            if not inner:
                return []
            return [item.strip().strip('"').strip("'") for item in inner.split(",")]
    if (raw.startswith('"') and raw.endswith('"')) or (raw.startswith("'") and raw.endswith("'")):
        try:
            return json.loads(raw)
        except Exception:
            return raw[1:-1]
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    return raw


def parse_page_range(spec: str | None, total_pages: int) -> list[int]:
    """Parse '1-5,7,10-12' into sorted 1-based page numbers within [1, total_pages]."""
    if not spec or spec.strip().lower() in {"all", "*"}:
        return list(range(1, total_pages + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo = max(1, int(lo_s.strip()))
            hi = min(total_pages, int(hi_s.strip()))
            if hi < lo:
                raise ValueError(f"Invalid page range segment: {part}")
            pages.update(range(lo, hi + 1))
        else:
            p = int(part)
            if 1 <= p <= total_pages:
                pages.add(p)
    result = sorted(pages)
    if not result:
        raise ValueError(f"Page spec '{spec}' selected 0 pages (total_pages={total_pages})")
    return result


def clamp_bbox(bbox: list[int | float]) -> list[int]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return [0, 0, 1000, 1000]
    y1, x1, y2, x2 = [int(round(float(v))) for v in bbox]
    y1 = max(0, min(999, y1))
    x1 = max(0, min(999, x1))
    y2 = max(y1 + 1, min(1000, y2))
    x2 = max(x1 + 1, min(1000, x2))
    return [y1, x1, y2, x2]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
