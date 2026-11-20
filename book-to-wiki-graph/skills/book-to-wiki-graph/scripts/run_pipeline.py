#!/usr/bin/env python3
"""Advance the book workflow to its next evidence or publication checkpoint."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from build_canvas import has_teaching_content
from validate_book_graph import artifact_digest, load_json, sha256_file, validate_canvas_review_artifact

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILLS_DIR = SCRIPTS_DIR.parents[1]
RELATE = SKILLS_DIR / "knowledge-relation-mapper" / "scripts" / "relate_book.py"
ALL_STAGES = (
    "init", "prepare-source", "build-draft", "refine-organizers", "atomize",
    "relate", "materialize", "beautify", "canvas", "canvas-review", "validate",
)


class PendingReview(RuntimeError):
    pass


def execute(script: str | Path, *args: str | Path, review_output: Path | None = None,
            return_feedback: bool = False) -> str | None:
    command = [sys.executable, str(SCRIPTS_DIR / script), *map(str, args)]
    print(f"[pipeline] {Path(script).stem} {' '.join(map(str, args[:1]))}", flush=True)
    result = subprocess.run(command, check=False)
    if result.returncode:
        if review_output and review_output.is_file():
            report = load_json(review_output)
            if return_feedback and report.get("status") == "boundary_revision_required":
                return "boundary_revision_required"
            if report.get("status") in {"review_required", "boundary_revision_required"}:
                raise PendingReview(f"Resolve the review queue beside {review_output}")
        raise RuntimeError(f"{Path(script).name} exited with status {result.returncode}")
    return None


def require(path: Path, description: str) -> Path:
    if not path.is_file():
        raise PendingReview(f"{description}: {path}")
    return path


def sealed(path: Path, kind: str, **bindings: Any) -> dict[str, Any]:
    value = load_json(path)
    if value.get("kind") != kind or value.get("artifact_sha256") != artifact_digest(value):
        raise ValueError(f"Invalid {kind} artifact: {path}")
    if any(value.get(key) != expected for key, expected in bindings.items()):
        raise ValueError(f"Stale {kind} artifact: {path}")
    return value


def prepare_jobs(path: Path, kind: str, bindings: dict[str, str], replace: tuple[str, ...],
                 script: str | Path, *args: str | Path) -> dict[str, Any]:
    if path.is_file():
        try:
            return sealed(path, kind, **bindings)
        except ValueError:
            if not replace:
                raise
    execute(script, *args, *replace)
    return sealed(path, kind, **bindings)


def decision(path: Path, kind: str, jobs: Path, binding: str, expected: str) -> dict[str, Any]:
    value = sealed(require(path, f"Review {jobs} and write the decisions"), kind)
    if value.get(binding) != expected or value.get("status") == "incomplete":
        raise PendingReview(f"Complete and bind {path} to the current jobs in {jobs}")
    return value


def verify_frozen_markdown(graph: dict[str, Any]) -> None:
    path = Path(graph["source_markdown"])
    if sha256_file(path) != graph["source_markdown_sha256"]:
        raise ValueError(f"Frozen Markdown changed: {path}")


def atomize(base: Path, work: Path, max_chars: int, replace: tuple[str, ...]) -> Path:
    final = work / "atomization-final.json"
    stage = "atomize_book.py"
    jobs = work / "atomization-jobs.json"
    graph = load_json(base)
    verify_frozen_markdown(graph)
    profile = Path(graph["profile"])
    prepared = prepare_jobs(jobs, "atomization-jobs",
                            {"base_manifest_sha256": sha256_file(base), "profile_sha256": sha256_file(profile)},
                            replace, stage, "prepare", base, "--output-dir", work, "--max-chars", str(max_chars))
    if replace and prepared.get("max_source_chars") != max_chars:
        execute(stage, "prepare", base, "--output-dir", work, "--max-chars", str(max_chars), *replace)
        prepared = sealed(jobs, "atomization-jobs")
    first = work / "round-1-decisions.json"
    first_report = decision(first, "round-1-decisions", jobs, "jobs_sha256", prepared["artifact_sha256"])
    audits = work / "round-2-jobs.json"
    second_jobs = prepare_jobs(audits, "round-2-jobs", {"jobs_sha256": prepared["artifact_sha256"],
                               "round_1_decisions_sha256": first_report["artifact_sha256"]}, replace,
                               stage, "prepare-audit", jobs, first, "--output-dir", work)
    second = work / "round-2-decisions.json"
    second_report = decision(second, "round-2-decisions", audits, "round_2_jobs_sha256", second_jobs["artifact_sha256"])
    if final.exists():
        previous = sealed(final, "atomization-final")
        if (previous.get("base_manifest_sha256") == sha256_file(base)
                and previous.get("bindings", {}).get("round_2_decisions", {}).get("sha256") == second_report["artifact_sha256"]):
            if previous.get("status") != "passed" or previous.get("unresolved_count") != 0:
                raise PendingReview(f"Resolve {work / 'atomization-review-queue.json'}")
            return final
        if not replace:
            raise ValueError(f"Round-two decisions changed; rerun with --overwrite to replace {final}")
    execute(stage, "finalize", jobs, first, audits, second, "--output-dir", work, *replace, review_output=final)
    return final


def relate(base: Path, atom_final: Path, work: Path, replace: tuple[str, ...]) -> tuple[Path, Path]:
    initial_atomization = atom_final
    for cycle in range(3):
        folder = work if cycle == 0 else work / f"feedback-{cycle}"
        atom = sealed(require(atom_final, "Complete atomization first"), "atomization-final",
                      base_manifest_sha256=sha256_file(base))
        verify_frozen_markdown(atom)
        if atom.get("status") != "passed" or atom.get("unresolved_count") != 0:
            raise PendingReview(f"Resolve the atomization queue beside {atom_final}")
        final = folder / "relation-final.json"
        if final.exists():
            result = sealed(final, "relation-final-v2")
            path = folder / "round-3-audit.json"
            changed_decisions = (result.get("manifest_sha256") != sha256_file(base)
                                 or result.get("atomization_final_sha256") != atom["artifact_sha256"]
                                 or (path.is_file() and result.get("bindings", {}).get("round_3_audit", {}).get("sha256") != load_json(path).get("artifact_sha256")))
            if changed_decisions and not replace:
                raise ValueError(f"Graph inputs changed; rerun with --overwrite to replace {final}")
            if not changed_decisions:
                if result.get("status") == "passed" and result.get("unresolved_count") == 0:
                    return final, atom_final
                if result.get("status") == "boundary_revision_required":
                    if cycle >= int(atom.get("feedback_cycle", {}).get("max_cycles", 2)):
                        raise PendingReview(f"Boundary feedback reached its limit. Inspect {folder / 'relation-review-queue.json'}")
                    next_folder = work / f"feedback-{cycle + 1}"
                    feedback_jobs = next_folder / "atomization-feedback-jobs.json"
                    feedback_packet = prepare_jobs(feedback_jobs, "atomization-feedback-jobs",
                                                  {"atomization_final_sha256": atom["artifact_sha256"], "relation_final_sha256": result["artifact_sha256"]},
                                                  replace, "atomize_book.py", "prepare-feedback", atom_final, final, "--output-dir", next_folder)
                    feedback = next_folder / "atomization-feedback-decisions.json"
                    response = decision(feedback, "atomization-feedback-decisions", feedback_jobs,
                                        "feedback_jobs_sha256", feedback_packet["artifact_sha256"])
                    next_atom = next_folder / "atomization-final.json"
                    if next_atom.is_file():
                        previous = sealed(next_atom, "atomization-final")
                        history = previous.get("feedback_cycle", {}).get("history", [])
                        feedback_changed = not history or history[-1].get("decisions_sha256") != response["artifact_sha256"]
                        if feedback_changed and not replace:
                            raise ValueError(f"Feedback changed; rerun with --overwrite to replace {next_atom}")
                    else:
                        feedback_changed = True
                    if feedback_changed:
                        execute("atomize_book.py", "finalize-feedback", atom_final, feedback_jobs, feedback,
                                "--output-dir", next_folder, *replace, review_output=next_atom)
                    atom_final = next_atom
                    continue
                raise PendingReview(f"Resolve {folder / 'relation-review-queue.json'}")
        concept = folder / "concept-jobs.json"
        concept_jobs = prepare_jobs(concept, "concept-jobs", {"manifest_sha256": sha256_file(base),
                                    "atomization_final_sha256": atom["artifact_sha256"]}, replace,
                                    RELATE, "prepare-concepts", base, "--atomization-final", atom_final, "--output-dir", folder)
        first = folder / "round-1-concepts.json"
        first_result = decision(first, "round-1-concepts", concept, "concept_jobs_sha256", concept_jobs["artifact_sha256"])
        relation = folder / "relation-jobs.json"
        relation_jobs = prepare_jobs(relation, "relation-jobs-v2", {"concept_jobs_sha256": concept_jobs["artifact_sha256"],
                                     "round_1_concepts_sha256": first_result["artifact_sha256"]}, replace,
                                     RELATE, "prepare-relations", concept, first, "--output-dir", folder)
        second = folder / "round-2-relations.json"
        second_result = decision(second, "round-2-relations-v2", relation, "relation_jobs_sha256", relation_jobs["artifact_sha256"])
        audit = folder / "graph-audit-jobs.json"
        graph_audit_jobs = prepare_jobs(audit, "graph-audit-jobs", {"relation_jobs_sha256": relation_jobs["artifact_sha256"],
                                        "round_2_relations_sha256": second_result["artifact_sha256"]}, replace,
                                        RELATE, "prepare-audit", relation, second, "--output-dir", folder)
        third = folder / "round-3-audit.json"
        decision(third, "round-3-audit", audit, "graph_audit_jobs_sha256", graph_audit_jobs["artifact_sha256"])
        status = execute(RELATE, "finalize", concept, first, relation, second, audit, third,
                         "--output-dir", folder, *replace, review_output=final, return_feedback=True)
        if status == "boundary_revision_required":
            return relate(base, initial_atomization, work, replace)
        return final, atom_final
    raise PendingReview("Automatic relation feedback reached its configured limit")


def review_canvas(index: Path, work: Path, replace: tuple[str, ...]) -> Path:
    jobs = work / "canvas-review-jobs.json"
    draft = work / "canvas-review-draft.json"
    decisions = work / "canvas-review-decisions.json"
    final = work / "canvas-review-final.json"
    if not jobs.exists() or (replace and load_json(jobs).get("canvas_index_sha256") != sha256_file(index)):
        reuse = ("--previous-review", final) if final.is_file() else ()
        execute("canvas_review.py", "prepare", index, "--output", jobs, *reuse, *replace)
    packet = sealed(jobs, "canvas-review-jobs", canvas_index_sha256=sha256_file(index))
    require(draft, f"Open the PNGs listed in {jobs} and record actual observations")
    if load_json(draft).get("canvas_review_jobs_sha256") != packet["artifact_sha256"]:
        raise PendingReview(f"Update {draft} against the current jobs digest in {jobs}")
    if final.is_file():
        previous = sealed(final, "canvas-review-final")
        if (previous.get("jobs_sha256") == packet["artifact_sha256"]
                and previous.get("draft_sha256") == sha256_file(draft)
                and not validate_canvas_review_artifact(final, index)):
            return final
    execute("canvas_review.py", "seal-decisions", jobs, draft, "--output", decisions, "--overwrite")
    execute("canvas_review.py", "finalize", jobs, decisions, "--output-dir", work, "--overwrite", review_output=final)
    return final


def run_pipeline(
    staging_dir: Path, book_root: Path, stages: list[str], overwrite: bool = False,
    font: str | None = None, source: Path | None = None, max_chars: int = 12000,
) -> None:
    staging, book = staging_dir.resolve(), book_root.resolve()
    if staging.is_relative_to(book):
        raise ValueError("Staging must be outside the materialized book directory")
    replace = ("--overwrite",) if overwrite else ()
    profile = staging / "book-profile.json"
    markdown = staging / "book.toc-formatted.md"
    draft = staging / "draft-book-graph.json"
    refined = staging / "refined-draft-book-graph.json"
    atom_final = staging / "atomization" / "atomization-final.json"
    relation_dir = staging / "relations"
    manifest = book / "book-graph.json"
    canvas_dir = book / "Canvas"
    canvas_index = canvas_dir / "canvas-index.json"
    review_dir = staging / "canvas-review"
    canvas_review = review_dir / "canvas-review-final.json"
    relation_final = None
    for stage in ALL_STAGES:
        if stage not in stages:
            continue
        if stage == "init":
            if not profile.exists():
                original = source or require(staging / "book.raw.md", "Supply --source with a PDF or Markdown file")
                execute("init_book.py", original, staging, book, "--output", profile)
            if source and Path(load_json(profile)["source"]["path"]).resolve() != source.resolve():
                raise ValueError(f"Profile belongs to a different source: {profile}")
        elif stage in {"prepare-source", "build-draft"}:
            config = load_json(require(profile, "Initialize the source profile"))
            original = Path(config["source"]["path"])
            if sha256_file(original) != config["source"]["sha256"]:
                raise ValueError(f"Frozen source changed: {original}")
            raw = staging / "book.raw.md" if config["source"]["kind"] == "pdf" else original
            if stage == "prepare-source" and raw != original and not raw.is_file():
                execute("convert_pdf.py", original, "--output", raw, "--report", staging / "conversion-report.json")
            if stage == "build-draft":
                plan = require(staging / "toc-plan.json", "Read the source and review the printed table of contents")
                require(raw, "Prepare source Markdown")
                report_path = staging / "toc-format-report.json"
                if draft.exists():
                    previous = load_json(report_path) if report_path.is_file() else {}
                    stale = (previous.get("input_markdown_sha256") not in {None, sha256_file(raw)}
                             or previous.get("toc_plan_sha256") not in {None, sha256_file(plan)})
                    if not stale:
                        verify_frozen_markdown(load_json(draft))
                        continue
                    if not replace:
                        raise ValueError(f"Source layout inputs changed; rerun with --overwrite to replace {draft}")
                execute("build_draft_from_toc.py", profile, raw, plan,
                        "--output-markdown", markdown, "--output-report", report_path,
                        "--output-draft", draft, *replace)
        elif stage == "refine-organizers":
            require(draft, "Build the TOC draft")
            organizer = require(staging / "organizer-review.json", f"Review organizer ownership in {draft}")
            review = decision(organizer, "organizer-review", draft, "base_manifest_sha256", sha256_file(draft))
            if refined.exists():
                refined_graph = load_json(refined)
                if refined_graph.get("organizer_review", {}).get("sha256") == review["artifact_sha256"]:
                    verify_frozen_markdown(refined_graph)
                    continue
                if not replace:
                    raise ValueError(f"Organizer decisions changed; rerun with --overwrite to replace {refined}")
            if not refined.exists() or replace:
                execute("refine_organizers.py", draft, organizer, "--output", refined,
                        "--report", staging / "organizer-review-report.json", *replace)
        elif stage == "atomize":
            atom_final = atomize(require(refined, "Complete organizer review"), atom_final.parent, max_chars, replace)
        elif stage in {"relate", "materialize"}:
            require(refined, "Complete organizer review")
            if relation_final is None:
                relation_final, atom_final = relate(refined, atom_final, relation_dir, replace)
            if stage == "materialize":
                if manifest.exists():
                    existing = load_json(manifest)
                    if existing.get("relation_review", {}).get("final_artifact", {}).get("sha256") != load_json(relation_final)["artifact_sha256"]:
                        raise ValueError(f"Book output has a different reviewed graph: {manifest}. Use a fresh output directory for the new edition.")
                else:
                    if book.exists():
                        raise ValueError(f"Output directory already exists without a verified book graph: {book}")
                    execute("materialize_book.py", refined, atom_final, "--relation-final", relation_final,
                            "--book-root", book, "--output-manifest", manifest, *replace)
        else:
            run_profile = book / "book-profile.json"
            config = load_json(require(run_profile, "Materialize the book"))
            graph = load_json(require(manifest, "Materialize the book graph"))
            featured = set((graph.get("relation_review") or {}).get("featured_example_keys", []))
            canvas_enabled = config.get("canvas", {}).get("enabled", False) and has_teaching_content(graph["nodes"], featured)
            if stage == "beautify" and config.get("markdown_beautification", {}).get("enabled", False):
                execute(SKILLS_DIR / "book-markdown-beautifier/scripts/beautify_book_markdown.py", manifest,
                        "--book-root", book, "--theme", config["markdown_beautification"]["theme"],
                        "--report", staging / "markdown-beautification-report.json")
            if stage == "canvas" and canvas_enabled:
                if not canvas_index.exists() or overwrite:
                    font_args = ("--font", font) if font else ()
                    execute("build_canvas.py", manifest, "--book-root", book, "--output-dir", canvas_dir, *font_args, *replace)
                else:
                    execute("validate_book_graph.py", manifest, "--book-root", book, "--canvas-index", canvas_index)
            if stage == "canvas-review" and canvas_enabled:
                review_canvas(require(canvas_index, "Build the Canvas first"), review_dir, replace)
            if stage == "validate":
                canvas_args = ()
                if canvas_enabled and canvas_index.is_file():
                    canvas_args = ("--canvas-index", canvas_index)
                    if config.get("canvas", {}).get("review", {}).get("required_before_completion"):
                        canvas_args += ("--canvas-review", require(canvas_review, "Complete Canvas review"))
                execute("validate_book_graph.py", manifest, "--book-root", book, *canvas_args)
    print("[pipeline] Completed requested stages")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("staging_dir", type=Path)
    parser.add_argument("book_root", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--stages", default=",".join(ALL_STAGES))
    parser.add_argument("--resume-from", choices=ALL_STAGES)
    parser.add_argument("--max-chars", type=int, default=12000)
    parser.add_argument("--font")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    selected = list(ALL_STAGES[ALL_STAGES.index(args.resume_from):]) if args.resume_from else [
        item.strip() for item in args.stages.split(",") if item.strip()
    ]
    if not selected or set(selected) - set(ALL_STAGES):
        parser.error(f"Choose stages from {', '.join(ALL_STAGES)}")
    try:
        run_pipeline(args.staging_dir, args.book_root, selected, args.overwrite, args.font, args.source, args.max_chars)
    except PendingReview as exc:
        print(f"[pipeline] Review required. {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f"[pipeline] Failed. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
