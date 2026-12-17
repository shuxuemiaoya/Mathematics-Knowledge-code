"""Project reviewed physics card relationships onto the source lesson and section Canvases."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from subject_profiles import subject_profile


def _id(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:16]


def add_physics_references(data: dict, report: dict) -> int:
    atoms = {a["local_id"]: a for a in report["atoms"]}
    paths = {str(Path(a["path"]).with_suffix("")): aid for aid, a in atoms.items()}
    nodes = data["nodes"]
    placed = {}
    for node in nodes:
        links = re.findall(r"\[\[([^\]|#]+)", node.get("text", ""))
        for target in (node.get("file", ""), node.get("mathmap_file", ""), *links):
            atom_id = paths.get(target.removeprefix("./").removesuffix(".md"))
            if atom_id:
                placed.setdefault(atom_id, node["id"])

    cards = report.get("physics_review", {}).get("cards", [])
    local_cards = {c["local_id"] for c in cards if c["knowledge_local_id"] in placed}
    if not local_cards:
        return 0

    rules = subject_profile("physics")["relations"]
    allowed = {"experiment", "model"}
    related = local_cards | {
        endpoint for edge in report["relations"]
        if edge["type"] in rules or edge["type"] == "derives"
        if local_cards.intersection((edge["from_local_id"], edge["to_local_id"]))
        for endpoint in (edge["from_local_id"], edge["to_local_id"])
        if atoms.get(endpoint, {}).get("kind") in allowed
    }

    x = max((n["x"] + n["width"] for n in nodes), default=0) + 180
    changed = 0
    labels = {"experiment": ("实验", "5"), "model": ("模型", "2")}
    for row, aid in enumerate(sorted(related - placed.keys(), key=lambda key: (atoms[key]["kind"], atoms[key]["title"]))):
        atom = atoms[aid]
        label, color = labels[atom["kind"]]
        node_id = _id("physics-reference", aid)
        target = atom["path"].removesuffix(".md")
        lines = [f"**{label}**", f"[[{target}|{atom['title']}]]"]
        for relation in report["relations"]:
            destination = atoms.get(relation["to_local_id"], {})
            if relation["from_local_id"] == aid and destination.get("kind") == "concept_formula":
                name = rules[relation["type"]]["label"] if relation["type"] in rules else "推导"
                lines.append(f"{name} [[{destination['path'].removesuffix('.md')}|{destination['title']}]]")
        nodes.append({"id": node_id, "type": "text", "text": "\n".join(lines),
                      "x": x, "y": row * 158, "width": 320, "height": 120, "color": color})
        placed[aid] = node_id
        changed += 1

    edge_ids = {edge["id"] for edge in data["edges"]}
    nodes_by_id = {node["id"]: node for node in nodes}
    for relation in report["relations"]:
        source, target = relation["from_local_id"], relation["to_local_id"]
        kind = relation["type"]
        if source not in placed or target not in placed or placed[source] == placed[target] or not local_cards.intersection((source, target)):
            continue
        if kind not in rules and kind != "derives":
            continue
        source_node, target_node = nodes_by_id[placed[source]], nodes_by_id[placed[target]]
        edge_id = _id("physics-edge", kind, source, target)
        if edge_id in edge_ids:
            continue
        label = rules[kind]["label"] if kind in rules else "推导"
        left, right = ("right", "left") if source_node["x"] < target_node["x"] else ("left", "right")
        if source_node["x"] == target_node["x"]:
            left, right = ("bottom", "top") if source_node["y"] < target_node["y"] else ("top", "bottom")
        data["edges"].append({"id": edge_id, "fromNode": placed[source], "fromSide": left,
                              "toNode": placed[target], "toSide": right, "label": label, "color": "5"})
        edge_ids.add(edge_id)
        changed += 1
    return changed
