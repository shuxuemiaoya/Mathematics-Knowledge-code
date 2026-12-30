"""Hash-bound, source-scoped active lesson and exposition-view inventory."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from canvas_core import category_of, extract_canvas_links, get_yaml_map, is_kp_category


def canonical_node_sha256(node):
    """Bind every node field; proofs live outside Canvas, so there is no self-reference."""
    return hashlib.sha256(json.dumps(node, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _validate_reference_node(index, canvas_abs, node, entry):
    if canonical_node_sha256(node) != entry.get("node_sha256"):
        raise ValueError("Reviewed manual reference node hash changed: " + str(node.get("id")))
    if node.get("type") not in ("text", "file"):
        raise ValueError("Manual reference must be a text/file node")
    refs = extract_canvas_links({"nodes": [node]})
    if not refs:
        raise ValueError("Manual reference has no explicit C/H links")
    for _, ref in refs:
        res = index.resolve_link(canvas_abs, ref)
        rel = res.rel_to_mathmap
        if res.status != "md" or not rel or category_of(rel) != "概念或公式":
            raise ValueError("Manual reference target must be an existing C/H atom: " + ref.raw)
        atom = get_yaml_map((index.mathmap_root / rel).read_text(encoding="utf-8"))
        aid = atom.get("id", "")
        if (not isinstance(aid, str) or not re.fullmatch(r"[CH][A-Za-z0-9]+", aid)
                or index.rel_to_id.get(rel) != aid or index.id_to_rel.get(aid) != rel
                or atom.get("kind") not in ("concept_formula", "focus")
                or (aid.startswith("H") != (atom.get("kind") == "focus"))):
            raise ValueError("Manual reference target lacks a unique valid C/H identity: " + rel)
        if res.anchor and res.anchor not in index.get_headings(rel):
            raise ValueError("Manual reference target anchor is missing: " + ref.raw)
    # Old mathmap_file/mathmap_atom_id fields are opaque preserved data, never identity authority.
    # The explicit links and target YAML/ID index above are the only accepted target evidence.


def validate_manual_reference_nodes(index, system_name, manifest):
    """Validate exact L3/L4 legacy exceptions; this grants preservation only, never deletion."""
    if manifest is None:
        return {}
    entries = manifest.get("manual_reference_nodes", [])
    if not isinstance(entries, list):
        raise ValueError("manual_reference_nodes must be a list")
    index.load_atom_ids()
    result = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Manual reference proof must be an object")
        raw = entry.get("canvas_path")
        if not isinstance(raw, str) or Path(raw).is_absolute():
            raise ValueError("Manual reference Canvas paths must be vault-relative")
        path = (index.vault / raw).resolve()
        try:
            rel = path.relative_to(index.mathmap_root).as_posix()
        except ValueError:
            raise ValueError("Manual reference Canvas escapes the source scope")
        parts = Path(rel).parts
        if (len(parts) < 4 or parts[0] != "canvas" or parts[1] not in ("三层", "四层")
                or parts[2] != system_name or "来源图谱" in parts or path.suffix != ".canvas"
                or not path.is_file() or raw != path.relative_to(index.vault).as_posix()):
            raise ValueError("Manual reference Canvas must be in exact source L3/L4 scope: " + raw)
        nid = entry.get("node_id")
        if (not isinstance(nid, str) or not nid or entry.get("action") != "preserve-reference"
                or entry.get("review_method") != "llm" or not isinstance(entry.get("reason"), str)
                or not entry["reason"].strip() or not isinstance(entry.get("node_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["node_sha256"])):
            raise ValueError("Manual reference needs an explicit LLM preservation proof")
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("mathmap", {})
        if isinstance(meta, dict) and (meta.get("level", parts[1]) != parts[1]
                or meta.get("source_id", manifest["source_id"]) != manifest["source_id"]):
            raise ValueError("Manual reference Canvas identity differs from its source scope")
        nodes = [n for n in data.get("nodes", []) if n.get("id") == nid]
        if len(nodes) != 1 or nid in result.get(rel, {}):
            raise ValueError("Manual reference node must exist exactly once without duplicate proofs")
        _validate_reference_node(index, path, nodes[0], entry)
        result.setdefault(rel, {})[nid] = dict(entry)
    return result


def reviewed_manual_references(index, canvas_abs, data):
    """Recheck the full node at each updater/auditor boundary, including proposed payloads."""
    rel = canvas_abs.resolve().relative_to(index.mathmap_root).as_posix()
    entries = getattr(index, "manual_reference_nodes", {}).get(rel, {})
    for nid, entry in entries.items():
        nodes = [n for n in data.get("nodes", []) if n.get("id") == nid]
        if len(nodes) != 1:
            raise ValueError("Reviewed manual reference node is missing or duplicated: " + nid)
        _validate_reference_node(index, canvas_abs, nodes[0], entry)
    return entries


def validate_active_lesson_manifest(index, system_name, manifest):
    index.manual_reference_nodes = {}
    if manifest is None:
        return None, {}
    if (manifest.get("schema_version") != "curator-active-lessons/v1"
            or manifest.get("system_name") != system_name or not manifest.get("source_id")
            or not isinstance(manifest.get("lessons"), list) or not manifest["lessons"]):
        raise ValueError("Missing or mismatched active lesson manifest")
    source = manifest["source_id"]
    root = (index.mathmap_root / "知识串联" / system_name).resolve()
    allowed, views = set(), {}
    def read(entry, role):
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or Path(raw_path).is_absolute():
            raise ValueError("Manifest paths must be vault-relative")
        path = (index.vault / raw_path).resolve()
        if not path.is_relative_to(root) or path.suffix != ".md" or not path.is_file():
            raise ValueError("Active lesson/view escapes the source scope or is missing: " + raw_path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
            raise ValueError("Active lesson/view hash changed: " + raw_path)
        yaml = get_yaml_map(path.read_text(encoding="utf-8"))
        if yaml.get("organizer_role") != role or yaml.get("source_id") != source:
            raise ValueError("Active lesson/view role or source identity differs: " + raw_path)
        return path, yaml
    for entry in manifest["lessons"]:
        path, yaml = read(entry, "lesson-unit")
        if path in allowed:
            raise ValueError("Duplicate active lesson path")
        allowed.add(path)
    index.load_atom_ids()
    for entry in manifest.get("exposition_views", []):
        path, yaml = read(entry, "source-exposition-view")
        kid = entry.get("knowledge_id")
        rel = index.id_to_rel.get(kid)
        declared = yaml.get("knowledge_id") or yaml.get("knowledge_ids")
        declared = declared if isinstance(declared, list) else [declared]
        if not rel or not is_kp_category(category_of(rel)) or kid not in declared:
            raise ValueError("Exposition view has no unique matching global knowledge identity")
        vrel = path.relative_to(index.mathmap_root).as_posix()
        if vrel in views:
            raise ValueError("Duplicate exposition view path")
        views[vrel] = rel
    index.manual_reference_nodes = validate_manual_reference_nodes(index, system_name, manifest)
    return allowed, views
