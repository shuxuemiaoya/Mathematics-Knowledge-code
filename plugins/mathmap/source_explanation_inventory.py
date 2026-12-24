"""Read a Book or QTG source package and list its locatable teaching texts for review."""
from __future__ import annotations

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import unquote

from subject_profiles import artifact_subject, subject_profile


SCHEMA = "source-explanation-inventory/v1"
WIKI_EMBED = re.compile(r"!\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
MD_EMBED = re.compile(r"!\[[^\]]*\]\(([^)#]+)(?:#[^)]*)?\)")


def read_local(root, relative):
    path = Path(relative)
    if path.is_absolute() or not (root / path).resolve().is_relative_to(root):
        raise ValueError(f"来源路径越界: {relative}")
    return (root / path).read_bytes()


def note_parts(raw):
    """Both materializers write single-line JSON frontmatter values."""
    lines = raw.splitlines(keepends=True)
    if not lines or lines[0].decode("utf-8-sig").strip() != "---":
        raise ValueError("讲解缺少来源属性")
    props = {}
    for i, raw_line in enumerate(lines[1:], 1):
        line = raw_line.decode().strip()
        if line == "---":
            return props, lines, i + 1
        if ":" in line:
            key, value = line.split(":", 1)
            try:
                props[key] = json.loads(value)
            except ValueError:
                props[key] = value.strip()
    raise ValueError("讲解来源属性未闭合")


def segments(lines, body_start):
    """Inclusive 1-based file lines. Hash original bytes, including line endings."""
    spans = []
    first = body_start
    for i in range(body_start, len(lines) + 1):
        if i < len(lines) and lines[i].strip():
            continue
        if first < i:
            spans.append({"start_line": first + 1, "end_line": i,
                          "sha256": sha256(b"".join(lines[first:i])).hexdigest()})
        first = i + 1
    return spans


def source_item(root, relative, expected=None):
    raw = read_local(root, relative)
    digest = sha256(raw).hexdigest()
    props, lines, body_start = note_parts(raw)
    if props.get("kind") != "knowledge" or not props.get("local_id") or not props.get("title"):
        raise ValueError(f"无效来源讲解: {relative}")
    if expected and (expected["local_id"] != props["local_id"] or expected["file_sha256"] != digest):
        raise ValueError(f"讲解与教材切分报告不符: {relative}")
    return dict(local_id=props["local_id"], title=props["title"], path=relative, sha256=digest,
                chapter=props.get("section", ""), source_ranges=[], segments=segments(lines, body_start),
                organizers=[], questions=[], answers=[]), props


def book_items(root, report):
    lesson_index = defaultdict(list)
    for lesson in report["lessons"]:
        for kid in lesson["knowledge_local_ids"]:
            lesson_index[kid].append(lesson)
    q_by_k = defaultdict(list)
    a_by_q = defaultdict(list)
    for atom in report["atoms"]:
        if atom["kind"] == "question":
            for kid in atom.get("knowledge_local_ids") or []:
                q_by_k[kid].append(atom)
        elif atom["kind"] == "answer":
            a_by_q[atom["question_local_id"]].append(atom["path"])
    items = []
    for atom in report["atoms"]:
        if atom["kind"] != "knowledge":
            continue
        item, _ = source_item(root, atom["path"], atom)
        lessons = lesson_index[item["local_id"]]
        item["organizers"] = [row["path"] for row in lessons]
        if lessons:
            item["chapter"] = lessons[0]["chapter"]
            item["section"] = lessons[0].get("section")
        item["source_ranges"] = atom.get("source_ranges") or ([atom["source_range"]] if atom.get("source_range") else [])
        questions = q_by_k[item["local_id"]]
        item["questions"] = [row["path"] for row in questions]
        item["answers"] = [path for q in questions for path in a_by_q[q["local_id"]]]
        items.append(item)
    return items


def organizer_targets(raw_text, owner, root, known):
    """Recover actual embeds (including vault-relative QTG links), never infer membership from titles."""
    for match in (*WIKI_EMBED.findall(raw_text), *MD_EMBED.findall(raw_text)):
        target = Path(unquote(match.strip("<>")))
        if target.is_absolute() or ":" in target.as_posix():
            continue
        if not target.suffix:
            target = target.with_suffix(".md")
        if target.as_posix() in known:
            yield target.as_posix()
            continue
        if root.name in target.parts:
            local = Path(*target.parts[target.parts.index(root.name)+1:]).as_posix()
            if local in known:
                yield local
                continue
        if "knowledge_atoms" not in target.parts:
            continue
        # A QTG archive may move while its original vault-relative links stay intact.
        suffix = Path(*target.parts[target.parts.index("knowledge_atoms"):]).as_posix()
        if suffix not in known:
            continue
        if root.name in target.parts and (root / suffix).resolve() == (root / Path(*target.parts[target.parts.index(root.name)+1:])).resolve():
            yield suffix
        elif (owner.parent / target).resolve() == (root / suffix).resolve():
            yield suffix


def workbook_items(root):
    base = root / "knowledge_atoms/知识点"

    all_paths = sorted(p for p in root.rglob("*.md") if not any(s.startswith(".") for s in p.relative_to(root).parts))
    items = {}
    qs = {}
    candidates = set(base.glob("*.md"))
    for path in all_paths:
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"来源路径越界: {path}")
        with path.open(encoding="utf-8-sig") as stream:
            header = stream.read(600).split("---", 2)
        if len(header) >= 2 and not header[0].strip() and 'source_kind: "summary"' in header[1].splitlines():
            candidates.add(path)
    if not candidates and not base.is_dir():
        raise ValueError("来源需要知识点总结或 knowledge_atoms/知识点 目录")
    for p in sorted(candidates):
        rel = p.relative_to(root).as_posix()
        item, props = source_item(root, rel)
        if props.get("source_kind") == "summary":
            item.update(source_kind="summary", 知识属性="总结", 来源类型=props.get("来源类型"))
        items[rel] = item
        qs[rel] = props.get("关联例题") or []
    paths_by_name = defaultdict(list)
    for p in all_paths:
        rel = p.relative_to(root).as_posix()
        if p.is_symlink() and not p.resolve().is_relative_to(root):
            raise ValueError(f"来源路径越界: {rel}")
        paths_by_name[p.stem].append(rel)
        if rel.startswith("knowledge_atoms/") or re.match(r"^Q\d+", p.name):
            continue
        for target in sorted(set(organizer_targets(p.read_text(encoding="utf-8-sig"), p, root, items))):
            items[target]["organizers"].append(rel)
    for rel, item in items.items():
        for qid in qs[rel]:
            for qpath in paths_by_name.get(qid, []):
                item["questions"].append(qpath)
                # The Q note, not a guessed sibling filename, identifies its particular answer(s).
                text = read_local(root, qpath).decode("utf-8-sig")
                for link in WIKI_EMBED.findall(text) + MD_EMBED.findall(text):
                    stem = Path(unquote(link)).stem
                    if not re.fullmatch(re.escape(qid) + r"A\d+", stem):
                        continue
                    for apath in paths_by_name.get(stem, []):
                        if link.endswith(apath) or (root / qpath).parent.joinpath(unquote(link)).resolve() == root / apath:
                            item["answers"].append(apath)
        for key in ("organizers", "questions", "answers"):
            item[key] = sorted(set(item[key]))
    return list(items.values())


def legacy_discrepancies(root):
    """An old suggestion table is optional evidence, never an identity authority."""
    path = root / "knowledge-expansion-review.json"
    if not path.is_file():
        return None
    old = json.loads(read_local(root, path.name))
    old_base = Path(old.get("knowledge_staging") or root / "knowledge_atoms")
    missing = []
    for row in old["items"]:
        original = Path(row["staged_file"])
        if original.is_relative_to(old_base):
            current = root / "knowledge_atoms" / original.relative_to(old_base)
        elif not original.is_absolute():
            current = root / original
        else:
            missing.append(str(original))
            continue
        if not current.resolve().is_relative_to(root) or not current.is_file():
            missing.append(str(original))
    return {"path": path.name, "sha256": sha256(path.read_bytes()).hexdigest(),
            "record_count": len(old["items"]), "missing_count": len(missing), "missing_paths": missing}


def build_inventory(root: Path, *, source_id=None, source_label=None, subject=None):
    root = Path(root).resolve(strict=True)
    if (root / "chunking-report.json").is_file():
        report = json.loads(read_local(root, "chunking-report.json"))
        book = report["book"]
        if source_id and source_id != book["source_id"]:
            raise ValueError("来源 ID 与教材包不一致")
        source_id = book["source_id"]
        source_label = source_label or book["source_label"]
        subject = artifact_subject(book, expected=subject)
        items = book_items(root, report)
        kind = "textbook"
    else:
        source_label = source_label or root.name
        subject = subject or "math"
        subject_profile(subject)
        items = workbook_items(root)
        kind = "workbook"
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("请提供区分教材版本的稳定 source_id")
    if len({row["local_id"] for row in items}) != len(items):
        raise ValueError("一份来源中出现重复的讲解 local_id")
    result = {"schema_version": SCHEMA, "source_id": source_id, "source_label": source_label,
              "subject": subject, "source_kind": kind, "items": items}
    legacy = legacy_discrepancies(root)
    if legacy is not None:
        result["legacy_review"] = legacy
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--source-id")
    parser.add_argument("--source-label")
    parser.add_argument("--subject")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.root.resolve()):
        parser.error("将清单写入 run 目录以保护原切分包")
    result = build_inventory(args.root, source_id=args.source_id, source_label=args.source_label, subject=args.subject)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
