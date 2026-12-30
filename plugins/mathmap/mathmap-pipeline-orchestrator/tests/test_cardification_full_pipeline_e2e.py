"""Full E2E sandbox test: Orchestrator -> book-cardification v2 -> Gate 1 -> Linker -> Gate 2 -> Curator."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

MATHMAP_PLUGINS = Path(__file__).resolve().parents[2]
ORCH_SCRIPTS = MATHMAP_PLUGINS / "mathmap-pipeline-orchestrator/scripts"
CARD_SCRIPTS = MATHMAP_PLUGINS / "book-cardification/scripts"
LINKER_SCRIPTS = MATHMAP_PLUGINS / "mathmap-linker-agent/scripts"
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
for _p in (ORCH_SCRIPTS, CARD_SCRIPTS, LINKER_SCRIPTS, CURATOR_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from backlink_sync import run_backlink_sync
from common import write_json
from emit_cards import emit_book_cards
from import_cardification import CardificationImport
from plan_processing import build_processing_plan, write_processing_plan
from quality_gate import evaluate_gate1_chunks, evaluate_gate2_linker
from render_pdf_pages import render_pdf


def _make_pdf(pdf_path: Path) -> None:
    img = Image.new("RGB", (1000, 1400), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 100, 900, 400], fill=(235, 245, 255), outline=(40, 80, 180), width=3)
    draw.ellipse([150, 500, 500, 800], outline=(180, 50, 50), width=3)
    img.save(pdf_path, format="PDF")


class TestCardificationFullPipelineE2E(unittest.TestCase):
    def test_orchestrator_to_cardification_gate1_linker_gate2_curator_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run_dir = root / "run"
            vault = root / "vault"
            (vault / "Mathmap").mkdir(parents=True)
            subprocess.run(["git", "init", "-b", "main", str(vault)], check=True, capture_output=True)

            # Stage 0: Orchestrator plans a summary handbook -> defaults to book-cardification-agent
            src_md = root / "2026高中知识清单数学.md"
            src_md.write_text(
                "# 第一章 集合\n## 知识清单\n## 核心考点\n## 知识点 1 集合的含义\n## 辨析比较\n",
                encoding="utf-8",
            )
            plan = build_processing_plan(src_md)
            self.assertEqual(plan["agents"]["primary"], "book-cardification-agent")
            self.assertEqual(plan["cardification_profile"], "summary-checklist")
            self.assertFalse(plan["canvas_policy"]["canvas_eligible"])
            tasks = {t["id"]: t for t in plan["task_graph"]}
            self.assertEqual(tasks["pre_ingest_audit"]["depends_on"], ["gate1_cardification"])
            self.assertEqual(tasks["linker_import"]["depends_on"], ["pre_ingest_audit"])
            plan_json, _ = write_processing_plan(plan, run_dir)

            # Stage 1: book-cardification reads processing-plan.json & builds v2 cards (知识图谱 + 二次理解 + 知识点 + Q/A)
            pdf = root / "2026高中知识清单数学.pdf"
            _make_pdf(pdf)
            book_dir = root / "2026高中知识清单数学"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf, work_dir, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
            write_json(
                work_dir / "windows/window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {
                                    "block_id": "p0001-b01",
                                    "reading_order": 1,
                                    "block_type": "heading",
                                    "heading_level": 2,
                                    "title": "1.1 集合",
                                    "bbox": [40, 50, 90, 600],
                                    "markdown": "",
                                },
                                {
                                    "block_id": "p0001-b02",
                                    "reading_order": 2,
                                    "block_type": "knowledge_map",
                                    "title": "集合知识图谱",
                                    "bbox": [100, 100, 350, 850],
                                    "markdown": "{{FIG:1}}",
                                    "figures": [
                                        {"fig_index": 1, "bbox": [110, 110, 340, 840], "caption": "集合导图", "figure_type": "mindmap"}
                                    ],
                                },
                                {
                                    "block_id": "p0001-b03",
                                    "reading_order": 3,
                                    "block_type": "knowledge",
                                    "title": "集合与元素的关系",
                                    "learning_objective": "理解集合的定义与属于关系。",
                                    "bbox": [360, 100, 520, 850],
                                    "markdown": "把研究对象统称为**元素**，由元素组成的总体叫做**集合**。",
                                },
                                {
                                    "block_id": "p0001-b04",
                                    "reading_order": 4,
                                    "block_type": "deep_understanding",
                                    "source_column": "深度剖析",
                                    "title": "元素互异性的深层含义",
                                    "related_block_ids": ["p0001-b03"],
                                    "bbox": [530, 100, 680, 850],
                                    "markdown": "集合中相同对象只算一个元素。",
                                },
                            ],
                        }
                    ],
                },
            )
            emit_book_cards(
                book_dir,
                book_title="2026高中知识清单数学",
                source_label="2026版《高中知识清单·数学》",
                subject_code="070",
                processing_plan_path=plan_json,
                render_overlays=True,
            )

            # Seed an existing canonical explanatory knowledge point in the vault so Stage 2.5 aligns against it
            (vault / "Mathmap/知识点").mkdir(parents=True, exist_ok=True)
            (vault / "Mathmap/知识点/知识点-集合与元素的关系.md").write_text(
                '---\nid: "K001"\nkind: "knowledge"\ntitle: "集合与元素的关系"\nknowledge_number: 1\n'
                'learning_objective: "理解集合的定义与属于关系。"\n---\n教材原讲解正文。\n',
                encoding="utf-8",
            )

            # Stage 2: Gate 1 validates book-cardification package via validate_cards.py + zero Canvas
            g1 = evaluate_gate1_chunks(book_dir)
            self.assertTrue(g1["passed"], g1)
            self.assertEqual(g1["source_kind"], "book-cardification-v2")
            self.assertEqual(g1["score"], 100)

            # Stage 2.5: Pre-ingest audit compares directories, dedups, aligns summary -> explanatory K
            from pre_ingest_audit import run_pre_ingest_audit
            from knowledge_catalog import sync_catalog
            from reachability_audit import run_reachability_audit

            pre = run_pre_ingest_audit(vault, book_dir, output_dir="Mathmap", out_dir=run_dir / "pre-ingest")
            self.assertEqual(pre["summary"]["knowledge_role"], "summary")
            self.assertEqual(pre["summary"]["missing_explanatory_gaps_count"], 0)
            self.assertEqual(pre["summary"]["decision_counts"].get("MATCHED"), 1)
            align_review = {
                "schema_version": "kg-alignment-review/v1",
                "status": "approved",
                "entries": [
                    {
                        "local_id": pre["knowledge_alignments"][0]["local_id"],
                        "decision": "MATCHED",
                        "targets": ["知识点/知识点-集合与元素的关系.md"],
                    }
                ],
            }

            # Stage 2.5 is checked before execution as well as on stage advance.
            from pipeline_state import (init_run, advance_stage, approve_pre_ingest_review,
                                        require_pre_ingest_review, STAGES)
            prepared = build_processing_plan(book_dir)
            self.assertEqual(prepared["subject"], "math")
            self.assertEqual(prepared["knowledge_profile"]["kind"], "summary")
            self.assertEqual([t["id"] for t in prepared["task_graph"]][:3],
                             ["review_existing_package", "gate1_cardification", "pre_ingest_audit"])
            with self.assertRaises(ValueError):
                build_processing_plan(book_dir, explicit_subject="physics")
            audit_run = root / "audit-run"
            init_run(audit_run, source=str(book_dir), route="summary-knowledge", target_vault=str(vault))
            gate_file = run_dir / "gate1.json"
            write_json(gate_file, g1)
            for stage in STAGES[:3]:
                advance_stage(audit_run, stage, artifact=str(gate_file) if stage == STAGES[2] else None)
            with self.assertRaisesRegex(RuntimeError, "2.5"):
                advance_stage(audit_run, STAGES[3], force=True)
            table = run_dir / "alignment.json"
            write_json(table, align_review)
            plan_file = run_dir / "pre-ingest/pre-ingest-plan.json"
            with self.assertRaises(RuntimeError):
                approve_pre_ingest_review(audit_run, plan_artifact=plan_file, alignment_artifact=table)
            checked = run_pre_ingest_audit(vault, book_dir, alignment_review_path=table,
                                           out_dir=run_dir / "pre-ingest")
            self.assertTrue(checked["virtual_reachability"]["passed"], checked["virtual_reachability"])
            approved = approve_pre_ingest_review(audit_run, plan_artifact=plan_file, alignment_artifact=table)
            argv = [sys.executable, str(LINKER_SCRIPTS / "import_cardification.py"),
                    str(vault), str(book_dir), "--alignment-review", str(table)]
            require_pre_ingest_review(approved, {"argv": argv})
            with self.assertRaises(RuntimeError):
                require_pre_ingest_review(approved, {"argv": argv[:-1] + [str(gate_file)]})
            for artifact in (table, plan_file, book_dir / pre["knowledge_alignments"][0]["src_rel"]):
                original = artifact.read_bytes()
                artifact.write_bytes(original + b" ")
                with self.assertRaises(RuntimeError):
                    advance_stage(audit_run, STAGES[3])
                artifact.write_bytes(original)
            advance_stage(audit_run, STAGES[3])

            # Stage 3: Linker imports cardification package verbatim into 总结性知识点/ without overwriting 知识点/
            linker_res = CardificationImport(
                vault,
                book_dir,
                output="Mathmap",
                source_id="e2e-checklist",
                alignment_review=align_review,
            ).apply()
            self.assertTrue(linker_res["applied"], linker_res)
            linker_res_path = run_dir / "linker-result.json"
            linker_res_path.write_text(json.dumps(linker_res, ensure_ascii=False, indent=2), encoding="utf-8")

            # Original canonical explanatory K now projects 来源总结 while preserving its original prose!
            orig_k_text = (vault / "Mathmap/知识点/知识点-集合与元素的关系.md").read_text(encoding="utf-8")
            self.assertIn("教材原讲解正文", orig_k_text)
            self.assertIn("来源总结:", orig_k_text)
            self.assertEqual(len(list((vault / "Mathmap/总结性知识点").glob("总结-集合与元素的关系（*）.md"))), 1)

            # Stage 4: Gate 2 validates verbatim policy, zero Canvas, source record, and repeat-dry-run idempotency
            g2 = evaluate_gate2_linker(linker_res_path, vault, "e2e-checklist", chunk_out=book_dir)
            self.assertTrue(g2["passed"], g2)
            self.assertEqual(g2["source_format"], "book-cardification-v2")
            self.assertTrue(g2["idempotent"])

            # Stage 5: Curator backlink sync + reachability audit (zero islands)
            bl = run_backlink_sync(vault, apply=True, backup_dir=root / "curator_backup")
            self.assertTrue(bl["applied"])
            deep_note = (vault / "Mathmap/二次理解/二次理解-元素互异性的深层含义.md").read_text(encoding="utf-8")
            self.assertIn("被引用:", deep_note)
            self.assertIn("总结-集合与元素的关系", deep_note)
            self.assertEqual(list((vault / "Mathmap").rglob("*.canvas")), [])

            reach = run_reachability_audit(vault, output_dir="Mathmap")
            self.assertTrue(reach["passed"], msg=json.dumps(reach, ensure_ascii=False, indent=2))
            self.assertEqual(reach["island_count"], 0)

            # Stage 6: Sync full vault comparison catalog
            cat_res = sync_catalog(vault, output_dir="Mathmap")
            self.assertEqual(cat_res["inventory_summary"]["summary_knowledge_count"], 1)
            self.assertEqual(cat_res["inventory_summary"]["explanatory_knowledge_count"], 1)

    def test_textbook_cardification_with_canvas_gate1_linker_gate2_curator_gate3_e2e(self) -> None:
        self._textbook_flow("Mathmap")

    def test_knowledgegraph_lesson_canvas_pipeline(self):
        self._textbook_flow("KnowledgeGraph")

    def _textbook_flow(self, output):
        from fuse_master_canvas import fuse_master_canvas
        from migrate_source_canvases import migrate_source_canvases
        from quality_gate import evaluate_gate3_final
        from reachability_audit import run_reachability_audit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run_dir = root / "run"
            vault = root / "vault"
            (vault / output).mkdir(parents=True)
            subprocess.run(["git", "init", "-b", "main", str(vault)], check=True, capture_output=True)

            # Stage 0: Orchestrator plans a formal textbook -> defaults to book-cardification-agent with Canvas
            src_md = root / "人教A版必修第一册测试.md"
            src_md.write_text(
                "人教版 教科书 第一章 集合\n一般地，我们把研究对象统称为元素。\n",
                encoding="utf-8",
            )
            plan = build_processing_plan(src_md, explicit_subject="math")
            self.assertEqual(plan["document_genre"], "textbook")
            self.assertEqual(plan["agents"]["primary"], "book-cardification-agent")
            self.assertEqual(plan["cardification_profile"], "textbook")
            self.assertTrue(plan["canvas_policy"]["canvas_eligible"])
            self.assertIn("linker_canvas_migrate_and_fuse", [t["id"] for t in plan["task_graph"]])
            plan_json, _ = write_processing_plan(plan, run_dir)

            # Stage 1: book-cardification emits formal textbook cards + single-source L1-L4 Canvas
            pdf = root / "人教A版必修第一册测试.pdf"
            _make_pdf(pdf)
            book_dir = root / "人教A版必修第一册测试"
            work_dir = book_dir / "_cardification"
            render_pdf(pdf, work_dir, pages_spec="1", crop_dpi=120, vlm_max_dim=800)
            write_json(
                work_dir / "windows/window-0001-blocks.json",
                {
                    "schema_version": "book-cardification/v2",
                    "window_id": "window-0001",
                    "pages": [
                        {
                            "page_number": 1,
                            "page_role": "content",
                            "blocks": [
                                {"block_id": "p0001-b01", "reading_order": 1, "block_type": "heading", "heading_level": 2, "title": "第一章 集合", "bbox": [30, 50, 70, 900], "markdown": ""},
                                {"block_id": "p0001-b02", "reading_order": 2, "block_type": "heading", "heading_level": 3, "title": "1.1 集合的概念", "bbox": [80, 50, 120, 900], "markdown": ""},
                                {"block_id": "p0001-b03", "reading_order": 3, "block_type": "problem", "title": "情境引入-集合", "placement": "section-intro", "bbox": [130, 50, 180, 900], "markdown": "观察几个具体对象。"},
                                {"block_id": "p0001-b04", "reading_order": 4, "block_type": "knowledge", "title": "集合的定义", "learning_objective": "理解集合的概念。", "bbox": [190, 50, 300, 900], "markdown": "研究对象统称为元素，总体叫做集合。", "focus_summary": "确定性、互异性、无序性。"},
                                {"block_id": "p0001-b05", "reading_order": 5, "block_type": "question", "question_role": "worked-example", "title": "例1", "related_block_ids": ["p0001-b04"], "bbox": [310, 50, 380, 900], "markdown": "判断能否构成集合。"},
                                {"block_id": "p0001-b06", "reading_order": 6, "block_type": "answer", "pair_with_block_id": "p0001-b05", "title": "例1解析", "bbox": [390, 50, 450, 900], "markdown": "满足确定性即可构成集合。"},
                            ],
                        }
                    ],
                },
            )
            system_name = "人教A-必修第一册测试"
            manifest = emit_book_cards(
                book_dir,
                book_title="人教A版必修第一册测试",
                source_label="人教A版必修第一册测试",
                subject_code="070",
                book_type="textbook",
                system_name=system_name,
                processing_plan_path=plan_json,
                render_overlays=False,
            )
            self.assertTrue(manifest["canvas_included"])

            # Stage 2: Gate 1 validates textbook cardification + single-source L1-L4 Canvas
            g1 = evaluate_gate1_chunks(book_dir)
            self.assertTrue(g1["passed"], json.dumps(g1, ensure_ascii=False, indent=2))
            self.assertEqual(g1["source_kind"], "book-cardification-v2")
            self.assertEqual(g1["score"], 100)

            # Stage 3: Linker imports cards verbatim, migrates L1-L4 Canvas, and fuses master Canvas
            linker_res = CardificationImport(
                vault,
                book_dir,
                output=output,
                source_id="e2e-rja-tb",
            ).apply()
            self.assertTrue(linker_res["applied"], json.dumps(linker_res, ensure_ascii=False))
            self.assertTrue(linker_res["canvas_included"])
            self.assertFalse(linker_res["canvas_generated"])
            linker_res_path = run_dir / "linker-tb-result.json"
            linker_res_path.write_text(json.dumps(linker_res, ensure_ascii=False, indent=2), encoding="utf-8")

            mig = migrate_source_canvases(
                vault,
                book_dir,
                source_id="e2e-rja-tb",
                system_name=system_name,
                output_dir=output,
                apply=True,
            )
            self.assertEqual(mig["status"], "applied", mig)
            self.assertGreaterEqual(mig["migrated_count"], 4)

            fused = fuse_master_canvas(vault, output_dir=output, apply=True)
            self.assertTrue(fused.get("applied") or fused.get("status") in {"applied", "no_changes"}, fused)

            # Stage 4: Gate 2 validates verbatim policy, source Canvas registry, master Canvas audit, and idempotency
            g2 = evaluate_gate2_linker(linker_res_path, vault, "e2e-rja-tb", chunk_out=book_dir)
            self.assertTrue(g2["passed"], json.dumps(g2, ensure_ascii=False, indent=2))
            self.assertEqual(g2["source_format"], "book-cardification-v2")
            self.assertTrue(g2["idempotent"])

            mig_replay = migrate_source_canvases(
                vault,
                book_dir,
                source_id="e2e-rja-tb",
                system_name=system_name,
                output_dir=output,
                apply=False,
            )
            self.assertEqual(mig_replay["status"], "no_changes", mig_replay)

            # Stage 5: Curator schema normalizer + backlink sync + reachability audit
            from schema_normalizer import run_normalizer

            norm = run_normalizer(
                vault,
                output_dir=output,
                apply=True,
                backup_dir=root / "curator_tb_norm_backup",
                sync_registry=True,
            )
            self.assertEqual(norm.get("status"), "applied", norm)
            self.assertEqual(norm.get("summary", {}).get("skipped_collisions", 0), 0, norm)
            bl = run_backlink_sync(vault, apply=True, backup_dir=root / "curator_tb_backup")
            self.assertTrue(bl["applied"], bl)

            reach = run_reachability_audit(vault, output_dir=output)
            self.assertTrue(reach["passed"], json.dumps(reach, ensure_ascii=False, indent=2))

            if output == "KnowledgeGraph":
                mm = vault / output
                view = mm / "canvas/BSBSRJA"
                self.assertEqual(set((mm / "canvas").rglob("*.canvas")), set(view.rglob("*.canvas")))
                for path in view.rglob("*.canvas"):
                    self.assertNotIn("讲解性知识点/", path.read_text())
                notes = list((mm / "知识串联").rglob("*.md"))
                self.assertTrue(notes)
                self.assertIn("被画布引用:", notes[0].read_text())
                self.assertIn("canvas/BSBSRJA/miaomathmap.canvas", notes[0].read_text())
                self.assertEqual(fuse_master_canvas(vault)["status"], "no_changes")
                replay = migrate_source_canvases(vault, book_dir, source_id="e2e-rja-tb", system_name=system_name)
                self.assertEqual(replay["status"], "no_changes", replay)
                repeated = CardificationImport(vault, book_dir, output=output, source_id="e2e-rja-tb").report()
                self.assertFalse(repeated["errors"], repeated["errors"])
                self.assertFalse(repeated["changes"], repeated["changes"])

            # Stage 6: Gate 3 final audit with expect_canvas=True
            g3 = evaluate_gate3_final(vault, system_name=system_name, expect_canvas=True, output_dir=output)
            self.assertTrue(g3["passed"], json.dumps(g3, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    unittest.main()
