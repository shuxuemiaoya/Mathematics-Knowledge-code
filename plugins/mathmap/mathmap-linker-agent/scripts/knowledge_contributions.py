"""Hash-bound, replayable contributions above a preserved knowledge baseline.

The immutable base remains verifiable against its original refinement review.
Every rendered byte is also checked: managed contributions are never ignored by
hash validation and manual edits cannot be swallowed by stripping a marker.
"""
from __future__ import annotations

import json
from pathlib import Path

from mathmap_registry import sha256_bytes, sha256_text
from source_inventory import local_path

STATE = ".mathmap-linker/knowledge-contributions.json"


def render(page):
    text = page["base"]
    if sha256_text(text) != page["base_sha256"]:
        raise ValueError("知识贡献的原审核正文哈希不一致")
    patches = page.get("base_patches", [])
    previous = len(text)
    for patch in sorted(patches, key=lambda item: item["start"], reverse=True):
        start, end = patch["start"], patch["end"]
        if (not 0 <= start < end <= previous or
                sha256_text(text[start:end]) != patch["sha256"] or
                not isinstance(patch.get("replacement"), str) or not patch.get("reason")):
            raise ValueError("共享知识的路径修补缺少原文哈希或范围无效")
        text = text[:start] + patch["replacement"] + text[end:]
        previous = start
    redirects = page.get('reference_redirects')
    if redirects:
        from book_organization import rewrite
        text = rewrite(text, page['reference_owner'], redirects)
    for sid, item in sorted(page["contributions"].items()):
        content = item["markdown"]
        if sha256_text(content) != item["sha256"]:
            raise ValueError("知识贡献正文哈希不一致")
        if redirects:
            content = rewrite(content, page['reference_owner'], redirects)
        text = text.rstrip() + f"\n\n<!-- BEGIN mathmap-knowledge-contribution:{sid} -->\n" + content + f"\n<!-- END mathmap-knowledge-contribution:{sid} -->\n"
    return text.encode()


def load(vault, output="Mathmap"):
    vault = Path(vault)
    path = local_path(vault, f"{output}/{STATE}")
    if not path.is_file():
        return {"version": 1, "pages": {}}
    raw = path.read_bytes()
    state = json.loads(local_path(vault, f"{output}/.mathmap-linker/import-registry.json").read_bytes())
    if sha256_bytes(raw) != state["files"].get(f"{output}/{STATE}"):
        raise ValueError("知识贡献登记表未知或经过手工修改")
    data = json.loads(raw)
    if data.get("version") != 1:
        raise ValueError("未知知识贡献格式")
    return data


def verified_base(vault, output, destination, raw, data=None):
    if (Path(vault) / output / ".mathmap-linker/source-explanations.json").is_file():
        from explanation_projection import consumer_baseline, registered_catalog
        raw = consumer_baseline(vault, output, destination, raw, registered_catalog(vault, output))
    data = data if data is not None else load(vault, output)
    page = data["pages"].get(destination)
    if page is None:
        return raw
    if raw != render(page) or sha256_bytes(raw) != page["rendered_sha256"]:
        raise ValueError("知识正文或受管贡献经过手工修改: " + destination)
    return page["base"].encode()


def replay_output(vault, output, destination, base, data):
    page = data["pages"].get(destination)
    if page is None:
        return base
    actual = local_path(vault, destination).read_bytes()
    verified_base(vault, output, destination, actual, data)
    if base != page["base"].encode():
        raise ValueError("共享知识原审核正文变化，需要专项审核迁移: " + destination)
    return render(page)
