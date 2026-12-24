#!/usr/bin/env python3
"""Preview, apply or audit a reviewed set of source-specific explanations."""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from explanation_projection import (CATALOG, REGISTRY, KNOWLEDGE_RELATIONS, LABELS, SHARED, digest, encoded, get_yaml_map,
    merge_fields, navigation, note_path, patch_lesson, relocate, segment_name, split_frontmatter,
    unique, update_frontmatter_keys, wiki, with_anchors)
from knowledge_number_ledger import LEDGER, reserve_number, validate_ledger
from link_to_mathmap import _atomic_write_bytes
from source_inventory import local_path
sys.path.insert(0, str(SHARED))
from subject_profiles import content_directory, vault_subject
from textbook_review import require_approved_package

SCHEMA = "source-explanation-review/v1"
LESSONS = {"知识串联", "组织层", "题型"}
ASSETS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg", ".pdf", ".mp3", ".mp4"}


def read_optional(path):
    return path.read_bytes() if path.is_file() else None


def checked_answer(root, path):
    p = note_path(root, path, {"习题"})
    if not path.startswith("习题/解析/"):
        raise ValueError("解析必须位于习题/解析: " + path)
    return p


class ExplanationPlan:
    def __init__(self, vault, review_path):
        self.vault = Path(vault).resolve(strict=True)
        self.output = content_directory(self.vault)
        self.root = local_path(self.vault, self.output)
        self.inputs = {}
        self.outputs = {}
        self.before = {}
        review_bytes = self.observe(Path(review_path).resolve())
        self.review_hash = digest(review_bytes)
        review = self.review = json.loads(review_bytes)
        if (review.get("schema_version") != SCHEMA or review.get("status") != "passed"
                or review.get("subject") != vault_subject(self.vault) or not review.get("entries")):
            raise ValueError("需要本学科已审的来源讲解范围")
        self.source = Path(review["source_root"]).resolve(strict=True)
        if self.source.is_relative_to(self.root) or self.root.is_relative_to(self.source):
            raise ValueError("来源目录必须与正式内容目录分开")
        self.sid = segment_name(review["source_id"])
        self.label = segment_name(review["source_label"])
        self.registry = self.load(REGISTRY, {"version": 1, "files": {}, "sources": {}, "owners": {}})
        self.catalog = self.load(CATALOG, {"version": 1, "entries": {}})
        if self.before[CATALOG] is not None and self.output + "/" + CATALOG not in self.registry["files"]:
            raise ValueError("讲解登记表缺少来源登记基线")
        if self.catalog.get("version") != 1:
            raise ValueError("未知讲解记录格式")
        self.old = copy.deepcopy(self.catalog["entries"])
        self.entries = self.catalog["entries"]
        self.incoming = []
        self.resources = {}
        source_record = self.root / ".mathmap-linker/sources" / (self.sid + ".json")
        self.published_paths = {}
        if source_record.is_file():
            record = json.loads(self.observe(source_record))
            self.published_paths = record.get("local_to_global_paths", {})
        self.new_knowledge(review.get("new_knowledge", []))
        for entry in review["entries"]:
            self.add_entry(entry)
        from integrate_sources import _has_cycle
        dependencies = [(edge["from"], edge["to"]) for record in self.entries.values()
                        for edge in record.get("knowledge_relations", []) if edge["kind"] == "prerequisite"]
        if _has_cycle(dependencies):
            raise ValueError("审核关系会形成先修环")
        self.project_consumers()
        self.sync_lesson_hashes()
        self.write(CATALOG, encoded(self.catalog))
        for rel, data in self.outputs.items():
            full = self.output + "/" + rel
            self.registry["files"][full] = digest(data)
        self.write(REGISTRY, encoded(self.registry))

    def observe(self, path):
        raw = read_optional(path)
        self.inputs[path] = raw
        if raw is None:
            raise ValueError("找不到文件: " + str(path))
        return raw

    def read(self, rel):
        path = local_path(self.root, rel)
        if rel not in self.before:
            self.before[rel] = read_optional(path)
        return self.outputs.get(rel, self.before[rel])

    def load(self, rel, default):
        raw = self.read(rel)
        if rel != REGISTRY:
            self.verify_registered(rel)
        return json.loads(raw) if raw is not None else default

    def verify_registered(self, rel):
        expected = self.registry["files"].get(self.output + "/" + rel)
        if expected and (self.before[rel] is None or digest(self.before[rel]) != expected):
            raise ValueError("已登记文件发生变化，请先核对: " + rel)

    def write(self, rel, data):
        self.read(rel)
        if rel != REGISTRY:
            self.verify_registered(rel)
        self.outputs[rel] = data

    def note(self, path):
        raw = self.read(path)
        if raw is None:
            raise ValueError("审核目标不存在: " + path)
        return raw.decode("utf-8")

    def new_knowledge(self, decisions):
        if not decisions:
            return
        ledger = self.load(LEDGER, {"version": 1, "next_number": 1, "assignments": {}})
        validate_ledger(ledger)
        for item in decisions:
            path, kid = item["target"], item["target_id"]
            note_path(self.root, path, {"知识点"})
            evidence = [r for e in self.review["entries"] for r in e["relations"]
                        if r["target"] == path and r["target_id"] == kid and r["kind"] == "explains"]
            if not evidence or not all(isinstance(item.get(k), str) and item[k].strip() for k in
                                       ("title", "learning_objective", "body", "reason")):
                raise ValueError("新增 K 需要独立目标、已审正文以及本次来源的讲解依据")
            if self.read(path) is not None:
                if get_yaml_map(self.note(path)).get("id") != kid or ledger["assignments"].get(kid, {}).get("status") != "active":
                    raise ValueError("新增 K 与存量身份冲突")
                continue
            if kid in ledger["assignments"] or not kid.startswith("K"):
                raise ValueError("新增 K 不能复用已发布或已停用编号")
            number = reserve_number(ledger, kid)
            fm = {"id": kid, "kind": "knowledge", "title": item["title"], "knowledge_number": number,
                  "learning_objective": item["learning_objective"]}
            self.write(path, update_frontmatter_keys(item["body"], fm).encode())
        validate_ledger(ledger)
        self.write(LEDGER, encoded(ledger))

    def resolve_link(self, owner, target):
        candidates = [owner.parent / target, self.source / target, self.vault / target]
        for candidate in candidates:
            for path in (candidate, Path(str(candidate) + ".md")):
                path = path.resolve()
                if not path.is_relative_to(self.source) and not path.is_relative_to(self.vault):
                    continue
                if not path.is_file():
                    continue
                if path.is_relative_to(self.source):
                    rel = path.relative_to(self.source).as_posix()
                    override = self.review.get("link_targets", {}).get(rel)
                    if not override and rel in self.published_paths:
                        verified_path = local_path(self.vault, self.published_paths[rel])
                        override = verified_path.relative_to(self.root).as_posix()
                    if override:
                        dst = local_path(self.root, override)
                        self.observe(dst)
                        path = dst
                    elif path.suffix.lower() in ASSETS:
                        blob = self.observe(path)
                        hashed = digest(blob)
                        dest = f"知识讲解/attachments/{hashed[:2]}/{hashed}{path.suffix.lower()}"
                        if self.read(dest) not in (None, blob):
                            raise ValueError("附件内容与登记冲突: " + dest)
                        self.write(dest, blob)
                        path = self.root / dest
                if path.is_relative_to(self.vault):
                    self.resources[path.relative_to(self.vault).as_posix()] = True
                    return path, path.relative_to(self.vault).as_posix()
        raise ValueError(f"讲解中的本地链接缺失或没有入库映射: {owner.name} → {target}")

    def add_entry(self, item):
        local = segment_name(item["local_id"])
        eid = "X" + digest(encoded([self.review["subject"], self.sid, local]))[:24]
        if eid in self.incoming:
            raise ValueError("来源局部身份重复: " + local)
        self.incoming.append(eid)
        src = local_path(self.source, item["file"])
        if src.suffix != ".md":
            raise ValueError("来源讲解必须是 Markdown")
        raw = self.observe(src)
        if digest(raw) != item["sha256"]:
            raise ValueError("来源讲解已变化，需要重新审核: " + item["file"])
        source_text = raw.decode("utf-8-sig")
        source_props = get_yaml_map(source_text)
        if source_props.get("local_id", local) != local:
            raise ValueError("来源局部 ID 不匹配: " + local)
        _, body = split_frontmatter(source_text)
        title, chapter = (segment_name(item[k]) for k in ("title", "chapter"))
        focus = item["focus"]
        if not isinstance(focus, str) or not focus.strip() or any(c in focus for c in ("|", "[", "]", "\n")):
            raise ValueError("讲解侧重必须是有效的单行链接标签")
        path = f"知识讲解/{self.label}/{chapter}/{title}.md"
        prior = self.old.get(eid)
        if prior and prior["path"] != path:
            raise ValueError("已发布讲解改名或移动需显式迁移: " + prior["path"])
        if not prior and (self.read(path) is not None or any(x["path"] == path for x in self.entries.values())):
            raise ValueError("讲解路径已占用，请审核消歧: " + path)
        rels = copy.deepcopy(item["relations"])
        for anchor in item.get("retain_anchors", []):
            matches = [r for r in (prior or {}).get("relations", []) if r.get("anchor") == anchor]
            if (not matches or any(body.count(r["quote"]) != 1 or digest(r["quote"]) != r["evidence_sha256"]
                                   for r in matches) or any(r.get("anchor") == anchor for r in rels)):
                raise ValueError("只能继承原文证据未变化的已审段落: " + anchor)
            rels.extend(copy.deepcopy(matches))
        if not rels and not item.get("pending"):
            raise ValueError("讲解需有经审核的关系或待审原因")
        meta = {"id": eid, "kind": "explanation", "title": title, "source_id": self.sid,
                "source": self.label, "source_local_id": local, "章节": chapter, "讲解侧重": focus}
        if source_props.get("知识属性") == "总结":
            meta.update(知识属性="总结", 来源类型=source_props.get("来源类型", "同步教辅"))
        for rel in rels:
            note_path(self.root, rel["target"], {"知识点"})
            props = get_yaml_map(self.note(rel["target"]))
            if (props.get("kind") != "knowledge" or not rel.get("target_id")
                    or props.get("id") != rel["target_id"] or rel["kind"] not in LABELS or not rel.get("reason")):
                raise ValueError("关系缺少审核依据或目标 K 身份不符: " + rel["target"])
            meta.setdefault(LABELS[rel["kind"]], []).append(wiki(self.output, rel["target"]))
        projected = with_anchors(body, rels)
        self.resources = {}
        projected = relocate(projected, src, self.root / path, self.resolve_link)
        rendered = update_frontmatter_keys(projected, meta).encode()
        if prior and (self.read(path) is None or not self.registry["files"].get(self.output + "/" + path)):
            raise ValueError("既有讲解缺少登记: " + path)
        if prior:
            # Keep user metadata and Curator's backlink fields on every replay.
            current = self.note(path)
            _, old_body = split_frontmatter(current)
            _, new_body = split_frontmatter(rendered.decode())
            if digest(old_body) != prior["body_sha256"]:
                raise ValueError("来源讲解正文有手工编辑，请核对: " + path)
            preserved = current[:len(current)-len(old_body)] + new_body
            rendered = update_frontmatter_keys(preserved, meta, remove_keys=set(LABELS.values())-meta.keys()).encode()
        self.write(path, rendered)
        archive = ".mathmap-linker/explanation-originals/" + digest(raw) + ".md"
        self.write(archive, raw)
        lessons = item.get("lessons", (prior or {}).get("lessons", []))
        for lesson in lessons:
            note_path(self.root, lesson["path"], LESSONS)
            if digest(lesson["occurrence"]) != lesson["sha256"]:
                raise ValueError("课时原位置证据已变化")
        answers = item.get("answers", (prior or {}).get("answers", []))
        for answer in answers:
            checked_answer(self.root, answer["path"])
            ans = self.note(answer["path"])
            unique(split_frontmatter(ans)[1], answer["quote"], answer["path"])
            if (get_yaml_map(ans).get("kind") != "answer" or digest(answer["quote"]) != answer["sha256"]
                    or not answer.get("reason") or not any(r["target"] == answer["target"]
                    and r.get("anchor") == answer["anchor"] and answer["anchor"] for r in rels)):
                raise ValueError("解析证据、目标知识或段落锚点无效")
        edges = copy.deepcopy(item.get("knowledge_relations", (prior or {}).get("knowledge_relations", [])))
        for edge in edges:
            if edge["kind"] not in KNOWLEDGE_RELATIONS or not edge.get("reason") or edge["from"] == edge["to"]:
                raise ValueError("知识关系缺少有效类型、不同端点或理由")
            if edge["kind"] == "prerequisite" and edge.get("scope") != "all-explanations":
                raise ValueError("公共先修需要审核其适用于知识本身")
            for key in ("from", "to"):
                note_path(self.root, edge[key], {"知识点"})
                props = get_yaml_map(self.note(edge[key]))
                if props.get("kind") != "knowledge" or props.get("id") != edge[key + "_id"]:
                    raise ValueError("审核知识关系端点不符: " + edge[key])
            edge["start"] = unique(body, edge["quote"], edge["reason"])
            edge["end"] = edge["start"] + len(edge["quote"])
            edge["evidence_sha256"] = digest(edge["quote"])
        self.entries[eid] = {"id": eid, "source_id": self.sid, "source_label": self.label, "local_id": local,
            "file": item["file"], "sha256": digest(raw), "chapter": chapter, "path": path,
            "focus": focus, "title": title, "archive": archive, "relations": rels, "lessons": lessons,
            "answers": answers, "knowledge_relations": edges, "pending": item.get("pending"), "rendered_sha256": digest(rendered),
            "body_sha256": digest(split_frontmatter(rendered.decode())[1]), "resources": sorted(self.resources),
            "source_ranges": item.get("source_ranges", [[1, len(source_text.splitlines())]])}

    def project_consumers(self):
        old_fields, old_lessons = navigation(self.old, self.output)
        fields, lessons = navigation(self.entries, self.output)
        # Validate/replay only the requested entries and consumers whose projections changed.
        touched = set()
        for eid in self.incoming:
            for rec in (self.old.get(eid), self.entries[eid]):
                if rec:
                    touched.update(r[k] for r in rec.get("knowledge_relations", []) for k in ("from", "to"))
                    touched.update(r["target"] for r in rec["relations"])
                    touched.update(r["path"] for r in rec["lessons"] + rec["answers"])
        for path in sorted(touched):
            text = self.note(path)
            baselines = self.catalog.setdefault("consumer_baselines", {})
            if path not in baselines:
                raw = text.encode()
                sha = digest(raw)
                archive = ".mathmap-linker/explanation-originals/" + sha + ".md"
                self.write(archive, raw)
                baselines[path] = {"archive": archive, "sha256": sha}
            if path in old_lessons or path in lessons:
                text = patch_lesson(text, old_lessons.get(path, {}), path, undo=True)
                text = patch_lesson(text, lessons.get(path, {}), path)
            # Retain an identical pre-existing manual/legacy link after its source withdraws.
            original = self.catalog.setdefault("prior_links", {}).setdefault(path, {})
            props = get_yaml_map(text)
            for key, links in fields.get(path, {}).items():
                existing = props.get(key, [])
                if isinstance(existing, list):
                    shared = set(existing) & (links - old_fields.get(path, {}).get(key, set()))
                    if shared:
                        original[key] = sorted(set(original.get(key, [])) | shared)
            next_fields = {k: set(v) for k, v in fields.get(path, {}).items()}
            for key, links in original.items():
                next_fields.setdefault(key, set()).update(links)
            text = merge_fields(text, old_fields.get(path, {}), next_fields)
            self.write(path, text.encode())

    def sync_lesson_hashes(self):
        # The Canvas/Curator handoff checks these owner manifests, not just the registry.
        touched = {self.output + "/" + p: digest(value) for p, value in self.outputs.items()
                   if p.startswith("知识串联/") and self.before[p] != value}
        owners = {sid for path in touched for sid in self.registry.get("owners", {}).get(path, [])}
        for sid in owners:
            rel = f".mathmap-linker/sources/{segment_name(sid)}.json"
            record = self.load(rel, {})
            changed = False
            for lesson in record.get("active_lessons", []):
                path = lesson["path"]
                if path in touched:
                    if lesson["sha256"] != digest(self.before[path[len(self.output)+1:]]):
                        raise ValueError("课时交接登记已变化: " + path)
                    lesson["sha256"] = touched[path]
                    changed = True
            if changed:
                self.write(rel, encoded(record))

    def report(self):
        changes = [{"path": rel, "before": digest(self.before[rel]) if self.before[rel] is not None else None,
                    "after": digest(data)} for rel, data in sorted(self.outputs.items()) if self.before[rel] != data]
        mappings = [self.entries[k] for k in self.incoming]
        return {"schema_version": "source-explanation-plan/v1", "status": "passed", "applied": False,
                "source_id": self.sid, "review_sha256": self.review_hash, "changes": changes, "mappings": mappings,
                "pending": [m["pending"] for m in mappings if m.get("pending")]}

    def apply(self):
        require_approved_package(self.source, vault=self.vault, destination=self.root)
        report = self.report()
        changed = [c["path"] for c in report["changes"]]
        if changed:
            if REGISTRY in changed:
                changed.remove(REGISTRY)
            if self.before[REGISTRY] != self.outputs[REGISTRY]:
                changed.append(REGISTRY)
        for path, raw in self.inputs.items():
            if read_optional(path) != raw:
                raise ValueError("规划后来源或依赖变化: " + str(path))
        for rel, raw in self.before.items():
            if read_optional(local_path(self.root, rel)) != raw:
                raise ValueError("规划后目标变化: " + rel)
        written = []
        if changed:
            backup = self.root / ".mathmap-linker/backups" / ("explanations-" + uuid.uuid4().hex)
            _atomic_write_bytes(backup / "plan.json", encoded(report))
            for rel in changed:
                if self.before[rel] is not None:
                    _atomic_write_bytes(backup / rel, self.before[rel])
            try:
                for rel in changed:
                    dst = local_path(self.root, rel)
                    if read_optional(dst) != self.before[rel]:
                        raise ValueError("写入期间目标变化: " + rel)
                    _atomic_write_bytes(dst, self.outputs[rel])
                    written.append(rel)
            except BaseException:
                for rel in reversed(written):
                    dst = local_path(self.root, rel)
                    if self.before[rel] is None:
                        dst.unlink()
                    else:
                        _atomic_write_bytes(dst, self.before[rel])
                raise
            report["backup"] = str(backup)
        return {**report, "applied": True}


def audit(vault):
    vault = Path(vault).resolve()
    output = content_directory(vault)
    root = local_path(vault, output)
    raw = read_optional(root / CATALOG)
    errors = []
    entries = {}
    if raw is not None:
        entries = json.loads(raw)["entries"]
        registry = json.loads((root / REGISTRY).read_bytes())
        if registry["files"].get(f"{output}/{CATALOG}") != digest(raw):
            errors.append("讲解登记表已变化")
        fields, lessons = navigation(entries, output)
        for entry in entries.values():
            path = local_path(root, entry["path"])
            data = read_optional(path)
            if data is None:
                errors.append("缺少讲解: " + entry["path"])
                continue
            txt = data.decode()
            props = get_yaml_map(txt)
            body = split_frontmatter(txt)[1]
            if (props.get("id") != entry["id"] or props.get("source_id") != entry["source_id"]
                    or digest(body) != entry["body_sha256"]):
                errors.append("讲解身份或原文变化: " + entry["path"])
            original = read_optional(local_path(root, entry["archive"]))
            if original is None or digest(original) != entry["sha256"]:
                errors.append("来源快照缺失或损坏: " + entry["file"])
            for res in entry["resources"]:
                if not local_path(vault, res).is_file():
                    errors.append("讲解资源缺失: " + res)
            for rel in entry["relations"]:
                dest = read_optional(note_path(root, rel["target"], {"知识点"}))
                if (dest is None or get_yaml_map(dest.decode()).get("id") != rel["target_id"] or
                        wiki(output, rel["target"]) not in props.get(LABELS[rel["kind"]], [])):
                    errors.append("关系端点与审核不符: " + rel["target"])
                if rel.get("anchor") and ("^" + rel["anchor"]) not in body.splitlines():
                    errors.append("讲解段落锚点缺失: " + rel["anchor"])
            for ans in entry["answers"]:
                answer = read_optional(checked_answer(root, ans["path"]))
                if answer is None or split_frontmatter(answer.decode())[1].count(ans["quote"]) != 1:
                    errors.append("解析的引用证据已变化: " + ans["path"])
        for path, updates in fields.items():
            data = read_optional(local_path(root, path))
            props = get_yaml_map(data.decode()) if data is not None else {}
            for key, links in updates.items():
                if not links.issubset(props.get(key, [])):
                    errors.append(f"缺少 {key} 链接: {path}")
        for path, patches in lessons.items():
            data = read_optional(local_path(root, path))
            body = split_frontmatter(data.decode())[1] if data is not None else ""
            if any(body.count(link) != 1 for link in patches.values()):
                errors.append("课时未指向审核的来源讲解: " + path)
    return {"status": "failed" if errors else "passed", "errors": errors, "explanations": len(entries)}


@contextmanager
def apply_lock(root):
    lock = root / ".mathmap-linker/source-explanations.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise RuntimeError("已有讲解导入正在写入；若上次中断，核对备份后再恢复") from exc
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply", "audit"):
        cmd = sub.add_parser(name)
        cmd.add_argument("vault", type=Path)
        if name != "audit":
            cmd.add_argument("review", type=Path)
        if name == "apply":
            cmd.add_argument("--approved-digest", required=True)
            cmd.add_argument("--expected-plan", type=Path)
        cmd.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            report = audit(args.vault)
        elif args.command == "plan":
            report = ExplanationPlan(args.vault, args.review).report()
        else:
            with apply_lock(local_path(args.vault, content_directory(args.vault))):
                plan = ExplanationPlan(args.vault, args.review)
                if args.approved_digest != plan.review_hash:
                    raise ValueError("当前审核文件与批准摘要不匹配")
                if args.expected_plan:
                    expected = json.loads(args.expected_plan.read_bytes())
                    current = plan.report()
                    if any(current[k] != expected.get(k) for k in ("review_sha256", "changes", "mappings")):
                        raise ValueError("审批后计划发生变化，请重新预览")
                report = plan.apply()
    except (ValueError, KeyError, OSError, TypeError, RuntimeError) as exc:
        report = {"status": "failed", "errors": [str(exc)]}
    if args.out:
        _atomic_write_bytes(args.out, encoded(report))
    print(json.dumps(report, ensure_ascii=False))
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
