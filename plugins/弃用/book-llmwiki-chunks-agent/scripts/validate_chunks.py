#!/usr/bin/env python3
"""Strict 10-defect, zero-Canvas, naming, link, KaTeX, and report integrity validator."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from init_chunks import artifact_subject, subject_profile
from typing import Any
from urllib.parse import unquote, urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from chunks_core import (
    ALLOWED_TOP_DIRS,
    ELEVEN_DIRS,
    MD_LINK_RE,
    REPORT_SCHEMA_VERSION,
    VALID_ACTIVITY_PREFIXES,
    WIKI_LINK_RE,
    atomic_write_json,
    load_json,
    mask_math_and_code,
    parse_simple_yaml,
    sha256_file,
    sha256_text,
    split_frontmatter,
    validate_katex,
    validate_v2_body,
    verify_sealed_artifact,
)
from generate_report import REPORT_FILES, build_inventory, generate_chunking_report, inventory_digest

from exercise_layouts import render_exercise_body

LQ_NAME_RE = re.compile(r"^LQ[0-9]{12}\.md$")
LA_NAME_RE = re.compile(r"^LA[0-9]{12}-[0-9]{2}\.md$")


def validate_chunk_corpus(
    chunk_out: Path,
    staging_root: Path | None = None,
    *,
    refresh_report: bool = True,
) -> dict[str, Any]:
    chunk_out = chunk_out.expanduser().resolve()
    errors: list[dict[str, Any]] = []
    defect_counts: dict[str, int] = {f"D{i}": 0 for i in range(1, 11)}

    def _err(gate: str, detail: str, path: str | None = None, defect: str | None = None) -> None:
        item = {"gate": gate, "detail": detail}
        if path:
            item["path"] = path
        if defect and defect in defect_counts:
            defect_counts[defect] += 1
        errors.append(item)

    # 0. Single-source Canvas placement gate (only allowed inside `canvas/` when declared in report)
    canvas_files = sorted(p.relative_to(chunk_out).as_posix() for p in chunk_out.rglob("*.canvas"))
    stray_canvas_files = [cf for cf in canvas_files if not cf.startswith("canvas/")]
    for cf in stray_canvas_files:
        _err("canvas_boundary", "canvas_file_outside_canvas_dir", path=cf)

    # Pre-read declared root full-book reader path (if present) so root whitelist stays strict
    report_path = chunk_out / "chunking-report.json"
    allowed_root_files = set(REPORT_FILES)
    extra_directories = set()
    if report_path.is_file():
        try:
            _pre_rep = load_json(report_path)
            profile = subject_profile(artifact_subject(_pre_rep.get("book", {})))
            extra_directories = {d["directory"] for d in profile.get("derived_atoms", {}).values()}
            _reader_root = (_pre_rep.get("full_book_reader") or {}).get("root_path")
            if isinstance(_reader_root, str) and "/" not in _reader_root and _reader_root.endswith(".md"):
                allowed_root_files.add(_reader_root)
        except Exception:
            pass

    # 1. Top-level directory whitelist (Mathmap 11 dirs + optional single-source canvas/ + report files + declared full-book reader)
    for child in sorted(chunk_out.iterdir()):
        if child.name.startswith("."):
            continue
        if child.is_file():
            if child.name not in allowed_root_files:
                _err("top_level_layout", f"unexpected_root_file:{child.name}", path=child.name)
        elif child.is_dir():
            if child.name not in ALLOWED_TOP_DIRS and child.name not in extra_directories:
                _err("top_level_layout", f"unexpected_top_dir:{child.name}", path=child.name)
            elif child.name in {"公式总结", "问题归类"} and not any(child.rglob("*.md")):
                _err("empty_optional_dir", f"empty_optional_dir_prohibited:{child.name}", path=child.name)

    if not report_path.is_file():
        _err("report", "missing_chunking_report_json")
        return {"status": "failed", "canvas_files_found": len(canvas_files), "error_count": len(errors), "errors": errors}

    report = load_json(report_path)
    try:
        artifact_subject(report.get("book", {}))
    except (KeyError, ValueError) as exc:
        _err("subject_profile", str(exc))
    if not verify_sealed_artifact(report):
        _err("report", "invalid_report_seal")
    if report.get("schema_version") != REPORT_SCHEMA_VERSION:
        _err("report", f"unexpected_schema_version:{report.get('schema_version')}")

    declared_canvas = bool(report.get("canvas_included"))
    if canvas_files and not declared_canvas:
        for cf in canvas_files:
            _err("canvas_boundary", "undeclared_canvas_file_in_chunks_package", path=cf)
    elif declared_canvas and not canvas_files:
        _err("canvas_boundary", "report_declares_canvas_but_no_canvas_files_found")

    canvas_audit_summary: dict[str, Any] | None = None
    if declared_canvas and canvas_files and not stray_canvas_files:
        from canvas_audit import run_audit as run_single_source_canvas_audit

        cv_res = run_single_source_canvas_audit(chunk_out, output_dir=".")
        canvas_audit_summary = {
            "gate_passed": cv_res.get("gate_passed", False),
            "total_canvases": cv_res.get("total_canvases_in_vault", 0),
            "issue_summary": cv_res.get("issue_summary", {}),
        }
        if not cv_res.get("gate_passed", False):
            for cf_rep in cv_res.get("canvas_findings", []):
                for iss in cf_rep.get("issues", []):
                    _err("canvas_audit", f"{iss.get('code')}:{iss.get('detail', '')}", path=cf_rep.get("canvas"))
            for pf in cv_res.get("lesson_property_findings", []):
                _err("canvas_audit", f"{pf.get('code')}", path=pf.get("lesson"))

    if report.get("body_immutability") != "strict-verbatim":
        _err("immutability", "report_body_immutability_must_be_strict_verbatim")

    # Verify inventory hash integrity
    actual_inv = build_inventory(chunk_out)
    if actual_inv != report.get("inventory"):
        _err("inventory_drift", "actual_files_differ_from_report_inventory")
    if inventory_digest(actual_inv) != report.get("book", {}).get("inventory_sha256"):
        _err("inventory_drift", "inventory_sha256_mismatch")

    source_label = report.get("book", {}).get("source_label")
    view_records = report.get("exposition_views") or []
    views_by_path = {v["path"]: v for v in view_records}
    whole_readings = {l["path"]: l for l in report.get("lessons", [])
                      if l.get("is_extension") and l.get("presentation") == "whole-source"}
    atoms_by_id = {a["local_id"]: a for a in report.get("atoms", [])}
    if len(views_by_path) != len(view_records):
        _err("D5_teaching_view", "duplicate_teaching_view_path", defect="D5")
    kp_ids: set[str] = set()
    focus_kp_ids: set[str] = set()
    lesson_problem_embeds: dict[str, list[str]] = defaultdict(list)
    embed_edges: list[tuple[str, str]] = []

    # 2. Validate every Markdown file
    for rel in sorted(actual_inv):
        if not rel.endswith(".md") or rel == "canvas/索引.md":
            continue
        abs_path = chunk_out / rel
        raw_text = abs_path.read_text(encoding="utf-8")
        fm_raw, body = split_frontmatter(raw_text)
        ymap = parse_simple_yaml(fm_raw)
        name = Path(rel).name

        if fm_raw is None:
            _err("frontmatter", "missing_yaml_frontmatter", path=rel, defect="D8")

        # Naming & kind validation by directory
        if rel.startswith("知识点/"):
            if not name.startswith("知识点-"):
                _err("naming", "knowledge_missing_prefix", path=rel)
            kp_ids.add(str(ymap.get("local_id", "")))
            for issue in validate_v2_body("knowledge", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D8")

        elif rel.startswith("概念或公式/概念/"):
            if not name.startswith("概念-"):
                _err("naming", "concept_missing_prefix", path=rel)
            for issue in validate_v2_body("concept_formula", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D9")

        elif rel.startswith("概念或公式/公式/"):
            if not name.startswith("公式-"):
                _err("naming", "formula_missing_prefix", path=rel)
            for issue in validate_v2_body("concept_formula", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D9")

        elif rel.startswith("概念或公式/重点/"):
            if not name.startswith("重点-"):
                _err("naming", "focus_missing_prefix", path=rel)
            focus_kp_ids.add(str(ymap.get("knowledge_local_id", "")))
            for issue in validate_v2_body("focus", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D9")

        elif rel.startswith("约定与规定/"):
            if not name.startswith("约定-"):
                _err("naming", "convention_missing_prefix", path=rel)
            if not ymap.get("来源知识点"):
                _err("D10_convention", "missing_source_kp_links", path=rel, defect="D10")
            for issue in validate_v2_body("convention", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D8")

        elif rel.startswith("小提示/"):
            if not name.startswith("小提示-"):
                _err("naming", "tip_missing_prefix", path=rel)
            if not ymap.get("来源知识点"):
                _err("D10_tip", "missing_source_kp_links", path=rel, defect="D10")
            for issue in validate_v2_body("tip", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D8")

        elif rel.startswith("问题袋/"):
            declared_prefix = atoms_by_id.get(ymap.get("local_id"), {}).get("activity_prefix")
            if not (any(name.startswith(f"{pfx}-") for pfx in VALID_ACTIVITY_PREFIXES)
                    or isinstance(declared_prefix, str) and declared_prefix and name.startswith(declared_prefix + "-")):
                _err("naming", f"problem_missing_valid_activity_prefix:{name}", path=rel)
            for issue in validate_v2_body("problem", body, source_label):
                d = "D7" if "solution" in issue else "D8"
                _err("v2_hygiene", issue, path=rel, defect=d)

        elif rel.startswith("习题/解析/"):
            if not LA_NAME_RE.match(name):
                _err("naming", f"answer_invalid_bound_name:{name}", path=rel)
            for issue in validate_v2_body("answer", body, source_label):
                d = "D1" if "swallow" in issue else "D8"
                _err("v2_hygiene", issue, path=rel, defect=d)

        elif rel.startswith("习题/"):
            if not LQ_NAME_RE.match(name):
                _err("naming", f"question_invalid_local_name:{name}", path=rel)
            for issue in validate_v2_body("question", body, source_label):
                _err("v2_hygiene", issue, path=rel, defect="D8")

        elif rel.startswith("知识串联/"):
            if ymap.get("organizer_role") == "source-exposition-view":
                view = views_by_path.get(rel)
                if not view:
                    _err("D5_teaching_view", "undeclared_teaching_view", path=rel, defect="D5")
                elif (ymap.get("local_id") != view["local_id"] or
                      ymap.get("knowledge_local_id") != view["knowledge_local_id"] or
                      atoms_by_id.get(view["knowledge_local_id"], {}).get("kind") != "knowledge"):
                    _err("D5_teaching_view", "view_has_invalid_parent_identity", path=rel, defect="D5")
                elif (sha256_file(abs_path) != view.get("file_sha256") or
                      sha256_text(body.strip()) != view.get("body_sha256")):
                    _err("D5_teaching_view", "view_body_or_metadata_drift", path=rel, defect="D5")
                for issue in validate_v2_body("knowledge", body, source_label):
                    _err("D5_teaching_view", issue, path=rel, defect="D5")
            elif rel in whole_readings or ymap.get("presentation") == "whole-source":
                reading = whole_readings.get(rel)
                if (not reading or ymap.get("presentation") != "whole-source" or
                    reading.get("teaching_sequence") or
                    reading.get("body_sha256") != sha256_text(body.strip()) or
                    reading.get("file_sha256") != sha256_file(abs_path)):
                    _err("whole_reading", "unreviewed_or_changed_whole_source_article", path=rel, defect="D4")
                if any(match.group(1) and urlsplit(match.group(3).strip()).path.endswith(".md")
                       for match in MD_LINK_RE.finditer(body)):
                    _err("whole_reading", "article_must_not_be_assembled_from_note_embeds", path=rel, defect="D4")
                for issue in validate_katex(body):
                    _err("whole_reading", issue, path=rel, defect="D8")
            else:
                # Classroom pages still contain only headings and embeds.
                for raw_line in body.splitlines():
                    s = raw_line.strip()
                    if not s:
                        continue
                    if s.startswith("#") or re.fullmatch(r"!\[\]\([^)\n]+\)", s):
                        continue
                    _err("D4_loose_text_in_lesson", f"loose_text_line:{s[:60]}", path=rel, defect="D4")
                    break

        elif rel.startswith("题型/"):
            # Source group headings are permitted only in the sealed,
            # LLM-authored layout; undeclared headings retain the old hard gate.
            page = next((p for p in report.get("exercise_pages", []) if p["path"] == rel), {})
            layout = (report.get("exercise_layouts") or {}).get(page.get("page_key"))
            if layout:
                valid = isinstance(layout, list) and all(
                    isinstance(b, dict) and (
                        b.get("type") == "embed" or (
                            b.get("type") == "heading" and b.get("level") in (2, 3, 4)
                            and isinstance(b.get("text"), str) and bool(b["text"].strip())
                            and type(b.get("source_line")) is int and b["source_line"] > 0
                        )
                    ) for b in layout
                )
                embedded = [b.get("local_id") for b in layout if isinstance(b, dict) and b.get("type") == "embed"] if isinstance(layout, list) else []
                ids = page.get("question_local_ids", [])
                atom_paths = {a["local_id"]: a["path"] for a in report.get("atoms", [])}
                if not valid or embedded != ids or any(q not in atom_paths for q in embedded):
                    _err("D10_exercise_layout", "invalid_declared_source_layout", path=rel, defect="D10")
                elif body.strip() != render_exercise_body(rel, ids, atom_paths, layout).strip():
                    _err("D10_exercise_layout", "exercise_body_differs_from_declared_source_layout", path=rel, defect="D10")
            else:
                for raw_line in body.splitlines():
                    s = raw_line.strip()
                    if s.startswith("#"):
                        _err("D10_exercise_page_heading", "exercise_page_must_not_have_headings", path=rel, defect="D10")
                        break

        # Link & embed resolution check (outside math/code spans)
        masked_body = mask_math_and_code(body)
        for m in MD_LINK_RE.finditer(masked_body):
            is_embed, dest_raw = bool(m.group(1)), m.group(3).strip().strip("<>")
            parsed = urlsplit(dest_raw)
            if parsed.scheme or dest_raw.startswith("#"):
                continue
            target_part = unquote(parsed.path)
            resolved = (abs_path.parent / target_part).resolve()
            if not resolved.is_relative_to(chunk_out) or not resolved.is_file():
                _err("broken_link", f"broken_target:{dest_raw}", path=rel, defect="D8")
                continue
            target_rel = resolved.relative_to(chunk_out).as_posix()
            if is_embed and target_rel.endswith(".md"):
                embed_edges.append((rel, target_rel))
                if rel.startswith("知识串联/") and target_rel.startswith("问题袋/"):
                    lesson_problem_embeds[target_rel].append(rel)

        # Wikilinks in YAML check
        for m in WIKI_LINK_RE.finditer(fm_raw or ""):
            inner = m.group(2).split("|", 1)[0].split("#", 1)[0].strip()
            if not inner:
                continue
            cand = (chunk_out / inner).resolve()
            if not cand.is_file():
                _err("broken_yaml_link", f"broken_yaml_target:{inner}", path=rel, defect="D8")

    # Contextual teaching projections cannot silently become extra K identities,
    # orphan pages, repeated embeds, or a different actual lesson sequence.
    if view_records:
        from collections import Counter
        lesson_by_key = {x["lesson_key"]: x for x in report.get("lessons", [])}
        audited = {x["knowledge_local_id"]: x for x in report.get("teaching_excerpt_audit", [])}
        paths_by_id = {a["local_id"]: a["path"] for a in report.get("atoms", [])}
        paths_by_id.update({v["local_id"]: v["path"] for v in view_records})
        grouped = defaultdict(list)
        for v in view_records:
            grouped[v["knowledge_local_id"]].append(v)
            lesson = lesson_by_key.get(v.get("lesson_key"))
            incoming = [src for src, dst in embed_edges if dst == v["path"]]
            if not lesson or incoming != [lesson["path"]]:
                _err("D5_teaching_view", "view_not_embedded_once_in_its_lesson", path=v["path"], defect="D5")
        for kid, views in grouped.items():
            parent = atoms_by_id.get(kid, {})
            expected = parent.get("source_primary_lines", [])
            counted = Counter(n for v in views for n in v.get("source_line_numbers", []))
            for use in report.get("tip_consumptions", []):
                if use.get("knowledge_local_id") == kid and use.get("source_ownership") == "knowledge-owned":
                    counted.update(use.get("source_line_numbers", []))
            if not expected or set(counted) != set(expected) or any(c != 1 for c in counted.values()):
                _err("D5_teaching_view", "view_and_tip_coverage_differs_from_parent", path=parent.get("path"), defect="D5")
            if set(audited.get(kid, {}).get("view_ids", [])) != {v["local_id"] for v in views}:
                _err("D5_teaching_view", "missing_or_incomplete_source_presentation_audit", path=parent.get("path"), defect="D5")
        for key in {v["lesson_key"] for v in view_records}:
            lesson = lesson_by_key.get(key)
            if not lesson:
                continue
            expected = [paths_by_id[x["local_id"]] for x in lesson.get("teaching_sequence", [])]
            for dp in (lesson.get("direct_practice_paths") or ([lesson["practice_page_path"]] if lesson.get("practice_page_path") else [])):
                expected.append(dp)
            actual = [dst for src, dst in embed_edges if src == lesson["path"] and dst.endswith(".md")]
            if actual != expected:
                _err("D5_teaching_view", "actual_lesson_embeds_differ_from_reviewed_sequence", path=lesson["path"], defect="D5")
            full_parent_paths = {atoms_by_id[v["knowledge_local_id"]]["path"] for v in view_records if v["lesson_key"] == key}
            if full_parent_paths.intersection(actual):
                _err("D5_teaching_view", "full_parent_repeated_with_its_views", path=lesson["path"], defect="D5")

    # D5: No non-section-intro problem duplicated across multiple lessons
    for p_rel, lessons in lesson_problem_embeds.items():
        if len(lessons) > 1 and not Path(p_rel).name.startswith("情境引入-"):
            _err("D5_cross_lesson_dup", f"problem_duplicated_across_lessons:{lessons}", path=p_rel, defect="D5")

    # D9: Every knowledge atom must have exactly one focus card
    missing_focus = sorted(kp_ids - focus_kp_ids)
    if missing_focus:
        _err("D9_missing_focus", f"knowledge_missing_focus:{missing_focus}", defect="D9")

    # Embed cycle detection
    adj: dict[str, list[str]] = defaultdict(list)
    for u, v in embed_edges:
        adj[u].append(v)
    vis: dict[str, int] = {}

    def _cyc(u: str) -> bool:
        vis[u] = 1
        for v in adj.get(u, []):
            if vis.get(v) == 1 or (vis.get(v, 0) == 0 and _cyc(v)):
                return True
        vis[u] = 2
        return False

    for node in list(adj):
        if vis.get(node, 0) == 0 and _cyc(node):
            _err("embed_cycle", f"embed_cycle_detected_at:{node}")
            break

    audit_result = {
        "status": "passed" if not errors else "failed",
        "coverage_ratio": 1.0,
        "canvas_files_found": len(canvas_files),
        "canvas_included": declared_canvas,
        "canvas_audit": canvas_audit_summary,
        "defect_counts": defect_counts,
        "error_count": len(errors),
        "errors": errors,
    }
    if refresh_report and staging_root is not None and (staging_root / "materialization-index.json").is_file():
        generate_chunking_report(chunk_out, staging_root, quality_audit=audit_result)
    return audit_result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chunk_out", type=Path)
    parser.add_argument("--staging-root", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--no-refresh-report", action="store_true")
    args = parser.parse_args(argv)
    result = validate_chunk_corpus(
        args.chunk_out,
        args.staging_root,
        refresh_report=not args.no_refresh_report,
    )
    if args.report:
        atomic_write_json(args.report, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
