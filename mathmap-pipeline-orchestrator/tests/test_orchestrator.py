#!/usr/bin/env python3
"""Unit tests and full 5-agent end-to-end sandbox integration test for mathmap-pipeline-orchestrator."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ORCH_SCRIPTS = REPO_ROOT / "mathmap-pipeline-orchestrator/scripts"
CHUNKS_SCRIPTS = REPO_ROOT / "book-llmwiki-chunks-agent/scripts"
LINKER_SCRIPTS = REPO_ROOT / "mathmap-linker-agent/scripts"
LINKER_TESTS = REPO_ROOT / "mathmap-linker-agent/tests"
CURATOR_SCRIPTS = REPO_ROOT / "mathmap-curator-agent/scripts"
for p in (ORCH_SCRIPTS, CHUNKS_SCRIPTS, LINKER_SCRIPTS, LINKER_TESTS, CURATOR_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from adaptation_proposal import approve_proposal, create_proposal
from backlink_sync import run_backlink_sync
from canvas_updater import build_full_scope_canvases
from import_book_chunks import BookChunksImport
from intake_triage import triage_source
from pipeline_state import advance_stage, configure_optional_beautify, init_run, load_state, reject_stage
from quality_gate import evaluate_gate1_chunks, evaluate_gate2_linker, evaluate_gate3_final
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
            self.assertEqual(r_tb["dispatch_plan"]["stage1_upstream_agent"], "book-llmwiki-chunks-agent")
            self.assertTrue(r_tb["dispatch_plan"]["canvas_eligible"])

            r_ex = triage_source(ex)
            self.assertEqual(r_ex["route"], "exercise-question-type")
            self.assertEqual(r_ex["dispatch_plan"]["stage1_upstream_agent"], "question-type-graph-agent")
            self.assertFalse(r_ex["dispatch_plan"]["canvas_eligible"])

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

            p2 = create_proposal(
                run_dir,
                target_agent="book-llmwiki-chunks-agent",
                tier="tier-2-core-code",
                root_cause="新型多栏公式表格需在 chunks_core.py 新增解析器",
                patch_summary="在 chunks_core.py 添加多栏表格归一化函数并补单测",
                affected_files=["book-llmwiki-chunks-agent/scripts/chunks_core.py"],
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

            # When user declines optional beautification, pipeline cleanly completes
            closed_state = configure_optional_beautify(run_dir, enabled=False)
            self.assertEqual(closed_state["status"], "completed")
            self.assertEqual(closed_state["stages"]["stage7_optional_beautify"]["status"], "skipped_by_user")

            # Spot-check gold-standard properties on sandbox output
            self.assertTrue((mm / "知识点/知识点-直线斜率的定义与两点斜率公式.md").is_file())
            self.assertTrue((mm / "习题/解析/A070000000001-01.md").is_file())
            self.assertTrue((mm / "小提示/小提示-坡度与锐角直线斜率的生活类比.md").is_file())
            self.assertTrue((mm / "约定与规定/约定-倾斜角为90°的直线没有斜率.md").is_file())
            self.assertTrue((mm / "canvas/一层/canvas-人教A-选择性必修第一册.canvas").is_file())
            self.assertTrue((mm / "canvas/二层/人教A-选择性必修第一册/canvas-直线和圆的方程.canvas").is_file())
            self.assertTrue((mm / "canvas/三层/人教A-选择性必修第一册/canvas-直线的倾斜角与斜率.canvas").is_file())
            self.assertTrue((mm / "canvas/四层/人教A-选择性必修第一册/canvas-直线的倾斜角与斜率.canvas").is_file())
            kp_text = (mm / "知识点/知识点-直线斜率的定义与两点斜率公式.md").read_text(encoding="utf-8")
            self.assertIn("被引用:", kp_text)
            self.assertIn("被画布引用:", kp_text)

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
                '---\nid: "Ktest123"\nkind: "knowledge"\n---\n\n定义文本。\n\n1. 上述结论也成立吗？为什么？\n',
                encoding="utf-8",
            )
            g3_ok = evaluate_gate3_final(vault, system_name="人教A-必修第一册", scope="Mathmap/知识点/知识点-交集.md", expect_canvas=False)
            self.assertTrue(g3_ok["passed"], g3_ok)

            # Swallowed ## 思考 activity heading blocks Gate 3
            vkp.write_text(
                '---\nid: "Ktest123"\nkind: "knowledge"\n---\n\n定义文本。\n\n## 思考\n\n下列关系式成立吗？\n',
                encoding="utf-8",
            )
            g3_bad = evaluate_gate3_final(vault, system_name="人教A-必修第一册", scope="Mathmap/知识点/知识点-交集.md", expect_canvas=False)
            self.assertFalse(g3_bad["passed"])
            codes = [b["code"] for b in g3_bad["blocking_issues"]]
            self.assertIn("content_audit_issues", codes)


if __name__ == "__main__":
    unittest.main()
