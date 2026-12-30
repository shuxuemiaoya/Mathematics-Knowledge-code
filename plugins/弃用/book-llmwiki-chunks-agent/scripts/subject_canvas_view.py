"""Attach profile-defined atom references inside existing knowledge cards."""
from pathlib import Path
import re
from subject_review import review_payload
from subject_profiles import subject_profile, artifact_subject


def add_subject_references(data, report):
    if not review_payload(report).get("cards"):
        return 0
    kinds = subject_profile(artifact_subject(report["book"])).get("derived_atoms", {})
    atoms = {a["local_id"]: a for a in report["atoms"]}
    paths = {str(Path(a["path"]).with_suffix("")): a["local_id"] for a in report["atoms"]}
    changed = 0
    for node in data["nodes"]:
        text = node.get("text", "")
        parents = {paths.get(p.removesuffix(".md")) for p in re.findall(r"\[\[([^\]|#]+)", text)}
        for card in review_payload(report).get("cards", []):
            if card["knowledge_local_id"] not in parents:
                continue
            atom = atoms[card["local_id"]]
            link = f"[[{atom['path'].removesuffix('.md')}|{kinds[card['kind']]['directory']}：{atom['title']}]]"
            if link not in text:
                text += "\n" + link
                changed += 1
        if "text" in node:
            node["text"] = text
    return changed
