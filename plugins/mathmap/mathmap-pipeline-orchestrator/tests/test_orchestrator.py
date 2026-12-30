#!/usr/bin/env python3
"""Unit tests and full 5-agent end-to-end sandbox integration test for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

MATHMAP_PLUGINS = Path(__file__).resolve().parents[2]
ORCH_SCRIPTS = MATHMAP_PLUGINS / "mathmap-pipeline-orchestrator/scripts"
CARDIFICATION_SCRIPTS = MATHMAP_PLUGINS / "book-cardification/scripts"
CHUNKS_SCRIPTS = MATHMAP_PLUGINS.parent / "弃用/book-llmwiki-chunks-agent/scripts"
LINKER_SCRIPTS = MATHMAP_PLUGINS / "mathmap-linker-agent/scripts"
LINKER_TESTS = MATHMAP_PLUGINS / "mathmap-linker-agent/tests"
CURATOR_SCRIPTS = MATHMAP_PLUGINS / "mathmap-curator-agent/scripts"
BEAUTIFIER_SCRIPTS = MATHMAP_PLUGINS / "mathmap-beautifier-agent/scripts"
for p in (ORCH_SCRIPTS, CARDIFICATION_SCRIPTS, CHUNKS_SCRIPTS, LINKER_SCRIPTS, LINKER_TESTS, CURATOR_SCRIPTS, BEAUTIFIER_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from adaptation_proposal import approve_proposal, create_proposal
from backlink_sync import run_backlink_sync
from canvas_updater import build_full_scope_canvases
from import_book_chunks import BookChunksImport
from intake_triage import triage_source
from pipeline_state import (
    advance_stage,
    configure_github_publish,
    configure_optional_beautify,
    default_run_dir,
    init_run,
    load_state,
    register_shards,
    reject_stage,
    shard_summary,
    update_shard,
)
from quality_gate import (
    evaluate_gate1_chunks,
    evaluate_gate2_linker,
    evaluate_gate3_final,
    evaluate_gate4_beautify,
    validate_layout_spec,
)
from test_import_book_chunks import _produce_sample_chunk_package


class TestOrchestrator(unittest.TestCase):
    def test_intake_triage_routes_textbook_vs_exercise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tb = root / "人教A选择性必修第一册.md"
            tb.write_text("# 第二章\n思考\n探究\n一般地，我们把斜率定义为正切值。\n", encoding="utf-8")
            ex = root / "高中必刷题_专题01.md"
            ex.write_text("题型一\n刷基础\n【单选题】1. 已知...\n【答案】A\n【解析】由题意...\n", encoding="utf-8")

            r_tb = triage_source(tb)
            self.assertEqual(r_tb["route"], "textbook-knowledge")
            self.assertEqual(r_tb["dispatch_plan"]["stage1_upstream_agent"], "book-cardification-agent")
            self.assertEqual(r_tb["dispatch_plan"]["recommended_cardification_profile"], "textbook")
            self.assertTrue(r_tb["dispatch_plan"]["canvas_eligible"])

            r_ex = triage_source(ex)
            self.assertEqual(r_ex["route"], "exercise-question-type")
            self.assertEqual(r_ex["dispatch_plan"]["stage1_upstream_agent"], "book-cardification-agent")
            self.assertEqual(r_ex["dispatch_plan"]["recommended_cardification_profile"], "exercise-exam")
            self.assertFalse(r_ex["dispatch_plan"]["canvas_eligible"])

            # Explicit legacy replay preserves old agent dispatch
            r_tb_legacy = triage_source(tb, upstream_engine="legacy")
            self.assertEqual(r_tb_legacy["dispatch_plan"]["stage1_upstream_agent"], "book-llmwiki-chunks-agent")
            self.assertTrue(r_tb_legacy["dispatch_plan"]["canvas_eligible"])

    def test_rework_loop_and_bounded_escalation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            init_run(run_dir, source="/tmp/book.pdf", route="textbook-knowledge", target_vault="/tmp/v", max_rework_rounds=2)
            t1 = reject_stage(
                run_dir,
                "stage2_gate1_chunks",
                target_agent="book-llmwiki-chunks-agent",
                reason="D1: 例1解析吞并斜截式定义",
                failed_scope="2.2 直线的方程",
                acceptance_criteria=["切出斜截式为独立知识点", "验证 validate_chunks.py 通过"],
            )
            self.assertFalse(t1["escalated"])
            self.assertEqual(t1["autonomy_tier"], "tier-1-auto-rework")

            t2 = reject_stage(
                run_dir,
                "stage2_gate1_chunks",
                target_agent="book-llmwiki-chunks-agent",
                reason="再次失败",
                failed_scope="2.2",
                acceptance_criteria=["修复D1"],
            )
            self.assertFalse(t2["escalated"])

            # Round 3 exceeds max_rework_rounds=2 -> escalates to user!
            t3 = reject_stage(
                run_dir,
                "stage2_gate1_chunks",
                target_agent="book-llmwiki-chunks-agent",
                reason="连续三次仍失败",
                failed_scope="2.2",
                acceptance_criteria=["人工排查"],
            )
            self.assertTrue(t3["escalated"])
            self.assertEqual(load_state(run_dir)["status"], "escalated_to_user")

    def test_tiered_autonomy_adaptation_proposals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            p1 = create_proposal(
                run_dir,
                target_agent="question-type-graph",
                tier="tier-1-config",
                root_cause="该书使用【典例一】标题格式",
                patch_summary="在单书 format-adapter.json 增加【典例】正则",
                affected_files=["staging/format-adapter.json"],
                test_command="pytest tests/test_handoff_report.py",
                test_status="passed",
            )
            self.assertFalse(p1["requires_user_confirmation"])
            self.assertEqual(p1["approval_status"], "auto_approved_tier1")

            visual = create_proposal(
                run_dir, target_agent="book-cardification-agent", tier="tier-2-core-code",
                root_cause="旧版错窗", patch_summary="核对逐页归属",
                affected_files=["scripts/validate_cards.py"], test_command="unittest", test_status="passed",
            )
            self.assertEqual(visual["approval_status"], "pending_user_confirmation")

            p2 = create_proposal(
                run_dir,
                target_agent="book-llmwiki-chunks-agent",
                tier="tier-2-core-code",
                root_cause="新型多栏公式表格需在 chunks_core.py 新增解析器",
                patch_summary="在 chunks_core.py 添加多栏表格归一化函数并补单测",
                affected_files=["plugins/mathmap/book-llmwiki-chunks-agent/scripts/chunks_core.py"],
                test_command="python3 -m unittest discover -s tests",
                test_status="passed",
            )
            self.assertTrue(p2["requires_user_confirmation"])
            self.assertEqual(p2["approval_status"], "pending_user_confirmation")

            approved = approve_proposal(run_dir, p2["proposal_id"], approver="oven")
            self.assertEqual(approved["approval_status"], "approved_by_user")

    def test_five_agent_end_to_end_sandbox_gold_standard(self) -> None:
        """Full E2E sandbox: Orchestrator -> Chunks -> Gate1 -> Linker -> Gate2 -> Curator(Backlinks+L1-L4 Canvas) -> Gate3."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "orchestrator_run"
            vault = root / "sandbox_vault"
            mm = vault / "Mathmap"
            mm.mkdir(parents=True)

            # Stage 0: Triage + State init
            chunk_out = _produce_sample_chunk_package(root, source_id="rja-e2e-ch2")
            init_run(run_dir, source=str(root / "sample_book.md"), route="textbook-knowledge", target_vault=str(vault))
            advance_stage(run_dir, "stage0_triage")
            advance_stage(run_dir, "stage1_upstream_cut", artifact=str(chunk_out / "chunking-report.json"))

            # Stage 2: Gate 1 (Chunks validation)
            g1 = evaluate_gate1_chunks(chunk_out)
            self.assertTrue(g1["passed"], msg=json.dumps(g1, ensure_ascii=False))
            self.assertEqual(g1["score"], 100)
            advance_stage(run_dir, "stage2_gate1_chunks", summary=g1)

            # Stage 3: MathMap Linker strict-verbatim import (zero Canvas)
            linker_res = BookChunksImport(vault, chunk_out, output="Mathmap").apply()
            linker_res_path = run_dir / "linker-result.json"
            linker_res_path.write_text(json.dumps(linker_res, ensure_ascii=False, indent=2), encoding="utf-8")
            advance_stage(run_dir, "stage3_linker_import", artifact=str(linker_res_path))

            # Stage 4: Gate 2 (Zero mutation, ledgers, zero Canvas, idempotency)
            g2 = evaluate_gate2_linker(linker_res_path, vault, "rja-e2e-ch2", chunk_out=chunk_out)
            self.assertTrue(g2["passed"], msg=json.dumps(g2, ensure_ascii=False))
            self.assertTrue(g2["idempotent"])
            advance_stage(run_dir, "stage4_gate2_linker", summary=g2)

            # Stage 5: MathMap Curator — Full-level L4->L3->L2->L1 Canvas + Bidirectional Backlinks
            canvas_res = build_full_scope_canvases(
                vault,
                "人教A-选择性必修第一册",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/e2e-canvas/backup",
                sync_registry=True,
            )
            self.assertTrue(canvas_res["applied"])
            self.assertEqual(canvas_res["validation_errors"], [])

            bl_res = run_backlink_sync(
                vault,
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/e2e-backlinks/backup",
                sync_registry=True,
            )
            self.assertTrue(bl_res["applied"])
            advance_stage(run_dir, "stage5_curator_govern")

            # Stage 6: Gate 3 (Final Chapter-2 Gold Standard Audit!)
            g3 = evaluate_gate3_final(vault, system_name="人教A-选择性必修第一册", expect_canvas=True)
            self.assertTrue(g3["passed"], msg=json.dumps(g3, ensure_ascii=False))
            self.assertEqual(g3["score"], 100)
            advance_stage(run_dir, "stage6_gate3_final", summary=g3)

            final_state = load_state(run_dir)
            # Agent 5 (mathmap-beautifier-agent) is disabled by default; Gate 3 transitions to prompt user!
            self.assertFalse(final_state["beautifier_enabled"])
            self.assertEqual(final_state["status"], "completed_prompt_beautify")
            self.assertEqual(final_state["stages"]["stage7_optional_beautify"]["status"], "disabled_by_default")

            # When user declines optional beautification, pipeline transitions to Stage 8 GitHub publish confirmation
            post_beautify = configure_optional_beautify(run_dir, enabled=False)
            self.assertEqual(post_beautify["status"], "completed_prompt_github")
            self.assertEqual(post_beautify["stages"]["stage7_optional_beautify"]["status"], "skipped_by_user")

            # When user declines GitHub publish, pipeline cleanly completes
            closed_state = configure_github_publish(run_dir, enabled=False)
            self.assertEqual(closed_state["status"], "completed")
            self.assertEqual(closed_state["stages"]["stage8_github_publish"]["status"], "skipped_by_user")

            # Spot-check gold-standard properties on sandbox output
            self.assertTrue((mm / "知识点/知识点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((mm / "习题/解析/A070000000001-01.md").is_file())
            self.assertTrue((mm / "小提示/小提示-坡度与锐角直线斜率的生活类比.md").is_file())
            self.assertTrue((mm / "约定与规定/约定-倾斜角为90°的直线没有斜率.md").is_file())
            self.assertTrue((mm / "canvas/一层/canvas-人教A-选择性必修第一册.canvas").is_file())
            l2_path = mm / "canvas/二层/人教A-选择性必修第一册/canvas-直线和圆的方程.canvas"
            self.assertTrue(l2_path.is_file())
            l2_json = json.loads(l2_path.read_text(encoding="utf-8"))
            self.assertFalse(any(n.get("type") == "group" or n.get("color") for n in l2_json["nodes"]))
            self.assertFalse(any("![[" in str(n.get("text", "")) for n in l2_json["nodes"]))
            self.assertTrue(any("Mathmap/知识点/知识点-直线斜率的定义与两点斜率公式|" in str(n.get("text", "")) for n in l2_json["nodes"]))
            self.assertTrue((mm / "canvas/三层/人教A-选择性必修第一册/canvas-直线的倾斜角与斜率.canvas").is_file())
            self.assertTrue((mm / "canvas/四层/人教A-选择性必修第一册/canvas-直线的倾斜角与斜率.canvas").is_file())
            kp_text = (mm / "知识点/知识点-直线斜率的定义与两点斜率公式.md").read_text(encoding="utf-8")
            self.assertIn("被引用:", kp_text)
            self.assertIn("被画布引用:", kp_text)

            # Gate 3 MUST block non-minimal L2 decoration (group/color) or embeds
            bad_l2 = dict(l2_json)
            bad_l2["nodes"] = list(l2_json["nodes"]) + [
                {"id": "deadbeef00000001", "type": "group", "label": "装饰框", "color": "5", "x": 0, "y": 500, "width": 300, "height": 200}
            ]
            l2_path.write_text(json.dumps(bad_l2, ensure_ascii=False, indent="\t") + "\n", encoding="utf-8")
            g3_bad = evaluate_gate3_final(vault, system_name="人教A-选择性必修第一册", expect_canvas=True)
            self.assertFalse(g3_bad["passed"])
            self.assertTrue(any(b.get("code") == "canvas_audit_failed" for b in g3_bad["blocking_issues"]))

    def test_gate1_and_gate3_block_swallowed_activity_while_keeping_inquiry_advisory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chunk_out = _produce_sample_chunk_package(root, source_id="rja-gate-tq")
            kp_file = chunk_out / "知识点/知识点-直线斜率的定义与两点斜率公式.md"
            orig_kp_text = kp_file.read_text(encoding="utf-8")

            from chunks_core import seal_artifact as _seal, sha256_file as _csha, sha256_text as _tsha
            rep_path = chunk_out / "chunking-report.json"

            def _reseal() -> None:
                rep = json.loads(rep_path.read_text(encoding="utf-8"))
                rel_kp = "知识点/知识点-直线斜率的定义与两点斜率公式.md"
                rep["inventory"][rel_kp] = _csha(kp_file)
                rep["book"]["inventory_sha256"] = _tsha(
                    json.dumps(rep["inventory"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                )
                rep_path.write_text(json.dumps(_seal(rep), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            # 1. Guided inquiry/reading question at end MUST NOT falsely break Gate 1 or Gate 3
            kp_file.write_text(
                orig_kp_text.rstrip() + "\n\n1. 上述结论对任意角也成立吗？为什么？\n",
                encoding="utf-8",
            )
            _reseal()
            g1_ok = evaluate_gate1_chunks(chunk_out)
            self.assertTrue(g1_ok["passed"], g1_ok)

            # 2. Swallowed `## 思考` activity heading inside 知识点/ MUST block Gate 1 and Gate 3
            kp_file.write_text(
                orig_kp_text.rstrip() + "\n\n## 思考\n\n下列关系式成立吗？\n\n(1) $k=\\tan\\alpha$。\n",
                encoding="utf-8",
            )
            _reseal()
            g1_bad = evaluate_gate1_chunks(chunk_out)
            self.assertFalse(g1_bad["passed"])
            err_details = [e.get("detail") for e in g1_bad["audit"]["errors"]]
            self.assertIn("swallowed_activity_heading", err_details)

            vault = root / "vault"
            mm = vault / "Mathmap"
            (mm / ".mathmap-linker/concept-ownership").mkdir(parents=True)
            (mm / "知识点").mkdir(parents=True)
            vkp = mm / "知识点/知识点-交集.md"
            (mm / ".mathmap-linker/concept-ownership/Ktest123.json").write_text('{"article_id": "Ktest123"}', encoding="utf-8")

            # Inquiry unit with trailing question passes Gate 3 (surfaced as advisory)
            vkp.write_text(
                '---\nid: "Ktest123"\nkind: "knowledge"\ntitle: "交集"\nknowledge_number: 1\nlearning_objective: "理解交集定义。"\n---\n\n定义文本。\n\n1. 上述结论也成立吗？为什么？\n',
                encoding="utf-8",
            )
            g3_ok = evaluate_gate3_final(vault, system_name="人教A-必修第一册", scope="Mathmap/知识点/知识点-交集.md", expect_canvas=False)
            self.assertTrue(g3_ok["passed"], g3_ok)
            self.assertIn("content_advisories", g3_ok)
            self.assertIn("footnote_advisories", g3_ok)

            # Swallowed ## 思考 activity heading blocks Gate 3
            vkp.write_text(
                '---\nid: "Ktest123"\nkind: "knowledge"\ntitle: "交集"\nknowledge_number: 1\nlearning_objective: "理解交集定义。"\n---\n\n定义文本。\n\n## 思考\n\n下列关系式成立吗？\n',
                encoding="utf-8",
            )
            g3_bad = evaluate_gate3_final(vault, system_name="人教A-必修第一册", scope="Mathmap/知识点/知识点-交集.md", expect_canvas=False)
            self.assertFalse(g3_bad["passed"])
            codes = [b["code"] for b in g3_bad["blocking_issues"]]
            self.assertIn("content_audit_issues", codes)

    def test_intake_triage_pdf_safety_and_exam_routing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Textless / scanned PDFs MUST pause at review-required (never silently auto-dispatch with Canvas!)
            # while preserving filename hints in candidate_routes for Layer-2 LLM review.
            ex_pdf = root / "高中必刷题_必修第一册.pdf"
            ex_pdf.write_bytes(b"%PDF-1.4 dummy")
            r_ex = triage_source(ex_pdf)
            self.assertEqual(r_ex["route"], "review-required")
            self.assertIn("no_extractable_text", r_ex["review_reasons"])
            self.assertFalse(r_ex["dispatch_plan"]["canvas_eligible"])
            self.assertTrue(any(c["route"] == "exercise-question-type" for c in r_ex["candidate_routes"]))

            exam_pdf = root / "2026高一期末数学试卷.pdf"
            exam_pdf.write_bytes(b"%PDF-1.4 dummy")
            r_exam = triage_source(exam_pdf)
            self.assertEqual(r_exam["route"], "review-required")
            self.assertFalse(r_exam["dispatch_plan"]["canvas_eligible"])
            self.assertTrue(any(c["route"] == "exam-paper" for c in r_exam["candidate_routes"]))

            # Opaque/unknown PDF MUST NOT default to textbook-knowledge with Canvas enabled
            unk_pdf = root / "scan_001.pdf"
            unk_pdf.write_bytes(b"%PDF-1.4 dummy")
            r_unk = triage_source(unk_pdf)
            self.assertEqual(r_unk["route"], "review-required")
            self.assertFalse(r_unk["dispatch_plan"]["canvas_eligible"])

            # Scanned textbook PDF pauses until LLM/user confirms via triage-decision or force-route
            tb_pdf = root / "【人教版】高中必修第一册电子课本.pdf"
            tb_pdf.write_bytes(b"%PDF-1.4 dummy")
            r_tb_pending = triage_source(tb_pdf)
            self.assertEqual(r_tb_pending["route"], "review-required")
            self.assertFalse(r_tb_pending["dispatch_plan"]["canvas_eligible"])
            self.assertTrue(any(c["route"] == "textbook-knowledge" for c in r_tb_pending["candidate_routes"]))

            r_tb = triage_source(tb_pdf, force_route="textbook-knowledge", explicit_subject="math")
            self.assertEqual(r_tb["route"], "textbook-knowledge")
            self.assertEqual(r_tb["dispatch_plan"]["stage1_upstream_agent"], "book-cardification-agent")
            self.assertTrue(r_tb["dispatch_plan"]["canvas_eligible"])

            r_tb_legacy = triage_source(tb_pdf, force_route="textbook-knowledge", explicit_subject="math", upstream_engine="legacy")
            self.assertTrue(r_tb_legacy["dispatch_plan"]["canvas_eligible"])

    def test_qtg_gate1_disk_canvas_scan_and_gate2_exercise_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage_dir = root / "qtg_stage"
            graph_dir = root / "qtg_graph"
            stage_dir.mkdir()
            graph_dir.mkdir()

            handoff = {
                "schema_version": "qtg-handoff-report/v1",
                "canvas_included": False,
                "graph_root": str(graph_dir),
                "quality_audit": {"status": "passed"},
                "summary": {"questions": 10},
            }
            (stage_dir / "handoff-report.json").write_text(json.dumps(handoff), encoding="utf-8")

            # Clean QTG staging passes Gate 1
            g1_ok = evaluate_gate1_chunks(stage_dir)
            self.assertTrue(g1_ok["passed"], g1_ok)
            self.assertEqual(g1_ok["source_kind"], "exercise-tree")

            # Rogue .canvas on disk under graph_root MUST block Gate 1 even if JSON claims canvas_included=False
            (graph_dir / "illegal.canvas").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
            g1_bad = evaluate_gate1_chunks(stage_dir)
            self.assertFalse(g1_bad["passed"])
            self.assertEqual(g1_bad["recommended_rework_agent"], "question-type-graph-agent")
            self.assertTrue(any(b["code"] == "zero_canvas_violation" for b in g1_bad["blocking_issues"]))

            # Gate 2 supports QTG exercise-tree linker result without book-chunks-v2 verbatim policy
            vault = root / "vault"
            src_dir = vault / "Mathmap/.mathmap-linker/sources"
            src_dir.mkdir(parents=True)
            (src_dir / "qtg-demo.json").write_text(
                json.dumps({"source_id": "qtg-demo", "source_format": "exercise-tree", "units": {}}),
                encoding="utf-8",
            )
            linker_res = root / "qtg-linker.json"
            linker_res.write_text(
                json.dumps(
                    {
                        "source_id": "qtg-demo",
                        "source_format": "exercise-tree",
                        "qtg_handoff": {"canvas_included": False},
                        "errors": [],
                        "conflicts": [],
                        "changes": [{"destination": "Mathmap/习题/Q070000000001.md"}],
                    }
                ),
                encoding="utf-8",
            )
            g2_ok = evaluate_gate2_linker(linker_res, vault, "qtg-demo")
            self.assertTrue(g2_ok["passed"], g2_ok)
            self.assertEqual(g2_ok["source_format"], "exercise-tree")

            # Canvas destination in exercise-tree linker changes MUST block Gate 2
            linker_res.write_text(
                json.dumps(
                    {
                        "source_id": "qtg-demo",
                        "source_format": "exercise-tree",
                        "errors": [],
                        "conflicts": [],
                        "changes": [{"destination": "Mathmap/canvas/三层/bad.canvas"}],
                    }
                ),
                encoding="utf-8",
            )
            g2_bad = evaluate_gate2_linker(linker_res, vault, "qtg-demo")
            self.assertFalse(g2_bad["passed"])
            self.assertTrue(any(b["code"] == "linker_generated_canvas" for b in g2_bad["blocking_issues"]))

    def test_gate3_real_canvas_lesson_properties_manifest_and_ledgers(self) -> None:
        """Non-mock integration test: Gate 3 MUST catch missing lesson canvas property, support active_lesson_manifest, and audit ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "sandbox_vault"
            mm = vault / "Mathmap"
            mm.mkdir(parents=True)

            chunk_out = _produce_sample_chunk_package(root, source_id="rja-real-gate3")
            BookChunksImport(vault, chunk_out, output="Mathmap").apply()
            build_full_scope_canvases(
                vault,
                "人教A-选择性必修第一册",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/g3-canvas/backup",
                sync_registry=True,
            )
            run_backlink_sync(
                vault,
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/g3-bl/backup",
                sync_registry=True,
            )

            # 1. Passing real active_lesson_manifest MUST NOT raise TypeError against real canvas_audit.run_audit
            lesson_path = next((mm / "知识串联/人教A-选择性必修第一册").rglob("*.md"))
            lesson_rel = lesson_path.relative_to(mm).as_posix()
            manifest = {
                "schema_version": "curator-active-lessons/v1",
                "source_id": "rja-real-gate3",
                "system_name": "人教A-选择性必修第一册",
                "lessons": [{"path": f"Mathmap/{lesson_rel}", "sha256": hashlib.sha256(lesson_path.read_bytes()).hexdigest()}],
                "exposition_views": [],
                "manual_reference_nodes": [],
            }
            g3_manifest_ok = evaluate_gate3_final(
                vault,
                system_name="人教A-选择性必修第一册",
                active_lesson_manifest=manifest,
                expect_canvas=True,
            )
            self.assertTrue(g3_manifest_ok["passed"], g3_manifest_ok)
            self.assertTrue(g3_manifest_ok["ledger_audit"]["knowledge_ledger_checked"])

            # 2. Removing `canvas:` property from lesson MUST be caught by Gate 3 (no longer silently skipped!)
            orig_lesson = lesson_path.read_text(encoding="utf-8")
            stripped_lesson = "\n".join(ln for ln in orig_lesson.splitlines() if not ln.startswith("canvas:")) + "\n"
            lesson_path.write_text(stripped_lesson, encoding="utf-8")
            g3_missing_prop = evaluate_gate3_final(vault, system_name="人教A-选择性必修第一册", expect_canvas=True)
            self.assertFalse(g3_missing_prop["passed"])
            self.assertIn("missing_canvas_property", g3_missing_prop["canvas_audit"]["issue_summary"])

            # Restore lesson, then remove an active article-review JSON -> Gate 3 ledger check MUST block and zero out 20 pts
            lesson_path.write_text(orig_lesson, encoding="utf-8")
            ar_file = next((mm / ".mathmap-linker/article-reviews").glob("K*.json"))
            ar_file.unlink()
            g3_bad_ledger = evaluate_gate3_final(vault, system_name="人教A-选择性必修第一册", expect_canvas=True)
            self.assertFalse(g3_bad_ledger["passed"])
            self.assertEqual(g3_bad_ledger["score_breakdown"]["verbatim_and_ledgers_20"], 0)
            self.assertTrue(any(b["code"] == "missing_article_review" for b in g3_bad_ledger["blocking_issues"]))

    def test_state_guards_proposal_sync_and_real_test_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            init_run(run_dir, source="/tmp/book.pdf", route="textbook-knowledge", target_vault="/tmp/v")

            # Skipping prerequisite stages MUST raise RuntimeError
            with self.assertRaises(RuntimeError):
                advance_stage(run_dir, "stage2_gate1_chunks")

            advance_stage(run_dir, "stage0_triage")
            ticket = reject_stage(
                run_dir,
                "stage1_upstream_cut",
                target_agent="book-llmwiki-chunks-agent",
                reason="核心解析器缺口",
                failed_scope="ch1",
                acceptance_criteria=["补齐能力并通过单测"],
                root_cause_type="subagent-core-gap",
            )
            self.assertEqual(ticket["status"], "open")
            self.assertEqual(load_state(run_dir)["status"], "awaiting_tier2_adaptation_approval")

            # Advancing while Tier 2 approval is pending MUST be blocked
            with self.assertRaises(RuntimeError):
                advance_stage(run_dir, "stage1_upstream_cut")

            # Create Tier 2 proposal executing a real test command via run_tests=True
            prop = create_proposal(
                run_dir,
                target_agent="question-type-graph-agent",
                tier="tier-2-core-code",
                root_cause="测试真实单测执行与状态同步",
                patch_summary="最小补丁",
                affected_files=["scripts/demo.py"],
                test_command="python3 -c \"print('ok')\"",
                run_tests=True,
                test_cwd=Path(tmp),
            )
            self.assertTrue(prop["verification"]["executed_by_tool"])
            self.assertEqual(prop["verification"]["returncode"], 0)
            self.assertTrue(Path(prop["verification"]["log_path"]).is_file())
            self.assertIn(f"adaptations/{prop['proposal_id']}.json", load_state(run_dir)["adaptation_proposals"])

            # Approving proposal MUST update both JSON and Markdown, and unlock state.json
            approve_proposal(run_dir, prop["proposal_id"], approver="oven")
            md_text = (run_dir / "adaptations" / f"{prop['proposal_id']}.md").read_text(encoding="utf-8")
            self.assertIn("approved_by_user", md_text)
            self.assertIn("oven", md_text)
            self.assertEqual(load_state(run_dir)["status"], "rework_in_progress")

            # Now advancing stage1 succeeds and auto-resolves the open rework ticket
            st_after = advance_stage(run_dir, "stage1_upstream_cut", artifact="chunking-report.json")
            self.assertEqual(st_after["rework_tickets"][0]["status"], "resolved")
            self.assertEqual(st_after["status"], "active")

    def test_run_modes_and_shard_parallel_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            # 1. chapter-repair mode skips stages 0-4 and only requires stage5 + stage6
            repair_dir = default_run_dir(vault, "2026-12-03-ch2-repair")
            st = init_run(repair_dir, source="vault", route="textbook-knowledge", target_vault=str(vault), mode="chapter-repair")
            self.assertEqual(st["stages"]["stage0_triage"]["status"], "not_applicable")
            self.assertEqual(st["stages"]["stage5_curator_govern"]["status"], "pending")
            with self.assertRaises(RuntimeError):
                advance_stage(repair_dir, "stage0_triage")
            advance_stage(repair_dir, "stage5_curator_govern")
            st_g3 = advance_stage(repair_dir, "stage6_gate3_final")
            self.assertEqual(st_g3["status"], "completed_prompt_beautify")

            # 2. Sharded Stage 1 blocks advancing stage1_upstream_cut until every shard passes
            full_dir = default_run_dir(vault, "2026-12-03-full-book")
            init_run(full_dir, source="book.pdf", route="textbook-knowledge", target_vault=str(vault), mode="full-import")
            advance_stage(full_dir, "stage0_triage")
            register_shards(full_dir, [{"shard_id": "ch1", "label": "第一章"}, {"shard_id": "ch2", "label": "第二章"}])
            update_shard(full_dir, "ch1", status="passed", artifact="ch1.json")
            update_shard(full_dir, "ch2", status="failed", error="D1 defect")
            self.assertFalse(shard_summary(full_dir)["all_passed"])
            with self.assertRaises(RuntimeError):
                advance_stage(full_dir, "stage1_upstream_cut")
            # Retrying only ch2 unblocks Stage 1 without resetting ch1
            update_shard(full_dir, "ch2", status="passed", artifact="ch2.json")
            self.assertTrue(shard_summary(full_dir)["all_passed"])
            st_ok = advance_stage(full_dir, "stage1_upstream_cut", artifact="merged/chunking-report.json")
            self.assertEqual(st_ok["stages"]["stage1_upstream_cut"]["status"], "passed")

    def test_layout_spec_validation_advisory_disposition_catalog_and_beautify_gate(self) -> None:
        # Layout spec red-line check: extension units MUST NOT be scheduled for L3/L4 Canvas
        bad_spec = {"section_specs": {"阅读与思考 集合中元素的个数": {"columns": []}}}
        v_bad = validate_layout_spec(bad_spec)
        self.assertFalse(v_bad["valid"])
        self.assertEqual(v_bad["errors"][0]["code"], "forbidden_extension_section_canvas")

        good_spec = {
            "chapter_specs": {"第一章": {"sections": ["1.1"], "themes": [], "edges": []}},
            "section_specs": {"1.1 集合的概念": {"columns": [], "edges": []}},
            "lesson_specs": {"集合的含义": {"columns": [], "edges": []}},
        }
        self.assertTrue(validate_layout_spec(good_spec)["valid"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = root / "vault"
            mm = vault / "Mathmap"
            mm.mkdir(parents=True)

            chunk_out = _produce_sample_chunk_package(root, source_id="rja-b2-gate")
            BookChunksImport(vault, chunk_out, output="Mathmap").apply()
            build_full_scope_canvases(
                vault,
                "人教A-选择性必修第一册",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/b2-canvas/backup",
                sync_registry=True,
            )
            run_backlink_sync(
                vault,
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/b2-bl/backup",
                sync_registry=True,
            )

            # Gate 3 --check-catalog blocks before catalog sync, then passes after sync_catalog
            g3_stale_cat = evaluate_gate3_final(
                vault,
                system_name="人教A-选择性必修第一册",
                layout_spec=good_spec,
                check_catalog_sync=True,
                expect_canvas=True,
            )
            self.assertFalse(g3_stale_cat["passed"])
            self.assertTrue(any(b["code"] == "knowledge_catalog_out_of_sync" for b in g3_stale_cat["blocking_issues"]))

            from knowledge_catalog import sync_catalog

            sync_catalog(vault)
            g3_fresh_cat = evaluate_gate3_final(
                vault,
                system_name="人教A-选择性必修第一册",
                layout_spec=good_spec,
                require_advisory_review=True,
                check_catalog_sync=True,
                expect_canvas=True,
            )
            self.assertTrue(g3_fresh_cat["passed"], g3_fresh_cat)

            # Stage 7 Gate 4 beautify: dry-run detects un-beautified notes, passes after real beautification apply
            from beautify_mathmap import run_mathmap_beautification

            run_mathmap_beautification(
                vault,
                theme="minimal-callout",
                system_name="人教A-选择性必修第一册",
                apply=True,
                backup_dir=mm / ".mathmap-linker/repairs/b2-beautify/backup",
                sync_registry=True,
            )
            g4 = evaluate_gate4_beautify(vault, theme="minimal-callout", system_name="人教A-选择性必修第一册")
            self.assertTrue(g4["passed"], g4)
            self.assertTrue(g4["idempotent"])


if __name__ == "__main__":
    unittest.main()
