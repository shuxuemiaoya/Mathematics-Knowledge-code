#!/usr/bin/env python3
"""Materialize audited textbook chunks directly into Mathmap's 11-directory structure.

Guarantees:
- Zero Canvas files (`.canvas` is strictly prohibited).
- Unified Mathmap v2 naming (`知识点-`, `小提示-`, `约定-`, `概念-`, `公式-`, `重点-`, `<活动前缀>-`, `LQ...`, `LA...-01`).
- Pure v2 atom bodies, chronological lesson composition in `知识串联/`, dedicated `<知识点>练习.md`,
  original textbook exercise sets in `题型/按章节分类/`, and full-depth `组织层/<体系名>.md`.
- Per-atom-container `attachments/<sha256[:2]>/<sha256>.<ext>` hash pools.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    ATOM_CONTAINERS,
    atomic_write_json,
    atomic_write_text,
    load_json,
    normalize_atom_ranges,
    normalize_source_lines,
    prefixed_atom_filename,
    rel_md_link,
    render_frontmatter,
    rewrite_images_into_pool,
    safe_component,
    seal_artifact,
    sha256_file,
    sha256_text,
    slice_source_ranges,
    strip_leading_activity_marker,
    verify_sealed_artifact,
    wrap_answer_callout,
)

from exercise_layouts import render_exercise_body
from source_ordered_book import navigation_body, reader_blocks
from teaching_excerpts import knowledge_body, source_lines

from inline_anchors import find_anchor_span
from init_chunks import artifact_subject, subject_profile
from subject_review import review_payload, render_card


def _strip_declared_footnote_lines(body: str, anchors: list[dict[str, Any]]) -> str:
    """Remove footnote/marginalia lines declared for promotion into separate Concept/Tip atoms."""
    drop_exact = {
        line.strip()
        for anc in anchors
        for line in (anc.get("strip_footnote_lines") or [])
        if str(line).strip()
    }
    if not drop_exact:
        return body
    kept = [ln for ln in body.splitlines() if ln.strip() not in drop_exact and ln.lstrip("> ").strip() not in drop_exact]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def inject_safe_inline_links(
    body: str,
    anchors: list[dict[str, Any]],
    *,
    from_rel: str,
    atom_paths: dict[str, str],
) -> tuple[str, int]:
    """Safely link the first prose occurrence (outside math/code/existing links) of each LLM-declared anchor."""
    if not anchors:
        return body, 0
    current = _strip_declared_footnote_lines(body, anchors)
    injected = 0
    seen_targets: set[str] = set()

    for anc in anchors:
        term = (anc.get("anchor_text") or "").strip()
        tid = (anc.get("target_local_id") or "").strip()
        if not term or not tid or tid in seen_targets or tid not in atom_paths:
            continue
        target_rel = atom_paths[tid]
        if target_rel == from_rel:
            continue

        span = find_anchor_span(current, term, anc.get("anchor_scope", "prose"))
        if span is not None:
            lo, hi = span
            label = str(anc.get("display_text") or term).strip()
            if anc.get("anchor_scope") == "statement" and label != term:
                raise ValueError("Statement anchors must preserve the exact source text")
            link_md = rel_md_link(from_rel, target_rel, label, embed=False)
            current = current[:lo] + link_md + current[hi:]
            injected += 1
            seen_targets.add(tid)
    return current, injected


def _derive_learning_objective(explicit: Any, kps: list[dict[str, Any]]) -> str:
    """Return explicit lesson objective or synthesize concisely from member knowledge atoms."""
    cleaned = str(explicit or "").strip()
    if cleaned:
        return cleaned
    objectives: list[str] = []
    for kp in kps:
        lo = str(kp.get("learning_objective") or "").strip().rstrip("。；;")
        if lo and lo not in objectives:
            objectives.append(lo)
    if not objectives:
        return ""
    return "；".join(objectives[:3]) + "。"


def _match_section_exercise_paths(
    sec: dict[str, Any],
    sec_ex_paths: list[str],
    lesson: dict[str, Any],
) -> list[str]:
    """Identify section exercise pages that serve directly as a lesson's practice."""
    ex_sets = sec.get("section_exercise_sets", [])
    if not ex_sets or not sec_ex_paths:
        return []
    l_key = lesson.get("key")
    l_title = str(lesson.get("title") or "").strip()
    matched: list[str] = []
    for ex_set, ex_rel in zip(ex_sets, sec_ex_paths):
        ex_title = str(ex_set.get("title") or "")
        if ex_set.get("lesson_key") == l_key or (l_title and l_title in ex_title):
            matched.append(ex_rel)
    if not matched and len(sec.get("lessons", [])) == 1 and len(sec_ex_paths) == 1:
        matched.append(sec_ex_paths[0])
    return matched


def materialize_chunks(
    structure_final_path: Path,
    chunk_final_path: Path,
    semantics_final_path: Path,
    output_root: Path,
    staging_root: Path | None = None,
) -> dict[str, Any]:
    sf = load_json(structure_final_path)
    cf = load_json(chunk_final_path)
    sem = load_json(semantics_final_path)
    for name, art in (("structure-final", sf), ("chunk-final", cf), ("semantics-final", sem)):
        if not verify_sealed_artifact(art) or art.get("status") != "passed":
            raise ValueError(f"{name} is not sealed or not passed")
    if cf["structure_final_sha256"] != sha256_file(structure_final_path):
        raise ValueError("chunk-final does not match structure-final digest")
    if sem["chunk_final_sha256"] != sha256_file(chunk_final_path):
        raise ValueError("semantics-final does not match chunk-final digest")

    # The LLM marks intact reading articles explicitly; do not infer semantics
    # from titles or silently reassemble them from teaching fragments.
    whole_source_units = {
        ext["key"]: ext for chapter in sf["chapters"]
        for ext in chapter.get("extension_units", [])
        if ext.get("presentation") == "whole-source"
    }
    if any(v.get("lesson_key") in whole_source_units for v in cf.get("exposition_views", [])):
        raise ValueError("whole-source reading units must not declare teaching excerpts")

    output_root = output_root.expanduser().resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    raw_md_path = Path(sf["paths"]["raw_markdown"])
    raw_md_dir = raw_md_path.parent
    lines = normalize_source_lines(raw_md_path.read_text(encoding="utf-8-sig"))

    book = sf["book"]
    source_id = book["source_id"]
    source_label = book["source_label"]
    system_name = safe_component(book["system_name"])
    subject_code = book["subject_code"]
    physics = review_payload(sem)
    derived_kinds = subject_profile(artifact_subject(book)).get("derived_atoms", {})

    # Build lookup maps from local_id / alias -> canonical_local_id
    alias_to_canon: dict[str, str] = {}
    for a in cf["atoms"]:
        alias_to_canon[a["local_id"]] = a["canonical_local_id"]
        alias_to_canon[a["canonical_local_id"]] = a["canonical_local_id"]
    for c in cf.get("conventions", []):
        alias_to_canon[c["local_id"]] = c["local_id"]
    for t in cf.get("tips", []):
        alias_to_canon[t["local_id"]] = t["local_id"]
    for c in sem.get("concepts", []):
        alias_to_canon[c["local_id"]] = c["local_id"]
    for f in sem.get("focuses", []):
        alias_to_canon[f["local_id"]] = f["local_id"]

    # Assign output relative paths for every atom (collision check included)
    atom_paths: dict[str, str] = {}
    seen_casefold: set[str] = set()

    def _register_path(cid: str, rel_path: str) -> str:
        key = rel_path.casefold()
        if key in seen_casefold:
            raise ValueError(f"Output filename collision: {rel_path}")
        seen_casefold.add(key)
        atom_paths[cid] = rel_path
        return rel_path

    for a in cf["atoms"]:
        cid = a["canonical_local_id"]
        rel = prefixed_atom_filename(
            a["kind"],
            a.get("title", cid),
            activity_prefix=a.get("activity_prefix"),
            local_id=cid,
        )
        _register_path(cid, rel)

    for c in sem.get("concepts", []):
        _register_path(c["local_id"], prefixed_atom_filename("concept_formula", c["title"], subtype=c["subtype"]))

    for f in sem.get("focuses", []):
        _register_path(f["local_id"], prefixed_atom_filename("focus", f["title"]))

    for conv in cf.get("conventions", []):
        _register_path(conv["local_id"], prefixed_atom_filename("convention", conv["title"]))

    for tip in cf.get("tips", []):
        _register_path(tip["local_id"], prefixed_atom_filename("tip", tip["title"]))
    cards_by_knowledge: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for card in physics.get("cards", []):
        directory = derived_kinds[card["kind"]]["directory"]
        _register_path(card["local_id"], f"{directory}/{directory}-{safe_component(card['title'])}.md")
        cards_by_knowledge[card["knowledge_local_id"]].append(card)

    # Teaching views share one mathematical K identity. They are contextual
    # source projections, never additional atoms or independently numbered K.
    views_by_lesson = {v["lesson_key"] for v in cf.get("exposition_views", [])}
    lesson_dirs = {}
    for chapter in sf["chapters"]:
        chapter_dir = safe_component(chapter["title"])
        for section in chapter.get("sections", []):
            sec_lessons = section.get("lessons", [])
            use_sec_subdir = book.get("layout_contract") == "hierarchical-v1" or len(sec_lessons) > 1 or any(l["key"] in views_by_lesson for l in sec_lessons)
            for lesson in sec_lessons:
                if use_sec_subdir:
                    lesson_dirs[lesson["key"]] = f"知识串联/{system_name}/{chapter_dir}/{safe_component(section['title'])}"
                else:
                    lesson_dirs[lesson["key"]] = f"知识串联/{system_name}/{chapter_dir}"
        for extension in chapter.get("extension_units", []):
            lesson_dirs[extension["key"]] = f"知识串联/{system_name}/{chapter_dir}"
    primary_by_id = {a["local_id"]: a for a in cf["atoms"]}
    view_by_id = {}
    view_numbers = defaultdict(int)
    for view in cf.get("exposition_views", []):
        parent = primary_by_id[view["knowledge_local_id"]]
        view_numbers[parent["local_id"]] += 1
        name = safe_component(view.get("title") or parent["title"])
        filename = f"讲解-{name}-{view_numbers[parent['local_id']]:02d}.md"
        destination = lesson_dirs[view["lesson_key"]] + "/讲解片段/" + filename
        _register_path(view["local_id"], destination)
        alias_to_canon[view["local_id"]] = view["local_id"]
        view_by_id[view["local_id"]] = view

    # Index relations for YAML properties
    prereqs_of: dict[str, list[str]] = defaultdict(list)
    motivates_from: dict[str, list[str]] = defaultdict(list)
    for rel in sem.get("relations", []):
        src = alias_to_canon.get(rel["from_local_id"], rel["from_local_id"])
        dst = alias_to_canon.get(rel["to_local_id"], rel["to_local_id"])
        if rel["type"] == "prerequisite" and src not in prereqs_of[dst]:
            prereqs_of[dst].append(src)
        elif rel["type"] == "motivates" and dst not in motivates_from[src]:
            motivates_from[src].append(dst)

    convs_by_kp: dict[str, list[str]] = defaultdict(list)
    for conv in cf.get("conventions", []):
        for k in conv["source_knowledge_ids"]:
            ck = alias_to_canon.get(k, k)
            if conv["local_id"] not in convs_by_kp[ck]:
                convs_by_kp[ck].append(conv["local_id"])

    tips_by_kp: dict[str, list[str]] = defaultdict(list)
    tips_after_atom: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tip in cf.get("tips", []):
        for k in tip["source_knowledge_ids"]:
            ck = alias_to_canon.get(k, k)
            if tip["local_id"] not in tips_by_kp[ck]:
                tips_by_kp[ck].append(tip["local_id"])
        anchor = tip.get("insert_after_local_id")
        if anchor:
            tips_after_atom[alias_to_canon.get(anchor, anchor)].append(tip)

    answers_by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in cf["atoms"]:
        if a["kind"] == "answer":
            q_cid = a["question_canonical_id"]
            answers_by_q[q_cid].append(a)

    # Track written atom records for reporting
    atom_records: list[dict[str, Any]] = []

    def _wiki_local(rel_path: str) -> str:
        return f"[[{rel_path}]]"

    skip_lines = set(cf.get("excluded_lines", []))
    strip_hdr_lines = set(cf.get("strip_heading_prefix_lines", []))
    inline_anchors_by_kp: dict[str, list[dict[str, str]]] = sem.get("inline_anchors") or {}
    total_inline_links_injected = 0

    # 1. Materialize primary atoms (knowledge, problem, question, answer)
    for a in cf["atoms"]:
        cid = a["canonical_local_id"]
        kind = a["kind"]
        rel_path = atom_paths[cid]
        atom_ranges = normalize_atom_ranges(a)
        raw_body = slice_source_ranges(
            lines,
            atom_ranges,
            skip_lines=skip_lines,
            strip_heading_prefix_lines=strip_hdr_lines,
        )
        if kind == "knowledge":
            raw_body = knowledge_body(a, lines, skip_lines=skip_lines, strip_heading_prefix_lines=strip_hdr_lines)
        elif kind == "problem":
            raw_body = strip_leading_activity_marker(raw_body)
        container = ATOM_CONTAINERS[kind]
        pool_container = "习题/解析" if kind == "answer" else container
        body_rewritten, copied_imgs = rewrite_images_into_pool(
            raw_body,
            source_md_dir=raw_md_dir,
            chunk_out=output_root,
            note_rel_path=rel_path,
            container_dir=pool_container,
        )

        if kind == "knowledge":
            props: dict[str, Any] = {
                "local_id": cid,
                "kind": "knowledge",
                "title": a["title"],
                "learning_objective": a["learning_objective"],
            }
            if prereqs_of.get(cid):
                props["先修知识"] = [_wiki_local(atom_paths[p]) for p in prereqs_of[cid] if p in atom_paths]
            if convs_by_kp.get(cid):
                props["约定与规定"] = [_wiki_local(atom_paths[c]) for c in convs_by_kp[cid]]
            if tips_by_kp.get(cid):
                props["小提示"] = [_wiki_local(atom_paths[t]) for t in tips_by_kp[cid]]
            for card in cards_by_knowledge.get(cid, []):
                key = derived_kinds[card["kind"]]["directory"]
                props.setdefault(key, []).append(_wiki_local(atom_paths[card["local_id"]]))
            kp_anchors = inline_anchors_by_kp.get(cid, [])
            linked_body, inj_cnt = inject_safe_inline_links(
                body_rewritten.strip(),
                kp_anchors,
                from_rel=rel_path,
                atom_paths=atom_paths,
            )
            total_inline_links_injected += inj_cnt
            final_body = linked_body

        elif kind == "problem":
            props = {
                "local_id": cid,
                "kind": "problem",
                "title": Path(rel_path).stem,
                "activity_prefix": a["activity_prefix"],
                **({"problem_role": a["problem_role"]} if a.get("problem_role") else {}),
                "引出知识点": [_wiki_local(atom_paths[k]) for k in motivates_from.get(cid, []) if k in atom_paths],
                "来源": [source_label],
            }
            final_body = body_rewritten.strip()

        elif kind == "question":
            ans_list = sorted(answers_by_q.get(cid, []), key=lambda x: x["canonical_local_id"])
            ans_ids = [x["canonical_local_id"] for x in ans_list]
            kp_ids = [alias_to_canon.get(k, k) for k in a.get("knowledge_local_ids", [])]
            kp_ids = [k for k in kp_ids if k in atom_paths]
            props = {
                "local_id": cid,
                "kind": "question",
                "subject_code": subject_code,
                "question_role": a.get("question_role", "exercise"),
                "answer_local_ids": ans_ids,
                "knowledge_local_ids": kp_ids,
                "相关知识点": [_wiki_local(atom_paths[k]) for k in kp_ids],
                "引出知识点": [_wiki_local(atom_paths[k]) for k in motivates_from.get(cid, []) if k in atom_paths],
                "来源": [source_label],
                "solution_status": "provided" if ans_ids else "not-in-source",
            }
            final_body, q_inj = inject_safe_inline_links(
                body_rewritten.strip(),
                inline_anchors_by_kp.get(cid, []),
                from_rel=rel_path,
                atom_paths=atom_paths,
            )
            total_inline_links_injected += q_inj
            if ans_list:
                embeds = "\n\n".join(rel_md_link(rel_path, atom_paths[x["canonical_local_id"]], "", embed=True) for x in ans_list)
                final_body = f"{final_body}\n\n{embeds}"

        elif kind == "answer":
            props = {
                "local_id": cid,
                "kind": "answer",
                "subject_code": subject_code,
                "question_local_id": a["question_canonical_id"],
                "来源": [source_label],
            }
            linked_ans, a_inj = inject_safe_inline_links(
                body_rewritten.strip(),
                inline_anchors_by_kp.get(cid, []),
                from_rel=rel_path,
                atom_paths=atom_paths,
            )
            total_inline_links_injected += a_inj
            final_body = wrap_answer_callout(linked_ans, source_label)
        else:
            continue

        activity_metadata = {
            key: a[key] for key in (
                "source_activity_label", "source_activity_optional",
                "source_activity_heading_line", "source_activity_pdf_page"
            ) if kind == "problem" and key in a
        }
        for key in ("source_activity_label", "source_activity_optional"):
            if key in activity_metadata:
                props[key] = activity_metadata[key]
        full_text = render_frontmatter(props) + final_body + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append(
            {
                "local_id": cid,
                "kind": kind,
                "subtype": a.get("question_role") if kind == "question" else a.get("placement", kind),
                "title": props.get("title", cid),
                "path": rel_path,
                "source_range": a["source_range"],
                "source_ranges": atom_ranges,
                "source_primary_lines": sorted(source_lines(a, lines, skip_lines)),
                "context_source_ranges": a.get("context_source_ranges", []),
                "learning_objective": a.get("learning_objective"),
                "activity_prefix": a.get("activity_prefix"),
                **({"problem_role": a["problem_role"]} if a.get("problem_role") else {}),
                **activity_metadata,
                "question_local_id": a.get("question_canonical_id") if kind == "answer" else None,
                "answer_local_ids": props.get("answer_local_ids") if kind == "question" else None,
                "knowledge_local_ids": props.get("knowledge_local_ids") if kind == "question" else None,
                "file_sha256": sha256_text(full_text),
                "body_sha256": sha256_text(final_body),
                "attachments": copied_imgs,
            }
        )

    # 2. Materialize concepts & formulas
    for c in sem.get("concepts", []):
        cid = c["local_id"]
        rel_path = atom_paths[cid]
        body_rewritten, copied_imgs = rewrite_images_into_pool(
            c["definition"].strip(),
            source_md_dir=raw_md_dir,
            chunk_out=output_root,
            note_rel_path=rel_path,
            container_dir="概念或公式",
        )
        formula = physics.get("formulas", {}).get(cid)
        if formula:
            body_rewritten = body_rewritten.strip() + (f"\n\n**性质**　{formula['nature']}"
                f"\n\n**适用条件**　{formula['conditions']}\n\n**符号与单位**　{formula['quantities']}")
        props = {
            "local_id": cid,
            "kind": "concept_formula",
            "subtype": c["subtype"],
            "title": c["title"],
            "来源": [source_label],
        }
        full_text = render_frontmatter(props) + body_rewritten.strip() + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append(
            {
                "local_id": cid,
                "kind": "concept_formula",
                "subtype": c["subtype"],
                "title": c["title"],
                "path": rel_path,
                "source_knowledge_ids": [alias_to_canon.get(k, k) for k in c["source_knowledge_ids"]],
                "excerpt": c["excerpt"],
                "file_sha256": sha256_text(full_text),
                "body_sha256": sha256_text(body_rewritten.strip()),
                "attachments": copied_imgs,
            }
        )

    for card in physics.get("cards", []):
        cid = card["local_id"]
        rel_path = atom_paths[cid]
        body, images = rewrite_images_into_pool(
            render_card(artifact_subject(book), card), source_md_dir=raw_md_dir, chunk_out=output_root,
            note_rel_path=rel_path, container_dir=derived_kinds[card["kind"]]["directory"],
        )
        props = {"local_id": cid, "kind": card["kind"], "title": card["title"], "来源": [source_label],
                 "教材页码": card["page"], "来源知识点": [_wiki_local(atom_paths[card["knowledge_local_id"]])]}
        full_text = render_frontmatter(props) + body.strip() + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append({"local_id": cid, "kind": card["kind"], "title": card["title"],
                             "path": rel_path, "knowledge_local_id": card["knowledge_local_id"],
                             "excerpt": card["excerpt"], "page": card["page"],
                             "file_sha256": sha256_text(full_text), "body_sha256": sha256_text(body.strip()),
                             "attachments": images})

    # 3. Materialize unique focus cards
    for f in sem.get("focuses", []):
        fid = f["local_id"]
        kid = alias_to_canon.get(f["knowledge_local_id"], f["knowledge_local_id"])
        rel_path = atom_paths[fid]
        props = {
            "local_id": fid,
            "kind": "focus",
            "title": f["title"],
            "knowledge_local_id": kid,
            "知识点": _wiki_local(atom_paths[kid]),
        }
        body_clean = f["body"].strip()
        full_text = render_frontmatter(props) + body_clean + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append(
            {
                "local_id": fid,
                "kind": "focus",
                "subtype": "focus",
                "title": f["title"],
                "path": rel_path,
                "knowledge_local_id": kid,
                "excerpt": f["excerpt"],
                "file_sha256": sha256_text(full_text),
                "body_sha256": sha256_text(body_clean),
                "attachments": [],
            }
        )

    # 4. Materialize conventions (R)
    for conv in cf.get("conventions", []):
        rid = conv["local_id"]
        rel_path = atom_paths[rid]
        skids = [alias_to_canon.get(k, k) for k in conv["source_knowledge_ids"]]
        body_rewritten, copied_imgs = rewrite_images_into_pool(
            conv["body"].strip(),
            source_md_dir=raw_md_dir,
            chunk_out=output_root,
            note_rel_path=rel_path,
            container_dir="约定与规定",
        )
        props = {
            "local_id": rid,
            "kind": "convention",
            "title": conv["title"],
            "类别": conv["category"],
            "来源": [source_label],
            "来源知识点": [_wiki_local(atom_paths[k]) for k in skids if k in atom_paths],
        }
        full_text = render_frontmatter(props) + body_rewritten.strip() + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append(
            {
                "local_id": rid,
                "kind": "convention",
                "subtype": conv["category"],
                "title": conv["title"],
                "path": rel_path,
                "source_range": conv.get("source_range"),
                "source_knowledge_ids": skids,
                "file_sha256": sha256_text(full_text),
                "body_sha256": sha256_text(body_rewritten.strip()),
                "attachments": copied_imgs,
            }
        )

    # 5. Materialize tips (T)
    for tip in cf.get("tips", []):
        tid = tip["local_id"]
        rel_path = atom_paths[tid]
        skids = [alias_to_canon.get(k, k) for k in tip["source_knowledge_ids"]]
        body_rewritten, copied_imgs = rewrite_images_into_pool(
            tip["body"].strip(),
            source_md_dir=raw_md_dir,
            chunk_out=output_root,
            note_rel_path=rel_path,
            container_dir="小提示",
        )
        props = {
            "local_id": tid,
            "kind": "tip",
            "title": tip["title"],
            "类别": tip["category"],
            "tags": tip.get("tags", []),
            "来源": [source_label],
            "来源知识点": [_wiki_local(atom_paths[k]) for k in skids if k in atom_paths],
        }
        full_text = render_frontmatter(props) + body_rewritten.strip() + "\n"
        atomic_write_text(output_root / rel_path, full_text)
        atom_records.append(
            {
                "local_id": tid,
                "kind": "tip",
                "subtype": tip["category"],
                "title": tip["title"],
                "path": rel_path,
                "source_range": tip.get("source_range"),
                "source_knowledge_ids": skids,
                "lesson_key": tip.get("lesson_key"),
                "insert_after_local_id": alias_to_canon.get(tip["insert_after_local_id"], tip["insert_after_local_id"])
                if tip.get("insert_after_local_id")
                else None,
                "file_sha256": sha256_text(full_text),
                "body_sha256": sha256_text(body_rewritten.strip()),
                "attachments": copied_imgs,
            }
        )

    exposition_view_records = []
    for view in cf.get("exposition_views", []):
        vid = view["local_id"]
        parent = alias_to_canon[view["knowledge_local_id"]]
        rel_path = atom_paths[vid]
        raw_body = slice_source_ranges(lines, view["source_ranges"], skip_lines=skip_lines,
                                       strip_heading_prefix_lines=strip_hdr_lines)
        body, attachments = rewrite_images_into_pool(raw_body, source_md_dir=raw_md_dir,
            chunk_out=output_root, note_rel_path=rel_path, container_dir=f"知识串联/{system_name}")
        body, _ = inject_safe_inline_links(body.strip(), inline_anchors_by_kp.get(parent, []),
                                          from_rel=rel_path, atom_paths=atom_paths)
        props = {"local_id": vid, "node_type": "organizer", "view": "knowledge",
                 "organizer_role": "source-exposition-view", "source_id": source_id,
                 "system_name": system_name, "source": source_label,
                 "lesson_key": view["lesson_key"], "knowledge_local_id": parent,
                 "knowledge_local_ids": [parent], "来源知识点": [_wiki_local(atom_paths[parent])]}
        text = render_frontmatter(props) + body.strip() + "\n"
        atomic_write_text(output_root / rel_path, text)
        exposition_view_records.append({**view, "path": rel_path, "knowledge_local_id": parent,
            "file_sha256": sha256_text(text), "body_sha256": sha256_text(body.strip()),
            "attachments": attachments})

    # 6. Assemble Lesson Units (`知识串联/`), Lesson Practice & Source Exercise Sets (`题型/按章节分类/`), and `组织层/<体系名>.md`
    atoms_by_lesson: dict[str, list[dict[str, Any]]] = defaultdict(list)
    atoms_by_scope: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in cf["atoms"]:
        if a.get("lesson_key"):
            atoms_by_lesson[a["lesson_key"]].append(a)
        if a.get("scope_key"):
            atoms_by_scope[a["scope_key"]].append(a)

    lesson_records: list[dict[str, Any]] = []
    exercise_page_records: list[dict[str, Any]] = []
    org_rel = f"组织层/{system_name}.md"
    org_lines: list[str] = [f"# {source_label}", ""]

    for ch in sf["chapters"]:
        exercise_title_counts = Counter(safe_component(row["title"]) for section in ch.get("sections", [])
                                        for row in section.get("section_exercise_sets", []))
        ch_dir = safe_component(ch["title"])
        org_lines.extend([f"## {ch['title']}", ""])

        # Chapter-level intro if present
        ch_intros = [
            a for a in atoms_by_scope.get(ch["key"], [])
            if a["kind"] == "problem" and a.get("placement") == "chapter-intro"
        ]
        for intro in sorted(ch_intros, key=lambda x: x["source_range"][0]):
            cid = intro["canonical_local_id"]
            org_lines.append(f"- {rel_md_link(org_rel, atom_paths[cid], Path(atom_paths[cid]).stem)}")
        if ch_intros:
            org_lines.append("")

        for sec in ch.get("sections", []):
            sec_dir = safe_component(sec["title"])
            org_lines.extend([f"### {sec['title']}", ""])

            sec_intros = sorted(
                [
                    a for a in atoms_by_scope.get(sec["key"], [])
                    if a["kind"] == "problem" and a.get("placement") == "section-intro"
                ],
                key=lambda x: x["source_range"][0],
            )
            for intro in sec_intros:
                cid = intro["canonical_local_id"]
                org_lines.append(f"- {rel_md_link(org_rel, atom_paths[cid], Path(atom_paths[cid]).stem)}")

            # Build section exercise sets first so lessons can link scope-related exercise pages
            sec_ex_paths: list[str] = []
            for ex_set in sec.get("section_exercise_sets", []):
                ex_name = safe_component(ex_set["title"])
                if exercise_title_counts[ex_name] > 1:
                    ex_name = safe_component(f"{sec_dir} {ex_name}")
                ex_rel = f"题型/按章节分类/{system_name}/{ch_dir}/{ex_name}.md"
                sec_ex_paths.append(ex_rel)
                ex_qs = sorted(
                    [a for a in atoms_by_scope.get(ex_set["key"], []) if a["kind"] == "question"],
                    key=lambda x: x["source_range"][0],
                )
                ex_q_ids = [q["canonical_local_id"] for q in ex_qs]
                ex_props = {
                    "local_id": f"ex:{ex_set['key']}",
                    "node_type": "organizer",
                    "view": "question",
                    "organizer_role": "source-exercise-page",
                    "source_id": source_id,
                    "system_name": system_name,
                    "source": source_label,
                    "title": ex_set["title"],
                    "source_order_preserved": True,
                    "classification_dimension": "source_group",
                    "member_question_local_ids": ex_q_ids,
                }
                ex_body = render_exercise_body(ex_rel, ex_q_ids, atom_paths, (cf.get("exercise_layouts") or {}).get(ex_set["key"]))
                ex_text = render_frontmatter(ex_props) + ex_body + "\n"
                atomic_write_text(output_root / ex_rel, ex_text)
                exercise_page_records.append(
                    {
                        "page_key": ex_set["key"],
                        "role": "section-exercise-set",
                        "title": ex_set["title"],
                        "path": ex_rel,
                        "chapter": ch["title"],
                        "section": sec["title"],
                        "question_local_ids": ex_q_ids,
                        "file_sha256": sha256_text(ex_text),
                        "body_sha256": sha256_text(ex_body),
                    }
                )

            # Build each lesson unit in exact source order
            for l_idx, lesson in enumerate(sec.get("lessons", [])):
                l_key = lesson["key"]
                l_title = lesson["title"]
                l_dir = lesson_dirs.get(l_key, f"知识串联/{system_name}/{ch_dir}/{sec_dir}")
                l_rel = f"{l_dir}/{safe_component(l_title)}.md"
                l_atoms = sorted(atoms_by_lesson.get(l_key, []), key=lambda x: (x["source_range"][0], x["source_range"][1]))

                kps = [a for a in l_atoms if a["kind"] == "knowledge"]
                first_teaching_line = min(
                    (a["source_range"][0] for a in l_atoms
                     if a["kind"] == "knowledge" or (a["kind"] == "question"
                        and a.get("question_role") == "worked-example")),
                    default=10**9,
                )
                lesson_practice_qs = [
                    a for a in l_atoms
                    if a["kind"] == "question" and a.get("question_role") == "lesson-practice"
                ]

                # Create dedicated `<知识点名称>练习.md` if lesson has independent practice exercises
                practice_rel: str | None = None
                if lesson_practice_qs:
                    practice_title = f"{l_title}练习"
                    practice_rel = f"题型/按章节分类/{system_name}/{ch_dir}/{safe_component(practice_title)}.md"
                    p_q_ids = [q["canonical_local_id"] for q in lesson_practice_qs]
                    p_props = {
                        "local_id": f"ex:{l_key}:practice",
                        "node_type": "organizer",
                        "view": "question",
                        "organizer_role": "source-exercise-page",
                        "source_id": source_id,
                        "system_name": system_name,
                        "source": source_label,
                        "title": practice_title,
                        "source_order_preserved": True,
                        "classification_dimension": "chapter",
                        "member_question_local_ids": p_q_ids,
                        "所属组织": [f"[[{org_rel}#{sec['title']}]]"],
                        "相关知识组织": [_wiki_local(l_rel)],
                    }
                    p_body = render_exercise_body(practice_rel, p_q_ids, atom_paths, (cf.get("exercise_layouts") or {}).get(l_key + ":practice"))
                    p_text = render_frontmatter(p_props) + p_body + "\n"
                    atomic_write_text(output_root / practice_rel, p_text)
                    exercise_page_records.append(
                        {
                            "page_key": f"{l_key}:practice",
                            "role": "lesson-practice",
                            "title": practice_title,
                            "path": practice_rel,
                            "chapter": ch["title"],
                            "section": sec["title"],
                            "related_lesson_key": l_key,
                            "question_local_ids": p_q_ids,
                            "file_sha256": sha256_text(p_text),
                            "body_sha256": sha256_text(p_body),
                        }
                    )

                direct_practice_paths: list[str] = [practice_rel] if practice_rel else _match_section_exercise_paths(sec, sec_ex_paths, lesson)

                # Render LLM-authored hierarchical lesson layout if declared (v3); else chronological fallback
                llm_layouts: dict[str, list[dict[str, Any]]] = cf.get("lesson_layouts") or {}
                custom_layout = llm_layouts.get(l_key)
                atom_by_cid = {x["canonical_local_id"]: x for x in cf["atoms"]}
                tip_ids_set = {t["local_id"] for t in cf.get("tips", [])}

                body_blocks: list[str] = [f"# {l_title}"]
                teaching_seq_meta: list[dict[str, str]] = []
                leading_problems: list[dict[str, Any]] = []

                if custom_layout:
                    seen_main_teaching = False
                    subject_reference_parents = set()
                    for blk in custom_layout:
                        if blk["type"] == "heading":
                            body_blocks.append(f"{'#' * blk['level']} {blk['text']}")
                        elif blk["type"] == "embed":
                            eid = blk["local_id"]
                            body_blocks.append(rel_md_link(l_rel, atom_paths[eid], "", embed=True))
                            if eid in view_by_id:
                                seen_main_teaching = True
                                teaching_seq_meta.append({"role": "knowledge-excerpt", "local_id": eid,
                                    "knowledge_local_id": view_by_id[eid]["knowledge_local_id"]})
                            elif eid in tip_ids_set:
                                teaching_seq_meta.append({"role": "tip", "local_id": eid})
                            elif eid in atom_by_cid:
                                obj = atom_by_cid[eid]
                                if obj["kind"] == "knowledge":
                                    seen_main_teaching = True
                                    teaching_seq_meta.append({"role": "knowledge", "local_id": eid})
                                elif obj["kind"] == "problem":
                                    if not seen_main_teaching:
                                        leading_problems.append(obj)
                                    teaching_seq_meta.append({"role": obj.get("placement", "problem"), "local_id": eid})
                                elif obj["kind"] == "question":
                                    seen_main_teaching = True
                                    teaching_seq_meta.append({"role": "worked-example", "local_id": eid})
                            parent = view_by_id.get(eid, {}).get("knowledge_local_id", eid)
                            if parent not in subject_reference_parents:
                                subject_reference_parents.add(parent)
                                for card in physics.get("cards", []):
                                    if card["knowledge_local_id"] == parent:
                                        body_blocks.append(rel_md_link(l_rel, atom_paths[card["local_id"]], "", embed=True))
                                        teaching_seq_meta.append({"role": "subject-reference", "local_id": card["local_id"],
                                                                  "knowledge_local_id": parent})
                    if direct_practice_paths:
                        body_blocks.append("## 本节练习")
                        for dp in direct_practice_paths:
                            body_blocks.append(rel_md_link(l_rel, dp, "", embed=True))
                else:
                    # Fallback chronological composition when caller omits explicit `lesson_layouts`
                    if l_idx == 0:
                        for intro in sec_intros:
                            leading_problems.append(intro)
                    for a in l_atoms:
                        if a["kind"] == "problem" and a.get("placement") != "section-intro":
                            if a["source_range"][0] < first_teaching_line:
                                if a["canonical_local_id"] not in {x["canonical_local_id"] for x in leading_problems}:
                                    leading_problems.append(a)

                    leading_ids = {x["canonical_local_id"] for x in leading_problems}
                    teaching_items = [
                        a for a in l_atoms
                        if a["kind"] in {"knowledge", "problem", "question"}
                        and a["canonical_local_id"] not in leading_ids
                        and not (a["kind"] == "question" and a.get("question_role") == "lesson-practice")
                    ]

                    if leading_problems:
                        body_blocks.append("## 情境引入与思考")
                        for lp in leading_problems:
                            body_blocks.append(rel_md_link(l_rel, atom_paths[lp["canonical_local_id"]], "", embed=True))

                    body_blocks.append("## 知识讲解")
                    prev_sub = None
                    for item in teaching_items:
                        cid = item["canonical_local_id"]
                        if item["kind"] == "knowledge":
                            body_blocks.append(f"### {item['title']}")
                            body_blocks.append(rel_md_link(l_rel, atom_paths[cid], "", embed=True))
                            teaching_seq_meta.append({"role": "knowledge", "local_id": cid})
                            prev_sub = "knowledge"
                        elif item["kind"] == "problem":
                            if item.get("placement") == "mid-intro":
                                body_blocks.append(f"### 情境引入：{item['title']}")
                                prev_sub = "mid-intro"
                            else:
                                if prev_sub != "post-problem":
                                    body_blocks.append("### 后置问题")
                                prev_sub = "post-problem"
                            body_blocks.append(rel_md_link(l_rel, atom_paths[cid], "", embed=True))
                            teaching_seq_meta.append({"role": item.get("placement", "post-problem"), "local_id": cid})
                        elif item["kind"] == "question":
                            if prev_sub != "example":
                                body_blocks.append("### 例题")
                            body_blocks.append(rel_md_link(l_rel, atom_paths[cid], "", embed=True))
                            teaching_seq_meta.append({"role": "worked-example", "local_id": cid})
                            prev_sub = "example"

                        for tip in tips_after_atom.get(cid, []):
                            if tip.get("lesson_key") in (None, l_key):
                                body_blocks.append(rel_md_link(l_rel, atom_paths[tip["local_id"]], "", embed=True))
                                teaching_seq_meta.append({"role": "tip", "local_id": tip["local_id"]})

                    if direct_practice_paths:
                        body_blocks.append("## 本节练习")
                        for dp in direct_practice_paths:
                            body_blocks.append(rel_md_link(l_rel, dp, "", embed=True))

                kp_local_ids = [k["canonical_local_id"] for k in kps]
                l_props: dict[str, Any] = {
                    "local_id": f"lesson:{l_key}",
                    "node_type": "organizer",
                    "view": "knowledge",
                    "organizer_role": "lesson-unit",
                    "source_id": source_id,
                    "system_name": system_name,
                    "source": source_label,
                    "lesson_key": l_key,
                    **({"chapter_key": ch["key"], "chapter_title": ch["title"],
                        "section_key": sec["key"], "section_title": sec["title"], "unit_role": "lesson"}
                       if book.get("layout_contract") == "hierarchical-v1" else {}),
                    "title": l_title,
                    "learning_objective": _derive_learning_objective(lesson.get("learning_objective"), kps),
                    "knowledge_local_id": kp_local_ids[0] if kp_local_ids else None,
                    "knowledge_local_ids": kp_local_ids,
                    "所属组织": [f"[[{org_rel}#{sec['title']}]]"],
                }
                if direct_practice_paths:
                    l_props["相关练习组织"] = [_wiki_local(dp) for dp in direct_practice_paths]
                if sec_ex_paths:
                    l_props["相关练习组织（范围关联）"] = [_wiki_local(p) for p in sec_ex_paths]

                l_body = "\n\n".join(body_blocks)
                l_text = render_frontmatter(l_props) + l_body + "\n"
                atomic_write_text(output_root / l_rel, l_text)
                lesson_records.append(
                    {
                        "lesson_key": l_key,
                        "title": l_title,
                        "path": l_rel,
                        "chapter": ch["title"],
                        "section": sec["title"],
                        "section_intro_id": sec_intros[0]["canonical_local_id"] if (l_idx == 0 and sec_intros) else None,
                        "leading_problem_ids": [x["canonical_local_id"] for x in leading_problems],
                        "teaching_sequence": teaching_seq_meta,
                        "knowledge_local_ids": kp_local_ids,
                        "practice_page_path": practice_rel or (direct_practice_paths[0] if len(direct_practice_paths) == 1 else None),
                        "direct_practice_paths": direct_practice_paths,
                        "scope_exercise_paths": sec_ex_paths,
                        "file_sha256": sha256_text(l_text),
                        "body_sha256": sha256_text(l_body),
                    }
                )
                org_lines.append(f"- {rel_md_link(org_rel, l_rel, l_title)}")

            for ex_set, ex_rel in zip(sec.get("section_exercise_sets", []), sec_ex_paths):
                org_lines.append(f"- {rel_md_link(org_rel, ex_rel, ex_set['title'])}")
            org_lines.append("")

        # Extension units (e.g. 阅读与思考 / 探究与发现)
        for ext in ch.get("extension_units", []):
            e_key = ext["key"]
            e_title = ext["title"]
            e_rel = f"知识串联/{system_name}/{ch_dir}/{safe_component(e_title)}（学习单元）.md"
            e_atoms = sorted(atoms_by_lesson.get(e_key, []), key=lambda x: x["source_range"][0])
            e_kp_objs = [a for a in e_atoms if a["kind"] == "knowledge"]
            e_kps = [a["canonical_local_id"] for a in e_kp_objs]
            e_blocks = [f"# {e_title}", "## 知识讲解"]
            for a in e_atoms:
                if a["kind"] in {"knowledge", "problem", "question"}:
                    e_blocks.append(rel_md_link(e_rel, atom_paths[a["canonical_local_id"]], "", embed=True))
            e_sequence = [{"role": a["kind"], "local_id": a["canonical_local_id"]} for a in e_atoms if a["kind"] in {"knowledge", "problem", "question"}]
            if e_key not in whole_source_units and (cf.get("lesson_layouts") or {}).get(e_key):
                e_blocks, e_sequence = [f"# {e_title}"], []
                for block in cf["lesson_layouts"][e_key]:
                    if block["type"] == "heading":
                        e_blocks.append("#" * block["level"] + " " + block["text"])
                    else:
                        eid = block["local_id"]
                        e_blocks.append(rel_md_link(e_rel, atom_paths[eid], "", embed=True))
                        entry = {"local_id": eid, "role": "knowledge-excerpt" if eid in view_by_id else
                                 ("tip" if any(t["local_id"] == eid for t in cf.get("tips", [])) else
                                  next(a["kind"] for a in cf["atoms"] if a["canonical_local_id"] == eid))}
                        if eid in view_by_id:
                            entry["knowledge_local_id"] = view_by_id[eid]["knowledge_local_id"]
                        e_sequence.append(entry)
            if e_key in whole_source_units:
                # Preserve the whole reviewed interval, including internal
                # headings, examples, answers and conclusion, in source order.
                reading_skip = {n for exc in sf.get("excluded_ranges", [])
                                for n in range(exc["start"], exc["end"] + 1)}
                raw_reading = slice_source_ranges(lines, [ext["content_range"]], skip_lines=reading_skip)
                reading_body, _ = rewrite_images_into_pool(
                    raw_reading, source_md_dir=raw_md_dir, chunk_out=output_root,
                    note_rel_path=e_rel, container_dir=f"知识串联/{system_name}")
                for atom in e_atoms:
                    reading_anchors = [{key: value for key, value in anchor.items()
                                        if key not in {"display_text", "strip_footnote_lines"}}
                                       for anchor in inline_anchors_by_kp.get(atom["canonical_local_id"], [])]
                    reading_body, _ = inject_safe_inline_links(
                        reading_body, reading_anchors, from_rel=e_rel, atom_paths=atom_paths)
                e_blocks = [f"# {e_title}", reading_body.strip()]
                e_sequence = []
            e_props = {
                "local_id": f"lesson:{e_key}",
                "node_type": "organizer",
                "view": "knowledge",
                "organizer_role": "lesson-unit",
                "source_id": source_id,
                "system_name": system_name,
                "source": source_label,
                "lesson_key": e_key,
                "chapter_key": ch["key"], "chapter_title": ch["title"],
                "unit_role": ext.get("unit_role", "reading"),
                "canvas_eligible": False,
                "source_activity_label": ext.get("source_activity_label", e_title),
                "title": e_title,
                "learning_objective": _derive_learning_objective(ext.get("learning_objective"), e_kp_objs),
                "knowledge_local_id": e_kps[0] if e_kps else None,
                "knowledge_local_ids": e_kps,
                "所属组织": [f"[[{org_rel}#{ch['title']}]]"],
            }
            if e_key in whole_source_units:
                e_props["presentation"] = "whole-source"
            e_body = "\n\n".join(e_blocks)
            e_text = render_frontmatter(e_props) + e_body + "\n"
            atomic_write_text(output_root / e_rel, e_text)
            lesson_records.append(
                {
                    "lesson_key": e_key,
                    "title": e_title,
                    "path": e_rel,
                    "chapter": ch["title"],
                    "section": None,
                    "is_extension": True,
                    "presentation": ext.get("presentation", "atom-embeds"),
                    "source_range": ext.get("content_range"),
                    "knowledge_local_ids": e_kps,
                    "teaching_sequence": e_sequence,
                    "practice_page_path": None,
                    "scope_exercise_paths": [],
                    "file_sha256": sha256_text(e_text),
                    "body_sha256": sha256_text(e_body),
                }
            )
            org_lines.extend([f"### {e_title}", "", f"- {rel_md_link(org_rel, e_rel, e_title)}", ""])

        # Chapter exercise sets (e.g. 复习参考题)
        for cex in ch.get("chapter_exercise_sets", []):
            cex_rel = f"题型/按章节分类/{system_name}/{ch_dir}/{safe_component(cex['title'])}.md"
            cex_qs = sorted(
                [a for a in atoms_by_scope.get(cex["key"], []) if a["kind"] == "question"],
                key=lambda x: x["source_range"][0],
            )
            cex_q_ids = [q["canonical_local_id"] for q in cex_qs]
            cex_props = {
                "local_id": f"ex:{cex['key']}",
                "node_type": "organizer",
                "view": "question",
                "organizer_role": "source-exercise-page",
                "source_id": source_id,
                "system_name": system_name,
                "source": source_label,
                "title": cex["title"],
                "source_order_preserved": True,
                "classification_dimension": "source_group",
                "member_question_local_ids": cex_q_ids,
            }
            cex_body = render_exercise_body(cex_rel, cex_q_ids, atom_paths, (cf.get("exercise_layouts") or {}).get(cex["key"]))
            cex_text = render_frontmatter(cex_props) + cex_body + "\n"
            atomic_write_text(output_root / cex_rel, cex_text)
            exercise_page_records.append(
                {
                    "page_key": cex["key"],
                    "role": "chapter-exercise-set",
                    "title": cex["title"],
                    "path": cex_rel,
                    "chapter": ch["title"],
                    "section": None,
                    "question_local_ids": cex_q_ids,
                    "file_sha256": sha256_text(cex_text),
                    "body_sha256": sha256_text(cex_body),
                }
            )
            org_lines.extend([f"### {cex['title']}", "", f"- {rel_md_link(org_rel, cex_rel, cex['title'])}", ""])

    org_props = {
        "local_id": f"org:{source_id}",
        "node_type": "organization-layer",
        "source_id": source_id,
        "system_name": system_name,
        "source": source_label,
        "title": system_name,
    }
    org_body = navigation_body(sf, cf["atoms"], lesson_records, exercise_page_records, atom_paths, org_rel)
    org_text = render_frontmatter(org_props) + org_body + "\n"
    atomic_write_text(output_root / org_rel, org_text)

    # 7. Generate complete cover-to-cover readable book (`<完整书名>.md` at chunk_out root)
    #    embedding all chapters/sections directly in exact original page order without creating
    #    chapter subfolders inside `组织层/`.
    raw_reader_title = safe_component(str(book.get("book_title") or source_label))
    reader_title = f"{raw_reader_title}（完整阅读）" if raw_reader_title == system_name else raw_reader_title
    reader_root_rel = f"{reader_title}.md"
    reader_chapter_rels: list[str] = []
    root_reader_blocks: list[str] = []

    lesson_path_by_key = {rec["lesson_key"]: rec["path"] for rec in lesson_records}
    ex_path_by_key = {rec["page_key"]: rec["path"] for rec in exercise_page_records}

    for ch in sf["chapters"]:
        ch_title = ch["title"]
        ch_blocks, prefix_blocks = reader_blocks(
            ch, cf["atoms"], lesson_records, exercise_page_records, atom_paths, reader_root_rel, reader_root_rel
        )
        root_reader_blocks.extend(prefix_blocks)
        root_reader_blocks.append(f"# {ch_title}")
        root_reader_blocks.extend(ch_blocks)

    root_reader_props = {
        "local_id": f"reader:{source_id}:book-root",
        "node_type": "book-reader",
        "organizer_role": "full-book-reader",
        "source_id": source_id,
        "system_name": system_name,
        "source": source_label,
        "title": reader_title,
        "chapter_count": len(sf["chapters"]),
    }
    root_reader_body = "\n\n".join(root_reader_blocks).strip()
    root_reader_text = render_frontmatter(root_reader_props) + root_reader_body + "\n"
    atomic_write_text(output_root / reader_root_rel, root_reader_text)

    # Save materialization index into staging (never polluting chunk_out with hidden metadata)
    mat_index = seal_artifact(
        {
            "schema_version": "chunks-materialization-index/v1",
            "book": book,
            "hierarchy": sf["chapters"],
            "source": sf["source"],
            "raw_markdown_sha256": sf["raw_markdown_sha256"],
            "structure_final_sha256": sha256_file(structure_final_path),
            "chunk_final_sha256": sha256_file(chunk_final_path),
            "semantics_final_sha256": sha256_file(semantics_final_path),
            "output_root": str(output_root),
            "atoms": atom_records,
            "lessons": lesson_records,
            "exercise_pages": exercise_page_records,
            "exercise_layouts": cf.get("exercise_layouts") or {},
            "exposition_views": exposition_view_records,
            "tip_consumptions": cf.get("tip_consumptions") or [],
            "teaching_excerpt_audit": cf.get("teaching_excerpt_audit") or [],
            "organization_page": {
                "path": org_rel,
                "file_sha256": sha256_text(org_text),
                "body_sha256": sha256_text(org_body),
            },
            "full_book_reader": {
                "title": reader_title,
                "root_path": reader_root_rel,
                "chapter_paths": reader_chapter_rels,
                "file_sha256": sha256_text(root_reader_text),
            },
            "concept_ownership": sem["concept_ownership"],
            "relations": sem["relations"],
            **({"subject_review": physics} if physics else {}),
            "gleaning_audit": sem.get("gleaning_audit"),
            "granularity_advisories": cf.get("granularity_advisories", []),
            "transition_audit": cf.get("transition_audit"),
            "v3_metrics": {
                "llm_lesson_layouts_used": len(cf.get("lesson_layouts") or {}),
                "inline_links_injected": total_inline_links_injected,
            },
        }
    )
    target_staging = (staging_root or structure_final_path.parent).expanduser().resolve()
    atomic_write_json(target_staging / "materialization-index.json", mat_index)
    return mat_index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("structure_final", type=Path)
    parser.add_argument("chunk_final", type=Path)
    parser.add_argument("semantics_final", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--staging-root", type=Path)
    args = parser.parse_args(argv)
    idx = materialize_chunks(
        args.structure_final,
        args.chunk_final,
        args.semantics_final,
        args.output_root,
        args.staging_root,
    )
    print(
        json.dumps(
            {
                "status": "materialized",
                "atoms": len(idx["atoms"]),
                "lessons": len(idx["lessons"]),
                "exercise_pages": len(idx["exercise_pages"]),
                "artifact_sha256": idx["artifact_sha256"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
