"""Tests for v3 3-axis classification (subject x knowledge x question) and layered LLM review."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PLUGINS = Path(__file__).resolve().parents[2]
for _p in (SCRIPTS, PLUGINS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from intake_triage import triage_source
from pipeline_runner import start
from plan_processing import build_processing_plan, render_processing_plan_markdown
from runtime_guard import contract


class TestIntakeTriageClassificationV3(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    # ------------------------------------------------------------------
    # Axis 1: Subject detection & anti-contamination across 5 subjects
    # ------------------------------------------------------------------
    def test_physics_book_with_heavy_math_tool_terms_is_not_misclassified_as_math(self) -> None:
        p = self.root / "必修一_匀变速直线运动与力学.md"
        p.write_text(
            "# 第二章 匀变速直线运动\n"
            "## 必备知识解读\n"
            "牛顿第二定律指出加速度与合外力成正比，受力分析时需画出摩擦力与参考系。\n"
            "速度-时间图像可用一次函数和方程表示，位移向量与几何面积对应，三角分解求斜率。\n"
            "函数 函数 方程 方程 向量 向量 几何 几何 三角 导数\n"
            "## 题型 1 受力分析与加速度计算\n例 1 质量为 m 的物体...\n变式训练\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["subject"], "physics")
        self.assertEqual(res["subject_profile"]["code"], "080")
        self.assertTrue(res["subject_evidence"]["shared_math_tools"]["discounted_for_non_math_stem"])
        self.assertEqual(res["document_subtype"], "hybrid-summary-by-type")

    def test_math_book_with_single_physics_word_problem_stays_math(self) -> None:
        p = self.root / "函数与导数同步练习册.md"
        p.write_text(
            "# 第一章 集合与不等式\n"
            "集合 子集 交集 并集 不等式 等差数列 等比数列 圆锥曲线 椭圆\n"
            "课时作业\n"
            "1. 【单选题】某物体做直线运动，加速度为 a，求加速度的瞬时变化率，加速度恒定。\n"
            "【答案】A\n【解析】由导数几何意义...\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["subject"], "math")
        self.assertEqual(res["subject_profile"]["code"], "070")
        self.assertEqual(res["document_subtype"], "exercise-by-chapter")

    def test_biology_and_general_science_subject_detection(self) -> None:
        bio = self.root / "高中生物必修一同步练.md"
        bio.write_text(
            "# 第五章 细胞的能量供应和利用\n"
            "光合作用与呼吸作用、叶绿体与线粒体、ATP 与酶的活性、染色体与有丝分裂。\n"
            "课时作业\n【单选题】1. 下列关于细胞呼吸的叙述...\n【答案】B\n",
            encoding="utf-8",
        )
        r_bio = triage_source(bio)
        self.assertEqual(r_bio["subject"], "biology")
        self.assertEqual(r_bio["subject_profile"]["code"], "100")

        paper = self.root / "transformer_survey_arxiv.md"
        paper.write_text(
            "# A Survey on Attention Mechanisms\n"
            "Abstract: We review Transformer and neural attention architectures.\n"
            "## Introduction\n## Methods\n## Experiments\nTheorem 1.\nProof.\nReferences\nDOI: 10.1000/xyz\n",
            encoding="utf-8",
        )
        r_paper = triage_source(paper)
        self.assertEqual(r_paper["subject"], "general_science")
        self.assertEqual(r_paper["subject_profile"]["code"], "000")
        self.assertEqual(r_paper["route"], "paper-monograph")

    def test_subject_filename_body_conflict_triggers_review_required(self) -> None:
        p = self.root / "高一数学同步训练.md"
        p.write_text(
            "# 第三章 相互作用与牛顿运动定律\n"
            "牛顿第一定律、受力分析、摩擦力、加速度、欧姆定律、电磁感应、安培力、参考系。\n"
            "课时作业\n【单选题】1. 关于摩擦力...\n【答案】C\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["subject"], "unknown")
        self.assertEqual(res["subject_status"], "review_required")
        self.assertTrue(any(c["kind"] == "subject_filename_body_conflict" for c in res["subject_conflicts"]))
        self.assertTrue(res["llm_review_request"]["needs_subject_review"])
        plan = build_processing_plan(p)
        self.assertEqual(plan["approval_status"], "triage_review_required")

    # ------------------------------------------------------------------
    # Axis 2 x Axis 3: 4 hybrid workbook subtypes + summary-only + 2 exercise subtypes + exam override
    # ------------------------------------------------------------------
    def test_four_hybrid_workbook_subtypes(self) -> None:
        # 1. Summary + by_question_type (even when filename also contains "题型")
        s_type = self.root / "2026教材帮高中数学题型全解.md"
        s_type.write_text(
            "# 6.1 平面向量的概念\n## 图解课标要点\n## 必备知识解读\n## 知识点 1 向量的定义\n"
            "## 辨析比较\n## 学思用·典例详解\n## 题型 1 向量概念辨析\n例 1-1\n练习帮\n",
            encoding="utf-8",
        )
        r1 = triage_source(s_type)
        self.assertEqual(r1["route"], "cooperative-hybrid")
        self.assertEqual(r1["document_subtype"], "hybrid-summary-by-type")
        self.assertEqual(r1["knowledge_profile"]["kind"], "summary")
        self.assertTrue(r1["question_profile"]["has_worked_examples"])
        self.assertEqual(r1["question_profile"]["exercise_organization"], "by_question_type")
        self.assertFalse(r1["dispatch_plan"]["canvas_eligible"])

        # 2. Summary + by_chapter (no question-type groupings)
        s_chap = self.root / "高中数学知识梳理与课时训练.md"
        s_chap.write_text(
            "# 第一章 集合\n## 知识梳理\n## 考点梳理\n## 知识点 1 集合的含义\n"
            "例 1 已知集合 A...\n## 课时作业\n1. 【单选题】...\n【答案】A\n",
            encoding="utf-8",
        )
        r2 = triage_source(s_chap)
        self.assertEqual(r2["route"], "cooperative-hybrid")
        self.assertEqual(r2["document_subtype"], "hybrid-summary-by-chapter")
        self.assertEqual(r2["knowledge_profile"]["kind"], "summary")
        self.assertEqual(r2["question_profile"]["exercise_organization"], "by_chapter")
        # Default engine routes all books/workbooks to book-cardification-agent (zero Canvas)
        p2 = build_processing_plan(s_chap)
        self.assertEqual(p2["agents"]["primary"], "book-cardification-agent")
        self.assertEqual(p2["cardification_profile"], "workbook-hybrid")
        self.assertEqual(p2["task_graph"][0]["id"], "book_cardify")
        # Explicit legacy engine preserves cooperative step guidance
        p2_legacy = build_processing_plan(s_chap, upstream_engine="legacy")
        self.assertIn("不伪造题型", p2_legacy["steps"][1]["action"])

        # 3. Explanatory + by_question_type
        e_type = self.root / "高中数学同步精讲讲义.md"
        e_type.write_text(
            "# 第二章 直线与圆\n## 情境引入\n观察与思考：一般地，我们把直线的倾斜角正切值叫做斜率。\n"
            "定理 1：两条直线平行当且仅当斜率相等。证明：由几何关系可知...\n"
            "## 题型一 求直线斜率\n例 1 已知两点...\n## 题型二 平行与垂直判定\n变式训练\n",
            encoding="utf-8",
        )
        r3 = triage_source(e_type)
        self.assertEqual(r3["route"], "cooperative-hybrid")
        self.assertEqual(r3["document_subtype"], "hybrid-explanatory-by-type")
        self.assertEqual(r3["knowledge_profile"]["kind"], "explanatory")
        self.assertEqual(r3["question_profile"]["exercise_organization"], "by_question_type")
        self.assertFalse(r3["dispatch_plan"]["canvas_eligible"])

        # 4. Explanatory + by_chapter (supplementary lecture notes, NOT official textbook -> zero Canvas!)
        e_chap = self.root / "高中数学同步讲义_必修一.md"
        e_chap.write_text(
            "# 第一章 集合的概念\n## 情境引入\n探究与思考：一般地，我们把研究对象统称为元素。\n"
            "定义：把一些元素组成的总体叫做集合。证明：略。\n"
            "例 1 判断下列对象能否构成集合。\n## 同步练习\n1. 【单选题】...\n【答案】B\n",
            encoding="utf-8",
        )
        r4 = triage_source(e_chap)
        self.assertEqual(r4["route"], "cooperative-hybrid")
        self.assertEqual(r4["document_subtype"], "hybrid-explanatory-by-chapter")
        self.assertEqual(r4["knowledge_profile"]["kind"], "explanatory")
        self.assertEqual(r4["question_profile"]["exercise_organization"], "by_chapter")
        self.assertFalse(r4["dispatch_plan"]["canvas_eligible"])

    def test_summary_knowledge_only_routes_independently_to_book_chunks_without_canvas(self) -> None:
        p = self.root / "高中数学知识清单_必修一.md"
        p.write_text(
            "# 第一章 集合与常用逻辑用语\n"
            "## 知识清单\n## 核心考点\n## 知识点 1 集合的表示\n## 知识点 2 充要条件\n"
            "## 辨析比较\n例 1 区分元素与集合的属于关系。\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["route"], "summary-knowledge")
        self.assertEqual(res["document_genre"], "summary-knowledge")
        self.assertEqual(res["document_subtype"], "summary-knowledge-only")
        self.assertEqual(res["collaboration_mode"], "independent")
        self.assertEqual(res["dispatch_plan"]["stage1_upstream_agent"], "book-cardification-agent")
        self.assertEqual(res["dispatch_plan"]["recommended_cardification_profile"], "summary-checklist")
        self.assertFalse(res["dispatch_plan"]["canvas_eligible"])
        self.assertTrue(res["question_profile"]["has_worked_examples"])
        self.assertEqual(res["question_profile"]["exercise_organization"], "none")

        plan = build_processing_plan(p)
        self.assertEqual(plan["document_genre"], "summary-knowledge")
        self.assertFalse(plan["canvas_policy"]["canvas_eligible"])
        self.assertEqual(plan["task_graph"][0]["id"], "book_cardify")
        self.assertTrue(all(not t["canvas_allowed"] for t in plan["task_graph"]))

    def test_pure_exercise_with_auxiliary_tips_stays_exercise_only(self) -> None:
        # 《必刷题》 with 解题通法 / 特别提醒 / 易错警示 / 方法点拨 MUST NOT become cooperative-hybrid!
        p = self.root / "2026高中必刷题_数学必修一.md"
        p.write_text(
            "# 第一章 集合\n"
            "## 刷基础\n## 题型一 集合的表示\n"
            "1. 【单选题】已知集合 A={1,2}...\n【答案】A\n【解析】...\n"
            "解题通法：先看代表元素。\n特别提醒：注意空集情形。\n易错警示：勿漏互异性。\n名师点评：基础题。\n"
            "## 刷提升\n## 题型二 集合间的基本关系\n方法点拨：数轴法。\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["route"], "exercise-question-type")
        self.assertEqual(res["document_genre"], "exercise-only")
        self.assertEqual(res["document_subtype"], "exercise-by-question-type")
        self.assertEqual(res["knowledge_profile"]["kind"], "none")
        self.assertGreaterEqual(res["evidence"]["auxiliary_tips"]["hits"], 4)
        self.assertFalse(res["dispatch_plan"]["canvas_eligible"])

    def test_exam_paper_body_structure_overrides_conflicting_topic_word_in_filename(self) -> None:
        p = self.root / "数学专题测试卷.md"
        p.write_text(
            "# 高中数学函数专题测试卷\n"
            "考试时间：120分钟  满分：150分\n"
            "注意事项：1. 答题前考生务必将姓名填写在答题卡上。\n"
            "一、单项选择题（本题共8小题，每小题5分，共40分）\n"
            "1. 已知集合 A={x|x>0}，不等式解集为...\n"
            "二、多项选择题（本题共3小题）\n"
            "三、填空题（本题共3小题）\n"
            "四、解答题（本题共5小题）\n",
            encoding="utf-8",
        )
        res = triage_source(p)
        self.assertEqual(res["subject"], "math")
        self.assertEqual(res["route"], "exam-paper")
        self.assertEqual(res["document_subtype"], "exam-paper")
        self.assertEqual(res["question_profile"]["exercise_organization"], "exam_structure")
        self.assertIn("专题", res["overridden_filename_cues"])
        self.assertFalse(res["dispatch_plan"]["canvas_eligible"])

    # ------------------------------------------------------------------
    # Layer 2: No-text guard, zero-task-graph safety, and triage-decision.json
    # ------------------------------------------------------------------
    def test_scanned_pdf_pauses_with_empty_task_graph_and_resumes_with_triage_decision(self) -> None:
        pdf = self.root / "2026教材帮_高中数学_必修一.pdf"
        pdf.write_bytes(b"%PDF-1.4 scanned-image-only")

        plan = build_processing_plan(pdf)
        self.assertEqual(plan["approval_status"], "triage_review_required")
        self.assertEqual(plan["task_graph"], [])
        self.assertTrue(plan["printed_page_audit_plan"]["enabled"])
        self.assertTrue(plan["llm_review_request"]["required"])
        md = render_processing_plan_markdown(plan)
        self.assertIn("Stage 0 复核要求", md)

        # Wrong sha256 in triage-decision.json must be rejected
        bad_dec = self.root / "bad-decision.json"
        bad_dec.write_text(
            json.dumps(
                {
                    "schema_version": "orchestrator-triage-decision/v1",
                    "source_sha256": "0" * 64,
                    "selected_subject": "math",
                    "selected_route": "cooperative-hybrid",
                    "review_method": "llm",
                    "rationale": "stale decision",
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "source_sha256"):
            triage_source(pdf, triage_decision=bad_dec)

        # Valid decision bound to current source_sha256 unblocks plan_processing & pipeline_runner.start
        good_dec = self.root / "triage-decision.json"
        good_dec.write_text(
            json.dumps(
                {
                    "schema_version": "orchestrator-triage-decision/v1",
                    "source_sha256": plan["triage"]["source_sha256"],
                    "selected_subject": "math",
                    "selected_route": "cooperative-hybrid",
                    "selected_subtype": "hybrid-summary-by-type",
                    "knowledge_kind": "summary",
                    "has_worked_examples": True,
                    "exercise_organization": "by_question_type",
                    "review_method": "llm",
                    "inspected_evidence": ["pdf:1-3 (封面与目录)", "pdf:14-16 (1.1 知识点与题型页)"],
                    "rationale": "原图含编号总结知识点与按题型分类典例习题，属总结+题型混合教辅。",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        resolved = build_processing_plan(pdf, triage_decision=good_dec)
        self.assertEqual(resolved["approval_status"], "pending_review")
        self.assertEqual(resolved["subject"], "math")
        self.assertEqual(resolved["document_subtype"], "hybrid-summary-by-type")
        self.assertEqual(resolved["decision_status"], "llm_reviewed")
        self.assertGreater(len(resolved["task_graph"]), 0)

        # Verify pipeline_runner.start accepts --triage-decision and rejects missing review cleanly
        vault = self.root / "vault"
        vault.mkdir()
        remote = str(self.root / "origin.git")
        subprocess.run(["git", "init", "-b", "main", str(vault)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(vault), "remote", "add", "origin", remote], check=True)
        tools = self.root / "agents"
        for name in contract()["agent_stage_dependencies"]:
            folder = tools / name / "scripts"
            folder.mkdir(parents=True)
            (folder / "worker.py").write_text("version = 1\n", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "学科证据不足"):
            start(self.root / "run_blocked", pdf, vault=vault, expected_remote=remote, project_root=tools)

        st = start(
            self.root / "run_ok",
            pdf,
            vault=vault,
            expected_remote=remote,
            project_root=tools,
            triage_decision=good_dec,
        )
        self.assertEqual(st["status"], "active")


if __name__ == "__main__":
    unittest.main()
