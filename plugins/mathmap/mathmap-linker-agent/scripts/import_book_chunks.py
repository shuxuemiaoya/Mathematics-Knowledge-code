#!/usr/bin/env python3
"""Transactional, strict-verbatim importer for book-llmwiki-chunks-agent outputs (`book-chunks-v2`).

Reads `<chunk_root>/chunking-report.json` directly:
- Supports all 11 Mathmap directories (including 约定与规定 R, 小提示 T, 概念或公式/{概念,公式,重点} C/H,
  pre-assembled 知识串联/ lessons, 题型/按章节分类/ exercise pages, and 组织层/<体系名>.md).
- Enforces `preserve-chunks-verbatim/v1`: Linker NEVER mutates upstream chunk prose; only
  allocates global Mathmap IDs (`K`/`C`/`H`/`P`/`R`/`T`/`Q`/`A...-01`), rewrites relative paths
  and attachment pool destinations, and optionally merges reviewed cross-source shared atoms
  verbatim under `## <来源名称>`.
- Atom import emits no Canvas layouts; declared Book source layouts are handed
  to the separate Linker migration and fusion transaction.
- Default mode is read-only `--dry-run`; writes require `--apply` with atomic backup & rollback.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path
import sys as _policy_sys
_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import direct_summary_policy as _summary_policy
from typing import Any
from urllib.parse import quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from subject_profiles import canvas_root_rel, published_canvas, content_directory, artifact_subject, subject_profile, vault_subject

from atom_contract import (
    CHUNKS_CONTRACT,
    DEFAULT_SUBJECT,
    EXERCISE_LEDGER,
    NAMING_POLICY_PREFIXED_BOUND,
    empty_exercise_ledger,
    reserve_bound_answer_id,
    reserve_exercise_id,
    validate_exercise_ledger,
)
from chunk_verbatim_guard import (
    POLICY as VERBATIM_POLICY,
    build_upstream_defect_report,
    verify_verbatim_body,
)
from integrate_sources import HTML_RE, MD_RE, REFERENCE_RE, WIKI_RE, _has_cycle, _markdown_destination, _prose_parts
from knowledge_number_ledger import LEDGER as KP_LEDGER, reserve_number, validate_ledger
from link_to_mathmap import _atomic_write_bytes, _run_id
from mathmap_registry import atomic_write_json, sha256_bytes, sha256_text
from source_inventory import local_path

ELEVEN_CONTENT_FOLDERS = (
    "习题",
    "题型",
    "知识点",
    "知识串联",
    "问题袋",
    "问题归类",
    "概念或公式",
    "公式总结",
    "约定与规定",
    "小提示",
    "组织层",
)
FRONTMATTER_RE = re.compile(r"\A(?:\ufeff)?---[ \t]*\r?\n(.*?)\r?\n---(?:[ \t]*\r?\n|\Z)", re.S)
REPORT_FILES = {"chunking-report.json", "chunking-report.md"}


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _canonical_seal_ok(payload: dict[str, Any]) -> bool:
    recorded = payload.get("artifact_sha256")
    if not isinstance(recorded, str) or not recorded:
        return False
    body = {k: v for k, v in payload.items() if k != "artifact_sha256"}
    raw = (json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    return sha256_bytes(raw) == recorded


def _split_frontmatter(text: str) -> tuple[str | None, str]:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None, text
    return m.group(1), text[m.end() :]


def _parse_yaml_map(fm: str | None) -> dict[str, Any]:
    if not fm:
        return {}
    out: dict[str, Any] = {}
    block_key: str | None = None
    for raw in fm.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- ") and block_key is not None:
            item = line[2:].strip()
            try:
                value = json.loads(item)
            except json.JSONDecodeError:
                value = item.strip("\"'")
            out.setdefault(block_key, []).append(value)
            continue
        block_key = None
        if raw[:1].isspace() or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if not v:
            block_key = k
            continue
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v.strip("\"'")
    return out


def _render_frontmatter(props: dict[str, Any]) -> str:
    lines = ["---"]
    for k, v in props.items():
        if v is None:
            continue
        lines.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def _stable_global_id(prefix: str, seed: str) -> str:
    return prefix + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:14]


class BookChunksImport:
    def __init__(
        self,
        vault: Path,
        chunk_root: Path,
        *,
        output: str = "Mathmap",
        merge_review: dict[str, Any] | None = None,
        migration_context: dict[str, Any] | None = None,
        canvas_only_update: bool = False,
    ):
        self.vault = vault.resolve()
        self.chunk_root = chunk_root.resolve()
        output = content_directory(self.vault, output)
        self.target = local_path(self.vault, output)
        if self.target == self.vault or self.target.is_relative_to(self.chunk_root):
            raise ValueError("输出必须是独立的 Vault 子目录")
        self.output = self.target.relative_to(self.vault).as_posix()
        self.merge_review = merge_review or {}

        report_path = self.chunk_root / "chunking-report.json"
        if not report_path.is_file():
            raise ValueError(f"缺少 book-llmwiki-chunks-agent 切分报告: {report_path}")
        self.chunk_report = json.loads(report_path.read_text(encoding="utf-8-sig"))
        if not _canonical_seal_ok(self.chunk_report):
            raise ValueError("chunking-report.json 签名校验失败")
        if self.chunk_report.get("schema_version") != "book-chunks-report/v1":
            raise ValueError(f"不支持的切分报告版本: {self.chunk_report.get('schema_version')}")
        self.canvas_included = bool(self.chunk_report.get("canvas_included", False))
        if self.chunk_report.get("quality_audit", {}).get("status") != "passed":
            raise ValueError("上游切分报告未通过质量门禁 (quality_audit.status != passed)")

        book = self.chunk_report["book"]
        self.subject = artifact_subject(book, expected=vault_subject(self.vault))
        self.derived_kinds = subject_profile(self.subject).get("derived_atoms", {})
        self.sid = book["source_id"]
        self.label = book["source_label"]
        self.system = book["system_name"]
        self.subject_code = book.get("subject_code", DEFAULT_SUBJECT)
        self.inventory_sha256 = book["inventory_sha256"]

        # Read and verify every input file against chunking-report.json inventory
        self.inputs: dict[str, bytes] = {}
        self.canvas_root = canvas_root_rel(self.vault, self.output)
        self.source_canvas_files: list[str] = []
        all_inventory_bytes: dict[str, bytes] = {}
        for path in sorted(self.chunk_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.chunk_root).as_posix()
            if rel in REPORT_FILES or any(part.startswith(".") for part in path.relative_to(self.chunk_root).parts):
                continue
            raw_bytes = path.read_bytes()
            if rel.startswith("canvas/"):
                if not self.canvas_included and rel.endswith(".canvas"):
                    raise ValueError(f"上游切分包包含未声明的 .canvas 文件: {rel}")
                all_inventory_bytes[rel] = raw_bytes
                if rel.endswith(".canvas"):
                    self.source_canvas_files.append(rel)
                continue
            if rel.endswith(".canvas"):
                raise ValueError(f"上游切分包禁止在 canvas/ 目录外包含 .canvas 文件: {rel}")
            all_inventory_bytes[rel] = raw_bytes
            self.inputs[rel] = raw_bytes

        actual_inv = {k: sha256_bytes(v) for k, v in all_inventory_bytes.items()}
        if actual_inv != self.chunk_report.get("inventory"):
            raise ValueError("上游切分包文件与 chunking-report.json 库存哈希不一致")
        declared_canvases = self.chunk_report.get("canvas_files", [])
        if (not isinstance(declared_canvases, list)
                or not all(isinstance(rel, str) for rel in declared_canvases)
                or len(declared_canvases) != len(set(declared_canvases))
                or sorted(declared_canvases) != sorted(self.source_canvas_files)):
            raise ValueError("上游 Canvas 声明与实际文件及库存不一致")
        self.inventory = actual_inv
        self.archive_inputs = all_inventory_bytes

        # Load vault registry & ledgers
        self.state_path = f"{self.output}/.mathmap-linker/import-registry.json"
        state_file = self.vault / self.state_path
        self.state_original = state_file.read_bytes() if state_file.is_file() else None
        self.state = (
            json.loads(self.state_original)
            if self.state_original
            else {"version": 1, "files": {}, "sources": {}, "owners": {}}
        )
        self.state.setdefault("owners", {})
        self.previous_source = self.state["sources"].get(self.sid)
        prior_path = self.target / f".mathmap-linker/sources/{self.sid}.json"
        self.prior_record = json.loads(prior_path.read_bytes()) if prior_path.is_file() else {}
        self.canvas_snapshot_update = None
        self.canvas_update_preconditions = {}
        if canvas_only_update and self.previous_source and self.previous_source.get("inventory_sha256") != self.inventory_sha256:
            old_inventory = self.prior_record.get("input_inventory", {})
            changed = sorted(p for p in old_inventory.keys() | self.inventory.keys()
                             if old_inventory.get(p) != self.inventory.get(p))
            if not changed or any(not p.startswith("canvas/") or not p.endswith(".canvas") for p in changed):
                raise ValueError("Canvas-only update cannot change primary notes, organizers or assets")
            if set(old_inventory) != set(self.inventory):
                raise ValueError("Canvas-only update cannot add or retire source paths")
            canvas_registry_path = f"{self.output}/.mathmap-linker/source-canvas-registry.json"
            registry_file = self.vault / canvas_registry_path
            if not registry_file.is_file():
                raise ValueError("Published Canvas ownership is not registered")
            canvas_registry_bytes = registry_file.read_bytes()
            canvas_registry = json.loads(canvas_registry_bytes)
            registered_maps = canvas_registry.get("sources", {}).get(self.sid, {}).get("maps", [])
            if set(registered_maps) != {published_canvas(self.output, self.canvas_root, rel) for rel in self.source_canvas_files}:
                raise ValueError("Published Canvas ownership differs from this source")
            self.canvas_update_preconditions[canvas_registry_path] = sha256_bytes(canvas_registry_bytes)
            for rel in self.source_canvas_files:
                dest = published_canvas(self.output, self.canvas_root, rel)
                current = self.vault / dest
                if not current.is_file() or canvas_registry.get("files", {}).get(dest) != sha256_bytes(current.read_bytes()):
                    raise ValueError("Published Canvas has unreviewed layout drift: " + dest)
                self.canvas_update_preconditions[dest] = sha256_bytes(current.read_bytes())
            self.canvas_snapshot_update = {"changed_canvases": changed,
                "previous_inventory_sha256": self.previous_source["inventory_sha256"],
                "new_inventory_sha256": self.inventory_sha256}
        self.migration_data = None
        if migration_context is not None:
            from reviewed_chunks_migration import validate_context
            self.migration_data = validate_context(self.vault, self.chunk_root, self.output, migration_context)
        elif self.prior_record.get("chunks_migration"):
            saved = self.prior_record["chunks_migration"]
            if saved.get("report_sha256") != sha256_bytes(report_path.read_bytes()):
                raise ValueError("已审核迁移重放的切分报告已变化")
            self.migration_data = saved
        if (self.previous_source and self.previous_source.get("inventory_sha256") != self.inventory_sha256
                and migration_context is None and not self.canvas_snapshot_update):
            raise ValueError("已发布来源的切分快照已变化，需先审阅迁移或清空旧版本")

        self.outputs: dict[str, bytes] = {}
        self.expected: dict[str, str | None] = {}
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.conflicts: list[dict[str, Any]] = []
        self.upstream_defects: list[dict[str, Any]] = []
        self.assets: dict[str, dict[str, Any]] = {}
        self.run_id = _run_id()

        # Maps from local chunk paths / IDs -> global vault paths / IDs
        self.local_id_to_global_id: dict[str, str] = {}
        self.local_path_to_global_path: dict[str, str] = {}
        self.shared_merge_paths: set[str] = set()
        self.units: dict[str, dict[str, Any]] = {}

        self._plan()

    def _plan(self) -> None:
        # 1. Load ledgers (knowledge_number + exercise_number)
        kp_ledger_rel = f"{self.output}/{KP_LEDGER}"
        kp_ledger_file = self.vault / kp_ledger_rel
        kp_ledger_raw = kp_ledger_file.read_bytes() if kp_ledger_file.is_file() else None
        if (kp_ledger_raw is not None and self.state["files"].get(kp_ledger_rel) not in (None, sha256_bytes(kp_ledger_raw))):
            raise ValueError("知识点编号台账经过未登记的手工修改")
        kp_ledger = json.loads(kp_ledger_raw) if kp_ledger_raw else {"version": 1, "next_number": 1, "assignments": {}}
        validate_ledger(kp_ledger)

        ex_ledger_rel = f"{self.output}/{EXERCISE_LEDGER}"
        ex_ledger_file = self.vault / ex_ledger_rel
        ex_ledger_raw = ex_ledger_file.read_bytes() if ex_ledger_file.is_file() else None
        if (ex_ledger_raw is not None and self.state["files"].get(ex_ledger_rel) not in (None, sha256_bytes(ex_ledger_raw))):
            raise ValueError("习题/解析编号台账经过未登记的手工修改")
        ex_ledger = json.loads(ex_ledger_raw) if ex_ledger_raw else empty_exercise_ledger()
        validate_exercise_ledger(ex_ledger)

        shared_bindings: dict[str, dict[str, Any]] = dict(self.merge_review.get("shared_bindings", {}))
        self._inherited_shared_bindings: set[str] = set()
        if self._trusted_frozen_replay():
            for lid, unit in self.prior_record.get("units", {}).items():
                binding = unit.get("shared_binding")
                if isinstance(binding, dict) and lid not in shared_bindings:
                    if binding.get("id") != unit.get("global_id") or binding.get("destination") != unit.get("destination"):
                        raise ValueError("Saved shared identity binding differs from its published unit: " + lid)
                    shared_bindings[lid] = binding
                    self._inherited_shared_bindings.add(lid)
        identity_bindings = (self.migration_data or {}).get("identity_bindings", {})
        atoms = self.chunk_report["atoms"]
        if _summary_policy.enabled(self.vault) and any(a["kind"] == "focus" for a in atoms):
            raise ValueError("此库不再接收重点卡，请按目标库规则重新生成切分包")

        # Pass A: Allocate global IDs & destinations for all non-answer atoms first
        has_kp = False
        has_ex = False
        for atom in atoms:
            lid = atom["local_id"]
            kind = atom["kind"]
            rel = atom["path"]
            if kind == "answer":
                continue

            binding = shared_bindings.get(lid)
            if binding:
                target_dest = binding["destination"]
                target_id = binding["id"]
                target_abs = local_path(self.vault, target_dest)
                if not target_abs.is_file():
                    raise ValueError(f"跨来源复用目标不存在: {target_dest}")
                target_bytes = target_abs.read_bytes()
                if lid in self._inherited_shared_bindings:
                    self._registered_current_bytes(target_dest)
                elif sha256_bytes(target_bytes) != binding.get("sha256"):
                    raise ValueError(f"跨来源复用目标哈希已变化: {target_dest}")
                target_props = _parse_yaml_map(_split_frontmatter(target_bytes.decode("utf-8-sig"))[0])
                if target_props.get("id") != target_id or target_props.get("kind") != kind:
                    raise ValueError("Shared target ID or kind differs from reviewed binding: " + target_dest)
                self.local_id_to_global_id[lid] = target_id
                self.local_path_to_global_path[rel] = target_dest
                self.shared_merge_paths.add(target_dest)
                self.units[lid] = {
                    **atom,
                    "global_id": target_id,
                    "destination": target_dest,
                    "shared_binding": binding,
                }
                continue

            seed = f"{self.sid}:{lid}"
            if kind == "knowledge":
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id("K", seed)
                knum = reserve_number(kp_ledger, gid)
                has_kp = True
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "knowledge_number": knum, "destination": dest}
            elif kind == "concept_formula":
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id("C", seed)
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            elif kind == "focus":
                # Focus H ID binds to its parent knowledge global KID
                kp_gid = self.local_id_to_global_id.get(atom["knowledge_local_id"])
                if not kp_gid:
                    kp_gid = identity_bindings.get(atom['knowledge_local_id'], {}).get('id') or _stable_global_id("K", f"{self.sid}:{atom['knowledge_local_id']}")
                gid = identity_bindings.get(lid, {}).get("id") or "H" + kp_gid[1:]
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "knowledge_global_id": kp_gid, "destination": dest}
            elif kind == "problem":
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id("P", seed)
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            elif kind == "convention":
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id("R", seed)
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            elif kind == "tip":
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id("T", seed)
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            elif kind == "question":
                gid = identity_bindings.get(lid, {}).get("id") or reserve_exercise_id(ex_ledger, "question", seed, self.subject_code)
                has_ex = True
                dest = f"{self.output}/习题/{gid}.md"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            elif kind in self.derived_kinds:
                rule = self.derived_kinds[kind]
                if Path(rel).parent.as_posix() != rule["directory"] or not Path(rel).name.startswith(rule["directory"] + "-"):
                    raise ValueError(f"物理卡片路径与类型不一致: {rel}")
                gid = identity_bindings.get(lid, {}).get("id") or _stable_global_id(rule["id_prefix"], seed)
                dest = f"{self.output}/{rel}"
                self.units[lid] = {**atom, "global_id": gid, "destination": dest}
            else:
                raise ValueError(f"未知原子类型: {kind}")

            self.local_id_to_global_id[lid] = self.units[lid]["global_id"]
            if identity_bindings.get(lid, {}).get("destination"):
                self.units[lid]["destination"] = identity_bindings[lid]["destination"]
            self.local_path_to_global_path[rel] = self.units[lid]["destination"]

        # Pass B: Allocate bound answer IDs (`A<subject><9-digit-qnum>-<2-digit-seq>`)
        for atom in atoms:
            if atom["kind"] != "answer":
                continue
            lid = atom["local_id"]
            rel = atom["path"]
            qlid = atom["question_local_id"]
            q_gid = self.local_id_to_global_id[qlid]
            seed = f"{self.sid}:{lid}"
            gid = identity_bindings.get(lid, {}).get("id") or reserve_bound_answer_id(ex_ledger, q_gid, seed, self.subject_code)
            has_ex = True
            dest = identity_bindings.get(lid, {}).get("destination") or f"{self.output}/习题/解析/{gid}.md"
            self.local_id_to_global_id[lid] = gid
            self.local_path_to_global_path[rel] = dest
            self.units[lid] = {**atom, "global_id": gid, "question_global_id": q_gid, "destination": dest}

        # Map lessons, exercise pages, org page, and attachments directly into Mathmap/<rel>
        for lsn in self.chunk_report["lessons"]:
            self.local_path_to_global_path[lsn["path"]] = f"{self.output}/{lsn['path']}"
        for ex in self.chunk_report["exercise_pages"]:
            self.local_path_to_global_path[ex["path"]] = f"{self.output}/{ex['path']}"
        # Path handoff only: single-source Canvas bytes remain owned by the
        # separate migration transaction and are never emitted by this importer.
        for rel in self.source_canvas_files:
            self.local_path_to_global_path[rel] = published_canvas(self.output, self.canvas_root, rel)
        org_rel = self.chunk_report["organization_page"]["path"]
        self.local_path_to_global_path[org_rel] = f"{self.output}/{org_rel}"
        reader = self.chunk_report.get("full_book_reader") or {}
        # In Mathmap/组织层/, keep ONLY the single merged 组织层/<system_name>.md file (no chapter subfolders or duplicate root files).
        self.reader_paths = []
        for r_path in ([reader.get("root_path"), *reader.get("chapter_paths", [])] if reader.get("root_path") else []):
            if r_path and r_path not in self.inputs:
                raise ValueError("Declared full-book reader is missing: " + r_path)
            if r_path and self.chunk_report["book"].get("layout_contract") == "hierarchical-v1":
                self.reader_paths.append(r_path)
                self.local_path_to_global_path[r_path] = f"{self.output}/{r_path}"

        self.exposition_view_records = self.chunk_report.get("exposition_views", [])
        view_ids = set()
        for view in self.exposition_view_records:
            rel, local_id, parent = view["path"], view["local_id"], view["knowledge_local_id"]
            if (rel in self.local_path_to_global_path or rel not in self.inputs or not rel.endswith(".md")
                    or local_id in view_ids or local_id in self.local_id_to_global_id
                    or view.get("kind") != "exposition-view" or view.get("organizer_role") != "source-exposition-view"
                    or self.units.get(parent, {}).get("kind") != "knowledge"):
                raise ValueError("Invalid or colliding exposition view / parent knowledge identity")
            view_ids.add(local_id)
            self.local_path_to_global_path[rel] = f"{self.output}/{rel}"

        # Stage all non-Markdown attachments into their exact container hash pools
        for rel, data in self.inputs.items():
            if rel.endswith(".md"):
                continue
            dest = f"{self.output}/{rel}"
            self.local_path_to_global_path[rel] = dest
            self.outputs[dest] = data
            self.assets[dest] = {"sha256": self.inventory[rel], "source_file": rel}

        # Pass C: Render all atoms, lessons, exercise pages, and org page with strict verbatim check
        for atom in atoms:
            self._render_atom(atom)
        for lsn in self.chunk_report["lessons"]:
            self._render_passthrough_organizer(lsn["path"], role="lesson-unit", meta=lsn)
        for ex in self.chunk_report["exercise_pages"]:
            self._render_passthrough_organizer(ex["path"], role="exercise-page", meta=ex)
        self._render_passthrough_organizer(org_rel, role="organization-layer", meta=self.chunk_report["organization_page"])
        for reader_rel in self.reader_paths:
            self._render_passthrough_organizer(reader_rel, role="source-reader", meta={})
        for view in self.exposition_view_records:
            self._render_passthrough_organizer(view["path"], role="exposition-view", meta=view)

        if (self.target / ".mathmap-linker/source-explanations.json").is_file():
            from explanation_projection import preserve_consumers, registered_catalog
            preserve_consumers(self.vault, self.output, self.outputs,
                               registered_catalog(self.vault, self.output), self.state)

        # Pass D: Write `.mathmap-linker/concept-ownership/<KID>.json` & `article-reviews/<KID>.json`
        for local_kid, co in self.chunk_report.get("concept_ownership", {}).items():
            gkid = self.local_id_to_global_id[local_kid]
            kp_dest = self.units[local_kid]["destination"]
            kp_body_text = _split_frontmatter(self.outputs[kp_dest].decode("utf-8"))[1].strip()
            focus_lid = co.get("focus_local_id")
            focus_unit = self.units[focus_lid] if focus_lid else None
            concept_entries = []
            for clid in co.get("concept_local_ids", []):
                cu = self.units[clid]
                concept_entries.append(
                    {
                        "id": cu["global_id"],
                        "title": cu["title"],
                        "category": "公式" if cu.get("subtype") == "formula" else "概念",
                        "path": cu["destination"],
                    }
                )
            ownership_payload = {
                "knowledge_id": gkid,
                "knowledge_path": kp_dest,
                **({"focus": {
                    "id": focus_unit["global_id"],
                    "title": focus_unit["title"],
                    "path": focus_unit["destination"],
                }} if focus_unit else {}),
                "concepts": concept_entries,
            }
            self.outputs[f"{self.output}/.mathmap-linker/concept-ownership/{gkid}.json"] = _json_bytes(ownership_payload)

            ar = self.chunk_report.get("article_reviews", {}).get(local_kid, {})
            article_review_payload = {
                "knowledge_id": gkid,
                "kp_file": kp_dest,
                "article_sha256": sha256_text(kp_body_text),
                **({"focus": {
                    "id": focus_unit["global_id"],
                    "title": focus_unit["title"],
                    "path": focus_unit["destination"],
                    "excerpt": ar.get("focus", {}).get("excerpt", ""),
                    "body_sha256": focus_unit["body_sha256"],
                }} if focus_unit else {}),
                "concepts": [
                    {
                        "id": self.units[c["local_id"]]["global_id"],
                        "title": c["title"],
                        "category": c["category"],
                        "path": self.units[c["local_id"]]["destination"],
                        "excerpt": c.get("excerpt", ""),
                    }
                    for c in ar.get("concepts", [])
                ],
            }
            self.outputs[f"{self.output}/.mathmap-linker/article-reviews/{gkid}.json"] = _json_bytes(article_review_payload)

        if has_kp:
            self.outputs[kp_ledger_rel] = _json_bytes(kp_ledger)
        if has_ex:
            self.outputs[ex_ledger_rel] = _json_bytes(ex_ledger)

        # Write archive, source provenance record, and root index updates
        self._write_provenance_and_indexes(org_rel)
        self._audit()

    def _rewrite_body_links_only(self, body: str, src_rel: str, dst_path: str) -> str:
        """Mechanically remap local chunk links to global Mathmap relative links without touching prose."""

        def _map_target(raw: str) -> str | None:
            decoded = unquote(raw.strip().strip("<>"))
            if not decoded or decoded.startswith("#") or urlsplit(decoded).scheme:
                return None
            fname, _, anchor = decoded.partition("#")
            resolved = (self.chunk_root / Path(src_rel).parent / fname).resolve()
            if not resolved.is_relative_to(self.chunk_root):
                return None
            rel_key = resolved.relative_to(self.chunk_root).as_posix()
            global_dst = self.local_path_to_global_path.get(rel_key)
            if not global_dst:
                return None
            new_rel = os.path.relpath(global_dst, str(Path(dst_path).parent)).replace(os.sep, "/")
            return quote(new_rel, safe="/.-_") + (f"#{quote(anchor)}" if anchor else "")

        def _md(m: re.Match[str]) -> str:
            raw, title = _markdown_destination(m.group(2))
            mapped = _map_target(raw)
            return m.group(1) + mapped + title + m.group(3) if mapped else m.group(0)

        def _wiki(m: re.Match[str]) -> str:
            raw, sep, alias = m.group(2).partition("|")
            fname, _, anchor = raw.strip().partition("#")
            global_dst = self.local_path_to_global_path.get(fname)
            if not global_dst:
                return m.group(0)
            target = global_dst + (f"#{anchor}" if anchor else "")
            return f"{m.group(1)}[[{target}|{alias}]]" if sep else f"{m.group(1)}[[{target}]]"

        def _ref(m: re.Match[str]) -> str:
            mapped = _map_target(m.group(2))
            return m.group(1) + mapped + m.group(3) if mapped else m.group(0)

        def _html(m: re.Match[str]) -> str:
            mapped = _map_target(m.group(2))
            return m.group(1) + mapped + m.group(3) if mapped else m.group(0)

        parts = []
        for protected, chunk in _prose_parts(body):
            if protected:
                parts.append(chunk)
            else:
                parts.append(
                    WIKI_RE.sub(_wiki, HTML_RE.sub(_html, REFERENCE_RE.sub(_ref, MD_RE.sub(_md, chunk))))
                )
        return "".join(parts)

    def _remap_yaml_wikilink_list(self, items: Any) -> list[str]:
        if not isinstance(items, list):
            return []
        remapped: list[str] = []
        for entry in items:
            s = str(entry)
            m = re.fullmatch(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", s)
            if not m:
                remapped.append(s)
                continue
            target_raw, alias = m.group(1), m.group(2)
            path_part, _, anchor = target_raw.partition("#")
            global_dst = self.local_path_to_global_path.get(path_part, path_part)
            new_t = global_dst + (f"#{anchor}" if anchor else "")
            remapped.append(f"[[{new_t}|{alias}]]" if alias else f"[[{new_t}]]")
        return remapped

    def _remap_yaml_wikilink_scalar(self, value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        res = self._remap_yaml_wikilink_list([value])
        return res[0] if res else value

    def _trusted_frozen_replay(self) -> bool:
        """Newly sealed imports may retain only hash-registered current metadata."""
        if self.canvas_snapshot_update:
            return True
        if self.migration_data or self.prior_record.get("source_format") != CHUNKS_CONTRACT:
            return False
        seal = self.prior_record.get("source_report_sha256")
        if not seal:
            return False  # Older, unsealed records retain their existing behavior.
        if (self.prior_record.get("source_id") != self.sid
                or self.prior_record.get("input_inventory") != self.inventory
                or seal != sha256_bytes((self.chunk_root / "chunking-report.json").read_bytes())):
            raise ValueError("Published sealed source identity or frozen report changed")
        path = f"{self.output}/.mathmap-linker/sources/{self.sid}.json"
        self._registered_current_bytes(path)
        return True

    def _registered_current_bytes(self, path: str) -> bytes:
        target = local_path(self.vault, path)
        if not target.is_file():
            raise ValueError("Published replay target is missing: " + path)
        raw = target.read_bytes()
        if self.state["files"].get(path) != sha256_bytes(raw):
            raise ValueError("Published replay target has unknown registry drift: " + path)
        return raw

    def _preserve_replay_yaml(self, path: str, props: dict[str, Any], body: str) -> bytes | None:
        if not self._trusted_frozen_replay() or path not in self.prior_record.get("local_to_global_paths", {}).values():
            return None
        if self.sid not in self.state.get("owners", {}).get(path, []):
            raise ValueError("Published replay target lacks source ownership: " + path)
        raw = self._registered_current_bytes(path)
        fm, existing_body = _split_frontmatter(raw.decode("utf-8-sig"))
        current = _parse_yaml_map(fm)
        if current.get("id") != props.get("id") or current.get("kind") != props.get("kind"):
            raise ValueError("Published replay identity or kind changed: " + path)
        if existing_body.strip() != body.strip() and (self.target / ".mathmap-linker/source-explanations.json").is_file():
            from explanation_projection import restore_lesson_for_replay
            existing_body = restore_lesson_for_replay(self.target, self.output, path[len(self.output)+1:], existing_body)
        if existing_body.strip() != body.strip():
            raise ValueError("Published replay body changed beyond frozen rendering: " + path)
        # Frozen source and identical rendered body: keep the registered current
        # YAML in full, including properties intentionally removed by Curator.
        return raw

    def _render_atom(self, atom: dict[str, Any]) -> None:
        lid = atom["local_id"]
        unit = self.units[lid]
        src_rel = atom["path"]
        dst_path = unit["destination"]
        raw_text = self.inputs[src_rel].decode("utf-8-sig")
        fm_raw, src_body = _split_frontmatter(raw_text)
        src_props = _parse_yaml_map(fm_raw)
        rewritten_body = self._rewrite_body_links_only(src_body.strip(), src_rel, dst_path)

        # A reviewed keep is a byte-preserving identity reuse, never a source
        # section append. In particular, shared source variants and teacher YAML
        # remain untouched. Any non-link prose difference blocks migration.
        identity_binding = (self.migration_data or {}).get('identity_bindings', {}).get(lid, {})
        if identity_binding.get('preserve_existing'):
            existing = local_path(self.vault, dst_path).read_bytes()
            existing_body = _split_frontmatter(existing.decode('utf-8-sig'))[1].strip()
            ok, reason = verify_verbatim_body(src_body.strip(), existing_body)
            if not ok:
                raise ValueError('Reviewed keep source body differs from existing shared/manual body: ' + dst_path)
            self.outputs[dst_path] = existing
            return

        # Cross-source shared merge (verbatim multi-source section preservation)
        if unit.get("shared_binding"):
            existing_text = local_path(self.vault, dst_path).read_text(encoding="utf-8")
            ex_fm, ex_body = _split_frontmatter(existing_text)
            ex_props = _parse_yaml_map(ex_fm)
            sources = list(ex_props.get("来源", [])) if isinstance(ex_props.get("来源"), list) else []
            if self.label not in sources:
                sources.append(self.label)
            ex_props["来源"] = sources
            ex_body_clean = ex_body.strip()
            heading = "## " + self.label
            heading_count = sum(line.strip() == heading for line in ex_body_clean.splitlines())
            if self.label in sources and heading_count:
                if heading_count != 1:
                    raise ValueError("Duplicate source section in shared atom: " + dst_path)
                ok, reason = verify_verbatim_body(src_body.strip(), ex_body_clean,
                                                  allow_multi_source_section=self.label)
                if not ok:
                    raise ValueError("Published shared source section changed: " + dst_path + ": " + str(reason))
                # Preserve every other source section and current registered YAML.
                self.outputs[dst_path] = existing_text.encode("utf-8")
                return
            if self.label in sources and not heading_count and self._trusted_frozen_replay():
                raise ValueError("Published shared atom lost its source section: " + dst_path)
            if not ex_body_clean.startswith("## "):
                prev_label = sources[0] if len(sources) > 1 else "既有来源"
                merged_body = f"## {prev_label}\n\n{ex_body_clean}\n\n## {self.label}\n\n{rewritten_body}"
            else:
                merged_body = f"{ex_body_clean}\n\n## {self.label}\n\n{rewritten_body}"

            ok, reason = verify_verbatim_body(
                src_body.strip(),
                merged_body,
                allow_multi_source_section=self.label,
                existing_body=ex_body_clean,
            )
            if not ok:
                self.errors.append({"kind": "chunk_body_mutated", "path": dst_path, "reason": reason})
            self.outputs[dst_path] = (_render_frontmatter(ex_props) + merged_body + "\n").encode("utf-8")
            return

        # Single-source new atom: strict Mathmap static YAML key order + verbatim body
        kind = atom["kind"]
        gid = unit["global_id"]
        props: dict[str, Any] = {"id": gid, "kind": kind}
        if kind == "knowledge":
            props["title"] = src_props.get("title", atom["title"])
            props["knowledge_number"] = unit["knowledge_number"]
            props["learning_objective"] = src_props.get("learning_objective", atom.get("learning_objective", ""))
            for opt_key in ("先修知识", "约定与规定", "小提示"):
                if opt_key in src_props:
                    props[opt_key] = self._remap_yaml_wikilink_list(src_props[opt_key])
            for rule in self.derived_kinds.values():
                field = rule["directory"]
                if field in src_props:
                    props[field] = self._remap_yaml_wikilink_list(src_props[field])
        elif kind == "concept_formula":
            props["title"] = src_props.get("title", atom["title"])
            props["来源"] = [self.label]
        elif kind == "focus":
            props["title"] = src_props.get("title", atom["title"])
            props["knowledge_id"] = unit["knowledge_global_id"]
            props["知识点"] = self._remap_yaml_wikilink_scalar(src_props.get("知识点"))
        elif kind == "convention":
            props["title"] = src_props.get("title", atom["title"])
            props["类别"] = src_props.get("类别", atom.get("subtype", "补充规定"))
            props["来源"] = [self.label]
            props["来源知识点"] = self._remap_yaml_wikilink_list(src_props.get("来源知识点", []))
        elif kind == "tip":
            props["title"] = src_props.get("title", atom["title"])
            props["类别"] = src_props.get("类别", atom.get("subtype", "方法提示"))
            if src_props.get("tags"):
                props["tags"] = src_props["tags"]
            props["来源"] = [self.label]
            props["来源知识点"] = self._remap_yaml_wikilink_list(src_props.get("来源知识点", []))
        elif kind == "problem":
            props["title"] = src_props.get("title", atom["title"])
            props["引出知识点"] = self._remap_yaml_wikilink_list(src_props.get("引出知识点", []))
            props["来源"] = [self.label]
        elif kind == "question":
            ans_gids = [self.local_id_to_global_id[a] for a in (atom.get("answer_local_ids") or [])]
            kp_gids = [self.local_id_to_global_id[k] for k in (atom.get("knowledge_local_ids") or [])]
            props["subject_code"] = self.subject_code
            props["chapter_classifications"] = [f"{self.sid}:{self.system}:question"]
            props["question_type_classifications"] = []
            props["answer_ids"] = ans_gids
            props["knowledge_points"] = kp_gids
            props["knowledge_point_scopes"] = []
            props["相关知识点"] = self._remap_yaml_wikilink_list(src_props.get("相关知识点", []))
            props["来源"] = [self.label]
            props["solution_status"] = "provided" if ans_gids else "not-in-source"
        elif kind == "answer":
            props["subject_code"] = self.subject_code
            props["question_id"] = unit["question_global_id"]
            props["来源"] = [self.label]
        elif kind in self.derived_kinds:
            props["title"] = src_props.get("title", atom["title"])
            props["来源"] = [self.label]
            props["教材页码"] = atom["page"]
            props["来源知识点"] = self._remap_yaml_wikilink_list(src_props["来源知识点"])

        if kind == "problem":
            for opt_key in ("source_activity_label", "optional", "problem_role"):
                if opt_key in src_props:
                    props[opt_key] = src_props[opt_key]
        ok, reason = verify_verbatim_body(src_body.strip(), rewritten_body)
        if not ok:
            self.errors.append({"kind": "chunk_body_mutated", "path": dst_path, "reason": reason})
        current_local = (self.migration_data or {}).get("current_local_data", {}).get(lid)
        if current_local:
            envelope = current_local.get("envelope")
            if envelope:
                rewritten_body = envelope["prefix"] + rewritten_body + envelope["suffix"]
                props["来源"] = current_local["sources"]
            for fragment in current_local["protected_fragments"]:
                from reviewed_chunks_migration import rebase_protected_fragment
                fragment = rebase_protected_fragment(fragment, current_local["old_path"], dst_path,
                                                     (self.migration_data or {}).get("reviewed_redirects", {}))
                if fragment not in rewritten_body:
                    rewritten_body += "\n\n" + fragment
        old_front = (self.migration_data or {}).get("preserved_frontmatter", {}).get(dst_path)
        if current_local:
            old_front = current_local["frontmatter"]
        if old_front is not None:
            from reviewed_chunks_migration import render_preserved_frontmatter
            front = render_preserved_frontmatter(props, old_front)
        else:
            preserved = (self.migration_data or {}).get("preserved_properties", {}).get(dst_path, {})
            props = {**props, **{k: preserved[k] for k in sorted(preserved) if k not in props}}
            front = _render_frontmatter(props)
        replay_front = self._preserve_replay_yaml(dst_path, props, rewritten_body)
        if replay_front is not None:
            self.outputs[dst_path] = replay_front
        else:
            self.outputs[dst_path] = (front + rewritten_body + "\n").encode("utf-8")

    def _render_passthrough_organizer(self, src_rel: str, *, role: str, meta: dict[str, Any]) -> None:
        dst_path = self.local_path_to_global_path[src_rel]
        raw_text = self.inputs[src_rel].decode("utf-8-sig")
        fm_raw, src_body = _split_frontmatter(raw_text)
        src_props = _parse_yaml_map(fm_raw)
        rewritten_body = self._rewrite_body_links_only(src_body.strip(), src_rel, dst_path)

        ok, reason = verify_verbatim_body(src_body.strip(), rewritten_body)
        if not ok:
            self.errors.append({"kind": "chunk_body_mutated", "path": dst_path, "reason": reason})

        props: dict[str, Any] = {}
        if role == "lesson-unit":
            kp_gids = [self.local_id_to_global_id[k] for k in meta.get("knowledge_local_ids", [])]
            props = {
                "id": f"{self.sid}:{meta['lesson_key']}:unit",
                "node_type": "organizer",
                "view": "knowledge",
                "organizer_role": "lesson-unit",
                "system_id": self.sid,
                "source_id": self.sid,
                "source": self.label,
                "source_organizer_key": meta["lesson_key"],
                "knowledge_id": kp_gids[0] if kp_gids else None,
                "knowledge_ids": kp_gids,
                "title": src_props.get("title", meta["title"]),
                "learning_objective": src_props.get("learning_objective", ""),
                "所属组织": self._remap_yaml_wikilink_list(src_props.get("所属组织", [])),
            }
            if meta.get("presentation") == "whole-source":
                if src_props.get("presentation") != "whole-source":
                    raise ValueError("整篇阅读呈现标记与切分报告不一致")
                props["presentation"] = "whole-source"
            if src_props.get("相关练习组织"):
                props["相关练习组织"] = self._remap_yaml_wikilink_list(src_props["相关练习组织"])
            if src_props.get("相关练习组织（范围关联）"):
                props["相关练习组织（范围关联）"] = self._remap_yaml_wikilink_list(src_props["相关练习组织（范围关联）"])
            if src_props.get("canvas"):
                targets = src_props["canvas"]
                if not isinstance(targets, list):
                    raise ValueError("课时 canvas 必须为已声明单源 Canvas 双链列表")
                for target in targets:
                    match = re.fullmatch(r"\[\[([^\]|#]+)\]\]", str(target))
                    rel = match.group(1) if match else ""
                    if rel not in self.source_canvas_files:
                        raise ValueError("课时引用未声明或不存在的单源 Canvas: " + str(target))
                props["canvas"] = self._remap_yaml_wikilink_list(targets)
            for field in ("chapter_key", "chapter_title", "section_key", "section_title", "unit_role", "canvas_eligible", "source_activity_label"):
                if field in src_props:
                    props[field] = src_props[field]
        elif role == "exercise-page":
            q_gids = [self.local_id_to_global_id[q] for q in meta.get("question_local_ids", [])]
            props = {
                "id": f"{self.sid}:{meta['page_key']}:question",
                "node_type": "organizer",
                "view": "question",
                "source_id": self.sid,
                "system_id": self.sid,
                "source": self.label,
                "title": src_props.get("title", meta["title"]),
                "organizer_role": "source-exercise-page",
                "source_order_preserved": True,
                "classification_dimension": src_props.get("classification_dimension", "chapter"),
                "member_atom_ids": q_gids,
            }
            if src_props.get("所属组织"):
                props["所属组织"] = self._remap_yaml_wikilink_list(src_props["所属组织"])
            if src_props.get("相关知识组织"):
                props["相关知识组织"] = self._remap_yaml_wikilink_list(src_props["相关知识组织"])
        else:
            props = {
                "id": f"{self.sid}:organization-layer",
                "node_type": "organization-layer",
                "system_id": self.sid,
                "source_id": self.sid,
                "source": self.label,
                "title": self.system,
            }

        if role == "exposition-view":
            gkid = self.local_id_to_global_id[meta["knowledge_local_id"]]
            props = {
                "id": f"{self.sid}:{meta['local_id']}", "node_type": "organizer", "view": "knowledge",
                "organizer_role": "source-exposition-view", "knowledge_id": gkid, "knowledge_ids": [gkid],
                "lesson_key": meta["lesson_key"], "source_id": self.sid, "system_name": self.system,
                "source": self.label, "title": meta.get("title") or src_props.get("title") or Path(src_rel).stem,
            }
        if role == "source-reader":
            props = {k: v for k, v in src_props.items() if k != "local_id"}
            props["id"] = f"{self.sid}:{src_props.get('local_id', src_rel)}"
            for key, value in list(props.items()):
                if isinstance(value, list):
                    props[key] = self._remap_yaml_wikilink_list(value)
                elif isinstance(value, str) and value.startswith("[["):
                    props[key] = self._remap_yaml_wikilink_scalar(value)
        envelope = (self.migration_data or {}).get("organizer_envelopes", {}).get(dst_path)
        if envelope:
            rewritten_body = envelope["prefix"] + rewritten_body + envelope["suffix"]
        old_front = (self.migration_data or {}).get("preserved_frontmatter", {}).get(dst_path)
        if old_front is not None:
            from reviewed_chunks_migration import render_preserved_frontmatter
            front = render_preserved_frontmatter(props, old_front)
        else:
            preserved = (self.migration_data or {}).get("preserved_properties", {}).get(dst_path, {})
            props = {**props, **{k: preserved[k] for k in sorted(preserved) if k not in props}}
            front = _render_frontmatter(props)
        replay_front = self._preserve_replay_yaml(dst_path, props, rewritten_body)
        if replay_front is not None:
            self.outputs[dst_path] = replay_front
        else:
            self.outputs[dst_path] = (front + rewritten_body + "\n").encode("utf-8")

    def _write_provenance_and_indexes(self, org_rel: str) -> None:
        # Archive original chunks package verbatim (including chunking-report.json/.md)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel, data in sorted(self.archive_inputs.items()):
                info = zipfile.ZipInfo(rel, (1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, data)
            for rf in sorted(REPORT_FILES):
                p = self.chunk_root / rf
                if p.is_file():
                    info = zipfile.ZipInfo(rf, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    zf.writestr(info, p.read_bytes())
        self.outputs[f"{self.output}/.mathmap-linker/source-archives/{self.sid}.zip"] = archive.getvalue()
        if self.canvas_snapshot_update:
            history = f"{self.output}/.mathmap-linker/source-history/{self.sid}/{self.canvas_snapshot_update['previous_inventory_sha256']}"
            for suffix, original in (("source.json", self.target / f".mathmap-linker/sources/{self.sid}.json"),
                                     ("source.zip", self.target / f".mathmap-linker/source-archives/{self.sid}.zip")):
                if original.is_file():
                    self.outputs[f"{history}/{suffix}"] = original.read_bytes()

        # Source provenance JSON
        provenance = {
            "source_id": self.sid,
            "source": self.label,
            "system_name": self.system,
            "source_format": CHUNKS_CONTRACT,
            "atom_contract": CHUNKS_CONTRACT,
            "naming_policy": NAMING_POLICY_PREFIXED_BOUND,
            "body_immutability_policy": VERBATIM_POLICY,
            "canvas_handoff": "mathmap-linker-agent:mathmap-canvas-fusion",
            "source_canvas_files": sorted(self.source_canvas_files),
            "inventory_sha256": self.inventory_sha256,
            "input_inventory": self.inventory,
            "local_to_global_ids": self.local_id_to_global_id,
            "local_to_global_paths": self.local_path_to_global_path,
            "units": self.units,
            "lessons": self.chunk_report["lessons"],
            "exercise_pages": self.chunk_report["exercise_pages"],
            "organization_page": f"{self.output}/{org_rel}",
            "relations": [
                {
                    "type": r["type"],
                    "from_id": self.local_id_to_global_id.get(r["from_local_id"], r["from_local_id"]),
                    "to_id": self.local_id_to_global_id.get(r["to_local_id"], r["to_local_id"]),
                    "evidence": r.get("evidence", {}),
                }
                for r in self.chunk_report.get("relations", [])
            ],
            "assets": self.assets,
        }
        if self.migration_data:
            provenance["chunks_migration"] = self.migration_data
        elif not self.prior_record or "source_report_sha256" in self.prior_record:
            provenance["source_report_sha256"] = sha256_bytes((self.chunk_root / "chunking-report.json").read_bytes())
        for key in ("subject_profile", "source_scope", "layout_contract"):
            if key in self.chunk_report["book"]:
                provenance[key] = self.chunk_report["book"][key]
        provenance["active_lessons"] = self._active_lesson_manifest()
        provenance["exposition_views"] = self._exposition_manifest()
        if self.chunk_report.get("full_book_reader"):
            provenance["full_book_reader"] = {
                "root_path": self.local_path_to_global_path[self.reader_paths[0]] if self.reader_paths else f"{self.output}/{org_rel}",
                "chapter_paths": [self.local_path_to_global_path[p] for p in self.reader_paths[1:]],
            }
        self.outputs[f"{self.output}/.mathmap-linker/sources/{self.sid}.json"] = _json_bytes(provenance)

        # Update Mathmap/索引.md bounded block
        index_path = f"{self.output}/索引.md"
        index_text = (self.vault / index_path).read_text(encoding="utf-8") if (self.vault / index_path).is_file() else "# Mathmap\n"
        begin, end = f"<!-- mathmap-source:{self.sid}:begin -->", f"<!-- mathmap-source:{self.sid}:end -->"
        org_global = f"{self.output}/{org_rel}"
        org_link = os.path.relpath(org_global, str(Path(index_path).parent)).replace(os.sep, "/")
        scope = self.chunk_report["book"].get("source_scope", {})
        pages = scope.get("printed_pages")
        label = f"教材节选与目录（第 {pages[0]}–{pages[1]} 页）" if pages else "全书组织与目录"
        entry = f"{begin}\n## {self.label}\n\n- [{label}]({quote(org_link, safe='/.-_')})\n\n{end}"
        if begin in index_text:
            index_text = re.sub(re.escape(begin) + r".*?" + re.escape(end), lambda _: entry, index_text, flags=re.S)
        else:
            index_text = index_text.rstrip() + "\n\n" + entry + "\n"
        self.outputs[index_path] = index_text.encode("utf-8")

    def _audit(self) -> None:
        # 1. Zero Canvas guarantee in Linker book-chunks-v2 import
        for path in self.outputs:
            if path.endswith(".canvas"):
                self.errors.append({"kind": "canvas_forbidden_in_linker", "path": path})

        # 2. Check all local Markdown links resolve and zero embed cycles
        embed_edges: list[tuple[str, str]] = []
        for path, data in self.outputs.items():
            if not path.endswith(".md"):
                continue
            text = data.decode("utf-8")
            _, body_text = _split_frontmatter(text)
            for protected, chunk in _prose_parts(body_text):
                if protected:
                    continue
                for m in MD_RE.finditer(chunk):
                    raw, _ = _markdown_destination(m.group(2))
                    decoded = unquote(raw).partition("#")[0]
                    if not decoded or urlsplit(decoded).scheme:
                        continue
                    abs_t = (self.vault / Path(path).parent / decoded).resolve()
                    if not abs_t.is_relative_to(self.target):
                        self.errors.append({"kind": "target_outside_mathmap", "path": path, "target": raw})
                        continue
                    rel_t = abs_t.relative_to(self.vault).as_posix()
                    if rel_t not in self.outputs and not abs_t.is_file():
                        self.errors.append({"kind": "broken_target", "path": path, "target": raw})
                    elif m.group(1).startswith("![") and rel_t.endswith(".md"):
                        embed_edges.append((path, rel_t))
        if _has_cycle(embed_edges):
            self.errors.append({"kind": "note_embed_cycle"})

        # 3. Conflict detection against existing unmanaged/hand-edited vault files
        allowed_shared = {
            f"{self.output}/索引.md",
            f"{self.output}/{KP_LEDGER}",
            f"{self.output}/{EXERCISE_LEDGER}",
        } | self.shared_merge_paths

        reviewed_overwrites = {p: r["sha256"] for p, r in (self.migration_data or {}).get("reviewed_current_versions", {}).items()}
        reviewed_overwrites.update((self.migration_data or {}).get("metadata_baselines", {}))
        for path, data in self.outputs.items():
            abs_p = local_path(self.vault, path)
            cur_bytes = abs_p.read_bytes() if abs_p.is_file() else None
            cur_sha = sha256_bytes(cur_bytes) if cur_bytes is not None else None
            self.expected[path] = cur_sha
            if cur_bytes == data:
                continue
            if cur_bytes is not None and path not in allowed_shared and reviewed_overwrites.get(path) != cur_sha:
                reg_sha = self.state["files"].get(path)
                owners = set(self.state["owners"].get(path, []))
                if reg_sha != cur_sha:
                    self.conflicts.append({"destination": path, "reason": "既有内容未经登记或已被手工修改"})
                elif owners - {self.sid}:
                    self.conflicts.append({"destination": path, "reason": "跨来源同名冲突，需通过 merge_review.shared_bindings 显式审核"})

        # Prepare updated registry state in memory
        self.state["sources"][self.sid] = {
            "label": self.label,
            "source_format": CHUNKS_CONTRACT,
            "inventory_sha256": self.inventory_sha256,
        }
        for path, data in self.outputs.items():
            self.state["files"][path] = sha256_bytes(data)
            self.state["owners"][path] = sorted(set(self.state["owners"].get(path, [])) | {self.sid})

    def _active_lesson_manifest(self) -> list[dict[str, Any]]:
        return [{"path": self.local_path_to_global_path[entry["path"]],
                 "sha256": sha256_bytes(self.outputs[self.local_path_to_global_path[entry["path"]]])}
                for entry in self.chunk_report["lessons"]]

    def _exposition_manifest(self) -> list[dict[str, Any]]:
        return [{"local_id": entry["local_id"],
                 "lesson_key": entry.get("lesson_key"),
                 "source_ranges": entry.get("source_ranges", []),
                 "source_body_sha256": entry.get("source_body_sha256", entry.get("body_sha256")),
                 "path": self.local_path_to_global_path[entry["path"]],
                 "sha256": sha256_bytes(self.outputs[self.local_path_to_global_path[entry["path"]]]),
                 "knowledge_id": self.local_id_to_global_id[entry["knowledge_local_id"]]}
                for entry in self.exposition_view_records]

    def report(self) -> dict[str, Any]:
        changed = [p for p, b in self.outputs.items() if self.expected.get(p) != sha256_bytes(b)]
        return {
            "source_id": self.sid,
            "source": self.label,
            "source_format": CHUNKS_CONTRACT,
            "naming_policy": NAMING_POLICY_PREFIXED_BOUND,
            "body_immutability_policy": VERBATIM_POLICY,
            "canvas_generated": False,
            "system_name": self.system,
            "active_lessons": self._active_lesson_manifest(),
            "exposition_views": self._exposition_manifest(),
            "source_canvas_files": sorted(self.source_canvas_files),
            "canvas_handoff": "mathmap-linker-agent:mathmap-canvas-fusion",
            "mode": "dry-run",
            "applied": False,
            "summary": {
                "source_files": len(self.inputs),
                "atoms": dict(Counter(u["kind"] for u in self.units.values())),
                "lessons": len(self.chunk_report["lessons"]),
                "exercise_pages": len(self.chunk_report["exercise_pages"]),
                "assets": len(self.assets),
                "create": sum(self.expected.get(p) is None for p in changed),
                "update": sum(self.expected.get(p) is not None for p in changed),
                "unchanged": len(self.outputs) - len(changed),
                "audit_errors": len(self.errors),
                "conflicts": len(self.conflicts),
            },
            "errors": self.errors,
            "warnings": self.warnings,
            "conflicts": self.conflicts,
            "upstream_defect_report": build_upstream_defect_report(self.sid, str(self.chunk_root), self.upstream_defects)
            if self.upstream_defects
            else None,
            "changes": [{"destination": p, "sha256": sha256_bytes(self.outputs[p])} for p in changed],
        }

    def apply(self) -> dict[str, Any]:
        from textbook_review import require_approved_package
        require_approved_package(self.chunk_root, vault=self.vault, destination=self.target)
        if self.errors or self.conflicts:
            raise RuntimeError(f"存在审计错误或冲突，拒绝写入: errors={len(self.errors)}, conflicts={len(self.conflicts)}")
        cur_state = (self.vault / self.state_path).read_bytes() if (self.vault / self.state_path).is_file() else None
        if cur_state != self.state_original:
            raise RuntimeError("规划后导入注册表发生变化，请重新规划")
        for path, expected in self.canvas_update_preconditions.items():
            current = self.vault / path
            if not current.is_file() or sha256_bytes(current.read_bytes()) != expected:
                raise RuntimeError("Canvas ownership/layout changed after planning: " + path)

        backup = self.target / ".mathmap-linker/backups" / self.run_id
        rep = self.report()
        atomic_write_json(backup / "plan.json", rep)
        for folder in ELEVEN_CONTENT_FOLDERS:
            if folder in {"公式总结", "问题归类"}:
                continue
            (self.target / folder).mkdir(parents=True, exist_ok=True)

        originals: dict[str, bytes | None] = {}
        for path, data in self.outputs.items():
            if self.expected[path] == sha256_bytes(data):
                continue
            abs_p = local_path(self.vault, path)
            originals[path] = abs_p.read_bytes() if abs_p.is_file() else None
            if abs_p.is_file():
                saved = backup / abs_p.relative_to(self.target)
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(abs_p, saved)
        if cur_state is not None:
            _atomic_write_bytes(backup / "import-registry.json", cur_state)

        written: list[str] = []
        reg_written = False
        try:
            for path in originals:
                abs_p = local_path(self.vault, path)
                _atomic_write_bytes(abs_p, self.outputs[path])
                written.append(path)
            _atomic_write_bytes(self.vault / self.state_path, _json_bytes(self.state))
            reg_written = True
        except BaseException:
            if reg_written:
                if cur_state is None:
                    (self.vault / self.state_path).unlink(missing_ok=True)
                else:
                    _atomic_write_bytes(self.vault / self.state_path, cur_state)
            for path in reversed(written):
                abs_p = local_path(self.vault, path)
                if originals[path] is None:
                    abs_p.unlink(missing_ok=True)
                else:
                    _atomic_write_bytes(abs_p, originals[path])  # type: ignore[arg-type]
            raise

        rep.update({"mode": "apply", "applied": True, "backup": str(backup)})
        atomic_write_json(backup / "result.json", rep)
        return rep


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vault", type=Path)
    parser.add_argument("chunk_root", type=Path)
    parser.add_argument("--output", default="Mathmap")
    parser.add_argument("--merge-review", type=Path, help="Optional reviewed cross-source shared_bindings JSON")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--canvas-only-update", action="store_true", help="Permit a hash-bound source snapshot update when only existing Canvas bytes changed")
    parser.add_argument("--plan-out", type=Path)
    args = parser.parse_args(argv)

    merge_rev = json.loads(args.merge_review.read_text(encoding="utf-8-sig")) if args.merge_review else None
    try:
        importer = BookChunksImport(args.vault, args.chunk_root, output=args.output, merge_review=merge_rev, canvas_only_update=args.canvas_only_update)
        report = importer.apply() if args.apply else importer.report()
        if args.plan_out:
            atomic_write_json(args.plan_out, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["errors"] or report["conflicts"]:
            return 1
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    import sys

    raise SystemExit(main())
