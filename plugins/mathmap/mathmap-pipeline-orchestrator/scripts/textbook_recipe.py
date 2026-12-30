"""Adapt the existing textbook tools to the durable, subject-bound runner."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pipeline_state import STAGES, _atomic_write_json, load_state
from runtime_guard import MATHMAP_PLUGINS, require_state
from subject_profiles import content_directory
from textbook_review import ACTION, review_path, publish_package, require_approved_package


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def plan_steps(run_dir: Path, lock: dict, spec_path: Path) -> list[dict]:
    spec = _read(spec_path)
    for key in ("source_id", "source_label", "system_name"):
        if not isinstance(spec.get(key), str) or not spec[key].strip():
            raise ValueError(f"教材配方缺少 {key}")
    vault = lock["target"]["path"]
    source = lock["source"]["path"]
    chunks = review_path(Path(vault), spec)
    report = chunks / "chunking-report.json"
    result = {stage: run_dir / f"textbook-{stage}.json" for stage in ("cut", "gate1", "link", "gate2", "curate", "gate3")}
    common = [sys.executable, str(Path(__file__).resolve())]
    gate = [sys.executable, str(Path(__file__).with_name("quality_gate.py"))]
    layout_path = None
    if spec.get("layout_spec"):
        if isinstance(spec["layout_spec"], dict):
            layout_path = run_dir / "canvas-layout-spec.json"
            _atomic_write_json(layout_path, spec["layout_spec"])
        else:
            layout_path = Path(spec["layout_spec"]).resolve()
    final_args = ["--layout-spec", str(layout_path)] if layout_path else []

    def recipe(stage: str) -> list[str]:
        return common + [stage, str(run_dir), str(spec_path), str(result[stage])]

    def step(number: int, name: str, argv: list[str], *inputs: str | Path) -> dict:
        return {"id": f"textbook-{name}", "stage": STAGES[number], "argv": argv,
                "inputs": [str(spec_path), *(str(p) for p in inputs)], "outputs": [str(result[name])],
                "result": str(result[name]), "complete_stage": True, "timeout_seconds": 1800}

    cut = step(1, "cut", recipe("cut"), source)
    cut.update(handoff_codes=[2], review_action="查看本步骤日志中的审核文档路径，完成语义审阅后续跑")
    cut["outputs"].append(str(report))
    if spec.get("prepared_package"):
        cut["inputs"].append(str(Path(spec["prepared_package"]) / "chunking-report.json"))
    link = step(3, "link", recipe("link"), report)
    link["requires_approval"] = {
        "action": ACTION, "destination": str(Path(vault) / content_directory(Path(vault))),
        "scope": "本书完整切分包：原子、组织层、课时、习题解析、附件与单源画布",
        "review_package": str(chunks),
        "review_entry": str(chunks.with_name(chunks.name + "（切分审核）.md")),
    }
    return [
        cut,
        step(2, "gate1", gate + ["chunks", str(chunks), "--out", str(result["gate1"])], report),
        link,
        step(4, "gate2", gate + ["linker", str(result["link"]), "--vault", vault, "--chunk-out", str(chunks),
                                 "--source-id", spec["source_id"], "--out", str(result["gate2"])], result["link"], report),
        step(5, "curate", recipe("curate"), report),
        step(6, "gate3", gate + ["final", vault, "--system", spec["system_name"], "--check-catalog",
                                 *final_args, "--out", str(result["gate3"])], report, *([layout_path] if layout_path else [])),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("cut", "link", "curate"))
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("spec", type=Path)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    state = load_state(args.run_dir)
    require_state(state)
    lock = state["runtime_lock"]
    spec = _read(args.spec)
    root = args.run_dir.resolve()
    vault = Path(lock["target"]["path"])
    chunks, staging = review_path(vault, spec), root / "staging"
    working_chunks = root / "chunks"
    subject = lock.get("subject_profile", {}).get("key", "math")
    for name in ("book-cardification", "mathmap-curator-agent", "mathmap-linker-agent"):
        sys.path.insert(0, str(MATHMAP_PLUGINS / name / "scripts"))
    legacy_chunks = MATHMAP_PLUGINS.parent / "弃用/book-llmwiki-chunks-agent/scripts"
    if legacy_chunks.is_dir():
        sys.path.insert(0, str(legacy_chunks))

    if args.stage == "cut":
        from run_chunks_pipeline import run_pipeline
        from validate_chunks import validate_chunk_corpus
        from generate_report import generate_chunking_report
        from canvas_updater import build_full_scope_canvases

        if spec.get("prepared_package"):
            prepared = Path(spec["prepared_package"]).resolve()
            package = _read(prepared / "chunking-report.json")
            book = package["book"]
            if (book["source_id"] != spec["source_id"] or book["system_name"] != spec["system_name"]
                    or book.get("source_scope") != spec.get("source_scope")
                    or book.get("source_sha256") != lock["source"]["sha256"]):
                raise ValueError("已完成切分包与本轮来源、整册身份或范围不一致")
            review = publish_package(vault, prepared, root, spec)
            _atomic_write_json(args.result, {"status": "awaiting_user_review", "review": review})
            return 0

        code, result = run_pipeline(staging, working_chunks, source=Path(lock["source"]["path"]), subject=subject,
                                    source_id=spec["source_id"], source_label=spec["source_label"],
                                    system_name=spec["system_name"], book_title=spec.get("book_title"),
                                    source_scope=spec.get("source_scope"), require_lint=spec.get("require_lint", True),
                                    strict_gleaning=True, layout_contract=spec.get("layout_contract", "hierarchical-v1"))
        if code:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return code
        result["source_canvas"] = build_full_scope_canvases(
            working_chunks, spec["system_name"], output_dir=".", apply=True,
            backup_dir=root / "backups" / f"source-canvas-{time.time_ns()}",
            layout_spec=(spec["layout_spec"] if isinstance(spec.get("layout_spec"), dict) else _read(Path(spec["layout_spec"]))) if spec.get("layout_spec") else None,
        )
        generate_chunking_report(working_chunks, staging)
        result["audit"] = validate_chunk_corpus(working_chunks, staging, refresh_report=True)
        if result["audit"]["status"] != "passed":
            raise ValueError(f"建图后切分包校验失败: {result['audit']['errors'][:5]}")
        result["review"] = publish_package(vault, working_chunks, root, spec)
    elif args.stage == "link":
        from fuse_master_canvas import fuse_master_canvas
        from import_book_chunks import BookChunksImport
        from migrate_source_canvases import migrate_source_canvases

        require_approved_package(chunks, vault=vault, destination=vault / content_directory(vault))
        importer = BookChunksImport(vault, chunks, canvas_only_update=True)
        if importer.sid != spec["source_id"] or importer.system != spec["system_name"]:
            raise ValueError("入库来源与锁定教材配方不一致")
        result = importer.apply()
        if result.get("errors") or result.get("conflicts"):
            raise ValueError(f"入库校验失败: {result.get('errors') or result.get('conflicts')}")
        migration = migrate_source_canvases(vault, chunks, source_id=importer.sid, system_name=importer.system, apply=True)
        if migration["status"] not in {"applied", "no_changes"}:
            raise ValueError(f"单源画布迁移失败: {migration}")
        result["source_canvas_migration"] = migration
        result["master_canvas"] = fuse_master_canvas(vault, apply=True)
    else:
        from backlink_sync import run_backlink_sync
        from knowledge_catalog import sync_catalog
        from schema_normalizer import run_normalizer

        normalization = run_normalizer(vault, apply=True, backup_dir=root / "backups" / f"schema-{time.time_ns()}", sync_registry=True)
        result = run_backlink_sync(vault, apply=True, backup_dir=root / "backups" / f"backlinks-{time.time_ns()}", sync_registry=True)
        result["static_schema"] = normalization
        result["knowledge_catalog"] = sync_catalog(vault)
    _atomic_write_json(args.result, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
