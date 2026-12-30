"""Published mathematics view. The reviewed organization pages define order and membership."""
from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote

from canvas_migration_utils import identifier, link, validate_canvas
from import_book_chunks import _parse_yaml_map, _split_frontmatter
from subject_profiles import MATH_VIEW, MATH_VIEW_MASTER, MATH_VIEW_ROOT

ROLES = {"lesson-unit", "extension-unit", "summary-unit"}
WIKI = re.compile(r"(!?)\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
MD = re.compile(r"!?\[[^\]\n]*\]\(([^)\n]+)\)")


def properties(path):
    return _parse_yaml_map(_split_frontmatter(path.read_text(encoding="utf-8-sig"))[0])


def _book_order(book):
    grade = re.search(r"([一二三四五六七八九])(?:年级|册)", book)
    stage = next((i for i, x in enumerate(("小学", "初中", "必修", "高中")) if x in book), 4)
    return (stage, "选择性" in book, "一二三四五六七八九".find(grade[1]) if grade else 0, "下册" in book, book)


def collect(mm):
    """Exclude exposition fragments and retained drafts absent from the book's directory."""
    books = defaultdict(dict)
    for path in sorted((mm / "知识串联").rglob("*.md")):
        rel = path.relative_to(mm).as_posix()
        meta = properties(path)
        if meta.get("organizer_role") not in ROLES:
            continue
        book = rel.split("/")[1]
        books[book][rel] = meta
    lessons = {}
    for book in sorted(books, key=_book_order):
        org = mm / "组织层" / (book + ".md")
        if not org.exists():
            # Some small pre-directory vaults have only a lesson tree.
            lessons.update(books[book])
            continue
        body = _split_frontmatter(org.read_text(encoding="utf-8-sig"))[1]
        for match in re.finditer(WIKI.pattern + "|" + MD.pattern, body):
            target = unquote(match[2] or match[4]).split("#")[0]
            target = target.removeprefix("../").removeprefix(mm.name + "/")
            if not target.startswith("知识串联/" + book + "/"):
                continue
            rel = target.removesuffix(".md") + ".md"
            if rel in books[book]:
                lessons[rel] = books[book][rel]
            elif not (mm / rel).is_file():
                raise ValueError("Broken organization link: " + rel)
        if not books[book].keys() & lessons.keys():
            raise ValueError("No lesson entries in " + str(org))
    if not lessons:
        raise ValueError("No published knowledge chains")
    return lessons


def lesson_id(rel, meta):
    return str(meta.get("id") or meta.get("local_id") or identifier(MATH_VIEW, rel))


def chapters(lessons):
    groups = defaultdict(lambda: defaultdict(list))
    for rel in lessons:
        parts = rel.split("/")
        groups[parts[1]][parts[2] if len(parts) > 3 else parts[1]].append(rel)
    return groups


def detail_path(mm, meta):
    for value in meta.get("canvas") or []:
        match = WIKI.fullmatch(str(value))
        if match:
            rel = match[2].removeprefix(mm.name + "/")
            if rel.startswith(MATH_VIEW_ROOT + "/四层/"):
                return rel
    return None


def render(mm, lessons, old=None):
    """Retain the geometry of completed books. New books start below the existing view."""
    books = chapters(lessons)
    count = sum(map(len, books.values()))
    data = old or {"nodes": [], "edges": []}
    nodes, edges = data["nodes"], data["edges"]
    meta = data.setdefault("mathmap", {})
    existing = set(meta.get("systems", []))
    if existing - books.keys():
        raise ValueError("Retiring a published book requires review")
    header = f"# {MATH_VIEW} · 数学知识串联\n\n{len(books)} 册教材　／　{count} 章与单元　／　{len(lessons)} 篇知识串联"
    if not old:
        nodes.extend([
            dict(id="25218a7cdf009eca", type="text", x=0, y=-370, width=1264, height=176, text=header),
            dict(id="2a57be0b3e6ead4f", type="text", x=1330, y=-370, width=1114, height=176,
                 text="## 阅读顺序\n\n每册从左至右分列，列内从上至下阅读。箭头表示章内原书顺序。"),
        ])
    for node in nodes:
        if node["id"] == "25218a7cdf009eca":
            node["text"] = re.sub(r"\d+ 册教材　／　\d+ 章与单元　／　\d+ 篇知识串联",
                                  header.split("\n")[-1], node["text"])
    meta.update(schema_version="lesson-overview/v1", view=MATH_VIEW, level="知识串联总图",
                systems=list(books), lesson_count=len(lessons), chapter_count=count, edge_semantics="章内原书顺序")
    bottom = max(n["y"] + n["height"] for n in nodes)
    for i, book in enumerate(b for b in books if b not in existing):
        if i % 4 == 0:
            top = bottom + 194
        left = (i % 4) * 2040
        group = dict(id=identifier("book", book), type="group", label=book, color="5" if "小学" in book else "6",
                     x=left, y=top, width=1896, height=0)
        nodes.append(group)
        l1 = f"{MATH_VIEW_ROOT}/一层/canvas-{book}.canvas"
        title = link(MATH_VIEW_MASTER, l1, book) if (mm / l1).is_file() else book
        nodes.append(dict(id=identifier("title", book), type="text", text="## " + title,
                          x=left+42, y=top+36, width=1812, height=90, color=group["color"]))
        y, col, seq = top + 194, 0, 0
        heights = [162 + 156 * len(items) for items in books[book].values()]
        for (chapter, items), height in zip(books[book].items(), heights):
            if col < 3 and y > top+194 and y+height > top+194+sum(heights)/4 + height/2:
                col, y = col+1, top+194
            x = left + 30 + col*461
            nodes.append(dict(id=identifier("chapter", book, chapter), type="group", label=chapter,
                              x=x, y=y, width=443, height=height-52))
            label = chapter
            for stem in (chapter, re.sub(r"^第.+?章 +", "", chapter)):
                l2 = f"{MATH_VIEW_ROOT}/二层/{book}/canvas-{stem}.canvas"
                if (mm / l2).is_file():
                    label = link(MATH_VIEW_MASTER, l2, chapter)
                    break
            nodes.append(dict(id=identifier("nav", book, chapter), type="text", text=f"**{label}**",
                              x=x+20, y=y+22, width=403, height=83))
            prev = None
            for j, rel in enumerate(items):
                seq += 1
                item = lessons[rel]
                nid = identifier(MATH_VIEW, rel)
                title = Path(rel).stem.removesuffix("（学习单元）")
                detail = detail_path(mm, item)
                more = link(MATH_VIEW_MASTER, detail, "课时详图") if detail else "学习单元"
                text = f"[[{mm.name}/{rel[:-3]}|{title}]]\n\n{seq:02d}　·　{more}"
                color = "2" if detail else ("4" if re.search("小结|复习|回顾", title) else "5")
                nodes.append(dict(id=nid, type="text", x=x+20, y=y+125+j*156, width=403, height=122,
                                  color=color, text=text, mathmap_file=f"{mm.name}/{rel}",
                                  mathmap_lesson_id=lesson_id(rel, item)))
                if prev:
                    edges.append(dict(id=identifier(prev, nid), fromNode=prev, fromSide="bottom",
                                      toNode=nid, toSide="top"))
                prev = nid
            y += height
            group["height"] = max(group["height"], y-top)
        bottom = max(bottom, top + group["height"])
    return data


def audit(mm, lessons, data):
    issues = []
    validate_canvas(data, mm.parent)
    links, ids = Counter(), {}
    rectangles = []
    for node in data["nodes"]:
        nid = node["id"]
        text = node.get("text", "")
        refs = [m[2].removesuffix(".md") + ".md" for m in WIKI.finditer(text)]
        if node.get("type") in {"file", "link"} or "mathmap_atom_id" in node or "![[" in text:
            issues.append(dict(code="non_lesson_node", node=nid))
        if refs or "mathmap_file" in node or "mathmap_lesson_id" in node:
            rel = str(node.get("mathmap_file", "")).removeprefix(mm.name + "/")
            if (rel not in lessons or refs != [mm.name + "/" + rel]
                    or node.get("mathmap_lesson_id") != lesson_id(rel, lessons[rel])):
                issues.append(dict(code="invalid_lesson_node", node=nid))
                continue
            links[rel] += 1
            ids[rel] = nid
        targets = []
        for m in MD.finditer(text):
            target = os.path.normpath(os.path.join(MATH_VIEW_ROOT, unquote(m[1])))
            if (not target.startswith(MATH_VIEW_ROOT + "/") or not target.endswith(".canvas")
                    or not (mm / target).is_file()):
                issues.append(dict(code="broken_view_link", target=target))
            targets.append(target)
        if refs:
            detail = detail_path(mm, lessons[rel])
            if targets != ([detail] if detail else []):
                issues.append(dict(code="wrong_detail_canvas", node=nid))
        if node["type"] != "group":
            x, y = node["x"], node["y"]
            right, bottom = x + node["width"], y + node["height"]
            if any(x < r and a < right and y < b and c < bottom for a, c, r, b in rectangles):
                issues.append(dict(code="overlapping_nodes", node=nid))
            rectangles.append((x, y, right, bottom))
    for rel in lessons:
        if links[rel] != 1:
            issues.append(dict(code="lesson_coverage", path=rel, count=links[rel]))
    books = chapters(lessons)
    expected = Counter((ids.get(a), ids.get(b)) for sections in books.values() for items in sections.values()
                       for a, b in zip(items, items[1:]))
    if Counter((e["fromNode"], e["toNode"]) for e in data["edges"]) != expected:
        issues.append(dict(code="invalid_chapter_order"))
    if data.get("mathmap", {}).get("view") != MATH_VIEW:
        issues.append(dict(code="wrong_canvas_view"))
    return dict(gate_passed=not issues, issues=issues, systems=list(books), lesson_count=len(lessons),
                lesson_covered=len(links), coverage_ratio=len(links)/len(lessons),
                canvas_path=f"{mm.name}/{MATH_VIEW_MASTER}", node_count=len(data["nodes"]), edge_count=len(data["edges"]))


class LessonProjection:
    """Map a reviewed package's explanation references to that source's teaching units."""

    def __init__(self, mm, source, path_map, canvas_map):
        self.mm = mm
        self.owners = defaultdict(dict)
        self.assignments = defaultdict(set)
        self.ids = {}
        keys = {}
        for key, unit in (source.get("units") or {}).items():
            dest = unit.get("destination", "").removeprefix(mm.name + "/")
            if dest.startswith(("讲解性知识点/", "知识点/")):
                keys[key] = keys[unit.get("global_id", key)] = mm.name + "/" + dest
        for item in source.get("active_lessons", []):
            dest = item["path"].removeprefix(mm.name + "/")
            path = (mm / dest).resolve()
            if not path.is_relative_to((mm / "知识串联").resolve()):
                raise ValueError("Invalid lesson destination " + dest)
            meta = properties(path)
            if meta.get("organizer_role") not in ROLES:
                continue
            lesson = mm.name + "/" + dest
            self.ids[lesson] = lesson_id(dest, meta)
            for i, kid in enumerate(meta.get("knowledge_local_ids") or meta.get("knowledge_ids") or [], 1):
                if kid in keys:
                    self.owners[keys[kid]][lesson] = i
            for value in meta.get("canvas", []):
                ref = WIKI.fullmatch(str(value))
                if ref:
                    self.assignments[ref[2]].add(lesson)
            for local, target in canvas_map.items():
                if local.startswith("canvas/四层/") and Path(local).stem == "canvas-" + Path(dest).stem:
                    self.assignments[target].add(lesson)
        # Source-relative assignments survive renamed destinations and duplicate lesson titles.
        self.by_source = {src: dest for src, dest in path_map.items() if dest in self.ids}

    def assign_package(self, package, canvas_map):
        for src, dest in self.by_source.items():
            path = (package / src).resolve()
            if path.is_relative_to(package) and path.is_file():
                for value in properties(path).get("canvas", []):
                    ref = WIKI.fullmatch(str(value))
                    if ref and ref[2] in canvas_map:
                        self.assignments[canvas_map[ref[2]]].add(dest)

    def project(self, data, canvas):
        level = Path(canvas).relative_to(self.mm.name, MATH_VIEW_ROOT).parts[0]
        context = set(self.assignments.get(canvas, ()))
        for node in data["nodes"]:
            for m in MD.finditer(node.get("text", "")):
                target = os.path.normpath(os.path.join(os.path.dirname(canvas), unquote(m[1])))
                context.update(self.assignments.get(target, ()))
        refs = []
        def resolve(target):
            dest = target.removesuffix(".md") + ".md"
            if not dest.startswith((self.mm.name + "/讲解性知识点/", self.mm.name + "/知识点/")):
                return None
            owners = self.owners[dest]
            candidates = context.intersection(owners) or set(owners)
            if len(candidates) != 1:
                raise ValueError(f"Ambiguous or missing lesson for {dest} in {canvas}: {sorted(candidates)}")
            lesson = next(iter(candidates))
            refs.append(lesson)
            return lesson

        for node in data["nodes"]:
            for key in ("file", "mathmap_file"):
                if node.get(key):
                    node[key] = resolve(node[key]) or node[key]
            def project_wiki(match):
                lesson = resolve(match[2])
                if not lesson:
                    return match[0]
                title = Path(lesson).stem
                step = self.owners[match[2].removesuffix(".md") + ".md"][lesson]
                alias = match[3] or ""
                if alias and alias.removeprefix("知识点-") != title and level != "二层":
                    title += f" · {step} {alias.removeprefix('知识点-')}"
                return f"[[{lesson[:-3]}|{title}]]"

            if "text" in node:
                text = WIKI.sub(project_wiki, node["text"])
                def project_md(match):
                    target = os.path.normpath(os.path.join(os.path.dirname(canvas), unquote(match[1])))
                    lesson = resolve(target)
                    return link(canvas, lesson, Path(lesson).stem) if lesson else match[0]
                text = MD.sub(project_md, text)
                if level == "四层" and text.startswith("# ") and len(context) == 1:
                    lesson = next(iter(context))
                    first, sep, rest = text.partition("\n")
                    if "[[" not in first:
                        text = f"# [[{lesson[:-3]}|{Path(lesson).stem}]]" + sep + rest
                        refs.append(lesson)
                node["text"] = text
            if refs:
                node.pop("mathmap_atom_id", None)
                node["mathmap_lesson_id"] = self.ids[refs[0]]
                if node.get("type") == "text":
                    node["mathmap_file"] = refs[0]
                refs.clear()
        for node in data["nodes"]:
            raw = unquote(json.dumps(node, ensure_ascii=False))
            if "/总结性知识点/" in raw and "/知识串联/" not in raw:
                raise ValueError("Standalone summary in " + canvas)
        if level != "一层":
            ids = [node["mathmap_lesson_id"] for node in data["nodes"] if "mathmap_lesson_id" in node]
            data.setdefault("mathmap", {})["lesson_ids"] = list(dict.fromkeys(ids))
        if re.search(r"/(?:讲解性知识点|知识点)/", unquote(json.dumps(data["nodes"], ensure_ascii=False))):
            raise ValueError("Unprojected explanation on " + canvas)


def same_projection(previous, proposed):
    """Keep registered aliases, lesson anchors and extra chapter portals on an unchanged graph."""
    if previous.get("edges") != proposed["edges"] or len(previous.get("nodes", [])) != len(proposed["nodes"]):
        return False
    for old, new in zip(previous["nodes"], proposed["nodes"]):
        if "mathmap_atom_id" in old:
            return False
        if old == new:
            continue
        a, b = dict(old), dict(new)
        old_text, new_text = a.pop("text", ""), b.pop("text", "")
        if old_text.startswith("# ") and new_text.startswith("# "):
            if a.get("height", 0) >= b.get("height", 0):
                a["height"] = b["height"]
            # A published header may also link to the lesson itself and supplementary units.
            def header(text):
                text = WIKI.sub(lambda m: m[2] if "/知识串联/" in m[2] else m[0], text)
                return text.splitlines()[0]
            if header(old_text) != header(new_text):
                return False
            a.pop("mathmap_file", None)
            b.pop("mathmap_file", None)
            a.pop("mathmap_lesson_id", None)
            b.pop("mathmap_lesson_id", None)
            old_text = "\n".join(old_text.splitlines()[1:])
            new_text = "\n".join(new_text.splitlines()[1:])
        if a != b:
            return False

        def signature(text):
            targets = []
            def strip_alias(match):
                if "/知识串联/" not in match[2]:
                    return match[0]
                targets.append(match[2])
                return ""
            return WIKI.sub(strip_alias, text).strip(), set(targets)

        body, targets = signature(old_text)
        desired, required = signature(new_text)
        if body != desired or not required.issubset(targets):
            return False
    return True
