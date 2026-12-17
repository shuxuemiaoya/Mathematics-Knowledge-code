"""Source-specific navigation metadata and intact textbook exercise pages."""
from __future__ import annotations

import json
import posixpath
import re
from urllib.parse import quote, unquote

from integrate_sources import PROTECTED_RE, _markdown_destination
from refine_knowledge import property_set


SECTIONS = re.compile(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |^<!-- BEGIN |\Z)")
MEMBERSHIP = {"所属组织", "相关练习组织（范围关联）"}
OTHER_VIEWS = {"同一组织的其他视图", "同一章节的其他视图"}
LINK_RE = re.compile(r"(!?\[(?:\\.|[^\]\\\n])*\]\()(<[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)(\))")


def map_links(text, callback):
    # Parse complete links before their inline-math labels. Links whose opening
    # token is inside code, math or YAML remain literal content.
    protected = [(m.start(), m.end()) for m in PROTECTED_RE.finditer(text)
                 if not (m[0].startswith('$') and not m[0].startswith('$$') and '\n' in m[0])]
    for match in reversed(list(LINK_RE.finditer(text))):
        if not any(start <= match.start() < end for start, end in protected):
            text = text[:match.start()] + callback(match) + text[match.end():]
    return text


def props(text):
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    result = {}
    if match:
        for name, raw in re.findall(r"^([^\s:]+):[ \t]*(.*)$", match[1], re.M):
            try:
                result[name] = json.loads(raw)
            except ValueError:
                result[name] = raw.strip()
    return result


def target_path(owner, raw):
    raw = unquote(raw.strip().strip("<>"))
    if re.match(r"^[A-Za-z]+:", raw) or raw.startswith("#"):
        return None
    # Existing vault-root links must not acquire a second Mathmap prefix.
    return posixpath.normpath(raw if raw.startswith("Mathmap/") else posixpath.join(posixpath.dirname(owner), raw))


def embed(owner, target):
    return "![](" + quote(posixpath.relpath(target, posixpath.dirname(owner)), safe="/.-_#") + ")"


def metadata_navigation(text, owner):
    """Move only named navigation blocks; retain all other bytes and sections."""
    attributes, edits = {}, []
    for match in SECTIONS.finditer(text):
        heading = match[1].strip()
        if heading not in MEMBERSHIP:
            continue
        values = []
        for line in match[2].splitlines():
            if not line.strip():
                continue
            links = list(LINK_RE.finditer(line))
            if len(links) != 1 or not line.strip().startswith("- ["):
                raise ValueError("Navigation has custom text; reconcile explicitly: " + owner)
            raw, _ = _markdown_destination(links[0][2])
            target = target_path(owner, raw)
            values.append("[[" + target + "]]" if target else line.removeprefix("- "))
        current = props(text).get(heading, [])
        if not isinstance(current, list):
            raise ValueError("Existing organization property requires reconciliation: " + owner)
        attributes[heading] = list(dict.fromkeys(current + values))
        edits.append((match.start(), match.end()))
    for start, end in reversed(edits):
        text = text[:start] + text[end:]
    for name, values in attributes.items():
        text = property_set(text, name, values)
    return text.rstrip('\r\n') + '\n' if attributes else text


def clean_type_page(text, owner, questions):
    original = text
    text = metadata_navigation(text, owner)
    for match in reversed(list(SECTIONS.finditer(text))):
        if match[1].strip() in OTHER_VIEWS:
            text = text[:match.start()] + text[match.end():]
    text = re.sub(r"(?m)^上级[：:].*(?:\n|$)", "", text)

    def replace(match):
        raw, _ = _markdown_destination(match[2])
        target = target_path(owner, raw)
        if target in questions:
            return embed(owner, target)
        return match[0]

    text = map_links(text, replace)
    text = re.sub(r"(?m)^- (!\[\]\([^\n]+\))$", r"\1", text)
    return text.rstrip('\r\n') + '\n' if text != original else text


def exercise_roots(nodes):
    """Select complete source organizers, never infer a new exercise boundary."""
    cache = {}

    def kinds(key):
        if key in cache:
            return cache[key]
        node = nodes[key]
        if node["layer"] != "organizer":
            result = {node.get("category", "unknown")}
        else:
            result = set().union(*(kinds(k) for k in node.get("children", [])))
        cache[key] = result
        return result

    pure = {key for key, node in nodes.items() if node["layer"] == "organizer" and kinds(key) == {"exercise"}}
    roots = {key for key in pure if nodes[key].get("parent_key") not in pure}
    return roots, pure


def render_source_page(owner, text, nodes, question_files, organizer_paths, other_files=None):
    """Keep source prose/headings/order, replacing only already mapped links."""
    filenames = {node["filename"] for node in nodes.values()}

    def source_file(raw):
        raw = unquote(raw).partition("#")[0]
        if raw in filenames:
            return raw
        matches = [f for f in filenames if raw.endswith("/" + f)]
        if len(matches) == 1:
            return matches[0]
        base = posixpath.normpath(posixpath.join(posixpath.dirname(owner["source_file"]), raw))
        return base if base in filenames else None

    def replace(match):
        raw, _ = _markdown_destination(match[2])
        filename = source_file(raw)
        if filename in question_files:
            return "\n\n".join(embed(owner["destination"], p) for p in question_files[filename])
        if filename in organizer_paths:
            return embed(owner["destination"], organizer_paths[filename])
        if filename in (other_files or {}):
            return "\n\n".join(embed(owner["destination"], p) for p in other_files[filename])
        raise ValueError("Source exercise page has an unmapped target: " + str(raw))

    return map_links(text, replace)
