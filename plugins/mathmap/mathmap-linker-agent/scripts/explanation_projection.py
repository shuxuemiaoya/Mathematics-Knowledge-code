"""Project reviewed source passages and navigation without changing their prose."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from integrate_sources import HTML_RE, REFERENCE_RE, WIKI_RE, _markdown_destination
from organization_presentation import LINK_RE
from source_inventory import local_path

SHARED = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SHARED / "mathmap-curator-agent/scripts"))
from curator_core import get_yaml_map, mask_non_link_spans, split_frontmatter, update_frontmatter_keys

CATALOG = ".mathmap-linker/source-explanations.json"
REGISTRY = ".mathmap-linker/import-registry.json"
LABELS = {
    "explains": "讲解知识",
    "summarizes": "总结知识",
    "summarizes_extension": "拓展总结知识",
    "applies": "应用知识",
    "references": "提及知识",
    "requires": "本讲所需知识",
    "derives": "推导结果",
    "specializes": "特例所属知识",
}


KNOWLEDGE_RELATIONS = {"derives": ("推导出", "推导依据"), "specializes": ("特例所属", "特例"),
                       "applies": ("应用知识", "知识应用"), "prerequisite": ("后续知识", "先修知识")}


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def segment_name(name):
    if not isinstance(name, str) or not name.strip() or name.startswith(".") or name != name.strip() or re.search(r'[\\/:*?"<>|#\[\]\x00-\x1f]', name):
        raise ValueError(f"无效的路径或链接名称: {name!r}")
    return name


def note_path(root, name, folders):
    parts = Path(name).parts
    if len(parts) < 2 or parts[0] not in folders or Path(name).suffix != ".md" or any(p.startswith(".") for p in parts):
        raise ValueError(f"文件超出此项审核范围: {name}")
    return local_path(root, name)


def wiki(output, path, anchor="", label=""):
    return "[[" + output + "/" + path + ("#^" + anchor if anchor else "") + ("|" + label if label else "") + "]]"


def relative_href(owner, target):
    return quote(os.path.relpath(target, owner.parent).replace(os.sep, "/"), safe="/.-_")


def unique(text, fragment, context):
    if not isinstance(fragment, str) or not fragment.strip() or text.count(fragment) != 1:
        raise ValueError(f"未找到唯一、非空的原文证据: {context}")
    return text.index(fragment)


def relocate(body, owner, page, resolver):
    """Rewrite only the target span, including links whose labels contain math."""
    mask = mask_non_link_spans(body)
    edits = []
    for pattern in (WIKI_RE, LINK_RE, HTML_RE, REFERENCE_RE):
        for m in pattern.finditer(body):
            if mask[m.start()] != body[m.start()] or any(a <= m.start() < b for a, b, _ in edits):
                continue
            raw = m[2]
            if pattern is WIKI_RE:
                raw = raw.partition("|")[0]
            elif pattern is LINK_RE:
                raw = _markdown_destination(raw)[0]
            target, sep, anchor = unquote(raw.strip("<> ")).partition("#")
            if not target or target.startswith("//") or urlsplit(target).scheme:
                continue
            dst = resolver(owner, target)
            if pattern is WIKI_RE:
                link = dst[1] + sep + anchor
            else:
                link = relative_href(page, dst[0]) + sep + quote(anchor)
            start = m.start(2) + m[2].index(raw)
            edits.append((start, start + len(raw), link))
    for start, end, link in sorted(edits, reverse=True):
        body = body[:start] + link + body[end:]
    return body


def with_anchors(body, relations):
    insertions = {}
    seen = set()
    for rel in relations:
        evidence, anchor = rel.get("quote"), rel.get("anchor")
        if evidence is None and anchor is None:
            continue
        start = unique(body, evidence, rel["target"])
        if not isinstance(anchor, str) or not re.fullmatch(r"[A-Za-z0-9-]+", anchor):
            raise ValueError("逐段关系需要稳定的 Obsidian block ID")
        end = start + len(evidence)
        rel.update(start=start, end=end, evidence_sha256=digest(evidence))
        # A block ID must follow the complete paragraph/table, never a formula or cell.
        boundary = re.search(r"\r?\n[ \t]*\r?\n|\Z", body[end:])
        pos = end + boundary.start()
        if (pos in insertions and insertions[pos] != anchor) or (anchor in seen and insertions.get(pos) != anchor):
            raise ValueError("一个 Markdown 段落只对应一个块标识，可由多条关系共用")
        if re.search(r"(?m)(?:^|\s)\^" + re.escape(anchor) + r"\s*$", body):
            raise ValueError("原文已占用同名段落锚点")
        insertions[pos] = anchor
        seen.add(anchor)
    for pos, anchor in sorted(insertions.items(), reverse=True):
        body = body[:pos] + "\n\n^" + anchor + body[pos:]
    return body


def navigation(records, output):
    fields = defaultdict(lambda: defaultdict(set))
    lessons = defaultdict(dict)
    for entry in records.values():
        page = entry["path"]
        label = entry["source_label"] + "｜" + entry["focus"]
        for rel in entry["relations"]:
            if rel["kind"] == "explains":
                key = "来源讲解"
            elif rel["kind"] == "summarizes":
                key = "来源总结"
            elif rel["kind"] == "summarizes_extension":
                key = "来源总结（拓展）"
            else:
                key = "相关讲解（" + LABELS[rel["kind"]] + "）"
            fields[rel["target"]][key].add(wiki(output, page, rel.get("anchor", ""), label))
        for edge in entry.get("knowledge_relations", []):
            forward, reverse = KNOWLEDGE_RELATIONS[edge["kind"]]
            fields[edge["from"]][forward].add(wiki(output, edge["to"]))
            fields[edge["to"]][reverse].add(wiki(output, edge["from"]))
        for answer in entry["answers"]:
            fields[answer["path"]]["本解使用知识"].add(wiki(output, answer["target"]))
            fields[answer["path"]]["本解讲解"].add(wiki(output, page, answer["anchor"], label))
        for lesson in entry["lessons"]:
            mappings = lessons[lesson["path"]]
            original = lesson["occurrence"]
            if original in mappings:
                raise ValueError("两份来源讲解占用同一课时位置: " + lesson["path"])
            mappings[original] = "!" + wiki(output, page)
    return fields, lessons


def patch_lesson(text, replacements, path, *, undo=False):
    fm, body = split_frontmatter(text)
    prefix = text[:len(text)-len(body)]
    edits = []
    for occurrence, projected in replacements.items():
        old, new = (projected, occurrence) if undo else (occurrence, projected)
        pos = unique(body, old, path)
        edits.append((pos, pos + len(old), new))
    limit = len(body)
    for start, end, new in sorted(edits, reverse=True):
        if end > limit:
            raise ValueError("同一课时的改向区间重叠: " + path)
        body = body[:start] + new + body[end:]
        limit = start
    return prefix + body


def registered_catalog(vault, output):
    root = local_path(Path(vault), output)
    path = root / CATALOG
    if not path.is_file():
        return {}
    raw = path.read_bytes()
    registry = json.loads((root / REGISTRY).read_bytes())
    if registry["files"].get(output + "/" + CATALOG) != digest(raw):
        raise ValueError("讲解登记表已变化")
    return json.loads(raw)


def consumer_baseline(vault, output, destination, actual, catalog):
    """Verify the immutable pre-projection document for pre-existing replay contracts."""
    relative = destination.removeprefix(output + "/")
    item = catalog.get("consumer_baselines", {}).get(relative)
    if not item:
        return actual
    root = Path(vault) / output
    base = local_path(root, item["archive"]).read_bytes()
    if digest(base) != item["sha256"]:
        raise ValueError("原课时/知识点基线已变化: " + destination)
    fields, lessons = navigation(catalog["entries"], output)
    text = base.decode()
    if relative in lessons:
        text = patch_lesson(text, lessons[relative], relative)
    if split_frontmatter(text)[1] != split_frontmatter(actual.decode())[1]:
        raise ValueError("审核投影以外的正文变化: " + destination)
    expected = fields.get(relative, {})
    props = get_yaml_map(actual.decode())
    if any(not values.issubset(props.get(key, [])) for key, values in expected.items()):
        raise ValueError("来源讲解导航不完整: " + destination)
    return base


def preserve_consumers(vault, output, outputs, catalog, registry):
    for rel in catalog.get("consumer_baselines", {}):
        path = output + "/" + rel
        if path not in outputs:
            continue
        actual = local_path(Path(vault), path).read_bytes()
        if digest(actual) != registry["files"].get(path):
            raise ValueError("未登记的来源讲解导航变化: " + path)
        base = consumer_baseline(vault, output, path, actual, catalog)
        if outputs[path] not in (base, actual):
            raise ValueError("重导将覆盖已审核的讲解链接；请先预览迁移: " + path)
        outputs[path] = actual


def restore_lesson_for_replay(target, output, path, text):
    """Reconstruct frozen upstream prose for the existing book import verifier."""
    catalog = target / CATALOG
    if not catalog.is_file():
        return text
    records = registered_catalog(target.parent, output)["entries"]
    _, lessons = navigation(records, output)
    return patch_lesson(text, lessons[path], path, undo=True) if path in lessons else text


def merge_fields(text, old, new):
    props = get_yaml_map(text)
    changes = {}
    for key in old.keys() | new.keys():
        current = props.get(key, [])
        if not isinstance(current, list) or not set(old.get(key, ())).issubset(current):
            raise ValueError("已登记的知识讲解链接被手工修改: " + key)
        desired = sorted(set(current) - set(old.get(key, ())) | set(new.get(key, ())))
        if current != desired:
            changes[key] = desired or None
    return update_frontmatter_keys(text, changes) if changes else text
