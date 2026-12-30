#!/usr/bin/env python3
"""Publish one reviewed focus and the directly supported extractions for each finished article."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy

from concept_extraction import (CONCEPT_FOLDERS, DANGLING_REF_RE, FRONTMATTER_RE, INVALID_FILENAME_RE,
                                _atom_metadata, _atom_path, _resolve_concept, plan_concepts, validate_katex)
from link_to_mathmap import _atomic_write_bytes
from mathmap_registry import sha256_text
from source_inventory import local_path


REVIEW_DIR = ".mathmap-linker/article-reviews"
ARTICLE_TAIL = re.compile(r"(?:^<!-- BEGIN mathmap-knowledge-contribution:|^## (?:相关原子|相关知识点|所属组织|题型训练(?: · .+)?)\s*$)", re.M)
NON_CONTENT_LINE = re.compile(r"^\s*(?:#{1,6}\s.*|!?\[\[[^\n]*\]\]|!?\[[^\n]*\]\([^\n]*\))\s*$")


def article_body(markdown: str) -> str:
    front = FRONTMATTER_RE.match(markdown)
    body = markdown[front.end():] if front else markdown
    return ARTICLE_TAIL.split(body, maxsplit=1)[0].strip()


def has_teaching_text(body: str) -> bool:
    visible = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    return any(line.strip() and not NON_CONTENT_LINE.fullmatch(line) for line in visible.splitlines())


def _article(vault: Path, output: str, relative: str) -> tuple[dict, str]:
    path = _atom_path(vault, local_path(vault, f"{output}/知识点"), relative)
    text = path.read_text(encoding="utf-8")
    return _atom_metadata(text, relative, "knowledge", "K"), article_body(text)


def _check_excerpt(excerpt: str, body: str, relative: str) -> None:
    if (not isinstance(excerpt, str) or not excerpt.strip() or excerpt != excerpt.strip()
            or not has_teaching_text(excerpt) or excerpt not in body):
        raise ValueError(f"Evidence must be quoted from the article body: {relative}")


def _focus_text(value: str, relative: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"A reviewed focus is required: {relative}")
    text = value.strip()
    formula = re.fullmatch(r"\$\$(?:(?!\$\$)[\s\S])+\$\$", text)
    is_single_line = "\n" not in text and not re.match(r"(?:#|[-*+]\s|> |\d+\.\s)", text)
    if (not (formula or is_single_line) or DANGLING_REF_RE.search(text)
            or validate_katex(text) or re.search(r"!?\[\[|\]\(", text)):
        raise ValueError(f"Focus must be one short phrase, sentence or formula: {relative}")
    return text


def _record_path(vault: Path, output: str, kid: str) -> Path:
    return local_path(vault, f"{output}/{REVIEW_DIR}/{kid}.json")


def _read_record(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def knowledge_reviewed_summary(vault: Path, relative: str, output: str = "Mathmap") -> dict:
    """Return the article's focus and directly supported entries for a Canvas reader."""
    vault = Path(vault).resolve()
    knowledge, body = _article(vault, output, relative)
    result = {"id": knowledge["id"], "focus": None, "concepts": []}
    if not has_teaching_text(body):
        return {**result, "status": "needs-body"}
    record = _read_record(_record_path(vault, output, knowledge["id"]))
    if record is None:
        return {**result, "status": "pending"}
    if record["knowledge_id"] != knowledge["id"] or record["article_sha256"] != sha256_text(body):
        return {**result, "status": "stale"}

    cdir = local_path(vault, f"{output}/概念或公式")
    if not record.get("focus") and _summary_policy.enabled(vault):
        concepts = [{**_resolve_concept(vault, cdir, row), "category": row["category"]} for row in record["concepts"]]
        return {**result, "status": "reviewed", "concepts": concepts}
    focus = record["focus"]
    path = _atom_path(vault, cdir / "重点", focus["path"])
    text = path.read_text(encoding="utf-8")
    if (_atom_metadata(text, focus["path"], "focus", "H")["id"] != focus["id"]
            or sha256_text(article_body(text)) != focus["body_sha256"]):
        return {**result, "status": "stale"}
    concepts = [{**_resolve_concept(vault, cdir, row), "category": row["category"]} for row in record["concepts"]]
    return {**result, "status": "reviewed", "focus": {key: focus[key] for key in ("id", "title", "path")},
            "concepts": concepts}


def finalize(vault: Path, reviews: list[dict], *, output: str = "Mathmap", apply: bool = False) -> dict:
    vault = Path(vault).resolve()
    entries = []
    notes = {}
    article_hashes = {}
    focus_writes = {}
    record_writes = {}
    used_ids = set()
    for review in reviews:
        relative = review["kp_file"]
        knowledge, body = _article(vault, output, relative)
        kid = knowledge["id"]
        if kid in used_ids:
            raise ValueError(f"One review and one focus are allowed per article: {relative}")
        used_ids.add(kid)
        if not has_teaching_text(body):
            raise ValueError(f"Article has no teaching body: {relative}")
        article_hash = sha256_text(body)
        if review.get("article_sha256") != article_hash:
            raise ValueError(f"Article changed since review: {relative}")
        article_hashes[relative] = article_hash
        focus = None
        record_path = _record_path(vault, output, kid)
        if not _summary_policy.enabled(vault):
            focus_review = review["focus"]
            _check_excerpt(focus_review.get("excerpt"), body, relative)
            focus_text = _focus_text(focus_review.get("text"), relative)
            name = focus_review.get("filename", Path(relative).stem.removeprefix("知识点-"))
            if not isinstance(name, str) or not name.strip() or INVALID_FILENAME_RE.search(name) or "\n" in name:
                raise ValueError(f"Invalid focus name: {relative}")
            focus_rel = f"{output}/概念或公式/重点/重点-{name}.md"
            focus_path = local_path(vault, focus_rel)
            if focus_path in focus_writes:
                raise ValueError(f"Focus filename collision: {focus_rel}")
            focus_id = "H" + kid[1:]
            focus = {"id": focus_id, "title": knowledge["title"], "path": focus_rel,
                     "excerpt": focus_review["excerpt"], "body_sha256": sha256_text(focus_text)}
            record_path = _record_path(vault, output, kid)
            old_record = _read_record(record_path)
            if old_record and old_record["focus"]["path"] != focus_rel:
                raise ValueError(f"Existing focus requires a reviewed rename: {focus_rel}")
            props = {"id": focus_id, "kind": "focus", "title": knowledge["title"],
                     "knowledge_id": kid, "知识点": f"[[{relative}]]"}
            front = "---\n" + "\n".join(f"{k}: {json.dumps(value, ensure_ascii=False)}" for k, value in props.items()) + "\n---\n\n"
            original = focus_path.read_text(encoding="utf-8") if focus_path.is_file() else None
            if original is not None and original != front + focus_text + "\n":
                owner = _atom_metadata(original, focus_rel, "focus", "H")
                if (not old_record or owner["id"] != focus_id
                        or sha256_text(article_body(original)) != old_record["focus"]["body_sha256"]):
                    raise ValueError(f"Focus already exists with unreviewed content: {focus_rel}")
                front = FRONTMATTER_RE.match(original).group(0) + "\n"
            focus_writes[focus_path] = (front + focus_text + "\n").encode("utf-8")

        decisions = {}
        for extraction in review["concepts"]:
            title, category = extraction["title"], extraction["category"]
            if category not in CONCEPT_FOLDERS or not title.strip() or title in decisions:
                raise ValueError(f"Invalid or duplicate extraction: {relative} / {title}")
            _check_excerpt(extraction.get("excerpt"), body, relative)
            decisions[title] = {"category": category, "excerpt": extraction["excerpt"]}
            entries.append({**extraction, "kp_file": relative})
        notes[relative] = (record_path, focus, decisions)

    concept_writes = {}
    planned = {}
    if entries:
        planned, concept_writes = plan_concepts(vault, entries, output, link_knowledge=False, write_ownership=False)
    results = {}
    for relative, (record_path, focus, decisions) in notes.items():
        c_entries = planned.get("knowledge_concepts", {}).get(relative, {}).get("concepts", [])
        record = {"knowledge_id": record_path.stem, "article_sha256": article_hashes[relative], "focus": focus,
                  "concepts": [{**c, **decisions[c["title"]]} for c in c_entries]}
        if focus is None:
            record.pop("focus")
            old = _read_record(record_path) or {}
            record.update({key: old[key] for key in ("summary_paths", "focus") if key in old})
        record_writes[record_path] = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        results[relative] = record

    writes = {**concept_writes, **focus_writes, **record_writes}
    baseline = {path: path.read_bytes() if path.is_file() else None for path in writes}
    changes = {path: data for path, data in writes.items() if baseline[path] != data}
    if apply:
        for relative, expected in article_hashes.items():
            if sha256_text(_article(vault, output, relative)[1]) != expected:
                raise ValueError(f"Article changed during preflight: {relative}")
        for path in changes:
            if (path.read_bytes() if path.is_file() else None) != baseline[path]:
                raise ValueError(f"Output changed during preflight: {path}")
        for path, data in changes.items():
            _atomic_write_bytes(path, data)
    return {"reviewed": len(results), "changed_paths": [p.relative_to(vault).as_posix() for p in changes],
            "applied": apply, "articles": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("apply-review", "lookup", "audit", "read"):
        command = commands.add_parser(name)
        command.add_argument("vault", type=Path)
        command.add_argument("--output", default="Mathmap")
        if name == "apply-review":
            command.add_argument("review", type=Path)
            command.add_argument("--apply", action="store_true")
        elif name in {"lookup", "read"}:
            command.add_argument("articles", nargs="+")
    args = parser.parse_args()
    vault = args.vault.resolve()
    if args.command == "apply-review":
        result = finalize(vault, json.loads(args.review.read_text(encoding="utf-8")), output=args.output, apply=args.apply)
    elif args.command == "read":
        result = {}
        for relative in args.articles:
            article, body = _article(vault, args.output, relative)
            result[relative] = {**article, "article_sha256": sha256_text(body), "body": body}
    elif args.command == "lookup":
        result = {path: knowledge_reviewed_summary(vault, path, args.output) for path in args.articles}
    else:
        kdir = local_path(vault, f"{args.output}/知识点")
        result = {"reviewed": 0, "pending": [], "needs-body": [], "stale": [], "invalid": {}}
        for path in sorted(kdir.glob("*.md")):
            relative = path.relative_to(vault).as_posix()
            try:
                summary = knowledge_reviewed_summary(vault, relative, args.output)
            except (ValueError, OSError, KeyError) as error:
                result["invalid"][relative] = str(error)
                continue
            status = summary["status"]
            if status == "reviewed":
                result[status] += 1
            else:
                result[status].append(relative)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
