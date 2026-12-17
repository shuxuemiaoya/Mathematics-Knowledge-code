#!/usr/bin/env python3
"""Reviewed native-book import into Mathmap's eight atom/organization folders.

The review owns semantic classification and text boundaries. This compiler checks
coverage, rewrites resources, projects source order, and protects published files.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from integrate_sources import MD_RE, WIKI_RE, HTML_RE, REFERENCE_RE, _markdown_destination, _prose_parts, _has_cycle
from link_to_mathmap import _atomic_write_bytes, _safe_component, _run_id
from mathmap_registry import atomic_write_json, sha256_bytes, sha256_text
from source_inventory import inventory_digest, local_path
from problem_taxonomy import ProblemTaxonomy
from knowledge_number_ledger import LEDGER, validate_ledger, reserve_number
from types import SimpleNamespace
from atom_contract import (VERSION as ATOM_CONTRACT, LEGACY, ATOM_KINDS, NAMED_KINDS,
    EXERCISE_LEDGER, DEFAULT_SUBJECT, CLASSIFICATION_FIELDS, validate_content_title,
    empty_exercise_ledger, validate_exercise_ledger, reserve_exercise_id)


CONTENT_FOLDERS = ("习题", "题型", "知识点", "知识串联", "问题袋", "问题归类", "概念或公式", "公式总结")
VIEWS = {"knowledge": "知识串联", "question": "题型", "question_type": "按题型分类", "problem": "教材问题顺序", "concept_formula": "公式总结"}
POOLS = {"question": "习题", "answer": "习题/解析", "knowledge": "知识点", "problem": "问题袋", "concept_formula": "概念或公式"}
PREFIXES = {"question": "Q", "answer": "A", "knowledge": "K", "problem": "P", "guide": "G", "concept_formula": "C"}
KNOWLEDGE_KINDS = {"knowledge", "concept_formula"}


def body(text: str) -> str:
    return re.sub(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", "", text, count=1, flags=re.S).strip()


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def component(value: str) -> str:
    value = _safe_component(value)
    while len(value.encode()) > 140:
        value = value[:-1]
    return value or "未命名"


def frontmatter(properties: dict) -> str:
    return "---\n" + "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in properties.items()) + "\n---\n\n"


def link(owner: str, target: str, label: str, embed=False) -> str:
    relative = os.path.relpath(target, str(Path(owner).parent)).replace(os.sep, "/")
    label = label.replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
    return f"{'!' if embed else ''}[{label}]({quote(relative, safe='/.-_#')})"


class BookImport:
    def __init__(self, vault: Path, source: Path, review: dict, output="Mathmap"):
        self.vault, self.source = vault.resolve(), source.resolve()
        self.target = local_path(self.vault, output)
        if self.target == self.vault or self.target.is_relative_to(self.source):
            raise ValueError("输出必须是独立的 Vault 子目录")
        self.output = self.target.relative_to(self.vault).as_posix()
        self.review = review
        self.sid = review["source_id"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", self.sid):
            raise ValueError("source_id 必须是稳定的小写 ASCII 标识")
        self.system = component(review["system_name"])
        self.label = review["source_label"]
        self.inputs = {}
        for p in sorted(self.source.rglob("*")):
            if p.is_file() and not any(x.startswith(".") for x in p.relative_to(self.source).parts):
                relative = p.relative_to(self.source).as_posix()
                self.inputs[relative] = local_path(self.source, relative).read_bytes()
        self.inventory = {p: sha256_bytes(data) for p, data in self.inputs.items()}
        if review.get("status") != "passed" or review.get("inventory_sha256") != inventory_digest(self.inventory):
            raise ValueError("审核未通过或来源快照已变化，须重新检查受影响的决定")
        self.graph = json.loads(self.inputs["book-graph.json"].decode("utf-8-sig"))
        self.nodes = {n["key"]: n for n in self.graph["nodes"]}
        if len(self.nodes) != len(self.graph["nodes"]):
            raise ValueError("重复的来源节点 key")
        self.file_nodes = {n["filename"]: n for n in self.nodes.values()}
        self.text = {p: body(data.decode("utf-8-sig")) for p, data in self.inputs.items() if p.endswith(".md")}
        self.units, self.source_groups = {}, defaultdict(list)
        self.markers, self.aliases = {}, {}
        self.outputs, self.assets, self.errors, self.warnings = {}, {}, [], []
        self.short_inputs = defaultdict(list)
        for filename in self.inputs:
            self.short_inputs[Path(filename).name].append(filename)
        self.source_mapping, self.views, self.view_members = {}, {}, {}
        self.sections = defaultdict(lambda: defaultdict(set))
        self.coverage = {}
        self.corrections = defaultdict(list)
        for correction in review.get("corrections", []):
            filename = correction["file"]
            start, end = correction["start"], correction["end"]
            if (filename not in self.text or not 0 <= start < end <= len(self.text[filename])
                    or sha256_text(self.text[filename][start:end]) != correction.get("sha256")
                    or not correction.get("reason") or not correction.get("evidence")
                    or not isinstance(correction.get("replacement"), str)):
                raise ValueError(f"呈现修订缺少原文绑定或核实依据: {filename}")
            self.corrections[filename].append(correction)
        for filename, corrections in self.corrections.items():
            corrections.sort(key=lambda c: c["start"])
            if any(a["end"] > b["start"] for a, b in zip(corrections, corrections[1:])):
                raise ValueError(f"呈现修订区间重叠: {filename}")
        self.state_path = f"{self.output}/.mathmap-linker/import-registry.json"
        state_file = self.vault / self.state_path
        self.state_original = state_file.read_bytes() if state_file.is_file() else None
        self.state = json.loads(self.state_original) if self.state_original else {"version": 1, "files": {}, "sources": {}, "owners": {}}
        self.state.setdefault("owners", {})
        previous = self.state["sources"].get(self.sid)
        if previous and previous.get("inventory_sha256") != inventory_digest(self.inventory):
            raise ValueError("已发布来源的快照变化，需要单独审核迁移，不能以新导入覆盖")
        self.expected, self.conflicts, self.retirements = {}, [], {}
        self.run_id = _run_id()
        self.replayed_refinement = False
        self.previous_source = previous
        prior_record = self.target / f".mathmap-linker/sources/{self.sid}.json"
        self.prior_record = json.loads(prior_record.read_bytes()) if prior_record.is_file() else {}
        self.atom_contract = review.get("atom_contract", self.prior_record.get("atom_contract", LEGACY) if previous else ATOM_CONTRACT)
        if self.atom_contract not in {ATOM_CONTRACT, LEGACY}:
            raise ValueError("未知的原子层契约版本")
        if previous and self.atom_contract != self.prior_record.get("atom_contract", LEGACY):
            raise ValueError("已发布来源升级原子命名和编号，需要单独的哈希绑定迁移；普通重导不得变更身份或路径")
        self.neutral_atoms = self.atom_contract == ATOM_CONTRACT
        if self.prior_record.get("knowledge_refinement"):
            self._replay_refinement()
            return
        self._compile_units()
        self._assign_paths()
        self._review_exercise_classifications()
        self.taxonomy = ProblemTaxonomy(self, component, frontmatter, link)
        self._project_organizations()
        self._build_relations()
        self._render()
        self._apply_presentation_overrides()
        self._audit()

    def _replay_refinement(self):
        """Replay the exact approved snapshot, never render an old partition."""
        from refine_knowledge import replay_knowledge_overlay
        overlay = replay_knowledge_overlay(self.prior_record, inventory_digest(self.inventory))
        if json_bytes(self.prior_record.get("review")) != json_bytes(self.review):
            raise ValueError("知识点已专项修订；原导入审核变化需要专项迁移，不能普通重导")
        if overlay.get("base_review_sha256") and overlay["base_review_sha256"] != sha256_bytes(json_bytes(self.review)):
            raise ValueError("知识点修订的原始审核绑定已过期")
        self.units = self.prior_record["units"]
        self.coverage = self.prior_record["coverage"]
        self.assets = self.prior_record["assets"]
        current = {u["id"]: u for u in self.units.values() if u["kind"] == "knowledge"}
        if set(current) != set(overlay["pages"]):
            raise ValueError("知识点修订快照与当前身份不一致")
        ledger = json.loads((self.target / LEDGER).read_bytes())
        validate_ledger(ledger)
        for kid, page in overlay["pages"].items():
            unit = current[kid]
            if (unit["destination"] != page["destination"] or unit.get("knowledge_number") != page["number"]
                    or ledger["assignments"].get(kid) != {"number": page["number"], "status": "active"}
                    or sha256_bytes((self.vault / page["destination"]).read_bytes()) != page["sha256"]):
                raise ValueError(f"知识点修订页或编号已变化: {kid}")
        for path, owners in self.state["owners"].items():
            if self.sid not in owners:
                continue
            data = local_path(self.vault, path).read_bytes()
            digest = sha256_bytes(data)
            if self.state["files"].get(path) != digest:
                raise ValueError(f"知识点修订后页面存在手工修改: {path}")
            self.outputs[path], self.expected[path] = data, digest
        from audit_book_import import audit
        audit_result = audit(self.vault, self.sid, self.output, self.source)
        if not audit_result["passed"]:
            raise ValueError("知识点修订快照或来源证据不再通过审计: " + json.dumps(audit_result["errors"], ensure_ascii=False))
        classification = self.prior_record.get("problem_classification", {})
        members = defaultdict(list)
        for group, memberships in classification.get("by_problem", {}).items():
            for membership in memberships:
                members[membership["node"]].append(group)
        self.taxonomy = SimpleNamespace(nodes=classification.get("nodes", {}), by_problem=classification.get("by_problem", {}), members=members, root_path=classification.get("root"), status=classification.get("status", "not-in-source"))
        self.replayed_refinement = True

    def _apply_presentation_overrides(self):
        for path, review in self.review.get("presentation_overrides", {}).items():
            if path not in self.outputs or not path.endswith(".md") or not review.get("reason"):
                raise ValueError("排版合并必须指向本次生成的笔记并记录原因")
            content = self.outputs[path]
            if sha256_bytes(content) != review.get("generated_sha256"):
                raise ValueError(f"排版合并的生成基线已变化: {path}")
            text = content.decode()
            for replacement in review["replacements"]:
                old = replacement["old"]
                if not old or text.count(old) != 1:
                    raise ValueError(f"排版合并匹配不唯一: {path}")
                text = text.replace(old, replacement["new"], 1)
            self.outputs[path] = text.encode()

    def _add_piece(self, filename, part, derived=False):
        text = self.text[filename]
        start, end = part["start"], part["end"]
        if not (0 <= start < end <= len(text)):
            raise ValueError(f"无效的审核区间: {filename} {start}:{end}")
        group, kind = part["group"], part["kind"]
        if kind not in {*POOLS, "guide"}:
            raise ValueError(f"未知原子/说明类型: {kind}")
        if self.neutral_atoms:
            validate_content_title(kind, part["title"])
        unit = self.units.setdefault(group, {"group": group, "kind": kind, "title": part["title"],
            "pieces": [], "owners": [], "question": part.get("question"), "sources": []})
        if unit["kind"] != kind or unit.get("question") != part.get("question"):
            raise ValueError(f"同一身份对应多个类型或题目: {group}")
        if part.get("learning_objective"):
            if unit.get("learning_objective", part["learning_objective"]) != part["learning_objective"]:
                raise ValueError(f"同一知识身份的学习目标不一致: {group}")
            unit["learning_objective"] = part["learning_objective"]
        node = self.file_nodes[filename]
        owner = part.get("owner", node.get("parent_key"))
        if owner not in self.nodes or self.nodes[owner].get("layer") != "organizer":
            raise ValueError(f"未知组织归属: {filename} {owner}")
        if owner not in unit["owners"]:
            unit["owners"].append(owner)
        contribution = {"file": filename, "node_key": node["key"], "start": start, "end": end,
                        "sha256": sha256_text(text[start:end]), "derived": derived}
        for correction in self.corrections[filename]:
            if start < correction["end"] and correction["start"] < end and not (start <= correction["start"] and correction["end"] <= end):
                raise ValueError(f"呈现修订跨越原子审核边界: {filename}")
        unit["pieces"].append(contribution)
        if filename not in unit["sources"]:
            unit["sources"].append(filename)
        if group not in self.source_groups[node["key"]]:
            self.source_groups[node["key"]].append(group)

    def _compile_units(self):
        if _has_cycle([(n["key"], c) for n in self.nodes.values() for c in n.get("children", [])]):
            raise ValueError("来源组织结构成环")
        atoms = [n for n in self.nodes.values() if n.get("layer") == "atom"]
        if set(self.review["nodes"]) != {n["filename"] for n in atoms}:
            raise ValueError("审核清单必须恰好覆盖全部来源原子")
        for node in atoms:
            filename = node["filename"]
            decision = self.review["nodes"][filename]
            if decision.get("sha256") != self.inventory[filename] or not decision.get("reason"):
                raise ValueError(f"原子审核缺少哈希绑定或理由: {filename}")
            if "alias_to" in decision:
                self.aliases[node["key"]] = decision["alias_to"]
                self.coverage[filename] = {"disposition": "derived-alias", "target": decision["alias_to"]}
                continue
            if "marker" in decision:
                if self.text[filename] not in {"", "思考", "探究", "练习"}:
                    raise ValueError(f"不能把实质正文当作空标题跳过: {filename}")
                self.markers[node["key"]] = decision["marker"]
                self.coverage[filename] = {"disposition": "source-heading", "body_sha256": sha256_text(self.text[filename])}
                continue
            parts = decision["pieces"]
            position = 0
            for part in parts:
                if part["start"] != position:
                    raise ValueError(f"审核区间有遗漏或重叠: {filename} at {position}")
                self._add_piece(filename, part)
                position = part["end"]
            if position != len(self.text[filename]):
                raise ValueError(f"审核未覆盖全部正文: {filename}")
            self.coverage[filename] = {"disposition": "partitioned", "parts": parts,
                                       "body_sha256": sha256_text(self.text[filename])}
        for item in self.review.get("derived_knowledge", []):
            self._add_piece(item["file"], item, derived=True)
        for key, group in self.aliases.items():
            if group not in self.units:
                raise ValueError(f"定义摘录缺少正文目标: {key} → {group}")
            filename = self.nodes[key]["filename"]
            unit = self.units[group]
            joined = "\n".join(self.text[p["file"]][p["start"]:p["end"]] for p in unit["pieces"])
            def normalize(t):
                # Adding a wiki link to a defined term does not create a new
                # source wording or justify appending an incomplete excerpt.
                def label(match):
                    target, separator, alias = match[2].partition("|")
                    return alias if separator else target
                return re.sub(r"\s+", "", WIKI_RE.sub(label, t))
            if normalize(self.text[filename]) not in normalize(joined):
                self._add_piece(filename, {"start": 0, "end": len(self.text[filename]), "group": group,
                    "kind": unit["kind"], "title": unit["title"], "question": unit.get("question")}, derived=True)
            if filename not in unit["sources"]:
                unit["sources"].append(filename)
            self.source_groups[key] = [group]
        for unit in self.units.values():
            if unit["kind"] == "answer" and (unit["question"] not in self.units or self.units[unit["question"]]["kind"] != "question"):
                raise ValueError(f"解析缺少真实题目: {unit['group']}")

    def _assign_paths(self):
        ledger_path = f"{self.output}/{LEDGER}"
        ledger_file = self.vault / ledger_path
        ledger_raw = ledger_file.read_bytes() if ledger_file.is_file() else None
        if ((ledger_raw is not None and self.state["files"].get(ledger_path) != sha256_bytes(ledger_raw))
                or (ledger_raw is None and ledger_path in self.state["files"])):
            raise ValueError("知识点编号台账未知、丢失或经过手工修改，拒绝分配编号")
        ledger = json.loads(ledger_raw) if ledger_raw is not None else {"version": 1, "next_number": 1, "assignments": {}}
        validate_ledger(ledger)
        knowledge = [u for u in self.units.values() if u["kind"] == "knowledge"]
        # Already-published legacy sources require an explicit naming migration.
        numbered = self.previous_source is None or all("K" + sha256_text(u["group"])[:14] in ledger["assignments"] for u in knowledge)
        if numbered:
            def order(unit):
                return min((self.file_nodes[p["file"]].get("source_range", [10**12])[0], p["start"], p["file"], unit["group"]) for p in unit["pieces"])
            for unit in sorted(knowledge, key=order):
                unit["knowledge_number"] = reserve_number(ledger, "K" + sha256_text(unit["group"])[:14])
            if knowledge:
                self.outputs[ledger_path] = json_bytes(ledger)
        for group, unit in self.units.items():
            digest = sha256_text(group)
            kind = unit["kind"]
            identifier = PREFIXES[kind] + (str(int(digest[:16], 16)) if kind == "question" else digest[:14])
            unit["id"] = identifier
            if kind == "question":
                filename = identifier + ".md"
            elif kind == "answer":
                filename = self.units[unit["question"]]["id"] + "A" + digest[:10] + ".md" if "id" in self.units[unit["question"]] else ""
            elif kind == "knowledge" and "knowledge_number" in unit:
                filename = component(unit["title"]) + f"--{unit['knowledge_number']:06d}.md"
            else:
                filename = component(unit["title"]) + "--" + identifier + ".md"
            folder = POOLS.get(kind, f"知识串联/{self.system}/教材说明")
            unit["destination"] = f"{self.output}/{folder}/{filename}"
        if self.neutral_atoms:
            exercise_path = f"{self.output}/{EXERCISE_LEDGER}"
            exercise_file = self.vault / exercise_path
            raw = exercise_file.read_bytes() if exercise_file.is_file() else None
            if ((raw is not None and self.state["files"].get(exercise_path) != sha256_bytes(raw))
                    or (raw is None and exercise_path in self.state["files"])):
                raise ValueError("题目/解析编号台账未知、丢失或经过手工修改")
            exercise_ledger = json.loads(raw) if raw is not None else empty_exercise_ledger()
            validate_exercise_ledger(exercise_ledger)
            subject = self.review.get("subject_code", DEFAULT_SUBJECT)
            for unit in sorted(self.units.values(), key=lambda u: min(
                    (self.file_nodes[p["file"]].get("source_range", [0])[0], p["start"], u["group"]) for p in u["pieces"])):
                if unit["kind"] in {"question", "answer"}:
                    existing_identity = unit["kind"] + ":" + unit["group"] in exercise_ledger["assignments"]
                    unit["id"] = reserve_exercise_id(exercise_ledger, unit["kind"], unit["group"], subject)
                    unit["subject_code"] = subject
                    unit["destination"] = f"{self.output}/{POOLS[unit['kind']]}/{unit['id']}.md"
                    if not existing_identity and (self.vault / unit["destination"]).exists():
                        raise ValueError("新编号路径已有未登记的题目或解析，须先审核接管编号，不能直接占用")
                elif unit["kind"] in NAMED_KINDS:
                    unit["destination"] = f"{self.output}/{POOLS[unit['kind']]}/{component(unit['title'])}.md"
            if any(u["kind"] in {"question", "answer"} for u in self.units.values()):
                self.outputs[exercise_path] = json_bytes(exercise_ledger)
        # Answer identity is independent of traversal order and source numbering.
        for group, unit in self.units.items():
            if unit["kind"] == "answer" and not self.neutral_atoms:
                qid = self.units[unit["question"]]["id"]
                unit["destination"] = f"{self.output}/习题/解析/{qid}A{sha256_text(group)[:10]}.md"
        if len({u["destination"].casefold() for u in self.units.values()}) != len(self.units):
            raise ValueError("输出文件名冲突")
        for key, groups in self.source_groups.items():
            self.source_mapping[key] = [self.units[g]["destination"] for g in groups]

    def _review_exercise_classifications(self):
        self.exercise_organizers = {"question": set(), "question_type": set()}
        self.exercise_memberships = {"question": {}, "question_type": {}}
        if not self.neutral_atoms:
            return
        questions = {g for g, u in self.units.items() if u["kind"] == "question"}
        axes = self.review.get("exercise_organization", {})
        if not questions and not axes:
            return
        for name, view, field in (("chapter", "question", CLASSIFICATION_FIELDS[0]),
                                  ("question_type", "question_type", CLASSIFICATION_FIELDS[1])):
            axis = axes.get(name)
            if not isinstance(axis, dict) or axis.get("status") not in {"passed", "not-in-source"} or not axis.get("reason"):
                raise ValueError(f"习题必须分别审核章节分类和题型分类，缺失维度记录 not-in-source: {name}")
            organizers = axis.get("organizers", [])
            memberships = axis.get("memberships", {})
            if axis["status"] == "not-in-source":
                if organizers or memberships:
                    raise ValueError("来源缺失的分类维度不能补造组织或归属")
                memberships = {g: [] for g in questions}
            elif (not axis.get("evidence") or set(memberships) != questions or len(organizers) != len(set(organizers))):
                raise ValueError("分类审核须有来源依据，且逐题显式记录归属或空列表")
            if any(k not in self.nodes or self.nodes[k].get("layer") != "organizer" for k in organizers):
                raise ValueError("习题分类引用未知组织")
            self.exercise_organizers[view] = set(organizers)
            # Ancestors are navigation containers, not inferred memberships.
            # Keep a reviewed leaf reachable from its original source root.
            for key in organizers:
                parent, visited = self.nodes[key].get("parent_key"), {key}
                while parent:
                    if parent in visited or parent not in self.nodes or self.nodes[parent].get("layer") != "organizer":
                        raise ValueError("习题分类的来源组织上级无效或成环")
                    visited.add(parent)
                    self.exercise_organizers[view].add(parent)
                    parent = self.nodes[parent].get("parent_key")
            for group, keys in memberships.items():
                if not isinstance(keys, list) or len(keys) != len(set(keys)) or not set(keys).issubset(organizers):
                    raise ValueError("习题分类归属必须是已审核组织的无重复列表")
                self.exercise_memberships[view][group] = keys
                self.units[group][field] = [f"{self.sid}:{k}:{view}" for k in keys]

    def _org_path(self, key, kind):
        node = self.nodes[key]
        relative = Path(node["filename"]).parts
        relative = relative[1:] if relative[0] == "组织层" else relative
        root = next(n for n in self.nodes.values() if n.get("layer") == "organizer" and not n.get("parent_key"))
        book_folder = Path(root["filename"]).parent.name
        if relative and relative[0] == book_folder:
            relative = relative[1:]
        if key == root["key"]:
            relative = (self.system + ".md",)
        if self.neutral_atoms and kind in {"question", "question_type"}:
            dimension = "按章节分类" if kind == "question" else "按题型分类"
            base = f"{self.output}/题型/{dimension}/{self.system}"
        else:
            base = f"{self.output}/知识串联/{self.system}/教材问题顺序" if kind == "problem" else f"{self.output}/{VIEWS[kind]}/{self.system}"
        return base + "/" + "/".join(relative)

    def _project_organizations(self):
        summary = self.review.get("formula_organization", {})
        self.formula_summary_keys = set()
        self.formula_summary_spans = summary.get("summary_spans", {})
        if not isinstance(self.formula_summary_spans, dict):
            raise ValueError("总结原文投影必须按组织记录")
        if summary.get("status", "not-in-source") == "passed":
            if summary.get("origin") != "source" or not summary.get("organizers"):
                raise ValueError("公式总结必须审核来源实际提供的总结组织")
            evidence_files, evidence_spans = set(), set()
            for item in summary.get("source_evidence", []):
                filename = item.get("file")
                if (filename not in self.text or not isinstance(item.get("start"), int)
                        or not isinstance(item.get("end"), int)
                        or not 0 <= item["start"] < item["end"] <= len(self.text[filename])
                        or sha256_text(self.text[filename][item["start"]:item["end"]]) != item.get("sha256")):
                    raise ValueError("公式总结缺少有效的原文范围证据")
                evidence_files.add(filename)
                evidence_spans.add((filename, item["start"], item["end"], item["sha256"]))
            if set(self.formula_summary_spans) - set(summary["organizers"]):
                raise ValueError("总结原文投影引用未审核的组织")
            for key in summary["organizers"]:
                spans = self.formula_summary_spans.get(key)
                if spans is not None and (not isinstance(spans, list) or not spans or any(
                        not isinstance(s, dict) or not all(isinstance(s.get(k), t) for k, t in
                            (("file", str), ("start", int), ("end", int), ("sha256", str))) or
                        (s["file"], s["start"], s["end"], s["sha256"]) not in evidence_spans for s in spans)):
                    raise ValueError("总结原文投影须逐段绑定已审核的范围证据")
                if (key not in self.nodes or self.nodes[key].get("layer") != "organizer"
                        or (spans is None and self.nodes[key]["filename"] not in evidence_files)):
                    raise ValueError("公式总结节点必须各自绑定总结原文证据")
                self.formula_summary_keys.add(key)
        elif summary.get("status", "not-in-source") != "not-in-source":
            raise ValueError("公式总结来源审核未完成")
        # Index reviewed membership once; preserve the previous stable source
        # ordering for fallback entrances without rescanning every unit per view.
        members = defaultdict(dict)
        ordered = sorted(self.units.values(), key=lambda u: min(
            self.file_nodes[p["file"]].get("source_range", [0])[0] for p in u["pieces"]))
        for unit in ordered:
            group = unit["group"]
            view = "knowledge" if unit["kind"] == "guide" else unit["kind"]
            item = (unit["destination"], unit["title"])
            if self.neutral_atoms:
                for axis, memberships in self.exercise_memberships.items():
                    for owner in memberships.get(group, []):
                        members[(owner, axis)][group] = item
            if not self.neutral_atoms or view not in self.exercise_memberships:
                for owner in unit["owners"]:
                    members[(owner, view)][group] = item
        visiting = set()
        def visit(key, kind):
            if kind == "question_type" and not self.neutral_atoms:
                return []
            if self.neutral_atoms and kind in self.exercise_organizers and key not in self.exercise_organizers[kind]:
                return []
            if kind == "concept_formula" and key not in self.formula_summary_keys:
                return []
            pair = (key, kind)
            if pair in self.view_members:
                return self.view_members[pair]
            if pair in visiting:
                raise ValueError("组织结构循环")
            visiting.add(pair)
            node = self.nodes[key]
            children = []
            for child_key in node.get("children", []):
                if child_key not in self.nodes:
                    raise ValueError(f"组织引用未知子项: {key} → {child_key}")
                child = self.nodes[child_key]
                if child.get("layer") == "organizer":
                    if visit(child_key, kind):
                        children.append((self._org_path(child_key, kind), child["title"]))
                else:
                    for group in self.source_groups[child_key]:
                        unit = self.units[group]
                        if group in members.get(pair, {}):
                            children.append((unit["destination"], unit["title"]))
            # Explicitly reviewed ownership repairs override a malformed upstream parent.
            children.extend(members.get(pair, {}).values())
            visiting.remove(pair)
            # Deduplicate navigational entrances while retaining source order.
            children = list(dict.fromkeys(children))
            ordering = self.review.get("organization_orders", {}).get(key, {}).get(kind)
            if ordering is not None:
                groups = ordering.get("groups", [])
                if (not ordering.get("reason") or not ordering.get("evidence")
                        or len(groups) != len(set(groups)) or any(g not in self.units for g in groups)):
                    raise ValueError(f"组织顺序修订缺少完整身份或依据: {key}:{kind}")
                desired = [(self.units[g]["destination"], self.units[g]["title"]) for g in groups]
                if set(desired) != set(children):
                    raise ValueError(f"组织顺序修订不能添加或移除入口: {key}:{kind}")
                children = desired
            self.view_members[pair] = children
            if children:
                self.views[pair] = self._org_path(key, kind)
            return children
        for node in self.nodes.values():
            if node.get("layer") == "organizer":
                for kind in VIEWS:
                    visit(node["key"], kind)
        for key, marker in self.markers.items():
            owner = self.nodes[key]["parent_key"]
            view = marker if marker in VIEWS else "knowledge"
            if self.neutral_atoms and view == "question" and not any(v == view for k, v in self.views):
                view = "question_type"
            while (owner, view) not in self.views and owner:
                owner = self.nodes[owner].get("parent_key")
            if not owner:
                raise ValueError(f"标题标记没有可用的组织归属: {key}")
            self.source_mapping[key] = [self.views[(owner, view)]]

    def _put_relation(self, left, right, forward, reverse):
        if left == right:
            return
        self.sections[left][forward].add(right)
        self.sections[right][reverse].add(left)

    def _build_relations(self):
        direct = defaultdict(lambda: defaultdict(set))
        for group, unit in self.units.items():
            for owner in unit["owners"]:
                direct[owner][unit["kind"]].add(group)
            if unit["kind"] == "answer":
                self._put_relation(unit["question"], group, "解析", "对应题目")
        def nearest(owner, kind):
            while owner:
                if direct[owner][kind]:
                    return direct[owner][kind]
                owner = self.nodes[owner].get("parent_key")
            return set()
        for group, unit in self.units.items():
            if unit["kind"] in {"question", "problem"}:
                for owner in unit["owners"]:
                    for knowledge in nearest(owner, "knowledge"):
                        self._put_relation(group, knowledge, "本节相关知识（范围关联）",
                                           "本节例题与练习" if unit["kind"] == "question" else "情境引入与思考")
        dependency = []
        for edge in self.review.get("relations", []):
            left, right = edge["from"], edge["to"]
            if left not in self.units or right not in self.units or not edge.get("evidence"):
                raise ValueError(f"审核关系缺少端点或证据: {edge}")
            if edge["type"] == "prerequisite":
                if any(self.units[g]["kind"] not in KNOWLEDGE_KINDS for g in (left, right)):
                    raise ValueError("先修关系只允许真实知识或概念公式原子")
                dependency.append((left, right))
                self._put_relation(left, right, "后续知识", "先修知识")
            elif edge["type"] == "motivates":
                self._put_relation(left, right, "引出的知识", "情境引入与思考")
            elif edge["type"] == "continuation":
                self._put_relation(left, right, "后续说明", "前文依据")
            elif edge["type"] == "references":
                self._put_relation(left, right, "相关原子", "引用本原子")
            else:
                raise ValueError(f"未知审核关系: {edge['type']}")
        if _has_cycle(dependency):
            raise ValueError("先修知识形成循环")

    def _resolve(self, raw: str, owner: str):
        decoded = unquote(raw.strip().strip("<>"))
        if not decoded or decoded.startswith("#") or urlsplit(decoded).scheme:
            return None
        filename, _, anchor = decoded.partition("#")
        resolution = self.review.get("link_resolutions", {}).get(owner, {}).get(filename)
        if resolution is not None:
            target = resolution.get("target")
            if (target not in self.inputs or not target.endswith(".md")
                    or sha256_bytes(self.inputs[target]) != resolution.get("sha256")
                    or not resolution.get("reason") or not resolution.get("evidence")):
                raise ValueError(f"链接消歧缺少目标哈希或审核依据: {owner} → {raw}")
            return target, anchor
        candidates = [self.source / Path(owner).parent / filename, self.source / filename, self.vault / filename,
                      self.source / "资源" / filename]
        relative = None
        for path in candidates:
            if path.resolve().is_relative_to(self.source):
                value = path.resolve().relative_to(self.source).as_posix()
                if value in self.inputs:
                    relative = value
                    break
        if relative is None:
            matches = self.short_inputs.get(Path(filename).name, [])
            if len(matches) == 1:
                relative = matches[0]
        # Obsidian note links commonly omit the .md extension. Resolve the
        # explicit relative path first, then allow only a unique basename.
        if relative is None and not Path(filename).suffix:
            note = filename + ".md"
            for path in (self.source / Path(owner).parent / note, self.source / note):
                if path.resolve().is_relative_to(self.source):
                    value = path.resolve().relative_to(self.source).as_posix()
                    if value in self.inputs:
                        relative = value
                        break
            if relative is None:
                matches = self.short_inputs.get(Path(note).name, [])
                if len(matches) == 1:
                    relative = matches[0]
        if relative is None:
            raise ValueError(f"无法解析来源链接: {owner} → {raw}")
        return relative, anchor

    def _rewrite(self, text: str, source_file: str, unit: dict, parse=True):
        owner = unit["destination"]
        def mapped(raw):
            resolved = self._resolve(raw, source_file)
            if resolved is None:
                return None
            relative, anchor = resolved
            if relative.endswith(".md"):
                node = self.file_nodes.get(relative)
                paths = self.source_mapping.get(node["key"], []) if node else []
                if len(paths) != 1:
                    raise ValueError(f"来源链接目标在拆分后有歧义: {relative}")
                destination = paths[0]
            else:
                data = self.inputs[relative]
                digest = self.inventory[relative]
                pool = POOLS.get(unit["kind"], "知识点")
                destination = f"{self.output}/{pool}/attachments/{digest[:2]}/{digest}{Path(relative).suffix.lower()}"
                self.outputs[destination] = data
                record = self.assets.setdefault(destination, {"sha256": digest, "source_files": [], "used_by": []})
                if relative not in record["source_files"]:
                    record["source_files"].append(relative)
                if unit["id"] not in record["used_by"]:
                    record["used_by"].append(unit["id"])
            path = os.path.relpath(destination, str(Path(owner).parent)).replace(os.sep, "/")
            return quote(path, safe="/.-_") + ("#" + quote(anchor) if anchor else "")
        def md(match):
            raw, title = _markdown_destination(match[2])
            path = mapped(raw)
            return match[1] + path + title + match[3] if path else match[0]
        def wiki(match):
            raw, sep, alias = match[2].partition("|")
            path = mapped(raw)
            if not path:
                return match[0]
            label = alias if sep else Path(raw).stem
            return f"{'!' if match[1] else ''}[{label}]({path})"
        def ref(match):
            path = mapped(match[2])
            return match[1] + path + match[3] if path else match[0]
        def html(match):
            path = mapped(match[2])
            return match[1] + path + match[3] if path else match[0]
        # Rewrite wiki links last: their emitted Markdown already points at
        # the destination and must not be resolved again as a source path.
        return "".join(part if protected else WIKI_RE.sub(wiki, HTML_RE.sub(html, REFERENCE_RE.sub(ref, MD_RE.sub(md, part))))
                       for protected, part in (_prose_parts(text) if parse else [(False, text)]))

    def _render_pieces(self, unit):
        # A formula may start in one source file and end in its continuation.
        # Parse protection once across the joined body, but resolve each link
        # relative to the file that actually supplied it.
        fragments = []
        pieces = sorted(unit["pieces"], key=lambda p: (self.file_nodes[p["file"]].get("source_range", [0])[0], p["start"]))
        for piece in pieces:
            raw = self.text[piece["file"]][piece["start"]:piece["end"]]
            for correction in reversed(self.corrections[piece["file"]]):
                if piece["start"] <= correction["start"] < correction["end"] <= piece["end"]:
                    a, b = correction["start"] - piece["start"], correction["end"] - piece["start"]
                    raw = raw[:a] + correction["replacement"] + raw[b:]
            if piece["derived"]:
                heading = "题目补充材料（来源原文）" if unit["kind"] == "question" else "定义摘录（来源原文）"
                raw = f"\n## {heading}\n\n" + raw
            fragments.append((raw + "\n\n", piece["file"]))
        joined = "".join(t for t, f in fragments)
        index, offset, result = 0, 0, []
        for protected, part in _prose_parts(joined):
            remaining = part
            while remaining:
                raw, filename = fragments[index]
                size = min(len(remaining), len(raw) - offset)
                chunk = remaining[:size]
                result.append(chunk if protected else self._rewrite(chunk, filename, unit, parse=False))
                remaining = remaining[size:]
                offset += size
                if offset == len(raw):
                    index, offset = index + 1, 0
        return "".join(result)

    def _view_label(self, kind):
        if self.neutral_atoms and kind == "question":
            return "按章节分类"
        return VIEWS[kind]

    def _render_exercise(self, group, unit):
        owner = unit["destination"]
        props = {"id": unit["id"], "kind": unit["kind"], "subject_code": unit["subject_code"]}
        if unit["kind"] == "question":
            answers = sorted(self.sections[group].get("解析", []), key=lambda g: min(
                (self.file_nodes[p["file"]].get("source_range", [0])[0], p["start"], g) for p in self.units[g]["pieces"]))
            knowledge = sorted({g for values in self.sections[group].values() for g in values
                                if self.units[g]["kind"] == "knowledge"}, key=lambda g: self.units[g]["id"])
            scope = self.sections[group].get("本节相关知识（范围关联）", set())
            reviewed = {g for heading, values in self.sections[group].items()
                        if heading != "本节相关知识（范围关联）" for g in values}
            scope_only = scope - reviewed
            props.update({field: unit[field] for field in CLASSIFICATION_FIELDS})
            props.update(answer_ids=[self.units[g]["id"] for g in answers],
                         knowledge_points=[self.units[g]["id"] for g in knowledge],
                         knowledge_point_scopes=[self.units[g]["id"] for g in knowledge if g in scope_only],
                         solution_status="provided" if answers else "not-in-source")
            text = frontmatter(props) + self._render_pieces(unit).rstrip() + "\n\n"
            if answers:
                text += "\n\n".join(link(owner, self.units[g]["destination"], "", embed=True) for g in answers) + "\n\n"
            text += "## 相关知识点\n\n"
            text += ("\n".join("- " + link(owner, self.units[g]["destination"], self.units[g]["title"] + ("（范围关联）" if g in scope_only else ""))
                               for g in knowledge) if knowledge else "暂无已审核的相关知识点。") + "\n\n"
        else:
            question = self.units[unit["question"]]
            props["question_id"] = question["id"]
            text = frontmatter(props) + self._render_pieces(unit).rstrip() + "\n\n"
            text += "对应题目：" + link(owner, question["destination"], question["id"]) + "\n\n"
        return (text + f"> 来源：{self.label}\n").encode()

    def _render(self):
        for group, unit in self.units.items():
            owner = unit["destination"]
            properties = {"id": unit["id"], "kind": unit["kind"], "title": unit["title"],
                "source_id": self.sid, "source": self.label, "source_files": unit["sources"],
                "source_node_keys": list(dict.fromkeys(self.file_nodes[f]["key"] for f in unit["sources"]))}
            if self.neutral_atoms and unit["kind"] in ATOM_KINDS:
                properties = {"id": unit["id"], "kind": unit["kind"], "title": unit["title"]}
            if self.neutral_atoms and unit["kind"] in {"question", "answer"}:
                self.outputs[owner] = self._render_exercise(group, unit)
                continue
            if unit["kind"] == "concept_formula":
                # A shared concept owns its identity, not one textbook's source.
                # Each source's complete wording is a labeled body contribution.
                properties = {"id": unit["id"], "kind": unit["kind"], "title": unit["title"]}
                text = frontmatter(properties) + f"# {unit['title']}\n\n## {self.label}\n\n"
                text += self._render_pieces(unit)
                self.outputs[owner] = text.encode()
                continue
            if unit["kind"] == "knowledge" and "knowledge_number" in unit:
                properties["knowledge_number"] = unit["knowledge_number"]
            if unit.get("learning_objective"):
                properties["learning_objective"] = unit["learning_objective"]
            if unit["kind"] == "answer":
                properties["question_id"] = self.units[unit["question"]]["id"]
            if unit["kind"] == "question":
                properties["solution_status"] = "provided" if self.sections[group].get("解析") else "not-in-source"
            if self.neutral_atoms and unit["kind"] == "problem":
                introduced = self.sections[group].get("引出的知识", set())
                properties["引出知识点"] = [f"[[{self.units[g]['destination']}]]" for g in
                    sorted(introduced, key=lambda g: (self.units[g]["title"], g))
                    if self.units[g]["kind"] == "knowledge"]
            elif unit["kind"] == "problem" and self.taxonomy.by_problem.get(group):
                properties["thought_categories"] = [m["node"] for m in self.taxonomy.by_problem.get(group, [])]
            revised = [c for p in unit["pieces"] for c in self.corrections[p["file"]]
                       if p["start"] <= c["start"] < c["end"] <= p["end"]]
            if revised:
                properties["verified_corrections"] = len(revised)
            text = frontmatter(properties) + f"# {unit['title']}\n\n"
            motivations = (set() if self.neutral_atoms and unit["kind"] == "problem"
                           else self.sections[group].get("情境引入与思考", set()))
            if motivations:
                ordered = sorted(motivations, key=lambda g: (
                    min((self.file_nodes[p["file"]].get("source_range", [0])[0], p["start"])
                        for p in self.units[g]["pieces"]), g))
                text += "## 情境引入与思考\n\n" + "\n\n".join(
                    link(owner, self.units[g]["destination"], "", embed=True) for g in ordered) + "\n\n"
            if unit["kind"] == "answer":
                question = self.units[unit["question"]]
                text += "对应题目：" + link(owner, question["destination"], question["title"]) + "\n\n"
            if motivations:
                text += "## " + ("知识讲解" if unit["kind"] in KNOWLEDGE_KINDS else "正文") + "\n\n"
            if self.neutral_atoms and unit["kind"] in ATOM_KINDS:
                text += f"{'###' if motivations else '##'} {self.label}\n\n"
            text += self._render_pieces(unit)
            if revised:
                text += "\n## 原文校核记录\n\n" + "\n".join("- " + c["reason"] for c in revised) + "\n\n"
            if self.neutral_atoms and unit["kind"] == "problem":
                # Relations remain in the reviewed catalog/organization layer;
                # only explicit motivation links appear in the note properties.
                self.outputs[owner] = text.encode()
                continue
            if unit["kind"] == "question" and not self.sections[group].get("解析"):
                text += "## 解析\n\n本来源未提供本题解析。\n\n"
            for heading, targets in sorted(self.sections[group].items()):
                if heading in {"对应题目", "情境引入与思考"}:
                    continue
                text += f"## {heading}\n\n" + "\n".join("- " + link(owner, self.units[t]["destination"], self.units[t]["title"])
                    for t in sorted(targets, key=lambda x: (self.units[x]["title"], x))) + "\n\n"
            text += "## 所属组织\n\n"
            view = "question" if unit["kind"] == "answer" else "knowledge" if unit["kind"] == "guide" else unit["kind"]
            organizations = set()
            for parent in unit["owners"]:
                while parent and (parent, view) not in self.views:
                    parent = self.nodes[parent].get("parent_key")
                if parent:
                    organizations.add((self.views[(parent, view)], self.nodes[parent]["title"]))
            text += "\n".join("- " + link(owner, p, t) for p, t in sorted(organizations)) + "\n"
            text += self.taxonomy.backlinks(group, owner)
            if unit["kind"] == "knowledge":
                practice = set()
                for parent in unit["owners"]:
                    while parent and (parent, "question") not in self.views:
                        parent = self.nodes[parent].get("parent_key")
                    if parent:
                        practice.add((self.views[(parent, "question")], self.nodes[parent]["title"]))
                if practice:
                    text += "\n## 相关练习组织（范围关联）\n\n" + "\n".join("- " + link(owner, p, t) for p, t in sorted(practice)) + "\n"
            self.outputs[owner] = text.encode()
        for (key, kind), owner in self.views.items():
            node = self.nodes[key]
            properties = {"id": f"{self.sid}:{key}:{kind}", "node_type": "organizer", "view": kind,
                "system_id": self.sid, "source_id": self.sid, "source": self.label,
                "source_file": node["filename"], "source_organizer_key": key,
                "parent_source_key": node.get("parent_key"), "source_children": node.get("children", []),
                "view_label": self._view_label(kind), "source_order_preserved": True}
            if self.neutral_atoms and kind in {"question", "question_type"}:
                by_path = {u["destination"]: u["id"] for u in self.units.values() if u["kind"] == "question"}
                properties["classification_dimension"] = "chapter" if kind == "question" else "question_type"
                properties["member_atom_ids"] = [by_path[p] for p, title in self.view_members[(key, kind)] if p in by_path]
            if kind == "problem":
                properties["organizer_role"] = "source-problem-order"
            text = frontmatter(properties) + f"# {node['title']}\n\n"
            if kind == "concept_formula":
                properties["organizer_role"] = "source-formula-summary"
                text = frontmatter(properties) + f"# {node['title']}\n\n"
                spans = self.formula_summary_spans.get(key)
                for span in spans if spans is not None else [{"file": node["filename"], "start": 0, "end": len(self.text[node["filename"]])}]:
                    text += self._rewrite(self.text[span["file"]][span["start"]:span["end"]], span["file"],
                        {"destination": owner, "kind": "guide", "id": properties["id"]}) + "\n\n"
            for path, title in self.view_members[(key, kind)]:
                text += "- " + link(owner, path, title) + "\n"
            parent = node.get("parent_key")
            if (parent, kind) in self.views:
                text += "\n上级：" + link(owner, self.views[(parent, kind)], self.nodes[parent]["title"]) + "\n"
            counterparts = [(v, p) for (k, v), p in self.views.items() if k == key and v != kind]
            if counterparts:
                heading = "同一组织的其他视图" if self.neutral_atoms else "同一章节的其他视图"
                text += f"\n## {heading}\n\n" + "\n".join("- " + link(owner, p, self._view_label(v)) for v, p in counterparts) + "\n"
            self.outputs[owner] = text.encode()
        self.outputs.update(self.taxonomy.render())
        for item in self.graph.get("derived_indexes", []):
            owner = f"{self.output}/知识串联/{self.system}/定义索引/{component(item['title'])}.md"
            paths = list(dict.fromkeys(g for k in item["derived_keys"] for g in self.source_groups[k]))
            text = frontmatter({"node_type": "organizer", "source_id": self.sid, "source": self.label, "source_file": item["filename"]})
            text += "# " + item["title"] + "\n\n" + "\n".join("- " + link(owner, self.units[g]["destination"], self.units[g]["title"]) for g in paths) + "\n"
            self.outputs[owner] = text.encode()
            self.coverage[item["filename"]] = {"disposition": "derived-index", "destination": owner}
        for node in self.nodes.values():
            if node.get("layer") == "organizer":
                paths = [p for (key, kind), p in self.views.items() if key == node["key"]]
                if not paths:
                    raise ValueError(f"组织节点没有任何内容视图: {node['key']}")
                self.coverage[node["filename"]] = {"disposition": "organization-projection", "destinations": paths}
        if set(self.coverage) != set(self.text):
            raise ValueError(f"Markdown 未完整归类: {set(self.text)-set(self.coverage)}")
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
            for filename, data in sorted(self.inputs.items()):
                info = zipfile.ZipInfo(filename, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                handle.writestr(info, data)
        self.outputs[f"{self.output}/.mathmap-linker/source-archives/{self.sid}.zip"] = archive.getvalue()
        provenance = {"source_id": self.sid, "source": self.label, "input_inventory": self.inventory,
            "coverage": self.coverage, "units": self.units, "assets": self.assets,
            "source_node_targets": self.source_mapping, "review": self.review,
            "concept_presentation": "source-variants-in-body/v1",
            "formula_organization": self.review.get("formula_organization", {"status": "not-in-source"}),
            "problem_classification": {"status": self.taxonomy.status,
                "reason": (self.taxonomy.review or {}).get("reason"), "root": self.taxonomy.root_path,
                "nodes": {k: self.taxonomy.path(k) for k in self.taxonomy.nodes},
                "by_problem": dict(self.taxonomy.by_problem)},
            "upstream_relations": {k: self.graph.get(k, []) for k in ("relations", "concept_relations", "atom_concept_links")},
            "relationship_policy": "Reviewed evidence-backed dependencies; source-scope associations are explicitly labeled, not treated as prerequisites."}
        if self.neutral_atoms:
            provenance["atom_contract"] = ATOM_CONTRACT
            provenance["exercise_organization"] = self.review.get("exercise_organization", {})
        self.outputs[f"{self.output}/.mathmap-linker/sources/{self.sid}.json"] = json_bytes(provenance)
        overview = f"{self.output}/知识串联/{self.system}/来源与整理说明.md"
        counts = Counter(u["kind"] for u in self.units.values())
        missing = sum(u["kind"] == "question" and not self.sections[g].get("解析") for g, u in self.units.items())
        text = frontmatter({"node_type": "organizer", "source_id": self.sid, "source": self.label})
        text += "# 来源与整理说明\n\n"
        text += f"本次仅整理这一来源：{len(self.text)} 份 Markdown、{len(self.inputs)} 个原始文件，均有覆盖或归档记录。\n\n"
        text += f"- 习题：{counts['question']} 道；来源提供的解析：{counts['answer']} 份。\n"
        text += f"- 知识点：{counts['knowledge']} 份；情境与探究问题：{counts['problem']} 份。\n"
        if counts["concept_formula"]:
            text += f"- 概念或公式：{counts['concept_formula']} 份；各来源的表述在正文按来源分节记录。\n"
            if not self.formula_summary_keys:
                text += "- 公式总结：本来源未提供独立总结，导入 0 份。\n"
        text += f"- 教材导语、小结及实施说明：{counts['guide']} 份，存于本体系的教材说明。\n"
        text += f"- {missing} 道题在此来源中未附解析，已明确标记；未补造答案。\n\n"
        text += f"已合并 {len(self.aliases)} 份派生概念入口，{len(self.markers)} 个空标题保留为来源组织标记。"
        text += "混合题目与知识、跨文件解析按已审核区间拆分或接续，原文主覆盖无遗漏。\n\n"
        text += "先修与引入关系保留审核证据；仅有同章同节依据的链接注明“范围关联”，不等同于精确考点标注。\n\n"
        if self.taxonomy.root_path:
            origin = "来源实际提供的问题组织" if self.taxonomy.review["origin"] == "source" else "按用户另行明确要求建立的编辑归纳"
            text += f"问题归类为{origin}。教材原有问题顺序另存于知识串联。\n\n"
            text += link(overview, self.taxonomy.root_path, "从思想、方法与模型找问题") + "\n\n"
        elif self.taxonomy.status == "not-in-source":
            text += "问题归类：本来源未提供，导入 0 份。教材章节仅作为来源导航保留，没有自行生成思想、策略或模型分类。\n\n"
        if self.review.get("corrections"):
            text += "## 原文校核\n\n"
            text += f"已对照原教材核实 {len(self.review['corrections'])} 处呈现修订；修订保留原文哈希、页码和理由，并在受影响页面标明。其他正文保留来源表述，未宣称整册 OCR 已逐字校对。\n\n"
        text += "## 追溯\n\n"
        text += "- " + link(overview, f"{self.output}/.mathmap-linker/sources/{self.sid}.json", "完整来源、原文区间与关系证据") + "\n"
        text += "- " + link(overview, f"{self.output}/.mathmap-linker/source-archives/{self.sid}.zip", "原始来源档案（含原图与上游报告）") + "\n"
        self.outputs[overview] = text.encode()

    def _audit(self):
        embed_edges = []
        for path, content in self.outputs.items():
            if not path.endswith(".md"):
                continue
            text = "\n".join(t for protected, t in _prose_parts(content.decode()) if not protected)
            markdown = list(MD_RE.finditer(text))
            targets = [_markdown_destination(m[2])[0] for m in markdown]
            for match in markdown:
                raw = _markdown_destination(match[2])[0]
                if not match[1].startswith("![") or urlsplit(raw).scheme:
                    continue
                destination = (self.vault / Path(path).parent / unquote(raw).partition("#")[0]).resolve()
                if destination.suffix == ".md" and destination.is_relative_to(self.target):
                    embed_edges.append((path, destination.relative_to(self.vault).as_posix()))
            targets += [m[2].strip("<>") for m in REFERENCE_RE.finditer(text)]
            targets += [m[2] for m in HTML_RE.finditer(text)]
            for raw in targets:
                raw = unquote(raw).partition("#")[0]
                if not raw or urlsplit(raw).scheme:
                    continue
                absolute = (self.vault / Path(path).parent / raw).resolve()
                if not absolute.is_relative_to(self.target):
                    self.errors.append({"kind": "target_outside_import", "path": path, "target": raw})
                else:
                    target = absolute.relative_to(self.vault).as_posix()
                    if target in self.retirements or (target not in self.outputs and not absolute.is_file()):
                        self.errors.append({"kind": "broken_target", "path": path, "target": raw})
        if _has_cycle(embed_edges):
            self.errors.append({"kind": "note_embed_cycle"})
        for group, unit in self.units.items():
            value = "".join(self.text[p["file"]][p["start"]:p["end"]] for p in unit["pieces"]).strip()
            if not value or re.fullmatch(r"(?:#+\s*)?(?:思考|探究|练习|课堂练习|知识点)[\s：:]*", value):
                self.errors.append({"kind": "empty_or_heading_atom", "group": group})

    def finalize(self):
        if self.replayed_refinement:
            return self
        # Append a bounded source entry to the human-readable root index.
        index_path = f"{self.output}/索引.md"
        index = (self.vault / index_path).read_text() if (self.vault / index_path).is_file() else "# Mathmap\n"
        source_count = len(set(self.state["sources"]) | {self.sid})
        index = index.replace("当前状态：**目录结构已建立，尚未导入正式内容**。", f"当前状态：已导入 **{source_count} 个来源**。")
        index = re.sub(r"当前状态：已导入 \*\*\d+ 个来源\*\*。", f"当前状态：已导入 **{source_count} 个来源**。", index)
        index = index.replace("组织层后续按来源、版本和组织体系建立子目录，目前不预造空的教材或教师体系。", "组织层每本书合并为单个页面，通过下方教材入口浏览。")
        index = index.replace("图片入库后按内容哈希前两位分桶；目前只建立图片容器，不预建 256 个空桶。", "图片按内容哈希前两位分桶，只创建实际使用的桶。")
        index = index.replace("保存有趣问题和情境导入；保留问题专题与探究路线", "保存有趣问题和情境导入；按数学思想、方法策略和思维模型组织问题")
        begin, end = f"<!-- mathmap-source:{self.sid}:begin -->", f"<!-- mathmap-source:{self.sid}:end -->"
        roots = [n for n in self.nodes.values() if n.get("layer") == "organizer" and not n.get("parent_key")]
        entry = f"{begin}\n## {self.label}\n\n"
        for kind in VIEWS:
            for node in roots:
                if (node["key"], kind) in self.views:
                    entry += "- " + link(index_path, self.views[(node["key"], kind)], self._view_label(kind)) + "\n"
        if self.taxonomy.root_path:
            entry += "- " + link(index_path, self.taxonomy.root_path, "问题归类：数学思想、方法策略与思维模型") + "\n"
        elif self.taxonomy.status == "not-in-source":
            entry += "- 问题归类：本来源未提供（0 份）。\n"
        entry += "- " + link(index_path, f"{self.output}/知识串联/{self.system}/来源与整理说明.md", "本册来源与整理说明") + "\n"
        entry += f"\n{end}"
        if begin in index:
            index = re.sub(re.escape(begin) + r".*?" + re.escape(end), lambda m: entry, index, flags=re.S)
        else:
            index = index.rstrip() + "\n\n" + entry + "\n"
        self.outputs[index_path] = index.encode()
        layout_path = f"{self.output}/.mathmap-linker/layout.json"
        if (self.vault / layout_path).is_file():
            layout = json.loads((self.vault / layout_path).read_text())
            layout.update({"version": 2, "status": "active", "formal_sources_imported": source_count,
                           "content_folders": list(CONTENT_FOLDERS), "atom_containers": list(POOLS.values()),
                           "image_pools": [f"{pool}/attachments" for pool in POOLS.values()]})
            self.outputs[layout_path] = json_bytes(layout)
        allowed_append = {index_path, layout_path, f"{self.output}/{LEDGER}", f"{self.output}/{EXERCISE_LEDGER}"}
        withdrawal = self.review.get("withdraw_formula_projections", {})
        self.formula_withdrawals = set()
        candidates = {p: h for p, h in withdrawal.get("files", {}).items() if p in self.state["files"]}
        if candidates:
            if (withdrawal.get("authorization") != "explicit-user-request" or not withdrawal.get("request")
                    or sha256_bytes(self.state_original or b"") != withdrawal.get("registry_sha256")):
                raise ValueError("撤回公式总结需要明确请求和当前注册表哈希")
            prefix = self.target / "公式总结" / self.system
            for path, approved_hash in candidates.items():
                absolute = local_path(self.vault, path)
                if not absolute.is_relative_to(prefix) or path in self.outputs:
                    raise ValueError("公式总结撤回超出所选来源或仍有有效总结输出")
                current = sha256_bytes(absolute.read_bytes()) if absolute.is_file() else None
                self.expected[path] = current
                if (current != approved_hash or self.state["files"].get(path) != approved_hash
                        or set(self.state["owners"].get(path, [])) != {self.sid}):
                    self.conflicts.append({"destination": path, "reason": "公式总结已有手工改动或其他来源贡献"})
                    continue
                self.retirements[path] = None
                self.formula_withdrawals.add(path)
                self.state["files"].pop(path)
                self.state["owners"].pop(path)
        # Withdraw this source's previously generated editorial classification,
        # preserving all source atoms and actual source navigation.
        if self.taxonomy.status == "not-in-source" and self.sid in self.state["sources"]:
            record_path = self.target / f".mathmap-linker/sources/{self.sid}.json"
            prior = json.loads(record_path.read_text())
            old_organization = prior.get("review", {}).get("problem_organization", {})
            if old_organization.get("origin") == "editorial-inference":
                old_classification = prior.get("problem_classification", {})
                old_paths = set(old_classification.get("nodes", {}).values())
                if old_classification.get("root"):
                    old_paths.add(old_classification["root"])
                for old_path in sorted(old_paths):
                    absolute = local_path(self.vault, old_path)
                    if not absolute.is_relative_to(self.target / "问题归类"):
                        raise ValueError("待撤回分类路径超出问题归类范围")
                    digest = sha256_bytes(absolute.read_bytes()) if absolute.is_file() else None
                    self.expected[old_path] = digest
                    if digest != self.state["files"].get(old_path) or set(self.state["owners"].get(old_path, [])) != {self.sid}:
                        self.conflicts.append({"destination": old_path, "reason": "待撤回分类存在手工改动或其他来源贡献"})
                        continue
                    self.retirements[old_path] = None
                    self.state["files"].pop(old_path)
                    self.state["owners"].pop(old_path)
        # Retire only the old chapter-projection files from this exact source.
        # Their chapter navigation is recreated in 知识串联/教材问题顺序.
        for (key, kind), new_path in self.views.items():
            if kind != "problem":
                continue
            prefix = f"{self.output}/知识串联/{self.system}/教材问题顺序/"
            old_path = f"{self.output}/问题归类/{self.system}/" + new_path[len(prefix):]
            if old_path not in self.state["files"]:
                continue
            absolute = local_path(self.vault, old_path)
            digest = sha256_bytes(absolute.read_bytes()) if absolute.is_file() else None
            self.expected[old_path] = digest
            if digest != self.state["files"][old_path] or set(self.state["owners"].get(old_path, [])) != {self.sid}:
                self.conflicts.append({"destination": old_path, "reason": "旧问题章节导航经过手工修改或为多个来源共享，不能迁移"})
                continue
            self.retirements[old_path] = new_path
            self.state["files"].pop(old_path)
            self.state["owners"].pop(old_path)
        self.errors = []
        self._audit()
        for path, content in self.outputs.items():
            absolute = local_path(self.vault, path)
            current = absolute.read_bytes() if absolute.is_file() else None
            digest = sha256_bytes(current) if current is not None else None
            self.expected[path] = digest
            if current == content:
                continue
            if current is not None and path not in allowed_append and self.state["files"].get(path) != digest:
                merge = self.review.get("presentation_overrides", {}).get(path, {})
                if not (merge.get("current_sha256") == digest and merge.get("registered_sha256") == self.state["files"].get(path)
                        and set(self.state["owners"].get(path, [])) == {self.sid}):
                    self.conflicts.append({"destination": path, "reason": "既有内容未知或经过手工修改"})
            elif current is not None and path not in allowed_append and set(self.state["owners"].get(path, [])) - {self.sid}:
                self.conflicts.append({"destination": path, "reason": "跨来源共享原子需要先审核合并既有来源贡献，不能覆盖"})
        self.state["sources"][self.sid] = {"label": self.label, "inventory_sha256": inventory_digest(self.inventory)}
        for path, data in self.outputs.items():
            self.state["files"][path] = sha256_bytes(data)
            self.state["owners"][path] = sorted(set(self.state["owners"].get(path, [])) | {self.sid})
        return self

    def report(self):
        changed = [p for p, b in self.outputs.items() if self.expected.get(p) != sha256_bytes(b)]
        return {"source_id": self.sid, "source": self.label, "atom_contract": self.atom_contract, "mode": "dry-run", "applied": False, "replayed_knowledge_refinement": self.replayed_refinement,
            "summary": {"source_files": len(self.inputs), "source_markdown": len(self.text),
                "source_atoms": sum(n.get("layer") == "atom" for n in self.nodes.values()),
                "atoms": dict(Counter(u["kind"] for u in self.units.values())),
                "organization_views": dict(Counter(self._view_label(kind) for key, kind in self.views)),
                "thought_classification_pages": len(self.taxonomy.nodes) + bool(self.taxonomy.root_path),
                "classified_problems": len(self.taxonomy.by_problem),
                "thought_memberships": sum(map(len, self.taxonomy.members.values())),
                "embedded_motivation_sections": sum(bool(s.get("情境引入与思考")) for s in self.sections.values()),
                "motivation_note_embeds": sum(len(s.get("情境引入与思考", [])) for s in self.sections.values()),
                "problem_organization_status": self.taxonomy.status,
                "formula_summary_pages": sum(kind == "concept_formula" for key, kind in self.views),
                "withdrawn_formula_summary_pages": len(getattr(self, "formula_withdrawals", set())),
                "relocated_chapter_pages": sum(p is not None for p in self.retirements.values()),
                "withdrawn_editorial_pages": sum(q is None and local_path(self.vault, p).is_relative_to(self.target / "问题归类")
                                                  for p, q in self.retirements.items()),
                "assets": len(self.assets), "source_heading_markers": len(self.markers),
                "definition_aliases": len(self.aliases), "unaccounted_markdown": len(set(self.text)-set(self.coverage)),
                "verified_source_corrections": sum(map(len, self.corrections.values())),
                "create": sum(self.expected.get(p) is None for p in changed),
                "update": sum(self.expected.get(p) is not None for p in changed),
                "unchanged": len(self.outputs)-len(changed), "audit_errors": len(self.errors), "conflicts": len(self.conflicts)},
            "errors": self.errors, "warnings": self.warnings, "conflicts": self.conflicts,
            "changes": [{"destination": p, "sha256": sha256_bytes(self.outputs[p])} for p in changed],
            "relocations": [{"from": p, "to": q} for p,q in self.retirements.items() if q is not None],
            "withdrawals": [p for p,q in self.retirements.items() if q is None]}

    def apply(self):
        if not self.expected:
            raise RuntimeError("必须先 finalize 并审阅变更计划")
        if self.errors or self.conflicts:
            raise RuntimeError("存在审计错误或人工修改冲突，拒绝写入")
        current_files = {p.relative_to(self.source).as_posix() for p in self.source.rglob("*")
                         if p.is_file() and not any(x.startswith(".") for x in p.relative_to(self.source).parts)}
        if current_files != set(self.inventory):
            raise RuntimeError("规划后来源变化：新增或移除了文件")
        for filename, digest in self.inventory.items():
            if sha256_bytes(local_path(self.source, filename).read_bytes()) != digest:
                raise RuntimeError(f"规划后来源变化: {filename}")
        current_state = (self.vault / self.state_path).read_bytes() if (self.vault / self.state_path).is_file() else None
        if current_state != self.state_original:
            raise RuntimeError("规划后导入注册表变化，请重新规划")
        for path, digest in self.expected.items():
            absolute = local_path(self.vault, path)
            actual = sha256_bytes(absolute.read_bytes()) if absolute.is_file() else None
            if actual != digest:
                raise RuntimeError(f"规划后目标变化: {path}")
        if self.replayed_refinement:
            return {**self.report(), "mode": "apply", "applied": True}
        backup = self.target / ".mathmap-linker/backups" / self.run_id
        report = self.report()
        atomic_write_json(backup / "plan.json", report)
        for name in CONTENT_FOLDERS:
            (self.target / name).mkdir(parents=True, exist_ok=True)
        if self.neutral_atoms:
            for dimension in ("按章节分类", "按题型分类"):
                (self.target / "题型" / dimension).mkdir(parents=True, exist_ok=True)
        for path, data in self.outputs.items():
            if self.expected[path] == sha256_bytes(data):
                continue
            absolute = local_path(self.vault, path)
            if absolute.is_file():
                saved = backup / absolute.relative_to(self.target)
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(absolute, saved)
            _atomic_write_bytes(absolute, data)
        for old_path in self.retirements:
            absolute = local_path(self.vault, old_path)
            if sha256_bytes(absolute.read_bytes()) != self.expected[old_path]:
                raise RuntimeError(f"规划后旧章节导航变化: {old_path}")
            saved = backup / absolute.relative_to(self.target)
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(absolute, saved)
            absolute.unlink()
        parents = {p for old in self.retirements for p in local_path(self.vault,old).parents
                   if any(p.is_relative_to(self.target / folder) and p != self.target / folder
                          for folder in ("问题归类", "公式总结"))}
        for parent in sorted(parents, key=lambda p: len(p.parts), reverse=True):
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
        if current_state is not None:
            _atomic_write_bytes(backup / "import-registry.json", current_state)
        _atomic_write_bytes(self.vault / self.state_path, json_bytes(self.state))
        report.update({"mode": "apply", "applied": True, "backup": str(backup)})
        atomic_write_json(backup / "result.json", report)
        return report


def main():
    parser = argparse.ArgumentParser(description="按已审核的原文区间导入八目录 Mathmap")
    parser.add_argument("vault")
    parser.add_argument("source")
    parser.add_argument("review")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--plan-out")
    parser.add_argument("--change-set-out", help="成功 apply 后输出供 mathmap-wiki 使用的变更清单")
    args = parser.parse_args()
    if args.change_set_out and not args.apply:
        parser.error("--change-set-out 需要 --apply；只读计划使用 --plan-out")
    try:
        before_warehouse = None
        if args.change_set_out:
            import sys
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/mathmap-wiki/scripts"))
            from mathmap_wiki import warehouse, changeset
            target_warehouse = Path(args.vault) / args.output
            before_warehouse = warehouse(target_warehouse) if target_warehouse.is_dir() else {"inventory": {}}
        plan = BookImport(Path(args.vault), Path(args.source), json.loads(Path(args.review).read_text()), args.output).finalize()
        report = plan.apply() if args.apply else plan.report()
        if args.change_set_out and report.get("applied"):
            atomic_write_json(Path(args.change_set_out), changeset(warehouse(Path(args.vault) / args.output), before_warehouse))
        if args.plan_out:
            atomic_write_json(Path(args.plan_out), report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["errors"] or report["conflicts"]:
            parser.exit(1)
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        parser.exit(2, f"错误: {exc}\n")


if __name__ == "__main__":
    main()
