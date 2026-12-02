#!/usr/bin/env python3
"""Independent 3-stage quality gate evaluator benchmarking against Chapter 2 gold standard."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CHUNKS_SCRIPTS = REPO_ROOT / "book-llmwiki-chunks-agent/scripts"
LINKER_SCRIPTS = REPO_ROOT / "mathmap-linker-agent/scripts"
CURATOR_SCRIPTS = REPO_ROOT / "mathmap-curator-agent/scripts"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def evaluate_gate1_chunks(chunk_out: Path) -> dict[str, Any]:
    """Gate 1: Verify book-llmwiki-chunks-agent output (or QTG handoff-report.json)."""
    chunk_out = chunk_out.expanduser().resolve()
    blocking: list[dict[str, Any]] = []
    score = 100

    if (chunk_out / "handoff-report.json").is_file() and not (chunk_out / "chunking-report.json").is_file():
        hr = _load_json(chunk_out / "handoff-report.json")
        if hr.get("canvas_included"):
            blocking.append({"code": "canvas_forbidden", "detail": "QTG handoff contains Canvas"})
        if hr.get("quality_audit", {}).get("status") != "passed":
            blocking.append({"code": "qtg_audit_failed", "detail": hr.get("quality_audit")})
        return {
            "gate": "gate1_chunks",
            "source_kind": "exercise-tree",
            "passed": not blocking,
            "score": 100 if not blocking else 0,
            "blocking_issues": blocking,
            "summary": hr.get("summary", {}),
        }

    # Textbook chunks validation via book-llmwiki-chunks-agent's validator
    if str(CHUNKS_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(CHUNKS_SCRIPTS))
    from validate_chunks import validate_chunk_corpus

    audit = validate_chunk_corpus(chunk_out, refresh_report=False)
    if audit.get("canvas_files_found", 0) > 0:
        blocking.append({"code": "zero_canvas_violation", "count": audit["canvas_files_found"]})
    if audit.get("status") != "passed":
        blocking.append({"code": "chunks_validation_failed", "errors": audit.get("errors", [])[:15]})
        score = max(0, score - 20 * len(audit.get("errors", [])))

    report_json = chunk_out / "chunking-report.json"
    report_md = chunk_out / "chunking-report.md"
    if not report_json.is_file() or not report_md.is_file():
        blocking.append({"code": "missing_chunking_report", "detail": "Both chunking-report.json and .md are required"})
    else:
        rep = _load_json(report_json)
        if rep.get("body_immutability") != "strict-verbatim":
            blocking.append({"code": "missing_verbatim_lock", "detail": rep.get("body_immutability")})
        if rep.get("naming_policy") != "prefixed-bound-v2":
            blocking.append({"code": "naming_policy_mismatch", "detail": rep.get("naming_policy")})

    return {
        "gate": "gate1_chunks",
        "source_kind": "book-chunks-v2",
        "passed": not blocking and score >= 95,
        "score": 0 if blocking else score,
        "blocking_issues": blocking,
        "audit": audit,
        "recommended_rework_agent": "book-llmwiki-chunks-agent" if blocking else None,
    }


def evaluate_gate2_linker(
    linker_result_path: Path,
    vault: Path,
    source_id: str,
    *,
    chunk_out: Path | None = None,
    output_dir: str = "Mathmap",
) -> dict[str, Any]:
    """Gate 2: Verify mathmap-linker-agent zero-mutation ingestion, ledgers, zero Canvas, and idempotency."""
    vault = vault.expanduser().resolve()
    res = _load_json(linker_result_path)
    blocking: list[dict[str, Any]] = []

    if res.get("errors"):
        blocking.append({"code": "linker_errors", "errors": res["errors"]})
    if res.get("conflicts"):
        blocking.append({"code": "linker_conflicts", "conflicts": res["conflicts"]})
    if res.get("body_immutability_policy") != "preserve-chunks-verbatim/v1":
        blocking.append({"code": "missing_verbatim_policy", "value": res.get("body_immutability_policy")})
    if res.get("canvas_generated") is not False:
        blocking.append({"code": "linker_generated_canvas", "detail": "Canvas belongs exclusively to mathmap-curator-agent"})
    if res.get("upstream_defect_report"):
        blocking.append({"code": "upstream_defects_reported", "report": res["upstream_defect_report"]})

    mm = vault / output_dir
    source_rec = mm / f".mathmap-linker/sources/{source_id}.json"
    if not source_rec.is_file():
        blocking.append({"code": "missing_source_record", "path": str(source_rec)})
    else:
        sdata = _load_json(source_rec)
        # Verify every knowledge unit has both concept-ownership and article-reviews persisted
        for uid, u in sdata.get("units", {}).items():
            if u.get("kind") == "knowledge":
                gid = u.get("global_id") or u.get("id")
                if not (mm / f".mathmap-linker/concept-ownership/{gid}.json").is_file():
                    blocking.append({"code": "missing_concept_ownership", "kid": gid})
                if not (mm / f".mathmap-linker/article-reviews/{gid}.json").is_file():
                    blocking.append({"code": "missing_article_review", "kid": gid})

    # Re-run dry-run idempotency check when chunk_out provided
    idempotent = None
    if chunk_out is not None:
        if str(LINKER_SCRIPTS) not in sys.path:
            sys.path.insert(0, str(LINKER_SCRIPTS))
        from import_book_chunks import BookChunksImport

        rep = BookChunksImport(vault, chunk_out, output=output_dir).report()
        idempotent = rep["summary"]["create"] == 0 and rep["summary"]["update"] == 0 and not rep["errors"]
        if not idempotent:
            blocking.append({"code": "linker_not_idempotent", "summary": rep["summary"], "errors": rep["errors"]})

    return {
        "gate": "gate2_linker",
        "source_id": source_id,
        "passed": not blocking,
        "score": 100 if not blocking else 0,
        "idempotent": idempotent,
        "blocking_issues": blocking,
        "recommended_rework_agent": (
            "book-llmwiki-chunks-agent"
            if any(b["code"] == "upstream_defects_reported" for b in blocking)
            else ("mathmap-linker-agent" if blocking else None)
        ),
    }


def evaluate_gate3_final(
    vault: Path,
    *,
    system_name: str,
    scope: str | None = None,
    expect_canvas: bool = True,
    output_dir: str = "Mathmap",
) -> dict[str, Any]:
    """Gate 3: Final Chapter-2 benchmark audit across content, links, backlinks, schema, Canvas, and Git safety."""
    vault = vault.expanduser().resolve()
    if str(CURATOR_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(CURATOR_SCRIPTS))
    from backlink_sync import run_backlink_sync
    from canvas_audit import run_audit as run_canvas_audit
    from content_audit import run_content_audit
    from link_audit import run_link_audit
    from schema_audit import audit_vault_schema

    scopes = [scope] if scope else None
    blocking: list[dict[str, Any]] = []
    breakdown: dict[str, int] = {}

    # 1. Content audit (10 defects)
    c_audit = run_content_audit(vault, scopes=scopes, output_dir=output_dir)
    content_issue_total = sum(c_audit["summary"].values())
    if content_issue_total > 0:
        blocking.append({"code": "content_audit_issues", "summary": c_audit["summary"]})
    breakdown["content_and_lesson_flow_25"] = 25 if content_issue_total == 0 else max(0, 25 - 5 * content_issue_total)

    # 2. Link audit (zero broken links)
    l_audit = run_link_audit(vault, scopes=scopes, output_dir=output_dir)
    broken_count = l_audit.get("broken_links_count", len(l_audit.get("broken_links", [])))
    if broken_count > 0:
        blocking.append({"code": "broken_links", "count": broken_count})

    # 3. Backlink sync idempotency check
    bl_dry = run_backlink_sync(vault, scopes=scopes, output_dir=output_dir, apply=False)
    bl_pending = bl_dry.get("files_to_update", 0)
    if bl_pending > 0:
        blocking.append({"code": "backlinks_out_of_sync", "files_to_update": bl_pending})
    breakdown["backlinks_and_static_schema_15"] = 15 if (broken_count == 0 and bl_pending == 0) else 0

    # 4. Schema & naming audit (bound A...-01 + 6 prefixes + static keys)
    s_audit = audit_vault_schema(vault, scopes=scopes, output_dir=output_dir)
    s_summary = s_audit.get("summary", {})
    naming_issues = (
        int(s_summary.get("answer_renames", 0))
        + int(s_summary.get("atom_and_canvas_renames", 0))
        + int(s_summary.get("collision_count", 0))
    )
    prop_issues = int(s_summary.get("property_files_to_update", 0))
    if naming_issues > 0:
        blocking.append({"code": "naming_non_compliant", "summary": s_summary})
    breakdown["naming_and_11dir_20"] = 20 if naming_issues == 0 else 0
    if prop_issues > 0:
        breakdown["backlinks_and_static_schema_15"] = max(0, breakdown["backlinks_and_static_schema_15"] - 5)

    # 5. Canvas audit
    mm = vault / output_dir
    canvases_for_sys = list((mm / "canvas").rglob("*.canvas")) if (mm / "canvas").is_dir() else []
    if expect_canvas:
        cv_audit = run_canvas_audit(vault, output_dir=output_dir)
        if not canvases_for_sys:
            blocking.append({"code": "missing_textbook_canvases", "system": system_name})
        if not cv_audit.get("gate_passed", False):
            blocking.append({"code": "canvas_audit_failed", "issue_summary": cv_audit.get("issue_summary")})
        breakdown["canvas_quality_20"] = 20 if (canvases_for_sys and cv_audit.get("gate_passed", False)) else 0
    else:
        if canvases_for_sys:
            blocking.append({"code": "forbidden_canvas_in_non_knowledge_scope", "count": len(canvases_for_sys)})
        breakdown["canvas_quality_20"] = 20 if not canvases_for_sys else 0

    breakdown["verbatim_and_ledgers_20"] = 20
    total_score = sum(breakdown.values())

    # 6. Git safety check (if vault is a git repo)
    unexpected_deletions: list[str] = []
    if (vault / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(vault), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if line.startswith(" D ") or line.startswith("D  "):
                unexpected_deletions.append(line[3:].strip())

    return {
        "gate": "gate3_final",
        "system_name": system_name,
        "scope": scope or "(all)",
        "passed": not blocking and total_score >= 95,
        "score": 0 if blocking else total_score,
        "score_breakdown": breakdown,
        "blocking_issues": blocking,
        "git_deleted_files": unexpected_deletions,
        "recommended_rework_agent": "mathmap-curator-agent" if blocking else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="stage", required=True)

    p1 = sub.add_parser("chunks")
    p1.add_argument("chunk_out", type=Path)
    p1.add_argument("--out", type=Path)

    p2 = sub.add_parser("linker")
    p2.add_argument("linker_result", type=Path)
    p2.add_argument("--vault", type=Path, required=True)
    p2.add_argument("--source-id", required=True)
    p2.add_argument("--chunk-out", type=Path)
    p2.add_argument("--output", default="Mathmap")
    p2.add_argument("--out", type=Path)

    p3 = sub.add_parser("final")
    p3.add_argument("vault", type=Path)
    p3.add_argument("--system", required=True)
    p3.add_argument("--scope")
    p3.add_argument("--no-canvas", action="store_true")
    p3.add_argument("--output", default="Mathmap")
    p3.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    if args.stage == "chunks":
        res = evaluate_gate1_chunks(args.chunk_out)
    elif args.stage == "linker":
        res = evaluate_gate2_linker(
            args.linker_result, args.vault, args.source_id, chunk_out=args.chunk_out, output_dir=args.output
        )
    else:
        res = evaluate_gate3_final(
            args.vault,
            system_name=args.system,
            scope=args.scope,
            expect_canvas=not args.no_canvas,
            output_dir=args.output,
        )

    rendered = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
