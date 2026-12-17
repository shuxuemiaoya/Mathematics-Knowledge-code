#!/usr/bin/env python3
"""Review-bound refinement of published knowledge pages, without source repartition.

prepare freezes current pages; plan projects explicit source compositions and
stable numeric filenames; apply commits a previously inspected hash-bound plan.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import posixpath
import re
import tempfile
import zipfile
import base64
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from source_atom_boundaries import model_reviewed

from integrate_sources import MD_RE, WIKI_RE, HTML_RE, REFERENCE_RE, _markdown_destination, _prose_parts
from link_to_mathmap import _safe_component
from atom_contract import VERSION as ATOM_CONTRACT, source_property, validate_content_title


LEDGER = ".mathmap-linker/knowledge-number-ledger.json"
ENDINGS = {"后置问题", "原文校核记录", "先修知识", "后续知识", "本节例题与练习", "本节练习", "本节相关知识（范围关联）", "所属组织", "相关练习组织（范围关联）", "引出的知识", "后续说明", "前文依据", "相关原子", "引用本原子", "解析", "对应题目"}


BARE_ACTIVITY_LABEL_RE = re.compile(
    r"^(?:思考|探究|观察|问题|议一议|想一想|做一做|试一试|"
    r"尝试·思考|观察·思考|操作·思考|思考·交流|操作·交流|回顾·思考|尝试·交流)[：:\s]*$"
)


def teaching_issues(text: str) -> list[str]:
    """Definite fragments, bare classroom activity labels, and broken formula syntax cannot be approved away."""
    visible = re.sub(r"!\[[^\]]*\]\((?:[^()]|\([^()]*\))*\)|<img\b[^>]*>", "", text, flags=re.I)
    visible = re.sub(r"^\s*#{1,6}\s*定义摘录（来源原文）\s*$", "", visible, flags=re.M)
    visible = re.sub(r"<[^>]+>|\*\*|__", "", visible)
    lines = [line.strip() for line in visible.splitlines() if line.strip()]
    caption = re.compile(r"^(?:(?:图|表)\s*\d+(?:[.\-]\d+)*|从.{1,8}看|[①②③④⑤⑥⑦⑧⑨⑩]|[（(]?[0-9A-D]+[）)])$")
    if not lines or all(caption.fullmatch(line) for line in lines):
        return ["knowledge-media-caption-fragment"]
    if all(re.fullmatch(r"(?:计算|化简|解|解答|答案|分析|证明)\s*[:：]?", line) for line in lines):
        return ["knowledge-label-only-fragment"]
    if any(BARE_ACTIVITY_LABEL_RE.fullmatch(line) for line in lines):
        return ["knowledge-bare-activity-label"]
    if len(re.findall(r"(?<!\\)\$\$", text)) % 2:
        return ["knowledge-unclosed-display-math"]
    no_dd = re.sub(r"(?<!\\)\$\$.*?(?<!\\)\$\$", "", text, flags=re.S)
    if len(re.findall(r"(?<!\\)\$", no_dd)) % 2:
        return ["knowledge-unclosed-inline-math"]
    for match in re.finditer(r"(?<!\\)\$([^$\n]+)(?<!\\)\$", no_dd):
        if r"\tag" in match.group(1):
            return ["knowledge-inline-math-tag"]
    for match in re.finditer(r"\$\$(.*?)\$\$|(?<![\\$])\$(?!\$)(.*?)(?<!\\)\$", text, re.S):
        tex = match[1] if match[1] is not None else match[2]
        level = 0
        for brace in re.finditer(r"(?<!\\)[{}]", tex):
            level += 1 if brace[0] == "{" else -1
            if level < 0:
                break
        if level:
            return ["knowledge-unclosed-tex-group"]
    return []


def body(text: str) -> str:
    return re.sub(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", "", text, count=1, flags=re.S).strip()


def component(text: str) -> str:
    text = _safe_component(text)
    while len(text.encode()) > 140:
        text = text[:-1]
    return text or "未命名"


def sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def packed(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def seal(value: dict) -> dict:
    value = {k: v for k, v in value.items() if k != "artifact_sha256"}
    value["artifact_sha256"] = sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return value


def verify(value: dict, kind: str) -> None:
    if value.get("kind") != kind or value.get("artifact_sha256") != seal(value)["artifact_sha256"]:
        raise ValueError(f"Missing or stale sealed {kind}")


def local(root: Path, name: str) -> Path:
    result = (root / name).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError(f"Path escapes scope: {name}")
    return result


def teaching_span(text: str) -> tuple[int, int]:
    front = re.match(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", text, re.S)
    start = front.end() if front else 0
    title = re.search(r"^# [^\n]*\n", text[start:], re.M)
    if title:
        start += title.end()
    explanation = re.search(r"^## 知识讲解\s*\n", text[start:], re.M)
    if explanation:
        start += explanation.end()
    end = len(text)
    for heading in re.finditer(r"^## ([^\n]+)\n?", text[start:], re.M):
        if heading[1].strip() in ENDINGS:
            end = start + heading.start()
            break
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def property_set(text: str, name: str, value) -> str:
    front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    if not front:
        raise ValueError("Published knowledge is missing YAML frontmatter")
    block = front[1]
    pattern = re.compile(r"^" + re.escape(name) + r":[^\n]*(?:\n[ \t]+[^\n]*)*", re.M)
    new = name + ": " + json.dumps(value, ensure_ascii=False, sort_keys=True)
    block = pattern.sub(lambda m: new, block, count=1) if pattern.search(block) else block.rstrip() + "\n" + new
    return "---\n" + block + "\n---\n" + text[front.end():].lstrip("\r\n")


def properties(text: str) -> dict[str, str]:
    front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    if not front:
        raise ValueError("Knowledge frontmatter is missing")
    return {m[1]: m[0] for m in re.finditer(r"^([A-Za-z_][\w-]*):[^\n]*(?:\n[ \t]+[^\n]*)*", front[1], re.M)}


def source_archive(target: Path, sid: str, record: dict) -> tuple[dict[str, bytes], str]:
    path = target / f".mathmap-linker/source-archives/{sid}.zip"
    raw = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        data = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    inventory = record["input_inventory"]
    if set(data) != set(inventory) or any(sha(data[name]) != digest for name, digest in inventory.items()):
        raise ValueError("Frozen source archive disagrees with its input inventory")
    return data, sha(raw)


def prepare(vault: Path, source_id: str, output="Mathmap") -> dict:
    vault = vault.resolve()
    target = local(vault, output)
    registry_path = target / ".mathmap-linker/import-registry.json"
    record_path = target / f".mathmap-linker/sources/{source_id}.json"
    registry_raw, record_raw = registry_path.read_bytes(), record_path.read_bytes()
    registry, record = json.loads(registry_raw), json.loads(record_raw)
    archive, archive_sha = source_archive(target, source_id, record)
    graph = json.loads(archive["book-graph.json"].decode("utf-8-sig"))
    graph_nodes = {n["key"]: n for n in graph["nodes"]}
    pages = {}
    for group, unit in record["units"].items():
        if unit["kind"] != "knowledge":
            continue
        path = local(vault, unit["destination"])
        text = path.read_text(encoding="utf-8-sig")
        start, end = teaching_span(text)
        if not text[start:end].strip():
            raise ValueError(f"Empty teaching content: {unit['destination']}")
        refined = record.get("knowledge_refinement", {}).get("pages", {}).get(unit["id"])
        source_order = refined["source_order"] if refined else min((graph_nodes[p["node_key"]].get("source_range", [10**12])[0], p["start"]) for p in unit["pieces"])
        kid = unit["id"]
        if kid in pages:
            raise ValueError("A source has duplicate published knowledge identities")
        pages[kid] = {"id": kid, "group": group, "title": unit["title"], "destination": unit["destination"], "sha256": sha(path.read_bytes()), "registered_sha256": registry["files"].get(unit["destination"]), "teaching_range": [start, end], "teaching_content": text[start:end], "teaching_sha256": sha(text[start:end]), "source_order": list(source_order), "unit": unit}
    knowledge_files = {p.relative_to(vault).as_posix(): sha(p.read_bytes()) for p in sorted((target / "知识点").glob("*.md"))}
    ledger = target / LEDGER
    raw_source = {"file": graph.get("source_markdown"), "sha256": graph.get("source_markdown_sha256")}
    if raw_source["file"] and Path(raw_source["file"]).is_file() and sha(Path(raw_source["file"]).read_bytes()) != raw_source["sha256"]:
        raise ValueError("Upstream raw Markdown is stale")
    return seal({"version": 1, "kind": "knowledge-refinement-baseline", "source_id": source_id, "output": output, "source_record": record_path.relative_to(vault).as_posix(), "source_record_sha256": sha(record_raw), "registry_sha256": sha(registry_raw), "archive_sha256": archive_sha, "origin_inventory_sha256": registry["sources"][source_id]["inventory_sha256"], "pages": pages, "global_knowledge_files": knowledge_files, "ledger_sha256": sha(ledger.read_bytes()) if ledger.exists() else None, "raw_source": raw_source})


class RefinementPlan:
    def __init__(self, vault: Path, baseline: dict, review: dict):
        verify(baseline, "knowledge-refinement-baseline")
        self.vault = vault.resolve()
        self.base, self.review = baseline, review
        self.output, self.sid = baseline["output"], baseline["source_id"]
        self.target = local(self.vault, self.output)
        if prepare(self.vault, self.sid, self.output) != baseline:
            raise ValueError("Knowledge baseline is stale; prepare and review again")
        if (review.get("version") != 1 or review.get("kind") != "knowledge-refinement-review" or review.get("status") != "passed" or review.get("source_id") != self.sid or review.get("baseline_sha256") != baseline["artifact_sha256"]):
            raise ValueError("Review is missing, unpassed, or bound to another baseline")
        self.registry_path = f"{self.output}/.mathmap-linker/import-registry.json"
        self.record_path = baseline["source_record"]
        self.registry = json.loads(local(self.vault, self.registry_path).read_bytes())
        self.record = json.loads(local(self.vault, self.record_path).read_bytes())
        from knowledge_contributions import load as load_contributions
        shared_pages = load_contributions(self.vault, self.output)["pages"]
        if any(p["destination"] in shared_pages for p in baseline["pages"].values()):
            raise ValueError("来源包含已审核的跨来源知识贡献；改名、拆分或修订须专项迁移全部贡献，不能覆盖共享正文。普通重导仍可重放。")
        self.neutral_atoms = self.record.get("atom_contract") == ATOM_CONTRACT
        self.archive, _ = source_archive(self.target, self.sid, self.record)
        self.graph = json.loads(self.archive["book-graph.json"].decode("utf-8-sig"))
        self.nodes = {n["key"]: n for n in self.graph["nodes"]}
        self.file_nodes = {n["filename"]: n for n in self.graph["nodes"]}
        self.expected, self.external_expected, self.contents = {}, {}, {}
        self.read(self.registry_path)
        self.read(self.record_path)
        self.read(f"{self.output}/.mathmap-linker/source-archives/{self.sid}.zip")
        self.pages, self.old_to_pages, self.pathmap = {}, {}, {}
        self.lineage, self.new_ids = [], {}
        self._validate_operations()
        self._numbers()
        for old_id, new_ids in self.old_to_pages.items():
            old_path = baseline["pages"][old_id]["destination"]
            primary = old_id if old_id in new_ids else new_ids[0]
            self.pathmap[old_path] = self.pages[primary]["destination"]
        self.inventory = {p.relative_to(self.vault).as_posix() for p in self.target.rglob("*") if p.is_file() and not any(x.startswith(".") for x in p.relative_to(self.target).parts)}
        self.short_paths = defaultdict(list)
        for name in self.inventory:
            self.short_paths[Path(name).name].append(name)
            if name.endswith(".md"):
                self.short_paths[Path(name).stem].append(name)
        self._render_pages()
        self._rewrite_references()
        self._provenance()

    def read(self, relative: str) -> bytes:
        path = local(self.vault, relative)
        data = path.read_bytes()
        self.expected[relative] = sha(data)
        return data

    def _resolve_id(self, identifier: str) -> str:
        if identifier.startswith("new:"):
            if not re.fullmatch(r"new:[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", identifier):
                raise ValueError("New knowledge needs a stable ASCII semantic key")
            self.new_ids.setdefault(identifier, "K" + sha(self.sid + ":knowledge-refinement:" + identifier[4:])[:14])
            return self.new_ids[identifier]
        if identifier not in self.base["pages"]:
            raise ValueError(f"Unknown published knowledge identity: {identifier}")
        return identifier

    def _validate_operations(self):
        seen = set()
        for index, operation in enumerate(self.review.get("operations", [])):
            action, old_ids = operation.get("action"), operation.get("old_ids", [])
            if action not in {"keep", "composition", "merge", "split", "new"} or len(str(operation.get("reason", ""))) < 8 or not operation.get("learning_objective"):
                raise ValueError("Each operation needs an action, concrete reason, and learning objective")
            renamed = any(operation.get("title", operation.get("recommended_title", self.base["pages"][kid]["title"]))
                          != self.base["pages"][kid]["title"] for kid in old_ids if kid in self.base["pages"])
            if (action != "keep" or renamed) and not model_reviewed(operation):
                raise ValueError("Knowledge boundary/title changes require an llm review of the full teaching context")
            if len(set(old_ids)) != len(old_ids) or any(i not in self.base["pages"] or i in seen for i in old_ids):
                raise ValueError("Old knowledge identities must be reviewed exactly once")
            if (action == "new" and old_ids) or (action in {"keep", "composition", "split"} and len(old_ids) != 1) or (action == "merge" and len(old_ids) < 2):
                raise ValueError("Operation identity cardinality is invalid")
            if action != "keep" and any(self.base["pages"][i]["sha256"] != self.base["pages"][i]["registered_sha256"] for i in old_ids):
                raise ValueError("A manually edited knowledge page needs an explicit separate reconciliation before refinement")
            if action == "keep":
                page_defs = [{"id": old_ids[0], "title": operation.get("title", operation.get("recommended_title", self.base["pages"][old_ids[0]]["title"])), "components": [{"type": "current", "id": old_ids[0], "sha256": self.base["pages"][old_ids[0]]["teaching_sha256"]}]}]
                for field in ("motivations", "follow_ups", "corrections", "source_order"):
                    if field in operation:
                        page_defs[0][field] = operation[field]
            else:
                page_defs = operation.get("pages", [])
            if not page_defs or (action in {"composition", "merge", "new"} and len(page_defs) != 1) or (action == "split" and len(page_defs) < 2):
                raise ValueError("Operation output cardinality is invalid")
            ids = [self._resolve_id(p.get("id", "")) for p in page_defs]
            if len(set(ids)) != len(ids) or any(i in self.pages for i in ids):
                raise ValueError("Refinement outputs must have unique knowledge identities")
            if action in {"keep", "composition"} and ids != old_ids:
                raise ValueError("Keep/composition must retain the published identity")
            if action == "merge" and (operation.get("survivor_id") not in old_ids or ids != [operation["survivor_id"]]):
                raise ValueError("Merge must explicitly name its surviving published identity")
            if action == "split" and old_ids[0] not in ids:
                raise ValueError("Split must retain the published ID for its primary output")
            if action in {"split", "new"} and any(i not in old_ids and not p.get("id", "").startswith("new:") for i, p in zip(ids, page_defs)):
                raise ValueError("Additional outputs must use explicit new: semantic keys")
            for subindex, (kid, definition) in enumerate(zip(ids, page_defs)):
                if not definition.get("title") or not definition.get("components"):
                    raise ValueError("Each knowledge output needs a title and ordered source components")
                if self.neutral_atoms:
                    validate_content_title("knowledge", definition["title"])
                components = definition["components"]
                for c in components:
                    if c.get("type") not in {"current", "native", "raw"} or not re.fullmatch(r"[0-9a-f]{64}", c.get("sha256", "")):
                        raise ValueError("Each source component needs a type and exact excerpt hash")
                template = kid if kid in self.base["pages"] else old_ids[0] if old_ids else definition.get("template_id")
                if template not in self.base["pages"]:
                    raise ValueError("A new page requires an existing template_id for protected metadata and navigation")
                group = self.base["pages"][kid]["group"] if kid in self.base["pages"] else f"{self.sid}:knowledge-refinement:{kid}"
                if kid not in self.base["pages"] and "source_order" not in definition:
                    raise ValueError("A new knowledge output needs explicit source_order for its teaching target")
                source_order = definition.get("source_order", self.base["pages"].get(kid, {}).get("source_order"))
                if not isinstance(source_order, list) or len(source_order) < 2 or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in source_order):
                    raise ValueError("Knowledge source_order must contain nonnegative source coordinates")
                self.pages[kid] = {"id": kid, "group": group, "title": definition["title"], "components": components, "definition": definition, "template_id": template, "source_groups": [self.base["pages"][i]["group"] for i in old_ids], "learning_objective": definition.get("learning_objective", operation["learning_objective"]), "source_order": source_order, "action": action}
            for old_id in old_ids:
                self.old_to_pages[old_id] = ids
            self.lineage.append({"action": action, "old_ids": old_ids, "new_ids": ids, "survivor_id": operation.get("survivor_id"), "reason": operation["reason"], "learning_objective": operation["learning_objective"]})
            seen.update(old_ids)
        if seen != set(self.base["pages"]):
            raise ValueError(f"Review must cover every knowledge page: missing {sorted(set(self.base['pages']) - seen)}")

    def _component_order(self, components, index, subindex):
        positions = []
        for c in components:
            if c["type"] == "current" and c.get("id") in self.base["pages"]:
                a, b = self.base["pages"][c["id"]]["source_order"]
                positions.append([a, b + c.get("range", [0])[0]])
            elif c["type"] == "raw":
                positions.append([c.get("line_range", [10**12])[0], c.get("range", [0])[0]])
            elif c["type"] == "native" and c.get("file") in self.file_nodes:
                positions.append([self.file_nodes[c["file"]].get("source_range", [10**12])[0], c.get("range", [0])[0]])
        return (min(positions) if positions else [10**12, index]) + [subindex]

    def _numbers(self):
        name = f"{self.output}/{LEDGER}"
        ledger_file = local(self.vault, name)
        if ledger_file.exists():
            self.ledger = json.loads(self.read(name))
        else:
            self.expected[name] = None
            self.ledger = {"version": 1, "next_number": 1, "assignments": {}}
            if set(self.base["global_knowledge_files"]) != {p["destination"] for p in self.base["pages"].values()}:
                raise ValueError("First numbering migration requires all global knowledge pages to be explicitly reviewed")
        assignments = self.ledger["assignments"]
        values = [v["number"] for v in assignments.values() if v.get("number") is not None]
        if len(values) != len(set(values)) or any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in values):
            raise ValueError("Global knowledge-number ledger is invalid")
        if self.ledger["next_number"] <= max(values, default=0):
            raise ValueError("Global knowledge-number ledger would reuse a number")
        for page in sorted(self.pages.values(), key=lambda p: (p["source_order"], p["id"])):
            kid = page["id"]
            if kid not in assignments:
                assignments[kid] = {"number": self.ledger["next_number"], "status": "active"}
                self.ledger["next_number"] += 1
            elif assignments[kid].get("status") == "retired":
                raise ValueError("A retired knowledge identity cannot be silently resurrected")
            number = assignments[kid]["number"]
            page["number"] = number
            name = component(page['title']) + (".md" if self.neutral_atoms else f"--{number:06d}.md")
            page["destination"] = f"{self.output}/知识点/{name}"
        for old, ids in self.old_to_pages.items():
            if old not in self.pages:
                if old not in assignments:
                    assignments[old] = {"number": None}
                assignments[old].update(status="retired", redirect_to=ids[0])
        if len({p["destination"].casefold() for p in self.pages.values()}) != len(self.pages):
            raise ValueError("Knowledge filename collision")

    def _find_target(self, raw, owner):
        raw = raw.strip().strip("<>")
        if not raw or raw.startswith("#") or raw.startswith("//") or urlsplit(raw).scheme:
            return None
        filename, sep, anchor = raw.partition("#")
        filename = unquote(filename)
        candidates = [(local(self.vault, owner).parent / filename).resolve(), (self.vault / filename).resolve()]
        for candidate in candidates:
            for item in (candidate, Path(str(candidate) + ".md")):
                if item.is_relative_to(self.vault):
                    relative = item.relative_to(self.vault).as_posix()
                    if relative in self.inventory or relative in self.pathmap or relative in self.contents:
                        return relative, ("#" + anchor if sep else "")
        matches = list(dict.fromkeys(self.short_paths.get(Path(filename).name, [])))
        if len(matches) == 1:
            return matches[0], ("#" + anchor if sep else "")
        if len(matches) > 1 and any(p in self.pathmap for p in matches):
            raise ValueError(f"Ambiguous short knowledge reference: {owner} -> {raw}")
        return None

    def rewrite(self, text, owner, new_owner=None, mapper=None):
        new_owner = new_owner or owner
        def mapped(raw, wiki=False):
            resolved = mapper(raw) if mapper else self._find_target(raw, owner)
            if resolved is None:
                return None
            target, anchor = resolved
            if mapper is None and target not in self.pathmap and Path(owner).parent == Path(new_owner).parent:
                return None
            destination = self.pathmap.get(target, target)
            if wiki:
                return destination.removesuffix(".md") + anchor
            return quote(os.path.relpath(destination, str(Path(new_owner).parent)).replace(os.sep, "/"), safe="/.-_") + anchor
        def md(m):
            raw, title = _markdown_destination(m[2])
            value = mapped(raw)
            return m[1] + value + title + m[3] if value else m[0]
        def wiki(m):
            raw, sep, alias = m[2].partition("|")
            value = mapped(raw, True)
            return m[1] + "[[" + value + (sep + alias if sep else "") + "]]" if value else m[0]
        def ref(m):
            value = mapped(m[2])
            return m[1] + value + m[3] if value else m[0]
        # Inline math inside a link label must not hide its destination.
        # Complete links are atomic; links beginning inside literal code,
        # frontmatter or mathematics remain untouched.
        for pattern, replace in ((MD_RE, md), (WIKI_RE, wiki), (REFERENCE_RE, ref), (HTML_RE, ref)):
            offset, protected_ranges = 0, []
            for protected, part in _prose_parts(text):
                if protected:
                    protected_ranges.append((offset, offset + len(part)))
                offset += len(part)
            text = pattern.sub(lambda m: m[0] if any(a <= m.start() < b for a, b in protected_ranges) else replace(m), text)
        return text

    def _excerpt(self, c, page):
        kind = c["type"]
        if kind == "current":
            origin = self.base["pages"].get(c.get("id"))
            if not origin:
                raise ValueError("Current components must cite a prepared knowledge identity")
            full = origin["teaching_content"]
            raw = self._char_slice(full, c.get("range", [0, len(full)]))
            if sha(raw) != c["sha256"]:
                raise ValueError("Current teaching excerpt hash is stale")
            return self.rewrite(raw, origin["destination"], page["destination"])
        if kind == "native":
            filename = c["file"]
            if filename not in self.archive or not filename.endswith(".md"):
                raise ValueError("Native excerpt must cite frozen source Markdown")
            full = body(self.archive[filename].decode("utf-8-sig"))
            a, b = c.get("range", [0, len(full)])
            raw = self._char_slice(full, [a, b])
            if sha(raw) != c["sha256"]:
                raise ValueError("Native excerpt hash is stale")
            for correction in reversed(sorted(self.record["review"].get("corrections", []), key=lambda p: p["start"])):
                if correction["file"] != filename or not (a < correction["end"] and correction["start"] < b):
                    continue
                if not a <= correction["start"] < correction["end"] <= b:
                    raise ValueError("Native excerpt cuts through a verified OCR correction")
                x, y = correction["start"], correction["end"]
                if sha(full[x:y]) != correction["sha256"]:
                    raise ValueError("Stored source correction is stale")
                raw = raw[:x-a] + correction["replacement"] + raw[y-a:]
            def resolve(raw_link):
                if not raw_link or raw_link.startswith("#") or urlsplit(raw_link).scheme:
                    return None
                value, sep, anchor = unquote(raw_link.strip("<>")).partition("#")
                candidates = [posixpath.normpath(posixpath.join(str(Path(filename).parent), value)), value]
                source_file = next((p for p in candidates if p in self.archive), None)
                if source_file is None:
                    matches = [p for p in self.archive if Path(p).name in {Path(value).name, Path(value).name + ".md"}]
                    source_file = matches[0] if len(matches) == 1 else None
                if source_file is None:
                    raise ValueError(f"Unresolved native excerpt resource: {filename} -> {raw_link}")
                if source_file.endswith(".md"):
                    node = self.file_nodes.get(source_file)
                    destinations = self.record["source_node_targets"].get(node["key"], []) if node else []
                    if len(destinations) != 1:
                        raise ValueError("Native note reference has multiple published targets")
                    target = destinations[0]
                else:
                    target = self._asset(self.archive[source_file], Path(source_file).suffix, page, source_file, c)
                return target, ("#" + anchor if sep else "")
        else:
            path = Path(c["file"]).expanduser().resolve()
            expected = self.base["raw_source"]
            if str(path) != str(Path(expected["file"]).resolve()):
                raise ValueError("Raw context must cite this book's immutable raw source")
            data = path.read_bytes()
            self.external_expected[str(path)] = sha(data)
            if sha(data) != expected["sha256"]:
                raise ValueError("Raw source changed")
            lines = data.decode("utf-8-sig").splitlines()
            a, b = c["line_range"]
            if any(isinstance(v, bool) or not isinstance(v, int) for v in (a, b)) or not 1 <= a <= b <= len(lines):
                raise ValueError("Raw excerpt line range is invalid")
            raw = "\n".join(lines[a-1:b])
            raw = self._char_slice(raw, c.get("range", [0, len(raw)]))
            if sha(raw) != c["sha256"]:
                raise ValueError("Raw excerpt hash is stale")
            def resolve(raw_link):
                if not raw_link or raw_link.startswith("#") or urlsplit(raw_link).scheme:
                    return None
                value, sep, anchor = unquote(raw_link.strip("<>")).partition("#")
                resource = (path.parent / value).resolve()
                if resource.suffix.lower() in {".md", ".canvas"}:
                    raise ValueError("Raw context note references need an explicit native mapping")
                data = resource.read_bytes()
                self.external_expected[str(resource)] = sha(data)
                return self._asset(data, resource.suffix, page, str(resource), c), ("#" + anchor if sep else "")
        # Demote source headings without deleting their words; isolated empty
        # Markdown headings are converter layout noise, never content.
        raw = re.sub(r"^\s{0,3}#{1,6}(?:[ \t]+(.*))?$", lambda m: m[1] or "", raw, flags=re.M)
        return self.rewrite(raw, page["destination"], mapper=resolve)

    @staticmethod
    def _char_slice(text, span):
        if not isinstance(span, list) or len(span) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in span) or not 0 <= span[0] < span[1] <= len(text):
            raise ValueError("Source character range is invalid")
        return text[span[0]:span[1]]

    def _asset(self, data, suffix, page, source_file, context):
        digest = sha(data)
        target = f"{self.output}/知识点/attachments/{digest[:2]}/{digest}{suffix.lower()}"
        if local(self.vault, target).exists():
            if sha(self.read(target)) != digest:
                raise ValueError("Knowledge image hash collision")
        else:
            self.expected[target] = None
            self.contents[target] = data
        record = self.record.setdefault("assets", {}).setdefault(target, {"sha256": digest, "source_files": [], "used_by": []})
        if record["sha256"] != digest:
            raise ValueError("Source asset metadata disagrees with its content hash")
        if source_file not in record["source_files"]:
            record["source_files"].append(source_file)
        if page["id"] not in record["used_by"]:
            record["used_by"].append(page["id"])
        context_record = {"component": context, "resource": source_file, "knowledge_id": page["id"]}
        if context_record not in record.setdefault("context_projections", []):
            record["context_projections"].append(context_record)
        return target

    def _page_owners(self, page):
        groups = page["source_groups"]
        return list(dict.fromkeys(owner for group in groups for owner in self.record["units"][group]["owners"])) or self.base["pages"][page["template_id"]]["unit"]["owners"]

    def _component_nodes(self, page):
        """Source membership of a projection, without claiming primary coverage."""
        keys = []
        for item in page["components"]:
            if item["type"] == "raw":
                start, end = item["line_range"]
                candidates = [node for node in self.nodes.values()
                              if node.get("layer") == "atom" and node.get("coverage_role", "primary") == "primary"
                              and node.get("source_range", [10**12, 0])[0] <= end
                              and node.get("source_range", [10**12, 0])[1] >= start]
                keys.extend(node["key"] for node in candidates)
            elif item["type"] == "native":
                node = self.file_nodes.get(item["file"])
                if node:
                    keys.append(node["key"])
            else:
                origin = self.base["pages"][item["id"]]["unit"]
                keys.extend(p["node_key"] for p in origin["pieces"])
                keys.extend(self.file_nodes[f]["key"] for f in origin.get("sources", []) if f in self.file_nodes)
        return list(dict.fromkeys(keys))

    def _render_pages(self):
        profile = json.loads(self.archive.get("book-profile.json", b"{}"))
        pdf_digest = profile.get("source", {}).get("sha256")
        for kid, page in self.pages.items():
            template = self.base["pages"][page["template_id"]]
            text = self.read(template["destination"]).decode("utf-8-sig")
            start, end = template["teaching_range"]
            teaching = text[start:end]
            if page["action"] != "keep":
                teaching = "\n\n".join(self._excerpt(c, page).strip() for c in page["components"])
                for correction in page["definition"].get("corrections", []):
                    old, new = correction.get("old"), correction.get("new")
                    evidence = correction.get("evidence", {})
                    if not old or not isinstance(new, str) or teaching.count(old) != 1 or sha(old) != correction.get("sha256") or not correction.get("reason") or evidence.get("pdf_sha256") != pdf_digest or not evidence.get("pages") or any(isinstance(p, bool) or not isinstance(p, int) or p < 1 for p in evidence["pages"]):
                        raise ValueError("Display correction needs a unique exact literal, hash, reason, and source-PDF page evidence")
                    teaching = teaching.replace(old, new, 1)
                if not teaching.strip():
                    raise ValueError("Refined knowledge teaching content is empty")
                text = text[:start] + teaching + text[end:]
            issues = teaching_issues(teaching)
            if issues:
                raise ValueError(f"Invalid independent knowledge body {page['title']}: {', '.join(issues)}")
            # These are generated presentation wrappers, not source sentences.
            text = re.sub(r"^#{1,6}[ \t]+定义摘录（来源原文）[ \t]*\n?", "", text, flags=re.M)
            text = re.sub(r"^#{1,6}[ \t]*\n", "", text, flags=re.M)
            contributor_ids = [old for old, ids in self.old_to_pages.items() if kid in ids]
            protected = {"id", "kind", "title", "source_id", "source", "source_files", "source_node_keys", "knowledge_number", "learning_objective", "knowledge_refinement", "source_spans", "verified_corrections"}
            fields = properties(text)
            extra_sections = []
            for old_id in contributor_ids:
                if old_id == page["template_id"]:
                    continue
                old = self.base["pages"][old_id]
                other_text = self.read(old["destination"]).decode("utf-8-sig")
                for name, block in properties(other_text).items():
                    if name in protected:
                        continue
                    if name not in fields:
                        text = text.replace("\n---\n", "\n" + block + "\n---\n", 1)
                        fields[name] = block
                    elif fields[name] != block:
                        try:
                            left = json.loads(fields[name].split(":", 1)[1].strip())
                            right = json.loads(block.split(":", 1)[1].strip())
                        except ValueError:
                            raise ValueError(f"Conflicting manual metadata in merged knowledge: {name}")
                        if not isinstance(left, list) or not isinstance(right, list):
                            raise ValueError(f"Conflicting manual metadata in merged knowledge: {name}")
                        value = list(dict.fromkeys(left + right))
                        text = property_set(text, name, value)
                        fields = properties(text)
                suffix = other_text[old["teaching_range"][1]:]
                for match in re.finditer(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |\Z)", suffix):
                    if match[1].strip() == "原文校核记录":
                        section = "## 合并来源原文校核记录\n" + match[2]
                    elif match[1].strip() not in ENDINGS:
                        section = match[0]
                    else:
                        continue
                    if section.strip() not in text and section not in extra_sections:
                        extra_sections.append(section)
            if extra_sections:
                text += "\n\n" + "\n\n".join(extra_sections).strip() + "\n"
            text = property_set(text, "id", kid)
            text = property_set(text, "kind", "knowledge")
            text = property_set(text, "title", page["title"])
            text = property_set(text, "knowledge_number", page["number"])
            text = property_set(text, "learning_objective", page["learning_objective"])
            if not self.neutral_atoms:
                text = property_set(text, "source_spans", page["components"])
            refinement_properties = {"version": 1, "baseline_sha256": self.base["artifact_sha256"]}
            if not self.neutral_atoms:
                refinement_properties["source_groups"] = page["source_groups"]
            text = property_set(text, "knowledge_refinement", refinement_properties)
            source_files = list(dict.fromkeys(f for g in page["source_groups"] for f in self.record["units"][g]["sources"]))
            for c in page["components"]:
                if c["type"] == "native" and c["file"] not in source_files:
                    source_files.append(c["file"])
                elif c["type"] == "current":
                    source_files.extend(f for f in self.base["pages"][c["id"]]["unit"]["sources"] if f not in source_files)
            source_files.extend(self.nodes[key]["filename"] for key in self._component_nodes(page)
                                if self.nodes[key]["filename"] not in source_files)
            if source_files and not self.neutral_atoms:
                text = property_set(text, "source_files", source_files)
                text = property_set(text, "source_node_keys", list(dict.fromkeys(self.file_nodes[f]["key"] for f in source_files if f in self.file_nodes)))
            if not self.neutral_atoms:
                text = re.sub(r"^# [^\n]*$", lambda m: "# " + page["title"], text, count=1, flags=re.M)
            if "motivations" in page["definition"]:
                ids = page["definition"]["motivations"]
                if not isinstance(ids, list) or len(ids) != len(set(ids)):
                    raise ValueError("Page motivations must be an ordered list of problem IDs")
                problems = {u["id"]: u for u in self.record["units"].values() if u["kind"] == "problem"}
                if any(pid not in problems for pid in ids):
                    raise ValueError("Page motivation references an unknown problem identity")
                block = ""
                if ids:
                    block = "## 情境引入与思考\n\n" + "\n\n".join("![](" + quote(os.path.relpath(problems[pid]["destination"], str(Path(page["destination"]).parent)).replace(os.sep, "/"), safe="/.-_") + ")" for pid in ids) + "\n\n"
                motivation = re.search(r"(?ms)^## 情境引入与思考[ \t]*\n.*?(?=^## 知识讲解[ \t]*\n|\Z)", text)
                if motivation:
                    text = text[:motivation.start()] + block + text[motivation.end():]
                elif block:
                    title = re.search(r"^# [^\n]*\n", text, re.M)
                    text = text[:title.end()] + "\n" + block + text[title.end():].lstrip("\n")
            if "follow_ups" in page["definition"]:
                fu_ids = page["definition"]["follow_ups"]
                if not isinstance(fu_ids, list) or len(fu_ids) != len(set(fu_ids)):
                    raise ValueError("Page follow_ups must be an ordered list of problem IDs")
                problems = {u["id"]: u for u in self.record["units"].values() if u["kind"] == "problem"}
                if any(pid not in problems for pid in fu_ids):
                    raise ValueError("Page follow_up references an unknown problem identity")
                fu_block = ""
                if fu_ids:
                    fu_block = "\n\n## 后置问题\n\n" + "\n\n".join("![](" + quote(os.path.relpath(problems[pid]["destination"], str(Path(page["destination"]).parent)).replace(os.sep, "/"), safe="/.-_") + ")" for pid in fu_ids) + "\n\n"
                existing_fu = re.search(r"(?ms)\n*^## 后置问题[ \t]*\n.*?(?=^## |\Z)", text)
                if existing_fu:
                    text = text[:existing_fu.start()] + (fu_block.rstrip() + "\n\n" if fu_block else "\n\n") + text[existing_fu.end():].lstrip("\n")
                elif fu_block:
                    _, t_end = teaching_span(text)
                    text = text[:t_end] + fu_block + text[t_end:].lstrip("\n")
            corrections = page["definition"].get("corrections", [])
            if corrections:
                text += "\n## 知识整理校核记录\n\n" + "\n".join("- " + c["reason"] for c in corrections) + "\n"
            if self.neutral_atoms:
                front = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
                block = front[1]
                for key in properties(text):
                    if source_property(key):
                        block = re.sub(r"^" + re.escape(key) + r":[^\n]*(?:\n[ \t]+[^\n]*)*\n?", "", block, flags=re.M)
                rest = text[front.end():]
                # Pure v2 knowledge atoms omit `# Title` and single-source `## <source>` headings.
                rest = re.sub(r"\A[ \t\r\n]*# [^\n]*\r?\n?", "", rest)
                rest = re.sub(r"\A[ \t\r\n]*#{2,3} " + re.escape(self.record["source"]) + r"[ \t]*\r?\n?", "", rest)
                text = "---\n" + block.strip() + "\n---\n" + rest.lstrip("\r\n")
            text = self.rewrite(text, template["destination"], page["destination"])
            page["markdown"], page["sha256"] = text, sha(text)
            page["corrections"] = page["definition"].get("corrections", [])
            if "motivations" in page["definition"]:
                page["motivations"] = page["definition"]["motivations"]
            if "follow_ups" in page["definition"]:
                page["follow_ups"] = page["definition"]["follow_ups"]
            self.contents[page["destination"]] = text.encode()

    def _rewrite_references(self):
        old_paths = set(self.pathmap)
        split_paths = {self.base["pages"][kid]["destination"]: ids for kid, ids in self.old_to_pages.items() if len(ids) > 1}
        for name in sorted(self.inventory):
            if name in old_paths:
                continue
            if name.endswith(".md"):
                original = self.read(name).decode("utf-8-sig")
                text = original
                if 'view: "knowledge"' in text and f'source_id: "{self.sid}"' in text:
                    lines = []
                    for line in text.splitlines():
                        matches = list(MD_RE.finditer(line))
                        if len(matches) == 1 and line.lstrip().startswith("- "):
                            raw, _ = _markdown_destination(matches[0][2])
                            target = self._find_target(raw, name)
                            ids = split_paths.get(target[0]) if target else None
                            if ids:
                                for kid in ids:
                                    p = self.pages[kid]
                                    href = quote(os.path.relpath(p["destination"], str(Path(name).parent)).replace(os.sep, "/"), safe="/.-_")
                                    lines.append(f"- [{p['title']}]({href})")
                                continue
                        lines.append(line)
                    text = "\n".join(lines) + ("\n" if original.endswith("\n") else "")
                text = self.rewrite(text, name)
                # Managed relationship fields contain active links/IDs in YAML;
                # other frontmatter/formula/code literals stay protected.
                if self.neutral_atoms and (name.startswith(f"{self.output}/问题袋/") or name.startswith(f"{self.output}/习题/")):
                    for prop_name in ("引出知识点", "相关知识点"):
                        front = re.match(r"\A---\r?\n(.*?)\r?\n---", text, re.S)
                        field = re.search(rf"^{prop_name}: (.+)$", front[1], re.M) if front else None
                        if field:
                            previous = json.loads(field[1])
                            updated = []
                            for value in previous:
                                match = WIKI_RE.fullmatch(value)
                                raw_target = match[2].partition("|")[0] if match else None
                                target = self._find_target(raw_target, name) if raw_target else None
                                if target and target[0] in split_paths:
                                    updated.extend(f"[[{self.pages[kid]['destination']}]]" for kid in split_paths[target[0]])
                                elif target and target[0] in self.pathmap:
                                    updated.append(f"[[{self.pathmap[target[0]]}]]")
                                else:
                                    updated.append(value)
                            updated = list(dict.fromkeys(updated))
                            if updated != previous:
                                start = front.start(1) + field.start(1)
                                end = front.start(1) + field.end(1)
                                text = text[:start] + json.dumps(updated, ensure_ascii=False) + text[end:]
                    if name.startswith(f"{self.output}/习题/"):
                        for id_prop in ("knowledge_points", "knowledge_point_scopes"):
                            front = re.match(r"\A---\r?\n(.*?)\r?\n---", text, re.S)
                            field = re.search(rf"^{id_prop}: (.+)$", front[1], re.M) if front else None
                            if field:
                                previous = json.loads(field[1])
                                updated = []
                                for kid in previous:
                                    if kid in self.old_to_pages:
                                        updated.extend(self.old_to_pages[kid])
                                    else:
                                        updated.append(kid)
                                updated = list(dict.fromkeys(updated))
                                if updated != previous:
                                    start = front.start(1) + field.start(1)
                                    end = front.start(1) + field.end(1)
                                    text = text[:start] + json.dumps(updated, ensure_ascii=False) + text[end:]
                if 'view: "knowledge"' in text and f'source_id: "{self.sid}"' in text:
                    props = properties(text)
                    raw_owner = props.get("source_organizer_key", "").split(":", 1)[-1].strip()
                    try:
                        owner = json.loads(raw_owner)
                    except ValueError:
                        owner = None
                    by_path = {p["destination"]: p for p in self.pages.values()}
                    eligible = [p for p in self.pages.values() if owner in self._page_owners(p)]
                    seen, output_lines, entries = set(), [], []
                    for line in text.splitlines():
                        matches = list(MD_RE.finditer(line))
                        page = None
                        if len(matches) == 1 and line.lstrip().startswith("- "):
                            raw, _ = _markdown_destination(matches[0][2])
                            target = self._find_target(raw, name)
                            page = by_path.get(target[0]) if target else None
                        if page is not None:
                            if page["id"] in seen:
                                continue
                            seen.add(page["id"])
                            href = quote(os.path.relpath(page["destination"], str(Path(name).parent)).replace(os.sep, "/"), safe="/.-_")
                            line = f"- [{page['title']}]({href})"
                            entries.append((len(output_lines), page))
                        output_lines.append(line)
                    for page in sorted(eligible, key=lambda p: (p["source_order"], p["id"])):
                        if page["id"] in seen:
                            continue
                        later = next((i for i, other in entries if other["source_order"] > page["source_order"]), None)
                        position = later if later is not None else (entries[-1][0] + 1 if entries else next((i for i, l in enumerate(output_lines) if l.startswith("上级：")), len(output_lines)))
                        href = quote(os.path.relpath(page["destination"], str(Path(name).parent)).replace(os.sep, "/"), safe="/.-_")
                        output_lines.insert(position, f"- [{page['title']}]({href})")
                        entries = [(i + (i >= position), other) for i, other in entries]
                        entries.append((position, page))
                        entries.sort(key=lambda item: item[0])
                        seen.add(page["id"])
                    text = "\n".join(output_lines) + ("\n" if original.endswith("\n") else "")
                if name.startswith(f"{self.output}/知识串联/") and name.endswith("/来源与整理说明.md") and f'source_id: "{self.sid}"' in text:
                    text = re.sub(r"(- 知识点：)\d+( 份)", lambda m: m[1] + str(len(self.pages)) + m[2], text)
                if text != original:
                    self.contents[name] = text.encode()
            elif name.endswith(".canvas"):
                raw = self.read(name)
                canvas = json.loads(raw)
                changed = False
                for node in canvas.get("nodes", []):
                    for field in ("file", "mathmap_file"):
                        if node.get(field) in self.pathmap:
                            node[field] = self.pathmap[node[field]]
                            changed = True
                    if isinstance(node.get("text"), str):
                        text = self.rewrite(node["text"], name)
                        changed |= text != node["text"]
                        node["text"] = text
                if changed:
                    self.contents[name] = packed(canvas)

    def _provenance(self):
        original_groups = {p["group"] for p in self.base["pages"].values()}
        group_mapping = {self.base["pages"][old]["group"]: ids for old, ids in self.old_to_pages.items()}
        old_units = copy.deepcopy(self.record["units"])
        for asset_path, asset in self.record.get("assets", {}).items():
            if not asset_path.startswith(f"{self.output}/知识点/attachments/"):
                continue
            mapped = []
            for old in asset.get("used_by", []):
                if old in self.old_to_pages:
                    mapped.extend(self.old_to_pages[old])
                elif old in group_mapping:
                    mapped.extend(self.pages[i]["group"] for i in group_mapping[old])
                else:
                    mapped.append(old)
            asset["used_by"] = list(dict.fromkeys(mapped))
        units = {g: u for g, u in old_units.items() if g not in original_groups}
        for kid, page in self.pages.items():
            template = self.base["pages"][page["template_id"]]["unit"]
            unit = copy.deepcopy(template)
            unit.update(id=kid, group=page["group"], title=page["title"], destination=page["destination"], knowledge_number=page["number"], presentation_components=page["components"], refinement_source_groups=page["source_groups"])
            unit["owners"] = self._page_owners(page)
            unit["sources"] = list(dict.fromkeys(f for g in page["source_groups"] for f in old_units[g]["sources"]))
            unit["sources"].extend(self.nodes[key]["filename"] for key in self._component_nodes(page) if self.nodes[key]["filename"] not in unit["sources"])
            unit["original_pieces"] = [copy.deepcopy(p) for g in page["source_groups"] for p in old_units[g]["pieces"]]
            unit["pieces"] = []
            units[page["group"]] = unit
        old_path_ids = {p["destination"]: kid for kid, p in self.base["pages"].items()}
        for source_node, destinations in self.record["source_node_targets"].items():
            mapped = []
            for old in destinations:
                if old in old_path_ids:
                    mapped.extend(self.pages[i]["destination"] for i in self.old_to_pages[old_path_ids[old]])
                else:
                    mapped.append(old)
            self.record["source_node_targets"][source_node] = list(dict.fromkeys(mapped))
        for page in self.pages.values():
            for source_node in self._component_nodes(page):
                targets = self.record["source_node_targets"].setdefault(source_node, [])
                if page["destination"] not in targets:
                    targets.append(page["destination"])
        overlay_pages = {kid: {k: copy.deepcopy(v) for k, v in page.items() if k in {"id", "group", "title", "number", "destination", "markdown", "sha256", "components", "source_groups", "source_order", "learning_objective", "corrections", "motivations", "follow_ups"}} for kid, page in self.pages.items()}
        self.record["units"] = units
        self.record["knowledge_refinement"] = {"version": 1, "baseline_sha256": self.base["artifact_sha256"], "review_sha256": sha(packed(self.review)), "base_review_sha256": sha(packed(self.record["review"])), "owners_source_id": self.sid, "origin_inventory_sha256": self.base["origin_inventory_sha256"], "original_knowledge_groups": sorted(original_groups), "pages": overlay_pages, "group_mapping": group_mapping, "redirects": self.pathmap, "lineage": self.lineage}
        self.record["knowledge_refinement"]["origin_pages"] = {kid: {"teaching_content": p["teaching_content"], "teaching_sha256": p["teaching_sha256"], "source_unit": p["unit"]} for kid, p in self.base["pages"].items()}
        # Source coverage, frozen input inventory and source archive remain
        # byte-equivalent in meaning; presentation pieces never own source lines.
        self.contents[self.record_path] = packed(self.record)
        ledger_path = f"{self.output}/{LEDGER}"
        self.contents[ledger_path] = packed(self.ledger)
        self.deletes = sorted(p for p in self.pathmap if p != self.pathmap[p])
        for old in self.deletes:
            self.read(old)
            self.registry["files"].pop(old, None)
            self.registry["owners"].pop(old, None)
        for name, data in self.contents.items():
            path = local(self.vault, name)
            if name not in self.expected:
                self.expected[name] = sha(path.read_bytes()) if path.exists() else None
            if self.expected[name] is not None and name not in self.pathmap and name not in {self.record_path, ledger_path} and name not in self.inventory:
                raise ValueError(f"Destination conflicts with an unmanaged file: {name}")
            self.registry["files"][name] = sha(data)
            self.registry["owners"][name] = sorted(set(self.registry["owners"].get(name, [])) | {self.sid})
        self.contents[self.registry_path] = packed(self.registry)

    def result(self):
        writes = []
        for name, data in sorted(self.contents.items()):
            before = self.expected.get(name)
            if before == sha(data):
                continue
            entry = {"path": name, "before_sha256": before, "after_sha256": sha(data)}
            if name.endswith((".md", ".json", ".canvas")):
                entry["content"] = data.decode()
            else:
                entry["base64"] = base64.b64encode(data).decode()
            writes.append(entry)
        return seal({"version": 1, "kind": "knowledge-refinement-plan", "source_id": self.sid, "output": self.output, "baseline": self.base, "review": self.review, "baseline_sha256": self.base["artifact_sha256"], "review_sha256": sha(packed(self.review)), "expected": self.expected, "external_expected": self.external_expected, "writes": writes, "deletes": [{"path": p, "before_sha256": self.expected[p]} for p in self.deletes], "summary": {"old_pages": len(self.base["pages"]), "new_pages": len(self.pages), "writes": len(writes), "deletes": len(self.deletes), "actions": dict(__import__('collections').Counter(op['action'] for op in self.lineage)), "next_number": self.ledger["next_number"]}, "lineage": self.lineage, "new_id_assignments": self.new_ids})


def replay_knowledge_overlay(record: dict, origin_inventory_sha256: str) -> dict:
    """Return verified frozen presentation outputs for importer replay.

    The importer must replace its knowledge group rendering with these pages,
    project group_mapping through navigation, and redirect exact old paths.
    """
    overlay = copy.deepcopy(record.get("knowledge_refinement"))
    if not overlay:
        return {}
    if overlay.get("version") != 1 or overlay.get("origin_inventory_sha256") != origin_inventory_sha256:
        raise ValueError("Knowledge refinement overlay is bound to another source inventory")
    for page in overlay["pages"].values():
        if sha(page["markdown"]) != page["sha256"]:
            raise ValueError("Knowledge refinement replay content digest is stale")
    return overlay


def apply(vault: Path, plan: dict, backup: Path):
    verify(plan, "knowledge-refinement-plan")
    vault = vault.resolve()
    target = local(vault, plan["output"])
    if target == vault or not plan["output"]:
        raise ValueError("Refinement requires a bounded Mathmap output directory")
    for name in [*plan["expected"], *(entry["path"] for entry in plan["writes"]), *(entry["path"] for entry in plan["deletes"])]:
        if not local(vault, name).is_relative_to(target):
            raise ValueError("Refinement plan path escapes its Mathmap output")
    allowed_deletes = {p["destination"] for p in plan["baseline"]["pages"].values()}
    if any(e["path"] not in allowed_deletes or local(vault, e["path"]).parent != target / "知识点" for e in plan["deletes"]):
        raise ValueError("Only explicitly prepared old knowledge pages may be retired")
    # A plan is reviewable data, not arbitrary filesystem authority. Recompile
    # it from its bound baseline/review before accepting any file contents.
    if RefinementPlan(vault, plan["baseline"], plan["review"]).result() != plan:
        raise ValueError("Plan does not match its bound knowledge review")
    if backup.exists():
        raise ValueError("Backup directory already exists")
    for name, expected in plan["expected"].items():
        path = local(vault, name)
        actual = sha(path.read_bytes()) if path.is_file() else None
        if actual != expected:
            raise ValueError(f"File changed after planning: {name}")
    for name, expected in plan["external_expected"].items():
        if sha(Path(name).read_bytes()) != expected:
            raise ValueError(f"Source changed after planning: {name}")
    contents = {}
    for entry in plan["writes"]:
        data = entry["content"].encode() if "content" in entry else base64.b64decode(entry["base64"], validate=True)
        if sha(data) != entry["after_sha256"]:
            raise ValueError("Planned output digest is invalid")
        contents[entry["path"]] = data
    backup.mkdir(parents=True)
    changed = []
    staged = []
    try:
        for name in set(contents) | {x["path"] for x in plan["deletes"]}:
            path = local(vault, name)
            if path.exists():
                saved = local(backup, name)
                saved.parent.mkdir(parents=True, exist_ok=True)
                saved.write_bytes(path.read_bytes())
        (backup / "plan.json").write_bytes(packed(plan))
        for name, data in contents.items():
            path = local(vault, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(prefix=".knowledge-refine-", dir=path.parent)
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            staged.append((name, Path(temporary), path))
        # Recheck after staging: filesystem work above must not widen the race
        # window into an unchecked overwrite of an edited note or registry.
        for name, expected in plan["expected"].items():
            path = local(vault, name)
            if (sha(path.read_bytes()) if path.is_file() else None) != expected:
                raise ValueError(f"File changed while staging: {name}")
        for name, temporary, target in staged:
            os.replace(temporary, target)
            changed.append(name)
        for entry in plan["deletes"]:
            local(vault, entry["path"]).unlink()
            changed.append(entry["path"])
    except BaseException:
        for name in reversed(changed):
            saved, target = local(backup, name), local(vault, name)
            if saved.is_file():
                target.write_bytes(saved.read_bytes())
            elif target.exists():
                target.unlink()
        raise
    finally:
        for _, temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()
    return {"status": "applied", "backup": str(backup), **plan["summary"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("vault", type=Path)
    p.add_argument("source_id")
    p.add_argument("--output", default="Mathmap")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("plan")
    p.add_argument("vault", type=Path)
    p.add_argument("baseline", type=Path)
    p.add_argument("review", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("apply")
    p.add_argument("vault", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("--backup", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            result = prepare(args.vault, args.source_id, args.output)
            report = {"status": "prepared", "knowledge_pages": len(result["pages"]), "artifact_sha256": result["artifact_sha256"], "out": str(args.out)}
        elif args.command == "plan":
            result = RefinementPlan(args.vault, json.loads(args.baseline.read_text()), json.loads(args.review.read_text())).result()
            report = {"status": "planned", **result["summary"], "artifact_sha256": result["artifact_sha256"], "out": str(args.out)}
        else:
            report = apply(args.vault, json.loads(args.plan.read_text()), args.backup)
            print(json.dumps(report, ensure_ascii=False))
            return
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(packed(result))
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, str(exc) + "\n")


if __name__ == "__main__":
    main()
