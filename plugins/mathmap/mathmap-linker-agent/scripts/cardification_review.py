"""Shared interpretation of v2 packages, including pre-knowledge_role checklists."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path


def remap_wikilinks(text, paths):
    """Only package-local links change. A qualified [[Mathmap/知识点/...]] is already global."""
    def rewrite(m):
        target = m.group(1)
        return "[[" + paths.get(target, target)
    return re.sub(r"\[\[([^|#\]\n]+)(?=[|#\]])", rewrite, text)


def knowledge_role(manifest):
    role = str(manifest.get("knowledge_role") or "").strip().lower()
    book_type = (manifest.get("book_profile") or {}).get("book_type")
    if book_type == "summary-checklist" and role not in {"", "summary"}:
        raise ValueError("Conflicting summary-checklist knowledge_role")
    if role in {"explanatory", "summary", "none"}:
        return role
    if book_type in {"summary-checklist", "workbook-hybrid"}:
        return "summary"
    return "none" if book_type == "exercise-exam" else "explanatory"


def is_knowledge(card):
    return card["kind"] in {"knowledge", "summary_knowledge"} or Path(card["rel_path"]).parts[0] in {
        "知识点", "讲解性知识点", "总结性知识点",
    }


def package_sha256(book):
    """Hash the actual import inputs, including old packages without a PDF hash."""
    book = Path(book).resolve()
    files = [book / "_cardification/cardification-manifest.json", book / "_cardification/cardification-report.md"]
    work = book / "_cardification"
    for folder in ("jobs", "windows", "semantic-jobs", "decisions"):
        files.extend((work / folder).glob("*.json"))
    if (work / "pages-index.json").is_file():
        files.append(work / "pages-index.json")
    for child in book.iterdir():
        if child.name.startswith((".", "_")):
            continue
        if child.is_dir():
            files.extend(p for p in child.rglob("*") if p.is_file() and not p.name.startswith("."))
        elif child.suffix == ".md":
            files.append(child)
    digest = hashlib.sha256()
    for path in sorted(files):
        if not path.resolve().is_relative_to(book):
            raise ValueError(f"Package path escapes book: {path}")
        digest.update(path.relative_to(book).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def stub_path(entry, title, exp_dir):
    from common import sanitize_filename, strip_known_prefix
    name = sanitize_filename(strip_known_prefix(str(entry.get("stub_title") or title),
                                                ("知识点-", "讲解-", "总结-")), max_len=72)
    return f"{exp_dir}/知识点-{name}.md"


def reviewed_summaries(data, manifest, root, exp_dir, package_hash):
    """Require one explicit, usable disposition per summary. Scores are only suggestions."""
    from curator_core import get_yaml_map
    if not isinstance(data, dict) or data.get("status") != "approved":
        raise ValueError("Missing approved summary alignment review")
    for key in ("book_title", "source_label"):
        if data.get(key) and data[key] != manifest.get(key):
            raise ValueError(f"Alignment review belongs to another source: {key}")
    if data.get("package_sha256", package_hash) != package_hash:
        raise ValueError("Summary package changed since alignment review")
    cards = {str(c["id"]): c for c in manifest["cards"] if is_knowledge(c)}
    if len(cards) != sum(is_knowledge(c) for c in manifest["cards"]):
        raise ValueError("Duplicate local summary ID in package")
    result = {}
    for entry in data.get("entries") or []:
        key = entry.get("local_id") if isinstance(entry, dict) else None
        if key not in cards or key in result:
            raise ValueError(f"Duplicate or unknown summary ID: {key}")
        if entry.get("src_rel", cards[key]["rel_path"]) != cards[key]["rel_path"]:
            raise ValueError(f"Wrong source card for {key}")
        action = entry.get("decision")
        disposition = entry.get("disposition")
        if action == "MISSING_EXPLANATORY_K":
            action = disposition
        if action not in {"MATCHED", "ATTACH_PARENT_K", "CREATE_STUB_K", "DEFER_HOLD_OUT"} or (
                disposition and disposition != action):
            raise ValueError(f"Unresolved or conflicting summary decision: {key}")
        targets = entry.get("targets", [])
        if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
            raise ValueError(f"Invalid target list: {key}")
        targets = [t.removeprefix(root.name + "/") for t in targets]
        if bool(targets) != (action in {"MATCHED", "ATTACH_PARENT_K"}):
            raise ValueError(f"Targets inconsistent with {action}: {key}")
        for rel in targets:
            path = root / rel
            if (Path(rel).parent != Path(exp_dir) or path.suffix != ".md" or not path.is_file()
                    or path.resolve().parent != (root / exp_dir).resolve()
                    or not path.resolve().is_relative_to(root.resolve())):
                raise ValueError(f"Missing or noncanonical K target: {rel}")
            fields = get_yaml_map(path.read_text(encoding="utf-8"))
            if fields.get("kind") != "knowledge" or not str(fields.get("id", "")).startswith("K"):
                raise ValueError(f"Target is not explanatory K: {rel}")
        result[key] = {**entry, "decision": action, "targets": targets}
    if cards.keys() != result.keys():
        raise ValueError(f"Missing summary decisions: {sorted(cards.keys() - result.keys())[:10]}")
    return result
