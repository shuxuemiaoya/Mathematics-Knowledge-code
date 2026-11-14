#!/usr/bin/env python3
"""Read-only v2 migration preview. Never renames notes or consumes Q/A IDs."""
from __future__ import annotations

import argparse
import copy
import json
import zipfile
from pathlib import Path

from atom_contract import (VERSION, ATOM_KINDS, NAMED_KINDS, DEFAULT_SUBJECT, EXERCISE_LEDGER,
    empty_exercise_ledger, validate_exercise_ledger, reserve_exercise_id, validate_content_title)
from import_book_graph import component, json_bytes, POOLS
from mathmap_registry import sha256_bytes
from source_inventory import local_path


def preview(vault: Path, source_id: str, output="Mathmap", names_review=None):
    vault = vault.resolve()
    root = local_path(vault, output)
    state_raw = (root / ".mathmap-linker/import-registry.json").read_bytes()
    state = json.loads(state_raw)
    if source_id not in state["sources"]:
        raise ValueError("指定来源尚未注册")
    record_path = f"{output}/.mathmap-linker/sources/{source_id}.json"
    record_raw = local_path(vault, record_path).read_bytes()
    if state["files"].get(record_path) != sha256_bytes(record_raw):
        raise ValueError("来源记录与注册表不一致")
    record = json.loads(record_raw)
    subject = record.get("review", {}).get("subject_code", DEFAULT_SUBJECT)
    archive_path = f"{output}/.mathmap-linker/source-archives/{source_id}.zip"
    archive_raw = local_path(vault, archive_path).read_bytes()
    if state["files"].get(archive_path) != sha256_bytes(archive_raw):
        raise ValueError("来源归档与注册表不一致")
    with zipfile.ZipFile(local_path(vault, archive_path)) as archive:
        graph_raw = archive.read("book-graph.json")
    if sha256_bytes(graph_raw) != record["input_inventory"]["book-graph.json"]:
        raise ValueError("目录清单与来源归档不一致")
    nodes = {n["key"]: n for n in json.loads(graph_raw)["nodes"]}
    ledger_file = root / EXERCISE_LEDGER
    ledger_raw = ledger_file.read_bytes() if ledger_file.is_file() else None
    if ledger_raw is not None and state["files"].get(f"{output}/{EXERCISE_LEDGER}") != sha256_bytes(ledger_raw):
        raise ValueError("题目/解析编号台账未注册或已修改")
    ledger = copy.deepcopy(json.loads(ledger_raw) if ledger_raw else empty_exercise_ledger())
    validate_exercise_ledger(ledger)
    names_review = names_review or {}
    reviewed = names_review.get("names", {})
    if reviewed and names_review.get("record_sha256") != sha256_bytes(record_raw):
        raise ValueError("命名审核未绑定当前来源记录")
    rows, pending, seen = [], [], {}
    units = [u for u in record["units"].values() if u["kind"] in ATOM_KINDS]
    def order(unit):
        pieces = unit.get("pieces", [])
        return min(((nodes[p["node_key"]].get("source_range", [0])[0], p["start"], unit["group"])
                    for p in pieces), default=(0, 0, unit["group"]))
    for unit in sorted(units, key=lambda u: (order(u), u["id"])):
        old_path = unit["destination"]
        raw = local_path(vault, old_path).read_bytes()
        if sha256_bytes(raw) != state["files"].get(old_path):
            pending.append({"id": unit["id"], "reason": "页面存在手工改动，需先单独协调。"})
        new_id, name = unit["id"], unit["title"]
        decision = reviewed.get(unit["id"])
        if decision:
            if decision.get("sha256") != sha256_bytes(raw) or not decision.get("reason") or not decision.get("title"):
                raise ValueError("命名审核缺少当前页面哈希或语义理由")
            name = decision["title"]
        if unit["kind"] in NAMED_KINDS:
            try:
                validate_content_title(unit["kind"], name)
                filename = component(name) + ".md"
            except ValueError as error:
                filename = None
                pending.append({"id": unit["id"], "title": name, "reason": str(error)})
        else:
            new_id = reserve_exercise_id(ledger, unit["kind"], unit["group"], subject)
            filename = new_id + ".md"
        destination = f"{output}/{POOLS[unit['kind']]}/{filename}" if filename else None
        if destination and destination.casefold() in seen:
            pending.append({"id": unit["id"], "reason": "内容名重名，需要语义消歧；不能仅按标题合并。", "conflicts_with": seen[destination.casefold()]})
        if destination:
            seen[destination.casefold()] = unit["id"]
        rows.append({"kind": unit["kind"], "id": unit["id"], "proposed_id": new_id,
            "before": old_path, "proposed_path": destination, "proposed_title": name,
            "sha256": sha256_bytes(raw), "semantic_name_reviewed": bool(decision)})
    return {"version": 1, "kind": "atom-contract-migration-preview", "status": "draft",
        "mode": "read-only", "applied": False, "target_contract": VERSION, "subject_code": subject,
        "source_id": source_id, "registry_sha256": sha256_bytes(state_raw), "record_sha256": sha256_bytes(record_raw),
        "exercise_ledger_sha256": sha256_bytes(ledger_raw) if ledger_raw else None,
        "allocations_reserved": False, "changes": rows, "pending": pending,
        "required_reviews": ["逐页复核内容名；现有身份与引用的重定向迁移；分别审核章节与题型归属。",
            "在隔离副本演练并审计所有引用，保留手工内容和完整备份后才可执行正式迁移。"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path)
    parser.add_argument("source_id")
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--names-review", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        reviewed = json.loads(args.names_review.read_text()) if args.names_review else None
        result = preview(args.vault, args.source_id, args.output, reviewed)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(json_bytes(result))
        print(json.dumps({"mode": result["mode"], "atoms": len(result["changes"]), "pending": len(result["pending"]),
                          "allocations_reserved": False, "report": str(args.report.resolve())}, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
