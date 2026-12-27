#!/usr/bin/env python3
"""Graph reachability (zero-island), prerequisite DAG cycle, and Canvas eligibility auditor.

Enforces two core KnowledgeGraph invariants:
1. Only organizational files with substantive relational/developmental connectivity
   (e.g. `知识串联/` lesson graphs and developmental `题型/按题型分类/` networks) may own a Canvas.
2. Every non-catalog, non-source-index card must transitively reach the explanatory knowledge /
   Canvas anchor set via genuine business semantic edges (strictly excluding `组织层/` and `清单/`
   shell links so disconnected cards cannot masquerade as linked via book TOCs).

Supports both on-disk vault audits (Gate 2 / Gate 3) and in-memory virtual overlays
(`virtual_notes`) for pre-ingestion Stage 2.5 simulation before writing to disk.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCRIPT_DIR = Path(__file__).resolve().parent
MATHMAP_PLUGINS = SCRIPT_DIR.parents[1]
for _p in (SCRIPT_DIR, MATHMAP_PLUGINS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from curator_core import (
    MANAGED_BACKLINK_KEYS,
    VaultIndex,
    extract_body_links,
    extract_canvas_links,
    extract_yaml_links,
    get_yaml_map,
    path_in_scope,
    split_frontmatter,
)
from knowledge_taxonomy import (
    REACHABILITY_EXCLUDED_CATEGORIES,
    SEMANTIC_YAML_LINK_KEYS,
    canonical_category,
    is_canvas_eligible,
    is_developmental_problem_type,
    is_explanatory_knowledge_path,
)
from subject_profiles import content_directory

FORBIDDEN_CANVAS_PATH_TOKENS = (
    "总结性知识点",
    "知识总结",
    "多源讲解",
    "知识讲解",
    "二次理解",
    "使用方法",
    "小提示",
    "约定与规定",
    "问题袋",
    "趣味知识",
    "同步练习",
    "课后作业",
    "试卷",
    "练习.canvas",
)


def _resolve_virtual_target(
    src_rel: str,
    raw_target: str,
    output_dir: str,
    known_md: set[str],
    stem_to_rels: dict[str, list[str]],
) -> str | None:
    target = unquote(str(raw_target or "").strip().split("#", 1)[0].split("|", 1)[0]).strip()
    if not target or target.startswith(("http://", "https://", "mailto:", "#")):
        return None
    if target.startswith(f"{output_dir}/"):
        cand = target[len(output_dir) + 1 :]
        if cand in known_md:
            return cand
        if not cand.endswith(".md") and f"{cand}.md" in known_md:
            return f"{cand}.md"
    if target in known_md:
        return target
    if not target.endswith(".md") and f"{target}.md" in known_md:
        return f"{target}.md"
    # Relative resolution from src_rel parent
    rel_cand = os.path.normpath((Path(src_rel).parent / target).as_posix()).replace("\\", "/")
    if rel_cand in known_md:
        return rel_cand
    if not rel_cand.endswith(".md") and f"{rel_cand}.md" in known_md:
        return f"{rel_cand}.md"
    # Unique stem fallback for Obsidian short wikilinks
    stem = Path(target).stem
    cands = stem_to_rels.get(stem, [])
    if len(cands) == 1:
        return cands[0]
    return None


def _find_cycles(directed_edges: dict[str, set[str]]) -> list[list[str]]:
    """Return deterministic list of cycles in a directed prerequisite graph."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = defaultdict(int)
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen_sigs: set[tuple[str, ...]] = set()

    def dfs(u: str) -> None:
        color[u] = GRAY
        stack.append(u)
        for v in sorted(directed_edges.get(u, ())):
            if color[v] == GRAY:
                idx = stack.index(v)
                cyc = stack[idx:] + [v]
                sig = tuple(sorted(cyc[:-1]))
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    cycles.append(cyc)
            elif color[v] == WHITE:
                dfs(v)
        stack.pop()
        color[u] = BLACK

    for node in sorted(directed_edges.keys()):
        if color[node] == WHITE:
            dfs(node)
    return cycles


def _audit_canvas_legality(
    crel: str,
    canvas_data: dict[str, Any],
    node_yms: dict[str, dict[str, Any]],
    output_dir: str,
    known_md: set[str],
    stem_to_rels: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Audit whether a .canvas file obeys the organizational + relational Canvas eligibility rule."""
    issues: list[dict[str, Any]] = []
    linked_md: list[str] = []
    norm_c = crel.replace("\\", "/")

    if any(tok in norm_c for tok in FORBIDDEN_CANVAS_PATH_TOKENS):
        issues.append(
            {
                "code": "FORBIDDEN_CANVAS_TARGET",
                "canvas": crel,
                "reason": "Canvas path targets a non-organizational or forbidden atomic/exercise category",
            }
        )

    for _nid, ref in extract_canvas_links(canvas_data):
        resolved = _resolve_virtual_target(crel, ref.target, output_dir, known_md, stem_to_rels)
        if resolved:
            linked_md.append(resolved)

    # Specifically check `canvas/题型/` canvases: must link to developmental problem-type notes with edges
    if norm_c.startswith("canvas/题型/"):
        edges = canvas_data.get("edges") or []
        has_dev_target = any(is_developmental_problem_type(r, node_yms.get(r)) for r in linked_md)
        if not edges or not has_dev_target:
            issues.append(
                {
                    "code": "FORBIDDEN_CANVAS_TARGET",
                    "canvas": crel,
                    "reason": "Problem-type Canvas requires developmental problem-type organization and real edges",
                }
            )

    return issues, sorted(set(linked_md))


def run_reachability_audit(
    vault: Path,
    *,
    scopes: list[str] | None = None,
    output_dir: str = "Mathmap",
    virtual_notes: dict[str, str] | None = None,
    pending_gap_rels: set[str] | None = None,
) -> dict[str, Any]:
    """Audit full-vault (or virtually overlaid) semantic reachability from Canvas/explanatory anchors."""
    vault = Path(vault).expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    root = vault / output_dir

    # Collect all notes (on-disk + virtual overlay)
    note_texts: dict[str, str] = {}
    if root.is_dir():
        idx = VaultIndex(vault, output_dir=output_dir)
        for rel in sorted(idx.md_rels):
            note_texts[rel] = (root / rel).read_text(encoding="utf-8", errors="ignore")
        canvas_rels = sorted(idx.canvas_rels)
    else:
        canvas_rels = []

    for rel, text in (virtual_notes or {}).items():
        norm = str(rel).replace("\\", "/").lstrip("./")
        if norm.startswith(f"{output_dir}/"):
            norm = norm[len(output_dir) + 1 :]
        note_texts[norm] = text

    known_md = set(note_texts.keys())
    stem_to_rels: dict[str, list[str]] = defaultdict(list)
    for rel in sorted(known_md):
        stem_to_rels[Path(rel).stem].append(rel)

    # Parse frontmatter & build ID lookups for Q <-> A bindings
    node_yms: dict[str, dict[str, Any]] = {}
    node_bodies: dict[str, str] = {}
    id_to_rel: dict[str, str] = {}
    for rel, text in note_texts.items():
        fm_raw, body = split_frontmatter(text)
        ym = get_yaml_map(text)
        node_yms[rel] = ym
        node_bodies[rel] = body
        nid = str(ym.get("id") or "").strip()
        if nid:
            id_to_rel[nid] = rel

    # Build undirected semantic reachability graph + directed prerequisite DAG
    adj: dict[str, set[str]] = defaultdict(set)
    prereq_dag: dict[str, set[str]] = defaultdict(set)
    canvas_linked_nodes: set[str] = set()
    forbidden_canvases: list[dict[str, Any]] = []

    # 1. Canvas nodes & legality audit
    for crel in canvas_rels:
        abs_c = root / crel
        try:
            cdata = json.loads(abs_c.read_text(encoding="utf-8"))
        except Exception:
            continue
        c_issues, linked_md = _audit_canvas_legality(
            crel, cdata, node_yms, output_dir, known_md, stem_to_rels
        )
        forbidden_canvases.extend(c_issues)
        cnode = f"__canvas__:{crel}"
        for target in linked_md:
            adj[cnode].add(target)
            adj[target].add(cnode)
            canvas_linked_nodes.add(target)

    # 2. Markdown semantic edges (strictly excluding 组织层/, 清单/, views/, (root))
    for rel in sorted(known_md):
        cat = canonical_category(rel)
        if cat in REACHABILITY_EXCLUDED_CATEGORIES or (cat == "canvas" and Path(rel).name == "索引.md"):
            continue
        text = note_texts[rel]
        fm_raw, body = split_frontmatter(text)
        ym = node_yms[rel]

        # Extract YAML semantic links (skip managed backlinks)
        for ref in extract_yaml_links(fm_raw, exclude_keys=MANAGED_BACKLINK_KEYS):
            if ref.source_zone.startswith("yaml:"):
                ykey = ref.source_zone[5:]
                if ykey not in SEMANTIC_YAML_LINK_KEYS:
                    continue
            target = _resolve_virtual_target(rel, ref.target, output_dir, known_md, stem_to_rels)
            if target and target != rel and canonical_category(target) not in REACHABILITY_EXCLUDED_CATEGORIES:
                adj[rel].add(target)
                adj[target].add(rel)
                if ref.source_zone == "yaml:先修知识":
                    prereq_dag[rel].add(target)

        # Extract body links (skip 组织层/ already filtered above)
        for ref in extract_body_links(body):
            target = _resolve_virtual_target(rel, ref.target, output_dir, known_md, stem_to_rels)
            if target and target != rel and canonical_category(target) not in REACHABILITY_EXCLUDED_CATEGORIES:
                adj[rel].add(target)
                adj[target].add(rel)

        # Bind Q <-> A via question_id / answer_ids
        if cat == "习题/解析":
            qid = str(ym.get("question_id") or "").strip()
            qrel = id_to_rel.get(qid)
            if qrel:
                adj[rel].add(qrel)
                adj[qrel].add(rel)
        elif cat == "习题":
            aids = ym.get("answer_ids")
            if isinstance(aids, list):
                for aid in aids:
                    arel = id_to_rel.get(str(aid).strip())
                    if arel:
                        adj[rel].add(arel)
                        adj[arel].add(rel)

        # Check illegal `canvas` property on non-eligible notes
        cv_prop = ym.get("canvas")
        if cv_prop and ((isinstance(cv_prop, list) and cv_prop) or (isinstance(cv_prop, str) and cv_prop.strip())):
            ok_cv, reason_cv = is_canvas_eligible(rel, ym)
            if not ok_cv:
                forbidden_canvases.append(
                    {
                        "code": "FORBIDDEN_CANVAS_TARGET",
                        "note": rel,
                        "reason": reason_cv,
                    }
                )

    # 3. Determine Anchor Set A:
    #    - Canvas files
    #    - 知识串联/ organizational notes
    #    - Canonical 讲解性知识点/ (K)
    #    - Developmental 题型/按题型分类/ notes connected to 知识串联/讲解性知识点/canvas
    anchors: set[str] = {f"__canvas__:{c}" for c in canvas_rels}
    series_and_canvas: set[str] = set(anchors)
    for rel in sorted(known_md):
        cat = canonical_category(rel)
        if cat == "知识串联":
            anchors.add(rel)
            series_and_canvas.add(rel)
        elif is_explanatory_knowledge_path(rel):
            anchors.add(rel)

    # Multi-source BFS from anchors
    dist: dict[str, int] = {}
    parent: dict[str, str | None] = {}
    q: deque[str] = deque()
    for a in sorted(anchors):
        dist[a] = 0
        parent[a] = None
        q.append(a)

    while q:
        u = q.popleft()
        for v in sorted(adj.get(u, ())):
            if v not in dist:
                dist[v] = dist[u] + 1
                parent[v] = u
                q.append(v)

    # Evaluate scoped notes
    pending_set = set(pending_gap_rels or ())
    islands: list[dict[str, Any]] = []
    hop_hist: Counter[int] = Counter()
    unanchored_explanatory_k: list[str] = []
    evaluated_nodes = 0
    reachable_nodes = 0

    for rel in sorted(known_md):
        cat = canonical_category(rel)
        if cat in REACHABILITY_EXCLUDED_CATEGORIES or (cat == "canvas" and Path(rel).name == "索引.md"):
            continue
        if not path_in_scope(rel, scopes, output_dir):
            continue
        evaluated_nodes += 1
        if rel in dist:
            reachable_nodes += 1
            hop_hist[dist[rel]] += 1
            if is_explanatory_knowledge_path(rel):
                # Check if this canonical explanatory K is linked to any 知识串联 or canvas
                has_org_anchor = rel in canvas_linked_nodes or any(
                    canonical_category(nb) == "知识串联" or nb.startswith("__canvas__:")
                    for nb in adj.get(rel, ())
                )
                if not has_org_anchor:
                    unanchored_explanatory_k.append(rel)
        elif rel not in pending_set:
            islands.append(
                {
                    "code": "ISLAND_CARD",
                    "rel_path": rel,
                    "category": cat,
                    "title": str(node_yms[rel].get("title") or Path(rel).stem),
                    "reason": "Card cannot reach any 讲解性知识点 / 知识串联 / Canvas anchor via semantic links (excluding 组织层/ and 清单/)",
                }
            )

    prerequisite_cycles = _find_cycles(prereq_dag)
    passed = not islands and not forbidden_canvases and not prerequisite_cycles

    return {
        "schema_version": "kg-reachability-audit/v1",
        "vault": str(vault),
        "output_dir": output_dir,
        "scopes": scopes or ["(all)"],
        "passed": passed,
        "evaluated_nodes": evaluated_nodes,
        "anchor_count": len(anchors),
        "reachable_count": reachable_nodes,
        "island_count": len(islands),
        "forbidden_canvas_count": len(forbidden_canvases),
        "prerequisite_cycle_count": len(prerequisite_cycles),
        "hop_histogram": {str(k): v for k, v in sorted(hop_hist.items())},
        "islands": islands,
        "forbidden_canvases": forbidden_canvases,
        "prerequisite_cycles": prerequisite_cycles,
        "unanchored_explanatory_k_count": len(unanchored_explanatory_k),
        "unanchored_explanatory_k": unanchored_explanatory_k[:50],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Vault root directory")
    parser.add_argument("--output", default="Mathmap", help="Content directory (auto-detects KnowledgeGraph/Mathmap)")
    parser.add_argument("--scope", action="append", dest="scopes", help="Optional path scope filter")
    parser.add_argument("--out", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)

    res = run_reachability_audit(args.vault, scopes=args.scopes, output_dir=args.output)
    rendered = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
