#!/usr/bin/env python3
"""Stage single-file-per-book navigation over the existing Mathmap organization views."""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import quote

from import_book_graph import component, frontmatter
from mathmap_registry import sha256_bytes
from source_inventory import local_path
from atom_contract import VERSION as ATOM_CONTRACT
from exercise_source import archived_graph


LAYER = Path("组织层")
INDEX = LAYER / "索引.md"
BEGIN = "<!-- BEGIN mathmap-organization-navigation -->"
END = "<!-- END mathmap-organization-navigation -->"
VIEWS = {
    "knowledge": ("知识串联", "知识串联"),
    "problem": ("知识串联", "教材问题顺序"),
    "problem_classification": ("问题归类", "问题归类"),
    "concept_formula": ("公式总结", "公式总结"),
    "question": ("题型", "题型"),
    "question_type": ("题型", "按题型分类"),
}


def title(text: str) -> str:
    return " ".join(text.split())


def link(owner: Path, target: Path, label: str) -> str:
    relative = os.path.relpath(target, owner.parent)
    label = title(label).replace("[", "\\[").replace("]", "\\]")
    return f"[{label}]({quote(relative, safe='/.-_')})"


def note_properties(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    if not front:
        raise ValueError(f"组织视图缺少来源属性：{path}")
    result = {}
    current = None
    def scalar(value):
        try:
            return json.loads(value)
        except ValueError:
            return value.strip().removeprefix("'").removesuffix("'")
    for line in front[1].splitlines():
        field = re.match(r'^([^\s:]+):[ \t]*(.*)$', line)
        item = re.match(r'^[ \t]+-[ \t]+(.*)$', line)
        if field:
            current, value = field.groups()
            result[current] = scalar(value) if value else ''
        elif item and current:
            if result[current] == '':
                result[current] = []
            if isinstance(result[current], list):
                result[current].append(scalar(item[1]))
    return result


def organizer_props(source_id: str, label: str, node: dict, children: list[str], role: str) -> dict:
    return {
        "id": f"{source_id}:{node['key']}:collection",
        "node_type": "organizer",
        "view": "collection",
        "organizer_role": role,
        "source_id": source_id,
        "source": label,
        "source_file": node["filename"],
        "source_organizer_key": node["key"],
        "parent_source_key": node.get("parent_key"),
        "source_children": children,
        "source_order_preserved": True,
    }


def render(properties: dict, name: str, sections: list[str]) -> bytes:
    navigation = "\n\n".join(sections)
    return (frontmatter(properties) + f"# {title(name)}\n\n{BEGIN}\n\n{navigation}\n\n{END}\n").encode()


class BookNavigation:
    def __init__(self, root: Path, source_id: str, registry: dict):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", source_id):
            raise ValueError(f"无效的来源 ID：{source_id}")
        self.root = root
        self.source_id = source_id
        self.registry = registry
        self.complete_notes = None
        record_relative = Path(".mathmap-linker/sources") / f"{source_id}.json"
        keys = [
            Path(name) for name in registry["files"]
            if Path(name).parts[-3:] == record_relative.parts
        ]
        if len(keys) != 1:
            raise ValueError(f"无法确定导入记录路径：{source_id}")
        self.prefix = keys[0].parents[2]
        record_bytes = local_path(root, record_relative.as_posix()).read_bytes()
        if sha256_bytes(record_bytes) != registry["files"][keys[0].as_posix()]:
            raise ValueError(f"导入记录与注册表不一致：{source_id}")
        self.record = json.loads(record_bytes)
        if self.record["source_id"] != source_id:
            raise ValueError(f"导入记录来源不匹配：{source_id}")
        self.label = self.record["source"]
        system = component(self.record["review"]["system_name"])
        self.book_path = LAYER / f"{system}.md"
        archive_relative = Path(".mathmap-linker/source-archives") / f"{source_id}.zip"
        with zipfile.ZipFile(local_path(root, archive_relative.as_posix())) as archive:
            if self.record["review"].get("source_format") == "exercise-tree":
                original = {name: archive.read(name) for name in archive.namelist()}
                if {p: sha256_bytes(b) for p,b in original.items()} != self.record["input_inventory"]:
                    raise ValueError(f"习题来源归档已变化：{source_id}")
                graph = archived_graph(self.record, original)
            else:
                graph_bytes = archive.read("book-graph.json")
                if sha256_bytes(graph_bytes) != self.record["input_inventory"]["book-graph.json"]:
                    raise ValueError(f"教材目录与归档校验记录不一致：{source_id}")
                graph = json.loads(graph_bytes)
        self.nodes = {node["key"]: node for node in graph["nodes"]}
        self.graph = graph
        if len(self.nodes) != len(graph["nodes"]):
            raise ValueError(f"教材目录包含重复节点：{source_id}")
        roots = [
            node for node in self.nodes.values()
            if node["layer"] == "organizer" and node.get("parent_key") is None
        ]
        if len(roots) != 1:
            raise ValueError(f"教材目录须有一个全书入口：{source_id}")
        self.book = roots[0]

    def children(self, node: dict) -> list[dict]:
        children = [self.nodes[key] for key in node["children"]]
        organizers = [child for child in children if child["layer"] == "organizer"]
        if any(child.get("parent_key") != node["key"] for child in organizers):
            raise ValueError(f"教材目录的上下级不一致：{node['key']}")
        return organizers

    def registered_note(self, destination: str) -> tuple[Path, dict]:
        path = Path(destination).relative_to(self.prefix)
        owners = self.registry["owners"].get(destination, [])
        if self.source_id not in owners or destination not in self.registry["files"] or path.suffix != ".md":
            raise ValueError(f"组织视图缺少来源注册：{destination}")
        props = note_properties(local_path(self.root, path.as_posix()))
        if props.get("node_type") != "organizer" or props.get("source_id") != self.source_id:
            raise ValueError(f"组织视图的来源不匹配：{destination}")
        return path, props

    def views(self, node: dict) -> dict[str, Path]:
        result = {}
        if self.record["review"].get("source_format") == "exercise-tree":
            coverage = {"disposition": "organization-projection", "destinations": self.record["organization_targets"][node["key"]]}
        else:
            coverage = self.record["coverage"][node["filename"]]
        if coverage["disposition"] != "organization-projection":
            raise ValueError(f"教材节点缺少组织视图映射：{node['key']}")
        for destination in coverage["destinations"]:
            path, props = self.registered_note(destination)
            view = props.get("view")
            if (view not in VIEWS or path.parts[0] != VIEWS[view][0]
                    or props.get("source_organizer_key") != node["key"]
                    or view in result):
                raise ValueError(f"组织视图与教材节点不匹配或重复：{destination}")
            result[view] = path
        return result

    def book_views(self) -> dict[str, Path]:
        result = self.views(self.book)
        taxonomy = self.record["problem_classification"]
        if taxonomy["status"] == "passed" and taxonomy.get("root"):
            path, props = self.registered_note(taxonomy["root"])
            if path.parts[0] != "问题归类" or props.get("organizer_role") != "thought-classification":
                raise ValueError(f"问题归类入口无效：{path}")
            result["problem_classification"] = path
        return result

    def links(self, owner: Path, views: dict[str, Path]) -> list[str]:
        return [link(owner, views[view], "按章节分类" if view == "question" and self.record.get("atom_contract") == ATOM_CONTRACT else label)
                for view, (_, label) in VIEWS.items() if view in views]

    def pages(self) -> list[tuple[Path, bytes]]:
        if self.record['review'].get('source_format') != 'exercise-tree':
            from book_organization import build, render as render_complete
            notes = self.complete_notes
            if notes is None:
                notes = {}
                for folder in self.root.iterdir():
                    if folder.is_dir() and not folder.name.startswith('.'):
                        for path in folder.rglob('*.md'):
                            name = (self.prefix / path.relative_to(self.root)).as_posix()
                            notes[name] = path.read_text(encoding='utf-8-sig')
            structure = build(self.record, self.graph, notes, self.prefix.as_posix())
            existing = notes.get(structure['destination'])
            page = render_complete(structure, existing)
            from refine_knowledge import property_set
            page = property_set(page, 'organization_contract', 'complete-book/v1')
            return [(self.book_path, page.encode())]
        chapters = self.children(self.book)
        source_children = [n['key'] for n in chapters]
        if self.record['review'].get('source_format') == 'exercise-tree':
            chapters = [c for n in chapters for c in (self.children(n) if n.get('role') == 'volume' else [n])]
        book_sections = ["## 全书入口\n\n" + "\n".join(
            f"- {entry}" for entry in self.links(self.book_path, self.book_views())
        )]
        last_volume = None
        for node in chapters:
            heading = '##'
            if self.record['review'].get('source_format') == 'exercise-tree':
                parent = self.nodes.get(node.get('parent_key'), {})
                if parent.get('role') == 'volume':
                    if parent['key'] != last_volume:
                        book_sections.append('## ' + title(parent['title']))
                        last_volume = parent['key']
                    heading = '###'
            rows = []
            chapter_entries = self.links(self.book_path, self.views(node))
            if chapter_entries:
                rows.append(f"- 本章入口 · {' · '.join(chapter_entries)}")
            for child in self.children(node):
                entries = self.links(self.book_path, self.views(child))
                if entries:
                    rows.append(f"- {title(child['title'])} · {' · '.join(entries)}")
            if rows:
                book_sections.append(f"{heading} {title(node['title'])}\n\n" + "\n".join(rows))
        book_sections.append(f"上级：{link(self.book_path, INDEX, '组织层')}")
        book_props = organizer_props(
            self.source_id, self.label, self.book, source_children, "book-navigation"
        )
        return [(self.book_path, render(book_props, self.label, book_sections))]


def compile_layer(root: Path, source_ids: list[str] | None = None) -> dict[Path, bytes]:
    registry = json.loads(local_path(root, ".mathmap-linker/import-registry.json").read_bytes())
    ids = sorted(set(source_ids or registry["sources"]))
    if not ids:
        raise ValueError("没有已注册的教材来源")
    missing = set(ids).difference(registry["sources"])
    if missing:
        raise ValueError(f"来源未正式导入：{', '.join(sorted(missing))}")
    books = [BookNavigation(root, source_id, registry) for source_id in ids]
    if any(book.record['review'].get('source_format') != 'exercise-tree' for book in books):
        notes = {}
        for folder in root.iterdir():
            if folder.is_dir() and not folder.name.startswith('.'):
                for path in folder.rglob('*.md'):
                    notes[(books[0].prefix / path.relative_to(root)).as_posix()] = path.read_text(encoding='utf-8-sig')
        for book in books:
            book.complete_notes = notes
    index_props = {"id": "organization-layer:index", "node_type": "organizer", "organizer_role": "organization-index"}
    index_sections = ["## 书目\n\n" + "\n".join(f"- {link(INDEX, book.book_path, book.label)}" for book in books)]
    files = {INDEX: render(index_props, "组织层", index_sections)}
    seen = {unicodedata.normalize("NFC", INDEX.as_posix()).casefold()}
    for book in books:
        for path, content in book.pages():
            key = unicodedata.normalize("NFC", path.as_posix()).casefold()
            if key in seen:
                raise ValueError(f"组织层路径重名，需明确区分来源体系：{path}")
            seen.add(key)
            files[path] = content
    return files


def stage(root: Path, out: Path, files: dict[Path, bytes]) -> None:
    root, out = root.resolve(), out.resolve()
    if out.is_relative_to(root) or root.is_relative_to(out):
        raise ValueError("请指定与 Mathmap 分离的暂存目录")
    targets = {local_path(out, path.as_posix()): content for path, content in files.items()}
    for path, content in targets.items():
        if path.exists() and (not path.is_file() or path.read_bytes() != content):
            raise ValueError(f"已有不同文件，暂存停止：{path}")
    for path, content in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            if not path.is_file() or path.read_bytes() != content:
                raise ValueError(f"暂存文件出现并发修改：{path}") from None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mathmap", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-id", action="append", help="只处理指定的已导入来源，可重复")
    args = parser.parse_args()
    try:
        files = compile_layer(args.mathmap.resolve(), args.source_id)
        stage(args.mathmap, args.out, files)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({"output": str(args.out.resolve()), "files": [path.as_posix() for path in files]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
