#!/usr/bin/env python3
"""Resumable LLM-native textbook chunking pipeline runner for book-llmwiki-chunks-agent v3.

Architecture (Karpathy LLM Wiki + LumberChunker + PageIndex + GraphRAG Multi-Pass Gleaning):
- Stage 1: Init / freeze raw source (`chunks-profile.json`)
- Stage 2: Convert PDF via MinerU OCR if source is PDF (`book.raw.md`)
- Stage 3: PageIndex Hierarchical Structure Modeling (`structure-job.json` -> LLM -> `structure-review.json`)
- Stage 4: LumberChunker Sliding-Window Chunking + LLM-Authored `lesson_layouts`
           (`chunk-jobs.json` -> LLM -> `chunk-decisions.json`)
- Stage 5: GraphRAG Multi-Pass Gleaning Semantics Extraction (`semantics-jobs.json` -> LLM ->
           `semantics-review.json`, emitting `gleaning-job.json` & looping until 100% formula/concept
           signals are accounted for in v2 / `--strict-gleaning` mode)
- Stage 5.5 (optional `--require-lint`): Karpathy Semantic Critic Lint (`lint-job.json` -> LLM -> `lint-review.json`)
- Stage 6: Deterministic Mathmap 11-dir materialization (ZERO Canvas) + root `<完整书名>.md` reader
- Stage 7 & 8: Structured `chunking-report.json/.md` + 10-defect final validation gate

Execution modes (`--llm-mode`):
- `interactive` (default): pauses cleanly with exit code 2 at each LLM checkpoint so the host agent
  (Antigravity / Codex / Claude) performs deep reasoning using `prompts/*.md` & recall signals.
- `api`: invokes an OpenAI-compatible or Gemini API endpoint via `llm_driver.py` end-to-end,
  including automatic Pass 2 GraphRAG Gleaning retries when signals are missed.

Exit codes:
- 0: Pipeline completed and passed all 10-defect + zero-Canvas validation gates.
- 2: Checkpoint reached — waiting for an LLM-reviewed JSON decision artifact.
- 1: Validation or configuration error.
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

from chunk_book import finalize_chunks, prepare_chunk_jobs
from teaching_excerpts import pending_view_boundary_reviews
from chunks_core import atomic_write_json, load_json, safe_component, seal_artifact, sha256_file, verify_sealed_artifact
from convert_pdf import DEFAULT_ENV_FILE, convert_pdf_to_markdown, load_settings
from extract_semantics import finalize_semantics, prepare_semantics_jobs
from generate_report import generate_chunking_report
from init_chunks import default_source_folder_name, init_chunks_profile
from llm_driver import STAGE_PROMPTS, build_delta_gleaning_payload, invoke_llm_json, merge_gleaning_delta
from materialize_chunks import materialize_chunks
from plan_structure import finalize_structure, prepare_structure_job
from validate_chunks import validate_chunk_corpus
from subject_review import prompt_context
from subject_profiles import artifact_subject

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def _checkpoint(
    stage: str,
    job_path: Path,
    expected_review: Path,
    message: str,
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "review_required",
        "stage": stage,
        "prompt_file": str(PROMPTS_DIR / STAGE_PROMPTS[stage]),
        "job_artifact": str(job_path),
        "expected_review_artifact": str(expected_review),
        "message": message,
    }
    if extra:
        payload.update(extra)
    return payload


def _prepare_lint_job(chunk_fin_path: Path, sem_fin_path: Path, staging_root: Path) -> Path:
    cf = load_json(chunk_fin_path)
    sf = load_json(sem_fin_path)
    lint_job = seal_artifact(
        {
            "schema_version": "chunks-lint-job/v1",
            **prompt_context(artifact_subject(cf["book"])),
            "prompt_file": str(PROMPTS_DIR / "04_critic_lint.md"),
            "chunk_final_sha256": sha256_file(chunk_fin_path),
            "semantics_final_sha256": sha256_file(sem_fin_path),
            "granularity_advisories": cf.get("granularity_advisories", []),
            "transition_audit": cf.get("transition_audit", {}),
            "gleaning_audit": sf.get("gleaning_audit", {}),
            "counts": {
                "knowledge": sum(1 for a in cf["atoms"] if a["kind"] == "knowledge"),
                "problem": sum(1 for a in cf["atoms"] if a["kind"] == "problem"),
                "question": sum(1 for a in cf["atoms"] if a["kind"] == "question"),
                "answer": sum(1 for a in cf["atoms"] if a["kind"] == "answer"),
                "concept": sum(1 for c in sf["concepts"] if c["subtype"] == "concept"),
                "formula": sum(1 for c in sf["concepts"] if c["subtype"] == "formula"),
                "focus": len(sf["focuses"]),
                "convention": len(cf.get("conventions", [])),
                "tip": len(cf.get("tips", [])),
                "relations": len(sf["relations"]),
            },
            "lesson_layouts_declared": sorted((cf.get("lesson_layouts") or {}).keys()),
            "continuity_groups": cf.get("continuity_groups", []),
        }
    )
    out_path = staging_root / "lint-job.json"
    atomic_write_json(out_path, lint_job)
    return out_path


def run_pipeline(
    staging_root: Path,
    chunk_out: Path,
    *,
    source: Path | None = None,
    source_id: str | None = None,
    source_label: str | None = None,
    system_name: str | None = None,
    subject_code: str | None = None,
    subject: str | None = None,
    source_scope: dict | None = None,
    book_title: str | None = None,
    source_name: str | None = None,
    layout_contract: str | None = None,
    use_source_subfolder: bool = False,
    llm_mode: str = "interactive",
    strict_gleaning: bool | None = None,
    strict_transitions: bool = False,
    require_lint: bool = False,
    max_gleaning_rounds: int = 2,
    env_file: Path = DEFAULT_ENV_FILE,
) -> tuple[int, dict[str, Any]]:
    staging_root = staging_root.expanduser().resolve()
    chunk_out = chunk_out.expanduser().resolve()
    if use_source_subfolder:
        folder = (
            safe_component(source_name)
            if source_name
            else (default_source_folder_name(source) if source else safe_component(source_label or "book"))
        )
        chunk_out = (chunk_out / folder).resolve()
    profile_path = staging_root / "chunks-profile.json"

    # Stage 1: Init / freeze source
    if not profile_path.is_file():
        if not (source and source_id and source_label and system_name):
            raise ValueError("Initial run requires --source, --source-id, --source-label, --system-name")
        init_chunks_profile(
            source,
            staging_root,
            chunk_out,
            source_id=source_id,
            source_label=source_label,
            system_name=system_name,
            subject_code=subject_code,
            subject=subject or "math",
            source_scope=source_scope,
            layout_contract=layout_contract,
            book_title=book_title,
            source_folder_name=source_name or chunk_out.name,
        )

    profile = load_json(profile_path)
    from subject_profiles import artifact_subject
    artifact_subject(profile["book"], expected=subject)
    if source_scope is not None and profile["book"].get("source_scope") != source_scope:
        raise ValueError("续跑时教材节选范围发生变化")
    raw_md_path = Path(profile["paths"]["raw_markdown"])

    # Stage 2: Convert PDF via MinerU if needed
    if profile["source"]["kind"] == "pdf" and not raw_md_path.is_file():
        ns = argparse.Namespace(
            env_file=env_file,
            base_url=None,
            poll_interval=5.0,
            max_polls=120,
            request_timeout=60.0,
        )
        conv = convert_pdf_to_markdown(Path(profile["source"]["path"]), raw_md_path, load_settings(ns))
        atomic_write_json(staging_root / "conversion-report.json", conv)

    # Stage 3: Structure planning (PageIndex hierarchical modeling)
    struct_job = staging_root / "structure-job.json"
    struct_rev = staging_root / "structure-review.json"
    struct_fin = staging_root / "structure-final.json"
    if not struct_job.is_file():
        prepare_structure_job(profile_path, staging_root)
    if not struct_rev.is_file():
        if llm_mode == "api":
            rev = invoke_llm_json("structure", load_json(struct_job))
            rev.setdefault("profile_sha256", sha256_file(profile_path))
            rev.setdefault("raw_markdown_sha256", sha256_file(raw_md_path))
            atomic_write_json(struct_rev, rev)
        else:
            return 2, _checkpoint(
                "structure",
                struct_job,
                struct_rev,
                "Read prompts/01_structure_tree.md + structure-job.json and write LLM-reviewed structure-review.json.",
            )
    if not (
        struct_fin.is_file()
        and verify_sealed_artifact(load_json(struct_fin))
        and load_json(struct_fin).get("review_sha256") == sha256_file(struct_rev)
    ):
        finalize_structure(profile_path, struct_rev, staging_root)

    # Stage 4: LumberChunker sliding-window chunking + LLM-authored lesson_layouts
    chunk_jobs = staging_root / "chunk-jobs.json"
    chunk_dec = staging_root / "chunk-decisions.json"
    chunk_fin = staging_root / "chunk-final.json"
    if not chunk_jobs.is_file() or load_json(chunk_jobs).get("structure_final_sha256") != sha256_file(struct_fin):
        prepare_chunk_jobs(struct_fin, staging_root)
    if not chunk_dec.is_file():
        if llm_mode == "api":
            dec = invoke_llm_json("chunking", load_json(chunk_jobs))
            dec.setdefault("structure_final_sha256", sha256_file(struct_fin))
            dec.setdefault("raw_markdown_sha256", sha256_file(raw_md_path))
            atomic_write_json(chunk_dec, dec)
        else:
            return 2, _checkpoint(
                "chunking",
                chunk_jobs,
                chunk_dec,
                "Read prompts/02_lumber_chunking.md + chunk-jobs.json (with recall_signals & windows) and write chunk-decisions.json.",
            )
    if not (
        chunk_fin.is_file()
        and verify_sealed_artifact(load_json(chunk_fin))
        and load_json(chunk_fin).get("decisions_sha256") == sha256_file(chunk_dec)
    ):
        finalize_chunks(struct_fin, chunk_dec, staging_root, strict_transitions=strict_transitions)

    # Stage 5: GraphRAG Multi-Pass Gleaning semantics extraction
    sem_jobs = staging_root / "semantics-jobs.json"
    sem_rev = staging_root / "semantics-review.json"
    sem_fin = staging_root / "semantics-final.json"
    gleaning_job_path = staging_root / "gleaning-job.json"
    if not sem_jobs.is_file() or load_json(sem_jobs).get("chunk_final_sha256") != sha256_file(chunk_fin):
        prepare_semantics_jobs(chunk_fin, staging_root)
    if not sem_rev.is_file():
        if llm_mode == "api":
            rev = invoke_llm_json("semantics", load_json(sem_jobs))
            rev.setdefault("schema_version", "chunks-semantics-review/v2")
            rev.setdefault("chunk_final_sha256", sha256_file(chunk_fin))
            atomic_write_json(sem_rev, rev)
        else:
            return 2, _checkpoint(
                "semantics",
                sem_jobs,
                sem_rev,
                "Read prompts/03_semantics_gleaning.md + semantics-jobs.json (with per-KP formula/concept signals) and write semantics-review.json.",
            )

    if not (
        sem_fin.is_file()
        and verify_sealed_artifact(load_json(sem_fin))
        and load_json(sem_fin).get("review_sha256") == sha256_file(sem_rev)
    ):
        gleaning_round = 0
        while True:
            try:
                finalize_semantics(chunk_fin, sem_rev, staging_root, strict_gleaning=strict_gleaning)
                break
            except ValueError as exc:
                if gleaning_job_path.is_file() and "D9_gleaning_unaccounted" in str(exc):
                    pending = load_json(gleaning_job_path)
                    if pending.get("unaccounted_annotation_count", 0):
                        return 2, _checkpoint(
                            "gleaning", gleaning_job_path, sem_rev,
                            "Review R/T classifications. For real omissions update chunk-decisions.json in Pass 2, "
                            "then regenerate semantics; for prose/formula cues give explicit signal_dispositions. "
                            "Do not replace a missing convention/tip with a formula card.",
                            extra={"gleaning_job": str(gleaning_job_path), "error": str(exc),
                                   "upstream_review": str(chunk_dec)})
                    if llm_mode == "api" and gleaning_round < max_gleaning_rounds:
                        gleaning_round += 1
                        prev_rev = load_json(sem_rev)
                        delta_payload = build_delta_gleaning_payload(prev_rev, pending)
                        delta_resp = invoke_llm_json(
                            "gleaning",
                            delta_payload,
                            extra_instruction=(
                                f"GraphRAG Delta Gleaning Round {gleaning_round}: output ONLY the newly extracted "
                                "concepts/formulas (subtype='formula' for notation tables and formulas) and "
                                "signal_dispositions for `target_knowledge_ids`; Python will merge them cleanly "
                                "with already-complete items."
                            ),
                        )
                        refined = merge_gleaning_delta(prev_rev, delta_resp)
                        refined.setdefault("schema_version", "chunks-semantics-review/v2")
                        refined.setdefault("chunk_final_sha256", sha256_file(chunk_fin))
                        atomic_write_json(sem_rev, refined)
                        continue
                    return 2, _checkpoint(
                        "gleaning",
                        gleaning_job_path,
                        sem_rev,
                        "GraphRAG Gleaning Pass required: unaccounted formula/concept signals detected. Update semantics-review.json and re-run.",
                        extra={"gleaning_job": str(gleaning_job_path), "error": str(exc)},
                    )
                raise

    # Stage 5.5: Optional Karpathy Critic Lint gate
    if require_lint:
        lint_job = _prepare_lint_job(chunk_fin, sem_fin, staging_root)
        lint_rev = staging_root / "lint-review.json"
        if not lint_rev.is_file():
            if llm_mode == "api":
                lrev = invoke_llm_json("lint", load_json(lint_job))
                lrev.setdefault("chunk_final_sha256", sha256_file(chunk_fin))
                lrev.setdefault("semantics_final_sha256", sha256_file(sem_fin))
                atomic_write_json(lint_rev, lrev)
            else:
                return 2, _checkpoint(
                    "lint",
                    lint_job,
                    lint_rev,
                    "Read prompts/04_critic_lint.md + lint-job.json and write lint-review.json (status: 'passed' or 'rework_required').",
                )
        lrev_data = load_json(lint_rev)
        if lrev_data.get("review_method") != "llm" or lrev_data.get("status") != "passed":
            return 2, _checkpoint(
                "lint",
                lint_job,
                lint_rev,
                f"Critic lint status is '{lrev_data.get('status')}'; resolve findings and update lint-review.json.",
            )

        if (lrev_data.get("chunk_final_sha256") != sha256_file(chunk_fin)
                or lrev_data.get("semantics_final_sha256") != sha256_file(sem_fin)):
            return 2, _checkpoint("lint", lint_job, lint_rev, "Lint hashes are stale; independently review the current finalized artifacts.")
        pending_views = pending_view_boundary_reviews(load_json(chunk_fin), lrev_data)
        if pending_views:
            return 2, _checkpoint("lint", lint_job, lint_rev,
                "Review each short teaching fragment in view_boundary_verdicts. Keep requires a source-boundary rationale; "
                "otherwise revise Pass 2 to merge/reclassify it.", extra={"pending_view_ids": pending_views})

    # Stage 6: Materialize Mathmap 11-dir layout (ZERO Canvas)
    # Unchanged sealed source packages are already materialized and may carry source Canvas properties.
    # Re-materializing would erase those properties before the Canvas stage can restore them.
    index_path = staging_root / "materialization-index.json"
    reusable = False
    if index_path.is_file():
        previous = load_json(index_path)
        reusable = (previous.get("structure_final_sha256") == sha256_file(struct_fin)
                    and previous.get("chunk_final_sha256") == sha256_file(chunk_fin)
                    and previous.get("semantics_final_sha256") == sha256_file(sem_fin)
                    and (chunk_out / "chunking-report.json").is_file())
    if not reusable:
        materialize_chunks(struct_fin, chunk_fin, sem_fin, chunk_out, staging_root)

    # Stage 7 & 8: Report + 10-defect final validation
    generate_chunking_report(chunk_out, staging_root)
    audit = validate_chunk_corpus(chunk_out, staging_root, refresh_report=True)
    if audit["status"] != "passed":
        return 1, {"status": "failed", "stage": "validation", "audit": audit}
    return 0, {
        "status": "passed",
        "engine_version": "v3-llm-gleaning",
        "chunk_out": str(chunk_out),
        "report_json": str(chunk_out / "chunking-report.json"),
        "report_md": str(chunk_out / "chunking-report.md"),
        "audit": audit,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging_root", type=Path)
    parser.add_argument("chunk_out", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--source-id")
    parser.add_argument("--source-label")
    parser.add_argument("--system-name")
    parser.add_argument("--subject-code")
    parser.add_argument("--subject", choices=__import__("subject_profiles").subject_keys())
    parser.add_argument("--source-scope", type=Path)
    parser.add_argument("--layout-contract", choices=("legacy", "hierarchical-v1"))
    parser.add_argument("--book-title", default=None, help="Full textbook title for root <书名>.md complete reader")
    parser.add_argument("--source-name", default=None, help="Explicit source book folder name when --use-source-subfolder is set")
    parser.add_argument("--use-source-subfolder", action="store_true", help="Write chunks into <chunk_out>/<source_name>")
    parser.add_argument("--cooperative-handoff", type=Path, default=None, help="Run in cooperative mode from QTG qtg-to-chunks-handoff.json (ZERO Canvas)")
    parser.add_argument("--genre", choices=("textbook", "paper-monograph", "workbook-hybrid"), default="textbook")
    parser.add_argument("--no-canvas", action="store_true", help="Explicitly disable Canvas generation")
    parser.add_argument("--llm-mode", choices=("interactive", "api"), default="interactive")
    parser.add_argument("--strict-gleaning", action="store_true", help="Block if any formula/concept signal is unaccounted")
    parser.add_argument("--strict-transitions", action="store_true", help="Block if any transition question is inside non-problem")
    parser.add_argument("--require-lint", action="store_true", help="Require Pass 4 Critic lint-review.json before materialization")
    parser.add_argument("--max-gleaning-rounds", type=int, default=2)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    args = parser.parse_args(argv)
    if args.cooperative_handoff is not None:
        from cooperative_ingest import run_cooperative_ingest
        res = run_cooperative_ingest(args.cooperative_handoff.expanduser().resolve())
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    try:
        code, payload = run_pipeline(
            args.staging_root,
            args.chunk_out,
            source=args.source,
            source_id=args.source_id,
            source_label=args.source_label,
            system_name=args.system_name,
            subject_code=args.subject_code,
            subject=args.subject,
            source_scope=load_json(args.source_scope) if args.source_scope else None,
            book_title=args.book_title,
            source_name=args.source_name,
            layout_contract=args.layout_contract,
            use_source_subfolder=args.use_source_subfolder,
            llm_mode=args.llm_mode,
            strict_gleaning=True if args.strict_gleaning else None,
            strict_transitions=args.strict_transitions,
            require_lint=args.require_lint,
            max_gleaning_rounds=args.max_gleaning_rounds,
            env_file=args.env_file,
        )
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
