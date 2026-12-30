#!/usr/bin/env python3
"""Independent 3-stage quality gate evaluator benchmarking against Chapter 1 & Chapter 2 gold standards."""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from runtime_guard import MATHMAP_PLUGINS
from subject_profiles import content_directory, linker_state_dir_name, master_canvas_rel, canvas_root_rel, published_canvas

ORCH_SCRIPTS = Path(__file__).resolve().parent
CARDIFICATION_SCRIPTS = MATHMAP_PLUGINS / "book-cardification/scripts"
CHUNKS_SCRIPTS = MATHMAP_PLUGINS.parent / "弃用/book-llmwiki-chunks-agent/scripts"
LINKER_SCRIPTS = MATHMAP_PLUGINS / "mathmap-linker-agent/scripts"
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
BEAUTIFIER_SCRIPTS = MATHMAP_PLUGINS / "mathmap-beautifier-agent/scripts"

FORBIDDEN_CANVAS_EXTENSION_TOKENS = (
    "阅读与思考",
    "探究与发现",
    "小结",
    "文献阅读",
    "信息技术应用",
    "数学建模",
)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _target_receipt(vault: Path, run_dir: Path | None):
    if run_dir is None:
        return {}, None
    from runtime_guard import digest, require_state
    try:
        state = _load_json(run_dir / "state.json")
        if not state.get("runtime_lock"):
            raise ValueError("This legacy run has no target/version lock")
        require_state(state, vault=vault)
        return {"target_identity": state["runtime_lock"]["target"],
                "run_lock_sha256": digest(state["runtime_lock"])}, None
    except (OSError, ValueError, RuntimeError) as exc:
        return {}, {"code": "run_identity_guard_failed", "detail": str(exc)[:1800]}


def _accepts_kwarg(fn: Any, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == name:
            return True
    return False


def _audit_source_canvas_handoff(
    vault: Path, source: dict[str, Any], *, output_dir: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Check current source Canvas ownership and published hashes without writing."""
    declared = source.get("source_canvas_files") or []
    summary = {"required": bool(declared), "checked": 0}
    if not declared:
        return [], summary
    sid = source.get("source_id")
    issues: list[dict[str, Any]] = []
    if not isinstance(declared, list) or any(not isinstance(p, str) for p in declared):
        return [{"code": "invalid_source_canvas_declaration", "source_id": sid}], summary
    if len(set(declared)) != len(declared) or any(
        len(Path(p).parts) < 3 or Path(p).parts[0] != "canvas"
        or Path(p).parts[1] not in {"一层", "二层", "三层", "四层"}
        or ".." in Path(p).parts or not p.endswith(".canvas") for p in declared
    ):
        return [{"code": "invalid_source_canvas_declaration", "source_id": sid}], summary
    state_name = linker_state_dir_name(vault, output_dir)
    if not (vault / output_dir / state_name).is_dir() and (vault / output_dir / ".mathmap-linker").is_dir():
        state_name = ".mathmap-linker"
    registry_path = vault / output_dir / state_name / "source-canvas-registry.json"
    try:
        registry = _load_json(registry_path)
        files = registry["files"]
        maps = registry["sources"][sid]["maps"]
        if not isinstance(files, dict) or not isinstance(maps, list) or any(not isinstance(p, str) for p in maps):
            raise ValueError("Canvas registry requires files map and per-source maps list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [{"code": "missing_or_invalid_source_canvas_registry", "source_id": sid, "detail": str(exc)}], summary
    root = canvas_root_rel(vault, output_dir)
    expected = sorted(published_canvas(output_dir, root, p) for p in declared)
    if sorted(maps) != expected:
        issues.append({"code": "source_canvas_registry_scope_mismatch", "source_id": sid})
    for rel in expected:
        path = vault / rel
        if not path.is_file():
            issues.append({"code": "missing_migrated_source_canvas", "path": rel})
        elif hashlib.sha256(path.read_bytes()).hexdigest() != files.get(rel):
            issues.append({"code": "source_canvas_hash_mismatch", "path": rel})
        else:
            summary["checked"] += 1
    return issues, summary


def _audit_ledgers_and_provenance(
    vault: Path,
    *,
    system_name: str,
    output_dir: str = "Mathmap",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate Mathmap ledgers, import registry, and source provenance records."""
    mm = vault / output_dir
    ml_dir = mm / linker_state_dir_name(vault, output_dir)
    issues: list[dict[str, Any]] = []
    summary: dict[str, Any] = {
        "knowledge_ledger_checked": False,
        "exercise_ledger_checked": False,
        "import_registry_checked": False,
        "sources_checked": [],
        "active_knowledge_units_checked": 0,
        "source_canvas_handoffs": {},
        "canvas_handoff_required": False,
    }
    if not ml_dir.is_dir():
        return issues, summary

    if str(LINKER_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(LINKER_SCRIPTS))

    kp_assignments: dict[str, Any] = {}
    kp_ledger_path = ml_dir / "knowledge-number-ledger.json"
    if kp_ledger_path.is_file():
        summary["knowledge_ledger_checked"] = True
        try:
            from knowledge_number_ledger import validate_ledger

            kp_ledger = _load_json(kp_ledger_path)
            validate_ledger(kp_ledger)
            kp_assignments = kp_ledger.get("assignments", {})
        except Exception as exc:
            issues.append({"code": "invalid_knowledge_ledger", "detail": str(exc)})

    ex_ledger_path = ml_dir / "exercise-number-ledger.json"
    if ex_ledger_path.is_file():
        summary["exercise_ledger_checked"] = True
        try:
            from atom_contract import validate_exercise_ledger

            validate_exercise_ledger(_load_json(ex_ledger_path))
        except Exception as exc:
            issues.append({"code": "invalid_exercise_ledger", "detail": str(exc)})

    reg_path = ml_dir / "import-registry.json"
    if reg_path.is_file():
        summary["import_registry_checked"] = True
        try:
            reg_data = _load_json(reg_path)
            if not isinstance(reg_data, dict) or not isinstance(reg_data.get("files"), dict):
                raise ValueError("import-registry.json must be a JSON object with a 'files' map")
        except Exception as exc:
            issues.append({"code": "invalid_import_registry", "detail": str(exc)})

    sources_dir = ml_dir / "sources"
    if sources_dir.is_dir():
        for sf in sorted(sources_dir.glob("*.json")):
            try:
                sdata = _load_json(sf)
            except Exception as exc:
                issues.append({"code": "invalid_source_record", "path": str(sf), "detail": str(exc)})
                continue
            if sdata.get("system_name") != system_name:
                continue
            sid = str(sdata.get("source_id") or sf.stem)
            summary["sources_checked"].append(sid)
            canvas_issues, canvas_summary = _audit_source_canvas_handoff(vault, sdata, output_dir=output_dir)
            issues.extend(canvas_issues)
            summary["source_canvas_handoffs"][sid] = canvas_summary
            summary["canvas_handoff_required"] |= canvas_summary["required"]
            if sdata.get("source_format") == "book-chunks-v2":
                if sdata.get("body_immutability_policy") != "preserve-chunks-verbatim/v1":
                    issues.append(
                        {
                            "code": "source_missing_verbatim_policy",
                            "source_id": sid,
                            "value": sdata.get("body_immutability_policy"),
                        }
                    )
            missing_co: list[str] = []
            missing_ar: list[str] = []
            for u in sdata.get("units", {}).values():
                if not isinstance(u, dict) or u.get("kind") != "knowledge":
                    continue
                gid = str(u.get("global_id") or u.get("id") or "")
                if not gid:
                    continue
                # Skip explicitly retired knowledge units (kept only in append-only ledger history)
                if kp_assignments.get(gid, {}).get("status") == "retired":
                    continue
                summary["active_knowledge_units_checked"] += 1
                if not (ml_dir / f"concept-ownership/{gid}.json").is_file():
                    missing_co.append(gid)
                if not (ml_dir / f"article-reviews/{gid}.json").is_file():
                    missing_ar.append(gid)
            if missing_co:
                issues.append(
                    {
                        "code": "missing_concept_ownership",
                        "source_id": sid,
                        "count": len(missing_co),
                        "kids": missing_co[:15],
                    }
                )
            if missing_ar:
                issues.append(
                    {
                        "code": "missing_article_review",
                        "source_id": sid,
                        "count": len(missing_ar),
                        "kids": missing_ar[:15],
                    }
                )

    return issues, summary


def _extract_manifest_active_lessons(
    manifest: dict[str, Any] | None,
    output_dir: str = "Mathmap",
) -> set[str] | None:
    if not isinstance(manifest, dict):
        return None
    raw_entries = manifest.get("active_lessons")
    if not isinstance(raw_entries, list):
        return None
    active: set[str] = set()
    prefix = f"{output_dir}/"
    for entry in raw_entries:
        val = entry.get("path") if isinstance(entry, dict) else (entry if isinstance(entry, str) else None)
        if isinstance(val, str) and val.strip():
            rel = val[len(prefix) :] if val.startswith(prefix) else val
            active.add(rel)
    return active


def validate_layout_spec(layout_spec: dict[str, Any]) -> dict[str, Any]:
    """Validate LLM canvas-layout-spec.json structure and forbidden-extension-canvas red lines."""
    errors: list[dict[str, Any]] = []
    if not isinstance(layout_spec, dict):
        return {
            "valid": False,
            "errors": [{"code": "invalid_layout_spec_root", "detail": "layout_spec must be a JSON object"}],
            "counts": {"chapters": 0, "sections": 0, "lessons": 0},
        }

    chapter_specs = layout_spec.get("chapter_specs", {})
    section_specs = layout_spec.get("section_specs", {})
    lesson_specs = layout_spec.get("lesson_specs", {})

    for key, val in (("chapter_specs", chapter_specs), ("section_specs", section_specs), ("lesson_specs", lesson_specs)):
        if val is not None and not isinstance(val, dict):
            errors.append({"code": "invalid_layout_spec_section", "field": key, "detail": f"{key} must be an object"})

    if isinstance(chapter_specs, dict):
        for ch_name, spec in chapter_specs.items():
            if not isinstance(spec, dict):
                errors.append({"code": "invalid_chapter_spec", "chapter": ch_name})
                continue
            for list_field in ("themes", "edges"):
                if list_field in spec and not isinstance(spec[list_field], list):
                    errors.append({"code": "invalid_chapter_spec_field", "chapter": ch_name, "field": list_field})
            sections = spec.get("sections", {})
            if not isinstance(sections, (dict, list)):
                errors.append({"code": "invalid_chapter_spec_field", "chapter": ch_name, "field": "sections"})
            elif isinstance(sections, dict):
                # The current chapter builder consumes per-section core_kps
                # and aliases keyed by section title; legacy list specs remain valid.
                for sec_name, sec_spec in sections.items():
                    if not isinstance(sec_name, str) or not isinstance(sec_spec, dict):
                        errors.append({"code": "invalid_chapter_section_spec", "chapter": ch_name})
                        continue
                    for field, expected_type in (("core_kps", list), ("aliases", dict)):
                        if field in sec_spec and not isinstance(sec_spec[field], expected_type):
                            errors.append({"code": "invalid_chapter_section_spec_field", "chapter": ch_name,
                                           "section": sec_name, "field": field})

    if isinstance(section_specs, dict):
        for sec_name, spec in section_specs.items():
            if any(tok in str(sec_name) for tok in FORBIDDEN_CANVAS_EXTENSION_TOKENS):
                errors.append(
                    {
                        "code": "forbidden_extension_section_canvas",
                        "section": sec_name,
                        "detail": "Extension/summary units must link directly as .md on L2 and never build L3 Canvas",
                    }
                )
            if not isinstance(spec, dict):
                errors.append({"code": "invalid_section_spec", "section": sec_name})
                continue
            for list_field in ("columns", "edges", "included_kps", "intro_targets"):
                if list_field in spec and not isinstance(spec[list_field], list):
                    errors.append({"code": "invalid_section_spec_field", "section": sec_name, "field": list_field})

    if isinstance(lesson_specs, dict):
        for les_name, spec in lesson_specs.items():
            if any(tok in str(les_name) for tok in FORBIDDEN_CANVAS_EXTENSION_TOKENS):
                errors.append(
                    {
                        "code": "forbidden_extension_lesson_canvas",
                        "lesson": les_name,
                        "detail": "Extension/summary units must never build L4 Canvas",
                    }
                )
            if not isinstance(spec, dict):
                errors.append({"code": "invalid_lesson_spec", "lesson": les_name})
                continue
            for list_field in ("columns", "edges"):
                if list_field in spec and not isinstance(spec[list_field], list):
                    errors.append({"code": "invalid_lesson_spec_field", "lesson": les_name, "field": list_field})

    return {
        "valid": not errors,
        "errors": errors,
        "counts": {
            "chapters": len(chapter_specs) if isinstance(chapter_specs, dict) else 0,
            "sections": len(section_specs) if isinstance(section_specs, dict) else 0,
            "lessons": len(lesson_specs) if isinstance(lesson_specs, dict) else 0,
        },
    }


def _audit_advisory_disposition(
    c_audit: dict[str, Any],
    disposition: dict[str, Any] | None,
) -> dict[str, Any]:
    """Cross-check footnote & content advisories against an LLM-reviewed disposition manifest."""
    advisory_items: list[dict[str, str]] = []
    for item in c_audit.get("footnote_advisories", []) or []:
        if isinstance(item, dict) and item.get("file"):
            advisory_items.append({"kind": "footnote", "file": str(item["file"]), "code": str(item.get("code") or item.get("cue") or "footnote_cue")})
    for key in ("advisories", "knowledge_advisories"):
        for item in c_audit.get(key, []) or []:
            if isinstance(item, dict) and item.get("file"):
                codes = item.get("advisories") or [item.get("code") or "content_advisory"]
                for code in codes:
                    record = {"kind": "content", "file": str(item["file"]), "code": str(code)}
                    if record not in advisory_items:
                        advisory_items.append(record)

    reviewed_map: dict[str, dict[str, Any]] = {}
    if isinstance(disposition, dict):
        raw_items = disposition.get("items", {})
        if isinstance(raw_items, dict):
            for k, v in raw_items.items():
                if isinstance(v, dict):
                    reviewed_map[str(k)] = v
        elif isinstance(raw_items, list):
            for v in raw_items:
                if isinstance(v, dict) and v.get("file"):
                    reviewed_map[str(v["file"])] = v

    valid_statuses = {"accepted_as_is", "extracted", "deferred"}
    unreviewed: list[dict[str, str]] = []
    invalid_reviews: list[dict[str, str]] = []
    for adv in advisory_items:
        rec = reviewed_map.get(adv["file"])
        if rec is None:
            unreviewed.append(adv)
            continue
        if rec.get("status") not in valid_statuses or not str(rec.get("reason") or "").strip():
            invalid_reviews.append({"file": adv["file"], "detail": "Disposition requires valid status and non-empty reason"})

    return {
        "total_advisories": len(advisory_items),
        "reviewed_count": len(advisory_items) - len(unreviewed) - len(invalid_reviews),
        "unreviewed_count": len(unreviewed),
        "invalid_review_count": len(invalid_reviews),
        "unreviewed": unreviewed[:25],
        "invalid_reviews": invalid_reviews[:25],
    }


def _collect_git_status_paths(vault: Path) -> tuple[list[str], list[str], list[str], str | None]:
    """Return (deleted_paths, modified_or_added_paths, canvas_touched_paths, error_msg)."""
    git_deletions: list[str] = []
    touched: list[str] = []
    if not (vault / ".git").exists():
        return git_deletions, touched, [], None
    proc = subprocess.run(
        ["git", "-C", str(vault), "status", "--porcelain=v1", "-z"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode:
        return [], [], [], proc.stderr.strip()
    records, i = proc.stdout.split("\0"), 0
    while i < len(records):
        record = records[i]
        if len(record) >= 4:
            status, path = record[:2], record[3:]
            if "D" in status:
                git_deletions.append(path)
            else:
                touched.append(path)
            if "R" in status or "C" in status:
                if "R" in status and i + 1 < len(records):
                    git_deletions.append(records[i + 1])
                i += 1
        i += 1
    canvas_touched = sorted({p for p in (*git_deletions, *touched) if p.endswith(".canvas")})
    return git_deletions, touched, canvas_touched, None


def evaluate_gate1_chunks(chunk_out: Path) -> dict[str, Any]:
    """Gate 1: Verify book-cardification package (default) or legacy chunks/QTG output."""
    chunk_out = chunk_out.expanduser().resolve()
    blocking: list[dict[str, Any]] = []
    score = 100

    card_manifest = chunk_out / "_cardification" / "cardification-manifest.json"
    if card_manifest.is_file():
        if str(CARDIFICATION_SCRIPTS) not in sys.path:
            sys.path.insert(0, str(CARDIFICATION_SCRIPTS))
        from validate_cards import validate_book_dir

        audit = validate_book_dir(chunk_out, write_report=False)
        if audit.get("status") != "passed":
            blocking.append({"code": "cardification_validation_failed", "errors": audit.get("errors", [])[:15]})
            score = max(0, score - 20 * len(audit.get("errors", [])))
        manifest_data = _load_json(card_manifest)
        allow_canvas = bool((manifest_data.get("book_profile") or {}).get("allow_canvas", False))
        if not allow_canvas:
            disk_canvases = sorted(str(p) for p in chunk_out.rglob("*.canvas") if p.is_file())
            if disk_canvases:
                blocking.append({"code": "zero_canvas_violation", "count": len(disk_canvases), "paths": disk_canvases[:15]})
        report_md = chunk_out / "_cardification" / "cardification-report.md"
        if not report_md.is_file():
            blocking.append({"code": "missing_cardification_report", "detail": str(report_md)})
        if str(LINKER_SCRIPTS) not in sys.path:
            sys.path.insert(0, str(LINKER_SCRIPTS))
        from cardification_review import knowledge_role, package_sha256
        role = package_hash = None
        if not blocking:
            try:
                role = knowledge_role(manifest_data)
                package_hash = package_sha256(chunk_out)
            except (OSError, ValueError) as exc:
                blocking.append({"code": "invalid_cardification_package", "detail": str(exc)})
        return {
            "book_dir": str(chunk_out),
            "knowledge_role": role,
            "package_sha256": package_hash,
            "gate": "gate1_chunks",
            "source_kind": "book-cardification-v2",
            "passed": not blocking and score >= 95,
            "score": 0 if blocking else score,
            "blocking_issues": blocking,
            "audit": audit,
            "summary": manifest_data.get("stats", {}),
            "book_profile": manifest_data.get("book_profile", {}),
            "recommended_rework_agent": "book-cardification-agent" if blocking else None,
        }

    if (chunk_out / "handoff-report.json").is_file() and not (chunk_out / "chunking-report.json").is_file():
        hr = _load_json(chunk_out / "handoff-report.json")
        if hr.get("schema_version") != "qtg-handoff-report/v1":
            blocking.append({"code": "invalid_qtg_schema_version", "value": hr.get("schema_version")})
        if hr.get("canvas_included"):
            blocking.append({"code": "canvas_forbidden", "detail": "QTG handoff contains Canvas"})
        # Independently scan disk (staging dir and graph_root) for rogue .canvas files
        scan_roots: list[Path] = [chunk_out]
        graph_root_str = hr.get("graph_root") or hr.get("paths", {}).get("graph_root")
        if isinstance(graph_root_str, str) and graph_root_str.strip():
            gr = Path(graph_root_str).expanduser().resolve()
            if gr.is_dir() and gr not in scan_roots:
                scan_roots.append(gr)
        disk_canvases = sorted(
            {
                str(p)
                for root in scan_roots
                for p in root.rglob("*.canvas")
                if p.is_file()
            }
        )
        if disk_canvases:
            blocking.append(
                {
                    "code": "zero_canvas_violation",
                    "count": len(disk_canvases),
                    "paths": disk_canvases[:15],
                }
            )
        has_disk_notes = isinstance(graph_root_str, str) and bool(graph_root_str.strip()) and Path(graph_root_str).expanduser().is_dir() and any(
            Path(graph_root_str).expanduser().rglob("Q*.md")
        )
        inv_present = isinstance(graph_root_str, str) and bool(graph_root_str.strip()) and (Path(graph_root_str).expanduser() / "题型清单.md").is_file()
        if has_disk_notes and not inv_present:
            blocking.append({"code": "missing_question_type_inventory", "detail": "QTG graph_root is missing root 题型清单.md"})
        if hr.get("quality_audit", {}).get("status") != "passed":
            blocking.append({"code": "qtg_audit_failed", "detail": hr.get("quality_audit")})
        return {
            "gate": "gate1_chunks",
            "source_kind": "exercise-tree",
            "requires_mapping_review": True,
            "next_step": "match-and-review-type-knowledge-mapping" if not blocking else None,
            "passed": not blocking,
            "score": 100 if not blocking else 0,
            "blocking_issues": blocking,
            "summary": hr.get("summary", {}),
            "recommended_rework_agent": "question-type-graph-agent" if blocking else None,
        }

    # Textbook chunks validation via book-llmwiki-chunks-agent's validator
    if str(CHUNKS_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(CHUNKS_SCRIPTS))
    from validate_chunks import validate_chunk_corpus

    audit = validate_chunk_corpus(chunk_out, refresh_report=False)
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
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Gate 2: Verify atom ingestion, declared Canvas migration/fusion, and idempotency."""
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    receipt, identity_error = _target_receipt(vault, run_dir)
    if identity_error:
        return {"gate": "gate2_linker", "passed": False, "score": 0,
                "blocking_issues": [identity_error]}
    res = _load_json(linker_result_path)
    blocking: list[dict[str, Any]] = []

    mm = vault / output_dir
    source_rec = mm / linker_state_dir_name(vault, output_dir) / "sources" / f"{source_id}.json"
    sdata: dict[str, Any] | None = _load_json(source_rec) if source_rec.is_file() else None

    source_format = str(
        res.get("source_format")
        or (sdata.get("source_format") if isinstance(sdata, dict) else "")
        or ("exercise-tree" if "qtg_handoff" in res else "book-chunks-v2")
    )
    is_exercise_tree = source_format == "exercise-tree"
    is_cardification = source_format == "book-cardification-v2"

    if res.get("errors"):
        blocking.append({"code": "linker_errors", "errors": res["errors"]})
    if res.get("conflicts"):
        blocking.append({"code": "linker_conflicts", "conflicts": res["conflicts"]})
    if res.get("upstream_defect_report"):
        blocking.append({"code": "upstream_defects_reported", "report": res["upstream_defect_report"]})

    # Verify zero Canvas generated in linker changes regardless of source format
    canvas_in_changes = [
        c.get("destination")
        for c in res.get("changes", [])
        if isinstance(c, dict) and str(c.get("destination", "")).endswith(".canvas")
    ]
    if canvas_in_changes:
        blocking.append({"code": "linker_generated_canvas", "paths": canvas_in_changes[:15]})

    if is_exercise_tree:
        if run_dir is not None and (Path(run_dir) / "state.json").is_file():
            st_data = _load_json(Path(run_dir) / "state.json")
            g1_sum = st_data.get("stages", {}).get("stage2_gate1_chunks", {}).get("summary") or {}
            requires_map = (
                st_data.get("route") in {"exercise-question-type", "exercise-tree", "chapter-exercise"}
                or g1_sum.get("requires_mapping_review") is True
            )
            if requires_map:
                mrev = st_data.get("pre_import_mapping_review") or {}
                if mrev.get("status") != "approved" or mrev.get("approved_by_user") is not True:
                    blocking.append({"code": "missing_user_mapping_approval", "detail": "Exercise-tree import requires user-approved 题型清单 vs 知识点清单 mapping before Linker"})
        elif isinstance(res.get("pre_import_mapping_review"), dict):
            mrev = res["pre_import_mapping_review"]
            if mrev.get("user_approved") is not True or mrev.get("reviewer_confirmed") is not True:
                blocking.append({"code": "missing_user_mapping_approval", "detail": "pre_import_mapping_review in linker result is not approved by user"})
        if res.get("canvas_generated") is True:
            blocking.append({"code": "linker_generated_canvas", "detail": "Exercise tree import must not generate Canvas"})
        if isinstance(res.get("qtg_handoff"), dict) and res["qtg_handoff"].get("canvas_included"):
            blocking.append({"code": "canvas_forbidden", "detail": "QTG handoff contains Canvas"})
        if not source_rec.is_file():
            blocking.append({"code": "missing_source_record", "path": str(source_rec)})
        else:
            ex_ledger_path = mm / ".mathmap-linker/exercise-number-ledger.json"
            if ex_ledger_path.is_file():
                if str(LINKER_SCRIPTS) not in sys.path:
                    sys.path.insert(0, str(LINKER_SCRIPTS))
                try:
                    from atom_contract import validate_exercise_ledger

                    validate_exercise_ledger(_load_json(ex_ledger_path))
                except Exception as exc:
                    blocking.append({"code": "invalid_exercise_ledger", "detail": str(exc)})
        rework_agent = (
            "question-type-graph-agent"
            if any(b["code"] in {"upstream_defects_reported", "canvas_forbidden"} for b in blocking)
            else ("mathmap-linker-agent" if blocking else None)
        )
        return {
            **receipt,
            "gate": "gate2_linker",
            "source_id": source_id,
            "source_format": "exercise-tree",
            "passed": not blocking,
            "score": 100 if not blocking else 0,
            "idempotent": None,
            "blocking_issues": blocking,
            "recommended_rework_agent": rework_agent,
        }

    if is_cardification:
        if res.get("applied") is not True or res.get("source_id") != source_id:
            blocking.append({"code": "missing_applied_cardification_result"})
        if chunk_out is None:
            blocking.append({"code": "missing_cardification_replay_package"})
        if res.get("body_immutability_policy") != "preserve-chunks-verbatim/v1":
            blocking.append({"code": "missing_verbatim_policy", "value": res.get("body_immutability_policy")})
        if res.get("canvas_generated") is True:
            blocking.append({"code": "linker_generated_canvas", "detail": "book-cardification-v2 atom import must not generate Canvas"})
        if not source_rec.is_file():
            blocking.append({"code": "missing_source_record", "path": str(source_rec)})
        idempotent = None
        if chunk_out is not None:
            if str(LINKER_SCRIPTS) not in sys.path:
                sys.path.insert(0, str(LINKER_SCRIPTS))
            from import_cardification import CardificationImport

            rep = CardificationImport(vault, chunk_out, output=output_dir, source_id=source_id).report()
            idempotent = rep["summary"]["create"] == 0 and rep["summary"]["update"] == 0 and not rep["errors"]
            if not idempotent:
                blocking.append({"code": "linker_not_idempotent", "summary": rep["summary"], "errors": rep["errors"]})
        source_canvas_issues, source_canvas_audit = _audit_source_canvas_handoff(
            vault, sdata or {}, output_dir=output_dir
        )
        blocking.extend(source_canvas_issues)
        card_manifest_path = chunk_out / "_cardification/cardification-manifest.json" if chunk_out is not None else None
        if card_manifest_path and card_manifest_path.is_file():
            cm = _load_json(card_manifest_path)
            declared = sorted(cm.get("canvas_files") or []) if cm.get("canvas_included") else []
            source_canvas_audit["required"] |= bool(declared)
            if declared != sorted((sdata or {}).get("source_canvas_files") or []):
                blocking.append({"code": "source_canvas_declaration_mismatch"})
            if declared:
                try:
                    from migrate_source_canvases import migrate_source_canvases

                    replay = migrate_source_canvases(
                        vault, chunk_out, source_id=source_id,
                        system_name=(cm.get("textbook_structure") or {}).get("system_name"),
                        output_dir=output_dir, apply=False,
                    )
                    source_canvas_audit["replay_status"] = replay.get("status")
                    if replay.get("status") != "no_changes" or replay.get("changes") or replay.get("conflicts") or replay.get("unresolved_links"):
                        blocking.append({"code": "source_canvas_migration_not_idempotent", "report": replay})
                except Exception as exc:
                    blocking.append({"code": "source_canvas_migration_audit_failed", "detail": str(exc)})
        master_canvas_audit_c: dict[str, Any] | None = None
        if source_canvas_audit["required"] and not (mm / master_canvas_rel(vault, output_dir)).is_file():
            blocking.append({"code": "missing_master_canvas"})
        if source_canvas_audit["required"] and (mm / master_canvas_rel(vault, output_dir)).is_file():
            if str(LINKER_SCRIPTS) not in sys.path:
                sys.path.insert(0, str(LINKER_SCRIPTS))
            from fuse_master_canvas import audit_master_canvas

            master_canvas_audit_c = audit_master_canvas(vault, output_dir=output_dir)
            if not master_canvas_audit_c.get("gate_passed", False):
                blocking.append(
                    {
                        "code": "master_canvas_audit_failed",
                        "issues": master_canvas_audit_c.get("issues", [])[:10],
                    }
                )
        rework_agent = (
            "book-cardification-agent"
            if any(b["code"] == "upstream_defects_reported" for b in blocking)
            else ("mathmap-linker-agent" if blocking else None)
        )
        return {
            **receipt,
            "gate": "gate2_linker",
            "source_id": source_id,
            "source_format": "book-cardification-v2",
            "passed": not blocking,
            "score": 100 if not blocking else 0,
            "idempotent": idempotent,
            "source_canvas_audit": source_canvas_audit,
            "master_canvas_audit": master_canvas_audit_c,
            "blocking_issues": blocking,
            "recommended_rework_agent": rework_agent,
        }

    # Textbook (book-chunks-v2) strict-verbatim checks
    if res.get("body_immutability_policy") != "preserve-chunks-verbatim/v1":
        blocking.append({"code": "missing_verbatim_policy", "value": res.get("body_immutability_policy")})
    if res.get("canvas_generated") is not False:
        blocking.append(
            {
                "code": "linker_generated_canvas",
                "detail": "Single-source Canvas belongs to book-llmwiki-chunks-agent; Linker only migrates single-source Canvases and fuses miaomathmap.canvas",
            }
        )

    if not source_rec.is_file():
        blocking.append({"code": "missing_source_record", "path": str(source_rec)})
    elif isinstance(sdata, dict):
        kp_ledger_path = mm / ".mathmap-linker/knowledge-number-ledger.json"
        kp_assignments: dict[str, Any] = (
            _load_json(kp_ledger_path).get("assignments", {}) if kp_ledger_path.is_file() else {}
        )
        # Verify every active knowledge unit has both concept-ownership and article-reviews persisted
        for uid, u in sdata.get("units", {}).items():
            if u.get("kind") == "knowledge":
                gid = u.get("global_id") or u.get("id")
                if kp_assignments.get(gid, {}).get("status") == "retired":
                    continue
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

    # Atom ingestion stays zero-Canvas. Declared Book Canvases require a separate completed migration.
    source_canvas_issues, source_canvas_audit = _audit_source_canvas_handoff(
        vault, sdata or {}, output_dir=output_dir
    )
    blocking.extend(source_canvas_issues)
    if chunk_out is not None:
        chunk_report = _load_json(chunk_out / "chunking-report.json")
        declared = sorted(chunk_report.get("canvas_files") or [])
        source_canvas_audit["required"] |= bool(declared)
        recorded = sorted((sdata or {}).get("source_canvas_files") or [])
        published = []
        if declared:
            try:
                from migrate_source_canvases import migrate_source_canvases

                replay = migrate_source_canvases(
                    vault, chunk_out, source_id=source_id,
                    system_name=chunk_report["book"]["system_name"], output_dir=output_dir, apply=False,
                )
                source_canvas_audit["replay_status"] = replay.get("status")
                if replay.get("status") == "no_changes":
                    published = replay.get("published_canvases", [])
                if replay.get("status") != "no_changes" or replay.get("changes") or replay.get("conflicts") or replay.get("unresolved_links"):
                    blocking.append({"code": "source_canvas_migration_not_idempotent", "report": replay})
            except Exception as exc:
                blocking.append({"code": "source_canvas_migration_audit_failed", "detail": str(exc)})

        if declared != recorded:
            # A legacy package can retain the pre-rename filenames. Only a verified,
            # unchanged replay matching every registered destination can reconcile them.
            root = canvas_root_rel(vault, output_dir)
            if (not published or source_canvas_issues or len(declared) != len(recorded)
                    or sorted(published) != sorted(published_canvas(output_dir, root, p) for p in recorded)):
                blocking.append({"code": "source_canvas_declaration_mismatch"})

    # Fusion is mandatory for the current Book Canvas handoff, optional for legacy zero-Canvas sources.
    master_canvas_audit: dict[str, Any] | None = None
    if source_canvas_audit["required"] and not (mm / master_canvas_rel(vault, output_dir)).is_file():
        blocking.append({"code": "missing_master_canvas"})
    if (mm / master_canvas_rel(vault, output_dir)).is_file():
        if str(LINKER_SCRIPTS) not in sys.path:
            sys.path.insert(0, str(LINKER_SCRIPTS))
        from fuse_master_canvas import audit_master_canvas

        master_canvas_audit = audit_master_canvas(vault, output_dir=output_dir)
        if not master_canvas_audit.get("gate_passed", False):
            blocking.append(
                {
                    "code": "master_canvas_audit_failed",
                    "issues": master_canvas_audit.get("issues", [])[:10],
                }
            )

    return {
        **receipt,
        "gate": "gate2_linker",
        "source_id": source_id,
        "source_format": source_format,
        "passed": not blocking,
        "score": 100 if not blocking else 0,
        "idempotent": idempotent,
        "source_canvas_audit": source_canvas_audit,
        "master_canvas_audit": master_canvas_audit,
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
    scopes: list[str] | None = None,
    canvas_scopes: list[str] | None = None,
    active_lesson_manifest: dict[str, Any] | None = None,
    layout_spec: dict[str, Any] | None = None,
    advisory_disposition: dict[str, Any] | None = None,
    require_advisory_review: bool = False,
    check_catalog_sync: bool = False,
    check_reachability: bool = False,
    planned_deletions: list[str] | None = None,
    baseline_deleted: list[str] | None = None,
    expect_canvas: bool = True,
    output_dir: str = "Mathmap",
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Gate 3: Final Chapter-1/Chapter-2 benchmark audit across content, links, backlinks, schema, Canvas, ledgers, and Git safety."""
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    receipt, identity_error = _target_receipt(vault, run_dir)
    if identity_error:
        return {"gate": "gate3_final", "passed": False, "score": 0,
                "blocking_issues": [identity_error]}
    for p in (CARDIFICATION_SCRIPTS, LINKER_SCRIPTS, CURATOR_SCRIPTS):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    from backlink_sync import run_backlink_sync
    from canvas_audit import run_audit as run_canvas_audit
    from content_audit import run_content_audit
    from fuse_master_canvas import audit_master_canvas
    from link_audit import run_link_audit
    from schema_audit import audit_vault_schema

    if scope and scopes:
        raise ValueError("Use scope or scopes, not both")
    scopes = list(scopes) if scopes else ([scope] if scope else None)
    blocking: list[dict[str, Any]] = []
    breakdown: dict[str, int] = {}

    # 1. Content audit (10 defects)
    c_audit = run_content_audit(vault, scopes=scopes, output_dir=output_dir)
    content_issue_total = sum(c_audit["summary"].values())
    if content_issue_total > 0:
        blocking.append({"code": "content_audit_issues", "summary": c_audit["summary"]})
    breakdown["content_and_lesson_flow_25"] = 25 if content_issue_total == 0 else max(0, 25 - 5 * content_issue_total)

    # 2. Link audit (zero broken links; include root docs on full-vault audits)
    link_kwargs: dict[str, Any] = {"scopes": scopes, "output_dir": output_dir}
    if scopes is None and _accepts_kwarg(run_link_audit, "include_root_docs"):
        link_kwargs["include_root_docs"] = True
    l_audit = run_link_audit(vault, **link_kwargs)
    broken_count = l_audit.get("broken_link_count", l_audit.get("broken_links_count", len(l_audit.get("broken_links", []))))
    broken_anchors = l_audit.get("broken_anchor_count", len(l_audit.get("broken_anchors", [])))
    if broken_anchors > 0:
        blocking.append({"code": "broken_anchors", "count": broken_anchors})
    if broken_count > 0:
        blocking.append({"code": "broken_links", "count": broken_count})

    # 3. Backlink sync idempotency check
    bl_dry = run_backlink_sync(vault, scopes=scopes, output_dir=output_dir, apply=False)
    bl_pending = bl_dry.get("files_to_update", 0)
    if bl_pending > 0:
        blocking.append({"code": "backlinks_out_of_sync", "files_to_update": bl_pending})
    breakdown["backlinks_and_static_schema_15"] = 15 if (broken_count == 0 and broken_anchors == 0 and bl_pending == 0) else 0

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
        blocking.append({"code": "static_properties_non_compliant", "files_to_update": prop_issues})
        breakdown["backlinks_and_static_schema_15"] = max(0, breakdown["backlinks_and_static_schema_15"] - 5)

    ledger_issues, ledger_summary = _audit_ledgers_and_provenance(
        vault, system_name=system_name, output_dir=output_dir
    )

    # 5. Canvas selection must remain within this book, not unrelated textbooks already in the vault.
    # Also pass this book's 知识串联/ scope to canvas_audit so audit_lesson_canvas_properties is NOT silently skipped!
    from curator_core import path_in_scope
    mm = vault / output_dir
    explicit_canvas_scopes = canvas_scopes is not None
    canvas_root = canvas_root_rel(vault, output_dir)
    if canvas_scopes is None:
        canvas_scopes = (
            [f"{output_dir}/{canvas_root}/一层/canvas-{system_name}.canvas"] +
            [f"{output_dir}/{canvas_root}/{level}/{system_name}" for level in ("二层", "三层", "四层", "五层", "六层")]
        ) if expect_canvas else scopes
    all_canvases = list((mm / "canvas").rglob("*.canvas")) if (mm / "canvas").is_dir() else []
    canvases_for_sys = [p for p in all_canvases if path_in_scope(p.relative_to(mm).as_posix(), canvas_scopes, output_dir)]
    cv_audit = None
    master_canvas_audit: dict[str, Any] | None = None
    if expect_canvas:
        lesson_scopes: list[str] = []
        if scopes:
            lesson_scopes = [s for s in scopes if "知识串联" in s]
        if not lesson_scopes:
            lesson_scopes = [f"{output_dir}/知识串联/{system_name}"]
        audit_scopes = list(dict.fromkeys([*(canvas_scopes or []), *lesson_scopes]))
        if not explicit_canvas_scopes and (mm / "mathmap.canvas").is_file():
            audit_scopes.append(f"{output_dir}/mathmap.canvas")

        kwargs: dict[str, Any] = {"scopes": audit_scopes, "output_dir": output_dir}
        passes_manifest_directly = active_lesson_manifest is not None and _accepts_kwarg(
            run_canvas_audit, "active_lesson_manifest"
        )
        if passes_manifest_directly:
            kwargs["active_lesson_manifest"] = active_lesson_manifest
        cv_audit = run_canvas_audit(vault, **kwargs)

        # If real canvas_audit does not accept active_lesson_manifest, apply active-lesson filtering here
        # so retained historical lesson notes do not trigger false missing_canvas_property blockers.
        if active_lesson_manifest is not None and not passes_manifest_directly and isinstance(cv_audit, dict):
            active_set = _extract_manifest_active_lessons(active_lesson_manifest, output_dir=output_dir)
            if active_set is not None and isinstance(cv_audit.get("lesson_property_findings"), list):
                kept_findings = [
                    f for f in cv_audit["lesson_property_findings"] if f.get("lesson") in active_set
                ]
                if len(kept_findings) != len(cv_audit["lesson_property_findings"]):
                    cv_audit = dict(cv_audit)
                    cv_audit["lesson_property_findings"] = kept_findings
                    cv_audit["lesson_property_findings_count"] = len(kept_findings)
                    rebuilt_summary: dict[str, int] = {}
                    for crep in cv_audit.get("canvas_findings", []):
                        for iss in crep.get("issues", []):
                            c = iss["code"]
                            rebuilt_summary[c] = rebuilt_summary.get(c, 0) + 1
                    for pf in kept_findings:
                        c = pf["code"]
                        rebuilt_summary[c] = rebuilt_summary.get(c, 0) + 1
                    cv_audit["issue_summary"] = dict(sorted(rebuilt_summary.items(), key=lambda x: (-x[1], x[0])))
                    cv_audit["gate_passed"] = (
                        len(cv_audit.get("canvas_findings", [])) == 0 and len(kept_findings) == 0
                    )

        levels = {level: sum(level in p.relative_to(mm).parts for p in canvases_for_sys)
                  for level in ("一层", "二层", "三层", "四层")}
        missing = [level for level, count in levels.items() if count == 0]
        if missing:
            blocking.append({"code": "missing_textbook_canvas_levels", "system": system_name, "levels": missing})
        if not cv_audit.get("gate_passed", False):
            blocking.append({"code": "canvas_audit_failed", "issue_summary": cv_audit.get("issue_summary")})
        master_ok = True
        if ledger_summary["canvas_handoff_required"] and not (mm / master_canvas_rel(vault, output_dir)).is_file():
            master_ok = False
            blocking.append({"code": "missing_master_canvas"})
        if (mm / master_canvas_rel(vault, output_dir)).is_file():
            master_canvas_audit = audit_master_canvas(vault, output_dir=output_dir)
            master_ok = bool(master_canvas_audit.get("gate_passed", False))
            if not master_ok:
                blocking.append(
                    {
                        "code": "master_canvas_audit_failed",
                        "issues": master_canvas_audit.get("issues", [])[:10],
                    }
                )
        breakdown["canvas_quality_20"] = 20 if not missing and cv_audit.get("gate_passed", False) and master_ok else 0
    else:
        if canvases_for_sys:
            blocking.append({"code": "forbidden_canvas_in_non_knowledge_scope", "count": len(canvases_for_sys)})
        breakdown["canvas_quality_20"] = 20 if not canvases_for_sys else 0

    # 6. Verbatim lock, number ledgers, import registry, and provenance completeness
    if ledger_issues:
        blocking.extend(ledger_issues)
    breakdown["verbatim_and_ledgers_20"] = 20 if not ledger_issues else 0

    # 7. Optional LLM layout-spec contract validation
    layout_spec_audit = None
    if layout_spec is not None:
        layout_spec_audit = validate_layout_spec(layout_spec)
        if not layout_spec_audit["valid"]:
            blocking.append({"code": "invalid_layout_spec", "errors": layout_spec_audit["errors"][:15]})

    # 8. Advisory disposition tracking (blocks when --require-advisory-review is enabled)
    advisory_review = _audit_advisory_disposition(c_audit, advisory_disposition)
    if require_advisory_review and (
        advisory_review["unreviewed_count"] > 0 or advisory_review["invalid_review_count"] > 0
    ):
        blocking.append(
            {
                "code": "unreviewed_advisories",
                "unreviewed_count": advisory_review["unreviewed_count"],
                "invalid_review_count": advisory_review["invalid_review_count"],
                "sample": advisory_review["unreviewed"][:10],
            }
        )

    # 9. Optional 知识点清单.md freshness verification
    catalog_sync_check = None
    if check_catalog_sync:
        if str(ORCH_SCRIPTS) not in sys.path:
            sys.path.insert(0, str(ORCH_SCRIPTS))
        from knowledge_catalog import sync_catalog

        catalog_sync_check = sync_catalog(vault, output_dir=output_dir, dry_run=True)
        if catalog_sync_check.get("changed"):
            blocking.append(
                {
                    "code": "knowledge_catalog_out_of_sync",
                    "catalog": catalog_sync_check.get("catalog"),
                }
            )

    # 9.5 Optional Graph Reachability (zero-island, Canvas eligibility & prerequisite DAG) gate
    reachability_audit = None
    if check_reachability:
        from reachability_audit import run_reachability_audit

        reachability_audit = run_reachability_audit(vault, scopes=scopes, output_dir=output_dir)
        if not reachability_audit.get("passed", False):
            if reachability_audit.get("island_count", 0) > 0:
                blocking.append(
                    {
                        "code": "reachability_islands_found",
                        "count": reachability_audit["island_count"],
                        "sample": reachability_audit["islands"][:15],
                    }
                )
            if reachability_audit.get("forbidden_canvas_count", 0) > 0:
                blocking.append(
                    {
                        "code": "forbidden_canvas_targets",
                        "count": reachability_audit["forbidden_canvas_count"],
                        "sample": reachability_audit["forbidden_canvases"][:15],
                    }
                )
            if reachability_audit.get("prerequisite_cycle_count", 0) > 0:
                blocking.append(
                    {
                        "code": "prerequisite_cycles",
                        "count": reachability_audit["prerequisite_cycle_count"],
                        "cycles": reachability_audit["prerequisite_cycles"][:10],
                    }
                )

    total_score = sum(breakdown.values())

    # Only explicitly reviewed retirements and pre-existing user deletions
    # are accepted. Git filenames are read with NUL delimiters (no C quoting).
    accepted_deletions = set(planned_deletions or []) | set(baseline_deleted or [])
    if any(not isinstance(p, str) or Path(p).is_absolute() or ".." in Path(p).parts for p in accepted_deletions):
        raise ValueError("Deletion manifests require exact vault-relative paths")
    git_deletions, _, _, git_err = _collect_git_status_paths(vault)
    if git_err is not None:
        blocking.append({"code": "git_status_failed", "detail": git_err})
    unexpected_deletions = sorted(set(git_deletions) - accepted_deletions)
    if unexpected_deletions:
        blocking.append({"code": "unexpected_git_deletions", "paths": unexpected_deletions})

    rework_agent: str | None = None
    if blocking:
        codes = {b.get("code") for b in blocking}
        if "master_canvas_audit_failed" in codes:
            rework_agent = "mathmap-linker-agent"
        elif codes & {"canvas_audit_failed", "missing_textbook_canvas_levels"}:
            rework_agent = "book-cardification-agent"
        else:
            rework_agent = "mathmap-curator-agent"

    return {
        **receipt,
        "gate": "gate3_final",
        "system_name": system_name,
        "scope": scopes or ["(all)"],
        "canvas_scopes": canvas_scopes or ["(all)"],
        "canvas_count": len(canvases_for_sys),
        "canvas_audit": cv_audit,
        "master_canvas_audit": master_canvas_audit,
        "ledger_audit": ledger_summary,
        "layout_spec_audit": layout_spec_audit,
        "advisory_review": advisory_review,
        "catalog_sync_check": catalog_sync_check,
        "reachability_audit": reachability_audit,
        "content_advisories": c_audit.get("advisory_counts", {}),
        "footnote_advisories": c_audit.get("footnote_advisories", [])[:25],
        "passed": not blocking and total_score >= 95,
        "score": 0 if blocking else total_score,
        "score_breakdown": breakdown,
        "blocking_issues": blocking,
        "git_deleted_files": sorted(git_deletions),
        "unexpected_git_deletions": unexpected_deletions,
        "recommended_rework_agent": rework_agent,
    }


def evaluate_gate4_beautify(
    vault: Path,
    *,
    theme: str = "minimal-callout",
    system_name: str | None = None,
    scopes: list[str] | None = None,
    planned_deletions: list[str] | None = None,
    baseline_deleted: list[str] | None = None,
    output_dir: str = "Mathmap",
) -> dict[str, Any]:
    """Gate 4 (Post-Stage-7): Verify optional beautification idempotency, zero link/content regressions, zero Canvas edits, and Git safety."""
    vault = vault.expanduser().resolve()
    output_dir = content_directory(vault, output_dir)
    for p in (BEAUTIFIER_SCRIPTS, CURATOR_SCRIPTS):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    from beautify_mathmap import run_mathmap_beautification
    from content_audit import run_content_audit
    from link_audit import run_link_audit

    blocking: list[dict[str, Any]] = []

    b_dry = run_mathmap_beautification(
        vault,
        output_dir=output_dir,
        theme=theme,
        system_name=system_name,
        scopes=scopes,
        apply=False,
    )
    if b_dry.get("status") != "passed":
        blocking.append({"code": "beautify_audit_failed", "status": b_dry.get("status")})
    if int(b_dry.get("changed_files", 0)) > 0:
        blocking.append({"code": "beautify_not_idempotent", "changed_files": b_dry.get("changed_files")})

    l_audit = run_link_audit(vault, scopes=scopes, output_dir=output_dir)
    broken_links = l_audit.get("broken_link_count", l_audit.get("broken_links_count", len(l_audit.get("broken_links", []))))
    broken_anchors = l_audit.get("broken_anchor_count", len(l_audit.get("broken_anchors", [])))
    if broken_links > 0:
        blocking.append({"code": "broken_links", "count": broken_links})
    if broken_anchors > 0:
        blocking.append({"code": "broken_anchors", "count": broken_anchors})

    c_audit = run_content_audit(vault, scopes=scopes, output_dir=output_dir)
    c_total = sum(c_audit.get("summary", {}).values())
    if c_total > 0:
        blocking.append({"code": "content_audit_issues", "summary": c_audit.get("summary")})

    accepted_deletions = set(planned_deletions or []) | set(baseline_deleted or [])
    git_deletions, _, canvas_touched, git_err = _collect_git_status_paths(vault)
    if git_err is not None:
        blocking.append({"code": "git_status_failed", "detail": git_err})
    if canvas_touched:
        blocking.append({"code": "beautifier_touched_canvas", "paths": canvas_touched[:15]})
    unexpected_deletions = sorted(set(git_deletions) - accepted_deletions)
    if unexpected_deletions:
        blocking.append({"code": "unexpected_git_deletions", "paths": unexpected_deletions})

    return {
        "gate": "gate4_beautify",
        "theme": theme,
        "system_name": system_name,
        "scope": scopes or ["(all)"],
        "passed": not blocking,
        "score": 100 if not blocking else 0,
        "idempotent": int(b_dry.get("changed_files", 0)) == 0,
        "beautifier_dry_run": {
            "status": b_dry.get("status"),
            "scanned_files": b_dry.get("scanned_files"),
            "changed_files": b_dry.get("changed_files"),
            "warning_count": b_dry.get("warning_count"),
        },
        "blocking_issues": blocking,
        "unexpected_git_deletions": unexpected_deletions,
        "recommended_rework_agent": "mathmap-beautifier-agent" if blocking else None,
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
    p2.add_argument("--run-dir", type=Path, help="Validate the locked source, repository and tool versions")

    p3 = sub.add_parser("final")
    p3.add_argument("vault", type=Path)
    p3.add_argument("--system", required=True)
    p3.add_argument("--scope", action="append", dest="scopes")
    p3.add_argument("--canvas-scope", action="append", dest="canvas_scopes")
    p3.add_argument("--lesson-manifest", type=Path)
    p3.add_argument("--layout-spec", type=Path, help="Optional canvas-layout-spec.json to validate against Canvas red lines")
    p3.add_argument("--advisory-disposition", type=Path, help="Optional LLM-reviewed advisory disposition JSON")
    p3.add_argument("--require-advisory-review", action="store_true", help="Block Gate 3 if unreviewed advisories remain")
    p3.add_argument("--check-catalog", action="store_true", help="Verify KnowledgeGraph/Mathmap catalogs are up to date")
    p3.add_argument("--check-reachability", action="store_true", help="Enforce zero-island graph reachability & DAG acyclicity")
    p3.add_argument("--deletion-manifest", type=Path, help="JSON with exact planned_deletions/baseline_deleted arrays")
    p3.add_argument("--no-canvas", action="store_true")
    p3.add_argument("--output", default="Mathmap")
    p3.add_argument("--out", type=Path)
    p3.add_argument("--run-dir", type=Path, help="Bind the final score to the locked target and tool versions")

    p4 = sub.add_parser("beautify")
    p4.add_argument("vault", type=Path)
    p4.add_argument("--theme", default="minimal-callout", choices=["minimal-callout", "minimal-clean", "rich-callout"])
    p4.add_argument("--system")
    p4.add_argument("--scope", action="append", dest="scopes")
    p4.add_argument("--deletion-manifest", type=Path)
    p4.add_argument("--output", default="Mathmap")
    p4.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    if args.stage == "chunks":
        res = evaluate_gate1_chunks(args.chunk_out)
    elif args.stage == "linker":
        res = evaluate_gate2_linker(
            args.linker_result, args.vault, args.source_id, chunk_out=args.chunk_out, output_dir=args.output,
            run_dir=args.run_dir,
        )
    elif args.stage == "beautify":
        del_data = _load_json(args.deletion_manifest) if args.deletion_manifest else {}
        res = evaluate_gate4_beautify(
            args.vault,
            theme=args.theme,
            system_name=args.system,
            scopes=args.scopes,
            planned_deletions=del_data.get("planned_deletions", []),
            baseline_deleted=del_data.get("baseline_deleted", []),
            output_dir=args.output,
        )
    else:
        del_data = _load_json(args.deletion_manifest) if args.deletion_manifest else {}
        res = evaluate_gate3_final(
            args.vault,
            system_name=args.system,
            scopes=args.scopes,
            canvas_scopes=args.canvas_scopes,
            active_lesson_manifest=_load_json(args.lesson_manifest) if args.lesson_manifest else None,
            layout_spec=_load_json(args.layout_spec) if args.layout_spec else None,
            advisory_disposition=_load_json(args.advisory_disposition) if args.advisory_disposition else None,
            require_advisory_review=args.require_advisory_review,
            check_catalog_sync=args.check_catalog,
            check_reachability=args.check_reachability,
            planned_deletions=del_data.get("planned_deletions", []),
            baseline_deleted=del_data.get("baseline_deleted", []),
            expect_canvas=not args.no_canvas,
            output_dir=args.output,
            run_dir=args.run_dir,
        )

    rendered = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
