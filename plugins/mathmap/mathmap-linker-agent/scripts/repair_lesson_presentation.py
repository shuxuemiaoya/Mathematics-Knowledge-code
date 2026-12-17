#!/usr/bin/env python3
"""Apply reviewed lesson composition without cutting or rewriting any atom.

prepare exposes frozen source roles and positions; plan requires explicit model
decisions for every lesson. The compiler never selects examples or boundaries.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote

from mathmap_registry import sha256_bytes as digest
from source_inventory import local_path
from link_to_mathmap import _atomic_write_bytes
from lesson_exercise_organization import (
    build_lesson_exercise_page,
    update_lesson_practice_section,
)


REGISTRY = "Mathmap/.mathmap-linker/import-registry.json"
SECTION = re.compile(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |^<!-- BEGIN |\Z)")
REFERENCE = re.compile(r"(?m)^(?:- )?!?\[[^\n]*?\]\(([^\n)]+)\)[ \t]*$")


def packed(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def sealed(value):
    value = {k: v for k, v in value.items() if k != "artifact_sha256"}
    return {**value, "artifact_sha256": digest(packed(value))}


def verify(value, kind):
    if value.get("kind") != kind or sealed(value) != value:
        raise ValueError("Invalid or changed lesson artifact: " + kind)


def properties(text):
    front = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not front:
        raise ValueError("Lesson requires frontmatter")
    values = {}
    for line in front[1].splitlines():
        name, sep, raw = line.partition(":")
        if sep:
            try:
                values[name] = json.loads(raw)
            except ValueError:
                values[name] = raw.strip()
    return values


def references(vault, owner, content):
    if REFERENCE.sub("", content).strip():
        raise ValueError("Teaching section has custom text; reconcile explicitly: " + owner)
    paths = []
    for match in REFERENCE.finditer(content):
        path = (local_path(vault, owner).parent / unquote(match[1])).resolve()
        if not path.is_relative_to(vault) or not path.is_file():
            raise ValueError("Missing or out-of-scope lesson reference: " + str(path))
        paths.append(path.relative_to(vault).as_posix())
    if len(set(paths)) != len(paths):
        raise ValueError("Repeated reference in one teaching section: " + owner)
    return paths


def prepare(vault):
    vault = Path(vault).resolve()
    expected, lessons = {}, []

    def read(name):
        raw = local_path(vault, name).read_bytes()
        expected[name] = digest(raw)
        return raw

    registry = json.loads(read(REGISTRY))
    sources = {}
    for path in sorted((vault / "Mathmap/知识串联").rglob("*.md")):
        text = path.read_text()
        sections = {m[1].strip(): m for m in SECTION.finditer(text)}
        if not ({"先修知识", "本节例题与练习"} & sections.keys()):
            continue
        name = path.relative_to(vault).as_posix()
        read(name)
        props = properties(text)
        sid = props["source_id"]
        if sid not in sources:
            record_path = f"Mathmap/.mathmap-linker/sources/{sid}.json"
            record = json.loads(read(record_path))
            if registry["files"].get(record_path) != expected[record_path]:
                raise ValueError("Source record differs from registry: " + sid)
            archive_path = f"Mathmap/.mathmap-linker/source-archives/{sid}.zip"
            read(archive_path)
            if registry["files"].get(archive_path) != expected[archive_path]:
                raise ValueError("Source archive differs from registry: " + sid)
            with zipfile.ZipFile(vault / archive_path) as archive:
                graph = json.loads(archive.read("book-graph.json"))
            nodes = {n["filename"]: n for n in graph["nodes"]}
            sources[sid] = (record, nodes)
        record, nodes = sources[sid]
        units = {u["destination"]: u for u in record["units"].values()}
        components = []
        for heading in ("知识讲解", "后置问题", "本节例题与练习"):
            if heading not in sections:
                continue
            for target in references(vault, name, sections[heading][2]):
                read(target)
                unit = units.get(target)
                if not unit:
                    # Existing manual follow-up projections are opaque. Preserve
                    # their bytes; their position requires the explicit review.
                    manual = properties((vault / target).read_text())
                    if heading != "后置问题" or manual.get("kind") != "problem":
                        raise ValueError("Lesson target has no local source identity: " + target)
                    components.append({"path": target, "section": heading, "kind": "problem",
                        "id": manual["id"], "title": manual.get("title"),
                        "source_roles": ["existing-problem-projection"], "source_order": None, "source_files": []})
                    continue
                source_nodes = [nodes[f] for f in unit["sources"] if f in nodes]
                positions = [n["source_range"][0] for n in source_nodes if n.get("source_range")]
                components.append({"path": target, "section": heading, "kind": unit["kind"],
                    "id": unit["id"], "title": unit["title"],
                    "source_roles": sorted({n.get("category", "unknown") for n in source_nodes}),
                    "source_order": min(positions) if positions else None,
                    "source_files": [{"file": n["filename"], "sha256": record["input_inventory"][n["filename"]],
                                      "range": n.get("source_range")} for n in source_nodes]})
                # Freeze supplied solutions too; the migration writes none of them.
                if unit["kind"] == "question":
                    for answer in record["units"].values():
                        if answer.get("question") == unit["group"]:
                            read(answer["destination"])
        prerequisites = references(vault, name, sections["先修知识"][2]) if "先修知识" in sections else []
        for target in prerequisites:
            read(target)
        lessons.append({"path": name, "source_id": sid, "title": props.get("title"),
                        "prerequisites": prerequisites, "components": components})
    return sealed({"version": 1, "kind": "lesson-presentation-baseline", "expected": expected, "lessons": lessons})


def render(text, row, decision):
    sections = {m[1].strip(): m for m in SECTION.finditer(text)}
    examples = decision["examples"]
    items = {c["path"]: c for c in row["components"]}
    candidates = [c["path"] for c in row["components"] if c["section"] == "本节例题与练习"]
    if len(set(examples)) != len(examples) or not set(examples) <= set(candidates):
        raise ValueError("Reviewed examples must be unique existing lesson members")
    teaching = [c["path"] for c in row["components"] if c["section"] in {"知识讲解", "后置问题"}]
    sequence = decision["teaching_order"]
    if Counter(sequence) != Counter(teaching + examples):
        raise ValueError("Review must preserve every teaching component exactly once")
    if examples and "知识讲解" not in sections:
        raise ValueError("Examples require an existing knowledge explanation")

    def embed(target):
        relative = os.path.relpath(target, str(Path(row["path"]).parent)).replace(os.sep, "/")
        return "![](" + quote(relative, safe="/.-_") + ")"

    replacements = []
    if examples:
        blocks, previous = [], None
        for target in sequence:
            item = items[target]
            role = "例题" if target in examples else "后置问题" if item["section"] == "后置问题" else "讲解"
            if role != previous and role != "讲解":
                blocks.append("### " + role)
            blocks.append(embed(target))
            previous = role
        match = sections["知识讲解"]
        replacements.append((match.start(), match.end(), "## 知识讲解\n\n" + "\n\n".join(blocks) + "\n\n"))
        if "后置问题" in sections:
            match = sections["后置问题"]
            replacements.append((match.start(), match.end(), ""))
    if "本节例题与练习" in sections:
        remaining = decision["exercise_order"]
        if Counter(remaining) != Counter(p for p in candidates if p not in examples):
            raise ValueError("Review must preserve every independent exercise exactly once")
        match = sections["本节例题与练习"]
        # Keep independent exercises readable, with their source order unchanged.
        content = "## 本节练习\n\n" + "\n\n".join(embed(p) for p in remaining) + "\n\n" if remaining else ""
        replacements.append((match.start(), match.end(), content))
    if "先修知识" in sections:
        match = sections["先修知识"]
        replacements.append((match.start(), match.end(), ""))
    for start, end, replacement in sorted(replacements, reverse=True):
        text = text[:start] + replacement + text[end:]
    if row["prerequisites"]:
        props = properties(text)
        existing = props.get("先修知识", [])
        if not isinstance(existing, list):
            raise ValueError("Existing prerequisites property must be a list")
        value = list(dict.fromkeys(existing + [f"[[{p}]]" for p in row["prerequisites"]]))
        line = "先修知识: " + json.dumps(value, ensure_ascii=False)
        if "先修知识" in props:
            text = re.sub(r"(?m)^先修知识:.*$", lambda m: line, text, count=1)
        else:
            text = text.replace("\n---\n", "\n" + line + "\n---\n", 1)
    return text


def plan(vault, baseline, review, organize_exercises=False):
    vault = Path(vault).resolve()
    verify(baseline, "lesson-presentation-baseline")
    if prepare(vault) != baseline:
        raise ValueError("Lesson baseline is stale")
    if (review.get("kind") != "lesson-presentation-review" or review.get("status") != "passed"
            or review.get("review_method") != "llm" or review.get("baseline_sha256") != baseline["artifact_sha256"]):
        raise ValueError("A current model-reviewed lesson composition is required")
    decisions = review["lessons"]
    if set(decisions) != {r["path"] for r in baseline["lessons"]}:
        raise ValueError("Review must account for every selected lesson")
    writes, records = {}, {}
    registry = json.loads((vault / REGISTRY).read_bytes())
    exercise_pages_created = 0
    for row in baseline["lessons"]:
        decision = decisions[row["path"]]
        if not decision.get("reason"):
            raise ValueError("Each lesson needs a model rationale")
        raw = (vault / row["path"]).read_bytes()
        updated_text = render(raw.decode(), row, decision)
        exercise_page_path = None
        if organize_exercises and decision.get("exercise_order"):
            lesson_props = properties(updated_text)
            exercise_page_path, ex_content = build_lesson_exercise_page(
                row["path"], lesson_props, decision["exercise_order"]
            )
            updated_text = update_lesson_practice_section(updated_text, row["path"], exercise_page_path)
            writes[exercise_page_path] = ex_content.encode()
            exercise_pages_created += 1
        updated = updated_text.encode()
        if updated == raw and not exercise_page_path:
            continue
        writes[row["path"]] = updated
        sid = row["source_id"]
        owners = registry.setdefault("owners", {}).setdefault(row["path"], [])
        if any(owner != sid for owner in owners):
            raise ValueError("Shared lesson requires a separate reconciliation")
        if sid not in owners:
            owners.append(sid)
        if exercise_page_path:
            ex_owners = registry.setdefault("owners", {}).setdefault(exercise_page_path, [])
            if sid not in ex_owners:
                ex_owners.append(sid)
        if sid not in records:
            records[sid] = json.loads((vault / f"Mathmap/.mathmap-linker/sources/{sid}.json").read_bytes())
        page_entry = {
            "sha256": digest(updated), "before_sha256": digest(raw), "review_method": "llm",
            "reason": decision["reason"], "examples": decision["examples"], "teaching_order": decision["teaching_order"],
            "source_components": row["components"], "prerequisites": row["prerequisites"],
        }
        if exercise_page_path:
            page_entry["exercise_page"] = exercise_page_path
            page_entry["exercise_page_sha256"] = digest(writes[exercise_page_path])
        records[sid].setdefault("lesson_presentation", {"version": 1, "pages": {}})["pages"][row["path"]] = page_entry
    for sid, record in records.items():
        writes[f"Mathmap/.mathmap-linker/sources/{sid}.json"] = packed(record)
    for name, raw in writes.items():
        registry["files"][name] = digest(raw)
    if writes:
        writes[REGISTRY] = packed(registry)
    return sealed({"version": 1, "kind": "lesson-presentation-plan", "baseline": baseline, "review": review,
                   "organize_exercises": bool(organize_exercises),
                   "writes": {name: raw.decode() for name, raw in writes.items()},
                   "summary": {"lessons": len(baseline["lessons"]),
                       "prerequisite_pages": sum(bool(r["prerequisites"]) for r in baseline["lessons"]),
                       "example_pages": sum(bool(d["examples"]) for d in decisions.values()),
                       "example_embeds": sum(len(d["examples"]) for d in decisions.values()),
                       "exercise_pages": exercise_pages_created}})


def apply(vault, proposal, backup):
    vault, backup = Path(vault).resolve(), Path(backup).resolve()
    verify(proposal, "lesson-presentation-plan")
    if plan(vault, proposal["baseline"], proposal["review"], organize_exercises=proposal.get("organize_exercises", False)) != proposal:
        raise ValueError("Lesson plan is stale or forged")
    if not proposal["writes"]:
        return
    backup.mkdir(parents=True, exist_ok=False)
    (backup / "plan.json").write_bytes(packed(proposal))
    originals = {}
    for name in proposal["writes"]:
        src = local_path(vault, name)
        original = src.read_bytes() if src.is_file() else None
        originals[name] = original
        if original is not None:
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original)
    # Recheck after backups, before the first write. A stale input is never
    # rolled back to our earlier snapshot: it may be a concurrent manual edit.
    for name, expected in proposal["baseline"]["expected"].items():
        if digest(local_path(vault, name).read_bytes()) != expected:
            raise ValueError("Lesson dependency changed: " + name)
    written = []
    try:
        for name, text in proposal["writes"].items():
            target = local_path(vault, name)
            current = target.read_bytes() if target.is_file() else None
            if current != originals[name]:
                raise ValueError("Lesson target changed during apply: " + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_bytes(target, text.encode())
            written.append(name)
    except Exception:
        for name in reversed(written):
            target = local_path(vault, name)
            if target.is_file() and target.read_bytes() == proposal["writes"][name].encode():
                if originals[name] is None:
                    target.unlink()
                else:
                    _atomic_write_bytes(target, originals[name])
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "plan", "apply"])
    parser.add_argument("vault", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--organize-exercises", action="store_true")
    args = parser.parse_args()
    if args.command == "prepare":
        result = prepare(args.vault)
    elif args.command == "plan":
        result = plan(args.vault, json.loads(args.baseline.read_bytes()), json.loads(args.review.read_bytes()),
                      organize_exercises=args.organize_exercises)
    else:
        result = json.loads(args.plan.read_bytes())
        apply(args.vault, result, args.backup)
        print(json.dumps(result["summary"], ensure_ascii=False))
        return
    args.out.write_bytes(packed(result))
    summary = result["summary"] if "summary" in result else {"lessons": len(result["lessons"])}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
