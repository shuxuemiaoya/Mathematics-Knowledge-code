from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .answers import apply_matches, plan_matches
from .audit import audit_graph
from .canvas import build_canvas
from .common import (
    adapter_output_policy,
    ConfigurationError,
    load_json,
    load_profile,
    require_reviewed_adapter,
    safe_name,
    sha256_file,
    validate_adapter_file,
    write_json_atomic,
    write_text_atomic,
)
from .content import apply_content, plan_content, simulate_question_patterns
from .formatting import standardize_corpus
from .handoff import write_handoff_report
from .hierarchy import apply_hierarchy, plan_hierarchy
from .inventory import build_adapter_draft, build_inventory, build_review_worksheet
from .mineru import DEFAULT_ENV_FILE, convert as convert_pdf
from .preflight import build_preflight_report
from .profile import create_profile
from .provenance import lookup_page_for, write_provenance_index
from .runtime import (
    artifacts_current,
    begin_run,
    finish_run,
    init_state,
    implementation_paths,
    input_fingerprint,
    status_state,
    update_stage,
)
from .supplement import (
    apply_supplement,
    find_questions_requiring_supplement,
    has_substantive_reviewed_solution,
    plan_supplement,
)


def artifact_paths(profile: dict[str, Any]) -> dict[str, Path]:
    staging = Path(profile["paths"]["staging_root"])
    graph = Path(profile["paths"]["graph_root"])
    return {
        "inventory": Path(profile["format"]["inventory"]),
        "adapter": Path(profile["format"]["adapter"]),
        "adapter_draft": staging / "format-adapter.draft.json",
        "review_worksheet": staging / "format-review-worksheet.md",
        "preflight": staging / "preflight-report.json",
        "provenance": staging / "source-provenance-index.json",
        "state": staging / "pipeline-state.json",
        "hierarchy": staging / "hierarchy-manifest.json",
        "hierarchy_coverage": staging / "hierarchy-coverage-manifest.json",
        "content": staging / "question-type-manifest.json",
        "content_application": staging / "content-application-report.json",
        "answers": staging / "answer-match-manifest.json",
        "answer_application": staging / "answer-application-report.json",
        "supplement_plan": staging / "supplemental-solutions-manifest.json",
        "supplement_application": staging / "supplemental-solution-application-report.json",
        "formatting": staging / "markdown-standardization-report.json",
        "graph_manifest": staging / "graph-manifest.json",
        "canvas": graph / safe_name(f"{profile['title']}.canvas", "graph.canvas"),
        "audit": staging / "final-audit-report.json",
        "handoff_json": staging / "handoff-report.json",
        "handoff_md": staging / "handoff-report.md",
    }


def ensure_raw_sources(profile_path: Path, profile: dict[str, Any], args: argparse.Namespace) -> None:
    for source in profile["sources"]:
        raw = Path(source["markdown_path"])
        if raw.is_file():
            continue
        if source["kind"] == "md":
            write_text_atomic(raw, Path(source["path"]).read_text(encoding="utf-8-sig"), overwrite=False)
            continue
        if args.skip_conversion:
            raise ConfigurationError(f"Converted Markdown is missing for role {source['role']}: {raw}")
        conversion_args = SimpleNamespace(
            output=None,
            report=str(Path(profile["paths"]["staging_root"]) / f"{source['role']}-conversion-report.json"),
            env_file=args.env_file,
            base_url=args.base_url,
            language=args.mineru_language,
            poll_interval=args.poll_interval,
            max_polls=args.max_polls,
            request_timeout=args.request_timeout,
            overwrite=args.overwrite,
        )
        convert_pdf(profile_path, source["role"], conversion_args)
    if any(source.get("kind") == "pdf" for source in profile["sources"]):
        write_provenance_index(
            profile_path, Path(profile["paths"]["staging_root"]) / "source-provenance-index.json"
        )


def stage_has_owned_outputs(state_path: Path, stage: str) -> bool:
    if not state_path.is_file():
        return False
    record = load_json(state_path).get("stages", {}).get(stage, {})
    return bool(record.get("artifacts"))


def remove_owned_stage_outputs(
    state_path: Path, stage: str, candidates: list[Path]
) -> list[str]:
    """Remove disabled outputs only when the pipeline still owns their hashes."""
    if not state_path.is_file():
        return []
    record = load_json(state_path).get("stages", {}).get(stage, {})
    owned = {
        str(Path(item["path"]).resolve()): item
        for item in record.get("artifacts", [])
    }
    removed: list[str] = []
    for candidate in candidates:
        path = candidate.resolve()
        if not path.exists():
            continue
        item = owned.get(str(path))
        if item is None:
            raise ConfigurationError(
                f"Refusing to remove unowned disabled {stage} output: {path}"
            )
        if not path.is_file() or sha256_file(path) != item.get("sha256"):
            raise ConfigurationError(
                f"Refusing to remove drifted disabled {stage} output: {path}"
            )
        path.unlink()
        removed.append(str(path))
    return removed


def _run_pipeline(profile_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    profile_path = profile_path.resolve()
    profile = load_profile(profile_path)
    paths = artifact_paths(profile)
    Path(profile["paths"]["staging_root"]).mkdir(parents=True, exist_ok=True)
    if not paths["state"].exists():
        init_state(profile_path, paths["state"])
    preflight_fingerprint = input_fingerprint(
        [profile_path, *[Path(source["path"]) for source in profile["sources"]]],
        {
            "stage_contract": 1,
            "skip_conversion": bool(args.skip_conversion),
            "overwrite": bool(args.overwrite),
            "env_file": str(args.env_file) if args.env_file else None,
        },
    )
    update_stage(paths["state"], "preflight", "running", fingerprint=preflight_fingerprint)
    preflight = build_preflight_report(
        profile_path,
        env_file=args.env_file,
        skip_conversion=args.skip_conversion,
        overwrite=args.overwrite,
    )
    write_json_atomic(paths["preflight"], preflight, overwrite=True)
    if preflight["status"] != "passed":
        message = "; ".join(
            str(item.get("message") or item.get("kind"))
            for item in preflight.get("errors", [])
        )
        update_stage(
            paths["state"],
            "preflight",
            "failed",
            [paths["preflight"]],
            message=message,
            fingerprint=preflight_fingerprint,
        )
        raise ConfigurationError(f"Preflight failed: {message}")
    update_stage(
        paths["state"],
        "preflight",
        "completed",
        [paths["preflight"]],
        fingerprint=preflight_fingerprint,
    )
    if not args.env_file and preflight.get("credentials", {}).get("env_file"):
        args.env_file = preflight["credentials"]["env_file"]
    conversion_artifacts = [Path(source["markdown_path"]) for source in profile["sources"]]
    conversion_artifacts.extend(
        Path(profile["paths"]["staging_root"]) / f"{source['role']}-conversion-report.json"
        for source in profile["sources"] if source.get("kind") == "pdf"
    )
    if any(source.get("kind") == "pdf" for source in profile["sources"]):
        conversion_artifacts.append(paths["provenance"])
    conversion_fingerprint = input_fingerprint(
        [profile_path, *[Path(source["path"]) for source in profile["sources"]]],
        {"stage_contract": 3},
    )
    if not artifacts_current(paths["state"], "pdf-conversion", conversion_artifacts, conversion_fingerprint):
        update_stage(paths["state"], "pdf-conversion", "running", fingerprint=conversion_fingerprint)
        ensure_raw_sources(profile_path, profile, args)
        update_stage(
            paths["state"],
            "pdf-conversion",
            "completed",
            conversion_artifacts,
            fingerprint=conversion_fingerprint,
        )

    inventory_fingerprint = input_fingerprint(
        [
            profile_path,
            *conversion_artifacts,
            *implementation_paths("inventory", "common"),
        ],
        {"stage_contract": 4},
    )
    inventory_required = [paths["inventory"], paths["review_worksheet"]]
    inventory_reused = artifacts_current(
        paths["state"], "format-inventory", inventory_required, inventory_fingerprint
    )
    if inventory_reused:
        inventory = load_json(paths["inventory"])
    else:
        update_stage(paths["state"], "format-inventory", "running", fingerprint=inventory_fingerprint)
        inventory = build_inventory(profile_path)
        write_json_atomic(paths["inventory"], inventory, overwrite=True)
        draft = build_adapter_draft(profile_path, inventory)
        write_text_atomic(
            paths["review_worksheet"],
            build_review_worksheet(profile_path, inventory, draft),
            overwrite=True,
        )
    if not paths["adapter"].is_file() and getattr(args, "archetype", None):
        from .archetypes import build_archetype_adapter
        build_archetype_adapter(profile_path, archetype=args.archetype, output_path=paths["adapter"], overwrite=args.overwrite)

    if not paths["adapter"].is_file():
        draft = build_adapter_draft(profile_path, inventory)
        write_json_atomic(
            paths["adapter_draft"],
            draft,
            overwrite=True,
        )
        if not paths["review_worksheet"].is_file():
            write_text_atomic(
                paths["review_worksheet"],
                build_review_worksheet(profile_path, inventory, draft),
                overwrite=True,
            )
        update_stage(
            paths["state"],
            "format-inventory",
            "review_required",
            [paths["inventory"], paths["adapter_draft"], paths["review_worksheet"]],
            "Create and review format-adapter.json",
            inventory_fingerprint,
        )
        return {
            "schema_version": 1,
            "status": "review_required",
            "next_stage": "format-adapter-review",
            "inventory": str(paths["inventory"]),
            "adapter_draft": str(paths["adapter_draft"]),
            "review_worksheet": str(paths["review_worksheet"]),
            "adapter": str(paths["adapter"]),
        }
    adapter = require_reviewed_adapter(profile, paths["adapter"])
    output_policy = adapter_output_policy(adapter)
    if not inventory_reused:
        update_stage(
            paths["state"],
            "format-inventory",
            "completed",
            inventory_required,
            fingerprint=inventory_fingerprint,
        )

    hierarchy_required = [paths["hierarchy"], paths["hierarchy_coverage"]]
    if paths["hierarchy_coverage"].is_file():
        existing_coverage = load_json(paths["hierarchy_coverage"])
        hierarchy_required.extend(
            Path(item["content_source"])
            for item in existing_coverage.get("notes", [])
            if item.get("content_source")
        )
    hierarchy_fingerprint = input_fingerprint(
        [
            profile_path,
            paths["adapter"],
            *conversion_artifacts,
            *implementation_paths("hierarchy", "common"),
        ],
        {"stage_contract": 3},
    )
    hierarchy_reused = artifacts_current(
        paths["state"], "hierarchy-segmentation", hierarchy_required, hierarchy_fingerprint
    )
    if hierarchy_reused:
        hierarchy = load_json(paths["hierarchy"])
    else:
        update_stage(paths["state"], "hierarchy-segmentation", "running", fingerprint=hierarchy_fingerprint)
        hierarchy = plan_hierarchy(profile_path, paths["adapter"])
        write_json_atomic(paths["hierarchy"], hierarchy, overwrite=True)
        if hierarchy["status"] != "passed":
            update_stage(
                paths["state"],
                "hierarchy-segmentation",
                "review_required",
                [paths["hierarchy"]],
                fingerprint=hierarchy_fingerprint,
            )
            return {"schema_version": 1, "status": "review_required", "next_stage": "hierarchy-review", "manifest": str(paths["hierarchy"])}
        hierarchy_owned_overwrite = (
            args.overwrite
            or paths["hierarchy_coverage"].is_file()
            or stage_has_owned_outputs(paths["state"], "hierarchy-segmentation")
        )
        coverage = apply_hierarchy(
            profile_path, paths["adapter"], paths["hierarchy"], hierarchy_owned_overwrite
        )
        hierarchy_required.extend(
            Path(item["content_source"])
            for item in coverage.get("notes", [])
            if item.get("content_source")
        )
        update_stage(
            paths["state"],
            "hierarchy-segmentation",
            "completed",
            hierarchy_required,
            fingerprint=hierarchy_fingerprint,
        )

    content_required = [paths["content"], paths["content_application"]]
    hierarchy_coverage = load_json(paths["hierarchy_coverage"])
    content_inputs = [profile_path, paths["adapter"], paths["hierarchy"], paths["hierarchy_coverage"]]
    content_inputs.extend(
        Path(item["content_source"])
        for item in hierarchy_coverage.get("notes", [])
        if item.get("content_source")
    )
    content_inputs.extend(
        implementation_paths("content", "answers", "spans", "common")
    )
    content_fingerprint = input_fingerprint(content_inputs, {"stage_contract": 5})
    content_reused = hierarchy_reused and artifacts_current(
        paths["state"], "content-segmentation", content_required, content_fingerprint
    )
    if content_reused:
        content = load_json(paths["content"])
    else:
        update_stage(paths["state"], "content-segmentation", "running", fingerprint=content_fingerprint)
        content = plan_content(profile_path, paths["adapter"], paths["hierarchy_coverage"])
        write_json_atomic(paths["content"], content, overwrite=True)
        if content["status"] != "passed":
            update_stage(
                paths["state"],
                "content-segmentation",
                "review_required",
                [paths["content"]],
                fingerprint=content_fingerprint,
            )
            return {"schema_version": 1, "status": "review_required", "next_stage": "content-review", "manifest": str(paths["content"])}
        content_owned_overwrite = (
            args.overwrite
            or paths["content_application"].is_file()
            or stage_has_owned_outputs(paths["state"], "content-segmentation")
        )
        apply_content(profile_path, paths["adapter"], paths["content"], content_owned_overwrite)
        update_stage(
            paths["state"],
            "content-segmentation",
            "completed",
            content_required,
            fingerprint=content_fingerprint,
        )

    answer_inputs = [profile_path, paths["adapter"], paths["content"]]
    answer_markdown_path: Path | None = None
    if profile.get("answers", {}).get("mode") != "unavailable":
        answer_role = "combined" if profile["answers"]["mode"] == "embedded" else "answers"
        answer_markdown_inputs = [
            Path(source["markdown_path"])
            for source in profile["sources"]
            if source.get("role") == answer_role
        ]
        answer_inputs.extend(answer_markdown_inputs)
        answer_markdown_path = (
            answer_markdown_inputs[0] if answer_markdown_inputs else None
        )
    answer_inputs.extend(implementation_paths("answers", "spans", "common"))
    answer_fingerprint = input_fingerprint(answer_inputs, {"stage_contract": 6})
    answer_required = [paths["answers"], paths["answer_application"]]
    answer_reused = content_reused and artifacts_current(
        paths["state"], "answer-matching", answer_required, answer_fingerprint
    )
    if answer_reused:
        answers = load_json(paths["answers"])
    else:
        update_stage(paths["state"], "answer-matching", "running", fingerprint=answer_fingerprint)
        existing_answers = load_json(paths["answers"]) if paths["answers"].is_file() else {}
        manually_reviewed_current = bool(
            existing_answers.get("status") == "passed"
            and existing_answers.get("reviewer_confirmed") is True
            and existing_answers.get("adapter_sha256") == sha256_file(paths["adapter"])
            and existing_answers.get("content_manifest_sha256") == sha256_file(paths["content"])
            and (
                profile.get("answers", {}).get("mode") == "unavailable"
                or (
                    answer_markdown_path is not None
                    and existing_answers.get("answer_markdown_sha256")
                    == sha256_file(answer_markdown_path)
                )
            )
        )
        if manually_reviewed_current:
            answers = existing_answers
        else:
            answers = plan_matches(profile_path, paths["adapter"], paths["content"])
            write_json_atomic(paths["answers"], answers, overwrite=True)
    if answers["status"] != "passed":
        update_stage(
            paths["state"],
            "answer-matching",
            "review_required",
            [paths["answers"]],
            fingerprint=answer_fingerprint,
        )
        return {"schema_version": 1, "status": "review_required", "next_stage": "answer-review", "manifest": str(paths["answers"])}
    if not answer_reused:
        apply_matches(
            profile_path,
            paths["answers"],
            args.overwrite
            or paths["answer_application"].is_file()
            or stage_has_owned_outputs(paths["state"], "answer-matching"),
        )
        update_stage(
            paths["state"],
            "answer-matching",
            "completed",
            answer_required,
            fingerprint=answer_fingerprint,
        )

    if profile.get("answers", {}).get("mode") != "unavailable":
        supplement_candidates = find_questions_requiring_supplement(profile_path)
        supplement_required_ids = {
            str(item.get("question_id")) for item in supplement_candidates
        }
        supplemental_application = (
            load_json(paths["supplement_application"])
            if paths["supplement_application"].is_file()
            else {"questions": []}
        )
        supplemented_ids = {
            str(item.get("question_id"))
            for item in supplemental_application.get("questions", [])
            if item.get("answer_note_records")
        }
        unresolved_supplements = supplement_required_ids - supplemented_ids
        if unresolved_supplements:
            supplement_plan = plan_supplement(profile_path, paths["supplement_plan"])
            planned_questions = supplement_plan.get("questions", [])
            if planned_questions and all(
                has_substantive_reviewed_solution(item)
                for item in planned_questions
            ):
                adapter_data = load_json(paths["adapter"])
                supplement_result = apply_supplement(
                    profile_path,
                    paths["supplement_plan"],
                    callout_title=str(
                        adapter_data.get("answers", {}).get(
                            "supplement_callout_title", "AI生成解析"
                        )
                    ),
                )
                if supplement_result.get("status") != "completed":
                    return {
                        "schema_version": 1,
                        "status": "review_required",
                        "next_stage": "solution-supplement-review",
                        "manifest": str(paths["supplement_plan"]),
                        "unresolved_count": len(unresolved_supplements),
                    }
            else:
                update_stage(
                    paths["state"],
                    "solution-supplement",
                    "review_required",
                    [paths["supplement_plan"]],
                    message=f"{len(unresolved_supplements)} questions require reviewed solutions",
                )
                return {
                    "schema_version": 1,
                    "status": "review_required",
                    "next_stage": "solution-supplement-review",
                    "manifest": str(paths["supplement_plan"]),
                    "unresolved_count": len(unresolved_supplements),
                }
        supplement_status = load_json(paths["state"]).get("stages", {}).get("solution-supplement", {}).get("status")
        if not supplement_required_ids and supplement_status not in {"completed", "skipped"}:
            update_stage(
                paths["state"],
                "solution-supplement",
                "skipped",
                message="All questions have complete authoritative solutions",
            )
    else:
        supplement_status = load_json(paths["state"]).get("stages", {}).get("solution-supplement", {}).get("status")
        if supplement_status not in {"completed", "skipped"}:
            update_stage(
                paths["state"],
                "solution-supplement",
                "skipped",
                message="Answers are unavailable by profile design",
            )

    graph_markdown = sorted(Path(profile["paths"]["graph_root"]).rglob("*.md"))
    formatting_inputs = [
        *graph_markdown,
        *implementation_paths("formatting", "common"),
    ]
    formatting_fingerprint = input_fingerprint(
        formatting_inputs, {"stage_contract": 2}
    )
    if not artifacts_current(
        paths["state"],
        "markdown-standardization",
        [paths["formatting"]],
        formatting_fingerprint,
    ):
        update_stage(paths["state"], "markdown-standardization", "running", fingerprint=formatting_fingerprint)
        formatting = standardize_corpus(profile_path)
        write_json_atomic(paths["formatting"], formatting, overwrite=True)
        graph_markdown = sorted(Path(profile["paths"]["graph_root"]).rglob("*.md"))
        formatting_inputs = [
            *graph_markdown,
            *implementation_paths("formatting", "common"),
        ]
        formatting_fingerprint = input_fingerprint(
            formatting_inputs, {"stage_contract": 2}
        )
        update_stage(
            paths["state"],
            "markdown-standardization",
            "completed",
            [paths["formatting"]],
            fingerprint=formatting_fingerprint,
        )

    canvas_enabled = (
        profile.get("canvas", {}).get("enabled") is True
        and output_policy["generate_canvas"]
    )
    if canvas_enabled:
        canvas_fingerprint = input_fingerprint(
            [
                profile_path,
                paths["hierarchy"],
                paths["content"],
                *implementation_paths("canvas", "common"),
            ],
            {"stage_contract": 2},
        )
        canvas_required = [paths["graph_manifest"], paths["canvas"]]
        if not (content_reused and hierarchy_reused) or not artifacts_current(
            paths["state"], "canvas", canvas_required, canvas_fingerprint
        ):
            update_stage(paths["state"], "canvas", "running", fingerprint=canvas_fingerprint)
            canvas_owned_overwrite = (
                args.overwrite
                or any(path.is_file() for path in canvas_required)
                or stage_has_owned_outputs(paths["state"], "canvas")
            )
            build_canvas(
                profile_path,
                paths["hierarchy"],
                paths["content"],
                paths["graph_manifest"],
                paths["canvas"],
                canvas_owned_overwrite,
            )
            update_stage(
                paths["state"],
                "canvas",
                "completed",
                canvas_required,
                fingerprint=canvas_fingerprint,
            )
    else:
        removed_canvas_outputs = remove_owned_stage_outputs(
            paths["state"],
            "canvas",
            [paths["graph_manifest"], paths["canvas"]],
        )
        update_stage(
            paths["state"],
            "canvas",
            "skipped",
            artifacts=[],
            message=(
                "Canvas disabled by reviewed adapter output policy"
                if not output_policy["generate_canvas"]
                else "Canvas disabled in profile"
            )
            + (
                f"; removed {len(removed_canvas_outputs)} owned outputs"
                if removed_canvas_outputs
                else ""
            ),
        )

    audit_inputs = [
        profile_path,
        paths["hierarchy_coverage"],
        paths["content"],
        paths["answers"],
        *implementation_paths("audit", "answers", "common"),
    ]
    if canvas_enabled:
        audit_inputs.append(paths["canvas"])
    audit_fingerprint = input_fingerprint(
        audit_inputs, {"stage_contract": 2}
    )
    update_stage(
        paths["state"],
        "final-audit",
        "running",
        fingerprint=audit_fingerprint,
    )
    from .summary_units import enabled as summary_enabled, render as render_summaries
    summaries = summary_enabled(profile, adapter)
    if summaries:
        render_summaries(profile, adapter)
    audit = audit_graph(
        profile_path,
        paths["hierarchy_coverage"],
        paths["content"],
        paths["answers"],
        paths["canvas"] if canvas_enabled else None,
    )
    write_json_atomic(paths["audit"], audit, overwrite=True)
    update_stage(
        paths["state"],
        "final-audit",
        "completed" if audit["status"] == "passed" else "failed",
        [paths["audit"]],
        fingerprint=audit_fingerprint,
    )
    knowledge_enabled = bool(
        (profile.get("knowledge") or {}).get("enabled")
        or (adapter.get("knowledge") or {}).get("enabled")
    )
    if audit["status"] == "passed" and knowledge_enabled and not summaries:
        from .knowledge import extract_knowledge_from_profile
        extract_knowledge_from_profile(
            profile_path,
            overwrite=bool(args.overwrite),
            use_provenance_reflow=bool((adapter.get("knowledge") or {}).get("column_reflow", True)),
        )
    handoff_paths: dict[str, str] = {}
    if audit["status"] == "passed":
        write_handoff_report(
            profile_path,
            paths["hierarchy"],
            paths["content"],
            paths["answers"],
            paths["audit"],
            paths["handoff_json"],
            paths["handoff_md"],
        )
        handoff_paths = {
            "handoff_report": str(paths["handoff_json"]),
            "handoff_markdown": str(paths["handoff_md"]),
        }
    return {
        **audit,
        **handoff_paths,
        "pipeline_state": str(paths["state"]),
        "graph_root": profile["paths"]["graph_root"],
    }


def run_pipeline(profile_path: Path, args: argparse.Namespace) -> dict[str, Any]:
    run_id: str | None = None
    state_path: Path | None = None
    try:
        resolved_profile = profile_path.resolve()
        profile = load_profile(resolved_profile)
        Path(profile["paths"]["staging_root"]).mkdir(parents=True, exist_ok=True)
        state_path = artifact_paths(profile)["state"]
        if not state_path.is_file():
            init_state(resolved_profile, state_path)
        run_id = begin_run(state_path, str(getattr(args, "command", "run")))
        result = _run_pipeline(resolved_profile, args)
        finish_run(
            state_path,
            run_id,
            "review_required" if result.get("status") == "review_required" else "passed",
            result,
        )
        return result
    except Exception as exc:
        try:
            profile = load_profile(profile_path.resolve())
            state_path = state_path or artifact_paths(profile)["state"]
            if state_path.is_file():
                state = load_json(state_path)
                running = [name for name, record in state.get("stages", {}).items() if record.get("status") == "running"]
                if running:
                    update_stage(state_path, running[-1], "failed", message=f"{type(exc).__name__}: {exc}")
                if run_id is not None:
                    current = load_json(state_path)
                    active = next(
                        (
                            item
                            for item in current.get("runs", [])
                            if item.get("run_id") == run_id and item.get("status") == "running"
                        ),
                        None,
                    )
                    if active is not None:
                        finish_run(
                            state_path,
                            run_id,
                            "failed",
                            {"status": "failed"},
                        )
        except Exception:
            pass
        raise


def add_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("profile", type=Path)
    parser.add_argument("--skip-conversion", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    parser.add_argument("--base-url")
    parser.add_argument("--mineru-language")
    parser.add_argument("--poll-interval", type=float, default=10.0)
    parser.add_argument("--max-polls", type=int, default=180)
    parser.add_argument("--request-timeout", type=float, default=120.0)
    parser.add_argument("--archetype", choices=["smartedu", "smartedu_synced", "teacher", "teacher_interleaved", "modular", "modular_topic"])


def _add_output_format_flags(parser: argparse.ArgumentParser, *, is_subparser: bool = True) -> None:
    default = argparse.SUPPRESS if is_subparser else False
    parser.add_argument(
        "--pretty",
        action="store_true",
        default=default,
        help="Format JSON output with 2-space indentation.",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        default=default,
        help="Truncate large list fields in JSON output for compact human reading.",
    )


def _summarize_payload(payload: dict[str, Any], max_items: int = 10) -> dict[str, Any]:
    summarized: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, list) and len(value) > max_items:
            summarized[f"{key}_total"] = len(value)
            summarized[key] = value[:max_items]
            summarized[f"{key}_truncated"] = len(value) - max_items
        else:
            summarized[key] = value
    return summarized


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Coordinate the standalone Question Type Graph pipeline.")
    _add_output_format_flags(parser, is_subparser=False)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    _add_output_format_flags(init)
    init.add_argument("--source", action="append", required=True)
    init.add_argument("--title", required=True)
    init.add_argument("--staging-root", type=Path, required=True)
    init.add_argument("--vault-root", type=Path, required=True)
    init.add_argument("--graph-root", type=Path, required=True)
    init.add_argument("--language", default="zh-CN")
    init.add_argument("--answers-mode", choices=["separate", "embedded", "unavailable"])
    init.add_argument("--canvas", action="store_true")
    init.add_argument("--format-preset", type=Path)
    init.add_argument("--output", type=Path, required=True)
    init.add_argument("--overwrite", action="store_true")
    inventory = sub.add_parser("inventory-format")
    _add_output_format_flags(inventory)
    inventory.add_argument("profile", type=Path)
    inventory.add_argument("--output", type=Path)
    inventory.add_argument("--overwrite", action="store_true")
    preflight = sub.add_parser("preflight")
    _add_output_format_flags(preflight)
    add_run_arguments(preflight)
    for command in ("run", "resume"):
        cmd = sub.add_parser(command)
        _add_output_format_flags(cmd)
        add_run_arguments(cmd)
    status = sub.add_parser("status")
    _add_output_format_flags(status)
    status.add_argument("profile", type=Path)
    audit = sub.add_parser("audit")
    _add_output_format_flags(audit)
    audit.add_argument("profile", type=Path)
    audit.add_argument("--output", type=Path)
    audit.add_argument("--overwrite", action="store_true")
    validate_cmd = sub.add_parser("validate-adapter")
    _add_output_format_flags(validate_cmd)
    validate_cmd.add_argument("profile", type=Path)
    validate_cmd.add_argument("--adapter", type=Path)
    validate_cmd.add_argument("--allow-unreviewed", action="store_true")
    validate_cmd.add_argument("--recheck-anchors", action="store_true")
    page_for_cmd = sub.add_parser("page-for")
    _add_output_format_flags(page_for_cmd)
    page_for_cmd.add_argument("profile", type=Path)
    page_for_cmd.add_argument("--context")
    page_for_cmd.add_argument("--corpus-line", type=int, action="append")
    page_for_cmd.add_argument("--raw-line", type=int, action="append")
    page_for_cmd.add_argument("--role")
    sim_cmd = sub.add_parser("simulate-patterns")
    _add_output_format_flags(sim_cmd)
    sim_cmd.add_argument("profile", type=Path)
    sim_cmd.add_argument("--adapter", type=Path)
    sim_cmd.add_argument("--compare", type=Path)
    sim_cmd.add_argument("--context")
    sim_cmd.add_argument("--pattern", action="append", dest="patterns")
    sim_cmd.add_argument("--inline-pattern", action="append", dest="inline_patterns")
    knowledge_cmd = sub.add_parser("knowledge")
    _add_output_format_flags(knowledge_cmd)
    knowledge_cmd.add_argument("profile", type=Path)
    knowledge_cmd.add_argument("--knowledge-root", type=Path)
    knowledge_cmd.add_argument("--no-reflow", action="store_true")
    knowledge_cmd.add_argument("--rewrite-hubs", action="store_true")
    knowledge_cmd.add_argument("--overwrite", action="store_true")
    coop_cmd = sub.add_parser("cooperative-handoff")
    _add_output_format_flags(coop_cmd)
    coop_cmd.add_argument("profile", type=Path)
    coop_cmd.add_argument("--output", type=Path)
    coop_cmd.add_argument("--no-reflow", action="store_true")
    aux_cmd = sub.add_parser("auxiliary")
    _add_output_format_flags(aux_cmd)
    aux_cmd.add_argument("profile", type=Path)
    aux_cmd.add_argument("--overwrite", action="store_true")

    from .batch import add_batch_subparser
    add_batch_subparser(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            profile = create_profile(
                args.source,
                args.title,
                args.staging_root,
                args.vault_root,
                args.graph_root,
                args.language,
                args.answers_mode,
                args.canvas,
                args.format_preset,
            )
            write_json_atomic(args.output, profile, overwrite=args.overwrite)
            result = {"schema_version": 1, "status": "completed", "profile": str(args.output.resolve())}
        elif args.command == "batch":
            from .batch import run_batch
            result = run_batch(
                source_dir=args.source_dir,
                staging_base=args.staging_base,
                vault_root=args.vault_root,
                graph_base=args.graph_base,
                archetype=args.archetype,
                mirror_source_tree=getattr(args, "mirror_source_tree", True),
                parallel=args.parallel,
                skip_conversion=args.skip_conversion,
                safe_auto_approve=args.safe_auto_approve,
                overwrite=args.overwrite,
            )
        elif args.command == "inventory-format":
            profile = load_profile(args.profile)
            output = args.output or Path(profile["format"]["inventory"])
            result = build_inventory(args.profile)
            write_json_atomic(output, result, overwrite=args.overwrite)
            paths = artifact_paths(profile)
            draft = build_adapter_draft(args.profile, result)
            write_text_atomic(
                paths["review_worksheet"],
                build_review_worksheet(args.profile, result, draft),
                overwrite=args.overwrite,
            )
        elif args.command == "preflight":
            result = build_preflight_report(
                args.profile,
                env_file=args.env_file,
                skip_conversion=args.skip_conversion,
                overwrite=args.overwrite,
            )
            profile = load_profile(args.profile)
            write_json_atomic(
                artifact_paths(profile)["preflight"], result, overwrite=True
            )
        elif args.command in {"run", "resume"}:
            result = run_pipeline(args.profile, args)
        elif args.command == "status":
            profile = load_profile(args.profile)
            result = status_state(artifact_paths(profile)["state"])
        elif args.command == "validate-adapter":
            result = validate_adapter_file(
                args.profile,
                adapter_path=args.adapter,
                allow_unreviewed=bool(args.allow_unreviewed),
                recheck_anchors=bool(args.recheck_anchors),
            )
        elif args.command == "page-for":
            result = lookup_page_for(
                args.profile,
                context=args.context,
                corpus_lines=args.corpus_line,
                raw_lines=args.raw_line,
                role=args.role,
            )
        elif args.command == "simulate-patterns":
            result = simulate_question_patterns(
                args.profile,
                adapter_path=args.adapter,
                compare_adapter_path=args.compare,
                context_filter=args.context,
                override_patterns=args.patterns,
                override_inline_patterns=args.inline_patterns,
            )
        elif args.command == "knowledge":
            from .knowledge import extract_knowledge_from_profile, rewrite_cooperative_section_hubs
            result = extract_knowledge_from_profile(
                args.profile,
                overwrite=bool(args.overwrite),
                use_provenance_reflow=not bool(args.no_reflow),
                knowledge_root=args.knowledge_root,
            )
            if args.rewrite_hubs:
                result["hub_rewrite"] = rewrite_cooperative_section_hubs(args.profile)
        elif args.command == "cooperative-handoff":
            from .knowledge import export_cooperative_handoff
            result = export_cooperative_handoff(
                args.profile,
                output=args.output,
                use_provenance_reflow=not bool(args.no_reflow),
            )
        elif args.command == "auxiliary":
            from .auxiliary import extract_auxiliary_atoms
            result = extract_auxiliary_atoms(args.profile, overwrite=bool(args.overwrite))
        else:
            profile = load_profile(args.profile)
            paths = artifact_paths(profile)
            result = audit_graph(args.profile, paths["hierarchy_coverage"], paths["content"], paths["answers"] if paths["answers"].exists() else None, paths["canvas"] if paths["canvas"].exists() else None)
            write_json_atomic(args.output or paths["audit"], result, overwrite=args.overwrite)
        output_payload = _summarize_payload(result) if getattr(args, "summary", False) else result
        indent = 2 if getattr(args, "pretty", False) else None
        print(json.dumps(output_payload, ensure_ascii=False, indent=indent))
        if result.get("status") == "review_required":
            return 2
        return 0 if result.get("status") != "failed" else 1
    except Exception as exc:
        indent = 2 if getattr(args, "pretty", False) else None
        print(json.dumps({"schema_version": 1, "status": "failed", "error_type": type(exc).__name__, "message": str(exc)}, ensure_ascii=False, indent=indent))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
