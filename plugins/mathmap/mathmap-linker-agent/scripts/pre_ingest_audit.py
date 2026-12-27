#!/usr/bin/env python3
"""Stage 2.5 Pre-Ingestion Directory Inventory, Deduplication, Alignment & Reachability Auditor.

Runs strictly read-only before `import_cardification.py --apply` to:
1. List all incoming directories/categories and compare against the target KnowledgeGraph/Mathmap vault.
2. Detect exact image SHA-256 reuse, exact/fuzzy question duplicates, and title-collision auxiliary atoms
   (requiring source-suffix disambiguation rather than silent overwrite).
3. Align incoming explanatory or summary knowledge cards against canonical `讲解性知识点/` (or `知识点/`),
   emitting an explicit `missing-explanatory-knowledge-gaps.md/.json` list for summary cards lacking an
   explanatory anchor in the vault.
4. Simulate the merged semantic graph in memory via `reachability_audit.py` to block any potential
   island cards (`ISLAND_CARD`) before a single byte is written to disk.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCRIPT_DIR = Path(__file__).resolve().parent
MATHMAP_PLUGINS = SCRIPT_DIR.parents[1]
CARD_SCRIPTS = MATHMAP_PLUGINS / "book-cardification/scripts"
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
ORCH_SCRIPTS = MATHMAP_PLUGINS / "mathmap-pipeline-orchestrator/scripts"
for _p in (SCRIPT_DIR, MATHMAP_PLUGINS, CARD_SCRIPTS, CURATOR_SCRIPTS, ORCH_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from cardification_review import (
    is_knowledge, knowledge_role as _effective_knowledge_role, package_sha256,
    remap_wikilinks, reviewed_summaries, stub_path,
)
from common import make_source_short_label, question_fingerprint, sanitize_filename, strip_known_prefix
from curator_core import get_yaml_map, split_frontmatter
from knowledge_catalog import build_full_vault_inventory
from knowledge_taxonomy import DIRECTORY_SPECS, canonical_category
from reachability_audit import run_reachability_audit
from subject_profiles import (
    content_directory,
    explanatory_knowledge_dir,
    linker_state_dir_name,
    multi_source_explanation_dir,
    summary_knowledge_dir,
)

MD_LINK_RE = re.compile(r"(!?\[(?:\\.|[^\[\]\\\n])*\])\(([^)\n]+)\)")
NORM_TITLE_RE = re.compile(r"[\s\-—·•:：、，,。.()（）\[\]【】《》'\"“”]+")


def _norm_title(text: str) -> str:
    s = strip_known_prefix(
        str(text or "").strip(),
        ("知识点-", "讲解-", "总结-", "二次理解-", "使用方法-", "知识图谱-", "小提示-", "约定-"),
    )
    # Strip trailing source suffix like （2026高中知识清单）
    s = re.sub(r"[（(][^()（）]{2,32}[)）]\s*$", "", s)
    return NORM_TITLE_RE.sub("", s).lower()


def _char_bigrams(text: str) -> set[str]:
    norm = _norm_title(text)
    if len(norm) <= 2:
        return {norm} if norm else set()
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def _dice_sim(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return (2.0 * len(a & b)) / (len(a) + len(b))


def _load_or_scan_vault_inventory(vault: Path, output_dir: str) -> dict[str, Any]:
    state_name = linker_state_dir_name(vault, output_dir)
    inv_path = vault / output_dir / state_name / "vault-inventory.json"
    if inv_path.is_file():
        try:
            data = json.loads(inv_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    files, _ = build_full_vault_inventory(vault, output_dir=output_dir)
    for rel, txt in files.items():
        if rel.endswith("vault-inventory.json"):
            return json.loads(txt)
    return {"items": [], "category_counts": {}}


def _compute_source_short_label(manifest: dict[str, Any], book_dir: Path) -> str:
    explicit = str(manifest.get("source_short_label") or "").strip()
    if explicit:
        return explicit
    return make_source_short_label(
        str(manifest.get("source_label") or ""),
        str(manifest.get("book_title") or book_dir.name),
    )


def _suffix_filename(rel_path: str, short_label: str) -> str:
    p = Path(rel_path)
    stem = p.stem
    tag = f"（{short_label}）"
    if stem.endswith(tag):
        return rel_path
    return (p.parent / f"{stem}{tag}{p.suffix}").as_posix()


def run_pre_ingest_audit(
    vault: Path,
    book_dir: Path,
    *,
    output_dir: str = "Mathmap",
    alignment_review_path: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Run complete read-only Stage 2.5 pre-ingestion audit and emit review artifacts."""
    vault = Path(vault).expanduser().resolve()
    book_dir = Path(book_dir).expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    root = vault / output_dir
    exp_dir = explanatory_knowledge_dir(vault, output_dir)
    sum_dir = summary_knowledge_dir(vault, output_dir)
    var_dir = multi_source_explanation_dir(vault, output_dir)

    manifest_path = book_dir / "_cardification" / "cardification-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing cardification manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    book_title = str(manifest.get("book_title") or book_dir.name)
    source_label = str(manifest.get("source_label") or book_title)
    short_label = _compute_source_short_label(manifest, book_dir)
    knowledge_role = _effective_knowledge_role(manifest)

    vault_inv = _load_or_scan_vault_inventory(vault, output_dir)
    vault_items: list[dict[str, Any]] = list(vault_inv.get("items") or [])

    # Build vault lookup indices
    vault_by_rel: dict[str, dict[str, Any]] = {it["rel_path"]: it for it in vault_items}
    vault_by_sha: dict[str, list[dict[str, Any]]] = defaultdict(list)
    vault_q_by_fp: dict[str, dict[str, Any]] = {}
    vault_q_bigrams: list[tuple[dict[str, Any], set[str]]] = []
    vault_exp_k: list[dict[str, Any]] = []
    vault_exp_by_norm: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for it in vault_items:
        sha = it.get("content_sha256")
        if sha:
            vault_by_sha[sha].append(it)
        cat = it.get("category")
        if cat == "习题":
            fp = it.get("question_fingerprint")
            if fp:
                vault_q_by_fp[fp] = it
            vault_q_bigrams.append((it, _char_bigrams(it.get("title", "") + " " + (root / it["rel_path"]).read_text(encoding="utf-8", errors="ignore")[:300] if (root / it["rel_path"]).is_file() else it.get("title", ""))))
        elif cat == "讲解性知识点":
            it_copy = dict(it)
            it_copy["_norm"] = _norm_title(it.get("title", ""))
            it_copy["_bg"] = _char_bigrams(it.get("title", "") + " " + it.get("learning_objective", ""))
            it_copy["_title_bg"] = _char_bigrams(it.get("title", ""))
            vault_exp_k.append(it_copy)
            vault_exp_by_norm[it_copy["_norm"]].append(it_copy)

    # Load optional reviewed alignment decisions
    reviewed_align: dict[str, dict[str, Any]] = {}
    package_hash = package_sha256(book_dir)
    alignment_hash = None
    if alignment_review_path:
        alignment_hash = hashlib.sha256(Path(alignment_review_path).read_bytes()).hexdigest()
        rdata = json.loads(Path(alignment_review_path).read_text(encoding="utf-8"))
        if knowledge_role == "summary":
            reviewed_align = reviewed_summaries(rdata, manifest, root, exp_dir, package_hash)
        else:
            for entry in rdata.get("entries") or []:
                if isinstance(entry, dict) and entry.get("local_id"):
                    reviewed_align[str(entry["local_id"])] = entry

    cards: list[dict[str, Any]] = list(manifest.get("cards") or [])

    # 1. Directory & Category Comparison
    incoming_dirs: Counter[str] = Counter()
    mapped_target_dirs: dict[str, str] = {}
    unregistered_categories: list[str] = []
    for c in cards:
        rel = str(c["rel_path"]).replace("\\", "/")
        top = Path(rel).parts[0] if Path(rel).parts else "(root)"
        incoming_dirs[top] += 1
        if top in {"知识点", "讲解性知识点", "总结性知识点"}:
            mapped_target_dirs[top] = sum_dir if knowledge_role == "summary" else exp_dir
        else:
            mapped_target_dirs[top] = top
        canon = canonical_category(rel)
        if canon not in DIRECTORY_SPECS and top not in unregistered_categories:
            unregistered_categories.append(top)

    directory_comparison: list[dict[str, Any]] = []
    vault_cat_counts = vault_inv.get("category_counts") or {}
    for top, cnt in sorted(incoming_dirs.items()):
        target_dir = mapped_target_dirs[top]
        canon = canonical_category(f"{target_dir}/dummy.md")
        directory_comparison.append(
            {
                "incoming_dir": top,
                "incoming_count": cnt,
                "target_dir": target_dir,
                "canonical_category": canon,
                "vault_existing_count": int(vault_cat_counts.get(canon, 0)),
                "is_registered_standard": canon in DIRECTORY_SPECS,
            }
        )

    # 2. Tiered Deduplication + Knowledge Alignment + Gap Detection
    card_decisions: list[dict[str, Any]] = []
    question_dedup: list[dict[str, Any]] = []
    auxiliary_dedup: list[dict[str, Any]] = []
    knowledge_alignments: list[dict[str, Any]] = []
    missing_explanatory_gaps: list[dict[str, Any]] = []
    asset_stats = {"total_referenced": 0, "exact_reuse": 0, "new_assets": 0}
    seen_assets: set[str] = set()

    # Track planned rel_paths for virtual reachability simulation
    planned_rel_remap: dict[str, str] = {}
    planned_virtual_notes: dict[str, str] = {}
    deferred_rels: set[str] = set()

    for c in cards:
        local_id = str(c["id"])
        kind = str(c["kind"])
        src_rel = str(c["rel_path"]).replace("\\", "/")
        title = str(c.get("title") or Path(src_rel).stem)
        src_path = book_dir / src_rel
        raw_text = src_path.read_text(encoding="utf-8") if src_path.is_file() else ""
        fm_raw, body = split_frontmatter(raw_text)
        ym = get_yaml_map(raw_text)
        body_clean = body.strip()
        content_sha = str(c.get("content_sha256") or hashlib.sha256(body_clean.encode("utf-8")).hexdigest())

        # Collect image attachment reuse stats
        for m in MD_LINK_RE.finditer(body):
            raw_t = unquote(m.group(2).split("#", 1)[0])
            if "attachments/" in raw_t:
                att_abs = (src_path.parent / raw_t).resolve()
                if att_abs.is_file() and str(att_abs) not in seen_assets:
                    seen_assets.add(str(att_abs))
                    asset_stats["total_referenced"] += 1
                    att_dst = root / Path(mapped_target_dirs.get(Path(src_rel).parts[0], Path(src_rel).parts[0])) / raw_t
                    if att_dst.is_file():
                        asset_stats["exact_reuse"] += 1
                    else:
                        asset_stats["new_assets"] += 1

        is_knowledge_card = is_knowledge(c)

        if kind == "question":
            qfp = str(c.get("question_fingerprint") or question_fingerprint(body_clean))
            if qfp in vault_q_by_fp:
                matched_q = vault_q_by_fp[qfp]
                rec = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "title": title,
                    "action": "EXACT_DUPLICATE_ATTACH_ANSWER",
                    "matched_question_id": matched_q["id"],
                    "matched_rel_path": matched_q["rel_path"],
                    "question_fingerprint": qfp,
                }
                question_dedup.append(rec)
                card_decisions.append(rec)
                planned_rel_remap[src_rel] = matched_q["rel_path"]
            else:
                # Check fuzzy high-similarity candidates (bounded scan on normalized stem)
                q_bg = _char_bigrams(title + " " + body_clean[:300])
                best_sim, best_q = 0.0, None
                for vq, vbg in vault_q_bigrams:
                    sim = _dice_sim(q_bg, vbg)
                    if sim > best_sim:
                        best_sim, best_q = sim, vq
                if best_sim >= 0.85 and best_q is not None:
                    rec = {
                        "local_id": local_id,
                        "src_rel": src_rel,
                        "title": title,
                        "action": "FUZZY_CANDIDATE_REVIEW",
                        "similarity": round(best_sim, 3),
                        "candidate_question_id": best_q["id"],
                        "candidate_rel_path": best_q["rel_path"],
                        "question_fingerprint": qfp,
                    }
                    question_dedup.append(rec)
                    card_decisions.append(rec)
                else:
                    rec = {
                        "local_id": local_id,
                        "src_rel": src_rel,
                        "title": title,
                        "action": "DIRECT_IMPORT",
                        "question_fingerprint": qfp,
                    }
                    card_decisions.append(rec)
                planned_rel_remap[src_rel] = src_rel
                planned_virtual_notes[src_rel] = raw_text

        elif kind == "answer":
            rec = {"local_id": local_id, "src_rel": src_rel, "title": title, "action": "DIRECT_IMPORT"}
            card_decisions.append(rec)
            planned_rel_remap[src_rel] = src_rel
            planned_virtual_notes[src_rel] = raw_text

        elif is_knowledge_card:
            lo = str(ym.get("learning_objective") or "")
            norm_t = _norm_title(title)
            t_bg = _char_bigrams(title)
            full_bg = _char_bigrams(title + " " + lo)

            # Candidate retrieval against canonical explanatory K
            scored: list[tuple[float, dict[str, Any]]] = []
            exact_hits = vault_exp_by_norm.get(norm_t, [])
            for ek in exact_hits:
                scored.append((1.0, ek))
            exact_rels = {ek["rel_path"] for ek in exact_hits}
            for ek in vault_exp_k:
                if ek["rel_path"] in exact_rels:
                    continue
                sim_t = _dice_sim(t_bg, ek["_title_bg"])
                sim_f = _dice_sim(full_bg, ek["_bg"])
                # Containment boost (e.g. summary title contains canonical K title or vice versa)
                contain = 0.0
                if norm_t and ek["_norm"] and len(ek["_norm"]) >= 3 and len(norm_t) >= 3:
                    if ek["_norm"] in norm_t or norm_t in ek["_norm"]:
                        contain = 0.72
                score = max(sim_t, 0.7 * sim_t + 0.3 * sim_f, contain)
                if score >= 0.35:
                    scored.append((round(score, 3), ek))
            scored.sort(key=lambda x: (-x[0], x[1]["rel_path"]))
            candidates = [
                {
                    "target_rel": ek["rel_path"],
                    "target_id": ek.get("id", ""),
                    "target_title": ek.get("title", ""),
                    "score": sc,
                }
                for sc, ek in scored[:5]
            ]

            rev = reviewed_align.get(local_id)
            if knowledge_role == "summary":
                clean_stem = sanitize_filename(
                    strip_known_prefix(title, ("总结-", "知识点-", "讲解-")), max_len=72
                )
                target_sum_rel = f"{sum_dir}/总结-{clean_stem}（{short_label}）.md"
                if rev:
                    decision = str(rev.get("decision") or "MATCHED")
                    targets = list(rev.get("targets") or [])
                elif (len(exact_hits) == 1 and title.strip() == exact_hits[0]["title"].strip()
                      and candidates[0]["target_rel"] == exact_hits[0]["rel_path"]):
                    decision = "MATCHED"
                    targets = [candidates[0]["target_rel"]]
                elif candidates and candidates[0]["score"] >= 0.45:
                    decision = "NEEDS_LLM_REVIEW"
                    targets = [candidates[0]["target_rel"]]
                else:
                    decision = "MISSING_EXPLANATORY_K"
                    targets = []

                align_rec: dict[str, Any] = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "target_rel": target_sum_rel,
                    "title": title,
                    "learning_objective": lo,
                    "knowledge_role": "summary",
                    "decision": decision,
                    "targets": targets,
                    "candidates": candidates,
                    "reviewed": rev is not None,
                    "reason": str((rev or {}).get("reason") or ""),
                }
                knowledge_alignments.append(align_rec)
                card_decisions.append(align_rec)

                if decision in {"MISSING_EXPLANATORY_K", "DEFER_HOLD_OUT", "CREATE_STUB_K", "ATTACH_PARENT_K"}:
                    disp = (rev or {}).get("disposition") or (
                        decision if decision in {"ATTACH_PARENT_K", "CREATE_STUB_K", "DEFER_HOLD_OUT"} else "NEEDS_DECISION"
                    )
                    missing_explanatory_gaps.append(
                        {
                            "local_id": local_id,
                            "source_label": source_label,
                            "summary_title": title,
                            "src_rel": src_rel,
                            "learning_objective": lo,
                            "disposition": disp,
                            "suggested_parent_candidates": candidates[:3],
                            "reason": align_rec["reason"] or "总结性知识点在库内未找到直接匹配的讲解性知识点",
                        }
                    )
                    if disp == "DEFER_HOLD_OUT":
                        deferred_rels.add(target_sum_rel)

                planned_rel_remap[src_rel] = target_sum_rel
                if target_sum_rel not in deferred_rels:
                    # Inject planned summarizes link into virtual note for reachability simulation
                    sim_text = raw_text
                    if decision == "CREATE_STUB_K":
                        stub_rel = stub_path(rev, title, exp_dir)
                        targets = [stub_rel]
                        if not (root / stub_rel).exists():
                            planned_virtual_notes[stub_rel] = '---\nkind: "knowledge"\n---\n'
                    if targets:
                        links_yaml = json.dumps([f"[[{output_dir}/{t}]]" for t in targets], ensure_ascii=False)
                        relation = "summarizes_extension" if decision == "ATTACH_PARENT_K" else "summarizes"
                        sim_text = f"---\n{relation}: {links_yaml}\n" + sim_text.removeprefix("---\n")
                    planned_virtual_notes[target_sum_rel] = sim_text
            else:
                # Explanatory knowledge card
                clean_stem = sanitize_filename(
                    strip_known_prefix(title, ("知识点-", "讲解-", "总结-")), max_len=72
                )
                canonical_rel = f"{exp_dir}/知识点-{clean_stem}.md"
                variant_rel = f"{var_dir}/讲解-{clean_stem}（{short_label}）.md"
                if rev:
                    decision = str(rev.get("decision") or "NEW_CANONICAL_K")
                    targets = list(rev.get("targets") or [])
                elif candidates and candidates[0]["score"] >= 0.85:
                    decision = "EXISTING_K_NEW_EXPLANATION"
                    targets = [candidates[0]["target_rel"]]
                elif canonical_rel in vault_by_rel:
                    decision = "EXISTING_K_NEW_EXPLANATION"
                    targets = [canonical_rel]
                else:
                    decision = "NEW_CANONICAL_K"
                    targets = []

                dst_rel = variant_rel if decision == "EXISTING_K_NEW_EXPLANATION" else canonical_rel
                align_rec = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "target_rel": dst_rel,
                    "title": title,
                    "learning_objective": lo,
                    "knowledge_role": "explanatory",
                    "decision": decision,
                    "targets": targets,
                    "candidates": candidates,
                    "reviewed": rev is not None,
                    "reason": str((rev or {}).get("reason") or ""),
                }
                knowledge_alignments.append(align_rec)
                card_decisions.append(align_rec)
                planned_rel_remap[src_rel] = dst_rel
                sim_text = raw_text
                if decision == "EXISTING_K_NEW_EXPLANATION" and targets:
                    links_yaml = json.dumps([f"[[{output_dir}/{t}]]" for t in targets], ensure_ascii=False)
                    sim_text = re.sub(r"^---\n", f"---\nexplains: {links_yaml}\n", sim_text, count=1)
                planned_virtual_notes[dst_rel] = sim_text

        else:
            # Auxiliary / dependent atoms (问题袋, 小提示, 约定与规定, 二次理解, 使用方法, 知识图谱, 趣味知识, custom)
            same_sha_hits = [it for it in vault_by_sha.get(content_sha, []) if it["category"] == canonical_category(src_rel)]
            if same_sha_hits:
                hit = same_sha_hits[0]
                rec = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "target_rel": hit["rel_path"],
                    "title": title,
                    "action": "EXACT_REUSE",
                    "matched_id": hit.get("id", ""),
                }
                auxiliary_dedup.append(rec)
                card_decisions.append(rec)
                planned_rel_remap[src_rel] = hit["rel_path"]
            elif src_rel in vault_by_rel:
                disambig = _suffix_filename(src_rel, short_label)
                rec = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "target_rel": disambig,
                    "title": title,
                    "action": "TITLE_COLLISION_DISAMBIGUATE",
                    "collided_vault_path": src_rel,
                }
                auxiliary_dedup.append(rec)
                card_decisions.append(rec)
                planned_rel_remap[src_rel] = disambig
                planned_virtual_notes[disambig] = raw_text
            else:
                rec = {
                    "local_id": local_id,
                    "src_rel": src_rel,
                    "target_rel": src_rel,
                    "title": title,
                    "action": "DIRECT_IMPORT",
                }
                card_decisions.append(rec)
                planned_rel_remap[src_rel] = src_rel
                planned_virtual_notes[src_rel] = raw_text

    # Rewrite internal wikilinks inside planned_virtual_notes so multi-hop simulation reflects remapped paths
    rewritten_virtual = {rel: remap_wikilinks(text, planned_rel_remap)
                         for rel, text in planned_virtual_notes.items()}
    # A held-out summary must not leave a live card referencing a nonexistent S.
    deferred_sources = {src for src, dst in planned_rel_remap.items() if dst in deferred_rels}
    blocked_refs = []
    if deferred_sources:
        for rel, text in planned_virtual_notes.items():
            decoded = unquote(text)
            for src in sorted(deferred_sources):
                if src in decoded:
                    blocked_refs.append({"referrer": rel, "held_out": src})

    # 3. Pre-Apply Virtual Graph Reachability Simulation (scoped to incoming notes)
    incoming_scopes = [f"{output_dir}/{r}" for r in sorted(rewritten_virtual.keys())]
    virtual_reach = run_reachability_audit(
        vault,
        scopes=incoming_scopes,
        output_dir=output_dir,
        virtual_notes=rewritten_virtual,
        pending_gap_rels=deferred_rels,
    )

    decision_counts = Counter(
        d.get("decision") or d.get("action") or "UNKNOWN" for d in card_decisions
    )
    summary = {
        "total_cards": len(cards),
        "knowledge_role": knowledge_role,
        "source_short_label": short_label,
        "incoming_directories": len(directory_comparison),
        "unregistered_categories": unregistered_categories,
        "decision_counts": dict(sorted(decision_counts.items())),
        "exact_duplicate_questions": sum(1 for q in question_dedup if q["action"] == "EXACT_DUPLICATE_ATTACH_ANSWER"),
        "fuzzy_duplicate_questions": sum(1 for q in question_dedup if q["action"] == "FUZZY_CANDIDATE_REVIEW"),
        "auxiliary_exact_reuse": sum(1 for a in auxiliary_dedup if a["action"] == "EXACT_REUSE"),
        "auxiliary_title_disambiguated": sum(1 for a in auxiliary_dedup if a["action"] == "TITLE_COLLISION_DISAMBIGUATE"),
        "missing_explanatory_gaps_count": len(missing_explanatory_gaps),
        "needs_llm_review_count": sum(1 for k in knowledge_alignments if k["decision"] == "NEEDS_LLM_REVIEW"),
        "blocked_deferred_references": len(blocked_refs),
        "virtual_reachability_passed": virtual_reach["passed"],
        "virtual_island_count": virtual_reach["island_count"],
        "asset_stats": asset_stats,
    }

    plan_payload: dict[str, Any] = {
        "schema_version": "kg-pre-ingest-plan/v1",
        "package_sha256": package_hash,
        "alignment_sha256": alignment_hash,
        "vault": str(vault),
        "output_dir": output_dir,
        "book_dir": str(book_dir),
        "book_title": book_title,
        "source_label": source_label,
        "source_short_label": short_label,
        "knowledge_role": knowledge_role,
        "summary": summary,
        "directory_comparison": directory_comparison,
        "unregistered_categories": unregistered_categories,
        "question_dedup": question_dedup,
        "auxiliary_dedup": auxiliary_dedup,
        "knowledge_alignments": knowledge_alignments,
        "missing_explanatory_gaps": missing_explanatory_gaps,
        "blocked_deferred_references": blocked_refs,
        "virtual_reachability": {
            "passed": virtual_reach["passed"],
            "evaluated_nodes": virtual_reach["evaluated_nodes"],
            "reachable_count": virtual_reach["reachable_count"],
            "island_count": virtual_reach["island_count"],
            "hop_histogram": virtual_reach["hop_histogram"],
            "islands": virtual_reach["islands"][:100],
        },
        "rel_remap": planned_rel_remap,
    }
    plan_digest = hashlib.sha256(
        json.dumps(plan_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    plan_payload["plan_sha256"] = plan_digest

    if out_dir is not None:
        out_dir = Path(out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "pre-ingest-plan.json").write_text(
            json.dumps(plan_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (out_dir / "missing-explanatory-knowledge-gaps.json").write_text(
            json.dumps(
                {
                    "schema_version": "kg-missing-explanatory-gaps/v1",
                    "book_title": book_title,
                    "source_label": source_label,
                    "count": len(missing_explanatory_gaps),
                    "gaps": missing_explanatory_gaps,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        # Alignment review template for LLM / user confirmation
        review_template = {
            "schema_version": "kg-alignment-review/v1",
            "book_title": book_title,
            "source_label": source_label,
            "knowledge_role": knowledge_role,
            "status": "pending_review",
            "package_sha256": package_hash,
            "entries": [
                {
                    "local_id": k["local_id"],
                    "src_rel": k["src_rel"],
                    "title": k["title"],
                    "decision": k["decision"],
                    "targets": k["targets"] if k["decision"] != "NEEDS_LLM_REVIEW" else [],
                    "disposition": None,
                    "candidates": k["candidates"][:3],
                    "reason": k["reason"],
                }
                for k in knowledge_alignments
            ],
        }
        (out_dir / "alignment-review-template.json").write_text(
            json.dumps(review_template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        # Human-readable pre-ingest-report.md
        rpt = [
            f"# 入库前预检与比对报告：{book_title}",
            "",
            f"- **来源标签**：{source_label}（短标：`{short_label}`）",
            f"- **知识角色**：`{knowledge_role}`（目标库：`{output_dir}`）",
            f"- **总卡片数**：{summary['total_cards']} | **引用配图**：{asset_stats['total_referenced']}（复用 {asset_stats['exact_reuse']} / 新增 {asset_stats['new_assets']}）",
            f"- **方案指纹**：`{plan_digest[:16]}`",
            "",
            "## 1. 待入库目录与大库比对",
            "",
            "| 待入库目录 | 本次卡片数 | 目标入库目录 | 规范分类 | 大库现存数 | 状态 |",
            "| :--- | :---: | :--- | :--- | :---: | :---: |",
        ]
        for row in directory_comparison:
            st = "标准目录" if row["is_registered_standard"] else "新增自定义目录（需确认）"
            rpt.append(
                f"| `{row['incoming_dir']}` | {row['incoming_count']} | `{row['target_dir']}` | `{row['canonical_category']}` | {row['vault_existing_count']} | {st} |"
            )
        rpt.extend(
            [
                "",
                "## 2. 分层去重与零覆写消歧汇总",
                "",
                f"- **习题严格同题（复用旧 Q + 追加新解析）**：{summary['exact_duplicate_questions']} 题",
                f"- **习题高相似候选（需人工/LLM复核）**：{summary['fuzzy_duplicate_questions']} 题",
                f"- **辅助原子正文完全相同（直接复用）**：{summary['auxiliary_exact_reuse']} 篇",
                f"- **辅助原子同名异文（自动加 `（{short_label}）` 消歧，零覆写）**：{summary['auxiliary_title_disambiguated']} 篇",
                "",
                "## 3. 讲解 / 总结知识对齐汇总",
                "",
            ]
        )
        for k, v in sorted(decision_counts.items()):
            rpt.append(f"- `{k}`：{v}")
        rpt.extend(
            [
                "",
                f"## 4. 缺失对应讲解知识点的总结清单（共 {len(missing_explanatory_gaps)} 项）",
                "",
                "| 总结卡标题 | 建议上位候选（如有） | 当前处置 | 说明 |",
                "| :--- | :--- | :---: | :--- |",
            ]
        )
        for g in missing_explanatory_gaps[:100]:
            cands = "；".join(f"`{c['target_title']}`({c['score']})" for c in g["suggested_parent_candidates"]) or "无"
            rpt.append(f"| {g['summary_title']} | {cands} | `{g['disposition']}` | {g['reason']} |")
        if not missing_explanatory_gaps:
            rpt.append("| — | — | — | 无缺口 |")
        if len(missing_explanatory_gaps) > 100:
            rpt.append(f"\n> 仅展示前 100 项，完整 {len(missing_explanatory_gaps)} 项见 `missing-explanatory-knowledge-gaps.md`。")

        rpt.extend(
            [
                "",
                "## 5. 入库前虚拟图可达性模拟（零孤岛门禁）",
                "",
                f"- **模拟结果**：`{'PASSED' if virtual_reach['passed'] else 'BLOCKED'}`",
                f"- **评估节点**：{virtual_reach['evaluated_nodes']} | **可达锚点**：{virtual_reach['reachable_count']} | **潜在孤岛**：{virtual_reach['island_count']}",
                f"- **跳数分布**：`{json.dumps(virtual_reach['hop_histogram'], ensure_ascii=False)}`",
                "",
            ]
        )
        if blocked_refs:
            rpt.append(f"### 暂缓后仍被引用的总结卡（{len(blocked_refs)} 条，阻断入库）")
            for row in blocked_refs[:30]:
                rpt.append(f"- {row['referrer']} → {row['held_out']}")
        if virtual_reach["islands"]:
            rpt.append("### 潜在孤岛样例（前 30 项，须补全挂载或审定对齐后方可入库）")
            rpt.append("")
            for isl in virtual_reach["islands"][:30]:
                rpt.append(f"- `{isl['rel_path']}`（`{isl['category']}`）：{isl['title']}")
            rpt.append("")

        (out_dir / "pre-ingest-report.md").write_text("\n".join(rpt), encoding="utf-8")

        # Standalone missing-explanatory-knowledge-gaps.md
        gap_md = [
            f"# 缺失讲解知识点缺口清单：{book_title}",
            "",
            f"共 **{len(missing_explanatory_gaps)}** 条总结性知识点在当前大库 `{exp_dir}/` 中无直接对应的讲解性知识点。",
            "",
            "处置选项：`ATTACH_PARENT_K`（归挂上位核心讲解 K）| `CREATE_STUB_K`（新建 stub 规范 K 占位）| `DEFER_HOLD_OUT`（暂缓入库进缺口池待教材补齐）。",
            "",
            "| # | 局部 ID | 总结性知识点 | 候选上位讲解 K | 处置状态 |",
            "| :---: | :--- | :--- | :--- | :---: |",
        ]
        for i, g in enumerate(missing_explanatory_gaps, start=1):
            cands = "；".join(f"{c['target_title']}({c['score']})" for c in g["suggested_parent_candidates"]) or "—"
            gap_md.append(f"| {i} | `{g['local_id']}` | {g['summary_title']} | {cands} | `{g['disposition']}` |")
        if not missing_explanatory_gaps:
            gap_md.append("| — | — | — | — | 无缺口 |")
        (out_dir / "missing-explanatory-knowledge-gaps.md").write_text("\n".join(gap_md) + "\n", encoding="utf-8")

    return plan_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Target vault root")
    parser.add_argument("book_dir", type=Path, help="book-cardification package directory")
    parser.add_argument("--output", default="Mathmap", help="Content directory (auto-detects KnowledgeGraph/Mathmap)")
    parser.add_argument("--alignment-review", type=Path, help="Optional reviewed alignment JSON")
    parser.add_argument("--out-dir", type=Path, help="Output directory for pre-ingest reports & JSON")
    args = parser.parse_args(argv)

    res = run_pre_ingest_audit(
        args.vault,
        args.book_dir,
        output_dir=args.output,
        alignment_review_path=args.alignment_review,
        out_dir=args.out_dir,
    )
    print(json.dumps(res["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
