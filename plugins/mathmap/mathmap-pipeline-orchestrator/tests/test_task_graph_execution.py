"""Tests for executable task graphs, selective task invalidation, and genre delivery policies."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PLUGINS = Path(__file__).resolve().parents[2]
for p in (SCRIPTS, PLUGINS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from pipeline_runner import add_steps, approve_step, invalidate_task, resume, start, status
from pipeline_state import STAGES, load_state
from plan_processing import build_processing_plan, validate_task_graph
from runtime_guard import contract
from subject_profiles import VAULT_MARKER
from test_series_workflow import submit_fixture


class TestExecutableTaskGraph(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.tools = self.root / "agents"
        for name in contract()["agent_stage_dependencies"]:
            folder = self.tools / name / "scripts"
            folder.mkdir(parents=True)
            (folder / "worker.py").write_text("version = 1\n", encoding="utf-8")

    def _init_vault(self, name: str, subject: str = "math"):
        vault = self.root / name
        vault.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(vault)], check=True, capture_output=True)
        remote = None
        if subject == "math":
            remote = str(self.root / f"{name}_origin.git")
            subprocess.run(["git", "-C", str(vault), "remote", "add", "origin", remote], check=True)
        else:
            (vault / VAULT_MARKER).write_text(json.dumps({"subject": subject}), encoding="utf-8")
        return vault, remote

    def _write_step(self, step_id: str, stage: str, inputs: list[str], output: Path, *,
                    counter_file: Path | None = None, payload: dict | None = None, **extra):
        payload_json = json.dumps(payload if payload is not None else {"passed": True})
        if counter_file is not None:
            code = (
                "import pathlib, json; "
                f"c = pathlib.Path({str(counter_file)!r}); "
                "n = int(c.read_text()) + 1 if c.exists() else 1; "
                "c.write_text(str(n)); "
                f"pathlib.Path({str(output)!r}).write_text({payload_json!r})"
            )
        else:
            code = f"import pathlib; pathlib.Path({str(output)!r}).write_text({payload_json!r})"
        return {
            "id": step_id,
            "stage": stage,
            "argv": [sys.executable, "-c", code],
            "inputs": inputs,
            "outputs": [str(output)],
            "result": str(output),
            **extra,
        }

    def test_existing_summary_package_stops_before_linker(self):
        vault, remote = self._init_vault("vault")
        book = self.root / "旧版知识清单"
        work = book / "_cardification"
        work.mkdir(parents=True)
        manifest = work / "cardification-manifest.json"
        manifest.write_text(json.dumps({
            "schema_version": "book-cardification/v2", "subject_code": "070",
            "book_profile": {"book_type": "summary-checklist"},
            "cards": [{"kind": "knowledge", "id": "LK1", "rel_path": "知识点/知识点-元素.md"},
                      {"kind": "question", "id": "LQ1", "rel_path": "习题/LQ1.md"}],
        }))
        (work / "cardification-report.md").write_text("旧版包")
        run = self.root / "review"
        start(run, book, vault=vault, expected_remote=remote, project_root=self.tools)
        state = load_state(run)
        self.assertEqual(state["source"], str(manifest))
        self.assertNotIn("book_workflow", state)
        self.assertEqual(state["processing_plan"]["cardification_profile"], "summary-checklist")
        review = self._write_step("review_existing_package", STAGES[1], [str(manifest)],
                                  run / "package-review.json", complete_stage=True)
        with self.assertRaisesRegex(ValueError, "explicit user review"):
            add_steps(run, [review])
        review["requires_approval"] = {"action": "review-package", "destination": str(vault), "scope": str(book)}
        gate = self._write_step("gate1", STAGES[2], [str(manifest)], run / "gate1.json", complete_stage=True,
                                payload={"passed": True, "source_kind": "book-cardification-v2",
                                         "book_dir": str(book), "knowledge_role": "summary"})
        attempt = run / "attempt"
        linker = self._write_step("linker", STAGES[3], [str(manifest)], run / "result.json",
                                  complete_stage=True, counter_file=attempt)
        add_steps(run, [review, gate, linker])
        self.assertEqual(resume(run)["status"], "awaiting_approval")
        approve_step(run, review["id"], "测试包审核")
        self.assertEqual(resume(run)["status"], "awaiting_pre_ingest_review")
        self.assertFalse(attempt.exists())
        (book / "总书页.md").write_text("已变化")
        self.assertEqual(resume(run)["status"], "evidence_changed")
        self.assertFalse(attempt.exists())

    def test_hybrid_chemistry_workbook_reuses_experiment_branch_on_answer_rework(self):
        source = self.root / "2026教材帮_化学必修第一册_实验与典例.md"
        source.write_text(
            "教材帮 化学 必修第一册 必备知识解读 关键能力构建 钠与氧气 化学方程式 离子方程式 典例1 变式训练 答案解析\n",
            encoding="utf-8",
        )
        plan = build_processing_plan(source, explicit_subject="chemistry", upstream_engine="legacy")
        self.assertEqual(plan["subject"], "chemistry")
        self.assertEqual(plan["document_genre"], "workbook-hybrid")
        self.assertEqual(plan["collaboration_mode"], "cooperative")
        self.assertFalse(plan["canvas_policy"]["canvas_eligible"])
        ids = [t["id"] for t in plan["task_graph"]]
        self.assertIn("book_knowledge_extract", ids)
        self.assertIn("qtg_answer_matching", ids)
        self.assertIn("joint_mapping_and_gate1", ids)
        self.assertTrue(all(not t["canvas_allowed"] for t in plan["task_graph"]))

        vault, _ = self._init_vault("chem_vault", subject="chemistry")
        run_dir = self.root / "chem_run"
        start(run_dir, source, vault=vault, subject="chemistry", project_root=self.tools)
        self.assertEqual(resume(run_dir)["status"], "active")

        submit_fixture(run_dir, "pilot")
        exp_runs = self.root / "exp_count.txt"
        ans_runs = self.root / "ans_count.txt"
        ocr_out = self.root / "ocr.json"
        exp_out = self.root / "exp.json"
        ex_out = self.root / "ex.json"
        ans_out = self.root / "ans.json"
        map_out = self.root / "map_gate1.json"
        link_out = self.root / "linker.json"

        # Canvas violation on a hybrid workbook must be rejected upfront.
        with self.assertRaisesRegex(ValueError, "Canvas"):
            add_steps(
                run_dir,
                [
                    self._write_step(
                        "bad_canvas",
                        STAGES[1],
                        [str(source)],
                        self.root / "bad.json",
                        agent="book-llmwiki-chunks-agent",
                        capability="source-canvas",
                        canvas_allowed=True,
                    )
                ],
            )

        steps = [
            self._write_step(
                "ocr_provenance",
                STAGES[1],
                [str(source)],
                ocr_out,
                agent="question-type-graph",
                capability="ocr-provenance",
            ),
            self._write_step(
                "book_knowledge_extract",
                STAGES[1],
                [str(ocr_out)],
                exp_out,
                counter_file=exp_runs,
                agent="book-llmwiki-chunks-agent",
                capability="experiment-extract",
                depends_on=["ocr_provenance"],
            ),
            self._write_step(
                "qtg_exercise_cut",
                STAGES[1],
                [str(ocr_out)],
                ex_out,
                agent="question-type-graph",
                capability="exercise-cut",
                depends_on=["ocr_provenance"],
            ),
            self._write_step(
                "qtg_answer_matching",
                STAGES[1],
                [str(ex_out)],
                ans_out,
                counter_file=ans_runs,
                agent="question-type-graph",
                capability="answer-matching",
                depends_on=["qtg_exercise_cut"],
                complete_stage=True,
            ),
            self._write_step(
                "joint_mapping_and_gate1",
                STAGES[2],
                [str(exp_out), str(ans_out)],
                map_out,
                agent="mathmap-pipeline-orchestrator",
                capability="mapping-review",
                depends_on=["book_knowledge_extract", "qtg_answer_matching"],
                complete_stage=True,
            ),
            self._write_step(
                "linker_import",
                STAGES[3],
                [str(map_out)],
                link_out,
                agent="mathmap-linker-agent",
                capability="source-explanation-import",
                depends_on=["joint_mapping_and_gate1"],
                requires_approval={"action": "import-hybrid", "destination": str(vault), "scope": "section-1"},
                complete_stage=True,
            ),
        ]
        add_steps(run_dir, steps)
        # Pauses before linker_import waiting for explicit approval
        res = resume(run_dir)
        self.assertEqual(res["status"], "awaiting_full_review")
        submit_fixture(run_dir, "full", approve=False)
        self.assertEqual(res["step"], "linker_import")
        self.assertEqual(int(exp_runs.read_text()), 1)
        self.assertEqual(int(ans_runs.read_text()), 1)

        approve_step(run_dir, "linker_import", "用户审阅了混合教辅映射并同意入库")
        res2 = resume(run_dir)
        self.assertEqual(load_state(run_dir)["stages"][STAGES[3]]["status"], "passed")
        self.assertEqual(res2["steps"]["linker_import"], "passed")

        # Now one exercise answer is corrected -> invalidate ONLY qtg_answer_matching and its downstream dependents!
        invalidate_task(run_dir, "qtg_answer_matching", "更正第3题解析并重跑受影响映射与验收")
        st = load_state(run_dir)
        # Unrelated sibling chemistry experiment extraction stays cached!
        self.assertEqual(st["execution"]["results"]["book_knowledge_extract"]["status"], "passed")
        self.assertEqual(st["execution"]["results"]["ocr_provenance"]["status"], "passed")
        self.assertEqual(st["execution"]["results"]["qtg_exercise_cut"]["status"], "passed")
        # Target & downstream tasks + old approval are cleared
        self.assertNotIn("qtg_answer_matching", st["execution"]["results"])
        self.assertNotIn("joint_mapping_and_gate1", st["execution"]["results"])
        self.assertNotIn("linker_import", st["execution"]["results"])
        self.assertNotIn("linker_import", st["execution"]["approvals"])

        # Resume re-runs answer matching & mapping, REUSES experiment card, and requires fresh approval!
        res3 = resume(run_dir)
        self.assertEqual(res3["status"], "awaiting_full_review")
        self.assertEqual(res3["step"], "linker_import")
        self.assertEqual(int(exp_runs.read_text()), 1, "已通过的化学实验卡必须复用，不得重跑")
        self.assertEqual(int(ans_runs.read_text()), 2, "答案配对步骤应重跑一次")

    def test_standalone_exam_paper_terminates_cleanly_at_delivery_point(self):
        source = self.root / "2026年高二期中数学试卷.md"
        source.write_text(
            "2026年高二期中数学试卷\n一、单选题（共8小题，每小题5分）\n1. 已知集合...\n二、填空题\n三、解答题\n",
            encoding="utf-8",
        )
        plan = build_processing_plan(source, explicit_subject="math")
        self.assertEqual(plan["document_genre"], "exam-paper")
        self.assertFalse(plan["canvas_policy"]["canvas_eligible"])
        self.assertTrue(plan["task_graph"][-1]["terminal"])

        vault, remote = self._init_vault("exam_vault", subject="math")
        run_dir = self.root / "exam_run"
        start(run_dir, source, vault=vault, expected_remote=remote, subject="math", project_root=self.tools)
        resume(run_dir)

        submit_fixture(run_dir, "pilot")
        manifest = self.root / "exam-paper-manifest.json"
        audit_out = self.root / "final-audit-report.json"
        add_steps(
            run_dir,
            [
                self._write_step(
                    "exam_paper_parse",
                    STAGES[1],
                    [str(source)],
                    manifest,
                    agent="exam-paper-parser",
                    capability="exam-paper-parse",
                    complete_stage=True,
                ),
                self._write_step(
                    "exam_paper_audit",
                    STAGES[2],
                    [str(manifest)],
                    audit_out,
                    agent="exam-paper-parser",
                    capability="exam-paper-audit",
                    depends_on=["exam_paper_parse"],
                    complete_stage=True,
                    terminal=True,
                ),
            ],
        )
        self.assertEqual(resume(run_dir)["status"], "awaiting_full_review")
        submit_fixture(run_dir, "full")
        done = resume(run_dir)
        self.assertEqual(done["status"], "completed")
        self.assertIsNone(done["next_stage"])
        st = load_state(run_dir)
        self.assertEqual(st["stages"][STAGES[2]]["status"], "passed")
        self.assertEqual(st["stages"][STAGES[3]]["status"], "not_applicable")
        self.assertEqual(st["stages"][STAGES[6]]["status"], "not_applicable")

    def test_textbook_task_graph_and_source_change_revokes_approval(self):
        source = self.root / "人教A版必修第一册.md"
        source.write_text("人教版 教科书 第一章 集合\n一般地，我们把研究对象统称为元素。\n", encoding="utf-8")
        plan = build_processing_plan(source, explicit_subject="math", upstream_engine="legacy")
        self.assertEqual(plan["document_genre"], "textbook")
        self.assertTrue(plan["canvas_policy"]["canvas_eligible"])
        self.assertTrue(plan["task_graph"][0]["canvas_allowed"])

        # Default cardification engine routes formal textbook to book-cardification with single-source L1-L4 Canvas
        default_plan = build_processing_plan(source, explicit_subject="math")
        self.assertEqual(default_plan["task_graph"][0]["id"], "book_cardify")
        self.assertEqual(default_plan["task_graph"][0]["agent"], "book-cardification")
        self.assertTrue(default_plan["canvas_policy"]["canvas_eligible"])
        self.assertTrue(default_plan["task_graph"][0]["canvas_allowed"])
        self.assertIn("linker_canvas_migrate_and_fuse", [t["id"] for t in default_plan["task_graph"]])

        # Direct task graph validation rejects undeclared capabilities and canvas violations
        with self.assertRaisesRegex(ValueError, "未声明能力"):
            validate_task_graph(
                [{"id": "x", "stage": STAGES[1], "agent": "exam-paper-parser", "capability": "textbook-cut",
                  "inputs": ["a"], "deliverables": ["b"]}],
                canvas_eligible=False,
            )
        with self.assertRaisesRegex(ValueError, "Canvas"):
            validate_task_graph(
                [{"id": "x", "stage": STAGES[1], "agent": "question-type-graph", "capability": "exercise-cut",
                  "inputs": ["a"], "deliverables": ["b"], "canvas_allowed": True}],
                canvas_eligible=True,
            )

        vault, remote = self._init_vault("book_vault", subject="math")
        run_dir = self.root / "book_run"
        start(run_dir, source, vault=vault, expected_remote=remote, subject="math", project_root=self.tools)
        resume(run_dir)
        submit_fixture(run_dir, "pilot")
        out = self.root / "approved_cut.json"
        add_steps(
            run_dir,
            [
                self._write_step(
                    "book_cardify",
                    STAGES[1],
                    [str(source)],
                    out,
                    agent="book-cardification",
                    capability="visual-cardify",
                    canvas_allowed=False,
                    requires_approval={"action": "cardify", "destination": str(vault), "scope": "ch1"},
                )
            ],
        )
        self.assertEqual(resume(run_dir)["status"], "awaiting_approval")
        approve_step(run_dir, "book_cardify", "用户同意当前版本")
        # Modifying source invalidates the run lock & prior approval immediately
        source.write_text("人教版 教科书 第一章 集合\n修订后的正文。\n", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "source_changed"):
            resume(run_dir)


if __name__ == "__main__":
    unittest.main()
