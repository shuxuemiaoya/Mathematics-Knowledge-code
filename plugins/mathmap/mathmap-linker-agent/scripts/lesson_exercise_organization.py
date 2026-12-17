#!/usr/bin/env python3
"""Organize lesson-level independent practice exercises into dedicated 题型 notes.

Implements the lesson exercise organization contract (from ecc3870b):
- Independent practice exercises under a lesson unit's `## 本节练习` are consolidated into
  `Mathmap/题型/按章节分类/<教材>/<章>/<知识点名称>练习.md` (`organizer_role: "source-exercise-page"`).
- The exercise note carries bidirectional `相关知识组织` back to the lesson unit and embeds
  all member `Q*.md` atoms in source order with empty-label `![](...)` embeds (no `#` heading,
  no Canvas files ever created).
- The lesson unit sets YAML `相关练习组织: ["[[<exercise_page_path>]]"]` (preserving any
  existing `相关练习组织（范围关联）`) and embeds the single exercise page under `## 本节练习`.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import quote, unquote

from import_book_graph import body, frontmatter
from refine_knowledge import property_set


SECTION_RE = re.compile(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |^<!-- BEGIN |\Z)")
EMBED_RE = re.compile(r"(?m)^!\[\]\(([^\n)]+)\)[ \t]*$")


def _embed(owner: str, target: str) -> str:
    relative = os.path.relpath(target, str(Path(owner).parent)).replace(os.sep, "/")
    return "![](" + quote(relative, safe="/.-_") + ")"


def derive_exercise_page_path(lesson_path: str, title: str, output: str = "Mathmap") -> str:
    """Map `Mathmap/知识串联/<book>/<chapter>/.../<lesson>.md` to
    `Mathmap/题型/按章节分类/<book>/<chapter>/<title>练习.md`."""
    rel = Path(lesson_path)
    parts = list(rel.parts)
    prefix = list(Path(output).parts) + ["知识串联"]
    if parts[: len(prefix)] != prefix or len(parts) < len(prefix) + 2:
        raise ValueError(f"Lesson path is outside {output}/知识串联/<book>/: {lesson_path}")
    rest = parts[len(prefix) :]  # [<book>, <chapter?>, ..., <filename>]
    book = rest[0]
    chapter_parts = [rest[1]] if len(rest) >= 3 else []
    clean_title = title.strip()
    if not clean_title.endswith("练习"):
        clean_title += "练习"
    return Path(output, "题型", "按章节分类", book, *chapter_parts, clean_title + ".md").as_posix()


def build_lesson_exercise_page(
    lesson_path: str,
    lesson_props: dict,
    question_paths: list[str],
    output: str = "Mathmap",
    exercise_page_path: str | None = None,
) -> tuple[str, str]:
    """Build a standardized `source-exercise-page` Markdown note for a lesson's practice exercises."""
    if not question_paths:
        raise ValueError(f"Cannot build empty exercise page for {lesson_path}")
    title = str(lesson_props.get("title") or Path(lesson_path).stem)
    page_path = exercise_page_path or derive_exercise_page_path(lesson_path, title, output=output)
    ex_title = title if title.endswith("练习") else title + "练习"
    sid = str(lesson_props.get("source_id") or "")
    org_key = str(lesson_props.get("source_organizer_key") or "lesson")
    kid = str(lesson_props.get("knowledge_id") or Path(lesson_path).stem)
    member_ids = [Path(qp).stem for qp in question_paths]
    props: dict = {
        "id": f"{sid}:{org_key}:exercise:{kid}" if sid else f"exercise:{kid}",
        "node_type": "organizer",
        "view": "question",
    }
    for key in ("source_id", "system_id", "source"):
        if lesson_props.get(key) is not None:
            props[key] = lesson_props[key]
    props["title"] = ex_title
    for key in ("source_file", "source_organizer_key", "parent_source_key"):
        if lesson_props.get(key) is not None:
            props[key] = lesson_props[key]
    props["organizer_role"] = "source-exercise-page"
    props["source_order_preserved"] = True
    props["classification_dimension"] = "chapter"
    props["member_atom_ids"] = member_ids
    if lesson_props.get("所属组织"):
        props["所属组织"] = lesson_props["所属组织"]
    props["相关知识组织"] = [f"[[{lesson_path}]]"]

    embeds = "\n\n".join(_embed(page_path, qp) for qp in question_paths)
    content = frontmatter(props) + "\n" + embeds + "\n"
    return page_path, content


def update_lesson_practice_section(
    lesson_text: str,
    lesson_path: str,
    exercise_page_path: str,
) -> str:
    """Set YAML `相关练习组织` and replace `## 本节练习` with the organized exercise page embed."""
    updated = property_set(lesson_text, "相关练习组织", [f"[[{exercise_page_path}]]"])
    practice_block = f"## 本节练习\n\n{_embed(lesson_path, exercise_page_path)}\n\n"
    sections = {m.group(1).strip(): m for m in SECTION_RE.finditer(updated)}
    if "本节练习" in sections:
        m = sections["本节练习"]
        updated = updated[: m.start()] + practice_block + updated[m.end() :]
    else:
        marker = re.search(r"(?m)^<!-- BEGIN ", updated)
        if marker:
            updated = updated[: marker.start()].rstrip() + "\n\n" + practice_block + updated[marker.start() :]
        else:
            updated = updated.rstrip() + "\n\n" + practice_block.rstrip() + "\n"
    return updated


def audit_lesson_exercise_organization(vault: Path, lesson_path: str, output: str = "Mathmap") -> list[dict]:
    """Validate bidirectional links, embeds, role metadata, and Canvas boundary for a lesson exercise page."""
    vault = Path(vault).resolve()
    lesson_file = vault / lesson_path
    errors: list[dict] = []
    if not lesson_file.is_file():
        return [{"kind": "missing_lesson_file", "path": lesson_path}]
    text = lesson_file.read_text(encoding="utf-8")
    front = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not front:
        return [{"kind": "lesson_missing_frontmatter", "path": lesson_path}]
    props = {}
    for line in front.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep:
            try:
                props[k.strip()] = json.loads(v)
            except ValueError:
                props[k.strip()] = v.strip()
    linked = props.get("相关练习组织")
    if not linked:
        return errors
    if not isinstance(linked, list):
        errors.append({"kind": "lesson_exercise_property_not_list", "path": lesson_path})
        return errors
    sections = {m.group(1).strip(): m.group(2) for m in SECTION_RE.finditer(body(text))}
    practice_body = sections.get("本节练习", "")
    embedded_paths = []
    for em in EMBED_RE.finditer(practice_body):
        resolved = (lesson_file.parent / unquote(em.group(1))).resolve()
        if resolved.is_relative_to(vault):
            embedded_paths.append(resolved.relative_to(vault).as_posix())
    for raw_link in linked:
        wm = re.fullmatch(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]", str(raw_link).strip())
        if not wm:
            errors.append({"kind": "lesson_exercise_invalid_wikilink", "path": lesson_path, "target": raw_link})
            continue
        target_rel = wm.group(1)
        if not target_rel.endswith(".md"):
            target_rel += ".md"
        target_file = vault / target_rel
        if not target_file.is_file():
            errors.append({"kind": "lesson_exercise_page_missing", "path": lesson_path, "target": target_rel})
            continue
        if target_rel not in embedded_paths:
            errors.append({"kind": "lesson_exercise_page_not_embedded", "path": lesson_path, "target": target_rel})
        # Verify no sibling .canvas was generated for the exercise page
        if target_file.with_suffix(".canvas").exists():
            errors.append({"kind": "lesson_exercise_forbidden_canvas", "path": target_rel})
        ex_text = target_file.read_text(encoding="utf-8")
        ex_front = re.match(r"\A---\n(.*?)\n---\n", ex_text, re.S)
        if not ex_front:
            errors.append({"kind": "lesson_exercise_missing_frontmatter", "path": target_rel})
            continue
        ex_props = {}
        for line in ex_front.group(1).splitlines():
            k, sep, v = line.partition(":")
            if sep:
                try:
                    ex_props[k.strip()] = json.loads(v)
                except ValueError:
                    ex_props[k.strip()] = v.strip()
        if ex_props.get("organizer_role") != "source-exercise-page":
            errors.append({"kind": "lesson_exercise_wrong_role", "path": target_rel})
        backlinks = ex_props.get("相关知识组织") or []
        if f"[[{lesson_path}]]" not in backlinks:
            errors.append({"kind": "lesson_exercise_missing_backlink", "path": target_rel, "lesson": lesson_path})
        ex_body = body(ex_text)
        if re.search(r"^#{1,6}\s+", ex_body, re.M):
            errors.append({"kind": "lesson_exercise_has_heading", "path": target_rel})
        q_embeds = [
            Path(unquote(em.group(1))).stem for em in EMBED_RE.finditer(ex_body)
        ]
        if not q_embeds:
            errors.append({"kind": "lesson_exercise_empty_questions", "path": target_rel})
        member_ids = ex_props.get("member_atom_ids") or []
        if member_ids and set(member_ids) != set(q_embeds):
            errors.append({"kind": "lesson_exercise_member_mismatch", "path": target_rel})
    return errors
