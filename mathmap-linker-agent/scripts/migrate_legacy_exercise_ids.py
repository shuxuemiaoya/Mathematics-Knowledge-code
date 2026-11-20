#!/usr/bin/env python3
"""Migrate one published legacy source's Q/A IDs without rewriting its notes.

The default action is a read-only, hash-bound plan. --apply recomputes the plan,
checks every touched input, backs it up, and rewrites all live vault references.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from atom_contract import EXERCISE_LEDGER, reserve_exercise_id, validate_exercise_ledger
from import_book_graph import json_bytes
from knowledge_contributions import render
from mathmap_registry import sha256_bytes, sha256_text


def replace_in(value, pattern, ids):
    if isinstance(value, str):
        return pattern.sub(lambda m: ids[m.group()], value)
    if isinstance(value, list):
        return [replace_in(item, pattern, ids) for item in value]
    if isinstance(value, dict):
        return {replace_in(key, pattern, ids): replace_in(item, pattern, ids)
                for key, item in value.items()}
    return value


def note_with_subject(raw, pattern, ids):
    text = pattern.sub(lambda m: ids[m.group()], raw.decode("utf-8"))
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise ValueError("习题缺少 YAML 属性块")
    front = match.group(1)
    if re.search(r"^subject_code:", front, re.M):
        if not re.search(r'^subject_code:\s*["\']?070["\']?\s*$', front, re.M):
            raise ValueError("现有习题的学科码不是 070")
    else:
        if not re.search(r'^kind:\s*["\']?(?:question|answer)["\']?\s*$', front, re.M):
            raise ValueError("习题类型不明确")
        front = re.sub(r'^(kind:\s*["\']?(?:question|answer)["\']?\s*)$',
                       r'\1\nsubject_code: "070"', front, count=1, flags=re.M)
        text = text[:match.start(1)] + front + text[match.end(1):]
    return text.encode("utf-8")


def build(vault: Path, source_id: str):
    root = vault / "Mathmap"
    hidden = root / ".mathmap-linker"
    registry_path = hidden / "import-registry.json"
    record_path = hidden / "sources" / f"{source_id}.json"
    ledger_path = root / EXERCISE_LEDGER
    contributions_path = hidden / "knowledge-contributions.json"
    canvas_registry_path = hidden / "source-canvas-registry.json"
    registry = json.loads(registry_path.read_bytes())
    record_raw = record_path.read_bytes()
    ledger_raw = ledger_path.read_bytes()
    record = json.loads(record_raw)
    ledger = json.loads(ledger_raw)
    validate_exercise_ledger(ledger)
    if record.get("atom_contract", "legacy/v1") != "legacy/v1" or record.get("exercise_identity_migration"):
        raise ValueError("来源不是待迁移的 legacy/v1，或已经迁移")
    if registry["files"].get(f"Mathmap/.mathmap-linker/sources/{source_id}.json") != sha256_bytes(record_raw):
        raise ValueError("来源记录与注册表哈希不一致")
    if registry["files"].get(f"Mathmap/{EXERCISE_LEDGER}") != sha256_bytes(ledger_raw):
        raise ValueError("编号台账与注册表哈希不一致")
    if source_id not in registry["sources"]:
        raise ValueError("来源未登记")

    archive = hidden / "source-archives" / f"{source_id}.zip"
    with zipfile.ZipFile(archive) as zf:
        nodes = {n["key"]: n for n in json.loads(zf.read("book-graph.json"))["nodes"]}
    units = [u for u in record["units"].values() if u["kind"] in ("question", "answer")]
    def order(unit):
        return min((nodes[p["node_key"]].get("source_range", [0])[0], p["start"], unit["group"])
                   for p in unit["pieces"])
    ids, paths, replacements = {}, {}, {}
    prior_hashes = {}
    for unit in sorted(units, key=lambda u: (order(u), u["id"])):
        old_id, old_path = unit["id"], unit["destination"]
        if not re.fullmatch(r"Q[0-9]{15,}|Q[0-9]{15,}A[0-9a-f]{10}", old_id if unit["kind"] == "question" else Path(old_path).stem):
            raise ValueError(f"旧题目编号格式不符: {old_path}")
        if Path(old_path).stem != old_id and unit["kind"] == "question":
            raise ValueError(f"题目 ID 与文件名不一致: {old_path}")
        if registry["owners"].get(old_path) != [source_id]:
            raise ValueError(f"习题不是此来源独占: {old_path}")
        raw = (vault / old_path).read_bytes()
        prior_hashes[old_id] = sha256_bytes(raw)
        new_id = reserve_exercise_id(ledger, unit["kind"], unit["group"], "070")
        new_path = f"Mathmap/习题/{'解析/' if unit['kind'] == 'answer' else ''}{new_id}.md"
        if (vault / new_path).exists() or new_path in registry["files"]:
            raise ValueError(f"新编号路径已被占用: {new_path}")
        ids[old_id] = new_id
        replacements[old_id] = new_id
        if unit["kind"] == "answer":
            replacements[Path(old_path).stem] = new_id
        paths[old_path] = new_path
    if len(ids) != len(units) or len(set(ids.values())) != len(ids):
        raise ValueError("旧身份或新编号重复")
    validate_exercise_ledger(ledger)
    pattern = re.compile("|".join(re.escape(x) for x in sorted(replacements, key=len, reverse=True)))

    writes, before, deletions = {}, {}, set(paths)
    def write(relative, data):
        path = vault / relative
        if relative not in before:
            before[relative] = sha256_bytes(path.read_bytes()) if path.is_file() else None
        if before[relative] is not None and path.read_bytes() == data:
            return
        writes[relative] = data

    # Preserve every currently published byte outside the exact ID and metadata edits.
    for p in root.rglob("*"):
        if not p.is_file() or ".mathmap-linker/backups" in p.as_posix():
            continue
        relative = p.relative_to(vault).as_posix()
        if relative in (f"Mathmap/.mathmap-linker/sources/{source_id}.json",
                        f"Mathmap/.mathmap-linker/import-registry.json",
                        f"Mathmap/{EXERCISE_LEDGER}",
                        "Mathmap/.mathmap-linker/knowledge-contributions.json",
                        "Mathmap/.mathmap-linker/source-canvas-registry.json"):
            continue
        if p.suffix not in (".md", ".canvas", ".json"):
            continue
        raw = p.read_bytes()
        if not pattern.search(raw.decode("utf-8", errors="ignore")):
            continue
        if p.suffix == ".json":
            raise ValueError(f"未纳入迁移的活动 JSON 含旧编号: {relative}")
        if relative in paths:
            write(paths[relative], note_with_subject(raw, pattern, replacements))
            before[relative] = sha256_bytes(raw)
        else:
            write(relative, pattern.sub(lambda m: replacements[m.group()], raw.decode("utf-8")).encode("utf-8"))

    if set(paths) - set(before):
        raise ValueError("部分来源习题没有被扫描到")
    new_record = replace_in(record, pattern, replacements)
    new_record["exercise_identity_migration"] = {
        "version": 1, "subject_code": "070", "kind": "legacy-source-exercise-ids",
        "before_record_sha256": sha256_bytes(record_raw),
        "before_ledger_sha256": sha256_bytes(ledger_raw),
        "old_to_new": ids, "before_note_sha256": prior_hashes,
    }
    write(f"Mathmap/.mathmap-linker/sources/{source_id}.json", json_bytes(new_record))
    write(f"Mathmap/{EXERCISE_LEDGER}", json_bytes(ledger))

    # Knowledge contribution bases are immutable; use hash-bound patches for links.
    contribution_data = json.loads(contributions_path.read_bytes())
    contribution_changed = False
    for destination, page in contribution_data["pages"].items():
        original = render(page)
        if original != (vault / destination).read_bytes():
            raise ValueError(f"知识贡献当前页面与登记不一致: {destination}")
        base = page["base"]
        matches = list(pattern.finditer(base))
        if not matches:
            continue
        for m in matches:
            if any(m.start() < patch["end"] and m.end() > patch["start"]
                   for patch in page.get("base_patches", [])):
                raise ValueError(f"知识贡献旧编号与已有补丁重叠: {destination}")
            page.setdefault("base_patches", []).append({
                "start": m.start(), "end": m.end(), "sha256": sha256_text(m.group()),
                "replacement": replacements[m.group()], "reason": "已审核习题编号迁移后的链接更新。"})
        rendered = render(page)
        if writes.get(destination) != rendered:
            raise ValueError(f"知识贡献迁移结果与页面不一致: {destination}")
        page["rendered_sha256"] = sha256_bytes(rendered)
        contribution_changed = True
    if contribution_changed:
        write("Mathmap/.mathmap-linker/knowledge-contributions.json", json_bytes(contribution_data))

    canvas_registry = json.loads(canvas_registry_path.read_bytes())
    canvas_changed = False
    canvas_drift = 0
    for path, data in writes.items():
        if not path.endswith(".canvas"):
            continue
        if path not in canvas_registry["files"]:
            raise ValueError(f"Canvas 未登记: {path}")
        canvas_drift += canvas_registry["files"][path] != before[path]
        canvas_registry["files"][path] = sha256_bytes(data)
        canvas_changed = True
    if canvas_changed:
        write("Mathmap/.mathmap-linker/source-canvas-registry.json", json_bytes(canvas_registry))

    for old, new in paths.items():
        if old not in registry["files"] or old not in registry["owners"]:
            raise ValueError(f"旧路径未登记: {old}")
        registry["files"].pop(old)
        owners = registry["owners"].pop(old)
        registry["owners"][new] = owners
    unregistered_link_pages = []
    for path, data in writes.items():
        if path.endswith(".canvas") or path == "Mathmap/.mathmap-linker/source-canvas-registry.json":
            continue
        if path not in registry["files"] and path not in paths.values():
            if path.endswith(".md"):
                unregistered_link_pages.append(path)
                continue
            raise ValueError(f"变更文件不在导入注册表: {path}")
        registry["files"][path] = sha256_bytes(data)
    registry["owners"][f"Mathmap/{EXERCISE_LEDGER}"] = sorted(
        set(registry["owners"][f"Mathmap/{EXERCISE_LEDGER}"]) | {source_id})
    write("Mathmap/.mathmap-linker/import-registry.json", json_bytes(registry))

    report = {
        "version": 1, "source_id": source_id, "mode": "read-only",
        "subject_code": "070", "question_count": sum(u["kind"] == "question" for u in units),
        "answer_count": sum(u["kind"] == "answer" for u in units),
        "existing_modified_notes": sum(prior_hashes[u["id"]] != json.loads(registry_path.read_bytes())["files"].get(u["destination"]) for u in units),
        "file_count": len(writes), "renamed_count": len(paths),
        "canvas_count": sum(p.endswith(".canvas") for p in writes),
        "preexisting_canvas_registry_drift": canvas_drift,
        "unregistered_link_pages": unregistered_link_pages,
        "old_to_new": ids, "paths": paths,
        "before": before, "after": {p: sha256_bytes(b) for p, b in writes.items()},
        "deletions": sorted(deletions),
    }
    report["fingerprint"] = sha256_bytes(json_bytes(report))
    return report, writes


def apply(vault, report, writes):
    for path, expected in report["before"].items():
        target = vault / path
        actual = sha256_bytes(target.read_bytes()) if target.is_file() else None
        if actual != expected:
            raise ValueError(f"规划后文件变化: {path}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = vault / "Mathmap/.mathmap-linker/backups" / f"exercise-id-{stamp}"
    backup.mkdir(parents=True)
    for path, expected in report["before"].items():
        if expected is None:
            continue
        saved = backup / path
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(vault / path, saved)
    (backup / "plan.json").write_bytes(json_bytes(report))
    # Install all new contents, then retire old paths. Originals remain in backup.
    for path, data in writes.items():
        target = vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".exercise-id-", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    for path in report["deletions"]:
        (vault / path).unlink()
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path)
    parser.add_argument("source_id")
    parser.add_argument("--plan-out", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        vault = args.vault.resolve()
        report, writes = build(vault, args.source_id)
        if args.apply:
            prior = json.loads(args.plan_out.read_bytes())
            if prior.get("fingerprint") != report["fingerprint"]:
                raise ValueError("当前迁移计划已变化，须重新生成和审核")
            backup = apply(vault, report, writes)
            report.update(mode="apply", applied=True, backup=str(backup))
        else:
            report["applied"] = False
        args.plan_out.parent.mkdir(parents=True, exist_ok=True)
        args.plan_out.write_bytes(json_bytes(report))
        print(json.dumps({k: report[k] for k in ("mode", "question_count", "answer_count",
                         "existing_modified_notes", "file_count", "renamed_count", "canvas_count", "applied")},
                         ensure_ascii=False))
    except (OSError, ValueError, KeyError, UnicodeError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
