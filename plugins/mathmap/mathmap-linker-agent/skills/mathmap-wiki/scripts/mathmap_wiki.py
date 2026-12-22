#!/usr/bin/env python3
"""Compile the eight-folder warehouse into a reviewed, versioned Mathmap Wiki.

No model calls and no writes to warehouse notes. Semantic decisions belong to the
agent; this tool binds their evidence and compiles deterministic projections.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict, deque
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from integrate_sources import MD_RE, WIKI_RE, HTML_RE, REFERENCE_RE, _markdown_destination, _prose_parts
from atom_contract import ATOM_KINDS
from subject_profiles import subject_profile, vault_subject

FOLDERS = {"知识讲解": "guide", "知识点": "knowledge", "习题": "question", "问题袋": "problem",
           "知识串联": "organizer", "题型": "organizer", "问题归类": "organizer",
           "概念或公式": "concept_formula", "公式总结": "organizer"}
KNOWLEDGE_KINDS = {"knowledge", "concept_formula"}
TYPES = {"prerequisite", "motivates", "derives", "continuation", "practices", "applies",
         "has_answer", "contains", "references", "scope", "contrasts", "analogous", "broader"}
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$")
SAFE_ASSET = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".pdf"}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encoded(value)).hexdigest()


def sid(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
        name = out.name
    try:
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def inside(root, name):
    result = (root / name).resolve()
    if Path(name).is_absolute() or not result.is_relative_to(root.resolve()):
        raise ValueError(f"路径越界: {name}")
    return result


def split_note(text):
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    properties = {}
    if match:
        for line in match[1].splitlines():
            key, colon, value = line.partition(":")
            if colon:
                try:
                    properties[key.strip()] = json.loads(value.strip())
                except ValueError:
                    properties[key.strip()] = value.strip().strip("'\"")
        text = text[match.end():]
    return properties, text.strip()


def warehouse(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"资料仓库不存在: {root}")
    files, atoms, paths, records = {}, {}, {}, []
    state = root / ".mathmap-linker/import-registry.json"
    sources = json.loads(state.read_text())["sources"] if state.is_file() else {}
    if state.is_file(): files[".mathmap-linker/import-registry.json"] = digest(state.read_bytes())
    folders = dict(FOLDERS)
    derived_kinds = subject_profile(vault_subject(root.parent)).get("derived_atoms", {})
    for kind, spec in derived_kinds.items():
        folders.setdefault(spec["directory"], kind)
    for folder, default in folders.items():
        for path in sorted((root / folder).rglob("*")):
            if not path.is_file() or any(p.startswith(".") for p in path.relative_to(root).parts):
                continue
            name = path.relative_to(root).as_posix()
            data = inside(root, name).read_bytes()
            if path.suffix.lower() != ".md" and path.suffix.lower() not in SAFE_ASSET:
                continue
            files[name] = digest(data)
            if path.suffix.lower() != ".md":
                continue
            props, body = split_note(data.decode("utf-8-sig"))
            kind = "answer" if name.startswith("习题/解析/") else default
            if props.get("kind") == "guide":
                kind = "guide"
            identifier = props.get("id") or "O" + sid(name)
            if not isinstance(identifier, str) or not SAFE_ID.fullmatch(identifier):
                raise ValueError(f"不支持的原子 ID: {name}")
            if identifier in atoms:
                raise ValueError(f"重复原子 ID: {identifier}")
            title = props.get("title") or (re.search(r"^#\s+(.+)", body, re.M).group(1)
                    if re.search(r"^#\s+(.+)", body, re.M) else path.stem)
            source = str(props.get("source_id") or "user-notes")
            sources.setdefault(source, {"label": props.get("source") or "个人资料"})
            topic = next((part for part in Path(name).parts if re.match(r"第[一二三四五六七八九十\d]+章", part)), "")
            atoms[identifier] = {"id": identifier, "kind": kind, "title": title,
                "source_ids": [source], "path": name, "sha256": files[name], "markdown": body,
                "topic": topic, "properties": props}
            paths[name] = identifier
    record_dir = root / ".mathmap-linker/sources"
    for path in sorted(record_dir.glob("*.json")):
        data = path.read_bytes()
        files[path.relative_to(root).as_posix()] = digest(data)
        records.append(json.loads(data))
    # Neutral atom notes do not carry a single source in YAML. Their
    # many-to-many provenance and original node keys live in import records.
    neutral_sources = defaultdict(set)
    for record in records:
        source = record.get("source_id")
        if not source:
            continue
        for unit in record.get("units", {}).values():
            atom = atoms.get(unit.get("id"))
            if not atom or atom["kind"] not in (ATOM_KINDS | set(derived_kinds)) or atom["properties"].get("source_id"):
                continue
            destination = unit.get("destination", "")
            if destination != atom["path"] and not destination.endswith("/" + atom["path"]):
                raise ValueError("来源记录与原子路径不一致")
            neutral_sources[atom["id"]].add(source)
            atom.setdefault("source_node_keys", {})[source] = list(dict.fromkeys(
                p["node_key"] for p in unit.get("pieces", []) if p.get("node_key")))
            sources.setdefault(source, {"label": record.get("source") or source})
    for identifier, source_ids in neutral_sources.items():
        atoms[identifier]["source_ids"] = sorted(source_ids)
    if not any("user-notes" in atom["source_ids"] for atom in atoms.values()):
        sources.pop("user-notes", None)
    explanations = {}
    explanation_file = root / ".mathmap-linker/source-explanations.json"
    if explanation_file.is_file():
        raw = explanation_file.read_bytes()
        files[".mathmap-linker/source-explanations.json"] = digest(raw)
        explanations = json.loads(raw)["entries"]
    return {"root": root, "explanations": explanations, "inventory": files, "input_digest": digest(files), "atoms": atoms,
            "paths": paths, "sources": sources, "records": records}


def changeset(current, previous=None):
    previous = previous or {}
    before = previous.get("inventory", {})
    changed = []
    for name in sorted(set(before) | set(current["inventory"])):
        old, new = before.get(name), current["inventory"].get(name)
        if old == new:
            continue
        category = "relation" if name.startswith(".mathmap-linker/") else (
            "resource" if not name.endswith(".md") else (
                "organization" if FOLDERS.get(name.split("/")[0]) == "organizer" else "atom"))
        changed.append({"path": name, "before_sha256": old, "sha256": new,
                        "action": "remove" if new is None else "create" if old is None else "update",
                        "category": category})
    return {"schema_version": "import-change-set/v1", "run_id": digest([before, current["inventory"]])[:24],
            "source_ids": sorted(current["sources"]), "before_digest": digest(before),
            "after_digest": current["input_digest"], "changes": changed}


def check_evidence(evidence, atoms):
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("语义决定必须绑定原子证据")
    for item in evidence:
        atom = atoms.get(item.get("atom_id"))
        if not atom or item.get("sha256") != atom["sha256"]:
            raise ValueError(f"证据缺失或过期: {item.get('atom_id')}")
        if "start" in item or "end" in item:
            start, end = item.get("start"), item.get("end")
            if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(atom["markdown"]):
                raise ValueError("无效的正文证据区间")
            if item.get("quote") and item["quote"] not in atom["markdown"][start:end]:
                raise ValueError("证据引用不在指定区间内")
        elif item.get("quote") and item["quote"] not in atom["markdown"]:
            raise ValueError("证据引用不在原子正文内")


def normalized_question(atom):
    text = atom["markdown"]
    title = "# " + atom["title"] + "\n"
    if text.startswith(title): text = text[len(title):].lstrip()
    # Only the formal importer's generated navigation is outside the stem.
    # Numeric/symbolic differences inside the question remain significant.
    if atom["properties"].get("kind") == "question":
        text = re.split(r"\n## (?:解析|所属组织|本节相关知识（范围关联）|相关练习组织（范围关联）)\s*\n", text, maxsplit=1)[0]
    return re.sub(r"\s+", "", text)


def cycle(edges, relation):
    adjacent, indegree = defaultdict(set), Counter()
    for e in edges:
        if e["type"] != relation:
            continue
        if e["target"] not in adjacent[e["source"]]:
            adjacent[e["source"]].add(e["target"])
            indegree[e["target"]] += 1
        indegree.setdefault(e["source"], 0)
    queue = deque(n for n, d in indegree.items() if d == 0)
    count = 0
    while queue:
        n = queue.popleft(); count += 1
        for child in adjacent[n]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    return count != len(indegree)


def audit_graph(graph, pages=None):
    errors = []
    nodes = {n["id"]: n for n in graph["nodes"]}
    if len(nodes) != len(graph["nodes"]): errors.append("duplicate_node_id")
    if len({e["id"] for e in graph["edges"]}) != len(graph["edges"]): errors.append("duplicate_edge_id")
    for edge in graph["edges"]:
        if edge["source"] not in nodes or edge["target"] not in nodes: errors.append("missing_endpoint")
        if edge["type"] not in TYPES: errors.append("unknown_relation")
        if not edge.get("evidence"): errors.append("missing_evidence")
        if edge["type"] == "prerequisite" and any(nodes.get(edge[x], {}).get("kind") not in KNOWLEDGE_KINDS for x in ("source", "target")):
            errors.append("invalid_prerequisite_endpoint")
    for relation in ("prerequisite", "contains"):
        if cycle(graph["edges"], relation): errors.append(relation + "_cycle")
    if pages is not None:
        if set(nodes) != set(pages): errors.append("page_coverage")
        for page in pages.values():
            for target in re.findall(r"#node=([A-Za-z0-9_.:%-]+)", page["markdown"]):
                if unquote(target) not in nodes: errors.append("broken_wiki_link")
        if "version" in graph and digest({"graph": {k: v for k, v in graph.items() if k != "version"}, "pages": pages})[:24] != graph["version"]:
            errors.append("snapshot_digest")
    return {"passed": not errors, "errors": sorted(set(errors)), "nodes": len(nodes), "edges": len(graph["edges"])}


def compile_graph(data, review=None, previous=None):
    atoms, paths = data["atoms"], data["paths"]
    if review is not None and review.get("status") != "passed": raise ValueError("语义审核未通过")
    review = review or {"identities": [], "pages": [], "relations": [], "pending": []}
    if any(review.get(k) for k in ("identities", "entities", "pages", "relations", "withdraw_relations")):
        if review.get("status") != "passed" or review.get("input_digest") != data["input_digest"]:
            raise ValueError("语义审核未通过或输入摘要过期")
    aliases = {a: a for a in atoms}
    titles = {}
    for decision in review.get("identities", []):
        members = decision["members"]
        entity = decision["entity_id"]
        if not SAFE_ID.fullmatch(entity) or not members or not decision.get("reason"):
            raise ValueError("身份审核缺少稳定 ID、成员或理由")
        check_evidence(decision.get("evidence"), atoms)
        if set(members) - set(atoms): raise ValueError("身份成员不存在")
        if entity in atoms and entity not in members: raise ValueError("目标实体本身也必须参与身份审核")
        kinds = {atoms[a]["kind"] for a in members}
        if len(kinds) != 1 or kinds & {"organizer", "guide"}:
            raise ValueError("不同类型或独立组织体系不能合并")
        if not set(members).issubset({e["atom_id"] for e in decision["evidence"]}):
            raise ValueError("每个合并成员都需要证据")
        if kinds == {"question"} and len({normalized_question(atoms[a]) for a in members}) != 1:
            raise ValueError("题干或条件不同的习题不能合并")
        for atom in members:
            if aliases[atom] != atom: raise ValueError("原子重复参与身份审核")
            aliases[atom] = entity
        titles[entity] = decision.get("title", atoms[members[0]]["title"])
    # A published entity cannot disappear through an unreviewed remapping.
    redirects = dict((previous or {}).get("redirects", {}))
    redirects.update(review.get("redirects", {}))
    if previous:
        for atom, entity in previous.get("aliases", {}).items():
            if atom in aliases and aliases[atom] != entity and redirects.get(entity) != aliases[atom]:
                raise ValueError("已发布身份改变需要显式 redirects 迁移")
    grouped = defaultdict(list)
    for atom, entity in aliases.items(): grouped[entity].append(atoms[atom])
    nodes, pages, edge_map, assets, warnings = {}, {}, {}, {}, []
    for entity, members in sorted(grouped.items()):
        members.sort(key=lambda a: a["id"])
        representative = next((a for a in members if a["id"] == entity), members[0])
        nodes[entity] = {"id": entity, "kind": representative["kind"],
            "title": titles.get(entity, representative["title"]), "aliases": sorted({a["title"] for a in members}),
            "source_ids": sorted({s for a in members for s in a["source_ids"]}),
            "atom_ids": [a["id"] for a in members], "topic": representative["topic"], "tags": [],
            "page": f"pages/{sid(entity)}.json", "origin": "source"}
    def put(left, right, kind, evidence, origin="source", conditions=""):
        left, right = aliases.get(left, left), aliases.get(right, right)
        if left == right:
            if kind in {"contains", "prerequisite"}: raise ValueError("身份合并导致逻辑自环")
            return
        if left not in nodes or right not in nodes: raise ValueError("关系端点不在当前图谱")
        key = (left, right, kind, origin, conditions)
        edge = edge_map.setdefault(key, {"id": "E" + sid(json.dumps(key)), "source": left, "target": right,
            "type": kind, "origin": origin, "conditions": conditions, "evidence": []})
        if evidence not in edge["evidence"]: edge["evidence"].append(evidence)
    def resolve(raw, owner):
        raw = unquote(raw).strip().strip("<>").split("|")[0]
        if not raw or raw.startswith("#") or urlsplit(raw).scheme: return None
        name = raw.partition("#")[0]
        candidates = [(data["root"] / Path(owner).parent / name).resolve(), (data["root"].parent / name).resolve(), (data["root"] / name).resolve()]
        for path in list(candidates):
            if not path.suffix: candidates.append(path.with_suffix(".md"))
        for path in candidates:
            if path.is_relative_to(data["root"]):
                rel = path.relative_to(data["root"]).as_posix()
                if rel in data["inventory"]: return rel
        matches = [p for p in data["inventory"] if Path(p).name in {name, name + ".md"}]
        return matches[0] if len(matches) == 1 else None
    def rewrite(text, atom, collect=True):
        def mapped(raw, image=False, relation="references"):
            path = resolve(raw, atom["path"])
            if not path:
                if not urlsplit(raw).scheme and Path(unquote(raw).partition('#')[0]).suffix.lower() in {".zip", ".json", ".canvas"}:
                    return "#local-source"
                if not raw.startswith("#") and not urlsplit(raw).scheme and Path(unquote(raw).partition('#')[0]).suffix.lower() in SAFE_ASSET | {".md"}:
                    raise ValueError(f"本地链接缺失或有歧义: {atom['path']} → {raw}")
                return None
            if path in paths:
                target = aliases[paths[path]]
                if collect:
                    put(atom["id"], target, relation, {"atom_id": atom["id"], "sha256": atom["sha256"], "path": atom["path"]})
                return "#node=" + target
            extension = Path(path).suffix.lower()
            if extension not in SAFE_ASSET:
                return "#local-source" if extension in {".json", ".zip", ".canvas"} else None
            asset_path = f"assets/{data['inventory'][path]}{extension}"
            assets[asset_path] = {"sha256": data["inventory"][path], "source_path": path}
            return asset_path
        def md(m):
            headings = re.findall(r"^##\s+(.+)$", text[:m.start()], re.M)
            relation = "scope" if headings and "范围关联" in headings[-1] else "references"
            raw, title = _markdown_destination(m[2]); value = mapped(raw, relation=relation)
            return m[1] + value + title + m[3] if value else m[0]
        def wiki(m):
            raw, _, label = m[2].partition("|"); value = mapped(raw)
            return f"[{label or Path(raw).stem}]({value})" if value else m[0]
        def html(m):
            value = mapped(m[2]); return m[1] + value + m[3] if value else m[0]
        def ref(m):
            value = mapped(m[2]); return m[1] + value + m[3] if value else m[0]
        return "".join(part if protected else REFERENCE_RE.sub(ref, HTML_RE.sub(html, WIKI_RE.sub(wiki, MD_RE.sub(md, part))))
                       for protected, part in _prose_parts(text))
    for entity, members in sorted(grouped.items()):
        contributions = []
        for atom in sorted(members, key=lambda a: a["id"]):
            contributions.append({"atom_id": atom["id"], "path": atom["path"], "sha256": atom["sha256"],
                "source_ids": atom["source_ids"], "markdown": rewrite(atom["markdown"], atom)})
            scopes = set(atom["properties"].get("knowledge_point_scopes", []))
            for prop_name in ("相关知识点", "引出知识点"):
                for item in atom["properties"].get(prop_name, []):
                    if not isinstance(item, str): continue
                    m = WIKI_RE.fullmatch(item)
                    path = resolve(m[2].partition("|")[0] if m else item, atom["path"])
                    if path in paths:
                        target_atom = paths[path]
                        rel = "motivates" if prop_name == "引出知识点" else ("scope" if target_atom in scopes else "references")
                        put(atom["id"], aliases[target_atom], rel, {"atom_id": atom["id"], "sha256": atom["sha256"], "path": atom["path"]})
        pages[entity] = {"id": entity, "markdown": contributions[0]["markdown"] if len(contributions) == 1 else
            f"# {nodes[entity]['title']}\n\n此入口汇集 {len(contributions)} 份来源表述，详见来源页签。",
            "origin": "source", "contributions": contributions, "history": []}
    for item in review.get("entities", []):
        entity = item["id"]
        if not isinstance(entity, str) or not SAFE_ID.fullmatch(entity) or item.get("kind") not in {*KNOWLEDGE_KINDS, "organizer", "guide"} or not item.get("reason") or not item.get("markdown"):
            raise ValueError("编辑实体需要稳定 ID、有效类型、正文和理由")
        check_evidence(item.get("evidence"), atoms)
        if entity in nodes and nodes[entity]["kind"] != item["kind"]: raise ValueError("编辑实体与来源实体类型冲突")
        contributors = [atoms[e["atom_id"]] for e in item["evidence"]]
        nodes[entity] = {**nodes.get(entity, {}), "id": entity, "kind": item["kind"], "title": item["title"],
            "aliases": sorted(set(nodes.get(entity, {}).get("aliases", [])) | set(item.get("aliases", []))),
            "source_ids": sorted(set(nodes.get(entity, {}).get("source_ids", [])) | {s for a in contributors for s in a["source_ids"]}),
            "atom_ids": nodes.get(entity, {}).get("atom_ids", []), "topic": item.get("topic", ""),
            "tags": item.get("tags", []), "page": f"pages/{sid(entity)}.json", "origin": "editorial"}
        pages[entity] = {"id": entity, "markdown": item["markdown"], "origin": "editorial",
            "evidence": item["evidence"], "contributions": pages.get(entity, {}).get("contributions", []) or [
                {"atom_id": a["id"], "path": a["path"], "sha256": a["sha256"], "source_ids": a["source_ids"], "markdown": rewrite(a["markdown"], a, False)} for a in contributors],
            "history": [{"reason": item["reason"], "input_digest": data["input_digest"]}]}
    # Preserve original order/ownership using reviewed organizer metadata, never arbitrary backlinks.
    for atom in atoms.values():
        props = atom["properties"]
        if atom["kind"] != "organizer" or not (props.get("source_children") or props.get("member_atom_ids")): continue
        source = atom["source_ids"][0]
        for index, identifier in enumerate(props.get("member_atom_ids", [])):
            if identifier in atoms:
                put(atom["id"], identifier, "contains", {"atom_id": atom["id"], "sha256": atom["sha256"], "source_order": index})
        for index, key in enumerate(props.get("source_children", [])):
            matches = [a for a in atoms.values() if source in a["source_ids"] and (
                (a["properties"].get("source_organizer_key") == key and a["properties"].get("view") == props.get("view"))
                or key in a["properties"].get("source_node_keys", [])
                or key in a.get("source_node_keys", {}).get(source, []))]
            for child in matches:
                if (child["kind"] == "organizer" or child["kind"] == props.get("view")
                        or child["kind"] == "question" and props.get("view") == "question_type"):
                    put(atom["id"], child["id"], "contains", {"atom_id": atom["id"], "sha256": atom["sha256"], "source_order": index})
    for record in data["records"]:
        units = record.get("units", {})
        for unit in units.values():
            if unit.get("kind") == "answer" and unit.get("question") in units:
                q, a = units[unit["question"]]["id"], unit["id"]
                if q in atoms and a in atoms: put(q, a, "has_answer", {"source_id": record["source_id"], "record": "reviewed-import"})
        for edge in record.get("review", {}).get("relations", []):
            if edge["from"] in units and edge["to"] in units:
                left, right = units[edge["from"]]["id"], units[edge["to"]]["id"]
                if left in atoms and right in atoms:
                    put(left, right, edge["type"], {"source_id": record["source_id"], "upstream": edge["evidence"]})
    for decision in review.get("pages", []):
        entity = decision["entity_id"]
        if entity not in pages or not decision.get("reason"): raise ValueError("综合页面缺少实体或理由")
        check_evidence(decision.get("evidence"), atoms)
        pages[entity].update({"markdown": decision["markdown"], "origin": "editorial",
            "evidence": decision["evidence"], "history": [{"reason": decision["reason"], "input_digest": data["input_digest"]}]})
        nodes[entity]["origin"] = "editorial"
    for edge in review.get("relations", []):
        if edge.get("type") not in TYPES or not edge.get("reason") or edge.get("origin") not in {"source", "editorial"}:
            raise ValueError("审核关系缺少类型、理由或来源性质")
        check_evidence(edge.get("evidence"), atoms)
        for item in edge["evidence"]:
            put(edge["from"], edge["to"], edge["type"], {**item, "reason": edge["reason"]}, edge["origin"], edge.get("conditions", ""))
    # Keep the snapshot v1 kinds. A source explanation is a guide with its own page.
    for eid, record in sorted(data.get("explanations", {}).items()):
        if eid not in atoms or atoms[eid]["path"] != record["path"]:
            raise ValueError("来源讲解页缺失或身份漂移: " + record["path"])
        for rel in record["relations"]:
            target = rel["target_id"]
            evidence = {"atom_id": eid, "sha256": atoms[eid]["sha256"], "role": rel["kind"],
                        "reason": rel["reason"], "source_id": record["source_id"]}
            if rel.get("anchor"):
                evidence.update(anchor=rel["anchor"], quote=rel["quote"])
            kind = rel["kind"] if rel["kind"] in {"derives", "applies"} else "references"
            put(eid, target, kind, evidence)
            if rel["kind"] == "explains":
                page = pages[aliases[target]]
                label = record["source_label"] + "｜" + record["focus"]
                item = {"source_id": record["source_id"], "label": label, "page_id": aliases[eid]}
                if item not in page.setdefault("source_explanations", []):
                    page["source_explanations"].append(item)
                    page["markdown"] += "\n\n[" + label + "](#node=" + aliases[eid] + ")"
        for edge in record.get("knowledge_relations", []):
            kind = {"specializes": "broader"}.get(edge["kind"], edge["kind"])
            left, right = edge["from_id"], edge["to_id"]
            put(left, right, kind, {"atom_id": eid, "reason": edge["reason"], "quote": edge["quote"]})
        for ans in record["answers"]:
            put(paths[ans["path"]], paths[ans["target"]], "applies",
                {"atom_id": paths[ans["path"]], "quote": ans["quote"], "reason": ans["reason"]})
            put(paths[ans["path"]], eid, "references",
                {"atom_id": eid, "anchor": ans["anchor"], "source_id": record["source_id"]})
    edges = sorted(edge_map.values(), key=lambda e: e["id"])
    for decision in review.get("withdraw_relations", []):
        if not decision.get("reason"): raise ValueError("撤回关系需要理由")
        check_evidence(decision.get("evidence"), atoms)
        edges = [e for e in edges if not (e["id"] == decision["edge_id"] and e["origin"] == "editorial")]
    for old in redirects:
        target, seen = redirects[old], {old}
        while target in redirects:
            if target in seen: raise ValueError("身份重定向成环")
            seen.add(target); target = redirects[target]
        if target not in nodes: raise ValueError("身份重定向目标不存在")
        redirects[old] = target
    # Do not display an ordinary reference beside a more precise reviewed relation.
    precise = {(e["source"], e["target"]) for e in edges if e["type"] != "references"}
    edges = [e for e in edges if e["type"] != "references" or (e["source"], e["target"]) not in precise]
    for entity, page in pages.items(): nodes[entity]["content_hash"] = digest(page["markdown"].encode())
    graph = {"schema_version": "graph-snapshot/v1", "graph_id": "mathmap", "input_digest": data["input_digest"],
        "compiler_version": 1,
        "nodes": list(nodes.values()), "edges": edges, "aliases": aliases, "redirects": redirects,
        "sources": [{"id": k, "label": v.get("label", k)} for k, v in sorted(data["sources"].items())],
        "assets": assets, "pending": review.get("pending", []), "warnings": warnings}
    audit = audit_graph(graph, pages)
    if not audit["passed"]: raise ValueError("图谱验证失败: " + ", ".join(audit["errors"]))
    graph["version"] = digest({"graph": graph, "pages": pages})[:24]
    return graph, pages, audit


def canvas(graph, prior=None, prefix="Mathmap-Wiki"):
    prior = prior or {}
    old = {n["id"]: n for n in (prior or {}).get("nodes", [])}
    selected = [n for n in graph["nodes"] if n["kind"] == "knowledge"]
    nodes = []
    for i, n in enumerate(selected):
        node_id = "N" + sid(n["id"])
        existing = old.get(node_id, {})
        nodes.append({"id": node_id, "type": "file", "file": f"{prefix}/versions/{graph['version']}/wiki/{sid(n['id'])}.md",
            "x": existing.get("x", i % 9 * 530), "y": existing.get("y", i // 9 * 330),
            "width": existing.get("width", 420), "height": existing.get("height", 250)})
    ids = {n["id"] for n in selected}
    edges = [{"id": e["id"], "fromNode": "N" + sid(e["source"]), "toNode": "N" + sid(e["target"]),
        "label": e["type"], "fromSide": "right", "toSide": "left"} for e in graph["edges"]
        if e["source"] in ids and e["target"] in ids and e["type"] != "references"]
    generated_nodes = [n["id"] for n in nodes]
    generated_edges = [e["id"] for e in edges]
    previous_generated = set(prior.get("mathmap_generated_nodes", [n["id"] for n in prior.get("nodes", [])
        if n.get("type") == "file" and str(n.get("file", "")).startswith(prefix + "/versions/") and n["id"].startswith("N")]))
    previous_edges = set(prior.get("mathmap_generated_edges", [e["id"] for e in prior.get("edges", [])
        if e["id"].startswith("E") and e.get("fromNode") in previous_generated and e.get("toNode") in previous_generated]))
    extras = [n for n in prior.get("nodes", []) if n["id"] not in previous_generated and n["id"] not in generated_nodes]
    manual_edges = [e for e in prior.get("edges", []) if e["id"] not in previous_edges and e["id"] not in generated_edges]
    retained = {n["id"] for n in nodes + extras}
    for edge in manual_edges:
        for endpoint in (edge.get("fromNode"), edge.get("toNode")):
            if endpoint not in retained and endpoint in old:
                extras.append(old[endpoint]); retained.add(endpoint)
    return {"nodes": nodes + extras, "edges": edges + manual_edges, "mathmap_version": graph["version"],
        "mathmap_generated_nodes": generated_nodes, "mathmap_generated_edges": generated_edges}


def local_markdown(page, graph, warehouse_root, note_path):
    """Keep browser IDs in JSON, but emit native relative links for Obsidian."""
    def destination(raw):
        if raw.startswith("#node="): return sid(unquote(raw[6:])) + ".md"
        if raw.startswith("assets/"): return "../" + raw
        return raw
    def md(match):
        raw, title = _markdown_destination(match[2])
        return match[1] + destination(raw) + title + match[3]
    def html(match): return match[1] + destination(match[2]) + match[3]
    text = "".join(part if protected else HTML_RE.sub(html, MD_RE.sub(md, part))
                   for protected, part in _prose_parts(page["markdown"]))
    if page["origin"] == "editorial" or len(page["contributions"]) > 1:
        text += "\n\n## 来源表述\n\n"
        for contribution in page["contributions"]:
            relative = os.path.relpath(warehouse_root / contribution["path"], note_path.parent)
            text += f"- [{contribution['atom_id']}]({relative})\n"
    return (text + "\n").encode()


class WikiPlan:
    def __init__(self, root, output, review=None):
        self.root, self.output = Path(root).resolve(), Path(output).resolve()
        if self.output == self.root or self.output.is_relative_to(self.root) or self.root.is_relative_to(self.output):
            raise ValueError("Wiki 输出必须独立于八目录仓库")
        self.state_path = self.output / ".mathmap-wiki/state.json"
        current_file = self.output / "current.json"
        self.pointer_bytes = current_file.read_bytes() if current_file.is_file() else None
        if self.pointer_bytes:
            pointer = json.loads(self.pointer_bytes)
            version_state = inside(self.output, str(Path(pointer["graph"]).parent / "state.json"))
            if version_state.is_file(): self.state_path = version_state
        self.state_bytes = self.state_path.read_bytes() if self.state_path.is_file() else None
        self.previous = json.loads(self.state_bytes) if self.state_bytes else {}
        self.data = warehouse(self.root)
        if review is not None and self.previous.get("review"):
            prior = self.previous["review"]
            for key, identity in (("identities", lambda x:x["entity_id"]), ("entities", lambda x:x["id"]),
                ("pages", lambda x:x["entity_id"]), ("relations", lambda x:(x["from"],x["to"],x["type"],x.get("origin"),x.get("conditions",""))),
                ("withdraw_relations", lambda x:x["edge_id"])):
                merged = {identity(item):item for item in prior.get(key, [])}
                merged.update({identity(item):item for item in review.get(key, [])})
                review[key] = list(merged.values())
            review["redirects"] = {**prior.get("redirects", {}), **review.get("redirects", {})}
        if review is None and self.previous.get("review"):
            review = dict(self.previous["review"])
            # Reuse decisions only if every bound source is unchanged.
            for key in ("identities", "entities", "pages", "relations", "withdraw_relations"):
                for item in review.get(key, []): check_evidence(item.get("evidence"), self.data["atoms"])
            review["input_digest"] = self.data["input_digest"]
        self.review = review
        self.graph, self.pages, self.audit = compile_graph(self.data, review, self.previous)
        self.version = self.graph["version"]
        self.change_set = changeset(self.data, self.previous)
        self.outputs = {}
        base = f"versions/{self.version}"
        self.outputs[base + "/graph.json"] = encoded(self.graph)
        for identifier, page in self.pages.items():
            self.outputs[base + "/" + self.graph_node(identifier)["page"]] = encoded(page)
            name = base + f"/wiki/{sid(identifier)}.md"
            self.outputs[name] = local_markdown(page, self.graph, self.root, self.output / name)
        for name, item in self.graph["assets"].items():
            self.outputs[base + "/" + name] = inside(self.root, item["source_path"]).read_bytes()
        previous_canvas = self.output / f"versions/{self.previous.get('version', '')}/概览.canvas"
        prior = json.loads(previous_canvas.read_text()) if previous_canvas.is_file() else None
        self.outputs[base + "/概览.canvas"] = encoded(canvas(self.graph, prior, self.output.name))
        existing_changes = self.output / base / "change-set.json"
        self.outputs[base + "/change-set.json"] = existing_changes.read_bytes() if existing_changes.is_file() else encoded(self.change_set)
        self.outputs[base + "/audit.json"] = encoded(self.audit)
        self.outputs["current.json"] = encoded({"schema_version": "wiki-current/v1", "version": self.version, "graph": base + "/graph.json"})
        self.outputs["索引.md"] = ("# Mathmap Wiki\n\n" + f"当前版本：`{self.version}`\n\n"
            + f"[知识概览]({base}/概览.canvas)\n\n" + "\n".join(f"- [{n['title']}]({base}/wiki/{sid(n['id'])}.md)" for n in self.graph["nodes"] if n["kind"] == "knowledge") + "\n").encode()
        self.expected = {name: digest(inside(self.output, name).read_bytes()) if inside(self.output, name).is_file() else None for name in self.outputs}
        self.conflicts = []
        for name, baseline in self.previous.get("files", {}).items():
            path = inside(self.output, name)
            if not path.is_file() or digest(path.read_bytes()) != baseline:
                # A Canvas position edit is carried into the next version; other edits need a reviewed merge.
                if name.endswith(".canvas") and path.is_file(): continue
                self.conflicts.append(name)
        for name, expected in self.expected.items():
            baseline = self.previous.get("files", {}).get(name)
            wanted = digest(self.outputs[name])
            if expected is not None and expected != wanted and (baseline is None or expected != baseline):
                if name not in self.conflicts: self.conflicts.append(name)

    def graph_node(self, identifier):
        # Called once per entity during compilation, indexed lazily.
        if not hasattr(self, "node_index"): self.node_index = {n["id"]: n for n in self.graph["nodes"]}
        return self.node_index[identifier]

    def report(self):
        changed = [name for name, data in self.outputs.items() if self.expected[name] != digest(data)]
        return {"version": self.version, "applied": False, "audit": self.audit, "conflicts": self.conflicts,
            "changes": changed, "change_set": self.change_set, "pending": self.graph["pending"]}

    def apply(self):
        if self.conflicts: raise ValueError("Wiki 手工修改冲突: " + ", ".join(self.conflicts))
        if self.graph["pending"]: raise ValueError("待审清单未清零，拒绝应用新版本")
        if warehouse(self.root)["input_digest"] != self.data["input_digest"]: raise ValueError("规划后资料变化")
        if (self.state_path.read_bytes() if self.state_path.is_file() else None) != self.state_bytes: raise ValueError("规划后 Wiki 注册表变化")
        if ((self.output / "current.json").read_bytes() if (self.output / "current.json").is_file() else None) != self.pointer_bytes:
            raise ValueError("规划后当前版本变化")
        for name, expected in self.expected.items():
            path = inside(self.output, name)
            if (digest(path.read_bytes()) if path.is_file() else None) != expected: raise ValueError("规划后 Wiki 文件变化")
        if not self.report()["changes"]:
            return {**self.report(), "applied": True}
        # Only immutable version data is installed before the current pointer.
        for name, data in self.outputs.items():
            if name in {"current.json", "索引.md"}: continue
            if self.expected[name] != digest(data): write(inside(self.output, name), data)
        baseline = dict(self.previous.get("files", {}))
        baseline.update({name: digest(data) for name, data in self.outputs.items()})
        state = {"version": self.version, "inventory": self.data["inventory"], "aliases": self.graph["aliases"],
                 "redirects": self.graph["redirects"], "files": baseline, "review": self.review}
        # An interrupted run leaves a complete old pointer; retry can adopt identical staged data.
        write(self.output / f"versions/{self.version}/state.json", encoded(state))
        write(self.output / ".mathmap-wiki/state.json", encoded(state))
        write(self.output / "索引.md", self.outputs["索引.md"])
        write(self.output / "current.json", self.outputs["current.json"])
        log = self.output / ".mathmap-wiki/log.jsonl"
        with log.open("ab") as stream: stream.write(json.dumps({"operation": "apply", "version": self.version, "run_id": self.change_set["run_id"]}, ensure_ascii=False).encode() + b"\n")
        return {**self.report(), "applied": True}


def published(output):
    output = Path(output).resolve()
    pointer = json.loads((output / "current.json").read_text())
    graph_path = inside(output, pointer["graph"])
    graph = json.loads(graph_path.read_text())
    pages = {n["id"]: json.loads(inside(graph_path.parent, n["page"]).read_text()) for n in graph["nodes"]}
    return graph, pages, graph_path.parent


def export_web(output, destination):
    graph, pages, base = published(output)
    if not audit_graph(graph, pages)["passed"]: raise ValueError("Wiki 审计失败，拒绝导出")
    destination = Path(destination).resolve()
    if destination == base or destination.is_relative_to(base) or base.is_relative_to(destination): raise ValueError("导出目录不能覆盖 Wiki")
    target = destination / "versions" / graph["version"]
    for path in base.rglob("*"):
        if path.is_file():
            relative = path.relative_to(base).as_posix()
            if relative.endswith(".canvas") or relative.startswith("wiki/") or relative in {"state.json", "audit.json", "change-set.json"}: continue
            if relative in graph["assets"] and digest(path.read_bytes()) != graph["assets"][relative]["sha256"]:
                raise ValueError("图片哈希变化，拒绝导出")
            dest = inside(target, path.relative_to(base).as_posix())
            if dest.exists() and dest.read_bytes() != path.read_bytes(): raise ValueError("导出目标含未知修改")
            if not dest.exists(): write(dest, path.read_bytes())
    write(destination / "current.json", encoded({"version": graph["version"], "graph": f"versions/{graph['version']}/graph.json"}))
    return {"version": graph["version"], "destination": str(destination)}


def publish(output, expected_version=None, transport=None, workers=8):
    """Upload privately, verify immutable artifacts, then atomically activate via RPC."""
    graph, pages, base = published(output)
    if not audit_graph(graph, pages)["passed"]: raise ValueError("Wiki 审计失败，拒绝发布")
    for name, asset in graph["assets"].items():
        if digest(inside(base, name).read_bytes()) != asset["sha256"]: raise ValueError("图片哈希变化，拒绝发布")
    def request(method, endpoint, payload=None, raw=None, content_type="application/json"):
        url = os.environ.get("SUPABASE_URL", "").rstrip("/")
        secret = os.environ.get("SUPABASE_SECRET_KEY", "")
        if not url.startswith("https://") and not url.startswith("http://127.0.0.1"):
            raise ValueError("需要 SUPABASE_URL")
        if not secret.startswith(("sb_secret_", "eyJ")):
            raise ValueError("SUPABASE_SECRET_KEY 需要维护端 Secret key，不能使用 Publishable key")
        headers = {"apikey": secret, "Content-Type": content_type}
        if secret.startswith("eyJ"): headers["Authorization"] = "Bearer " + secret
        body = raw if raw is not None else encoded(payload) if payload is not None else None
        from http.client import IncompleteRead
        from socket import timeout as SocketTimeout
        from urllib.error import HTTPError, URLError
        import time
        for attempt in range(4):
            try:
                with urlopen(Request(url + endpoint, data=body, headers=headers, method=method), timeout=90) as response:
                    data = response.read()
                    return json.loads(data) if data and content_type == "application/json" else data
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == 3: raise
                error.close()
            except (IncompleteRead, URLError, TimeoutError, SocketTimeout, ConnectionError):
                if attempt == 3: raise
            time.sleep(0.5 * (2 ** attempt))
    call = transport or request
    version = graph["version"]
    import mimetypes
    if not 1 <= workers <= 16: raise ValueError("发布并发数必须在 1 到 16 之间")
    paths = []
    for path in sorted(base.rglob("*")):
        if not path.is_file(): continue
        name = path.relative_to(base).as_posix()
        if name.endswith(".canvas") or name.startswith("wiki/") or name in {"audit.json", "change-set.json", "state.json"}: continue
        paths.append(path)
    def upload(path):
        name = path.relative_to(base).as_posix()
        raw = path.read_bytes()
        object_name = f"{version}/{name}"
        # upsert is forbidden. Existing immutable objects are downloaded and compared.
        try:
            call("POST", "/storage/v1/object/wiki-base/" + object_name, raw=raw,
                 content_type=mimetypes.guess_type(name)[0] or "application/octet-stream")
        except Exception as error:
            from urllib.error import HTTPError
            if not isinstance(error, HTTPError) or error.code not in (400, 409): raise
        fetched = call("GET", "/storage/v1/object/authenticated/wiki-base/" + object_name, content_type="application/octet-stream")
        if digest(fetched) != digest(raw): raise ValueError("云端对象哈希不一致，拒绝激活")
        return name, digest(raw)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        manifest = dict(pool.map(upload, paths))
    result = call("POST", "/rest/v1/rpc/publish_graph", payload={"p_graph": graph, "p_pages": pages,
        "p_manifest": manifest, "p_expected_version": expected_version})
    return {"version": version, "published": True, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "plan", "apply"):
        p = sub.add_parser(command); p.add_argument("warehouse"); p.add_argument("--output", required=True)
        p.add_argument("--review"); p.add_argument("--report")
        if command == "prepare": p.add_argument("--change-set")
    for command in ("audit", "query", "export", "publish"):
        p = sub.add_parser(command); p.add_argument("output")
        if command == "query": p.add_argument("text"); p.add_argument("--limit", type=int, default=12)
        if command == "export": p.add_argument("destination")
        if command == "publish": p.add_argument("--expected-version")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            data = warehouse(args.warehouse)
            state_path = Path(args.output) / ".mathmap-wiki/state.json"
            previous = json.loads(state_path.read_text()) if state_path.is_file() else {}
            changes = changeset(data, previous)
            handoff = json.loads(Path(args.change_set).read_text()) if args.change_set else None
            if handoff and (handoff.get("schema_version") != "import-change-set/v1" or handoff.get("after_digest") != data["input_digest"]):
                raise ValueError("入库变更清单过期或类型错误")
            by_title = defaultdict(list)
            for atom in data["atoms"].values(): by_title[atom["title"]].append(atom["id"])
            result = {"schema_version": "wiki-review/v1", "status": "pending", "input_digest": data["input_digest"],
                **{key: (previous.get("review") or {}).get(key, []) for key in ("identities", "entities", "pages", "relations", "withdraw_relations")},
                "redirects": previous.get("redirects", {}), "pending": [], "change_set": changes, "import_change_set": handoff,
                "candidates": [ids for ids in by_title.values() if len(ids) > 1],
                "atoms": [{k: v for k, v in a.items() if k not in {"properties", "markdown"}} for a in data["atoms"].values()]}
        elif args.command in {"plan", "apply"}:
            review = json.loads(Path(args.review).read_text()) if args.review else None
            plan = WikiPlan(args.warehouse, args.output, review)
            result = plan.apply() if args.command == "apply" else plan.report()
        elif args.command == "export": result = export_web(args.output, args.destination)
        elif args.command == "publish": result = publish(args.output, args.expected_version)
        else:
            graph, pages, base = published(args.output)
            if args.command == "audit":
                result = audit_graph(graph, pages)
                for name, asset in graph["assets"].items():
                    if digest(inside(base, name).read_bytes()) != asset["sha256"]:
                        result["errors"].append("asset_hash"); result["passed"] = False
            else:
                query = args.text.casefold()
                scored = []
                for n in graph["nodes"]:
                    page = pages[n["id"]]
                    score = (8 if query in n["title"].casefold() else 0) + sum(query in x.casefold() for x in n["aliases"]) + (query in page["markdown"].casefold())
                    if score: scored.append((score, n["id"], n))
                result = {"version": graph["version"], "results": [{"id": n["id"], "title": n["title"],
                    "citation": f"{base}/wiki/{sid(n['id'])}.md", "excerpt": pages[n["id"]]["markdown"][:350],
                    "sources": [{k:v for k,v in c.items() if k != "markdown"} for c in pages[n["id"]]["contributions"]],
                    "relations": [e for e in graph["edges"] if n["id"] in (e["source"], e["target"])]}
                    for _, _, n in sorted(scored, key=lambda x: (-x[0], x[1]))[:args.limit]]}
        if getattr(args, "report", None): write(args.report, encoded(result))
        # The full graph/review can be written to --report; stdout stays compact.
        print(json.dumps({k: v for k, v in result.items() if k not in {"atoms", "candidates", "change_set", "changes"}}, ensure_ascii=False, indent=2))
        if result.get("conflicts") or result.get("passed") is False: return 1
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"Mathmap Wiki: {error}", file=sys.stderr); return 2


if __name__ == "__main__":
    sys.exit(main())
