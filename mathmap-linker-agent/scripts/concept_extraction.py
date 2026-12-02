#!/usr/bin/env python3
"""Validate, merge, materialize, and safely link Mathmap concept/formula atoms.

Implements the pure self-contained concept contract:
- YAML carries `id`, `kind: "concept_formula"`, `title`, and non-empty deduplicated `来源`.
- Single-source notes keep pure mathematical definitions with NO `#` title, NO single-source
  `## <source>` heading, and NO `## 定义摘录（来源原文）` wrapper.
- Multi-source notes share one CID and preserve each source's wording under `## <source>`.
- Every definition must resolve dangling references (`方程(2)`, `式①`, `上式`, `如图`, `像这样`)
  and pass KaTeX validation (balanced `$`/`$$`, no inline `\tag{...}`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote

from integrate_sources import MD_RE, WIKI_RE, _markdown_destination, _prose_parts
from link_to_mathmap import _atomic_write_bytes
from source_inventory import local_path


INVALID_FILENAME_RE = re.compile(r'[/\\:*?"<>|]')
FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---\r?\n(.*?)\r?\n---(?:\r?\n|$)", re.S)
OWNERSHIP_DIR = ".mathmap-linker/concept-ownership"
CONCEPT_FOLDERS = ("概念", "公式")
DANGLING_REF_RE = re.compile(
    r"(?:方程\s*[（(][0-9①②③④⑤]+[）)]"
    r"|式\s*[（(][0-9①②③④⑤]+[）)]"
    r"|上式"
    r"|如图\s*\d"
    r"|例\s*\d+中"
    r"|像这样)"
)
FORBIDDEN_NAV_RE = re.compile(
    r"^## (?:引用本原子|所属组织|相关原子|先修知识|后续知识|定义摘录（来源原文）)\s*$",
    re.M,
)
PROTECTED_SPAN_RE = re.compile(
    r"\$\$.*?\$\$"
    r"|\$(?!\$)(?:\\.|[^$\n])+\$"
    r"|!?\[[^\]]*\]\([^)]*\)"
    r"|!?\[\[[^\]]*\]\]"
    r"|<[^>]+>",
    re.S,
)

DEFAULT_SOURCE_ORDER = [
    "北师大版初中数学·七年级上册",
    "北师大版初中数学·七年级下册",
    "北师大版初中数学·八年级上册",
    "北师大版初中数学·八年级下册",
    "人教A版高中数学·必修第一册",
    "高中必修 第二册·人教A版数学",
    "高中选择性必修 第一册·人教A版数学",
    "高中选择性必修 第二册·人教A版数学",
    "高中选择性必修 第三册·人教A版数学",
]


def _source_rank(name: str, order: list[str] | None = None) -> tuple[int, str]:
    seq = order if order is not None else DEFAULT_SOURCE_ORDER
    return (seq.index(name) if name in seq else len(seq), name)


def validate_katex(text: str) -> list[str]:
    """Check balanced display/inline math, TeX braces, and no inline \\tag{}."""
    issues: list[str] = []
    if len(re.findall(r"(?<!\\)\$\$", text)) % 2:
        issues.append("unbalanced_display_math")
    no_dd = re.sub(r"(?<!\\)\$\$.*?(?<!\\)\$\$", "", text, flags=re.S)
    if len(re.findall(r"(?<!\\)\$", no_dd)) % 2:
        issues.append("unbalanced_inline_math")
    for match in re.finditer(r"(?<!\\)\$([^$\n]+)(?<!\\)\$", no_dd):
        if r"\tag" in match.group(1):
            issues.append("inline_math_tag")
            break
    for match in re.finditer(r"\$\$(.*?)\$\$|(?<![\\$])\$(?!\$)(.*?)(?<!\\)\$", text, re.S):
        tex = match.group(1) if match.group(1) is not None else match.group(2)
        level = 0
        for brace in re.finditer(r"(?<!\\)[{}]", tex):
            level += 1 if brace.group(0) == "{" else -1
            if level < 0:
                break
        if level:
            issues.append("unbalanced_tex_braces")
            break
    return issues


def validate_concept_definition(
    title: str,
    definition: str,
    sources: list[str],
    images: list[str] | None = None,
    base_dir: Path | None = None,
) -> list[str]:
    """Validate self-containment, formatting, KaTeX, and asset existence of a concept body."""
    issues: list[str] = []
    if not title or not title.strip() or INVALID_FILENAME_RE.search(title):
        issues.append("invalid_concept_title")
    if not isinstance(sources, list) or not sources or any(not isinstance(s, str) or not s.strip() for s in sources):
        issues.append("invalid_concept_sources")
    elif len(set(sources)) != len(sources):
        issues.append("duplicate_concept_sources")
    body_text = (definition or "").strip()
    if not body_text:
        issues.append("empty_concept_body")
        return issues
    for line in body_text.splitlines():
        if line.startswith("# "):
            issues.append("concept_has_h1_heading")
            break
    if len(sources) == 1:
        for line in body_text.splitlines():
            if line.startswith("## "):
                issues.append("single_source_concept_has_h2_heading")
                break
    if FORBIDDEN_NAV_RE.search(body_text):
        issues.append("concept_forbidden_navigation_heading")
    if DANGLING_REF_RE.search(body_text):
        issues.append("concept_dangling_reference")
    issues.extend(validate_katex(body_text))
    if base_dir is not None:
        for img in images or []:
            if not (base_dir / img).is_file():
                issues.append(f"missing_concept_image:{img}")
        for lm in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", body_text):
            href = unquote(lm.group(1)).partition("#")[0]
            if href and not href.startswith(("http://", "https://")):
                if not (base_dir / href).resolve().is_file():
                    issues.append(f"broken_concept_image:{href}")
    return issues


def render_concept_note(
    cid: str,
    title: str,
    source_defs: dict[str, str],
    source_order: list[str] | None = None,
) -> str:
    """Render a concept/formula Markdown note following the pure v2/multi-source contract."""
    ordered_sources = sorted(source_defs.keys(), key=lambda s: _source_rank(s, source_order))
    if not ordered_sources:
        raise ValueError(f"Concept {title!r} requires at least one source")
    sources_json = json.dumps(ordered_sources, ensure_ascii=False)
    if len(ordered_sources) == 1:
        rendered_body = source_defs[ordered_sources[0]].strip()
    else:
        rendered_body = "\n\n".join(
            f"## {src}\n\n{source_defs[src].strip()}" for src in ordered_sources
        )
    return (
        f"---\n"
        f'id: "{cid}"\n'
        f'kind: "concept_formula"\n'
        f'title: "{title}"\n'
        f"来源: {sources_json}\n"
        f"---\n\n"
        f"{rendered_body}\n"
    )


def _parse_existing_concepts(concept_dir: Path) -> tuple[dict[str, dict], set[str]]:
    by_title: dict[str, dict] = {}
    used_cids: set[str] = set()
    if not concept_dir.is_dir():
        return by_title, used_cids
    for path in concept_files(concept_dir):
        text = path.read_text(encoding="utf-8")
        m = FRONTMATTER_RE.match(text)
        fm = m.group(1) if m else ""
        body_text = text[m.end():].strip() if m else text.strip()
        tm = re.search(r'^title:\s*"?([^"\n]+)"?', fm, re.M)
        sm = re.search(r"^来源:\s*(\[.*?\])", fm, re.M)
        im = re.search(r'^id:\s*"?(C[a-zA-Z0-9]+)"?', fm, re.M)
        title = tm.group(1).strip() if tm else path.stem
        cid = im.group(1) if im else ""
        if cid:
            used_cids.add(cid)
        sources = json.loads(sm.group(1)) if sm else []
        source_defs: dict[str, str] = {}
        if len(sources) == 1 and not re.search(r"^## ", body_text, re.M):
            source_defs[sources[0]] = body_text
        else:
            cur_src = None
            buf: list[str] = []
            for line in body_text.splitlines():
                if line.startswith("## "):
                    if cur_src:
                        source_defs[cur_src] = "\n".join(buf).strip()
                    cur_src = line[3:].strip()
                    buf = []
                else:
                    buf.append(line)
            if cur_src:
                source_defs[cur_src] = "\n".join(buf).strip()
            elif sources:
                source_defs[sources[0]] = body_text
        by_title[title] = {
            "path": path,
            "id": cid,
            "sources": sources,
            "source_defs": source_defs,
            "ambiguous": title in by_title,
        }
    return by_title, used_cids


def concept_files(concept_dir: Path) -> list[Path]:
    return sorted(path for folder in (concept_dir, *(concept_dir / name for name in CONCEPT_FOLDERS))
                  for path in folder.glob("*.md"))


def _allocate_cid(title: str, used_cids: set[str]) -> str:
    salt = ""
    while True:
        digest = hashlib.sha256(f"concept_formula:{title}{salt}".encode("utf-8")).hexdigest()[:14]
        cid = f"C{digest}"
        if cid not in used_cids:
            used_cids.add(cid)
            return cid
        salt += "_"


def link_concepts_in_knowledge(text: str, concept_pairs: list[tuple[str, str]]) -> tuple[str, int]:
    """Safely link first plain-text occurrence of each concept term in a knowledge note body.

    Never modifies YAML frontmatter, math spans (`$...$`, `$$...$$`), existing links/images,
    wikilinks, or HTML tags. Longest terms match first; already-linked targets are skipped.
    """
    m = FRONTMATTER_RE.match(text)
    fm = m.group(0) if m else ""
    body_text = text[m.end():] if m else text

    seen_targets: set[str] = set()
    ordered: list[tuple[str, str]] = []
    for term, fname in sorted(concept_pairs, key=lambda x: (-len(x[0]), x[0])):
        term = (term or "").strip()
        if not term or any(ch in term for ch in "$[]()\\") or fname in seen_targets:
            continue
        seen_targets.add(fname)
        ordered.append((term, fname))

    linked = set()
    for protected, part in _prose_parts(body_text):
        if protected:
            continue
        targets = [_markdown_destination(match[2])[0] for match in MD_RE.finditer(part)]
        targets += [match[2].partition("|")[0] for match in WIKI_RE.finditer(part)]
        for target in targets:
            linked.add(unquote(target).partition("#")[0])

    added = 0
    for term, fname in ordered:
        href = "../%E6%A6%82%E5%BF%B5%E6%88%96%E5%85%AC%E5%BC%8F/" + quote(fname, safe="/")
        destinations = {unquote(href), "概念或公式/" + fname, "Mathmap/概念或公式/" + fname}
        if any(dest in linked or dest.removesuffix(".md") in linked for dest in destinations):
            continue
        protected = [(pm.start(), pm.end()) for pattern in (PROTECTED_SPAN_RE, MD_RE, WIKI_RE)
                     for pm in pattern.finditer(body_text)]
        offset = 0
        for is_protected, part in _prose_parts(body_text):
            if is_protected:
                protected.append((offset, offset + len(part)))
            offset += len(part)
        start = 0
        while True:
            idx = body_text.find(term, start)
            if idx == -1:
                break
            end = idx + len(term)
            if not any(idx < pe and end > ps for ps, pe in protected):
                body_text = body_text[:idx] + f"[{term}]({href})" + body_text[end:]
                added += 1
                break
            start = idx + 1
    return fm + body_text, added


def _atom_metadata(text: str, path: str, kind: str, prefix: str) -> dict:
    frontmatter = FRONTMATTER_RE.match(text)
    fields = {}
    if frontmatter:
        for key, value in re.findall(r"^(id|kind|title):[ \t]*(.+)$", frontmatter[1], re.M):
            try:
                fields[key] = json.loads(value)
            except ValueError:
                fields[key] = value.strip().strip("'")
    atom_id, title = fields.get("id"), fields.get("title")
    if (fields.get("kind") != kind or not isinstance(atom_id, str)
            or not re.fullmatch(prefix + r"[a-zA-Z0-9]+", atom_id)
            or not isinstance(title, str) or not title.strip()):
        raise ValueError(f"Invalid {kind} note: {path}")
    return {"id": atom_id, "title": title, "path": path}


def _atom_path(vault: Path, folder: Path, relative: str, subfolders=()) -> Path:
    path = local_path(vault, relative)
    if (path.parent not in (folder, *(folder / sub for sub in subfolders)) or path.suffix != ".md"
            or path.relative_to(vault).as_posix() != relative):
        raise ValueError(f"Expected a vault-relative Markdown path in {folder.name}: {relative}")
    return path


def _read_ownership(path: Path, knowledge_id: str) -> list[dict]:
    if not path.is_file():
        return []
    record = json.loads(path.read_text(encoding="utf-8"))
    entries = record.get("concepts") if isinstance(record, dict) else None
    if (not isinstance(entries, list) or record.get("knowledge_id") != knowledge_id
            or any(not isinstance(e, dict) or not isinstance(e.get("id"), str)
                   or not isinstance(e.get("path"), str) for e in entries)
            or len(entries) != len({e["id"] for e in entries})):
        raise ValueError(f"Invalid concept ownership record: {path}")
    return entries


def _resolve_concept(vault: Path, cdir: Path, entry: dict) -> dict:
    path = _atom_path(vault, cdir, entry["path"], CONCEPT_FOLDERS)
    note = _atom_metadata(path.read_text(encoding="utf-8"), entry["path"], "concept_formula", "C")
    if entry["id"] != note["id"]:
        raise ValueError(f"Concept identity changed: {entry['path']}")
    return note


def knowledge_concepts(vault: Path, kp_file: str, output: str = "Mathmap") -> list[dict]:
    """Return ordered CID, title and vault-relative file for one knowledge point."""
    vault = Path(vault).resolve()
    kp = _atom_path(vault, local_path(vault, f"{output}/知识点"), kp_file)
    knowledge_id = _atom_metadata(kp.read_text(encoding="utf-8"), kp_file, "knowledge", "K")["id"]
    record = local_path(vault, f"{output}/{OWNERSHIP_DIR}/{knowledge_id}.json")
    cdir = local_path(vault, f"{output}/概念或公式")
    return [_resolve_concept(vault, cdir, entry) for entry in _read_ownership(record, knowledge_id)]


def plan_concepts(
    vault: Path,
    entries: list[dict],
    output: str = "Mathmap",
    link_knowledge: bool = True,
    write_ownership: bool = True,
) -> tuple[dict, dict[Path, bytes]]:
    """Prepare all definitions, links and ownership writes before changing files."""
    vault = Path(vault).resolve()
    cdir = local_path(vault, f"{output}/概念或公式")
    kp_dir = local_path(vault, f"{output}/知识点")
    existing, used_cids = _parse_existing_concepts(cdir)

    errors: list[dict] = []
    by_title: dict[str, dict[str, str]] = defaultdict(dict)
    images_to_copy: dict[Path, Path] = {}
    kp_entries: dict[str, list[tuple[str, str]]] = defaultdict(list)
    reused = set()
    categories: dict[str, str] = {}
    for idx, entry in enumerate(entries):
        title = (entry.get("title") or "").strip()
        source = (entry.get("source") or "").strip()
        definition = (entry.get("definition") or "").strip()
        images = entry.get("images") or []
        if entry.get("reuse_existing") is True:
            issues = ["reuse_requires_title_and_ownership"] if not title or not entry.get("kp_file") else []
            if source or definition or images:
                issues.append("reuse_cannot_modify_definition")
            reused.add(title)
        else:
            issues = validate_concept_definition(title, definition, [source] if source else [], images, kp_dir)
            if source in by_title.get(title, {}) and by_title[title][source] != definition:
                issues.append("conflicting_proposed_definitions")
        if existing.get(title, {}).get("ambiguous"):
            issues.append("ambiguous_existing_title")
        category = entry.get("category")
        if category is not None:
            if category not in CONCEPT_FOLDERS or categories.get(title, category) != category:
                issues.append("invalid_or_conflicting_category")
            elif title in existing and existing[title]["path"].parent not in (cdir, cdir / category):
                issues.append("existing_concept_category_conflict")
            else:
                categories[title] = category
        if issues:
            errors.append({"index": idx, "title": title, "issues": issues})
            continue
        if entry.get("reuse_existing") is not True:
            by_title[title][source] = definition
            for img in images:
                src_img = local_path(kp_dir, img)
                dest_dir = (existing[title]["path"].parent if title in existing else cdir / categories.get(title, ""))
                dst_img = local_path(dest_dir, img)
                if not dst_img.exists():
                    images_to_copy[dst_img] = src_img
        if entry.get("kp_file"):
            kp_entries[entry["kp_file"]].append((title, (entry.get("link_term") or "").strip()))

    if errors:
        raise ValueError("Concept validation failed: " + json.dumps(errors, ensure_ascii=False))

    created, merged = 0, 0
    concept_notes = {}
    writes: dict[Path, bytes] = {}
    for title in sorted(set(by_title) | reused):
        ex = existing.get(title)
        if title not in by_title:
            if not ex:
                raise ValueError(f"No existing concept to reuse: {title}")
            path = ex["path"]
            rendered = path.read_text(encoding="utf-8")
        else:
            category = categories.get(title)
            name = f"{category}-{title}.md" if category else f"{title}.md"
            path = ex["path"] if ex else cdir / (category or "") / name
            if not ex and path.exists():
                raise ValueError(f"Concept filename belongs to a different title: {path}")
            cid = (ex and ex["id"]) or _allocate_cid(title, used_cids)
            source_defs = dict(ex["source_defs"]) if ex else {}
            source_defs.update(by_title[title])
            rendered = render_concept_note(cid, title, source_defs)
            if ex and ex["id"] and source_defs == ex["source_defs"]:
                rendered = path.read_text(encoding="utf-8")
            elif ex:
                original = path.read_text(encoding="utf-8")
                old_front, new_front = FRONTMATTER_RE.match(original), FRONTMATTER_RE.match(rendered)
                if old_front:
                    extra = [line for line in old_front[1].splitlines()
                             if not re.match(r"^(id|kind|title|来源):", line)]
                    if extra:
                        rendered = rendered[:new_front.end(1)] + "\n" + "\n".join(extra) + rendered[new_front.end(1):]
            encoded = rendered.encode("utf-8")
            if not ex or path.read_bytes() != encoded:
                writes[path] = encoded
                created += ex is None
                merged += ex is not None
        relative = path.relative_to(vault).as_posix()
        _atom_path(vault, cdir, relative, CONCEPT_FOLDERS)
        concept_notes[title] = _atom_metadata(rendered, relative, "concept_formula", "C")

    pending = {note["id"]: note for note in concept_notes.values()}
    if len(pending) != len(concept_notes):
        raise ValueError("Proposed concept titles share an existing CID")
    ownership = {}
    ownership_writes = {}
    seen_owners = set()
    linked_files, links_added = 0, 0
    for kf, entries_for_kp in kp_entries.items():
        kp_path = _atom_path(vault, kp_dir, kf)
        original = kp_path.read_bytes().decode("utf-8")
        knowledge_id = _atom_metadata(original, kf, "knowledge", "K")["id"]
        if knowledge_id in seen_owners:
            raise ValueError(f"Multiple knowledge files claim the same ID: {knowledge_id}")
        seen_owners.add(knowledge_id)
        record_path = local_path(vault, f"{output}/{OWNERSHIP_DIR}/{knowledge_id}.json")
        current = _read_ownership(record_path, knowledge_id) if write_ownership else []
        concepts = {entry["id"]: entry for entry in current}
        for title, _ in entries_for_kp:
            note = concept_notes[title]
            concepts[note["id"]] = note
        selected = [pending[entry["id"]] if entry["id"] in pending else _resolve_concept(vault, cdir, entry)
                    for entry in concepts.values()]
        record = {"knowledge_id": knowledge_id, "concepts": selected}
        ownership[kf] = record
        if write_ownership and selected != current:
            ownership_writes[record_path] = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if link_knowledge:
            pairs = [(term, (vault / concept_notes[title]["path"]).relative_to(cdir).as_posix())
                     for title, term in entries_for_kp if term]
            updated, count = link_concepts_in_knowledge(original, pairs)
            if count:
                writes[kp_path] = updated.encode("utf-8")
                linked_files += 1
                links_added += count

    summary = {
        "created": created,
        "merged": merged,
        "copied_images": len(images_to_copy),
        "linked_kp_files": linked_files,
        "links_added": links_added,
        "ownership_records_changed": len(ownership_writes),
        "knowledge_concepts": ownership,
    }
    files = {dst: src.read_bytes() for dst, src in images_to_copy.items()}
    return summary, {**files, **writes, **ownership_writes}


def merge_and_materialize_concepts(
    vault: Path, entries: list[dict], output: str = "Mathmap", link_knowledge: bool = True,
    dry_run: bool = False,
) -> dict:
    """Apply concept writes after the complete proposal has passed preflight."""
    summary, writes = plan_concepts(vault, entries, output, link_knowledge)
    if not dry_run:
        for path, content in writes.items():
            _atomic_write_bytes(path, content)
    return {**summary, "dry_run": dry_run}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_val = sub.add_parser("validate", help="Validate all concept notes in Mathmap/概念或公式/")
    p_val.add_argument("vault", type=Path)
    p_val.add_argument("--output", default="Mathmap")

    p_mat = sub.add_parser("materialize", help="Merge and materialize concept proposals JSON")
    p_mat.add_argument("vault", type=Path)
    p_mat.add_argument("proposals", type=Path, nargs="+")
    p_mat.add_argument("--output", default="Mathmap")
    p_mat.add_argument("--no-link", action="store_true")
    p_mat.add_argument("--dry-run", action="store_true")
    p_lookup = sub.add_parser("lookup", help="List the reviewed concepts for specified knowledge notes")
    p_lookup.add_argument("vault", type=Path)
    p_lookup.add_argument("knowledge", nargs="+", help="Vault-relative paths to knowledge notes")
    p_lookup.add_argument("--output", default="Mathmap")
    args = parser.parse_args()

    if args.command == "validate":
        cdir = args.vault.resolve() / args.output / "概念或公式"
        problems = []
        paths = concept_files(cdir)
        for path in paths:
            text = path.read_text(encoding="utf-8")
            m = FRONTMATTER_RE.match(text)
            if not m:
                problems.append({"file": path.name, "issues": ["missing_frontmatter"]})
                continue
            fm, body_text = m.group(1), text[m.end():]
            tm = re.search(r'^title:\s*"?([^"\n]+)"?', fm, re.M)
            sm = re.search(r"^来源:\s*(\[.*?\])", fm, re.M)
            title = tm.group(1).strip() if tm else path.stem
            sources = json.loads(sm.group(1)) if sm else []
            issues = validate_concept_definition(title, body_text, sources, base_dir=path.parent)
            if issues:
                problems.append({"file": path.name, "issues": issues})
        print(json.dumps({"checked": len(paths), "errors": problems}, ensure_ascii=False, indent=2))
        if problems:
            raise SystemExit(1)
    elif args.command == "lookup":
        result = {path: knowledge_concepts(args.vault, path, output=args.output) for path in args.knowledge}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        entries = []
        for prop in args.proposals:
            entries.extend(json.loads(prop.read_text(encoding="utf-8")))
        result = merge_and_materialize_concepts(
            args.vault, entries, output=args.output, link_knowledge=not args.no_link, dry_run=args.dry_run
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
