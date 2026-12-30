#!/usr/bin/env python3
"""Transactional, strict-verbatim, multi-source importer (v3) for `book-cardification` packages.

Capabilities:
- Reads `<book_dir>/_cardification/cardification-manifest.json` & validates via `validate_cards.py`
  (strictly enforcing zero Canvas).
- Supports `KnowledgeGraph/` and legacy `Mathmap/` seamlessly via `subject_profiles.py`.
- Separates explanatory knowledge (`讲解性知识点/` or `知识点/`, `K`) from multi-source independent
  explanations (`讲解性知识点/多源讲解/`, `E`) and summary knowledge (`总结性知识点/`, `S`).
- Zero silent cross-source overwrites:
  - Explanatory collision -> independent multi-source explanation `E` + projection into `K.来源讲解`;
  - Summary cards -> independent `总结性知识点/` `S` + projection into `K.来源总结` / `K.来源总结（拓展）`;
  - Auxiliary title collision -> source-suffix disambiguation `（<short_label>）` with link rewriting;
  - Exact question fingerprint match -> reuse canonical `Q`, attach new bound answer `A...-02` + source.
- Supports Stage 2.5 `--alignment-review` (`MATCHED`, `ATTACH_PARENT_K`, `CREATE_STUB_K`,
  `DEFER_HOLD_OUT` -> `pending-knowledge-gaps.json`) and detects late-binding gap matches when new
  explanatory `K` notes arrive.
- Enforces `preserve-chunks-verbatim/v1` body immutability, atomic rollback, and strict 0-change
  repeat `--dry-run` idempotency.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
from typing import Any
from urllib.parse import quote, unquote

SCRIPT_DIR = Path(__file__).resolve().parent
MATHMAP_PLUGINS = SCRIPT_DIR.parents[1]
CARDIFICATION_SCRIPTS = MATHMAP_PLUGINS / "book-cardification/scripts"
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
for _p in (SCRIPT_DIR, MATHMAP_PLUGINS, CARDIFICATION_SCRIPTS, CURATOR_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from atom_contract import (
    DEFAULT_SUBJECT,
    EXERCISE_LEDGER,
    empty_exercise_ledger,
    reserve_bound_answer_id,
    reserve_exercise_id,
    validate_exercise_ledger,
)
from chunk_verbatim_guard import POLICY as VERBATIM_POLICY
from cardification_review import (
    is_knowledge, knowledge_role as _effective_knowledge_role, package_sha256,
    remap_wikilinks, reviewed_summaries, stub_path,
)
from common import make_source_short_label, question_fingerprint, sanitize_filename, strip_known_prefix
from curator_core import MANAGED_BACKLINK_KEYS, get_yaml_map, update_frontmatter_keys
from knowledge_number_ledger import LEDGER as KP_LEDGER, reserve_number, validate_ledger
from knowledge_taxonomy import id_prefix_for_kind
from link_to_mathmap import _atomic_write_bytes
from mathmap_registry import (
    PROVENANCE_NAME,
    atomic_write_json,
    default_provenance,
    load_json,
    sha256_bytes,
    utc_now,
)
from subject_profiles import (
    canvas_root_rel, published_canvas, uses_lesson_canvas,
    content_directory,
    explanatory_knowledge_dir,
    linker_state_dir_name,
    multi_source_explanation_dir,
    summary_knowledge_dir,
)

SOURCE_FORMAT = "book-cardification-v2"
FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?)\r?\n---(?:[ \t]*\r?\n|\Z)", re.S)
MD_LINK_RE = re.compile(r"(!?\[(?:\\.|[^\[\]\\\n])*\])\(([^)\n]+)\)")
WIKI_LINK_RE = re.compile(r"(!?\[\[)([^\]|\n]+)(\|[^\]]+)?(\]\])")
NORM_TITLE_RE = re.compile(r"[\s\-—·•:：、，,。.()（）\[\]【】《》'\"“”]+")


def _norm_topic(text: str) -> str:
    s = strip_known_prefix(str(text or "").strip(), ("知识点-", "讲解-", "总结-"))
    s = re.sub(r"[（(][^()（）]{2,32}[)）]\s*$", "", s)
    return NORM_TITLE_RE.sub("", s).lower()


def _slug_source_id(book_title: str, explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "-", explicit.strip()).strip("-")
    h = hashlib.sha256(book_title.encode("utf-8")).hexdigest()[:10]
    base = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "-", book_title).strip("-")[:32] or "cardification"
    return f"cardify-{base}-{h}"


def _stable_global_id(prefix: str, source_id: str, local_id: str) -> str:
    digest = hashlib.sha256(f"{source_id}:{local_id}".encode("utf-8")).hexdigest()[:14]
    return f"{prefix}{digest}"


def _split_frontmatter(text: str) -> tuple[str | None, str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end() :]


def _suffix_rel(rel_path: str, short_label: str) -> str:
    p = Path(rel_path)
    tag = f"（{short_label}）"
    if p.stem.endswith(tag):
        return rel_path
    return (p.parent / f"{p.stem}{tag}{p.suffix}").as_posix()


def _rewrite_frontmatter_fields(
    fm_text: str | None,
    *,
    new_id: str | None = None,
    new_kind: str | None = None,
    new_knowledge_number: int | None = None,
    drop_knowledge_number: bool = False,
    new_answer_ids: list[str] | None = None,
    new_question_id: str | None = None,
    extra_fields: dict[str, Any] | None = None,
    rel_remap: dict[str, str] | None = None,
) -> str:
    if fm_text is None:
        return ""
    lines = fm_text.splitlines()
    out_lines: list[str] = []
    seen_id = False
    seen_kind = False
    seen_knum = False
    seen_extras: set[str] = set()
    remap = rel_remap or {}
    extras = extra_fields or {}

    for line in lines:
        if new_id is not None and re.match(r"^id\s*:", line):
            out_lines.append(f'id: "{new_id}"')
            seen_id = True
            continue
        if new_kind is not None and re.match(r"^kind\s*:", line):
            out_lines.append(f'kind: "{new_kind}"')
            seen_kind = True
            continue
        if drop_knowledge_number and re.match(r"^knowledge_number\s*:", line):
            continue
        if new_knowledge_number is not None and re.match(r"^knowledge_number\s*:", line):
            out_lines.append(f"knowledge_number: {new_knowledge_number}")
            seen_knum = True
            continue
        if new_answer_ids is not None and re.match(r"^answer_ids\s*:", line):
            out_lines.append(f"answer_ids: {json.dumps(new_answer_ids, ensure_ascii=False)}")
            continue
        if new_question_id is not None and re.match(r"^question_id\s*:", line):
            out_lines.append(f'question_id: "{new_question_id}"')
            continue

        matched_extra = None
        for ek in extras:
            if re.match(rf"^{re.escape(ek)}\s*:", line):
                matched_extra = ek
                break
        if matched_extra is not None:
            val = extras[matched_extra]
            out_lines.append(f"{matched_extra}: {json.dumps(val, ensure_ascii=False)}")
            seen_extras.add(matched_extra)
            continue

        out_lines.append(remap_wikilinks(line, remap))

    if new_id is not None and not seen_id:
        out_lines.insert(0, f'id: "{new_id}"')
    if new_kind is not None and not seen_kind:
        out_lines.insert(1, f'kind: "{new_kind}"')
    if new_knowledge_number is not None and not seen_knum and not drop_knowledge_number:
        out_lines.append(f"knowledge_number: {new_knowledge_number}")
    for ek, val in extras.items():
        if ek not in seen_extras and val is not None:
            out_lines.append(f"{ek}: {json.dumps(val, ensure_ascii=False)}")

    return "---\n" + "\n".join(out_lines) + "\n---\n"


def _rewrite_markdown_links(
    body: str,
    *,
    src_rel: str,
    dst_rel: str,
    rel_remap: dict[str, str],
) -> str:
    src_parent = Path(src_rel).parent
    dst_parent = Path(dst_rel).parent

    def _resolve_target(raw_target: str) -> str:
        if raw_target.startswith(("http://", "https://", "#", "mailto:")):
            return raw_target
        anchor = ""
        path_part = raw_target
        if "#" in raw_target:
            path_part, anchor = raw_target.split("#", 1)
            anchor = "#" + anchor
        decoded = unquote(path_part)
        if not decoded:
            return raw_target
        candidate = (src_parent / decoded).as_posix()
        norm = os.path.normpath(candidate).replace("\\", "/")
        if norm in rel_remap:
            target_dst = rel_remap[norm]
            new_rel = os.path.relpath(
                target_dst, dst_parent.as_posix() if dst_parent.as_posix() != "." else "."
            ).replace("\\", "/")
            return quote(new_rel, safe="/.-_~()（）【】") + anchor if " " in new_rel else new_rel + anchor
        return raw_target

    def _md_sub(m: re.Match[str]) -> str:
        prefix, target = m.group(1), m.group(2)
        return f"{prefix}({_resolve_target(target)})"

    def _wiki_sub(m: re.Match[str]) -> str:
        open_b, target, alias, close_b = m.group(1), m.group(2), m.group(3) or "", m.group(4)
        clean = target.strip()
        if clean in rel_remap:
            return f"{open_b}{rel_remap[clean]}{alias}{close_b}"
        return m.group(0)

    step1 = MD_LINK_RE.sub(_md_sub, body)
    return WIKI_LINK_RE.sub(_wiki_sub, step1)


def _strip_link_targets_for_verbatim_check(text: str) -> str:
    s = MD_LINK_RE.sub(r"\1(<LINK>)", text)
    s = WIKI_LINK_RE.sub(lambda m: f"{m.group(1)}<WIKI>{m.group(3) or ''}{m.group(4)}", s)
    return s


class CardificationImport:
    def __init__(
        self,
        vault: Path,
        book_dir: Path,
        *,
        output: str = "Mathmap",
        source_id: str | None = None,
        alignment_review: Path | dict[str, Any] | None = None,
    ) -> None:
        self.vault = Path(vault).expanduser().resolve()
        self.book_dir = Path(book_dir).expanduser().resolve()
        self.output = content_directory(self.vault, output)
        self.mm = self.vault / self.output
        self.state_dir_name = linker_state_dir_name(self.vault, self.output)
        self.state_dir = self.mm / self.state_dir_name
        self.exp_dir = explanatory_knowledge_dir(self.vault, self.output)
        self.sum_dir = summary_knowledge_dir(self.vault, self.output)
        self.var_dir = multi_source_explanation_dir(self.vault, self.output)
        self.explicit_source_id = source_id
        self.alignment_review_input = alignment_review

    def _load_alignment_review(self, source_id, manifest, role, package_hash) -> dict[str, dict[str, Any]]:
        data: dict[str, Any] | None = None
        if isinstance(self.alignment_review_input, dict):
            data = self.alignment_review_input
        elif isinstance(self.alignment_review_input, Path):
            data = json.loads(self.alignment_review_input.read_text(encoding="utf-8"))
        elif source_id:
            prev_src = self.state_dir / "sources" / f"{source_id}.json"
            if prev_src.is_file():
                try:
                    sdata = json.loads(prev_src.read_text(encoding="utf-8"))
                    saved = sdata.get("alignment_review")
                    if isinstance(saved, dict):
                        data = saved
                except Exception:
                    pass
        if role == "summary" and any(is_knowledge(c) for c in manifest["cards"]):
            return reviewed_summaries(data, manifest, self.mm, self.exp_dir, package_hash)
        out: dict[str, dict[str, Any]] = {}
        if isinstance(data, dict):
            for entry in data.get("entries") or []:
                if isinstance(entry, dict) and entry.get("local_id"):
                    out[str(entry["local_id"])] = entry
        return out

    def _load_and_validate_package(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        errors: list[dict[str, Any]] = []
        manifest_path = self.book_dir / "_cardification" / "cardification-manifest.json"
        if not manifest_path.is_file():
            errors.append({"code": "missing_cardification_manifest", "path": str(manifest_path)})
            return {}, errors

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        allow_canvas = bool((manifest.get("book_profile") or {}).get("allow_canvas", False))
        if not allow_canvas:
            disk_canvases = sorted(str(p) for p in self.book_dir.rglob("*.canvas") if p.is_file())
            if disk_canvases:
                errors.append({"code": "zero_canvas_violation", "paths": disk_canvases[:10]})

        from validate_cards import validate_book_dir

        audit = validate_book_dir(self.book_dir, write_report=False)
        if audit.get("status") != "passed":
            errors.append({"code": "cardification_validation_failed", "errors": audit.get("errors", [])[:10]})

        return manifest, errors

    def _existing_file_owner(self, rel_dst: str, prov: dict[str, Any]) -> str | None:
        files_map = prov.get("files") or {}
        entry = files_map.get(f"{self.output}/{rel_dst}")
        if isinstance(entry, dict):
            return entry.get("source_id")
        return None

    def _scan_existing_questions(self, source_id: str, prov: dict[str, Any]) -> dict[str, tuple[str, str]]:
        """Map normalized question_fingerprint -> (global_qid, rel_path) for questions NOT solely owned by this source."""
        out: dict[str, tuple[str, str]] = {}
        q_dir = self.mm / "习题"
        if not q_dir.is_dir():
            return out
        for p in sorted(q_dir.glob("Q*.md")):
            rel = p.relative_to(self.mm).as_posix()
            owner = self._existing_file_owner(rel, prov)
            if owner == source_id:
                continue
            raw = p.read_text(encoding="utf-8", errors="ignore")
            _, body = _split_frontmatter(raw)
            ym = get_yaml_map(raw)
            qid = str(ym.get("id") or p.stem).strip()
            fp = question_fingerprint(body.strip())
            if fp and fp not in out:
                out[fp] = (qid, rel)
        return out

    def _plan(self) -> dict[str, Any]:
        manifest, errors = self._load_and_validate_package()
        if not errors:
            book_title = str(manifest.get("book_title") or self.book_dir.name)
            source_id = _slug_source_id(book_title, self.explicit_source_id)
            try:
                knowledge_role = _effective_knowledge_role(manifest)
                package_hash = package_sha256(self.book_dir)
                align_map = self._load_alignment_review(source_id, manifest, knowledge_role, package_hash)
            except (OSError, ValueError) as exc:
                errors.append({"code": "invalid_alignment_review", "detail": str(exc)})
        if errors:
            return {
                "schema_version": "mathmap-linker-cardification-result/v1",
                "source_format": SOURCE_FORMAT,
                "body_immutability_policy": VERBATIM_POLICY,
                "canvas_generated": False,
                "canvas_included": False,
                "applied": False,
                "errors": errors,
                "conflicts": [],
                "changes": [],
                "summary": {"create": 0, "update": 0, "unchanged": 0},
            }

        source_label = str(manifest.get("source_label") or book_title)
        short_label = str(manifest.get("source_short_label") or "").strip() or make_source_short_label(
            source_label, book_title
        )
        subject_code = str(manifest.get("subject_code") or DEFAULT_SUBJECT)

        kp_ledger_path = self.state_dir / "knowledge-number-ledger.json"
        if not kp_ledger_path.is_file() and (self.mm / KP_LEDGER).is_file():
            kp_ledger_path = self.mm / KP_LEDGER
        ex_ledger_path = self.state_dir / "exercise-number-ledger.json"
        if not ex_ledger_path.is_file() and (self.mm / EXERCISE_LEDGER).is_file():
            ex_ledger_path = self.mm / EXERCISE_LEDGER

        kp_ledger = json.loads(json.dumps(load_json(kp_ledger_path, {"version": 1, "next_number": 1, "assignments": {}})))
        ex_ledger = json.loads(json.dumps(load_json(ex_ledger_path, empty_exercise_ledger())))
        validate_ledger(kp_ledger)
        validate_exercise_ledger(ex_ledger)

        prov_path = self.state_dir / PROVENANCE_NAME
        prov = load_json(prov_path, default_provenance())
        existing_q_by_fp = self._scan_existing_questions(source_id, prov)

        gaps_path = self.state_dir / "pending-knowledge-gaps.json"
        existing_gaps_data = json.loads(json.dumps(load_json(gaps_path, {"version": 1, "gaps": []})))
        pending_gaps: list[dict[str, Any]] = list(existing_gaps_data.get("gaps") or [])

        cards: list[dict[str, Any]] = list(manifest.get("cards") or [])
        local_to_global_id: dict[str, str] = {}
        rel_remap: dict[str, str] = {}
        card_plans: list[dict[str, Any]] = []
        deferred_local_ids: set[str] = set()
        deferred_titles: dict[str, str] = {}
        stub_k_creations: dict[str, dict[str, Any]] = {}  # stub_rel -> metadata
        target_k_projections: dict[str, dict[str, set[str]]] = {}  # target_k_rel -> {yaml_key: {wiki_links}}
        reused_questions: dict[str, dict[str, Any]] = {}  # existing_q_rel -> {qid, new_aids, source_label}
        new_canonical_k_titles: list[tuple[str, str, str]] = []  # (norm_topic, title, dst_rel)

        # Pass 1: Deterministic global ID allocation & zero-overwrite target path routing
        ordered_cards = sorted(
            cards, key=lambda c: 0 if c.get("kind") == "question" else (1 if c.get("kind") == "answer" else 2)
        )
        q_local_to_global: dict[str, str] = {}

        direct_only = _summary_policy.enabled(self.vault)
        pending_ids = []
        for card in ordered_cards:
            if direct_only and card.get("kind") == "focus":
                errors.append({"code": "retired_focus", "path": card["rel_path"]})
                continue
            local_id = str(card["id"])
            kind = str(card["kind"])
            src_rel = str(card["rel_path"]).replace("\\", "/")
            title = str(card.get("title") or Path(src_rel).stem)
            identity = f"{source_id}:{local_id}"
            src_file = self.book_dir / src_rel
            raw_text = src_file.read_text(encoding="utf-8") if src_file.is_file() else ""
            fm_text, body = _split_frontmatter(raw_text)
            body_clean = body.strip()

            is_knowledge_card = is_knowledge(card)

            if kind == "question":
                qfp = str(card.get("question_fingerprint") or question_fingerprint(body_clean))
                if qfp in existing_q_by_fp:
                    gid, existing_q_rel = existing_q_by_fp[qfp]
                    q_local_to_global[local_id] = gid
                    local_to_global_id[local_id] = gid
                    rel_remap[src_rel] = existing_q_rel
                    reused_questions.setdefault(
                        existing_q_rel,
                        {"qid": gid, "new_aids": [], "source_label": source_label},
                    )
                    card_plans.append(
                        {
                            "card": card,
                            "local_id": local_id,
                            "global_id": gid,
                            "knowledge_number": None,
                            "src_rel": src_rel,
                            "dst_rel": existing_q_rel,
                            "mode": "reuse_question",
                        }
                    )
                    continue
                gid = reserve_exercise_id(ex_ledger, "question", identity, subject=subject_code)
                q_local_to_global[local_id] = gid
                dst_rel = f"习题/{gid}.md"
                local_to_global_id[local_id] = gid
                rel_remap[src_rel] = dst_rel
                card_plans.append(
                    {
                        "card": card,
                        "local_id": local_id,
                        "global_id": gid,
                        "knowledge_number": None,
                        "src_rel": src_rel,
                        "dst_rel": dst_rel,
                        "mode": "write",
                    }
                )

            elif kind == "answer":
                m_qid = re.search(r'^question_id\s*:\s*"?([^"\n]+)"?', fm_text or "", re.M)
                local_qid = m_qid.group(1).strip() if m_qid else ""
                global_qid = q_local_to_global.get(local_qid)
                if global_qid:
                    gid = reserve_bound_answer_id(ex_ledger, global_qid, identity, subject=subject_code)
                else:
                    gid = reserve_exercise_id(ex_ledger, "answer", identity, subject=subject_code)
                dst_rel = f"习题/解析/{gid}.md"
                local_to_global_id[local_id] = gid
                rel_remap[src_rel] = dst_rel
                # If attached to a reused question, register this answer to be appended onto the canonical Q
                for rq_rel, rq_info in reused_questions.items():
                    if rq_info["qid"] == global_qid and gid not in rq_info["new_aids"]:
                        rq_info["new_aids"].append(gid)
                card_plans.append(
                    {
                        "card": card,
                        "local_id": local_id,
                        "global_id": gid,
                        "knowledge_number": None,
                        "src_rel": src_rel,
                        "dst_rel": dst_rel,
                        "mode": "write",
                    }
                )

            elif is_knowledge_card and knowledge_role == "summary":
                rev = align_map.get(local_id) or {}
                decision = str(rev.get("decision") or "").strip()
                disposition = str(rev.get("disposition") or "").strip()
                targets = [str(t).removeprefix(f"{self.output}/") for t in (rev.get("targets") or []) if str(t).strip()]

                pending_link = direct_only and decision != "MATCHED"
                if direct_only:
                    pending_gaps = [g for g in pending_gaps if (g.get("source_id"), g.get("local_id")) != (source_id, local_id)]
                if pending_link:
                    targets = []
                    pending_ids.append(local_id)
                    decision = disposition = "DEFER_HOLD_OUT"
                    rev.update(decision=decision, disposition=decision, targets=[], reason="等待直接讲解并复核")
                if not direct_only and (decision == "DEFER_HOLD_OUT" or disposition == "DEFER_HOLD_OUT"):
                    deferred_local_ids.add(local_id)
                    deferred_titles[src_rel] = title
                    gap_entry = {
                        "source_id": source_id,
                        "source_label": source_label,
                        "local_id": local_id,
                        "summary_title": title,
                        "missing_topic": str(rev.get("missing_topic") or title),
                        "disposition": "DEFER_HOLD_OUT",
                        "reason": str(rev.get("reason") or "等待对应讲解性知识点入库"),
                    }
                    # Idempotent upsert into pending_gaps
                    pending_gaps = [
                        g for g in pending_gaps if not (g.get("source_id") == source_id and g.get("local_id") == local_id)
                    ]
                    pending_gaps.append(gap_entry)
                    continue

                clean_t = sanitize_filename(strip_known_prefix(title, ("总结-", "知识点-", "讲解-")), max_len=72)
                suffix = "" if direct_only else f"（{short_label}）"
                dst_rel = f"{self.sum_dir}/总结-{clean_t}{suffix}.md"
                if direct_only and dst_rel in rel_remap.values():
                    errors.append({"code": "duplicate_summary_title", "path": dst_rel})
                    continue
                gid = _stable_global_id("S", source_id, local_id)

                extra_fields: dict[str, Any] = {"来源": [source_label], "knowledge_role": "summary"}
                if pending_link:
                    extra_fields["link_status"] = "pending"
                    pending_gaps.append(dict(source_id=source_id, source_label=source_label, local_id=local_id,
                                             summary_id=gid, summary_title=title, summary_path=dst_rel,
                                             missing_topic=title, disposition=decision, reason=rev["reason"]))
                proj_key = "来源总结"
                if decision == "CREATE_STUB_K" or disposition == "CREATE_STUB_K":
                    stub_rel = stub_path(rev, title, self.exp_dir)
                    stub_title = Path(stub_rel).stem.removeprefix("知识点-")
                    stub_gid = _stable_global_id("K", f"stub:{stub_title}", stub_title)
                    if (self.mm / stub_rel).is_file():
                        existing = get_yaml_map((self.mm / stub_rel).read_text(encoding="utf-8"))
                        if existing.get("id") != stub_gid or existing.get("status") != "stub-awaiting-explanation":
                            errors.append({"code": "stub_collides_with_existing_knowledge", "path": stub_rel})
                            continue
                    if stub_rel not in stub_k_creations and not (self.mm / stub_rel).is_file():
                        stub_knum = reserve_number(kp_ledger, stub_gid)
                        stub_k_creations[stub_rel] = {
                            "id": stub_gid,
                            "title": stub_title,
                            "knowledge_number": stub_knum,
                            "learning_objective": str(
                                rev.get("stub_learning_objective") or f"待补充讲解：{stub_title}。"
                            ),
                            "prerequisites": list(rev.get("stub_prerequisites") or []),
                        }
                    targets = [stub_rel]
                    extra_fields["summarizes"] = [f"[[{self.output}/{stub_rel}]]"]
                elif decision == "ATTACH_PARENT_K" or disposition == "ATTACH_PARENT_K":
                    proj_key = "来源总结（拓展）"
                    if targets:
                        extra_fields["summarizes_extension"] = [f"[[{self.output}/{t}]]" for t in targets]
                elif targets:
                    extra_fields["summarizes"] = [f"[[{self.output}/{t}]]" for t in targets]

                for t_rel in targets:
                    target_k_projections.setdefault(t_rel, {}).setdefault(proj_key, set()).add(
                        f"[[{self.output}/{dst_rel}]]"
                    )

                local_to_global_id[local_id] = gid
                rel_remap[src_rel] = dst_rel
                card_plans.append(
                    {
                        "card": card,
                        "local_id": local_id,
                        "global_id": gid,
                        "new_kind": "summary_knowledge",
                        "knowledge_number": None,
                        "drop_knowledge_number": True,
                        "extra_fields": extra_fields,
                        "src_rel": src_rel,
                        "dst_rel": dst_rel,
                        "mode": "write",
                    }
                )

            elif is_knowledge_card:
                # Explanatory knowledge card
                rev = align_map.get(local_id) or {}
                decision = str(rev.get("decision") or "").strip()
                targets = [str(t).removeprefix(f"{self.output}/") for t in (rev.get("targets") or []) if str(t).strip()]
                clean_t = sanitize_filename(strip_known_prefix(title, ("知识点-", "讲解-", "总结-")), max_len=72)
                canonical_rel = f"{self.exp_dir}/知识点-{clean_t}.md"
                existing_owner = self._existing_file_owner(canonical_rel, prov)
                collides_other = (self.mm / canonical_rel).is_file() and existing_owner != source_id

                if decision == "EXISTING_K_NEW_EXPLANATION" or collides_other:
                    target_k_rel = targets[0] if targets else canonical_rel
                    dst_rel = f"{self.var_dir}/讲解-{clean_t}（{short_label}）.md"
                    gid = _stable_global_id("E", source_id, local_id)
                    extra_fields = {
                        "explains": [f"[[{self.output}/{target_k_rel}]]"],
                        "来源": [source_label],
                    }
                    if rev.get("focus"):
                        extra_fields["focus"] = str(rev["focus"])
                    target_k_projections.setdefault(target_k_rel, {}).setdefault("来源讲解", set()).add(
                        f"[[{self.output}/{dst_rel}]]"
                    )
                    local_to_global_id[local_id] = gid
                    rel_remap[src_rel] = dst_rel
                    card_plans.append(
                        {
                            "card": card,
                            "local_id": local_id,
                            "global_id": gid,
                            "new_kind": "source_explanation",
                            "knowledge_number": None,
                            "drop_knowledge_number": True,
                            "extra_fields": extra_fields,
                            "src_rel": src_rel,
                            "dst_rel": dst_rel,
                            "mode": "write",
                        }
                    )
                else:
                    gid = _stable_global_id("K", source_id, local_id)
                    knum = reserve_number(kp_ledger, gid)
                    dst_rel = canonical_rel
                    local_to_global_id[local_id] = gid
                    rel_remap[src_rel] = dst_rel
                    new_canonical_k_titles.append((_norm_topic(clean_t), clean_t, dst_rel))
                    card_plans.append(
                        {
                            "card": card,
                            "local_id": local_id,
                            "global_id": gid,
                            "knowledge_number": knum,
                            "extra_fields": {"knowledge_role": "explanatory"},
                            "src_rel": src_rel,
                            "dst_rel": dst_rel,
                            "mode": "write",
                        }
                    )

            else:
                # Auxiliary / dependent card: never silently overwrite another source's note
                pfx = id_prefix_for_kind(kind, src_rel)
                gid = _stable_global_id(pfx, source_id, local_id)
                dst_rel = src_rel
                existing_abs = self.mm / dst_rel
                existing_owner = self._existing_file_owner(dst_rel, prov)
                if existing_abs.is_file() and existing_owner != source_id:
                    _, existing_body = _split_frontmatter(existing_abs.read_text(encoding="utf-8", errors="ignore"))
                    if existing_body.strip() == body_clean:
                        # Exact same content already in vault -> reuse without overwrite
                        gid = get_yaml_map(existing_abs.read_text(encoding="utf-8")).get("id") or gid
                        local_to_global_id[local_id] = gid
                        rel_remap[src_rel] = dst_rel
                        card_plans.append(
                            {
                                "card": card,
                                "local_id": local_id,
                                "global_id": gid,
                                "knowledge_number": None,
                                "src_rel": src_rel,
                                "dst_rel": dst_rel,
                                "mode": "reuse_exact",
                            }
                        )
                        continue
                    dst_rel = _suffix_rel(src_rel, short_label)

                local_to_global_id[local_id] = gid
                rel_remap[src_rel] = dst_rel
                card_plans.append(
                    {
                        "card": card,
                        "local_id": local_id,
                        "global_id": gid,
                        "knowledge_number": None,
                        "src_rel": src_rel,
                        "dst_rel": dst_rel,
                        "mode": "write",
                    }
                )

        # Reject collisions before the write dictionary can silently drop a source card.
        destinations = set()
        for item in card_plans:
            if item["mode"] != "write":
                continue
            dest = item["dst_rel"]
            if dest in destinations:
                errors.append({"code": "duplicate_card_destination", "path": dest})
            destinations.add(dest)

        # Pass 2: Build target bytes with strict verbatim prose guard & attachments
        planned_writes: dict[str, bytes] = {}
        verbatim_violations: list[dict[str, Any]] = []
        units_record: dict[str, dict[str, Any]] = {}

        # 2a. Materialize any approved CREATE_STUB_K notes
        for stub_rel, sinfo in stub_k_creations.items():
            stub_lines = [
                "---",
                f'id: "{sinfo["id"]}"',
                'kind: "knowledge"',
                f'title: "{sinfo["title"]}"',
                f'knowledge_number: {sinfo["knowledge_number"]}',
                'knowledge_role: "explanatory"',
                'status: "stub-awaiting-explanation"',
                f'learning_objective: {json.dumps(sinfo["learning_objective"], ensure_ascii=False)}',
            ]
            if sinfo["prerequisites"]:
                stub_lines.append(f'先修知识: {json.dumps(sinfo["prerequisites"], ensure_ascii=False)}')
            stub_lines.extend(["---", "", f"（待正式教材补充讲解：{sinfo['title']}）", ""])
            planned_writes[stub_rel] = "\n".join(stub_lines).encode("utf-8")

        # 2b. Materialize cards
        for item in card_plans:
            card = item["card"]
            src_rel = item["src_rel"]
            dst_rel = item["dst_rel"]
            mode = item["mode"]
            units_record[item["local_id"]] = {
                "global_id": item["global_id"],
                "kind": item.get("new_kind") or card["kind"],
                "title": card["title"],
                "destination": dst_rel,
                "mode": mode,
            }
            if mode in {"reuse_question", "reuse_exact"}:
                continue

            src_path = self.book_dir / src_rel
            raw_text = src_path.read_text(encoding="utf-8")
            fm_text, body = _split_frontmatter(raw_text)

            new_answer_ids: list[str] | None = None
            new_question_id: str | None = None
            if card["kind"] == "question":
                m_ans = re.search(r"^answer_ids\s*:\s*(\[.*\])", fm_text or "", re.M)
                if m_ans:
                    try:
                        orig_aids = json.loads(m_ans.group(1))
                        new_answer_ids = [local_to_global_id.get(a, a) for a in orig_aids]
                    except Exception:
                        new_answer_ids = None
            elif card["kind"] == "answer":
                m_qid = re.search(r'^question_id\s*:\s*"?([^"\n]+)"?', fm_text or "", re.M)
                if m_qid:
                    orig_q = m_qid.group(1).strip()
                    new_question_id = local_to_global_id.get(orig_q, orig_q)

            # A v2 question can reference local LK/LS identifiers as well as Wiki links.
            fields = get_yaml_map(raw_text)
            updates = dict(item.get("extra_fields") or {})
            if isinstance(fields.get("knowledge_points"), list):
                ids = fields["knowledge_points"]
                unresolved = [k for k in ids if k not in local_to_global_id and str(k).startswith("L")]
                if unresolved:
                    errors.append({"code": "unresolved_local_knowledge", "path": src_rel, "ids": unresolved})
                updates["knowledge_points"] = [local_to_global_id.get(k, k) for k in ids]
            if fields.get("knowledge_id") in local_to_global_id:
                updates["knowledge_id"] = local_to_global_id[fields["knowledge_id"]]
            if item.get("new_kind") == "summary_knowledge":
                # Only reviewed, vault-relative relations may survive.
                fm_text, _ = _split_frontmatter(update_frontmatter_keys(
                    raw_text, {}, remove_keys={"summarizes", "summarizes_extension", "link_status"}))
            decoded = unquote(raw_text) if deferred_titles else ""
            if any(r in decoded for r in deferred_titles):
                errors.append({"code": "referenced_deferred_summary", "path": src_rel})
            new_fm = _rewrite_frontmatter_fields(
                fm_text,
                new_id=item["global_id"],
                new_kind=item.get("new_kind"),
                new_knowledge_number=item["knowledge_number"],
                drop_knowledge_number=bool(item.get("drop_knowledge_number")),
                new_answer_ids=new_answer_ids,
                new_question_id=new_question_id,
                extra_fields=updates,
                rel_remap=rel_remap,
            )
            new_body = _rewrite_markdown_links(body, src_rel=src_rel, dst_rel=dst_rel, rel_remap=rel_remap)
            if _strip_link_targets_for_verbatim_check(body) != _strip_link_targets_for_verbatim_check(new_body):
                verbatim_violations.append({"card_id": item["local_id"], "src_rel": src_rel})
            planned_writes[dst_rel] = (new_fm + new_body).encode("utf-8")

            # Collect container SHA-256 attachments referenced in card body
            src_dir = src_path.parent
            dst_dir = Path(dst_rel).parent
            for m in MD_LINK_RE.finditer(body):
                target = unquote(m.group(2).split("#", 1)[0])
                if "attachments/" in target:
                    att_src = (src_dir / target).resolve()
                    if att_src.is_file():
                        att_dst_rel = os.path.normpath((dst_dir / target).as_posix()).replace("\\", "/")
                        planned_writes[att_dst_rel] = att_src.read_bytes()

        # 2c. Update reused canonical Q files to append new bound answers & source (idempotently)
        for rq_rel, rq_info in reused_questions.items():
            if not rq_info["new_aids"]:
                continue
            q_abs = self.mm / rq_rel
            if not q_abs.is_file():
                continue
            q_raw = q_abs.read_text(encoding="utf-8")
            ym = get_yaml_map(q_raw)
            cur_aids = list(ym.get("answer_ids") or []) if isinstance(ym.get("answer_ids"), list) else []
            cur_srcs = list(ym.get("来源") or []) if isinstance(ym.get("来源"), list) else []
            changed_q = False
            for aid in rq_info["new_aids"]:
                if aid not in cur_aids:
                    cur_aids.append(aid)
                    changed_q = True
            if rq_info["source_label"] not in cur_srcs:
                cur_srcs.append(rq_info["source_label"])
                changed_q = True
            updated_q = update_frontmatter_keys(q_raw, {"answer_ids": cur_aids, "来源": cur_srcs}) if changed_q else q_raw
            for aid in rq_info["new_aids"]:
                embed = f"![](解析/{aid}.md)"
                if embed not in updated_q:
                    updated_q = updated_q.rstrip() + f"\n\n{embed}\n"
            if updated_q != q_raw:
                planned_writes[rq_rel] = updated_q.encode("utf-8")

        # 2d. Project `来源讲解` / `来源总结` / `来源总结（拓展）` onto canonical K YAML frontmatter
        for target_k_rel, fields_map in target_k_projections.items():
            if target_k_rel in planned_writes:
                k_raw = planned_writes[target_k_rel].decode("utf-8")
            elif (self.mm / target_k_rel).is_file():
                k_raw = (self.mm / target_k_rel).read_text(encoding="utf-8")
            else:
                continue
            ym = get_yaml_map(k_raw)
            updates: dict[str, Any] = {}
            for ykey, new_links in fields_map.items():
                cur = list(ym.get(ykey) or []) if isinstance(ym.get(ykey), list) else []
                merged = sorted(set(cur) | set(new_links))
                if merged != cur:
                    updates[ykey] = merged
            if updates:
                planned_writes[target_k_rel] = update_frontmatter_keys(k_raw, updates).encode("utf-8")

        # Pass 3: Import formal textbook structure (`知识串联/`, `题型/`, `组织层/<system>.md`) when present,
        # otherwise import flat root book-order master markdown into `组织层/<book_index_file>`.
        book_index_file = str(manifest.get("book_index_file") or f"{book_title}.md")
        tb_struct = manifest.get("textbook_structure")
        local_to_global_paths: dict[str, str] = {
            src_r: f"{self.output}/{dst_r}" for src_r, dst_r in rel_remap.items()
        }
        active_lessons: list[dict[str, str]] = []
        eligible_lesson_set = set(str(p) for p in ((tb_struct or {}).get("eligible_lesson_files") or []))
        canvas_reg_data = load_json(self.state_dir / "source-canvas-registry.json", {})
        if isinstance(tb_struct, dict) and tb_struct.get("organization_file"):
            org_rel = str(tb_struct["organization_file"])
            org_files_to_import: list[str] = []
            org_files_to_import.extend(str(p) for p in (tb_struct.get("lesson_files") or []))
            org_files_to_import.extend(str(p) for p in (tb_struct.get("exercise_group_files") or []))
            org_files_to_import.append(org_rel)
            for orel in org_files_to_import:
                src_org = self.book_dir / orel
                if not src_org.is_file():
                    continue
                raw_org = src_org.read_text(encoding="utf-8")
                org_fm, org_body = _split_frontmatter(raw_org)
                # Strip package-local `canvas:` during atom import; preserve already-migrated vault `canvas:` for idempotency
                existing_org_abs = self.mm / orel
                preserved_canvas: list[str] | None = None
                if existing_org_abs.is_file() and (canvas_reg_data.get("sources") or {}).get(source_id):
                    ex_ym = get_yaml_map(existing_org_abs.read_text(encoding="utf-8", errors="ignore"))
                    if ex_ym.get("canvas"):
                        preserved_canvas = ex_ym["canvas"] if isinstance(ex_ym["canvas"], list) else [ex_ym["canvas"]]
                if orel.startswith("知识串联/") and org_fm:
                    org_fm, _ = _split_frontmatter(
                        update_frontmatter_keys(raw_org, {}, remove_keys={"canvas"})
                    )
                extra_org: dict[str, Any] = {}
                if orel.startswith("知识串联/") and uses_lesson_canvas(self.vault, self.output):
                    local_ids = get_yaml_map(raw_org).get("knowledge_local_ids", [])
                    if local_ids:
                        extra_org["knowledge_ids"] = [local_to_global_id[k] for k in local_ids if k in local_to_global_id]
                if preserved_canvas:
                    extra_org["canvas"] = preserved_canvas
                new_org_fm = _rewrite_frontmatter_fields(org_fm, extra_fields=extra_org, rel_remap=rel_remap)
                if deferred_titles:
                    def held_out_org(match):
                        key = unquote(match.group(2).split("#", 1)[0])
                        return f"〔暂缓入库：{deferred_titles[key]}〕" if key in deferred_titles else match.group(0)

                    org_body = WIKI_LINK_RE.sub(held_out_org, MD_LINK_RE.sub(held_out_org, org_body))
                new_org_body = _rewrite_markdown_links(org_body, src_rel=orel, dst_rel=orel, rel_remap=rel_remap)
                destinations.add(orel)
                org_bytes = (new_org_fm + new_org_body).encode("utf-8")
                planned_writes[orel] = org_bytes
                local_to_global_paths[orel] = f"{self.output}/{orel}"
                if orel.startswith("知识串联/") and (orel in eligible_lesson_set or (not eligible_lesson_set and "canvas_eligible: false" not in raw_org)):
                    org_ym = get_yaml_map(raw_org)
                    if org_ym.get("organizer_role") == "lesson-unit" and org_ym.get("canvas_eligible") is not False and org_ym.get("presentation") != "whole-source":
                        active_lessons.append({"path": f"{self.output}/{orel}", "sha256": sha256_bytes(org_bytes)})
            book_index_destination = org_rel
        else:
            src_index = self.book_dir / book_index_file
            if src_index.is_file():
                raw_idx = src_index.read_text(encoding="utf-8")
                idx_fm, idx_body = _split_frontmatter(raw_idx)
                dst_idx_rel = f"组织层/{book_index_file}"
                new_idx_fm = _rewrite_frontmatter_fields(idx_fm, rel_remap=rel_remap)
                if deferred_titles:
                    # Keep the reading position, without embedding a note that was held out.
                    def held_out(match):
                        key = unquote(match.group(2).split("#", 1)[0])
                        return f"〔暂缓入库：{deferred_titles[key]}〕" if key in deferred_titles else match.group(0)

                    idx_body = WIKI_LINK_RE.sub(held_out, MD_LINK_RE.sub(held_out, idx_body))
                new_idx_body = _rewrite_markdown_links(idx_body, src_rel=book_index_file, dst_rel=dst_idx_rel, rel_remap=rel_remap)
                destinations.add(dst_idx_rel)
                planned_writes[dst_idx_rel] = (new_idx_fm + new_idx_body).encode("utf-8")
            book_index_destination = f"组织层/{book_index_file}"

        # Materialize globalized concept-ownership and article-reviews for Canvas/Curator
        ownership_records: dict[str, dict[str, Any]] = {}
        article_reviews_in = manifest.get("article_reviews") or {}
        if isinstance(article_reviews_in, dict):
            for local_kid, arev in article_reviews_in.items():
                if not isinstance(arev, dict) or local_kid not in local_to_global_id:
                    continue
                global_kid = local_to_global_id[local_kid]
                global_k_rel = rel_remap.get(str(arev.get("path") or ""), str(arev.get("path") or ""))
                mapped_concepts: list[dict[str, Any]] = []
                for c_item in arev.get("concepts") or []:
                    if not isinstance(c_item, dict):
                        continue
                    lc_id = str(c_item.get("id") or "")
                    lc_path = str(c_item.get("path") or "")
                    gc_id = local_to_global_id.get(lc_id, lc_id)
                    gc_rel = rel_remap.get(lc_path, lc_path)
                    mapped_concepts.append(
                        {
                            "id": gc_id,
                            "subtype": c_item.get("subtype"),
                            "title": c_item.get("title"),
                            "path": f"{self.output}/{gc_rel}" if gc_rel and not gc_rel.startswith(f"{self.output}/") else gc_rel,
                        }
                    )
                mapped_focus = None
                f_item = arev.get("focus")
                if isinstance(f_item, dict) and f_item.get("path"):
                    lf_id = str(f_item.get("id") or "")
                    lf_path = str(f_item.get("path") or "")
                    gf_id = local_to_global_id.get(lf_id, lf_id)
                    gf_rel = rel_remap.get(lf_path, lf_path)
                    mapped_focus = {
                        "id": gf_id,
                        "title": f_item.get("title"),
                        "path": f"{self.output}/{gf_rel}" if gf_rel and not gf_rel.startswith(f"{self.output}/") else gf_rel,
                    }
                co_payload: dict[str, Any] = {"knowledge_id": global_kid, "concepts": mapped_concepts}
                if mapped_focus:
                    co_payload["focus"] = mapped_focus
                ar_payload: dict[str, Any] = {
                    "knowledge_id": global_kid,
                    "title": arev.get("title"),
                    "path": f"{self.output}/{global_k_rel}" if global_k_rel and not global_k_rel.startswith(f"{self.output}/") else global_k_rel,
                    "concepts": mapped_concepts,
                }
                if mapped_focus:
                    ar_payload["focus"] = mapped_focus
                ownership_records[global_kid] = {"concept_ownership": co_payload, "article_review": ar_payload}

        # Late-binding gap resolution detection when new canonical explanatory Ks are added
        resolved_pending_gaps: list[dict[str, Any]] = []
        if not direct_only and new_canonical_k_titles and pending_gaps:
            new_by_norm = {nt: (t, rel) for nt, t, rel in new_canonical_k_titles}
            remaining_gaps: list[dict[str, Any]] = []
            for g in pending_gaps:
                gnorm = _norm_topic(str(g.get("missing_topic") or g.get("summary_title") or ""))
                if gnorm in new_by_norm:
                    mt, mrel = new_by_norm[gnorm]
                    resolved_pending_gaps.append({**g, "resolved_by_k_title": mt, "resolved_by_k_rel": mrel})
                else:
                    remaining_gaps.append(g)
            pending_gaps = remaining_gaps

        if verbatim_violations:
            errors.append({"code": "chunk_body_mutated", "violations": verbatim_violations})

        # Backlinks are derived in the vault after publication, never copied out of the package.
        if uses_lesson_canvas(self.vault, self.output):
            for rel, payload in planned_writes.items():
                current = self.mm / rel
                if not rel.endswith(".md") or not current.is_file():
                    continue
                prior = current.read_text(encoding="utf-8")
                entry = prov.get("files", {}).get(f"{self.output}/{rel}", {})
                if entry.get("sha256") != sha256_bytes(current.read_bytes()):
                    continue
                backlinks = {k: v for k, v in get_yaml_map(prior).items() if k in MANAGED_BACKLINK_KEYS}
                candidate = update_frontmatter_keys(payload.decode(), backlinks) if backlinks else payload.decode()
                if (get_yaml_map(candidate) == get_yaml_map(prior)
                        and _split_frontmatter(candidate)[1] == _split_frontmatter(prior)[1]):
                    candidate = prior
                planned_writes[rel] = candidate.encode()
            for target in active_lessons:
                target["sha256"] = sha256_bytes(planned_writes[target["path"].removeprefix(self.output + "/")])

        # Compute diff vs existing vault
        changes: list[dict[str, Any]] = []
        create_n = 0
        update_n = 0
        unchanged_n = 0
        for rel_dst, content_bytes in sorted(planned_writes.items()):
            abs_dst = self.mm / rel_dst
            new_sha = sha256_bytes(content_bytes)
            if not abs_dst.is_file():
                create_n += 1
                changes.append({"action": "create", "destination": rel_dst, "sha256": new_sha})
            else:
                old_sha = sha256_bytes(abs_dst.read_bytes())
                if old_sha == new_sha:
                    unchanged_n += 1
                else:
                    if rel_dst in destinations:
                        entry = (prov.get("files") or {}).get(f"{self.output}/{rel_dst}") or {}
                        if entry.get("source_id") != source_id or entry.get("sha256") != old_sha:
                            errors.append({"code": "unowned_or_modified_destination", "path": rel_dst})
                    update_n += 1
                    changes.append({"action": "update", "destination": rel_dst, "sha256": new_sha, "before_sha256": old_sha})

        source_canvas_files = list(manifest.get("canvas_files") or []) if manifest.get("canvas_included") else []
        if uses_lesson_canvas(self.vault, self.output):
            root = canvas_root_rel(self.vault, self.output)
            for rel in source_canvas_files:
                local_to_global_paths[rel] = published_canvas(self.output, root, rel)
        source_record = {
            "schema_version": "mathmap-linker-source/v2",
            "source_id": source_id,
            "source_format": SOURCE_FORMAT,
            "knowledge_role": knowledge_role,
            "book_title": book_title,
            "system_name": (tb_struct or {}).get("system_name") if isinstance(tb_struct, dict) else None,
            "source_label": source_label,
            "source_short_label": short_label,
            "subject_code": subject_code,
            "source_pdf_sha256": manifest.get("source_pdf_sha256"),
            "book_profile": manifest.get("book_profile"),
            "canvas_included": bool(source_canvas_files),
            "source_canvas_files": source_canvas_files,
            "canvas_file_hashes": dict(manifest.get("canvas_file_hashes") or {}),
            "local_to_global_paths": local_to_global_paths,
            "active_lessons": active_lessons,
            "book_index_destination": book_index_destination,
            "deferred_local_ids": sorted(deferred_local_ids),
            "pending_alignment_local_ids": pending_ids,
            "alignment_review": (
                {"status": "approved", "package_sha256": package_hash, "entries": list(align_map.values())}
                if knowledge_role == "summary" else {"entries": list(align_map.values())}
            ) if align_map else None,
            "units": units_record,
            "imported_at": utc_now(),
        }

        return {
            "schema_version": "mathmap-linker-cardification-result/v1",
            "source_id": source_id,
            "source_format": SOURCE_FORMAT,
            "knowledge_role": knowledge_role,
            "body_immutability_policy": VERBATIM_POLICY,
            "canvas_generated": False,
            "canvas_included": bool(source_canvas_files),
            "source_canvas_files": source_canvas_files,
            "applied": False,
            "errors": errors,
            "conflicts": [],
            "changes": changes,
            "summary": {"create": create_n, "update": update_n, "unchanged": unchanged_n},
            "deferred_gap_count": len(deferred_local_ids),
            "stub_k_created_count": len(stub_k_creations),
            "resolved_pending_gaps": resolved_pending_gaps,
            "_planned_writes": planned_writes,
            "_ownership_records": ownership_records,
            "_kp_ledger": kp_ledger,
            "_kp_ledger_path": kp_ledger_path,
            "_ex_ledger": ex_ledger,
            "_ex_ledger_path": ex_ledger_path,
            "_source_record": source_record,
            "_pending_gaps": pending_gaps,
            "_gaps_changed": pending_gaps != list(existing_gaps_data.get("gaps") or []),
        }

    def report(self) -> dict[str, Any]:
        plan = self._plan()
        return {k: v for k, v in plan.items() if not k.startswith("_")}

    def apply(self, *, backup_dir: Path | None = None) -> dict[str, Any]:
        plan = self._plan()
        if plan["errors"]:
            return {k: v for k, v in plan.items() if not k.startswith("_")}

        planned_writes: dict[str, bytes] = plan["_planned_writes"]
        originals: dict[Path, bytes | None] = {}
        if backup_dir is not None:
            backup_dir = Path(backup_dir).expanduser().resolve()
            backup_dir.mkdir(parents=True, exist_ok=True)

        try:
            for change in plan["changes"]:
                rel_dst = change["destination"]
                abs_dst = self.mm / rel_dst
                originals[abs_dst] = abs_dst.read_bytes() if abs_dst.is_file() else None
                if backup_dir is not None and originals[abs_dst] is not None:
                    bpath = backup_dir / rel_dst
                    bpath.parent.mkdir(parents=True, exist_ok=True)
                    bpath.write_bytes(originals[abs_dst] or b"")
                _atomic_write_bytes(abs_dst, planned_writes[rel_dst])

            atomic_write_json(plan["_kp_ledger_path"], plan["_kp_ledger"])
            atomic_write_json(plan["_ex_ledger_path"], plan["_ex_ledger"])
            source_id = plan["source_id"]
            for gk_id, recs in (plan.get("_ownership_records") or {}).items():
                atomic_write_json(self.state_dir / "concept-ownership" / f"{gk_id}.json", recs["concept_ownership"])
                atomic_write_json(self.state_dir / "article-reviews" / f"{gk_id}.json", recs["article_review"])
            atomic_write_json(self.state_dir / "sources" / f"{source_id}.json", plan["_source_record"])

            if plan["_gaps_changed"]:
                atomic_write_json(
                    self.state_dir / "pending-knowledge-gaps.json",
                    {"version": 1, "gaps": plan["_pending_gaps"]},
                )

            prov_path = self.state_dir / PROVENANCE_NAME
            prov = load_json(prov_path, default_provenance())
            prov["updated_at"] = utc_now()
            files_map = prov.setdefault("files", {})
            for rel_dst, content_bytes in planned_writes.items():
                key = f"{self.output}/{rel_dst}"
                # Preserve original owner for shared canonical K or reused Q files updated by projection
                prev_entry = files_map.get(key)
                owner_id = (
                    prev_entry.get("source_id")
                    if isinstance(prev_entry, dict) and prev_entry.get("source_id") and prev_entry.get("source_id") != source_id
                    else source_id
                )
                files_map[key] = {
                    "sha256": sha256_bytes(content_bytes),
                    "source_id": owner_id,
                    "source_format": SOURCE_FORMAT,
                }
            prov.setdefault("sources", {})[source_id] = {
                "source_format": SOURCE_FORMAT,
                "knowledge_role": plan["knowledge_role"],
                "book_title": plan["_source_record"]["book_title"],
                "updated_at": prov["updated_at"],
            }
            atomic_write_json(prov_path, prov)
        except BaseException:
            for abs_dst, orig in originals.items():
                if orig is None:
                    if abs_dst.exists():
                        abs_dst.unlink()
                else:
                    _atomic_write_bytes(abs_dst, orig)
            raise

        result = {k: v for k, v in plan.items() if not k.startswith("_")}
        result["applied"] = True
        return result


def cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path, help="Target KnowledgeGraph/Mathmap vault root")
    parser.add_argument("book_dir", type=Path, help="book-cardification output directory")
    parser.add_argument("--output", default="Mathmap", help="Content directory inside vault (auto-detects KnowledgeGraph)")
    parser.add_argument("--source-id", help="Optional stable source_id override")
    parser.add_argument("--alignment-review", type=Path, help="Approved Stage 2.5 alignment JSON (required for new summaries)")
    parser.add_argument("--apply", action="store_true", help="Apply writes (default is read-only dry-run)")
    parser.add_argument("--backup", type=Path, help="Optional backup directory for overwritten files")
    parser.add_argument("--out", type=Path, help="Optional output path for linker-result.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = cli_parser().parse_args(argv)

    importer = CardificationImport(
        args.vault,
        args.book_dir,
        output=args.output,
        source_id=args.source_id,
        alignment_review=args.alignment_review,
    )
    res = importer.apply(backup_dir=args.backup) if args.apply else importer.report()
    rendered = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0 if not res.get("errors") else 1


if __name__ == "__main__":
    raise SystemExit(main())
