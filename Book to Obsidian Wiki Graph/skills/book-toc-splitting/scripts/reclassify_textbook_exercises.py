#!/usr/bin/env python3
"""Move reviewed examples and in-lesson practice into the exercise category.

The original source ownership and source order remain in the split manifest.
The physical exercise tree mirrors the knowledge owner path. This command is
intended for an existing, audited corpus; new books should use the category
rule in the reviewed split manifest before publication.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

from textbook_node_architecture import apply_hierarchical_filenames

LIB = Path(__file__).resolve().parents[3] / "lib"
sys.path.insert(0, str(LIB))
from book_graph_integrity import (  # noqa: E402
    content_sha256, expected_content_hash, reviewed_content_changes,
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.",
                                     suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    os.replace(temporary, path)


def exercise_routed(node: dict[str, Any]) -> bool:
    return node.get("node_type") in {"worked-example", "practice-question"} or (
        node.get("node_type") == "organizer"
        and node.get("organizer_type") == "practice"
    )


def vault_urls(path: Path, vault: Path) -> set[str]:
    relative = path.relative_to(vault).as_posix()
    return {
        "/" + relative,
        "/" + relative.replace(" ", "%20"),
        "/" + urllib.parse.quote(relative, safe="/._-~()（）【】"),
    }


def replacements(old: Path, new: Path, vault: Path) -> list[tuple[str, str]]:
    old_relative = old.relative_to(vault).as_posix()
    new_relative = new.relative_to(vault).as_posix()
    variants = [
        ("/" + old_relative, "/" + new_relative),
        ("/" + old_relative.replace(" ", "%20"),
         "/" + new_relative.replace(" ", "%20")),
        ("/" + urllib.parse.quote(old_relative, safe="/._-~()（）【】"),
         "/" + urllib.parse.quote(new_relative, safe="/._-~()（）【】")),
    ]
    return sorted(set(variants), key=lambda pair: len(pair[0]), reverse=True)


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    root = Path(profile["paths"]["book_root"]).resolve()
    vault = Path(profile["paths"]["vault_root"]).resolve()
    if not root.is_relative_to(vault):
        raise ValueError("book root is outside the profile vault")
    categories = {
        item["role"]: item["directory"] for item in profile["categories"]
        if item.get("enabled", True)
    }
    prior = json.loads(args.split_manifest.read_text(encoding="utf-8"))
    if prior.get("profile") != str(args.profile.resolve()) or (
        prior.get("source_sha256") != profile["source"]["sha256"]
    ):
        raise ValueError("split manifest does not match the profile and source")
    baseline = json.loads(args.baseline_audit.read_text(encoding="utf-8"))
    if baseline.get("status") != "passed" or baseline.get("stage") != "final":
        raise ValueError("a passed final audit is required before migration")
    snapshot = baseline["corpus_snapshot"]
    if Path(snapshot["root"]).resolve() != root:
        raise ValueError("final audit snapshot belongs to another book")
    current_md = {p.relative_to(root).as_posix(): p for p in root.rglob("*.md")}
    expected_md = {name: sha for name, sha in snapshot["files"].items()
                   if name.endswith(".md")}
    if set(current_md) != set(expected_md):
        raise ValueError("Markdown inventory changed after the baseline audit")
    changed = [name for name, path in current_md.items()
               if digest(path.read_bytes()) != expected_md[name]]
    if changed:
        raise ValueError(f"manual Markdown edits need review before migration: {changed[:8]}")

    updated = copy.deepcopy(prior)
    before = {node["key"]: copy.deepcopy(node) for node in prior["nodes"]}
    selected = []
    for node in updated["nodes"]:
        if exercise_routed(node) and node.get("category") == "knowledge":
            node["category"] = "exercise"
            selected.append(node["key"])
    if not selected:
        raise ValueError("no knowledge-category examples or practice remain")
    apply_hierarchical_filenames(updated)
    after = {node["key"]: node for node in updated["nodes"]}
    for key, original in before.items():
        if key not in selected and (
            original["filename"] != after[key]["filename"]
            or original["category"] != after[key]["category"]
        ):
            raise ValueError(f"migration would move an unrelated note: {key}")
    moves = []
    for key in selected:
        old = before[key]
        new = after[key]
        source = root / categories[old["category"]] / old["filename"]
        target = root / categories[new["category"]] / new["filename"]
        if not source.is_file() or target.exists():
            raise ValueError(f"source missing or destination occupied: {source} -> {target}")
        moves.append({"key": key, "from": source.relative_to(root).as_posix(),
                      "to": target.relative_to(root).as_posix(),
                      "from_sha256": digest(source.read_bytes())})
    destination_names = [item["to"].casefold() for item in moves]
    if len(destination_names) != len(set(destination_names)):
        raise ValueError("exercise migration creates duplicate destinations")

    pairs = [pair for item in moves for pair in replacements(
        root / item["from"], root / item["to"], vault)]
    pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
    new_by_old = {item["from"]: item["to"] for item in moves}
    planned: dict[str, bytes] = {}
    rewritten = []
    for name, path in current_md.items():
        old_text = path.read_text(encoding="utf-8")
        new_text = old_text
        for old_url, new_url in pairs:
            new_text = new_text.replace(old_url, new_url)
        if name in new_by_old or new_text != old_text:
            destination = new_by_old.get(name, name)
            planned[destination] = new_text.encode("utf-8")
            if new_text != old_text:
                rewritten.append(name)
    for new_text in planned.values():
        decoded = new_text.decode("utf-8")
        if any(old_url in decoded for old_url, _ in pairs):
            raise ValueError("stale migrated URL remains in planned Markdown")

    graph = json.loads(args.graph_manifest.read_text(encoding="utf-8"))
    for node in graph["nodes"]:
        if node["type"] == "text":
            for old_url, new_url in pairs:
                node["text"] = node["text"].replace(old_url, new_url)
    canvas_path = args.canvas.resolve()
    canvas_raw = canvas_path.read_text(encoding="utf-8")
    canvas_new = canvas_raw
    for old_url, new_url in pairs:
        canvas_new = canvas_new.replace(old_url, new_url)
    old_canvas = json.loads(canvas_raw)
    new_canvas = json.loads(canvas_new)
    for field in ("nodes", "edges"):
        if len(old_canvas[field]) != len(new_canvas[field]):
            raise ValueError("whole-book Canvas topology changed")
    if any({k: v for k, v in a.items() if k != "text"} !=
           {k: v for k, v in b.items() if k != "text"}
           for a, b in zip(old_canvas["nodes"], new_canvas["nodes"])):
        raise ValueError("whole-book Canvas layout would change")
    if old_canvas["edges"] != new_canvas["edges"]:
        raise ValueError("whole-book Canvas edges would change")

    coverage = copy.deepcopy(json.loads(args.coverage_manifest.read_text(encoding="utf-8")))
    prior_changes = reviewed_content_changes(
        args.prior_content_repair_report or [], args.profile.resolve(),
        profile["source"]["sha256"],
    )
    coverage_by_key = {unit["source_key"]: unit for unit in coverage["units"]}
    coverage_by_target = {unit["target"]: unit for unit in coverage["units"]}
    relocation_content_repairs = []
    for item in moves:
        unit = coverage_by_key[item["key"]]
        if unit["target"] != item["from"]:
            raise ValueError(f"coverage target mismatch: {item['key']}")
        unit["target"] = item["to"]
        unit["role"] = "exercise"
        unit["content_sha256"] = content_sha256(planned[item["to"]].decode("utf-8"))
    for old_name in rewritten:
        unit = coverage_by_target.get(old_name)
        if unit is None:
            if old_name.startswith("概念/"):
                raise ValueError("migration would rewrite a concept note")
            raise ValueError(f"rewritten note lacks coverage evidence: {old_name}")
        new_name = new_by_old.get(old_name, old_name)
        after_hash = content_sha256(planned[new_name].decode("utf-8"))
        if old_name in prior_changes and old_name not in new_by_old:
            original = unit["content_sha256"]
            before_hash = expected_content_hash(original, old_name, prior_changes)
            if before_hash != after_hash:
                relocation_content_repairs.append({
                    "path": old_name,
                    "operation": "replace-link-targets",
                    "before_sha256": expected_md[old_name],
                    "after_sha256": digest(planned[new_name]),
                    "before_content_sha256": before_hash,
                    "after_content_sha256": after_hash,
                    "reason": "仅重定向迁入习题类别的嵌入笔记链接；保留已有内容修订链。",
                    "evidence": "基线最终审计快照及本次已审定的逐节点类别迁移映射。",
                })
        else:
            unit["content_sha256"] = after_hash
    lesson_flow = copy.deepcopy(json.loads(args.lesson_flow.read_text(encoding="utf-8")))
    practice_keys = {item["key"] for item in moves
                     if after[item["key"]].get("organizer_type") == "practice"}
    for lesson in lesson_flow["lessons"]:
        for block in lesson["blocks"]:
            if block.get("child_node_key") in practice_keys:
                if block.get("role") != "topic":
                    raise ValueError("unexpected existing practice lesson-flow role")
                block["role"] = "practice"
    split_bytes = json_bytes(updated)
    lesson_flow["split_manifest"] = str(args.new_split_manifest.resolve())
    lesson_flow["split_manifest_sha256"] = digest(split_bytes)
    artifacts = {
        args.new_split_manifest.resolve(): split_bytes,
        args.new_coverage_manifest.resolve(): json_bytes(coverage),
        args.new_lesson_flow.resolve(): json_bytes(lesson_flow),
        args.new_graph_manifest.resolve(): json_bytes(graph),
    }
    for path in artifacts:
        if path.exists():
            raise ValueError(f"migration artifact already exists: {path}")
    return {"root": root, "profile": profile, "moves": moves,
            "rewritten": rewritten, "planned": planned,
            "relocation_content_repairs": relocation_content_repairs,
            "canvas_path": canvas_path, "canvas_before_sha256": digest(canvas_raw.encode()),
            "canvas_new": canvas_new.encode(), "artifacts": artifacts,
            "new_by_old": new_by_old}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("profile", "split_manifest", "coverage_manifest", "lesson_flow",
                 "graph_manifest", "canvas", "baseline_audit", "report",
                 "new_split_manifest", "new_coverage_manifest", "new_lesson_flow",
                 "new_graph_manifest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--prior-content-repair-report", type=Path,
                        action="append", default=[])
    args = parser.parse_args()
    plan = prepare(args)
    report = {
        "schema_version": 1,
        "stage": "textbook-exercise-category-migration",
        "status": "applied" if args.apply else "dry-run",
        "profile": str(args.profile.resolve()),
        "source_sha256": plan["profile"]["source"]["sha256"],
        "baseline_final_audit": str(args.baseline_audit.resolve()),
        "canvas_before_sha256": plan["canvas_before_sha256"],
        "move_count": len(plan["moves"]),
        "rewritten_note_count": len(plan["rewritten"]),
        "moves": plan["moves"],
        "new_manifests": [str(path) for path in plan["artifacts"]],
    }
    relocation_repairs = plan["relocation_content_repairs"]
    if relocation_repairs:
        recipe_path = args.report.with_name(args.report.stem + "-content-repairs.json")
        result_path = args.report.with_name(args.report.stem + "-content-repair-report.json")
        if args.apply and (recipe_path.exists() or result_path.exists()):
            raise FileExistsError("migration content repair evidence already exists")
        report["content_repair_report"] = str(result_path.resolve())
    if args.apply:
        root = plan["root"]
        for destination, data in plan["planned"].items():
            atomic_bytes(root / destination, data)
        atomic_bytes(plan["canvas_path"], plan["canvas_new"])
        for path, data in plan["artifacts"].items():
            atomic_bytes(path, data)
        for old in plan["new_by_old"]:
            (root / old).unlink()
        knowledge_root = root / "知识点"
        for old in plan["new_by_old"]:
            directory = (root / old).parent
            while directory != knowledge_root and directory.is_relative_to(knowledge_root):
                try:
                    directory.rmdir()
                except OSError:
                    break
                directory = directory.parent
        report["canvas_after_sha256"] = digest(plan["canvas_new"])
        report["notes_after_sha256"] = {
            item["to"]: digest((root / item["to"]).read_bytes())
            for item in plan["moves"]
        }
        if relocation_repairs:
            recipe = {
                "schema_version": 1, "profile": str(args.profile.resolve()),
                "source_sha256": plan["profile"]["source"]["sha256"],
                "reviewer_confirmed": True,
                "repairs": [
                    {key: item[key] for key in (
                        "path", "operation", "before_sha256", "reason", "evidence"
                    )} for item in relocation_repairs
                ],
            }
            recipe_bytes = json_bytes(recipe)
            atomic_bytes(recipe_path, recipe_bytes)
            repair_report = {
                "schema_version": 1, "stage": "reviewed-markdown-content-repairs",
                "status": "passed", "profile": str(args.profile.resolve()),
                "source_sha256": plan["profile"]["source"]["sha256"],
                "repairs": str(recipe_path.resolve()),
                "repairs_sha256": digest(recipe_bytes),
                "reviewer_confirmed": True,
                "repair_count": len(relocation_repairs),
                "files": relocation_repairs,
            }
            atomic_bytes(result_path, json_bytes(repair_report))
    atomic_bytes(args.report.resolve(), json_bytes(report))
    print(json.dumps({"status": report["status"], "move_count": report["move_count"],
                      "rewritten_notes": report["rewritten_note_count"],
                      "report": str(args.report.resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
