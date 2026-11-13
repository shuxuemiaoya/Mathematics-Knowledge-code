#!/usr/bin/env python3
"""Apply explicit Agent-reviewed merges to an unsealed legacy corpus.

No boundaries are inferred. Dry-run produces a hash-bound, reviewable file plan;
apply recomputes it and preserves originals in an explicit backup directory.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any


class RepairError(ValueError):
    pass


PATHS = {"knowledge": "知识点", "worked-example": "例题", "exercise": "习题", "scenario": "情景引入"}
SCENARIO_ROLES = {"book-introduction", "chapter-introduction", "section-introduction", "knowledge-motivation", "reflection-question"}
IMAGE = re.compile(r"!\[[^\]]*\]\(([^\n]+?)\)")
LINK = re.compile(r"(!?\[[^\]\n]*\]\()([^\n]*?)(\))")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$", re.M)
HARD_START = re.compile(r"^\s*(?:例\s*\d+|Example\s+\d+|\d+[.．、]\s*\S)", re.I)
GENERATED = set("title atom_type atom_key owner_key source source_pdf source_sha256 source_range used_by organizers updated_at review_status estimated_learning_minutes difficulty importance learning_objectives knowledge_granularity is_definition_card prerequisites defined_concepts keywords scenario_role worked_example_role example_completeness exercise_completeness problem_count boundary_repair merged_atom_keys".split())


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def within(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise RepairError(f"Path escapes book root: {relative}")
    return path


def split_note(text: str) -> tuple[dict[str, str], str]:
    match = re.match(r"\A\ufeff?---\r?\n(.*?)\r?\n---(?:\r?\n|$)(.*)\Z", text, re.S)
    if not match:
        raise RepairError("A materialized note is missing frontmatter")
    fields: dict[str, str] = {}
    for field in re.finditer(r"^([A-Za-z_][\w-]*):[^\n]*(?:\n(?![A-Za-z_][\w-]*:)[^\n]*)*", match[1], re.M):
        fields[field[1]] = field[0].rstrip()
    return fields, match[2].strip()


def normalize(text: str) -> str:
    text = HEADING.sub(r"\1", text)
    text = re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", lambda m: m[2] or m[1], text)
    text = IMAGE.sub(lambda m: "[image:" + Path(urllib.parse.unquote(m[1])).name + "]", text)
    return re.sub(r"\s+", "", text)


def source_body(body: str, title: str) -> str:
    """Remove the generated leading self-title; demote real source headings."""
    lines = body.strip().splitlines()
    if lines and re.fullmatch(r"\s*#\s+" + re.escape(title) + r"\s*", lines[0]):
        lines.pop(0)
    return HEADING.sub(r"\1", "\n".join(lines)).strip()


def render(fields: dict[str, str], body: str) -> bytes:
    return ("---\n" + "\n".join(fields.values()) + "\n---\n\n" + body.strip() + "\n").encode()


def set_field(fields: dict[str, str], name: str, value: Any) -> None:
    fields[name] = name + ": " + json.dumps(value, ensure_ascii=False)


def list_field(block: str) -> list[Any]:
    value = block.split(":", 1)[1].strip()
    if value.startswith("["):
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    result = []
    for line in value.splitlines():
        match = re.match(r"\s*-\s+(.*)", line)
        if match:
            try:
                result.append(json.loads(match[1]))
            except ValueError:
                result.append(match[1])
    return result


def remap_keys(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {k: remap_keys(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [remap_keys(v, mapping) for v in value]
    if isinstance(value, str):
        return mapping.get(value, value)
    return value


def dedup(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result = []
    for item in items:
        key = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def rewrite_links(text: str, path: Path, root: Path, paths: dict[str, str], titles: dict[str, str], organizer: bool = False) -> str:
    def replace(match: re.Match[str]) -> str:
        raw = match[2]
        if re.match(r"(?:[A-Za-z]+:|#)", raw):
            return match[0]
        part, sep, anchor = raw.partition("#")
        resolved = (path.parent / urllib.parse.unquote(part)).resolve()
        try:
            old = resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            return match[0]
        if old not in paths:
            return match[0]
        destination = within(root, paths[old])
        href = urllib.parse.quote(os.path.relpath(destination, path.parent).replace(os.sep, "/"), safe="/._-~,")
        lead = match[1]
        if organizer and lead.startswith("!["):
            lead = "![" + titles[paths[old]] + "](" 
        return lead + href + (sep + anchor if sep else "") + match[3]
    text = LINK.sub(replace, text)
    # Legacy organizers are generated direct-child lists. Coalescing duplicate
    # embeds does not remove user prose, tags, or non-embed references.
    if organizer:
        seen: set[str] = set()
        out = []
        for line in text.splitlines():
            match = re.fullmatch(r"!\[[^\]]*\]\(([^\n]+)\)\s*", line)
            if match and match[1] in seen:
                continue
            if match:
                seen.add(match[1])
            out.append(line)
        text = "\n".join(out) + "\n"
    return text


def build_plan(book_root: Path, manifest_path: Path, review_path: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    root = book_root.resolve()
    manifest_path = manifest_path.resolve()
    if not manifest_path.is_relative_to(root):
        raise RepairError("Manifest must be inside the scoped book root")
    original = manifest_path.read_bytes()
    manifest, review = json.loads(original), load(review_path)
    if manifest.get("atomization_review") or manifest.get("relation_review"):
        raise RepairError("Sealed corpora require the normal bound-review migration workflow")
    if review.get("kind") != "legacy-boundary-review" or review.get("schema_version") != 1:
        raise RepairError("Unsupported review schema")
    source_path = Path(manifest["source_markdown"])
    source_bytes = source_path.read_bytes()
    if review.get("manifest_sha256") != digest(original):
        raise RepairError("Review manifest digest is stale")
    if review.get("source_markdown_sha256") != digest(source_bytes) or manifest.get("source_markdown_sha256") != digest(source_bytes):
        raise RepairError("Review source digest is stale")
    if not isinstance(review.get("reviewer"), dict) or not review["reviewer"].get("type"):
        raise RepairError("Explicit reviewer identity is required")
    source = source_bytes.decode("utf-8-sig").splitlines()
    result = copy.deepcopy(manifest)
    nodes = {n["key"]: n for n in result["nodes"]}
    order = result["source_order"]
    keymap: dict[str, str] = {}
    pathmap: dict[str, str] = {}
    titles: dict[str, str] = {}
    touched: set[str] = set()
    generated: dict[str, bytes] = {}
    observed: dict[str, str] = {}
    deleted: set[str] = set()

    def read(relative: str) -> str:
        data = within(root, relative).read_bytes()
        observed[relative] = digest(data)
        return data.decode("utf-8-sig")

    def resegment(decision: dict[str, Any]) -> None:
        """Strict reviewed repartition; source-line text is never regenerated."""
        keys = decision.get("atom_keys", [])
        if not keys or len(set(keys)) != len(keys) or any(k not in nodes or k in touched for k in keys):
            raise RepairError("Resegment keys are missing, duplicate, or already reviewed")
        originals = {k: copy.deepcopy(nodes[k]) for k in keys}
        if any(n.get("layer") != "atom" or n.get("coverage_role", "primary") != "primary" for n in originals.values()):
            raise RepairError("Resegment accepts primary atoms only")
        positions = [order.index(k) for k in keys]
        if positions != list(range(positions[0], positions[0] + len(keys))) or len({n["parent_key"] for n in originals.values()}) != 1:
            raise RepairError("Resegment must be consecutive under exactly one owner")
        ranges = [originals[k]["source_range"] for k in keys]
        for left, right in zip(ranges, ranges[1:]):
            if left[1] >= right[0] or any(s.strip() for s in source[left[1]:right[0]-1]):
                raise RepairError("Resegment may bridge blank source gaps only")
        outputs = decision.get("outputs", [])
        if not outputs or len({o.get("survivor_key") for o in outputs}) != len(outputs):
            raise RepairError("Resegment outputs need unique existing survivor keys")
        if any(o.get("survivor_key") not in originals for o in outputs):
            raise RepairError("Resegment cannot introduce arbitrary atom identities")
        expected = {i for a, b in ranges for i in range(a, b+1) if source[i-1].strip()}
        covered: set[int] = set()
        last_end = ranges[0][0] - 1
        for output in outputs:
            span = output.get("source_range")
            if not isinstance(span, list) or len(span) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in span):
                raise RepairError("Resegment outputs require integer source ranges")
            a, b = span
            if a <= last_end or a < ranges[0][0] or b < a or b > ranges[-1][1]:
                raise RepairError("Resegment ranges overlap or are outside the reviewed group")
            last_end = b
            occupied = {i for i in range(a, b+1) if source[i-1].strip()}
            if not occupied or not occupied.issubset(expected):
                raise RepairError("Resegment output consumes unowned source or is empty")
            survivor_range = originals[output["survivor_key"]]["source_range"]
            if not any(survivor_range[0] <= i <= survivor_range[1] for i in occupied):
                raise RepairError("Each survivor must retain some of its own original source")
            covered.update(occupied)
            if output.get("category") not in PATHS or not str(output.get("title", "")).strip():
                raise RepairError("Resegment category and title are required")
            if isinstance(output.get("confidence"), bool) or not isinstance(output.get("confidence"), (int, float)) or not .95 <= output["confidence"] <= 1 or len(str(output.get("reason", ""))) < 12:
                raise RepairError("Each resegment output needs a reason and confidence >= .95")
            if output["category"] == "scenario" and output.get("scenario_role") not in SCENARIO_ROLES:
                raise RepairError("Resegment scenarios need a valid scenario role")
            first = min(occupied)
            if any(HARD_START.match(source[i-1]) for i in sorted(occupied) if i != first):
                raise RepairError("Resegment output crosses an explicit example/question start")
        if covered != expected:
            raise RepairError("Resegment outputs do not exactly preserve nonblank source coverage")
        all_fields: dict[str, dict[str, str]] = {}
        rendered_lines: dict[int, str] = {}
        for key, old in originals.items():
            fields, body = split_note(read(old["filename"]))
            all_fields[key] = fields
            title = str(old.get("title", ""))
            if not title and fields.get("title"):
                title = json.loads(fields["title"].split(":", 1)[1])
            body = source_body(body, title)
            a, b = old["source_range"]
            numbered = [i for i in range(a, b+1) if source[i-1].strip()]
            visible = [s for s in body.splitlines() if s.strip()]
            if len(numbered) != len(visible) or any(normalize(source[i-1]) != normalize(line) for i, line in zip(numbered, visible)):
                raise RepairError(f"Resegment requires exact existing source-line alignment: {old['filename']}")
            rendered_lines.update(zip(numbered, visible))
        def contains(value: Any, key: str) -> bool:
            if isinstance(value, dict):
                return any(contains(v, key) for v in value.values())
            if isinstance(value, list):
                return any(contains(v, key) for v in value)
            return value == key
        output_by_old: dict[str, list[dict[str, Any]]] = {}
        for key, old in originals.items():
            a, b = old["source_range"]
            recipients = [o for o in outputs if any(i in rendered_lines and a <= i <= b for i in range(o["source_range"][0], o["source_range"][1]+1))]
            if not recipients:
                raise RepairError("An original atom has no retained source content")
            output_by_old[key] = recipients
            if len(recipients) > 1 and (any(contains(manifest.get(field, []), key) for field in ("relations", "concepts", "atom_concept_links", "formulas")) or any(n.get("derived_from_key") == key for n in manifest["nodes"])):
                raise RepairError(f"Cannot uniquely remap a split atom's semantic endpoints: {key}")
        destinations: dict[str, str] = {}
        for output in outputs:
            survivor = output["survivor_key"]
            old = originals[survivor]
            category = output["category"]
            destination = old["filename"]
            if category != old["category"] or output.get("scenario_role") == "reflection-question":
                directory = "思考题" if output.get("scenario_role") == "reflection-question" else PATHS[category]
                destination = "原子层/" + directory + "/" + Path(destination).name
            if any(len(Path(n["filename"]).parts) != len(Path(destination).parts) for n in originals.values()):
                raise RepairError("Resegment at different path depths requires explicit media rebasing")
            if destination not in {n["filename"] for n in originals.values()} and within(root, destination).exists():
                raise RepairError(f"Resegment destination already exists: {destination}")
            destinations[survivor] = destination
            fields = copy.deepcopy(all_fields[survivor])
            contributors = [key for key, recipients in output_by_old.items() if output in recipients]
            for name in ("defined_concepts", "prerequisites", "keywords"):
                values = dedup([v for key in contributors if name in all_fields[key] for v in list_field(all_fields[key][name])])
                if values or name in fields:
                    set_field(fields, name, values)
            for key in contributors:
                for name, block in all_fields[key].items():
                    if name in GENERATED:
                        continue
                    if name not in fields:
                        fields[name] = block
                    elif fields[name] != block:
                        left, right = list_field(fields[name]), list_field(block)
                        if left and right:
                            set_field(fields, name, dedup(left + right))
                        else:
                            raise RepairError(f"Conflicting manual resegment metadata: {name}")
            for name in ("scenario_role", "knowledge_granularity", "example_completeness", "exercise_completeness"):
                fields.pop(name, None)
            for name, value in (("title", output["title"]), ("atom_type", category), ("source_range", output["source_range"]), ("review_status", "boundary-reviewed"), ("learning_objectives", [output["title"]]), ("merged_atom_keys", contributors)):
                set_field(fields, name, value)
            if category == "knowledge":
                set_field(fields, "knowledge_granularity", "complete-teaching-unit")
            if category == "scenario":
                set_field(fields, "scenario_role", output["scenario_role"])
            a, b = output["source_range"]
            body = "\n".join(rendered_lines.get(i, "") for i in range(a, b+1))
            generated[destination] = render(fields, body)
            titles[destination] = output["title"]
            target = nodes[survivor]
            target.update(title=output["title"], category=category, filename=destination, source_range=output["source_range"])
            target.pop("scenario_role", None)
            if category == "scenario":
                target["scenario_role"] = output["scenario_role"]
            target["boundary_review"] = {"reason": output["reason"], "confidence": output["confidence"], "resegmented_atom_keys": keys}
        for key, recipients in output_by_old.items():
            # A source note that straddled a newly reviewed boundary has no
            # semantic endpoints (checked above). Navigation follows its first
            # retained line; semantic relations are never guessed.
            survivor = key if key in destinations else recipients[0]["survivor_key"]
            keymap[key] = survivor
            pathmap[originals[key]["filename"]] = destinations[survivor]
            if originals[key]["filename"] not in destinations.values():
                deleted.add(originals[key]["filename"])
        touched.update(keys)

    for decision in review.get("decisions", []):
        action = decision.get("action")
        if action in {"keep", "blocked"}:
            if decision.get("atom_key") not in nodes or len(str(decision.get("reason", ""))) < 12:
                raise RepairError("Keep/blocked decisions need an existing atom and concrete reason")
            if action == "keep" and (isinstance(decision.get("confidence"), bool) or not isinstance(decision.get("confidence"), (int, float)) or not .95 <= decision["confidence"] <= 1):
                raise RepairError("A keep decision requires confidence >= .95")
            continue
        if action == "resegment":
            resegment(decision)
            continue
        if action != "merge":
            raise RepairError(f"Unsupported decision action: {action}")
        keys = decision.get("atom_keys", [])
        survivor = decision.get("survivor_key")
        if not keys or len(set(keys)) != len(keys) or any(k not in nodes or k in touched for k in keys) or survivor not in keys:
            raise RepairError("Merge keys are missing, duplicate, reused, or have no survivor")
        if any(nodes[k].get("layer") != "atom" or nodes[k].get("coverage_role", "primary") != "primary" for k in keys):
            raise RepairError("Only primary atoms can be merged")
        positions = [order.index(k) for k in keys]
        if positions != list(range(positions[0], positions[0] + len(keys))):
            raise RepairError("Merge source order must be consecutive and ascending")
        if len({nodes[k]["parent_key"] for k in keys}) != 1:
            raise RepairError("A merge cannot cross organizer ownership")
        if isinstance(decision.get("confidence"), bool) or not isinstance(decision.get("confidence"), (int, float)) or not .95 <= decision["confidence"] <= 1 or len(str(decision.get("reason", ""))) < 12:
            raise RepairError("A merge requires a concrete reason and confidence >= .95")
        ranges = [nodes[k]["source_range"] for k in keys]
        for left, right in zip(ranges, ranges[1:]):
            if left[1] >= right[0] or any(line.strip() for line in source[left[1]:right[0]-1]):
                raise RepairError("A merge can bridge blank source lines only")
        expected_range = [ranges[0][0], ranges[-1][1]]
        if decision.get("source_range") != expected_range:
            raise RepairError("Reviewed source range does not equal exact merged range")
        for key in keys[1:]:
            body = source[nodes[key]["source_range"][0]-1:nodes[key]["source_range"][1]]
            first = next((line for line in body if line.strip()), "")
            if HARD_START.match(first):
                raise RepairError(f"Merge crosses an explicit example/question start: {key}")
        category = decision.get("category")
        if category not in PATHS or not str(decision.get("title", "")).strip():
            raise RepairError("Merge category/title are required")
        previous = copy.deepcopy(nodes[survivor])
        target = nodes[survivor]
        destination = target["filename"]
        if category != target["category"] or decision.get("scenario_role") == "reflection-question":
            directory = "思考题" if decision.get("scenario_role") == "reflection-question" else PATHS[category]
            destination = "原子层/" + directory + "/" + Path(destination).name
        if destination not in {nodes[k]["filename"] for k in keys} and within(root, destination).exists():
            raise RepairError(f"Destination already exists: {destination}")
        merged_bodies: list[str] = []
        all_fields: dict[str, dict[str, str]] = {}
        for key in keys:
            old = nodes[key]
            fields, body = split_note(read(old["filename"]))
            title = str(old.get("title", ""))
            if not title and fields.get("title"):
                title = json.loads(fields["title"].split(":", 1)[1])
            body = source_body(body, title)
            source_text = "\n".join(source[old["source_range"][0]-1:old["source_range"][1]])
            if normalize(body) != normalize(source_text):
                raise RepairError(f"Manual/non-source body edits require review before merging: {old['filename']}")
            all_fields[key] = fields
            # All category directories have equal depth. Refuse an unexpected
            # legacy layout instead of silently breaking relative image links.
            if len(Path(old["filename"]).parts) != len(Path(destination).parts):
                raise RepairError("Merging notes at different path depths needs explicit media rebasing")
            merged_bodies.append(body)
            keymap[key] = survivor
            pathmap[old["filename"]] = destination
            if old["filename"] != destination:
                deleted.add(old["filename"])
        fields = copy.deepcopy(all_fields[survivor])
        for name in ("defined_concepts", "prerequisites", "keywords"):
            combined = dedup([value for other in all_fields.values() if name in other for value in list_field(other[name])])
            if combined or name in fields:
                set_field(fields, name, combined)
        for key, other in all_fields.items():
            for name, block in other.items():
                if name in GENERATED or key == survivor:
                    continue
                if name not in fields:
                    fields[name] = block
                elif fields[name] != block:
                    if "\n  - " in fields[name] and "\n  - " in block:
                        fields[name] = name + ":\n" + "\n".join(dict.fromkeys(fields[name].splitlines()[1:] + block.splitlines()[1:]))
                    else:
                        raise RepairError(f"Conflicting manual metadata requires review: {name}")
        for name in ("scenario_role", "knowledge_granularity", "example_completeness", "exercise_completeness"):
            fields.pop(name, None)
        set_field(fields, "title", decision["title"])
        set_field(fields, "atom_type", category)
        set_field(fields, "source_range", expected_range)
        set_field(fields, "review_status", "boundary-reviewed")
        set_field(fields, "learning_objectives", [decision["title"]])
        set_field(fields, "merged_atom_keys", keys)
        if category == "scenario":
            if decision.get("scenario_role") not in SCENARIO_ROLES:
                raise RepairError("A scenario decision requires a valid scenario_role")
            set_field(fields, "scenario_role", decision["scenario_role"])
        if category == "knowledge":
            set_field(fields, "knowledge_granularity", "complete-teaching-unit")
        target.update(title=decision["title"], category=category, filename=destination, source_range=expected_range)
        target.pop("scenario_role", None)
        if category == "scenario":
            target["scenario_role"] = decision["scenario_role"]
        for name in ("standalone_kind", "standalone_reason"):
            if name in decision:
                target[name] = decision[name]
        target["boundary_review"] = {"reason": decision["reason"], "confidence": decision["confidence"], "merged_atom_keys": keys}
        generated[destination] = render(fields, "\n\n".join(merged_bodies))
        titles[destination] = decision["title"]
        touched.update(keys)

    removed_keys = {k for k, v in keymap.items() if k != v}
    result["nodes"] = [n for n in result["nodes"] if n["key"] not in removed_keys]
    for node in result["nodes"]:
        if node.get("layer") == "organizer":
            node["children"] = list(dict.fromkeys(keymap.get(k, k) for k in node["children"]))
        if node.get("derived_from_key") in keymap:
            node["derived_from_key"] = keymap[node["derived_from_key"]]
            primary = nodes[node["derived_from_key"]]
            if node.get("category") == "concept" and primary["category"] != "knowledge":
                raise RepairError("A concept-defining atom cannot be reclassified away from knowledge")
    result["source_order"] = list(dict.fromkeys(keymap.get(k, k) for k in order))
    for field in ("concepts", "formulas", "atom_concept_links", "concept_relations", "relations"):
        if field in result:
            result[field] = dedup(remap_keys(result[field], keymap))
    result["relations"] = [r for r in result.get("relations", []) if r.get("from_key") != r.get("to_key")]
    # Read all scoped Markdown references so the apply plan catches concurrent
    # edits even in a note whose link did not need changing during dry-run.
    organizer_files = {n["filename"] for n in result["nodes"] if n.get("layer") == "organizer"}
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        if relative in deleted or any(part.startswith(".boundary-repair") for part in path.relative_to(root).parts):
            continue
        original_text = read(relative)
        text = generated.get(relative, original_text.encode()).decode()
        text = rewrite_links(text, path, root, pathmap, titles, relative in organizer_files)
        # References in derived-card YAML use stable atom keys or root-relative
        # defining file paths, rather than Markdown links.
        fields, body = split_note(text)
        if fields.get("derived_from_key"):
            for old, new in keymap.items():
                fields["derived_from_key"] = fields["derived_from_key"].replace(json.dumps(old), json.dumps(new))
        for name in ("derived_from", "defined_in_file"):
            if name in fields:
                for old, new in pathmap.items():
                    fields[name] = fields[name].replace(json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False))
        for name in ("derived_from", "defined_in_title"):
            if name in fields:
                for old, new in keymap.items():
                    old_title = next(n.get("title", "") for n in manifest["nodes"] if n["key"] == old)
                    if fields[name] == name + ": " + json.dumps(old_title, ensure_ascii=False):
                        set_field(fields, name, nodes[new]["title"])
        if relative in organizer_files:
            node = next(n for n in result["nodes"] if n["filename"] == relative)
            if "children_count" in fields:
                set_field(fields, "children_count", len(node["children"]))
            if "direct_atom_count" in fields:
                set_field(fields, "direct_atom_count", sum(nodes[k].get("layer") == "atom" for k in node["children"]))
            def descendants(key: str) -> int:
                n = nodes[key]
                return 1 if n["layer"] == "atom" else sum(descendants(k) for k in n["children"])
            if "descendant_atom_count" in fields:
                set_field(fields, "descendant_atom_count", descendants(node["key"]))
        changed = render(fields, body)
        # Render only notes with a semantic/metadata change, preserving unrelated
        # formatting byte-for-byte throughout the book.
        if text != original_text or fields != split_note(original_text)[0]:
            generated[relative] = changed
    # Newly created category destinations do not occur in the original file scan.
    for relative, data in list(generated.items()):
        if relative in deleted:
            raise RepairError("A destination is also scheduled for deletion")
    for path in sorted(root.rglob("*.canvas")):
        relative = path.relative_to(root).as_posix()
        data = read(relative)
        canvas = json.loads(data)
        changed = False
        seen_files: dict[str, str] = {}
        canvas_id_map: dict[str, str] = {}
        survivor_files = {n["filename"] for n in manifest["nodes"] if keymap.get(n["key"]) == n["key"]}
        preferred_ids = {
            pathmap[n["file"]]: n["id"] for n in canvas.get("nodes", [])
            if n.get("type") == "file" and n.get("file") in survivor_files
        }
        new_nodes = []
        for node in canvas.get("nodes", []):
            old = node.get("file")
            if old in pathmap:
                node["file"] = pathmap[old]
                changed = True
            if node.get("type") == "file" and node.get("file") in set(pathmap.values()):
                file = node["file"]
                if file in preferred_ids and node["id"] != preferred_ids[file]:
                    canvas_id_map[node["id"]] = preferred_ids[file]
                    changed = True
                    continue
                if file in seen_files:
                    canvas_id_map[node["id"]] = seen_files[file]
                    changed = True
                    continue
                seen_files[file] = node["id"]
            if isinstance(node.get("text"), str):
                text = rewrite_links(node["text"], path, root, pathmap, titles)
                if text != node["text"]:
                    changed = True
                    node["text"] = text
            new_nodes.append(node)
        if changed:
            canvas["nodes"] = new_nodes
            edges = []
            edge_signatures = set()
            for edge in canvas.get("edges", []):
                for endpoint in ("fromNode", "toNode"):
                    edge[endpoint] = canvas_id_map.get(edge[endpoint], edge[endpoint])
                signature = json.dumps({k: v for k, v in edge.items() if k != "id"}, sort_keys=True)
                if edge["fromNode"] != edge["toNode"] and signature not in edge_signatures:
                    edges.append(edge)
                    edge_signatures.add(signature)
            canvas["edges"] = dedup(edges)
            generated[relative] = json_bytes(canvas)
    result["boundary_repair_review"] = {"kind": "legacy-boundary-review", "review_sha256": digest(review_path.read_bytes()), "reviewer": review["reviewer"], "merged_groups": sum(d.get("action") == "merge" for d in review["decisions"]), "removed_atom_keys": sorted(removed_keys), "blocked_decisions": [d for d in review["decisions"] if d.get("action") == "blocked"], "decisions": review["decisions"], "scope": "explicit-reviewed-decisions-only"}
    result["boundary_repair_review"]["resegmented_groups"] = sum(d.get("action") == "resegment" for d in review["decisions"])
    # Existing whole-book claims are not upgraded into a new semantic pass.
    result.setdefault("review", {})["boundary_integrity"] = "review_required" if result["boundary_repair_review"]["blocked_decisions"] else "reviewed-scoped-repairs"
    manifest_relative = manifest_path.relative_to(root).as_posix()
    observed[manifest_relative] = digest(original)
    generated[manifest_relative] = json_bytes(result)
    writes = []
    for relative, data in sorted(generated.items()):
        path = within(root, relative)
        old = path.read_bytes() if path.exists() else None
        if old == data:
            continue
        if old is not None:
            observed[relative] = digest(old)
        writes.append({"path": relative, "before_sha256": digest(old) if old is not None else None, "after_sha256": digest(data)})
    plan = {"schema_version": 1, "kind": "legacy-boundary-repair-plan", "book_root": str(root), "manifest_sha256": digest(original), "source_markdown": str(source_path), "source_markdown_sha256": digest(source_bytes), "review_sha256": digest(review_path.read_bytes()), "observed_files": observed, "writes": writes, "deletes": [{"path": relative, "before_sha256": observed[relative]} for relative in sorted(deleted)], "removed_atom_keys": sorted(removed_keys), "merged_groups": sum(d.get("action") == "merge" for d in review["decisions"])}
    plan["resegmented_groups"] = result["boundary_repair_review"]["resegmented_groups"]
    return plan, {w["path"]: generated[w["path"]] for w in writes}


def apply_plan(root: Path, plan: dict[str, Any], contents: dict[str, bytes], backup: Path) -> None:
    root = root.resolve()
    if backup.exists():
        raise RepairError("Backup destination already exists")
    for relative, expected in plan["observed_files"].items():
        path = within(root, relative)
        if not path.is_file() or digest(path.read_bytes()) != expected:
            raise RepairError(f"File changed since plan: {relative}")
    if digest(Path(plan["source_markdown"]).read_bytes()) != plan["source_markdown_sha256"]:
        raise RepairError("Source changed since plan")
    for write in plan["writes"]:
        if write["before_sha256"] is None and within(root, write["path"]).exists():
            raise RepairError(f"New destination appeared since plan: {write['path']}")
    backup.mkdir(parents=True)
    for item in [*plan["writes"], *plan["deletes"]]:
        path = within(root, item["path"])
        if path.is_file():
            target = backup / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
    (backup / "repair-plan.json").write_bytes(json_bytes(plan))
    staged = []
    changed: list[str] = []
    try:
        for relative, data in contents.items():
            target = within(root, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(prefix=".boundary-repair-", dir=target.parent)
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            staged.append((Path(name), target))
        for temporary, target in staged:
            os.replace(temporary, target)
            changed.append(target.relative_to(root).as_posix())
        for item in plan["deletes"]:
            within(root, item["path"]).unlink()
            changed.append(item["path"])
    except BaseException:
        for relative in reversed(changed):
            original = backup / relative
            target = within(root, relative)
            if original.is_file():
                target.write_bytes(original.read_bytes())
            elif target.exists():
                target.unlink()
        raise
    finally:
        for temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("--book-root", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    try:
        plan, contents = build_plan(args.book_root, args.manifest, args.review)
        if args.apply:
            if not args.backup:
                raise RepairError("--apply requires --backup")
            if load(args.plan) != plan:
                raise RepairError("Dry-run plan is stale; inspect a new dry-run before applying")
            apply_plan(args.book_root, plan, contents, args.backup)
        else:
            args.plan.parent.mkdir(parents=True, exist_ok=True)
            args.plan.write_bytes(json_bytes(plan))
        print(json.dumps({"status": "applied" if args.apply else "dry-run", "merged_groups": plan["merged_groups"], "resegmented_groups": plan["resegmented_groups"], "writes": len(plan["writes"]), "deletes": len(plan["deletes"]), "plan": str(args.plan)}, ensure_ascii=False))
        return 0
    except (RepairError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
