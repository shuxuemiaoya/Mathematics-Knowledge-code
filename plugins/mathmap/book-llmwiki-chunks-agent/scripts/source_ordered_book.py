"""Render reviewed teaching units at their source positions, including interleaved extensions."""
from __future__ import annotations

from chunks_core import rel_md_link


def anchor(obj):
    if obj.get("heading_lines"):
        return min(obj["heading_lines"])
    for field in ("content_range", "section_intro_range", "source_range"):
        if obj.get(field):
            return obj[field][0]
    children = [
        x
        for key in ("lessons", "sections", "extension_units", "section_exercise_sets", "chapter_exercise_sets")
        for x in obj.get(key, [])
    ]
    return min((anchor(x) for x in children), default=10**9)


def chapter_events(chapter, atoms, lessons, exercises, paths):
    lesson_paths = {x["lesson_key"]: x["path"] for x in lessons}
    exercise_paths = {x["page_key"]: x["path"] for x in exercises}
    events = []
    def add(kind, obj, target=None, nested=False):
        events.append({"line": anchor(obj), "kind": kind, "object": obj, "path": target, "nested": nested})
    for a in atoms:
        if a["kind"] == "problem" and a.get("scope_key") == chapter["key"] and a.get("placement") == "chapter-intro":
            add("chapter-intro", a, paths[a["canonical_local_id"]])
    section_bounds = []
    for section in chapter.get("sections", []):
        add("section", section)
        ends = [x.get("content_range", [0, 0])[1] for x in [*section.get("lessons", []), *section.get("section_exercise_sets", [])]]
        section_bounds.append((anchor(section), max(ends, default=anchor(section))))
        for a in atoms:
            if a["kind"] == "problem" and a.get("scope_key") == section["key"] and a.get("placement") == "section-intro":
                add("section-intro", {**a, "reader_embedded_by_lesson": bool(section.get("lessons"))}, paths[a["canonical_local_id"]])
        for lesson in section.get("lessons", []):
            if lesson["key"] in lesson_paths:
                add("lesson", lesson, lesson_paths[lesson["key"]])
        for ex in section.get("section_exercise_sets", []):
            if ex["key"] in exercise_paths:
                add("section-ex", ex, exercise_paths[ex["key"]])
    for ext in chapter.get("extension_units", []):
        if ext["key"] in lesson_paths:
            nested = any(start <= anchor(ext) <= end for start, end in section_bounds)
            add("extension", ext, lesson_paths[ext["key"]], nested)
    for ex in chapter.get("chapter_exercise_sets", []):
        if ex["key"] in exercise_paths:
            add("chapter-ex", ex, exercise_paths[ex["key"]])
    return sorted(events, key=lambda event: event["line"])


def navigation_body(structure, atoms, lessons, exercises, paths, organization_path):
    output = ["# " + structure["book"]["source_label"], ""]
    for chapter in structure["chapters"]:
        events = chapter_events(chapter, atoms, lessons, exercises, paths)
        prefix = [e for e in events if e["line"] < anchor(chapter)]
        rest = [e for e in events if e["line"] >= anchor(chapter)]
        for event in prefix:
            title = event["object"]["title"]
            if not event.get("path"):
                output.extend(["## " + title, ""])
            else:
                output.extend(["## " + title, "", rel_md_link(organization_path, event["path"], title, embed=True), ""])
        output.extend(["## " + chapter["title"], ""])
        for event in rest:
            obj, kind = event["object"], event["kind"]
            if kind == "section":
                output.extend(["### " + obj["title"], ""])
            else:
                if kind in {"extension", "chapter-ex"}:
                    output.extend([("#### " if event["nested"] else "### ") + obj["title"], ""])
                title = obj.get("title") or event["path"].rsplit("/", 1)[-1][:-3]
                output.append(rel_md_link(organization_path, event["path"], title, embed=True))
        output.append("")
    return "\n".join(output).strip()


def reader_blocks(chapter, atoms, lessons, exercises, paths, chapter_reader, root_reader):
    chapter_output, root_prefix = [], []
    events = chapter_events(chapter, atoms, lessons, exercises, paths)
    chapter_lesson_paths = {e["path"] for e in events if e["kind"] in {"lesson", "extension"}}
    embedded_by_lessons = {
        item["local_id"] for lesson in lessons if lesson["path"] in chapter_lesson_paths
        for item in lesson.get("teaching_sequence", []) if item.get("local_id")
    }
    embedded_by_lessons.update(
        lid for lesson in lessons if lesson["path"] in chapter_lesson_paths
        for lid in lesson.get("leading_problem_ids", [])
    )
    for event in events:
        obj, kind, target = event["object"], event["kind"], event["path"]
        if event["line"] < anchor(chapter):
            root_prefix.extend(["## " + obj["title"], rel_md_link(root_reader, target, obj["title"], embed=True)])
            continue
        if kind == "section":
            chapter_output.append("## " + obj["title"])
            continue
        if kind in {"chapter-intro", "section-intro"} and obj["canonical_local_id"] in embedded_by_lessons:
            continue
        if kind in {"extension", "chapter-ex", "section-ex"}:
            level = "### " if event["nested"] or kind == "section-ex" else "## "
            chapter_output.append(level + obj["title"])
        chapter_output.append(rel_md_link(chapter_reader, target, obj.get("title", ""), embed=True))
    return chapter_output, root_prefix
