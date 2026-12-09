#!/usr/bin/env python3
"""Integrate reviewed sources into shared concepts/types and independent organizations.

prepare freezes the input; plan is read-only unless --apply is explicit.
Semantic identity decisions belong in the reviewed manifest, never a fuzzy score.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from link_to_mathmap import LinkPlan, _safe_component
from mathmap_registry import RegistryStore, atomic_write_json, load_json, sha256_bytes, sha256_text
from source_inventory import KINDS, RELATIONS, inventory_digest, inventory_files, local_path, prepare_source


ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
WIKI_RE = re.compile(r"(!?)\[\[([^\]\n]+)\]\]")
MD_RE = re.compile(r"(!?\[[^\]\n]*\]\()(<[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)(\))")
HTML_RE = re.compile(r"((?:src|href)=[\"'])([^\"']+)([\"'])", re.I)
REFERENCE_RE = re.compile(r"^([ \t]{0,3}\[[^\]\n]+\]:[ \t]*)(<[^>\n]+>|\S+)([^\n]*)$", re.M)
GENERATED_MARKER = "\n\n<!-- mathmap-linker:generated -->\n"
PROTECTED_RE = re.compile(
    r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)|```.*?```|~~~.*?~~~|`[^`\n]*`|"
    r"\$\$.*?\$\$|(?<!\\)\$(?:[^$]|(?<=\\)\$)*?(?<!\\)\$|\\\(.*?\\\)|\\\[.*?\\\]", re.S,
)
SECTION_LABELS = {
    "prerequisite": ("后续知识", "先修知识"), "motivates": ("引出的知识", "引入情境与问题"),
    "introduces": ("引出的知识", "知识讲解"), "explains": ("解释的知识", "知识讲解"),
    "derives": ("推导结果", "推导与证明"), "develops": ("后续发展", "前置发展"),
    "has_type": ("后续题型", "对应知识点"), "practices": ("对应知识点", "后续习题"),
    "applies": ("应用的知识", "后续应用与例题"), "assumes": ("依赖知识", "使用此知识的内容"),
    "contains": ("组成内容", "所属组织"), "has_answer": ("解析", "对应题目"),
    "triggered_by": ("引入情境与问题", "引出的知识"),
}


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _link(path: str, label: str, embed: bool = False) -> str:
    label = label.replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
    return f"{'!' if embed else ''}[{label}]({quote(path, safe='/.-_')})"


def _markdown_destination(value: str) -> tuple[str, str]:
    match = re.fullmatch(r'''(<[^>]+>|.*?)([ \t]+(?:".*"|'.*'|\(.*\)))?''', value.strip())
    return (match[1].strip("<>"), match[2] or "") if match else (value, "")


def _prose_parts(text: str):
    """Links in formulas, frontmatter, or code are literal content."""
    end = 0
    for match in PROTECTED_RE.finditer(text):
        yield False, text[end:match.start()]
        yield True, match[0]
        end = match.end()
    yield False, text[end:]


class SourceLinks:
    """Resolve source-relative, vault-relative, URL-encoded, and short note links."""

    def __init__(self, root: Path, vault: Path, destinations: dict[str, str], issues: list):
        self.root, self.vault = root, vault
        self.destinations, self.issues = destinations, issues
        self.short: dict[str, list[str]] = defaultdict(list)
        for relative in destinations:
            self.short[Path(relative).name].append(relative)

    def resolve(self, target: str, owner: str) -> str | None:
        raw = unquote(target.strip().strip("<>"))
        if not raw or raw.startswith("#") or urlsplit(raw).scheme or raw.startswith("//"):
            return None
        filename, sep, anchor = raw.partition("#")
        candidates = [self.root / Path(owner).parent / filename, self.root / filename, self.vault / filename]
        if filename.startswith(self.root.name + "/"):
            candidates.append(self.root / filename[len(self.root.name) + 1:])
        for candidate in candidates:
            for path in (candidate, Path(str(candidate) + ".md")):
                resolved = path.resolve()
                if resolved.is_relative_to(self.root):
                    relative = resolved.relative_to(self.root).as_posix()
                    if relative in self.destinations:
                        return self.destinations[relative] + ("#" + anchor if sep else "")
        names = [Path(filename).name, Path(filename).name + ".md"]
        for name in names:
            matches = self.short.get(name, [])
            if len(matches) == 1:
                return self.destinations[matches[0]] + ("#" + anchor if sep else "")
        self.issues.append({"kind": "unresolved_source_link", "path": owner, "target": target})
        return None

    def rewrite(self, text: str, owner: str) -> str:
        def wiki(match: re.Match) -> str:
            target, sep, alias = match[2].partition("|")
            resolved = self.resolve(target, owner)
            return f"{match[1]}[[{resolved}{'|' + alias if sep else ''}]]" if resolved else match[0]

        def markdown(match: re.Match) -> str:
            target, title = _markdown_destination(match[2])
            resolved = self.resolve(target, owner)
            return match[1] + quote(resolved, safe="/.-_#") + title + match[3] if resolved else match[0]

        def reference(match: re.Match) -> str:
            resolved = self.resolve(match[2], owner)
            return match[1] + quote(resolved, safe="/.-_#") + match[3] if resolved else match[0]

        def html(match: re.Match) -> str:
            resolved = self.resolve(match[2], owner)
            return match[1] + quote(resolved, safe="/.-_#") + match[3] if resolved else match[0]

        return "".join(part if protected else HTML_RE.sub(html, REFERENCE_RE.sub(reference, MD_RE.sub(markdown, WIKI_RE.sub(wiki, part))))
                       for protected, part in _prose_parts(text))


def _has_cycle(edges: list[tuple[str, str]]) -> bool:
    children: dict[str, set[str]] = defaultdict(set)
    degrees: dict[str, int] = {}
    for left, right in edges:
        if right not in children[left]:
            children[left].add(right)
            degrees[right] = degrees.get(right, 0) + 1
        degrees.setdefault(left, 0)
    ready = [key for key in degrees if degrees[key] == 0]
    visited = 0
    while ready:
        node = ready.pop()
        visited += 1
        for child in children[node]:
            degrees[child] -= 1
            if degrees[child] == 0:
                ready.append(child)
    return visited != len(degrees)


def build_integration_plan(vault: Path, manifest: dict[str, Any], base: Path | None = None) -> LinkPlan:
    vault = vault.resolve()
    base = (base or Path.cwd()).resolve()
    if manifest.get("version") != 1:
        raise ValueError("整合清单 version 必须为 1")
    output = manifest.get("output_dir", "mathmap")
    if not isinstance(output, str) or output in {"", "."}:
        raise ValueError("output_dir 必须是 Vault 内的独立文件夹")
    target = local_path(vault, output)
    if target == vault or any(p.startswith(".") for p in Path(output).parts):
        raise ValueError("output_dir 必须是可见的独立文件夹")
    output = target.relative_to(vault).as_posix()
    plan = LinkPlan(vault, RegistryStore(vault), "multi-source")
    catalog_path = f"{output}/.mathmap-linker/unified-graph.json"
    catalog = copy.deepcopy(load_json(vault / catalog_path, {
        "version": 1, "sources": {}, "nodes": {}, "entities": {}, "relations": [], "cross_relations": [],
    }))
    for item in [*catalog["nodes"].values(), *catalog["entities"].values()]:
        for field in ("destination", "navigation"):
            if item.get(field) and not plan.absolute(item[field]).is_relative_to(target):
                raise ValueError(f"既有图谱路径越出输出文件夹: {item[field]}")
    errors: list[dict[str, Any]] = []
    coverage: dict[str, Any] = {}
    incoming = manifest.get("sources", [])
    if not incoming:
        raise ValueError("sources 不能为空")
    seen_sources: set[str] = set()
    payloads: dict[str, bytes] = {}
    source_inputs: list[tuple[dict, Path, dict]] = []
    for source in incoming:
        sid = source["id"]
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid) or sid in seen_sources:
            raise ValueError(f"来源 id 无效或重复: {sid}")
        if any(old != sid and old.casefold() == sid.casefold() for old in [*seen_sources, *catalog["sources"]]):
            raise ValueError(f"来源 id 大小写冲突，无法安全保存: {sid}")
        seen_sources.add(sid)
        root = (base / source["root"]).resolve()
        if not root.is_dir() or target.is_relative_to(root):
            raise ValueError(f"来源目录不存在或包含输出目录: {root}")
        files = inventory_files(root)
        review = source.get("review", {})
        if review.get("status") != "passed":
            errors.append({"kind": "semantic_review_required", "source": sid})
        if files != source.get("files") or review.get("input_sha256") != inventory_digest(files):
            errors.append({"kind": "stale_source_inventory", "source": sid})
        previous_source = catalog["sources"].get(sid, {})
        removed = set(previous_source.get("files", {})) - set(files)
        if removed:
            errors.append({"kind": "source_removal_requires_migration", "source": sid, "files": sorted(removed)})
        exclusions = source.get("exclusions", {})
        assigned: set[str] = set()
        new_uids: set[str] = set()
        for node in source.get("nodes", []):
            key = node["key"]
            uid = sid + ":" + key
            if not isinstance(key, str) or not key or uid in new_uids:
                raise ValueError(f"来源节点 key 无效或重复: {sid}/{key}")
            new_uids.add(uid)
            kind = node["kind"]
            if kind not in KINDS:
                errors.append({"kind": "unclassified_node", "source": sid, "key": key})
            relative = node.get("file")
            if relative:
                local_path(root, relative)
                if relative not in files or relative in assigned or relative in exclusions:
                    raise ValueError(f"节点文件缺失或重复归属: {sid}/{relative}")
                assigned.add(relative)
            elif kind != "knowledge":
                raise ValueError(f"只有虚拟知识点可以没有来源文件: {uid}")
            entry = copy.deepcopy(node)
            entry.update({"source_id": sid, "source_label": source["label"]})
            if relative:
                folder = "组织" if kind == "organizer" else "习题" if kind in {"question", "answer"} else "来源"
                entry["destination"] = f"{output}/{folder}/{sid}/{relative}"
                payloads[uid] = local_path(root, relative).read_bytes()
            if kind in {"knowledge", "problem_type"}:
                canonical = node.get("canonical_id")
                if not isinstance(canonical, str) or not canonical:
                    raise ValueError(f"知识点和题型必须指定经审阅的 canonical_id: {uid}")
                entity_key = kind + ":" + canonical
                entry["entity"] = entity_key
                existing = catalog["entities"].get(entity_key)
                title = node.get("canonical_title", node["title"])
                folder = "知识点" if kind == "knowledge" else "题型"
                entity = existing or {"title": title, "kind": kind,
                    "destination": f"{output}/{folder}/{_safe_component(title)}--{sha256_text(entity_key)[:12]}.md"}
                catalog["entities"][entity_key] = entity
                entry["navigation"] = entity["destination"]
            elif relative:
                entry["navigation"] = entry["destination"]
            previous = catalog["nodes"].get(uid)
            if previous and previous.get("entity") != entry.get("entity"):
                errors.append({"kind": "identity_change_requires_migration", "node": uid})
            catalog["nodes"][uid] = entry
        old_uids = {uid for uid, n in catalog["nodes"].items() if n["source_id"] == sid}
        if old_uids - new_uids:
            errors.append({"kind": "node_removal_requires_migration", "source": sid,
                           "nodes": sorted(old_uids - new_uids)})
        for relative, reason in exclusions.items():
            if relative not in files or not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"排除项必须存在且附有原因: {sid}/{relative}")
        unmapped_md = [p for p in files if p.lower().endswith(".md") and p not in assigned and p not in exclusions]
        if unmapped_md:
            errors.append({"kind": "unaccounted_markdown", "source": sid, "files": unmapped_md})
        coverage[sid] = {"files": len(files), "node_files": len(assigned), "excluded": len(exclusions),
                         "resources": len(set(files) - assigned - set(exclusions) - set(unmapped_md)),
                         "unaccounted": len(unmapped_md)}
        catalog["sources"][sid] = {"label": source["label"], "files": files,
            "input_sha256": inventory_digest(files), "review": review, "exclusions": exclusions}
        catalog["relations"] = [e for e in catalog["relations"] if e["source_id"] != sid]
        for edge in source.get("relations", []):
            catalog["relations"].append({**edge, "from": sid + ":" + edge["from"],
                "to": sid + ":" + edge["to"], "source_id": sid})
        source_inputs.append((source, root, files))

    if "relations" in manifest:
        catalog["cross_relations"] = copy.deepcopy(manifest["relations"])
    edges = catalog["relations"] + catalog["cross_relations"]
    valid_edges = []
    for edge in edges:
        if edge.get("from") not in catalog["nodes"] or edge.get("to") not in catalog["nodes"]:
            errors.append({"kind": "unknown_relation_endpoint", "edge": edge})
        elif edge.get("type") not in RELATIONS or not edge.get("evidence"):
            errors.append({"kind": "unsupported_or_unevidenced_relation", "edge": edge})
        else:
            left, right = catalog["nodes"][edge["from"]], catalog["nodes"][edge["to"]]
            valid = (edge["type"] != "contains" or left["kind"] == "organizer")
            valid &= (edge["type"] != "has_type" or (left["kind"], right["kind"]) == ("knowledge", "problem_type"))
            valid &= (edge["type"] != "has_answer" or (left["kind"], right["kind"]) == ("question", "answer"))
            if valid:
                valid_edges.append(edge)
            else:
                errors.append({"kind": "wrong_relation_kind", "edge": edge})
    for relation_type in ("prerequisite", "contains"):
        projected = []
        for e in valid_edges:
            if e["type"] == relation_type:
                a, b = catalog["nodes"][e["from"]], catalog["nodes"][e["to"]]
                projected.append((a.get("entity", e["from"]), b.get("entity", e["to"])))
        if _has_cycle(projected):
            errors.append({"kind": "relation_cycle", "type": relation_type})

    # Render the same edge at both ends. JSON keeps each source's direction and evidence.
    node_sections: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    entity_sections: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    explanations: dict[str, set[str]] = defaultdict(set)
    for edge in valid_edges:
        if edge["type"] in {"introduces", "explains", "derives"}:
            explanations[edge["to"]].add(edge["from"])
        for side, other_side, index in (("from", "to", 0), ("to", "from", 1)):
            uid, other_uid = edge[side], edge[other_side]
            node, other = catalog["nodes"][uid], catalog["nodes"][other_uid]
            heading = SECTION_LABELS.get(edge["type"], (edge["type"], edge["type"]))[index]
            source_label = catalog["sources"].get(edge.get("source_id"), {}).get("label")
            if not source_label:
                left = catalog["nodes"][edge["from"]]["source_label"]
                right = catalog["nodes"][edge["to"]]["source_label"]
                source_label = f"跨来源审阅：{left} → {right}"
            line = "- " + _link(other["navigation"], other["title"]) + " — " + source_label
            node_sections[uid][heading].add(line)
            if node.get("entity"):
                entity_sections[node["entity"]][heading].add(line)

    def sections(groups: dict[str, set[str]]) -> str:
        return "".join("\n\n## " + h + "\n\n" + "\n".join(sorted(lines)) for h, lines in sorted(groups.items()))

    def footer(uid: str, node: dict) -> str:
        provenance = GENERATED_MARKER + "\n> 来源：" + node["source_label"] + "；条目：`" + node["key"] + "`\n"
        if node.get("entity"):
            provenance += "\n统一入口：" + _link(node["navigation"], node["title"]) + "\n"
        return provenance + sections(node_sections[uid]) + "\n"

    # Source organization files stay independent; only their links are translated.
    for source, root, files in source_inputs:
        sid = source["id"]
        source_nodes = {uid: n for uid, n in catalog["nodes"].items() if n["source_id"] == sid}
        destinations = {n["file"]: n["navigation"] for n in source_nodes.values() if n.get("file")}
        assigned = set(destinations)
        for relative in files:
            if relative not in assigned and relative not in source.get("exclusions", {}) and not relative.lower().endswith(".md"):
                destination = f"{output}/资源/{sid}/{relative}"
                destinations[relative] = destination
                data = local_path(root, relative).read_bytes()
                if sha256_bytes(data) != files[relative]:
                    errors.append({"kind": "source_changed_during_planning", "file": relative, "source": sid})
                plan.propose(destination, data, "unified_resource", f"unified-resource:{sid}:{relative}",
                             files[relative], "保留来源资源")
        resolver = SourceLinks(root, vault, destinations, errors)
        for uid, node in source_nodes.items():
            if uid not in payloads:
                continue
            text = payloads[uid].decode("utf-8-sig")
            if GENERATED_MARKER in text:
                raise ValueError(f"来源包含整合器的生成标记，可能将输出再次作为输入: {uid}")
            if sha256_bytes(payloads[uid]) != files[node["file"]]:
                errors.append({"kind": "source_changed_during_planning", "node": uid})
            rewritten = resolver.rewrite(text, node["file"])
            generated = footer(uid, node)
            node["footer_sha256"] = sha256_text(generated)
            content = rewritten + generated
            plan.propose(node["destination"], content.encode("utf-8"), "unified_" + node["kind"],
                         "unified-node:" + uid, sha256_bytes(payloads[uid]), "保留来源内容与双向关系")

    # New cross-source edges also update previously imported endpoints, using the
    # protected archived content rather than requiring all old source roots.
    for uid, node in catalog["nodes"].items():
        if uid in payloads or not node.get("destination"):
            continue
        generated = footer(uid, node)
        if node.get("footer_sha256") == sha256_text(generated):
            continue
        current = plan.virtual_text(node["destination"])
        if GENERATED_MARKER not in current:
            errors.append({"kind": "missing_managed_source_note", "node": uid})
            continue
        content = current.rsplit(GENERATED_MARKER, 1)[0] + generated
        plan.propose(node["destination"], content.encode("utf-8"), "unified_" + node["kind"],
                     "unified-node:" + uid, None, "补齐既有来源的跨来源关系")
        node["footer_sha256"] = sha256_text(generated)

    members: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for uid, node in catalog["nodes"].items():
        if node.get("entity"):
            members[node["entity"]].append((uid, node))
    for entity_key, entries in sorted(members.items()):
        entity = catalog["entities"][entity_key]
        text = "# " + entity["title"] + "\n\n<!-- canonical: " + entity_key.replace("--", "—") + " -->\n"
        previous_sid = None
        for uid, node in sorted(entries):
            if previous_sid != node["source_id"]:
                text += "\n## 来源：" + node["source_label"] + "\n\n"
                previous_sid = node["source_id"]
            text += "来源条目：`" + node["key"] + "`\n\n"
            if node.get("destination"):
                text += _link(node["destination"], node["title"], embed=True) + "\n"
            elif node.get("definition"):
                text += node["definition"] + "\n"
            for material_uid in sorted(explanations[uid]):
                material = catalog["nodes"][material_uid]
                if material.get("destination"):
                    text += "\n" + _link(material["destination"], material["title"], embed=True) + "\n"
        text += sections(entity_sections[entity_key]) + "\n"
        plan.propose(entity["destination"], text.encode("utf-8"), "unified_entity",
                     "unified-entity:" + entity_key, None, "统一身份并按来源呈现完整内容")

    index = "# 多来源数学图谱\n"
    for kind, title in (("knowledge", "知识点"), ("problem_type", "题型")):
        index += "\n## " + title + "\n\n"
        index += "\n".join("- " + _link(e["destination"], e["title"]) for _, e in sorted(catalog["entities"].items()) if e["kind"] == kind) + "\n"
    index += "\n## 组织方式\n"
    for sid, source in sorted(catalog["sources"].items()):
        index += "\n### " + source["label"] + "\n\n"
        index += "\n".join("- " + _link(n["destination"], n["title"]) for _, n in sorted(catalog["nodes"].items())
                           if n["source_id"] == sid and n["kind"] == "organizer") + "\n"
    plan.propose(f"{output}/索引.md", index.encode("utf-8"), "unified_index", "unified-index:" + output, None, "提供共享内容和全部组织方式入口")
    plan.propose(catalog_path, _json_bytes(catalog), "unified_state", "unified-catalog:" + output, None, "记录多对多来源和有向关系证据")
    # Check Markdown and wikilinks, including all generated reverse links. An old
    # archived target may have been deleted since the preceding import.
    for destination, change in plan.changes.items():
        if not destination.endswith(".md"):
            continue
        text = "\n".join(part for protected, part in _prose_parts(change.content.decode("utf-8-sig")) if not protected)
        targets = [m[2].split("|", 1)[0] for m in WIKI_RE.finditer(text)]
        targets += [_markdown_destination(m[2])[0] for m in MD_RE.finditer(text)]
        targets += [m[2].strip("<>") for m in REFERENCE_RE.finditer(text)]
        targets += [m[2] for m in HTML_RE.finditer(text)]
        for raw in targets:
            path = unquote(raw).split("#", 1)[0]
            if not path.startswith(output + "/"):
                continue
            candidates = (path, path + ".md")
            if not any(p in plan.changes or plan.absolute(p).is_file() for p in candidates):
                errors.append({"kind": "broken_integrated_target", "path": destination, "target": raw})
    plan.audit_errors = errors
    plan.integration_coverage = coverage
    plan.integration_catalog = catalog
    labels: dict[str, set[str]] = defaultdict(set)
    for uid, node in catalog["nodes"].items():
        if node.get("entity"):
            for label in [node["title"], *node.get("metadata", {}).get("aliases", [])]:
                labels[re.sub(r"\s+", "", label).casefold()].add(uid)
    plan.identity_candidates = [
        {"label": label, "nodes": sorted(uids), "entities": sorted({catalog["nodes"][u]["entity"] for u in uids})}
        for label, uids in sorted(labels.items())
        if len({catalog["nodes"][u]["entity"] for u in uids}) > 1
    ]
    for uid, node in catalog["nodes"].items():
        if node["kind"] != "knowledge":
            continue
        headings = entity_sections[node["entity"]]
        notes = node.get("relation_notes", {})
        prior = {"先修知识", "前置发展", "引入情境与问题", "推导与证明", "依赖知识"}
        practice = {"后续题型", "后续习题", "后续应用与例题"}
        missing = [name for name, expected in (("prior", prior), ("application", practice))
                   if not expected.intersection(headings) and not notes.get(name)]
        if missing:
            plan.warnings.append({"kind": "relationship_gap", "node": uid, "missing": missing,
                                  "message": "检查来源关系；确实不适用时记录 relation_notes，勿凭章节顺序补造依赖"})
    return plan


def integration_report(plan: LinkPlan, apply: bool = False) -> dict[str, Any]:
    report = plan.report("apply" if apply else "dry-run")
    report["coverage"] = plan.integration_coverage
    report["identity_candidates"] = plan.identity_candidates
    report["applied"] = False
    if apply:
        backup = plan.apply()
        report.update({"applied": True, "backup_dir": str(backup)})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="多来源知识点、题型和独立组织结构整合")
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="冻结来源清单，供 Agent 审阅身份与关系")
    prepare.add_argument("source_root")
    prepare.add_argument("source_id")
    prepare.add_argument("label")
    prepare.add_argument("--out", required=True)
    run = sub.add_parser("plan", help="预览或应用已审阅的多来源清单")
    run.add_argument("vault_root")
    run.add_argument("manifest")
    run.add_argument("--apply", action="store_true")
    run.add_argument("--plan-out")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            result = prepare_source(Path(args.source_root), args.source_id, args.label)
            atomic_write_json(Path(args.out), result)
            print(json.dumps({"manifest": args.out, "sources": len(result["sources"])}, ensure_ascii=False))
        else:
            manifest_path = Path(args.manifest).resolve()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            plan = build_integration_plan(Path(args.vault_root), manifest, manifest_path.parent)
            result = integration_report(plan, args.apply)
            if args.plan_out:
                atomic_write_json(Path(args.plan_out), result)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"错误: {exc}\n")


if __name__ == "__main__":
    main()
