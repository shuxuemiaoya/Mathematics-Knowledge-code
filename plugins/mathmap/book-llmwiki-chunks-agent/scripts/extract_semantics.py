#!/usr/bin/env python3
"""Prepare and finalize GraphRAG Multi-Pass Gleaning concept/formula/focus extraction and relations.

v3 upgrades (GraphRAG Gleaning + Propositional Cards + KGGen Entity Resolution + Inline Anchors):
- `prepare_semantics_jobs()` attaches deterministic per-KP `recall_signals` (`formula_notation_signals`
  and `concept_definition_signals`) and numbered body lines so the LLM sees EVERY candidate formula,
  notation table, and definition cue before Pass 1 extraction.
- `finalize_semantics()` runs `audit_semantics_gleaning()` across every KP:
  - Always writes `gleaning-job.json` whenever any formula or concept signal is unaccounted for;
  - In v2 (`schema_version == "chunks-semantics-review/v2"`) or `--strict-gleaning`, BLOCKS if ANY
    formula or concept signal is neither covered by an extraction nor explicitly disposed with rationale!
- Supports `inline_anchors` per KP so `materialize_chunks.py` inserts safe first-occurrence links
  from `知识点/*.md` to extracted `概念-*`, `公式-*`, and `约定-*` (matching Chapter 2 gold standard).
- Supports KGGen-style cross-KP shared concept/formula alignment (merging excerpts & `source_knowledge_ids`).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    atomic_write_json,
    load_json,
    normalize_atom_ranges,
    normalize_source_lines,
    seal_artifact,
    sha256_file,
    sha256_text,
    slice_source_ranges,
    strip_leading_activity_marker,
    validate_clean_title,
    validate_v2_body,
    verify_sealed_artifact,
)
from recall_scanner import (
    audit_semantics_gleaning,
    scan_atom_footnote_signals,
    scan_knowledge_body_signals,
)
from teaching_excerpts import knowledge_body

from inline_anchors import find_anchor_span
from init_chunks import artifact_subject, subject_profile
from subject_review import validate_review, prompt_context

VALID_RELATION_TYPES = {
    "prerequisite",
    "motivates",
    "derives",
    "continuation",
    "uses_convention",
    "has_tip",
    "practices",
}

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def _has_cycle(edges: list[tuple[str, str]]) -> bool:
    adj: dict[str, list[str]] = {}
    for u, v in edges:
        adj.setdefault(u, []).append(v)
    state: dict[str, int] = {}

    def dfs(node: str) -> bool:
        state[node] = 1
        for nxt in adj.get(node, []):
            st = state.get(nxt, 0)
            if st == 1 or (st == 0 and dfs(nxt)):
                return True
        state[node] = 2
        return False

    for n in list(adj):
        if state.get(n, 0) == 0 and dfs(n):
            return True
    return False



def annotation_evidence(cf, lines, skip_lines):
    refs = []
    for field, kind in [("conventions", "convention"), ("tips", "tip")]:
        for item in cf.get(field, []):
            ranges = item.get("source_ranges") or ([item["source_range"]] if item.get("source_range") else [])
            evidence = slice_source_ranges(lines, ranges, skip_lines=skip_lines) if ranges else item.get("excerpt", item.get("body", ""))
            refs.append({**item, "kind": kind, "excerpt": evidence})
    return refs


def prepare_semantics_jobs(chunk_final_path: Path, output_dir: Path) -> dict[str, Any]:
    cf = load_json(chunk_final_path)
    if not verify_sealed_artifact(cf) or cf.get("status") != "passed":
        raise ValueError("chunk-final.json is invalid or not passed")
    raw_md = Path(cf["paths"]["raw_markdown"])
    lines = normalize_source_lines(raw_md.read_text(encoding="utf-8-sig"))

    skip_lines = set(cf.get("excluded_lines", []))
    strip_hdr_lines = set(cf.get("strip_heading_prefix_lines", []))

    kp_jobs = []
    total_formula_signals = 0
    total_concept_signals = 0
    for atom in cf["atoms"]:
        if atom["kind"] == "knowledge":
            ranges = normalize_atom_ranges(atom)
            body_text = knowledge_body(atom, lines, skip_lines=skip_lines,
                                       strip_heading_prefix_lines=strip_hdr_lines)
            kid = atom["canonical_local_id"]
            signals = scan_knowledge_body_signals(body_text, kid)
            total_formula_signals += len(signals["formula_notation_signals"])
            total_concept_signals += len(signals["concept_definition_signals"])
            body_numbered = [
                {"line": idx, "text": ln}
                for idx, ln in enumerate(body_text.splitlines(), start=1)
            ]
            kp_jobs.append(
                {
                    "knowledge_local_id": kid,
                    "title": atom["title"],
                    "learning_objective": atom["learning_objective"],
                    "source_range": atom["source_range"],
                    "source_ranges": ranges,
                    "body_sha256": sha256_text(body_text),
                    "body_text": body_text,
                    "numbered_body_lines": body_numbered,
                    "recall_signals": signals,
                }
            )

    # Include full body & signals for problem atoms so post-problem formulas/properties
    # (e.g., 思考/探究 self-checks after examples) can supply verbatim excerpts WITHOUT
    # forcing Pass 2 to pack problem atoms back into 知识点/.
    problem_refs = []
    for a in cf["atoms"]:
        if a["kind"] != "problem":
            continue
        p_body = strip_leading_activity_marker(
            slice_source_ranges(
                lines,
                normalize_atom_ranges(a),
                skip_lines=skip_lines,
                strip_heading_prefix_lines=strip_hdr_lines,
            )
        )
        pid = a["canonical_local_id"]
        problem_refs.append(
            {
                "local_id": pid,
                "title": a.get("title", ""),
                "activity_prefix": a.get("activity_prefix", ""),
                "scope_key": a.get("scope_key", ""),
                "lesson_key": a.get("lesson_key", ""),
                "placement": a.get("placement", ""),
                "source_range": a["source_range"],
                "body_text": p_body,
                "numbered_body_lines": [
                    {"line": idx, "text": ln}
                    for idx, ln in enumerate(p_body.splitlines(), start=1)
                ],
                "recall_signals": scan_knowledge_body_signals(p_body, pid),
            }
        )
    annotation_refs = annotation_evidence(cf, lines, skip_lines)
    convention_refs = [a for a in annotation_refs if a["kind"] == "convention"]
    qa_refs = []
    for a in cf["atoms"]:
        if a["kind"] not in {"question", "answer"}:
            continue
        qa_body = slice_source_ranges(
            lines,
            normalize_atom_ranges(a),
            skip_lines=skip_lines,
            strip_heading_prefix_lines=strip_hdr_lines,
        )
        fn_sigs = scan_atom_footnote_signals(qa_body, a["canonical_local_id"])
        if fn_sigs:
            qa_refs.append(
                {
                    "local_id": a["canonical_local_id"],
                    "kind": a["kind"],
                    "scope_key": a.get("scope_key", ""),
                    "lesson_key": a.get("lesson_key", ""),
                    "knowledge_local_ids": a.get("knowledge_local_ids", []),
                    "question_local_id": a.get("question_canonical_id") if a["kind"] == "answer" else None,
                    "source_range": a["source_range"],
                    "body_text": qa_body,
                    "footnote_signals": fn_sigs,
                }
            )

    subject = artifact_subject(cf["book"])
    subject_rules = prompt_context(subject)
    bundle = seal_artifact(
        {
            "schema_version": "chunks-semantics-jobs/v2",
            "prompt_file": str(PROMPTS_DIR / "03_semantics_gleaning.md"),
            "chunk_final_sha256": sha256_file(chunk_final_path),
            "knowledge_count": len(kp_jobs),
            "total_formula_signals": total_formula_signals,
            "total_concept_signals": total_concept_signals,
            "knowledge_jobs": kp_jobs,
            "problem_atoms": problem_refs,
            "question_answer_footnote_atoms": qa_refs,
            "conventions": convention_refs,
            "tips": [a for a in annotation_refs if a["kind"] == "tip"],
            **subject_rules,
            "instructions": (
                "Follow prompts/03_semantics_gleaning.md (GraphRAG Multi-Pass Gleaning). "
                "For every knowledge atom: (1) extract exactly 1 concise focus card; "
                "(2) extract ALL directly supported concepts (`subtype: 'concept'`) AND formulas/notation tables "
                "(`subtype: 'formula'`, including standard symbol tables like 常用数集及其记法 and formal expressions); "
                "(3) account for EVERY formula/concept signal and every convention/tip candidate using source evidence or explicit review. "
                "Use `covered_signal_ids` "
                "or `signal_dispositions`; (4) declare `inline_anchors` for safe prose linking; "
                "(5) emit evidence-backed relations including multi-target `motivates`."
            ),
        }
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(output_dir / "semantics-jobs.json", bundle)
    return bundle


def finalize_semantics(
    chunk_final_path: Path,
    review_path: Path,
    output_dir: Path,
    *,
    strict_gleaning: bool | None = None,
) -> dict[str, Any]:
    cf = load_json(chunk_final_path)
    rev = load_json(review_path)
    if not verify_sealed_artifact(cf) or cf.get("status") != "passed":
        raise ValueError("chunk-final.json is invalid or not passed")
    if rev.get("review_method") != "llm":
        raise ValueError("semantics-review.json must declare review_method: 'llm'")
    if rev.get("chunk_final_sha256") != sha256_file(chunk_final_path):
        raise ValueError("semantics-review.json chunk_final_sha256 mismatch")

    # Auto-enable strict GraphRAG gleaning gate for v2 reviews unless explicitly overridden
    enforce_gleaning = (
        strict_gleaning
        if strict_gleaning is not None
        else (rev.get("schema_version") == "chunks-semantics-review/v2")
    )

    raw_md = Path(cf["paths"]["raw_markdown"])
    lines = normalize_source_lines(raw_md.read_text(encoding="utf-8-sig"))
    source_label = cf["book"]["source_label"]

    skip_lines = set(cf.get("excluded_lines", []))
    strip_hdr_lines = set(cf.get("strip_heading_prefix_lines", []))

    kp_map = {
        a["canonical_local_id"]: {
            "atom": a,
            "body": knowledge_body(a, lines, skip_lines=skip_lines,
                                   strip_heading_prefix_lines=strip_hdr_lines),
        }
        for a in cf["atoms"]
        if a["kind"] == "knowledge"
    }
    problem_map = {
        a["canonical_local_id"]: {
            "atom": a,
            "body": strip_leading_activity_marker(
                slice_source_ranges(
                    lines,
                    normalize_atom_ranges(a),
                    skip_lines=skip_lines,
                    strip_heading_prefix_lines=strip_hdr_lines,
                )
            ),
        }
        for a in cf["atoms"]
        if a["kind"] == "problem"
    }
    qa_map = {
        a["canonical_local_id"]: {
            "atom": a,
            "body": slice_source_ranges(
                lines,
                normalize_atom_ranges(a),
                skip_lines=skip_lines,
                strip_heading_prefix_lines=strip_hdr_lines,
            ),
        }
        for a in cf["atoms"]
        if a["kind"] in {"question", "answer"}
    }
    all_ids = {a["canonical_local_id"] for a in cf["atoms"]}
    all_ids.update(c["local_id"] for c in cf.get("conventions", []))
    all_ids.update(t["local_id"] for t in cf.get("tips", []))
    alias_to_canon = {a["local_id"]: a["canonical_local_id"] for a in cf["atoms"]}
    for c in cf.get("conventions", []):
        alias_to_canon[c["local_id"]] = c["local_id"]
    for t in cf.get("tips", []):
        alias_to_canon[t["local_id"]] = t["local_id"]

    annotations = annotation_evidence(cf, lines, skip_lines)
    errors: list[dict[str, Any]] = []
    seen_kps: set[str] = set()
    concepts_by_id: dict[str, dict[str, Any]] = {}
    focuses_by_kp: dict[str, dict[str, Any]] = {}
    concept_ownership: dict[str, dict[str, Any]] = {}
    inline_anchors_by_kp: dict[str, list[dict[str, str]]] = {}
    gleaning_results: list[dict[str, Any]] = []

    for entry in rev.get("knowledge_semantics", []):
        raw_kid = entry.get("knowledge_local_id", "")
        kid = alias_to_canon.get(raw_kid, raw_kid)
        if kid not in kp_map:
            errors.append({"gate": "semantics_kp", "detail": f"unknown_knowledge_local_id:{raw_kid}"})
            continue
        if kid in seen_kps:
            errors.append({"gate": "semantics_kp", "detail": f"duplicate_semantics_entry:{kid}"})
            continue
        seen_kps.add(kid)

        kp_body = kp_map[kid]["body"]
        kp_title = kp_map[kid]["atom"]["title"]
        focus = entry.get("focus") or {}
        f_text = (focus.get("text") or "").strip()
        f_excerpt = (focus.get("excerpt") or "").strip()
        if not f_excerpt or f_excerpt not in kp_body:
            errors.append({"gate": "D9_focus_excerpt", "local_id": kid, "detail": "focus_excerpt_not_in_kp_body"})
        for issue in validate_v2_body("focus", f_text, source_label):
            errors.append({"gate": "D9_focus_body", "local_id": kid, "detail": issue})

        focus_id = "LH" + kid[2:] if kid.startswith("LK") else f"LH_{kid}"
        focuses_by_kp[kid] = {
            "local_id": focus_id,
            "knowledge_local_id": kid,
            "title": kp_title,
            "body": f_text,
            "excerpt": f_excerpt,
            "body_sha256": sha256_text(f_text),
        }

        # Accept both unified `concepts` list and optional separate `formulas` convenience list
        raw_items: list[dict[str, Any]] = list(entry.get("concepts", []))
        for fitem in entry.get("formulas", []):
            fc = dict(fitem)
            fc.setdefault("subtype", "formula")
            raw_items.append(fc)

        owned_cids: list[str] = []
        for citem in raw_items:
            cid = citem.get("local_id")
            sub = citem.get("subtype")
            ctitle = citem.get("title", "")
            cexcerpt = (citem.get("excerpt") or "").strip()
            cdef = (citem.get("definition") or "").strip()
            if not cid:
                errors.append({"gate": "D9_concept_id", "local_id": kid, "detail": "missing_concept_local_id"})
                continue
            if sub not in {"concept", "formula"}:
                errors.append({"gate": "D9_concept_subtype", "local_id": cid, "detail": f"invalid_subtype:{sub}"})
                continue
            for ti in validate_clean_title(ctitle, sub):
                errors.append({"gate": "D9_concept_title", "local_id": cid, "detail": ti})
            kp_atom = kp_map[kid]["atom"]
            raw_src_atom = str(citem.get("source_atom_id") or "").strip()
            src_atom_id = alias_to_canon.get(raw_src_atom, raw_src_atom) if raw_src_atom else ""
            excerpt_ok = False
            if cexcerpt:
                if src_atom_id:
                    if src_atom_id == kid:
                        excerpt_ok = cexcerpt in kp_body
                    elif src_atom_id in problem_map or src_atom_id in qa_map:
                        src_rec = problem_map.get(src_atom_id) or qa_map[src_atom_id]
                        src_atom = src_rec["atom"]
                        same_ctx = (
                            (kp_atom.get("lesson_key") and src_atom.get("lesson_key") == kp_atom.get("lesson_key"))
                            or (kp_atom.get("scope_key") and src_atom.get("scope_key") == kp_atom.get("scope_key"))
                            or (kid in (src_atom.get("knowledge_local_ids") or []))
                        )
                        excerpt_ok = bool(same_ctx and cexcerpt in src_rec["body"])
                else:
                    if cexcerpt in kp_body:
                        excerpt_ok = True
                    else:
                        excerpt_ok = any(
                            (
                                (kp_atom.get("lesson_key") and p_rec["atom"].get("lesson_key") == kp_atom.get("lesson_key"))
                                or (kp_atom.get("scope_key") and p_rec["atom"].get("scope_key") == kp_atom.get("scope_key"))
                            )
                            and cexcerpt in p_rec["body"]
                            for p_rec in problem_map.values()
                        )
            if not excerpt_ok:
                errors.append({"gate": "D9_concept_excerpt", "local_id": cid, "detail": "concept_excerpt_not_in_kp_or_lesson_problem_body"})
            for bi in validate_v2_body("concept_formula", cdef, source_label):
                errors.append({"gate": "D9_concept_body", "local_id": cid, "detail": bi})

            if cid in concepts_by_id:
                existing = concepts_by_id[cid]
                if existing["title"] != ctitle or existing["subtype"] != sub:
                    errors.append({"gate": "D9_concept_conflict", "local_id": cid, "detail": "inconsistent_shared_concept"})
                if kid not in existing["source_knowledge_ids"]:
                    existing["source_knowledge_ids"].append(kid)
                if cexcerpt and cexcerpt not in existing["excerpts"]:
                    existing["excerpts"].append(cexcerpt)
            else:
                concepts_by_id[cid] = {
                    "local_id": cid,
                    "subtype": sub,
                    "title": ctitle,
                    "definition": cdef,
                    "excerpt": cexcerpt,
                    "excerpts": [cexcerpt] if cexcerpt else [],
                    "source_knowledge_ids": [kid],
                }
            if cid not in owned_cids:
                owned_cids.append(cid)

        # GraphRAG Gleaning recall accounting per KP
        g_res = audit_semantics_gleaning(
            kid,
            kp_body,
            raw_items,
            entry.get("signal_dispositions"),
            extracted_annotations=[a for a in annotations
                                   if kid in a.get("source_knowledge_ids", [])],
        )
        gleaning_results.append(g_res)
        if enforce_gleaning:
            if g_res["unaccounted_concept_signals"]:
                errors.append(
                    {
                        "gate": "D9_gleaning_unaccounted_concept",
                        "local_id": kid,
                        "detail": [s["signal_id"] for s in g_res["unaccounted_concept_signals"]],
                    }
                )
            if g_res["unaccounted_formula_signals"]:
                errors.append(
                    {
                        "gate": "D9_gleaning_unaccounted_formula",
                        "local_id": kid,
                        "detail": [s["signal_id"] for s in g_res["unaccounted_formula_signals"]],
                    }
                )

        if enforce_gleaning and g_res["unaccounted_annotation_signals"]:
            errors.append({"gate": "D9_gleaning_unaccounted_annotation", "local_id": kid,
                           "detail": [x["signal_id"] for x in g_res["unaccounted_annotation_signals"]]})

        # Collect inline_anchors (validated after all concepts are registered)
        if entry.get("inline_anchors"):
            anchors_clean: list[dict[str, Any]] = []
            for anc in entry["inline_anchors"]:
                atex = str(anc.get("anchor_text") or "").strip()
                tgt = str(anc.get("target_local_id") or "").strip()
                if not atex or not tgt:
                    errors.append({"gate": "inline_anchor", "local_id": kid, "detail": f"invalid_inline_anchor:{anc}"})
                    continue
                cleaned_anc: dict[str, Any] = {"anchor_text": atex, "target_local_id": alias_to_canon.get(tgt, tgt)}
                if anc.get("anchor_scope"):
                    cleaned_anc["anchor_scope"] = anc["anchor_scope"]
                if anc.get("display_text"):
                    cleaned_anc["display_text"] = str(anc["display_text"]).strip()
                if anc.get("strip_footnote_lines"):
                    cleaned_anc["strip_footnote_lines"] = [str(s) for s in anc["strip_footnote_lines"] if str(s).strip()]
                anchors_clean.append(cleaned_anc)
            inline_anchors_by_kp[kid] = anchors_clean

        concept_ownership[kid] = {
            "knowledge_local_id": kid,
            "focus_local_id": focus_id,
            "concept_local_ids": owned_cids,
            "article_body_sha256": sha256_text(kp_body),
        }

    # Optional inline anchors on question / answer / other atoms (e.g. Q57 `素数 ①` -> `概念-素数`, A57 -> `小提示-举反例`)
    for raw_aid, raw_anchors in (rev.get("atom_inline_anchors") or {}).items():
        aid = alias_to_canon.get(str(raw_aid), str(raw_aid))
        if aid not in all_ids:
            errors.append({"gate": "inline_anchor", "local_id": aid, "detail": f"unknown_atom_for_inline_anchor:{raw_aid}"})
            continue
        cleaned_list: list[dict[str, Any]] = []
        for anc in raw_anchors or []:
            atex = str(anc.get("anchor_text") or "").strip()
            tgt = str(anc.get("target_local_id") or "").strip()
            if not atex or not tgt:
                errors.append({"gate": "inline_anchor", "local_id": aid, "detail": f"invalid_inline_anchor:{anc}"})
                continue
            item_anc: dict[str, Any] = {"anchor_text": atex, "target_local_id": alias_to_canon.get(tgt, tgt)}
            if anc.get("anchor_scope"):
                item_anc["anchor_scope"] = anc["anchor_scope"]
            if anc.get("display_text"):
                item_anc["display_text"] = str(anc["display_text"]).strip()
            if anc.get("strip_footnote_lines"):
                item_anc["strip_footnote_lines"] = [str(s) for s in anc["strip_footnote_lines"] if str(s).strip()]
            cleaned_list.append(item_anc)
        if cleaned_list:
            inline_anchors_by_kp[aid] = cleaned_list

    missing_kps = sorted(set(kp_map) - seen_kps)
    if missing_kps:
        errors.append({"gate": "D9_missing_kp_semantics", "detail": f"missing_semantics_for_kps:{missing_kps}"})

    subject = artifact_subject(cf["book"])
    physics = validate_review(subject, rev, {k: v["body"] for k, v in kp_map.items()}, concepts_by_id, cf["book"])
    physics_relation_types = subject_profile(subject).get("relations", {})
    kinds = {a["canonical_local_id"]: a["kind"] for a in cf["atoms"]}
    kinds.update({local_id: c["subtype"] for local_id, c in concepts_by_id.items()})
    kinds.update({card["local_id"]: card["kind"] for card in physics.get("cards", [])})
    valid_endpoints = all_ids | kinds.keys() | {f["local_id"] for f in focuses_by_kp.values()}
    # Validate inline_anchors target existence
    for kid, anc_list in inline_anchors_by_kp.items():
        for anc in anc_list:
            if anc["target_local_id"] not in valid_endpoints:
                errors.append(
                    {
                        "gate": "inline_anchor_target",
                        "local_id": kid,
                        "detail": f"unknown_inline_anchor_target:{anc['target_local_id']}",
                    }
                )

    source_bodies = {lid: rec["body"] for group in (kp_map, problem_map, qa_map) for lid, rec in group.items()}
    for aid, anchors in inline_anchors_by_kp.items():
        if aid not in source_bodies:
            continue
        for anchor in anchors:
            if anchor.get("anchor_scope") == "statement" and anchor.get("display_text", anchor["anchor_text"]) != anchor["anchor_text"]:
                errors.append({"gate": "inline_anchor_source", "local_id": aid,
                               "detail": "statement_anchor_must_preserve_source_text"})
            if find_anchor_span(source_bodies[aid], anchor["anchor_text"], anchor.get("anchor_scope", "prose")) is None:
                errors.append({"gate": "inline_anchor_source", "local_id": aid,
                               "detail": "anchor_missing_or_crosses_protected_content:" + anchor["anchor_text"]})

    normalized_relations: list[dict[str, Any]] = []
    prereq_edges: list[tuple[str, str]] = []
    for rel in rev.get("relations", []):
        rtype = rel.get("type")
        src = alias_to_canon.get(rel.get("from_local_id", ""), rel.get("from_local_id", ""))
        dst = alias_to_canon.get(rel.get("to_local_id", ""), rel.get("to_local_id", ""))
        ev = rel.get("evidence") or {}
        if rtype not in VALID_RELATION_TYPES and rtype not in physics_relation_types:
            errors.append({"gate": "relation_type", "detail": f"invalid_relation_type:{rtype}"})
            continue
        if src not in valid_endpoints or dst not in valid_endpoints or src == dst:
            errors.append({"gate": "relation_endpoint", "detail": f"invalid_endpoints:{src}->{dst}"})
            continue
        if not ev.get("rationale"):
            errors.append({"gate": "relation_evidence", "detail": f"missing_rationale:{src}->{dst}"})
            continue
        if rtype in physics_relation_types:
            rule = physics_relation_types[rtype]
            if kinds.get(src) not in rule["from"] or kinds.get(dst) not in rule["to"] or type(ev.get("page")) is not int or ev["page"] < 1:
                errors.append({"gate": "subject_relation", "detail": f"无效的学科关系或教材页码: {rtype} {src}->{dst}"})
                continue
        if rtype == "prerequisite":
            prereq_edges.append((src, dst))
        normalized_relations.append(
            {"type": rtype, "from_local_id": src, "to_local_id": dst, "evidence": ev}
        )

    if _has_cycle(prereq_edges):
        errors.append({"gate": "prerequisite_cycle", "detail": "prerequisite_edges_contain_cycle"})

    unaccounted_total_c = sum(len(g["unaccounted_concept_signals"]) for g in gleaning_results)
    unaccounted_total_f = sum(len(g["unaccounted_formula_signals"]) for g in gleaning_results)
    unaccounted_total_a = sum(len(g["unaccounted_annotation_signals"]) for g in gleaning_results)
    gleaning_summary = {
        "strict_enforced": enforce_gleaning,
        "gleaning_complete": unaccounted_total_c == 0 and unaccounted_total_f == 0 and unaccounted_total_a == 0,
        "unaccounted_concept_count": unaccounted_total_c,
        "unaccounted_formula_count": unaccounted_total_f,
        "unaccounted_annotation_count": unaccounted_total_a,
        "per_knowledge": gleaning_results,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    # Emit gleaning-job.json whenever any recall signal remains unaccounted (powers GraphRAG Pass 2!)
    if not gleaning_summary["gleaning_complete"]:
        gleaning_job = seal_artifact(
            {
                "schema_version": "chunks-gleaning-job/v1",
                "prompt_file": str(PROMPTS_DIR / "03_semantics_gleaning.md"),
                "chunk_final_sha256": sha256_file(chunk_final_path),
                "review_sha256": sha256_file(review_path),
                "unaccounted_concept_count": unaccounted_total_c,
                "unaccounted_formula_count": unaccounted_total_f,
                "unaccounted_annotation_count": unaccounted_total_a,
                "items_needing_gleaning": [g for g in gleaning_results if not g["gleaning_complete"]],
                "instructions": (
                    "GraphRAG Pass 2 Gleaning required! Inspect every unaccounted_concept_signal and "
                    "unaccounted_formula_signal and unaccounted_annotation_signal below. R/T omissions must return to Pass 2. "
                    "Extract the missed concept/formula (pay special "
                    "attention to notation tables & formal expressions belonging in subtype='formula'), "
                    "add its signal_id to covered_signal_ids, or add an explicit signal_dispositions rationale."
                ),
            }
        )
        atomic_write_json(output_dir / "gleaning-job.json", gleaning_job)

    status = "passed" if not errors else "failed"
    final = seal_artifact(
        {
            "schema_version": "chunks-semantics-final/v2",
            "status": status,
            "chunk_final_sha256": sha256_file(chunk_final_path),
            "review_sha256": sha256_file(review_path),
            "concepts": list(concepts_by_id.values()),
            "focuses": list(focuses_by_kp.values()),
            "concept_ownership": concept_ownership,
            "inline_anchors": inline_anchors_by_kp,
            "relations": normalized_relations,
            **({"subject_review": physics} if physics else {}),
            "gleaning_audit": gleaning_summary,
            "error_count": len(errors),
            "errors": errors,
        }
    )
    atomic_write_json(output_dir / "semantics-final.json", final)
    if errors:
        raise ValueError(f"Semantics validation failed with {len(errors)} errors: {errors[:5]}")
    return final


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("chunk_final", type=Path)
    p_prep.add_argument("--output-dir", type=Path, required=True)
    p_fin = sub.add_parser("finalize")
    p_fin.add_argument("chunk_final", type=Path)
    p_fin.add_argument("review", type=Path)
    p_fin.add_argument("--output-dir", type=Path, required=True)
    p_fin.add_argument("--strict-gleaning", action="store_true")
    args = parser.parse_args(argv)
    res = (
        prepare_semantics_jobs(args.chunk_final, args.output_dir)
        if args.cmd == "prepare"
        else finalize_semantics(
            args.chunk_final,
            args.review,
            args.output_dir,
            strict_gleaning=True if args.strict_gleaning else None,
        )
    )
    print(json.dumps({"status": res.get("status", "prepared"), "artifact_sha256": res["artifact_sha256"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
