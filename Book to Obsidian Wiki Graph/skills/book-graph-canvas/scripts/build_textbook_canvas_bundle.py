#!/usr/bin/env python3
"""Build a source-backed, three-level textbook Canvas bundle.

The reviewed split controls ownership and the reviewed graph contributes only
explicit semantic edges. Source-order fallback edges are labelled as navigation.
Exercises stay in Markdown; section maps show one portal per practice owner.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import urllib.parse
from collections import defaultdict
from pathlib import Path
from typing import Any

from preview_canvas import render_payload


CARD_W, CARD_H = 280, 78
CARD_STEP_X, CARD_STEP_Y = 420, 188
GROUP_PAD_X, GROUP_PAD_Y = 56, 76
GROUP_GAP = 160
TEACHING_CATEGORIES = {"knowledge", "method", "reading", "history", "tool"}


def stable_id(kind: str, key: str) -> str:
    return hashlib.sha256(f"{kind}:{key}".encode("utf-8")).hexdigest()[:16]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def serialized(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def safe_name(value: str) -> str:
    value = re.sub(r"[^\w\u4e00-\u9fff]+", "-", value, flags=re.UNICODE).strip("-_")
    return value[:72] or "section"


def href(source: Path, target: Path) -> str:
    relative = Path(os.path.relpath(target, source.parent)).as_posix()
    return urllib.parse.quote(relative, safe="/._-~（）【】")


def linked(label: str, source: Path, target: Path) -> str:
    return f"[{label}]({href(source, target)})"


def text_node(key: str, label: str, x: int, y: int, *, color: str | None = None,
              width: int = CARD_W, height: int = CARD_H) -> dict[str, Any]:
    node: dict[str, Any] = {"id": stable_id("node", key), "type": "text",
                             "text": label, "x": x, "y": y,
                             "width": width, "height": height}
    if color:
        node["color"] = color
    return node


def group_node(key: str, label: str, x: int, y: int, width: int,
               height: int) -> dict[str, Any]:
    return {"id": stable_id("group", key), "type": "group", "label": label,
            "x": x, "y": y, "width": width, "height": height}


def edge(key: str, source_key: str, target_key: str, *, label: str,
         color: str | None = None, from_side: str = "right",
         to_side: str = "left") -> dict[str, Any]:
    item: dict[str, Any] = {"id": stable_id("edge", key),
                            "fromNode": stable_id("node", source_key),
                            "toNode": stable_id("node", target_key),
                            "fromSide": from_side, "toSide": to_side,
                            "label": label, "fromEnd": "none", "toEnd": "arrow"}
    if color:
        item["color"] = color
    return item


def category_dirs(profile: dict[str, Any]) -> dict[str, str]:
    return {item["role"]: item["directory"] for item in profile.get("categories", [])
            if item.get("enabled", True)}


class TextbookBundle:
    def __init__(self, profile: dict[str, Any], split: dict[str, Any],
                 graph: dict[str, Any], output: Path) -> None:
        source = profile["source"]["sha256"]
        if split.get("source_sha256") != source or graph.get("source_sha256") != source:
            raise ValueError("Canvas inputs do not match the frozen source")
        self.profile = profile
        self.nodes = split["nodes"]
        self.by_key = {node["key"]: node for node in self.nodes}
        if len(self.by_key) != len(self.nodes):
            raise ValueError("split node keys are not unique")
        self.children: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for node in self.nodes:
            if node.get("parent_key") is not None:
                self.children[node["parent_key"]].append(node)
        self.graph_edges = graph["edges"]
        self.book_root = Path(profile["paths"]["book_root"]).resolve()
        self.output = output.resolve()
        self.categories = category_dirs(profile)
        self.roots = [node for node in self.children["book-root"]
                      if (node.get("organizer_type") == "chapter" and
                          node.get("category") == "knowledge")
                      or (node.get("organizer_type") == "section" and
                          node.get("category") == "method")]
        if not self.roots:
            raise ValueError("textbook has no chapter or standalone method unit")
        self.root_paths = {
            node["key"]: self.output / "chapters" /
            f"{index:02d}-{safe_name(node['title'])}-{stable_id('chapter', node['key'])[:6]}.canvas"
            for index, node in enumerate(self.roots, 1)
        }
        self.sections: dict[str, list[dict[str, Any]]] = {}
        self.section_paths: dict[str, Path] = {}
        for root_index, root in enumerate(self.roots, 1):
            direct = self.children[root["key"]]
            sections = [node for node in direct
                        if node.get("category") != "exercise" and
                        (node.get("node_type") == "organizer" or self.visible(node))]
            if not sections:
                sections = [root]
            self.sections[root["key"]] = sections
            for section_index, section in enumerate(sections, 1):
                atoms = self.visible_atoms(section)
                if (section.get("category") != "knowledge" or
                        section.get("organizer_type") != "section" or
                        section.get("title", "").strip().endswith("小结") or
                        len(atoms) < 2):
                    continue
                if section["key"] in self.section_paths:
                    raise ValueError("section belongs to multiple chapter maps")
                self.section_paths[section["key"]] = (
                    self.output / "sections" /
                    f"{root_index:02d}-{section_index:02d}-{safe_name(section['title'])}-"
                    f"{stable_id('section', section['key'])[:6]}.canvas"
                )

    def descendants(self, key: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        pending = list(reversed(self.children[key]))
        while pending:
            item = pending.pop()
            result.append(item)
            pending.extend(reversed(self.children[item["key"]]))
        return result

    def note_path(self, node: dict[str, Any]) -> Path:
        directory = self.categories.get(node.get("category", "root"))
        target = self.book_root / directory / node["filename"] if directory else self.book_root / node["filename"]
        if not target.resolve().is_relative_to(self.book_root) or not target.is_file():
            raise ValueError(f"source-owned note is missing or outside book: {target}")
        return target

    def visible(self, node: dict[str, Any]) -> bool:
        if node.get("node_type") == "organizer" or node.get("category") not in TEACHING_CATEGORIES:
            return False
        children = self.children.get(node["key"], [])
        if (node.get("node_type") == "knowledge" and children
                and all(child.get("node_type") == "worked-example" for child in children)
                and min(child["start_line"] for child in children) == node["start_line"]
                and max(child["end_line"] for child in children) == node["end_line"]):
            # An example-only ownership bridge has no teaching text of its own.
            return False
        return True

    def visible_atoms(self, section: dict[str, Any]) -> list[dict[str, Any]]:
        members = self.descendants(section["key"])
        return ([section] if self.visible(section) else []) + [
            node for node in members if self.visible(node)
        ]

    def question_count(self, section: dict[str, Any]) -> int:
        return sum(node.get("category") == "exercise" and
                   node.get("node_type") != "organizer"
                   for node in self.descendants(section["key"]))

    def exercise_owners(self, section: dict[str, Any]) -> list[dict[str, Any]]:
        members = [section, *self.descendants(section["key"])]
        member_keys = {node["key"] for node in members}
        owners = []
        for node in members:
            if node.get("category") != "exercise" or node.get("node_type") != "organizer":
                continue
            parent = self.by_key.get(node.get("parent_key"))
            if parent and parent["key"] in member_keys and parent.get("category") == "exercise":
                continue
            count = sum(child.get("category") == "exercise" and
                        child.get("node_type") != "organizer"
                        for child in self.descendants(node["key"]))
            if count:
                owners.append(node)
        return owners

    def atom_card(self, node: dict[str, Any], canvas_path: Path,
                  x: int, y: int) -> dict[str, Any]:
        category = node.get("category")
        prefix = "✦ " if category == "knowledge" else "· "
        color = {"knowledge": "2", "method": "4", "reading": "5",
                 "history": "5", "tool": "5"}.get(category, "2")
        return text_node(f"atom:{node['key']}",
                         linked(prefix + node["title"], canvas_path,
                                self.note_path(node)), x, y, color=color)

    def local_edges(self, atoms: list[dict[str, Any]]) -> list[dict[str, Any]]:
        allowed = {node["key"] for node in atoms}
        result = []
        connected: set[tuple[str, str]] = set()
        for item in self.graph_edges:
            left, right = item.get("from", ""), item.get("to", "")
            if not left.startswith("note-") or not right.startswith("note-"):
                continue
            left, right = left[5:], right[5:]
            if (left not in allowed or right not in allowed or left == right or
                    str(item.get("key", "")).startswith("hierarchy-") or
                    item.get("label") == "定义"):
                continue
            pair = (left, right)
            if pair in connected:
                continue
            connected.add(pair)
            result.append(edge(f"semantic:{item['key']}", f"atom:{left}",
                               f"atom:{right}", label=str(item.get("label") or "关联"),
                               color=item.get("color", "3")))
        order_color = self.profile.get("canvas", {}).get("edge_colors", {}).get(
            "source_order", "2"
        )
        incident = {
            key for edge_item in result
            for key in (edge_item["fromNode"], edge_item["toNode"])
        }
        for index, (left, right) in enumerate(zip(atoms, atoms[1:])):
            if result and all(stable_id("node", f"atom:{node['key']}") in incident
                              for node in (left, right)):
                continue
            wrap = index % 4 == 3
            result.append(edge(f"source-order:{left['key']}:{right['key']}",
                               f"atom:{left['key']}", f"atom:{right['key']}",
                               label="书序", color=str(order_color),
                               from_side="bottom" if wrap else "right",
                               to_side="top" if wrap else "left"))
        return result

    def overview(self) -> dict[str, Any]:
        path = self.output / "overview.canvas"
        nodes = [text_node("book-title", "# ✦ 全书知识星图", 0, -260,
                           color="1", width=420, height=130)]
        edges = []
        positions = [(-900, -100), (600, -100), (-1300, 200), (1000, 200),
                     (-900, 500), (600, 500)]
        for index, root in enumerate(self.roots):
            x, y = positions[index] if index < len(positions) else (
                -900 + (index % 2) * 1500, 800 + (index // 2 - 3) * 300)
            nodes.append(text_node(f"chapter:{root['key']}",
                                   linked(f"## ✦ {root['title']}", path,
                                          self.root_paths[root["key"]]),
                                   x, y, color="1", width=420, height=110))
        for left, right in zip(self.roots, self.roots[1:]):
            edges.append(edge(f"book-order:{left['key']}:{right['key']}",
                              f"chapter:{left['key']}", f"chapter:{right['key']}",
                              label="书序", color=None))
        nodes.append(text_node("overview-legend", "黄色：学习路线 · 灰色：原书顺序\n点击章节进入知识图",
                               0, 800, width=420, height=110))
        return {"nodes": nodes, "edges": edges}

    def _region_atoms(self, atoms: list[dict[str, Any]], canvas_path: Path,
                      region_key: str, title: str, x: int, y: int,
                      *, portal: Path | None = None, question_count: int = 0,
                      columns: int = 4) -> tuple[list[dict[str, Any]], int, int]:
        rows = max(1, math.ceil(len(atoms) / columns))
        width = max(660, GROUP_PAD_X * 2 + min(max(len(atoms), 1), columns) * CARD_STEP_X)
        height = GROUP_PAD_Y * 2 + rows * CARD_STEP_Y + (90 if portal else 0)
        nodes = [group_node(region_key, title, x, y, width, height)]
        if portal:
            nodes.append(text_node(f"portal:{region_key}",
                                   linked(f"⌕ 放大 · {title}", canvas_path, portal) +
                                   f"\n\n{len(atoms)} 个展示节点 · {question_count} 题",
                                   x + width - 325, y + 32,
                                   color="1", width=300, height=94))
        start_y = y + GROUP_PAD_Y + (95 if portal else 0)
        card_positions: list[tuple[int, int]] = []
        for index, atom in enumerate(atoms):
            card_x = x + GROUP_PAD_X + (index % columns) * CARD_STEP_X
            card_y = start_y + (index // columns) * CARD_STEP_Y
            card_positions.append((card_x, card_y))
            nodes.append(self.atom_card(atom, canvas_path, card_x, card_y))
        if portal:
            for first in range(0, len(atoms), 2):
                chunk = card_positions[first:first + 2]
                left = min(position[0] for position in chunk) - 22
                top = min(position[1] for position in chunk) - 36
                right = max(position[0] for position in chunk) + CARD_W + 22
                bottom = max(position[1] for position in chunk) + CARD_H + 22
                owner_keys = {self.by_key[atom["parent_key"]]["title"]
                              for atom in atoms[first:first + 2]
                              if atom.get("parent_key") in self.by_key}
                label = next(iter(owner_keys)) if len(owner_keys) == 1 else f"知识脉络 {first // 2 + 1}"
                nodes.append(group_node(f"topic:{region_key}:{first // 2}",
                                        label, left, top, right - left, bottom - top))
        return nodes, width, height

    def chapter(self, root: dict[str, Any]) -> dict[str, Any]:
        path = self.root_paths[root["key"]]
        chapter_sections = self.sections[root["key"]]
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        x, y, row_height, max_width = 56, 220, 0, 0
        columns = min(4, max(2, math.ceil(math.sqrt(len(chapter_sections)))))
        for index, section in enumerate(chapter_sections, 1):
            if index > 1 and (index - 1) % columns == 0:
                max_width = max(max_width, x)
                x, y = 56, y + row_height + GROUP_GAP
                row_height = 0
            atoms = self.visible_atoms(section)
            region, width, height = self._region_atoms(
                atoms, path, f"chapter:{root['key']}:{section['key']}",
                f"{index:02d} · {section['title']}", x, y,
                portal=self.section_paths.get(section["key"]),
                question_count=self.question_count(section))
            nodes.extend(region)
            edges.extend(self.local_edges(atoms))
            x += width + GROUP_GAP
            row_height = max(row_height, height)
        max_width = max(max_width, x)
        nodes.insert(0, group_node(f"chapter:outer:{root['key']}", root["title"],
                                   0, 0, max_width, y + row_height + 100))
        nodes.append(text_node(f"chapter:title:{root['key']}",
                               f"# ✦ {root['title']}", 56, 30,
                               color="1", width=540, height=110))
        nodes.append(text_node(f"chapter:back:{root['key']}",
                               linked("← 返回全书", path, self.output / "overview.canvas"),
                               650, 40, width=290))
        return {"nodes": nodes, "edges": edges}

    def section(self, root: dict[str, Any], section: dict[str, Any]) -> dict[str, Any]:
        path = self.section_paths[section["key"]]
        atoms = self.visible_atoms(section)
        owners = self.exercise_owners(section)
        nodes, width, height = self._region_atoms(
            atoms, path, f"section:{section['key']}", section["title"],
            0, 180, columns=4)
        nodes.append(text_node(f"section:title:{section['key']}",
                               f"# ✦ {section['title']}", 30, 20,
                               color="1", width=510, height=110))
        nodes.append(text_node(f"section:back:{section['key']}",
                               linked("← 返回章节", path, self.root_paths[root["key"]]),
                               570, 30, width=290))
        edges = self.local_edges(atoms)
        if owners:
            portal_y = 180 + height + GROUP_GAP
            portal_width = max(660, len(owners) * 360 + 100)
            nodes.append(group_node(f"exercise-region:{section['key']}",
                                    "练习与习题", 0, portal_y, portal_width, 260))
            for index, owner in enumerate(owners):
                count = sum(child.get("category") == "exercise" and
                            child.get("node_type") != "organizer"
                            for child in self.descendants(owner["key"]))
                nodes.append(text_node(f"exercise:{owner['key']}",
                                       linked(f"练习入口 · {owner['title']}", path,
                                              self.note_path(owner)) + f"\n\n共 {count} 题",
                                       50 + index * 360, portal_y + 90,
                                       color="6", width=280, height=94))
                if atoms:
                    edges.append(edge(f"practice:{section['key']}:{owner['key']}",
                                      f"atom:{atoms[min(index, len(atoms) - 1)]['key']}",
                                      f"exercise:{owner['key']}",
                                      label=f"练习 · {count}题", color="6",
                                      from_side="bottom", to_side="top"))
        return {"nodes": nodes, "edges": edges}

    def plan(self, profile_path: Path) -> tuple[dict[Path, dict[str, Any]], dict[str, Any]]:
        payloads = {self.output / "overview.canvas": self.overview()}
        index: dict[str, Any] = {
            "schema_version": 1, "stage": "textbook-canvas-bundle",
            "status": "dry-run", "profile": str(profile_path.resolve()),
            "source_sha256": self.profile["source"]["sha256"],
            "layout": {"mode": "three-level-constellation",
                       "zoom_levels": ["book-chapters", "chapter-core", "section-detail"],
                       "exercise_representation": "chapter-counts-section-primary-entries"},
            "atlas": {}, "chapter_maps": [], "section_maps": [],
        }
        index["atlas"] = self._entry(self.output / "overview.canvas", payloads)
        for root in self.roots:
            chapter_path = self.root_paths[root["key"]]
            payloads[chapter_path] = self.chapter(root)
            index["chapter_maps"].append({"root_key": root["key"],
                                           **self._entry(chapter_path, payloads)})
            for section in self.sections[root["key"]]:
                path = self.section_paths.get(section["key"])
                if path is None:
                    continue
                payloads[path] = self.section(root, section)
                index["section_maps"].append({"root_key": section["key"],
                                               "chapter_key": root["key"],
                                               **self._entry(path, payloads)})
        return payloads, index

    def _entry(self, path: Path, payloads: dict[Path, dict[str, Any]]) -> dict[str, Any]:
        canvas = payloads[path]
        return {"path": path.relative_to(self.output).as_posix(),
                "sha256": sha256_bytes(serialized(canvas)),
                "nodes": len(canvas["nodes"]), "edges": len(canvas["edges"]),
                "groups": sum(node["type"] == "group" for node in canvas["nodes"])}


def validate_bundle(index: dict[str, Any], output: Path) -> list[str]:
    errors = []
    if index.get("layout", {}).get("mode") != "three-level-constellation":
        errors.append("bundle layout is not three-level-constellation")
    chapters = index.get("chapter_maps", [])
    sections = index.get("section_maps", [])
    if not chapters or not sections:
        errors.append("bundle has no chapter or section maps")
    entries = [index.get("atlas", {}), *chapters, *sections]
    expected_paths = set()
    canvas_links: dict[Path, set[Path]] = {}
    for entry in entries:
        relative = Path(str(entry.get("path", "")))
        path = (output / relative).resolve()
        if not path.is_relative_to(output.resolve()) or path.suffix != ".canvas":
            errors.append(f"invalid Canvas path: {relative}")
            continue
        expected_paths.add(path)
        if not path.is_file():
            errors.append(f"missing Canvas: {path}")
            continue
        if sha256_bytes(path.read_bytes()) != entry.get("sha256"):
            errors.append(f"Canvas digest changed: {path}")
            continue
        preview = entry.get("png_path")
        if index.get("status") == "passed":
            if not isinstance(preview, str) or not preview.endswith(".png"):
                errors.append(f"Canvas preview is missing from index: {path}")
            else:
                preview_path = (output / preview).resolve()
                if not preview_path.is_relative_to(output.resolve()) or not preview_path.is_file():
                    errors.append(f"Canvas preview is missing: {preview_path}")
                elif sha256_bytes(preview_path.read_bytes()) != entry.get("png_sha256"):
                    errors.append(f"Canvas preview digest changed: {preview_path}")
        canvas = json.loads(path.read_text(encoding="utf-8"))
        if len(canvas.get("nodes", [])) != entry.get("nodes") or len(canvas.get("edges", [])) != entry.get("edges"):
            errors.append(f"Canvas count changed: {path}")
        node_ids = {item["id"] for item in canvas.get("nodes", [])}
        if len(node_ids) != len(canvas.get("nodes", [])):
            errors.append(f"duplicate Canvas node ID: {path}")
        for item in canvas.get("edges", []):
            if item.get("fromNode") not in node_ids or item.get("toNode") not in node_ids:
                errors.append(f"Canvas edge has missing endpoint: {path}")
        links = []
        for item in canvas.get("nodes", []):
            links.extend(re.findall(r"\[[^\]]+\]\(([^)]+)\)", item.get("text", "")))
        for raw in links:
            target = (path.parent / urllib.parse.unquote(raw)).resolve()
            if not target.is_file():
                errors.append(f"Canvas link is missing: {path} -> {raw}")
            if target.suffix == ".canvas":
                canvas_links.setdefault(path, set()).add(target)
    actual = set(output.rglob("*.canvas"))
    if actual != expected_paths:
        errors.append("Canvas bundle contains unindexed or missing maps")
    if len(chapters) != len({item.get("root_key") for item in chapters}):
        errors.append("duplicate chapter key in bundle index")
    if len(sections) != len({item.get("root_key") for item in sections}):
        errors.append("duplicate section key in bundle index")
    if index.get("atlas", {}).get("path"):
        overview = (output / index["atlas"]["path"]).resolve()
        for chapter in chapters:
            chapter_path = (output / chapter["path"]).resolve()
            if chapter_path not in canvas_links.get(overview, set()):
                errors.append(f"overview has no chapter portal: {chapter_path}")
            if overview not in canvas_links.get(chapter_path, set()):
                errors.append(f"chapter has no overview return: {chapter_path}")
            for section in sections:
                if section.get("chapter_key") != chapter.get("root_key"):
                    continue
                section_path = (output / section["path"]).resolve()
                if section_path not in canvas_links.get(chapter_path, set()):
                    errors.append(f"chapter has no section portal: {section_path}")
                if chapter_path not in canvas_links.get(section_path, set()):
                    errors.append(f"section has no chapter return: {section_path}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("split_manifest", type=Path)
    parser.add_argument("graph_manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.apply and args.check:
        parser.error("--apply and --check cannot be combined")
    output = args.output.resolve()
    index_path = output / "canvas-index.json"
    if args.check:
        index = json.loads(index_path.read_text(encoding="utf-8"))
        errors = validate_bundle(index, output)
        print(json.dumps({"status": "passed" if not errors else "failed",
                          "errors": errors}, ensure_ascii=False, indent=2))
        return 0 if not errors else 1
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    split = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    graph = json.loads(args.graph_manifest.read_text(encoding="utf-8"))
    builder = TextbookBundle(profile, split, graph, output)
    payloads, index = builder.plan(args.profile)
    if args.apply:
        if output.exists():
            raise FileExistsError(f"refusing to overwrite existing Canvas bundle: {output}")
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}-build-", dir=output.parent))
        try:
            entry_by_path = {
                str(entry["path"]): entry for entry in
                [index["atlas"], *index["chapter_maps"], *index["section_maps"]]
            }
            for path, canvas in payloads.items():
                relative = path.relative_to(output)
                destination = temporary / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(serialized(canvas))
                preview = destination.with_suffix(".png")
                dimensions = render_payload(canvas, preview)
                entry = entry_by_path[relative.as_posix()]
                entry["png_path"] = preview.relative_to(temporary).as_posix()
                entry["png_sha256"] = sha256_bytes(preview.read_bytes())
                entry["png_dimensions"] = [dimensions["width"], dimensions["height"]]
            index["status"] = "passed"
            (temporary / "canvas-index.json").write_bytes(serialized(index))
            temporary.replace(output)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        errors = validate_bundle(index, output)
        if errors:
            raise ValueError(f"Canvas bundle validation failed: {errors[:5]}")
    print(json.dumps({"status": index["status"], "index": str(index_path),
                      "chapters": len(index["chapter_maps"]),
                      "sections": len(index["section_maps"]),
                      "canvases": len(payloads)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
