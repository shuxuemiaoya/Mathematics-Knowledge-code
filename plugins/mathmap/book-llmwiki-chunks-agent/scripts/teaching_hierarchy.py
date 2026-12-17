"""Mechanical checks of the LLM-authored teaching hierarchy, not semantic splitting."""
def validate_teaching_hierarchy(layouts, atoms, errors):
    by_id = {a["canonical_local_id"]: a for a in atoms}
    for key, blocks in layouts.items():
        section = ""
        level = 1
        for block in blocks:
            if block["type"] == "heading":
                new_level = block["level"]
                if new_level > level + 1:
                    errors.append({"gate": "teaching_hierarchy", "local_id": key, "detail": "heading_level_jump"})
                level = new_level
                if level == 2:
                    section = block["text"]
            elif by_id.get(block["local_id"], {}).get("kind") == "knowledge":
                if section != "知识讲解" or level < 3:
                    errors.append({"gate": "teaching_hierarchy", "local_id": key,
                                   "detail": "knowledge_requires_teaching_section_and_nested_topic"})
