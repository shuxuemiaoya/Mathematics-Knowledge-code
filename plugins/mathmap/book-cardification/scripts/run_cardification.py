#!/usr/bin/env python3
"""Unified CLI orchestrator for Book Cardification (vision-first adaptive PDF-to-cards)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import parse_page_range, read_json, sanitize_filename, sha256_file, write_json
from emit_cards import emit_book_cards
from mineru_source import cloud_blocks, mineru_client_module, page_blocks, read_content_list
from semantic_windows import prepare_groups
from profile_adapter import apply_series_template, load_series_template, resolve_book_profile
from render_audit_overlays import render_audit_overlays
from render_pdf_pages import render_pdf
from sharded_workflow import filter_pending_jobs, plan_shard_waves, render_workflow_script
from validate_cards import validate_book_dir
from vision_driver import load_vlm_config, prepare_windows, run_api_windows


def _resolve_book_dir(output_root: Path, source_name: str) -> Path:
    folder = sanitize_filename(source_name, max_len=100)
    if folder.lower() in {"out", "output", "chunks", "cards", "tmp", "temp"}:
        raise ValueError(f"Generic output directory name `{folder}` is forbidden; use the source book name.")
    return output_root.resolve() / folder


def _save_book_meta(
    work_dir: Path,
    *,
    pdf_path: Path,
    source_name: str,
    book_title: str,
    source_label: str,
    subject_code: str,
    book_type: str,
    processing_plan: Path | None,
    pdf_digest: str | None = None,
    series_template: Path | None = None,
    system_name: str | None = None,
) -> None:
    write_json(
        work_dir / "book-meta.json",
        {
            "pdf_path": str(pdf_path.resolve()),
            "source_pdf_sha256": pdf_digest,
            "source_name": source_name,
            "book_title": book_title,
            "source_label": source_label,
            "subject_code": subject_code,
            "book_type": book_type,
            "processing_plan": str(processing_plan.resolve()) if processing_plan else None,
            "series_template": str(series_template.resolve()) if series_template else None,
            "system_name": system_name,
        },
    )


def cmd_prepare(args: argparse.Namespace) -> int:
    book_dir = _resolve_book_dir(args.output_root, args.source_name)
    work_dir = book_dir / "_cardification"
    work_dir.mkdir(parents=True, exist_ok=True)
    profile, profile_meta = resolve_book_profile(
        book_type=args.book_type,
        processing_plan_path=args.processing_plan,
        book_title=args.book_title,
        source_label=args.source_label,
    )
    series_tpl = load_series_template(
        args.series_template,
        book_type=profile.book_type,
        book_title=args.book_title,
        source_label=args.source_label,
    )
    profile, _ = apply_series_template(profile, series_tpl)
    pdf = args.pdf.resolve()
    if args.content_list and args.mode != "mineru":
        raise ValueError("--content-list requires --mode mineru")
    old_meta = work_dir / "book-meta.json"
    digest = sha256_file(pdf)
    if old_meta.exists():
        previous = read_json(old_meta)
        if previous.get("source_pdf_sha256"):
            same_pdf = previous["source_pdf_sha256"] == digest
        else:
            same_pdf = Path(previous["pdf_path"]).resolve() == pdf
        if not same_pdf:
            raise ValueError("Output directory belongs to another PDF")
    old_index = work_dir / "pages-index.json"
    if old_index.exists():
        selected = set(parse_page_range(args.pages, read_json(old_index)["total_pages"]))
        if args.mode == "mineru":
            existing = (work_dir / "windows").glob("window-*-blocks.json")
        else:
            existing = (work_dir / "semantic-jobs").glob("*-job.json")
            if not args.merge:
                selected.update(read_json(old_index)["selected_pages"])
        for path in existing:
            conflict = selected.intersection(p["page_number"] for p in read_json(path)["pages"])
            if conflict:
                raise ValueError(f"Pages {sorted(conflict)} already use the other mode. Use a separate output root.")
    blocks = None
    if args.mode == "mineru" and not args.content_list:
        total_pages = mineru_client_module().pdf_page_count(pdf)
        numbers = parse_page_range(args.pages, total_pages)
        blocks = cloud_blocks(pdf, work_dir, numbers, digest, args.env_file)
    index = render_pdf(
        args.pdf,
        work_dir,
        pages_spec=args.pages,
        crop_dpi=args.crop_dpi,
        vlm_max_dim=args.vlm_max_dim or 1600,
        vlm_max_width=800 if args.mode == "mineru" and args.vlm_max_dim is None else None,
        with_grid=not args.no_grid,
        merge=True,
        save_index=args.mode == "visual",
    )
    newly_rendered = index.get("newly_rendered_pages") or index["selected_pages"]
    if args.mode == "mineru":
        numbers = newly_rendered
        if blocks is None:
            blocks = page_blocks(read_content_list(args.content_list), numbers, 1, index["total_pages"])
        jobs = prepare_groups(work_dir, index, blocks, profile, args.book_title, args.source_label,
                              args.window_size, digest)
        write_json(work_dir / "pages-index.json", index)
    else:
        jobs = prepare_windows(
            work_dir,
            book_title=args.book_title,
            source_label=args.source_label,
            window_size=args.window_size,
            book_profile=profile.to_dict(),
            pages_filter=newly_rendered if args.merge else None,
            page_named_windows=bool(args.merge or args.page_named_windows),
        )
    _save_book_meta(
        work_dir,
        pdf_path=args.pdf,
        source_name=args.source_name,
        book_title=args.book_title,
        source_label=args.source_label,
        subject_code=args.subject_code,
        book_type=profile.book_type,
        processing_plan=args.processing_plan,
        pdf_digest=digest,
        series_template=args.series_template,
        system_name=args.system_name,
    )
    print(
        json.dumps(
            {
                "stage": "prepared",
                "book_dir": str(book_dir),
                "book_type": profile.book_type,
                "profile_resolution": profile_meta,
                "backend": index["backend"],
                "total_pdf_pages": index["total_pages"],
                "rendered_pages": index["selected_pages"],
                "window_count": len(jobs),
                "jobs_dir": str(work_dir / ("semantic-jobs" if args.mode == "mineru" else "jobs")),
                "windows_dir": str(work_dir / ("decisions" if args.mode == "mineru" else "windows")),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_run_api(args: argparse.Namespace) -> int:
    book_dir = _resolve_book_dir(args.output_root, args.source_name)
    work_dir = book_dir / "_cardification"
    work_dir.mkdir(parents=True, exist_ok=True)
    if any((work_dir / "semantic-jobs").glob("*-job.json")):
        raise ValueError("run-api uses visual windows. Choose a separate output root for this book.")
    profile, _ = resolve_book_profile(
        book_type=args.book_type,
        processing_plan_path=args.processing_plan,
        book_title=args.book_title,
        source_label=args.source_label,
    )
    _save_book_meta(
        work_dir,
        pdf_path=args.pdf,
        source_name=args.source_name,
        book_title=args.book_title,
        source_label=args.source_label,
        subject_code=args.subject_code,
        book_type=profile.book_type,
        processing_plan=args.processing_plan,
    )
    render_pdf(
        args.pdf,
        work_dir,
        pages_spec=args.pages,
        crop_dpi=args.crop_dpi,
        vlm_max_dim=args.vlm_max_dim,
        with_grid=not args.no_grid,
    )
    prepare_windows(
        work_dir,
        book_title=args.book_title,
        source_label=args.source_label,
        window_size=args.window_size,
        book_profile=profile.to_dict(),
    )
    cfg = load_vlm_config(
        provider_override=args.provider,
        model_override=args.model,
        base_url_override=args.base_url,
    )
    run_api_windows(work_dir, cfg, resume=args.resume)
    manifest = emit_book_cards(
        book_dir,
        book_title=args.book_title,
        source_label=args.source_label,
        subject_code=args.subject_code,
        link_style=args.link_style,
        book_index_mode=args.book_index_mode,
        extract_derived=args.extract_derived,
        book_type=args.book_type,
        processing_plan_path=args.processing_plan,
        render_overlays=True,
        build_canvas=False if args.no_canvas else None,
        canvas_layout_spec=json.loads(args.layout_spec.read_text(encoding="utf-8")) if args.layout_spec else None,
    )
    validation = validate_book_dir(book_dir)
    print(
        json.dumps(
            {
                "stage": "completed",
                "book_dir": str(book_dir),
                "book_type": manifest["book_profile"]["book_type"],
                "stats": manifest["stats"],
                "validation_status": validation["status"],
                "error_count": validation["error_count"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if validation["status"] == "passed" else 1


def cmd_build(args: argparse.Namespace) -> int:
    book_dir = args.book_dir.resolve()
    meta_path = book_dir / "_cardification" / "book-meta.json"
    meta = read_json(meta_path) if meta_path.exists() else {}
    book_title = args.book_title or meta.get("book_title") or book_dir.name
    source_label = args.source_label or meta.get("source_label") or book_title
    subject_code = args.subject_code or meta.get("subject_code") or "070"
    book_type = args.book_type if args.book_type != "auto" else (meta.get("book_type") or "auto")
    plan_path = args.processing_plan or (Path(meta["processing_plan"]) if meta.get("processing_plan") else None)
    tpl_path = args.series_template or (Path(meta["series_template"]) if meta.get("series_template") else None)
    sys_name = args.system_name or meta.get("system_name")

    manifest = emit_book_cards(
        book_dir,
        book_title=book_title,
        source_label=source_label,
        subject_code=subject_code,
        link_style=args.link_style,
        book_index_mode=args.book_index_mode,
        extract_derived=args.extract_derived,
        book_type=book_type,
        processing_plan_path=plan_path,
        series_template_path=tpl_path,
        system_name=sys_name,
        render_overlays=not args.skip_overlays,
        build_canvas=False if args.no_canvas else None,
        canvas_layout_spec=json.loads(args.layout_spec.read_text(encoding="utf-8")) if args.layout_spec else None,
    )
    validation = validate_book_dir(book_dir)
    print(
        json.dumps(
            {
                "stage": "built",
                "book_dir": str(book_dir),
                "book_type": manifest["book_profile"]["book_type"],
                "extract_derived": manifest["extract_derived"],
                "canvas_included": manifest.get("canvas_included", False),
                "canvas_count": len(manifest.get("canvas_files") or []),
                "adaptation_report": manifest["adaptation_report"],
                "book_index": str(book_dir / manifest["book_index_file"]),
                "stats": manifest["stats"],
                "validation_status": validation["status"],
                "error_count": validation["error_count"],
                "warning_count": validation["warning_count"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if validation["status"] == "passed" else 1


def cmd_canvas(args: argparse.Namespace) -> int:
    import time as _time
    from canvas_audit import run_audit as run_canvas_audit
    from canvas_updater import build_full_scope_canvases

    book_dir = args.book_dir.resolve()
    manifest_path = book_dir / "_cardification" / "cardification-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing cardification-manifest.json: {manifest_path}")
    manifest = read_json(manifest_path)
    if not (manifest.get("book_profile") or {}).get("allow_canvas", False):
        raise RuntimeError(
            f"Canvas generation is strictly forbidden for book_type={manifest.get('book_profile', {}).get('book_type')!r}"
        )
    sys_name = args.system_name or (manifest.get("textbook_structure") or {}).get("system_name")
    if not sys_name:
        raise ValueError("Unable to determine system_name; pass --system-name")

    result: dict = {"book_dir": str(book_dir), "system_name": sys_name}
    if not args.audit_only:
        layout_spec = json.loads(args.layout_spec.read_text(encoding="utf-8")) if args.layout_spec else None
        backup_dir = book_dir / "_cardification" / "backups" / f"source-canvas-{_time.time_ns()}"
        result["build"] = build_full_scope_canvases(
            book_dir,
            sys_name,
            output_dir=".",
            apply=True,
            backup_dir=backup_dir,
            layout_spec=layout_spec,
        )
        canvas_root = book_dir / "canvas"
        canvas_files = (
            sorted(p.relative_to(book_dir).as_posix() for p in canvas_root.rglob("*.canvas") if p.is_file())
            if canvas_root.is_dir()
            else []
        )
        manifest["canvas_included"] = bool(canvas_files)
        manifest["canvas_files"] = canvas_files
        manifest["canvas_file_hashes"] = {rel: sha256_file(book_dir / rel) for rel in canvas_files}
        write_json(manifest_path, manifest)

    audit = run_canvas_audit(book_dir, output_dir=".")
    result["audit"] = audit
    if args.preview_dir:
        from render_canvas_preview import render as render_preview

        args.preview_dir.mkdir(parents=True, exist_ok=True)
        previews = []
        for rel in manifest.get("canvas_files") or []:
            out_png = args.preview_dir / (rel.replace("/", "__") + ".png")
            previews.append(render_preview(book_dir / rel, book_dir, out_png))
        result["previews"] = previews
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if audit.get("gate_passed", False) else 1


def cmd_overlay(args: argparse.Namespace) -> int:
    files = render_audit_overlays(args.book_dir.resolve())
    print(json.dumps({"audit_pages": len(files)}, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    res = validate_book_dir(args.book_dir.resolve())
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "passed" else 1


def cmd_plan_workflow(args: argparse.Namespace) -> int:
    book_dir = args.book_dir.resolve()
    mode, pending, total = filter_pending_jobs(book_dir, force=args.force)
    waves = plan_shard_waves(pending, shard_size=args.shard_size, max_concurrency=args.max_concurrency)
    script_text = render_workflow_script(
        book_dir,
        batch_name=args.batch_name,
        shard_size=args.shard_size,
        max_concurrency=args.max_concurrency,
        agent_type=args.agent_type,
        model=args.model,
        max_retries=args.max_retries,
        force=args.force,
    )
    out_path = args.output or (book_dir / "_cardification" / "sharded-workflow.py")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(script_text, encoding="utf-8")
    print(
        json.dumps(
            {
                "stage": "workflow-planned",
                "book_dir": str(book_dir),
                "mode": mode,
                "total_windows": total,
                "pending_windows": len(pending),
                "shard_count": sum(len(w) for w in waves),
                "wave_count": len(waves),
                "max_concurrency": args.max_concurrency,
                "agent_type": args.agent_type,
                "script_path": str(out_path.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Book Cardification — Vision-first adaptive PDF-to-cards pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_source_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--pdf", required=True, type=Path)
        p.add_argument("--output-root", required=True, type=Path)
        p.add_argument("--source-name", required=True, help="Output folder name (must be source book name)")
        p.add_argument("--book-title", required=True, help="Root master Markdown title & filename")
        p.add_argument("--source-label", required=True, help="Mathmap YAML `来源` display label")
        p.add_argument("--subject-code", default="070")
        p.add_argument(
            "--book-type",
            default="auto",
            help="auto | summary-checklist | textbook | workbook-hybrid | exercise-exam | monograph",
        )
        p.add_argument(
            "--processing-plan",
            type=Path,
            default=None,
            help="Optional orchestrator processing-plan.json to inherit book-type decision",
        )
        p.add_argument(
            "--series-template",
            type=Path,
            default=None,
            help="Optional reusable .mathmap-series JSON template path",
        )
        p.add_argument(
            "--system-name",
            default=None,
            help="Optional textbook system name (e.g. 北师大-七年级上册)",
        )
        p.add_argument("--pages", default=None, help="1-based page spec, e.g. '25-42'")
        p.add_argument("--window-size", type=int, default=2)
        p.add_argument("--crop-dpi", type=int, default=240)
        p.add_argument("--vlm-max-dim", type=int, default=1600)
        p.add_argument("--no-grid", action="store_true")

    p_prep = sub.add_parser("prepare", help="Prepare MinerU grouping jobs or explicit visual windows.")
    add_source_args(p_prep)
    p_prep.set_defaults(vlm_max_dim=None)
    p_prep.add_argument("--mode", choices=["mineru", "visual"], default="mineru")
    p_prep.add_argument("--content-list", type=Path, help="Offline full-PDF MinerU flat JSON or result ZIP")
    p_prep.add_argument("--env-file", type=Path, help="Optional MinerU credential file")
    p_prep.add_argument(
        "--merge",
        action="store_true",
        help="Incremental merge mode: keep existing windows/*.json and create page-named jobs only for newly rendered --pages",
    )
    p_prep.add_argument(
        "--page-named-windows",
        action="store_true",
        help="Name windows by page range (window-pXXXX-YYYY) for collision-free parallel subagents",
    )
    p_prep.set_defaults(func=cmd_prepare)

    p_api = sub.add_parser("run-api", help="Run full pipeline via external cloud VLM API (Gemini/OpenAI/Anthropic).")
    add_source_args(p_api)
    p_api.add_argument("--provider", choices=["gemini", "openai", "anthropic"], default=None)
    p_api.add_argument("--model", default=None)
    p_api.add_argument("--base-url", default=None)
    p_api.add_argument("--link-style", choices=["embed", "link", "wikilink"], default="embed")
    p_api.add_argument("--book-index-mode", choices=["flat", "details"], default="flat")
    grp_api = p_api.add_mutually_exclusive_group()
    grp_api.add_argument("--extract-derived", dest="extract_derived", action="store_true", default=None)
    grp_api.add_argument("--no-extract-derived", dest="extract_derived", action="store_false")
    p_api.add_argument("--resume", action="store_true")
    p_api.add_argument("--no-canvas", action="store_true")
    p_api.add_argument("--layout-spec", type=Path, default=None)
    p_api.set_defaults(func=cmd_run_api)

    p_build = sub.add_parser("build", help="Stitch windows, adapt categories, crop figures, emit cards & root MD.")
    p_build.add_argument("--book-dir", required=True, type=Path)
    p_build.add_argument("--book-title", default=None)
    p_build.add_argument("--source-label", default=None)
    p_build.add_argument("--subject-code", default=None)
    p_build.add_argument("--book-type", default="auto")
    p_build.add_argument("--processing-plan", type=Path, default=None)
    p_build.add_argument("--series-template", type=Path, default=None)
    p_build.add_argument("--system-name", default=None)
    p_build.add_argument("--link-style", choices=["embed", "link", "wikilink"], default="embed")
    p_build.add_argument("--book-index-mode", choices=["flat", "details"], default="flat")
    grp_b = p_build.add_mutually_exclusive_group()
    grp_b.add_argument("--extract-derived", dest="extract_derived", action="store_true", default=None)
    grp_b.add_argument("--no-extract-derived", dest="extract_derived", action="store_false")
    p_build.add_argument("--skip-overlays", action="store_true")
    p_build.add_argument("--no-canvas", action="store_true")
    p_build.add_argument("--layout-spec", type=Path, default=None)
    p_build.set_defaults(func=cmd_build)

    p_cv = sub.add_parser("canvas", help="Build, audit, or preview single-source L1-L4 Canvas (textbook only).")
    p_cv.add_argument("--book-dir", required=True, type=Path)
    p_cv.add_argument("--system-name", default=None)
    p_cv.add_argument("--layout-spec", type=Path, default=None)
    p_cv.add_argument("--audit-only", action="store_true")
    p_cv.add_argument("--preview-dir", type=Path, default=None)
    p_cv.set_defaults(func=cmd_canvas)

    p_ov = sub.add_parser("overlay", help="Render color-coded visual audit overlay images.")
    p_ov.add_argument("--book-dir", required=True, type=Path)
    p_ov.set_defaults(func=cmd_overlay)

    p_val = sub.add_parser("validate", help="Run deterministic cardification quality gate.")
    p_val.add_argument("--book-dir", required=True, type=Path)
    p_val.set_defaults(func=cmd_validate)

    p_wf = sub.add_parser(
        "plan-workflow",
        help="Generate a bounded-concurrency sharded run_workflow script with resume & 429 retry.",
    )
    p_wf.add_argument("--book-dir", required=True, type=Path)
    p_wf.add_argument("--output", type=Path, default=None)
    p_wf.add_argument("--batch-name", default="CardifyBatch")
    p_wf.add_argument("--shard-size", type=int, default=5)
    p_wf.add_argument("--max-concurrency", type=int, default=5)
    p_wf.add_argument("--agent-type", default="self")
    p_wf.add_argument("--model", default=None)
    p_wf.add_argument("--max-retries", type=int, default=3)
    p_wf.add_argument("--force", action="store_true")
    p_wf.set_defaults(func=cmd_plan_workflow)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
